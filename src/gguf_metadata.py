"""Bounded, little-endian GGUF v2/v3 metadata reader for GPU planning.

Never reads tensor data, never loads model weights. Unknown formats fail closed.
"""
import struct
from pathlib import Path

_FIXED = {0:1, 1:1, 2:2, 3:2, 4:4, 5:4, 6:4, 7:1, 10:8, 11:8, 12:8}


def block_count(path: Path) -> int | None:
    try:
        with Path(path).open('rb') as f:
            end = min(Path(path).stat().st_size, 64 * 1024 * 1024)
            def read(n):
                if n < 0 or f.tell()+n > end: raise ValueError('metadata bounds')
                b = f.read(n)
                if len(b) != n: raise ValueError('truncated metadata')
                return b
            def num(fmt): return struct.unpack('<'+fmt, read(struct.calcsize('<'+fmt)))[0]
            def skip(n):
                if n < 0 or f.tell()+n > end: raise ValueError('metadata bounds')
                f.seek(n, 1)
            def string(keep=False):
                n = num('Q')
                if keep:
                    if n > 4096: raise ValueError('key too long')
                    return read(n).decode('utf-8')
                skip(n)
            if read(4) != b'GGUF' or num('I') not in (2,3): return None
            num('Q')  # tensor count
            count = num('Q')
            if count > 10000: return None
            architecture = None
            candidates = {}
            for _ in range(count):
                key = string(True)
                typ = num('I')
                if key == 'general.architecture' and typ == 8:
                    architecture = string(True)
                elif key.endswith('.block_count') and typ == 4:
                    n = num('I')
                    candidates[key] = n if 1 <= n <= 1024 else None
                elif typ in _FIXED: skip(_FIXED[typ])
                elif typ == 8: string()
                elif typ == 9:
                    subtype, n = num('I'), num('Q')
                    if subtype in _FIXED: skip(n * _FIXED[subtype])
                    elif subtype == 8 and n <= 300000:
                        for _ in range(n): string()
                    else: return None
                else: return None
                if architecture and architecture + '.block_count' in candidates:
                    return candidates[architecture + '.block_count']
    except (OSError, ValueError, UnicodeError, struct.error):
        return None
    return None
