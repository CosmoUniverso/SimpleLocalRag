"""Frozen 0286 A output / B validator replay; no live inference or retrieval.
Rebuilds original synthetic documents, verifies corpus and context hashes,
then reopens original files with the same proof function as RC.
Usage: python -m tools.replay_rag_001 --retrieval 0283.zip --contexts 0284.zip --answers 0286.zip --out new-directory
"""
import argparse
from collections import Counter
import hashlib
import json
from pathlib import Path
import re
import tempfile
from time import perf_counter
import unicodedata
import zipfile

from src.consolidated_generation_0268 import validate_answer as baseline
from src.evidence_locator import original_contains_quote
from src.evidence_verifier import ABSTAIN
from src.rag_validation_001 import validate_answer as candidate
from src.temporal_evidence import declared_status
from tools.mega_fixture_0272 import make_corpus

ACCEPT = 'accepted_unverified_semantics'
PIN = {
    'retrieval':'e2f23dc2a2ec6363ef4e6272942561c09c1bb8edf7998d5f05c77ad47a0b06fc',
    'contexts':'7c018a1e7468035e74e7c00cf0b47adb22326f74fca391200857e63064452097',
    'answers':'1becdfc136105449cf4db4af3befe60702f6365d641523c3b59c11c0972b373a',
}


def load(path, member, *, lines=False):
    with zipfile.ZipFile(path) as archive:
        names = {n.replace('\\', '/'): n for n in archive.namelist()}
        raw = archive.read(names[member])
    return [json.loads(line) for line in raw.splitlines()] if lines else json.loads(raw)


def compact(value):
    return json.dumps(value, ensure_ascii=False, separators=(',', ':')).encode()


def screen(case, answer, refs):
    # Exact historical screen from lab/pilot_0278.py; not semantic scoring.
    def norm(s):
        return ' '.join(''.join(c for c in unicodedata.normalize('NFKD',s.casefold()) if not unicodedata.combining(c)).split())
    if not case['expected']:return 'negative_abstention' if answer==ABSTAIN else 'negative_review'
    if answer==ABSTAIN:return 'positive_abstention'
    clean=norm(re.sub(r'\[F\d+\]','',answer)); cited={p['source'] for p in case['passages'] if p['ref'] in refs}
    return 'literal_and_sources' if all(re.search(r'(?<!\w)'+re.escape(norm(v))+r'(?!\w)',clean) for v in case['expected']) and set(case['gold_sources'])<=cited else 'positive_review'


def temporal_probe(answer, passages, check):
    # Exploratory arm ONLY: derive metadata in validation, without touching the
    # frozen generation prompt or application profile. Do not promote this arm.
    enriched=[]
    for p in passages:
        status=declared_status(p['text'])
        enriched.append(dict(p,declared_status=status.status,status_quote=status.quote) if status else dict(p))
    return candidate(answer,enriched,check)


def replay(args):
    args.out.mkdir(parents=True, exist_ok=False)
    summary = {'scope':'development replay, original-source proof reopening, not end-to-end', 'complete':False}
    try:
        summary['archive_sha256'] = {k:hashlib.sha256(getattr(args,k).read_bytes()).hexdigest() for k in ('retrieval','contexts','answers')}
        if summary['archive_sha256'] != PIN: raise ValueError('Historical archive hash mismatch')
        protocol = load(args.retrieval,'slr/protocol.json')
        expected_cases = load(args.retrieval,'slr/cases.json')
        retrieval = {r['id']:r for r in load(args.retrieval,'slr/results.jsonl',lines=True) if 'arms' in r}
        ctx = {r['id']:r for r in load(args.contexts,'pilot/contexts.jsonl',lines=True)}
        answers = load(args.answers,'pilot/results.jsonl',lines=True)
        if len(answers)!=61 or len({r['id'] for r in answers})!=61: raise ValueError('Frozen sample mismatch')
        counts = Counter(); timings = Counter(); parity = Counter(); changes = []; temporal_changes=[]
        with tempfile.TemporaryDirectory(prefix='slr-rag001-') as td:
            docs = Path(td)/'docs'
            start=perf_counter(); cases, digest = make_corpus(docs,10000)
            summary['corpus_rebuild_s']=perf_counter()-start
            if cases != expected_cases or digest != protocol['corpus_sha256']: raise ValueError('Original corpus mismatch')
            summary['corpus_sha256']=digest
            with (args.out/'paired.jsonl').open('w',encoding='utf-8') as out:
                for r in answers:
                    c = ctx[r['id']]; passages = c['payload']; byref={p['ref']:p for p in passages}
                    if hashlib.sha256(compact(passages)).hexdigest()!=r['context_sha256']: raise ValueError('Context mismatch '+r['id'])
                    if len(compact(passages))!=retrieval[r['id']]['arms']['append8_temporal16k']['bytes']: raise ValueError('Context length mismatch '+r['id'])
                    def check(ref, quote):
                        p=byref[ref]
                        return original_contains_quote(docs/p['source'],quote,page=p['page'])
                    case=dict(c,passages=passages,gold_sources=sorted({g['source'] for g in c['gold']}))
                    row=dict(id=r['id'],category=r['category'],context_sha256=r['context_sha256'],question=c['question'],gold=c['gold'],wrong=c['wrong'],coverage=c['coverage'],answer=r['answer'],historical=r['scores'],historical_reason=r['deterministic_reason'],results={})
                    for arm, fn in [('B',baseline),('P',lambda a,p,k:candidate(a,p,k,scoped=False)),('PS',candidate),('T',temporal_probe)]:
                        start=perf_counter(); reason=fn(r['answer'],passages,check); elapsed=perf_counter()-start
                        final=r['answer'] if reason==ACCEPT else ABSTAIN
                        score=screen(case,final,sorted(set(re.findall(r'\[(F\d+)\]',final))))
                        row['results'][arm]={'reason':reason,'screen':score,'elapsed_s':elapsed}
                        counts[(arm,'negative' if r['category']=='negative' else 'positive',score)]+=1;timings[arm]+=elapsed
                    b=row['results']['B']; parity['reason']+=b['reason']==r['deterministic_reason'];parity['screen']+=b['screen']==r['scores']['B']
                    if b['reason']!=row['results']['PS']['reason']:changes.append({'id':r['id'],'from':b,'to':row['results']['PS']})
                    if row['results']['PS']['reason']!=row['results']['T']['reason']:temporal_changes.append({'id':r['id'],'from':row['results']['PS'],'to':row['results']['T']})
                    out.write(json.dumps(row,ensure_ascii=False)+'\n');out.flush()
        summary.update({'n':len(answers),'parity':dict(parity),'counts':{'/'.join(k):v for k,v in counts.items()},'validator_seconds_total':dict(timings),'changes':changes,'temporal_probe_changes':temporal_changes,'complete':parity['reason']==len(answers) and parity['screen']==len(answers)})
        return 0 if summary['complete'] else 2
    except Exception as exc:
        summary['error']=repr(exc)
        raise
    finally:
        (args.out/'summary.json').write_text(json.dumps(summary,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')


def main():
    p=argparse.ArgumentParser(description=__doc__)
    for key in ('retrieval','contexts','answers','out'):p.add_argument('--'+key,type=Path,required=True)
    return replay(p.parse_args())

if __name__=='__main__':raise SystemExit(main())
