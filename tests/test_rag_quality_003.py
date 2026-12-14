import json
from pathlib import Path
from tempfile import TemporaryDirectory
from threading import Event
import unittest
from unittest.mock import patch

from src.evidence_locator import locate_quote, original_contains_quote
from src.rag_provenance_003 import PassageProof, assess_provenance, visible_prefix
from src.rag_validation_002 import assess
from src.release_profile_0270 import activate, consume_args
from src.streaming_process import GenerationCancelled
from src.evidence_verifier import ABSTAIN
import test_rag_quality_001 as fixture001


def hit(path, text, page=None, idx=1, ref='F1', shown=None, quote=None):
    quote = quote if quote is not None else locate_quote(path,text,page=page)['quote']
    return (dict(source_file=str(path),text=text,page_number=page,chunk_index=idx),
            dict(ref=ref,source=path.name,text=text if shown is None else shown,page=page,chunk=idx,exact_quote=quote,verified=True))


class Provenance003(unittest.TestCase):
    def setUp(self):
        self.temp=TemporaryDirectory();self.addCleanup(self.temp.cleanup);self.root=Path(self.temp.name)
        self.path=self.root/'procedure.txt'
        self.text='Procedura di sicurezza. Il limite operativo è 6 kg.'
        self.quote='Procedura di sicurezza.'
        self.path.write_text(self.text,encoding='utf-8')
    def proof(self,*pairs,**kw):
        c,p=zip(*pairs);return PassageProof(c,p,Path,**kw)
    def test_stale_data_with_surviving_locator(self):
        c,p=hit(self.path,self.text,quote=self.quote)
        self.path.write_text(self.text.replace('6 kg','7 kg'),encoding='utf-8')
        a='Il limite operativo è 6 kg [F1].'
        self.assertTrue(assess(a,[p],lambda _,q:original_contains_quote(self.path,q)).accepted)
        d,_=assess_provenance(a,[p],[c],Path)
        self.assertEqual((d.reason,d.category),('full_passage_unresolved','unresolved'))
    def test_whitespace_not_semantics(self):
        self.path.write_text(self.text.replace(' Il','\n\nIl').replace('6 kg','6\tkg'),encoding='utf-8')
        c,p=hit(self.path,self.text,quote=self.quote)
        self.assertTrue(self.proof((c,p))('F1',self.quote))
        for altered in ('7 kg','6.5 kg','-6 kg','6 KG','6 kg non ammessi'):
            self.path.write_text(self.text.replace('6 kg',altered),encoding='utf-8')
            self.assertFalse(self.proof((c,p))('F1',self.quote),altered)
    def test_quote_outside_chunk_and_metadata(self):
        self.path.write_text(self.text+' Altro documento: revisione interna.',encoding='utf-8')
        c,p=hit(self.path,self.text,quote='Altro documento: revisione interna.')
        proof=self.proof((c,p));self.assertFalse(proof('F1',p['exact_quote']));self.assertEqual(proof.failure,'quote_outside_passage')
        p.update(exact_quote=self.quote,source='wrong.txt');self.assertFalse(self.proof((c,p))('F1',self.quote))
        p.update(source=self.path.name,chunk=2);self.assertFalse(self.proof((c,p))('F1',self.quote))
    def test_truncation_and_numeric_boundary(self):
        full='Procedura di sicurezza. Il limite operativo è 65 kg.'
        self.path.write_text(full,encoding='utf-8')
        self.assertTrue(visible_prefix(full,'Procedura di sicurezza.…'))
        self.assertFalse(visible_prefix(full,'Procedura di sicurezza. Il limite operativo è 6…'))
        for shown,expected in [(full,True),('Procedura di sicurezza.…',True),('Procedura di sicurezza. Il limite operativo è 6…',False),('Procedura di sicurezza. Il limite operativo è 9 kg.',False),('…',False)]:
            c,p=hit(self.path,full,shown=shown,quote=self.quote)
            self.assertEqual(self.proof((c,p))('F1',self.quote),expected,shown)
    def test_cache_and_edit_after_check(self):
        c,p=hit(self.path,self.text,quote=self.quote)
        c2,p2=hit(self.path,self.text,idx=2,ref='F2',quote=self.quote)
        session=self.proof((c,p),(c2,p2));self.assertTrue(session('F1',self.quote));self.assertTrue(session('F2',self.quote));self.assertEqual(session.extractions,1)
        self.assertTrue(session.finish());self.path.write_text(self.text.replace('6 kg','7 kg'),encoding='utf-8')
        self.assertFalse(session.finish());self.assertEqual(session.failure,'source_changed')
        session=self.proof((c,p),cache_chars=0);self.assertFalse(session('F1',self.quote));self.assertEqual(session.cached_chars,0)
    def test_mutation_during_extraction(self):
        from src.evidence_locator import _blocks
        def mutate(path,page):
            result=_blocks(path,page);path.write_text(self.text.replace('6 kg','7 kg'),encoding='utf-8');return result
        c,p=hit(self.path,self.text,quote=self.quote)
        with patch('src.rag_provenance_003._blocks',side_effect=mutate):
            self.assertFalse(self.proof((c,p))('F1',self.quote))
    def test_missing_corrupt_and_cancel(self):
        c,p=hit(self.path,self.text,quote=self.quote);self.path.unlink();self.assertFalse(self.proof((c,p))('F1',self.quote))
        self.path.write_bytes(b'\xff');self.assertFalse(self.proof((c,p))('F1',self.quote))
        event=Event();event.set()
        with self.assertRaises(GenerationCancelled):self.proof((c,p),cancel_event=event)('F1',self.quote)
    def test_docx_table_order(self):
        import docx
        path=self.root/'manual.docx';doc=docx.Document();doc.add_heading('Manuale operativo',1);doc.add_paragraph('Il serbatoio deve restare chiuso.');table=doc.add_table(rows=1,cols=2);table.cell(0,0).text='Pressione';table.cell(0,1).text='4 bar';doc.add_paragraph('Verificare il registro ogni settimana.');doc.save(path)
        text='Manuale operativo\n\nIl serbatoio deve restare chiuso.\n\nPressione | 4 bar\n\nVerificare il registro ogni settimana.'
        c,p=hit(path,text,quote='Il serbatoio deve restare chiuso.');self.assertTrue(self.proof((c,p))('F1',p['exact_quote']))
        table.cell(0,1).text='5 bar';doc.save(path);self.assertFalse(self.proof((c,p))('F1',p['exact_quote']))
    def test_pdf_page_scope(self):
        from reportlab.pdfgen import canvas
        path=self.root/'manual.pdf';pdf=canvas.Canvas(str(path));pdf.drawString(40,700,self.text);pdf.showPage();pdf.drawString(40,700,self.text.replace('6 kg','7 kg'));pdf.save()
        c,p=hit(path,self.text,page=1,quote=self.quote);self.assertTrue(self.proof((c,p))('F1',self.quote))
        c,p=hit(path,self.text,page=2,quote=self.quote);self.assertFalse(self.proof((c,p))('F1',self.quote))
    def test_large_chunk_no_old_1500_cap(self):
        text=' '.join(f'Controllo numero {i:04d}.' for i in range(100));self.path.write_text(text,encoding='utf-8');self.assertGreater(len(text),1500)
        c,p=hit(self.path,text,quote='Controllo numero 0000.');self.assertTrue(self.proof((c,p))('F1',p['exact_quote']))
    def test_actual_overlap_and_reconstructed_stale_chunk(self):
        from src.pdf_indexer import FileIndexer
        text='\n\n'.join(f'Scheda operativa reparto {i:03d}. Il responsabile controlla il registro prima della consegna. La pressione nominale è {i+4} bar e il controllo deve essere ripetuto a ogni cambio di turno. Annotare le anomalie e chiedere la verifica del tecnico incaricato.' for i in range(40))
        self.path.write_text(text,encoding='utf-8')
        rows=FileIndexer(structured_chunking=True)._extract(self.path)
        reconstructed=0
        for page,index,chunk in rows:
            quote=locate_quote(self.path,chunk,query='pressione nominale')
            self.assertIsNotNone(quote)
            c,p=hit(self.path,chunk,idx=index,quote=quote['quote'])
            session=self.proof((c,p));self.assertTrue(session('F1',p['exact_quote']),session.failure)
            reconstructed+=session.reconstructions
            if session.reconstructions:
                self.assertFalse(self.proof((dict(c,text=chunk+' altered'),dict(p,text=chunk+' altered')))('F1',p['exact_quote']))
        self.assertGreater(reconstructed,0)

    def test_actual_context_truncation(self):
        from src.rag_engine import RAGEngine
        from types import SimpleNamespace
        from unittest.mock import Mock
        e=object.__new__(RAGEngine);e.backend=SimpleNamespace(context_size=1024,max_tokens=128);e.build_prompt=Mock(return_value='prompt');e.temporal_evidence_0250=False;e.source_root=self.root;e.rag_quality_003=True
        text='Procedura di sicurezza. '+('12345678901234567890 '*140).rstrip()
        self.path.write_text(text,encoding='utf-8')
        ch=dict(source_file=str(self.path),text=text,page_number=None,chunk_index=1)
        payload=json.loads(e.build_context([ch],question='Procedura?'))
        self.assertEqual(len(payload),1);self.assertTrue(payload[0]['text'].endswith('…'))
        self.assertTrue(visible_prefix(text,payload[0]['text']))
        self.assertEqual(payload[0]['text'][:-1].split()[-1],'12345678901234567890')

    def test_profile_isolation(self):
        env={'SLR_RAG_QUALITY_002':'1'};args,profile=consume_args(['slr','--rag-quality-003'],env)
        self.assertEqual((args,profile),(['slr'],'rag_quality_003'));self.assertNotIn('SLR_RAG_QUALITY_002',env);self.assertEqual(env['SLR_RC_GENERATION_0287'],'1')
        activate('legacy',env);self.assertEqual(env,{})
    def test_real_rc_route(self):
        e=fixture001.Validation001().engine(False);e.rag_quality_003=True;e.source_root=self.root;e._resolve_source_path=Path
        c,p=hit(self.path,self.text,quote=self.quote);e.retrieve.return_value=[c];e.build_context.return_value=json.dumps([p]);e.backend.generate_stream.return_value='Il limite operativo è 6 kg [F1].'
        self.assertEqual(e.answer('Quale limite?'),(e.backend.generate_stream.return_value,[c]));e.backend.generate_stream.assert_called_once();e.backend.generate_judgement.assert_not_called();e._original_proof_0233.assert_not_called()
        self.path.write_text(self.text.replace('6 kg','7 kg'),encoding='utf-8');self.assertEqual(e.answer('Quale limite?'),(ABSTAIN,[]));self.assertEqual(e.last_rag_quality_003.reason,'full_passage_unresolved')

if __name__=='__main__':unittest.main()
