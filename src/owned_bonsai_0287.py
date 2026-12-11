"""Explicit Windows RC backend. No downloads, external server adoption or kills.
The Python core retains its network guard. An isolated fixed-loopback console
helper is sealed with the frozen package; source mode uses the existing helper.
Only the pinned runtime/model from the paired Windows pilot is accepted.
"""
import atexit
import json
import os
import subprocess
import sys
import time
from pathlib import Path

from lab.local_api_0277 import LabConfig, LocalAPILabBackend, LocalAPIError, inventory, request_json
from lab.loopback_transport_0278 import MAX_BODY, PATHS
from src.native_capabilities import native_env
from src.rc_bonsai_pin_0287 import PIN, ARGS
from src.streaming_process import GenerationTimedOut
from src.judge_schema_0261 import strict_json

PORT = 8099
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


def verify_assets(base):
    root = Path(base).resolve(strict=True)
    exe = root / 'bin' / 'cuda' / PIN['runtime']['name']
    model = root / 'models' / 'bonsai25-gguf' / '27B' / PIN['model']['name']
    dlls = sorted(exe.parent.glob('*.dll'))
    if any(p.is_symlink() or not p.is_file() for p in (exe, model, *dlls)):
        raise RuntimeError('RC: asset non locale o mancante')
    if {'runtime':inventory(exe), 'model':inventory(model), 'dlls':[inventory(p) for p in dlls]} != PIN:
        raise RuntimeError('RC: identità runtime, modello o DLL differente dal collaudo')
    return exe, model


def _powershell(command):
    ps = Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    return subprocess.check_output([str(ps),'-NoProfile','-NonInteractive','-Command',command],
        encoding='utf-8',errors='strict',timeout=30,creationflags=NO_WINDOW).strip()


def listeners(port):
    if port not in (PORT, 8080):
        raise ValueError('Porta RC non autorizzata')
    output = _powershell("$ErrorActionPreference='Stop'; @(Get-NetTCPConnection -State Listen | "
        f"Where-Object {{$_.LocalPort -eq {port}}} | ForEach-Object {{\"$($_.OwningProcess)|$($_.LocalAddress)\"}}) -join ','")
    return {(int(item.split('|',1)[0]),item.split('|',1)[1]) for item in output.split(',') if item}


def admit(model):
    running = _powershell("@(Get-Process -Name 'llama-server','llama-cli' -ErrorAction SilentlyContinue | Select-Object -ExpandProperty Id) -join ','")
    if running or listeners(PORT) or listeners(8080):
        raise RuntimeError('RC: runtime locale già attivo; nessun processo modificato')
    gpu = subprocess.check_output(['nvidia-smi','--query-gpu=memory.used,memory.free,memory.total','--format=csv,noheader,nounits'],
        encoding='utf-8',timeout=15,creationflags=NO_WINDOW).strip().splitlines()
    if len(gpu)!=1:
        raise RuntimeError('RC: attesa una singola GPU NVIDIA')
    used,free,total=map(int,gpu[0].split(','))
    if free < (model.stat().st_size+1048575)//1048576+2048:
        raise RuntimeError('RC: memoria GPU libera insufficiente')


def frozen_transport(bridge,port,method,path,payload,timeout):
    if port!=PORT or (method,path) not in PATHS:
        raise LocalAPIError('endpoint_not_allowed')
    wire=json.dumps(dict(port=port,method=method,path=path,payload=payload,timeout=timeout),ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(wire)>MAX_BODY+4096: raise LocalAPIError('request_too_large')
    try:
        env=dict(os.environ);env['PYINSTALLER_RESET_ENVIRONMENT']='1'
        result=subprocess.run([str(bridge)],input=wire,capture_output=True,timeout=timeout,creationflags=NO_WINDOW,env=env)
    except subprocess.TimeoutExpired: raise GenerationTimedOut('Local API timeout') from None
    except OSError: raise LocalAPIError('bridge_start_failed') from None
    if result.returncode:
        code=result.stderr.decode('ascii','replace').strip()
        if code=='timeout': raise GenerationTimedOut('Local API timeout')
        if code in ('http_503','transport_error'): raise LocalAPIError(code)
        raise LocalAPIError('bridge_failed')
    if len(result.stdout)>MAX_BODY: raise LocalAPIError('response_too_large')
    try: return strict_json(result.stdout.decode('utf-8'))
    except (ValueError,UnicodeError): raise LocalAPIError('response_invalid_json') from None


class OwnedBonsaiBackend(LocalAPILabBackend):
    """One direct child with explicit lifecycle; no logs of user prompts."""
    def __init__(self, base, *, bridge=None):
        if os.name!='nt': raise RuntimeError('Profilo RC 0287: disponibile solo su Windows NVIDIA')
        self.process=None
        self.exe,self.model_path=verify_assets(base)
        self.bridge=Path(bridge).resolve(strict=True) if bridge is not None else None
        if getattr(sys,'frozen',False) and self.bridge is None:
            raise RuntimeError('RC: helper locale non incluso')
        admit(self.model_path)
        # Reuse the exact flags and budgets validated on the same runtime.
        cmd=[str(self.exe),'-m',str(self.model_path),*ARGS]
        env=native_env();env['PATH']=str(self.exe.parent)+os.pathsep+env.get('PATH','')
        self.process=subprocess.Popen(cmd,cwd=self.exe.parent,env=env,stdout=subprocess.DEVNULL,
            stderr=subprocess.DEVNULL,creationflags=NO_WINDOW)
        try:
            deadline=time.monotonic()+180
            while time.monotonic()<deadline:
                if self.process.poll() is not None: raise RuntimeError('RC: server locale terminato')
                observed=listeners(PORT)
                if observed and observed!={(self.process.pid,'127.0.0.1')}:
                    raise RuntimeError('RC: listener non appartenente al processo locale')
                if observed:
                    try:
                        if self._owned_transport(PORT,'GET','/health',None,5).get('status')=='ok': break
                    except LocalAPIError as exc:
                        if exc.code not in ('http_503','transport_error'): raise
                    except GenerationTimedOut: pass
                time.sleep(2)
            else: raise RuntimeError('RC: server locale non pronto')
            entries=self._owned_transport(PORT,'GET','/v1/models',None,5).get('data',[])
            if len(entries)!=1 or Path(entries[0]['id']).resolve()!=self.model_path.resolve():
                raise RuntimeError('RC: modello del server non corrispondente')
            super().__init__(LabConfig(PORT,entries[0]['id'],16384,1024,180,mtp_label='off',
                budget_mode='template',seed=272,temperature=1.0,schema_dialect='flat'),transport=self._owned_transport)
            self.preflight()
            self.inference_device='gpu'
        except BaseException:
            self.close();raise
        atexit.register(self.close)

    def _assert_owner(self):
        if self.process is None or self.process.poll() is not None or listeners(PORT)!={(self.process.pid,'127.0.0.1')}:
            raise LocalAPIError('owned_listener_changed')

    def _owned_transport(self,port,method,path,payload,timeout):
        if port!=PORT or (method,path) not in PATHS: raise LocalAPIError('endpoint_not_allowed')
        self._assert_owner()
        if self.bridge is None: data=request_json(port,method,path,payload,timeout)
        else: data=frozen_transport(self.bridge,port,method,path,payload,timeout)
        self._assert_owner()
        return data

    def model_entries(self):
        return [{'id':m,'label':'Bonsai 2.5 27B (MTP OFF)','source':'API locale gestita'} for m in self.list_models()]

    def selected_runtime(self, model=None):
        return 'Bonsai API locale (MTP OFF)'

    def generation_blocker(self, model=None):
        if self.tainted or not self.ready or self.process is None or self.process.poll() is not None:
            return 'Sessione Bonsai locale non disponibile: riavvia l’applicazione.'
        return None

    def close(self):
        # Never terminate by executable name or by PID obtained from a listener.
        proc=self.process
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(timeout=10)
        self.process=None
        self.ready=False


def create_backend(app_root):
    root=Path(app_root)
    # The explicit RC profile is the opt-in. Assets may be supplied by an
    # existing local Bonsai installation; no copying or automatic download.
    base=os.environ.get('SLR_RC_BONSAI_BASE')
    if not base:
        base=str(Path(os.environ.get('LOCALAPPDATA',''))/'PrivateAI'/'Bonsai-demo')
    bridge=root/'bridge'/'SLR-Loopback.exe' if getattr(sys,'frozen',False) else None
    return OwnedBonsaiBackend(base,bridge=bridge)
