"""Non-destructive integrity checks for the 2026-12-06 JARVIS VII audit suite."""

from __future__ import annotations

import csv
import re
from pathlib import Path

import pytest

REPO_ROOT = Path(__file__).resolve().parent.parent
DOCS_INDEX = REPO_ROOT / "docs" / "INDEX.md"
AUDIT_DIR = REPO_ROOT / "docs" / "04-analisi-e-audit" / "analisi-tappeto-2026-12-06"
PROMPTS_CSV = REPO_ROOT / "my-prompt-library" / "prompts.csv"

EXPECTED_REPORTS: tuple[str, ...] = (
    "00_MASTER_REPORT_2026-12-06.md",
    "00_TELEMETRIA_E_REA_2026-12-06.md",
    "01_DIAGNOSTICO_FORENSE.md",
    "02_DEBUGGER_RCA.md",
    "03_OTTIMIZZATORE_PERFORMANCE.md",
    "04_ANALIZZATORE_SICUREZZA_QUALITA.md",
    "05_PIANIFICATORE_E_IMPLEMENTATORE.md",
    "06_VISIONARIO_CRITICO_GOAL_BRAINSTORM.md",
)

PERSPECTIVES_IT: tuple[str, ...] = (
    "file diagnostico",
    "ottimizzatore",
    "pianificatore",
    "implementare",
    "visionario",
    "debugger",
    "analizzare",
    "criticare in modo costruttivo",
)

PERSPECTIVES_EN: tuple[str, ...] = (
    "Diagnostic",
    "Optimizer",
    "Planner",
    "Implementer",
    "Visionary",
    "Debugger",
    "Analyzer",
    "Constructive",
)

REQUIRED_ANGLES: tuple[str, ...] = (
    "/plan",
    "/goal",
    "/reverse-engineer-anything",
)

REQUIRED_SUBSYSTEMS: tuple[str, ...] = (
    "core/",
    "runtime/",
    "actions/",
    "plugins/",
    "agents/",
    "providers/",
    "connectors/",
    "skills/",
    "kernel/",
    "orchestrator/",
    "capabilities/",
    "adapters/",
    "server/",
    "dashboard/",
    "ui_components/",
    "memory/",
    "sidecars/",
    "gods-eye-view-main/",
    "jarvis-hud-react/",
    "n8n-data/",
)

SECRET_PATTERNS: tuple[re.Pattern[str], ...] = (
    re.compile(r"AIza[0-9A-Za-z_-]{35}"),
    re.compile(r"sk-[A-Za-z0-9]{20,}"),
    re.compile(r"ghp_[A-Za-z0-9]{20,}"),
    re.compile(r"github_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"AKIA[0-9A-Z]{16}"),
    re.compile(r"-----BEGIN (?:RSA|EC|OPENSSH|PRIVATE) KEY-----"),
)

_FENCED_CODE_RE = re.compile(r"```[\s\S]*?```")
_INLINE_CODE_RE = re.compile(r"`[^`\n]+`")
_MARKDOWN_LINK_RE = re.compile(r"\[[^\]]*\]\(([^)]+)\)")
_PROMPT_CITATION_RE = re.compile(r"`\[(\d+)\]`\s*`([^`]+)`")
_R3_DIMENSION_RE = re.compile(r"\bR3[-–—\s]*(?:LENS[-–—\s]*)?0?(\d+)\b", re.IGNORECASE)


def _read_report(filename: str) -> str:
    return (AUDIT_DIR / filename).read_text(encoding="utf-8")


def _extract_relative_links(markdown_text: str) -> list[str]:
    stripped = _FENCED_CODE_RE.sub("", markdown_text)
    stripped = _INLINE_CODE_RE.sub("", stripped)
    targets: list[str] = []
    for raw in _MARKDOWN_LINK_RE.findall(stripped):
        candidate = raw.strip().split()[0]
        if candidate.startswith(("http://", "https://", "mailto:", "#", "file:///")):
            continue
        path_only = candidate.split("#", 1)[0]
        if path_only:
            targets.append(path_only)
    return targets


@pytest.mark.parametrize("filename", EXPECTED_REPORTS)
def test_all_eight_audit_reports_exist_and_are_non_empty(filename: str) -> None:
    path = AUDIT_DIR / filename
    assert path.is_file(), f"Missing audit report: {path}"
    content = path.read_text(encoding="utf-8")
    assert len(content.strip()) > 1000, f"Audit report unexpectedly small/empty: {path}"


def test_docs_index_links_all_eight_reports_and_resolves_relative_links() -> None:
    assert DOCS_INDEX.is_file(), f"Missing docs index: {DOCS_INDEX}"
    index_text = DOCS_INDEX.read_text(encoding="utf-8")
    assert "analisi-tappeto-2026-12-06/" in index_text

    for filename in EXPECTED_REPORTS:
        expected_fragment = f"analisi-tappeto-2026-12-06/{filename}"
        assert expected_fragment in index_text, (
            f"docs/INDEX.md missing link to {expected_fragment}"
        )

    broken: list[str] = []
    for rel_target in _extract_relative_links(index_text):
        resolved = (DOCS_INDEX.parent / rel_target).resolve()
        if not resolved.exists():
            broken.append(f"{rel_target} -> {resolved}")
    assert not broken, f"Broken relative links in docs/INDEX.md: {broken}"


@pytest.mark.parametrize("filename", EXPECTED_REPORTS)
def test_all_relative_markdown_links_across_reports_resolve(filename: str) -> None:
    report_path = AUDIT_DIR / filename
    text = report_path.read_text(encoding="utf-8")
    broken: list[str] = []
    for rel_target in _extract_relative_links(text):
        resolved = (report_path.parent / rel_target).resolve()
        if not resolved.exists():
            broken.append(f"{rel_target} -> {resolved}")
    assert not broken, f"Broken relative links in {filename}: {broken}"


def test_all_eight_perspectives_and_three_command_angles_covered() -> None:
    master_text = _read_report("00_MASTER_REPORT_2026-12-06.md")
    suite_text = "\n".join(_read_report(name) for name in EXPECTED_REPORTS)

    master_lower = master_text.lower()
    suite_lower = suite_text.lower()

    for label in PERSPECTIVES_IT:
        assert label in suite_lower, f"Missing Italian perspective in suite: {label}"
        assert label in master_lower, f"Missing Italian perspective in master report: {label}"

    for label in PERSPECTIVES_EN:
        assert label.lower() in suite_lower, f"Missing English perspective in suite: {label}"
        assert label.lower() in master_lower, (
            f"Missing English perspective in master report: {label}"
        )

    for angle in REQUIRED_ANGLES:
        assert angle in suite_text, f"Missing operational angle in suite: {angle}"
        assert angle in master_text, f"Missing operational angle in master report: {angle}"

    assert "/plan" in _read_report("05_PIANIFICATORE_E_IMPLEMENTATORE.md")
    assert "/goal" in _read_report("06_VISIONARIO_CRITICO_GOAL_BRAINSTORM.md")
    assert "/reverse-engineer-anything" in _read_report("00_TELEMETRIA_E_REA_2026-12-06.md")


def test_r3_brainstorming_has_at_least_eight_dimensions() -> None:
    for filename in ("06_VISIONARIO_CRITICO_GOAL_BRAINSTORM.md", "00_MASTER_REPORT_2026-12-06.md"):
        text = _read_report(filename)
        indices = {int(match) for match in _R3_DIMENSION_RE.findall(text) if int(match) >= 1}
        assert len(indices) >= 8, (
            f"Expected at least 8 R3 brainstormed dimensions in {filename}, found {sorted(indices)}"
        )
        for required_idx in range(1, 9):
            assert required_idx in indices, f"Missing R3-{required_idx} in {filename}"


def test_all_twenty_subsystems_covered_in_diagnostic_and_master() -> None:
    diagnostic_text = _read_report("01_DIAGNOSTICO_FORENSE.md")
    master_text = _read_report("00_MASTER_REPORT_2026-12-06.md")

    for subsystem in REQUIRED_SUBSYSTEMS:
        assert subsystem in diagnostic_text, (
            f"Missing subsystem {subsystem} in 01_DIAGNOSTICO_FORENSE.md"
        )
        assert subsystem in master_text, (
            f"Missing subsystem {subsystem} in 00_MASTER_REPORT_2026-12-06.md"
        )


def test_epistemic_tags_and_da_validare_live_present() -> None:
    for filename in EXPECTED_REPORTS:
        text = _read_report(filename)
        assert "OBSERVED" in text, f"Missing OBSERVED epistemic tag in {filename}"

    for filename in ("00_MASTER_REPORT_2026-12-06.md", "00_TELEMETRIA_E_REA_2026-12-06.md"):
        text = _read_report(filename)
        for tag in ("OBSERVED", "INFERRED", "UNKNOWN", "DA VALIDARE LIVE"):
            assert tag in text, f"Missing {tag} marker in {filename}"

    assert "DA VALIDARE LIVE" in _read_report("05_PIANIFICATORE_E_IMPLEMENTATORE.md")
    assert "DA VALIDARE LIVE" in _read_report("06_VISIONARIO_CRITICO_GOAL_BRAINSTORM.md")


def test_prompt_library_row_citations_match_csv_when_present() -> None:
    master_text = _read_report("00_MASTER_REPORT_2026-12-06.md")
    citations = _PROMPT_CITATION_RE.findall(master_text)
    assert len(citations) >= 40, (
        f"Expected >= 40 cited prompts in 00_MASTER_REPORT_2026-12-06.md, found {len(citations)}"
    )

    if not PROMPTS_CSV.is_file():
        return

    previous_limit = csv.field_size_limit()
    try:
        csv.field_size_limit(10_000_000)
        with PROMPTS_CSV.open("r", encoding="utf-8", errors="replace", newline="") as handle:
            rows = list(csv.DictReader(handle))
    finally:
        csv.field_size_limit(previous_limit)

    assert len(rows) > 0, "my-prompt-library/prompts.csv is empty"
    mismatches: list[str] = []
    for idx_str, cited_act in citations:
        idx = int(idx_str)
        if not (0 <= idx < len(rows)):
            mismatches.append(f"[{idx}] out of range (len={len(rows)})")
            continue
        actual_act = rows[idx].get("act", "")
        if actual_act != cited_act:
            mismatches.append(f"[{idx}] cited {cited_act!r} != actual {actual_act!r}")

    assert not mismatches, f"Prompt library row/act mismatches: {mismatches}"


@pytest.mark.parametrize("filename", EXPECTED_REPORTS)
def test_zero_leaked_secret_patterns_across_reports(filename: str) -> None:
    text = _read_report(filename)
    for pattern in SECRET_PATTERNS:
        matches = pattern.findall(text)
        assert not matches, f"Secret pattern {pattern.pattern} matched in {filename}"
