"""Strict local file URI decoding, without importing networking libraries.

Canonical source links originate from pathlib.Path.as_uri(). Rejects anything
else, including UNC hosts and remote schemes. Final canonical equality is
checked after filesystem authorization by the RAG core.
"""
from __future__ import annotations

import os
import re
from pathlib import Path


def _percent_decode_utf8(encoded: str) -> str:
    data = bytearray()
    i = 0
    while i < len(encoded):
        c = encoded[i]
        if c == '%':
            part = encoded[i + 1:i + 3]
            if len(part) != 2 or not re.fullmatch('[0-9a-fA-F]{2}', part):
                raise ValueError('Codifica URI locale non valida')
            data.append(int(part, 16))
            i += 3
        else:
            if ord(c) > 127:
                raise ValueError('URI locale non canonico')
            data.append(ord(c))
            i += 1
    return data.decode('utf-8', errors='strict')


def parse_indexed_file_uri(uri: str):
    """Return (absolute Path, optional #page=N fragment), not openable yet."""
    if not isinstance(uri, str) or len(uri) > 8192 or not uri.startswith('file:///'):
        raise ValueError('Sono consentiti soltanto URI file locali')
    if '?' in uri or '\x00' in uri:
        raise ValueError('Parametri URI non ammessi')
    bare, _, fragment = uri.partition('#')
    if fragment and not re.fullmatch(r'page=[1-9][0-9]*', fragment):
        raise ValueError('Riferimento di pagina non valido')
    encoded_path = bare[len('file://'):]
    path_string = _percent_decode_utf8(encoded_path)
    if not path_string.startswith('/') or '\x00' in path_string:
        raise ValueError('Percorso locale non valido')
    if os.name == 'nt':
        if not re.match(r'^/[a-zA-Z]:/', path_string):
            raise ValueError('Percorso Windows non locale o non canonico')
        path = Path(path_string[1:].replace('/', '\\'))
    else:
        path = Path(path_string)
    return path.resolve(strict=True), fragment
