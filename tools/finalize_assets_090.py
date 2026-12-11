"""Repackage the already compiled 0290 ZIPs with approved notices, no code changes.
This tool cannot determine license compliance. Human review is required.
"""
from __future__ import annotations
import argparse, hashlib, json, shutil
from pathlib import Path
from tools.archive_public_090 import pack, extract
from src.file_manifest import generate_manifest, verify_manifest
from src.portable_integrity import PORTABLE_MUTABLE_NAMES

EXE = '9df2bc1290e704c5e429f1ebf3c164918b74a8292eb745f2678fb7bc9a4093a1'
BRIDGE = 'eb23ed59cdf445745b2bb8c41150d73d9b25ecddd7a151060e534c4491ba684d'
GATES = {'qt','pdfium','tokenizers','runtime_cuda','e5','sqlcipher','remaining_bundle'}

def sha(p):
    with p.open('rb') as f: return hashlib.file_digest(f,'sha256').hexdigest()

def finalize(original, notices, review, stage, out):
    root=Path(__file__).resolve().parents[1]
    original,notices,review,stage,out=map(lambda p:Path(p).resolve(),(original,notices,review,stage,out))
    approval=json.loads(review.read_text(encoding='utf-8-sig'))
    if approval.get('exe_sha256')!=EXE or approval.get('original_asset_list_sha256')!=sha(original/'SHA256SUMS.txt'):
        raise ValueError('Review does not identify this original 0290 build')
    if not approval.get('reviewer','').strip() or not approval.get('reviewed_on','').strip(): raise ValueError('Reviewer and date required')
    checks=approval.get('gates',{})
    if set(checks)!=GATES or any(v.get('status')!='PASS' or not v.get('evidence','').strip() for v in checks.values()):
        raise ValueError('Binary license review incomplete; do not publish')
    if not notices.is_dir() or not any(p.is_file() for p in notices.rglob('*')): raise ValueError('Verified notice files required')
    if any(p.is_symlink() or (p.is_file() and p.suffix.lower() not in {'.txt','.md','.html','.htm','.json','.pdf','.rst','.csv'}) for p in notices.rglob('*')):
        raise ValueError('Only reviewed documentation files, no binaries/symlinks')
    if stage.exists() or out.exists(): raise ValueError('Use fresh stage and output paths; existing assets never overwritten')
    if any(p==q or p in q.parents for p in (stage,out) for q in (original,notices,review,root)) or stage in out.parents or out in stage.parents:
        raise ValueError('Keep staging and output separate from inputs')
    extract(original,stage)
    portable=stage/'SimpleLocalRAG'
    errors=verify_manifest(portable,'PORTABLE_MANIFEST.sha256',strict=True,exclude_names=PORTABLE_MUTABLE_NAMES)
    if errors: raise ValueError('Original package manifest mismatch: '+str(errors[:4]))
    if sha(portable/'SimpleLocalRAG.exe')!=EXE or sha(portable/'bridge/SLR-Loopback.exe')!=BRIDGE:
        raise ValueError('Original executable identity mismatch')
    original_native={p.relative_to(portable).as_posix():sha(p) for p in portable.rglob('*') if p.is_file() and p.suffix.lower() in {'.exe','.dll','.pyd'}}
    for name in ('LICENSE','NOTICE','THIRD_PARTY_NOTICES.md','CHANGELOG.md','LICENSES.md'):
        shutil.copyfile(root/name,portable/name)
    shutil.copyfile(root/'release090/README.md',portable/'README.md')
    shutil.copyfile(root/'release090/THIRD_PARTY.md',portable/'THIRD_PARTY.md')
    shutil.copytree(notices,portable/'REVIEWED_NOTICES',dirs_exist_ok=False)
    # Approval is a private review record; distribute the notices, not reviewer identity.
    for rel,h in original_native.items():
        if sha(portable/rel)!=h: raise ValueError('Native file unexpectedly changed: '+rel)
    generate_manifest(portable,'PORTABLE_MANIFEST.sha256',exclude_names=PORTABLE_MUTABLE_NAMES)
    errors=verify_manifest(portable,'PORTABLE_MANIFEST.sha256',strict=True,exclude_names=PORTABLE_MUTABLE_NAMES)
    if errors: raise ValueError('Final manifest mismatch: '+str(errors[:4]))
    pack(portable,out)
    print('Staged final assets:',out)
    print('Original executable preserved:',EXE)
    print('Do not publish before independent acceptance test on these exact assets.')

def main():
    p=argparse.ArgumentParser();
    for n in ('original','notices','review','stage','out'): p.add_argument('--'+n,required=True)
    a=p.parse_args();finalize(**vars(a))
if __name__=='__main__':main()
