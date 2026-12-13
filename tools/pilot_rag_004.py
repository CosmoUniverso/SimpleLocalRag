"""Fixed-context, paired, real local inference pilot. No user DB or network downloads."""
import argparse
import hashlib
import json
import os
import random
import time
from dataclasses import asdict
from pathlib import Path
from threading import Event

from src.rag_generation_004 import STRATEGIES, prompt_for
from src.rag_engine import RAGEngine
from src.rc_generation_0287 import answer as rc_answer

ROOT = Path(__file__).resolve().parents[1]
FIXTURE = ROOT / 'benchmarks/rag004_pilot.json'
GOLD = ROOT / 'benchmarks/rag004_gold.json'


def digest(value):
    return hashlib.sha256(value.encode('utf-8')).hexdigest()


def write_json(path, value):
    tmp = path.with_suffix(path.suffix + '.tmp')
    tmp.write_text(json.dumps(value, ensure_ascii=False, indent=2)+'\n', encoding='utf-8')
    tmp.replace(path)


def append_json(path, value):
    with path.open('a', encoding='utf-8') as f:
        f.write(json.dumps(value, ensure_ascii=False)+'\n')
        f.flush()
        os.fsync(f.fileno())


def make_engine(backend, root):
    # Use the actual context builder and RC generation route without opening a DB.
    e = object.__new__(RAGEngine)
    e.backend = backend
    e.model = None
    e.source_root = root.resolve()
    e.temporal_evidence_0250 = False
    e.rag_quality_003 = True
    e.rag_quality_002 = False
    e.rag_quality_001 = False
    return e


class Capture:
    def __init__(self, backend):
        self.backend = backend
        self.context_size = backend.context_size
        self.max_tokens = backend.max_tokens
        self.calls = 0
        self.prompt = None
        self.raw = None

    def generate_stream(self, prompt, model, *, cancel_event=None):
        self.calls += 1
        self.prompt = prompt
        self.raw = self.backend.generate_stream(prompt, model, cancel_event=cancel_event)
        return self.raw


def prepare(out, backend, fixture, limit):
    docs = out/'synthetic_documents'
    docs.mkdir()
    for name, text in fixture['documents'].items():
        if Path(name).name != name or not name.endswith('.txt'):
            raise ValueError('Invalid fixture filename')
        (docs/name).write_text(text, encoding='utf-8')
    e = make_engine(backend, docs)
    cases = []
    for case in fixture['cases'][:limit]:
        chunks = [dict(source_file=name, text=fixture['documents'][name], page_number=None, chunk_index=0)
                  for name in case['sources']]
        context = e.build_context(chunks, question=case['question'])
        passages = json.loads(context)
        if len(passages) != len(chunks) or any(not p['verified'] or p['text'] != c['text'] for p,c in zip(passages,chunks)):
            raise RuntimeError('Fixture context missing, truncated or unverified')
        current = e.build_prompt(context, case['question'])
        prompts = {s:prompt_for(s,context,case['question'],current) for s in STRATEGIES}
        cases.append((case,chunks,context,prompts))
    write_json(out/'contexts.json', [dict(case=c, context=json.loads(ctx), context_sha256=digest(ctx),
                                         prompts=ps, prompt_sha256={s:digest(p) for s,p in ps.items()}) for c,_,ctx,ps in cases])
    return docs, cases


def execute_case(backend, docs, case, chunks, context, prompts, strategy, event):
    capture = Capture(backend)
    e = make_engine(capture, docs)
    e.rag_generation_004 = strategy
    # Frozen identical JSON for every arm; original source validation stays real.
    e.build_context = lambda *_a, **_kw: context
    start = time.monotonic()
    row = dict(id=case['id'], group=case['group'], strategy=strategy,
               context_sha256=digest(context), prompt_sha256=digest(prompts[strategy]), status='error')
    try:
        final, hits = rc_answer(e, case['question'], chunks, cancel_event=event)
        if capture.calls != 1 or capture.prompt != prompts[strategy]:
            raise RuntimeError('Paired protocol violation')
        row.update(status='ok', final=final, returned_sources=[h['source_file'] for h in hits],
                   decision=asdict(e.last_rag_quality_003), provenance=e.last_rag_provenance_003)
    except Exception as exc:
        row.update(error_type=type(exc).__name__, error_code=getattr(exc,'code',None), error=str(exc))
    finally:
        row.update(raw=capture.raw, calls=capture.calls, elapsed_s=time.monotonic()-start,
                   trace=dict(getattr(backend,'last_trace',{}) or {}) if capture.calls else {})
    return row


def review_packet(out, rows, cases):
    # Rater receives raw/final views in random order without strategy labels or validator decisions.
    contexts = {c['id']: (c, json.loads(ctx)) for c,_,ctx,_ in cases}
    items, key = [], {}
    for row in rows:
        variants = [('raw',row.get('raw')),('validated',row.get('final'))]
        for view,text in variants:
            if text is None:
                continue
            c,ctx = contexts[row['id']]
            item_id = digest(f"rag004-review-v1:{row['id']}:{row['strategy']}:{view}")[:16]
            key[item_id] = dict(id=row['id'], strategy=row['strategy'], view=view, status=row['status'])
            items.append(dict(review_id=item_id, case_id=c['id'], question=c['question'], context=ctx, answer=text,
                              correct=None, complete=None, supported=None, citations_correct=None, appropriate_abstention=None, notes=''))
    random.Random(920041).shuffle(items)
    write_json(out/'review_blind.json',items)
    write_json(out/'review_key_KEEP_SEPARATE.json',key)


def main(argv=None):
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--out', required=True, type=Path)
    p.add_argument('--assets', type=Path, help='Root of verified Bonsai assets (bin/ and models/)')
    p.add_argument('--device', choices=('cpu','gpu'), default='cpu')
    p.add_argument('--allow-gpu', action='store_true', help='Only after coordinating with CPU/GPU branch')
    p.add_argument('--cases', type=int, choices=(8,16), default=8)
    p.add_argument('--prepare-only', action='store_true')
    a = p.parse_args(argv)
    if a.device == 'gpu' and not a.allow_gpu:
        p.error('GPU requires explicit --allow-gpu after coordination')
    out = a.out.resolve(); out.mkdir(parents=True, exist_ok=False)
    report = dict(scope='fixed-context generation pilot; not retrieval or qualification', complete=False,
                  requested_real_inference=not a.prepare_only, real_inference=False, requested_device=a.device, requested_cases=a.cases,
                  fixture_sha256=hashlib.sha256(FIXTURE.read_bytes()).hexdigest(),
                  gold_sha256=hashlib.sha256(GOLD.read_bytes()).hexdigest(),
                  seed_order=92004, planned_generations=a.cases*len(STRATEGIES))
    rows=[]; cases=[]; backend=None; event=Event(); exit_code=2
    try:
        from types import SimpleNamespace
        from src.rc_bonsai_pin_0287 import PIN
        report['model_pin']=PIN['model']
        fixture=json.loads(FIXTURE.read_text(encoding='utf-8'))
        # Freeze the contexts before native startup; budget mirrors managed backend.
        docs,cases=prepare(out,SimpleNamespace(context_size=16384,max_tokens=1024),fixture,a.cases)
        if a.prepare_only:
            report['prepared']=True; exit_code=0
        else:
            if os.name != 'nt':
                raise RuntimeError('Managed Bonsai pilot requires Windows x64')
            from src.owned_bonsai_0287 import create_backend
            if a.assets:
                os.environ['SLR_RC_BONSAI_BASE']=str(a.assets.resolve(strict=True))
            start=time.monotonic()
            backend=create_backend(ROOT,mode=a.device,cancel_event=event)
            report.update(startup_s=time.monotonic()-start,device=backend.last_device,
                          context_size=backend.context_size,max_tokens=backend.max_tokens,
                          seed=backend.config.seed,temperature=backend.config.temperature)
            if (backend.context_size,backend.max_tokens)!=(16384,1024):
                raise RuntimeError('Unexpected managed backend budget')
            rng=random.Random(92004)
            for case,chunks,context,prompts in cases:
                order=list(STRATEGIES); rng.shuffle(order)
                for strategy in order:
                    print(f"{len(rows)+1}/{report['planned_generations']} {case['id']} {strategy}",flush=True)
                    row=execute_case(backend,docs,case,chunks,context,prompts,strategy,event)
                    rows.append(row);append_json(out/'generations.jsonl',row)
            report['complete']=len(rows)==report['planned_generations'] and all(r['status']=='ok' for r in rows)
            try: report['runtime_metrics']=backend.runtime_metrics()
            except Exception as exc: report['metrics_error']=str(exc)
            exit_code=0 if report['complete'] else 2
    except KeyboardInterrupt:
        event.set();report['error']='Interrupted'
    except Exception as exc:
        report.update(error_type=type(exc).__name__,error=str(exc),error_code=getattr(exc,'code',None))
    finally:
        if backend is not None:
            try:
                from src.owned_bonsai_0287 import PORT, listeners
                backend.close();report['owned_server_closed']=not listeners(PORT)
            except Exception as exc:
                report['cleanup_error']=str(exc);exit_code=2
        report.update(completed_rows=len(rows),successful_rows=sum(r['status']=='ok' for r in rows),
                      generation_calls=sum(r['calls'] for r in rows),
                      real_inference=any(r['raw'] is not None for r in rows), semantic_scores='pending human review')
        write_json(out/'report.json',report)
        if rows: review_packet(out,rows,cases)
    return exit_code


if __name__=='__main__':
    raise SystemExit(main())
