"""Lossless adapter for the analyst's public QA-0001 runner archive. No gold access."""
import argparse, hashlib, json, shutil, tempfile, zipfile
from pathlib import Path
from qualification import safe, sha, write, sealed

QA_SHA='62d0b1a760d695a6484943b3d99793c02ccd044cc78fa9ddd65f9ea3f060d8aa'
QA_GOLD_SHA='880c506396eb7a41e33f22a2a12948383294f4d7066f406df79795d053bcf0ed'

def adapt(archive, out, *, expected_sha=QA_SHA):
    if sha(archive)!=expected_sha: raise ValueError('Public archive seal mismatch')
    if out.exists(): raise ValueError('Use a new staging directory')
    with zipfile.ZipFile(archive) as z, tempfile.TemporaryDirectory(dir=out.parent) as td:
        names=z.namelist(); root=Path(td)/'bundle'; root.mkdir(); docs=root/'documents'; docs.mkdir()
        if len(set(names))!=len(names) or len({n.casefold() for n in names})!=len(names): raise ValueError('Duplicate archive entry')
        entries={}
        for line in z.read('SHA256SUMS.txt').decode('utf-8-sig').splitlines():
            h,n=line.split('  ',1); safe(root,n)
            if n in entries or len(h)!=64 or any(c not in '0123456789abcdef' for c in h): raise ValueError('Invalid manifest entry')
            entries[n]=h
        if set(entries)!=set(names)-{'SHA256SUMS.txt'}: raise ValueError('Archive manifest mismatch')
        for n in names:
            safe(root,n); info=z.getinfo(n)
            if info.is_dir() or (info.external_attr>>16)&0o170000==0o120000: raise ValueError('Non-regular archive entry')
        for n,h in entries.items():
            if hashlib.sha256(z.read(n)).hexdigest()!=h: raise ValueError('Member hash mismatch: '+n)
        qbytes=z.read('questions.json'); qs=json.loads(qbytes)
        hashes={n[len('corpus/'):]:h for n,h in entries.items() if n.startswith('corpus/')}
        if expected_sha==QA_SHA and (len(hashes),len(qs),len(entries))!=(48,64,50): raise ValueError('Unexpected QA-0001 inventory')
        if not isinstance(qs,list) or not qs or any(not isinstance(q,dict) or set(q)!={'id','question'} for q in qs): raise ValueError('Public questions must have only id/question')
        for n in hashes:
            p=safe(docs,n);p.parent.mkdir(parents=True,exist_ok=True);p.write_bytes(z.read('corpus/'+n))
        (root/'questions.original.json').write_bytes(qbytes)
        write(root/'input.json',dict(dataset_id='SLR-QA-0001' if expected_sha==QA_SHA else 'synthetic-transport-test',split='qualification',provenance='Lossless public transport; original archive separately preserved; no evaluator labels',documents=hashes,questions=qs))
        m,h=sealed(root)
        write(root/'transport.json',dict(schema='qa-public-v1',archive_sha256=expected_sha,source_questions_sha256=sha(root/'questions.original.json'),source_manifest_sha256=hashlib.sha256(z.read('SHA256SUMS.txt')).hexdigest(),input_sha256=h,question_order=[q['id'] for q in qs],document_map={f'corpus/{n}':{'path':f'documents/{n}','sha256':v} for n,v in hashes.items()},verified_member_count=len(entries)))
        sealed(root); shutil.move(str(root),str(out))
    return out

def verify_public_archive(archive,bundle,*,expected_sha=QA_SHA):
    # Re-adapt in disposable staging and compare exact input and transport seals.
    # No trust in an editable transport receipt alone; original public ZIP remains immutable.
    with tempfile.TemporaryDirectory() as td:
        derived=adapt(archive,Path(td)/'derived',expected_sha=expected_sha)
        if sealed(derived)!=sealed(bundle) or sha(derived/'transport.json')!=sha(bundle/'transport.json') or (derived/'questions.original.json').read_bytes()!=(bundle/'questions.original.json').read_bytes():raise ValueError('Staged bundle is not the original public archive')
    return True

if __name__=='__main__':
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--archive',type=Path,required=True);p.add_argument('--out',type=Path,required=True);a=p.parse_args();adapt(a.archive,a.out);print('Public bundle staged; no inference authorized.')
