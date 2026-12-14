"""Relocation gate on isolated fixtures, no inference, no writes to real assets/workspace.
The Windows gate requires actual SQLCipher, two distinct local volume GUIDs and
pinned CPU/GPU assets. Linux plaintext/same-volume runs are diagnostic only.
"""
import argparse
from contextlib import ExitStack, contextmanager, closing
import hashlib
import json
from pathlib import Path
import shutil
import sys
import tempfile
from unittest.mock import patch


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def inventory(root):
    return {f.relative_to(root).as_posix(): sha(f) for f in root.rglob('*') if f.is_file()}


def volume_identity(path):
    if sys.platform != 'win32':
        return 'st_dev:' + str(path.stat().st_dev)
    import ctypes
    from ctypes import wintypes
    dll = ctypes.WinDLL('kernel32', use_last_error=True)
    get_path = dll.GetVolumePathNameW
    get_path.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    get_path.restype = wintypes.BOOL
    get_guid = dll.GetVolumeNameForVolumeMountPointW
    get_guid.argtypes = (wintypes.LPCWSTR, wintypes.LPWSTR, wintypes.DWORD)
    get_guid.restype = wintypes.BOOL
    mount = ctypes.create_unicode_buffer(32768)
    guid = ctypes.create_unicode_buffer(1024)
    if not get_path(str(path), mount, len(mount)) or not get_guid(mount.value, guid, len(guid)):
        raise OSError(ctypes.get_last_error(), 'Cannot identify local Windows volume GUID')
    return guid.value.casefold()


class NoInferenceBackend:
    def __init__(self, model):
        self.model = str(model)
    def list_models(self):
        return [self.model]
    def generate(self, *args, **kwargs):
        raise AssertionError('No inference permitted in relocation gate')
    def generate_stream(self, *args, **kwargs):
        raise AssertionError('No inference permitted in relocation gate')


@contextmanager
def controller_at(root, model):
    import src.app_controller as c
    with ExitStack() as stack:
        for name, value in {'APP_ROOT':root,'DB_PATH':str(root/'knowledge.db'),
                'PDF_FOLDER':str(root/'pdf_docs'),'SETTINGS_CONFIG_FILE':str(root/'settings.json'),
                'SETTINGS_FOLDER_FILE':str(root/'selected_folder.txt'),'SETTINGS_MODEL_FILE':str(root/'selected_model.txt'),
                'REMEMBER_DOCUMENTS_FOLDER':True}.items():
            stack.enter_context(patch.object(c, name, value))
        stack.enter_context(patch.object(c, 'create_embedding_backend', return_value=None))
        stack.enter_context(patch.object(c.AppController, '_discover_reranker', return_value=None))
        stack.enter_context(patch.object(c.AppController, '_discover_secondary_embeddings', return_value=None))
        yield c.AppController(backend=NoInferenceBackend(model))


def probe(args, report):
    from src.pdf_indexer import FileIndexer
    from src.pdf_watcher import FileWatcher
    from src.sqlite_utils import configure_database_security,connect_db,database_file_kind,clear_database_secret,verify_sqlcipher_available
    from src.rag_provenance_003 import PassageProof
    from src.source_selection import SourceSelection
    from src.settings_loader import load_settings
    from src.owned_bonsai_0287 import verify_assets
    from src.workspace_references import ORIGIN
    t=report['tests'];secret='fixture-passphrase-only-not-user-data'
    if args.db_mode=='sqlcipher':
        report['cipher_version']=verify_sqlcipher_available()
    configure_database_security(args.db_mode,secret if args.db_mode=='sqlcipher' else None)
    try:
        with tempfile.TemporaryDirectory(prefix='slr-relocate-source-',dir=args.source_parent) as src_tmp, tempfile.TemporaryDirectory(prefix='slr-relocate-destination-',dir=args.destination_parent) as dst_tmp:
            old=Path(src_tmp).resolve()/'Portable À';new=Path(dst_tmp).resolve()/'Relocated È';old.mkdir()
            report['source_volume']=volume_identity(old)
            report['destination_volume']=volume_identity(Path(dst_tmp).resolve())
            report['same_volume']=report['source_volume']==report['destination_volume']
            if args.require_distinct_volumes and report['same_volume']:
                raise RuntimeError('Distinct local volumes required; no relocation attempted')
            docs=old/'pdf_docs';docs.mkdir();(docs/'sub').mkdir()
            doc=docs/'sub'/'Aurora.txt';text='Laboratorio Aurora. La durata del ciclo è 46 secondi.'
            doc.write_text(text,encoding='utf-8');(docs/'Other.txt').write_text('Not a selected document.',encoding='utf-8')
            external=Path(src_tmp)/'External';external.mkdir();(external/'External.txt').write_text('Outside workspace')
            model=old/'models'/'bonsai';model.parent.mkdir()
            if args.assets:
                assets=args.assets.resolve(strict=True)
                for device in ('cpu','gpu'):verify_assets(assets,device)
                # Reject link-like copied trees; do not follow external targets.
                if any(f.is_symlink() or getattr(f,'is_junction',lambda:False)() for f in assets.rglob('*')):
                    raise RuntimeError('Asset tree contains links or junctions')
                shutil.copytree(assets,model)
                for device in ('cpu','gpu'):_,old_model=verify_assets(model,device)
                t['actual_assets_before']=True
            else:
                model.mkdir();old_model=model/'synthetic.gguf';old_model.write_bytes(b'not a real GGUF; relocation fixture only')
            (old/'settings.json').write_text(json.dumps({'database_encryption':args.db_mode,'remember_documents_folder':True,'inference_device':'cpu','generation_model_files':[str(old_model)],'generation_model_directories':[str(external)]},ensure_ascii=False),encoding='utf-8')
            (old/'selected_folder.txt').write_text(str(docs),encoding='utf-8');(old/'selected_model.txt').write_text(str(old_model),encoding='utf-8')
            db=old/'knowledge.db';ix=FileIndexer(str(db),root_dir=docs);ix.init_db();v=ix.index_file(doc)
            watcher=FileWatcher(docs,str(db));watcher.mark_processed(doc,expected=v)
            # Reproduce legacy database keys, not a pre-fixed fixture.
            sel=SourceSelection(docs,str(db));sel.add(doc)
            with closing(connect_db(db)) as c,c:
                c.execute('DROP TABLE source_selection_active')
            def chunks_at(path):
                with closing(connect_db(path)) as c:
                    return [dict(zip(('id','source_file','page_number','chunk_index','text'),r)) for r in c.execute('SELECT id,source_file,page_number,chunk_index,text FROM chunks ORDER BY id')]
            original=chunks_at(db)
            with controller_at(old,old_model) as c:
                t['legacy_selection_before']=c.get_selected_document_sources()==('selected',[('sub/Aurora.txt','file')])
                t['anchor_recorded']=json.loads((old/'settings.json').read_text(encoding='utf-8'))[ORIGIN]==str(old)
            files=inventory(old);old_rel=old_model.relative_to(old)
            shutil.copytree(old,new)
            t['byte_identical_before_open']=files==inventory(new)
            shutil.rmtree(old);t['old_root_absent']=not old.exists()
            new_docs=new/'pdf_docs';new_db=new/'knowledge.db';new_model=new/old_rel
            report['database_kind']=database_file_kind(new_db)
            t['database_mode_correct']=report['database_kind']==('opaque' if args.db_mode=='sqlcipher' else 'plaintext')
            if args.db_mode=='sqlcipher':
                from src.sqlite_utils import DatabaseUnlockError
                configure_database_security('sqlcipher','wrong-fixture-passphrase')
                try:
                    with closing(connect_db(new_db)) as invalid:invalid.execute('SELECT count(*) FROM chunks').fetchone()
                    t['wrong_key_rejected']=False
                except DatabaseUnlockError:t['wrong_key_rejected']=True
                finally:configure_database_security('sqlcipher',secret)
            t['chunks_preserved']=original==chunks_at(new_db)
            settings_before=(new/'settings.json').read_bytes();folder_before=(new/'selected_folder.txt').read_bytes();model_before=(new/'selected_model.txt').read_bytes()
            settings,_=load_settings(new/'settings.json')
            t['internal_model_path']=settings['generation_model_files']==[str(new_model)]
            t['external_path_unchanged']=settings['generation_model_directories']==[str(external)]
            with controller_at(new,new_model) as c:
                t['saved_folder_relocation_supported']=Path(c.get_documents_folder())==new_docs
                t['selection_preserved']=c.get_selected_document_sources()==('selected',[('sub/Aurora.txt','file')])
                t['model_identifier_preserved']=c.get_selected_model()==str(new_model)
                t['excluded_not_authorized']=not c.source_selection.permits(new_docs/'Other.txt')
                t['no_reselection_needed']=not c.source_reselection_message()
                ch=c.rag.chunks[0];passage={'ref':'F1','source':'Aurora.txt','page':ch['page_number'],'chunk':ch['chunk_index'],'text':ch['text']}
                proof=PassageProof(c.rag.chunks,[passage],c.rag._resolve_source_path)
                t['real_provenance_after_move']=bool(proof('F1',text) and proof.finish())
                t['new_uri_authorized']=c.rag.authorize_source_uri((new_docs/'sub'/'Aurora.txt').as_uri())==(new_docs/'sub'/'Aurora.txt').as_uri()
                try:c.rag.authorize_source_uri(doc.as_uri());t['old_uri_rejected']=False
                except (ValueError,OSError):t['old_uri_rejected']=True
                t['settings_unchanged_on_move']=settings_before==(new/'settings.json').read_bytes() and folder_before==(new/'selected_folder.txt').read_bytes() and model_before==(new/'selected_model.txt').read_bytes()
                # Missing selected document must not silently expand the library.
                (new_docs/'sub'/'Aurora.txt').unlink()
                t['missing_selected_blocks']=c.get_selected_document_sources()==('selected',[]) and bool(c.source_reselection_message())
                try:c.search_sources('test');t['blocked_search']=False
                except ValueError:t['blocked_search']=True
                # Explicit recovery only; all remains forbidden without a user choice.
                c.add_document_source(new_docs/'Other.txt');c.update_db()
                t['explicit_reselection_only']=c.get_selected_document_sources()==('selected',[('Other.txt','file')]) and {x['source_file'] for x in c.rag.chunks}=={'Other.txt'}
            with controller_at(new,new_model) as c:
                t['recovery_persists']=c.get_selected_document_sources()==('selected',[('Other.txt','file')])
            if args.assets:
                for device in ('cpu','gpu'):verify_assets(new/'models'/'bonsai',device)
                t['actual_assets_after']=True
    finally:
        clear_database_secret()


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--source',required=True,type=Path);p.add_argument('--out',required=True,type=Path)
    p.add_argument('--source-parent',type=Path);p.add_argument('--destination-parent',type=Path)
    p.add_argument('--db-mode',choices=['none','sqlcipher'],default='sqlcipher')
    p.add_argument('--assets',type=Path,help='Verified actual models/bonsai directory (copied to disposable workspace)')
    p.add_argument('--require-distinct-volumes',action='store_true')
    a=p.parse_args();root=a.source.resolve(strict=True);out=a.out.resolve()
    if out.exists() or out.is_relative_to(root):raise ValueError('New external output required')
    if a.require_distinct_volumes and (not a.source_parent or not a.destination_parent or a.db_mode!='sqlcipher' or not a.assets):
        raise ValueError('Real gate requires two explicit local parents, SQLCipher and real assets')
    for key in ('source_parent','destination_parent'):
        path=getattr(a,key)
        if path is not None:
            path=path.resolve(strict=True)
            if not path.is_dir() or path.is_relative_to(root):raise ValueError('Use existing scratch directories outside checkout')
            setattr(a,key,path)
    sys.path.insert(0,str(root));out.parent.mkdir(parents=True,exist_ok=True)
    report={'db_mode':a.db_mode,'inferences':0,'actual_assets':bool(a.assets),'tests':{},'platform':sys.platform,'qualification_authorized':False}
    try:
        probe(a,report)
        report['diagnostic_passed']=bool(report['tests']) and all(report['tests'].values())
        report['windows_relocation_gate_passed']=report['diagnostic_passed'] and sys.platform=='win32' and a.require_distinct_volumes and a.db_mode=='sqlcipher' and bool(a.assets) and not report['same_volume']
    except Exception as exc:
        report.update(diagnostic_passed=False,windows_relocation_gate_passed=False,error=f'{type(exc).__name__}: {exc}')
    finally:
        out.write_text(json.dumps(report,ensure_ascii=False,indent=2)+'\n',encoding='utf-8')
        print(json.dumps(report,ensure_ascii=False,indent=2))
    return 0 if report['diagnostic_passed'] and (not a.require_distinct_volumes or report['windows_relocation_gate_passed']) else 2


if __name__=='__main__':raise SystemExit(main())
