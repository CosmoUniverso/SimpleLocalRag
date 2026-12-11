"""Builder only: copy exactly the 0287 verified runtime, not user data or model."""
import argparse
import shutil
from pathlib import Path
from src.owned_bonsai_0287 import verify_assets
from src.rc_bonsai_pin_0287 import PIN

def assemble(base, portable, e5):
    exe,_=verify_assets(base)
    dst=Path(portable)/'models'/'bonsai'/'bin'/'cuda';dst.mkdir(parents=True,exist_ok=False)
    for item in [PIN['runtime'],*PIN['dlls']]: shutil.copy2(exe.parent/item['name'],dst/item['name'])
    e5=Path(e5).resolve(strict=True)
    from tools.setup_semantic_e5 import validate_tree, verify_manifest, ALLOWED_FILES, MANIFEST_FILE
    validate_tree(e5)
    if (e5/MANIFEST_FILE).is_file():
        print('E5 local manifest:',verify_manifest(e5),'files')
    else:
        print('E5 local manifest missing; package hashes will seal the actual files; upstream provenance review required')
    allowed=set(ALLOWED_FILES)|{MANIFEST_FILE,'config_sentence_transformers.json','LICENSE','LICENSE.txt','NOTICE','NOTICE.txt'}
    actual={p.relative_to(e5).as_posix() for p in e5.rglob('*') if p.is_file() and '.cache' not in p.relative_to(e5).parts}
    if actual-allowed:raise ValueError('Unexpected files in E5 tree; review before packaging')
    shutil.copytree(e5,Path(portable)/'models'/'embedding'/'multilingual-e5-small',ignore=shutil.ignore_patterns('.cache'))
if __name__=='__main__':
    p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--portable',required=True);p.add_argument('--e5',required=True);a=p.parse_args();assemble(a.base,a.portable,a.e5)
