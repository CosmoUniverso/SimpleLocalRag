"""Public launch glue: qualified Legacy with the managed 0294 backend and E5."""
import os
from pathlib import Path
from src.rc_bonsai_pin_0287 import PIN
from src.release_profile_0270 import activate


def configure(root):
    root=Path(root).resolve()
    # QA-0001 Legacy clears every experimental engine flag. The API flag
    # below is transport/embedding wiring only, not RC retrieval or generation.
    activate('legacy')
    os.environ['SLR_RC_API_0287']='1'
    os.environ['SLR_RC_BONSAI_BASE']=str(root/'models'/'bonsai')
    os.environ.pop('SLR_RC_E5_PATH',None)
    return root/'models'/'bonsai'/'models'/'bonsai25-gguf'/'27B'/PIN['model']['name']


def ensure_model(root, target):
    from PySide6.QtCore import QProcess, QLockFile, QEventLoop, QProcessEnvironment
    from PySide6.QtWidgets import QMessageBox, QProgressDialog
    if target.is_file() and target.stat().st_size==PIN['model']['size']:
        return True  # OwnedBonsaiBackend performs the full mandatory SHA-256 check.
    if target.exists():
        QMessageBox.critical(None,'Modello non valido','Rimuovi il file GGUF incompleto dalla cartella models/bonsai e riprova.');return False
    if QMessageBox.question(None,'Prima configurazione','Per usare SimpleLocalRAG occorre scaricare il modello Bonsai 2.5 (6,23 GB). Il download è riprendibile; dopo funzionerà offline. Scaricare ora?')!=QMessageBox.StandardButton.Yes:return False
    lock=QLockFile(str(Path(root)/'models'/'bonsai'/'provision.lock'))
    lock.setStaleLockTime(0)
    if not lock.tryLock(0):
        QMessageBox.warning(None,'Configurazione','Download già in corso.');return False
    try:
        helper=Path(root)/'bridge'/'SLR-Provision.exe'
        if not helper.is_file():raise RuntimeError('Downloader non incluso')
        dialog=QProgressDialog('Scaricamento Bonsai 2.5…','Annulla',0,1000)
        dialog.setWindowTitle('Prima configurazione');dialog.setAutoClose(False);dialog.setAutoReset(False);dialog.setMinimumDuration(0)
        proc=QProcess();proc.setProgram(str(helper));proc.setWorkingDirectory(str(helper.parent))
        env=QProcessEnvironment.systemEnvironment();env.insert("PYINSTALLER_RESET_ENVIRONMENT","1");proc.setProcessEnvironment(env)
        loop=QEventLoop();buffer=bytearray();state={'done':False,'cancel':False}
        def read():
            buffer.extend(bytes(proc.readAllStandardOutput()))
            while b'\n' in buffer:
                line,_,rest=buffer.partition(b'\n');buffer[:]=rest;line=line.strip()
                if line.startswith(b'BYTES '):
                    try: dialog.setValue(min(999,int(line[6:])*1000//PIN['model']['size']))
                    except ValueError: pass
                elif line==b'VERIFY': dialog.setLabelText('Verifica integrità SHA-256…');dialog.setRange(0,0)
                elif line==b'DONE':state['done']=True
        def cancel():
            state['cancel']=True;proc.kill()
        dialog.canceled.connect(cancel);proc.readyReadStandardOutput.connect(read)
        proc.finished.connect(lambda *_: loop.quit());proc.errorOccurred.connect(lambda *_: loop.quit())
        proc.start()
        if not proc.waitForStarted(10000):raise RuntimeError('Impossibile avviare il downloader')
        dialog.show()
        if proc.state()!=QProcess.ProcessState.NotRunning:loop.exec()
        read();dialog.canceled.disconnect(cancel);dialog.hide()
        if proc.state()!=QProcess.ProcessState.NotRunning:proc.kill();proc.waitForFinished(5000)
        ok=not state['cancel'] and state['done'] and proc.exitCode()==0 and target.is_file() and target.stat().st_size==PIN['model']['size']
        if not ok and not state['cancel']:QMessageBox.warning(None,'Download non completato','Verifica connessione e spazio libero, quindi riapri il programma per riprendere il download.')
        return ok
    except RuntimeError as exc:
        QMessageBox.critical(None,'Configurazione',str(exc));return False
    finally:lock.unlock()
