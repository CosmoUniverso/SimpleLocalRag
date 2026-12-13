"""Structural ANA-009 regression tests using real PDF extraction and proof."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from reportlab.pdfgen import canvas
from src.evidence_locator import locate_quote, _blocks
from src.rag_provenance_003 import assess_provenance
from src.release_profile_0270 import activate, consume_args
from src.rc_generation_0287 import answer as rc_answer
from tools.pilot_rag_004 import make_engine
from test_rag_quality_004 import FakeBackend


class Structure007(unittest.TestCase):
    def setUp(self):
        tmp = TemporaryDirectory(); self.addCleanup(tmp.cleanup)
        self.root = Path(tmp.name)

    def fixture(self, style, *, valid=False):
        p = self.root / (style + '.pdf')
        c = canvas.Canvas(str(p), invariant=1); c.setFont('Helvetica', 10)
        c.drawString(45,750,'Registro operativo del reparto tecnico e della procedura.' if valid else 'Registro per la misurazione del tempo di collaudo.')
        c.drawString(45,736,'La durata nominale della finestra di campionamento è 18' if valid else 'Il numero progressivo del registro di collaudo è 18')
        if style == 'rule': c.line(40,731,310,731)
        if style == 'table': c.rect(40,731,270,14); c.rect(40,717,270,14)
        if style == 'cell':
            c.rect(40,710,300,50); c.rect(340,710,80,50)
        if style == 'decoration':
            c.line(350,731,450,731); c.line(40,705,310,705)
        c.drawString(45,722,'secondi.')
        if not valid: c.drawString(45,692,'Il tempo effettivo di campionamento è 32 secondi.')
        c.save(); return p

    def assess(self,p,value,layout):
        text = _blocks(p,1)[0][1]
        q = locate_quote(p,text,page=1); self.assertIsNotNone(q)
        h = dict(source_file=p.name,page_number=1,chunk_index=0,text=text)
        ps = [dict(ref='F1',source=p.name,page=1,chunk=0,text=text,exact_quote=q['quote'],verified=True)]
        before = hashlib.sha256(p.read_bytes()).hexdigest()
        d,stats = assess_provenance(f'Il tempo di campionamento è {value} secondi [F1].',ps,[h],lambda name:self.root/name,question='Qual è il tempo effettivo di campionamento?',scope_policy='notice',quantity_layout=layout)
        self.assertEqual(before,hashlib.sha256(p.read_bytes()).hexdigest()); self.assertEqual(ps[0]['text'],text); self.assertEqual(h['text'],text)
        self.assertGreaterEqual(stats['extractions'],1)
        return d

    def test_strong_rule_and_cell_counterexamples(self):
        for style in ('rule','table'):
            with self.subTest(style=style):
                p=self.fixture(style)
                self.assertTrue(self.assess(p,18,True).accepted)
                self.assertEqual(self.assess(p,18,'structural').reason,'quantity_support_unresolved')
                self.assertTrue(self.assess(p,32,'structural').accepted)

    def test_plain_wrap_and_decorative_edges(self):
        for style in ('plain','decoration','cell'):
            with self.subTest(style=style):
                p=self.fixture(style,valid=True)
                self.assertTrue(self.assess(p,18,'structural').accepted)
                self.assertFalse(self.assess(p,19,'structural').accepted)

    def test_profile_isolation_and_single_call(self):
        old={}; new={}; activate('rag_quality_006',old); activate('rag_quality_007',new)
        self.assertEqual(old,{k:v for k,v in new.items() if k!='SLR_RAG_QUALITY_007'})
        self.assertEqual(consume_args(['slr','--rag-quality-007'],new),(['slr'],'rag_quality_007'))
        self.assertEqual(new['SLR_RAG_GENERATION_004'],'concise_scoped'); activate('legacy',new); self.assertEqual(new,{})
        p=self.fixture('rule'); t=_blocks(p,1)[0][1]; a='Il tempo di campionamento è 18 secondi [F1].'
        b=FakeBackend(a); e=make_engine(b,self.root); e.rag_quality_005=True; e.rag_quality_006=True; e.rag_quality_007=True; e.rag_generation_004='concise_scoped'
        result,hits=rc_answer(e,'Qual è il tempo effettivo di campionamento?', [dict(source_file=p.name,page_number=1,chunk_index=0,text=t)])
        self.assertEqual(b.calls,1); self.assertEqual(result,'Non ho informazioni sufficienti'); self.assertEqual(hits,[])
