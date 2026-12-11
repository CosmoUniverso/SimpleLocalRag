# SimpleLocalRAG

**Your documents. Your computer. Local answers with sources.**

SimpleLocalRAG is a portable Windows application that searches your documents and generates answers using local AI. It is designed to work without a cloud account or an external AI service after the initial model download.

**Ramo CPU P0 per Windows x64 in collaudo.** Stato, build e prove richieste sono nel [diario del candidato](docs/CPU_P0_091.md). Le istruzioni qui sotto riguardano la release pubblica v0.9.0.

## Download and start (Italiano)

1. Apri la sezione **Releases** di questo repository e scegli `v0.9.0`. Scarica tutti gli ZIP Windows x64 e `SHA256SUMS.txt`.
2. Estrai tutti gli ZIP nella stessa cartella scrivibile, unendo le sottocartelle `SimpleLocalRAG`. Non eseguire il programma dentro lo ZIP e non spostare soltanto l'EXE.
3. Apri **SimpleLocalRAG.exe**. Al primo avvio viene controllato il pacchetto e, se necessario, viene scaricato Bonsai 2.5 (6,23 GB). Il download è riprendibile; il modello è verificato tramite SHA-256.
4. Crea una passphrase per il database locale e custodiscila. Non è recuperabile dal servizio: non esiste un account remoto.
5. Seleziona una cartella di documenti TXT, PDF testuali o DOCX, aggiorna il database e poni una domanda. Controlla sempre le fonti della risposta.

Non serve installare Python, E5 o Bonsai separatamente. Il driver NVIDIA compatibile deve essere già installato. Dopo il provisioning iniziale l'applicazione funziona offline. Il primo avvio e la prima domanda possono richiedere più tempo per i controlli d'integrità e il caricamento del modello.

## Requisiti e compatibilità

- Configurazione effettivamente collaudata: Windows 11 x64, NVIDIA RTX 3060 12 GB, 32 GB RAM. Altre GPU NVIDIA, requisiti minimi e prestazioni su PC diversi non sono qualificati.
- Spazio: almeno 6,23 GB per Bonsai, oltre allo spazio necessario per ZIP, programma estratto, documenti e database. Consigliati almeno 20 GB liberi, da verificare in base agli asset effettivi.
- Internet necessario soltanto per download iniziale e aggiornamenti manuali. Nessun aggiornamento automatico. CPU-only, AMD e Intel GPU non supportate dal profilo pubblico corrente.

## Cosa offre

Ricerca semantica E5 su CPU, retrieval strutturato, Bonsai 2.5 27B su GPU NVIDIA con MTP disabilitato, citazioni locali e database SQLCipher. Il modello non è incluso nel repository o negli ZIP; è scaricato da Hugging Face al primo avvio se mancante. Il core non effettua richieste Internet; il downloader separato riceve solo i dati necessari al provisioning. Il runtime inferenziale comunica in loopback locale. Vedi [privacy e sicurezza](PRIVACY_SECURITY.md) per i dettagli e i limiti.

## Qualità e limiti

La baseline 0290 usa il motore 0287, senza nuovi algoritmi. Il benchmark SLR a 10.000 documenti ha misurato 290/310 evidenze complete (93,55%), non accuratezza delle risposte. Il binario 0290 ha superato otto casi funzionali (sei positivi e due negativi) nel secondo tentativo; la causa del primo fallimento non è stata accertata. Non è una qualificazione generale. La qualità generativa, OCR, compatibilità hardware e scala 50.000 file rimangono in consolidamento. Verifica le risposte prima di usarle per decisioni importanti.

## Sviluppatori e manutentori

Il repository contiene solo sorgenti e strumenti, non i modelli, gli ambienti virtuali, i binari o i dati personali. I pacchetti portabili sono asset separati di GitHub Releases. Consulta [build](release090/BUILD.md), [pubblicazione](release090/PUBLISH.md), [audit licenze](docs/LICENSE_AUDIT_090.md), [collaudo indipendente](docs/CLEAN_PC_090.md) e [changelog](CHANGELOG.md). I file `src/` della baseline sono congelati; gli sviluppi successivi si svolgono nel ramo `develop` dopo la pubblicazione.

## Licenze

Il codice originale SimpleLocalRAG è distribuito con [Apache-2.0](LICENSE). Modelli, runtime, Qt, librerie native e dipendenze conservano le proprie licenze. Vedi [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md). Nessun diritto di redistribuzione di un componente di terzi è concesso dalla licenza del progetto. Gli asset binari devono superare la revisione redistributiva prima di essere resi pubblici.
