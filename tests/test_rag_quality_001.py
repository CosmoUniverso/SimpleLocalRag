import json
import os
import unittest
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
from unittest.mock import Mock, patch

from src.consolidated_generation_0268 import validate_answer as baseline
from src.evidence_locator import original_contains_quote
from src.evidence_verifier import ABSTAIN
from src.native_output import NativeIncompleteAnswer
from src.rag_engine import RAGEngine
from src.rag_validation_001 import comparison_text, validate_answer
from src.release_profile_0270 import activate, consume_args
from src.streaming_process import GenerationCancelled

ACCEPT='accepted_unverified_semantics'


def passage(ref, text, **kw):
    return dict(ref=ref,source=ref+'.txt',text=text,exact_quote=text,verified=True,**kw)


class Validation001(unittest.TestCase):
    # Authored development controls, deliberately not a blind holdout.
    def test_equivalent_percentages(self):
        for value in ('17','0','100','-3','+7','2,5','2.5','−4'):
            for lhs,rhs in (('%',' percento'),(' percento','%'),(' per cento','%'),('%',' per cento')):
                with self.subTest(value=value,lhs=lhs,rhs=rhs):
                    p=[passage('F1',f'Taratura: {value}{rhs}.')]
                    self.assertEqual(validate_answer(f'Taratura: {value}{lhs} [F1].',p,lambda *_:True),ACCEPT)

    def test_decimal_equivalence(self):
        self.assertEqual(validate_answer('Quota 2.5% [F1].',[passage('F1','Quota 2,5 percento.')],lambda *_:True),ACCEPT)

    def test_wrong_value_unit_sign(self):
        p=[passage('F1','Quota 17 percento. Temperatura 18 °C.')]
        for a in ('18%','-17%','17 V','17 punti percentuali','17,1%','18 percento'):
            with self.subTest(a=a):
                self.assertEqual(validate_answer(a+' [F1].',p,lambda *_:True),'unsupported_quantity')
        for source in ('Quota 17.','Quota 17 V.','Quota 17 punti percentuali.'):
            self.assertEqual(validate_answer('17 percento [F1].',[passage('F1',source)],lambda *_:True),'unsupported_quantity')

    def test_percentage_points_are_distinct(self):
        p=[passage('F1','Variazione: 3 punti percentuali.')]
        self.assertEqual(validate_answer('Variazione di 3 punti percentuali [F1].',p,lambda *_:True),ACCEPT)
        self.assertEqual(validate_answer('Variazione di -3 punti percentuali [F1].',p,lambda *_:True),'unsupported_quantity')
        self.assertEqual(validate_answer('Variazione di 3 percento [F1].',p,lambda *_:True),'unsupported_quantity')
        self.assertEqual(validate_answer('Variazione di 3 punti percentuali [F1].',[passage('F1','Variazione 3%.')],lambda *_:True),'unsupported_quantity')

    def test_do_not_transform_other_units_or_malformed_numbers(self):
        for s in ('17 punti percentuali','17 V','17%','diciassette percento','A17 percento','1.2.3 percento','12-17 percento','17 percentometri','17\npercento'):
            self.assertEqual(comparison_text(s),s)

    def test_scope_ablation_cross_clause(self):
        p=[passage('F1','Quota A 17%.'),passage('F2','Quota B 29%.')]
        a='Quota A 29% [F1]; quota B 17% [F2].'
        self.assertEqual(baseline(a,p,lambda *_:True),ACCEPT)
        self.assertEqual(validate_answer(a,p,lambda *_:True,scoped=False),ACCEPT)
        self.assertEqual(validate_answer(a,p,lambda *_:True),'unsupported_quantity')
        self.assertEqual(validate_answer('Quota A 17% [F1]; quota B 29% [F2].',p,lambda *_:True),ACCEPT)

    def test_scope_unattached_prose(self):
        p=[passage('F1','Quota A 17%.')]
        self.assertEqual(validate_answer('Quota A 17% [F1]; la quota B è uguale.',p,lambda *_:True),'invalid_citations')
        self.assertEqual(validate_answer('Quota A 17%; questa è la soglia [F1].',p,lambda *_:True),ACCEPT)

    def test_citation_guards(self):
        p=[passage('F1','Quota A 17 percento.')]
        for a in ('Quota 17%.','Quota 17% [F2].','Introduzione senza fonte. Quota 17% [F1].'):
            self.assertEqual(validate_answer(a,p,lambda *_:True),'invalid_citations')
        self.assertEqual(validate_answer('Quota 17% [F1].',p,lambda *_:False),'original_mismatch')
        self.assertEqual(validate_answer('Quota 17% [F1].',[dict(p[0],verified=False)],lambda *_:True),'original_mismatch')

    def test_original_not_normalized(self):
        p=[passage('F1','Quota A 17 percento.')];before=json.dumps(p)
        with TemporaryDirectory() as td:
            source=Path(td)/'source.txt';source.write_text(p[0]['text'],encoding='utf-8')
            check=Mock(side_effect=lambda ref,quote:original_contains_quote(source,quote))
            self.assertEqual(validate_answer('Quota 17% [F1].',p,check),ACCEPT)
            check.assert_called_once_with('F1','Quota A 17 percento.')
            self.assertEqual(json.dumps(p),before)
            source.write_text('Quota A 19 percento.',encoding='utf-8')
            self.assertEqual(validate_answer('Quota 17% [F1].',p,check),'original_mismatch')

    def test_abstention_and_protocol(self):
        p=[passage('F1','Quota A 17 percento.')]
        self.assertEqual(validate_answer(ABSTAIN+'.',p,lambda *_:True),'model_abstained')
        self.assertEqual(validate_answer('{"risposta":"Quota 17% [F1]"}',p,lambda *_:True),'invalid_answer')
        with self.assertRaises(NativeIncompleteAnswer):validate_answer('Devo rispondere in italiano usando solo i dati. Bozza [F1].',p,lambda *_:True)

    def test_temporal_existing_guard_preserved(self):
        p=[passage('F1','# Manuale impianto\nDisposizione vigente. Quota 17 percento.',declared_status='current'),passage('F2','# Manuale impianto\nDisposizione revocata. Quota 29 percento.',declared_status='obsolete')]
        self.assertEqual(validate_answer('Quota vigente 29% [F2].',p,lambda *_:True),'obsolete_citation_0267')
        self.assertEqual(validate_answer('Quota vigente 17% [F1]; la disposizione revocata riportava 29% [F2].',p,lambda *_:True),ACCEPT)
        self.assertEqual(validate_answer('Quota vigente 17% [F1]; la disposizione revocata è oggi applicabile al 29% [F2].',p,lambda *_:True),'obsolete_citation_0267')

    def test_profile_isolation_and_public_default(self):
        env={'SLR_TEMPORAL_EVIDENCE_0250':'1'}
        args,profile=consume_args(['slr','--rag-quality-001'],env)
        self.assertEqual((args,profile),(['slr'],'rag_quality_001'))
        self.assertEqual(env['SLR_RAG_QUALITY_001'],'1')
        self.assertEqual(env['SLR_RC_GENERATION_0287'],'1')
        activate('release_rc_0287',env)
        self.assertNotIn('SLR_RAG_QUALITY_001',env)
        activate('legacy',env);self.assertEqual(env,{})

    def engine(self,enabled):
        e=object.__new__(RAGEngine);e.release_generation_0287=True;e.rag_quality_001=enabled;e.model='m'
        e.build_context=Mock(return_value=json.dumps([passage('F1','Quota 17 percento.')]))
        e.build_prompt=Mock(return_value='frozen prompt');e.backend=Mock();e.backend.generate_stream.return_value='Quota 17% [F1].'
        e._original_proof_0233=Mock(return_value=True);e.retrieve=Mock(return_value=[dict(id=1,source_file='F1.txt')]);return e

    def test_rc_stream_and_sync_no_extra_inferences(self):
        for enabled in (False,True):
            for streaming in (False,True):
                with self.subTest(enabled=enabled,streaming=streaming):
                    e=self.engine(enabled);out=[]
                    result=e.answer_stream('Quota?',out.append,Event()) if streaming else e.answer('Quota?')
                    self.assertEqual(result,('Quota 17% [F1].',e.retrieve.return_value) if enabled else (ABSTAIN,[]))
                    e.backend.generate_stream.assert_called_once();e.backend.generate_judgement.assert_not_called()
                    if streaming:self.assertEqual(out,[result[0]])

    def test_cancel_still_blocks_generation(self):
        e=self.engine(True);cancel=Event();cancel.set()
        with self.assertRaises(GenerationCancelled):e.answer_stream('Quota?',Mock(),cancel)
        e.backend.generate_stream.assert_not_called()


if __name__=='__main__':unittest.main()
