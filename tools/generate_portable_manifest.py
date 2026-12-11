#!/usr/bin/env python3
from __future__ import annotations
import argparse, sys
from pathlib import Path
ROOT = Path(__file__).resolve().parents[1]
if str(ROOT) not in sys.path: sys.path.insert(0, str(ROOT))
from src.file_manifest import generate_manifest, verify_manifest
from src.portable_integrity import PORTABLE_MUTABLE_NAMES

def main(argv=None):
    p=argparse.ArgumentParser(); p.add_argument('--root', required=True); p.add_argument('--output', default='PORTABLE_MANIFEST.sha256'); a=p.parse_args(argv)
    count=generate_manifest(a.root,a.output,exclude_names=PORTABLE_MUTABLE_NAMES)
    errors=verify_manifest(a.root,a.output,strict=True,exclude_names=PORTABLE_MUTABLE_NAMES)
    if errors:
        print('PORTABLE MANIFEST: FAIL'); [print(' -',e) for e in errors]; return 1
    print(f'PORTABLE MANIFEST: PASS — {count} file')
    return 0
if __name__=='__main__': raise SystemExit(main())
