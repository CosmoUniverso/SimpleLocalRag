# Dipendenze e licenze — nota di distribuzione

Questa pagina è un inventario tecnico, non un parere legale. La release finale deve includere gli avvisi/licenze richiesti dagli artifact realmente distribuiti.

- **PySide6 / Qt for Python**: Qt documenta Qt for Python come disponibile sotto LGPLv3/GPLv3 e licenza commerciale. La distribuzione Community Edition richiede conformità ai termini applicabili di Qt/LGPL e alle licenze di terze parti incluse in Qt.
- **llama.cpp**: progetto upstream MIT; il runtime contiene inoltre componenti/avvisi di terze parti che vanno conservati secondo la release distribuita.
- **pdfplumber**: MIT.
- **python-docx**: MIT.
- **NLTK**: verificare e includere la licenza della versione effettivamente installata nella build.
- **PyInstaller**: strumento di build; la documentazione 6.22.3 indica GPLv2 con eccezione per il bundling di applicazioni, più alcuni file Apache-2.0. Restano comunque applicabili le licenze delle dipendenze inserite nel bundle.
- **Modelli GGUF**: licenza separata per ogni modello. Nessun modello è redistribuibile automaticamente solo perché è tecnicamente compatibile.

Riferimenti ufficiali:
- https://doc.qt.io/qtforpython-6/
- https://doc.qt.io/qtforpython-6/licenses.html
- https://doc.qt.io/qt-6/licensing.html
- https://github.com/ggml-org/llama.cpp
- https://pypi.org/project/pdfplumber/
- https://pypi.org/project/python-docx/
- https://pyinstaller.org/en/v6.22.3/license.html

## SQLCipher / sqlcipher3

SimpleLocalRag può usare SQLCipher Community Edition per cifrare `knowledge.db`. SQLCipher Community Edition usa una licenza BSD-style che richiede attribution e riproduzione dei relativi notice in materiale accessibile all'utente. Il binding Python `sqlcipher3` 0.6.2 è distribuito con licenza MIT ed è usato qui come riferimento di sviluppo/API; la release cliente richiede un provider costruito con SQLCipher core >=4.19.0. Prima della distribuzione cliente includere i testi completi delle licenze/notices provenienti dai pacchetti effettivamente redistribuiti.

Riferimenti di provenienza: Zetetic SQLCipher License Information e PyPI `sqlcipher3` 0.6.2.

## Original code license (confirmed 2026-12-11)

Original SimpleLocalRAG code is Apache-2.0. See LICENSE and THIRD_PARTY_NOTICES.md. This does not relicense any third-party components. Binary redistribution review remains a separate requirement.
