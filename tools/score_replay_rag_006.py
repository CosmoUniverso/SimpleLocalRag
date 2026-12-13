"""Score paired outputs using the previously frozen RAG-005 pilot02 judgments."""
import argparse
import json
from collections import Counter, defaultdict
from pathlib import Path
from statistics import median
from zipfile import ZipFile
from src.evidence_verifier import ABSTAIN


def score(replay,review):
    with ZipFile(review) as z:
        manual=json.loads(z.read('manual_judgments.json'))
    labels={(r['case_id'],r['answer'].strip()):r['label'] for r in manual}
    rows=[json.loads(line) for line in (replay/'005-02.jsonl').read_text(encoding='utf-8').splitlines()]
    result=defaultdict(Counter);changed=[];details=[]
    for r in rows:
        key=r['id'];raw=r['answer'].strip();lab=labels[key,raw]
        for profile in ('raw','005','006'):
            accept=profile=='raw' or r['results'][profile]['accepted']
            answer=raw if accept else ABSTAIN
            label=labels[key,answer]
            for strategy in ('all',r['strategy']):
                c=result[strategy,profile];c['n']+=1;c['functional']+=label in ('P','S');c['strict']+=label=='P'
                c['functional_false_accept']+=accept and lab=='F'
                c['strict_nonpassing_accepted']+=accept and lab!='P'
                c['functional_false_reject']+=not accept and lab in ('P','S') and label=='F'
                c['strict_false_reject']+=not accept and lab=='P' and label!='P'
        details.append(dict(id=key,strategy=r['strategy'],raw_label=lab,old_label=labels[key,raw if r['results']['005']['accepted'] else ABSTAIN],new_label=labels[key,raw if r['results']['006']['accepted'] else ABSTAIN]))
        if r['results']['005']['accepted']!=r['results']['006']['accepted']:
            changed.append(details[-1])
    return dict(scores={'/'.join(k):dict(v) for k,v in sorted(result.items())},changes=changed,details=details,scope='Existing single-AI judgments; no new generation and no independent qualification.')

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--replay',required=True,type=Path);p.add_argument('--review',required=True,type=Path);p.add_argument('--out',required=True,type=Path);a=p.parse_args();a.out.write_text(json.dumps(score(a.replay,a.review),ensure_ascii=False,indent=2),encoding='utf-8')
