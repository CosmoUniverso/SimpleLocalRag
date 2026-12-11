"""Privacy-safe diagnostics. Native stderr is never emitted verbatim."""
import re

# Known CLI option names only; never echo unchecked strings from native stderr.
KNOWN_FLAGS = frozenset({
    "-m", "-f", "-n", "-c", "-t", "-ngl", "-st", "-no-cnv",
    "--offline", "--log-disable", "--no-display-prompt", "--single-turn",
    "--gpu-layers", "--n-gpu-layers", "--threads", "--model", "--file",
    "--context-size", "--temp", "--top-p", "--top-k", "--min-p", "-fa",
})

def rejected_cli_flag(stderr: str) -> str | None:
    """Return only a *known* option from a native CLI rejection line."""
    for line in str(stderr).splitlines():
        lowered = line.casefold()
        if not any(marker in lowered for marker in (
            "unknown argument", "unknown option", "unrecognized argument",
            "unrecognized option", "invalid argument", "unsupported argument"
        )):
            continue
        tokens = re.findall(r"(?<![a-z0-9])--?[a-z][a-z0-9-]*", lowered)
        for token in tokens:
            if token in KNOWN_FLAGS:
                return token
    return None


def classify_native_error(stderr):
    value = str(stderr).casefold()
    if any(x in value for x in ("out of memory", "not enough memory", "failed to allocate", "cuda error", "insufficient vram", "cublas", "vulkan error", "hip error")):
        return "MEMORIA/GPU", "Prova modalita CPU/RAM oppure riduci contesto/offload."
    if any(x in value for x in ("unknown argument", "unknown option", "invalid argument", "unrecognized argument", "unrecognized option")):
        flag = rejected_cli_flag(stderr)
        suffix = f" Opzione rifiutata: {flag}." if flag else ""
        return "PARAMETRI", "Il runtime ha rifiutato un parametro CLI." + suffix
    if any(x in value for x in ("failed to load model", "unsupported model", "unknown model architecture", "unknown tensor", "unsupported gguf", "unsupported quant", "invalid gguf")):
        return "MODELLO/FORMATO", "Verifica la compatibilita del GGUF con la build di Prism/llama.cpp."
    if any(x in value for x in ("failed to load shared library", "dll not found", "missing dll", "error loading shared libraries", "could not load cuda")):
        return "DIPENDENZA NATIVA", "Controlla DLL adiacenti all'eseguibile e driver GPU."
    return "NON CLASSIFICATO", "Esegui tools/model_runtime_probe.py con l'ID del modello selezionato e --device cpu."
