"""Seal v0.9.2 assets, retaining the already approved 0294 supplier split."""
import argparse
import hashlib
import json
import re
import shutil
import zipfile
from pathlib import Path

from src.file_manifest import generate_manifest, verify_manifest, sha256_file
from src.portable_integrity import PORTABLE_MUTABLE_NAMES

ROOT = Path(__file__).resolve().parents[1]
PREFIX = 'SimpleLocalRAG-v0.9.2-win-x64'
LIMIT = 1_900_000_000


def supplier_pin():
    text = (ROOT/'release/v0.9.1/installer/pins_generated.go').read_text(encoding='ascii')
    url, = re.findall(r'supplierURL = "([^"]+)"', text)
    (name,size,digest), = re.findall(r'supplierWheel = asset\{"([^"]+)", (\d+), "([0-9a-f]{64})"\}', text)
    files = [dict(member=m,destination=d,sha256=h,size=int(n)) for m,d,h,n in re.findall(r'\{"(torch/lib/[^"/]+\.dll)", "(_internal/torch/lib/[^"/]+\.dll)", "([0-9a-f]{64})", (\d+)\}',text)]
    if len(files)!=35 or len({f['destination'].casefold() for f in files})!=35 or any(f['destination']!='_internal/'+f['member'] for f in files):
        raise ValueError('Historical supplier pin malformed')
    return dict(url=url,name=name,size=int(size),sha256=digest,files=files)


def pack_subset(root, out, excluded=(), limit=LIMIT):
    root, out = Path(root).resolve(), Path(out).resolve()
    if root==out or root in out.parents or out in root.parents or out.exists():
        raise ValueError('Fresh external archive directory required')
    excluded=set(excluded)
    files=[]
    for p in sorted(root.rglob('*')):
        if p.is_symlink() or getattr(p,'is_junction',lambda:False)():raise ValueError('Linked package input')
        if not p.is_file():continue
        rel=p.relative_to(root).as_posix()
        if p.suffix.lower() in ('.gguf','.part','.db','.sqlite','.whl') or p.name in ('selected_folder.txt','selected_model.txt','workspace_state.json') or rel.startswith(('pdf_docs/','backups/')):raise ValueError('Generated/private input: '+rel)
        if rel not in excluded:files.append(p)
    groups=[];group=[];size=0
    for p in files:
        n=p.stat().st_size+4096
        if n>limit:raise ValueError('Single file exceeds asset limit')
        if group and size+n>limit:groups.append(group);group=[];size=0
        group.append(p);size+=n
    if group:groups.append(group)
    if not groups:raise ValueError('Empty package')
    out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for i,group in enumerate(groups,1):
        name=PREFIX+(f'-part{i:02d}-of-{len(groups):02d}' if len(groups)>1 else '')+'.zip'
        dest=out/name
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            for p in group:z.write(p,'SimpleLocalRAG/'+p.relative_to(root).as_posix())
        if dest.stat().st_size>=2_000_000_000:raise ValueError('Asset exceeds cap')
        rows.append(f'{sha256_file(dest)}  {name}')
    (out/'SHA256SUMS.txt').write_text('\n'.join(rows)+'\n',encoding='ascii',newline='\n')
    return rows


def prepare(root,out,wheel):
    root,out,wheel=map(lambda p:Path(p).resolve(),(root,out,wheel))
    pin=supplier_pin()
    if wheel.name!=pin['name'] or wheel.stat().st_size!=pin['size'] or sha256_file(wheel)!=pin['sha256']:
        raise ValueError('Official wheel pin mismatch')
    if (root/'PORTABLE_MANIFEST.sha256').exists() or (root/'VENDOR_COMPONENTS.json').exists() or out.exists():raise ValueError('Fresh compiled stage required')
    for rel in ('SimpleLocalRAG.exe','bridge/SLR-Loopback.exe','bridge/SLR-Provision.exe','PUBLIC_RELEASE.json','REVIEWED_NOTICES/INDEX.json','REVIEWED_NOTICES/QT_SOURCE_AND_RELINKING.md'):
        if not (root/rel).is_file():raise ValueError('Required package file absent: '+rel)
    if json.loads((root/'PUBLIC_RELEASE.json').read_text(encoding='utf-8'))!={'version':'0.9.2','engine':'legacy','hardware':'0294'}:raise ValueError('Wrong release identity')
    with zipfile.ZipFile(wheel) as z:
        for f in pin['files']:
            member=z.getinfo(f['member']);p=root/f['destination']
            if member.file_size!=f['size']:raise ValueError('Supplier size mismatch')
            if not p.exists():
                p.parent.mkdir(parents=True,exist_ok=True)
                with z.open(member) as inp,p.open('xb') as dest:shutil.copyfileobj(inp,dest)
            if not p.is_file() or p.stat().st_size!=f['size'] or sha256_file(p)!=f['sha256']:raise ValueError('Supplier DLL mismatch: '+f['destination'])
    for name in ('nvperf_host.dll','cusolverMg64_11.dll'):(root/'_internal'/'torch'/'lib'/name).unlink(missing_ok=True)
    # Refuse new native torch DLLs until redistribution scope is reviewed.
    if {p.relative_to(root).as_posix() for p in (root/'_internal'/'torch'/'lib').glob('*.dll')}!={f['destination'] for f in pin['files']}:
        raise ValueError('Unexpected PyTorch native inventory')
    (root/'VENDOR_COMPONENTS.json').write_text(json.dumps(pin,indent=2)+'\n',encoding='utf-8',newline='\n')
    generate_manifest(root,'PORTABLE_MANIFEST.sha256',exclude_names=PORTABLE_MUTABLE_NAMES)
    errors=verify_manifest(root,'PORTABLE_MANIFEST.sha256',strict=True,exclude_names=PORTABLE_MUTABLE_NAMES)
    if errors:raise ValueError('Full install manifest: '+str(errors[:5]))
    # Do NOT redistribute the wheel or the 35 supplier DLLs. Setup reconstitutes them.
    return pack_subset(root,out,[f['destination'] for f in pin['files']])


if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__)
    for name in ('root','out','wheel'):p.add_argument('--'+name,required=True)
    a=p.parse_args();print('\n'.join(prepare(a.root,a.out,a.wheel)))
