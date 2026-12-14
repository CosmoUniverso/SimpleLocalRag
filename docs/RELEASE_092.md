# SimpleLocalRAG v0.9.2 — Windows x64

**Your documents. Your computer. Local answers with sources.**

Versione destinata alla consegna: un solo motore predefinito (Legacy), modello Bonsai 2.5 27B e ricerca E5 su CPU. La pubblicazione è subordinata al collaudo degli asset effettivi. Le release v0.9.0 e v0.9.1 restano immutate.

## Installazione

1. Scarica `SimpleLocalRAG-v0.9.2-Setup.exe` e verifica il suo SHA-256 nel file `RELEASE_SHA256SUMS.txt` della versione consegnata. Avvia il Setup, scegli standard o portabile, indica una nuova cartella assoluta e conferma lo spazio necessario. Nessuna sovrascrittura di cartelle esistenti. Standard crea, quando possibile, collegamenti Desktop e menu Start; portabile non li crea.
2. Il Setup scarica gli archivi mancanti e il wheel ufficiale PyTorch con verifica SHA-256 e ripresa. Per usare file già scaricati, colloca il Setup, tutti gli ZIP `SimpleLocalRAG-v0.9.2-win-x64*.zip` e l'esatto wheel ufficiale nella stessa cartella. Verifica gli hash. Gli ZIP distributivi da soli non contengono le 35 DLL fornite separatamente: completa l'installazione con il Setup. Non scaricare DLL da siti non ufficiali.
3. È possibile avviare direttamente la modalità portabile: `SimpleLocalRAG-v0.9.2-Setup.exe --portable "D:\SimpleLocalRAG"`. La destinazione non deve esistere. Dopo il completamento, l'intera cartella è utilizzabile anche in modalità portabile standard.
4. Apri `SimpleLocalRAG.exe`. Se necessario, scarica Bonsai 2.5 (6,23 GB, verificato con SHA-256). Crea e conserva la passphrase SQLCipher. Non esiste recupero remoto. Scegli la cartella e le fonti TXT, PDF testuali o DOCX, aggiorna il database, quindi poni una domanda. Controlla sempre le citazioni originali.

## Hardware e portabilità

- Auto usa una NVIDIA idonea con almeno 7.993 MiB di VRAM libera o tenta CPU/RAM nei casi hardware previsti. CPU forzata richiede almeno 9.017 MiB di RAM fisica disponibile al momento dell'ammissione; non è una certificazione minima per tutte le macchine. GPU forzata non effettua fallback. E5 resta su CPU.
- Hardware target: Windows 11 x64, 32 GB RAM, anche una GPU 2–3 GB in modalità CPU. RTX 3060 12 GB è la configurazione GPU documentata. CPU può richiedere diversi minuti per risposta; non è dimostrato il funzionamento su ogni PC privo di NVIDIA o sulla GTX 1050 fisica. AMD/Intel GPU non sono usate per l'inferenza GPU.
- Considerare almeno 30 GB liberi, più spazio per archivi/cache, dati e installazioni multiple. Il Setup verifica i volumi effettivi. Non serve installare Python o CUDA Toolkit separatamente.
- Chiudi l'app e attendi la fine del runtime prima di spostare l'intera cartella, mai soltanto l'EXE. I riferimenti interni seguono il workspace; quelli esterni rimangono esterni. Per un workspace precedente apri prima la nuova versione nella posizione originale. Riferimenti ambigui o mancanti richiedono selezione esplicita, senza ampliamento automatico delle fonti. Esegui un backup separato prima di migrare; non riaprire un workspace migrato con versioni precedenti.

## Qualità e limiti

Legacy è stato scelto per la consegna dal Critico dopo QA-0001 e ANA-0012. QA-0001 (64 domande condivise, valutazione indipendente ANA-0011) ha misurato Legacy 58/64 funzionali (90,63%) e 55/64 rigorose (85,94%), RAG-007 56/64 e 51/64, Stable 49/64 e 47/64. Legacy aveva 88/93 evidenze recuperate, contro 93/93 degli altri due; ha prodotto una risposta contraddetta dal corpus. Non sono percentuali garantite su documenti arbitrari, né certificazione a 50.000 file. Nessuna promozione di RAG-008. Il modello gestito utilizza un massimo di una generazione LLM per richiesta (zero per alcune astensioni), senza retry qualitativi. Verifica le risposte prima di usarle per decisioni importanti.

Le protezioni comuni includono selezione delle fonti, limiti dei percorsi, controllo delle citazioni letterali riaperte dall'originale, SQLCipher, hash dei runtime e ownership. Non sono un verificatore semantico: il profilo Legacy non applica il gate sperimentale quantitativo/semantico RAG-007. Indicizza nuovamente dopo modifiche ai documenti. Le fonti recuperate non provano da sole che ogni affermazione sia vera.

## Privacy e licenze

Dopo il provisioning, il core è offline e usa comunicazione inferenziale in loopback locale. Setup e helper di provisioning separati scaricano esclusivamente gli asset previsti. Nessun servizio cloud AI e nessun account necessario. I componenti terzi, i relativi avvisi e sorgenti Qt/PySide6 restano soggetti alle rispettive licenze. Vedi LICENSE, NOTICE, LICENSES.md, THIRD_PARTY_NOTICES.md, PRIVACY_SECURITY.md e REVIEWED_NOTICES. SHA-256 è un controllo di integrità, non una firma digitale.
