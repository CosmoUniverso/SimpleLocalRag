"""Offline three-way snapshot audit; never modifies inputs or publishes Git history."""
import argparse, hashlib, json, shutil
from pathlib import Path

def sha(p): return hashlib.sha256(p.read_bytes()).hexdigest()
def manifest(root):
    m={}
    for line in (root/'SOURCE_MANIFEST.sha256').read_text(encoding='utf-8').splitlines():
        h,n=line.split('  ',1); p=root/n
        if n in m or not p.resolve().is_relative_to(root.resolve()) or p.is_symlink() or not p.is_file() or sha(p)!=h: raise ValueError(f'Invalid manifest: {n}')
        m[n]=h
    return m

def audit(base,hw,rag,out):
    bm,hm,rm=map(manifest,(base,hw,rag))
    def tree(root,m):
        extras={str(p.relative_to(root)).replace('\\','/'):sha(p) for p in root.rglob('*') if p.is_file() and not any(x in ('.git','__pycache__') for x in p.relative_to(root).parts) and p.name!='SOURCE_MANIFEST.sha256'}
        if any(extras.get(n)!=v for n,v in m.items()): raise ValueError('Tree/manifest mismatch')
        return extras
    b,h,r=tree(base,bm),tree(hw,hm),tree(rag,rm); keys=b.keys()|h.keys()|r.keys()
    unknown_hw=sorted(n for n in b if n not in h and n not in bm)
    # Absence of unmanifested files in an export is not proof of Git deletion.
    dh={n for n in keys if b.get(n)!=h.get(n) and n not in unknown_hw}; dr={n for n in keys if b.get(n)!=r.get(n)}
    conflicts=sorted(n for n in dh&dr if h.get(n)!=r.get(n))
    if conflicts: raise ValueError(f'Conflicts requiring manual review: {conflicts}')
    out.mkdir(parents=True,exist_ok=False)
    merged=out/'dry_run_source'; merged.mkdir()
    expected={}
    for n in sorted(keys):
        origin=hw if n in dh else rag
        chosen=h if n in dh else r
        if n not in chosen: continue
        p=merged/n;p.parent.mkdir(parents=True,exist_ok=True);shutil.copy2(origin/n,p);expected[n]=chosen[n]
    (merged/'SOURCE_MANIFEST.sha256').write_text(''.join(f'{v}  {n}\n' for n,v in expected.items()),encoding='utf-8')
    assert manifest(merged)==expected
    protected={n:h[n] for n in sorted(dh) if n in h}
    for n in ('src/owned_bonsai_0287.py','src/windows_tcp_listeners.py','tests/test_bonsai_hardware_091.py','tests/test_windows_tcp_listeners.py'):
        protected[n]=h[n]
    assert all(sha(merged/n)==v for n,v in protected.items())
    report=dict(scope='snapshot simulation only; not Git merge or authorization',base_manifest_sha256=sha(base/'SOURCE_MANIFEST.sha256'),hardware_manifest_sha256=sha(hw/'SOURCE_MANIFEST.sha256'),rag_manifest_sha256=sha(rag/'SOURCE_MANIFEST.sha256'),counts=dict(base_manifest=len(bm),hardware_manifest=len(hm),rag_manifest=len(rm),merged_manifest=len(expected)),hardware_changes=sorted(dh),rag_changes=sorted(dr),conflicts=conflicts,manifest_regenerated=True,unmanifested_missing_from_hw_export=unknown_hw,protected_hardware=protected,hardware_removed=sorted(n for n in dh if n not in h),rag_changed_pins={n:r[n] for n in sorted(dr) if n in r},merged_file_pins=expected,merged_manifest_sha256=sha(merged/'SOURCE_MANIFEST.sha256'))
    (out/'merge_report.json').write_text(json.dumps(report,indent=2),encoding='utf-8');return report
if __name__=='__main__':
    p=argparse.ArgumentParser();[p.add_argument('--'+x,type=Path,required=True) for x in ('base','hw','rag','out')];a=p.parse_args();print(json.dumps(audit(a.base,a.hw,a.rag,a.out),indent=2))
