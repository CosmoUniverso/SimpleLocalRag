# SimpleLocalRAG

**Your documents. Your computer. Local answers with sources.**

[![Release](https://img.shields.io/badge/release-v0.9.2-blue)](https://github.com/CosmoUniverso/SimpleLocalRag/releases/tag/v0.9.2)
![Windows](https://img.shields.io/badge/Windows-x64-blue)
![CPU](https://img.shields.io/badge/CPU-supported-green)
![NVIDIA](https://img.shields.io/badge/NVIDIA-supported-green)
![License](https://img.shields.io/badge/license-Apache%202.0-orange)

SimpleLocalRAG is a local AI application that searches your documents and generates answers with sources. No cloud AI service or subscription is required.

## Download

**Current version: v0.9.2**

### [Download automatic Setup for Windows](https://github.com/CosmoUniverso/SimpleLocalRag/releases/download/v0.9.2/SimpleLocalRAG-v0.9.2-Setup.exe)

Recommended for most users. The installer automatically downloads, verifies and installs the required application files and dependencies.

Alternatively:

- [Portable package](https://github.com/CosmoUniverso/SimpleLocalRag/releases/download/v0.9.2/SimpleLocalRAG-v0.9.2-win-x64.zip)
- [Release notes and all assets](https://github.com/CosmoUniverso/SimpleLocalRag/releases/tag/v0.9.2)
- [SHA-256 checksums](https://github.com/CosmoUniverso/SimpleLocalRag/releases/download/v0.9.2/RELEASE_SHA256SUMS.txt)

Setup offers standard and portable installation. The portable archive requires initial dependency provisioning through Setup.

Source archives and third-party license files are provided for redistribution compliance. Users do not need to download them.

## Features

- Fully local AI inference.
- Automatic CPU or NVIDIA GPU selection.
- CPU-only inference for computers with limited VRAM.
- Semantic document retrieval using multilingual E5.
- Bonsai 2.5 27B language model.
- TXT, text-based PDF and DOCX support.
- Answers with document citations.
- Encrypted local database using SQLCipher.
- Offline operation after initial provisioning.

## Installation

1. Download and run the automatic Setup.
2. Complete the installation.
3. Launch SimpleLocalRAG.
4. Download the Bonsai model (6.23 GB) when prompted.
5. Create a database passphrase.
6. Select your documents and start asking questions.

Python, E5 and Bonsai do not need to be installed manually.

## Hardware compatibility

| Configuration | Inference mode |
|---|---|
| Compatible NVIDIA GPU with sufficient VRAM | GPU |
| Low-VRAM NVIDIA GPU | CPU |
| Integrated graphics | CPU |
| No dedicated GPU | CPU |

Recommended target configuration: 32 GB RAM, Windows x64.

GPU inference requires a compatible NVIDIA driver. CPU inference may take several minutes per response, depending on the processor.

### Current limitations

GPU inference has been tested on Windows with an RTX 3060 12 GB and 32 GB RAM.

The v0.9.2 delivery smoke verified forced CPU and Auto GPU on the test machine. Windows computers physically without NVIDIA and GTX 1050 configurations have not yet been independently qualified. Scanned PDFs require OCR before indexing. Answers and citations should be checked against the original documents.

## Performance improvements

Compared with v0.9.0, patch 0294 achieved the following results on the tested RTX 3060 system:

| Metric | Improvement |
|---|---:|
| First response latency | 31.46% reduction |
| Median warm response latency | 39.64% reduction |
| Common answers and citations | 24/24 unchanged |

Results are based on three paired executable comparisons. They do not establish general RAG accuracy or performance on other hardware.

## Privacy and security

Documents, indexes, queries and AI inference remain local.

An internet connection is required for initial application dependencies, model provisioning and manual updates. After provisioning, the application is designed to operate offline.

See [Privacy and Security](PRIVACY_SECURITY.md) for further details.

## Development roadmap

Development toward v1.0.0 focuses on:

- Improved semantic accuracy.
- Better understanding of vague questions.
- More reliable citations.
- Reduced false abstentions and hallucinations.
- Improved CPU performance.
- Scalability up to 50,000 documents.
- Independent hardware qualification.

## Source code and previous releases

- [v0.9.1 Early Release](https://github.com/CosmoUniverso/SimpleLocalRag/releases/tag/v0.9.1)
- [v0.9.1 source code](https://github.com/CosmoUniverso/SimpleLocalRag/tree/v0.9.1)
- [v0.9.0 release](https://github.com/CosmoUniverso/SimpleLocalRag/releases/tag/v0.9.0)
- [All releases](https://github.com/CosmoUniverso/SimpleLocalRag/releases)

## License

The original SimpleLocalRAG code is licensed under [Apache-2.0](LICENSE).

Third-party libraries, runtimes and models retain their respective licenses. Corresponding source archives, attribution notices and license materials are available with the release.

Always verify AI-generated answers against their original sources.
