"""Read-only-to-source relocation diagnostic. Synthetic workspace, no model execution.
Optional actual asset copy/hash check; no user database or original assets modified.
"""
import argparse, hashlib, json, os, shutil, sys, tempfile
from pathlib import Path
from types import SimpleNamespace
from unittest.mock import patch

def sha(p):
    with p.open('rb') as f:return hashlib.file_digest(f,'sha256').hexdigest()

def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--source',required=True,type=Path);p.add_argument('--out',required=True,type=Path);p.add_argument('--destination-parent',type=Path);p.add_argument('--db-mode',choices=['none','sqlcipher'],default='sqlcipher');p.add_argument('--assets',type=Path,help='Optional original verified models/bonsai directory (copied into fixture)');a=p.parse_args()
    root=a.source.resolve(strict=True);out=a.out.resolve();out.parent.mkdir(parents=True,exist_ok=True)
    if out.exists() or out.is_relative_to(root):raise ValueError('New external output required')
    sys.path.insert(0,str(root))
    from src import config
    from src.pdf_indexer import FileIndexer
    from src.sqlite_utils import configure_database_security,connect_db,database_file_kind,clear_database_secret
    from src.rag_engine import RAGEngine
    from src.rag_provenance_003 import PassageProof
    from src.source_selection import SourceSelection
    from src.settings_loader import load_settings
    from src.owned_bonsai_0287 import verify_assets
    from src.model_manager import ModelManager
    result={'db_mode':a.db_mode,'inferences':0,'actual_assets':bool(a.assets),'tests':{}}
    t=result['tests'];secret='fixture-passphrase-not-user-data'
    with tempfile.TemporaryDirectory(prefix='slr-relocate-source-') as src_tmp, tempfile.TemporaryDirectory(prefix='slr-relocate-destination-',dir=a.destination_parent) as dst_tmp:
        old=Path(src_tmp)/'Portable À';new=Path(dst_tmp)/'Relocated È';old.mkdir();docs=old/'pdf_docs';docs.mkdir();(docs/'sub').mkdir();doc=docs/'sub'/'Aurora.txt';text='Laboratorio Aurora. La durata del ciclo è 46 secondi.';doc.write_text(text,encoding='utf-8');(docs/'Other.txt').write_text('Not a selected document.',encoding='utf-8')
        (old/'settings.json').write_text(json.dumps({'database_encryption':a.db_mode,'remember_documents_folder':True,'inference_device':'cpu'},ensure_ascii=False),encoding='utf-8');(old/'selected_folder.txt').write_text(str(docs),encoding='utf-8');(old/'selected_model.txt').write_text('fixture-model-id',encoding='utf-8');(old/'workspace_state.json').write_text('{"fixture":true}',encoding='utf-8')
        model=old/'models'/'bonsai';model.parent.mkdir();
        if a.assets:
            shutil.copytree(a.assets.resolve(strict=True),model)
            for device in ('cpu','gpu'):verify_assets(model,device)
        else:
            model.mkdir();(model/'synthetic.gguf').write_bytes(b'not a real GGUF; relocation fixture only')
        configure_database_security(a.db_mode,secret if a.db_mode=='sqlcipher' else None)
        db=old/'knowledge.db';ix=FileIndexer(str(db),root_dir=docs);ix.init_db();ix.index_file(doc);selection=SourceSelection(docs,str(db));selection.add(doc)
        def chunks_at(path):
            c=connect_db(path)
            try:return [dict(zip(('id','source_file','page_number','chunk_index','text'),r)) for r in c.execute('SELECT id,source_file,page_number,chunk_index,text FROM chunks ORDER BY id')]
            finally:c.close()
        original=chunks_at(db);old_mode=selection.get_selection();t['relative_chunk']=all(c['source_file']=='sub/Aurora.txt' for c in original) and bool(original)
        files={f.relative_to(old).as_posix():sha(f) for f in old.rglob('*') if f.is_file()};same_volume=old.stat().st_dev==Path(dst_tmp).stat().st_dev
        # Copy to a new location (also works across volumes); old fixture removed so paths cannot silently resolve there.
        shutil.copytree(old,new);after={f.relative_to(new).as_posix():sha(f) for f in new.rglob('*') if f.is_file()};shutil.rmtree(old)
        t['byte_identical_before_open']=files==after;t['old_root_absent']=not old.exists();result['same_volume']=same_volume
        with patch.object(sys,'frozen',True,create=True),patch.object(sys,'executable',str(new/'SimpleLocalRAG.exe')):t['app_root_relocated']=config.app_root()==new
        new_docs=new/'pdf_docs';new_db=new/'knowledge.db';t['database_kind']=database_file_kind(new_db);relocated=chunks_at(new_db);t['chunks_preserved']=original==relocated
        t['settings_preserved']=load_settings(new/'settings.json')[0]['inference_device']=='cpu';t['model_identifier_preserved']=ModelManager(SimpleNamespace(list_models=lambda:['fixture-model-id']),str(new/'selected_model.txt')).get_model()=='fixture-model-id'
        e=SimpleNamespace(source_root=new_docs.resolve(),chunks=relocated);e._resolve_source_path=lambda path:RAGEngine._resolve_source_path(e,path)
        ch=relocated[0];passage={'ref':'F1','source':'Aurora.txt','page':ch['page_number'],'chunk':ch['chunk_index'],'text':ch['text']}
        proof=PassageProof(relocated,[passage],e._resolve_source_path);t['real_provenance_after_move']=proof('F1',text) and proof.finish()
        t['new_uri_authorized']=RAGEngine.authorize_source_uri(e,(new_docs/'sub'/'Aurora.txt').as_uri())==(new_docs/'sub'/'Aurora.txt').as_uri()
        try:RAGEngine.authorize_source_uri(e,doc.as_uri());t['old_uri_rejected']=False
        except (ValueError,OSError):t['old_uri_rejected']=True
        t['saved_folder_relocation_supported']=(Path((new/'selected_folder.txt').read_text(encoding='utf-8').strip())==new_docs)
        t['selection_preserved']=SourceSelection(new_docs,str(new_db)).get_selection()==old_mode
        if a.assets:
            for device in ('cpu','gpu'):verify_assets(new/'models'/'bonsai',device)
            t['actual_cpu_gpu_assets_verified_after_move']=True
        clear_database_secret()
    result['application_changes_required']=['remembered absolute folder','source_selection absolute root identity'] if not t['saved_folder_relocation_supported'] or not t['selection_preserved'] else []
    result['core_relocation_ok']=all(t[k] for k in ('relative_chunk','byte_identical_before_open','old_root_absent','app_root_relocated','chunks_preserved','settings_preserved','model_identifier_preserved','real_provenance_after_move','new_uri_authorized','old_uri_rejected'))
    out.write_text(json.dumps(result,ensure_ascii=False,indent=2),encoding='utf-8');print(json.dumps(result,ensure_ascii=False,indent=2));return 0 if result['core_relocation_ok'] else 2
if __name__=='__main__':raise SystemExit(main())
