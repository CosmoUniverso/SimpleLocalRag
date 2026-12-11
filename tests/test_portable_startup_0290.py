import tempfile
import unittest
from pathlib import Path
from unittest.mock import patch
from src.file_manifest import generate_manifest
from src.portable_integrity import (PUBLIC_REQUIRED, RECEIPT, PORTABLE_MANIFEST_NAME,
    PortableIntegrityError, verify_public_startup, verify_portable_integrity)


class StartupIntegrityTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)
        for name in PUBLIC_REQUIRED:
            if name == PORTABLE_MANIFEST_NAME: continue
            path = self.root / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(b'original')
        self.seal()

    def seal(self):
        generate_manifest(self.root, PORTABLE_MANIFEST_NAME)

    def test_first_scan_then_no_full_scan(self):
        self.assertEqual(verify_public_startup(self.root), 'full_initial')
        self.assertTrue((self.root / RECEIPT).is_file())
        with patch('src.portable_integrity.verify_portable_integrity') as full:
            self.assertEqual(verify_public_startup(self.root), 'presence_only')
            full.assert_not_called()

    def test_initial_tamper_fails_and_no_receipt(self):
        (self.root / 'SimpleLocalRAG.exe').write_bytes(b'altered')
        with self.assertRaises(PortableIntegrityError): verify_public_startup(self.root)
        self.assertFalse((self.root / RECEIPT).exists())

    def test_missing_essential_still_fails(self):
        verify_public_startup(self.root)
        (self.root / 'bridge/SLR-Provision.exe').unlink()
        with self.assertRaises(PortableIntegrityError): verify_public_startup(self.root)

    def test_manual_scan_detects_later_change(self):
        verify_public_startup(self.root)
        (self.root / 'SimpleLocalRAG.exe').write_bytes(b'altered')
        self.assertEqual(verify_public_startup(self.root), 'presence_only')
        with self.assertRaises(PortableIntegrityError): verify_portable_integrity(self.root)

    def test_missing_receipt_rechecks(self):
        verify_public_startup(self.root)
        (self.root / RECEIPT).unlink()
        self.assertEqual(verify_public_startup(self.root), 'full_initial')

    def test_changed_manifest_rechecks(self):
        verify_public_startup(self.root)
        (self.root / PORTABLE_MANIFEST_NAME).write_text('bad', encoding='utf-8')
        with self.assertRaises(PortableIntegrityError): verify_public_startup(self.root)

    def test_invalid_receipt_rechecks(self):
        verify_public_startup(self.root)
        (self.root / RECEIPT).write_bytes(b'\xff')
        self.assertEqual(verify_public_startup(self.root), 'full_initial')

    def test_unwritable_receipt_does_not_skip(self):
        with patch('src.portable_integrity.os.replace', side_effect=PermissionError):
            self.assertEqual(verify_public_startup(self.root), 'full_initial')
        self.assertFalse((self.root / RECEIPT).exists())
        self.assertEqual(verify_public_startup(self.root), 'full_initial')

if __name__ == '__main__': unittest.main()
