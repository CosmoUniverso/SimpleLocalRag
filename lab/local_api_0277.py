"""Experimental non-streaming adapter for an explicitly selected loopback server.

Only synthetic/authorized diagnostic inputs. No process management, no cloud,
no retries or redirects. Production offline_guard remains unchanged.
"""
from dataclasses import dataclass
import subprocess
import sys
import re
import json
from pathlib import Path
import hashlib
import queue
import threading
from time import monotonic

from src.inference_backend import InferenceBackend
from src.judge_schema_0261 import schema_for, strict_json, JudgeSchemaUnavailable
from src.streaming_process import GenerationCancelled, GenerationTimedOut

from lab.loopback_transport_0278 import MAX_BODY, MAX_TIMEOUT, PATHS

BRIDGE=Path(__file__).with_name('loopback_transport_0278.py').resolve()
NO_WINDOW=getattr(subprocess,'CREATE_NO_WINDOW',0)

class LocalAPIError(RuntimeError):
    def __init__(self, code):
        self.code = code
        super().__init__('Local API diagnostic: ' + code)

@dataclass(frozen=True)
class LabConfig:
    port: int
    model_id: str
    context_size: int = 24576
    max_tokens: int = 2048
    timeout: float = 120
    mtp_label: str = 'unknown'  # label only; never inferred from API success
    schema_mode: str = 'unprobed'
    budget_mode: str = 'conservative'
    seed: int | None = None
    temperature: float | None = None
    schema_dialect: str = 'nested'
    def __post_init__(self):
        if type(self.port) is not int or not 1 <= self.port <= 65535: raise ValueError('port')
        if not isinstance(self.model_id,str) or not self.model_id.strip(): raise ValueError('model_id')
        if type(self.context_size) is not int or type(self.max_tokens) is not int or not 0 < self.max_tokens < self.context_size: raise ValueError('context')
        if not 0 < self.timeout <= MAX_TIMEOUT: raise ValueError('timeout')
        if self.mtp_label not in ('unknown','off','mtp3'): raise ValueError('mtp_label')
        if self.schema_mode not in ('unprobed','json_schema'): raise ValueError('schema_mode')
        if self.budget_mode not in ('conservative','template'): raise ValueError('budget_mode')
        if self.schema_dialect not in ('nested','flat','object'): raise ValueError('schema_dialect')
        if self.seed is not None and type(self.seed) is not int: raise ValueError('seed')
        if self.temperature is not None and not 0 <= self.temperature <= 2: raise ValueError('temperature')

def inventory(path):
    path = Path(path).resolve(strict=True)
    if not path.is_file(): raise ValueError('not a file')
    h = hashlib.sha256()
    with path.open('rb') as f:
        for block in iter(lambda: f.read(1024*1024), b''): h.update(block)
    return {'name':path.name,'size':path.stat().st_size,'sha256':h.hexdigest()}

def request_json(port, method, path, payload, timeout):
    if type(port) is not int or not 1 <= port <= 65535: raise LocalAPIError('port_invalid')
    if (method,path) not in PATHS: raise LocalAPIError('endpoint_not_allowed')
    # The core imports src.offline_guard automatically. Only this standalone
    # lab child can contact the fixed loopback endpoint. No guard is changed.
    wire=json.dumps(dict(port=port,method=method,path=path,payload=payload,timeout=timeout),ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(wire)>MAX_BODY+4096: raise LocalAPIError('request_too_large')
    try:
        r=subprocess.run([sys.executable,'-I','-S',str(BRIDGE)],input=wire,
                         capture_output=True,timeout=timeout,creationflags=NO_WINDOW)
    except subprocess.TimeoutExpired: raise GenerationTimedOut('Local API timeout') from None
    except OSError: raise LocalAPIError('bridge_start_failed') from None
    if r.returncode:
        code=r.stderr.decode('ascii','replace').strip()
        if code=='timeout': raise GenerationTimedOut('Local API timeout')
        if code not in {'port_invalid','endpoint_not_allowed','timeout_invalid','payload_invalid','request_shape','request_too_large','response_too_large','transport_error','transport_permission_denied','bridge_internal_error'} and not re.fullmatch(r'http_[1-5][0-9]{2}',code): code='bridge_failed'
        raise LocalAPIError(code)
    if len(r.stdout)>MAX_BODY: raise LocalAPIError('response_too_large')
    try: return strict_json(r.stdout.decode('utf-8'))
    except (ValueError,UnicodeError): raise LocalAPIError('response_invalid_json') from None

def parse_completion(data):
    if not isinstance(data,dict): raise LocalAPIError('response_shape')
    choices=data.get('choices')
    if not isinstance(choices,list) or len(choices)!=1 or not isinstance(choices[0],dict): raise LocalAPIError('choices')
    choice=choices[0]; finish=choice.get('finish_reason')
    if finish != 'stop': raise LocalAPIError('truncated' if finish=='length' else 'finish_not_stop')
    msg=choice.get('message')
    if not isinstance(msg,dict) or msg.get('tool_calls') or msg.get('function_call'): raise LocalAPIError('message_shape')
    text=msg.get('content')
    if not isinstance(text,str) or not text.strip(): raise LocalAPIError('empty_final')
    if any(marker in text.lower() for marker in ('<think>','</think>','[end thinking]','[start thinking]')): raise LocalAPIError('mixed_reasoning')
    reasoning=msg.get('reasoning_content')
    if reasoning is None: reasoning=msg.get('reasoning')
    if reasoning is not None and not isinstance(reasoning,str): raise LocalAPIError('reasoning_shape')
    usage=data.get('usage'); usage=usage if isinstance(usage,dict) else {}
    counts={k:v for k,v in usage.items() if k in ('prompt_tokens','completion_tokens','total_tokens') and type(v) is int and v>=0}
    timings=data.get('timings'); timings=timings if isinstance(timings,dict) else {}
    metrics={k:v for k,v in timings.items() if k in ('prompt_n','prompt_ms','predicted_n','predicted_ms','predicted_per_second','draft_n','draft_n_accepted','cache_n') and type(v) in (int,float) and 0<=v<float('inf')}
    if data.get('truncated') is True: raise LocalAPIError('truncated')
    return text.strip(), {'finish_reason':finish,'reasoning_chars':len(reasoning or ''),'final_chars':len(text),'usage':counts,'timings':metrics}

class LocalAPILabBackend(InferenceBackend):
    def __init__(self, config, *, transport=request_json):
        self.config=config; self.context_size=config.context_size; self.max_tokens=config.max_tokens
        self.timeout=config.timeout; self._transport=transport; self._lock=threading.Lock()
        self.tainted=False; self.ready=False; self.last_trace={}; self.last_device='API local (unverified)'
        self.structured_judges_0261=False; self.pilot_traces=[]; self.capture_traces=False
    def _call(self,method,path,payload=None,*,cancel_event=None,timeout=None):
        if self.tainted: raise LocalAPIError('slot_not_verified_free')
        if cancel_event is not None and cancel_event.is_set(): raise GenerationCancelled()
        limit=self.timeout if timeout is None else min(self.timeout,timeout)
        if limit<=0: raise ValueError('timeout')
        if not self._lock.acquire(blocking=False): raise LocalAPIError('request_busy')
        out=queue.Queue(maxsize=1); deadline=monotonic()+limit
        def run():
            try: out.put((True,self._transport(self.config.port,method,path,payload,limit)))
            except Exception as exc: out.put((False,exc))
        try:
            threading.Thread(target=run,daemon=True).start()
            while True:
                if cancel_event is not None and cancel_event.is_set():
                    self.tainted=True; raise GenerationCancelled()
                remain=deadline-monotonic()
                if remain<=0: self.tainted=True; raise GenerationTimedOut('Local API deadline')
                try: ok,result=out.get(timeout=min(.05,remain)); break
                except queue.Empty: continue
            if not ok:
                if isinstance(result,GenerationTimedOut) or (path=='/v1/chat/completions' and isinstance(result,LocalAPIError) and (result.code in ('transport_error','transport_permission_denied','bridge_start_failed','bridge_failed','bridge_internal_error','response_invalid_json','response_too_large') or result.code.startswith('http_5') or result.code in ('owned_listener_changed','external_listener_changed'))): self.tainted=True
                raise result
            return result
        finally: self._lock.release()
    def preflight(self):
        self.ready=False
        health=self._call('GET','/health'); models=self._call('GET','/v1/models'); props=self._call('GET','/props')
        if not isinstance(health,dict) or health.get('status')!='ok': raise LocalAPIError('unhealthy')
        entries=models.get('data') if isinstance(models,dict) else None
        if not isinstance(entries,list) or len(entries)!=1 or not isinstance(entries[0],dict) or entries[0].get('id')!=self.config.model_id: raise LocalAPIError('model_mismatch')
        settings=props.get('default_generation_settings') if isinstance(props,dict) else None
        ctx=settings.get('n_ctx') if isinstance(settings,dict) else None
        if type(ctx) is not int or ctx!=self.context_size: raise LocalAPIError('context_mismatch')
        self.ready=True
        return {'health':'ok','context_size':ctx,'mtp_label_unverified':self.config.mtp_label}
    def count_prompt(self, messages, *, cancel_event=None, timeout=None):
        # The installed server must actually implement both endpoints. No guessing on failure.
        deadline=monotonic()+(self.timeout if timeout is None else timeout)
        rendered=self._call('POST','/apply-template',{'messages':messages},cancel_event=cancel_event,timeout=max(0.001,deadline-monotonic()))
        text=rendered.get('prompt') if isinstance(rendered,dict) else None
        if not isinstance(text,str) or not text: raise LocalAPIError('template_unavailable')
        result=self._call('POST','/tokenize',{'content':text,'add_special':True,'parse_special':True},cancel_event=cancel_event,timeout=max(0.001,deadline-monotonic()))
        ids=result.get('tokens') if isinstance(result,dict) else None
        if not isinstance(ids,list) or not ids or any(type(i) is not int or i<0 for i in ids): raise LocalAPIError('tokenizer_unavailable')
        return len(ids),hashlib.sha256(text.encode('utf-8')).hexdigest()
    def list_models(self): return [self.config.model_id] if self.ready else []
    def generate(self,prompt,model=None): return self.generate_stream(prompt,model)
    def generate_stream(self,prompt,model=None,*,on_delta=None,cancel_event=None,on_reset=None,judge_limits=None,judge_schema=None):
        if not self.ready: raise LocalAPIError('preflight_required')
        if model is not None and model!=self.config.model_id: raise LocalAPIError('model_mismatch')
        if not isinstance(prompt,str) or not prompt.strip(): raise ValueError('prompt')
        timeout,tokens=(self.timeout,self.max_tokens) if judge_limits is None else judge_limits
        tokens=min(tokens,self.max_tokens)
        if type(tokens) is not int or tokens<1: raise LocalAPIError('invalid_token_budget')
        start=monotonic(); deadline=start+min(self.timeout,timeout)
        self.last_trace={'status':'started','schema_requested':judge_schema is not None,'max_tokens':tokens}
        def remaining():
            value=deadline-monotonic()
            if value<=0: raise GenerationTimedOut('Local API cumulative deadline')
            return value
        try:
            messages=[{'role':'user','content':prompt}]
            if self.config.budget_mode=='template':
                count,digest=self.count_prompt(messages,cancel_event=cancel_event,timeout=remaining())
                margin=128
                self.last_trace.update(prompt_tokens_estimate=count,template_sha256=digest,budget_mode='template',margin=margin)
            else:
                count=len(prompt.encode('utf-8')); margin=512
                self.last_trace.update(prompt_bytes=count,budget_mode='conservative',margin=margin)
            if count+tokens+margin>self.context_size: raise LocalAPIError('context_budget_conservative' if self.config.budget_mode=='conservative' else 'context_budget_template')
            payload={'model':self.config.model_id,'messages':messages,'stream':False,'max_tokens':tokens}
            if self.config.seed is not None: payload['seed']=self.config.seed
            if self.config.temperature is not None: payload['temperature']=self.config.temperature
            if judge_schema is not None:
                if judge_limits is None or self.config.schema_mode!='json_schema': raise JudgeSchemaUnavailable('API schema capability not selected')
                stage,units=judge_schema; schema=schema_for(stage,units)
                dialect=self.config.schema_dialect
                if dialect=='nested':
                    payload['response_format']={'type':'json_schema','json_schema':{'name':'slr_judge','strict':True,'schema':schema}}
                else:
                    payload['response_format']={'type':'json_object' if dialect=='object' else 'json_schema','schema':schema}
                self.last_trace['schema_dialect']=dialect
            response=self._call('POST','/v1/chat/completions',payload,cancel_event=cancel_event,timeout=remaining())
            text,meta=parse_completion(response)
            self.last_trace.update(meta)
            actual=meta['usage'].get('prompt_tokens')
            if actual is not None and actual+tokens>self.context_size: raise LocalAPIError('context_budget_observed')
            if self.config.budget_mode=='template' and actual is not None:
                self.last_trace['prompt_token_delta']=actual-count
                if actual>count+margin: raise LocalAPIError('template_token_mismatch')
            self.last_trace.update(status='completed')
            if on_delta: on_delta(text)
            return text
        except Exception as exc:
            self.last_trace.update(status='error',code=getattr(exc,'code',type(exc).__name__))
            raise
        finally:
            self.last_trace['elapsed_s']=round(monotonic()-start,3)
            if self.capture_traces: self.pilot_traces.append(dict(self.last_trace))
    def generate_judgement(self,prompt,model=None,*,cancel_event=None):
        return self.generate_stream(prompt,model,cancel_event=cancel_event,judge_limits=(min(self.timeout,90),min(self.max_tokens,1024)))
    def generate_judgement_json(self,prompt,model=None,*,cancel_event=None,stage,units=None):
        return self.generate_stream(prompt,model,cancel_event=cancel_event,judge_limits=(min(self.timeout,90),min(self.max_tokens,1024)),judge_schema=(stage,units))
