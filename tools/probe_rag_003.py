"""Development-only extraction/latency probe with actual indexer and new local files.
No database, model, network, or external data. Generates realistic-format synthetic
procedures (not a blind semantic benchmark). Reports all unmatched chunks.
"""
import argparse
import json
from pathlib import Path
import random
import statistics
import tempfile
from time import perf_counter_ns
from src.pdf_indexer import FileIndexer
from src.evidence_locator import locate_quote, original_contains_quote
from src.rag_provenance_003 import PassageProof


def make(root):
    import docx
    from reportlab.pdfgen import canvas
    paras=[f'Scheda operativa reparto {i:03d}. Il responsabile controlla il registro prima della consegna. '
           f'La pressione nominale è {i+4} bar e il controllo deve essere ripetuto a ogni cambio di turno. '
           'Annotare le anomalie e chiedere la verifica del tecnico incaricato.' for i in range(80)]
    txt=root/'procedura.txt';txt.write_text('\n\n'.join(paras),encoding='utf-8')
    docx_path=root/'registro.docx';doc=docx.Document();doc.add_heading('Manuale operativo',1)
    for i,para in enumerate(paras):
        if i%10==0:doc.add_heading(f'Area {i}',2)
        doc.add_paragraph(para)
        if i%8==0:
            t=doc.add_table(rows=1,cols=2);t.cell(0,0).text=f'Valvola {i}';t.cell(0,1).text=f'{i+4} bar'
    doc.save(docx_path)
    pdf_path=root/'controlli.pdf';pdf=canvas.Canvas(str(pdf_path));pdf.setFont('Helvetica',10)
    for j in range(4):
        y=780
        for i in range(j*20,(j+1)*20):
            lines=[f'Scheda operativa reparto {i:03d}. Il responsabile controlla il registro prima della consegna.',f'La pressione nominale e {i+4} bar. Annotare le anomalie prima del cambio di turno.']
            for line in lines:pdf.drawString(40,y,line);y-=16
            y-=4
        pdf.showPage();pdf.setFont('Helvetica',10)
    pdf.save()
    return [txt,docx_path,pdf_path]


def pair(path,page,index,text,quote,ref):
    return dict(source_file=str(path),text=text,page_number=page,chunk_index=index),dict(ref=ref,source=path.name,text=text,page=page,chunk=index,exact_quote=quote,verified=True)


def main():
    p=argparse.ArgumentParser(description=__doc__);p.add_argument('--out',type=Path,required=True);a=p.parse_args()
    results=[];cost=[];rng=random.Random(92003)
    with tempfile.TemporaryDirectory() as td:
        for path in make(Path(td)):
            for structured in (False,True):
                indexer=FileIndexer(structured_chunking=structured);rows=indexer._extract(path);pairs=[]
                for page,index,text in rows:
                    quote=locate_quote(path,text,page=page,query='pressione nominale')
                    if not quote:
                        results.append(dict(file=path.name,structured=structured,page=page,index=index,locator=False));continue
                    c,p=pair(path,page,index,text,quote['quote'],'F1');proof=PassageProof([c],[p],Path)
                    old=original_contains_quote(path,quote['quote'],page=page)
                    new=proof('F1',quote['quote']) and proof.finish()
                    results.append(dict(file=path.name,structured=structured,page=page,index=index,locator=True,old=old,new=new,failure=proof.failure,chars=len(text),prefix=text[:80],suffix=text[-80:]))
                    if new:pairs.append((c,p))
                # Time repeated verification of 4 distinct chunks from same file;
                # actual extraction calls, not number of quote comparisons.
                if len(pairs)<4:continue
                pairs=pairs[:4];chunks=[c for c,p in pairs];passages=[dict(p,ref=f'F{i+1}') for i,(c,p) in enumerate(pairs)]
                for trial in range(3):
                    order=['old','uncached','cached'];rng.shuffle(order)
                    for arm in order:
                        t=perf_counter_ns()
                        if arm=='old':
                            ok=all(original_contains_quote(path,p['exact_quote'],page=p['page']) for p in passages);extracts=len(passages);fingerprints=0
                        else:
                            session=PassageProof(chunks,passages,Path,**({'cache_chars':0} if arm=='uncached' else {}))
                            ok=all(session(p['ref'],p['exact_quote']) for p in passages) and session.finish();extracts=session.extractions;fingerprints=session.fingerprints
                        cost.append(dict(file=path.name,structured=structured,trial=trial,arm=arm,ok=ok,extractions=extracts,fingerprints=fingerprints,elapsed_ms=(perf_counter_ns()-t)/1e6))
    summary=[]
    for file in sorted({r['file'] for r in results}):
        for structured in (False,True):
            rs=[r for r in results if r['file']==file and r['structured']==structured];cs=[r for r in cost if r['file']==file and r['structured']==structured]
            summary.append(dict(file=file,structured=structured,chunks=len(rs),locator=sum(r['locator'] for r in rs),old=sum(r.get('old',False) for r in rs),new=sum(r.get('new',False) for r in rs),cost={arm:dict(median_ms=statistics.median(r['elapsed_ms'] for r in cs if r['arm']==arm),extractions=next(r['extractions'] for r in cs if r['arm']==arm)) for arm in ('old','uncached','cached')} if cs else {}))
    a.out.write_text(json.dumps(dict(scope=__doc__,summary=summary,rows=results,cost=cost),ensure_ascii=False,indent=2)+'\n',encoding='utf-8')

if __name__=='__main__':main()
