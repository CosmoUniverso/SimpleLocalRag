"""Score a complete blinded semantic review, not lexical matching."""
import argparse
import json
from pathlib import Path
from statistics import median


def load(p):return json.loads(p.read_text(encoding='utf-8'))


def score(run, review):
    report=load(run/'report.json')
    if not report.get('real_inference') or report.get('bm25_diagnostic'):
        raise ValueError('Real RC inference required')
    contexts={r['case']['id']:r for r in load(run/'contexts.json')}
    rows=[json.loads(line) for line in (run/'generations.jsonl').read_text(encoding='utf-8').splitlines()]
    byrow={(r['id'],r['strategy']):r for r in rows}
    if len(byrow)!=len(rows):raise ValueError('Duplicate generation rows')
    key=load(run/'review_key_KEEP_SEPARATE.json');original={r['review_id']:r for r in load(run/'review_blind.json')}
    fields=('correct','complete','supported','citations_correct','appropriate_abstention')
    ratings={};seen=set()
    for r in load(review):
        rid=r['review_id']
        if rid not in key or rid in seen:raise ValueError('Unknown/duplicate review id')
        seen.add(rid); k=key[rid]; row=byrow[k['id'],k['strategy']]
        if any(r.get(f)!=original[rid].get(f) for f in ('case_id','question','context','expected','answer')) or r['answer']!=row[k['view']]:
            raise ValueError('Review content modified')
        if any(type(r.get(f)) is not bool for f in fields):raise ValueError('Incomplete rating')
        ratings[k['id'],k['strategy'],k['view']]=r
    if seen!=set(key) or seen!=set(original):raise ValueError('Incomplete review')
    arms={}; successes={}
    for strategy in report['strategies']:
        for view in ('raw','baseline','final'):
            arm=f'{strategy}/{view}';results={};ok={}
            for group in ('direct','medium','vague','negative'):
                ids=[i for i,c in contexts.items() if c['case']['group']==group]
                stats=dict(n=len(ids),success=0,missing_or_error=0,**{f:0 for f in fields})
                for i in ids:
                    r=ratings.get((i,strategy,view));row=byrow.get((i,strategy),{})
                    if not r or row.get('status') not in ('ok','no_context'):
                        stats['missing_or_error']+=1;ok[i]=False;continue
                    for f in fields:stats[f]+=int(r[f])
                    passed=all(r[f] for f in ('correct','supported','citations_correct')) and (r['appropriate_abstention'] if group=='negative' else r['complete'] and not r['appropriate_abstention'])
                    ok[i]=bool(passed);stats['success']+=int(passed)
                results[group]=stats
            covered=[i for i,c in contexts.items() if c['coverage'] and all(x['visible_verified'] for x in c['coverage'])]
            uncovered=[i for i,c in contexts.items() if c['coverage'] and not all(x['visible_verified'] for x in c['coverage'])]
            arms[arm]=dict(groups=results,success=sum(ok.values()),n=len(ok),
                           full_coverage=dict(n=len(covered),success=sum(ok[i] for i in covered)),
                           incomplete_coverage=dict(n=len(uncovered),success=sum(ok[i] for i in uncovered)))
            successes[arm]=ok
    paired={}
    for arm,ok in successes.items():
        base=successes['current/baseline'];same=successes[arm.split('/')[0]+'/baseline']
        paired[arm]={name:dict(gains=sum(ok[i] and not b[i] for i in ok),losses=sum(b[i] and not ok[i] for i in ok)) for name,b in [('current_baseline',base),('same_prompt_baseline',same)]}
    costs={}
    for s in report['strategies']:
        rs=[r for r in rows if r['strategy']==s and r.get('raw') is not None];t=[r['trace']['elapsed_s'] for r in rs if 'elapsed_s' in r.get('trace',{})]
        costs[s]=dict(n=len(rs),median_generation_s=median(t) if t else None,**{f+'_total':sum(r.get('trace',{}).get('usage',{}).get(f,0) for r in rs) for f in ('prompt_tokens','completion_tokens')})
    return dict(scope='review-rated synthetic E2E; not independent qualification',arms=arms,paired=paired,costs=costs)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--run',type=Path,required=True);p.add_argument('--review',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    with a.out.open('x',encoding='utf-8') as f:json.dump(score(a.run,a.review),f,ensure_ascii=False,indent=2)

if __name__=='__main__':main()
