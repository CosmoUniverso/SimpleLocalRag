"""Standalone, fixed-asset HTTPS downloader. Never import src (offline guard)."""
import hashlib
import os
import re
import shutil
import sys
from pathlib import Path
from urllib.request import build_opener, ProxyHandler, HTTPRedirectHandler, Request
from urllib.parse import urlsplit

NAME = 'Ternary-Bonsai-2.5-27B-PTQ1_0-mtp.gguf'
SIZE = 6232818944
SHA = 'e0fc5f3d47b9c926d52677d303b19df356a2376614b3e1cb9973865fc04ca431'
URL = 'https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF/resolve/main/' + NAME
REL = Path('models/bonsai/models/bonsai25-gguf/27B') / NAME

class HttpsOnly(HTTPRedirectHandler):
    def redirect_request(self, req, fp, code, msg, headers, newurl):
        u = urlsplit(newurl)
        host = u.hostname or ''
        if u.scheme != 'https' or u.username or u.password or not (host == 'huggingface.co' or host.endswith('.huggingface.co') or host.endswith('.hf.co')):
            raise ValueError('Redirect non autorizzato')
        return super().redirect_request(req, fp, code, msg, headers, newurl)

def digest(path):
    with path.open('rb') as f:
        return hashlib.file_digest(f, 'sha256').hexdigest()

def provision(root, *, opener=None, size=SIZE, sha=SHA, url=URL, progress=print):
    root = Path(root).resolve(strict=True)
    target = root / REL
    for p in (target, *target.parents):
        if p == root: break
        if p.is_symlink() or getattr(p, 'is_junction', lambda: False)():
            raise ValueError('Percorso modello non sicuro')
    target.parent.mkdir(parents=True, exist_ok=True)
    partial = target.with_suffix('.gguf.part')
    if partial.is_symlink() or getattr(partial, 'is_junction', lambda: False)():
        raise ValueError('File parziale non sicuro')
    if target.exists():
        if target.stat().st_size == size and digest(target) == sha:
            progress('DONE'); return
        raise ValueError('Modello esistente non valido: rimuoverlo prima di riprovare')
    offset = partial.stat().st_size if partial.exists() else 0
    if offset > size: raise ValueError('File parziale troppo grande: rimuoverlo')
    if shutil.disk_usage(target.parent).free < size-offset:
        raise ValueError('Spazio disco insufficiente')
    if offset < size:
        opener = opener or build_opener(ProxyHandler({}), HttpsOnly())
        headers = {'Accept-Encoding':'identity','User-Agent':'SimpleLocalRAG/0.9.0'}
        if offset: headers['Range'] = f'bytes={offset}-'
        with opener.open(Request(url,headers=headers),timeout=45) as response:
            status = response.status
            if response.headers.get('Content-Encoding','identity').lower() != 'identity': raise ValueError('Codifica risposta inattesa')
            if status == 206:
                progress('RANGE_ACCEPTED')
                match = re.fullmatch(r'bytes (\d+)-(\d+)/(\d+)',response.headers.get('Content-Range',''))
                if not match or tuple(map(int,match.groups())) != (offset,size-1,size): raise ValueError('Range non valido')
            elif status == 200:
                progress('RANGE_RESTART')
                offset = 0  # server ignored Range: restart safely, never append full file
                if shutil.disk_usage(target.parent).free + (partial.stat().st_size if partial.exists() else 0) < size: raise ValueError('Spazio disco insufficiente')
            else: raise ValueError('Risposta HTTP non valida')
            length=response.headers.get('Content-Length')
            if length is not None and int(length)!=size-offset: raise ValueError('Dimensione risposta inattesa')
            with partial.open('ab' if offset else 'wb') as out:
                while offset < size:
                    block=response.read(min(1024*1024,size-offset))
                    if not block: raise IOError('Download interrotto: riprendere al prossimo avvio')
                    out.write(block);offset+=len(block);progress(f'BYTES {offset}')
                if response.read(1): raise ValueError('Risposta troppo grande')
                out.flush();os.fsync(out.fileno())
    progress('VERIFY')
    if partial.stat().st_size != size or digest(partial)!=sha:
        partial.unlink();raise ValueError('Checksum errato: scaricare nuovamente')
    os.replace(partial,target);progress('DONE')

def main():
    if not getattr(sys,'frozen',False) or len(sys.argv)!=1: return 2
    root=Path(sys.executable).resolve().parent.parent
    try: provision(root,progress=lambda x: print(x,flush=True));return 0
    except Exception as exc:
        # Do not log signed redirect URLs or local paths.
        print('ERROR '+type(exc).__name__,flush=True);return 1

if __name__=='__main__': raise SystemExit(main())
