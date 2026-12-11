# License review — 0290 / v0.9.0

**Status: source license confirmed; binary redistribution clearance pending.** This is a technical inventory and not a legal opinion. Do not equate license identification with permission to redistribute a specific binary.

## Evidence available

The 0290 Windows build inventory has 71 distribution entries (including duplicate installed versions), 146 detected distribution notice files plus the Python runtime notice. Two entries have no detected notice: pypdfium2 5.15.2 and tokenizers 0.23.3. Qt family notices detected are commercial-reference files, not a complete LGPL distribution packet. The original packaging run recorded `runtime_notices_supplied: false`. The actual compiled ZIPs are on the builder, not in this repository. No complete shipped SBOM can be reconstructed from the Python inventory alone.

The frozen runtime pin lists CUDA 13 DLLs (`cublas64_13.dll`, `cublasLt64_13.dll`, `cudart64_13.dll`) and a pinned llama/ggml DLL set; the separate PyTorch wheel is `2.11.0+cu128`. Neither CUDA major identifies the exact patch-level license or origin. SHA-256 identifies bytes, not the license applicable to those bytes.

## Evidence required before releasing binary assets

| Gate | Required evidence |
|---|---|
| Qt | Map actual shipped Qt and Shiboken modules and third-party components to exact version licenses. Obtain LGPLv3/GPLv3 texts and corresponding source of the exact libraries (including patches/build instructions as applicable), provide legally sufficient source access alongside the assets, and verify users can replace compatible dynamically linked libraries, including reverse engineering for debugging such changes. Check for GPL-only modules and resolve any incompatibility. |
| PDFium | Obtain exact PDFium build revision, complete PDFium license and third-party notices from the same binary distribution; include pypdfium2 license as applicable. |
| Tokenizers | Obtain the exact 0.23.3 wheel license and applicable Rust transitive notices. Current upstream Apache text alone is not enough. |
| Runtime and CUDA | Identify PrismML runtime commit/release and original license/third-party notices; map every shipped CUDA DLL (including PyTorch copies, cuDNN or other native libraries if present) to the applicable redistributable list and terms. Preserve required notices. Do not redistribute drivers or SDK items merely because they occur in a package. |
| E5 | Identify local model snapshot and matching MIT copyright/license text; keep the exact version used by 0290. |
| SQLCipher | Verify Community Edition provenance and exact native license, binding attribution and linked crypto dependencies; include the required prominent attribution in distributed materials. |
| Remaining bundle | Match PyInstaller file inventory to Python, native libraries, Microsoft runtime, other dependencies; include all relevant license/notice texts and any applicable source availability requirements. Review duplicate distributions separately. |

Official references: [Qt obligations](https://www.qt.io/development/open-source-lgpl-obligations), [Qt module licensing](https://doc.qt.io/qt-6/licensing.html), [PDFium notices](https://pypdfium2.readthedocs.io/en/stable/readme.html), [Tokenizers](https://github.com/huggingface/tokenizers), [CUDA 13.0](https://docs.nvidia.com/cuda/archive/13.0.0/eula/index.html), [CUDA 12.8](https://docs.nvidia.com/cuda/archive/12.8.0/eula/index.html), [SQLCipher](https://www.zetetic.net/sqlcipher/license/).

## Next action on the builder (no compile)

Run `tools/collect_binary_review_090.ps1` with the original 0290 `dist` folder. This produces a small ZIP with the sealed file inventory, names/versions/hashes of native binaries, and detected notice filenames. It does not collect models, user documents, credentials, or databases. Exact provenance and corresponding sources still need to be established from the original distribution providers. Retain the completed evidence locally and include approved notice files in the release through `tools/finalize_assets_090.py`.

The 0290 startup receipt permits subsequent compatible Qt replacements without repeating all hashes. The original manifest checks at initial startup and manual diagnostics may reject changed libraries. Document how to use a deliberately rebuilt manifest (`python -m tools.generate_portable_manifest --root <portable-copy>`) in a separate copy; supply the corresponding application/source and required tools and validate actual library replacement before declaring LGPL compliance. The verification is an integrity feature, not a licensing restriction or a guarantee of ABI compatibility.
