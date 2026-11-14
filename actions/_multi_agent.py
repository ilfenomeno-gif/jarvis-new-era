"""Shared guards and UI progress for opt-in agent actions."""
import logging
import os


def require_enabled() -> None:
    if os.environ.get("JARVIS_MULTI_AGENT") != "1":
        raise RuntimeError("Il sistema multi-agente non è abilitato")


def progress(player, message: str) -> None:
    logging.getLogger(__name__).info("[AGENT] %s", message)
    if player is not None:
        player.write_log(message)
