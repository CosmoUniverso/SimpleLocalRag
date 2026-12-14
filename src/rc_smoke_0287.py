"""Small independent end-to-end RC smoke, using factory and temporary SQLCipher DB.
No historical evaluation questions and no real user workspace.
"""
import argparse
import json
import os
import re
import secrets
import tempfile
import time
from pathlib import Path
from threading import Event

from src.evidence_verifier import ABSTAIN
from src.release_profile_0270 import activate
from src.sqlite_utils import configure_database_security, clear_database_secret, database_file_kind


def fixture(docs):
    from docx import Document
    from tools.mega_fixture_0272 import pdf
    # Independent synthetic documents; no gold answers are passed into prompts.
    (docs/'Aurora.txt').write_text('Capitolo 1 - Laboratorio Aurora\n\nDisposizione vigente.\n\nLa durata del ciclo di essiccazione è 32 minuti.\nIl materiale dei supporti è lino.',encoding='utf-8')
    (docs/'Aurora_storico.txt').write_text('Capitolo 1 - Laboratorio Aurora\n\nVerbale storico: disposizione revocata, non applicabile oggi.\n\nLa durata del ciclo di essiccazione è 19 minuti.',encoding='utf-8')
    doc=Document();doc.add_heading('Laboratorio Cedro',0);doc.add_paragraph('Il liquido per la pulizia delle piastre è acqua distillata. La temperatura di conservazione è 14 gradi.');doc.save(docs/'Cedro.docx')
    pdf(docs/'Marea.pdf',['Capitolo 1 - Archivio Marea','Le fotografie sono conservate in buste di poliestere.','La larghezza dei raccoglitori è 28 centimetri.'])
    for i in range(10):
        (docs/f'nota{i:02}.txt').write_text(f'Nota amministrativa {i:02}. Inventario degli arredi presso il reparto contabile.',encoding='utf-8')
    return [
        ('Quanto dura il ciclo di essiccazione di Aurora?',('32 minuti',),('Aurora.txt',)),
        ('Quale materiale usa Aurora per i supporti?',('lino',),('Aurora.txt',)),
        ('Con cosa puliscono le piastre nel laboratorio Cedro?',('acqua distillata',),('Cedro.docx',)),
        ('In quali buste tiene le fotografie Marea?',('poliestere',),('Marea.pdf',)),
        ('A che temperatura conservano le piastre di Cedro e quanto sono larghi i raccoglitori di Marea?',('14 gradi','28 centimetri'),('Cedro.docx','Marea.pdf')),
        ('Quanto dura oggi il ciclo di Aurora, dato che un vecchio verbale indicava 19 minuti?',('32 minuti',),('Aurora.txt',)),
        ('Quanto costa la pulizia delle piastre di Cedro?',(),()),
        ('Qual è il numero di telefono di Marea?',(),()),
    ]


def extended_cases():
    return [
        ('Quale supporto usa Aurora e dove conserva le foto Marea?',
         ('lino', 'poliestere'), ('Aurora.txt', 'Marea.pdf')),
        ('In quale anno è stato fondato il laboratorio Cedro?', (), ()),
    ]


def run(*, lazy=False, mode=None):
    activate('release_rc_0287')
    from lab.local_api_0277 import LocalAPIError
    from src.app_controller import AppController
    from src.backend_factory import create_generation_backend, create_embedding_backend
    from src.semantic_smoke_0268 import check
    from src.config import APP_ROOT
    from src.owned_bonsai_0287 import PORT, listeners
    from PySide6.QtWidgets import QApplication
    from src.ui import RAGWindow
    report={'scope':'real factory, tiny independent fixture, not accuracy qualification','complete':False,'cases':[]}
    backend=None
    try:
        configure_database_security('sqlcipher',secrets.token_urlsafe(32))
        with tempfile.TemporaryDirectory(prefix='slr-rc0287-') as td:
            root=Path(td);docs=root/'docs';docs.mkdir();db=root/'test.db';cases=fixture(docs)
            if mode is not None:
                cases += extended_cases()
                report['requested_mode'] = mode
            emb=create_embedding_backend();check(APP_ROOT,backend=emb);report['e5']=True
            if lazy:
                from src.lazy_bonsai_0289 import create_interactive_backend
                backend=create_interactive_backend(APP_ROOT, mode=mode)
                report['deferred_before_gui']=not backend.ready
            else:
                backend=create_generation_backend()
                report['api_preflight']=backend.ready
            controller=AppController(backend=backend,embedding_backend=emb,db_path=db,documents_folder=docs)
            controller.model_manager.settings_model_file=str(root/'selected_model.txt')
            changes=controller.update_db();controller.rag.prepare_representations()
            report['index_files']=len(changes);report['sqlcipher']=database_file_kind(db)=='opaque'
            if len(changes)!=14 or controller.last_index_errors or not report['sqlcipher']:
                raise RuntimeError('Index/security failure')
            # Native Qt widget, actual production controller, no user documents.
            os.environ.setdefault('QT_QPA_PLATFORM','offscreen')
            app=QApplication.instance() or QApplication([])
            window=RAGWindow(controller);window.show();app.processEvents()
            report['gui']=bool(window.ask_btn.isEnabled() and window.home_model_select.count()==1)
            if lazy:
                report['managed_controls_hidden']=all(w.isHidden() for w in (window.refresh_models_btn,window.import_archive_btn,window.connect_prism_btn))
                report['hardware_selector'] = (not window.device_select.isHidden() and
                    window.device_select.currentData() == backend.inference_device and window.device_select.count() == 3)
                report['deferred_after_gui']=not backend.ready
                report['gui']=bool(report['gui'] and report['managed_controls_hidden'] and report['hardware_selector'] and report['deferred_after_gui'])
            window.close();app.processEvents()
            for index, (question,expected,sources) in enumerate(cases):
                controller._last_session_question='';controller._last_session_subject=''
                emitted=[];start=time.monotonic()
                answer,hits=controller.ask_stream(question,emitted.append,Event())
                refs={int(i)-1 for i in re.findall(r'\[F(\d+)\]',answer)}
                cited={Path(hits[i]['source_file']).name for i in refs if 0<=i<len(hits)}
                passed=(all(v.casefold() in answer.casefold() for v in expected) and set(sources)<=cited) if expected else answer==ABSTAIN
                report['cases'].append(dict(group='baseline' if index < 8 else 'additional',
                    question=question,expected=expected,answer=answer,cited=sorted(cited),
                    screen_pass=passed,stream_matches=''.join(emitted)==answer,reason=controller.rag.last_hybrid_0266,
                    elapsed_s=round(time.monotonic()-start,3)))
            if lazy:
                report['api_preflight']=backend.ready
                report['first_backend_initialization_s']=backend.initialization_seconds
                report['effective_device'] = backend.last_device
                if mode is not None and backend.ready:
                    report['runtime_metrics'] = backend.runtime_metrics()
            report['complete']=True
    except Exception as exc:
        report['error']=type(exc).__name__
        if isinstance(exc, LocalAPIError):
            report['error_code'] = exc.code
        # Only synthetic inputs and fixed diagnostics; avoid exception paths or prompts.
    finally:
        if backend is not None:
            try:
                backend.close();report['owned_server_closed']=not listeners(PORT)
            except Exception:report['owned_server_closed']=False
        clear_database_secret()
    report['technical_pass']=bool(report['complete'] and report.get('api_preflight') and report.get('gui') and report.get('e5') and report.get('sqlcipher') and report.get('owned_server_closed') and all(x['stream_matches'] for x in report['cases']))
    report['positive_screen_pass']=sum(x['screen_pass'] for x in report['cases'] if x['expected'] and x['group'] == 'baseline')
    report['negative_screen_pass']=sum(x['screen_pass'] for x in report['cases'] if not x['expected'] and x['group'] == 'baseline')
    if mode is not None:
        report['additional_screen_pass'] = sum(x['screen_pass'] for x in report['cases'] if x['group'] == 'additional')
    return report


def main(out=None, *, lazy=False, mode=None):
    if out is None:out=os.environ.get('SLR_RC_SMOKE_REPORT')
    if not out: return 2
    path=Path(out).resolve()
    if path.exists():return 2
    report=run(lazy=lazy, mode=mode)
    with path.open('x',encoding='utf-8') as f:json.dump(report,f,ensure_ascii=False,indent=2)
    passed = report['technical_pass'] and report['negative_screen_pass'] == 2
    if mode is not None:
        passed = passed and report['positive_screen_pass'] == 6 and report['additional_screen_pass'] == 2
    return 0 if passed else 2


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',required=True);a=p.parse_args();raise SystemExit(main(a.out))
