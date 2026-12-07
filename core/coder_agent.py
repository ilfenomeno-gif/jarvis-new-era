"""Generate Python locally; use Docker or a restricted numeric interpreter."""
from __future__ import annotations

import ast
import logging
import re
import subprocess
import sys
import tempfile
import threading
import time
import uuid
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path

from core.cancel_signal import CancelSignal
from core.guardrails import trusted_internal_subprocess
from core.research_engine import local_summarize

_LOG = logging.getLogger(__name__)
_MAX_CODE_BYTES = 65536
_MAX_OUTPUT_BYTES = 131072
_GENERATION_RETRIES = 2
OVERLOADED_MESSAGE = "Signore, il servizio AI è momentaneamente sovraccarico. Riprovi tra qualche minuto."


class CoderServiceOverloaded(RuntimeError):
    pass


def check_syntax(code: str) -> tuple[bool, str]:
    """Validate Python source syntax without executing it."""
    try:
        ast.parse(code)
        return True, ""
    except SyntaxError as exc:
        return False, f"SyntaxError (line {exc.lineno or 1}): {exc.msg}"


def summarize_traceback(output: str) -> str:
    """Return concise exception + last file:line summary from stderr/stdout."""
    lines = [line.strip() for line in (output or "").splitlines() if line.strip()]
    if not lines:
        return ""
    frames = re.findall(r'File ["\']([^"\']+)["\'],\s+line\s+(\d+)', output)
    loc = f"{Path(frames[-1][0]).name}:{frames[-1][1]}" if frames else ""
    exc_line = next(
        (line for line in reversed(lines) if re.match(r"^[A-Za-z_]\w*(?:Error|Exception)\b", line)),
        lines[-1],
    )
    return (f"{exc_line} @ {loc}" if loc else exc_line)[:400]


def _is_overloaded(exc: Exception) -> bool:
    response = getattr(exc, "response", None)
    for status in (
        getattr(exc, "code", None),
        getattr(exc, "status_code", None),
        getattr(response, "status_code", None),
    ):
        if isinstance(status, int) or (isinstance(status, str) and status.isdigit()):
            return int(status) in (429, 503)
    details = getattr(exc, "details", None)
    status = getattr(exc, "status", None)
    if isinstance(details, dict):
        status = status or details.get("status")
    if isinstance(status, str) and status.upper() in {"UNAVAILABLE", "RESOURCE_EXHAUSTED"}:
        return True
    return bool(re.search(r"\b(?:429|503|UNAVAILABLE|RESOURCE_EXHAUSTED)\b", str(exc), re.IGNORECASE))


def generate_with_backoff(
    prompt: str,
    generate: Callable[[str], str],
    fallback: Callable[[str], str] | None = None,
    retries: int = _GENERATION_RETRIES,
    cancel_signal: CancelSignal | None = None,
) -> str:
    last_error: Exception | None = None
    recovery_budget = min(2, max(0, retries))
    primary_retries = recovery_budget - int(fallback is not None and recovery_budget > 0)
    for attempt in range(primary_retries + 1):
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        try:
            result = generate(prompt)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            return result
        except Exception as exc:
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if not _is_overloaded(exc):
                raise
            if attempt < primary_retries:
                delay = 2 ** attempt
                _LOG.warning("[CODER] Servizio 503/429, retry %d/%d tra %ds",
                             attempt + 1, primary_retries, delay)
                if cancel_signal is not None:
                    if cancel_signal.wait(delay):
                        cancel_signal.raise_if_cancelled()
                else:
                    time.sleep(delay)
                continue
            last_error = exc
    if fallback is not None and recovery_budget > 0:
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        _LOG.warning("[CODER] Modello primario sovraccarico; provo il fallback configurato")
        try:
            result = fallback(prompt)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            return result
        except Exception as exc:
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if not _is_overloaded(exc):
                raise
            last_error = exc
    _LOG.error("[CODER] Tutti i modelli disponibili sono sovraccarichi; impossibile generare codice")
    raise CoderServiceOverloaded(OVERLOADED_MESSAGE) from last_error


class SandboxError(RuntimeError):
    pass


class SandboxUnavailable(SandboxError):
    pass


@dataclass(frozen=True)
class ExecutionResult:
    returncode: int
    stdout: str
    stderr: str


class DockerSandbox:
    """Run code without host mounts, network, privileges or a writable root."""

    def __init__(self, image: str = "python:3.11-slim", timeout: float = 15,
                 max_code_bytes: int = _MAX_CODE_BYTES):
        if not re.fullmatch(r"[a-z0-9][a-z0-9._/:@-]*", image):
            raise ValueError("Invalid container image")
        if timeout <= 0:
            raise ValueError("Sandbox timeout must be positive")
        if max_code_bytes <= 0:
            raise ValueError("Sandbox code size limit must be positive")
        self.image = image
        self.timeout = timeout
        self.max_code_bytes = max_code_bytes

    def run(self, code: str) -> ExecutionResult:
        if len(code.encode("utf-8")) > self.max_code_bytes:
            raise ValueError("Generated code exceeds the size limit")
        name = "jarvis-sandbox-" + uuid.uuid4().hex
        create = [
            "docker", "create", "--name", name, "--pull=never", "--network=none",
            "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
            "--pids-limit=32", "--memory=256m", "--cpus=0.5",
            "--user=65534:65534", "--tmpfs=/tmp:rw,noexec,nosuid,size=16m",
            "-i", self.image, "python", "-I", "-",
        ]
        created = False
        process = None
        try:
            try:
                with trusted_internal_subprocess():
                    subprocess.run(create, check=True, capture_output=True, timeout=30)
                created = True
            except subprocess.TimeoutExpired as exc:
                try:
                    with trusted_internal_subprocess():
                        subprocess.run(["docker", "rm", "-f", name], check=True,
                                       capture_output=True, timeout=30)
                except (OSError, subprocess.SubprocessError):
                    _LOG.warning("[AGENT] Verificare manualmente il container %s dopo timeout", name)
                raise SandboxError(f"Creazione sandbox scaduta; verificare il container {name}") from exc
            except (OSError, subprocess.SubprocessError) as exc:
                raise SandboxUnavailable(
                    "Sandbox Docker non disponibile: avviare Docker con il motore Linux "
                    "e preparare localmente l'immagine richiesta."
                ) from exc
            with trusted_internal_subprocess():
                process = subprocess.Popen(
                    ["docker", "start", "-a", "-i", name],
                    stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                )
            output: dict[str, bytearray] = {"stdout": bytearray(), "stderr": bytearray()}
            exceeded = threading.Event()
            io_errors: list[OSError] = []

            def read_stream(stream, key: str) -> None:
                try:
                    while True:
                        chunk = stream.read(4096)
                        if not chunk:
                            return
                        remaining = _MAX_OUTPUT_BYTES - len(output[key])
                        output[key].extend(chunk[:max(remaining, 0)])
                        if len(chunk) > remaining:
                            exceeded.set()
                except OSError as exc:
                    io_errors.append(exc)

            def write_input() -> None:
                try:
                    process.stdin.write(code.encode("utf-8"))
                    process.stdin.close()
                except BrokenPipeError:
                    pass
                except OSError as exc:
                    io_errors.append(exc)

            readers = [
                threading.Thread(target=read_stream, args=(process.stdout, "stdout"), daemon=True),
                threading.Thread(target=read_stream, args=(process.stderr, "stderr"), daemon=True),
            ]
            for reader in readers:
                reader.start()
            assert process.stdin is not None
            writer = threading.Thread(target=write_input, daemon=True)
            writer.start()
            deadline = time.monotonic() + self.timeout
            while process.poll() is None:
                if exceeded.is_set():
                    raise SandboxError("Output della sandbox troppo grande")
                if io_errors:
                    raise SandboxError("Errore di comunicazione con la sandbox") from io_errors[0]
                if time.monotonic() >= deadline:
                    raise SandboxError("Tempo di esecuzione della sandbox scaduto")
                time.sleep(0.02)
            for reader in readers:
                reader.join(timeout=2)
            writer.join(timeout=2)
            if any(reader.is_alive() for reader in readers) or writer.is_alive() or io_errors:
                raise SandboxError("Comunicazione con la sandbox incompleta")
            if exceeded.is_set():
                raise SandboxError("Output della sandbox troppo grande")
            return ExecutionResult(
                process.returncode,
                output["stdout"].decode("utf-8", "replace"),
                output["stderr"].decode("utf-8", "replace"),
            )
        finally:
            cleanup_error = None
            if created:
                try:
                    with trusted_internal_subprocess():
                        subprocess.run(["docker", "rm", "-f", name], check=True,
                                       capture_output=True, timeout=30)
                except (OSError, subprocess.SubprocessError) as exc:
                    cleanup_error = exc
            if process is not None and process.poll() is None:
                process.kill()
                process.wait(timeout=5)
            if cleanup_error is not None:
                raise SandboxError(f"Pulizia sandbox non riuscita: {name}") from cleanup_error


class LocalMathSandbox:
    """Run only the numeric subset interpreted by the trusted helper."""

    def run(self, code: str) -> ExecutionResult:
        if len(code.encode("utf-8")) > _MAX_CODE_BYTES:
            raise SandboxError("Codice rifiutato per motivi di sicurezza: programma troppo grande")
        filename = None
        try:
            with tempfile.NamedTemporaryFile(mode="w", encoding="utf-8", suffix=".py", delete=False) as file:
                filename = Path(file.name)
                file.write(code)
            try:
                with trusted_internal_subprocess():
                    result = subprocess.run(
                        [sys.executable, "-I", "-S", str(Path(__file__).with_name("safe_calculator.py")), str(filename)],
                        capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=5,
                    )
            except subprocess.TimeoutExpired as exc:
                raise SandboxError("Tempo di esecuzione del calcolo locale scaduto") from exc
            except OSError as exc:
                raise SandboxError("Impossibile avviare il calcolo locale") from exc
            if result.returncode == 2:
                raise SandboxError(result.stderr.strip() or "Codice rifiutato per motivi di sicurezza")
            return ExecutionResult(result.returncode, result.stdout, result.stderr)
        finally:
            if filename is not None:
                filename.unlink()


class CoderAgent:
    def __init__(self, *, generate: Callable[[str], str] = local_summarize,
                 sandbox: DockerSandbox | None = None,
                 fallback_generate: Callable[[str], str] | None = None):
        self.generate = generate
        self.sandbox = sandbox if sandbox is not None else DockerSandbox()
        self.fallback_generate = fallback_generate

    def solve(self, problem: str, progress: Callable[[str], None] | None = None,
              on_success: Callable[[ExecutionResult], None] | None = None,
              verifier: Callable[[str], ExecutionResult] | None = None,
              cancel_signal: CancelSignal | None = None) -> str:
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        if not isinstance(problem, str) or not problem.strip():
            raise ValueError("Problema richiesto")
        prompt = (
            ("Scrivi uno script Python autonomo per il problema seguente. "
             if verifier is None else "Correggi il file Python per il problema seguente. ")
            + "Rispondi soltanto con codice, senza markdown.\n" + problem.strip()
        )
        for attempt in range(1, 4):
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if progress:
                progress(f"Programmatore: tentativo {attempt} di 3")
            code = generate_with_backoff(
                prompt, self.generate, self.fallback_generate,
                cancel_signal=cancel_signal,
            )
            if not isinstance(code, str) or not code.strip():
                raise ValueError("Il modello non ha prodotto codice")
            code = re.sub(r"^```(?:python)?\s*\n|\n```\s*$", "", code.strip())
            _LOG.info("[AGENT] Esecuzione isolata, tentativo %d", attempt)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if verifier is not None:
                result = verifier(code)
            else:
                try:
                    result = self.sandbox.run(code)
                except SandboxUnavailable:
                    _LOG.warning("[AGENT] Docker non disponibile: uso del calcolatore locale limitato")
                    if progress:
                        progress("Programmatore: Docker non disponibile, uso del calcolatore locale limitato.")
                    result = LocalMathSandbox().run(code)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if result.returncode == 0:
                if on_success:
                    if cancel_signal is not None:
                        cancel_signal.raise_if_cancelled()
                    on_success(result)
                return code
            prompt = (
                "Correggi il codice seguente per il problema indicato. "
                "Rispondi soltanto con codice Python.\n"
                f"Problema: {problem}\nCodice:\n{code}\n"
                f"Errore:\n{result.stderr}\nOutput:\n{result.stdout}"
            )
        detail = result.stderr.strip() or result.stdout.strip() or f"codice di uscita {result.returncode}"
        raise RuntimeError(f"Il codice non è riuscito dopo 3 tentativi.\nUltimo errore:\n{detail}")
