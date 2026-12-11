"""Offline semantic package check before opening a user workspace.
Uses a fixed public synthetic string and the explicitly bundled local E5.
No database, model download, or access to a user's document folder.
"""
from pathlib import Path
import math
from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend


def check(root, backend=None):
    backend=backend if backend is not None else LocalSentenceEmbeddingBackend(Path(root)/'models'/'embedding',
        'multilingual-e5-small', device='cpu', batch_size=2,
        query_prefix='query: ', document_prefix='passage: ')
    q=backend.embed_query('Quale colore ha il cielo?')
    docs=backend.embed_documents(['Il cielo è blu.', 'Una scheda di prova.'])
    if len(docs)!=2 or any(len(v)!=384 or not all(math.isfinite(x) for x in v)
                            or not .98 <= sum(x*x for x in v) <= 1.02
                            for v in [q,*docs]):
        raise RuntimeError('Smoke E5: dimensioni o normalizzazione non valide')
    return True


def main(root):
    try:
        check(root)
    except Exception:
        # Do not log paths, external library diagnostics or source content.
        return 2
    return 0


if __name__=='__main__':
    raise SystemExit(main(Path(__file__).resolve().parent.parent))
