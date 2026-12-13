# Setup v0.9.1 Early Release

Il Setup verifica gli ZIP della release v0.9.1 e acquisisce le 35 DLL previste dal wheel ufficiale PyTorch, usando cache o file locali se già disponibili. Gli SHA-256 sono fissati a build time. Non sovrascrive una directory di installazione esistente. `--portable <directory assoluta nuova>` completa una copia portabile senza creare collegamenti. Il GGUF resta al primo avvio, se mancante.

Il sorgente include il generatore dei pin: `python generate_pins.py <directory asset> --output pins_generated.go` con gli ZIP ufficiali e SHA256SUMS.txt. Compilazione Windows amd64: `go build -trimpath -ldflags '-H=windowsgui' -o SimpleLocalRAG-v0.9.1-Setup.exe .`. Senza pin validi il Setup non può installare. `go test ./...` esegue i test unitari. Il test locale dei file reali si attiva mediante la variabile SLR_RELEASE_TEST_SOURCE che identifica una directory contenente gli ZIP ufficiali e il wheel ufficiale esatto. Non esegue inferenza.
