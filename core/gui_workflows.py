"""Consent-based recording and replay storage for verified GUI clicks."""
from __future__ import annotations

import json
import ntpath
import os
import re
import tempfile
import threading
from datetime import UTC, datetime
from pathlib import Path
from typing import Any

from core.audit_log import AuditLog

_BASE_DIR = Path(__file__).resolve().parents[1]
_WORKFLOW_PATH = _BASE_DIR / "memory" / "gui_workflows.json"
_NAME_RE = re.compile(r"[a-zA-Z0-9][a-zA-Z0-9 _-]{0,63}\Z")
_SENSITIVE_LABEL_RE = re.compile(
    r"\b(password|passcode|secret|parola|pin|otp|cvv|cvc|"
    r"verification code|security code|codice di verifica|codice di sicurezza|"
    r"card number|numero carta|carta di credito|iban)\b",
    re.IGNORECASE,
)
MAX_WORKFLOW_STEPS = 25


def is_sensitive_control_label(value: str) -> bool:
    return bool(_SENSITIVE_LABEL_RE.search(value))


def sanitize_control_label(value: str) -> str:
    return "[REDACTED_FIELD]" if is_sensitive_control_label(value) else value


class GUIWorkflowRecorder:
    def __init__(
        self,
        path: Path | None = None,
        *,
        audit_log: AuditLog | None = None,
    ) -> None:
        self.path = Path(path or _WORKFLOW_PATH)
        self.audit_log = audit_log or AuditLog(_BASE_DIR / "config" / "audit.jsonl")
        self._lock = threading.RLock()
        self._active: dict[str, Any] | None = None
        self._drafts: dict[str, dict[str, Any]] = {}

    def start(
        self,
        name: str,
        window_title: str,
        process_name: str,
        *,
        consent: bool,
    ) -> dict[str, Any]:
        clean_name = self._validate_name(name)
        title = window_title.strip() if isinstance(window_title, str) else ""
        process = self._normalize_process(process_name)
        if not title or not process:
            raise ValueError("La finestra e il processo autorizzati sono obbligatori.")
        if consent is not True:
            raise PermissionError("Serve il consenso esplicito per avviare la registrazione.")

        with self._lock:
            if self._active is not None:
                raise RuntimeError("È già attiva una registrazione GUI.")
            if clean_name in self._drafts or clean_name in self._read_all():
                raise ValueError("Esiste già un workflow con questo nome.")
            self._record_audit(
                "recording_started",
                clean_name,
                title,
                process,
                "Registrazione in memoria avviata con consenso.",
            )
            self._active = {
                "name": clean_name,
                "window_title": title,
                "process": process,
                "recorded_at": datetime.now(UTC).isoformat(),
                "steps": [],
                "redacted_count": 0,
                "reviewed": False,
                "stop_reason": "",
            }
            return self._recording_status(self._active)

    def record_click(
        self, window_title: str, process_name: str, target: str
    ) -> bool:
        process = self._normalize_process(process_name)
        with self._lock:
            active = self._active
            if (
                active is None
                or active["window_title"].casefold() != str(window_title).casefold()
                or active["process"] != process
            ):
                return False
            if (
                not isinstance(target, str)
                or not target.strip()
                or len(target) > 300
                or is_sensitive_control_label(target)
            ):
                active["redacted_count"] += 1
                return False
            active["steps"].append({
                "action": "click",
                "target": target.strip(),
            })
            if len(active["steps"]) >= MAX_WORKFLOW_STEPS:
                active["stop_reason"] = "step_limit"
                self._drafts[active["name"]] = active
                self._active = None
            return True

    def stop(self) -> dict[str, Any]:
        with self._lock:
            if self._active is None:
                raise RuntimeError("Non c'è una registrazione GUI attiva.")
            recording = self._active
            self._active = None
            recording["stop_reason"] = "user"
            self._drafts[recording["name"]] = recording
            self._record_audit(
                "recording_stopped",
                recording["name"],
                recording["window_title"],
                recording["process"],
                (
                    f"Passi={len(recording['steps'])}; "
                    f"campi esclusi={recording['redacted_count']}."
                ),
            )
            return {
                **self._recording_status(recording),
                "active": False,
                "reviewed": False,
            }

    def status(self) -> dict[str, Any]:
        with self._lock:
            if self._active is None:
                return {
                    "active": False,
                    "drafts": [
                        {
                            "name": draft["name"],
                            "steps": len(draft["steps"]),
                            "stop_reason": draft["stop_reason"],
                        }
                        for draft in self._drafts.values()
                    ],
                }
            return self._recording_status(self._active)

    def review(self, name: str) -> dict[str, Any]:
        clean_name = self._validate_name(name)
        with self._lock:
            draft = self._drafts.get(clean_name)
            if draft is None:
                raise ValueError("Workflow in bozza non trovato.")
            self._record_audit(
                "workflow_reviewed",
                clean_name,
                draft["window_title"],
                draft["process"],
                f"Passi={len(draft['steps'])}; campi esclusi={draft['redacted_count']}.",
            )
            draft["reviewed"] = True
            return self._draft_result(draft)

    def save(self, name: str) -> dict[str, Any]:
        clean_name = self._validate_name(name)
        with self._lock:
            draft = self._drafts.get(clean_name)
            if draft is None:
                raise ValueError("Workflow in bozza non trovato.")
            if draft["reviewed"] is not True:
                raise PermissionError("Esaminare il workflow prima di salvarlo.")
            if not draft["steps"]:
                raise ValueError("Non è possibile salvare un workflow senza passi.")
            workflows = self._read_all()
            if clean_name in workflows:
                raise ValueError("Esiste già un workflow con questo nome.")
            workflow = {
                "name": clean_name,
                "window_title": draft["window_title"],
                "process": draft["process"],
                "recorded_at": draft["recorded_at"],
                "steps": [dict(step) for step in draft["steps"]],
            }
            self._record_audit(
                "workflow_save_requested",
                clean_name,
                workflow["window_title"],
                workflow["process"],
                f"Passi={len(workflow['steps'])}.",
            )
            workflows[clean_name] = workflow
            self._write_all(workflows)
            del self._drafts[clean_name]
            self._record_audit(
                "workflow_saved",
                clean_name,
                workflow["window_title"],
                workflow["process"],
                f"Passi={len(workflow['steps'])}.",
            )
            return self._workflow_summary(workflow)

    def list_saved(self) -> list[dict[str, Any]]:
        with self._lock:
            return [
                self._workflow_summary(workflow)
                for workflow in self._read_all().values()
            ]

    def get_saved(self, name: str) -> dict[str, Any]:
        clean_name = self._validate_name(name)
        with self._lock:
            workflow = self._read_all().get(clean_name)
            if workflow is None:
                raise ValueError("Workflow salvato non trovato.")
            return json.loads(json.dumps(workflow))

    def delete(self, name: str) -> bool:
        clean_name = self._validate_name(name)
        with self._lock:
            workflows = self._read_all()
            workflow = workflows.get(clean_name)
            if workflow is None:
                return False
            self._record_audit(
                "workflow_delete_requested",
                clean_name,
                workflow["window_title"],
                workflow["process"],
                "Eliminazione richiesta.",
            )
            del workflows[clean_name]
            self._write_all(workflows)
            self._record_audit(
                "workflow_deleted",
                clean_name,
                workflow["window_title"],
                workflow["process"],
                "Workflow rimosso.",
            )
            return True

    def _read_all(self) -> dict[str, dict[str, Any]]:
        if not self.path.exists():
            return {}
        try:
            data = json.loads(self.path.read_text(encoding="utf-8"))
        except (OSError, json.JSONDecodeError) as exc:
            raise RuntimeError("Archivio workflow GUI non leggibile o non valido.") from exc
        if (
            not isinstance(data, dict)
            or data.get("version") != 1
            or not isinstance(data.get("workflows"), list)
        ):
            raise RuntimeError("Schema archivio workflow GUI non supportato.")
        workflows: dict[str, dict[str, Any]] = {}
        for item in data["workflows"]:
            workflow = self._validate_saved_workflow(item)
            if workflow["name"] in workflows:
                raise RuntimeError("Archivio workflow GUI contiene nomi duplicati.")
            workflows[workflow["name"]] = workflow
        return workflows

    def _write_all(self, workflows: dict[str, dict[str, Any]]) -> None:
        self.path.parent.mkdir(parents=True, exist_ok=True)
        descriptor, temporary_name = tempfile.mkstemp(
            prefix=".gui-workflows-",
            suffix=".tmp",
            dir=self.path.parent,
        )
        temporary = Path(temporary_name)
        try:
            with os.fdopen(descriptor, "w", encoding="utf-8", newline="\n") as handle:
                json.dump(
                    {"version": 1, "workflows": list(workflows.values())},
                    handle,
                    ensure_ascii=False,
                    indent=2,
                )
                handle.write("\n")
            os.replace(temporary, self.path)
        finally:
            temporary.unlink(missing_ok=True)

    def _validate_saved_workflow(self, value: Any) -> dict[str, Any]:
        if not isinstance(value, dict):
            raise RuntimeError("Archivio workflow GUI contiene una voce non valida.")
        name = self._validate_name(value.get("name"))
        title = value.get("window_title")
        process = self._normalize_process(value.get("process"))
        steps = value.get("steps")
        recorded_at = value.get("recorded_at")
        if (
            not isinstance(title, str)
            or not title.strip()
            or not process
            or not isinstance(recorded_at, str)
            or not isinstance(steps, list)
            or not 1 <= len(steps) <= MAX_WORKFLOW_STEPS
        ):
            raise RuntimeError("Archivio workflow GUI contiene metadati non validi.")
        clean_steps = []
        for step in steps:
            if (
                not isinstance(step, dict)
                or step.get("action") != "click"
                or not isinstance(step.get("target"), str)
                or not step["target"].strip()
                or len(step["target"]) > 300
                or is_sensitive_control_label(step["target"])
            ):
                raise RuntimeError("Archivio workflow GUI contiene un passo non valido.")
            clean_steps.append({
                "action": "click",
                "target": step["target"].strip(),
            })
        return {
            "name": name,
            "window_title": title.strip(),
            "process": process,
            "recorded_at": recorded_at,
            "steps": clean_steps,
        }

    def _record_audit(
        self,
        outcome: str,
        name: str,
        window_title: str,
        process: str,
        detail: str,
    ) -> None:
        self.audit_log.record(
            tool="gui_workflow",
            outcome=outcome,
            arguments={
                "name": name,
                "window_title": window_title,
                "process": process,
            },
            detail=f"[F3] {detail}",
        )

    @staticmethod
    def _validate_name(name: Any) -> str:
        if not isinstance(name, str) or not _NAME_RE.fullmatch(name.strip()):
            raise ValueError("Il nome workflow deve contenere 1-64 caratteri validi.")
        return name.strip()

    @staticmethod
    def _normalize_process(value: Any) -> str:
        if not isinstance(value, str) or not value.strip():
            return ""
        return ntpath.basename(value.strip()).casefold()

    @staticmethod
    def _recording_status(recording: dict[str, Any]) -> dict[str, Any]:
        return {
            "active": True,
            "name": recording["name"],
            "window_title": recording["window_title"],
            "process": recording["process"],
            "steps": len(recording["steps"]),
            "redacted_count": recording["redacted_count"],
            "stop_reason": recording["stop_reason"],
        }

    @staticmethod
    def _draft_result(draft: dict[str, Any]) -> dict[str, Any]:
        return {
            **GUIWorkflowRecorder._recording_status(draft),
            "active": False,
            "reviewed": draft["reviewed"],
            "steps": [dict(step) for step in draft["steps"]],
        }

    @staticmethod
    def _workflow_summary(workflow: dict[str, Any]) -> dict[str, Any]:
        return {
            "name": workflow["name"],
            "window_title": workflow["window_title"],
            "process": workflow["process"],
            "steps": len(workflow["steps"]),
        }


_DEFAULT_RECORDER = GUIWorkflowRecorder()


def get_default_recorder() -> GUIWorkflowRecorder:
    return _DEFAULT_RECORDER


def record_gui_click(window_title: str, process_name: str, target: str) -> bool:
    if os.environ.get("JARVIS_GUI_WORKFLOWS") != "1":
        return False
    return _DEFAULT_RECORDER.record_click(window_title, process_name, target)
