#!/usr/bin/env python3
"""Collect license/notice files from the exact installed Python distributions."""
from __future__ import annotations
import argparse
import importlib.metadata as md
from pathlib import Path
import re

DEFAULT_PACKAGES=['PySide6','shiboken6','pdfplumber','python-docx','nltk','sqlcipher3','pyinstaller']

def safe(value): return re.sub(r'[^A-Za-z0-9._-]+','_',value)
def main(argv=None):
    p=argparse.ArgumentParser(); p.add_argument('--output',default='THIRD_PARTY_LICENSES'); p.add_argument('--packages',nargs='*',default=DEFAULT_PACKAGES); args=p.parse_args(argv)
    out=Path(args.output); out.mkdir(parents=True,exist_ok=True); missing=[]; rows=[]
    for name in args.packages:
        try: dist=md.distribution(name)
        except md.PackageNotFoundError: missing.append(name); continue
        canon=dist.metadata.get('Name',name); version=dist.version; rows.append(f'{canon}=={version}')
        candidates=[]
        for f in dist.files or []:
            lower=str(f).lower(); base=Path(str(f)).name.lower()
            if any(token in base for token in ('license','licence','copying','notice')) and ('.dist-info/' in lower or '.dist-info\\' in lower): candidates.append(f)
        for i,f in enumerate(candidates,1):
            src=Path(dist.locate_file(f))
            if src.is_file(): (out/f'{safe(canon)}-{safe(version)}-{i}-{safe(src.name)}').write_bytes(src.read_bytes())
    (out/'INSTALLED_DISTRIBUTIONS.txt').write_text('\n'.join(rows)+'\n',encoding='utf-8')
    if missing:
        print('LICENSE COLLECTION: FAIL — pacchetti mancanti:',', '.join(missing)); return 1
    print(f'LICENSE COLLECTION: PASS — {len(rows)} distribuzioni'); return 0
if __name__=='__main__': raise SystemExit(main())
