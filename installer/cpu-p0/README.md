# Setup locale · SimpleLocalRAG CPU P0

Il Setup candidato riusa il codice di installazione della v0.9.0. Installa in `%LOCALAPPDATA%\Programs\SimpleLocalRAG-CPU-P0` e conserva gli archivi di origine. Usa una cartella temporanea distinta e sposta il risultato solo dopo aver verificato gli ZIP, l’EXE e il manifest. La destinazione è scrivibile da un utente Windows standard.

Gli ZIP del candidato risiedono accanto al Setup. Il provisioning del GGUF resta affidato al downloader riprendibile dell’app al primo avvio. Il codice di download esplicito degli ZIP resta coperto dai test con un server locale. Il candidato ha URL di download vuoto e pin generati a partire dagli asset verificati.

## Compilazione per il collaudo

Prima produrre gli archivi con `tools/build_candidate_091.ps1` e verificare la nuova estrazione. Dalla directory di questa guida, passare al generatore il percorso della cartella `assets` prodotta dal builder.

```powershell
python .\generate_pins.py C:\candidate\assets
$env:GOOS = 'windows'
$env:GOARCH = 'amd64'
$env:CGO_ENABLED = '0'
go build -trimpath -ldflags '-H=windowsgui' -o SimpleLocalRAG-CPU-P0-Setup.exe .
```

Il generatore verifica i digest, cerca entrambe le build Bonsai e produce `pins_generated.go`. La build dai soli sorgenti segnala che mancano gli asset verificati. L’EXE compilato per il collaudo va posizionato accanto agli ZIP appena verificati. Registrare hash, esito con l’utente standard e funzionamento dell’app lanciata dal Setup. Per i test del codice di estrazione, cancellazione e resume su Linux eseguire `go test -v ./...`.
