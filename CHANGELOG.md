## v0.9.2 — finalizzazione (non ancora pubblicata)

- Profilo pubblico Legacy selezionato dopo QA-0001 e decisione ANA-0012; codice prompt/retrieval/generazione invariato. E5 CPU e backend gestito 0294 conservati.
- Installer grafico standard/portabile con destinazione, verifica volumi, Desktop e Start; riferimenti del workspace portabili e selezione delle fonti fail-closed.
- QA V3.1 conservata, nessuna RAG-008. Build Windows finale e gate di consegna ancora da completare.

# Changelog

## v0.9.0 — baseline 0290 (2026-12-11)

Prima distribuzione portabile Windows x64 NVIDIA, soggetta ai gate di pubblicazione.

- Motore 0287: retrieval strutturato, E5, NumPy, otto evidenze, generazione Bonsai 2.5 a singola inferenza con controlli deterministici; MTP OFF.
- 0288: avvio diretto EXE, provisioning automatico del modello con ripresa e SHA-256, runtime/E5 e dipendenze nel bundle.
- 0289: caricamento differito del runtime, stato di avanzamento e controlli GUI allineati.
- 0290: verifica integrale del bundle al primo avvio e verifica di presenza ai successivi; verifica manuale disponibile. Risparmio misurato per il controllo: 30,685 s.
- Collaudo binario 0290: 6/6 positive, 2/2 negative al secondo tentativo; primo tentativo fallito prima della generazione, causa non accertata. Nessuna certificazione generale dell'accuratezza.
- Codice originale con licenza Apache-2.0; terze parti con licenze proprie.

Nessun cambiamento del motore dopo la baseline 0290. Le release future non sovrascriveranno la v0.9.0.
