# Mandato Codex — pilot RAG-005 end-to-end, senza sviluppare

Estrai il kit in cartella nuova. Leggi `docs/RAG_005.md`. Non modificare la cronologia originale, main, ramo hardware, tag, asset o release. Non usare dati utente; DB scratch del pilot esclusivamente sintetico. Usa lo stesso Python 3.12.10 e gli asset Bonsai già verificati del pilot RAG-004, più la cartella locale `multilingual-e5-small` già usata dal ramo hardware (safetensors, E5 CPU). Nessun download, sostituzione modello o fallback BM25. Se manca E5 o la dipendenza, restituisci il blocco, senza modifiche autonome. Individua gli asset tramite i precedenti collaudi, non scandire documenti utente. Verifica assenza di collaudi concorrenti/server e risorse; preferisci CPU se praticabile e comparabile, altrimenti RTX 3060 solo con coordinamento esplicito, come RAG-004. Non aggirare controlli hardware, non terminare processi altrui.

Da `source_RAG-005`, con variabili impostate a percorsi reali:

```powershell
.\tools\run_pilot_rag_005.ps1 -Python $Python -Assets $Assets -E5 $E5 -OutputRoot $OutputRoot -Cases 8 -Device cpu
```

Per RTX 3060 libera e coordinata: `-Device gpu -AllowGPU`. OutputRoot deve essere nuova directory. E5 deve essere la cartella del modello, non la root dei modelli. Il runner verifica manifest prima/dopo, indicizza i 128 documenti con il retrieval reale, effettua massimo 32 inferenze (0 per contesto vuoto), 4 prompt e 2 validatori sugli stessi grezzi, esporta ZIP e checksum. Non cambiare codice, gold, fixture, seed, budget, embedding, retrieval, prompt, runtime. Non ripetere selettivamente casi falliti e non usare mock. Se il wrapper non parte, lancia `python -m tools.pilot_rag_005 --assets ... --e5 ... --out ... --cases 8 --device cpu` (GPU solo `--allow-gpu`) e conserva pre/post manifest, log, exit code, ZIP e checksum anche su fallimento. Non chiamare coverage accuratezza. Non fare review semantica al posto della chat qualitativa. Restituisci sempre ZIP, checksum, device, tempo, numero di inferenze, errori, esito embedding e chiusura runtime. Non fare push e non procedere con RAG-006.
