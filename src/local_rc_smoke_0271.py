"""Local RC smoke: SQLCipher, E5, candidate RAG, Bonsai, Qt. Synthetic input only."""
from pathlib import Path
from src.settings_loader import load_settings
from src.runtime_manifest import load_manifest, verify_artifacts
from src.native_reasoning_0256 import validate_reasoning_budget
from src.routed_llamacpp_backend import RoutedLlamaCppBackend
from src.semantic_smoke_0268 import check as semantic_check
from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
from contextlib import contextmanager

class SmokeFailure(RuntimeError):
    def __init__(self,code,stage):
        super().__init__(stage);self.code=code;self.stage=stage

@contextmanager
def step(code,stage):
    try:
        yield
    except (Exception,SystemExit) as exc:
        raise SmokeFailure(code,stage) from exc
    print('LOCAL RC SMOKE:',stage,'PASS',flush=True)


def check(root):
    root=Path(root).resolve()
    with step(11,'configuration and runtime integrity'):
        s,warnings=load_settings(root/'settings.json')
        if warnings or s['database_encryption']!='sqlcipher' or not s['verify_runtime_manifest'] or s['auto_discover_prism']:
            raise ValueError('Invalid local RC settings')
        relative=Path(s['prism_executable'])
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('RC must use its own pinned runtime')
        cli=root/relative
        if verify_artifacts(cli.parent,load_manifest(cli.parent/'runtime-manifest.json')):
            raise ValueError('Runtime integrity failed')
    with step(12,'SQLCipher'):
        from tools.check_sqlcipher_runtime import main as sqlcipher_check
        if sqlcipher_check([])!=0:
            raise ValueError('SQLCipher failed')
    with step(13,'E5'):
        embedding=LocalSentenceEmbeddingBackend(root/'models/embedding','multilingual-e5-small',device='cpu',batch_size=2,query_prefix='query: ',document_prefix='passage: ')
        semantic_check(root,embedding)
    with step(14,'Bonsai runtime and capability pin'):
        backend=RoutedLlamaCppBackend(root/'runtime/llama-cli.exe',root/'models/generation',timeout=s['llamacpp_timeout'],context_size=s['llamacpp_context_size'],threads=s['llamacpp_threads'],gpu_layers=s['llamacpp_gpu_layers'],max_tokens=s['llamacpp_max_tokens'],prism_executable=str(cli),prism_sha256=s['prism_sha256'],prism_gpu_layers=s['prism_gpu_layers'],auto_discover_prism=False,auto_discover_common_models=False,scan_installed_model_stores=False,inference_device=s['inference_device'],verify_manifest=True)
        backend.reasoning_budget_0256=validate_reasoning_budget(s['reasoning_budget_0256'],s['llamacpp_max_tokens'])
        models=backend.list_models()
        if len(models)!=1 or backend.generation_blocker(models[0]):
            raise ValueError('Native runtime blocked')
        caps=backend.runtime_capabilities(models[0])
        if not caps or caps.status!='ok' or not caps.reasoning_budget or not caps.offline:
            raise ValueError('Required pinned native capabilities unavailable')
    with step(15,'candidate RAG on temporary encrypted database'):
        from src.release_profile_0270 import activate
        from src.pdf_indexer import FileIndexer
        from src.rag_engine import RAGEngine
        from src.sqlite_utils import configure_database_security,clear_database_secret,SQLITE_MAGIC
        import tempfile
        from threading import Event
        activate('candidate')
        try:
            configure_database_security('sqlcipher','synthetic RC smoke only, not a user secret')
            with tempfile.TemporaryDirectory(prefix='slr-rc271-') as tmp:
                base=Path(tmp);docs=base/'docs';docs.mkdir();db=base/'test.db'
                source=docs/'scheda.txt';source.write_text('La scheda di collaudo descrive un contenitore con etichetta blu. Il colore del contenitore è blu.',encoding='utf-8')
                indexer=FileIndexer(db_path=db,root_dir=docs);indexer.init_db();indexer.index_file(source)
                engine=RAGEngine(backend,db_path=db,embedding_backend=embedding,source_root=docs)
                engine.set_model(models[0]);engine.refresh_index(sync_embeddings=True)
                output=[]
                answer,hits=engine.answer_stream('Di che colore è il contenitore descritto nella scheda di collaudo?',output.append,Event())
                if 'blu' not in answer.casefold() or '[F1]' not in answer or not hits or ''.join(output)!=answer or db.read_bytes()[:len(SQLITE_MAGIC)]==SQLITE_MAGIC:
                    raise ValueError('Candidate answer, sources, buffered output or encryption failed')
        finally:
            clear_database_secret()
    with step(16,'Qt'):
        import os
        os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
        from PySide6.QtWidgets import QApplication,QWidget
        app=QApplication.instance() or QApplication([])
        widget=QWidget();widget.show();app.processEvents();widget.close()
    return True


def main(root):
    try:
        check(root)
    except SmokeFailure as exc:
        print('LOCAL RC SMOKE: FAIL —',exc.stage)
        return exc.code
    print('LOCAL RC SMOKE: PASS — SQLCipher, E5, Bonsai candidate RAG, Qt')
    return 0

if __name__=='__main__':
    import argparse
    p=argparse.ArgumentParser();p.add_argument('--root',required=True);a=p.parse_args()
    raise SystemExit(main(a.root))
