"""Frozen engine parity and shared protections, no LLM inference."""
import os
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import patch

from src.public_release_090 import configure
from src.release_profile_0270 import activate, experimental_key, consume_args
from src.pdf_indexer import FileIndexer
from src.rag_engine import RAGEngine
from src.sqlite_utils import configure_database_security
from src.app_controller import AppController
from src.answer_quote_validation import sanitize_answer_quotes
from tools.package_release_092 import supplier_pin, pack_subset


class Capture:
    context_size=16384
    max_tokens=1024
    def __init__(self):self.prompts=[]
    def list_models(self):return ['fixture']
    def generate_stream(self,prompt,model=None,*,on_delta=None,**kw):
        self.prompts.append(prompt)
        answer='Il ciclo di Nadir dura 37 secondi [F1].'
        if on_delta:on_delta(answer)
        return answer


class DeliveryTests(unittest.TestCase):
    def test_exact_legacy_flags_and_transport(self):
        with patch.dict(os.environ, {'SLR_RAG_QUALITY_007':'1','SLR_RC_RETRIEVAL_0286':'1','SLR_STRUCTURED_CHUNKING':'1','SLR_RC_E5_PATH':'elsewhere','SLR_AUDIT_VERIFY':'1'}):
            target=configure(Path.cwd())
            self.assertTrue(target.is_absolute())
            wanted={};activate('legacy',wanted)
            self.assertEqual({k:v for k,v in os.environ.items() if experimental_key(k)},dict(wanted,SLR_RC_API_0287='1'))
            self.assertNotIn('SLR_RC_E5_PATH',os.environ)
            self.assertEqual(consume_args(['slr','--legacy-0270'],{}),(['slr'],'legacy'))
            self.assertEqual(os.environ['SLR_RC_API_0287'],'1')

    def test_managed_e5_contract(self):
        from src.backend_factory import create_embedding_backend
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ):
            root=Path(td);p=root/'models'/'embedding'/'multilingual-e5-small';p.mkdir(parents=True)
            configure(root)
            with patch('src.backend_factory.LLAMACPP_EMBEDDING_MODELS_DIR',str(p.parent)):
                emb=create_embedding_backend()
            self.assertEqual((emb.models_dir,emb.model,emb.device,emb.batch_size,emb.query_prefix,emb.document_prefix),(p.parent,'multilingual-e5-small','cpu',4,'query: ','passage: '))

    def test_legacy_prompt_context_and_one_call(self):
        configure_database_security('none')
        with tempfile.TemporaryDirectory() as td, patch.dict(os.environ):
            root=Path(td);docs=root/'docs';docs.mkdir();p=docs/'Nadir.txt';p.write_text('Laboratorio Nadir. La durata del ciclo di collaudo è 37 secondi.',encoding='utf-8')
            output=[]
            for i,setup in enumerate((lambda:activate('legacy'),lambda:configure(root))):
                setup();db=root/f'{i}.db';ix=FileIndexer(str(db),root_dir=docs);ix.init_db();ix.index_file(p);backend=Capture()
                e=RAGEngine(backend,db_path=str(db),top_k=4,source_root=docs,ranking_policy='neural_only',vague_hybrid_enabled=False);e.set_model('fixture')
                self.assertFalse(ix.structured_chunking);self.assertFalse(e.release_generation_0287);self.assertFalse(e.release_retrieval_0286)
                answer,hits=e.answer_stream('Quanto dura il ciclo di collaudo di Nadir?',lambda _:None,Event())
                self.assertEqual(len(backend.prompts),1);self.assertTrue(hits)
                output.append((answer,backend.prompts[0],[h['text'] for h in hits]))
                # Common GUI proof and sanitization do not certify semantic truth.
                self.assertTrue(e.verified_evidence(hits,cited_refs=[1],cited_only=True))
                self.assertIn('fonte non verificata',sanitize_answer_quotes('Test [F999]',hits,e._resolve_source_path))
                outside=root/'outside.txt';outside.write_text('non autorizzato',encoding='utf-8')
                with self.assertRaises(ValueError):e.authorize_source_uri(outside.as_uri())
            self.assertEqual(output[0],output[1])

    def test_selection_blocks_legacy_before_inference(self):
        # Shared AppController guard is independent of generation profile.
        with patch.dict(os.environ):
            configure(Path.cwd());c=object.__new__(AppController);c.workspace=object();c._folder_reselection_required=False;c._selection_reindex_required=True
            from types import SimpleNamespace
            c.source_selection=SimpleNamespace(needs_reselection=False)
            with self.assertRaises(ValueError):c.ask_stream('Domanda',lambda _:None,Event())

    def test_supplier_pin_is_frozen(self):
        pin=supplier_pin();self.assertEqual(len(pin['files']),35)
        self.assertEqual(pin['sha256'],'7c78215c3af4f62e63f2b2e360f1722fc719b0853c7ac22666483d9810613a4c')
        self.assertEqual(len({f['destination'] for f in pin['files']}),35)

    def test_archive_naming_and_exclusions(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td);root=base/'stage';root.mkdir();(root/'SimpleLocalRAG.exe').write_bytes(b'fake');(root/'vendor.dll').write_bytes(b'fake');(root/'settings.json').write_text('{}',encoding='utf-8')
            out=base/'out';rows=pack_subset(root,out,['vendor.dll']);self.assertEqual(len(rows),1)
            with zipfile.ZipFile(out/'SimpleLocalRAG-v0.9.2-win-x64.zip') as z:
                self.assertEqual(set(z.namelist()),{'SimpleLocalRAG/SimpleLocalRAG.exe','SimpleLocalRAG/settings.json'})
            (root/'private.gguf').write_bytes(b'fake')
            with self.assertRaises(ValueError):pack_subset(root,base/'bad')

if __name__=='__main__':unittest.main()
