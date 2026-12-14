import sys
from time import perf_counter
import os
import faulthandler
from pathlib import Path

from PySide6.QtWidgets import QApplication, QInputDialog, QLineEdit, QMessageBox
from PySide6.QtGui import QFont

from src.config import APP_ROOT, DATABASE_ENCRYPTION, DB_PATH
from src.sqlite_utils import DatabaseSecurityError, clear_database_secret, configure_database_security
from src.portable_integrity import PortableIntegrityError, verify_portable_integrity, verify_public_startup
from src.startup_security import needs_new_database_confirmation, validate_new_database_passphrase
from src.workspace_lifecycle import WorkspaceError, ensure_workspace


def _version() -> str:
    try:
        return (Path(APP_ROOT) / "VERSION").read_text(encoding="utf-8").strip()
    except OSError:
        return "0.0.0"


def _prompt_database_secret():
    if DATABASE_ENCRYPTION != "sqlcipher":
        configure_database_security("none")
        return True
    passphrase, ok = QInputDialog.getText(
        None,
        "Sblocca database locale",
        "Passphrase SQLCipher:",
        QLineEdit.EchoMode.Password,
    )
    if not ok:
        return False
    if needs_new_database_confirmation(DB_PATH):
        confirmation, ok = QInputDialog.getText(
            None,
            "Conferma passphrase",
            "Ripeti la passphrase del nuovo database:",
            QLineEdit.EchoMode.Password,
        )
        if not ok:
            return False
        try:
            validate_new_database_passphrase(passphrase, confirmation)
        except ValueError as exc:
            QMessageBox.critical(None, "Passphrase non valida", str(exc))
            return False
    elif not passphrase:
        QMessageBox.critical(None, "Passphrase mancante", "Inserisci la passphrase SQLCipher.")
        return False
    configure_database_security("sqlcipher", passphrase)
    return True


def main():
    started = perf_counter()
    timings = {}
    public = getattr(sys, "frozen", False) and (APP_ROOT / "PUBLIC_RELEASE.json").is_file()
    interactive_public = public and not any(arg.startswith('--') for arg in sys.argv[1:])
    if sys.argv[1:] == ["--startup-integrity-0290"]:
        # Builder probe for the exact interactive startup integrity path, no inference.
        if not public:
            return 2
        import json
        try:
            t = perf_counter()
            mode = verify_public_startup(APP_ROOT)
            target = Path(os.environ["SLR_STARTUP_INTEGRITY_REPORT"])
            target.write_text(json.dumps({"mode": mode, "seconds": round(perf_counter() - t, 3)}), encoding="utf-8")
        except Exception:
            return 3
        return 0
    if interactive_public:
        app = QApplication.instance() or QApplication(sys.argv)
        from src.startup_progress_0289 import run_visible
        timings['qt_ready_s'] = round(perf_counter() - started, 3)
    if public:
        # Validate before launching any helper or accepting packaged settings.
        try:
            t = perf_counter()
            if interactive_public:
                timings['portable_integrity_mode'] = run_visible(app, 'Controllo dei file locali…', lambda: verify_public_startup(APP_ROOT))
            else:
                verify_portable_integrity(APP_ROOT)
                timings['portable_integrity_mode'] = 'full_diagnostic'
            timings['portable_integrity_s'] = round(perf_counter() - t, 3)
        except PortableIntegrityError as exc:
            if any(arg.startswith('--cpu-p0-smoke-') for arg in sys.argv[1:]):
                return 3
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, "Integrità applicazione", str(exc))
            return 3
        from src.public_release_090 import configure
        public_model = configure(APP_ROOT)
        if DATABASE_ENCRYPTION != 'sqlcipher':
            app = QApplication.instance() or QApplication([])
            QMessageBox.critical(None, 'Database locale', 'La release richiede SQLCipher. Ripristina la configurazione senza modificare il database.')
            return 2
        # The final release must never run the historical RC inferential probes.
        if any(a.startswith('--cpu-p0-smoke-') or a in ('--rc-smoke-0287', '--rc-smoke-0289', '--local-rc-smoke-0271') for a in sys.argv[1:]):
            return 2
        if sys.argv[1:] == ['--release-smoke-092']:
            from src.release_smoke_092 import main as release_smoke
            return release_smoke(APP_ROOT)
    candidate_modes = {f'--cpu-p0-smoke-{mode}': mode for mode in ('auto', 'cpu', 'gpu')}
    if len(sys.argv) == 2 and sys.argv[1] in candidate_modes:
        if not public:
            return 2
        from src.rc_smoke_0287 import main as rc_smoke_0287
        return rc_smoke_0287(lazy=True, mode=candidate_modes[sys.argv[1]])
    if sys.argv[1:] in (["--rc-smoke-0287"], ["--rc-smoke-0289"]):
        try:
            if getattr(sys, "frozen", False) and not public:
                verify_portable_integrity(APP_ROOT)
            from src.rc_smoke_0287 import main as rc_smoke_0287
            return rc_smoke_0287(lazy=sys.argv[1:] == ["--rc-smoke-0289"])
        except Exception:
            return 15
    if sys.argv[1:] == ["--build-probe-0286"]:
        # Diagnostic only. No user DB or GUI workspace; portable integrity stays mandatory.
        try:
            if getattr(sys, "frozen", False):
                verify_portable_integrity(APP_ROOT)
            from tools.check_sqlcipher_runtime import main as sqlcipher_check
            if sqlcipher_check([]) != 0:
                return 12
            from src.semantic_smoke_0268 import main as semantic_smoke
            if semantic_smoke(APP_ROOT) != 0:
                return 13
            os.environ.setdefault('QT_QPA_PLATFORM', 'offscreen')
            from PySide6.QtWidgets import QWidget
            app = QApplication.instance() or QApplication([])
            widget = QWidget()
            widget.show()
            app.processEvents()
            widget.close()
            return 0
        except (Exception, SystemExit):
            return 14
    if sys.argv[1:] == ["--local-rc-smoke-0271"]:
        if getattr(sys, "frozen", False):
            try:
                verify_portable_integrity(APP_ROOT)
            except PortableIntegrityError:
                return 3
        from src.local_rc_smoke_0271 import main as rc_smoke
        return rc_smoke(APP_ROOT)
    if sys.argv[1:] == ["--semantic-smoke-0268"]:
        # Frozen binary verifies its sealed files, then checks E5 without
        # creating a GUI, reading documents or unlocking the local database.
        if getattr(sys, "frozen", False):
            try:
                verify_portable_integrity(APP_ROOT)
            except PortableIntegrityError:
                return 3
        from src.semantic_smoke_0268 import main as semantic_smoke
        return semantic_smoke(APP_ROOT)
    from src.release_profile_0270 import consume_args
    try:
        # Public flags are parsed into a scratch environment: even an explicit
        # Legacy flag must not erase the managed API/E5 wiring.
        argv, selected_profile = consume_args(sys.argv, {} if public else None)
        if public and selected_profile is None:
            selected_profile = 'legacy'
    except ValueError as exc:
        print(str(exc), flush=True)
        return 2
    if selected_profile:
        print("Profilo motore:", selected_profile, flush=True)
    app = QApplication.instance() or QApplication(argv)
    if app.font().pointSize() <= 0:
        app.setFont(QFont("Segoe UI" if sys.platform.startswith("win") else "Sans Serif", 11))
    if getattr(sys, "frozen", False) and not public:
        try:
            verify_portable_integrity(APP_ROOT)
        except PortableIntegrityError as exc:
            QMessageBox.critical(None, "Integrità applicazione", str(exc))
            return 3
    if public:
        from src.public_release_090 import ensure_model
        if selected_profile != 'legacy':
            QMessageBox.critical(None, "Profilo", "La release pubblica usa il motore validato.")
            return 2
        if not ensure_model(APP_ROOT, public_model):
            return 1
    t = perf_counter()
    if not _prompt_database_secret():
        print("GUI: sblocco o conferma SQLCipher annullati/non validi", flush=True)
        clear_database_secret()
        return 1
    timings["passphrase_interaction_s"] = round(perf_counter()-t, 3)
    dev = os.environ.get("SLR_DEV_DEMO") == "1" and not getattr(sys, "frozen", False)
    if dev:
        faulthandler.dump_traceback_later(30, repeat=True)
    controller = None
    try:
        def initialize():
            from src.app_controller import AppController
            ensure_workspace(APP_ROOT, app_version=_version(), database_encryption=DATABASE_ENCRYPTION)
            if public:
                from src.lazy_bonsai_0289 import create_interactive_backend
                backend = create_interactive_backend(APP_ROOT)
                try:
                    return AppController(backend=backend)
                except BaseException:
                    backend.close()
                    raise
            return AppController()
        t = perf_counter()
        print("GUI: inizializzazione workspace e motore locale", flush=True)
        controller = run_visible(app, 'Apertura database e preparazione interfaccia…', initialize) if interactive_public else initialize()
        timings['workspace_and_controller_s'] = round(perf_counter() - t, 3)
        if dev:
            from tools.setup_dev_0227 import choose_bonsai
            choose_bonsai(controller)
    except (DatabaseSecurityError, WorkspaceError) as exc:
        if dev:
            faulthandler.cancel_dump_traceback_later()
        print("GUI: errore workspace/SQLCipher", flush=True)
        QMessageBox.critical(None, "Workspace locale", str(exc))
        if controller is not None and hasattr(controller.backend, "close"):
            controller.backend.close()
        clear_database_secret()
        return 2
    except Exception:
        if dev:
            faulthandler.cancel_dump_traceback_later()
        # Console keeps a traceback for developers, UI shows a privacy-safe hint.
        import traceback
        traceback.print_exc()
        QMessageBox.critical(None, "Avvio non riuscito",
                             ("Controlla driver NVIDIA, memoria GPU libera e che altri runtime AI siano chiusi. "
                              "Se il modello è corrotto, segui le istruzioni nel README."
                              if public else "Errore inizializzazione core. Esegui start_windows.cmd -GuiSmoke per diagnosticare la GUI."))
        if controller is not None and hasattr(controller.backend, "close"):
            controller.backend.close()
        clear_database_secret()
        return 4
    try:
        print("GUI: apertura finestra principale", flush=True)
        from src.ui import start_ui
        def on_visible():
            if interactive_public:
                import json
                timings['gui_ready_s_excluding_process_bootstrap'] = round(perf_counter()-started, 3)
                # No prompts, paths or passphrases; keep diagnostics in a mutable area.
                try:
                    target = APP_ROOT / 'backups' / 'diagnostics' / 'startup_0290.json'
                    target.parent.mkdir(parents=True, exist_ok=True)
                    target.write_text(json.dumps(timings, indent=2), encoding='utf-8')
                except OSError:
                    pass
        return start_ui(controller, app=app, on_visible=on_visible if interactive_public else None)
    finally:
        if dev:
            faulthandler.cancel_dump_traceback_later()
        try:
            if controller is not None and hasattr(controller.backend, "close"):
                controller.backend.close()
        finally:
            clear_database_secret()


if __name__ == "__main__":
    raise SystemExit(main())
