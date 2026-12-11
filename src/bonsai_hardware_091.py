"""Hardware admission for the managed x64 Windows Bonsai runtime."""
import ctypes
import shutil
import subprocess
from ctypes import wintypes
from pathlib import Path
import os

from src.hardware import MODES

MIB = 1024**2
GPU_HEADROOM_MIB = 2048  # Frozen GPU admission threshold.
CPU_HEADROOM_MIB = 3072  # Initial qualification estimate for KV/compute and system overhead.


class GPUUnavailable(RuntimeError):
    """Only a verified hardware admission or pre-preflight CUDA failure."""


def admit_gpu(model_size, *, run):
    binary = shutil.which('nvidia-smi')
    if binary is None:
        candidates = (
            Path(os.environ.get('SystemRoot', 'C:/Windows')) / 'System32' / 'nvidia-smi.exe',
            Path(os.environ.get('ProgramFiles', 'C:/Program Files')) / 'NVIDIA Corporation' / 'NVSMI' / 'nvidia-smi.exe',
        )
        binary = next((str(path) for path in candidates if path.is_file()), None)
    if binary is None:
        raise GPUUnavailable('NVIDIA o driver non rilevati')
    try:
        rows = run([binary, '--query-gpu=memory.used,memory.free,memory.total',
                    '--format=csv,noheader,nounits'], timeout=15).splitlines()
    except (OSError, UnicodeError, subprocess.SubprocessError):
        raise GPUUnavailable('Driver NVIDIA non disponibile') from None
    if len(rows) != 1:
        raise GPUUnavailable('Serve una sola GPU NVIDIA rilevabile')
    try:
        used, free, total = map(int, rows[0].split(','))
        if total <= 0 or not (0 <= used <= total and 0 <= free <= total):
            raise ValueError
    except ValueError:
        raise GPUUnavailable('Memoria NVIDIA non rilevabile') from None
    required = (model_size + MIB - 1) // MIB + GPU_HEADROOM_MIB
    if free < required:
        raise GPUUnavailable(f'VRAM NVIDIA insufficiente: {free} MiB liberi, stima minima {required} MiB')


def available_ram_mib():
    class MemoryStatus(ctypes.Structure):
        _fields_ = [('length', wintypes.DWORD), ('load', wintypes.DWORD)] + [
            (name, ctypes.c_uint64) for name in (
                'total_phys', 'avail_phys', 'total_page_file', 'avail_page_file',
                'total_virtual', 'avail_virtual', 'avail_extended_virtual',
            )
        ]

    status = MemoryStatus()
    status.length = ctypes.sizeof(status)
    if not ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(status)):
        raise RuntimeError('Memoria RAM disponibile non rilevabile')
    return status.avail_phys // MIB


def admit_cpu(model_size):
    free = available_ram_mib()
    required = (model_size + MIB - 1) // MIB + CPU_HEADROOM_MIB
    if free < required:
        raise RuntimeError(f'RAM insufficiente per Bonsai: {free} MiB liberi, stima minima {required} MiB. '
                           'Libera memoria e riprova.')
    return free


def validate_mode(mode):
    if mode not in MODES:
        raise ValueError('Modalità Bonsai non valida')
    return mode
