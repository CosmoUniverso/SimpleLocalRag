# SimpleLocalRAG v0.9.1 — Early Release (patch 0294)

**Your documents. Your computer. Local answers with sources.**

SimpleLocalRAG è un'applicazione Windows x64 per cercare informazioni nei propri documenti e generare risposte con citazioni locali. Non richiede un account cloud; dopo il provisioning iniziale funziona offline.

## Stato della Early Release

Il supporto CPU/RAM è stato verificato mediante **inferenza reale su Windows con CPU forzata nella patch 0293**, su un PC dotato di NVIDIA. La 0294 conserva tale percorso CPU e modifica i controlli Windows di ownership del runtime; i test unitari, il probe TCP nativo e il gate GPU sono stati superati. **Non è ancora stata verificata direttamente l'esecuzione su un computer Windows fisicamente privo di NVIDIA**, né su una GTX 1050 fisica. Il supporto CPU è anticipato con questa limitazione esplicita, non certificato per tutte le configurazioni.

## Installazione

Scegli un metodo nella release GitHub `v0.9.1`:

- **Setup automatico:** scarica `SimpleLocalRAG-v0.9.1-Setup.exe`, avvialo e segui le istruzioni. Il Setup scarica gli archivi mancanti dalla release, ne verifica gli SHA-256 e installa in `%LOCALAPPDATA%\Programs\SimpleLocalRAG-v0.9.1`, senza sovrascrivere una precedente installazione. Il Setup acquisisce anche 35 DLL PyTorch dal wheel ufficiale `torch-2.11.0+cu128-cp312-cp312-win_amd64.whl`, verificando SHA-256 del wheel e dei file estratti. Puoi mettere gli ZIP e il wheel ufficiale esatto accanto al Setup per completare l'installazione senza scaricarli di nuovo.
- **Portabile:** scarica il Setup, tutti gli archivi `SimpleLocalRAG-v0.9.1-win-x64*.zip` e `SHA256SUMS.txt` nella stessa directory. Verifica gli hash degli archivi. Esegui `SimpleLocalRAG-v0.9.1-Setup.exe --portable "D:\SimpleLocalRAG"` indicando una directory assoluta non ancora esistente. Il Setup completa le DLL mancanti dal fornitore e crea un pacchetto portabile senza collegamenti nel menu Start. La sola estrazione degli ZIP non è sufficiente. Una volta completato il provisioning del modello, il pacchetto è utilizzabile offline.

Al primo avvio, se mancante, l'app scarica il modello Bonsai 2.5 27B (6,23 GB), con ripresa e verifica SHA-256. Non è incluso negli ZIP. Non serve installare Python o CUDA Toolkit separatamente. La modalità GPU richiede un driver NVIDIA compatibile. Crea una passphrase per il database locale, conservala e seleziona documenti TXT, PDF testuali o DOCX. Nessun recupero remoto della passphrase è disponibile.

## Hardware e modalità

- **Auto:** usa una singola NVIDIA idonea se rilevabile e con almeno 7.993 MiB di VRAM libera; altrimenti tenta CPU/RAM. Anche determinati errori CUDA di avvio possono attivare un solo fallback CPU. Errori di integrità o ownership bloccano l'operazione.
- **CPU/RAM:** non usa l'inferenza CUDA; richiede almeno 9.017 MiB di RAM fisica disponibile al momento dell'ammissione. Si tratta di una stima iniziale, non di un requisito minimo certificato per tutto il programma. L'indicizzazione E5 resta su CPU.
- **GPU NVIDIA:** richiede hardware e VRAM idonei; nessun fallback automatico se la modalità GPU è forzata.

Hardware obiettivo: 32 GB RAM, anche con GPU poco potente come GTX 1050 2/3 GB. In tale configurazione si prevede l'uso CPU, non l'offload ibrido CPU/GPU. Processore, RAM disponibile e velocità effettiva variano per sistema; inferenza CPU può richiedere diversi minuti. Durante il provisioning occorre spazio anche per gli ZIP, il wheel ufficiale PyTorch, la cache e il modello. Consigliati almeno 30 GB liberi; più spazio se si conservano più installazioni. Windows 11 x64 e RTX 3060 12 GB sono la configurazione GPU collaudata. AMD/Intel GPU non sono usate per l'inferenza GPU dal profilo corrente.

## Prestazioni e qualità

Tre confronti appaiati degli EXE della v0.9.0 e della 0294 su RTX 3060: mediana delle variazioni della prima risposta −31,46%, della latenza mediana a caldo −39,64%. Le 24 risposte e citazioni comuni erano identiche; non è una qualificazione generale del RAG. Il picco RAM degli EXE non è stato confrontato a identico numero di domande. Il motore qualitativo, il modello e i controlli delle risposte non sono stati modificati rispetto alla baseline del ramo hardware. Verifica sempre le fonti. Qualificazione qualitativa generale e scalabilità 50.000 file restano in sviluppo separato.

## Licenze e integrità

Il codice originale è Apache-2.0. I componenti terzi hanno licenze distinte. Consultare `LICENSE`, `NOTICE`, `LICENSES.md`, `THIRD_PARTY_NOTICES.md`, i notice dei componenti e la documentazione redistributiva distribuita con il pacchetto (`REVIEWED_NOTICES`). I file SHA-256 permettono di verificare l'identità degli asset; non sostituiscono le licenze né costituiscono firma digitale. Il core non effettua richieste Internet; gli helper di provisioning e Setup scaricano esclusivamente gli asset necessari da GitHub e dai fornitori dichiarati. La comunicazione inferenziale è in loopback locale. Vedi `PRIVACY_SECURITY.md`.

La release precedente v0.9.0 resta immutata.
