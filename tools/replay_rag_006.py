"""Replay original RAG-004/005 output and historical challenges with real provenance.
No generation, retrieval or simulated proof. All scores refer to existing labels.
"""
import argparse
from collections import Counter
from dataclasses import asdict
import hashlib
import json
from pathlib import Path
from statistics import median
from tempfile import TemporaryDirectory
from time import perf_counter_ns
from zipfile import ZipFile

from src.rag_provenance_003 import assess_provenance
from tools.replay_rag_005 import pilot_rows,historic_rows,old_challenge_rows,new_challenge_rows
from tools.pilot_rag_005 import file_hash

POLICIES={'005':('notice',False),'006':('notice',True),'literal':('literal',True),'shared':('shared',True)}


def real005(archive,root):
    root.mkdir()
    with ZipFile(archive) as z:
        names={Path(n).name:n for n in z.namelist() if not n.endswith('/')}
        hashes=json.loads(z.read(names['document_hashes.json']))
        for name,expected in hashes.items():
            if Path(name).name!=name:raise ValueError('Unsafe source path')
            p=root/name;p.write_bytes(z.read(names[name]))
            if file_hash(p)!=expected:raise ValueError('Document hash mismatch')
        cs={c['case']['id']:c for c in json.loads(z.read(names['contexts.json']))}
        for r in map(json.loads,z.read(names['generations.jsonl']).splitlines()):
            c=cs[r['id']];q=c['case']['question']
            if r['status']!='ok' or r['context_sha256']!=c['context_sha256'] or r['prompt_sha256']!=c['prompt_sha256'][r['strategy']]:
                raise ValueError('Run integrity mismatch')
            yield dict(id=r['id'],strategy=r['strategy'],label=r['group'],question=q,answer=r['raw'],expected_notice=r['candidate_decision']['reason'],expected_reason=r['baseline_decision']['reason']),c['context'],c['hits']


def project_cited_only(answer):
    """Rejected ablation: keep only explicitly cited units, never runtime."""
    from src.evidence_verifier import claim_units
    from src.release_generation_0267 import _CITATION_LINE
    from src.rag_validation_001 import _CLAUSE
    from src.rag_validation_002 import _REF
    from src.rag_scope_005 import epistemic_notice
    normalized = _CLAUSE.sub(r'\1.\n', _CITATION_LINE.sub(lambda m: ' '+m.group(1).strip()+m.group(2),answer.strip()))
    units = claim_units(normalized)
    return '\n'.join(u for i,u in enumerate(units) if _REF.search(u) or (i==len(units)-1 and epistemic_notice(u)))


def run(rows,root,out,expected=None):
    data=[];counts=Counter();times={a:[] for a in POLICIES};changes={a:[] for a in POLICIES if a!='005'}
    for i,(r,p,ch) in enumerate(rows):
        ds={}
        base,_=assess_provenance(r['answer'],p,ch,lambda s:root/s,question=r['question'])
        if 'expected_reason' in r and base.reason!=r['expected_reason']:
            raise ValueError(f"003 mismatch {r['id']} {base.reason} != {r['expected_reason']}")
        arms=list(POLICIES);arms=arms[i%len(arms):]+arms[:i%len(arms)]
        for a in arms:
            scope,layout=POLICIES[a];start=perf_counter_ns()
            d,stats=assess_provenance(r['answer'],p,ch,lambda s:root/s,question=r['question'],scope_policy=scope,quantity_layout=layout)
            ds[a]=dict(asdict(d),accepted=d.accepted,elapsed_ns=perf_counter_ns()-start,**stats)
        exp=r.get('expected_notice',expected.get(r['id']) if expected else None)
        if exp is not None and ds['005']['reason']!=exp:raise ValueError(f"005 mismatch {r['id']} {ds['005']['reason']} != {exp}")
        row=dict(r,results=ds)
        if ds['006']['reason']=='uncited_unit':
            projected=project_cited_only(r['answer'])
            decision,_=assess_provenance(projected,p,ch,lambda s:root/s,question=r['question'],scope_policy='notice',quantity_layout=True)
            row['projection_ablation']=dict(answer=projected,reason=decision.reason,accepted=decision.accepted)
        data.append(row)
        for a,d in ds.items():
            counts[(a,r['label'],'accept' if d['accepted'] else 'block')]+=1;times[a].append(d['elapsed_ns']/1e6)
            if a!='005' and d['accepted']!=ds['005']['accepted']:
                changes[a].append(dict(id=r['id'],strategy=r.get('strategy'),label=r['label'],before=ds['005']['reason'],after=d['reason']))
    out.write_text(''.join(json.dumps(r,ensure_ascii=False)+'\n' for r in data),encoding='utf-8')
    return dict(n=len(data),projection_attempts=sum('projection_ablation' in r for r in data),projection_accepted=sum(r.get('projection_ablation',{}).get('accepted',False) for r in data),counts={'/'.join(k):v for k,v in sorted(counts.items())},median_ms={a:median(v) for a,v in times.items()},changes=changes)


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--checkpoint',required=True,type=Path);p.add_argument('--archives',required=True,type=Path);p.add_argument('--out',required=True,type=Path)
    a=p.parse_args();a.out.mkdir(parents=True,exist_ok=False);s={'complete':False,'scope':'Replay, no new inference. All proof callbacks are actual PassageProof.'}
    try:
        with TemporaryDirectory() as td:
            root=Path(td);base=a.checkpoint
            for rev,fn in [('004-01','RAG-004-pilot-results.zip'),('004-02','RAG-004-pilot-extended-results.zip'),('005-01','RAG-005-pilot-results.zip'),('005-02','RAG-005-pilot-extended-results.zip')]:
                d=root/rev;rows=(real005 if rev.startswith('005') else pilot_rows)(a.archives/fn,d)
                s[rev]=run(rows,d,a.out/(rev+'.jsonl'))
            def expected(name):return {r['id']:r['results']['notice']['reason'] for r in map(json.loads,(base/'RAG-005/results/replay'/name).read_text().splitlines())}
            d=root/'historic';s['historic']=run(historic_rows(base/'RAG-003/results/replay/historic.jsonl',d),d,a.out/'historic.jsonl',expected('historic.jsonl'))
            d=root/'old';s['old_challenge']=run(old_challenge_rows(base/'RAG-002/challenge.json',d,base/'RAG-003/results/replay/challenge.jsonl'),d,a.out/'old_challenge.jsonl',expected('old_challenge.jsonl'))
            d=root/'new';s['new_challenge']=run(new_challenge_rows(Path(__file__).resolve().parents[1]/'benchmarks/rag005_scope_challenge.json',d),d,a.out/'new_challenge.jsonl',expected('new_challenge.jsonl'))
        s['complete']=True
    except Exception as exc:
        s['error']=repr(exc);raise
    finally:(a.out/'summary.json').write_text(json.dumps(s,ensure_ascii=False,indent=2),encoding='utf-8')

if __name__=='__main__':main()
