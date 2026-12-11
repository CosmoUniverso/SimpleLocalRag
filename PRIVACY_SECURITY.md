# Privacy e sicurezza — SimpleLocalRag 0.15.0-test1

## Proprietà verificate dal progetto

1. Il core Python in `src/` non importa client di rete comuni e non contiene endpoint HTTP/HTTPS; `tools/offline_audit.py` verifica questa policy staticamente.
2. `llama.cpp` viene invocato localmente con `--offline` e con variabili d'ambiente di rete/Hugging Face rilevanti rimosse o forzate offline.
3. L'app non esegue download automatici di modelli o runtime.
4. Runtime e modelli sono confinati a directory locali dedicate.
5. Il runtime può essere verificato tramite manifest SHA-256 strict.
6. I dati sensibili inviati ai processi llama.cpp sono passati con file temporanei locali e non in argv.
7. L'indicizzazione impone limiti a dimensione file, testo estratto, numero chunk e lunghezza domanda.
8. La scansione ricorsiva non segue symlink/junction supportati.
9. Sostituire un file fallendo l'estrazione non cancella preventivamente il precedente indice valido.
10. Il pulsante di purge elimina i dati derivati dall'indice locale e forza `VACUUM`.


## Censura/redazione di presentazione

La UI ha un toggle `Censura dati sensibili`, attivo di default. Quando è attivo, chat, messaggi di sistema, errori e anteprime fonti mascherano identificatori strutturati comuni e nascondono path/nome file delle fonti. Il contenuto originale resta invariato nel documento, nell'indice e nel prompt locale: la funzione serve a ridurre l'esposizione visiva e **non è anonimizzazione**.

Il toggle può essere disattivato dall'utente e lo stato viene salvato come semplice booleano `redact_sensitive_data` in `settings.json`; non vengono salvati valori sensibili aggiuntivi. Le informazioni già presenti in memoria possono tornare visibili quando la censura viene disattivata durante la stessa sessione.

La rilevazione è deterministica e non garantisce di riconoscere nomi propri, indirizzi postali o qualunque PII non strutturata. Per dati reali restano necessari SQLCipher, cifratura del volume e controlli di accesso adeguati.

## Limiti espliciti

### Database at-rest

La modalità `sqlcipher` cifra `knowledge.db` tramite SQLCipher Community Edition. La policy privacy-first rifiuta SQLCipher core <4.19.0 e richiede `PRAGMA cipher_status=1`; il core abilita inoltre `cipher_memory_security=ON`. La passphrase non viene scritta in `settings.json`, file di log, argv o variabili d'ambiente dall'app; viene richiesta all'avvio e mantenuta in memoria Python per la sessione. Un database plaintext esistente viene rifiutato in modalità cifrata per evitare una falsa sensazione di protezione. La migrazione fornita copia solo lo schema applicativo noto con INSERT parametrizzati e non usa il generic export helper SQLCipher.

La modalità `none` resta disponibile per sviluppo e produce SQLite plaintext. La build cliente normale è configurata per SQLCipher; `-AllowPlaintextDatabase` è un override esplicito da non usare per dati sensibili. Anche con SQLCipher, backup, snapshot, RAM, keylogger e documenti originali restano fuori dal perimetro della cifratura del DB.

I riferimenti alle fonti memorizzati nel DB sono ora root-relative; `remember_documents_folder` è `false` di default per evitare di persistere il path assoluto della cartella documenti.

### File temporanei

I file prompt vengono creati con permessi restrittivi quando il sistema operativo lo consente e rimossi in `finally`; viene tentata una sovrascrittura prima dell'unlink. Non esiste garanzia generale di erasure fisico su SSD/COW.

### Runtime nativo

L'audit statico riguarda il core Python. Il comportamento effettivo del binario nativo dipende dall'artifact llama.cpp distribuito: per questo la release deve pinning/hashare e smoke-testare il runtime concreto.

### Modelli

Un modello GGUF è software/dato di terzi con una propria licenza e proprie caratteristiche. SimpleLocalRag non ne autorizza automaticamente la redistribuzione.

## Threat model corrente

Il progetto mira principalmente a impedire esfiltrazione involontaria verso servizi esterni e a ridurre copie locali non necessarie. Non pretende di proteggere i documenti da un amministratore/root, malware già presente sulla macchina, acquisizione RAM, keylogger, snapshot del disco o un sistema operativo compromesso.

## Lifecycle workspace e snapshot

`0.14.0-local` introduce snapshot transazionali prima delle migrazioni del workspace. Gli snapshot sono confinati in `backups/migrations/`, vengono esclusi dai pacchetti sorgente e sono resi privati su POSIX. Per il profilo SQLCipher, il lifecycle **rifiuta di creare snapshot se `knowledge.db` è ancora SQLite plaintext**: prima va eseguita la migrazione esplicita o la reindicizzazione cifrata. In questo modo l'upgrade non crea una seconda copia plaintext dei chunk sensibili.

Gli snapshot non sono una sostituzione del backup cifrato dell'intero volume. Se il database è SQLCipher, la copia del DB rimane cifrata; altri file mutabili non devono contenere passphrase o secret.

## Provisioning e supply-chain offline

`PROVISIONING_PLAN.json`, SBOM, provenance e provisioning lock servono a verificare che una release air-gapped contenga esattamente gli artifact attesi. Il verifier non accede alla rete e rifiuta path escape e symlink negli asset sottoposti a hash. SHA-256 e tree hash forniscono integrità, non autenticità: una firma di release richiede una chiave privata gestita esternamente e un processo di verifica dedicato.
