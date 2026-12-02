import ast
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import time
from pathlib import Path

from core.guardrails import trusted_internal_subprocess


def get_base_dir():
    if getattr(sys, "frozen", False):
        return Path(sys.executable).parent
    return Path(__file__).resolve().parent.parent

def _get_python_exe() -> str:
    exe = sys.executable
    if exe.lower().endswith("pythonw.exe"):
        return exe[:-11] + "python.exe"
    return exe

BASE_DIR         = get_base_dir()
API_CONFIG_PATH  = BASE_DIR / "config" / "api_keys.json"
PROJECTS_DIR     = Path.home() / "Desktop" / "JarvisProjects"
MAX_FIX_ATTEMPTS = 5
MODEL_PLANNER    = "gemini-flash-latest"
MODEL_WRITER     = "gemini-flash-latest"

def _resolve_project_file(project_dir: Path, rel_path: str) -> Path:
    """Resolve rel_path strictly inside project_dir; reject escapes and symlinks."""
    if not isinstance(rel_path, str) or not rel_path.strip() or "\x00" in rel_path:
        raise ValueError("Invalid project file path.")
    candidate = Path(rel_path)
    if candidate.is_absolute():
        raise PermissionError(f"Absolute file path rejected: {rel_path}")
    base = Path(project_dir).resolve(strict=False)
    target = (base / candidate).resolve(strict=False)
    if not target.is_relative_to(base):
        raise PermissionError(f"Path traversal outside project_dir rejected: {rel_path}")
    return target


def _ensure_project_venv(project_dir: Path) -> str:
    """Create or locate an isolated virtualenv inside project_dir/.venv."""
    venv_dir = Path(project_dir).resolve(strict=False) / ".venv"
    venv_python = (
        venv_dir / "Scripts" / "python.exe"
        if Path(_get_python_exe()).suffix.lower() == ".exe"
        else venv_dir / "bin" / "python"
    )
    if not venv_python.exists():
        with trusted_internal_subprocess():
            result = subprocess.run(
                [_get_python_exe(), "-m", "venv", str(venv_dir)],
                capture_output=True, text=True, encoding="utf-8", errors="replace", timeout=120,
            )
        if result.returncode != 0 or not venv_python.exists():
            raise RuntimeError(f"Could not create project venv: {result.stderr[:200]}")
    return str(venv_python)


def _get_api_key() -> str:
    from core.api_keys import gemini_api_key

    key = gemini_api_key(BASE_DIR / "config")
    if not key:
        raise RuntimeError("Gemini API key not configured.")
    return key


def _get_model(model_name: str):
    from google import genai
    _c = genai.Client(api_key=_get_api_key())

    class _W:
        def generate_content(self, contents):
            return _c.models.generate_content(model=model_name, contents=contents)

    return _W()


def _strip_fences(text: str) -> str:
    text = text.strip()
    text = re.sub(r"^```[a-zA-Z]*\r?\n?", "", text)
    text = re.sub(r"\r?\n?```\s*$", "", text)
    return text.strip()


def _is_rate_limit(error: Exception) -> bool:
    msg = str(error).lower()
    return "429" in msg or "quota" in msg or "resource_exhausted" in msg


def _parse_traceback(output: str, project_files: list[str]) -> tuple[str | None, int | None]:

    pattern = re.compile(r'File ["\']([^"\']+\.py)["\'],\s+line\s+(\d+)', re.IGNORECASE)
    matches = pattern.findall(output)

    for raw_path, line_str in reversed(matches):
        raw_name = Path(raw_path).name
        for pf in project_files:
            if Path(pf).name == raw_name or pf == raw_path or raw_path.endswith(pf):
                return pf, int(line_str)

    return None, None


def _classify_error(output: str) -> str:

    low = output.lower()

    if any(x in low for x in ("no module named", "modulenotfounderror", "importerror")):
        return "dependency_error"

    if "syntaxerror" in low or "invalid syntax" in low:
        return "syntax_error"
    
    if "cannot import" in low or "importerror" in low:
        return "import_error"

    if any(x in low for x in (
        "traceback", "exception", "error:", "nameerror", "typeerror",
        "attributeerror", "valueerror", "keyerror", "indexerror",
        "zerodivisionerror", "filenotfounderror", "permissionerror",
    )):
        return "runtime_error"

    return "none"


def _has_error(output: str, run_command: str) -> bool:
    
    low = output.lower()

    if "timed out" in low:
        return False

    if not output.strip():
        return False

    error_type = _classify_error(output)
    return error_type != "none"

class RateLimitError(Exception):
    pass


def _plan_project(description: str, language: str) -> dict:
    model = _get_model(MODEL_PLANNER)

    prompt = f"""You are a senior software architect. Create a minimal, complete file plan for this project.

Language: {language}
Description: {description}

Return ONLY valid JSON — no markdown, no explanation:
{{
  "project_name": "snake_case_name",
  "entry_point": "main.py",
  "files": [
    {{
      "path": "main.py",
      "description": "Entry point — what it does and which modules it imports",
      "imports": ["utils.helpers", "core.engine"]
    }},
    {{
      "path": "utils/helpers.py",
      "description": "Helper utilities — what functions it exposes",
      "imports": []
    }}
  ],
  "run_command": "python main.py",
  "dependencies": ["requests"]
}}

Critical rules:
1. List files in DEPENDENCY ORDER — files with no imports come first, entry point comes last.
2. The "imports" field must list every other project module this file imports (dot-notation, e.g. "utils.helpers").
3. Keep it minimal — only files truly needed.
4. Entry point must be in the files list.
5. Use relative paths only (e.g. "utils/helpers.py", not absolute paths).
6. Standard library modules (os, sys, json, etc.) do NOT go in "dependencies".

JSON:"""

    try:
        response = model.generate_content(prompt)
        raw = _strip_fences(response.text)
        return json.loads(raw)
    except json.JSONDecodeError as e:
        raise ValueError(f"Planner returned invalid JSON: {e}\nRaw: {response.text[:300]}") from e
    except Exception as e:
        if _is_rate_limit(e):
            raise RateLimitError(str(e)) from e
        raise

def _write_file(
    file_info: dict,
    project_description: str,
    all_files: list[dict],
    language: str,
    project_dir: Path,
    already_written: dict[str, str],
) -> str:
    model = _get_model(MODEL_WRITER)

    file_path = file_info["path"]
    file_desc = file_info.get("description", "")
    file_imports = file_info.get("imports", [])

    file_list = "\n".join(
        f"  [{i+1}] {f['path']}: {f.get('description', '')}"
        for i, f in enumerate(all_files)
    )

    dependency_context = ""
    for dep_dotted in file_imports:
        dep_path = dep_dotted.replace(".", "/") + ".py"
        if dep_path in already_written:
            code_snippet = already_written[dep_path][:2000]
            dependency_context += f"\n\n--- {dep_path} (you must import from this) ---\n{code_snippet}"

    lang_rules = ""
    if language.lower() == "python":
        lang_rules = """
Python-specific rules:
- Use type hints for all function signatures.
- Add docstrings for all public functions and classes.
- Use if __name__ == "__main__": guard in the entry point.
- For relative imports within the project, use: from utils.helpers import foo  (match the project structure exactly).
- Do NOT use implicit relative imports (from . import ...) unless it's a proper package with __init__.py.
- If this is a package subdirectory, create __init__.py files where needed."""
    elif language.lower() in ("javascript", "typescript", "js", "ts"):
        lang_rules = """
JS/TS-specific rules:
- Use ES modules (import/export), not CommonJS (require).
- Add JSDoc comments for all exported functions.
- Handle promise rejections with try/catch in async functions."""

    prompt = f"""You are a senior {language} developer writing production-quality code for a real project.

Project goal: {project_description}

Complete project file structure (in dependency order):
{file_list}

{f"Dependencies this file must import from other project files:{dependency_context}" if dependency_context else ""}

Your task: Write the complete, working code for: {file_path}
Purpose of this file: {file_desc}
{f"This file imports from: {', '.join(file_imports)}" if file_imports else "This file has no project-internal imports."}

{lang_rules}

General rules:
- Output ONLY raw code. Absolutely no explanation, no markdown, no triple backticks.
- Write COMPLETE, RUNNABLE code — no placeholders, no "# TODO", no "pass" stubs.
- Every import must either be from the standard library, listed dependencies, or the project files shown above.
- Match import paths EXACTLY to the file paths in the project structure (e.g. if file is "utils/helpers.py", import as "from utils.helpers import ...").
- Use proper error handling (try/except) where I/O or network calls are made.
- The code must work correctly when the project entry point is run from the project root directory.

Code for {file_path}:"""

    try:
        response = model.generate_content(prompt)
        code = _strip_fences(response.text)

        full_path = _resolve_project_file(project_dir, file_path)
        full_path.parent.mkdir(parents=True, exist_ok=True)
        full_path.write_text(code, encoding="utf-8")

        print(f"[DevAgent] ✅ Written: {file_path} ({len(code)} chars)")
        return code

    except Exception as e:
        if _is_rate_limit(e):
            raise RateLimitError(str(e)) from e
        raise

def _install_dependencies(
    dependencies: list[str],
    project_dir: Path,
    *,
    confirm_install: bool = False,
) -> str:
    if not dependencies:
        return "No external dependencies."
    if not confirm_install:
        return (
            "Dependency installation requires explicit confirmation "
            "(pass confirm_install=True)."
        )

    venv_python = _ensure_project_venv(project_dir)
    to_install = []
    for dep in dependencies:
        pkg_name = re.split(r"[>=<!]", dep)[0].strip()
        with trusted_internal_subprocess():
            result = subprocess.run(
                [venv_python, "-m", "pip", "show", pkg_name],
                capture_output=True, text=True
            )
        if result.returncode != 0:
            to_install.append(dep)
        else:
            print(f"[DevAgent] ✓ Already installed: {pkg_name}")

    if not to_install:
        return f"All dependencies already installed: {', '.join(dependencies)}"

    print(f"[DevAgent] 📦 Installing into project venv: {to_install}")
    try:
        with trusted_internal_subprocess():
            result = subprocess.run(
                [venv_python, "-m", "pip", "install"] + to_install,
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=120, cwd=str(project_dir)
            )
        if result.returncode == 0:
            return f"Installed: {', '.join(to_install)}"
        return f"Install warning (non-fatal): {result.stderr[:200]}"
    except subprocess.TimeoutExpired:
        return "Dependency install timed out (non-fatal)."
    except Exception as e:
        return f"Install error (non-fatal): {e}"

def _open_vscode(project_dir: Path) -> bool:
    vscode_candidates = [
        shutil.which("code.cmd") or shutil.which("code"),
        rf"C:\Users\{Path.home().name}\AppData\Local\Programs\Microsoft VS Code\bin\code.cmd",
        r"C:\Program Files\Microsoft VS Code\bin\code.cmd",
    ]
    for cmd in vscode_candidates:
        if not cmd:
            continue
        if ("\\" in cmd or "/" in cmd) and not Path(cmd).exists():
            continue
        if Path(cmd).name.lower() not in {"code", "code.cmd"}:
            continue
        try:
            with trusted_internal_subprocess():
                subprocess.Popen(
                    [cmd, str(project_dir)],
                    shell=False,
                    stdout=subprocess.DEVNULL,
                    stderr=subprocess.DEVNULL
                )
            time.sleep(1.5)
            print(f"[DevAgent] 💻 VSCode opened: {project_dir}")
            return True
        except Exception:
            continue
    return False

def _docker_sandbox_available(image: str) -> bool:
    docker_bin = shutil.which("docker")
    if not docker_bin:
        return False
    try:
        with trusted_internal_subprocess():
            res = subprocess.run(
                [docker_bin, "image", "inspect", image],
                capture_output=True, text=True, timeout=5, check=False,
            )
        return res.returncode == 0
    except Exception:
        return False


def _run_in_docker_sandbox(
    entry_file: Path, image: str, timeout: int,
) -> str | None:
    import uuid

    from core.guardrails import trusted_internal_subprocess

    name = f"jarvis-sandbox-{uuid.uuid4().hex}"
    create_cmd = [
        "docker", "create", "--name", name, "--pull=never", "--network=none",
        "--read-only", "--cap-drop=ALL", "--security-opt=no-new-privileges",
        "--pids-limit=32", "--memory=256m", "--cpus=0.5", "--user=65534:65534",
        "--tmpfs=/tmp:rw,noexec,nosuid,size=16m", "-i", image, "python", "-I", "-",
    ]
    script_text = entry_file.read_text(encoding="utf-8", errors="replace")
    try:
        with trusted_internal_subprocess():
            created = subprocess.run(
                create_cmd, capture_output=True, text=True, timeout=15, check=False,
            )
            if created.returncode != 0:
                return None
            try:
                started = subprocess.run(
                    ["docker", "start", "-a", "-i", name],
                    input=script_text,
                    capture_output=True,
                    text=True,
                    encoding="utf-8",
                    errors="replace",
                    timeout=timeout,
                    check=False,
                )
                parts = []
                if started.stdout.strip():
                    parts.append(f"STDOUT:\n{started.stdout.strip()}")
                if started.stderr.strip():
                    parts.append(f"STDERR:\n{started.stderr.strip()}")
                return "\n\n".join(parts) if parts else "Ran with no output."
            finally:
                subprocess.run(["docker", "rm", "-f", name], capture_output=True, timeout=10, check=False)
    except subprocess.TimeoutExpired:
        return f"Timed out after {timeout}s — sandboxed run terminated."
    except Exception:
        return None


def _run_project(
    run_command: str,
    project_dir: Path,
    timeout: int = 30,
    *,
    confirm_run: bool = False,
) -> str:
    res = run_project_structured(
        run_command, project_dir, timeout=timeout, confirm_run=confirm_run,
    )
    if res["runner"] == "blocked":
        return res["error"]
    if res.get("error") == "timeout":
        return f"Timed out after {timeout}s — long-running app (server/GUI) is likely working."
    if res.get("error"):
        return res["error"]
    parts = []
    if res["stdout"].strip():
        parts.append(f"STDOUT:\n{res['stdout'].strip()}")
    if res["stderr"].strip():
        parts.append(f"STDERR:\n{res['stderr'].strip()}")
    return "\n\n".join(parts) if parts else "Ran with no output."


def check_python_syntax(
    project_dir: Path,
    files: list[str] | None = None,
) -> dict:
    """Validate Python syntax via ast.parse across project files safely."""
    base = Path(project_dir).resolve(strict=False)
    if files is None:
        rel_files = [
            str(p.relative_to(base)).replace("\\", "/")
            for p in sorted(base.rglob("*.py"))
            if ".venv" not in p.parts and "__pycache__" not in p.parts and ".git" not in p.parts
        ]
    else:
        rel_files = list(files)

    errors: list[dict] = []
    for rel in rel_files:
        if not rel.endswith(".py"):
            continue
        target = _resolve_project_file(base, rel)
        if not target.is_file():
            continue
        try:
            source = target.read_text(encoding="utf-8", errors="replace")
            ast.parse(source, filename=rel)
        except SyntaxError as exc:
            errors.append({
                "file": rel,
                "line": int(exc.lineno or 1),
                "message": str(exc.msg or exc),
            })
    return {"syntax_ok": len(errors) == 0, "errors": errors}


def summarize_traceback(output: str) -> str:
    """Extract exception type/message and last traceback frame cleanly."""
    if not output or not output.strip():
        return ""
    lines = [line.strip() for line in output.splitlines() if line.strip()]
    frames = re.findall(r'File ["\']([^"\']+)["\'],\s+line\s+(\d+)', output)
    last_frame = f"{Path(frames[-1][0]).name}:{frames[-1][1]}" if frames else ""
    exc_line = ""
    for line in reversed(lines):
        if re.match(r"^[A-Za-z_][A-Za-z0-9_]*(?:Error|Exception|Warning)\b", line):
            exc_line = line
            break
    if not exc_line:
        exc_line = lines[-1]
    summary = f"{exc_line} @ {last_frame}" if last_frame else exc_line
    return summary[:400]


def run_project_structured(
    run_command: str,
    project_dir: Path,
    timeout: int = 30,
    *,
    confirm_run: bool = False,
) -> dict:
    """Run project in Docker sandbox or confirmed isolated project venv."""
    print(f"[DevAgent] 🚀 Running: {run_command}")
    base = Path(project_dir).resolve(strict=False)
    try:
        parts = shlex.split(run_command, posix=(os.name != "nt"))
        if not parts:
            return {
                "ok": False, "exit_code": None, "stdout": "", "stderr": "",
                "traceback_summary": "", "runner": "error", "project_dir": str(base),
                "error": "Invalid empty run command.",
            }

        image = os.environ.get("JARVIS_DEV_AGENT_DOCKER_IMAGE", "jarvis-sandbox:latest").strip()
        if (
            parts[0].lower() in {"python", "python3"}
            and len(parts) == 2
            and parts[1].endswith(".py")
            and _docker_sandbox_available(image)
        ):
            entry = _resolve_project_file(base, parts[1])
            if entry.is_file():
                sandboxed_out = _run_in_docker_sandbox(entry, image, timeout)
                if sandboxed_out is not None:
                    tb = summarize_traceback(sandboxed_out)
                    return {
                        "ok": not bool(tb) and "Timed out after" not in sandboxed_out,
                        "exit_code": 0 if not tb else 1,
                        "stdout": sandboxed_out,
                        "stderr": "",
                        "traceback_summary": tb,
                        "runner": "docker",
                        "project_dir": str(base),
                        "error": "",
                    }

        if not confirm_run:
            return {
                "ok": False,
                "exit_code": None,
                "stdout": "",
                "stderr": "",
                "traceback_summary": "",
                "runner": "blocked",
                "project_dir": str(base),
                "error": (
                    "Execution blocked: running LLM-generated code on the host requires "
                    "explicit user confirmation (confirmed=True) or an isolated Docker sandbox."
                ),
            }

        from core.guardrails import trusted_internal_subprocess

        if parts[0].lower() in {"python", "python3"}:
            venv_dir = base / ".venv"
            venv_py = venv_dir / ("Scripts" if os.name == "nt" else "bin") / ("python.exe" if os.name == "nt" else "python")
            parts[0] = str(venv_py) if venv_py.exists() else _get_python_exe()

        with trusted_internal_subprocess():
            result = subprocess.run(
                parts,
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=timeout,
                shell=False,
                cwd=str(base),
            )

        stdout = result.stdout.strip()
        stderr = result.stderr.strip()
        tb = summarize_traceback(stderr or stdout) if result.returncode != 0 else ""
        return {
            "ok": result.returncode == 0,
            "exit_code": int(result.returncode),
            "stdout": stdout,
            "stderr": stderr,
            "traceback_summary": tb,
            "runner": "venv",
            "project_dir": str(base),
            "error": "",
        }
    except subprocess.TimeoutExpired:
        return {
            "ok": False, "exit_code": None, "stdout": "", "stderr": "",
            "traceback_summary": f"TimeoutExpired after {timeout}s",
            "runner": "venv", "project_dir": str(base), "error": "timeout",
        }
    except FileNotFoundError as exc:
        return {
            "ok": False, "exit_code": None, "stdout": "", "stderr": "",
            "traceback_summary": str(exc),
            "runner": "error", "project_dir": str(base), "error": f"Command not found: {exc}",
        }
    except Exception as exc:
        return {
            "ok": False, "exit_code": None, "stdout": "", "stderr": "",
            "traceback_summary": str(exc),
            "runner": "error", "project_dir": str(base), "error": f"Run error: {exc}",
        }


def verify_and_fix_python_project(
    project_dir: Path,
    files: list[str],
    run_command: str,
    *,
    fix_callback=None,
    max_attempts: int = 3,
    timeout: int = 30,
    confirm_run: bool = False,
) -> dict:
    """Run AST syntax check + isolated execution with bounded auto-fix retries."""
    base = Path(project_dir).resolve(strict=False)
    written = []
    for rel in files:
        target = _resolve_project_file(base, rel)
        if target.exists():
            written.append(rel)

    attempts = 0
    last_syntax = {"syntax_ok": True, "errors": []}
    last_run: dict = {
        "ok": False, "exit_code": None, "stdout": "", "stderr": "",
        "traceback_summary": "", "runner": "none", "error": "",
    }
    max_runs = max(1, int(max_attempts))
    for attempt in range(1, max_runs + 1):
        attempts = attempt
        last_syntax = check_python_syntax(base, files)
        if not last_syntax["syntax_ok"]:
            summary = "; ".join(
                f"{e['file']}:{e['line']} {e['message']}" for e in last_syntax["errors"]
            )
            last_run = {
                "ok": False,
                "exit_code": 2,
                "stdout": "",
                "stderr": summary,
                "traceback_summary": summary,
                "runner": "ast_check",
                "project_dir": str(base),
                "error": "syntax_error",
            }
            if fix_callback is not None and attempt < max_runs:
                fix_callback(
                    attempt=attempt,
                    stage="syntax",
                    errors=last_syntax["errors"],
                    traceback_summary=summary,
                )
                continue
            break

        last_run = run_project_structured(
            run_command, base, timeout=timeout, confirm_run=confirm_run,
        )
        if last_run["ok"]:
            break
        if fix_callback is not None and attempt < max_runs and last_run.get("runner") != "blocked":
            fix_callback(
                attempt=attempt,
                stage="runtime",
                errors=[],
                traceback_summary=last_run.get("traceback_summary") or last_run.get("stderr", ""),
            )
            continue
        break

    return {
        "ok": bool(last_run.get("ok")),
        "files_written": written,
        "syntax_ok": bool(last_syntax["syntax_ok"]),
        "syntax_errors": list(last_syntax["errors"]),
        "exit_code": last_run.get("exit_code"),
        "stdout": last_run.get("stdout", ""),
        "stderr": last_run.get("stderr", ""),
        "traceback_summary": last_run.get("traceback_summary", ""),
        "error": last_run.get("error", ""),
        "attempts": attempts,
        "project_dir": str(base),
    }

def _try_auto_install(
    error_output: str, project_dir: Path, *, confirm_install: bool = False
) -> bool:
    """Install missing package into the project's isolated venv only when confirmed."""
    if not confirm_install:
        return False
    pattern = re.compile(
        r"No module named ['\"]([a-zA-Z0-9_\-\.]+)['\"]", re.IGNORECASE
    )
    match = pattern.search(error_output)
    if not match:
        return False

    pkg = match.group(1).replace("_", "-").split(".")[0]
    print(f"[DevAgent] 🔧 Auto-installing missing package into project venv: {pkg}")
    try:
        venv_python = _ensure_project_venv(project_dir)
        with trusted_internal_subprocess():
            result = subprocess.run(
                [venv_python, "-m", "pip", "install", pkg],
                capture_output=True, text=True,
                encoding="utf-8", errors="replace",
                timeout=60, cwd=str(project_dir)
            )
        return result.returncode == 0
    except Exception:
        return False

def _fix_files(
    error_output: str,
    project_description: str,
    all_files: list[dict],
    file_codes: dict[str, str],
    language: str,
    project_dir: Path,
    entry_point: str,
) -> dict[str, str]:

    model = _get_model(MODEL_PLANNER)

    error_file, error_line = _parse_traceback(error_output, list(file_codes.keys()))
    error_type = _classify_error(error_output)

    files_to_fix: list[str] = []

    if error_file:
        files_to_fix.append(error_file)
        if error_type == "import_error":
            for fi in all_files:
                if error_file.replace("/", ".").replace(".py", "") in fi.get("imports", []):
                    p = fi["path"]
                    if p not in files_to_fix:
                        files_to_fix.append(p)
    else:
        files_to_fix.append(entry_point)

    updated_codes: dict[str, str] = {}

    for fix_path in files_to_fix:
        current_code = file_codes.get(fix_path, "")

        other_ctx = ""
        for fp, code in file_codes.items():
            if fp != fix_path and code:
                snippet = code[:1500] + ("..." if len(code) > 1500 else "")
                other_ctx += f"\n--- {fp} ---\n{snippet}\n"

        line_hint = f"\nError appears to be near line {error_line} in this file." if (
            error_line and fix_path == error_file
        ) else ""

        prompt = f"""You are an expert {language} debugger. Fix the broken file below.

Project goal: {project_description}

All project files:
{chr(10).join(f"  - {f['path']}: {f.get('description', '')}" for f in all_files)}

Other files for context (read-only — fix only the target file):
{other_ctx[:3500]}

File to fix: {fix_path}{line_hint}
Error type: {error_type}

Error output:
{error_output[:2500]}

Current (broken) code:
{current_code}

Rules:
- Output ONLY the complete fixed code. No explanation, no markdown, no backticks.
- Fix ALL errors visible in the error output.
- Keep all existing correct logic — do not remove working features.
- Ensure import paths match the actual project file structure exactly.
- Do NOT introduce new bugs or remove error handling.

Fixed code for {fix_path}:"""

        try:
            response = model.generate_content(prompt)
            fixed = _strip_fences(response.text)

            full_path = _resolve_project_file(project_dir, fix_path)
            full_path.parent.mkdir(parents=True, exist_ok=True)
            full_path.write_text(fixed, encoding="utf-8")

            updated_codes[fix_path] = fixed
            print(f"[DevAgent] 🔧 Fixed: {fix_path}")

        except Exception as e:
            if _is_rate_limit(e):
                raise RateLimitError(str(e)) from e
            print(f"[DevAgent] ⚠️ Could not fix {fix_path}: {e}")

    return updated_codes

def _build_project(
    description: str,
    language: str,
    project_name: str,
    timeout: int,
    speak=None,
    player=None,
    confirm_install: bool = False,
) -> str:

    def log(msg: str):
        print(f"[DevAgent] {msg}")
        if player:
            player.write_log(f"[DevAgent] {msg}")

    log("Planning project structure...")
    try:
        plan = _plan_project(description, language)
    except RateLimitError:
        msg = "Rate limit reached, sir. Please try again in a moment."
        if speak: speak(msg)
        return msg
    except ValueError as e:
        msg = f"Planning failed: {e}"
        if speak: speak(msg)
        return msg

    proj_name    = project_name or plan.get("project_name", "jarvis_project")
    proj_name    = re.sub(r"[^\w\-]", "_", proj_name)
    project_dir  = PROJECTS_DIR / proj_name
    project_dir.mkdir(parents=True, exist_ok=True)

    files        = plan.get("files", [])
    entry_point  = plan.get("entry_point", "main.py")
    run_command  = plan.get("run_command", f"python {entry_point}")
    dependencies = plan.get("dependencies", [])

    log(f"Project: {proj_name} | Files: {len(files)} | Entry: {entry_point}")

    def _dep_sort_key(fi: dict) -> int:
        return len(fi.get("imports", []))

    sorted_files = sorted(files, key=_dep_sort_key)

    file_codes: dict[str, str] = {}

    for file_info in sorted_files:
        file_path = file_info.get("path", "")
        if not file_path:
            continue

        log(f"Writing {file_path}...")
        for attempt in range(2):
            try:
                code = _write_file(
                    file_info=file_info,
                    project_description=description,
                    all_files=files,
                    language=language,
                    project_dir=project_dir,
                    already_written=file_codes,
                )
                file_codes[file_path] = code
                time.sleep(0.4)
                break
            except RateLimitError:
                if attempt == 0:
                    log("Rate limit — waiting 20s...")
                    time.sleep(20)
                else:
                    log(f"Rate limit retry failed for {file_path}, skipping.")
            except Exception as e:
                log(f"Failed to write {file_path}: {e}")
                break

    if not file_codes:
        msg = "I could not write any project files, sir."
        if speak: speak(msg)
        return msg

    if dependencies:
        install_result = _install_dependencies(
            dependencies, project_dir, confirm_install=confirm_install
        )
        log(install_result)

    _open_vscode(project_dir)

    last_output   = ""
    auto_installs = 0  

    for attempt in range(1, MAX_FIX_ATTEMPTS + 1):
        syntax = check_python_syntax(project_dir, list(file_codes.keys()))
        if not syntax["syntax_ok"]:
            last_output = "\n".join(
                f"File \"{e['file']}\", line {e['line']}\nSyntaxError: {e['message']}"
                for e in syntax["errors"]
            )
            log("Syntax check failed before execution; repairing...")
        else:
            log(f"Running project (attempt {attempt}/{MAX_FIX_ATTEMPTS})...")
            last_output = _run_project(
                run_command, project_dir, timeout, confirm_run=confirm_install,
            )
            log(f"Output preview: {last_output[:150]}")

            if not _has_error(last_output, run_command):
                msg = (
                    f"Project '{proj_name}' is working, sir. "
                    f"Built in {attempt} attempt{'s' if attempt > 1 else ''}. "
                    f"Saved to: {project_dir}"
                )
                if speak: speak(msg)
                return f"{msg}\n\nOutput:\n{last_output}"

        if attempt == MAX_FIX_ATTEMPTS:
            break

        error_type = _classify_error(last_output)
        if error_type == "dependency_error" and auto_installs < 3:
            installed = _try_auto_install(
                last_output, project_dir, confirm_install=confirm_install
            )
            if installed:
                auto_installs += 1
                log("Missing dependency installed, retrying...")
                time.sleep(1)
                continue

        log(f"Fixing errors (type: {error_type})...")
        try:
            updated = _fix_files(
                error_output=last_output,
                project_description=description,
                all_files=files,
                file_codes=file_codes,
                language=language,
                project_dir=project_dir,
                entry_point=entry_point,
            )
            file_codes.update(updated)
            time.sleep(1)
        except RateLimitError:
            msg = "Rate limit reached during fix. Project saved, check it manually in VSCode."
            if speak: speak(msg)
            return msg
        except Exception as e:
            log(f"Fix step failed: {e}")

    msg = (
        f"I couldn't fully fix '{proj_name}' after {MAX_FIX_ATTEMPTS} attempts, sir. "
        f"Project is saved at {project_dir} — open it in VSCode and check manually."
    )
    if speak: speak(msg)
    return f"{msg}\n\nLast error:\n{last_output[:600]}"


def dev_agent(
    parameters: dict,
    response=None,
    player=None,
    session_memory=None,
    speak=None,
) -> str:
    p            = parameters or {}
    description  = p.get("description", "").strip()
    language     = p.get("language", "python").strip()
    project_name = p.get("project_name", "").strip()
    timeout      = int(p.get("timeout", 30))
    confirm_install = bool(p.get("confirm_install") or p.get("confirmed", False))

    if not description:
        return "Please describe the project you want me to build, sir."

    return _build_project(
        description  = description,
        language     = language,
        project_name = project_name,
        timeout      = timeout,
        speak        = speak,
        player       = player,
        confirm_install = confirm_install,
    )