"""Paired end-to-end development pilot with frozen RC retrieval and real Bonsai.
No user corpus or downloads. Gold is used only for diagnostics, never retrieval.
BM25 diagnostic preparation is explicitly NOT the deployed E5/RC comparison.
"""
import argparse
import gc
import hashlib
import json
import os
import random
import time
from dataclasses import asdict
from pathlib import Path
from threading import Event

from src.evidence_verifier import ABSTAIN
from src.rag_generation_004 import STRATEGIES as ORIGINAL_STRATEGIES, prompt_for
from src.rag_engine import RAGEngine
from src.rag_provenance_003 import assess_provenance
from src.rc_generation_0287 import answer as rc_answer
from src.release_profile_0270 import activate
from src.pdf_indexer import FileIndexer
from src.sqlite_utils import configure_database_security
from tools.mega_fixture_0272 import write_doc
from tools.pilot_rag_004 import Capture, digest, make_engine, write_json, append_json

ROOT=Path(__file__).resolve().parents[1]
FIXTURE=ROOT/'benchmarks/rag005_pilot.json'
GOLD=ROOT/'benchmarks/rag005_gold.json'
STRATEGIES=(*ORIGINAL_STRATEGIES,'concise_scoped')
PINNED={'fixture_sha256':'e046b8aca648687e119b9c4d1a189dec11459e8db559990e1fc85ce1c8c8b6ba',
        'gold_sha256':'96ec54c50640efb22da6a97a2014a3533c447e06e79191255472393c7001ea9e'}


def file_hash(path):
    with Path(path).open('rb') as f:
        h=hashlib.sha256()
        for block in iter(lambda:f.read(1024*1024),b''):h.update(block)
    return h.hexdigest()


class BudgetOnly:
    context_size=16384
    max_tokens=1024
    def generate(self,*a,**kw):raise RuntimeError('Unexpected LLM call during retrieval')
    generate_stream=generate


class AuditedEngine(RAGEngine):
    """Instrument actual retrieval calls without changing arguments or results."""
    def _retrieve_impl(self,query,**kw):
        hits=super()._retrieve_impl(query,**kw)
        self.pilot_trace.append(dict(purpose=kw.get('purpose'),limit=kw.get('limit'),
                                    mode=self.last_retrieval_mode,warning=self.last_retrieval_warning,
                                    ids=[h['id'] for h in hits]))
        return hits


def match_text(text):
    return ' '.join(text.replace('’',"'").casefold().split())


def coverage(gold, indexed, hits, passages):
    """Literal coverage diagnostic only: not semantic support or accuracy."""
    def covered(e,rows,*,visible=False):
        return any(Path(row.get('source_file',row.get('source',''))).name==e['source']
                   and match_text(e['passage']) in match_text(row['text'])
                   and (not visible or row.get('verified',False)) for row in rows)
    return [dict(e,indexed=covered(e,indexed),retrieved=covered(e,hits),visible_verified=covered(e,passages,visible=True))
            for e in gold['required_evidence']]


def prepare(out, fixture, gold, limit, *, embedding=None, event=None, report=None):
    if report is None:report={}
    event=event or Event()
    docs=out/'synthetic_documents';docs.mkdir()
    db=out/'synthetic.db'
    # Synthetic-only DB, isolated from user's DB and secret. No modification of production schema.
    configure_database_security('none')
    activate('rag_quality_005')
    start=time.monotonic()
    manifest={}
    for name,blocks in sorted(fixture['documents'].items()):
        if Path(name).name!=name or Path(name).suffix not in ('.txt','.pdf','.docx'):
            raise ValueError('Unsafe fixture filename')
        write_doc(docs/name,blocks)
        manifest[name]=file_hash(docs/name)
    write_json(out/'document_hashes.json',manifest)
    indexer=FileIndexer(str(db),root_dir=docs);indexer.init_db()
    for i,name in enumerate(sorted(manifest),1):
        if event.is_set():raise KeyboardInterrupt
        indexer.index_file(docs/name)
        if i%16==0:print(f'Indexing {i}/{len(manifest)}',flush=True)
    engine=AuditedEngine(BudgetOnly(),db_path=str(db),embedding_backend=embedding,
                         semantic_min_score=0.35,source_root=docs,ranking_policy='neural_only',vague_hybrid_enabled=False)
    engine.pilot_trace=[]
    report.update(documents=len(manifest),chunks=len(engine.chunks),index_s=time.monotonic()-start,
                  structured_chunking=indexer.structured_chunking,retrieval_profile='release_retrieval_0286',
                  retrieval_embedding='E5 CPU' if embedding is not None else 'BM25 diagnostic only',
                  synthetic_plaintext_db=True)
    if embedding is not None:
        start=time.monotonic()
        engine.ensure_embeddings(cancel_event=event,progress=lambda done,total: print(f'Embedding {done}/{total}',flush=True))
        if not engine._embeddings_synced:raise RuntimeError('Embedding sync incomplete')
        report.update(embedding_s=time.monotonic()-start,embedding_identity=embedding.identity)
    cases=[]
    for case in fixture['cases'][:limit]:
        q=case['question']; engine.pilot_trace=[]; start=time.monotonic()
        hits=engine.retrieve(q,cancel_event=event)
        elapsed=time.monotonic()-start
        context=engine.build_context(hits,question=q)
        passages=json.loads(context); current=engine.build_prompt(context,q)
        prompts={s:prompt_for(s,context,q,current) for s in STRATEGIES}
        cov=coverage(gold[case['id']],engine.chunks,hits,passages)
        item=dict(case=case,hits=hits,context=passages,context_sha256=digest(context),prompts=prompts,
                  prompt_sha256={s:digest(p) for s,p in prompts.items()},coverage=cov,
                  retrieval_s=elapsed,retrieval_trace=engine.pilot_trace.copy())
        append_json(out/'retrieval.jsonl',item)
        cases.append((case,hits,context,prompts))
        if embedding is not None and any('fallback' in t['mode'].casefold() or 'embedding non disponibile' in t['warning'].casefold() for t in item['retrieval_trace']):
            raise RuntimeError('Unexpected embedding fallback; do not score as E5 pilot')
    records=[json.loads(line) for line in (out/'retrieval.jsonl').read_text(encoding='utf-8').splitlines()]
    write_json(out/'contexts.json',records)
    allcov=[x for r in records for x in r['coverage']]
    report.update(coverage={k:sum(x[k] for x in allcov) for k in ('indexed','retrieved','visible_verified')},
                  required_evidence=len(allcov),positive_cases=sum(bool(r['coverage']) for r in records),
                  fully_covered_positive_cases=sum(bool(r['coverage']) and all(x['visible_verified'] for x in r['coverage']) for r in records),
                  prepared_cases=len(records),empty_contexts=sum(not r['context'] for r in records))
    return docs,cases


def execute_case(backend,docs,case,chunks,context,prompts,strategy,event):
    capture=Capture(backend);e=make_engine(capture,docs);e.rag_quality_005=True;e.rag_generation_004=strategy
    e.build_context=lambda *_a,**_kw:context
    start=time.monotonic()
    row=dict(id=case['id'],group=case['group'],strategy=strategy,status='error',
             context_sha256=digest(context),prompt_sha256=digest(prompts[strategy]))
    try:
        final,hits=rc_answer(e,case['question'],chunks,cancel_event=event)
        passages=json.loads(context)
        if not passages:
            if capture.calls!=0 or final!=ABSTAIN:raise RuntimeError('Empty-context protocol violation')
            row.update(status='no_context',final=final,baseline=ABSTAIN,returned_sources=[])
        else:
            if capture.calls!=1 or capture.prompt!=prompts[strategy]:raise RuntimeError('Paired protocol violation')
            decision,diag=assess_provenance(capture.raw,passages,chunks,e._resolve_source_path,question=case['question'],cancel_event=event)
            row.update(status='ok',final=final,baseline=capture.raw.strip() if decision.accepted else ABSTAIN,
                       returned_sources=[h['source_file'] for h in hits],candidate_decision=asdict(e.last_rag_quality_003),
                       candidate_provenance=e.last_rag_provenance_003,baseline_decision=asdict(decision),baseline_provenance=diag)
    except Exception as exc:
        row.update(error_type=type(exc).__name__,error_code=getattr(exc,'code',None),error=str(exc))
    finally:
        row.update(raw=capture.raw,calls=capture.calls,elapsed_s=time.monotonic()-start,
                   trace=dict(getattr(backend,'last_trace',{}) or {}) if capture.calls else {})
    return row


def review_packet(out,rows,cases,gold):
    contexts={c['id']:(c,json.loads(ctx)) for c,_,ctx,_ in cases}
    items=[];key={}
    for row in rows:
        c,ctx=contexts[row['id']]
        for view in ('raw','baseline','final'):
            text=row.get(view)
            if text is None:continue
            rid=digest(f"rag005-review-v1:{row['id']}:{row['strategy']}:{view}")[:16]
            key[rid]=dict(id=row['id'],strategy=row['strategy'],view=view,status=row['status'])
            items.append(dict(review_id=rid,case_id=c['id'],question=c['question'],context=ctx,expected=gold[c['id']],answer=text,
                              correct=None,complete=None,supported=None,citations_correct=None,appropriate_abstention=None,notes=''))
    random.Random(920051).shuffle(items)
    write_json(out/'review_blind.json',items);write_json(out/'review_key_KEEP_SEPARATE.json',key)


def main(argv=None):
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out',required=True,type=Path);p.add_argument('--assets',type=Path);p.add_argument('--e5',type=Path)
    p.add_argument('--device',choices=('cpu','gpu'),default='cpu');p.add_argument('--allow-gpu',action='store_true')
    p.add_argument('--cases',type=int,choices=(8,16),default=8);p.add_argument('--prepare-only',action='store_true');p.add_argument('--bm25-diagnostic',action='store_true')
    a=p.parse_args(argv)
    if a.device=='gpu' and not a.allow_gpu:p.error('GPU requires explicit coordination')
    if a.bm25_diagnostic and not a.prepare_only:p.error('BM25 diagnostic must be preparation only')
    if not a.bm25_diagnostic and a.e5 is None:p.error('Actual RC requires verified local multilingual-e5-small')
    if not a.prepare_only and a.assets is None:p.error('Verified Bonsai assets required')
    out=a.out.resolve();out.mkdir(parents=True,exist_ok=False)
    report=dict(scope='synthetic development E2E, not qualification',complete=False,real_inference=False,
                requested_device=a.device,requested_cases=a.cases,planned_generations=a.cases*len(STRATEGIES),
                fixture_sha256=file_hash(FIXTURE),gold_sha256=file_hash(GOLD),strategies=list(STRATEGIES),
                validation_profiles=['RAG-003','RAG-005 notice'],prepare_only=a.prepare_only,bm25_diagnostic=a.bm25_diagnostic)
    backend=None;rows=[];cases=[];gold={};event=Event();exit_code=2
    try:
        if any(report[k]!=v for k,v in PINNED.items()):raise ValueError('Fixture/gold pin mismatch')
        fixture=json.loads(FIXTURE.read_text(encoding='utf-8'));gold=json.loads(GOLD.read_text(encoding='utf-8'))
        if set(gold)!={c['id'] for c in fixture['cases']}:raise ValueError('Gold mismatch')
        activate('rag_quality_005')
        embedding=None
        if not a.bm25_diagnostic:
            from src.backend_factory import create_embedding_backend
            path=a.e5.resolve(strict=True);os.environ['SLR_RC_E5_PATH']=str(path)
            embedding=create_embedding_backend();embedding._resolve()
            write_json(out/'e5_file_hashes.json',{str(f.relative_to(path)).replace('\\','/'):file_hash(f) for f in sorted(path.rglob('*')) if f.is_file()})
        docs,cases=prepare(out,fixture,gold,a.cases,embedding=embedding,event=event,report=report)
        del embedding;gc.collect()
        if a.prepare_only:report['prepared']=True;exit_code=0
        else:
            if os.name!='nt':raise RuntimeError('Managed Bonsai pilot requires Windows x64')
            from src.owned_bonsai_0287 import create_backend
            from src.rc_bonsai_pin_0287 import PIN
            report['model_pin']=PIN['model'];os.environ['SLR_RC_BONSAI_BASE']=str(a.assets.resolve(strict=True))
            start=time.monotonic();backend=create_backend(ROOT,mode=a.device,cancel_event=event)
            report.update(startup_s=time.monotonic()-start,device=backend.last_device,context_size=backend.context_size,
                          max_tokens=backend.max_tokens,seed=backend.config.seed,temperature=backend.config.temperature)
            if (backend.context_size,backend.max_tokens)!=(16384,1024):raise RuntimeError('Unexpected managed backend budget')
            rng=random.Random(92005)
            for case,chunks,ctx,prompts in cases:
                order=list(STRATEGIES);rng.shuffle(order)
                for strategy in order:
                    print(f"{len(rows)+1}/{report['planned_generations']} {case['id']} {strategy}",flush=True)
                    row=execute_case(backend,docs,case,chunks,ctx,prompts,strategy,event);rows.append(row);append_json(out/'generations.jsonl',row)
            report['complete']=len(rows)==report['planned_generations'] and all(r['status'] in ('ok','no_context') for r in rows)
            try:report['runtime_metrics']=backend.runtime_metrics()
            except Exception as exc:report['metrics_error']=str(exc)
            exit_code=0 if report['complete'] else 2
    except KeyboardInterrupt:
        event.set();report['error']='Interrupted'
    except Exception as exc:
        report.update(error_type=type(exc).__name__,error=str(exc),error_code=getattr(exc,'code',None))
    finally:
        if backend is not None:
            try:
                from src.owned_bonsai_0287 import PORT,listeners
                backend.close();report['owned_server_closed']=not listeners(PORT)
                if not report['owned_server_closed']:exit_code=2
            except Exception as exc:report['cleanup_error']=str(exc);exit_code=2
        report.update(completed_rows=len(rows),successful_rows=sum(r['status']=='ok' for r in rows),
                      no_context_rows=sum(r['status']=='no_context' for r in rows),generation_calls=sum(r['calls'] for r in rows),
                      real_inference=any(r['raw'] is not None for r in rows),semantic_scores='pending review')
        write_json(out/'report.json',report)
        if rows:review_packet(out,rows,cases,gold)
    return exit_code

if __name__=='__main__':raise SystemExit(main())
