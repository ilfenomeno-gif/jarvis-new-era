"""Unified manifest-driven lazy ToolRef registry (plugins + actions) with fast fingerprint cache & hot-reload."""
from __future__ import annotations

import ast
import contextlib
import dataclasses
import hashlib
import importlib
import importlib.util
import json
import multiprocessing as mp
import os
import re
import sys
import threading
import time
import tomllib
from collections.abc import Callable
from dataclasses import asdict, dataclass
from pathlib import Path
from typing import Any, Protocol

from kernel.metrics import get_kernel_metrics

_NAME_RE = re.compile(r"^[a-zA-Z_][a-zA-Z0-9_]{0,63}$")
_ROOT = Path(__file__).resolve().parents[1]
_ROOT_NORM = os.path.normcase(os.path.abspath(str(_ROOT)))
DEFAULT_REGISTRY_CACHE = _ROOT / "data" / "registry_cache.json"
_SMALL_FILE_BYTES = 8192

_HEAVY_IMPORT_MODULES = frozenset({
    "torch",
    "transformers",
    "sentence_transformers",
    "cv2",
    "numpy",
    "pandas",
    "playwright",
    "PyQt6",
    "PIL",
    "openai",
    "google",
    "docx",
    "pdfplumber",
    "scipy",
    "sklearn",
    "onnxruntime",
    "mss",
    "sounddevice",
})

_IMPORT_LINE_RE = re.compile(
    rb"^[ \t]*(?:import[ \t]+([^\r\n#;]+)|from[ \t]+([a-zA-Z_][a-zA-Z0-9_]*)(?:\.[a-zA-Z0-9_.]+)?[ \t]+import\b)",
    re.MULTILINE,
)
_IMPORT_CLAUSE_RE = re.compile(
    r"^[a-zA-Z_][a-zA-Z0-9_.]*(?:\s+as\s+[a-zA-Z_][a-zA-Z0-9_]*)?$"
)
_DECL_START_RE = re.compile(
    r"^(?:TOOL|PLUGIN|FEATURE_FLAG|APP_LAUNCHER_ENV)\s*(?::[^=\n]+)?=",
    re.MULTILINE,
)
_RUN_DEF_RE = re.compile(rb"^(?:async[ \t]+)?def[ \t]+run[ \t]*\(", re.MULTILINE)
_ENV_GATE_RE = re.compile(
    r"""def\s+enabled\b[\s\S]{0,400}?os\.environ\.get\(\s*(['"])([A-Z0-9_]+)\1"""
)

_STOPWORDS = frozenset({
    "questo", "questa", "questi", "queste", "strumento", "qualsiasi", "partire",
    "esempio", "esegue", "usare", "utente", "domanda", "domande", "nessun",
    "generali", "tutte", "tutti", "della", "dello", "degli", "delle", "nella",
    "dalla", "come", "sono", "anche", "perche", "senza", "when", "used", "using",
    "this", "that", "with", "from", "into", "user", "tool", "plugin", "action",
    "apri", "apre", "aprire", "aperto", "mostra", "vedi", "trova", "cerca",
    "cosa", "quando", "dove", "solo", "puoi", "vuoi", "fare", "open", "show",
    "scrive", "riassume", "possibile", "presenza", "interfaccia", "giorno", "oggi",
})

_LEGACY_ADAPTER_TRIGGERS: dict[str, tuple[str, ...]] = {
    # Plugins (plugins/*.py)
    "calculator": ("calcola", "quanto fa", "matematica", "espressione", "fattorizza", "percentuale", "radice"),
    "calendar_agenda": ("agenda", "appuntamento", "calendario", "che ore sono", "orario", "impegno", "che giorno è", "che giorno"),
    "quick_notes": ("nota rapida", "scrivi nota", "promemoria veloce", "ricordami"),
    "kasa_smart_home": ("accendi", "spegni", "luce", "luci", "lampada", "presa", "kasa"),
    "smart_device_control": ("accendi", "spegni", "dispositivo", "lampada", "termostato", "smart"),
    "spotify_music_control": ("metti musica", "musica", "spotify", "brano", "canzone", "playlist"),
    "streaming_services": ("riproduci", "musica", "film", "serie", "streaming"),
    "clipboard_manager": ("appunti", "clipboard", "copia negli appunti", "cronologia appunti"),
    "pomodoro_timer": ("pomodoro", "timer focus", "imposta timer"),
    "password_generator": ("password", "genera password", "mi serve una password", "chiave casuale"),
    "writing_assistant": ("come si scrive", "ortografia", "grammatica", "riassunto", "fammi un riassunto", "riscrivi", "correggi", "scrive"),
    "gestisci_testo": ("come si scrive", "ortografia", "grammatica", "riassunto", "fammi un riassunto", "riscrivi", "correggi", "scrive"),
    "calorie_counter": ("calorie", "kcal", "pasto", "nutrizione", "colazione", "pranzo", "cena", "ho fame", "fame", "mangiare", "mangiato", "cibo", "dieta"),
    "gev": ("mappa 3d", "globo", "satelliti", "volo aereo", "occhio di dio"),
    # Core Actions (actions/*.py)
    "weather_report": ("che tempo fa", "meteo", "previsioni", "tempo domani", "piove", "temperatura"),
    "reminder": ("ricorda", "ricordami", "promemoria", "sveglia", "ricordami di chiamare"),
    "save_note": ("salva nota", "prendi nota", "annota"),
    "list_notes": ("elenca note", "leggi note", "mie note"),
    "open_app": ("apri applicazione", "avvia app", "lancia programma"),
    "web_search": ("cerca online", "cerca su internet", "ricerca web"),
    "capture_and_analyze_screen": ("cosa vedi", "analizza schermo", "guarda lo schermo"),
    "check_cpu": ("uso cpu", "carico processore"),
    "check_ram": ("uso ram", "memoria libera"),
    "check_battery": ("batteria", "stato carica"),
    "check_vpn": ("vpn", "verifica vpn", "controlla vpn"),
    "multi_agent_coder": ("script python", "sandbox isolata", "multi agent coder", "esegui script"),
    "cua_driver": ("cua driver", "controlla finestra"),
    "unified_computer": ("usa il computer", "automazione desktop"),
    "project_brain": ("project brain", "progetto attivo", "pinna progetto"),
}


class PluginProtocol(Protocol):
    name: str
    capabilities: set[str]

    async def can_handle(self, ctx: dict[str, Any]) -> float: ...
    async def run(self, ctx: dict[str, Any]) -> Any: ...


@dataclass(frozen=True)
class PluginManifest:
    """Unified tool descriptor covering both lazy plugins (`plugins/`) and actions (`actions/`)."""

    name: str
    version: str = "1.0"
    entry: str = ""
    file_path: str = ""
    sha256: str = ""
    mtime_ns: int = 0
    size: int = 0
    capabilities: tuple[str, ...] = ()
    triggers: tuple[str, ...] = ()
    priority: int = 10
    lazy: bool = True
    timeout_ms: int = 2000
    description: str = ""
    source_kind: str = "toml_manifest"  # "toml_manifest" | "py_adapter" | "action_adapter"
    kind: str = "plugin"                # "plugin" | "action"
    sandboxed: bool = True
    aliases: tuple[str, ...] = ()
    import_cost_ms: float | None = None
    estimated_import_cost_ms: float = 0.0
    min_threshold: float | None = None
    feature_flag: str = ""
    env_gate: str = ""
    tool_key: str = ""

    def to_cache_dict(self) -> dict[str, Any]:
        return asdict(self)

    @classmethod
    def from_cache_dict(cls, data: dict[str, Any]) -> PluginManifest:
        if not isinstance(data, dict):
            raise TypeError("Cache entry must be a dict")
        raw_name = data.get("name")
        if not isinstance(raw_name, str) or not _NAME_RE.match(raw_name):
            raise ValueError(f"Invalid cached manifest name: {raw_name!r}")
        raw_fp = data["file_path"]
        if not isinstance(raw_fp, str):
            raise ValueError("Invalid cached manifest file_path")
        raw_cost = data.get("import_cost_ms")
        raw_thresh = data.get("min_threshold")
        return cls(
            name=raw_name,
            version=str(data.get("version") or "1.0"),
            entry=str(data.get("entry") or ""),
            file_path=raw_fp,
            sha256=str(data.get("sha256") or ""),
            mtime_ns=int(data.get("mtime_ns") or 0),
            size=int(data.get("size") or 0),
            capabilities=tuple(str(x) for x in (data.get("capabilities") or ())),
            triggers=tuple(str(x) for x in (data.get("triggers") or ())),
            priority=int(data.get("priority", 10)),
            lazy=bool(data.get("lazy", True)),
            timeout_ms=int(data.get("timeout_ms", 2000)),
            description=str(data.get("description") or ""),
            source_kind=str(data.get("source_kind") or "toml_manifest"),
            kind=str(data.get("kind") or ("action" if data.get("source_kind") == "action_adapter" else "plugin")),
            sandboxed=bool(data.get("sandboxed", True)),
            aliases=tuple(str(x) for x in (data.get("aliases") or ())),
            import_cost_ms=float(raw_cost) if raw_cost is not None else None,
            estimated_import_cost_ms=float(data.get("estimated_import_cost_ms") or 0.0),
            min_threshold=float(raw_thresh) if raw_thresh is not None else None,
            feature_flag=str(data.get("feature_flag") or ""),
            env_gate=str(data.get("env_gate") or ""),
            tool_key=str(data.get("tool_key") or ""),
        )


ToolRef = PluginManifest


def _is_inside_root(abs_path: str) -> bool:
    norm = os.path.normcase(os.path.abspath(abs_path))
    if norm == _ROOT_NORM:
        return True
    prefix = _ROOT_NORM.rstrip("\\/") + os.sep
    return norm.startswith(prefix)


def _cache_key_for_path(abs_path: str) -> str:
    norm_abs = os.path.abspath(abs_path)
    if _is_inside_root(norm_abs):
        rel = os.path.relpath(norm_abs, str(_ROOT))
        return rel.replace("\\", "/")
    return norm_abs


def _resolve_disk_file_path(raw_fp: str) -> str:
    if not raw_fp:
        return raw_fp
    if os.path.isabs(raw_fp):
        return os.path.abspath(raw_fp)
    return os.path.abspath(os.path.join(str(_ROOT), raw_fp))


def _fast_file_fingerprint(
    path: Path,
    size: int | None = None,
    mtime_ns: int | None = None,
    *,
    force_content_hash: bool = False,
    raw_bytes: bytes | None = None,
) -> str:
    """Zero-read stat fingerprint for small files (< 8 KB); incremental head+tail SHA-256 above."""
    st = path.stat() if (size is None or mtime_ns is None) else None
    fsize = st.st_size if size is None and st is not None else int(size or 0)
    fmtime = st.st_mtime_ns if mtime_ns is None and st is not None else int(mtime_ns or 0)
    if fsize < _SMALL_FILE_BYTES and not force_content_hash:
        return f"stat:{fmtime}:{fsize}"
    h = hashlib.sha256()
    if raw_bytes is not None:
        h.update(raw_bytes[:4096])
        h.update(f":{fsize}:".encode("ascii"))
        if fsize > 4096:
            tail_offset = max(0, fsize - 4096)
            if tail_offset > 4096:
                h.update(raw_bytes[tail_offset:tail_offset + 4096])
            else:
                h.update(raw_bytes[4096:])
        return h.hexdigest()
    with path.open("rb") as fh:
        head = fh.read(4096)
        h.update(head)
        h.update(f":{fsize}:".encode("ascii"))
        if fsize > 4096:
            tail_offset = max(0, fsize - 4096)
            if tail_offset > len(head):
                fh.seek(tail_offset)
            h.update(fh.read(4096))
    return h.hexdigest()


def _estimate_import_cost_ms(raw: bytes) -> float:
    """Static estimator for heavy third-party imports (avoids importing during boot)."""
    heavy_hits: set[str] = set()
    for match in _IMPORT_LINE_RE.finditer(raw):
        from_mod = match.group(2)
        if from_mod is not None:
            mod = from_mod.decode("ascii", errors="ignore")
            if mod in _HEAVY_IMPORT_MODULES:
                heavy_hits.add(mod)
            continue
        imp_clause = match.group(1)
        if imp_clause is None:
            continue
        clause_str = imp_clause.decode("ascii", errors="ignore").strip()
        parts = [part.strip() for part in clause_str.split(",") if part.strip()]
        if not parts or not all(_IMPORT_CLAUSE_RE.match(part) for part in parts):
            continue
        for part in parts:
            root_mod = part.split()[0].split(".")[0]
            if root_mod in _HEAVY_IMPORT_MODULES:
                heavy_hits.add(root_mod)
    if heavy_hits:
        return float(min(500.0, 15.0 + 10.0 * len(heavy_hits)))
    return 2.0


def _slice_decl_source(text: str) -> str | None:
    """Extract top-level TOOL / PLUGIN / FEATURE_FLAG / APP_LAUNCHER_ENV statements cleanly."""
    spans: list[str] = []
    n = len(text)
    last_end = 0
    for m in _DECL_START_RE.finditer(text):
        start = m.start()
        if start < last_end:
            continue
        i = m.end()
        depth = 0
        in_str: str | None = None
        escaped = False
        while i < n:
            ch = text[i]
            if in_str is not None:
                if escaped:
                    escaped = False
                elif ch == "\\":
                    escaped = True
                elif len(in_str) == 3:
                    if text.startswith(in_str, i):
                        in_str = None
                        i += 2
                elif ch == in_str:
                    in_str = None
                i += 1
                continue
            if ch == "#":
                nl = text.find("\n", i)
                if nl == -1:
                    i = n
                    break
                if depth == 0:
                    i = nl
                    break
                i = nl + 1
                continue
            if ch in ("'", '"'):
                if text.startswith(ch * 3, i):
                    in_str = ch * 3
                    i += 3
                else:
                    in_str = ch
                    i += 1
                continue
            if ch in "([{":
                depth += 1
            elif ch in ")]}":
                depth = max(0, depth - 1)
            elif ch == "\\" and i + 1 < n and text[i + 1] in ("\r", "\n"):
                i += 2
                if i < n and text[i - 1] == "\r" and text[i] == "\n":
                    i += 1
                continue
            elif ch == "\n" and depth == 0:
                break
            i += 1
        end = i
        if end > start:
            spans.append(text[start:end].rstrip("\r"))
            last_end = end
    if not spans:
        return None
    return "\n".join(spans) + "\n"


def _strip_negative_clauses(desc: str) -> str:
    """Drop 'NON usare...' / 'Do NOT use...' disclaimer sentences before extracting positive triggers."""
    cut = re.split(r"\b(?:NON\s+usare|Do\s+NOT\s+use)\b", desc, maxsplit=1, flags=re.IGNORECASE)[0]
    return cut.strip()


def _derive_triggers_and_caps(
    name: str,
    desc: str,
    *,
    kind: str = "plugin",
) -> tuple[tuple[str, ...], tuple[str, ...]]:
    positive_desc = _strip_negative_clauses(desc)
    tokens = [
        tok
        for tok in re.split(r"[^a-zA-Z0-9àèéìòù]+", positive_desc.casefold())
        if len(tok) >= 4 and tok not in _STOPWORDS
    ]
    seen: list[str] = list(_LEGACY_ADAPTER_TRIGGERS.get(name, ()))
    for part in name.replace("_", " ").split():
        p = part.casefold()
        if len(p) >= 3 and p not in seen:
            seen.append(p)
    for tok in tokens:
        if tok not in seen:
            seen.append(tok)
        if len(seen) >= 24:
            break
    return (f"{kind}.{name}", *name.split("_")), tuple(seen)


class _NeedFullAst(Exception):
    pass


def _eval_simple_str(node: ast.AST, env: dict[str, Any], *, strict_names: bool = False) -> str | None:
    if isinstance(node, ast.Constant) and isinstance(node.value, str):
        return node.value
    if isinstance(node, ast.Name):
        if node.id in env and isinstance(env[node.id], str):
            return env[node.id]
        if strict_names and node.id not in env:
            raise _NeedFullAst(node.id)
        return None
    if isinstance(node, ast.BinOp) and isinstance(node.op, ast.Add):
        left = _eval_simple_str(node.left, env, strict_names=strict_names)
        right = _eval_simple_str(node.right, env, strict_names=strict_names)
        if left is not None and right is not None:
            return left + right
    return None


def _eval_static_dict(node: ast.AST, env: dict[str, Any]) -> dict[str, Any] | None:
    if isinstance(node, ast.Name) and isinstance(env.get(node.id), dict):
        return dict(env[node.id])
    if not isinstance(node, ast.Dict):
        return None
    out: dict[str, Any] = {}
    for k_node, v_node in zip(node.keys, node.values, strict=False):
        if k_node is None:
            spread = _eval_static_dict(v_node, env)
            if spread is None:
                return None
            out.update(spread)
        elif isinstance(k_node, ast.Constant) and isinstance(k_node.value, str):
            if k_node.value in {"name", "description"}:
                val = _eval_simple_str(v_node, env)
                if val is not None:
                    out[k_node.value] = val
    return out


def _resolve_module_attr_str(py_path: Path, node: ast.Attribute) -> str:
    if not isinstance(node.value, ast.Name):
        return ""
    sibling = py_path.parent / f"{node.value.id}.py"
    if not sibling.is_file():
        return ""
    try:
        raw = sibling.read_text(encoding="utf-8")
        tree = ast.parse(raw, filename=str(sibling))
        for stmt in tree.body:
            if (
                isinstance(stmt, ast.Assign)
                and len(stmt.targets) == 1
                and isinstance(stmt.targets[0], ast.Name)
                and stmt.targets[0].id == node.attr
                and isinstance(stmt.value, ast.Constant)
                and isinstance(stmt.value.value, str)
            ):
                return stmt.value.value
    except (OSError, UnicodeDecodeError, SyntaxError):
        return ""
    return ""


def _extract_env_gate(test_node: ast.AST, env: dict[str, Any], raw_text: str) -> str:
    if isinstance(test_node, ast.Call) and isinstance(test_node.func, ast.Name):
        fn_name = test_node.func.id
        if fn_name == "enabled":
            if isinstance(env.get("APP_LAUNCHER_ENV"), str):
                return str(env["APP_LAUNCHER_ENV"])
            m = _ENV_GATE_RE.search(raw_text)
            if m:
                return m.group(2)
    return ""


def _parse_toml_manifest(manifest_path: Path, st: Any) -> PluginManifest:
    abs_path = os.path.abspath(str(manifest_path))
    raw = tomllib.loads(manifest_path.read_text(encoding="utf-8"))
    name = str(raw.get("name") or manifest_path.parent.name).strip()
    if not _NAME_RE.match(name):
        raise ValueError(f"Invalid plugin name {name!r} in {manifest_path}")
    entry = str(raw.get("entry") or "plugin:Plugin").strip()
    caps = tuple(str(c).strip() for c in (raw.get("capabilities") or ()) if str(c).strip())
    trigs = tuple(str(t).strip() for t in (raw.get("triggers") or ()) if str(t).strip())
    aliases = tuple(str(a).strip() for a in (raw.get("aliases") or ()) if str(a).strip())
    desc = str(raw.get("description") or f"{name}: {', '.join(caps or trigs)}").strip()
    raw_thresh = raw.get("min_threshold")
    est_cost = 2.0
    mod_part = entry.partition(":")[0]
    py_candidate = manifest_path.parent / f"{mod_part.replace('.', '/')}.py"
    if py_candidate.is_file():
        with contextlib.suppress(OSError):
            est_cost = _estimate_import_cost_ms(py_candidate.read_bytes())
    return PluginManifest(
        name=name,
        version=str(raw.get("version") or "1.0"),
        entry=entry,
        file_path=abs_path,
        sha256=_fast_file_fingerprint(manifest_path, st.st_size, st.st_mtime_ns),
        mtime_ns=st.st_mtime_ns,
        size=st.st_size,
        capabilities=caps,
        triggers=trigs,
        priority=int(raw.get("priority", 10)),
        lazy=bool(raw.get("lazy", True)),
        timeout_ms=int(raw.get("timeout_ms", 2000)),
        description=desc,
        source_kind="toml_manifest",
        kind="plugin",
        sandboxed=bool(raw.get("sandboxed", True)),
        aliases=aliases,
        estimated_import_cost_ms=est_cost,
        min_threshold=float(raw_thresh) if raw_thresh is not None else None,
        feature_flag=str(raw.get("feature_flag") or ""),
        env_gate=str(raw.get("env_gate") or ""),
    )


def _parse_py_adapter_core(
    py_path: Path,
    mtime_ns: int,
    size: int,
    raw: bytes,
    sliced_src: str | None = None,
    est_cost: float | None = None,
) -> PluginManifest | None:
    if b"PLUGIN" not in raw:
        return None
    has_run = bool(_RUN_DEF_RE.search(raw))
    if not has_run:
        return None

    full_text: str | None = None
    tree: ast.Module | None = None
    if sliced_src is not None:
        with contextlib.suppress(SyntaxError):
            tree = ast.parse(sliced_src, filename=str(py_path))
    if tree is None:
        full_text = raw.decode("utf-8")
        tree = ast.parse(full_text, filename=str(py_path))
        has_run = any(
            isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name == "run"
            for stmt in tree.body
        )
        if not has_run:
            return None

    plugin_node: ast.AST | None = None
    feature_flag = ""
    for stmt in tree.body:
        if isinstance(stmt, ast.Assign):
            for target in stmt.targets:
                if isinstance(target, ast.Name) and target.id == "PLUGIN":
                    plugin_node = stmt.value
                elif (
                    isinstance(target, ast.Name)
                    and target.id == "FEATURE_FLAG"
                    and isinstance(stmt.value, ast.Constant)
                    and isinstance(stmt.value.value, str)
                ):
                    feature_flag = stmt.value.value
        elif (
            isinstance(stmt, ast.AnnAssign)
            and isinstance(stmt.target, ast.Name)
            and stmt.target.id == "PLUGIN"
            and stmt.value is not None
        ):
            plugin_node = stmt.value

    if plugin_node is None:
        if sliced_src is not None:
            full_text = raw.decode("utf-8")
            tree = ast.parse(full_text, filename=str(py_path))
            has_run = any(
                isinstance(stmt, (ast.FunctionDef, ast.AsyncFunctionDef)) and stmt.name == "run"
                for stmt in tree.body
            )
            if not has_run:
                return None
            for stmt in tree.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id == "PLUGIN":
                            plugin_node = stmt.value
                elif (
                    isinstance(stmt, ast.AnnAssign)
                    and isinstance(stmt.target, ast.Name)
                    and stmt.target.id == "PLUGIN"
                    and stmt.value is not None
                ):
                    plugin_node = stmt.value
        if plugin_node is None:
            return None

    try:
        meta = ast.literal_eval(plugin_node)
    except (ValueError, SyntaxError):
        if sliced_src is not None:
            full_text = raw.decode("utf-8")
            tree = ast.parse(full_text, filename=str(py_path))
            for stmt in tree.body:
                if isinstance(stmt, ast.Assign):
                    for target in stmt.targets:
                        if isinstance(target, ast.Name) and target.id == "PLUGIN":
                            plugin_node = stmt.value
            meta = ast.literal_eval(plugin_node)
        else:
            raise
    if not isinstance(meta, dict):
        return None
    name = str(meta.get("name") or "").strip()
    if not _NAME_RE.match(name):
        return None
    desc = str(meta.get("description") or "").strip()
    raw_caps = meta.get("capabilities")
    raw_trigs = meta.get("triggers")
    d_caps, d_trigs = _derive_triggers_and_caps(name, desc, kind="plugin")
    caps = tuple(str(x).strip() for x in raw_caps) if isinstance(raw_caps, (list, tuple)) else d_caps
    trigs = tuple(str(x).strip() for x in raw_trigs) if isinstance(raw_trigs, (list, tuple)) else d_trigs

    raw_aliases = meta.get("aliases")
    alias_list: list[str] = (
        [str(x).strip() for x in raw_aliases if str(x).strip()]
        if isinstance(raw_aliases, (list, tuple))
        else []
    )
    if py_path.stem == "writing_assistant" and "writing_assistant" not in alias_list and name != "writing_assistant":
        alias_list.append("writing_assistant")

    raw_thresh = meta.get("min_threshold")
    return PluginManifest(
        name=name,
        version=str(meta.get("version") or "1.0"),
        entry=f"{py_path.stem}:run",
        file_path=os.path.abspath(str(py_path)),
        sha256=_fast_file_fingerprint(py_path, size, mtime_ns, raw_bytes=raw),
        mtime_ns=mtime_ns,
        size=size,
        capabilities=caps,
        triggers=trigs,
        priority=int(meta.get("priority", 10)),
        lazy=bool(meta.get("lazy", True)),
        timeout_ms=int(meta.get("timeout_ms", 2000)),
        description=desc,
        source_kind="py_adapter",
        kind="plugin",
        sandboxed=bool(meta.get("sandboxed", True)),
        aliases=tuple(alias_list),
        estimated_import_cost_ms=est_cost if est_cost is not None else _estimate_import_cost_ms(raw),
        min_threshold=float(raw_thresh) if raw_thresh is not None else None,
        feature_flag=feature_flag,
    )


def _parse_py_adapter(py_path: Path, st: Any) -> PluginManifest | None:
    raw = py_path.read_bytes()
    if b"PLUGIN" not in raw:
        return None
    text = raw.decode("utf-8")
    sliced = _slice_decl_source(text)
    return _parse_py_adapter_core(py_path, st.st_mtime_ns, st.st_size, raw, sliced_src=sliced)


def _extract_action_fields_from_tree(
    py_path: Path,
    tree: ast.Module,
    raw_text: str,
    *,
    strict_names: bool,
) -> tuple[dict[str, str], str, str] | None:
    tool_node: ast.AST | None = None
    env: dict[str, Any] = {}
    feature_flag = ""
    env_gate = ""

    for stmt in tree.body:
        target_id = ""
        val_node = None
        if isinstance(stmt, ast.Assign) and len(stmt.targets) == 1 and isinstance(stmt.targets[0], ast.Name):
            target_id = stmt.targets[0].id
            val_node = stmt.value
        elif isinstance(stmt, ast.AnnAssign) and isinstance(stmt.target, ast.Name) and stmt.value is not None:
            target_id = stmt.target.id
            val_node = stmt.value
        if not target_id or val_node is None:
            continue
        if target_id == "TOOL":
            tool_node = val_node
        elif target_id == "FEATURE_FLAG":
            s = _eval_simple_str(val_node, env)
            if s is not None:
                feature_flag = s
            elif isinstance(val_node, ast.Attribute):
                feature_flag = _resolve_module_attr_str(py_path, val_node)
        elif target_id == "PLUGIN":
            d = _eval_static_dict(val_node, env)
            if d is not None:
                env["PLUGIN"] = d
        else:
            s = _eval_simple_str(val_node, env)
            if s is not None:
                env[target_id] = s

    if tool_node is None:
        return None

    dict_node: ast.Dict | None = None
    if isinstance(tool_node, ast.Dict):
        dict_node = tool_node
    elif isinstance(tool_node, ast.IfExp):
        env_gate = _extract_env_gate(tool_node.test, env, raw_text)
        if isinstance(tool_node.body, ast.Dict):
            dict_node = tool_node.body
        elif isinstance(tool_node.orelse, ast.Dict):
            dict_node = tool_node.orelse

    if dict_node is None:
        return None

    fields: dict[str, str] = {}
    for k_node, v_node in zip(dict_node.keys, dict_node.values, strict=False):
        if k_node is None:
            spread = _eval_static_dict(v_node, env)
            if spread is None and strict_names:
                raise _NeedFullAst("spread")
            if spread is not None:
                for sk in ("name", "description"):
                    if sk in spread and isinstance(spread[sk], str):
                        fields[sk] = spread[sk]
        elif isinstance(k_node, ast.Constant) and isinstance(k_node.value, str) and k_node.value in {"name", "description"}:
            val = _eval_simple_str(v_node, env, strict_names=strict_names)
            if val is not None:
                fields[k_node.value] = val
    return fields, feature_flag, env_gate


def _parse_action_adapter_core(
    py_path: Path,
    mtime_ns: int,
    size: int,
    raw: bytes,
    sliced_src: str | None = None,
    est_cost: float | None = None,
) -> PluginManifest | None:
    if b"TOOL" not in raw:
        return None

    full_text: str | None = None
    extracted: tuple[dict[str, str], str, str] | None = None

    if sliced_src is not None:
        try:
            tree = ast.parse(sliced_src, filename=str(py_path))
            extracted = _extract_action_fields_from_tree(
                py_path, tree, sliced_src, strict_names=True,
            )
            if extracted is None:
                raise _NeedFullAst("missing TOOL")
        except (SyntaxError, _NeedFullAst):
            extracted = None

    if extracted is None:
        full_text = raw.decode("utf-8")
        tree = ast.parse(full_text, filename=str(py_path))
        extracted = _extract_action_fields_from_tree(
            py_path, tree, full_text, strict_names=False,
        )

    if extracted is None:
        return None

    fields, feature_flag, env_gate = extracted
    name = fields.get("name", "").strip()
    desc = fields.get("description", "").strip()
    if not _NAME_RE.match(name):
        return None
    d_caps, d_trigs = _derive_triggers_and_caps(name, desc, kind="action")
    return PluginManifest(
        name=name,
        version="1.0",
        entry=f"{py_path.stem}:handler",
        file_path=os.path.abspath(str(py_path)),
        sha256=_fast_file_fingerprint(py_path, size, mtime_ns, raw_bytes=raw),
        mtime_ns=mtime_ns,
        size=size,
        capabilities=d_caps,
        triggers=d_trigs,
        priority=10,
        lazy=True,
        timeout_ms=5000,
        description=desc or f"Action {name}",
        source_kind="action_adapter",
        kind="action",
        sandboxed=False,
        estimated_import_cost_ms=est_cost if est_cost is not None else _estimate_import_cost_ms(raw),
        feature_flag=feature_flag,
        env_gate=env_gate,
    )


def _parse_action_adapter(py_path: Path, st: Any) -> PluginManifest | None:
    """Extract TOOL name/description statically from an action *.py file without importing it."""
    raw = py_path.read_bytes()
    if b"TOOL" not in raw:
        return None
    text = raw.decode("utf-8")
    sliced = _slice_decl_source(text)
    return _parse_action_adapter_core(py_path, st.st_mtime_ns, st.st_size, raw, sliced_src=sliced)


def _parse_uncached_item(
    item: tuple[str, str, int, int, str | None, float | None],
) -> tuple[PluginManifest | None, dict[str, Any]]:
    kind, abs_path, mtime_ns, size, sliced_src, est_cost = item
    if kind == "dir_no_manifest":
        return None, {"mtime_ns": mtime_ns, "size": size, "skip": True}
    path = Path(abs_path)
    mf_parsed: PluginManifest | None = None
    with contextlib.suppress(Exception):
        if kind == "toml":
            class _StatProxy:
                __slots__ = ("st_mtime_ns", "st_size")

                def __init__(self, m: int, s: int) -> None:
                    self.st_mtime_ns = m
                    self.st_size = s

            mf_parsed = _parse_toml_manifest(path, _StatProxy(mtime_ns, size))
        else:
            raw = path.read_bytes()
            if kind == "action_py":
                mf_parsed = _parse_action_adapter_core(
                    path, mtime_ns, size, raw, sliced_src=sliced_src, est_cost=est_cost,
                )
            else:
                mf_parsed = _parse_py_adapter_core(
                    path, mtime_ns, size, raw, sliced_src=sliced_src, est_cost=est_cost,
                )
    if mf_parsed is None:
        return None, {"mtime_ns": mtime_ns, "size": size, "skip": True}
    cache_dict = mf_parsed.to_cache_dict()
    cache_dict["file_path"] = _cache_key_for_path(mf_parsed.file_path)
    return mf_parsed, cache_dict


def _parse_uncached_chunk(
    chunk: list[tuple[str, str, int, int, str | None, float | None]],
) -> list[tuple[PluginManifest | None, dict[str, Any]]]:
    return [_parse_uncached_item(item) for item in chunk]


def _assign_tool_keys(manifests: list[PluginManifest]) -> dict[str, PluginManifest]:
    """Assign collision-safe canonical tool keys (`name`, `kind:name`, or `kind:name@stem`)."""
    by_name_kinds: dict[str, set[str]] = {}
    by_name_count: dict[str, int] = {}
    by_kind_name_count: dict[tuple[str, str], int] = {}
    for mf in manifests:
        by_name_kinds.setdefault(mf.name, set()).add(mf.kind)
        by_name_count[mf.name] = by_name_count.get(mf.name, 0) + 1
        kn = (mf.kind, mf.name)
        by_kind_name_count[kn] = by_kind_name_count.get(kn, 0) + 1

    out: dict[str, PluginManifest] = {}
    seen_kind_name: dict[tuple[str, str], int] = {}
    for mf in manifests:
        kn = (mf.kind, mf.name)
        occ = seen_kind_name.get(kn, 0)
        seen_kind_name[kn] = occ + 1
        if by_name_count[mf.name] == 1:
            key = mf.name
        elif len(by_name_kinds[mf.name]) > 1:
            if by_kind_name_count[kn] == 1 or occ == 0:
                key = f"{mf.kind}:{mf.name}"
            else:
                stem = Path(mf.file_path).stem if mf.file_path else str(occ)
                key = f"{mf.kind}:{mf.name}@{stem}"
        else:
            if occ == 0:
                key = f"{mf.kind}:{mf.name}"
            else:
                stem = Path(mf.file_path).stem if mf.file_path else str(occ)
                key = f"{mf.kind}:{mf.name}@{stem}"
        while key in out:
            key = f"{key}#{occ}"
        out[key] = dataclasses.replace(mf, tool_key=key) if mf.tool_key != key else mf
    return out


class NeuralPluginRegistry:
    """Unified lazy index of plugins + actions with fast fingerprint cache & hot-reload."""

    def __init__(
        self,
        plugins_dir: Path,
        *,
        actions_dir: Path | None = None,
        cache_path: Path | None = None,
        on_reload: Callable[[dict[str, list[str]]], None] | None = None,
        respect_feature_flags: bool = False,
        multiprocess_threshold: int = 32,
    ) -> None:
        self._plugins_dir = Path(plugins_dir)
        self._actions_dir = Path(actions_dir) if actions_dir is not None else None
        self._cache_path = Path(cache_path) if cache_path is not None else DEFAULT_REGISTRY_CACHE
        self._on_reload = on_reload
        self._respect_feature_flags = bool(respect_feature_flags)
        self._multiprocess_threshold = max(1, int(multiprocess_threshold))
        self._lock = threading.RLock()
        self._manifests: dict[str, PluginManifest] = {}
        self._alias_index: dict[str, str] = {}
        self._loaded: dict[str, Any] = {}
        self.imported_names: set[str] = set()
        self._prefetched_names: set[str] = set()
        self._used_after_prefetch: set[str] = set()
        self._disk_cache_mem: dict[str, dict[str, Any]] | None = None

    def _read_disk_cache(self) -> dict[str, dict[str, Any]]:
        try:
            if not self._cache_path.exists():
                return {}
            data = json.loads(self._cache_path.read_text(encoding="utf-8"))
            if isinstance(data, dict) and isinstance(data.get("entries"), dict):
                return dict(data["entries"])
        except (OSError, ValueError):
            pass
        return {}

    def _write_disk_cache(self, entries: dict[str, dict[str, Any]]) -> None:
        try:
            self._cache_path.parent.mkdir(parents=True, exist_ok=True)
            tmp = self._cache_path.with_suffix(".json.tmp")
            tmp.write_text(
                json.dumps({"version": 1, "entries": entries}, ensure_ascii=False),
                encoding="utf-8",
            )
            os.replace(tmp, self._cache_path)
            self._disk_cache_mem = dict(entries)
        except OSError:
            pass

    def _is_tool_enabled(self, mf: PluginManifest) -> bool:
        if not self._respect_feature_flags:
            return True
        if mf.feature_flag and os.environ.get(mf.feature_flag) != "1":
            return False
        return not (mf.env_gate and os.environ.get(mf.env_gate, "1").strip() == "0")

    def _rebuild_alias_index_locked(self) -> None:
        aliases: dict[str, str] = {}
        for key, mf in self._manifests.items():
            for alias in mf.aliases:
                if alias and alias not in self._manifests and alias not in aliases:
                    aliases[alias] = key
        self._alias_index = aliases

    @staticmethod
    def _candidate_entries(
        plugins_dir: Path | None,
        actions_dir: Path | None,
    ) -> list[tuple[str, str, int, int]]:
        items: list[tuple[str, str, int, int]] = []
        if plugins_dir is not None and os.path.isdir(plugins_dir):
            dir_entries: list[os.DirEntry[str]] = []
            with os.scandir(plugins_dir) as it:
                for entry in it:
                    name = entry.name
                    if name.startswith("."):
                        continue
                    if entry.is_dir(follow_symlinks=False):
                        if not name.startswith("_"):
                            dir_entries.append(entry)
                    elif (
                        entry.is_file(follow_symlinks=False)
                        and not name.startswith("_")
                        and name.lower().endswith(".py")
                    ):
                        dir_entries.append(entry)
            dir_entries.sort(key=lambda e: e.name)
            for entry in dir_entries:
                if entry.is_dir(follow_symlinks=False):
                    mf_path = os.path.join(entry.path, "manifest.toml")
                    try:
                        st = os.stat(mf_path)
                        items.append(("toml", os.path.abspath(mf_path), st.st_mtime_ns, st.st_size))
                    except OSError:
                        with contextlib.suppress(OSError):
                            st = entry.stat(follow_symlinks=False)
                            items.append(("dir_no_manifest", os.path.abspath(entry.path), st.st_mtime_ns, st.st_size))
                else:
                    with contextlib.suppress(OSError):
                        st = entry.stat(follow_symlinks=False)
                        items.append(("py", os.path.abspath(entry.path), st.st_mtime_ns, st.st_size))

        if actions_dir is not None and os.path.isdir(actions_dir):
            act_entries: list[os.DirEntry[str]] = []
            with os.scandir(actions_dir) as it:
                for entry in it:
                    name = entry.name
                    if not name.startswith("_") and name.lower().endswith(".py") and entry.is_file(follow_symlinks=False):
                        act_entries.append(entry)
            act_entries.sort(key=lambda e: e.name)
            for entry in act_entries:
                with contextlib.suppress(OSError):
                    st = entry.stat(follow_symlinks=False)
                    items.append(("action_py", os.path.abspath(entry.path), st.st_mtime_ns, st.st_size))
        return items

    @staticmethod
    def _belongs_to_scanned_dir(cache_key: str, scanned_dirs_norm: tuple[str, ...]) -> bool:
        abs_fp = _resolve_disk_file_path(cache_key)
        parent_norm = os.path.normcase(os.path.dirname(abs_fp))
        for dir_norm in scanned_dirs_norm:
            if parent_norm == dir_norm or parent_norm.startswith(dir_norm + os.sep):
                # For plugins/<sub >/manifest.toml, parent is plugins/<sub>, grandparent is plugins
                return True
        return False

    def _scan_entries(
        self,
        entries: list[tuple[str, str, int, int]],
        *,
        scanned_dirs: tuple[Path, ...],
        verify_sha256: bool = False,
        metric_kind: str = "plugins",
    ) -> dict[str, PluginManifest]:
        cache = self._read_disk_cache()
        new_cache: dict[str, dict[str, Any]] = dict(cache)
        hits = 0
        misses = 0
        cache_dirty = False
        uncached: list[tuple[int, str, str, str, int, int]] = []
        parsed_slots: list[PluginManifest | None] = [None] * len(entries)
        active_cache_keys: set[str] = set()

        for idx, (kind, abs_path, mtime_ns, size) in enumerate(entries):
            cache_key = _cache_key_for_path(abs_path)
            active_cache_keys.add(cache_key)

            cached = cache.get(cache_key)
            if cached is None and cache_key != abs_path:
                legacy_cached = cache.get(abs_path)
                if legacy_cached is not None:
                    cached = legacy_cached
                    new_cache.pop(abs_path, None)
                    cache_dirty = True

            hit_ok = False
            if isinstance(cached, dict) and (
                cached.get("mtime_ns") == mtime_ns and cached.get("size") == size
            ):
                if verify_sha256 and not cached.get("skip"):
                    fp = _fast_file_fingerprint(Path(abs_path), size, mtime_ns, force_content_hash=True)
                    old_fp = cached.get("sha256", "")
                    hit_ok = (not old_fp.startswith("stat:")) and fp == old_fp
                else:
                    hit_ok = True

            if hit_ok and cached is not None:
                if cached.get("skip"):
                    hits += 1
                    if cache_key not in new_cache:
                        new_cache[cache_key] = dict(cached)
                        cache_dirty = True
                else:
                    try:
                        mf_cached = PluginManifest.from_cache_dict(cached)
                    except (KeyError, TypeError, ValueError, AttributeError):
                        misses += 1
                        cache_dirty = True
                        uncached.append((idx, kind, abs_path, cache_key, mtime_ns, size))
                    else:
                        hits += 1
                        if cache_key not in new_cache:
                            upgraded = dict(cached)
                            upgraded["file_path"] = cache_key
                            new_cache[cache_key] = upgraded
                            cache_dirty = True
                        if mf_cached.file_path != abs_path:
                            mf_cached = dataclasses.replace(mf_cached, file_path=abs_path)
                        parsed_slots[idx] = mf_cached
            else:
                misses += 1
                uncached.append((idx, kind, abs_path, cache_key, mtime_ns, size))

        if uncached:
            parse_queue: list[tuple[int, str, str, str, int, int, str | None, float | None]] = []
            for idx, kind, abs_path, cache_key, mtime_ns, size in uncached:
                if kind == "dir_no_manifest":
                    new_cache[cache_key] = {"mtime_ns": mtime_ns, "size": size, "skip": True}
                    continue
                if kind in ("py", "action_py"):
                    try:
                        raw = Path(abs_path).read_bytes()
                    except OSError:
                        new_cache[cache_key] = {"mtime_ns": mtime_ns, "size": size, "skip": True}
                        continue
                    marker = b"TOOL" if kind == "action_py" else b"PLUGIN"
                    if marker not in raw and b"TOOL" not in raw and b"PLUGIN" not in raw:
                        new_cache[cache_key] = {"mtime_ns": mtime_ns, "size": size, "skip": True}
                        continue
                    est_cost = _estimate_import_cost_ms(raw)
                    try:
                        sliced_src = _slice_decl_source(raw.decode("utf-8"))
                    except UnicodeDecodeError:
                        sliced_src = None
                    parse_queue.append((idx, kind, abs_path, cache_key, mtime_ns, size, sliced_src, est_cost))
                else:
                    parse_queue.append((idx, kind, abs_path, cache_key, mtime_ns, size, None, None))

            if parse_queue:
                use_mp = False
                if len(parse_queue) > self._multiprocess_threshold:
                    if sys.platform != "win32":
                        use_mp = True
                    else:
                        mp_env = os.environ.get("JARVIS_REGISTRY_MP", "auto").strip().lower()
                        total_slice_bytes = sum(
                            len(item[6]) if item[6] is not None else item[5]
                            for item in parse_queue
                        )
                        if mp_env == "1" or (mp_env != "0" and total_slice_bytes > 256 * 1024):
                            use_mp = True

                if use_mp:
                    workers = min(4, os.cpu_count() or 2, max(2, len(parse_queue) // 16))
                    chunk_size = max(1, (len(parse_queue) + workers - 1) // workers)
                    payloads = [
                        (item[1], item[2], item[4], item[5], item[6], item[7])
                        for item in parse_queue
                    ]
                    chunks = [
                        payloads[i : i + chunk_size]
                        for i in range(0, len(payloads), chunk_size)
                    ]
                    ctx = mp.get_context("spawn") if sys.platform == "win32" else mp.get_context()
                    with ctx.Pool(processes=workers) as pool:
                        chunk_results = pool.map(_parse_uncached_chunk, chunks)
                    results = [res for sub in chunk_results for res in sub]
                else:
                    results = [
                        _parse_uncached_item((item[1], item[2], item[4], item[5], item[6], item[7]))
                        for item in parse_queue
                    ]

                for (idx, _kind, _abs_path, cache_key, _mtime_ns, _size, _sl, _ec), (mf_parsed, cache_entry) in zip(
                    parse_queue, results, strict=True
                ):
                    new_cache[cache_key] = cache_entry
                    parsed_slots[idx] = mf_parsed

        # Prune deleted entries belonging to scanned directories
        scanned_dirs_norm = tuple(
            os.path.normcase(os.path.abspath(str(d))).rstrip("\\/")
            for d in scanned_dirs
            if os.path.isdir(d)
        )
        if scanned_dirs_norm:
            stale_keys = [
                k
                for k in list(new_cache.keys())
                if k not in active_cache_keys and self._belongs_to_scanned_dir(k, scanned_dirs_norm)
            ]
            for sk in stale_keys:
                new_cache.pop(sk, None)
                cache_dirty = True

        raw_manifests = [
            mf for mf in parsed_slots
            if mf is not None and self._is_tool_enabled(mf)
        ]
        manifests = _assign_tool_keys(raw_manifests)

        if misses > 0 or cache_dirty:
            self._write_disk_cache(new_cache)
        else:
            self._disk_cache_mem = new_cache

        get_kernel_metrics().record_discovery(
            kind=metric_kind,
            discovered=len(manifests),
            imported_at_boot=0,
            cache_hits=hits,
            cache_misses=misses,
        )
        return manifests

    def scan(self, *, verify_sha256: bool = False) -> dict[str, PluginManifest]:
        """Index plugins (and actions if actions_dir was configured) without importing modules."""
        entries = self._candidate_entries(self._plugins_dir, self._actions_dir)
        scanned = (self._plugins_dir, self._actions_dir) if self._actions_dir is not None else (self._plugins_dir,)
        manifests = self._scan_entries(
            entries, scanned_dirs=scanned, verify_sha256=verify_sha256, metric_kind="plugins",
        )
        with self._lock:
            self._manifests = manifests
            self._rebuild_alias_index_locked()
        return dict(manifests)

    def scan_actions(self, actions_dir: Path, *, verify_sha256: bool = False) -> dict[str, ToolRef]:
        """Index action *.py files into ToolRef descriptors and merge with loaded plugins."""
        self._actions_dir = Path(actions_dir)
        entries = self._candidate_entries(None, self._actions_dir)
        act_manifests = self._scan_entries(
            entries, scanned_dirs=(self._actions_dir,), verify_sha256=verify_sha256, metric_kind="actions",
        )
        with self._lock:
            existing_non_actions = [
                mf for mf in self._manifests.values()
                if mf.kind != "action"
            ]
            merged = _assign_tool_keys([*existing_non_actions, *act_manifests.values()])
            self._manifests = merged
            self._rebuild_alias_index_locked()
        return dict(act_manifests)

    def scan_unified(
        self,
        plugins_dir: Path | None = None,
        actions_dir: Path | None = None,
        *,
        verify_sha256: bool = False,
    ) -> dict[str, ToolRef]:
        """Index all plugins and actions into a single unified ToolRef registry."""
        if plugins_dir is not None:
            self._plugins_dir = Path(plugins_dir)
        if actions_dir is not None:
            self._actions_dir = Path(actions_dir)
        entries = self._candidate_entries(self._plugins_dir, self._actions_dir)
        scanned = (self._plugins_dir, self._actions_dir) if self._actions_dir is not None else (self._plugins_dir,)
        manifests = self._scan_entries(
            entries, scanned_dirs=scanned, verify_sha256=verify_sha256, metric_kind="plugins",
        )
        with self._lock:
            self._manifests = manifests
            self._rebuild_alias_index_locked()
        return dict(manifests)

    def list_manifests(self) -> list[ToolRef]:
        with self._lock:
            return sorted(self._manifests.values(), key=lambda m: (m.priority, m.tool_key or m.name))

    def get(self, name: str) -> ToolRef | None:
        with self._lock:
            mf = self._manifests.get(name)
            if mf is not None:
                return mf
            for kind_prefix in ("plugin:", "action:"):
                mf = self._manifests.get(f"{kind_prefix}{name}")
                if mf is not None:
                    return mf
            alias_key = self._alias_index.get(name)
            if alias_key is not None:
                return self._manifests.get(alias_key)
            for cand in self._manifests.values():
                if cand.name == name:
                    return cand
            return None

    def get_import_cost_ms(self, name: str) -> float | None:
        mf = self.get(name)
        if mf is None:
            return None
        if mf.import_cost_ms is not None:
            return mf.import_cost_ms
        if mf.estimated_import_cost_ms > 0.0:
            return mf.estimated_import_cost_ms
        return None

    def _persist_import_cost(self, mf: PluginManifest, cost_ms: float) -> None:
        cache_key = _cache_key_for_path(mf.file_path)
        entries = self._disk_cache_mem if self._disk_cache_mem is not None else self._read_disk_cache()
        entry = entries.get(cache_key)
        if isinstance(entry, dict) and not entry.get("skip"):
            updated = dict(entry)
            updated["import_cost_ms"] = cost_ms
            entries[cache_key] = updated
            self._write_disk_cache(entries)

    def load_tool(self, name: str, *, _prefetch: bool = False) -> Any:
        """Lazily import a plugin or action module on first invocation and cache its callable/instance."""
        km = get_kernel_metrics()
        with self._lock:
            mf = self.get(name)
            if mf is None:
                raise KeyError(f"Unknown tool manifest: {name!r}")
            canonical_key = mf.tool_key or mf.name
            if canonical_key in self._loaded:
                if (
                    not _prefetch
                    and canonical_key in self._prefetched_names
                    and canonical_key not in self._used_after_prefetch
                ):
                    self._used_after_prefetch.add(canonical_key)
                    if hasattr(km, "mark_prefetch_used"):
                        km.mark_prefetch_used(canonical_key)
                return self._loaded[canonical_key]

        t0 = time.perf_counter()
        loaded_obj: Any
        if mf.source_kind == "toml_manifest":
            mf_path = Path(mf.file_path)
            mod_part, _, attr_part = (mf.entry or "plugin:Plugin").partition(":")
            py_candidate = mf_path.parent / f"{mod_part.replace('.', '/')}.py"
            if py_candidate.is_file():
                mod_name = f"jarvis_plugin_{mf.name}_{mod_part}"
                spec = importlib.util.spec_from_file_location(mod_name, py_candidate)
                if spec is None or spec.loader is None:
                    raise ImportError(f"Cannot build import spec for {py_candidate}")
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)
            else:
                mod = importlib.import_module(mod_part)
            loaded_obj = getattr(mod, attr_part) if attr_part else mod
            if isinstance(loaded_obj, type):
                loaded_obj = loaded_obj()
        elif mf.source_kind == "action_adapter":
            py_path = Path(mf.file_path)
            mod_name = f"actions.{py_path.stem}"
            mod = sys.modules.get(mod_name)
            if mod is None:
                spec = importlib.util.spec_from_file_location(mod_name, py_path)
                if spec is None or spec.loader is None:
                    raise ImportError(f"Cannot build import spec for {py_path}")
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)
            tool_dict = getattr(mod, "TOOL", None)
            loaded_obj = tool_dict["handler"] if isinstance(tool_dict, dict) and "handler" in tool_dict else mod
        else:
            py_path = Path(mf.file_path)
            mod_name = f"plugins.{py_path.stem}"
            mod = sys.modules.get(mod_name)
            if mod is None:
                spec = importlib.util.spec_from_file_location(mod_name, py_path)
                if spec is None or spec.loader is None:
                    raise ImportError(f"Cannot build import spec for {py_path}")
                mod = importlib.util.module_from_spec(spec)
                sys.modules[mod_name] = mod
                spec.loader.exec_module(mod)
            loaded_obj = mod.run

        cost_ms = round((time.perf_counter() - t0) * 1000.0, 3)

        with self._lock:
            self._loaded[canonical_key] = loaded_obj
            self.imported_names.add(canonical_key)
            if _prefetch:
                self._prefetched_names.add(canonical_key)
            updated_mf = dataclasses.replace(mf, import_cost_ms=cost_ms)
            self._manifests[canonical_key] = updated_mf
            self._persist_import_cost(updated_mf, cost_ms)

        if hasattr(km, "record_tool_import"):
            km.record_tool_import(canonical_key, cost_ms=cost_ms)
        return loaded_obj

    def load_plugin(self, name: str, *, _prefetch: bool = False) -> Any:
        return self.load_tool(name, _prefetch=_prefetch)

    def reload_changed(self) -> dict[str, list[str]]:
        """Detect added, modified (forcing content hash check), and removed manifests cleanly."""
        with self._lock:
            before = dict(self._manifests)
        after = self.scan(verify_sha256=True)

        added = sorted(name for name in after if name not in before)
        removed = sorted(name for name in before if name not in after)
        updated = sorted(
            name
            for name in after
            if name in before
            and (
                after[name].size != before[name].size
                or after[name].mtime_ns != before[name].mtime_ns
                or after[name].sha256 != before[name].sha256
            )
        )
        with self._lock:
            for name in removed + updated:
                self._loaded.pop(name, None)
                self.imported_names.discard(name)
                self._prefetched_names.discard(name)
                self._used_after_prefetch.discard(name)
        diff = {"added": added, "updated": updated, "removed": removed}
        if (added or updated or removed) and self._on_reload is not None:
            self._on_reload(diff)
        return diff
