# Acceptance test on an independent Windows computer

Use a second Windows x64 machine with compatible NVIDIA GPU and driver (ideally RTX 3060 12 GB or comparable), no prior SimpleLocalRAG/Bonsai installation, no Python required. A VM without GPU passthrough can test initial UI/provisioning but cannot qualify GPU inference. Do not reuse the builder's model directory, database, startup receipt, environment variables or personal data.

1. Copy only the final release ZIP assets and SHA256SUMS.txt, verify every SHA-256 against the independently obtained checksum list. Extract all ZIPs into one new writable directory. Record ZIP hashes and executable hash.
2. Verify there is no GGUF file or personal database in the archives. Double-click SimpleLocalRAG.exe without arguments; record time until progress dialog, passphrase and main GUI. Cancel the model download after a partial file exists, restart, verify download resumes and final SHA-256 equals `e0fc5f3d47b9c926d52677d303b19df356a2376614b3e1cb9973865fc04ca431`.
3. Disconnect Internet (do not disable local loopback). Create a new test database/passphrase, open GUI and index the synthetic documents in `docs/clean_pc_fixture/`. Ask: `Quanto dura il ciclo di Aurora?` (32 minuti, source Aurora.txt); `Quanto costa Aurora?` (astention). Try a TXT, a text-based PDF and a DOCX of your own containing non-sensitive test data; verify answers and citations. Do not use personal documents for shared reports.
4. Close the app, check its owned runtime exits. Reopen offline; confirm fast repeat startup, passphrase protection, existing data and a new question. No hidden downloads or dependencies on previous installs.
5. Record hardware, driver version, OS, checksums and PASS/FAIL for each check; redact paths, names and credentials. Do not mark the test PASS if GPU inference or first-run GUI download was skipped. This is a distribution acceptance test, not a broad RAG benchmark.

The final binary assets must be the same ones whose hashes are recorded in the acceptance report. A changed asset requires a new integrity/extraction check and relevant acceptance checks.
