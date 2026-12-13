"""Paired validation replay of actual raw outputs and authored challenges.
No generation or retrieval. Reopen original files, retain all decisions.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import random
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from zipfile import ZipFile

from src.rag_provenance_003 import assess_provenance
from tools.mega_fixture_0272 import make_corpus
from tools.replay_rag_002 import challenge
from tools.replay_rag_001 import compact
from tools.pilot_rag_004 import write_json, append_json

POLICIES={'003':None,'notice':'notice','literal':'literal','shared':'shared'}


def compare(row, passages, chunks, root, rng):
    arms=list(POLICIES);rng.shuffle(arms)
    results={}
    for arm in arms:
        start=perf_counter_ns()
        d, stats=assess_provenance(row['answer'],passages,chunks,lambda s:root/s,
                                   question=row['question'],scope_policy=POLICIES[arm])
        results[arm]=dict(asdict(d),accepted=d.accepted,elapsed_ns=perf_counter_ns()-start,**stats)
    return dict(row,results=results)


def chunks_for(passages):
    return [dict(source_file=p['source'], text=p['text'], page_number=p.get('page'),chunk_index=p.get('chunk')) for p in passages]


def pilot_rows(archive,root):
    root.mkdir()
    with ZipFile(archive) as z:
        names={Path(n.replace('\\','/')).name:n for n in z.namelist() if not n.endswith('/')}
        contexts=json.loads(z.read(names['contexts.json']))
        rows=[json.loads(line) for line in z.read(names['generations.jsonl']).splitlines()]
        for name,member in names.items():
            if name.endswith('.txt') and name not in {'console.txt','exit_code.txt','post_manifest.txt','pre_manifest.txt'}:
                (root/name).write_bytes(z.read(member))
    byid={r['case']['id']:r for r in contexts}
    for row in rows:
        c=byid[row['id']]; passages=c['context']
        if row['status']!='ok' or row['context_sha256']!=c['context_sha256']:
            raise ValueError('Pilot integrity mismatch')
        yield dict(id=row['id'],strategy=row['strategy'],label=c['case']['group'],question=c['case']['question'],answer=row['raw'],expected_reason=row['decision']['reason']),passages,chunks_for(passages)


def historic_rows(path,root):
    _,corpus_digest=make_corpus(root,10000)
    for line in path.read_text(encoding='utf-8').splitlines():
        r=json.loads(line);p=r['passages']
        if hashlib.sha256(compact(p)).hexdigest()!=r['context_sha256']:
            raise ValueError('Historical replay context mismatch')
        yield dict(id=r['id'],label=r['category'],question=r['question'],answer=r['answer'],expected_reason=r['results']['003']['reason'],corpus_digest=corpus_digest),p,chunks_for(p)


def old_challenge_rows(path,root,expected):
    root.mkdir()
    previous={r['id']:r['results']['003']['reason'] for r in map(json.loads,expected.read_text(encoding='utf-8').splitlines())}
    for r,p,_ in challenge(path,root):
        yield dict(id=r['id'],label=r['semantic_label'],question=r['question'],answer=r['answer'],expected_reason=previous[r['id']]),p,chunks_for(p)


def new_challenge_rows(path,root):
    root.mkdir()
    for r in json.loads(path.read_text(encoding='utf-8')):
        p=[]
        for i,t in enumerate(r['sources']):
            name=f"{r['id']}-{i+1}.txt"; (root/name).write_text(r.get('original',t),encoding='utf-8')
            p.append(dict(ref=f'F{i+1}',source=name,text=t,exact_quote=t,verified=True,page=None,chunk=0))
        yield dict(id=r['id'],label=r['label'],question=r['question'],answer=r['answer'],note=r['note']),p,chunks_for(p)


def run(rows,root,out):
    rng=random.Random(92005); data=[];counts=Counter();times={a:[] for a in POLICIES};changes={a:[] for a in POLICIES if a!='003'}
    for row,p,ch in rows:
        r=compare(row,p,ch,root,rng);data.append(r);append_json(out,r)
        base=r['results']['003']
        if 'expected_reason' in r and base['reason']!=r['expected_reason']:
            raise ValueError(f"Baseline mismatch {r['id']}: {base['reason']} != {r['expected_reason']}")
        for a,d in r['results'].items():
            counts[(a,r['label'],'accept' if d['accepted'] else 'block')]+=1;times[a].append(d['elapsed_ns']/1e6)
            if a!='003' and d['accepted']!=base['accepted']:
                changes[a].append(dict(id=r['id'],strategy=r.get('strategy'),label=r['label'],before=base['reason'],after=d['reason']))
    return dict(n=len(data),counts={'/'.join(k):v for k,v in sorted(counts.items())},median_ms={a:median(v) for a,v in times.items()},changes=changes)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('checkpoint','out'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False);s={'complete':False,'scope':'Replay only; no new model output. Authored challenge is development data.'}
    try:
        with TemporaryDirectory() as td:
            root=Path(td);base=a.checkpoint
            d=root/'pilot';s['pilot']=run(pilot_rows(base/'RAG-004/pilot02/RAG-004-pilot-extended-results.zip',d),d,a.out/'pilot.jsonl')
            d=root/'historic';s['historic']=run(historic_rows(base/'RAG-003/results/replay/historic.jsonl',d),d,a.out/'historic.jsonl')
            d=root/'old';s['old_challenge']=run(old_challenge_rows(base/'RAG-002/challenge.json',d,base/'RAG-003/results/replay/challenge.jsonl'),d,a.out/'old_challenge.jsonl')
            d=root/'new';s['new_challenge']=run(new_challenge_rows(Path(__file__).resolve().parents[1]/'benchmarks/rag005_scope_challenge.json',d),d,a.out/'new_challenge.jsonl')
        s['complete']=True
    except Exception as exc:
        s['error']=repr(exc);raise
    finally:write_json(a.out/'summary.json',s)

if __name__=='__main__':main()
