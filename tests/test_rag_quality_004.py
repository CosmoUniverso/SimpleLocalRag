import json
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from types import SimpleNamespace

from src.rag_generation_004 import STRATEGIES, prompt_for
from src.release_profile_0270 import consume_args, activate
from tools.pilot_rag_004 import FIXTURE, GOLD, prepare, execute_case, review_packet


class FakeBackend:
    context_size=16384
    max_tokens=1024
    last_trace={}
    def __init__(self, answer):
        self.answer=answer
        self.calls=0
    def generate_stream(self,prompt,model,*,cancel_event=None):
        self.calls+=1
        if isinstance(self.answer,Exception): raise self.answer
        return self.answer


class RAG004(unittest.TestCase):
    def test_profile(self):
        for flag, strategy in [('--rag-quality-004','evidence_first'),('--rag-quality-004-concise','concise')]:
            env={'SLR_RAG_QUALITY_001':'1'}
            args,_=consume_args(['slr',flag],env)
            self.assertEqual(args,['slr'])
            self.assertEqual(env['SLR_RAG_GENERATION_004'],strategy)
            self.assertEqual(env['SLR_RAG_QUALITY_003'],'1')
            self.assertNotIn('SLR_RAG_QUALITY_001',env)
            activate('rag_quality_003',env)
            self.assertNotIn('SLR_RAG_GENERATION_004',env)
            activate('legacy',env);self.assertEqual(env,{})

    def test_fixture_and_budget(self):
        fixture=json.loads(FIXTURE.read_text(encoding='utf-8'));gold=json.loads(GOLD.read_text(encoding='utf-8'))
        self.assertEqual(set(gold),{c['id'] for c in fixture['cases']})
        for k in (8,16):
            self.assertEqual({g:sum(c['group']==g for c in fixture['cases'][:k]) for g in ('direct','medium','vague','negative')}, {g:k//4 for g in ('direct','medium','vague','negative')})
        with TemporaryDirectory() as td:
            docs,cases=prepare(Path(td),FakeBackend(''),fixture,16)
            for case,chunks,context,prompts in cases:
                self.assertEqual(len(set(prompts.values())),3)
                for prompt in prompts.values():
                    self.assertIn(context,prompt)
                    self.assertIn(case['question'],prompt)
                self.assertEqual(prompt_for('current',context,case['question'],prompts['current']),prompts['current'])

    def test_real_route_paired_and_raw_on_error(self):
        with TemporaryDirectory() as td:
            out=Path(td);docs,cases=prepare(out,FakeBackend(''),json.loads(FIXTURE.read_text(encoding='utf-8')),8)
            case,chunks,context,prompts=cases[0]
            rows=[]
            for strategy in STRATEGIES:
                b=FakeBackend('La pressa Orsa lavora a 42 bar [F1].')
                row=execute_case(b,docs,case,chunks,context,prompts,strategy,Event())
                self.assertEqual(b.calls,1);self.assertEqual(row['status'],'ok',row)
                self.assertEqual(row['final'],row['raw']);rows.append(row)
            b=FakeBackend('La pressa Orsa lavora a 99 bar [F1].')
            row=execute_case(b,docs,case,chunks,context,prompts,'current',Event())
            self.assertEqual(row['final'],'Non ho informazioni sufficienti');self.assertIn('99 bar',row['raw'])
            b=FakeBackend(RuntimeError('simulated runtime failure'))
            row=execute_case(b,docs,case,chunks,context,prompts,'current',Event())
            self.assertEqual(row['status'],'error');self.assertEqual(row['calls'],1);self.assertIsNone(row['raw'])
            review_packet(out,rows,cases)
            review=json.loads((out/'review_blind.json').read_text(encoding='utf-8'))
            self.assertEqual(len(review),6);self.assertTrue(all('strategy' not in r and r['correct'] is None for r in review))

    def test_scoring_requires_real_and_complete_review(self):
        from tools.score_rag_004 import score
        from tools.pilot_rag_004 import write_json, append_json
        with TemporaryDirectory() as td:
            out=Path(td);docs,cases=prepare(out,FakeBackend(''),json.loads(FIXTURE.read_text(encoding='utf-8')),8)
            case,chunks,context,prompts=cases[0]
            row=execute_case(FakeBackend('La pressa Orsa lavora a 42 bar [F1].'),docs,case,chunks,context,prompts,'current',Event())
            append_json(out/'generations.jsonl',row);review_packet(out,[row],cases)
            review=out/'review_blind.json';write_json(out/'report.json',{'real_inference':False})
            with self.assertRaises(ValueError):score(out,review)
            # Synthetic exercise of the aggregator only; never export as pilot evidence.
            write_json(out/'report.json',{'real_inference':True})
            with self.assertRaises(ValueError):score(out,review)
            ratings=json.loads(review.read_text(encoding='utf-8'))
            for r in ratings:r.update(correct=True,complete=True,supported=True,citations_correct=True,appropriate_abstention=False)
            write_json(review,ratings);result=score(out,review)
            self.assertEqual(result['arms']['current']['total_success'],1)
            self.assertEqual(result['arms']['current']['total_n'],8)
            self.assertEqual(result['arms']['current']['direct']['errors_or_missing'],1)

if __name__=='__main__':unittest.main()
