"""Aggregate completed human review, never use string matching as correctness."""
import argparse
import json
from pathlib import Path
from statistics import median


def score(folder, review_file):
    report=json.loads((folder/'report.json').read_text(encoding='utf-8'))
    if not report.get('real_inference'):
        raise ValueError('No real inference outputs')
    rows=[json.loads(line) for line in (folder/'generations.jsonl').read_text(encoding='utf-8').splitlines()]
    key=json.loads((folder/'review_key_KEEP_SEPARATE.json').read_text(encoding='utf-8'))
    review=json.loads(review_file.read_text(encoding='utf-8'))
    expected=json.loads((folder/'contexts.json').read_text(encoding='utf-8'))
    cases={x['case']['id']:x['case']['group'] for x in expected}
    source={(r['id'],r['strategy']):r for r in rows}
    if len(source)!=len(rows): raise ValueError('Duplicate generation rows')
    ratings={}; seen=set()
    for r in review:
        rid=r['review_id']
        if rid not in key or rid in seen: raise ValueError('Unknown or duplicate review id')
        seen.add(rid); k=key[rid]; row=source[k['id'],k['strategy']]
        if r['answer'] != row['raw' if k['view']=='raw' else 'final'] or r['case_id']!=k['id']:
            raise ValueError('Review output changed')
        fields=('correct','complete','supported','citations_correct','appropriate_abstention')
        if any(type(r.get(f)) is not bool for f in fields): raise ValueError('Incomplete review '+rid)
        ratings[k['id'],k['strategy'],k['view']] = r
    if seen!=set(key): raise ValueError('Incomplete review packet')
    arms={'direct':('current','raw'),'current':('current','validated'), 'evidence_first':('evidence_first','validated'), 'concise':('concise','validated'), 'evidence_first_raw':('evidence_first','raw'), 'concise_raw':('concise','raw')}
    results={}; successes={}
    for name,(strategy,view) in arms.items():
        result={}; successes[name]={}
        for group in ('direct','medium','vague','negative'):
            ids=[i for i,g in cases.items() if g==group]
            stats=dict(n=len(ids),success=0,semantic_correct=0,complete=0,supported=0,citations_correct=0,appropriate_abstention=0,errors_or_missing=0)
            for i in ids:
                r=ratings.get((i,strategy,view)); row=source.get((i,strategy),{})
                if r is None or (view=='validated' and row.get('status')!='ok'):
                    stats['errors_or_missing']+=1;successes[name][i]=False;continue
                for f in ('complete','supported','citations_correct','appropriate_abstention'): stats[f]+=int(r[f])
                stats['semantic_correct']+=int(r['correct'])
                ok=(r['appropriate_abstention'] and r['correct'] and r['supported'] and r['citations_correct']) if group=='negative' else (r['correct'] and r['complete'] and r['supported'] and r['citations_correct'] and not r['appropriate_abstention'])
                stats['success']+=int(ok);successes[name][i]=ok
            result[group]=stats
        result['total_success']=sum(x['success'] for x in result.values());result['total_n']=len(cases)
        results[name]=result
    paired={}
    for name in arms:
        paired[name]={}
        for base in ('direct','current'):
            paired[name][base]=dict(gain=sum(successes[name][i] and not successes[base][i] for i in cases),loss=sum(successes[base][i] and not successes[name][i] for i in cases))
    costs={}
    for strategy in ('current','evidence_first','concise'):
        selected=[r for r in rows if r['strategy']==strategy and r['raw'] is not None]
        def med(values): return median(values) if values else None
        costs[strategy]=dict(n=len(selected),generation_median_s=med([r['trace']['elapsed_s'] for r in selected if 'elapsed_s' in r['trace']]),
                             completion_tokens_median=med([r['trace']['usage']['completion_tokens'] for r in selected if 'completion_tokens' in r['trace'].get('usage',{})]),
                             prompt_tokens_median=med([r['trace']['usage']['prompt_tokens'] for r in selected if 'prompt_tokens' in r['trace'].get('usage',{})]))
    return dict(scope='human-reviewed fixed-context pilot; not qualification', arms=results, paired=paired,cost=costs)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--review',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    result=score(a.run,a.review)
    with a.out.open('x',encoding='utf-8') as f:json.dump(result,f,ensure_ascii=False,indent=2)

if __name__=='__main__':main()
