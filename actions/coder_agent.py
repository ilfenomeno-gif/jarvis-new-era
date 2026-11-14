"""Opt-in sandboxed coding action."""
from actions._multi_agent import progress, require_enabled
from core.cancel_signal import CommandCancelled

FEATURE_FLAG = "JARVIS_MULTI_AGENT"


def coder_agent(parameters: dict, player=None, cancel_signal=None) -> str:
    require_enabled()
    from core.coder_agent import CoderAgent, CoderServiceOverloaded, OVERLOADED_MESSAGE

    if player is None:
        raise RuntimeError("Interfaccia locale non disponibile per mostrare il codice")
    def show_output(result):
        player.write_log(f"Output dello script:\n{result.stdout}")
        if result.stderr:
            player.write_log(f"Stderr dello script:\n{result.stderr}")

    try:
        code = CoderAgent().solve(
            parameters.get("problem", ""),
            progress=lambda message: progress(player, message),
            on_success=show_output,
            cancel_signal=cancel_signal,
        )
    except CoderServiceOverloaded:
        return OVERLOADED_MESSAGE
    except CommandCancelled:
        return "Programmatore interrotto per timeout."
    player.write_log(f"Programmatore: codice verificato:\n{code}")
    return "Script verificato; codice e output mostrati nell'interfaccia locale."


TOOL = {
    "name": "multi_agent_coder",
    "description": "Scrive ed esegue uno script Python in una sandbox isolata.",
    "risk_class": "write",
    "parameters": {
        "type": "OBJECT",
        "properties": {"problem": {"type": "STRING", "description": "Obiettivo dello script."}},
        "required": ["problem"],
    },
    "handler": coder_agent,
}
