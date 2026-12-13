"""Frozen-output paired validator ablation, with original proof replay.
Not a retrieval/generation benchmark or an independent qualification.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
import random
import re
import statistics
import tempfile
from time import perf_counter_ns

from src.consolidated_generation_0268 import validate_answer as baseline
from src.rag_validation_001 import validate_answer as rag001
from src.rag_validation_002 import assess, ACCEPT
from src.evidence_verifier import ABSTAIN
from src.evidence_locator import original_contains_quote
from tools.replay_rag_001 import PIN, load, compact, screen, make_corpus

ARMS=('A','B','001','002-no-temporal','002','002-literal')
CHALLENGE_PIN='f533f0af9a3b444bb2bba967fceeec8bcddd4f1a2ffedb8916a53053b06d3873'


def evaluate(answer, passages, check, question, arm):
    n=0
    def proof(*args):
        nonlocal n
        n+=1
        return check(*args)
    t=perf_counter_ns()
    if arm=='A':
        reason='model_abstained' if answer.strip().rstrip('.')==ABSTAIN else ACCEPT
        data={'reason':reason}
    elif arm in ('B','001'):
        data={'reason':(baseline if arm=='B' else rag001)(answer,passages,proof)}
    else:
        d=assess(answer,passages,proof,question=question,temporal=arm!='002-no-temporal')
        data=asdict(d)
        if arm=='002-literal' and d.accepted and d.literal_units!=d.units:
            data['reason']='literal_support_unresolved';data['category']='unresolved'
    data.update(accepted=data['reason']==ACCEPT,elapsed_ns=perf_counter_ns()-t,proof_calls=n)
    return data


def run_rows(rows, out, *, historic):
    counts=Counter(); times={a:[] for a in ARMS}; calls=Counter(); changes=[]; parity=Counter()
    rng=random.Random(92002)
    with out.open('w',encoding='utf-8') as f:
        for row, passages, check in rows:
            results={};order=list(ARMS);rng.shuffle(order)
            for arm in order:
                d=evaluate(row['answer'],passages,check,row['question'],arm)
                times[arm].append(d['elapsed_ns']);calls[arm]+=d['proof_calls']
                if historic:
                    final=row['answer'] if d['accepted'] else ABSTAIN
                    d['screen']=screen(dict(row,passages=passages,gold_sources=sorted({g['source'] for g in row['gold']})),final,sorted(set(re.findall(r'\[(F\d+)\]',final))))
                    label='negative' if row['category']=='negative' else 'positive'
                    counts[(arm,label,d['screen'])]+=1
                else:
                    counts[(arm,row['semantic_label'],'accept' if d['accepted'] else 'block')]+=1
                results[arm]=d
            if historic:
                parity['B_reason']+=results['B']['reason']==row['historical_reason'];parity['B_screen']+=results['B']['screen']==row['historical']['B']
            if results['001']['accepted']!=results['002']['accepted']:
                changes.append({'id':row['id'],'from':results['001']['reason'],'to':results['002']['reason']})
            f.write(json.dumps(dict(row,results=results,passages=passages),ensure_ascii=False)+'\n');f.flush()
    return dict(counts={'/'.join(k):v for k,v in sorted(counts.items())},median_ms={a:statistics.median(t)/1e6 for a,t in times.items()},total_ms={a:sum(t)/1e6 for a,t in times.items()},proof_calls=dict(calls),changes=changes,parity=dict(parity),n=len(times['A']))


def historical(args, docs):
    if {k:hashlib.sha256(getattr(args,k).read_bytes()).hexdigest() for k in PIN}!=PIN:raise ValueError('Historical archive hash mismatch')
    cases,digest=make_corpus(docs,10000)
    if cases!=load(args.retrieval,'slr/cases.json') or digest!=load(args.retrieval,'slr/protocol.json')['corpus_sha256']:raise ValueError('Corpus mismatch')
    ctx={r['id']:r for r in load(args.contexts,'pilot/contexts.jsonl',lines=True)}
    retrieval={r['id']:r for r in load(args.retrieval,'slr/results.jsonl',lines=True) if 'arms' in r}
    answers=load(args.answers,'pilot/results.jsonl',lines=True)
    if len(answers)!=61 or len({r['id'] for r in answers})!=61:raise ValueError('Unexpected sample')
    for r in answers:
        c=ctx[r['id']];p=c['payload'];byref={i['ref']:i for i in p}
        if hashlib.sha256(compact(p)).hexdigest()!=r['context_sha256'] or len(compact(p))!=retrieval[r['id']]['arms']['append8_temporal16k']['bytes']:raise ValueError('Context mismatch')
        def check(ref,quote):
            i=byref[ref];return original_contains_quote(docs/i['source'],quote,page=i['page'])
        yield dict(id=r['id'],category=r['category'],question=c['question'],answer=r['answer'],expected=c['expected'],gold=c['gold'],context_sha256=r['context_sha256'],historical=r['scores'],historical_reason=r['deterministic_reason']),p,check


def challenge(path, docs):
    if hashlib.sha256(path.read_bytes()).hexdigest()!=CHALLENGE_PIN:raise ValueError('Challenge mismatch')
    for r in json.loads(path.read_text(encoding='utf-8')):
        passages=[]
        for i,t in enumerate(r['sources']):
            name=f"{r['id']}-{i+1}.txt"; (docs/name).write_text('Documento alterato.' if r.get('original_mismatch') else t,encoding='utf-8')
            passages.append(dict(ref=f'F{i+1}',source=name,text=t,exact_quote=t,verified=not r.get('unverified',False)))
        if r.get('duplicate_ref'):passages.append(passages[0].copy())
        byref={p['ref']:p for p in passages}
        def check(ref,quote):return original_contains_quote(docs/byref[ref]['source'],quote)
        yield r,passages,check


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for k in ('retrieval','contexts','answers','challenge','out'):p.add_argument('--'+k,type=Path,required=True)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False)
    summary={'complete':False,'scope':'historical development + newly authored development challenge; NOT blind validation/qualification; no inference'}
    try:
        with tempfile.TemporaryDirectory(prefix='slr-rag002-') as td:
            root=Path(td);docs=root/'historic'
            summary['historical']=run_rows(historical(a,docs),a.out/'historical.jsonl',historic=True)
            new=root/'challenge';new.mkdir()
            summary['challenge']=run_rows(challenge(a.challenge,new),a.out/'challenge.jsonl',historic=False)
        summary['complete']=summary['historical']['parity']=={'B_reason':61,'B_screen':61}
        return 0 if summary['complete'] else 2
    except Exception as e:
        summary['error']=repr(e);raise
    finally:(a.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':raise SystemExit(main())
