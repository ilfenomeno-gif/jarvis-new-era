"""Local, consent-gated storage primitives for the Idea Incubator."""
from __future__ import annotations

import json
import os
import re
import tempfile
import threading
import unicodedata
import uuid
from collections.abc import Callable
from datetime import datetime, timedelta
from pathlib import Path

_STATUSES = frozenset({"active", "archived", "done"})
_EDITABLE_FIELDS = frozenset({"text", "category", "status", "remind_at"})
_REMINDER_COOLDOWN = timedelta(hours=24)
_MAX_TEXT_LENGTH = 2000
_MAX_CATEGORY_LENGTH = 80
_DEFAULT_STORAGE_PATH = Path(__file__).resolve().parents[1] / "data" / "ideas.json"
_PATH_LOCKS_GUARD = threading.Lock()
_PATH_LOCKS: dict[Path, threading.RLock] = {}
_CATEGORY_KEYWORDS = {
    "tech": re.compile(
        r"\b(app|software|tech|tecnolog\w*|codice|programma|digitale|computer)\b",
        re.IGNORECASE,
    ),
    "life": re.compile(
        r"\b(vita|casa|salute|famiglia|abitudin\w*|benessere|quotidian\w*)\b",
        re.IGNORECASE,
    ),
    "work": re.compile(
        r"\b(lavor\w*|ufficio|client\w*|business|azienda|profession\w*)\b",
        re.IGNORECASE,
    ),
    "creative": re.compile(
        r"\b(creativ\w*|scriv\w*|stori\w*|musica|arte|disegn\w*|progett\w*)\b",
        re.IGNORECASE,
    ),
}


class IdeaIncubatorError(RuntimeError):
    """Raised when the local idea store cannot be read or safely updated."""


def _local_now() -> datetime:
    return datetime.now().astimezone()


def _path_lock(path: Path) -> threading.RLock:
    resolved = path.resolve()
    with _PATH_LOCKS_GUARD:
        return _PATH_LOCKS.setdefault(resolved, threading.RLock())


def _normalize_datetime(value: datetime) -> datetime:
    if value.tzinfo is None:
        return value.astimezone()
    return value.astimezone()


def _parse_datetime(value: str, field: str) -> datetime:
    if not isinstance(value, str) or not value:
        raise ValueError(f"{field} deve essere una data ISO8601.")
    try:
        parsed = datetime.fromisoformat(value.replace("Z", "+00:00"))
    except ValueError as exc:
        raise ValueError(f"{field} deve essere una data ISO8601.") from exc
    return _normalize_datetime(parsed)


def _sanitize_text(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("Il testo dell'idea deve essere una stringa.")
    if len(value) > _MAX_TEXT_LENGTH:
        raise ValueError("Il testo dell'idea supera 2000 caratteri.")
    sanitized = "".join(
        character
        for character in value
        if unicodedata.category(character) != "Cc"
    ).strip()
    if not sanitized:
        raise ValueError("Il testo dell'idea non può essere vuoto.")
    return sanitized


def _sanitize_category(value: str) -> str:
    if not isinstance(value, str):
        raise ValueError("La categoria deve essere una stringa.")
    category = "".join(
        character
        for character in value
        if unicodedata.category(character) != "Cc"
    ).strip()
    if not category:
        raise ValueError("La categoria non può essere vuota.")
    if len(category) > _MAX_CATEGORY_LENGTH:
        raise ValueError("La categoria supera 80 caratteri.")
    return category


def _auto_category(text: str) -> str:
    for category, pattern in _CATEGORY_KEYWORDS.items():
        if pattern.search(text):
            return category
    return "altro"


def _validate_record(record: object) -> dict:
    required = {
        "id",
        "text",
        "category",
        "created_at",
        "updated_at",
        "remind_at",
        "last_reminded_at",
        "status",
        "notes",
    }
    if not isinstance(record, dict) or not required.issubset(record):
        raise IdeaIncubatorError("Archivio idee corrotto: record incompleto.")
    if (
        not isinstance(record["id"], str)
        or not record["id"]
        or not isinstance(record["text"], str)
        or len(record["text"]) > _MAX_TEXT_LENGTH
        or not isinstance(record["category"], str)
        or not isinstance(record["notes"], str)
        or not isinstance(record["status"], str)
        or record["status"] not in _STATUSES
    ):
        raise IdeaIncubatorError("Archivio idee corrotto: record non valido.")
    for field in ("created_at", "updated_at"):
        try:
            _parse_datetime(record[field], field)
        except ValueError as exc:
            raise IdeaIncubatorError(
                "Archivio idee corrotto: data non valida."
            ) from exc
    for field in ("remind_at", "last_reminded_at"):
        value = record[field]
        if value is not None:
            try:
                _parse_datetime(value, field)
            except ValueError as exc:
                raise IdeaIncubatorError(
                    "Archivio idee corrotto: data non valida."
                ) from exc
    return dict(record)


class IdeaIncubator:
    """Persist ideas locally in an atomically replaced JSON file."""

    def __init__(
        self,
        path: str | Path | None = None,
        *,
        clock: Callable[[], datetime] = _local_now,
    ) -> None:
        self._path = Path(path) if path is not None else _DEFAULT_STORAGE_PATH
        self._lock = _path_lock(self._path)
        self._clock = clock

    def _now(self) -> datetime:
        value = self._clock()
        if not isinstance(value, datetime):
            raise TypeError("Il clock delle idee deve restituire un datetime.")
        return _normalize_datetime(value)

    def _read_ideas(self) -> list[dict]:
        try:
            contents = self._path.read_text(encoding="utf-8")
        except FileNotFoundError:
            return []
        except UnicodeDecodeError as exc:
            raise IdeaIncubatorError(
                "Archivio idee corrotto: codifica non valida."
            ) from exc
        except OSError as exc:
            raise IdeaIncubatorError(
                f"Impossibile leggere l'archivio idee ({type(exc).__name__})."
            ) from exc
        try:
            document = json.loads(contents)
        except json.JSONDecodeError as exc:
            raise IdeaIncubatorError(
                "Archivio idee corrotto: JSON non valido."
            ) from exc
        if not isinstance(document, dict) or not isinstance(
            document.get("ideas"), list
        ):
            raise IdeaIncubatorError(
                "Archivio idee corrotto: attesa una lista 'ideas'."
            )
        return [_validate_record(item) for item in document["ideas"]]

    def _write_ideas(self, ideas: list[dict]) -> None:
        temporary_path: Path | None = None
        try:
            self._path.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(
                mode="w",
                encoding="utf-8",
                dir=self._path.parent,
                prefix=f".{self._path.name}.",
                suffix=".tmp",
                delete=False,
            ) as handle:
                temporary_path = Path(handle.name)
                json.dump(
                    {"ideas": ideas},
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.write("\n")
                handle.flush()
                os.fsync(handle.fileno())
            os.replace(temporary_path, self._path)
        except OSError as exc:
            raise IdeaIncubatorError(
                f"Impossibile salvare l'archivio idee ({type(exc).__name__})."
            ) from exc
        finally:
            if temporary_path is not None:
                try:
                    temporary_path.unlink()
                except FileNotFoundError:
                    pass
                except OSError as exc:
                    raise IdeaIncubatorError(
                        "Impossibile rimuovere il file temporaneo dell'archivio idee."
                    ) from exc

    def save(self, text: str, category: str | None = None) -> dict:
        sanitized_text = _sanitize_text(text)
        sanitized_category = (
            _sanitize_category(category)
            if category is not None
            else _auto_category(sanitized_text)
        )
        now = self._now().isoformat(timespec="seconds")
        idea = {
            "id": str(uuid.uuid4()),
            "text": sanitized_text,
            "category": sanitized_category,
            "created_at": now,
            "updated_at": now,
            "remind_at": None,
            "last_reminded_at": None,
            "status": "active",
            "notes": "",
        }
        with self._lock:
            ideas = self._read_ideas()
            ideas.append(idea)
            self._write_ideas(ideas)
        return dict(idea)

    def list(self, status: str = "active") -> list[dict]:
        if not isinstance(status, str) or status not in _STATUSES:
            raise ValueError("status deve essere active, archived o done.")
        with self._lock:
            return [
                dict(idea)
                for idea in self._read_ideas()
                if idea["status"] == status
            ]

    def get(self, idea_id: str) -> dict | None:
        with self._lock:
            for idea in self._read_ideas():
                if idea["id"] == idea_id:
                    return dict(idea)
        return None

    def update(self, idea_id: str, **fields) -> dict:
        unknown = set(fields) - _EDITABLE_FIELDS
        if unknown:
            raise ValueError("Campi di aggiornamento non consentiti.")
        if not fields:
            raise ValueError("Specificare almeno un campo da aggiornare.")
        updates = dict(fields)
        if "text" in updates:
            updates["text"] = _sanitize_text(updates["text"])
        if "category" in updates:
            updates["category"] = _sanitize_category(updates["category"])
        if "status" in updates and (
            not isinstance(updates["status"], str)
            or updates["status"] not in _STATUSES
        ):
            raise ValueError("status deve essere active, archived o done.")
        if "remind_at" in updates and updates["remind_at"] is not None:
            updates["remind_at"] = _parse_datetime(
                updates["remind_at"], "remind_at"
            ).isoformat(timespec="seconds")

        with self._lock:
            ideas = self._read_ideas()
            for index, idea in enumerate(ideas):
                if idea["id"] != idea_id:
                    continue
                updated = dict(idea)
                updated.update(updates)
                updated["updated_at"] = self._now().isoformat(timespec="seconds")
                ideas[index] = updated
                self._write_ideas(ideas)
                return dict(updated)
        raise IdeaIncubatorError("Idea non trovata.")

    def delete(self, idea_id: str) -> bool:
        with self._lock:
            ideas = self._read_ideas()
            remaining = [idea for idea in ideas if idea["id"] != idea_id]
            if len(remaining) == len(ideas):
                return False
            self._write_ideas(remaining)
            return True

    def due_for_reminder(
        self, now: datetime | None = None
    ) -> list[dict]:
        current = _normalize_datetime(now) if now is not None else self._now()
        with self._lock:
            due = []
            for idea in self._read_ideas():
                if idea["status"] != "active" or idea["remind_at"] is None:
                    continue
                remind_at = _parse_datetime(idea["remind_at"], "remind_at")
                if remind_at > current:
                    continue
                last_reminded = idea["last_reminded_at"]
                if last_reminded is not None and (
                    current - _parse_datetime(last_reminded, "last_reminded_at")
                    < _REMINDER_COOLDOWN
                ):
                    continue
                due.append(dict(idea))
            return due

    def mark_reminded(self, idea_id: str) -> None:
        now = self._now().isoformat(timespec="seconds")
        with self._lock:
            ideas = self._read_ideas()
            for index, idea in enumerate(ideas):
                if idea["id"] != idea_id:
                    continue
                updated = dict(idea)
                updated["last_reminded_at"] = now
                updated["updated_at"] = now
                ideas[index] = updated
                self._write_ideas(ideas)
                return
        raise IdeaIncubatorError("Idea non trovata.")
