import tempfile
import unittest
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch
from src.lazy_bonsai_0289 import LazyBonsaiBackend
from src.streaming_process import GenerationCancelled
from src.rc_bonsai_pin_0287 import PIN


class Startup(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        self.real = Mock(ready=True, last_device='GPU')
        self.factory = Mock(return_value=self.real)
        self.lazy = LazyBonsaiBackend(self.temp.name, factory=self.factory)
        self.real.list_models.return_value = [str(self.lazy.model_path)]
        self.real.generate_stream.return_value = 'validated path'
        self.addCleanup(self.lazy.close)

    def test_catalog_does_not_start_runtime(self):
        self.assertEqual(self.lazy.list_models(), [str(self.lazy.model_path)])
        self.assertFalse(self.lazy.ready)
        self.assertIsNotNone(self.lazy.generation_blocker())
        self.factory.assert_not_called()

    def test_single_initialization_and_forwarding(self):
        ev = Event()
        self.assertEqual(self.lazy.generate_stream('a', str(self.lazy.model_path), cancel_event=ev), 'validated path')
        self.assertEqual(self.lazy.generate('b'), 'validated path')
        self.factory.assert_called_once()
        self.real.generate_stream.assert_any_call('a', str(self.lazy.model_path), cancel_event=ev)
        self.assertTrue(self.lazy.ready)
        self.assertEqual(self.lazy.context_size, 16384)
        self.assertEqual(self.lazy.max_tokens, 1024)

    def test_cancel_before_initialization(self):
        ev = Event(); ev.set()
        with self.assertRaises(GenerationCancelled):
            self.lazy.generate_stream('a', cancel_event=ev)
        self.factory.assert_not_called()

    def test_wrong_model_rejected_before_start(self):
        with self.assertRaises(RuntimeError): self.lazy.generate('a', 'wrong.gguf')
        self.factory.assert_not_called()

    def test_factory_failure_never_generates(self):
        self.factory.side_effect = RuntimeError('invalid hash')
        with self.assertRaises(RuntimeError): self.lazy.generate('a')
        self.real.generate_stream.assert_not_called()
        self.assertFalse(self.lazy.ready)

    def test_mismatch_closes_backend(self):
        self.real.list_models.return_value = ['wrong.gguf']
        with self.assertRaises(RuntimeError): self.lazy.generate('a')
        self.real.close.assert_called_once()
        self.real.generate_stream.assert_not_called()

    def test_close_without_use_does_not_start(self):
        self.lazy.close(); self.factory.assert_not_called()
        with self.assertRaises(RuntimeError): self.lazy.generate('a')

    def test_close_after_use(self):
        self.lazy.generate('a'); self.lazy.close(); self.lazy.close()
        self.real.close.assert_called_once()

    def test_catalog_size_is_not_integrity_bypass(self):
        self.lazy.model_path.parent.mkdir(parents=True)
        self.lazy.model_path.write_bytes(b'fake')
        with patch.dict(PIN['model'], {'size': 4}):
            self.assertIsNone(self.lazy.generation_blocker())
            self.factory.side_effect = RuntimeError('SHA mismatch')
            with self.assertRaises(RuntimeError): self.lazy.generate('a')
        self.real.generate_stream.assert_not_called()

if __name__ == '__main__': unittest.main()
