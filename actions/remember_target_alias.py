"""Remember only explicitly stated and validated target associations."""
from core.target_aliases import remember_alias


def remember_target_alias(parameters: dict, user_text: str = "") -> str:
    return remember_alias(
        parameters.get("alias", ""),
        parameters.get("kind", ""),
        parameters.get("target", ""),
        user_text,
    )


TOOL = {
    "name": "remember_target_alias",
    "description": (
        "Save an explicitly stated association between a colloquial name and an installed app or game, "
        "existing file or website. Use only when the current user message states BOTH "
        "the alias and target. Do not guess either; this never opens the target."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {
            "alias": {"type": "STRING", "description": "Name explicitly supplied by the user."},
            "kind": {"type": "STRING", "enum": ["app", "game", "file", "site"]},
            "target": {"type": "STRING", "description": "App or installed game name, existing file path, or HTTP(S) URL."},
        },
        "required": ["alias", "kind", "target"],
    },
    "risk_class": "write",
    "confirmation_managed": True,
    "handler": remember_target_alias,
}
