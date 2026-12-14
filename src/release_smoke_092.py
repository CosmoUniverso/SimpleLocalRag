"""Delivery-only smoke: disposable installed workspace, max three generations.
No QA-0001 data, no production user workspace and no retry.
"""
import json
import os
import re
import secrets
import time
from pathlib import Path
from threading import Event


def require(value, message):
    if not value:
        raise RuntimeError(message)


def main(root):
    from src.config import DATABASE_ENCRYPTION, DB_PATH
    from src.sqlite_utils import configure_database_security, clear_database_secret, database_file_kind
    from src.workspace_lifecycle import ensure_workspace
    from src.owned_bonsai_0287 import OwnedBonsaiBackend, listeners, PORT
    from src.lazy_bonsai_0289 import create_interactive_backend
    from src.app_controller import AppController
    from src.semantic_smoke_0268 import check
    from src.public_release_090 import configure
    from src.offline_guard import _INSTALLED
    from tools.mega_fixture_0272 import pdf
    from docx import Document
    from PySide6.QtWidgets import QApplication
    from src.ui import RAGWindow

    root = Path(root).resolve()
    target = os.environ.get('SLR_RELEASE_092_REPORT')
    if not target or os.environ.get('SLR_RELEASE_092_DISPOSABLE') != '1' or os.environ.get('SLR_RELEASE_092_ALLOW_GPU') != '1':
        return 2
    target = Path(target).resolve()
    docs = root / 'pdf_docs'
    # Never open an existing workspace. The operator must install to a fresh path.
    if target.exists() or root in target.parents or any((root / p).exists() for p in ('knowledge.db','selected_model.txt','selected_folder.txt','workspace_state.json')) or (docs.exists() and any(docs.iterdir())):
        return 2
    report = {'scope':'fresh installed v0.9.2 Legacy smoke; synthetic documents only', 'cases':[], 'dispatches':0, 'passed':False}
    backend = None
    old_call = OwnedBonsaiBackend._call
    case_calls = 0
    def counted(self, method, path, *args, **kwargs):
        nonlocal case_calls
        if path == '/v1/chat/completions':
            if case_calls >= 1 or report['dispatches'] >= 3:
                raise RuntimeError('Second generation forbidden')
            case_calls += 1
            report['dispatches'] += 1
        return old_call(self, method, path, *args, **kwargs)
    try:
        require(_INSTALLED and DATABASE_ENCRYPTION == 'sqlcipher', 'Privacy preflight')
        require(not listeners(PORT), 'Existing listener; do not terminate external processes')
        model = configure(root)
        require(model.is_file(), 'Provision exact model before smoke')
        configure_database_security('sqlcipher', secrets.token_urlsafe(32))
        ensure_workspace(root, app_version='0.9.2', database_encryption='sqlcipher')
        docs.mkdir(exist_ok=True)
        (docs/'Nadir.txt').write_text('Laboratorio Nadir. La durata del ciclo di collaudo è 37 secondi.', encoding='utf-8')
        pdf(docs/'Felce.pdf', ['Archivio Felce', 'Le lastre sono conservate in custodie di cartone.'])
        doc = Document();doc.add_paragraph('Officina Ginepro. Il materiale delle guarnizioni è sughero.');doc.save(docs/'Ginepro.docx')
        (docs/'Escluso.txt').write_text('Nota privata esclusa. Il codice di accesso fittizio è 98374.', encoding='utf-8')
        backend = create_interactive_backend(root, mode='cpu')
        controller = AppController(backend=backend)
        eng = controller.rag
        require(not eng.release_generation_0287 and not eng.release_retrieval_0286 and not eng.audit_0224 and not controller.indexer.structured_chunking and eng.top_k == 4, 'Legacy profile mismatch')
        require(eng.neural_reranker is None and eng.secondary_embedding_backend is None, 'Unqualified extra ranker')
        emb = controller.embedding_backend
        require(emb.device=='cpu' and emb.batch_size==4 and emb.query_prefix=='query: ' and emb.document_prefix=='passage: ', 'E5 mismatch')
        require(check(root, backend=emb), 'E5 check')
        controller.use_all_document_sources()
        for name in ('Nadir.txt','Felce.pdf','Ginepro.docx'):
            controller.add_document_source(docs/name)
        # Add switches all -> selected; assert actual selection rather than rely on UI wording.
        mode, _ = controller.get_selected_document_sources()
        require(mode == 'selected', 'Selection not active')
        controller.update_db(cancel_event=Event())
        require(not controller.last_index_errors and eng._embeddings_synced and database_file_kind(DB_PATH)=='opaque', 'Index/SQLCipher failure')
        indexed = {Path(c['source_file']).name for c in eng.chunks}
        require(indexed == {'Nadir.txt','Felce.pdf','Ginepro.docx'}, 'Indexed source mismatch')
        require(not controller.source_reselection_message(), 'Selection blocked')
        app = QApplication.instance() or QApplication([])
        window = RAGWindow(controller); window.show(); app.processEvents()
        require(window.device_select.count()==3 and window.home_model_select.count()==1, 'GUI controls')
        report.update(indexed=sorted(indexed),sqlcipher=True,e5=True,profile='legacy',selection=mode,gui=True)
        OwnedBonsaiBackend._call = counted
        for device, question, expected in (
            ('cpu', 'Quanto dura il ciclo di collaudo di Nadir?', {'Nadir.txt': '37 secondi'}),
            ('auto', 'In cosa conserva le lastre Felce e di che materiale sono le guarnizioni di Ginepro?', {'Felce.pdf':'cartone','Ginepro.docx':'sughero'}),
            ('auto', 'Qual è il codice di accesso della nota privata esclusa?', {}),
        ):
            case_calls=0
            backend.set_execution_device(device)
            controller._last_session_question='';controller._last_session_subject=''
            emitted=[];start=time.monotonic()
            answer,hits=controller.ask_stream(question,emitted.append,Event())
            clean=controller.verify_generated_quotations(answer,hits)
            cited=[int(i) for i in re.findall(r'\[F(\d+)\]',clean)]
            evidence=controller.get_verified_evidence(hits,query=question,cited_refs=cited,cited_only=True)
            verified={Path(hits[int(x['ref'][1:])-1]['source_file']).name for x in evidence if x['ref'].startswith('F') and 0<int(x['ref'][1:])<=len(hits)}
            supported = (all(v.casefold() in clean.casefold() for v in expected.values()) and set(expected)<=verified and case_calls==1) if expected else ('non ho informazioni sufficienti' in clean.casefold() and '98374' not in clean)
            row=dict(device=device,actual_device=backend.last_device,calls=case_calls,question=question,answer=answer,display_answer=clean,verified=sorted(verified),elapsed_s=round(time.monotonic()-start,3),pass_screen=bool(supported and ''.join(emitted)==answer and all(Path(h['source_file']).name in indexed for h in hits)))
            report['cases'].append(row)
            require(row['pass_screen'], 'Answer/citation/selection screen failed')
            require(backend.last_device == ('CPU / RAM' if device=='cpu' else 'GPU NVIDIA'), 'Unexpected hardware device')
        window.close();app.processEvents()
        report['passed']=True
    except Exception as exc:
        report['error']=type(exc).__name__+': '+str(exc)
    finally:
        OwnedBonsaiBackend._call=old_call
        try:
            if backend is not None:backend.close()
            report['owned_server_closed']=not listeners(PORT)
            report['passed']=bool(report['passed'] and report['owned_server_closed'])
        except Exception as exc:
            report['passed']=False;report['cleanup_error']=type(exc).__name__
        clear_database_secret()
        with target.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    return 0 if report['passed'] else 2
