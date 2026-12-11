"""Local-only model-aware routing: stock llama.cpp or installed PrismML fork."""
from __future__ import annotations

import os
import subprocess
from pathlib import Path

from src.llamacpp_backend import LlamaCppBackend
from src.prism_runtime import discover_prism_cli, needs_prism, safe_cli, sha256_file
from src.private_temp import private_text_file
from src.offline_env import sanitized_offline_env
from src.hardware import choose_execution, can_retry_cpu, require_judge_gpu
from src.native_output import extract_native_answer
from src.native_diagnostics import run_traced_stream
from src.native_process import run_native_bounded
from src.native_capabilities import fitting_command, native_env


class RoutedLlamaCppBackend(LlamaCppBackend):
    """Prism for PTQ1_0/PQ2_0, or as a verified fallback for regular GGUF.

    A manually selected Prism executable is pinned by its SHA-256. Auto-discovered
    binaries are local candidates, not cryptographically authenticated downloads;
    their initial hash is cached for the duration of this process to detect swaps.
    """
    def __init__(self, *args, prism_executable="", prism_sha256="", prism_cpu_sha256="",
                 auto_discover_prism=True, prism_gpu_layers=99, **kwargs):
        super().__init__(*args, **kwargs)
        self.prism_executable = str(prism_executable or "")
        self.prism_sha256 = str(prism_sha256 or "").lower()
        self.prism_cpu_sha256 = str(prism_cpu_sha256 or "").lower()
        self._prism_cpu_session_path = None
        self._prism_cpu_session_sha256 = ""
        self.auto_discover_prism = bool(auto_discover_prism)
        self.prism_gpu_layers = int(prism_gpu_layers)
        self._prism_session_path = None
        self._prism_session_sha256 = ""

    def _stock_usable(self):
        """A source-only install has no stock llama-cli nor runtime manifest.

        Prism's CLI is llama.cpp-compatible for ordinary GGUF too, so prefer the
        stock build if installed, otherwise use the already-authorized Prism CLI.
        """
        return (self.executable.is_file() and
                (not self.verify_manifest or
                 (self.manifest_path is not None and self.manifest_path.is_file())))

    def _requires_prism(self, model_path):
        label = next((entry.label for entry in self._catalog.values()
                      if entry.path == Path(model_path)), "")
        return needs_prism(model_path, catalog_label=label)

    def _route_to_prism(self, model_path):
        return self._requires_prism(model_path) or not self._stock_usable()

    def selected_runtime(self, model):
        try:
            path = self._resolve_model(model)
        except (FileNotFoundError, ValueError):
            return "unknown"
        if self._requires_prism(path):
            return "PrismML"
        return "PrismML (fallback)" if not self._stock_usable() else "llama.cpp"

    def _find_prism(self):
        if self.prism_executable:
            return safe_cli(Path(self.prism_executable))
        if not self.auto_discover_prism:
            return None
        return discover_prism_cli()

    def _verify_prism(self):
        candidate = self._find_prism()
        if candidate is None:
            raise FileNotFoundError(
                "Runtime PrismML non trovato. Usa 'Collega Prism' per scegliere il llama-cli.exe "
                "della tua installazione Bonsai-demo."
            )
        # Explicit configuration is always content-pinned. The user can refresh
        # the pin by selecting an updated executable in the UI.
        if self.prism_executable and not self.prism_sha256:
            raise RuntimeError("Prism esplicito senza hash SHA-256 registrato: ricollega il runtime")
        digest = sha256_file(candidate)
        if self.prism_sha256 and digest != self.prism_sha256:
            raise RuntimeError("Prism modificato dopo la registrazione: verifica l'installazione e ricollega il runtime")
        if self._prism_session_path == candidate and self._prism_session_sha256 != digest:
            raise RuntimeError("Prism modificato durante la sessione")
        self._prism_session_path, self._prism_session_sha256 = candidate, digest
        return candidate

    def prism_status(self):
        found = self._find_prism()
        if found is None:
            return {"found": False, "pinned": False, "path": None}
        return {"found": True, "pinned": bool(self.prism_executable and self.prism_sha256),
                "path": found}

    def configure_prism(self, executable):
        checked = safe_cli(Path(executable))
        if checked is None:
            raise ValueError("Selezionare un file locale llama-cli.exe valido (non link simbolico)")
        digest = sha256_file(checked)
        self.prism_executable = str(checked)
        self.prism_sha256 = digest
        self._prism_session_path = checked
        self._prism_session_sha256 = digest
        # Pin an optional CPU sibling as part of the user's explicit authorization.
        cpu = self._prism_cpu_candidate(checked)
        self.prism_cpu_sha256 = sha256_file(cpu) if cpu != checked else ""
        self._prism_cpu_session_path = cpu if cpu != checked else None
        self._prism_cpu_session_sha256 = self.prism_cpu_sha256
        return digest

    def generation_blocker(self, model):
        try:
            path = self._resolve_model(model)
        except (ValueError, FileNotFoundError) as exc:
            return str(exc)
        if self._route_to_prism(path):
            try:
                self._verify_prism()
            except (ValueError, FileNotFoundError, RuntimeError) as exc:
                if not self._requires_prism(path):
                    return ("Runtime standard assente e PrismML non disponibile: " + str(exc))
                return str(exc)
            return None
        try:
            self.verify_runtime()  # Do not enable Ask with a corrupt stock manifest.
        except (OSError, ValueError, RuntimeError) as exc:
            return "Verifica del runtime standard fallita: " + str(exc)
        return None

    def _prism_cpu_candidate(self, runtime):
        """Find CPU build only inside the same authorized Prism installation."""
        parent = runtime.parent
        if parent.name.lower() in {"cuda", "vulkan", "hip", "cpu"} and parent.parent.name.lower() == "bin":
            candidate = parent.parent / "cpu" / runtime.name
            return safe_cli(candidate) or runtime
        return runtime

    def _prism_cpu_binary(self, runtime):
        candidate = self._prism_cpu_candidate(runtime)
        if candidate == runtime:
            return runtime
        digest = sha256_file(candidate)
        if self.prism_executable:
            if not self.prism_cpu_sha256:
                # Older installations may have pinned only the GPU CLI.
                # Never silently execute an unregistered second executable.
                return runtime
            if self.prism_cpu_sha256 != digest:
                raise RuntimeError("Prism CPU modificato: ricollega Prism per aggiornare SHA-256")
        if self._prism_cpu_session_path == candidate and self._prism_cpu_session_sha256 != digest:
            raise RuntimeError("Prism CPU modificato durante la sessione")
        self._prism_cpu_session_path, self._prism_cpu_session_sha256 = candidate, digest
        return candidate

    def runtime_capabilities(self, model):
        path = self._resolve_model(model)
        if not self._route_to_prism(path):
            return super().runtime_capabilities(model)
        runtime = self._verify_prism()
        return self._capabilities(runtime, self.prism_sha256)

    def _prism_pin_0261(self, runtime):
        # Do not transfer a capability advertisement from one binary to another.
        if self.prism_executable and Path(runtime).resolve() == Path(self.prism_executable).resolve():
            pin = self.prism_sha256
        elif self.prism_executable and runtime == self._prism_cpu_session_path:
            pin = self.prism_cpu_sha256
        else:
            pin = ""
        return pin

    def _prism_reasoning_command_0256(self, cmd, runtime):
        if self.reasoning_budget_0256 is None:
            return cmd
        return self._reasoning_command_0256(cmd, runtime, self._prism_pin_0261(runtime))

    def _prism_command(self, runtime, model, prompt_file, gpu_layers=None, *, max_tokens=None):
        cmd = [str(runtime), "-m", str(model), "-f", str(prompt_file),
               "-n", str(self.max_tokens if max_tokens is None else max_tokens), "-c", str(self.context_size),
               "-ngl", str(self.prism_gpu_layers if gpu_layers is None else gpu_layers),
               "-st", "--no-display-prompt", "--simple-io", "--offline", "--log-disable",
               "-fa", "on", "--temp", "1.0", "--top-p", "0.95",
               "--top-k", "20", "--min-p", "0.05"]
        if self.threads > 0:
            cmd.extend(("-t", str(self.threads)))
        cmd = fitting_command(cmd) if gpu_layers == "auto" else cmd
        return self._prism_reasoning_command_0256(cmd, runtime)

    def _prism_regular_command(self, runtime, model, prompt_file, gpu_layers=None, *, max_tokens=None):
        """Use the already-installed Prism CLI for ordinary GGUF, without
        Bonsai-specific quantization/sampling flags. Preserve chat templates.
        """
        cmd = [str(runtime), "-m", str(model), "-f", str(prompt_file),
                "-n", str(self.max_tokens if max_tokens is None else max_tokens), "-c", str(self.context_size),
                "-ngl", str(self.prism_gpu_layers if gpu_layers is None else gpu_layers),
                "-st", "--no-display-prompt", "--simple-io", "--offline", "--log-disable"] + (
                    ["-t", str(self.threads)] if self.threads > 0 else [])

        cmd = fitting_command(cmd) if gpu_layers == "auto" else cmd
        return self._prism_reasoning_command_0256(cmd, runtime)

    def generate_stream(self, prompt, model=None, *, on_delta=None, cancel_event=None, on_reset=None, judge_limits=None, judge_schema=None):
        from threading import Event
        from src.streaming_process import (stream_local_process, GenerationCancelled,
                                           GenerationProcessError)
        if judge_schema is not None and judge_limits is None:
            raise ValueError("Structured generation requires bounded judge")
        on_delta = on_delta or (lambda text: None)
        cancel_event = cancel_event or Event()
        model_path = self._resolve_model(model)
        if not self._route_to_prism(model_path):
            return super().generate_stream(prompt, model, on_delta=on_delta,
                                           cancel_event=cancel_event, on_reset=on_reset, **({} if judge_limits is None else {"judge_limits": judge_limits}),
                                           **({} if judge_schema is None else {"judge_schema": judge_schema}))
        command = self._prism_command if self._requires_prism(model_path) else self._prism_regular_command
        runtime = self._verify_prism()
        plan = self._execution_plan(model_path, self.prism_gpu_layers, runtime, self.prism_sha256, judge_limits, chooser=choose_execution)
        self.last_hardware_plan = {"layers": plan.layers, "free_vram_mib": plan.free_vram_mib,
                                   "model_mib": plan.model_mib, "block_count": plan.block_count}
        self.last_device = self._plan_device(plan)
        self.last_fallback = False
        self.last_execution_plan = plan.explanation
        require_judge_gpu(plan, self, judge_limits)
        if not plan.use_gpu:
            runtime = self._prism_cpu_binary(runtime)
        timeout = self.timeout if judge_limits is None else judge_limits[0]
        command_options = {} if judge_limits is None else {"max_tokens": judge_limits[1]}
        with private_text_file(prompt, prefix="slr-prism-") as prompt_file:
            try:
                return run_traced_stream(self, stream_local_process,
                    self._schema_command_0261(command(runtime, model_path, prompt_file, plan.layers, **command_options),
                                              judge_schema, runtime, self._prism_pin_0261(runtime) if judge_schema is not None else ""),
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
                    on_reset()
                cpu_runtime = self._prism_cpu_binary(runtime)
                return run_traced_stream(self, stream_local_process,
                    command(cpu_runtime, model_path, prompt_file, 0),
                    env=self._plan_env(plan), timeout=timeout,
                    prompt=prompt, on_delta=on_delta, cancel_event=cancel_event, judge=judge_limits is not None,
                )

    def generate(self, prompt, model=None):
        model_path = self._resolve_model(model)
        if not self._route_to_prism(model_path):
            return super().generate(prompt, model)
        command = self._prism_command if self._requires_prism(model_path) else self._prism_regular_command
        runtime = self._verify_prism()
        plan = self._execution_plan(model_path, self.prism_gpu_layers, runtime, self.prism_sha256, chooser=choose_execution)
        self.last_hardware_plan = {"layers": plan.layers, "free_vram_mib": plan.free_vram_mib,
                                   "model_mib": plan.model_mib, "block_count": plan.block_count}
        self.last_device = self._plan_device(plan)
        self.last_fallback = False
        self.last_execution_plan = plan.explanation
        if not plan.use_gpu:
            runtime = self._prism_cpu_binary(runtime)
        creationflags = getattr(subprocess, "CREATE_NO_WINDOW", 0) if os.name == "nt" else 0
        with private_text_file(prompt, prefix="slr-prism-") as prompt_file:
            result = run_native_bounded(
                command(runtime, model_path, prompt_file, plan.layers),
                timeout=self.timeout, env=self._plan_env(plan), creationflags=creationflags,
            )
            if result.returncode and plan.use_gpu and self.inference_device == "auto":
                error = result.stderr.decode("utf-8", errors="replace")[-1200:]
                if can_retry_cpu(error):
                    self.last_fallback = True
                    self.last_device = "CPU/RAM (fallback)"
                    cpu_runtime = self._prism_cpu_binary(runtime)
                    result = run_native_bounded(
                        command(cpu_runtime, model_path, prompt_file, 0),
                        timeout=self.timeout, env=self._plan_env(plan), creationflags=creationflags,
                    )
        if result.returncode:
            from src.streaming_process import GenerationProcessError
            raise GenerationProcessError(result.returncode,
                                         result.stderr.decode("utf-8", errors="replace")[-4096:])
        return extract_native_answer(result.stdout.decode("utf-8", errors="replace"), prompt=prompt)
