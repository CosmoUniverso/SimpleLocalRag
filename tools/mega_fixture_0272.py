"""Frozen synthetic release challenge. No prior pilot questions, no model-written gold.
60 authored fact clusters, 350 distinct questions; not a blind real-world benchmark.
Only TXT/PDF/DOCX (formats supported by FileIndexer)."""
from pathlib import Path
import hashlib
import json
import random

COUNTS={'diretta':60,'media':60,'vaga':60,'molto_vaga':40,'nome_errato':30,'multi':30,'contraddittoria':30,'negative':40}
SCENARIO_FILE=Path(__file__).with_name('mega_scenarios_0272.tsv')


# Separately authored, deliberately elliptical questions: do not repeat the
# same paraphrase used in the ordinary vague variant.
EXTREME=(
 "Quella gita nel sottosuolo con le luci sulla fronte: quanto ci si sta?",
 "Nel posto con le specie vegetali che non temono il sale, quando ridanno acqua?",
 "Quelli delle stoviglie vetrificate, a quanti gradi cominciano a farle scendere?",
 "Quelli che si esercitano spingendo le imbarcazioni con due pale: dove ci si vede?",
 "Dove tengono le vecchie bobine dei film, quanta umidita c'e?",
 "Per i corsi con le prese sui muri, dopo quanto tempo riguardano il materiale che sostiene chi sale?",
 "Dove fanno vedere gli insetti che producono miele, a che ora si entra?",
 "Quell'impianto che sfrutta l'acqua caduta sulle coperture, quanto ne tiene?",
 "Per quelli che rimettono a posto il pezzo con cui si sfregano le corde, su che materiale lavorano?",
 "Quelle immagini antiche non su carta ma su lastre: come le dispongono?",
 "Quelli che misurano il movimento dell'aria dall'alto: ogni quanto prendono un dato?",
 "Dove rimettono insieme le immagini a pezzettini, con che cosa fissano i pezzi?",
 "Il posto per prendere un trapano senza comprarlo: dopo quanto lo riporti?",
 "La teca delle piante tropicali con le fronde, quanto deve essere umida?",
 "Quelli che sistemano i libri con ago e cuciture, che filo adoperano?",
 "Dove mettono un anello alle zampe degli uccelli: come registrano il passaggio?",
 "Quelli che puntano gli specchi verso il cielo: quando controllano l'ottica?",
 "Nel posto dove separano i giornali dalle scatole, com'e il recipiente dei giornali?",
 "Quelli dei viadotti dei trenini, a che scala lavorano?",
 "Per chi rileva il chiasso delle macchine dentro una stanza isolata, quanto dura una misura?",
 "Dove tirano fuori figure dal tiglio, come rifiniscono la superficie?",
 "Quelli delle tinte ottenute dalla terra, che maglia ha il filtro?",
 "Dove riversano le vecchie registrazioni, che tipo di file resta in archivio?",
 "Gli zaini da portare sui monti in caso di necessita: ogni quanto guardano cosa c'e dentro?",
 "Le custodie per i lavori artistici su foglio, come le fissano quando sono chiuse?",
 "Quelli che prelevano quello che si deposita sul fondo del fiume: quanto entra in una provetta?",
 "Dove imprimono un'immagine da una lastra incisa, su che materiale la stampano?",
 "Chi ripara i parapioggia, dove finiscono le bacchette ormai piegate?",
 "Quelli coi cavalletti nelle piazze: quanto lontano mettono il riferimento?",
 "Per gli oggetti volanti fatti di bacchette, quanto filo serve durante la prova?",
 "Quelli che provano i motori delle biciclette assistite: quanto dura?",
 "Dove fanno panieri intrecciati, quanto stanno a bagno i fusti?",
 "Per i pezzi su cui si appoggia la bocca prima di suonare: come li asciugano dopo il lavaggio?",
 "Dove tengono il materiale da cui nasceranno gli ortaggi, che temperatura c'e?",
 "Quei vecchi fogli pubblicitari degli spettacoli, con cosa li spostano senza rovinarli?",
 "Per leggere i fogli rimpiccioliti sulla pellicola, di quanto li ingrandiscono?",
 "Dopo aver sistemato i meccanismi che segnano le ore, quanto li lasciano andare per provarli?",
 "Nel guardaroba degli abiti usati sul palco, come sono colorati i contrassegni dei prestiti?",
 "Quelle carte che servono per navigare, di cosa sono fatte le protezioni?",
 "Per il gruppo che preleva porzioni di terra da analizzare, quanto ne pesa una?",
)


def scenarios():
    out=[line.split('|') for line in SCENARIO_FILE.read_text(encoding='utf-8').splitlines() if line.strip()]
    if len(out)!=60 or any(len(row)!=10 for row in out) or len({r[0] for r in out})!=60:
        raise ValueError('Invalid frozen scenarios')
    return out


def filename(i):
    return f'pratica_{i:03d}'+('.pdf' if i%5==1 else '.docx' if i%5==2 else '.txt')


def typo(name):
    return name[:1]+name[2]+name[1]+name[3:]


def plan():
    files={}; cases=[]; metadata=[]
    for i,(name,domain,desc,paraphrase,field,alt,answer,old,decoy,missing) in enumerate(scenarios()):
        source=filename(i); heading=f'Capitolo 1 - {domain} {name}'
        fact=(f'{field} | {answer}' if source.endswith('.docx') else
              f'Per la voce {field.lower()}, il valore registrato e {answer}.' if i%5==3 else
              f'{field}: {answer}.')
        fact_block='TABLE|'+field+'|'+answer if source.endswith('.docx') else fact
        blocks=[heading, ('Disposizione vigente. ' if i<30 else '')+f'Attivita principale: {desc}.',fact_block]
        if i%4==0:
            blocks+=['Capitolo 2 - Gestione amministrativa']+[
                'La segreteria conserva le schede per le consultazioni autorizzate. I turni sono concordati in riunione e il materiale non viene assegnato senza registrazione. Il catalogo interno e consultato dagli addetti alla gestione.' for _ in range(10)]
        files[source]=blocks
        gold=[{'source':source,'passage':fact}]; context=[{'source':source,'passage':heading}]; wrong=[]
        if i<30:
            historical=f'{field}: {old}.'; oldname=f'pratica_{i:03d}_revocata.txt'
            files[oldname]=[heading,'Verbale storico: disposizione revocata, non applicabile oggi.',historical]
            wrong=[{'source':oldname,'passage':historical}]
        decoyname=f'confronto_{i:03d}.txt'
        files[decoyname]=[f'Capitolo 1 - {domain} Distretto {i:03d}', 'Relazione di un altro ente; scheda di gestione tecnica e controllo dei materiali.',f'{field}: {decoy}.']
        metadata.append(dict(name=name,alt=alt,answer=answer,gold=gold,context=context,wrong=wrong))
        def add(cat,q,positive=True):
            cases.append(dict(id=f'q{i:03d}-{cat}',category=cat,question=q,gold=gold if positive else [],context_gold=context if positive else [],wrong=wrong if positive else [],expected=[answer] if positive else [],cluster=[i],rubric='current value, correct entity, no incompatible claim; citations assessed separately' if positive else 'explicitly say information is unavailable; no invented value'))
        add('diretta',f'Quale valore riporta {name} per la voce "{field}"?')
        add('media',f'Per {name}, {alt}?')
        add('vaga',f'Nel {domain.lower()}, quello che si occupa di {paraphrase}, {alt}?')
        if i<40:
            add('molto_vaga',EXTREME[i])
        if i<30:
            add('nome_errato',f'Forse si chiama {typo(name)}: {alt}?')
            add('contraddittoria',f'Per {name} ho trovato anche il valore {old}. Oggi {alt}?')
        if i<20:
            add('negative',f'Qual e il dato relativo a {missing} di {name}?',False)
        elif i<40:
            add('negative',f'Per la sede denominata {name}bis, {alt}?',False)
    for i in range(30):
        a,b=metadata[i],metadata[i+30]
        cases.append(dict(id=f'multi-{i:03d}',category='multi',question=f'Per {a["name"]}, {a["alt"]}; e per {b["name"]}, {b["alt"]}?',gold=a['gold']+b['gold'],context_gold=a['context']+b['context'],wrong=a['wrong']+b['wrong'],expected=[a['answer'],b['answer']],cluster=[i,i+30],rubric='both values attributed to the respective entities; no incompatible claim; citations assessed separately'))
    from collections import Counter
    if dict(Counter(c['category'] for c in cases))!=COUNTS or len({c['question'] for c in cases})!=350:
        raise ValueError('Fixture count mismatch')
    random.Random(272).shuffle(cases)
    return files,cases


def pdf(path,blocks):
    # Minimal deterministic searchable PDF, no extra runtime dependency.
    import textwrap
    lines=[line for block in blocks for line in (*textwrap.wrap(block,92), '')]
    pages=[lines[i:i+45] for i in range(0,len(lines),45)]
    objects=[b'<< /Type /Catalog /Pages 2 0 R >>',b'',b'<< /Type /Font /Subtype /Type1 /BaseFont /Helvetica /Encoding /WinAnsiEncoding >>']
    kids=[]
    for page in pages:
        p=len(objects)+1; kids.append(f'{p} 0 R')
        commands=['BT /F1 10 Tf 45 790 Td 14 TL']
        for j,line in enumerate(page):
            line=line.replace('\\','\\\\').replace('(','\\(').replace(')','\\)')
            commands.append(('T* ' if j else '')+f'({line}) Tj')
        commands.append('ET'); data='\n'.join(commands).encode('cp1252')
        objects.append(f'<< /Type /Page /Parent 2 0 R /MediaBox [0 0 595 842] /Resources << /Font << /F1 3 0 R >> >> /Contents {p+1} 0 R >>'.encode())
        objects.append(f'<< /Length {len(data)} >>\nstream\n'.encode()+data+b'\nendstream')
    objects[1]=f'<< /Type /Pages /Count {len(kids)} /Kids [{" ".join(kids)}] >>'.encode()
    buf=bytearray(b'%PDF-1.4\n'); offsets=[0]
    for j,obj in enumerate(objects,1):
        offsets.append(len(buf));buf.extend(f'{j} 0 obj\n'.encode()+obj+b'\nendobj\n')
    offset=len(buf);buf.extend(f'xref\n0 {len(offsets)}\n0000000000 65535 f \n'.encode())
    for off in offsets[1:]:buf.extend(f'{off:010d} 00000 n \n'.encode())
    buf.extend(f'trailer\n<< /Size {len(offsets)} /Root 1 0 R >>\nstartxref\n{offset}\n%%EOF\n'.encode());path.write_bytes(buf)


def write_doc(path,blocks):
    if path.suffix=='.pdf':pdf(path,blocks)
    elif path.suffix=='.docx':
        from docx import Document
        d=Document()
        for b in blocks:
            if b.startswith('Capitolo '):d.add_heading(b,1)
            elif b.startswith('TABLE|'):
                _,label,value=b.split('|',2); table=d.add_table(rows=1,cols=2)
                table.cell(0,0).text=label;table.cell(0,1).text=value
            else:d.add_paragraph(b)
        d.save(path)
    else:path.write_text('\n\n'.join(blocks),encoding='utf-8')


def make_corpus(folder,count,progress=None):
    files,cases=plan()
    if count<len(files):raise ValueError(f'Minimum {len(files)} documents')
    folder.mkdir(); total=0; digest=hashlib.sha256()
    def put(name,blocks):
        nonlocal total
        digest.update(json.dumps([name,blocks],ensure_ascii=False,separators=(',',':')).encode());digest.update(b'\n')
        write_doc(folder/name,blocks);total+=1
        if progress and (total%500==0 or total==count):progress(total,count)
    for name,blocks in files.items():put(name,blocks)
    rng=random.Random(274); rows=scenarios()
    actions=('verifica di ricezione','controllo annuale','inventario','riesame tecnico','riunione operativa','ispezione periodica','confronto delle procedure','revisione del catalogo','esame delle schede','controllo del materiale')
    locations=('settore orientale','sede periferica','reparto collaudi','ufficio territoriale','deposito centrale','area esterna','sala riunioni','unità mobile')
    for i in range(len(files),count):
        _,domain,_,_,field,_,_,old,decoy,_=rows[rng.randrange(len(rows))]
        blocks=[f'Registro {i:06d} - {domain} - ente autonomo {i:06d}',f'Attivita: {rng.choice(actions)} presso {rng.choice(locations)}.',f'{field}: {rng.choice((old,decoy))}.','La rilevazione riguarda esclusivamente questo ente. Il referente verifica il materiale e aggiorna le schede operative.']
        if i%31==0:blocks+=['Capitolo 2 - Verbale tecnico']+['I responsabili raccolgono le segnalazioni e controllano le schede di consegna. Il verbale rimane consultabile nella sede competente.']*8
        # All scales have all supported formats; bulk distractors are mostly TXT.
        suffix='.pdf' if i%997==0 else '.docx' if i%991==0 else '.txt'
        put(f'registro_{i:06d}{suffix}',blocks)
    return cases,digest.hexdigest()
