# Third-party notices — SimpleLocalRAG v0.9.0

The Apache-2.0 license at the repository root applies only to original SimpleLocalRAG code. All third-party components remain subject to their own licenses and copyright notices. No endorsement is implied.

The `licenses/builder-0290/` directory contains the exact notice files captured from the Windows 0290 build environment, plus its distribution inventory. This is **not** an exact shipped SBOM and does not establish redistribution permission. `licenses/reference/` contains general GPLv3 and LGPLv3 texts for review; they are not evidence of the license selection or corresponding source of particular binaries. The distributed package must additionally contain the complete, version-matched notices required for its actual contents.

| Component | License/provenance reference | Status |
|---|---|---|
| Bonsai 2.5 27B (download only) | [PrismML model](https://huggingface.co/prism-ml/Ternary-Bonsai-2.5-27B-GGUF), Apache-2.0 | Not redistributed in assets; pinned SHA-256 |
| multilingual-e5-small | [intfloat model](https://huggingface.co/intfloat/multilingual-e5-small), MIT declared upstream | Verify local revision and original notice |
| PrismML llama.cpp fork / ggml | [upstream](https://github.com/PrismML-Eng/llama.cpp), MIT upstream | Exact binary build provenance and full notices unresolved |
| NVIDIA CUDA 13 runtime and cuBLAS | [CUDA 13.0 EULA](https://docs.nvidia.com/cuda/archive/13.0.0/eula/index.html) | Exact DLL versions and terms pending |
| PyTorch 2.11.0+cu128 | Captured LICENSE and NOTICE; [CUDA 12.8 EULA](https://docs.nvidia.com/cuda/archive/12.8.0/eula/index.html) | Verify embedded CUDA and other native dependencies individually |
| Qt / PySide6 / Shiboken 6.11.2 | [Qt licensing](https://doc.qt.io/qt-6/licensing.html), [LGPL obligations](https://www.qt.io/development/open-source-lgpl-obligations) | Corresponding source, module licenses, LGPL/GPL notices and replacement rights not yet established |
| SQLCipher 4.20.0 / sqlcipher3 0.6.5 | [Zetetic license](https://www.zetetic.net/sqlcipher/license/) | Binding notice captured; verify native edition, crypto library and attribution |
| PDFium / pypdfium2 5.15.2 | [PDFium distribution notes](https://pypdfium2.readthedocs.io/en/stable/readme.html) | Exact PDFium and third-party notices missing |
| Tokenizers 0.23.3 | [upstream](https://github.com/huggingface/tokenizers/blob/main/LICENSE), Apache-2.0 | Exact wheel and Rust dependency notices missing |
| Python, NumPy, SciPy, other Python packages | Captured notices and inventory | Match against final binary bundle |
| PyInstaller | Captured notice, [license](https://pyinstaller.org/en/v6.22.3/license.html) | Verify bootloader exception and bundled components |

See `docs/LICENSE_AUDIT_090.md` for release-blocking evidence and the local review procedure. The original source project does not ship third-party executable artifacts in Git.
