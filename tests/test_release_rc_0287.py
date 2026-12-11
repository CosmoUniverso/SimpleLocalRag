import json
import subprocess
import unittest
from threading import Event
from unittest.mock import Mock, patch

from src.evidence_verifier import ABSTAIN
from src.rc_generation_0287 import answer
from src.rag_engine import RAGEngine
from src.release_profile_0270 import consume_args, activate
from src.owned_bonsai_0287 import OwnedBonsaiBackend, PORT, frozen_transport
from lab.local_api_0277 import LocalAPIError
from src.streaming_process import GenerationCancelled

class RC(unittest.TestCase):
    def engine(self, text='Il ciclo dura 42 secondi [F1].', original=True):
        engine=object.__new__(RAGEngine)
        passage='Il ciclo dura 42 secondi.'
        engine.build_context=Mock(return_value=json.dumps([{'ref':'F1','source':'a.txt','text':passage,'exact_quote':passage,'verified':True}]))
        engine.build_prompt=Mock(return_value='prompt')
        engine._original_proof_0233=Mock(return_value=original)
        engine.backend=Mock();engine.backend.generate_stream.return_value=text
        engine.model='m';engine.release_generation_0287=True
        engine.retrieve=Mock(return_value=[{'id':1,'source_file':'a.txt'}])
        return engine
    def test_explicit_profile(self):
        env={'SLR_AUDIT_0224':'1','SLR_RC_API_0287':'0'}
        self.assertEqual(consume_args(['slr','--release-rc-0287'],env),(['slr'],'release_rc_0287'))
        self.assertEqual(set(env),{'SLR_RC_API_0287','SLR_RC_GENERATION_0287','SLR_RC_RETRIEVAL_0286','SLR_STRUCTURED_CHUNKING','SLR_NUMPY_EXACT'})
        activate('legacy',env);self.assertEqual(env,{})
    def test_core_direct_once(self):
        e=self.engine();output=[];a,h=e.answer_stream('Quanto?',output.append,Event())
        self.assertEqual(a,'Il ciclo dura 42 secondi [F1].');self.assertEqual(output,[a]);self.assertEqual(h,e.retrieve.return_value)
        self.assertEqual(e.backend.generate_stream.call_count,1)
        e.backend.generate_judgement.assert_not_called();self.assertEqual(e.last_hybrid_0266,'accepted_unverified_semantics')
    def test_reject_before_display(self):
        for text,original in [('Il ciclo dura 41 secondi [F1].',True),('Il ciclo dura 42 secondi [F1].',False),('Il ciclo dura 42 secondi [F9].',True)]:
            with self.subTest(text=text,original=original):
                e=self.engine(text,original);out=[]
                self.assertEqual(e.answer_stream('Quanto?',out.append,Event()),(ABSTAIN,[]));self.assertEqual(out,[ABSTAIN])
    def test_punctuated_abstention(self):
        e=self.engine(ABSTAIN+'.');self.assertEqual(e.answer('Quanto?'),(ABSTAIN,[]))
    def test_cancel_and_empty(self):
        e=self.engine();ev=Event();ev.set()
        with self.assertRaises(GenerationCancelled):e.answer_stream('Quanto?',Mock(),ev)
        e.backend.generate_stream.assert_not_called()
        self.assertEqual(answer(e,'Quanto?',[]),(ABSTAIN,[]))
    def test_owned_transport_rejects_other_process(self):
        b=object.__new__(OwnedBonsaiBackend);b.process=Mock(pid=42);b.process.poll.return_value=None;b.bridge=None
        with patch('src.owned_bonsai_0287.listeners',return_value={(43,'127.0.0.1')}),patch('src.owned_bonsai_0287.request_json') as send:
            with self.assertRaises(LocalAPIError):b._owned_transport(PORT,'GET','/health',None,1)
            send.assert_not_called()
    def test_owned_transport_checks_after(self):
        b=object.__new__(OwnedBonsaiBackend);b.process=Mock(pid=42);b.process.poll.return_value=None;b.bridge=None
        with patch('src.owned_bonsai_0287.listeners',side_effect=[{(42,'127.0.0.1')},{(42,'0.0.0.0')}]),patch('src.owned_bonsai_0287.request_json',return_value={'status':'ok'}) as send:
            with self.assertRaises(LocalAPIError):b._owned_transport(PORT,'GET','/health',None,1)
            send.assert_called_once()
    def test_bridge_endpoint(self):
        with patch('src.owned_bonsai_0287.subprocess.run') as run:
            with self.assertRaises(LocalAPIError):frozen_transport('b.exe',8080,'GET','/health',None,1)
            with self.assertRaises(LocalAPIError):frozen_transport('b.exe',PORT,'GET','/other',None,1)
            run.assert_not_called()
    def test_close_only_owned_process(self):
        b=object.__new__(OwnedBonsaiBackend);proc=Mock();proc.poll.return_value=None;b.process=proc
        b.close();proc.terminate.assert_called_once();proc.wait.assert_called_once_with(timeout=10);self.assertIsNone(b.process)
    def test_fixture(self):
        from tempfile import TemporaryDirectory
        from pathlib import Path
        from src.rc_smoke_0287 import fixture
        from src.pdf_indexer import FileIndexer
        with TemporaryDirectory() as td:
            p=Path(td);docs=p/'docs';docs.mkdir();cases=fixture(docs)
            self.assertEqual(len(cases),8);self.assertEqual(len(list(docs.iterdir())),14)
            ix=FileIndexer(p/'test.db',root_dir=docs);ix.init_db()
            for f in docs.iterdir():ix.index_file(f)
