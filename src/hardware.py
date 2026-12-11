"""Conservative, offline hardware selection for llama.cpp/PrismML.

No cloud APIs, no model or prompt data in diagnostic commands. A GPU is only
selected automatically when free NVIDIA VRAM has a safety margin. AMD/Intel
users can explicitly request GPU offload; otherwise CPU/RAM is the safe default.
"""
from __future__ import annotations

import shutil
import os
import subprocess
from dataclasses import dataclass
from pathlib import Path

MODES = ("auto", "gpu", "cpu")


@dataclass(frozen=True)
class ExecutionPlan:
    use_gpu: bool
    layers: int | str
    explanation: str
    free_vram_mib: int | None = None
    model_mib: int | None = None
    block_count: int | None = None


def free_nvidia_vram_mib() -> int | None:
    """Return the largest NVIDIA GPU's free VRAM; None if unknown/unavailable."""
    binary = shutil.which("nvidia-smi")
    if not binary and os.name == "nt":
        # Driver installations may omit NVSMI from PATH. Probe known local paths only.
        candidates = (
            Path(os.environ.get("SystemRoot", "C:/Windows")) / "System32" / "nvidia-smi.exe",
            Path(os.environ.get("ProgramFiles", "C:/Program Files")) / "NVIDIA Corporation" / "NVSMI" / "nvidia-smi.exe",
        )
        binary = next((str(path) for path in candidates if path.is_file()), None)
    if not binary:
        return None
    try:
        result = subprocess.run(
            [binary, "--query-gpu=memory.free", "--format=csv,noheader,nounits"],
            stdin=subprocess.DEVNULL, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
            text=True, timeout=3, check=False,
        )
        if result.returncode:
            return None
        # subprocess.run(text=True) normally returns str. Some Windows wrappers
        # and test doubles return bytes instead: never crash the GUI or tests.
        output = result.stdout or ""
        if isinstance(output, bytes):
            output = output.decode("ascii", errors="replace")
        values = []
        for line in output.splitlines():
            # NVIDIA reports MiB. Some virtual adapters return '[Not Supported]'.
            value = line.strip().split()[0] if line.strip() else ""
            if value.isdecimal():
                values.append(int(value))
        return max(values) if values else None
    except (OSError, subprocess.TimeoutExpired, ValueError):
        return None


def choose_execution(model_path: Path, mode: str = "auto", layers: int = 99, *, free_vram_mib=None) -> ExecutionPlan:
    if mode not in MODES:
        raise ValueError("Modalita' inferenza non valida: auto, gpu o cpu")
    if mode == "cpu":
        return ExecutionPlan(False, 0, "CPU/RAM scelta manualmente")
    if mode == "gpu":
        return ExecutionPlan(True, max(1, int(layers)), "Accelerazione GPU richiesta manualmente")
    if free_vram_mib is None:
        free_vram_mib = free_nvidia_vram_mib()
    if free_vram_mib is None:
        return ExecutionPlan(False, 0, "VRAM dedicata non verificabile: CPU/RAM")
    # A model file is only an approximation of the tensors' VRAM footprint.
    # Keep at least 1.5 GiB and 30% model overhead for KV cache/compute buffers.
    size_mib = (Path(model_path).stat().st_size + 1048575) // 1048576
    minimum_mib = int(size_mib * 1.30 + 1536)
    if free_vram_mib >= minimum_mib:
        return ExecutionPlan(True, max(1, int(layers)), "VRAM NVIDIA disponibile: GPU con fallback CPU", free_vram_mib, size_mib)
    # Opt out for bisecting regressions; preserve the original full-offload path.
    # The GGUF size is a proxy, not a measured layer allocation. Reserve 2 GiB
    # (including buffers/KV), inflate the average layer footprint by 50%,
    # and keep at least one transformer block on the CPU in partial mode.
    from src.gguf_metadata import block_count
    blocks = block_count(model_path) if os.environ.get("SLR_GPU_PARTIAL", "1") != "0" else None
    if blocks and size_mib > 0 and free_vram_mib > 2048:
        fit = min(blocks - 1, max(1, int(layers)),
                  int((free_vram_mib - 2048) * blocks / (1.50 * size_mib)))
        if fit >= 1:
            return ExecutionPlan(True, fit, f"Offload parziale stimato: {fit}/{blocks} layer GPU, resto CPU/RAM", free_vram_mib, size_mib, blocks)
    return ExecutionPlan(False, 0, "VRAM insufficiente per offload prudente: CPU/RAM", free_vram_mib, size_mib, blocks)


class JudgeGPUUnavailable(RuntimeError):
    """The GPU-only benchmark cannot safely start the native judge."""


def require_judge_gpu(plan, backend, judge_limits):
    # Opt-in on the isolated replay backend only. Normal generation unchanged.
    if judge_limits is not None and getattr(backend, 'judge_require_gpu', False) and not plan.use_gpu:
        raise JudgeGPUUnavailable(plan.explanation)


def can_retry_cpu(error: str) -> bool:
    """Only hardware/driver errors trigger an automatic retry, never parse failures."""
    text = str(error).casefold()
    indicators = (
        "out of memory", "not enough memory", "memory allocation", "failed to allocate",
        "cuda error", "cuda initialization", "cuda driver", "no cuda-capable device",
        "hip error", "vulkan error", "vulkan device", "vk_error_out_of_device_memory",
        "failed to offload", "gpu offload", "insufficient vram",
        "cannot load cuda", "could not load cuda", "cublas", "no gpu found",
        "failed to load cuda", "ggml_cuda_init", "failed to create cuda",
    )
    return any(term in text for term in indicators)
