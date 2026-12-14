"""Targeted relocation tests: no model calls and no real workspace changes."""
import hashlib
import json
from pathlib import Path
import shutil
import tempfile
import unittest
from contextlib import contextmanager, ExitStack, closing
from types import SimpleNamespace
from unittest.mock import patch

from src.workspace_references import WorkspaceReferences, WorkspaceReferenceError, ensure_origin, ORIGIN, INTERNAL, EXTERNAL
from src.settings_loader import load_settings, save_setting
from src.source_selection import SourceSelection
from src.sqlite_utils import connect_db, configure_database_security
from src.model_manager import ModelManager
from src.pdf_indexer import FileIndexer
from src.pdf_watcher import FileWatcher
from src.rag_provenance_003 import PassageProof
from src.rag_engine import RAGEngine
from src.app_controller import AppController


class Backend:
    def list_models(self):
        return ['fixture-model']
    def generate(self, *args, **kwargs):
        raise AssertionError('Inference forbidden in relocation test')
    def generate_stream(self, *args, **kwargs):
        raise AssertionError('Inference forbidden in relocation test')


class RelocationTests(unittest.TestCase):
    def setUp(self):
        configure_database_security('none')
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.base = Path(self.temp.name).resolve()
        self.old = self.base/'Portatile È'
        self.old.mkdir()
        self.docs = self.old/'pdf_docs'
        self.docs.mkdir()
        self.doc = self.docs/'Aurora.txt'
        self.text = 'Laboratorio Aurora. La durata del ciclo è 46 secondi.'
        self.doc.write_text(self.text, encoding='utf-8')
        (self.docs/'Other.txt').write_text('Non selezionato.', encoding='utf-8')
        self.external = self.base/'Esterno'
        self.external.mkdir()
        self.model = self.old/'models'/'custom.gguf'
        self.model.parent.mkdir()
        self.model.write_bytes(b'fixture only')
        self.db = self.old/'knowledge.db'
        self.settings = self.old/'settings.json'
        self.settings.write_text(json.dumps({'remember_documents_folder':True,'generation_model_files':[str(self.model)],'generation_model_directories':[str(self.external)],'unknown_future_setting':7},ensure_ascii=False),encoding='utf-8')
        (self.old/'selected_folder.txt').write_text(str(self.docs),encoding='utf-8')
        self.new = self.base/'Trasferito À'

    def move(self, *, retain=False):
        shutil.copytree(self.old,self.new)
        if not retain:
            shutil.rmtree(self.old)
        return WorkspaceReferences.load(self.new)

    def selection(self, refs=None, root=None, db=None):
        return SourceSelection(root or self.docs, str(db or self.db), workspace=refs)

    @contextmanager
    def controller(self, root):
        import src.app_controller as c
        with ExitStack() as stack:
            for k,v in {'APP_ROOT':root,'DB_PATH':str(root/'knowledge.db'),'PDF_FOLDER':str(root/'pdf_docs'),'SETTINGS_CONFIG_FILE':str(root/'settings.json'),'SETTINGS_FOLDER_FILE':str(root/'selected_folder.txt'),'SETTINGS_MODEL_FILE':str(root/'selected_model.txt'),'REMEMBER_DOCUMENTS_FOLDER':True}.items():
                stack.enter_context(patch.object(c,k,v))
            stack.enter_context(patch.object(c,'create_embedding_backend',return_value=None))
            stack.enter_context(patch.object(AppController,'_discover_reranker',return_value=None))
            stack.enter_context(patch.object(AppController,'_discover_secondary_embeddings',return_value=None))
            yield AppController(backend=Backend())

    def test_legacy_internal_and_external_paths_preserved_read_only(self):
        self.selection().add(self.doc)
        ensure_origin(self.old)
        files = {f.relative_to(self.old):f.read_bytes() for f in self.old.rglob('*') if f.is_file()}
        refs=self.move()
        settings,warnings=load_settings(self.new/'settings.json')
        self.assertEqual(settings['generation_model_files'],[str(self.new/'models'/'custom.gguf')])
        self.assertEqual(settings['generation_model_directories'],[str(self.external)])
        self.assertEqual(refs.resolve((self.new/'selected_folder.txt').read_text(encoding='utf-8')),str(self.new/'pdf_docs'))
        sel=self.selection(refs,self.new/'pdf_docs',self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[('Aurora.txt','file')]))
        self.assertFalse(sel.permits(self.new/'pdf_docs'/'Other.txt'))
        self.assertEqual({f.relative_to(self.new):f.read_bytes() for f in self.new.rglob('*') if f.is_file()},files)

    def test_multiple_moves_and_new_internal_writes(self):
        refs=ensure_origin(self.old)
        self.selection(refs).add(self.doc)
        refs=self.move()
        new_model=self.new/'models'/'custom.gguf'
        save_setting(self.new/'settings.json','generation_model_files',[str(new_model),str(self.external/'outside.gguf')])
        self.assertEqual(json.loads((self.new/'settings.json').read_text(encoding='utf-8'))['generation_model_files'],[str(self.model),EXTERNAL+str(self.external/'outside.gguf')])  # unchanged legacy identity is retained
        third=self.base/'Terza';self.new.rename(third)
        third_refs=WorkspaceReferences.load(third)
        self.assertEqual(load_settings(third/'settings.json')[0]['generation_model_files'],[str(third/'models'/'custom.gguf'),str(self.external/'outside.gguf')])
        self.assertEqual(self.selection(third_refs,third/'pdf_docs',third/'knowledge.db').get_selection(),('selected',[('Aurora.txt','file')]))

    def test_new_path_registration_after_move_is_relative(self):
        ensure_origin(self.old);refs=self.move();model=self.new/'models'/'second.gguf';model.write_bytes(b'fixture')
        save_setting(self.new/'settings.json','generation_model_files',[str(model)])
        self.assertEqual(json.loads((self.new/'settings.json').read_text(encoding='utf-8'))['generation_model_files'],[INTERNAL+'models/second.gguf'])

    def test_legacy_external_inside_new_root_remains_external(self):
        nested=self.base/'Destination';nested.mkdir();external=nested/'external';external.mkdir();m=external/'external.gguf';m.write_bytes(b'fixture')
        save_setting(self.settings,'generation_model_files',[str(m)]);ensure_origin(self.old)
        refs=WorkspaceReferences(nested,str(self.old))
        self.assertTrue(refs.is_external(str(m)));self.assertEqual(refs.resolve(str(m)),str(m))
        raw=json.loads(self.settings.read_text(encoding='utf-8'));(nested/'settings.json').write_text(json.dumps(raw))
        save_setting(nested/'settings.json','generation_model_files',[str(m)])
        self.assertEqual(json.loads((nested/'settings.json').read_text(encoding='utf-8'))['generation_model_files'],[str(m)])

    def test_restart_default_all_cannot_override_last_active_selected(self):
        refs=ensure_origin(self.old);s=self.selection(refs);s.use_all();other=self.external/'Outside.txt';other.write_text('fixture')
        s.set_root(self.external,external=True);s.add(other)
        s=self.selection(refs);self.assertEqual(s.get_selection(),('selected',[]));self.assertTrue(s.needs_reselection)
        s.use_all();self.assertEqual(s.get_selection()[0],'all')

    def test_old_root_still_exists_internal_not_old_path(self):
        ensure_origin(self.old)
        refs=self.move(retain=True)
        self.assertEqual(refs.resolve(str(self.doc)),str(self.new/'pdf_docs'/'Aurora.txt'))
        self.assertEqual(refs.resolve(EXTERNAL+str(self.doc)),str(self.doc))

    def test_unrecorded_move_requires_selection(self):
        self.selection().add(self.doc)
        refs=self.move()
        sel=self.selection(refs,self.new/'pdf_docs',self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[]))
        self.assertTrue(sel.needs_reselection)
        self.assertEqual(sel.scan_entries(),())
        self.assertFalse(sel.permits(self.new/'pdf_docs'/'Other.txt'))

    def test_unrecorded_move_empty_selected_not_all(self):
        sel=self.selection();sel.add(self.doc);sel.remove('Aurora.txt')
        refs=self.move()
        sel=self.selection(refs,self.new/'pdf_docs',self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[]));self.assertTrue(sel.needs_reselection)

    def test_recorded_empty_selected_and_explicit_all(self):
        refs=ensure_origin(self.old);sel=self.selection(refs);sel.add(self.doc);sel.remove('Aurora.txt')
        refs=self.move();sel=self.selection(refs,self.new/'pdf_docs',self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[]));self.assertFalse(sel.needs_reselection)
        sel.use_all();self.assertEqual(sel.get_selection()[0],'all')

    def test_conflict_alias_does_not_prefer_all(self):
        ensure_origin(self.old);self.selection().add(self.doc)
        refs=self.move();db=self.new/'knowledge.db';root=self.new/'pdf_docs'
        with closing(connect_db(db)) as c, c:
            c.execute('INSERT INTO source_selection_mode VALUES (?,?)',(str(root),'all'))
        sel=self.selection(refs,root,db)
        self.assertEqual(sel.get_selection(),('selected',[]));self.assertTrue(sel.needs_reselection)
        sel.add(root/'Other.txt');self.assertEqual(sel.get_selection(),('selected',[('Other.txt','file')]))

    def test_new_absolute_alias_alone_not_trusted(self):
        ensure_origin(self.old);self.selection().add(self.doc)
        refs=self.move();db=self.new/'knowledge.db';root=self.new/'pdf_docs'
        with closing(connect_db(db)) as c, c:
            c.execute('DELETE FROM source_selection_mode');c.execute('DELETE FROM source_selection')
            c.execute('INSERT INTO source_selection_mode VALUES (?,?)',(str(root),'all'))
        self.assertEqual(self.selection(refs,root,db).get_selection(),('selected',[]))

    def test_missing_source_not_silently_removed(self):
        refs=ensure_origin(self.old);self.selection(refs).add(self.doc)
        refs=self.move();(self.new/'pdf_docs'/'Aurora.txt').unlink()
        sel=self.selection(refs,self.new/'pdf_docs',self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[]));self.assertTrue(sel.needs_reselection)

    def test_external_selection_stays_external(self):
        refs=ensure_origin(self.old);external_doc=self.external/'Outside.txt';external_doc.write_text('external')
        sel=self.selection(refs,self.external);sel.add(external_doc)
        refs=self.move();sel=self.selection(refs,self.external,self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[('Outside.txt','file')]))

    def test_old_internal_alias_not_external_authorization(self):
        ensure_origin(self.old);self.selection().add(self.doc)
        refs=self.move(retain=True)
        sel=self.selection(refs,self.docs,self.new/'knowledge.db')
        self.assertEqual(sel.get_selection(),('selected',[]));self.assertTrue(sel.needs_reselection)

    def test_malformed_refs_fail_closed(self):
        refs=ensure_origin(self.old)
        for val in (INTERNAL+'../outside',INTERNAL+'C:/outside',INTERNAL+'/outside',EXTERNAL+'relative'):
            with self.subTest(val=val),self.assertRaises(WorkspaceReferenceError):refs.resolve(val)
        raw=json.loads(self.settings.read_text(encoding='utf-8'));raw[ORIGIN]=None;self.settings.write_text(json.dumps(raw))
        with self.assertRaises(WorkspaceReferenceError):WorkspaceReferences.load(self.old)
        with self.assertRaises(WorkspaceReferenceError):load_settings(self.settings)

    def test_anchor_write_failure_preserves_config(self):
        before=self.settings.read_bytes()
        with patch('src.workspace_references.os.replace',side_effect=OSError('injected')):
            with self.assertRaises(OSError):ensure_origin(self.old)
        self.assertEqual(self.settings.read_bytes(),before)
        self.assertFalse(list(self.old.glob('.settings.json.*.tmp')))

    def test_selection_recovery_transaction_rollback(self):
        ensure_origin(self.old);self.selection().add(self.doc)
        refs=self.move();db=self.new/'knowledge.db';root=self.new/'pdf_docs'
        c=connect_db(db)
        try:
            with c:
                c.execute('INSERT INTO source_selection_mode VALUES (?,?)',(str(root),'all'))
                c.execute("CREATE TRIGGER reject_choice BEFORE INSERT ON source_selection BEGIN SELECT RAISE(ABORT,'test failure'); END")
            before=(c.execute('SELECT * FROM source_selection_mode ORDER BY root').fetchall(),c.execute('SELECT * FROM source_selection ORDER BY root').fetchall(),c.execute('SELECT * FROM source_selection_active').fetchall())
            sel=self.selection(refs,root,db)
            with self.assertRaises(Exception):sel.add(root/'Other.txt')
            after=(c.execute('SELECT * FROM source_selection_mode ORDER BY root').fetchall(),c.execute('SELECT * FROM source_selection ORDER BY root').fetchall(),c.execute('SELECT * FROM source_selection_active').fetchall())
            self.assertEqual(before,after);self.assertEqual(sel.get_selection(),('selected',[]))
        finally:c.close()

    def test_real_controller_reopens_legacy_workspace_and_provenance(self):
        self.selection().add(self.doc)
        with closing(connect_db(self.db)) as con,con:
            con.execute('DROP TABLE source_selection_active')  # genuine pre-upgrade schema
        ix=FileIndexer(str(self.db),root_dir=self.docs);ix.init_db();ix.index_file(self.doc)
        with self.controller(self.old) as c:
            self.assertTrue(c.workspace.recorded);self.assertEqual(c.get_selected_document_sources(),('selected',[('Aurora.txt','file')]))
        self.move()
        with self.controller(self.new) as c:
            self.assertEqual(Path(c.get_documents_folder()),self.new/'pdf_docs')
            self.assertEqual(c.get_selected_document_sources(),('selected',[('Aurora.txt','file')]))
            self.assertFalse(c.source_reselection_message());self.assertEqual(len(c.rag.chunks),1)
            ch=c.rag.chunks[0];proof=PassageProof(c.rag.chunks,[{'ref':'F1','source':'Aurora.txt','page':ch['page_number'],'chunk':ch['chunk_index'],'text':ch['text']}],c.rag._resolve_source_path)
            self.assertTrue(proof('F1',self.text));self.assertTrue(proof.finish())
            with self.assertRaises((ValueError,OSError)):c.rag.authorize_source_uri(self.doc.as_uri())

    def test_real_controller_blocks_ambiguous_folder_until_explicit_choice(self):
        self.selection().add(self.doc);self.move(retain=True)
        with self.controller(self.new) as c:
            self.assertTrue(c._folder_reselection_required)
            self.assertEqual(c.get_selected_document_sources(),('selected',[]))
            for method in (lambda:c.ask('test'),lambda:c.search_sources('test'),lambda:c.update_db(),lambda:c.use_all_document_sources()):
                with self.assertRaises(ValueError):method()
            c.set_documents_folder(self.new/'pdf_docs')
            self.assertEqual(c.get_selected_document_sources(),('selected',[]))
            c.add_document_source(self.new/'pdf_docs'/'Aurora.txt')
            self.assertEqual(c.get_selected_document_sources(),('selected',[('Aurora.txt','file')]))
            c.update_db();self.assertEqual({ch['source_file'] for ch in c.rag.chunks},{'Aurora.txt'})

    def test_recovery_does_not_auto_all_on_new_root(self):
        with self.controller(self.old) as c:
            c.add_document_source(self.doc)
            c.set_documents_folder(self.external)
            self.assertEqual(c.get_selected_document_sources(),('selected',[]))
            self.assertTrue(c.source_selection.needs_reselection)
            c.use_all_document_sources();self.assertEqual(c.get_selected_document_sources()[0],'all')

    def test_cached_excluded_source_cannot_be_queried_after_move(self):
        refs=ensure_origin(self.old);sel=self.selection(refs);sel.add(self.doc)
        ix=FileIndexer(str(self.db),root_dir=self.docs);ix.init_db()
        watcher=FileWatcher(self.docs,str(self.db))
        for doc in (self.doc,self.docs/'Other.txt'):
            version=ix.index_file(doc);watcher.mark_processed(doc,expected=version)
        self.move()
        with self.controller(self.new) as c:
            self.assertTrue(c._selection_reindex_required)
            with self.assertRaises(ValueError):c.search_sources('test')
            with self.assertRaises(ValueError):c.ask('test')
            with self.assertRaises(ValueError):c.ask_stream('test',None,None)
            c.update_db()
            self.assertEqual({ch['source_file'] for ch in c.rag.chunks},{'Aurora.txt'})
            self.assertFalse(c.source_reselection_message())

    def test_missing_external_folder_does_not_fall_back_to_all(self):
        refs=ensure_origin(self.old);outside=self.external/'Outside.txt';outside.write_text('fixture')
        self.selection(refs,self.external).add(outside)
        (self.old/'selected_folder.txt').write_text(EXTERNAL+str(self.external))
        self.move();shutil.rmtree(self.external)
        with self.controller(self.new) as c:
            self.assertTrue(c._folder_reselection_required)
            self.assertEqual(c.get_selected_document_sources(),('selected',[]))
            with self.assertRaises(ValueError):c.use_all_document_sources()

    def test_settings_replace_failure_preserves_entire_config(self):
        ensure_origin(self.old);before=self.settings.read_bytes()
        with patch('src.workspace_references.os.replace',side_effect=OSError('injected')):
            with self.assertRaises(OSError):save_setting(self.settings,'generation_model_files',[str(self.external/'different.gguf')])
        self.assertEqual(before,self.settings.read_bytes())

    def test_malformed_selected_relative_path_blocks_all(self):
        refs=ensure_origin(self.old);sel=self.selection(refs);sel.add(self.doc)
        with closing(connect_db(self.db)) as c,c:
            c.execute("UPDATE source_selection SET relative_path='../Outside.txt'")
        self.assertEqual(sel.get_selection(),('selected',[]));self.assertTrue(sel.needs_reselection)
        self.assertFalse(sel.permits(self.docs/'Other.txt'))

    def test_failed_folder_transaction_preserves_config_and_selection(self):
        with self.controller(self.old) as c:
            c.add_document_source(self.doc)
            before=(self.old/'selected_folder.txt').read_bytes(),self.settings.read_bytes()
            with closing(connect_db(self.db)) as con:
                active=con.execute('SELECT * FROM source_selection_active').fetchall()
            with patch.object(SourceSelection,'_set_active',side_effect=OSError('injected')):
                with self.assertRaises(OSError):c.set_documents_folder(self.external)
            self.assertEqual(((self.old/'selected_folder.txt').read_bytes(),self.settings.read_bytes()),before)
            with closing(connect_db(self.db)) as con:
                self.assertEqual(con.execute('SELECT * FROM source_selection_active').fetchall(),active)
            with self.assertRaises(ValueError):c.ask('test')
        with self.controller(self.old) as c:
            self.assertEqual(c.get_selected_document_sources(),('selected',[('Aurora.txt','file')]))
            self.assertEqual(Path(c.get_documents_folder()),self.docs)

    def test_explicit_folder_and_selection_persist_in_one_db(self):
        with self.controller(self.old) as c:
            c.add_document_source(self.doc)
            before=(self.old/'selected_folder.txt').read_bytes()
            other=self.external/'Outside.txt';other.write_text('fixture')
            c.set_documents_folder(self.external);c.add_document_source(other)
            self.assertEqual((self.old/'selected_folder.txt').read_bytes(),before)
        self.move()
        with self.controller(self.new) as c:
            self.assertEqual(Path(c.get_documents_folder()),self.external)
            self.assertEqual(c.get_selected_document_sources(),('selected',[('Outside.txt','file')]))

    def test_internal_default_linklike_path_rejected(self):
        from src import workspace_references as refs_module
        original=refs_module.linklike
        with patch.object(refs_module,'linklike',side_effect=lambda p:p==self.docs or original(p)):
            with self.assertRaises(WorkspaceReferenceError):
                with self.controller(self.old):pass

    def test_ambiguous_model_hash_does_not_choose_old_copy(self):
        ensure_origin(self.old);old_id='gguf:'+hashlib.sha256(str(self.model).encode()).hexdigest()[:24]
        (self.old/'selected_model.txt').write_text(old_id)
        refs=self.move(retain=True);new_model=self.new/'models'/'custom.gguf';new_id='gguf:'+hashlib.sha256(str(new_model).encode()).hexdigest()[:24]
        b=SimpleNamespace(list_models=lambda:[old_id,new_id],_catalog={old_id:SimpleNamespace(path=self.model),new_id:SimpleNamespace(path=new_model)})
        m=ModelManager(b,str(self.new/'selected_model.txt'),workspace=refs)
        self.assertEqual(m.get_model(),'');self.assertTrue(m.needs_reselection)

    def test_model_absolute_id_relocated_and_missing_requires_selection(self):
        ensure_origin(self.old);(self.old/'selected_model.txt').write_text(str(self.model),encoding='utf-8')
        refs=self.move();new_model=str(self.new/'models'/'custom.gguf')
        b=SimpleNamespace(list_models=lambda:[new_model,'other-model'])
        m=ModelManager(b,str(self.new/'selected_model.txt'),workspace=refs)
        self.assertEqual(m.get_model(),new_model)
        b.list_models=lambda:['other-model'];self.assertEqual(m.get_model(),'');self.assertTrue(m.needs_reselection)
        m.set_model('other-model');self.assertEqual(m.get_model(),'other-model')

    def test_legacy_model_path_hash_relocated(self):
        ensure_origin(self.old);old_id='gguf:'+hashlib.sha256(str(self.model).encode()).hexdigest()[:24]
        (self.old/'selected_model.txt').write_text(old_id,encoding='utf-8')
        refs=self.move();new_model=self.new/'models'/'custom.gguf';new_id='gguf:'+hashlib.sha256(str(new_model).encode()).hexdigest()[:24]
        b=SimpleNamespace(list_models=lambda:[new_id],_catalog={new_id:SimpleNamespace(path=new_model)})
        m=ModelManager(b,str(self.new/'selected_model.txt'),workspace=refs)
        self.assertEqual(m.get_model(),new_id);m.set_model(new_id)
        self.assertEqual((self.new/'selected_model.txt').read_text(encoding='utf-8'),INTERNAL+'models/custom.gguf')

if __name__=='__main__':unittest.main()
