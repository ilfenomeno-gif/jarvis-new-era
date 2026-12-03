"""Opt-in local screen monitoring with a payment-screen stop condition."""
import json
import os

from core.screen_watchdog import ScreenWatchdog

FEATURE_FLAG = "JARVIS_SCREEN_WATCHDOG"


def run(parameters=None, cancel_signal=None) -> str:
    if os.environ.get(FEATURE_FLAG) != "1":
        return json.dumps({
            "ok": False,
            "error": "disabled",
            "message": "Monitoraggio schermo disabilitato.",
        }, ensure_ascii=False)
    values = parameters or {}
    window_title = values.get("window_title")
    consent = values.get("consent")
    if not isinstance(window_title, str) or not window_title.strip():
        raise ValueError("window_title è obbligatorio.")
    if not isinstance(consent, bool):
        raise ValueError("consent deve essere booleano.")
    if not consent:
        return json.dumps({
            "ok": False,
            "error": "explicit_consent_required",
        }, ensure_ascii=False)
    watch_keywords = values.get("watch_keywords")
    if isinstance(watch_keywords, str):
        watch_keywords = [kw.strip() for kw in watch_keywords.split(",") if kw.strip()]
    extra = {"watch_keywords": watch_keywords} if watch_keywords else {}
    result = ScreenWatchdog(
        window_title,
        duration_seconds=values.get("duration_seconds", 60),
        poll_interval_seconds=values.get("poll_interval_seconds", 2),
        **extra,
    ).run(cancel_signal=cancel_signal)
    return json.dumps(result, ensure_ascii=False)


TOOL = {
    "name": "gui_screen_watchdog",
    "description": (
        "Monitora con OCR locale, per una durata limitata, una finestra GUI "
        "autorizzata. Si arresta se rileva una schermata di pagamento o una delle "
        "parole chiave monitorate (watch_keywords); non invia "
        "immagini o testo a servizi esterni e non esegue input."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "window_title": {"type": "STRING"},
            "consent": {"type": "BOOLEAN"},
            "duration_seconds": {"type": "NUMBER", "default": 60},
            "poll_interval_seconds": {"type": "NUMBER", "default": 2},
            "watch_keywords": {"type": "ARRAY", "items": {"type": "STRING"}},
        },
        "required": ["window_title", "consent"],
    },
    "risk_class": "read",
    "handler": run,
}
