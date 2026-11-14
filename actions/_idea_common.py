"""Shared gates and helpers for Idea Incubator actions."""
from __future__ import annotations

import json
import os
import re
from datetime import datetime, time, timedelta
from urllib.parse import urlsplit

from core.idea_incubator import IdeaIncubator

FEATURE_FLAG = "JARVIS_IDEA_INCUBATOR"


def gate(parameters: dict | None) -> dict | None:
    if os.environ.get(FEATURE_FLAG) != "1":
        return {"ok": False, "error": "disabled"}
    values = parameters if isinstance(parameters, dict) else {}
    if values.get("consent") is not True:
        return {"ok": False, "error": "explicit_consent_required"}
    return None


def get_idea_store() -> IdeaIncubator:
    return IdeaIncubator()


def encode(value: object) -> str:
    return json.dumps(value, ensure_ascii=False)


def parse_reminder_when(value: str, now: datetime | None = None) -> str:
    if not isinstance(value, str) or not value.strip() or len(value) > 64:
        raise ValueError("when deve essere una data ISO8601, 'Nd' o 'tomorrow'.")
    current = (now or datetime.now().astimezone()).astimezone()
    normalized = value.strip().casefold()
    relative_days = re.fullmatch(r"([1-9]\d{0,3})d", normalized)
    if relative_days:
        days = int(relative_days.group(1))
        target = (
            current.replace(tzinfo=None) + timedelta(days=days)
        ).astimezone()
    elif normalized in {"tomorrow", "domani"}:
        target = (
            current.replace(tzinfo=None) + timedelta(days=1)
        ).astimezone()
    elif re.fullmatch(r"\d{4}-\d{2}-\d{2}", value.strip()):
        try:
            date_value = datetime.strptime(value.strip(), "%Y-%m-%d").date()
        except ValueError as exc:
            raise ValueError(
                "when deve essere una data ISO8601, 'Nd' o 'tomorrow'."
            ) from exc
        target = datetime.combine(
            date_value,
            time(hour=9),
        ).astimezone()
    else:
        try:
            target = datetime.fromisoformat(value.strip().replace("Z", "+00:00"))
        except ValueError:
            raise ValueError(
                "when deve essere una data ISO8601, 'Nd' o 'tomorrow'."
            ) from None
        if target.tzinfo is None:
            target = target.astimezone()
    return target.astimezone().isoformat(timespec="seconds")


def source_record(value: object) -> dict | None:
    if not isinstance(value, dict):
        return None
    title = value.get("title")
    url = value.get("url")
    if not isinstance(title, str) or not isinstance(url, str):
        return None
    title = title.strip()[:200]
    url = url.strip()
    try:
        parsed = urlsplit(url)
    except ValueError:
        return None
    if not title or parsed.scheme not in {"http", "https"} or not parsed.netloc:
        return None
    return {"title": title, "url": url[:2048]}
