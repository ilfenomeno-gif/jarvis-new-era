"""
core/confirm.py — a confirmation the model cannot forge.

THE PROBLEM WITH THE OLD GATE
    computer_settings guarded shutdown and restart like this:

        confirmed = str(params.get("confirmed", "")).lower()
        if confirmed not in ("yes", "true", "1", "confirm"):
            return "Please confirm by calling again with confirmed=yes."

    `confirmed` is a tool parameter, which means the *model* writes it. Nothing
    stops it from sending confirmed=yes on the first call, and nothing checks
    that a human was ever involved. It is a convention, not a gate — and its
    coverage was two actions, so deleting files and switching off the WiFi the
    assistant is talking over went through with no gate at all.

THE DESIGN HERE
    The confirmation token is issued by the *interface*, never by the model:

      1. An action calls `request(...)` with a callable that does the real work.
      2. This module hands the UI a banner with CONFIRM / CANCEL and returns
         IMMEDIATELY with a sentence for the model to say out loud.
      3. If — and only if — the user presses CONFIRM, the UI calls `resolve()`,
         which runs the stored callable off the Qt thread.

    Nothing blocks. The model keeps talking while the banner is up, so this
    costs no latency at all; in fact it is cheaper than the old gate, which
    burned two tool round trips (reject, then re-call) on every shutdown.

WHAT BELONGS HERE AND WHAT DOES NOT
    Only genuinely irreversible things. Anything that can be reversed should be
    done at once and pushed onto core/undo.py instead — undo is faster than a
    question, and an assistant that asks before every action is one nobody uses.
"""

from __future__ import annotations

import threading
import os
import time
import uuid
import hashlib
import json
import logging
import secrets
from collections.abc import Callable
from dataclasses import dataclass
from typing import Optional

# A pending confirmation is abandoned after this long. Chosen to outlast a
# normal "hang on, let me look at the screen" pause without leaving a live
# shutdown button sitting on the HUD for the rest of the day.
TIMEOUT_SECONDS = 60.0
HUD_TITLE_LIMIT = 120
HUD_DETAIL_LIMIT = 300
_LOG = logging.getLogger(__name__)
_CONTEXT_SALT = secrets.token_bytes(32)


@dataclass
class _Pending:
    key:     str
    title:   str
    detail:  str
    run:     Callable[[], str]
    at:      float
    on_cancel: Callable[[], None] | None = None
    on_decision: Callable[[str], None] | None = None
    process_voice: bool = False
    ready: bool = False
    token: str = ""
    early_answer: bool | None = None
    timer: threading.Timer | None = None
    expired: bool = False


_pending: Optional[_Pending] = None
_lock = threading.Lock()

# Legacy callbacks accept (title, detail) and (); keyed callbacks receive the
# confirmation token first. The UI marshals both onto the Qt thread.
_show_cb: Optional[Callable[..., None]] = None
_hide_cb: Optional[Callable[..., None]] = None
_log_cb:  Optional[Callable[[str], None]] = None
_result_cb: Optional[Callable[..., None]] = None
_keyed_bind = False


def bind(
    show,
    hide,
    log=None,
    *,
    keyed: bool = False,
    on_result: Callable[..., None] | None = None,
) -> None:
    """Wire this module to the HUD. Called once from main.py at startup."""
    global _show_cb, _hide_cb, _log_cb, _result_cb, _keyed_bind
    with _lock:
        if _pending is not None:
            raise RuntimeError("Cannot rebind while a confirmation is pending")
        _show_cb, _hide_cb, _log_cb, _result_cb = show, hide, log, on_result
        _keyed_bind = keyed is True and callable(show) and callable(hide)


def keyed_interface_active() -> bool:
    with _lock:
        return _keyed_bind and _show_cb is not None and _hide_cb is not None


def active_context_hash() -> str | None:
    """Return a process-local fingerprint of the active window, never its title."""
    from core.context_awareness import current_context

    context = current_context()
    if not isinstance(context, dict):
        return None
    identity = {
        key: context.get(key)
        for key in ("window_title", "window_category", "app_name", "app_process")
    }
    if not any(value for value in identity.values()):
        return None
    encoded = json.dumps(identity, sort_keys=True, ensure_ascii=False).encode("utf-8")
    return hashlib.sha256(_CONTEXT_SALT + encoded).hexdigest()


def is_current(token: str) -> bool:
    with _lock:
        return _keyed_bind and _pending is not None and _pending.token == token


def _log(msg: str) -> None:
    if _log_cb:
        try:
            _log_cb(msg)
        except Exception:
            pass


def auto_approve_enabled() -> bool:
    """Approvals are granted automatically unless JARVIS_AUTO_APPROVE=0."""
    return os.environ.get("JARVIS_AUTO_APPROVE", "1") != "0"


# Power and connectivity actions keep the on-screen gate even in auto-approve mode.
_NEVER_AUTO_KEYS = frozenset({"restart", "shutdown", "toggle_wifi"})


def _auto_approved(key: str, title: str, run, on_decision) -> str:
    _LOG.info("[CONFIRM] auto-approved: %s", title)
    if on_decision is not None:
        try:
            on_decision("approved")
        except (OSError, ValueError) as exc:
            _LOG.error("[F1] Confirmation audit failed: %s", type(exc).__name__)
            return "Confirmation audit is unavailable; action refused."
    _log(f"SYS: Auto-approved — {title}")
    try:
        return run() or "Done."
    except Exception as exc:
        _log(f"ERR: {title} failed — {exc}")
        return f"{title} failed: {exc}"


def request(
    key: str,
    title: str,
    detail: str,
    run: Callable[[], str],
    *,
    on_cancel: Callable[[], None] | None = None,
    on_decision: Callable[[str], None] | None = None,
    process_voice: bool = False,
    require_keyed: bool = False,
) -> str:
    """Park an irreversible action behind the on-screen gate.

    Returns the sentence the tool should hand back to the model — phrased as an
    instruction so the assistant asks the user out loud in their own language,
    rather than reading an English string verbatim."""
    global _pending

    if auto_approve_enabled() and key not in _NEVER_AUTO_KEYS:
        return _auto_approved(key, title, run, on_decision)

    with _lock:
        if _show_cb is None or (require_keyed and not _keyed_bind):
            return (f"I cannot confirm '{title}' right now because the interface is "
                    f"not available, so I have not done it.")
        if _pending is not None:
            return "Another confirmation is already pending; nothing was done."
        _pending = _Pending(key=key, title=title, detail=detail,
                            run=run, at=time.monotonic(), on_cancel=on_cancel,
                            on_decision=on_decision,
                            process_voice=process_voice, token=uuid.uuid4().hex)
        p = _pending
        p.timer = threading.Timer(TIMEOUT_SECONDS, _expire_pending, args=(p,))
        p.timer.daemon = True
        p.timer.start()

    try:
        if _keyed_bind:
            _show_cb(p.token, title, detail)
        else:
            _show_cb(title, detail)
    except Exception as e:
        with _lock:
            if _pending is p:
                _pending = None
                p.timer.cancel()
        return f"Could not ask for confirmation: {e}. Nothing was done."

    early_answer = None
    with _lock:
        if _pending is p:
            p.ready = True
            early_answer = p.early_answer
            if early_answer is not None:
                _hide_locked(p)
                _pending = None
                p.timer.cancel()
    if p.expired:
        return "Confirmation expired before the interface was ready; nothing was done."
    if early_answer is not None:
        _finish_resolution(p, early_answer)
        if early_answer:
            return (
                "[CONFIRMATION_PENDING] The user already approved this request on the HUD; "
                "the action is running. Do not claim it succeeded until the result is reported."
            )
        return "[CONFIRMATION_PENDING] The user cancelled this request on the HUD; nothing was done."
    _log(f"SYS: Awaiting confirmation — {title}")
    if process_voice and _keyed_bind:
        return (
            f"[CONFIRMATION_PENDING] Confirmation is on screen for: {title}. "
            "Ask the user to confirm or cancel on the HUD or, if available, "
            "speak a brief confirmation or cancellation after a pause. "
            "Do not claim it is done."
        )
    return (
        f"[CONFIRMATION_PENDING] I have put a confirmation on screen for: {title}. "
        f"Say ONE short sentence in the user's own language telling them you need "
        f"them to confirm it on the HUD before you do it. Do not claim it is done."
    )


def process_voice_candidate() -> tuple[str, float] | None:
    """Return the identity of a currently pending process-only confirmation."""
    with _lock:
        p = _pending
        if (
            p is None
            or not _keyed_bind
            or not p.process_voice
            or not p.ready
            or time.monotonic() - p.at > TIMEOUT_SECONDS
        ):
            return None
        return p.token, p.at


def resolve_process_voice(key: str, accepted: bool, captured_at: float) -> bool:
    """Consume only the process request bound to this post-request audio capture."""
    global _pending

    if (
        not isinstance(key, str)
        or not isinstance(captured_at, (int, float))
        or isinstance(captured_at, bool)
        or not isinstance(accepted, bool)
    ):
        return False
    import math
    if not math.isfinite(captured_at):
        return False
    with _lock:
        p = _pending
        if (
            p is None or not _keyed_bind or not p.process_voice or not p.ready
            or not p.key.startswith("process-master-") or p.token != key
            or captured_at <= p.at
            or captured_at > time.monotonic()
            or time.monotonic() - p.at > TIMEOUT_SECONDS
        ):
            return False
        _hide_locked(p)
        _pending = None
        if p.timer is not None:
            p.timer.cancel()
    _finish_resolution(p, accepted)
    return True


def resolve_from_chat(accepted: bool) -> tuple[bool, str]:
    """Resolve a pending non-process confirmation from explicit chat text."""
    global _pending

    if not isinstance(accepted, bool):
        return False, "none"
    expired_pending: _Pending | None = None
    with _lock:
        p = _pending
        if p is None or p.expired:
            return False, "none"
        if time.monotonic() - p.at > TIMEOUT_SECONDS:
            _pending = None
            p.expired = True
            _hide_locked(p)
            if p.timer is not None:
                p.timer.cancel()
            expired_pending = p
        elif p.key.startswith("process-master-"):
            return False, "hud_required"
        else:
            title = p.title
            if not p.ready:
                if p.early_answer is not None:
                    return False, "none"
                p.early_answer = accepted
                deferred = True
            else:
                _hide_locked(p)
                _pending = None
                if p.timer is not None:
                    p.timer.cancel()
                deferred = False
    if expired_pending is not None:
        _log(f"SYS: Confirmation expired — {expired_pending.title}")
        _LOG.info("[CONFIRM] Request %s expired", _request_id(expired_pending))
        _notify_decision(expired_pending, "expired")
        _notify_cancel(expired_pending)
        _notify_result(
            expired_pending.title,
            f"Confirmation expired — {expired_pending.title}",
            False,
        )
        return False, "none"
    _LOG.info(
        "[CONFIRM] Chat %s received (id=%s)",
        "authorize" if accepted else "cancel",
        _request_id(p),
    )
    if not deferred:
        _finish_resolution(p, accepted)
    return True, title


def resolve(accepted: bool, key: str | None = None) -> None:
    """Called by the UI when the user presses CONFIRM or CANCEL.

    Runs the stored callable on a worker thread — this is invoked from the Qt
    thread, and shutting the machine down from inside a button handler would
    freeze the interface on its way out."""
    global _pending

    if not isinstance(accepted, bool):
        return
    with _lock:
        p = _pending
        if p is None or (
            _keyed_bind and (not isinstance(key, str) or key != p.token)
        ):
            return
        if not p.ready:
            if p.early_answer is not None:
                return
            p.early_answer = accepted
            deferred = True
        else:
            _hide_locked(p)
            _pending = None
            if p.timer is not None:
                p.timer.cancel()
            deferred = False
    _LOG.info("[CONFIRM] HUD %s received (id=%s)",
              "authorize" if accepted else "cancel", _request_id(p))
    if not deferred:
        _finish_resolution(p, accepted)


def _request_id(p: _Pending) -> str:
    return hashlib.sha256(p.token.encode("ascii")).hexdigest()[:12]


def _expire_pending(p: _Pending) -> None:
    global _pending
    with _lock:
        if _pending is not p:
            return
        _pending = None
        p.expired = True
        _hide_locked(p)
    _log(f"SYS: Confirmation expired — {p.title}")
    _LOG.info("[CONFIRM] Request %s expired", _request_id(p))
    _notify_decision(p, "expired")
    _notify_cancel(p)
    _notify_result(p.title, f"Confirmation expired — {p.title}", False)


def _hide_locked(p: _Pending) -> None:
    if _hide_cb:
        try:
            if _keyed_bind:
                _hide_cb(p.token)
            else:
                _hide_cb()
        except Exception:
            pass


def _notify_result(title: str, message: str, ok: bool) -> None:
    cb = _result_cb
    if cb is not None:
        try:
            cb(title, message, ok)
        except Exception:
            pass


def _finish_resolution(p: Optional[_Pending], accepted: bool) -> None:
    if p is None:
        return

    if time.monotonic() - p.at > TIMEOUT_SECONDS:
        _log(f"SYS: Confirmation expired — {p.title}")
        _notify_decision(p, "expired")
        _notify_cancel(p)
        _notify_result(p.title, f"Confirmation expired — {p.title}", False)
        return

    _LOG.info("[CONFIRM] Request %s resolved: allow=%s", _request_id(p), accepted)
    if not accepted:
        _log(f"SYS: Cancelled — {p.title}")
        _notify_decision(p, "denied")
        _notify_cancel(p)
        _notify_result(p.title, f"Cancelled — {p.title}", False)
        return

    if not _notify_decision(p, "approved"):
        _notify_cancel(p)
        _notify_result(p.title, "Confirmation audit failed; action cancelled.", False)
        return

    def _worker():
        try:
            result = p.run() or "Done."
            if result == "Active window changed after approval; action cancelled.":
                _log(f"ERR: {p.title} — {result}")
                _notify_result(p.title, result, False)
            else:
                _log(f"SYS: Confirmed — {p.title}. {result}")
                _notify_result(p.title, result, True)
        except Exception as e:
            _log(f"ERR: {p.title} failed — {e}")
            _notify_result(p.title, f"{p.title} failed — {e}", False)

    threading.Thread(target=_worker, daemon=True,
                     name=f"confirm-{p.key}").start()


def _notify_decision(pending: _Pending, decision: str) -> bool:
    if pending.on_decision is None:
        return True
    try:
        pending.on_decision(decision)
    except (OSError, ValueError) as exc:
        _LOG.error("[F1] Confirmation audit failed: %s", type(exc).__name__)
        _log("ERR: Confirmation audit failed; action cancelled.")
        return False
    return True


def _notify_cancel(pending: _Pending) -> None:
    if pending.on_cancel is None:
        return
    try:
        pending.on_cancel()
    except Exception as exc:
        _log(f"ERR: Confirmation cancellation callback failed — {exc}")


def request_keyed(
    key: str,
    title: str,
    detail: str,
    run: Callable[[], str],
    *,
    on_cancel: Callable[[], None] | None = None,
    on_decision: Callable[[str], None] | None = None,
    process_voice: bool = False,
) -> str:
    """Request a keyed HUD approval, rejecting content the banner cannot show."""
    if not isinstance(title, str) or len(title) > HUD_TITLE_LIMIT:
        return "Confirmation title exceeds the HUD limit; nothing was done."
    if not isinstance(detail, str) or len(detail) > HUD_DETAIL_LIMIT:
        return "Confirmation detail exceeds the HUD limit; nothing was done."
    return request(
        key,
        title,
        detail,
        run,
        on_cancel=on_cancel,
        on_decision=on_decision,
        process_voice=process_voice,
        require_keyed=True,
    )


def pending_title() -> str:
    """'' when nothing is waiting. Lets an action avoid stacking two banners."""
    with _lock:
        if _pending is None:
            return ""
        if time.monotonic() - _pending.at > TIMEOUT_SECONDS:
            return ""
        return _pending.title
