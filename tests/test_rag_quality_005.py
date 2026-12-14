import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import patch

from src.evidence_verifier import ABSTAIN
from src.rag_provenance_003 import assess_provenance
from src.rag_validation_002 import assess
from src.release_profile_0270 import activate,consume_args
from src.rag_generation_004 import prompt_for
from tools.pilot_rag_005 import prepare,execute_case,review_packet,FIXTURE,GOLD,STRATEGIES,coverage
from tools.score_rag_005 import score
from test_rag_quality_004 import FakeBackend


def p(text,ref='F1'):
    return dict(ref=ref,source='source.txt',page=None,chunk=0,text=text,exact_quote=text,verified=True)


class RAG005(unittest.TestCase):
    def test_notice_only(self):
        source=p('Il deposito è nella sala A.')
        for suffix in (ABSTAIN, ABSTAIN+' per il resto.'):
            a='Il deposito è nella sala A [F1]. '+suffix
            self.assertFalse(assess(a,[source],lambda *_:True).accepted)
            self.assertTrue(assess(a,[source],lambda *_:True,scope_policy='notice').accepted)
        for a in ('Il deposito è nella sala A [F1]. Non ho informazioni sufficienti ma chiude alle 18.',
                  'Il deposito è nella sala A [F1]. Non ho informazioni sufficienti sul fatto che chiude alle 18.',
                  'Non ho informazioni sufficienti per il resto. Il deposito è nella sala A [F1].',
                  'Non ho informazioni sufficienti per il resto.',
                  'Il deposito è nella sala A [F9]. Non ho informazioni sufficienti.',
                  'Il deposito è nella sala A [F1]. Il custode è assente.'):
            with self.subTest(a=a):self.assertFalse(assess(a,[source],lambda *_:True,scope_policy='notice').accepted)
    def test_integrity_unchanged(self):
        t='Il deposito è nella sala A.'; passage=p(t);chunk=dict(source_file='source.txt',text=t,page_number=None,chunk_index=0)
        a=t[:-1]+' [F1]. Non ho informazioni sufficienti per il resto.'
        with TemporaryDirectory() as td:
            f=Path(td)/'source.txt';f.write_text(t,encoding='utf-8')
            d,_=assess_provenance(a,[passage],[chunk],lambda _:f,scope_policy='notice');self.assertTrue(d.accepted)
            f.write_text('Il deposito è nella sala B.',encoding='utf-8')
            d,_=assess_provenance(a,[passage],[chunk],lambda _:f,scope_policy='notice');self.assertFalse(d.accepted)
    def test_shared_ablation_rejected(self):
        t='Il seguente esempio è falso. Il varco resta aperto. Il custode autorizza l’accesso. In realtà il varco resta chiuso.'
        a='Il varco resta aperto. Il custode autorizza l’accesso [F1].'
        self.assertFalse(assess(a,[p(t)],lambda *_:True,scope_policy='notice').accepted)
        self.assertTrue(assess(a,[p(t)],lambda *_:True,scope_policy='literal').accepted)
        self.assertTrue(assess(a,[p(t)],lambda *_:True,scope_policy='shared').accepted)
    def test_profile_freeze(self):
        old={};new={};activate('rag_quality_004_concise',old);activate('rag_quality_005',new)
        self.assertEqual({k:v for k,v in old.items() if k!='SLR_RAG_GENERATION_004'},
                         {k:v for k,v in new.items() if k not in ('SLR_RAG_GENERATION_004','SLR_RAG_QUALITY_005')})
        args,profile=consume_args(['slr','--rag-quality-005'],new)
        self.assertEqual((args,profile),(['slr'],'rag_quality_005'))
        self.assertEqual(new['SLR_RAG_GENERATION_004'],'concise_scoped');self.assertEqual(new['SLR_RAG_QUALITY_005'],'1')
        activate('legacy',new);self.assertEqual(new,{})
    def test_fixture_gold_and_actual_retrieval(self):
        fixture=json.loads(FIXTURE.read_text(encoding='utf-8'));gold=json.loads(GOLD.read_text(encoding='utf-8'))
        self.assertEqual(len(fixture['documents']),128);self.assertEqual(len(fixture['cases']),16)
        self.assertEqual(set(gold),{c['id'] for c in fixture['cases']})
        with TemporaryDirectory() as td,patch.dict(os.environ):
            out=Path(td);report={};docs,cases=prepare(out,fixture,gold,8,report=report)
            self.assertEqual(report['documents'],128);self.assertEqual(report['prepared_cases'],8)
            self.assertTrue(report['structured_chunking']);self.assertEqual(report['retrieval_embedding'],'BM25 diagnostic only')
            self.assertEqual(report['coverage']['indexed'],report['required_evidence'])
            records=json.loads((out/'contexts.json').read_text(encoding='utf-8'))
            self.assertTrue(all({t['purpose'] for t in r['retrieval_trace']}=={'evidence','discovery'} for r in records))
            case,hits,ctx,prompts=cases[0];passages=json.loads(ctx)
            ref=next(p['ref'] for p in passages if p['source']=='torre_sedimenti.pdf')
            response=f'I campioni di sedimenti della Torre sono conservati a 4 °C [{ref}].'
            for strategy in STRATEGIES:
                self.assertIn(ctx,prompts[strategy]);self.assertIn(case['question'],prompts[strategy]);b=FakeBackend(response)
                r=execute_case(b,docs,case,hits,ctx,prompts,strategy,Event())
                self.assertEqual(r['status'],'ok',r);self.assertEqual(b.calls,1);self.assertEqual(r['raw'],response);self.assertEqual(r['final'],response)
            self.assertIn('Non ho informazioni sufficienti per il resto.',prompts['concise_scoped'])
            b=FakeBackend(RuntimeError('simulated runtime failure'));r=execute_case(b,docs,case,hits,ctx,prompts,'current',Event());self.assertEqual(r['status'],'error');self.assertEqual(r['calls'],1)
    def test_empty_context_no_generation(self):
        with TemporaryDirectory() as td:
            b=FakeBackend('not used');case=dict(id='N',group='negative',question='Quanto costa?');ctx='[]'
            prompts={s:prompt_for(s,ctx,case['question'],'baseline') for s in STRATEGIES}
            r=execute_case(b,Path(td),case,[],ctx,prompts,'concise_scoped',Event())
            self.assertEqual((r['status'],r['calls'],r['final'],r['baseline']),('no_context',0,ABSTAIN,ABSTAIN));self.assertEqual(b.calls,0)
    def test_notice_route_and_review(self):
        from tools.pilot_rag_004 import make_engine
        with TemporaryDirectory() as td:
            d=Path(td);t='Il costo è di 12 euro.';f=d/'source.txt';f.write_text(t,encoding='utf-8');hit=dict(source_file=f.name,text=t,page_number=None,chunk_index=0)
            case=dict(id='M',group='medium',question='Quanto costa e quanto dura?');a='Il costo è di 12 euro [F1]. Non ho informazioni sufficienti per il resto.'
            b=FakeBackend(a);e=make_engine(b,d);ctx=e.build_context([hit],question=case['question']);current=e.build_prompt(ctx,case['question']);prompts={s:prompt_for(s,ctx,case['question'],current) for s in STRATEGIES}
            row=execute_case(b,d,case,[hit],ctx,prompts,'concise_scoped',Event());self.assertEqual(row['status'],'ok',row);self.assertEqual(row['final'],a);self.assertEqual(row['baseline'],ABSTAIN);self.assertEqual(b.calls,1)
            review_packet(d,[row],[(case,[hit],ctx,prompts)],{'M':dict(expected=['12 euro'],missing=['durata'])});r=json.loads((d/'review_blind.json').read_text());self.assertEqual(len(r),3);self.assertTrue(all('strategy' not in x for x in r))
            (d/'report.json').write_text(json.dumps({'real_inference':False}),encoding='utf-8')
            with self.assertRaises(ValueError):score(d,d/'review_blind.json')

if __name__=='__main__':unittest.main()
