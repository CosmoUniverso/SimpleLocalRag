"""Opt-in local demo setup. No downloads, no password persistence, no DB writes."""
from pathlib import Path
import importlib.util
import shutil
import sys
import tempfile

from src.local_sentence_embeddings import LocalSentenceEmbeddingBackend
from src.settings_loader import load_settings, save_settings_bulk

E5 = 'multilingual-e5-small'
REQUIRED = ('config.json', 'model.safetensors', 'modules.json', 'tokenizer.json', '1_Pooling/config.json')


def validate_e5(path):
    path = Path(path)
    LocalSentenceEmbeddingBackend(path.parent, path.name)._resolve()
    if not all((path / name).is_file() and (path / name).stat().st_size > 0 for name in REQUIRED):
        raise ValueError('E5 incompleto: mancano pesi, tokenizer o configurazione')


def ensure_e5(root, downloads):
    target = root / 'models' / 'embedding' / E5
    if target.exists() or target.is_symlink():
        validate_e5(target)
        return target, False
    candidates = [downloads / name / 'models' / 'embedding' / E5 for name in (
        'SimpleLocalRag_v0.19.8-test1', 'SimpleLocalRAG_0226', 'SimpleLocalRAG_0225',
        'SimpleLocalRAG_0224', 'SimpleLocalRAG_0223', 'SimpleLocalRAG_0222',
        'SimpleLocalRag_v0.20.0-test1')]
    for source in candidates:
        try:
            validate_e5(source)
        except (OSError, ValueError):
            continue
        target.parent.mkdir(parents=True, exist_ok=True)
        # Stage a full copy; never overwrite a configured existing model.
        with tempfile.TemporaryDirectory(prefix='.e5-', dir=target.parent) as temp:
            staged = Path(temp) / E5
            shutil.copytree(source, staged, symlinks=True)
            validate_e5(staged)
            staged.rename(target)
        return target, True
    raise FileNotFoundError('E5 locale non trovato nelle installazioni note; nessun download effettuato')


def setup(root, downloads):
    root = Path(root).resolve()
    demo = (root / 'demo_docs').resolve()
    if not all((demo / name).is_file() for name in ('01_progetto.txt','02_rete.txt','03_amministrazione.txt')):
        raise ValueError('Corpus demo assente')
    config = root / 'settings.json'
    current, warnings = load_settings(config)
    if warnings:
        raise ValueError('Configurazione esistente non valida: usare una nuova cartella di sviluppo')
    if current['database_encryption'] != 'sqlcipher':
        raise ValueError('Modalita Dev richiede SQLCipher; usare una nuova cartella')
    selected = root / 'selected_folder.txt'
    # Never repoint an existing private database to demo data.
    if (root / 'knowledge.db').exists() or (root / 'workspace_state.json').exists() or selected.exists():
        if (not current['remember_documents_folder'] or not selected.is_file() or
                Path(selected.read_text(encoding='utf-8').strip()).resolve() != demo):
            raise ValueError('Workspace gia esistente non identificato come demo; usare una nuova cartella')
    if importlib.util.find_spec('sentence_transformers') is None:
        raise RuntimeError('Sentence Transformers mancante nell’interprete scelto')
    model, copied = ensure_e5(root, Path(downloads))
    save_settings_bulk(config, {
        'database_encryption': 'sqlcipher', 'verify_runtime_manifest': True,
        'embedding_backend': 'sentence_transformers', 'embedding_model': E5,
        'embedding_query_prefix': 'query: ', 'embedding_document_prefix': 'passage: ',
        'embedding_batch_size': 4, 'remember_documents_folder': True,
        'inference_device': 'auto', 'top_k': 4, 'ranking_policy': 'neural_only',
        'vague_hybrid_enabled': False, 'redact_sensitive_data': True,
        'auto_discover_common_models': True, 'auto_discover_prism': True,
        'scan_installed_model_stores': True,
    })
    selected.write_text(str(demo), encoding='utf-8')
    print('DEV: E5 ' + ('copiato da installazione locale' if copied else 'gia presente'), flush=True)
    print('DEV: demo_docs, SQLCipher, ranking baseline, top_k=4 (10 candidati GUI) configurati', flush=True)


def choose_bonsai(controller):
    # Reuse the existing model catalogue, never guess a different model.
    def matches(entries):
        return [e for e in entries if all(
            token in e['label'].lower().replace('-', '').replace('_', '').replace(' ', '')
            for token in ('bonsai', '27b', 'ptq10'))]

    entries = matches(controller.get_model_entries())
    if not entries:
        # Known local installations not necessarily covered by the normal bounded catalogue.
        downloads = Path.home() / 'Downloads'
        name = 'Ternary-Bonsai-2-27B-PTQ1_0.gguf'
        known = [downloads / 'CosmoAgent_V0.1.3_Completo_Corretto' / 'OpenClaw_V01' /
                 'downloaded_models' / 'huggingface' / 'prism-ml__Ternary-Bonsai-2-27B-gguf' / name,
                 Path('C:/AI/Bonsai2') / name, Path('C:/AI/Bonsai2/models') / name]
        for version in ('SimpleLocalRAG_0226', 'SimpleLocalRAG_0225', 'SimpleLocalRAG_0224',
                        'SimpleLocalRAG_0223', 'SimpleLocalRAG_0222', 'SimpleLocalRag_v0.19.8-test1'):
            previous, warnings = load_settings(downloads / version / 'settings.json')
            if not warnings:
                known.extend(Path(p) for p in previous['generation_model_files']
                             if Path(p).name.casefold() == name.casefold())
        for candidate in dict.fromkeys(known):
            if candidate.is_file():
                controller.add_model_file(candidate)
                entries = matches(controller.get_model_entries())
                if entries:
                    break
    if not entries:
        raise RuntimeError('Bonsai 2 27B PTQ1_0 non trovato nel catalogo locale')
    selected = controller.get_selected_model()
    entry = next((e for e in entries if e['id'] == selected), None)
    if entry is None:
        entry = sorted(entries, key=lambda e: (e['label'], e['id']))[0]
    controller.set_model(entry['id'])
    blocker = controller.generation_blocker()
    if blocker:
        raise RuntimeError('Bonsai selezionato ma runtime non disponibile: ' + blocker)
    print('DEV: ' + entry['label'] + ' / ' + controller.selected_runtime_name(), flush=True)


if __name__ == '__main__':
    try:
        setup(Path(__file__).resolve().parents[1], Path.home() / 'Downloads')
    except (OSError, ValueError, RuntimeError) as exc:
        print('DEV SETUP: FAIL — ' + str(exc), file=sys.stderr, flush=True)
        raise SystemExit(2)
