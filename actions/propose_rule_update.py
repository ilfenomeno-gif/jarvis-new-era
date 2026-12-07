"""Append a user-supplied policy rule only after a keyed HUD confirmation."""
import hashlib
import re

from core import confirm, guardrails


def propose_rule_update(parameters: dict, user_text: str = "") -> str:
    rule = parameters.get("rule")
    text = str(user_text or "")
    if not isinstance(rule, str) or not rule.strip():
        return "Specifica il testo esatto della regola da aggiungere."
    rule = rule.strip()
    position = text.casefold().find(rule.casefold())
    request_without_rule = text[:position] + text[position + len(rule):] if position >= 0 else text
    if (
        any(ord(char) < 32 or ord(char) == 127 for char in rule)
        or re.search(r"\b(?:non|mai|not|never|don['’]t)\b", request_without_rule, re.I)
        or not re.search(r"\b(?:regola|vincolo|rule|constraint)\b", text, re.I)
        or not re.search(r"\b(?:aggiungi|inserisci|salva|add|append)\b", text, re.I)
        or position < 0
    ):
        return "La regola deve essere riportata per intero nel messaggio esplicito dell'utente."
    if guardrails.redact_sensitive(rule) != rule:
        return "La regola contiene possibili credenziali e non può essere salvata."

    original = guardrails.require_policy_file()
    if rule in original:
        return "La regola è già presente; nessuna modifica eseguita."
    fingerprint = hashlib.sha256(original.encode("utf-8")).digest()
    policy_path = guardrails.POLICY_PATH
    detail = f"File: {policy_path}\nRegola da aggiungere: {rule}"

    def apply() -> str:
        current = guardrails.require_policy_file()
        if guardrails.POLICY_PATH != policy_path or hashlib.sha256(current.encode("utf-8")).digest() != fingerprint:
            raise RuntimeError("Il file delle regole è cambiato: richiedere una nuova conferma.")
        guardrails.append_rule(rule, confirmed=True)
        return "Regola aggiunta. Per aggiornare le istruzioni della sessione riavviare JARVIS."

    return confirm.request_keyed("policy-update", "Aggiungere regola", detail, apply)


TOOL = {
    "name": "propose_rule_update",
    "description": (
        "Propose appending an exact rule explicitly supplied by the user. "
        "Shows the complete rule and policy path for mandatory HUD approval. "
        "Never use for replacing or removing existing rules."
    ),
    "parameters": {
        "type": "OBJECT",
        "properties": {"rule": {"type": "STRING", "description": "Exact single-line rule stated by the user."}},
        "required": ["rule"],
    },
    "risk_class": "write",
    "confirmation_managed": True,
    "handler": propose_rule_update,
}
