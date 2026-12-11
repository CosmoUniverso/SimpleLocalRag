import hashlib,json,tempfile,unittest
from pathlib import Path
from unittest.mock import patch
from tools import finalize_assets_090 as f
from tools.archive_public_090 import pack,extract
from src.file_manifest import generate_manifest,verify_manifest
from src.portable_integrity import PORTABLE_MUTABLE_NAMES

class Finalize(unittest.TestCase):
    def test_existing_build_preserved_and_incomplete_review_refused(self):
        with tempfile.TemporaryDirectory() as td:
            base=Path(td); p=base/'portable'; (p/'bridge').mkdir(parents=True)
            (p/'SimpleLocalRAG.exe').write_bytes(b'fake exe')
            (p/'bridge/SLR-Loopback.exe').write_bytes(b'fake bridge')
            (p/'bridge/SLR-Provision.exe').write_bytes(b'fake helper')
            generate_manifest(p,'PORTABLE_MANIFEST.sha256',exclude_names=PORTABLE_MUTABLE_NAMES)
            original=base/'original'; pack(p,original)
            notices=base/'notices';notices.mkdir();(notices/'LICENSE.txt').write_text('test fixture',encoding='utf-8')
            review=base/'review.json'; exe=f.sha(p/'SimpleLocalRAG.exe'); bridge=f.sha(p/'bridge/SLR-Loopback.exe')
            approval={'exe_sha256':exe,'original_asset_list_sha256':f.sha(original/'SHA256SUMS.txt'),'reviewer':'fixture','reviewed_on':'fixture','gates':{g:{'status':'PENDING','evidence':''} for g in f.GATES}}
            review.write_text(json.dumps(approval),encoding='utf-8')
            with patch.object(f,'EXE',exe),patch.object(f,'BRIDGE',bridge):
                with self.assertRaisesRegex(ValueError,'incomplete'):f.finalize(original,notices,review,base/'stage',base/'assets')
                self.assertFalse((base/'stage').exists())
                approval['gates']={g:{'status':'PASS','evidence':'fixture only'} for g in f.GATES};review.write_text(json.dumps(approval),encoding='utf-8')
                f.finalize(original,notices,review,base/'stage',base/'assets')
                extract(base/'assets',base/'check')
                result=base/'check/SimpleLocalRAG'
                self.assertEqual(f.sha(result/'SimpleLocalRAG.exe'),exe)
                self.assertEqual(f.sha(result/'bridge/SLR-Loopback.exe'),bridge)
                self.assertTrue((result/'LICENSE').is_file())
                self.assertTrue((result/'REVIEWED_NOTICES/LICENSE.txt').is_file())
                self.assertFalse(verify_manifest(result,'PORTABLE_MANIFEST.sha256',strict=True,exclude_names=PORTABLE_MUTABLE_NAMES))
                with self.assertRaisesRegex(ValueError,'fresh'):f.finalize(original,notices,review,base/'stage',base/'assets')
