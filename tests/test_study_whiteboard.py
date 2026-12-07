from __future__ import annotations

import json
import subprocess
import tempfile
from pathlib import Path

from actions.study_whiteboard import study_whiteboard
from core.study_maps import MAP_TYPES, generate_study_map, save_study_map_export


def test_all_13_study_map_types_render_valid_svg_and_escape_xss():
    assert len(MAP_TYPES) == 13
    expected = {
        "mind_map",
        "concept_map",
        "bullet_map",
        "thematic_map",
        "physical_map",
        "political_map",
        "timeline",
        "ishikawa",
        "comparison_matrix",
        "flowchart",
        "cornell_notes",
        "venn",
        "tree_pyramid",
    }
    assert set(MAP_TYPES) == expected

    for kind in expected:
        res = generate_study_map(kind, "<script>alert(1)</script> Studio", {})
        assert res["svg"].startswith("<svg ")
        assert res["svg"].endswith("</svg>")
        assert "<script>" not in res["svg"]
        assert "&lt;script&gt;alert(1)&lt;/script&gt;" in res["svg"]
        assert "<!DOCTYPE html>" in res["html"]


def test_save_study_map_export_and_whiteboard_hud_dispatch(tmp_path):
    res = generate_study_map(
        "political_map",
        "Europa Studio",
        {"regions": [{"name": "Italia", "capital": "Roma", "value": 80}]},
        theme="light",
    )
    svg_path = save_study_map_export(
        res["title"], res["svg"], res["html"], fmt="svg", output_dir=tmp_path
    )
    html_path = save_study_map_export(
        res["title"], res["svg"], res["html"], fmt="html", output_dir=tmp_path
    )
    assert svg_path.exists() and "<svg" in svg_path.read_text(encoding="utf-8")
    assert html_path.exists() and "Italia" in html_path.read_text(encoding="utf-8")

    class _Player:
        def __init__(self):
            self.cmds = []

        def hud_command(self, action, **kw):
            self.cmds.append((action, kw))

    player = _Player()
    out = json.loads(
        study_whiteboard(
            {
                "action": "generate",
                "map_type": "mind_map",
                "title": "Feynman Method",
                "data": {"branches": [{"label": "Concetto", "children": ["Semplifica"]}]},
            },
            player=player,
        )
    )
    assert out["ok"] is True
    assert out["hud_displayed"] is True
    assert player.cmds[0][0] == "study_board_show"
    assert "Feynman Method" in player.cmds[0][1]["title"]

    study_whiteboard({"action": "close"}, player=player)
    assert player.cmds[-1] == ("study_board_close", {})


def test_hud_html_study_board_wiring_and_js_syntax():
    html = (Path(__file__).resolve().parents[1] / "core" / "jarvis_hud.html").read_text(
        encoding="utf-8"
    )
    assert 'case"study_board_show":studyBoardShow(m)' in html
    assert 'case"study_board_close":studyBoardClose()' in html
    assert 'id="studyBoardWrap"' not in html or "studyBoardWrap" in html
    assert 'studyBoardWrap' in html

    js = html.split("<script>")[-1].split("</script>")[0]
    with tempfile.NamedTemporaryFile("w", suffix=".js", delete=False, encoding="utf-8") as tf:
        tf.write(js)
        temp_name = tf.name
    try:
        proc = subprocess.run(["node", "--check", temp_name], capture_output=True, text=True)
        assert proc.returncode == 0, proc.stderr
    finally:
        Path(temp_name).unlink(missing_ok=True)


def test_study_whiteboard_list_types_exempt_from_hud_approval_and_tool_prompt(monkeypatch, tmp_path):
    from actions.study_whiteboard import TOOL
    from core import confirm
    from core.action_loader import ActionRecord, ActionRegistry
    from core.audit_log import AuditLog

    assert "concept_map" in TOOL["description"]
    assert "action='generate'" in TOOL["description"]

    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    monkeypatch.setattr(confirm, "_pending", None)
    monkeypatch.setattr(confirm, "_show_cb", None)
    monkeypatch.setattr(confirm, "_hide_cb", None)
    monkeypatch.setattr(confirm, "_log_cb", None)
    monkeypatch.setattr(confirm, "_result_cb", None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    shown = []
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True)

    registry = ActionRegistry(
        {
            "study_whiteboard": ActionRecord(
                name="study_whiteboard",
                handler=study_whiteboard,
                valid=True,
                risk_class="write",
            ),
        },
        lambda _m: None,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        context_provider=lambda: "active-window-a",
    )

    list_res = json.loads(registry.run("study_whiteboard", {"action": "list_types"}))
    assert list_res["ok"] is True
    assert "concept_map" in list_res["map_types"]
    assert shown == []

    gen_res = registry.run(
        "study_whiteboard",
        {"action": "generate", "map_type": "concept_map", "title": "Test"},
    )
    assert "[CONFIRMATION_PENDING]" in gen_res
    assert len(shown) == 1
    confirm.resolve(False, key=shown[-1][0])


def test_terminal_assistant_read_actions_skip_hud_approval(monkeypatch, tmp_path):
    from actions.terminal_assistant import terminal_assistant
    from core import confirm
    from core.action_loader import ActionRecord, ActionRegistry
    from core.audit_log import AuditLog

    monkeypatch.setenv("JARVIS_TASK_HUD_APPROVAL", "1")
    for attr in ("_pending", "_show_cb", "_hide_cb", "_log_cb", "_result_cb"):
        monkeypatch.setattr(confirm, attr, None)
    monkeypatch.setattr(confirm, "_keyed_bind", False)
    shown = []
    confirm.bind(lambda *args: shown.append(args), lambda *_: None, keyed=True)
    registry = ActionRegistry(
        {"terminal_assistant": ActionRecord(
            name="terminal_assistant", handler=terminal_assistant, valid=True, risk_class="write")},
        lambda _m: None,
        audit_log=AuditLog(tmp_path / "audit.jsonl"),
        context_provider=lambda: "active-window-a",
    )

    info = json.loads(registry.run("terminal_assistant", {"action": "system_info"}))
    assert info["ok"] is True and shown == []

    res = registry.run("terminal_assistant", {"action": "quick_command", "command": "echo hi"})
    assert "[CONFIRMATION_PENDING]" in res
    confirm.resolve(False, key=shown[-1][0])


def test_create_python_resolves_desktop_alias_and_explains_empty_code(tmp_path, monkeypatch):
    import json

    from actions import terminal_assistant as ta
    from core import terminal_helper as th

    monkeypatch.setattr(th, "_known_folder", lambda d: tmp_path if d == "Desktop" else None)
    monkeypatch.setattr(th, "resolve_safe_path", lambda p: p)
    ok = json.loads(ta.terminal_assistant({"action": "create_python", "directory": "Desktop",
                                           "filename": "numeri", "code": "for i in range(1, 101): print(i)",
                                           "run_after": True}))
    assert ok["ok"] and ok["path"] == str(tmp_path / "jarvis.py" / "numeri.py")
    assert ok["execution"]["stdout"].split()[-1] == "100"
    assert "Premi INVIO per chiudere" in (tmp_path / "jarvis.py" / "numeri.py").read_text(encoding="utf-8")
    err = json.loads(ta.terminal_assistant({"action": "create_python", "directory": "Desktop"}))
    assert not err["ok"] and "write the complete Python source" in err["error"]


def test_concept_map_enriches_empty_or_title_only_and_accepts_llm_aliases():
    class _Player:
        def __init__(self):
            self.cmds = []

        def hud_command(self, action, **kw):
            self.cmds.append((action, kw))

    # Empty data on Epoca Romana still yields rich multi-node connected map
    p1 = _Player()
    res1 = json.loads(
        study_whiteboard(
            {"action": "generate", "map_type": "concept_map", "title": "Epoca Romana", "data": {}},
            player=p1,
        )
    )
    assert res1["ok"] is True
    svg1 = p1.cmds[0][1]["svg"]
    assert "Epoca Romana" in svg1
    assert svg1.count("marker-end") >= 3

    # Title-only 1-node payload is auto-enriched instead of showing only title
    p2 = _Player()
    res2 = json.loads(
        study_whiteboard(
            {
                "action": "generate",
                "map_type": "concept_map",
                "title": "Epoca Romana",
                "data": {"nodes": [{"id": "1", "label": "Epoca Romana"}]},
            },
            player=p2,
        )
    )
    assert res2["ok"] is True
    svg2 = p2.cmds[0][1]["svg"]
    assert svg2.count("<rect") >= 5
    assert svg2.count("marker-end") >= 3

    # Direct SVG generator supports LLM key aliases (name, title, source, target, relation)
    aliased = generate_study_map(
        "concept_map",
        "Epoca Romana",
        {
            "nodes": [
                {"id": "a", "name": "Repubblica Romana", "level": 0},
                {"id": "b", "title": "Impero Romano", "level": 1},
            ],
            "edges": [{"source": "a", "target": "b", "relation": "evolve in"}],
        },
    )
    assert "Repubblica Romana" in aliased["svg"]
    assert "Impero Romano" in aliased["svg"]
    assert "evolve in" in aliased["svg"]
    assert "marker-end" in aliased["svg"]

