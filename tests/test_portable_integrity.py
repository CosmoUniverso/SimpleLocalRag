import hashlib
import tempfile
import unittest
from pathlib import Path

from src.file_manifest import generate_manifest
from src.portable_integrity import (
    PORTABLE_MANIFEST_NAME,
    PORTABLE_MUTABLE_NAMES,
    PortableIntegrityError,
    verify_portable_integrity,
)


class PortableIntegrityTests(unittest.TestCase):
    def setUp(self):
        self.tmp = tempfile.TemporaryDirectory()
        self.root = Path(self.tmp.name)

    def tearDown(self):
        self.tmp.cleanup()

    def _seal(self):
        generate_manifest(
            self.root,
            PORTABLE_MANIFEST_NAME,
            exclude_names=PORTABLE_MUTABLE_NAMES,
        )

    def test_valid_sealed_file_passes(self):
        (self.root / "app.bin").write_bytes(b"app")
        self._seal()
        verify_portable_integrity(self.root)

    def test_tampered_sealed_file_fails(self):
        (self.root / "app.bin").write_bytes(b"app")
        self._seal()
        (self.root / "app.bin").write_bytes(b"tampered")
        with self.assertRaises(PortableIntegrityError):
            verify_portable_integrity(self.root)

    def test_missing_manifest_fails(self):
        with self.assertRaises(PortableIntegrityError):
            verify_portable_integrity(self.root)

    def test_mutable_settings_can_change(self):
        (self.root / "app.bin").write_bytes(b"app")
        (self.root / "settings.json").write_text("{}", encoding="utf-8")
        self._seal()
        manifest = (self.root / PORTABLE_MANIFEST_NAME).read_text(encoding="utf-8")
        self.assertNotIn("settings.json", manifest)
        (self.root / "settings.json").write_text('{"changed":true}', encoding="utf-8")
        verify_portable_integrity(self.root)

    def test_unlisted_root_dll_is_rejected(self):
        (self.root / "app.bin").write_bytes(b"app")
        self._seal()
        (self.root / "evil.dll").write_bytes(b"x")
        with self.assertRaises(PortableIntegrityError):
            verify_portable_integrity(self.root)

    def test_new_model_is_allowed_in_mutable_model_area(self):
        (self.root / "app.bin").write_bytes(b"app")
        self._seal()
        model_dir = self.root / "models" / "generation"
        model_dir.mkdir(parents=True)
        (model_dir / "user.gguf").write_bytes(b"model")
        verify_portable_integrity(self.root)

    def test_new_user_document_does_not_break_runtime_verification(self):
        (self.root / "app.bin").write_bytes(b"app")
        self._seal()
        docs = self.root / "pdf_docs"
        docs.mkdir()
        (docs / "private.txt").write_text("private", encoding="utf-8")
        verify_portable_integrity(self.root)


if __name__ == "__main__":
    unittest.main()
