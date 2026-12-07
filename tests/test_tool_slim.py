"""Tool diet: approved subset only, short descriptions, bounded per-tool size, opt-out flag."""

from __future__ import annotations

import json

import main
from core import tool_slim


def test_slim_keeps_only_approved_and_extra_tools():
    decls = [{"name": n, "description": "d", "parameters": {}} for n in ("web_search", "viewer_3d", "task_runner_start")]
    kept = {d["name"] for d in tool_slim.slim_declarations(decls, {"task_runner_start"})}
    assert kept == {"web_search", "task_runner_start"}


def test_descriptions_are_short_and_enum_lists_survive():
    decl = {
        "name": "browser_control",
        "description": "First sentence. " + "More text " * 40,
        "parameters": {
            "type": "OBJECT",
            "properties": {
                "action": {"type": "STRING", "description": "go_to | search | click | " + "x | " * 30},
                "url": {"type": "STRING", "description": "word " * 80},
            },
        },
    }
    slim = tool_slim.slim_declaration(decl)
    assert len(slim["description"]) <= tool_slim.MAX_DESCRIPTION
    props = slim["parameters"]["properties"]
    assert props["action"]["description"].startswith("go_to | search | click")
    assert len(props["url"]["description"]) <= tool_slim.MAX_PARAM_DESCRIPTION
    assert len(decl["description"]) > 150  # input is not mutated


def test_real_core_declarations_fit_the_budget():
    slimmed = tool_slim.slim_declarations(main.TOOL_DECLARATIONS)
    assert slimmed
    assert all(len(d["description"]) <= tool_slim.MAX_DESCRIPTION for d in slimmed)
    total = len(json.dumps(slimmed, ensure_ascii=False))
    original = len(json.dumps([d for d in main.TOOL_DECLARATIONS if d["name"] in tool_slim.KEEP_TOOLS], ensure_ascii=False))
    assert total < original


def test_heavy_tools_fit_one_and_a_half_kb():
    from actions.cua_driver import TOOL

    file_processor = next(d for d in main.TOOL_DECLARATIONS if d["name"] == "file_processor")
    cua = {k: v for k, v in TOOL.items() if k != "handler"}
    for decl in (file_processor, cua):
        slim = tool_slim.slim_declaration(decl)
        assert len(slim["description"]) <= 120
        assert len(json.dumps(slim, ensure_ascii=False)) <= 1500
    assert "action" in tool_slim.slim_declaration(cua)["parameters"]["properties"]


def test_full_tools_flag_disables_diet(monkeypatch):
    monkeypatch.setenv("JARVIS_FULL_TOOLS", "1")
    assert not tool_slim.enabled()
    monkeypatch.delenv("JARVIS_FULL_TOOLS")
    assert tool_slim.enabled()
