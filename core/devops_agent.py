"""GitHub issue workflow using an isolated clone and sandboxed Python tests."""
from __future__ import annotations

import base64
import io
import os
import re
import subprocess
import tempfile
import zipfile
from pathlib import Path, PurePosixPath

from github import Auth, Github
from github.GithubException import GithubException
from requests import RequestException

from core.cancel_signal import CancelSignal, CommandCancelled
from core.coder_agent import CoderAgent, DockerSandbox, ExecutionResult, SandboxError
from core.env_config import load_env_file
from core.guardrails import redact_sensitive

_BASE = Path(__file__).resolve().parents[1]
_REPO = re.compile(r"[A-Za-z0-9][A-Za-z0-9-]{0,38}/[A-Za-z0-9_.-]+")
_MAX_TEST_INPUT_BYTES = 16 * 1024 * 1024
_MAX_TEST_SCRIPT_BYTES = 24 * 1024 * 1024


def _process_env() -> dict[str, str]:
    names = {
        "PATH", "SYSTEMROOT", "WINDIR", "SYSTEMDRIVE", "COMSPEC",
        "TEMP", "TMP", "HOME", "USERPROFILE", "LOCALAPPDATA", "LANG", "LC_ALL",
        "GIT_AUTHOR_NAME", "GIT_AUTHOR_EMAIL", "GIT_COMMITTER_NAME", "GIT_COMMITTER_EMAIL",
    }
    return {key: value for key, value in os.environ.items() if key.upper() in names}


def _repository(value: object) -> str:
    if not isinstance(value, str) or not _REPO.fullmatch(value) or any(
        part in {".", ".."} for part in value.split("/")
    ):
        raise ValueError("Repository GitHub non valido: usare owner/repository.")
    return value


def _issue_number(value: object) -> int:
    if isinstance(value, bool) or not isinstance(value, int) or value < 1:
        raise ValueError("Il numero della issue deve essere un intero positivo.")
    return value


def _token() -> str:
    load_env_file(_BASE / ".env")
    token = os.environ.get("GITHUB_TOKEN", "").strip()
    if not token:
        from core.jarvis_runtime import get_runtime

        token = get_runtime().connectors.access_token("github") or ""
    if not token:
        raise RuntimeError(
            "Token GitHub mancante: configura GITHUB_TOKEN o collega GitHub. "
            "JARVIS_GITHUB_CLIENT_SECRET è un segreto OAuth, non un access token."
        )
    return token


class DevOpsAgent:
    def __init__(self, *, token: str | None = None, github=None, coder=None):
        self._token = token if token is not None else _token()
        if not self._token or any(char in self._token for char in "\r\n\0"):
            raise ValueError("Token GitHub mancante o non valido.")
        self._github = github if github is not None else Github(auth=Auth.Token(self._token))
        self._coder = coder if coder is not None else CoderAgent()

    def _git(self, repo_path: Path, *args: str, hooks: Path,
             identity: tuple[str, str] | None = None) -> str:
        env = _process_env()
        env.update({
            "GIT_TERMINAL_PROMPT": "0",
            "GIT_CONFIG_NOSYSTEM": "1",
            "GIT_CONFIG_GLOBAL": os.devnull,
            "GIT_CONFIG_COUNT": "1",
            "GIT_CONFIG_KEY_0": "http.https://github.com/.extraheader",
            "GIT_CONFIG_VALUE_0": f"Authorization: Bearer {self._token}",
        })
        if identity:
            name, email = identity
            env.update(GIT_AUTHOR_NAME=name, GIT_COMMITTER_NAME=name,
                       GIT_AUTHOR_EMAIL=email, GIT_COMMITTER_EMAIL=email)
        try:
            result = subprocess.run(
                ["git", "-c", f"core.hooksPath={hooks}", *args],
                cwd=repo_path, env=env, capture_output=True, text=True,
                encoding="utf-8", errors="replace", timeout=120, check=True,
            )
        except subprocess.CalledProcessError as exc:
            detail = (exc.stderr or "").replace(self._token, "[REDACTED]")
            raise RuntimeError(f"Git {args[0]} non riuscito: {detail.strip()[:1000]}") from None
        except (OSError, subprocess.TimeoutExpired) as exc:
            raise RuntimeError(f"Git {args[0]} non disponibile o scaduto ({type(exc).__name__}).") from None
        return result.stdout

    def _identity(self) -> tuple[str, str]:
        values = []
        for field in ("name", "email"):
            value = os.environ.get(f"GIT_AUTHOR_{field.upper()}", "").strip()
            if not value:
                try:
                    result = subprocess.run(
                        ["git", "config", "--global", "--get", f"user.{field}"],
                        env=_process_env(), capture_output=True, text=True,
                        encoding="utf-8", errors="replace", timeout=10, check=True,
                    )
                except (OSError, subprocess.SubprocessError):
                    raise RuntimeError(f"Configura Git user.{field} prima di creare una PR.") from None
                value = result.stdout.strip()
            if not value or "\n" in value or "\r" in value:
                raise RuntimeError(f"Git user.{field} non valido.")
            values.append(value)
        return values[0], values[1]

    def analyze_issue(self, repo_name: str, issue_number: int) -> dict:
        repo_name, issue_number = _repository(repo_name), _issue_number(issue_number)
        try:
            issue = self._github.get_repo(repo_name).get_issue(issue_number)
            if issue.pull_request is not None:
                raise ValueError("Il numero indicato identifica una pull request, non una issue.")
            return {
                "title": issue.title,
                "description": issue.body or "",
                "labels": [label.name for label in issue.labels],
            }
        except GithubException as exc:
            raise RuntimeError(f"Lettura issue GitHub non riuscita (HTTP {exc.status}).") from None
        except (RequestException, OSError) as exc:
            raise RuntimeError(f"Lettura issue GitHub non riuscita ({type(exc).__name__}).") from None

    def create_and_push_branch(
        self, repo_path: Path, branch_name: str, file_paths: list[str], commit_msg: str,
        cancel_signal: CancelSignal | None = None,
    ) -> None:
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        repo_path = Path(repo_path).resolve()
        if not re.fullmatch(r"fix/issue-[1-9][0-9]*", branch_name):
            raise ValueError("Nome branch non valido.")
        if not file_paths:
            raise ValueError("Nessun file da includere nel commit.")
        for path in file_paths:
            _safe_file(repo_path, path)
        identity = self._identity()
        with tempfile.TemporaryDirectory(prefix="jarvis-git-hooks-") as directory:
            hooks = Path(directory)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if self._git(repo_path, "diff", "--cached", "--name-only", hooks=hooks).strip():
                raise RuntimeError("L'indice Git contiene già modifiche: operazione interrotta.")
            reference = f"refs/heads/{branch_name}"
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            if self._git(repo_path, "ls-remote", "--heads", "origin", reference, hooks=hooks).strip():
                raise RuntimeError(f"Il branch remoto {branch_name} esiste già; nessuna modifica inviata.")
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            self._git(repo_path, "checkout", "-b", branch_name, hooks=hooks)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            self._git(repo_path, "add", "--", *file_paths, hooks=hooks)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            self._git(repo_path, "commit", "-m", commit_msg, hooks=hooks, identity=identity)
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            self._git(repo_path, "push", f"--force-with-lease={reference}:", "origin", branch_name, hooks=hooks)

    def open_pull_request(self, repo_name: str, branch_name: str, title: str, body: str) -> str:
        repo_name = _repository(repo_name)
        if not re.fullmatch(r"fix/issue-[1-9][0-9]*", branch_name):
            raise ValueError("Nome branch non valido.")
        pr = self._github.get_repo(repo_name).create_pull(
            title=title, body=body, head=branch_name, base="main",
        )
        return pr.html_url

    def fix_issue(
        self,
        repo_name: str,
        issue_number: int,
        progress=None,
        cancel_signal: CancelSignal | None = None,
    ) -> str:
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        repo_name, issue_number = _repository(repo_name), _issue_number(issue_number)
        issue = self.analyze_issue(repo_name, issue_number)
        if cancel_signal is not None:
            cancel_signal.raise_if_cancelled()
        branch = f"fix/issue-{issue_number}"
        with tempfile.TemporaryDirectory(prefix="jarvis-devops-") as directory:
            root = Path(directory)
            hooks = root / "hooks"
            hooks.mkdir()
            checkout = root / "repo"
            self._git(root, "clone", "--branch", "main", "--single-branch",
                      f"https://github.com/{repo_name}.git", str(checkout), hooks=hooks)
            tracked = self._git(checkout, "ls-files", "-z", hooks=hooks).split("\0")
            files = [path for path in tracked if path.endswith(".py")]
            if not files:
                raise RuntimeError("Nessun file Python tracciato nel repository.")
            if sum(len(path) + 1 for path in files) > 30000:
                raise RuntimeError("Troppi file Python per individuare il file da correggere in sicurezza.")
            mentioned = [path for path in files if path in issue["description"] or path in issue["title"]]
            if len(mentioned) == 1:
                target = mentioned[0]
            else:
                answer = self._coder.generate(
                    "Scegli un solo file Python da correggere per la issue. "
                    "Rispondi esclusivamente con il percorso esatto dall'elenco; "
                    "se non è possibile scegliere rispondi IMPOSSIBILE.\n"
                    f"Issue: {issue['title']}\n{issue['description']}\nFile:\n" + "\n".join(files)
                ).strip().strip("`")
                if answer not in files:
                    raise RuntimeError("Impossibile individuare un unico file Python da correggere.")
                target = answer
            destination = _safe_file(checkout, target)
            source = destination.read_text(encoding="utf-8")
            if len(source.encode("utf-8")) > 65536:
                raise RuntimeError("Il file selezionato è troppo grande per la correzione isolata.")
            if redact_sensitive(source) != source:
                raise RuntimeError("Il file selezionato sembra contenere credenziali: operazione interrotta.")
            if progress:
                progress(f"Programmatore: correzione di {target}")
            def verify(code: str) -> ExecutionResult:
                if cancel_signal is not None:
                    cancel_signal.raise_if_cancelled()
                if redact_sensitive(code) != code:
                    raise SandboxError("Il codice generato sembra contenere credenziali: operazione interrotta.")
                if source == code or source.rstrip() == code.rstrip():
                    return ExecutionResult(1, "", "Il codice generato non modifica il file selezionato.")
                destination.write_text(code + "\n", encoding="utf-8")
                return _run_tests_in_sandbox(checkout, tracked, target, progress)
            try:
                problem = (
                    f"Correggi questa issue nel file {target}. Restituisci il file Python completo, "
                    "senza eliminare funzionalità non correlate.\n"
                    f"Titolo: {issue['title']}\nDescrizione: {issue['description']}\n"
                    f"Contenuto attuale:\n{source}"
                )
                if cancel_signal is not None:
                    self._coder.solve(
                        problem,
                        progress=progress,
                        verifier=verify,
                        cancel_signal=cancel_signal,
                    )
                else:
                    self._coder.solve(problem, progress=progress, verifier=verify)
            except SandboxError:
                raise
            except CommandCancelled:
                raise
            except RuntimeError:
                raise RuntimeError("Correzione non riuscita dopo tre tentativi; nessuna PR creata.") from None
            if cancel_signal is not None:
                self.create_and_push_branch(
                    checkout,
                    branch,
                    [target],
                    f"fix: resolve issue {issue_number}",
                    cancel_signal=cancel_signal,
                )
            else:
                self.create_and_push_branch(
                    checkout, branch, [target], f"fix: resolve issue {issue_number}"
                )
            if cancel_signal is not None:
                cancel_signal.raise_if_cancelled()
            try:
                return self.open_pull_request(
                    repo_name, branch, f"Fix issue #{issue_number}: {issue['title']}",
                    f"Closes #{issue_number}\n\nCorrezione generata e verificata da Jarvis.",
                )
            except (GithubException, RequestException, OSError) as exc:
                raise RuntimeError(
                    f"Branch {branch} pubblicato, ma apertura PR non riuscita "
                    f"({type(exc).__name__}); verificare GitHub prima di riprovare."
                ) from None


def _safe_file(root: Path, name: str) -> Path:
    path = PurePosixPath(name)
    if (path.is_absolute() or ".." in path.parts or "\\" in name
            or not path.parts or path.suffix != ".py"
            or any(part.startswith(".") for part in path.parts)):
        raise ValueError("Percorso del file non consentito.")
    destination = root.joinpath(*path.parts)
    if any(part.is_symlink() for part in [destination, *destination.parents] if part != root.parent):
        raise ValueError("I collegamenti simbolici non sono consentiti.")
    if not destination.is_file() or not destination.resolve().is_relative_to(root.resolve()):
        raise ValueError("File non presente nel repository.")
    return destination


def _run_tests_in_sandbox(checkout: Path, tracked: list[str], target: str,
                          progress=None) -> ExecutionResult:
    tests = [name for name in tracked if name.endswith(".py") and (
        PurePosixPath(name).name.startswith("test_")
        or PurePosixPath(name).name.endswith("_test.py")
    )]
    archive = io.BytesIO()
    total_size = 0
    with zipfile.ZipFile(archive, "w", compression=zipfile.ZIP_DEFLATED) as zipped:
        for name in tracked:
            if not name:
                continue
            relative = PurePosixPath(name)
            if relative.is_absolute() or ".." in relative.parts or "\\" in name:
                raise RuntimeError("Percorso tracciato non sicuro.")
            source = checkout.joinpath(*relative.parts)
            if source.is_symlink() or not source.is_file():
                raise RuntimeError("Il repository contiene file non supportati per i test isolati.")
            total_size += source.stat().st_size
            if total_size > _MAX_TEST_INPUT_BYTES:
                raise RuntimeError("Repository troppo grande per i test nella sandbox isolata.")
            zipped.writestr(name, source.read_bytes())
    payload = base64.b64encode(archive.getvalue()).decode("ascii")
    if progress:
        progress("Programmatore: verifica del codice nella sandbox Docker.")
    script = (
        "import base64, io, os, subprocess, sys, zipfile\n"
        f"data = base64.b64decode({payload!r})\n"
        "os.mkdir('/tmp/project')\n"
        "zipfile.ZipFile(io.BytesIO(data)).extractall('/tmp/project')\n"
        "os.chdir('/tmp/project')\n"
        f"compile(open({target!r}, encoding='utf-8').read(), {target!r}, 'exec')\n"
    )
    if tests:
        script += "sys.exit(subprocess.run([sys.executable, '-m', 'pytest', '-q']).returncode)\n"
    image = os.environ.get("JARVIS_DEVOPS_TEST_IMAGE", "python:3.11-slim")
    result = DockerSandbox(image=image, timeout=120, max_code_bytes=_MAX_TEST_SCRIPT_BYTES).run(script)
    if "No module named pytest" in result.stderr:
        raise SandboxError(
            "Test non eseguiti: l'immagine Docker deve contenere pytest e le dipendenze del progetto."
        )
    return result
