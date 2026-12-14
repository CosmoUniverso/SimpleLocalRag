"""Development tests for comparison-only layout normalization; real originals."""
import hashlib
from pathlib import Path
from tempfile import TemporaryDirectory
import unittest
from src.rag_provenance_003 import assess_provenance
from src.rag_quantity_006 import normalize
from src.release_profile_0270 import activate, consume_args
from src.evidence_locator import locate_quote, _blocks
from src.evidence_verifier import ABSTAIN
from tools.pilot_rag_004 import make_engine
from test_rag_quality_004 import FakeBackend
from src.rc_generation_0287 import answer as rc_answer


class Quantity006(unittest.TestCase):
    def setUp(self):
        self.tmp=TemporaryDirectory();self.addCleanup(self.tmp.cleanup);self.root=Path(self.tmp.name)

    def check(self,path,answer,*,shown=None,page=None,expected=True,old=None):
        raw=_blocks(path,page)[0][1];text=raw if shown is None else shown
        quote=locate_quote(path,text,page=page)
        self.assertIsNotNone(quote,repr(text))
        p=dict(ref='F1',source=path.name,page=page,chunk=1,text=text,exact_quote=quote['quote'],verified=True)
        h=dict(source_file=path.name,page_number=page,chunk_index=1,text=text)
        before=hashlib.sha256(path.read_bytes()).hexdigest()
        original=(p.copy(),h.copy())
        d,stats=assess_provenance(answer,[p],[h],lambda s:self.root/s,scope_policy='notice',quantity_layout=True)
        self.assertEqual(d.accepted,expected,(d,repr(text),answer))
        if old is not None:
            b,_=assess_provenance(answer,[p],[h],lambda s:self.root/s,scope_policy='notice')
            self.assertEqual(b.accepted,old,b)
        self.assertEqual(before,hashlib.sha256(path.read_bytes()).hexdigest())
        self.assertEqual((p,h),original)
        if d.reason != 'uncited_unit': self.assertGreaterEqual(stats['extractions'],1)
        return d

    def txt(self,text):
        p=self.root/'procedure.txt';p.write_bytes(text.encode('utf-8'));return p

    def pdf(self,first,second,*,gap=14,x2=45):
        from reportlab.pdfgen import canvas
        p=self.root/'procedure.pdf';c=canvas.Canvas(str(p));c.setFont('Helvetica',10)
        c.drawString(45,750,'Registro operativo del reparto tecnico e della procedura.')
        c.drawString(45,736,first);c.drawString(x2,736-gap,second);c.save();return p

    def test_horizontal_unicode_and_tabs_actual_txt(self):
        for sep in ('\t','\u00a0','\u202f','\u2009','\u3000',' \t '):
            with self.subTest(sep=repr(sep)):
                p=self.txt('Registro operativo del reparto tecnico. La durata nominale è 18'+sep+'secondi.')
                self.check(p,'La durata nominale è 18 secondi [F1].')
                self.check(p,'La durata nominale è 18 minuti [F1].',expected=False)

    def test_horizontal_on_answer_does_not_bypass_units(self):
        p=self.txt('Registro operativo del reparto tecnico. La durata nominale è 18 secondi.')
        self.check(p,'La durata nominale è 18\u202fsecondi [F1].')
        self.check(p,'La durata nominale è 18\u202fminuti [F1].',expected=False)
        self.check(p,'La durata nominale è -18\u202fsecondi [F1].',expected=False)

    def test_measurement_percent_and_points(self):
        p=self.txt('Registro operativo del reparto tecnico. La pressione è 6\u00a0bar. La variazione è 12\u202fper cento.')
        self.check(p,'La pressione è 6 bar [F1].',old=False)
        self.check(p,'La pressione è 6 kg [F1].',expected=False)
        self.check(p,'La variazione è 12% [F1].',old=False)
        self.check(p,'La variazione è 12 punti percentuali [F1].',expected=False)
        p=self.txt('Registro operativo del reparto tecnico. La variazione è 12\u202fpunti\u00a0percentuali.')
        self.check(p,'La variazione è 12 punti percentuali [F1].',old=False)
        self.check(p,'La variazione è 12% [F1].',expected=False)

    def test_soft_wrap_actual_pdf(self):
        p=self.pdf('La durata nominale della finestra di campionamento è 18','secondi.')
        self.assertIn('18\nsecondi.',_blocks(p,1)[0][1])
        self.check(p,'La durata nominale è 18 secondi [F1].',page=1,old=False)
        self.check(p,'La durata nominale è 18 minuti [F1].',page=1,expected=False)
        self.check(p,'La durata nominale è 8 secondi [F1].',page=1,expected=False)
        self.check(p,'La durata nominale è -18 secondi [F1].',page=1,expected=False)

    def test_pdf_paragraph_gap_and_indentation(self):
        for gap,x in ((35,45),(14,160)):
            with self.subTest(gap=gap,x=x):
                p=self.pdf('Il numero di protocollo del reparto tecnico è 18','secondi.',gap=gap,x2=x)
                self.assertIn('18\nsecondi.',_blocks(p,1)[0][1])
                self.check(p,'La durata nominale è 18 secondi [F1].',page=1,expected=False,old=False)

    def test_pdf_bare_value_heading_or_adjective(self):
        for first,second in (('18','secondi.'),('Registro dei valori: 18','secondi.'),('La quantità dei contenitori conservati è 18','secondi campioni registrati.')):
            with self.subTest(first=first,second=second):
                p=self.pdf(first,second)
                self.check(p,'La durata nominale è 18 secondi [F1].',page=1,expected=False,old=False)

    def test_pdf_short_line_not_proven_wrap(self):
        p=self.pdf('Il codice del lotto è 18','secondi.')
        self.check(p,'La durata nominale è 18 secondi [F1].',page=1,expected=False,old=False)

    def test_projection_can_remove_meaning(self):
        from tools.replay_rag_006 import project_cited_only
        t='Il seguente esempio è falso. Il varco resta aperto. Il custode autorizza l’accesso. In realtà il varco resta chiuso.'
        p=self.txt(t)
        a='Il varco resta aperto. Il custode autorizza l’accesso [F1].'
        self.check(p,a,expected=False)
        projected=project_cited_only(a)
        self.assertEqual(projected,'Il custode autorizza l’accesso [F1].')
        # The old deterministic gate also accepts this unsupported projection.
        self.check(p,projected,expected=True)

    def test_crlf_and_vertical_separators(self):
        self.assertEqual(normalize('La durata nominale è 18\r\nsecondi.',pdf_wrap=True),'La durata nominale è 18 secondi.')
        for sep in ('\r\n\r\n','\r\n','\n \n','\u2028','\u2029','\v','\f','\r','\n'):
            with self.subTest(sep=repr(sep)):
                p=self.txt('Registro operativo del reparto tecnico. Il codice del lotto è 18'+sep+'secondi.')
                self.check(p,'La durata nominale è 18 secondi [F1].',expected=False,old=False)
        for sep in ('\r\n\r\n','\n \n','\u2028','\u2029','\v','\f','\r'):
            t='La durata nominale è 18'+sep+'secondi.'
            self.assertEqual(normalize(t,pdf_wrap=True),t)

    def test_original_boundaries_not_index_reflow(self):
        p=self.txt('Registro operativo del reparto tecnico. Il codice del lotto è 18\r\n\r\nsecondi.')
        self.check(p,'La durata nominale è 18 secondi [F1].',shown='Registro operativo del reparto tecnico. Il codice del lotto è 18\u00a0secondi.',expected=False)

    def test_actual_docx_paragraphs_and_table(self):
        import docx
        p=self.root/'procedure.docx';d=docx.Document();d.add_paragraph('Registro operativo del reparto tecnico.');d.add_paragraph('La durata nominale è 18\u00a0secondi.');d.save(p)
        self.check(p,'La durata nominale è 18 secondi [F1].',old=False)
        d=docx.Document();d.add_paragraph('Registro operativo del reparto tecnico.');d.add_paragraph('Il codice del lotto è 18');d.add_paragraph('secondi.');d.save(p)
        self.check(p,'La durata nominale è 18 secondi [F1].',expected=False,old=False)
        d=docx.Document();d.add_paragraph('Registro operativo del reparto tecnico.');t=d.add_table(rows=1,cols=2);t.cell(0,0).text='18';t.cell(0,1).text='secondi.';d.save(p)
        self.check(p,'La durata nominale è 18 secondi [F1].',expected=False,old=False)

    def test_no_cross_source_join(self):
        p1=self.root/'one.txt';p2=self.root/'two.txt';p1.write_text('Registro del reparto tecnico. Il codice del lotto è 18.',encoding='utf-8');p2.write_text('Registro del reparto tecnico. Si usa il termine secondi.',encoding='utf-8')
        ps=[];hs=[]
        for i,p in enumerate((p1,p2),1):
            t=p.read_text();q=locate_quote(p,t);ps.append(dict(ref=f'F{i}',source=p.name,page=None,chunk=1,text=t,exact_quote=q['quote'],verified=True));hs.append(dict(source_file=p.name,page_number=None,chunk_index=1,text=t))
        d,_=assess_provenance('La durata nominale è 18 secondi [F1][F2].',ps,hs,lambda s:self.root/s,scope_policy='notice',quantity_layout=True)
        self.assertFalse(d.accepted)

    def test_mutated_original_not_recovered(self):
        p=self.pdf('La durata nominale della finestra di campionamento è 18','secondi.');t=_blocks(p,1)[0][1];q=locate_quote(p,t,page=1)['quote'];ps=[dict(ref='F1',source=p.name,page=1,chunk=1,text=t,exact_quote=q,verified=True)];hs=[dict(source_file=p.name,page_number=1,chunk_index=1,text=t)]
        self.pdf('La durata nominale della finestra di campionamento è 19','secondi.')
        d,_=assess_provenance('La durata nominale è 18 secondi [F1].',ps,hs,lambda s:self.root/s,scope_policy='notice',quantity_layout=True)
        self.assertFalse(d.accepted)

    def test_profile_isolation_and_single_inference(self):
        old={};new={};activate('rag_quality_005',old);activate('rag_quality_006',new)
        self.assertEqual(old,{k:v for k,v in new.items() if k!='SLR_RAG_QUALITY_006'})
        self.assertEqual(consume_args(['slr','--rag-quality-006'],new),(['slr'],'rag_quality_006'))
        self.assertEqual(new['SLR_RAG_GENERATION_004'],'concise_scoped');activate('legacy',new);self.assertEqual(new,{})
        p=self.pdf('La durata nominale della finestra di campionamento è 18','secondi.');t=_blocks(p,1)[0][1];a='La durata nominale è 18 secondi [F1].';b=FakeBackend(a);e=make_engine(b,self.root);e.rag_quality_005=True;e.rag_quality_006=True;e.rag_generation_004='concise_scoped'
        result,hits=rc_answer(e,'Quanto dura la finestra?', [dict(source_file=p.name,page_number=1,chunk_index=1,text=t)])
        self.assertEqual((result,b.calls),(a,1));self.assertEqual(len(hits),1)


if __name__=='__main__':unittest.main()
