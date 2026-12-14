"""ZIP64 package, separate ordinary ZIPs if the GitHub asset cap requires it."""
import argparse,hashlib,zipfile
from pathlib import Path
LIMIT=1_900_000_000

def pack(root,out,limit=LIMIT,*,candidate=False):
    root=Path(root).resolve();out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    files=sorted(p for p in root.rglob('*') if p.is_file())
    if any(p.suffix in ('.gguf','.part') or p.name in ('knowledge.db','selected_folder.txt','selected_model.txt','workspace_state.json') for p in files):raise ValueError('Private or generated files in candidate')
    groups=[];group=[];size=0
    for p in files:
        n=p.stat().st_size+4096
        if n>limit:raise ValueError('Single file exceeds conservative asset limit')
        if group and size+n>limit:groups.append(group);group=[];size=0
        group.append(p);size+=n
    if group:groups.append(group)
    hashes=[]
    for i,group in enumerate(groups,1):
        prefix='SimpleLocalRAG-cpu-p0-win-x64' if candidate else 'SimpleLocalRAG-v0.9.0-win-x64'
        name=prefix+(f'-part{i:02d}-of-{len(groups):02d}' if len(groups)>1 else '')+'.zip'
        dest=out/name
        with zipfile.ZipFile(dest,'x',zipfile.ZIP_DEFLATED,compresslevel=3,allowZip64=True) as z:
            for p in group:z.write(p,'SimpleLocalRAG/'+p.relative_to(root).as_posix())
        if dest.stat().st_size>=2_000_000_000:raise ValueError('Asset exceeds cap')
        with dest.open('rb') as f:h=hashlib.file_digest(f,'sha256').hexdigest()
        hashes.append(f'{h}  {name}')
    (out/'SHA256SUMS.txt').write_text('\n'.join(hashes)+'\n',encoding='ascii')
def extract(assets,out):
    assets=Path(assets).resolve();out=Path(out).resolve();out.mkdir(parents=True,exist_ok=False)
    seen=set()
    for row in (assets/'SHA256SUMS.txt').read_text(encoding='ascii').splitlines():
        expected,name=row.split('  ',1)
        if Path(name).name!=name:raise ValueError('Asset name')
        with (assets/name).open('rb') as f:
            if hashlib.file_digest(f,'sha256').hexdigest()!=expected:raise ValueError('Asset checksum')
        with zipfile.ZipFile(assets/name) as z:
            for info in z.infolist():
                path=Path(info.filename)
                if path.is_absolute() or '..' in path.parts or path.parts[0]!='SimpleLocalRAG' or info.filename.casefold() in seen:raise ValueError('Unsafe ZIP entry')
                seen.add(info.filename.casefold());z.extract(info,out)

if __name__=='__main__':
    p=argparse.ArgumentParser();g=p.add_mutually_exclusive_group(required=True);g.add_argument('--root');g.add_argument('--extract');p.add_argument('--out',required=True);p.add_argument('--candidate',action='store_true');a=p.parse_args();extract(a.extract,a.out) if a.extract else pack(a.root,a.out,candidate=a.candidate)
