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
