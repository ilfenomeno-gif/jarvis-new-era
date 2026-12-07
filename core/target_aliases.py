"""Explicit, validated aliases for application, game, file and website targets."""
from __future__ import annotations

import hashlib
import json
import logging
import re
from pathlib import Path
from urllib.parse import urlsplit

from core.browser_url import normalize_http_url
from core.guardrails import redact_sensitive, resolve_safe_path
from memory.memory_manager import MAX_VALUE_LENGTH, load_memory, update_memory

_ASSOCIATION = re.compile(
    r"\b(?:chiama\w*|chiamer\w*|alias|soprannome|associa\w*|collega\w*|"
    r"ricorda\w*|denomina\w*|call|associate|remember|nickname)\b", re.I
)
_SENSITIVE = re.compile(r"\b(?:password|passwd|token|segreto|secret|credenzial\w*|api[_ -]?key)\b", re.I)
_NEGATION = re.compile(r"\b(?:non|mai|not|never|don['’]t)\b", re.I)
_LOG = logging.getLogger(__name__)


def _key(alias: str) -> str:
    normalized = alias.casefold()
    label = re.sub(r"[^\w]+", "_", normalized, flags=re.UNICODE).strip("_")[:35]
    digest = hashlib.sha256(normalized.encode("utf-8")).hexdigest()[:12]
    return f"target_alias_{label}_{digest}"


def mentioned(text: str, phrase: str) -> bool:
    return bool(phrase and re.search(rf"(?<!\w){re.escape(phrase)}(?!\w)", text, re.I))


def _validate_alias(alias: str) -> str:
    alias = alias.strip()
    if (
        not 2 <= len(alias) <= 64
        or not re.fullmatch(r"[\w .-]+", alias, re.UNICODE)
        or not any(char.isalnum() for char in alias)
    ):
        raise ValueError("Alias non valido: usare un nome breve senza percorsi o comandi.")
    if _SENSITIVE.search(alias) or redact_sensitive(alias) != alias:
        raise ValueError("L'alias non può contenere credenziali.")
    return alias


def remember_alias(alias: str, kind: str, target: str, request: str) -> str:
    alias = _validate_alias(alias)
    target = target.strip()
    request = str(request or "")
    if (
        not _ASSOCIATION.search(request) or _NEGATION.search(request)
        or not mentioned(request, alias) or not mentioned(request, target)
    ):
        raise ValueError("L'associazione deve essere dichiarata esplicitamente dall'utente nel messaggio corrente.")
    if not target or len(target) > 250 or _SENSITIVE.search(target) or redact_sensitive(target) != target:
        raise ValueError("Destinazione non valida o contenente credenziali.")
    data = {"alias": alias, "kind": kind, "target": target}
    if kind == "app":
        from actions import app_launcher

        app = app_launcher._validated_name(target)
        if app is None:
            raise ValueError("Per un'app specificare solo il nome, non un percorso o comando.")
        path = app_launcher.find_executable(app)
        if path is None or app_launcher._is_blocked(path):
            raise ValueError("Applicazione non trovata o in una posizione bloccata.")
        launch_target = path
        if path.suffix.casefold() == ".lnk":
            launch_target, arguments = app_launcher._resolve_shortcut(path)
            if launch_target is None or arguments or app_launcher._is_blocked(launch_target):
                raise ValueError("Collegamento non sicuro o non verificabile.")
        if launch_target.stem.casefold() in app_launcher._BLOCKED_EXECUTABLES:
            raise ValueError("Interpreti e shell non sono consentiti.")
        data["path"] = str(path)
        data["launch_target"] = str(launch_target)
    elif kind == "game":
        from actions import game_launcher

        games = [game for game in game_launcher.list_games() if game["name"].casefold() == target.casefold()]
        if len(games) != 1:
            raise ValueError("Il gioco deve corrispondere a una sola installazione Steam/Epic.")
        game = games[0]
        root = game["root"].resolve()
        if not root.is_dir() or game["store"] not in {"steam", "epic"}:
            raise ValueError("Installazione del gioco non valida.")
        data["store"] = game["store"]
        data["root"] = str(root)
        if game["store"] == "steam":
            appid = str(game.get("appid") or "")
            if not re.fullmatch(r"\d+", appid):
                raise ValueError("Identificativo Steam non valido.")
            data["appid"] = appid
        else:
            exe = game.get("exe")
            if (
                not isinstance(exe, Path) or not exe.is_file()
                or not exe.resolve().is_relative_to(root)
                or exe.suffix.casefold() != ".exe"
                or game_launcher._BLOCKED_EXE.search(exe.name)
            ):
                raise ValueError("Eseguibile Epic non valido.")
            data["exe"] = str(exe.resolve())
    elif kind == "file":
        path = resolve_safe_path(target)
        if not path.is_file():
            raise ValueError("File non trovato.")
        data["target"] = str(path)
    elif kind == "site":
        url = normalize_http_url(target)
        parsed = urlsplit(url)
        if parsed.query or parsed.fragment:
            raise ValueError("Per sicurezza l'URL salvato non può contenere query o frammenti.")
        data["target"] = url
    else:
        raise ValueError("Tipo destinazione non supportato: usare app, game, file o site.")
    value = json.dumps(data, ensure_ascii=False, separators=(",", ":"))
    if len(value) > MAX_VALUE_LENGTH:
        raise ValueError("Associazione troppo lunga per la memoria.")
    if redact_sensitive(value) != value:
        raise ValueError("L'associazione contiene possibili credenziali.")
    update_memory({"notes": {_key(alias): {"value": value}}})
    return f"Associazione salvata: {alias} ({kind})."


def lookup_alias(alias: str, kind: str) -> dict[str, str] | None:
    try:
        normalized = _validate_alias(alias)
    except ValueError:
        return None
    entry = load_memory().get("notes", {}).get(_key(normalized))
    if entry is None:
        return None
    value = entry.get("value") if isinstance(entry, dict) else entry
    if not isinstance(value, str):
        raise ValueError("Associazione salvata non valida.")
    try:
        data = json.loads(value)
    except json.JSONDecodeError as exc:
        raise ValueError("Associazione salvata non valida.") from exc
    if (
        not isinstance(data, dict)
        or not all(isinstance(k, str) and isinstance(v, str) for k, v in data.items())
        or data.get("alias", "").casefold() != normalized.casefold()
        or data.get("kind") not in {"app", "game", "file", "site"}
        or not data.get("target")
    ):
        raise ValueError("Associazione salvata non valida.")
    if data["kind"] != kind:
        raise ValueError(f"L'alias è associato a una risorsa di tipo {data['kind']}, non {kind}.")
    return data


def matching_alias_kinds(request: str) -> set[str]:
    if not re.search(r"\b(?:apri|aprimi|avvia|lancia|open|start)\b", request or "", re.I):
        return set()
    kinds = set()
    notes = load_memory().get("notes", {})
    if not isinstance(notes, dict):
        raise ValueError("Sezione note della memoria non valida.")
    for key, entry in notes.items():
        if not isinstance(key, str) or not key.startswith("target_alias_"):
            continue
        value = entry.get("value") if isinstance(entry, dict) else entry
        if not isinstance(value, str):
            _LOG.warning("Associazione target non valida nella memoria.")
            continue
        try:
            data = json.loads(value)
        except json.JSONDecodeError:
            _LOG.warning("Associazione target non valida nella memoria.")
            continue
        if not isinstance(data, dict):
            _LOG.warning("Associazione target non valida nella memoria.")
            continue
        alias, kind = data.get("alias"), data.get("kind")
        if isinstance(alias, str) and isinstance(kind, str) and kind in {"app", "game", "file", "site"} and mentioned(request, alias):
            checked = lookup_alias(alias, kind)
            if checked is not None and _key(alias) == key:
                kinds.add(kind)
    return kinds
