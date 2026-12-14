# SimpleLocalRAG

**Your documents. Your computer. Local answers with sources.**

Applicazione Windows x64 per indicizzare TXT, PDF testuali e DOCX e ottenere risposte AI locali con fonti. La v0.9.2 è in finalizzazione sul ramo unificato `develop/v0.9.2-dev`: Legacy è il motore selezionato per la consegna; CPU/GPU/Auto, SQLCipher, installer grafico e portabilità sono preservati. La release v0.9.1 pubblicata non è modificata.

## Scarica e usa

Per la versione pubblicata consulta [Releases](https://github.com/CosmoUniverso/SimpleLocalRag/releases). Non usare gli asset v0.9.1 come se fossero v0.9.2. Le istruzioni per la nuova versione sono in [v0.9.2 — installazione, requisiti, privacy e limiti](docs/RELEASE_092.md). Il nuovo Setup offre scelta standard/portabile e destinazione grafica; il modello Bonsai (6,23 GB) viene acquisito al primo avvio. Il database è cifrato mediante SQLCipher.

## Qualità

Il profilo Legacy ha raggiunto 58/64 risposte funzionali e 55/64 rigorose in QA-0001 (ANA-0011); questi risultati non garantiscono l'accuratezza su altri documenti. Il Critico ha scelto Legacy dopo ANA-0012. RAG-008 non è integrato. Le citazioni riaperte dagli originali non costituiscono una verifica semantica di tutte le affermazioni.

## Sviluppo

Il repository contiene sorgenti, test e strumenti, non pesi, binari, database o gold privato. [Build Windows v0.9.2](tools/build_release_092.ps1), [installer](installer/v092/README.md), [portabilità](docs/PORTABILITY_V092.md), [QA V3.1](qa/qualification/README.md). Il collaudo finale Windows deve superare il gate degli asset effettivi prima della consegna. Nessuna nuova release pubblicata automaticamente.

## Licenze

Il codice originale è Apache-2.0. Modelli, runtime, Qt, librerie native e dipendenze conservano le proprie licenze. Consulta [LICENSE](LICENSE), [THIRD_PARTY_NOTICES.md](THIRD_PARTY_NOTICES.md), [privacy e sicurezza](PRIVACY_SECURITY.md) e i notice redistributivi degli asset finali.
