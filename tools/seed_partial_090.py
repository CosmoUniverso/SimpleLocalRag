"""Builder test only: seed a 1 MiB prefix to exercise real HTTP resume."""
import argparse
from pathlib import Path
from provisioning.download_bonsai import REL
from src.rc_bonsai_pin_0287 import PIN

def main():
    p=argparse.ArgumentParser();p.add_argument('--base',required=True);p.add_argument('--root',required=True);a=p.parse_args()
    model=Path(a.base)/'models'/'bonsai25-gguf'/'27B'/PIN['model']['name']
    partial=(Path(a.root)/REL).with_suffix('.gguf.part')
    with model.open('rb') as f,partial.open('xb') as out:out.write(f.read(1024*1024))
if __name__=='__main__':main()
