import os
import subprocess
from pathlib import Path

from src.inference_backend import InferenceBackend
from src.model_catalog import discover_models, _safe_file
from src.runtime_manifest import load_manifest, verify_artifacts
from src.private_temp import private_text_file
from src.offline_env import sanitized_offline_env
from src.hardware import MODES, ExecutionPlan, choose_execution, can_retry_cpu, require_judge_gpu
from src.native_capabilities import probe_cli, fitting_command, native_env
from src.native_output import extract_native_answer
from src.native_diagnostics import run_traced_stream
from src.native_reasoning_0256 import apply_reasoning_budget
from src.native_process import run_native_bounded
from src.judge_schema_0261 import schema_command

JUDGE_TIMEOUT_SECONDS = 30
JUDGE_MAX_TOKENS = 256


class LlamaCppBackend(InferenceBackend):
    """Standalone local GGUF backend using a bundled llama.cpp executable."""

    def __init__(self, executable, models_dir, *, timeout=300, context_size=4096,
                 threads=0, gpu_layers=0, max_tokens=512,
                 manifest_path=None, verify_manifest=True,
                 additional_model_dirs=(), additional_model_files=(), scan_installed_model_stores=False,
                 auto_discover_common_models=True, inference_device="auto"):
        self.executable = Path(executable)
        self.models_dir = Path(models_dir)
        self.timeout = timeout
        self.context_size = context_size
        self.threads = threads
        self.gpu_layers = gpu_layers
        self.max_tokens = max_tokens
        self.manifest_path = Path(manifest_path) if manifest_path else None
        self.verify_manifest = verify_manifest
        self._runtime_verified = False
        self._runtime_snapshot = None
        self.additional_model_dirs = tuple(Path(p) for p in additional_model_dirs)
        self.additional_model_files = tuple(Path(p) for p in additional_model_files)
        self.scan_installed_model_stores = bool(scan_installed_model_stores)
        self.auto_discover_common_models = bool(auto_discover_common_models)
        self.inference_device = inference_device if inference_device in MODES else "auto"
        self.last_device = "non avviato"
        self.last_fallback = False
        self._capability_cache = {}
        self.reasoning_budget_0256 = None
        self.structured_judges_0261 = False
        self._catalog = {}
        self._catalog_loaded = False

    def _runtime_fingerprint(self):
        files = [self.executable]
        if self.verify_manifest:
            if not self.manifest_path or not self.manifest_path.is_file():
                raise FileNotFoundError("Manifest runtime verificato richiesto ma non presente")
            manifest = load_manifest(self.manifest_path)
            files.append(self.manifest_path)
            root = self.executable.parent.resolve()
            for artifact in manifest["artifacts"]:
                candidate = (root / artifact["path"]).resolve()
                if root != candidate and root not in candidate.parents:
                    raise ValueError("Manifest con percorso esterno al runtime")
                files.append(candidate)
            if manifest.get("strict", False):
                files.extend(sorted(f for f in root.rglob("*") if f.is_file()))
        signature = []
        for path in sorted(set(files)):
            if not path.is_file():
                signature.append((str(path), None))
            else:
                stat = path.stat()
                signature.append((str(path),stat.st_size,stat.st_mtime_ns,stat.st_ctime_ns))
        return tuple(signature)

    def verify_runtime(self):
        if not self.executable.is_file():
            raise FileNotFoundError(f"Runtime llama.cpp non trovato: {self.executable}")
        fingerprint = self._runtime_fingerprint()
        # A cached stat fingerprint cannot prove the integrity of a manifest-
        # pinned executable: equal-size overwrites may preserve timestamps.
        # Always perform the complete SHA-256 verification in pinned mode.
        if not self.verify_manifest and self._runtime_verified and fingerprint == self._runtime_snapshot:
            return
        if self.verify_manifest:
            manifest = load_manifest(self.manifest_path)
            errors = verify_artifacts(self.executable.parent, manifest)
            if errors:
                self._runtime_verified = False
                self._runtime_snapshot = None
                raise RuntimeError("Verifica runtime fallita: " + "; ".join(errors))
        self._runtime_snapshot = fingerprint
        self._runtime_verified = True

    def refresh_catalog(self):
        entries = discover_models(
            self.models_dir, self.additional_model_dirs,
            scan_installed_store=self.scan_installed_model_stores,
            scan_common_locations=self.auto_discover_common_models,
            direct_gguf_files=self.additional_model_files,
        )
        self._catalog = {e.id: e for e in entries}
        self._catalog_loaded = True
        return entries

    def model_entries(self):
        return [entry.public_info() for entry in self.refresh_catalog()]

    def add_model_directory(self, folder):
        path = Path(folder).expanduser()
        if path.is_symlink() or not path.is_dir():
            raise ValueError("Selezionare una cartella locale esistente (non symlink)")
        path = path.resolve(strict=True)
        if path not in self.additional_model_dirs and path != self.models_dir.resolve():
            self.additional_model_dirs += (path,)
        self.refresh_catalog()

    def add_model_file(self, file_path):
        """Authorize a single GGUF in any folder; zero copies and no external services."""
        candidate = Path(file_path).expanduser()
        if candidate.is_symlink() or candidate.suffix.casefold() != ".gguf":
            raise ValueError("Selezionare un file GGUF locale valido (non un link simbolico)")
        checked = _safe_file(candidate, candidate.parent)
        if checked is None:
            raise ValueError("File GGUF non trovato o non autorizzato")
        with checked.open("rb") as stream:
            if stream.read(4) != b"GGUF":
                raise ValueError("Il file selezionato non contiene un header GGUF valido")
        if checked not in self.additional_model_files:
            if len(self.additional_model_files) >= 40:
                raise ValueError("Limite di file GGUF registrati raggiunto")
            self.additional_model_files += (checked,)
        self.refresh_catalog()
        match = next((e.id for e in self._catalog.values() if e.path == checked), None)
        if match is None:
            self.additional_model_files = tuple(p for p in self.additional_model_files if p != checked)
            raise ValueError("Questo GGUF non e un modello generativo")
        return match

    def _resolve_model(self, model):
        # Accept only catalogued IDs or legacy project-relative model filenames,
        # never an arbitrary absolute path given by document text or the UI.
        identifier = str(model or "").strip()
        if not self._catalog_loaded or (identifier and identifier not in self._catalog):
            self.refresh_catalog()
        if not identifier:
            if not self._catalog:
                raise FileNotFoundError("Nessun GGUF trovato. Aggiungi una cartella modelli")
            identifier = next(iter(self._catalog))
        entry = self._catalog.get(identifier)
        if entry is None:
            raise ValueError("Modello non presente nel catalogo locale autorizzato")
        checked = _safe_file(entry.path, entry.root, allow_extensionless=entry.requires_gguf_magic)
        if checked is None or checked != entry.path:
            raise FileNotFoundError("Modello selezionato non piu' accessibile nel percorso autorizzato")
        if entry.requires_gguf_magic:
            with checked.open("rb") as handle:
                if handle.read(4) != b"GGUF":
                    raise ValueError("Il blob locale selezionato non e' GGUF")
        return checked

    def set_execution_device(self, mode):
        if mode not in MODES:
            raise ValueError("Modalita' di esecuzione non valida")
        self.inference_device = mode

    def _stock_pin(self):
        if not self.verify_manifest or not self.manifest_path:
            return ""
        for item in load_manifest(self.manifest_path)["artifacts"]:
            if (self.executable.parent / item["path"]).resolve() == self.executable.resolve():
                return item["sha256"].lower()
        return ""

    def _capabilities(self, runtime, pin):
        if not pin:
            return None
        key = (str(Path(runtime).resolve()), pin)
        if key not in self._capability_cache:
            self._capability_cache[key] = probe_cli(runtime, pin)
        return self._capability_cache[key]

    def runtime_capabilities(self, model):
        self._resolve_model(model)
        self.verify_runtime()
        return self._capabilities(self.executable, self._stock_pin())

    def _execution_plan(self, model_path, layers, runtime, pin, judge_limits=None, chooser=None):
        chooser = chooser or choose_execution
        # Experimental, explicit opt-in. Strict GPU-only replay must not label
        # an unknown native allocation as measured GPU use.
        if (os.environ.get("SLR_NATIVE_FIT") == "1" and self.inference_device == "auto"
                and not (judge_limits is not None and getattr(self, "judge_require_gpu", False))):
            caps = self._capabilities(runtime, pin)
            if caps and caps.supported:
                return ExecutionPlan(True, "auto", "Fitting nativo: GPU/CPU effettiva non verificata")
            plan = chooser(model_path, self.inference_device, layers)
            return ExecutionPlan(plan.use_gpu, plan.layers,
                                 "Fitting nativo non disponibile; " + plan.explanation,
                                 plan.free_vram_mib, plan.model_mib, plan.block_count)
        return chooser(model_path, self.inference_device, layers)

    def _plan_env(self, plan):
        return native_env() if plan.layers == "auto" or self.reasoning_budget_0256 is not None else sanitized_offline_env()

    def _reasoning_command_0256(self, cmd, runtime, pin):
        if self.reasoning_budget_0256 is None:
            return cmd
        return apply_reasoning_budget(cmd, self.reasoning_budget_0256, self._capabilities(runtime, pin))

    @staticmethod
    def _plan_device(plan):
        return "AUTO nativo (non verificato)" if plan.layers == "auto" else ("GPU" if plan.use_gpu else "CPU/RAM")

    def _command(self, model_path, prompt_file, gpu_layers=None, *, max_tokens=None):
        cmd = [str(self.executable), "-m", str(model_path), "-f", str(prompt_file),
               "-n", str(self.max_tokens if max_tokens is None else max_tokens), "-c", str(self.context_size),
               "-ngl", str(self.gpu_layers if gpu_layers is None else gpu_layers), "-st", "--no-display-prompt", "--simple-io",
               "--offline", "--log-disable"]
        if self.threads > 0:
            cmd += ["-t", str(self.threads)]
        cmd = fitting_command(cmd) if gpu_layers == "auto" else cmd
        return self._reasoning_command_0256(cmd, self.executable, self._stock_pin() if self.reasoning_budget_0256 is not None else "")

    def generate(self, prompt, model=None):
        self.verify_runtime()
        model_path = self._resolve_model(model)
        plan = self._execution_plan(model_path, self.gpu_layers or 99, self.executable,
                                    self._stock_pin() if os.environ.get("SLR_NATIVE_FIT") == "1" else "")
        self.last_fallback = False
        self.last_hardware_plan = {"layers": plan.layers, "free_vram_mib": plan.free_vram_mib,
                                   "model_mib": plan.model_mib, "block_count": plan.block_count}
        self.last_device = self._plan_device(plan)
        self.last_execution_plan = plan.explanation
        env = self._plan_env(plan)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        with private_text_file(prompt, prefix="slr-gen-") as prompt_file:
            result = run_native_bounded(
                self._command(model_path, prompt_file, plan.layers),
                timeout=self.timeout, env=env, creationflags=creationflags,
            )
            if result.returncode and plan.use_gpu and self.inference_device == "auto":
                error = result.stderr.decode("utf-8", errors="replace")[-1200:]
                if can_retry_cpu(error):
                    self.last_fallback = True
                    self.last_device = "CPU/RAM (fallback)"
                    result = run_native_bounded(
                        self._command(model_path, prompt_file, 0),
                        timeout=self.timeout, env=env, creationflags=creationflags,
                    )
        if result.returncode:
            # Never print whole stderr: a runtime can echo private input.
            from src.streaming_process import GenerationProcessError
            raise GenerationProcessError(result.returncode,
                                         result.stderr.decode("utf-8", errors="replace")[-4096:])
        return extract_native_answer(result.stdout.decode("utf-8", errors="replace"), prompt=prompt)

    def docquery_identity(self, model=None):
        # Cache identity, not a cryptographic authorization of a model file.
        # The existing local inference path still verifies the runtime.
        path = self._resolve_model(model)
        stat = path.stat()
        identity = (type(self).__name__, str(path), stat.st_size,
                     stat.st_mtime_ns, stat.st_ctime_ns, self.context_size,
                     self.max_tokens, getattr(self, "judge_max_tokens", JUDGE_MAX_TOKENS),
                     str(self.executable), getattr(self, "prism_executable", ""),
                     getattr(self, "prism_sha256", ""))
        if self.reasoning_budget_0256 is not None:
            identity += ("reasoning_budget_0256", self.reasoning_budget_0256)
        return repr(identity)

    def generate_judgement(self, prompt, model=None, *, cancel_event=None):
        """Dedicated bounded local judge; no mutation of normal generation settings.

        The native process has a separate timeout and no automatic second CPU
        attempt. Hardware detection and runtime verification still take place.
        """
        self.last_device = "non avviato"
        self.last_fallback = False
        self.last_execution_plan = ""
        self.last_hardware_plan = None
        return self.generate_stream(prompt, model, cancel_event=cancel_event,
                                    judge_limits=(min(self.timeout, getattr(self, "judge_timeout", JUDGE_TIMEOUT_SECONDS)),
                                                  min(self.max_tokens, getattr(self, "judge_max_tokens", JUDGE_MAX_TOKENS))))

    def generate_judgement_json(self, prompt, model=None, *, cancel_event=None, stage, units=None):
        """Explicit request only; never changes the ordinary generation policy."""
        return self.generate_stream(prompt, model, cancel_event=cancel_event,
                                    judge_limits=(min(self.timeout, getattr(self, "judge_timeout", JUDGE_TIMEOUT_SECONDS)),
                                                  min(self.max_tokens, getattr(self, "judge_max_tokens", JUDGE_MAX_TOKENS))),
                                    judge_schema=(stage, units))

    def _schema_command_0261(self, cmd, request, runtime, pin):
        return schema_command(cmd, request, self._capabilities(runtime, pin) if request is not None else None)

    def generate_stream(self, prompt, model=None, *, on_delta=None, cancel_event=None, on_reset=None, judge_limits=None, judge_schema=None):
        """Stream native stdout and support cancellation during GGUF loading.

        Preserves the existing generate() method for API compatibility.
        """
        from threading import Event
        from src.streaming_process import (stream_local_process, GenerationCancelled,
                                           GenerationProcessError)
        if judge_schema is not None and judge_limits is None:
            raise ValueError("Structured generation requires bounded judge")
        on_delta = on_delta or (lambda text: None)
        cancel_event = cancel_event or Event()
        self.verify_runtime()
        model_path = self._resolve_model(model)
        plan = self._execution_plan(model_path, self.gpu_layers or 99, self.executable,
                                    self._stock_pin() if os.environ.get("SLR_NATIVE_FIT") == "1" else "", judge_limits)
        self.last_fallback = False
        self.last_execution_plan = plan.explanation
        self.last_hardware_plan = {"layers": plan.layers, "free_vram_mib": plan.free_vram_mib,
                                   "model_mib": plan.model_mib, "block_count": plan.block_count}
        self.last_device = self._plan_device(plan)
        require_judge_gpu(plan, self, judge_limits)
        timeout = self.timeout if judge_limits is None else judge_limits[0]
        command_options = {} if judge_limits is None else {"max_tokens": judge_limits[1]}
        with private_text_file(prompt, prefix="slr-gen-") as prompt_file:
            try:
                return run_traced_stream(self, stream_local_process,
                    self._schema_command_0261(self._command(model_path, prompt_file, plan.layers, **command_options),
                                              judge_schema, self.executable, self._stock_pin() if judge_schema is not None else ""),
                    env=native_env() if judge_schema is not None else self._plan_env(plan), timeout=timeout,
                    prompt=prompt, on_delta=on_delta, cancel_event=cancel_event, judge=judge_limits is not None,
                )
            except GenerationProcessError as exc:
                if not (judge_limits is None and plan.use_gpu and self.inference_device == "auto" and
                        can_retry_cpu(exc.stderr_tail)):
                    raise
                self.last_fallback = True
                self.last_device = "CPU/RAM (fallback)"
                if on_reset:
                    on_reset()  # Discard any partial GPU output before CPU retry.
                return run_traced_stream(self, stream_local_process,
                    self._command(model_path, prompt_file, 0),
                    env=self._plan_env(plan), timeout=timeout,
                    prompt=prompt, on_delta=on_delta, cancel_event=cancel_event, judge=judge_limits is not None,
                )

    def list_models(self):
        if not self._catalog_loaded:
            self.refresh_catalog()
        return list(self._catalog)
