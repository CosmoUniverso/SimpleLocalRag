"""Independent qualification harness, external to frozen engine. No inference without merge receipt.
prepare validates sealed inputs only. run requires a clean original-history Git checkout, explicit authorization,
and the immutable pins supplied by the merge audit. No gold is loaded by the runner.
"""
from dataclasses import asdict
import argparse, hashlib, json, os, random, re, subprocess, sys, time, traceback
from pathlib import Path
from threading import Event

BASE='9681177ac6d629b8c477a6389d4ac83206af8cc3'
ARMS={'legacy':'legacy','stable':'release_rc_0287','rag007':'rag_quality_007'}
GROUPS={'direct','medium','vague','negative'}
PROTOCOL=Path(__file__).with_name('protocol.json')

def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()
def has_text(value): return isinstance(value,str) and bool(value.strip())

# Same run identity required by runner and independent evaluator.
RECEIPT_PARITY=('merged_commit','hardware_commit','merged_manifest_sha256','pins_sha256','dataset_sha256','gold_sha256','device','e5_files','protocol_sha256','transport_sha256','public_archive_sha256','harness_manifest_sha256')
RUNTIME_PARITY=('device','actual_device','seed','temperature','context_size','max_tokens','model_pin','e5_files','runtime_pin','backend_config')

def parent_parity(report, prior):
    for key in RECEIPT_PARITY:
        if report['receipt'].get(key)!=prior['receipt'].get(key):raise ValueError('Diagnostic receipt differs: '+key)
    for key in RUNTIME_PARITY:
        if report.get(key)!=prior.get(key):raise ValueError('Diagnostic runtime differs: '+key)

def digest(s): return hashlib.sha256(s.encode('utf-8')).hexdigest()
def load(p): return json.loads(p.read_text(encoding='utf-8-sig'))
def write(p,x): p.write_text(json.dumps(x,ensure_ascii=False,indent=2,default=str),encoding='utf-8')
def append(p,x):
    with p.open('a',encoding='utf-8') as f: f.write(json.dumps(x,ensure_ascii=False,default=str)+'\n')
def read_rows(p): return [json.loads(x) for x in p.read_text(encoding='utf-8').splitlines()]
def safe(root,n):
    if not isinstance(n,str) or not n or '\\' in n or ':' in n or any(x in ('','.','..') for x in n.split('/')): raise ValueError(f'Unsafe path: {n}')
    p=root/n
    if not p.resolve().is_relative_to(root.resolve()) or any(x.is_symlink() for x in (p,*p.parents) if x!=root and x.is_relative_to(root)): raise ValueError(f'Unsafe path: {n}')
    return p

def sealed(bundle):
    if bundle.is_symlink() or not bundle.is_dir():raise ValueError('Invalid bundle root')
    if {p.name for p in bundle.iterdir()}-{'input.json','documents','questions.original.json','transport.json'}:raise ValueError('Unexpected public bundle member')
    if any(p.is_symlink() for p in bundle.iterdir()):raise ValueError('Symlink in public bundle')
    p=bundle/'input.json'; m=load(p)
    if set(m)!={'dataset_id','split','provenance','documents','questions'} or m['split']!='qualification' or not m['provenance'] or not m['dataset_id']: raise ValueError('Invalid input metadata')
    if not isinstance(m['documents'],dict) or not m['documents']: raise ValueError('Missing corpus')
    root=bundle/'documents'
    if root.is_symlink() or not root.is_dir(): raise ValueError('Invalid corpus root')
    seen=set()
    for n,h in m['documents'].items():
        file=safe(root,n)
        if file.suffix.lower() not in ('.txt','.pdf','.docx') or not file.is_file() or sha(file)!=h: raise ValueError(f'Invalid document: {n}')
        # Context uses basename; avoid collisions that would make review ambiguous.
        if file.name.casefold() in seen: raise ValueError('Duplicate document basename')
        seen.add(file.name.casefold())
    actual={x.relative_to(root).as_posix() for x in root.rglob('*') if x.is_file()}
    if actual!=set(m['documents']): raise ValueError('Unlisted/missing documents')
    ids=set()
    if not isinstance(m['questions'],list) or not m['questions']: raise ValueError('Missing questions')
    for q in m['questions']:
        if set(q)!={'id','question'} or not isinstance(q['id'],str) or not q['id'] or q['id'] in ids or not isinstance(q['question'],str) or not q['question'].strip(): raise ValueError('Invalid question')
        ids.add(q['id'])
    h=sha(p)
    t=bundle/'transport.json'
    if t.exists():
        tr=load(t); original=bundle/'questions.original.json'
        if tr['input_sha256']!=h or sha(original)!=tr['source_questions_sha256'] or load(original)!=m['questions'] or tr['question_order']!=[q['id'] for q in m['questions']]: raise ValueError('Transport question mismatch')
        if tr['document_map']!={f'corpus/{n}':{'path':f'documents/{n}','sha256':v} for n,v in m['documents'].items()}: raise ValueError('Transport corpus mismatch')
    return m,h

def bundle_seal(bundle):
    t=bundle/'transport.json'
    return sha(t) if t.is_file() else None

def stage_plan(m, stage, parent=None, plan=None):
    ids=[q['id'] for q in m['questions']]
    if stage=='e2e': return ids
    if not parent or not plan: raise ValueError('Fixed phase requires frozen E2E and diagnostic plan')
    r=load(parent/'report.json'); p=load(plan)
    if not r.get('complete') or r.get('stage')!='e2e' or p.get('parent_rows_sha256')!=sha(parent/'rows.jsonl') or p.get('parent_report_sha256')!=sha(parent/'report.json') or p.get('protocol_sha256')!=sha(PROTOCOL): raise ValueError('Diagnostic parent/plan mismatch')
    parent_rows=read_rows(parent/'rows.jsonl')
    expected={(i,'e2e',a) for i in ids for a in ARMS}
    actual={(row['id'],row['mode'],row['arm']) for row in parent_rows}
    if r.get('selected_ids')!=ids or r.get('planned')!=len(expected) or r.get('rows')!=len(expected) or len(parent_rows)!=len(expected) or actual!=expected:raise ValueError('Incomplete/duplicate E2E parent inventory')
    selected=p.get('ids'); cap=load(PROTOCOL)['fixed_cap_questions']
    if not isinstance(selected,list) or not selected or len(selected)>cap or len(set(selected))!=len(selected) or selected!=[i for i in ids if i in selected]: raise ValueError('Invalid diagnostic selection')
    if set(p)!={'ids','parent_rows_sha256','parent_report_sha256','protocol_sha256','review_sha256'}:raise ValueError('Unexpected diagnostic metadata')
    return selected

def observed_context(contexts,prompt):
    if not isinstance(prompt,str): return None
    # Both frozen RC and concise templates embed the JSON verbatim. No guess if ambiguous.
    candidates={c for c in contexts if isinstance(c,str) and c and ('\n'+c+'\n\nDOMANDA_UTENTE:\n') in prompt}
    return next(iter(candidates)) if len(candidates)==1 else None

def git(root,*args): return subprocess.check_output(['git','-C',str(root),*args],text=True,stderr=subprocess.STDOUT).strip()
def authorize(root,receipt,pins,input_hash,device,bundle,stage,plan=None,public_archive=None):
    r=load(receipt); audit=load(pins)
    if audit.get('scope')!='verified original-history integration' or audit.get('merged_commit')!=r.get('merged_commit') or audit.get('hardware_commit')!=r.get('hardware_commit') or r.get('pins_sha256')!=sha(pins): raise ValueError('Archived simulation pins forbidden; require final integration audit')
    harness_sha=sha(PROTOCOL.with_name('SHA256SUMS.txt'))
    if r.get('harness_manifest_sha256')!=harness_sha or audit.get('qa_harness_manifest_sha256')!=harness_sha or audit.get('qa_protocol_sha256')!=sha(PROTOCOL):raise ValueError('Harness seal mismatch')
    for line in PROTOCOL.with_name('SHA256SUMS.txt').read_text(encoding='utf-8').splitlines():
        h,n=line.split('  ',1)
        if sha(safe(PROTOCOL.parent,n))!=h:raise ValueError('Harness file mismatch: '+n)
    if r.get('protocol_sha256')!=sha(PROTOCOL) or r.get('transport_sha256')!=bundle_seal(bundle) or r.get('stage')!=stage or r.get('diagnostic_plan_sha256')!=(sha(plan) if plan else None): raise ValueError('Protocol/transport/phase not authorized')
    if load(bundle/'input.json')['dataset_id']=='SLR-QA-0001':
        from transport import QA_SHA, QA_GOLD_SHA, verify_public_archive
        if load(bundle/'transport.json')['archive_sha256']!=QA_SHA or r.get('public_archive_sha256')!=QA_SHA or r.get('gold_sha256')!=QA_GOLD_SHA: raise ValueError('QA seals mismatch')
        if public_archive is None:raise ValueError('Original public archive required')
        verify_public_archive(public_archive,bundle)
    if (root/'RAG_REVISION').read_text(encoding='utf-8').strip() != 'RAG-007': raise ValueError('Frozen RAG-007 candidate required')
    if not re.fullmatch('[a-f0-9]{64}',r.get('gold_sha256','')): raise ValueError('Gold seal required, without revealing gold')
    if r.get('authorized') is not True or r.get('dataset_sha256')!=input_hash or r.get('device')!=device or r.get('windows_gate_passed') is not True: raise ValueError('Missing explicit post-merge approval or Windows gate')
    for field in ('hardware_commit','merged_commit'):
        if not re.fullmatch('[a-f0-9]{40}',r.get(field,'')): raise ValueError('Invalid original-history commit')
    if git(root,'rev-parse','HEAD')!=r['merged_commit'] or git(root,'status','--porcelain'): raise ValueError('Not a clean authorized checkout')
    for commit in (BASE,r['hardware_commit']): subprocess.run(['git','-C',str(root),'merge-base','--is-ancestor',commit,r['merged_commit']],check=True)
    if r['hardware_commit']==BASE: raise ValueError('Hardware branch not integrated')
    if sha(root/'SOURCE_MANIFEST.sha256')!=r.get('merged_manifest_sha256'): raise ValueError('Manifest not authorized')
    subprocess.run([sys.executable,str(root/'tools/verify_source_manifest.py'),'--root',str(root)],check=True)
    manifest_pins={n:h for h,n in (line.split('  ',1) for line in (root/'SOURCE_MANIFEST.sha256').read_text(encoding='utf-8').splitlines())}
    if any(audit['merged_file_pins'].get(n)!=h for n,h in manifest_pins.items()):raise ValueError('Incomplete final integration pins')
    # Compare actual original-history blobs, independent of worktree newline conversion.
    protected=('src/owned_bonsai_0287.py','src/windows_tcp_listeners.py','tests/test_windows_tcp_listeners.py','tests/test_bonsai_hardware_091.py')
    for n in protected:
        if git(root,'rev-parse',r['hardware_commit']+':'+n)!=git(root,'rev-parse',r['merged_commit']+':'+n):raise ValueError('Hardware ownership optimization changed: '+n)
    for n,h in audit['merged_file_pins'].items():
        if sha(safe(root,n))!=h: raise ValueError('Frozen pin mismatch: '+n)
    # Reject local configuration/database; never touch a user installation.
    for n in ('settings.json','knowledge.db','selected_model.txt','selected_folder.txt'):
        if (root/n).exists(): raise ValueError('Use a clean dedicated checkout, not a user installation')
    return r

class Capture:
    context_size=16384;max_tokens=1024
    def __init__(self): self.backend=None;self.reset()
    def reset(self): self.calls=0;self.actual_calls=0;self.raw=None;self.prompt=None;self.trace={};self.model=None;self.replay=None;self.reused=False;self.violation=False;self.require_reuse=False;self.dispatch_blocked=None;self.expected_context=None
    def generate(self,prompt,model=None): return self.generate_stream(prompt,model)
    def generate_stream(self,prompt,model=None,**kw):
        if self.backend is None: raise RuntimeError('No inference allowed during preparation')
        if self.calls:
            self.violation=True;raise RuntimeError('Second generation forbidden')
        self.calls+=1;self.prompt=prompt;self.model=model
        if self.replay and self.replay.get('prompt')==prompt and self.replay.get('model')==model:
            if self.replay.get('status')!='ok' or not has_text(self.replay.get('raw')):
                self.dispatch_blocked='identical_failed_parent';raise RuntimeError('Identical failed E2E generation not retried')
            if self.expected_context is not None and self.replay.get('visible_context')!=self.expected_context:
                self.dispatch_blocked='unconfirmed_parent_context';raise RuntimeError('Replay context not confirmed')
            self.raw=self.replay['raw'];self.reused=True;return self.raw
        if self.require_reuse:
            self.dispatch_blocked='stable_prompt_mismatch';raise RuntimeError("Stable fixed prompt differs from recorded E2E prompt; no redundant call")
        self.actual_calls+=1
        try:
            self.raw=self.backend.generate_stream(prompt,model,**kw)
            if not has_text(self.raw):raise RuntimeError('Empty generation output')
            return self.raw
        finally:self.trace=dict(getattr(self.backend,'last_trace',{}) or {})

def run(a,m,input_hash,receipt):
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    root=a.source.resolve();docs=(a.bundle/'documents').resolve();event=Event();backend=None;rows=[];engines={};caps={};prepared={}
    ids=stage_plan(m,a.stage,a.parent_run,a.plan); qs=[q for q in m['questions'] if q['id'] in ids]; parent_rows={}
    if a.stage=='fixed':
        from review import validated_run
        _,pr,_,_=validated_run(a.bundle,a.parent_run); parent_receipt=pr['receipt']
        for k in RECEIPT_PARITY:
            if receipt.get(k)!=parent_receipt.get(k):raise ValueError('Diagnostic configuration differs: '+k)
        if pr.get('input_sha256')!=input_hash or pr.get('transport_sha256')!=bundle_seal(a.bundle):raise ValueError('Diagnostic parent input mismatch')
        parent_rows={(r['id'],r['arm']):r for r in read_rows(a.parent_run/'rows.jsonl')}
        if set(parent_rows)!={(q['id'],arm) for q in m['questions'] for arm in ARMS}:raise ValueError('Incomplete E2E parent')
    report=dict(stage=a.stage,selected_ids=ids,protocol_sha256=sha(PROTOCOL),transport_sha256=bundle_seal(a.bundle),parent_rows_sha256=sha(a.parent_run/'rows.jsonl') if a.parent_run else None,scope='independent qualification, shared managed backend',input_sha256=input_hash,dataset_id=m['dataset_id'],receipt=receipt,device=a.device,complete=False,planned=len(qs)*len(ARMS),preparation={},real_inference=False)
    try:
        # Separate profile engines and DBs. Profile flags read at construction; activate again before each operation.
        sys.path.insert(0,str(root))
        from src.release_profile_0270 import activate
        from src.sqlite_utils import configure_database_security
        from src.rag_engine import RAGEngine
        from src.pdf_indexer import FileIndexer
        from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
        from src.rc_generation_0287 import answer as rc_answer
        from src.owned_bonsai_0287 import create_backend, listeners, PORT
        from src.evidence_verifier import ABSTAIN
        from src.rc_bonsai_pin_0287 import PIN
        class AuditedEngine(RAGEngine):
            def _retrieve_impl(self,query,**kw):
                hits=super()._retrieve_impl(query,**kw)
                self.audit_trace.append(dict(purpose=kw.get('purpose'),limit=kw.get('limit'),mode=self.last_retrieval_mode,warning=self.last_retrieval_warning,ids=[h['id'] for h in hits]))
                return hits
        def fallback(trace):
            return any('fallback' in x['mode'].casefold() or 'embedding non disponibile' in x['warning'].casefold() for x in trace)
        # All arms share E5 CPU and same managed model for controlled engine comparison.
        # Legacy native historical backend/transport is NOT reproduced.
        configure_database_security('none') # isolated synthetic/public qualification DB only; never use private docs
        model=a.e5.resolve(strict=True)
        if model.name!='multilingual-e5-small': raise ValueError('E5 model mismatch')
        report['e5_files']={p.relative_to(model).as_posix():sha(p) for p in sorted(model.rglob('*')) if p.is_file()}
        if report['e5_files']!=receipt.get('e5_files'): raise ValueError('E5 hash mismatch')
        e5=LocalSentenceEmbeddingBackend(model.parent,model.name,device='cpu',batch_size=4,query_prefix='query: ',document_prefix='passage: ');e5._resolve()
        report['model_pin']=PIN['model']
        # Legacy indexes independently; RC arms share no mutable DB to expose differences honestly.
        for arm,profile in ARMS.items():
            activate(profile); db=out/(arm+'.db');cap=Capture();caps[arm]=cap
            t=time.monotonic();ix=FileIndexer(str(db),root_dir=docs);ix.init_db()
            for n in sorted(m['documents']): ix.index_file(safe(docs,n))
            index_s=time.monotonic()-t
            eng=AuditedEngine(cap,db_path=str(db),embedding_backend=e5,semantic_min_score=.35,source_root=docs,ranking_policy='neural_only',vague_hybrid_enabled=False)
            t=time.monotonic();eng.ensure_embeddings(cancel_event=event)
            if not eng._embeddings_synced: raise RuntimeError('Embedding sync incomplete')
            report['preparation'][arm]=dict(index_s=index_s,embedding_s=time.monotonic()-t,chunks=len(eng.chunks),indexed_sources=len({c['source_file'] for c in eng.chunks}),structured_chunking=ix.structured_chunking,top_k=eng.top_k)
            indexed_sources={str(c['source_file']).replace('\\','/') for c in eng.chunks}
            report['preparation'][arm]['missing_sources']=sorted(set(m['documents'])-indexed_sources)
            report['preparation'][arm]['unexpected_sources']=sorted(indexed_sources-set(m['documents']))
            if indexed_sources!=set(m['documents']):raise ValueError('Incomplete corpus indexing: '+arm)
            eng.audit_trace=[];engines[arm]=eng
            for chunk in eng.chunks:append(out/f'index_{arm}.jsonl',chunk)
        # Fixed stage uses only the actual Stable E2E context, never a new retrieval.
        if a.stage=='fixed':
            for q in qs:
                prior=parent_rows[(q['id'],'stable')];ctx=prior.get('visible_context'); searches=prior.get('retrieval',[])
                if prior['status']!='ok' or not ctx or not json.loads(ctx) or len(searches)!=1: raise ValueError('No unambiguous Stable E2E context')
                hits=searches[0]['hits'];prepared[q['id']]=(hits,ctx)
                append(out/'fixed_contexts.jsonl',dict(id=q['id'],hits=hits,context=ctx,context_sha256=digest(ctx),origin='stable E2E',parent_prompt_sha256=prior['prompt_sha256']))
        # Only here can a real backend start, after original Git and hardware gate checks.
        os.environ['SLR_RC_BONSAI_BASE']=str(a.assets.resolve(strict=True));activate(ARMS['stable']);t=time.monotonic();backend=create_backend(root,mode=a.device,cancel_event=event)
        report['backend_config']=asdict(backend.config)
        report['runtime_pin']={x.name:sha(x) for x in sorted(backend.exe.parent.iterdir()) if x.is_file() and x.suffix.lower() in ('.exe','.dll')}
        report.update(startup_s=time.monotonic()-t,actual_device=backend.last_device,seed=backend.config.seed,temperature=backend.config.temperature,context_size=backend.context_size,max_tokens=backend.max_tokens)
        if (backend.context_size,backend.max_tokens)!=(16384,1024) or backend.last_device!=({'cpu':'CPU / RAM','gpu':'GPU NVIDIA'}[a.device]): raise RuntimeError('Unexpected device or budget')
        if a.stage=='fixed':
            for k in RUNTIME_PARITY:
                if report[k]!=pr.get(k):raise ValueError('Diagnostic runtime differs: '+k)
        for arm,cap in caps.items():cap.backend=backend;engines[arm].set_model(backend.config.model_id)
        rng=random.Random(6000294)
        for q in qs:
            order=[(a.stage,arm) for arm in ARMS];rng.shuffle(order)
            for mode,arm in order:
                activate(ARMS[arm]);eng=engines[arm];cap=caps[arm];cap.reset();eng.audit_trace=[];t=time.monotonic();contexts=[];retrieval=[];returned=[]
                row=dict(id=q['id'],mode=mode,arm=arm,status='error')
                if mode=='fixed':
                    cap.replay=parent_rows[(q['id'],arm)];cap.require_reuse=arm=='stable';cap.expected_context=prepared[q['id']][1]
                native_context=eng.build_context;native_retrieve=eng.retrieve
                def traced_context(*args,**kw):
                    ctx=native_context(*args,**kw);contexts.append(ctx);return ctx
                def traced_retrieve(*args,**kw):
                    start=time.monotonic();hits=native_retrieve(*args,**kw);retrieval.append(dict(hits=hits,seconds=time.monotonic()-start,mode=eng.last_retrieval_mode,warning=eng.last_retrieval_warning));return hits
                try:
                    if mode=='fixed':
                        hits,ctx=prepared[q['id']];contexts.append(ctx)
                        eng.build_context=lambda *_a,**_kw:ctx
                        if arm=='legacy': # direct historical prompt, not native Legacy admission/retrieval
                            final=cap.generate(eng.build_prompt(ctx,q['question']),eng.model) if json.loads(ctx) else ABSTAIN;returned=hits if json.loads(ctx) else []
                        else:final,returned=rc_answer(eng,q['question'],hits,cancel_event=event)
                    else:
                        eng.build_context=traced_context;eng.retrieve=traced_retrieve
                        final,returned=eng.answer_stream(q['question'],lambda _:None,event)
                        if fallback(eng.audit_trace):raise RuntimeError('Embedding fallback')
                    if cap.violation:raise RuntimeError('Second generation attempted')
                    if not has_text(final):raise RuntimeError('Empty final output')
                    if mode=='fixed' and arm=='stable' and not cap.reused:raise RuntimeError('Stable fixed replay unavailable')
                    row.update(status='ok',final=final,returned_sources=returned,validator_reason=getattr(eng,'last_hybrid_0266',None) if arm!='legacy' else None)
                except Exception as exc:row.update(error_type=type(exc).__name__,error=str(exc),error_code=getattr(exc,'code',None))
                finally:
                    eng.build_context=native_context;eng.retrieve=native_retrieve
                    visible=observed_context(contexts,cap.prompt) if has_text(cap.raw) else None
                    row.update(visible_context=visible,visible_context_sha256=digest(visible) if visible is not None else None,actual_calls=cap.actual_calls,dispatch_blocked=cap.dispatch_blocked,reused_e2e_raw=cap.reused,model=cap.model,calls=cap.calls,raw=cap.raw,prompt=cap.prompt,prompt_sha256=digest(cap.prompt) if cap.prompt is not None else None,contexts=contexts,context_sha256=[digest(x) for x in contexts],retrieval=retrieval,internal_retrieval_trace=eng.audit_trace,elapsed_s=time.monotonic()-t,trace=cap.trace)
                    rows.append(row);append(out/'rows.jsonl',row)
        report['runtime_metrics']=backend.runtime_metrics();report['complete']=len(rows)==report['planned'];report['runtime_errors']=sum(r['status']!='ok' for r in rows)
    except BaseException as exc:
        event.set();report.update(error_type=type(exc).__name__,error=str(exc),traceback=traceback.format_exc())
    finally:
        if backend is not None:
            try:backend.close();report['owned_server_closed']=not listeners(PORT)
            except Exception as exc:report['cleanup_error']=str(exc);report['complete']=False
            if not report.get('owned_server_closed'):report['complete']=False
        try:report['input_unchanged']=sealed(a.bundle)[1]==input_hash and bundle_seal(a.bundle)==report['transport_sha256']
        except Exception:report['input_unchanged']=False
        if a.public_archive is not None:
            try:report['public_archive_unchanged']=sha(a.public_archive)==receipt.get('public_archive_sha256')
            except Exception:report['public_archive_unchanged']=False
            if not report['public_archive_unchanged']:report['complete']=False
        if not report['input_unchanged']:report['complete']=False
        try:
            report['source_unchanged']=git(root,'rev-parse','HEAD')==receipt['merged_commit'] and not git(root,'status','--porcelain') and sha(root/'SOURCE_MANIFEST.sha256')==receipt['merged_manifest_sha256']
            subprocess.run([sys.executable,str(root/'tools/verify_source_manifest.py'),'--root',str(root)],check=True)
            report['e5_unchanged']=report.get('e5_files')=={p.relative_to(a.e5.resolve()).as_posix():sha(p) for p in sorted(a.e5.resolve().rglob('*')) if p.is_file()}
        except Exception:report['source_unchanged']=False
        if not report.get('source_unchanged') or not report.get('e5_unchanged'):report['complete']=False
        report.update(rows=len(rows),generation_calls=sum(r['actual_calls'] for r in rows),logical_calls=sum(r['calls'] for r in rows),reused_e2e_rows=sum(r['reused_e2e_raw'] for r in rows),real_inference=any(r['actual_calls'] for r in rows),semantic_scores='pending independent review')
        write(out/'report.json',report)
    return 0 if report['complete'] and not report.get('runtime_errors') else 2

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('action',choices=['prepare','run']);p.add_argument('--bundle',required=True,type=Path);p.add_argument('--public-archive',type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--source',type=Path);p.add_argument('--receipt',type=Path);p.add_argument('--pins',type=Path);p.add_argument('--stage',choices=['e2e','fixed'],default='e2e');p.add_argument('--parent-run',type=Path);p.add_argument('--plan',type=Path);p.add_argument('--assets',type=Path);p.add_argument('--e5',type=Path);p.add_argument('--device',choices=['cpu','gpu'],default='cpu');p.add_argument('--allow-gpu',action='store_true');a=p.parse_args()
    m,h=sealed(a.bundle)
    if a.out.resolve().is_relative_to(a.bundle.resolve()) or (a.source and a.out.resolve().is_relative_to(a.source.resolve())) or (a.parent_run and a.out.resolve().is_relative_to(a.parent_run.resolve())):p.error('Output must be outside source and sealed dataset')
    if a.stage=='e2e' and (a.parent_run or a.plan):p.error('E2E must precede diagnostic plan')
    ids=stage_plan(m,a.stage,a.parent_run,a.plan)
    if a.action=='prepare':
        if a.public_archive is not None:
            from transport import verify_public_archive
            verify_public_archive(a.public_archive,a.bundle)
        a.out.mkdir(parents=True,exist_ok=False);write(a.out/'preflight.json',dict(input_sha256=h,documents=len(m['documents']),questions=len(ids),stage=a.stage,transport_sha256=bundle_seal(a.bundle),planned_rows=len(ids)*3,real_inference=False));return 0
    if os.name!='nt' or not all((a.source,a.receipt,a.assets,a.e5,a.pins)) or (a.device=='gpu' and not a.allow_gpu):p.error('Run requires Windows, original merged source, approved receipt, local assets, E5, and explicit GPU authorization if applicable')
    return run(a,m,h,authorize(a.source.resolve(),a.receipt,a.pins,h,a.device,a.bundle,a.stage,a.plan,a.public_archive))
if __name__=='__main__':raise SystemExit(main())
