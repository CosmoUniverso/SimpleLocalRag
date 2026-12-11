"""Optional BGE-M3 dense retriever, fully offline at application runtime.

The model is provisioned explicitly by setup_bge_m3_0197.py, and each file is
hashed in an integrity manifest. The manifest is NOT a publisher signature.
BGE-M3 uses independent vectors; never compare its cosine scores with E5's.
"""
from __future__ import annotations

import hashlib
import json
from pathlib import Path

from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend

REPOSITORY = 'BAAI/bge-m3'
REVISION = '694b61558aea4ae2512ed8d0e189d5cf8adc2259'
MODEL_NAME = 'bge-m3'
MANIFEST = 'slr-bge-m3-manifest.json'
FILES = frozenset({
    'README.md', 'config.json', 'config_sentence_transformers.json',
    'modules.json', 'sentence_bert_config.json', 'model.safetensors',
    '1_Pooling/config.json', 'sentencepiece.bpe.model',
    'special_tokens_map.json', 'tokenizer.json', 'tokenizer_config.json',
})
DIMENSIONS = 1024


def model_directory(root):
    return Path(root).resolve()/'models'/'embedding'/MODEL_NAME


def digest(path):
    h = hashlib.sha256()
    with Path(path).open('rb') as stream:
        for buf in iter(lambda: stream.read(4*1024*1024), b''):
            h.update(buf)
    return h.hexdigest()


def validate_model(folder):
    folder = Path(folder)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError('Modello BGE-M3 non disponibile')
    actual = set()
    for path in folder.rglob('*'):
        if path.is_symlink():
            raise ValueError('Symlink non autorizzato nei pesi')
        if path.is_file() and path.name != MANIFEST:
            actual.add(path.relative_to(folder).as_posix())
    if actual != FILES:
        raise ValueError('File del modello BGE-M3 mancanti o inattesi')
    if (folder/'model.safetensors').stat().st_size < 100_000_000:
        raise ValueError('Pesi BGE-M3 incompleti')
    modules = json.loads((folder/'modules.json').read_text(encoding='utf-8'))
    if not isinstance(modules, list) or any(
            not isinstance(item, dict) or item.get('type') not in {
                'sentence_transformers.models.Transformer',
                'sentence_transformers.models.Pooling',
                'sentence_transformers.models.Normalize',
            } for item in modules):
        raise ValueError('Moduli Sentence Transformers non autorizzati')
    LocalSentenceEmbeddingBackend(folder.parent, folder.name)._resolve()


def build_manifest(folder):
    validate_model(folder)
    folder = Path(folder)
    return {'schema':1, 'repository':REPOSITORY, 'revision':REVISION,
            'dimensions': DIMENSIONS, 'integrity_only': True,
            'files': {name: {'size': (folder/name).stat().st_size,
                             'sha256': digest(folder/name)} for name in sorted(FILES)}}


def verify_manifest(folder):
    validate_model(folder)
    path = Path(folder)/MANIFEST
    if not path.is_file() or path.is_symlink():
        raise ValueError('Manifest BGE-M3 assente')
    meta = json.loads(path.read_text(encoding='utf-8'))
    if (meta.get('schema') != 1 or meta.get('repository') != REPOSITORY
            or meta.get('revision') != REVISION or meta.get('dimensions') != DIMENSIONS
            or not isinstance(meta.get('files'), dict)
            or set(meta['files']) != FILES):
        raise ValueError('Versione/manifest BGE-M3 incompatibile')
    for name, info in meta['files'].items():
        if ((Path(folder)/name).stat().st_size != info.get('size') or
                digest(Path(folder)/name) != info.get('sha256')):
            raise ValueError('Hash BGE-M3 non valido: ' + name)
    return len(FILES)


def backend_for(folder):
    folder = Path(folder)
    return LocalSentenceEmbeddingBackend(folder.parent, folder.name,
                                        batch_size=4, query_prefix='', document_prefix='')


def discover_secondary_embeddings(app_root):
    folder = model_directory(app_root)
    if not folder.is_dir():
        return None
    try:
        verify_manifest(folder)
        return backend_for(folder)
    except (OSError, ValueError, TypeError, KeyError, json.JSONDecodeError):
        return None
