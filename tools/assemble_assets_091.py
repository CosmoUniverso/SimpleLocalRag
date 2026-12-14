"""Assemble Windows candidate assets from the pinned CUDA and CPU runtimes."""
import argparse
import hashlib
import shutil
import tempfile
import zipfile
from pathlib import Path

from src.bonsai_cpu_pin_091 import ARCHIVE_SHA256, CPU_FILES
from src.owned_bonsai_0287 import verify_runtime
from tools.assemble_assets_090 import assemble

QT_VIRTUAL_KEYBOARD = (
    '_internal/PySide6/plugins/platforminputcontexts/qtvirtualkeyboardplugin.dll',
    '_internal/PySide6/Qt6VirtualKeyboard.dll',
)


def stage_cpu(archive, target):
    archive, target = Path(archive), Path(target)
    if target.exists():
        raise FileExistsError('CPU runtime already staged')
    with archive.open('rb') as source:
        if hashlib.file_digest(source, 'sha256').hexdigest() != ARCHIVE_SHA256:
            raise ValueError('PrismML CPU archive differs from official SHA-256')
        source.seek(0)
        target.parent.mkdir(parents=True, exist_ok=True)
        with tempfile.TemporaryDirectory(dir=target.parent) as tmp, zipfile.ZipFile(source) as bundle:
            stage = Path(tmp) / 'cpu'
            stage.mkdir()
            for name in CPU_FILES:
                info = bundle.getinfo(name)
                if info.file_size != CPU_FILES[name][0]:
                    raise ValueError(f'Unexpected runtime file size: {name}')
                with bundle.open(info) as inp, (stage / name).open('xb') as out:
                    shutil.copyfileobj(inp, out)
            verify_runtime(stage, 'cpu')
            stage.rename(target)


def assemble_candidate(base, portable, e5, cpu_archive):
    portable = Path(portable)
    if not portable.is_dir() or (portable / 'models').exists():
        raise ValueError('Expected a new portable build without a models tree')
    with tempfile.TemporaryDirectory(dir=portable) as temp:
        staging = Path(temp)
        stage_cpu(cpu_archive, staging / 'models' / 'bonsai' / 'bin' / 'cpu')
        assemble(base, staging, e5)
        for name in QT_VIRTUAL_KEYBOARD:
            (portable / name).unlink(missing_ok=True)
        if any('virtualkeyboard' in p.name.casefold() for p in (portable/'_internal'/'PySide6').rglob('*')):
            raise ValueError('Unexpected Qt Virtual Keyboard component in candidate')
        (staging / 'models').rename(portable / 'models')


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    for option in ('base', 'portable', 'e5', 'cpu-archive'):
        parser.add_argument(f'--{option}', required=True)
    options = parser.parse_args()
    assemble_candidate(options.base, options.portable, options.e5, options.cpu_archive)
