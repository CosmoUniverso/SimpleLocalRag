# SimpleLocalRAG v0.9.0 — Windows x64, NVIDIA

**Versione iniziale, qualità in consolidamento.** Cerca nei tuoi documenti e risponde con riferimenti locali. Non è un servizio cloud.

1. Scarica tutti gli ZIP della release. Estraili nella stessa cartella scrivibile (es. Documenti); se ci sono più parti, unisci le cartelle `SimpleLocalRAG` quando richiesto. Non avviare l'EXE dentro lo ZIP.
2. Apri `SimpleLocalRAG.exe`. Al primo avvio autorizza il download di Bonsai 2.5 (6,23 GB). Se interrompi, riapri per riprendere. L'integrità SHA-256 viene controllata prima dell'uso.
3. Crea una passphrase per il database locale. Conservala: non possiamo recuperarla.
4. Seleziona una cartella di documenti TXT, PDF testuali o DOCX, aggiorna il database, poi poni una domanda. Controlla sempre le fonti riportate.

Non serve Python, PowerShell, una precedente installazione di Bonsai o un account cloud. Dopo il download non è richiesta Internet. Non spostare soltanto l'EXE: conserva tutta la cartella. Il driver NVIDIA compatibile va installato sul PC. Configurazione verificata finora: Windows 11, RTX 3060 12 GB, RAM 32 GB. Altre GPU, CPU-only e altri sistemi non sono qualificati. Libera almeno 8 GiB di VRAM e spazio sufficiente per ZIP, estrazione e modello (consigliati 20 GB liberi, da verificare sulla dimensione finale). Chiudi altri runtime AI in conflitto con le porte locali 8080/8099.

Se il download fallisce, riapri il programma. Se un file GGUF esistente è corrotto, eliminalo dalla sottocartella `models/bonsai/models/bonsai25-gguf/27B` e riavvia. Non eliminare `knowledge.db` se vuoi conservare l'indice. Nessun aggiornamento automatico della versione.

Limiti: la base 0287 ha superato otto casi funzionali nell'EXE; la copertura retrieval a 10.000 documenti è 93,55% sul corpus SLR, non accuratezza generativa. La qualità generale, PDF scansionati (OCR non qualificato), altri hardware e 50.000 file non sono certificati. La v1.0.0 richiederà verifiche più ampie.

Vedi `THIRD_PARTY_NOTICES.md`, `THIRD_PARTY.md` e `LICENSES.md` per componenti e licenze. I checksum della release sono in SHA256SUMS.txt.

### Avvio (candidato 0290)
Durante i controlli di integrità viene mostrato lo stato dell'avvio. Il modello Bonsai viene caricato alla prima richiesta che richiede generazione, quindi quella richiesta può essere sensibilmente più lenta delle successive. Il pacchetto viene verificato integralmente al primo avvio per ciascun manifest. Gli avvii successivi controllano la presenza dei file essenziali, senza ricalcolarne tutti gli hash. Puoi ripetere il controllo completo da Test sistema. Il modello e il runtime restano verificati prima dell’inferenza. Questo non rileva automaticamente ogni modifica successiva al pacchetto. Questa edizione usa esclusivamente Bonsai 2.5 su GPU NVIDIA e E5 su CPU: non è prevista la scelta di modelli GGUF esterni o un fallback CPU generativo.
