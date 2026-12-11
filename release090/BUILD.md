# Ricostruzione e collaudo (manutentore)

Windows x64, Python 3.12 con SQLCipher >=4.19, PyTorch e sentence-transformers, PyInstaller 6.22.3 e setuptools <82. La configurazione già provata sul PC del manutentore è descritta nello storico privato; i percorsi predefiniti del runner sono soltanto per tale PC. Per un ambiente differente fornire esplicitamente `-Python`, `-E5`, `-Base`, `-BuildDeps` (se necessario), `-RuntimeNotices` e `-AdditionalNotices` (testi e attribuzioni verificati).

Il runtime sorgente deve corrispondere byte per byte a `src/rc_bonsai_pin_0287.py`; non sostituirlo con una release a caso. `-Base` contiene `bin/cuda` e `models/bonsai25-gguf/27B` del modello esatto. `-E5` è la cartella locale multilingual-e5-small con safetensors. Verificare anche la provenienza di ogni componente e i relativi notice. I driver NVIDIA non sono inclusi.

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\run_public_090.ps1 -ExclusiveGpuConfirmed -TestDownload
```

Il runner genera gli asset ZIP, li estrae in una cartella nuova, scarica il modello partendo da un prefisso di 1 MiB e prova il core compilato. Senza `-TestDownload` riusa il modello locale per la prova funzionale (non valida il provisioning di rete). Il download reale deve essere verificato prima della pubblicazione; controllare `http_range_accepted` nel report. Il collaudo GUI interattivo senza flag e su un PC pulito resta obbligatorio. Gli asset sono sotto `release/assets-090-*`; il report è `collaudo_public_090_*.zip`. Non pubblicare se non superati tutti i gate di PUBLISH.md.

Il manifest può essere rigenerato dal sorgente con `python -m tools.generate_portable_manifest --root <cartella>` e verificato con `python -m tools.verify_portable_manifest --root <cartella>` per ricostruzioni controllate, anche con librerie sostituite. Questo non certifica la compatibilità delle librerie sostituite, e non equivale a verifica della conformità LGPL.

La 0290 aggiunge due prove del controllo di integrità nel binario: `full_initial` e `presence_only`, senza inferenze aggiuntive. La seconda non dimostra l’intero tempo di apertura della GUI. La copia estratta di collaudo ha già il promemoria di verifica iniziale; gli ZIP pubblici non lo contengono.

### Finalize an existing validated build

No recompilation is necessary to add documentation and verified notices to the existing 0290 binary assets. After license review, use `tools/finalize_assets_090.py` as described in PUBLISH.md. It stages a new archive and refuses to change or replace the pinned executable. A new compile, if required, must be independently qualified rather than assumed byte-identical.
