"""Inventory actual builder distributions and their license/notice files for review."""
import argparse
import importlib.metadata as md
import json
from pathlib import Path
import re
import sys


def collect(out):
    out=Path(out);out.mkdir(parents=True,exist_ok=True)
    rows=[]
    for dist in sorted(md.distributions(),key=lambda d:(d.metadata.get('Name','').lower(),d.version)):
        name=dist.metadata.get('Name','unknown');version=dist.version
        ident=re.sub(r'[^A-Za-z0-9._-]','_',name+'-'+version)
        candidates=[]
        for f in dist.files or []:
            base=Path(str(f)).name.lower()
            if any(x in base for x in ('license','licence','copying','notice','copyright')):
                src=Path(dist.locate_file(f))
                if src.is_file():
                    # collect only files under the installed distribution, never arbitrary workspace paths
                    try:src.resolve().relative_to(Path(dist.locate_file('')).resolve())
                    except ValueError:continue
                    if src.stat().st_size>10_000_000:continue
                    candidates.append(src)
        files=[]
        for i,src in enumerate(candidates,1):
            target=f'{ident}-{i}-{re.sub(r"[^A-Za-z0-9._-]","_",src.name)}';(out/target).write_bytes(src.read_bytes());files.append(target)
        rows.append(dict(name=name,version=version,declared_license=dist.metadata.get('License-Expression') or dist.metadata.get('License',''),notice_files=files))
    for name in ('LICENSE.txt','LICENSE'):
        p=Path(sys.base_prefix)/name
        if p.is_file():(out/'Python-runtime-license.txt').write_bytes(p.read_bytes());break
    (out/'BUILDER_INVENTORY.json').write_text(json.dumps({'scope':'builder environment, not exact shipped SBOM; manual review required','distributions':rows},ensure_ascii=False,indent=2),encoding='utf-8')
    print('Builder distributions:',len(rows),'without detected notices:',sum(not r['notice_files'] for r in rows))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--output',required=True);a=p.parse_args();collect(a.output)
