import hashlib,io,tempfile,unittest,zipfile,os
from pathlib import Path
from unittest.mock import patch
from provisioning.download_bonsai import provision,REL,SHA,SIZE
from tools.archive_public_090 import pack,extract
from src.public_release_090 import configure
from src.rc_bonsai_pin_0287 import PIN

DATA=b'abc123456789'
class Response(io.BytesIO):
    def __init__(self,data,status,headers):super().__init__(data);self.status=status;self.headers=headers
class Opener:
    def __init__(self,response):self.response=response;self.request=None
    def open(self,req,timeout):self.request=req;return self.response
class Public(unittest.TestCase):
    def test_network_helper_isolated(self):
        root=Path(__file__).resolve().parents[1]
        for path in (root/'src').glob('*.py'):
            self.assertNotIn('from provisioning',path.read_text(encoding='utf-8'));self.assertNotIn('import provisioning',path.read_text(encoding='utf-8'))
    def test_pin(self):self.assertEqual((SIZE,SHA),(PIN['model']['size'],PIN['model']['sha256']))
    def test_portable_profile(self):
        with patch.dict(os.environ,{'SLR_RC_E5_PATH':'external','SLR_RC_BONSAI_BASE':'external','SLR_AUDIT_0224':'1'},clear=False):
            target=configure(Path.cwd());self.assertEqual(target,Path.cwd()/REL);self.assertNotIn('SLR_RC_E5_PATH',os.environ);self.assertEqual(os.environ['SLR_RC_API_0287'],'1');self.assertNotIn('SLR_RC_GENERATION_0287',os.environ);self.assertNotIn('SLR_RC_RETRIEVAL_0286',os.environ);self.assertNotIn('SLR_AUDIT_0224',os.environ)
    def download(self,root,op):return provision(root,opener=op,size=len(DATA),sha=hashlib.sha256(DATA).hexdigest(),progress=lambda x:None)
    def test_resume(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/REL;p.parent.mkdir(parents=True);part=p.with_suffix('.gguf.part');part.write_bytes(DATA[:3]);op=Opener(Response(DATA[3:],206,{'Content-Range':f'bytes 3-{len(DATA)-1}/{len(DATA)}','Content-Length':str(len(DATA)-3)}));self.download(td,op);self.assertEqual(op.request.get_header('Range'),'bytes=3-');self.assertEqual(p.read_bytes(),DATA);self.assertFalse(part.exists())
    def test_restart_if_range_ignored(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/REL;p.parent.mkdir(parents=True);p.with_suffix('.gguf.part').write_bytes(b'old');self.download(td,Opener(Response(DATA,200,{})));self.assertEqual(p.read_bytes(),DATA)
    def test_hash_rejected(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/REL
            with self.assertRaises(ValueError):self.download(td,Opener(Response(b'x'*len(DATA),200,{})))
            self.assertFalse(p.exists());self.assertFalse(p.with_suffix('.gguf.part').exists())
    def test_interruption_preserves_partial(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(IOError):self.download(td,Opener(Response(DATA[:4],200,{})))
            self.assertEqual((Path(td)/REL).with_suffix('.gguf.part').read_bytes(),DATA[:4])
    def test_bad_range(self):
        with tempfile.TemporaryDirectory() as td:
            with self.assertRaises(ValueError):self.download(td,Opener(Response(DATA,206,{'Content-Range':'bytes 1-12/13'})))
            self.assertFalse((Path(td)/REL).exists())
    def test_existing_offline(self):
        with tempfile.TemporaryDirectory() as td:
            p=Path(td)/REL;p.parent.mkdir(parents=True);p.write_bytes(DATA);self.download(td,None)
    def test_split_archive(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'root';root.mkdir();(root/'a').write_bytes(DATA);(root/'b').write_bytes(DATA);out=Path(td)/'out';pack(root,out,limit=5000);zips=list(out.glob('*.zip'));self.assertEqual(len(zips),2)
            extract(out,Path(td)/'clean')
            self.assertEqual((Path(td)/'clean'/'SimpleLocalRAG'/'a').read_bytes(),DATA)
    def test_archive_rejects_model(self):
        with tempfile.TemporaryDirectory() as td:
            root=Path(td)/'root';root.mkdir();(root/'a.gguf').write_bytes(DATA)
            with self.assertRaises(ValueError):pack(root,Path(td)/'out')
