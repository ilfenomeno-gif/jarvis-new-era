"""Workspace organisation shared by the supervisor, run_swarm and fs_sandbox.

Every project lives in ``workspace/Projects/<YYYY-MM-DD>_<name>/`` with a README and a few
sub-folders chosen from the kind of goal; ``workspace/INDEX.md`` lists them all with a link to
the report. Files written straight into the workspace root are filed under ``Projects/Misc/``
(see FsSandbox.redirect_root_file).
"""

from __future__ import annotations

import json
import os
import re
import tempfile
import threading
from datetime import datetime
from pathlib import Path
from urllib.parse import quote

PROJECTS_DIR = "Projects"
INDEX_NAME = "INDEX.md"

STRUCTURES: dict[str, dict[str, str]] = {
    "code": {
        "src": "codice sorgente del progetto",
        "docs": "documentazione e note tecniche",
        "assets": "immagini, dati e altre risorse statiche",
    },
    "research": {
        "sources": "fonti consultate (link, estratti, appunti)",
        "drafts": "bozze e materiale di lavoro",
        "final": "risultato finale pronto da leggere",
    },
    "general": {},
}
_KIND_ALIASES = {"codice": "code", "ricerca": "research"}

_CODE_RE = re.compile(
    r"\b(?:crea(?:re)?\s+un\s+sito|sito\s+web|scrivi(?:re)?\s+(?:del\s+|il\s+)?codice|codice|app|applicazione|"
    r"script|programma|implementa\w*|web\s*app|website|write\s+code|source\s+code)\b",
    re.IGNORECASE,
)
_RESEARCH_RE = re.compile(
    r"\b(?:ricerc\w*|report|research|analisi|approfondiment\w*|survey)\b", re.IGNORECASE
)

_index_lock = threading.Lock()
_DATE_PREFIX_RE = re.compile(r"^(\d{4}-\d{2}-\d{2})_")


def classify(goal: str, kind: str | None = None) -> str:
    """'code', 'research' or 'general'; an explicit ``kind`` wins over keyword detection."""
    explicit = _KIND_ALIASES.get(str(kind or "").strip().lower(), str(kind or "").strip().lower())
    if explicit in STRUCTURES:
        return explicit
    if _CODE_RE.search(goal or ""):
        return "code"
    if _RESEARCH_RE.search(goal or ""):
        return "research"
    return "general"


def project_folder(project: str, day: str | None = None) -> str:
    return f"{PROJECTS_DIR}/{day or datetime.now().strftime('%Y-%m-%d')}_{project}"


def readme_text(project: str, goal: str, roles: list[str], kind: str, day: str) -> str:
    structure = STRUCTURES.get(kind, {})
    role_lines = [f"- {r}" for r in dict.fromkeys(roles) if r] or ["- (nessuno)"]
    if structure:
        tree = "\n".join(f"- `{name}/` - {desc}" for name, desc in structure.items())
    else:
        tree = "- Nessuna sottocartella predefinita: i file stanno direttamente in questa cartella."
    tree += "\n- `README.md` - questo file"
    return "\n".join([
        f"# {project}", "",
        f"- **Data:** {day}",
        f"- **Tipo:** {kind}",
        "", "## Obiettivo", "", (goal or "").strip() or "(non specificato)", "",
        "## Ruoli coinvolti", "",
        *role_lines, "",
        "## Struttura delle cartelle", "", tree, "",
        "Il report finale del supervisore è in `workspace/.reports/` ed è collegato da `workspace/INDEX.md`.", "",
    ])


def scaffold(sandbox, folder: str, project: str, goal: str, roles: list[str], kind: str, day: str) -> list[str]:
    """Create the sub-folders and README through the sandbox (audited); returns created paths."""
    created: list[str] = []
    for name in (*STRUCTURES.get(kind, {}), ""):
        result = sandbox.execute("mkdir", path=f"{folder}/{name}".rstrip("/"))
        if result["ok"]:
            created += result["paths"]
    readme = sandbox.execute(
        "write_file", path=f"{folder}/README.md", content=readme_text(project, goal, roles, kind, day)
    )
    if readme["ok"]:
        created += readme["paths"]
    return created


def _link(root: Path, target: str, label: str) -> str:
    if not target:
        return "-"
    path = Path(target)
    try:
        rel = path.resolve().relative_to(root.resolve()).as_posix() if path.is_absolute() else target
    except ValueError:
        rel = path.as_posix()
    return f"[{label}]({quote(rel, safe='/:')})"


def _entries(root: Path) -> list[dict]:
    entries: dict[str, dict] = {}
    plans = root / ".plan"
    for file in sorted(plans.glob("*.json")) if plans.is_dir() else []:
        try:
            plan = json.loads(file.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError):
            continue
        project = str(plan.get("project") or file.stem)
        folder = plan.get("folder") or (project if (root / project).is_dir() else "")
        name = Path(folder).name if folder else project
        match = _DATE_PREFIX_RE.match(name)
        entries[folder or f".plan/{project}"] = {
            "date": match.group(1) if match else str(plan.get("created") or "")[:10] or "-",
            "name": project,
            "status": str(plan.get("status") or "-"),
            "report": str(plan.get("report") or ""),
            "folder": folder,
        }
    projects = root / PROJECTS_DIR
    for child in sorted(projects.iterdir()) if projects.is_dir() else []:
        folder = f"{PROJECTS_DIR}/{child.name}"
        if not child.is_dir() or folder in entries:
            continue
        match = _DATE_PREFIX_RE.match(child.name)
        day = match.group(1) if match else datetime.fromtimestamp(child.stat().st_mtime).strftime("%Y-%m-%d")
        entries[folder] = {"date": day, "name": child.name, "status": "-", "report": "", "folder": folder}
    return sorted(entries.values(), key=lambda e: (e["date"], e["name"]), reverse=True)


def update_index(root) -> str:
    """Rewrite ``<root>/INDEX.md`` listing every project; returns its path."""
    root = Path(root)
    entries = _entries(root)
    rows = [
        f"| {e['date']} | {e['name']} | {e['status']} | "
        f"{_link(root, e['report'], 'report') if e['report'] else '-'} | "
        f"{_link(root, e['folder'] + '/', e['folder']) if e['folder'] else '-'} |"
        for e in entries
    ]
    text = "\n".join([
        "# Indice del Workspace", "",
        f"_Aggiornato: {datetime.now().strftime('%Y-%m-%d %H:%M')} - {len(entries)} progetti_", "",
        "| Data | Progetto | Stato | Report | Cartella |",
        "|---|---|---|---|---|",
        *(rows or ["| - | (nessun progetto) | - | - | - |"]), "",
    ])
    path = root / INDEX_NAME
    with _index_lock:
        root.mkdir(parents=True, exist_ok=True)
        fd, tmp = tempfile.mkstemp(dir=root, suffix=".tmp")
        try:
            with os.fdopen(fd, "w", encoding="utf-8") as handle:
                handle.write(text)
            os.replace(tmp, path)
        except Exception:
            if os.path.exists(tmp):
                os.unlink(tmp)
            raise
    return str(path)
