import hashlib
import io
import subprocess
import tempfile
import unittest
import zipfile
from pathlib import Path
from threading import Event
from unittest.mock import Mock, patch

from lab.local_api_0277 import LocalAPIError
from src import bonsai_hardware_091 as hardware
from src import owned_bonsai_0287 as owned
from src.lazy_bonsai_0289 import LazyBonsaiBackend
from src.rc_bonsai_pin_0287 import ARGS, PIN
from src.streaming_process import GenerationCancelled, GenerationTimedOut
from tools import assemble_assets_091 as packaging


class HardwareTests(unittest.TestCase):
    @patch.object(hardware.shutil, 'which', return_value='nvidia-smi')
    def test_gpu_probe_requires_one_gpu_and_original_vram_floor(self, _):
        for row in ('0,12000,12000', '10,7993,12288'):
            hardware.admit_gpu(PIN['model']['size'], run=Mock(return_value=row))
        for row in ('0,7992,12000', '0,4000,4000', '0,12000,12000\n0,12000,12000', 'N/A,N/A,N/A', ''):
            with self.subTest(row=row), self.assertRaises(hardware.GPUUnavailable):
                hardware.admit_gpu(PIN['model']['size'], run=Mock(return_value=row))
        failed = Mock(side_effect=subprocess.CalledProcessError(1, 'nvidia-smi'))
        with self.assertRaisesRegex(hardware.GPUUnavailable, 'Driver'):
            hardware.admit_gpu(PIN['model']['size'], run=failed)

    @patch.object(hardware.shutil, 'which', return_value=None)
    @patch.object(Path, 'is_file', return_value=False)
    def test_missing_nvidia_does_not_launch_a_command(self, *_):
        run = Mock()
        with self.assertRaises(hardware.GPUUnavailable):
            hardware.admit_gpu(PIN['model']['size'], run=run)
        run.assert_not_called()

    def test_available_ram_is_checked_before_launch(self):
        with patch.object(hardware, 'available_ram_mib', return_value=8000):
            with self.assertRaisesRegex(RuntimeError, 'RAM insufficiente'):
                hardware.admit_cpu(PIN['model']['size'])
        with patch.object(hardware, 'available_ram_mib', return_value=10000):
            self.assertEqual(hardware.admit_cpu(PIN['model']['size']), 10000)

    def test_flags_preserve_the_gpu_baseline_and_cpu_context(self):
        self.assertEqual(owned.server_command('exe', 'model', 'gpu'), ['exe', '-m', 'model', *ARGS])
        expected = list(ARGS)
        expected[expected.index('-ngl') + 1] = '0'
        self.assertEqual(owned.server_command('exe', 'model', 'cpu'),
                         ['exe', '-m', 'model', *expected, '--device', 'none'])


class RoutingTests(unittest.TestCase):
    def setUp(self):
        # Stub the Win32 name check without changing os.name globally (pathlib).
        os_stub = Mock()
        os_stub.name = 'nt'
        for name, value in {'os': os_stub, 'admit_common': Mock(),
                            'admit_gpu': Mock(), 'OwnedBonsaiBackend': Mock()}.items():
            patcher = patch.object(owned, name, value)
            patcher.start()
            self.addCleanup(patcher.stop)

    def route(self, mode):
        return owned.create_backend('/app', mode=mode, portable=True)

    def test_cpu_does_not_query_gpu(self):
        self.route('cpu')
        owned.admit_gpu.assert_not_called()
        self.assertEqual(owned.OwnedBonsaiBackend.call_args.kwargs['device'], 'cpu')
        self.assertEqual(owned.OwnedBonsaiBackend.call_args.args[0], Path('/app/models/bonsai'))

    def test_auto_prefers_eligible_gpu(self):
        self.route('auto')
        auto_args = owned.OwnedBonsaiBackend.call_args
        self.assertEqual(auto_args.kwargs['device'], 'gpu')
        self.route('gpu')
        self.assertEqual(owned.OwnedBonsaiBackend.call_args, auto_args)

    def test_auto_without_eligible_gpu_launches_cpu(self):
        owned.admit_gpu.side_effect = hardware.GPUUnavailable('VRAM insufficiente')
        backend = self.route('auto')
        self.assertEqual(owned.OwnedBonsaiBackend.call_args.kwargs['device'], 'cpu')
        self.assertEqual(backend.fallback_reason, 'VRAM insufficiente')

    def test_forced_gpu_reports_hardware_error_without_fallback(self):
        owned.admit_gpu.side_effect = hardware.GPUUnavailable('NVIDIA assente')
        with self.assertRaises(hardware.GPUUnavailable):
            self.route('gpu')
        owned.OwnedBonsaiBackend.assert_not_called()

    def test_classified_startup_failure_falls_back_once(self):
        owned.OwnedBonsaiBackend.side_effect = [hardware.GPUUnavailable('CUDA'), Mock()]
        self.route('auto')
        self.assertEqual([x.kwargs['device'] for x in owned.OwnedBonsaiBackend.call_args_list], ['gpu', 'cpu'])

    def test_integrity_ownership_api_errors_and_cancellation_propagate(self):
        for error in (RuntimeError('SHA-256'), LocalAPIError('owned_listener_changed'),
                      LocalAPIError('context_mismatch'), GenerationCancelled()):
            with self.subTest(error=type(error).__name__):
                owned.OwnedBonsaiBackend.reset_mock()
                owned.OwnedBonsaiBackend.side_effect = error
                with self.assertRaises(type(error)):
                    self.route('auto')
                owned.OwnedBonsaiBackend.assert_called_once()

    def test_foreign_process_prevents_both_launches(self):
        owned.admit_common.side_effect = RuntimeError('porta occupata')
        with self.assertRaisesRegex(RuntimeError, 'porta occupata'):
            self.route('auto')
        owned.OwnedBonsaiBackend.assert_not_called()
        owned.admit_gpu.assert_not_called()


class StartupAndAssetsTests(unittest.TestCase):
    def test_ports_are_queried_together_and_rechecked_after_verification(self):
        order = []

        def verify(*args, **kwargs):
            order.append('hash')
            return Path('llama-server.exe'), Path('model')

        def snapshot(ports):
            self.assertEqual(ports, {owned.PORT, 8080})
            order.append('ports')
            return {(8080, 7, '::')} if len(order) > 1 else set()

        os_stub = Mock()
        os_stub.name = 'nt'
        with patch.object(owned, 'os', os_stub), \
                patch.object(owned, '_powershell', return_value='') as powershell, \
                patch.object(owned, 'listener_snapshot', side_effect=snapshot), \
                patch.object(owned, 'verify_assets', side_effect=verify), \
                patch.object(owned, 'admit_gpu'), patch.object(owned.subprocess, 'Popen') as launch:
            with self.assertRaisesRegex(RuntimeError, 'porta occupata'):
                owned.create_backend('/app', mode='auto', portable=True)
            self.assertEqual(order, ['ports', 'hash', 'ports'])
            self.assertEqual(powershell.call_count, 2)
            launch.assert_not_called()

    def test_cuda_detection_ignores_generic_model_failures(self):
        diagnostic = owned.StartupDiagnostics(io.BytesIO(b'invalid tensor: failed to allocate\n'))
        self.assertFalse(diagnostic.hardware_failure())
        diagnostic = owned.StartupDiagnostics(io.BytesIO(b'ggml_cuda_init: failed to initialize CUDA: no CUDA-capable device\n'))
        self.assertTrue(diagnostic.hardware_failure())

    def test_foreign_listener_is_rejected_even_with_cuda_signal(self):
        backend = object.__new__(owned.OwnedBonsaiBackend)
        backend._startup_cancel = Event()
        backend.process = Mock(pid=42)
        with patch.object(owned, 'listeners', return_value={(43, '127.0.0.1')}):
            with self.assertRaisesRegex(LocalAPIError, 'owned_listener_changed'):
                backend._wait_ready(1, Mock())
        backend.process.terminate.assert_not_called()

    def test_cancellation_during_startup_terminates_only_the_owned_child(self):
        cancel = Event()
        fake_os = Mock(spec=['name', 'environ', 'pathsep'])
        fake_os.name, fake_os.environ, fake_os.pathsep = 'nt', {'SystemRoot': 'C:/Windows'}, ';'
        with tempfile.TemporaryDirectory() as tmp:
            model = Path(tmp) / 'model'
            model.write_bytes(b'fake')
            proc = Mock(pid=42)
            proc.poll.return_value = None

            def cancel_while_waiting(*args, **kwargs):
                cancel.set()
                return set()

            with patch.object(owned, 'os', fake_os), patch.object(owned, 'native_env', return_value={}), \
                    patch.object(owned, 'verify_assets', return_value=(Path(tmp)/'server.exe', model)), \
                    patch.object(owned, 'admit_common'), patch.object(owned, 'admit_cpu', return_value=12000), \
                    patch.object(owned.subprocess, 'Popen', return_value=proc), \
                    patch.object(owned, 'listeners', side_effect=cancel_while_waiting):
                with self.assertRaises(GenerationCancelled):
                    owned.OwnedBonsaiBackend(tmp, device='cpu', cancel_event=cancel)
                proc.terminate.assert_called_once()
                proc.wait.assert_called_once()

    def test_pack_and_verify_cpu_subset_rejects_bad_archive_and_extra_dll(self):
        files = {'llama-server.exe': b'exe', 'ggml-cpu-x64.dll': b'cpu'}
        pin = {name: (len(data), hashlib.sha256(data).hexdigest()) for name, data in files.items()}
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            archive, folder = root/'runtime.zip', root/'bin'/'cpu'
            with zipfile.ZipFile(archive, 'w') as bundle:
                for name, data in files.items():
                    bundle.writestr(name, data)
                bundle.writestr('llama-bench.exe', b'omitted')
            digest = hashlib.sha256(archive.read_bytes()).hexdigest()
            with patch.object(owned, 'CPU_FILES', pin), patch.object(packaging, 'CPU_FILES', pin):
                with self.assertRaisesRegex(ValueError, 'SHA-256'):
                    packaging.stage_cpu(archive, folder)
                self.assertFalse(folder.exists())
                with patch.object(packaging, 'ARCHIVE_SHA256', digest):
                    packaging.stage_cpu(archive, folder)
                self.assertEqual({p.name for p in folder.iterdir()}, set(files))
                (folder/'ggml-cuda.dll').write_bytes(b'extra')
                with self.assertRaisesRegex(RuntimeError, 'inventario'):
                    owned.verify_runtime(folder, 'cpu')
                (folder/'ggml-cuda.dll').unlink()
                (folder/'ggml-cpu-x64.dll').write_bytes(b'bad')
                with self.assertRaisesRegex(RuntimeError, 'hash SHA-256'):
                    owned.verify_runtime(folder, 'cpu')


class LazyHardwareTests(unittest.TestCase):
    def test_mode_switch_restarts_only_on_next_question(self):
        with tempfile.TemporaryDirectory() as tmp:
            first, second = Mock(ready=True), Mock(ready=True)
            factory = Mock(side_effect=[first, second])
            backend = LazyBonsaiBackend(tmp, factory=factory)
            self.addCleanup(backend.close)
            for fake in (first, second):
                fake.list_models.return_value = [str(backend.model_path)]
            backend.generate('prima')
            backend.set_execution_device('cpu')
            first.close.assert_not_called()
            self.assertFalse(backend.ready)
            backend.generate('seconda')
            first.close.assert_called_once()
            self.assertEqual([x.kwargs['mode'] for x in factory.call_args_list], ['auto', 'cpu'])

    def test_timeout_and_cancellation_release_owned_runtime_without_retry(self):
        with tempfile.TemporaryDirectory() as tmp:
            for error in (GenerationCancelled(), GenerationTimedOut('test')):
                with self.subTest(error=type(error).__name__):
                    real = Mock(ready=True)
                    factory = Mock(return_value=real)
                    backend = LazyBonsaiBackend(tmp, factory=factory, mode='cpu')
                    real.list_models.return_value = [str(backend.model_path)]
                    real.generate_stream.side_effect = error
                    with self.assertRaises(type(error)):
                        backend.generate('domanda')
                    real.close.assert_called_once()
                    factory.assert_called_once()
                    self.assertFalse(backend.ready)


class HardwareUiTests(unittest.TestCase):
    def test_selector_is_available_and_persists_without_starting_runtime(self):
        import json
        import os
        from PySide6.QtWidgets import QApplication
        from src.app_controller import AppController
        from src.ui import RAGWindow

        with patch.dict(os.environ, {'QT_QPA_PLATFORM': 'offscreen'}):
            app = QApplication.instance() or QApplication([])
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            settings = root / 'settings.json'
            factory = Mock()
            backend = LazyBonsaiBackend(root, factory=factory)
            self.addCleanup(backend.close)
            with patch('src.app_controller.create_embedding_backend', return_value=None), \
                    patch('src.app_controller.SETTINGS_CONFIG_FILE', settings):
                controller = AppController(backend=backend, db_path=root/'test.db', documents_folder=root/'docs')
                window = RAGWindow(controller)
                window.show()
                window.nav_models.click()
                app.processEvents()
                try:
                    self.assertTrue(window.device_select.isVisible())
                    self.assertEqual(window.device_select.currentData(), 'auto')
                    window.device_select.setCurrentIndex(window.device_select.findData('cpu'))
                    self.assertEqual(controller.get_execution_device(), 'cpu')
                    self.assertEqual(json.loads(settings.read_text(encoding='utf-8'))['inference_device'], 'cpu')
                    factory.assert_not_called()
                finally:
                    window.close()
                    app.processEvents()
