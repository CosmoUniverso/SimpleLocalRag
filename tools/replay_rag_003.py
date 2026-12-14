"""Paired original-source replay, no generation; historic + frozen challenge.
Use same provenance function as the RC candidate. Cached/uncached ablation.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import json
from pathlib import Path
import random
import statistics
import tempfile
from time import perf_counter_ns
from src.rag_provenance_003 import assess_provenance
from tools.replay_rag_002 import historical, challenge, evaluate

ARMS=('A','B','001','002','003-uncached','003')


def run(rows, root, path, *, historic):
    rng=random.Random(92003);counts=Counter();times={a:[] for a in ARMS};extractions=Counter();fingerprints=Counter();changes=[];n=0
    with path.open('w',encoding='utf-8') as out:
        for row, passages, check in rows:
            # Historic contexts contain no clipped passages. Fail rather than
            # pretend a transmitted fragment is the full index chunk.
            if any(p['text'].endswith('…') for p in passages):raise ValueError('Replay requires full indexed chunks')
            chunks=[dict(source_file=p['source'],text=p['text'],page_number=p.get('page'),chunk_index=p.get('chunk')) for p in passages]
            results={};order=list(ARMS);rng.shuffle(order)
            for arm in order:
                if arm.startswith('003'):
                    start=perf_counter_ns();kw={'cache_chars':0} if arm.endswith('uncached') else {}
                    d,stats=assess_provenance(row['answer'],passages,chunks,lambda s:root/s,question=row['question'],**kw)
                    data=dict(asdict(d),accepted=d.accepted,elapsed_ns=perf_counter_ns()-start,**stats)
                    extractions[arm]+=stats['extractions'];fingerprints[arm]+=stats['fingerprints']
                else:
                    data=evaluate(row['answer'],passages,check,row['question'],arm)
                results[arm]=data;times[arm].append(data['elapsed_ns'])
                label=('negative' if row['category']=='negative' else 'positive') if historic else row['semantic_label']
                counts[(arm,label,'accept' if data['accepted'] else 'block')]+=1
            assert results['003']['reason']==results['003-uncached']['reason']
            if results['002']['accepted']!=results['003']['accepted']:
                changes.append(dict(id=row['id'],before=results['002']['reason'],after=results['003']['reason']))
            out.write(json.dumps(dict(row,passages=passages,results=results),ensure_ascii=False)+'\n');out.flush();n+=1
    return dict(n=n,counts={'/'.join(k):v for k,v in sorted(counts.items())},median_ms={a:statistics.median(v)/1e6 for a,v in times.items()},total_ms={a:sum(v)/1e6 for a,v in times.items()},extractions=dict(extractions),fingerprints=dict(fingerprints),changes=changes)


def main():
    parser=argparse.ArgumentParser(description=__doc__)
    for key in ('retrieval','contexts','answers','challenge','out'):parser.add_argument('--'+key,type=Path,required=True)
    a=parser.parse_args();a.out.mkdir(parents=True,exist_ok=False);summary={'complete':False,'scope':'frozen development outputs; not independent qualification or E2E'}
    try:
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'historic';summary['historic']=run(historical(a,root),root,a.out/'historic.jsonl',historic=True)
            root=Path(td)/'challenge';root.mkdir();summary['challenge']=run(challenge(a.challenge,root),root,a.out/'challenge.jsonl',historic=False)
        summary['complete']=True
    except Exception as exc:
        summary['error']=repr(exc);raise
    finally:(a.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':main()
