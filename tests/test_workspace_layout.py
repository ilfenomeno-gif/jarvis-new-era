"""Workspace organisation: dated project folders, README scaffold, Misc redirect and INDEX.md."""

import pytest

from plugins import _workspace_layout as layout
from tests.test_subagents import call, make, project_dir


@pytest.mark.parametrize("goal,kind,expected", [
    ("Crea un sito per il mio negozio", None, "code"),
    ("Scrivi codice per ordinare una lista", None, "code"),
    ("Fai una ricerca sull'IA", None, "research"),
    ("Prepara un report di mercato", None, "research"),
    ("Saluta", None, "general"),
    ("Fai una ricerca", "code", "code"),
    ("x", "ricerca", "research"),
])
def test_classify(goal, kind, expected):
    assert layout.classify(goal, kind) == expected


def test_start_scaffolds_dated_folder_with_readme(tmp_path):
    sup, _, root = make(tmp_path, [call("fs_sandbox.write_file", path="src/a.py", content="x"), "done"])
    out = sup.start("Crea un sito semplice", "Mio_Sito", steps=[{"role": "implementer", "task": "w"}])
    folder = project_dir(root, "Mio_Sito")
    assert out["folder"] == f"Projects/{folder.name}" and folder.name[4] == "-"
    assert all((folder / d).is_dir() for d in ("src", "docs", "assets"))
    readme = (folder / "README.md").read_text(encoding="utf-8")
    for needle in ("Mio_Sito", "Crea un sito semplice", "implementer", "`src/`", "**Data:**"):
        assert needle in readme
    assert (folder / "src" / "a.py").exists()


def test_research_project_and_explicit_type(tmp_path):
    sup, _, root = make(tmp_path, ["answer", "answer"])
    sup.start("Ricerca sull'IA", "Ricerca_IA", steps=[{"role": "architect", "task": "t"}])
    folder = project_dir(root, "Ricerca_IA")
    assert all((folder / d).is_dir() for d in ("sources", "drafts", "final")) and not (folder / "src").exists()
    sup.start("Ricerca sull'IA", "Forzato", steps=[{"role": "architect", "task": "t"}], kind="code")
    assert (project_dir(root, "Forzato") / "src").is_dir()


def test_index_is_updated_when_a_task_completes(tmp_path):
    sup, _, root = make(tmp_path, ["answer"])
    out = sup.start("Ricerca", "Indicizzato", steps=[{"role": "architect", "task": "t"}])
    index = (root / "INDEX.md").read_text(encoding="utf-8")
    assert "Indicizzato" in index and "completed" in index
    assert ".reports/" in index and project_dir(root, "Indicizzato").name in index
    assert out["report"]


def test_legacy_project_keeps_its_folder_on_delegate(tmp_path):
    sup, _, root = make(tmp_path, [call("fs_sandbox.write_file", path="a.txt", content="1"), "done"])
    (root / "old").mkdir()
    plan = sup.load_plan("old")
    plan["status"] = "running"
    sup.save_plan(plan)
    sup.delegate("implementer", "w", project="old")
    assert (root / "old" / "a.txt").exists() and not (root / "Projects").exists()


def test_browser_root_level_screenshot_lands_in_misc_and_counts_as_present(tmp_path):
    from tests.test_subagents import PNG, PNG_B64, ShotGateway

    sup, _, root = make(tmp_path, [
        call("fs_sandbox.write_file", path="workspace/hn.png", content=PNG_B64, encoding="base64"), "saved",
    ], gateway=ShotGateway())
    out = sup.delegate("browser", "Open https://news.ycombinator.com and save a screenshot to workspace/hn.png", project="p")
    assert out["ok"], out
    assert (root / "Projects" / "Misc" / "hn.png").read_bytes() == PNG
    assert not (root / "hn.png").exists()


def test_update_index_lists_orphan_folders(tmp_path):
    (tmp_path / "Projects" / "2026-01-02_Vecchio").mkdir(parents=True)
    path = layout.update_index(tmp_path)
    text = open(path, encoding="utf-8").read()
    assert "2026-01-02" in text and "Vecchio" in text
