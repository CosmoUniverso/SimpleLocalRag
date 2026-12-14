import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import Mock

from src.evidence_locator import original_contains_quote
from src.evidence_verifier import ABSTAIN
from src.native_output import NativeIncompleteAnswer
from src.rag_validation_002 import assess, ACCEPT
from src.release_profile_0270 import activate, consume_args
from src.streaming_process import GenerationCancelled
import test_rag_quality_001 as fixture001
from test_rag_quality_001 import passage


class Validation002(unittest.TestCase):
    def assess(self,a,p,question='',**kwargs):
        return assess(a,p,lambda *_:True,question=question,**kwargs)

    def test_decision_classes(self):
        p=[passage('F1','Il limite è 6 kg.')]
        for a,reason,category in (
            (None,'invalid_answer','integrity_error'),
            (ABSTAIN+'.','model_abstained','model_abstention'),
            ('Il limite è 6 kg.','uncited_unit','unresolved'),
            ('Il limite è 6 kg [F2].','invalid_citations','integrity_error'),
            ('Il limite è 9 kg [F1].','quantity_support_unresolved','unresolved'),
            ('Il limite è 6 kg [F1].',ACCEPT,'semantic_unverified')):
            with self.subTest(a=a):
                d=self.assess(a,p); self.assertEqual((d.reason,d.category),(reason,category))

    def test_legacy_quantities_and_explicit_scope(self):
        for a,t,expected in (
            ('Quota 17%.','Quota 17 percento.',True),
            ('Quota 17 punti percentuali.','Quota 17%.',False),
            ('Quota -17%.','Quota 17%.',False),
            ('Durata 12 minuti.','Durata dodici minuti.',True),
            ('Durata 12 ore.','Durata dodici minuti.',False),
            ('Codice 0012.','Codice 12.',False),
            ('Ora 17:00.','Ora 17:01.',False)):
            with self.subTest(a=a):
                self.assertEqual(self.assess(a.rstrip('.')+' [F1].',[passage('F1',t)]).accepted,expected)
        p=[passage('F1','A: 18 V.'),passage('F2','B: 40 V.')]
        self.assertFalse(self.assess('A: 40 V [F1]; B: 18 V [F2].',p).accepted)
        self.assertTrue(self.assess('A: 18 V [F1]; B: 40 V [F2].',p).accepted)

    def test_source_checks_not_repeated_or_normalized(self):
        p=[passage('F1','Durata dodici minuti. Quota 17 percento.')]
        before=json.dumps(p);check=Mock(return_value=True)
        d=assess('Durata 12 minuti [F1]. Quota 17% [F1].',p,check)
        self.assertTrue(d.accepted);self.assertEqual(d.original_checks,1)
        check.assert_called_once_with('F1',p[0]['exact_quote']);self.assertEqual(json.dumps(p),before)
        self.assertEqual(self.assess('Quota 17% [F1].',p+p).reason,'duplicate_references')
        self.assertEqual(assess('Quota 17% [F1].',p,lambda *_:False).reason,'original_mismatch')
        self.assertFalse(self.assess('Quota 17% [F1].',[dict(p[0],verified=False)]).accepted)

    def test_original_file_mutation(self):
        p=[passage('F1','Il limite è 6 kg.')]
        with TemporaryDirectory() as td:
            file=Path(td)/'source.txt';file.write_text(p[0]['text'],encoding='utf-8')
            check=lambda _,quote: original_contains_quote(file,quote)
            self.assertTrue(assess('Il limite è 6 kg [F1].',p,check).accepted)
            file.write_text('Il limite è 7 kg.',encoding='utf-8')
            self.assertEqual(assess('Il limite è 6 kg [F1].',p,check).reason,'original_mismatch')

    def test_citation_syntax_and_protocol(self):
        p=[passage('F1','Quota 17%.'),passage('F2','Quota 17%.')]
        self.assertEqual(self.assess('Quota 17% [F1, F2].',p).reason,'citation_syntax_unresolved')
        self.assertFalse(self.assess('Quota 17% [F1] [F9].',p).accepted)
        self.assertFalse(self.assess('Quota 17% [F1]; altra quota.',p).accepted)
        self.assertTrue(self.assess('Quota 17%.\n[F1]',p).accepted)
        self.assertFalse(self.assess('{"risposta":"Quota 17% [F1]"}',p).accepted)
        for a in ('Devo rispondere in italiano usando solo i dati. Bozza [F1].','Maybe the user expects an answer: quota 17% [F1].'):
            with self.assertRaises(NativeIncompleteAnswer):self.assess(a,p)

    def test_explicit_temporal_scope(self):
        p=[passage('F1','Capitolo 1 - Manuale deposito\n\nDisposizione vigente.\n\nLimite 6 kg.'),passage('F2','Capitolo 1 - Manuale deposito\n\nDisposizione revocata.\n\nLimite 9 kg.')]
        for a in ('Limite vigente 9 kg [F2].','Disposizione revocata: 9 kg [F2].','Limite 6 kg [F1]. La disposizione non è revocata: 9 kg [F2].','Limite 6 kg [F1]. La disposizione revocata è applicabile oggi: 9 kg [F2].','Limite 6 kg [F1] e 9 kg [F2].'):
            with self.subTest(a=a):self.assertFalse(self.assess(a,p,'Limite oggi?').accepted)
        for a in ('Limite 6 kg [F1]. Disposizione revocata: 9 kg [F2].','Limite 6 kg [F1]; il documento revocato indica 9 kg [F2].'):
            self.assertTrue(self.assess(a,p,'Limite oggi?').accepted)
        self.assertTrue(self.assess('Disposizione revocata: 9 kg [F2].',p,'Quanto prevedeva la disposizione revocata?').accepted)
        self.assertFalse(self.assess('Disposizione revocata: 9 kg [F2].',p,'Limite oggi?').accepted)
        self.assertFalse(self.assess('Limite 6 kg [F1]. Disposizione revocata: 9 kg [F2].',p+[dict(p[0],ref='F3',source='another.txt')],'Limite oggi?').accepted)
        self.assertEqual(self.assess('Limite 6 kg [F1].',[dict(p[0],declared_status='obsolete')]).reason,'status_metadata_unresolved')

    def test_literal_is_diagnostic_not_proof(self):
        p=[passage('F1','Il varco non può restare aperto.')]
        wrong=self.assess('Il varco può restare aperto [F1].',p)
        self.assertTrue(wrong.accepted);self.assertEqual(wrong.literal_units,0)
        right=self.assess('Il varco non può restare aperto [F1].',p,'Quale materiale?')
        # Even full literal matching is not a relevance check.
        self.assertTrue(right.accepted);self.assertEqual(right.literal_units,right.units)

    def test_profile_isolation_and_default(self):
        env={'SLR_RAG_QUALITY_001':'1'}
        args,profile=consume_args(['slr','--rag-quality-002'],env)
        self.assertEqual((args,profile),(['slr'],'rag_quality_002'))
        self.assertEqual(env['SLR_RAG_QUALITY_002'],'1');self.assertNotIn('SLR_RAG_QUALITY_001',env)
        activate('rag_quality_001',env);self.assertNotIn('SLR_RAG_QUALITY_002',env)
        activate('release_rc_0287',env);self.assertNotIn('SLR_RAG_QUALITY_001',env)
        activate('legacy',env);self.assertEqual(env,{})

    def test_rc_stream_sync_and_cancel(self):
        for streaming in (False,True):
            e=fixture001.Validation001().engine(False);e.rag_quality_002=True;out=[]
            r=e.answer_stream('Quota?',out.append,Event()) if streaming else e.answer('Quota?')
            self.assertEqual(r,('Quota 17% [F1].',e.retrieve.return_value));e.backend.generate_stream.assert_called_once()
            self.assertEqual(e.last_rag_quality_002.category,'semantic_unverified')
            e.backend.generate_judgement.assert_not_called();e._original_proof_0233.assert_called_once()
            if streaming:self.assertEqual(out,[r[0]])
        e=fixture001.Validation001().engine(False);e.rag_quality_002=True;cancel=Event();cancel.set()
        with self.assertRaises(GenerationCancelled):e.answer_stream('Quota?',Mock(),cancel)
        e.backend.generate_stream.assert_not_called()

if __name__=='__main__':unittest.main()
