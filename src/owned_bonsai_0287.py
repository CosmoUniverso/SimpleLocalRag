"""Managed Windows Bonsai backend. No downloads, external server adoption or kills.
The Python core retains its network guard. An isolated fixed-loopback console
helper is sealed with the frozen package; source mode uses the existing helper.
Only the pinned CPU or CUDA runtime and the frozen model are accepted.
"""
import atexit
import hashlib
import json
import os
import re
import subprocess
import sys
import time
from threading import Thread
from pathlib import Path

from lab.local_api_0277 import LabConfig, LocalAPILabBackend, LocalAPIError, request_json
from lab.loopback_transport_0278 import MAX_BODY, MAX_TIMEOUT, PATHS
from src.bonsai_cpu_pin_091 import CPU_FILES
from src.bonsai_hardware_091 import GPUUnavailable, admit_cpu, admit_gpu, validate_mode
from src.native_capabilities import native_env
from src.rc_bonsai_pin_0287 import PIN, ARGS
from src.streaming_process import GenerationCancelled, GenerationTimedOut
from src.judge_schema_0261 import strict_json

PORT = 8099
NO_WINDOW = getattr(subprocess, 'CREATE_NO_WINDOW', 0)


MODEL_DIR = Path('models/bonsai25-gguf/27B')
CUDA_STARTUP_FAILURE = re.compile(
    rb'(?:ggml_cuda_init:.*(?:failed to initialize CUDA|no CUDA[^\r\n]*device)|'
    rb'CUDA error(?: [0-9]+)?:[^\r\n]*(?:out of memory|no CUDA-capable device|'
    rb'driver version is insufficient|initialization error)|'
    rb'ggml_backend_cuda[^:\r\n]*:[^\r\n]*cudaMalloc failed: out of memory)', re.IGNORECASE,
)


def check_cancel(cancel_event):
    if cancel_event is not None and cancel_event.is_set():
        raise GenerationCancelled()


def _verify_file(path, size, digest, cancel_event):
    try:
        if path.is_symlink() or not path.is_file() or path.stat().st_size != size:
            raise RuntimeError('Bonsai: file locale mancante o di dimensione diversa dal pin')
        checksum = hashlib.sha256()
        with path.open('rb') as stream:
            for block in iter(lambda: stream.read(1024 * 1024), b''):
                check_cancel(cancel_event)
                checksum.update(block)
    except OSError:
        raise RuntimeError('Bonsai: impossibile verificare un file locale') from None
    if checksum.hexdigest() != digest:
        raise RuntimeError('Bonsai: hash SHA-256 diverso dal pin')


def runtime_files(device):
    if device == 'cpu':
        return CPU_FILES
    if device == 'gpu':
        return {item['name']: (item['size'], item['sha256']) for item in (PIN['runtime'], *PIN['dlls'])}
    raise ValueError('Dispositivo Bonsai non valido')


def verify_runtime(directory, device, *, cancel_event=None):
    expected = runtime_files(device)
    if directory.is_symlink() or directory.is_junction() or not directory.is_dir():
        raise RuntimeError('Bonsai: cartella runtime locale mancante o non valida')
    try:
        dll_names = {p.name for p in directory.iterdir() if p.suffix.lower() == '.dll'}
    except OSError:
        raise RuntimeError('Bonsai: impossibile leggere la cartella del runtime') from None
    if dll_names != {name for name in expected if name.endswith('.dll')}:
        raise RuntimeError('Bonsai: inventario DLL diverso dal pin')
    for name, (size, digest) in expected.items():
        check_cancel(cancel_event)
        _verify_file(directory / name, size, digest, cancel_event)
    return directory / PIN['runtime']['name']


def verify_assets(base, device='gpu', *, cancel_event=None):
    try:
        root = Path(base).resolve(strict=True)
    except OSError:
        raise RuntimeError('Bonsai: cartella locale degli asset mancante') from None
    location = Path('bin') / ('cpu' if device == 'cpu' else 'cuda')
    for relative in (Path('bin'), location, Path('models'), MODEL_DIR.parent, MODEL_DIR):
        directory = root / relative
        if directory.is_symlink() or directory.is_junction():
            raise RuntimeError('Bonsai: percorso degli asset locali non valido')
    exe = verify_runtime(root / location, device, cancel_event=cancel_event)
    model = root / MODEL_DIR / PIN['model']['name']
    _verify_file(model, PIN['model']['size'], PIN['model']['sha256'], cancel_event)
    return exe, model


def _output(command, *, timeout, cancel_event=None):
    check_cancel(cancel_event)
    with subprocess.Popen(command, stdin=subprocess.DEVNULL, stdout=subprocess.PIPE,
                          stderr=subprocess.DEVNULL, creationflags=NO_WINDOW) as child:
        deadline = time.monotonic() + timeout
        try:
            while True:
                check_cancel(cancel_event)
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise subprocess.TimeoutExpired(command, timeout)
                try:
                    raw, _ = child.communicate(timeout=min(remaining, 0.1))
                    break
                except subprocess.TimeoutExpired:
                    continue
        except BaseException:
            child.kill()
            raise
        if child.returncode:
            raise subprocess.CalledProcessError(child.returncode, command)
    check_cancel(cancel_event)
    return raw.decode('utf-8').strip()


def _powershell(command, *, cancel_event=None):
    ps = Path(os.environ['SystemRoot']) / 'System32' / 'WindowsPowerShell' / 'v1.0' / 'powershell.exe'
    return _output([str(ps), '-NoProfile', '-NonInteractive', '-Command', command],
                   timeout=30, cancel_event=cancel_event)


def listeners(port, *, cancel_event=None):
    if port not in (PORT, 8080):
        raise ValueError('Porta RC non autorizzata')
    output = _powershell("$ErrorActionPreference='Stop'; @(Get-NetTCPConnection -State Listen | "
        f"Where-Object {{$_.LocalPort -eq {port}}} | ForEach-Object {{\"$($_.OwningProcess)|$($_.LocalAddress)\"}}) -join ','",
        cancel_event=cancel_event)
    return {(int(item.split('|', 1)[0]), item.split('|', 1)[1]) for item in output.split(',') if item}


def admit_common(cancel_event=None):
    running = _powershell("@(Get-Process -Name 'llama-server','llama-cli' -ErrorAction SilentlyContinue | "
                          "Select-Object -ExpandProperty Id) -join ','", cancel_event=cancel_event)
    if running or listeners(PORT, cancel_event=cancel_event) or listeners(8080, cancel_event=cancel_event):
        raise RuntimeError('Bonsai: runtime locale già attivo o porta occupata')


def server_command(exe, model, device):
    args = list(ARGS)
    if device == 'cpu':
        args[args.index('-ngl') + 1] = '0'
        args.extend(('--device', 'none'))
    return [str(exe), '-m', str(model), *args]


class StartupDiagnostics:
    """Drain stderr, keeping only a classified CUDA signal and no log text."""

    def __init__(self, stream):
        self.cuda_failure = False
        self._thread = Thread(target=self._read, args=(stream,), daemon=True)
        self._thread.start()

    def _read(self, stream):
        with stream:
            for line in iter(lambda: stream.readline(4096), b''):
                if CUDA_STARTUP_FAILURE.search(line):
                    self.cuda_failure = True

    def hardware_failure(self):
        self._thread.join(timeout=1)
        return self.cuda_failure


def frozen_transport(bridge,port,method,path,payload,timeout):
    if port!=PORT or (method,path) not in PATHS:
        raise LocalAPIError('endpoint_not_allowed')
    wire=json.dumps(dict(port=port,method=method,path=path,payload=payload,timeout=timeout),ensure_ascii=False,allow_nan=False).encode('utf-8')
    if len(wire)>MAX_BODY+4096: raise LocalAPIError('request_too_large')
    try:
        env=dict(os.environ);env['PYINSTALLER_RESET_ENVIRONMENT']='1'
        result=subprocess.run([str(bridge)],input=wire,capture_output=True,timeout=timeout,creationflags=NO_WINDOW,env=env)
    except subprocess.TimeoutExpired: raise GenerationTimedOut('Local API timeout') from None
    except OSError: raise LocalAPIError('bridge_start_failed') from None
    if result.returncode:
        code=result.stderr.decode('ascii','replace').strip()
        if code=='timeout': raise GenerationTimedOut('Local API timeout')
        if code in ('http_503','transport_error'): raise LocalAPIError(code)
        raise LocalAPIError('bridge_failed')
    if len(result.stdout)>MAX_BODY: raise LocalAPIError('response_too_large')
    try: return strict_json(result.stdout.decode('utf-8'))
    except (ValueError,UnicodeError): raise LocalAPIError('response_invalid_json') from None


class OwnedBonsaiBackend(LocalAPILabBackend):
    """One direct child with explicit lifecycle; no logs of user prompts."""
    def __init__(self, base, *, bridge=None, device='gpu', cancel_event=None,
                 diagnose_cuda=False):
        if os.name != 'nt':
            raise RuntimeError('Il runtime gestito Bonsai richiede Windows x64')
        self.process = None
        self.ready = False
        self.inference_device = device
        self._startup_cancel = cancel_event
        self.exe, self.model_path = verify_assets(base, device, cancel_event=cancel_event)
        self.bridge = Path(bridge) if bridge is not None else None
        if self.bridge is not None and (self.bridge.is_symlink() or not self.bridge.is_file()):
            raise RuntimeError('Bonsai: helper locale mancante o non valido')
        if getattr(sys, 'frozen', False) and self.bridge is None:
            raise RuntimeError('Bonsai: helper locale non incluso')
        if device == 'cpu':
            self.initial_available_ram_mib = admit_cpu(self.model_path.stat().st_size)
        # Also recheck after hashing: another process may have appeared meanwhile.
        admit_common(cancel_event)
        cmd = server_command(self.exe, self.model_path, device)
        env = native_env()
        env.pop('GGML_BACKEND_PATH', None)
        if device == 'cpu':
            system = Path(os.environ['SystemRoot'])
            dll_dirs = [self.exe.parent]
            if getattr(sys, 'frozen', False):
                dll_dirs.append(Path(sys._MEIPASS))  # Application-local Microsoft C/C++ runtime.
            env['PATH'] = os.pathsep.join(map(str, (*dll_dirs, system / 'System32', system)))
        else:
            env['PATH'] = str(self.exe.parent) + os.pathsep + env.get('PATH', '')
        check_cancel(cancel_event)
        try:
            self.process = subprocess.Popen(cmd, cwd=self.exe.parent, env=env, stdout=subprocess.DEVNULL,
                stderr=subprocess.PIPE if diagnose_cuda else subprocess.DEVNULL, creationflags=NO_WINDOW)
        except OSError:
            raise RuntimeError('Bonsai: impossibile avviare il runtime locale') from None
        try:
            diagnostics = StartupDiagnostics(self.process.stderr) if diagnose_cuda else None
            self._wait_ready(300 if device == 'cpu' else 180, diagnostics)
            entries = self._owned_transport(PORT, 'GET', '/v1/models', None, 5).get('data', [])
            if len(entries) != 1 or Path(entries[0]['id']).resolve() != self.model_path:
                raise RuntimeError('Bonsai: modello del server non corrispondente')
            super().__init__(LabConfig(PORT, entries[0]['id'], 16384, 1024, MAX_TIMEOUT if device == 'cpu' else 180,
                mtp_label='off', budget_mode='template', seed=272, temperature=1.0, schema_dialect='flat'),
                transport=self._owned_transport)
            self.preflight()
            check_cancel(cancel_event)
            self.last_device = 'CPU / RAM' if device == 'cpu' else 'GPU NVIDIA'
        except BaseException:
            self.close()
            raise
        finally:
            self._startup_cancel = None
        atexit.register(self.close)

    def _wait_ready(self, timeout, diagnostics):
        cancel_event = self._startup_cancel
        deadline = time.monotonic() + timeout
        while time.monotonic() < deadline:
            check_cancel(cancel_event)
            observed = listeners(PORT, cancel_event=cancel_event)
            if observed and observed != {(self.process.pid, '127.0.0.1')}:
                raise LocalAPIError('owned_listener_changed')
            if self.process.poll() is not None:
                if diagnostics is not None and not observed and diagnostics.hardware_failure():
                    raise GPUUnavailable('Errore di inizializzazione CUDA rilevato')
                raise RuntimeError('Bonsai: il server locale si è chiuso durante il caricamento')
            if observed:
                try:
                    if self._owned_transport(PORT, 'GET', '/health', None, 5).get('status') == 'ok':
                        if diagnostics is not None and diagnostics.cuda_failure:
                            raise GPUUnavailable('Errore di inizializzazione CUDA rilevato')
                        return
                except LocalAPIError as exc:
                    if exc.code not in ('http_503', 'transport_error'):
                        raise
                except GenerationTimedOut:
                    pass
            if cancel_event is None:
                time.sleep(2)
            else:
                cancel_event.wait(2)
        check_cancel(cancel_event)
        raise RuntimeError('Bonsai: tempo limite di caricamento superato')

    def _call(self, method, path, payload=None, *, cancel_event=None, timeout=None):
        if self._startup_cancel is not None:
            cancel_event = self._startup_cancel
        return super()._call(method, path, payload, cancel_event=cancel_event, timeout=timeout)

    def _assert_owner(self):
        proc = self.process
        startup_event = getattr(self, '_startup_cancel', None)
        if proc is None or proc.poll() is not None:
            raise LocalAPIError('owned_listener_changed')
        if (listeners(PORT, cancel_event=startup_event) != {(proc.pid, '127.0.0.1')}
                or self.process is not proc or proc.poll() is not None):
            raise LocalAPIError('owned_listener_changed')

    def _owned_transport(self, port, method, path, payload, timeout):
        if port != PORT or (method, path) not in PATHS:
            raise LocalAPIError('endpoint_not_allowed')
        self._assert_owner()
        if self.bridge is None:
            data = request_json(port, method, path, payload, timeout)
        else:
            data = frozen_transport(self.bridge, port, method, path, payload, timeout)
        self._assert_owner()
        return data

    def runtime_metrics(self):
        self._assert_owner()
        ram = getattr(self, 'initial_available_ram_mib', None)
        observed = _powershell(f"$ErrorActionPreference='Stop'; $p=Get-Process -Id {self.process.pid}; "
                               "\"$($p.WorkingSet64)|$($p.PeakWorkingSet64)|$($p.TotalProcessorTime.TotalMilliseconds)\"")
        rss, peak, cpu_ms = observed.split('|')
        return {'rss_bytes': int(rss), 'peak_rss_bytes': int(peak), 'cpu_ms': float(cpu_ms),
                'available_ram_before_start_mib': ram, 'context_tokens': self.context_size,
                'generation_timeout_s': self.timeout}

    def model_entries(self):
        return [{'id':m,'label':'Bonsai 2.5 27B (MTP OFF)','source':'API locale gestita'} for m in self.list_models()]

    def selected_runtime(self, model=None):
        return f'Bonsai 2.5 · {self.last_device} · MTP OFF'

    def generation_blocker(self, model=None):
        if self.tainted or not self.ready or self.process is None or self.process.poll() is not None:
            return 'Sessione Bonsai locale non disponibile: riavvia l’applicazione.'
        return None

    def close(self):
        # Never terminate by executable name or by PID obtained from a listener.
        proc=self.process
        if proc is not None and proc.poll() is None:
            proc.terminate()
            try: proc.wait(timeout=10)
            except subprocess.TimeoutExpired:
                proc.kill();proc.wait(timeout=10)
        self.process=None
        self.ready=False
        atexit.unregister(self.close)


def create_backend(app_root, *, mode='gpu', cancel_event=None, portable=False, on_device=None):
    validate_mode(mode)
    if os.name != 'nt':
        raise RuntimeError('Il runtime gestito Bonsai richiede Windows x64')
    root = Path(app_root)
    base = root / 'models' / 'bonsai' if portable else os.environ.get('SLR_RC_BONSAI_BASE')
    if portable and any(folder.is_symlink() or folder.is_junction() for folder in (base.parent, base)):
        raise RuntimeError('Bonsai: cartella portabile degli asset non valida')
    if not base:
        base = Path(os.environ.get('LOCALAPPDATA', '')) / 'PrivateAI' / 'Bonsai-demo'
    bridge = root / 'bridge' / 'SLR-Loopback.exe' if getattr(sys, 'frozen', False) else None
    admit_common(cancel_event)
    fallback_reason = None
    if mode != 'cpu':
        try:
            admit_gpu(PIN['model']['size'], run=lambda cmd, timeout: _output(cmd, timeout=timeout,
                                                                           cancel_event=cancel_event))
            if on_device is not None:
                on_device('GPU NVIDIA')
            return OwnedBonsaiBackend(base, bridge=bridge, device='gpu', cancel_event=cancel_event,
                                      diagnose_cuda=True)
        except GPUUnavailable as exc:
            if mode == 'gpu':
                raise
            fallback_reason = str(exc)
    if on_device is not None:
        on_device('CPU / RAM')
    backend = OwnedBonsaiBackend(base, bridge=bridge, device='cpu', cancel_event=cancel_event)
    backend.fallback_reason = fallback_reason
    return backend
