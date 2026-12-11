# Pubblicazione v0.9.0 — GitHub

## A. Pubblica il sorgente (nessun binario in Git)

Apri PowerShell nella cartella estratta `SimpleLocalRAG-GitHub-v0.9.0`. Servono Git e GitHub CLI (`gh`); se mancanti installa tramite `winget install --id Git.Git -e` e `winget install --id GitHub.cli -e`, quindi riapri PowerShell. Configura nome/e-mail Git se non già configurati. Usa un repository nuovo, vuoto, di tua proprietà; non sovrascrivere repository esistenti.

```powershell
gh auth login
gh auth status
git init -b main
git add --all
git status --short
git diff --cached --stat
git commit -m "Prepare SimpleLocalRAG v0.9.0 (frozen engine 0290)"
gh repo create SimpleLocalRAG --public --source=. --remote=origin --push
```

Controlla il risultato di ogni comando prima di continuare. Se il repository esiste già, fermati: non eseguire force push. Il sorgente può essere pubblicato separatamente dal pacchetto binario, perché non include il runtime, i pesi o le librerie redistribuite. Non pubblicare ancora il tag o i binari se i gate non sono chiusi. Non promettere agli utenti un download non disponibile.

## B. Completa la revisione redistributiva (senza ricompilare)

Dalla stessa cartella, esegui:

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\tools\collect_binary_review_090.ps1
```

Il report `binary_review_090_*.zip` è per il revisore, non per GitHub. Completa `docs/LICENSE_AUDIT_090.md` e conserva le prove. Copia `docs/license_review.example.json` in `license_review.local.json` e compila le evidenze reali, senza marcare PASS in assenza di prova. Il valore `original_asset_list_sha256` è l'hash del file SHA256SUMS.txt del pacchetto originale:

```powershell
$original = "$env:USERPROFILE\Downloads\SimpleLocalRAG_0290\release\assets-090-20261211_220708_350"
(Get-FileHash -LiteralPath "$original\SHA256SUMS.txt" -Algorithm SHA256).Hash.ToLowerInvariant()
```

Inserisci le licenze, notice, attribuzioni, istruzioni di sostituzione delle librerie e riferimenti per il corresponding source verificati in una cartella separata `ReviewedNotices090` in Downloads. I testi di riferimento nel repository non sostituiscono le licenze dei binari effettivi. Le fonti corrispondenti da distribuire (se richieste) vanno rese disponibili separatamente con gli asset e documentate; non inserirle come grandi archivi nel repository Git.

## C. Prepara gli asset definitivi dal binario esistente

Usa il Python 3.12 già utilizzato per compilare il programma. Il comando usa soltanto la libreria standard e gli strumenti sorgente inclusi. Non ricompila, non scarica modelli e non altera gli ZIP originali.

```powershell
$python = "$env:USERPROFILE\Downloads\SimpleLocalRag_v0.19.8-test1\.venv-gpu\Scripts\python.exe"
$original = "$env:USERPROFILE\Downloads\SimpleLocalRAG_0290\release\assets-090-20261211_220708_350"
$stage = "$env:USERPROFILE\Downloads\SLR090-final-stage"
$assets = "$env:USERPROFILE\Downloads\SLR090-final-assets"
& $python -m tools.finalize_assets_090 --original $original --notices "$env:USERPROFILE\Downloads\ReviewedNotices090" --review .\license_review.local.json --stage $stage --out $assets
if ($LASTEXITCODE -ne 0) { throw 'Finalizzazione non riuscita: non pubblicare' }
```

Lo script rifiuta l'approvazione incompleta, verifica hash originali e manifest, conserva tutti gli eseguibili e le DLL, aggiunge documentazione, crea nuovi ZIP ordinari e `SHA256SUMS.txt`. Non verifica autonomamente la correttezza giuridica delle approvazioni. Ogni ZIP resta sotto il limite conservativo di 2 GB. I percorsi Python e degli asset sono quelli del PC di sviluppo: su altri PC usare percorsi reali.

## D. Collaudo indipendente e tag (solo dopo PASS)

Segui `docs/CLEAN_PC_090.md` sul pacchetto finale. Conserva una copia privata del report con hash, configurazione e risultati. Pubblica soltanto se l'accettazione e le licenze sono chiuse. Se occorrono asset per corresponding source, predisponili e verifica i loro hash/licenze prima del tag. Non cambiare il motore per questa release. Non usare `--force` o `--clobber`.

```powershell
# Solo dopo revisione licenze e collaudo indipendente conclusi.
git status --short
# Se hai aggiornato documenti pubblici con i riferimenti di licenza, commit prima del tag.
git push origin main
git tag -a v0.9.0 -m "SimpleLocalRAG v0.9.0 - engine 0290"
git push origin v0.9.0
$assets = "$env:USERPROFILE\Downloads\SLR090-final-assets"
$files = @(Get-ChildItem -LiteralPath $assets -File -Filter 'SimpleLocalRAG-v0.9.0-win-x64*.zip' | Sort-Object Name | ForEach-Object FullName)
if (!$files.Count) { throw 'Nessun asset trovato' }
$files += Join-Path $assets 'SHA256SUMS.txt'
foreach ($f in $files) { if (!(Test-Path -LiteralPath $f) -or (Get-Item -LiteralPath $f).Length -ge 2GB) { throw "Asset non valido: $f" } }
$releaseArgs = @('release','create','v0.9.0','--draft','--verify-tag','--title','SimpleLocalRAG v0.9.0','--notes-file','release090/RELEASE_NOTES.md') + $files
& gh @releaseArgs
if ($LASTEXITCODE -ne 0) { throw 'Creazione draft non riuscita' }
gh release view v0.9.0 --web
```

Verifica nel draft tutti gli asset, checksum, release notes e le fonti corrispondenti eventualmente necessarie. Carica anche gli eventuali asset di conformità verificati (ognuno sotto 2 GiB), senza sostituire i precedenti. Solo allora pubblica:

```powershell
gh release edit v0.9.0 --draft=false
git switch -c develop v0.9.0
git push -u origin develop
```

Mantieni tag/asset della v0.9.0 immutati; abilita le protezioni di branch/tag e immutable releases ove disponibili. Gli sviluppi successivi si svolgono su `develop`, non sul tag. Fonti: https://docs.github.com/en/repositories/releasing-projects-on-github/about-releases e https://cli.github.com/manual/gh_release_create.
