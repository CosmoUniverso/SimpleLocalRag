#!/usr/bin/env python3
"""Provision, verify and evaluate one pinned multilingual E5 embedding model.

Offline-only local verification; no download code is present.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import math
import os
import shutil
import sys
import tempfile
from pathlib import Path

PROJECT_ROOT = Path(__file__).resolve().parents[1]
if str(PROJECT_ROOT) not in sys.path:
    sys.path.insert(0, str(PROJECT_ROOT))

from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
from src.settings_loader import save_settings_bulk
from src.vector_store import cosine_similarity
from src.rag_engine import normalize

MODEL_REPO = "intfloat/multilingual-e5-small"
MODEL_REVISION = "0a68dcd3dad5b4962a78daa930087728292b241d"
MODEL_NAME = "multilingual-e5-small"
MANIFEST_FILE = "slr-model-manifest.json"
EXPECTED_DIM = 384
PREFIX_QUERY = "query: "
PREFIX_PASSAGE = "passage: "
ALLOWED_FILES = [
    "README.md", "config.json", "modules.json", "1_Pooling/config.json",
    "sentence_bert_config.json", "model.safetensors", "tokenizer.json",
    "tokenizer_config.json", "special_tokens_map.json", "sentencepiece.bpe.model",
]

# Synthetic, public examples.  Descriptions are deliberately paraphrased;
# their performance cannot be assumed without running a real model.
CASES = [
    ("La condotta idrica ha subito una rottura e il seminterrato è allagato.",
     "Cerco qualcosa sulle infiltrazioni di acqua nei locali sotterranei."),
    ("Il sistema effettua copie dei dati ogni notte su un supporto separato.",
     "Dov'era spiegata la procedura automatica di salvataggio di sicurezza?"),
    ("È stata sostituita la batteria di alimentazione a seguito di un guasto.",
     "Si parlava del cambio dell'accumulatore elettrico difettoso."),
    ("Il reparto posticiperà la consegna dei materiali di due settimane.",
     "Ricordo un ritardo nella fornitura delle merci ordinate."),
    ("I dipendenti devono aggiornare le credenziali per accedere alla rete interna.",
     "C'era un obbligo di cambiare password per entrare nella intranet."),
    ("L'impianto fotovoltaico sul tetto copre parte del fabbisogno energetico.",
     "Dove spiegava che i pannelli solari generano elettricità?"),
    ("I sensori termici hanno segnalato un surriscaldamento del quadro elettrico.",
     "Cerca l'allarme per temperatura eccessiva nei circuiti."),
    ("Il magazzino registra automaticamente l'ingresso e l'uscita delle confezioni.",
     "Un programma controllava i movimenti delle scorte in deposito."),
    ("Il procedimento richiede il consenso scritto del proprietario prima dei lavori.",
     "È necessaria un'autorizzazione formale per avviare gli interventi?"),
    ("Il gruppo ha cambiato percorso a causa di una frana sulla strada.",
     "Ricordo la deviazione dell'itinerario dovuta a un cedimento del terreno."),
]


def sha256(path):
    digest = hashlib.sha256()
    with Path(path).open("rb") as handle:
        for block in iter(lambda: handle.read(4 * 1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def model_directory(root):
    return Path(root).resolve() / "models" / "embedding" / MODEL_NAME


def validate_tree(folder):
    folder = Path(folder)
    if not folder.is_dir() or folder.is_symlink():
        raise ValueError("Cartella E5 mancante o non sicura")
    for name in ("config.json", "modules.json", "model.safetensors"):
        if not (folder / name).is_file():
            raise ValueError("File necessario mancante: " + name)
    if not ((folder / "tokenizer.json").is_file() or (folder / "sentencepiece.bpe.model").is_file()):
        raise ValueError("Tokenizer E5 mancante")
    if (folder / "model.safetensors").stat().st_size < 1024 * 1024:
        raise ValueError("Pesi modello incompleti: model.safetensors troppo piccolo")
    # Reject unreviewed code and pickle, including nested files.
    forbidden = {".py", ".bin", ".pt", ".pkl", ".pickle", ".ckpt"}
    for path in folder.rglob("*"):
        if path.is_symlink():
            raise ValueError("Symlink vietato nel modello E5")
        if path.is_file() and path.suffix.lower() in forbidden:
            raise ValueError("File non autorizzato nel modello E5")
    LocalSentenceEmbeddingBackend(folder.parent, folder.name)._resolve()
    return True


def create_manifest(folder):
    validate_tree(folder)
    files = {}
    for path in sorted(folder.rglob("*")):
        if path.is_file() and path.name != MANIFEST_FILE and ".cache" not in path.parts:
            relative = path.relative_to(folder).as_posix()
            files[relative] = {"size": path.stat().st_size, "sha256": sha256(path)}
    return {"schema": 1, "repository": MODEL_REPO, "revision": MODEL_REVISION,
            "license": "MIT (Hugging Face model card)", "embedding_dimensions": EXPECTED_DIM,
            "files": files}


def verify_manifest(folder):
    validate_tree(folder)
    path = Path(folder) / MANIFEST_FILE
    if not path.is_file():
        raise ValueError("Manifest del modello mancante: trasferisci localmente il modello oppure usa seal")
    data = json.loads(path.read_text(encoding="utf-8"))
    if (data.get("schema") != 1 or data.get("repository") != MODEL_REPO
            or data.get("revision") != MODEL_REVISION
            or not isinstance(data.get("files"), dict)):
        raise ValueError("Manifest modello incompatibile")
    expected = set(data["files"])
    actual = {p.relative_to(folder).as_posix() for p in Path(folder).rglob("*")
              if p.is_file() and p.name != MANIFEST_FILE and ".cache" not in p.parts}
    if actual != expected:
        raise ValueError("File modello aggiunti o mancanti rispetto al manifest")
    for name, item in data["files"].items():
        candidate = Path(folder) / name
        if (Path(name).is_absolute() or ".." in Path(name).parts
                or candidate.stat().st_size != item["size"]
                or sha256(candidate) != item["sha256"]):
            raise ValueError("Hash o dimensione non valida per file modello: " + name)
    return len(expected)


def backend_for(folder):
    folder = Path(folder)
    return LocalSentenceEmbeddingBackend(folder.parent, folder.name,
                                        batch_size=8,
                                        query_prefix=PREFIX_QUERY,
                                        document_prefix=PREFIX_PASSAGE)


def neural_smoke(folder, backend=None):
    backend = backend if backend is not None else backend_for(folder)
    docs = backend.embed_documents(["L'acqua ha danneggiato il tetto.",
                                   "Il disco archivia una copia dei dati."])
    qry = backend.embed_query("Copie di sicurezza delle informazioni")
    vectors = [*docs, qry]
    for vec in vectors:
        if len(vec) != EXPECTED_DIM or not all(math.isfinite(x) for x in vec):
            raise ValueError("Vettore E5 invalido: dimensione o valori")
        norm = math.sqrt(sum(x * x for x in vec))
        if abs(norm - 1) > 0.02:
            raise ValueError("Vettore E5 non normalizzato")
    return {"dimensions": EXPECTED_DIM, "normalized": True}


def benchmark(folder, backend=None):
    backend = backend if backend is not None else backend_for(folder)
    documents = [row[0] for row in CASES]
    queries = [row[1] for row in CASES]
    vectors = backend.embed_documents(documents)
    # embedding queries separately, matching actual RAG pipeline.
    ranks, summaries = [], []
    zero_lexical_overlap = 0
    for i, query in enumerate(queries):
        query_vector = backend.embed_query(query)
        ranked = sorted(range(len(documents)),
                        key=lambda idx: (-cosine_similarity(query_vector, vectors[idx]), idx))
        rank = ranked.index(i) + 1
        if not (set(normalize(documents[i])) & set(normalize(query))):
            zero_lexical_overlap += 1
        ranks.append(rank)
        summaries.append({"case": i + 1, "rank": rank,
                          "top_score": round(cosine_similarity(query_vector, vectors[ranked[0]]), 4),
                          "target_score": round(cosine_similarity(query_vector, vectors[i]), 4)})
    return {"queries": len(ranks), "zero_lexical_overlap": zero_lexical_overlap, "recall_at_1": sum(r == 1 for r in ranks) / len(ranks),
            "recall_at_3": sum(r <= 3 for r in ranks) / len(ranks),
            "mrr": sum(1 / r for r in ranks) / len(ranks), "details": summaries,
            "note": "Test italiano sintetico: non certifica la precisione su documenti reali"}


def set_configuration(root, *, smoke_verified=False):
    folder = model_directory(root)
    verify_manifest(folder)
    if not smoke_verified:
        neural_smoke(folder)
    settings_file = Path(root) / "settings.json"
    save_settings_bulk(settings_file, {
        "embedding_backend": "sentence_transformers",
        "embedding_model": MODEL_NAME,
        "embedding_query_prefix": PREFIX_QUERY,
        "embedding_document_prefix": PREFIX_PASSAGE,
        "embedding_batch_size": 8,
    })
    return settings_file



def main(argv=None):
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("operation", choices=["verify", "benchmark", "configure", "seal"])
    parser.add_argument("--root", type=Path, default=PROJECT_ROOT)
    parser.add_argument("--json", action="store_true")
    opts = parser.parse_args(argv)
    root = opts.root.resolve()
    folder = model_directory(root)
    try:
        if opts.operation == "seal":
            # For manually-provisioned exact files; provenance cannot be inferred
            # from hashes created locally. Never call this a verified HF download.
            if (folder / MANIFEST_FILE).exists():
                raise FileExistsError("Manifest presente: non sovrascrivo")
            record = create_manifest(folder)
            record["provenance"] = "MANUAL_FILES_NOT_AUTHENTICATED"
            (folder / MANIFEST_FILE).write_text(json.dumps(record, indent=2) + "\n", encoding="utf-8")
        files = verify_manifest(folder)
        result = {"model": MODEL_REPO, "revision": MODEL_REVISION,
                  "files_verified": files, "path": str(folder)}
        if opts.operation in ("benchmark", "configure"):
            embedding = backend_for(folder)  # Reuse one loaded 471 MB model across all tests.
            result["smoke"] = neural_smoke(folder, embedding)
            result["benchmark"] = benchmark(folder, embedding)
        if opts.operation in ("configure",):
            result["configuration"] = str(set_configuration(root, smoke_verified=True))
        if opts.json:
            print(json.dumps(result, indent=2, ensure_ascii=False))
        else:
            print("E5 MODELLO: file verificati=", files)
            if "smoke" in result:
                print("E5 SMOKE: dimensioni=384, finiti e normalizzati: PASS")
                score = result["benchmark"]
                print(f"E5 BENCHMARK: Recall@1={score['recall_at_1']:.2%}, Recall@3={score['recall_at_3']:.2%}, MRR={score['mrr']:.3f}")
                print(f"E5 BENCHMARK: coppie senza parole lessicali in comune={score['zero_lexical_overlap']}/{score['queries']}")
                print("E5 BENCHMARK: misure su 10 paraphrasi sintetiche, non una garanzia su documenti reali")
            if "configuration" in result:
                print("E5 CONFIGURAZIONE: salvata; riavvia SimpleLocalRAG")
        return 0
    except (OSError, RuntimeError, ValueError, ImportError, TypeError) as exc:
        print("E5 ERROR:", type(exc).__name__, str(exc)[:350], file=sys.stderr)
        return 1


if __name__ == "__main__":
    raise SystemExit(main())
