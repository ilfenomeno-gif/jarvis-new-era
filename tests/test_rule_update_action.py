import threading
from pathlib import Path

from actions.propose_rule_update import propose_rule_update
from core import confirm, guardrails


def test_policy_selection_prefers_explicit_then_canonical(tmp_path):
    canonical = tmp_path / "external" / "regole e vincoli" / "canonical.md"
    project = tmp_path / "project.md"
    explicit = tmp_path / "selected.md"
    project.touch()
    assert guardrails._select_policy_path("", canonical, project) == project
    canonical.parent.mkdir(parents=True)
    assert guardrails._select_policy_path("", canonical, project) == canonical
    canonical.touch()
    assert guardrails._select_policy_path("", canonical, project) == canonical
    assert guardrails._select_policy_path(str(explicit), canonical, project) == explicit


def test_rule_update_requires_keyed_human_approval(tmp_path, monkeypatch):
    from core.action_loader import discover_actions

    policy = tmp_path / "policy.md"
    policy.write_text("Existing\n", encoding="utf-8")
    monkeypatch.setattr(guardrails, "POLICY_PATH", policy)
    monkeypatch.setenv("JARVIS_AUTO_APPROVE", "1")
    monkeypatch.setenv("JARVIS_AGENT_OS", "0")
    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_result_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    shown = []
    done = threading.Event()
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True,
                 on_result=lambda *_args: done.set())

    rule = "Rispondere con sintesi durante lo sviluppo."
    registry = discover_actions(Path(__file__).resolve().parents[1] / "actions", logger=lambda _: None)
    result = registry.run(
        "propose_rule_update", {"rule": rule}, ctx={"user_text": f"Aggiungi la regola {rule}"}
    )
    assert "[CONFIRMATION_PENDING]" in result
    assert rule in shown[0][2]
    assert str(policy) in shown[0][2]
    assert policy.read_text(encoding="utf-8") == "Existing\n"
    confirm.resolve(True, key=shown[0][0])
    assert done.wait(3)
    assert rule in policy.read_text(encoding="utf-8")


def test_rule_update_rejects_forged_evidence_and_changed_policy(tmp_path, monkeypatch):
    policy = tmp_path / "policy.md"
    policy.write_text("Original\n", encoding="utf-8")
    monkeypatch.setattr(guardrails, "POLICY_PATH", policy)
    callbacks = []
    monkeypatch.setattr(confirm, "request_keyed", lambda *args: callbacks.append(args[3]) or "pending")
    rule = "Non usare notifiche sonore."
    assert "messaggio esplicito" in propose_rule_update({"rule": rule}, "Aggiungi una regola")
    assert not callbacks
    assert propose_rule_update({"rule": rule}, f"Aggiungi la regola {rule}") == "pending"
    policy.write_text("Changed externally\n", encoding="utf-8")
    try:
        callbacks[0]()
    except RuntimeError as exc:
        assert "cambiato" in str(exc)
    else:
        raise AssertionError("Changed policy must not be modified")
    assert policy.read_text(encoding="utf-8") == "Changed externally\n"
