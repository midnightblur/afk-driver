"""core/SCREENS.md: the one guide of each step that plans, builds, compares or reviews a screen."""

from __future__ import annotations

import sys
from pathlib import Path

import pytest

AFKV2 = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(AFKV2 / "skills" / "execute" / "scripts"))

import mockup_record  # noqa: E402
from plan_contract import table_rows  # noqa: E402

GUIDE = "core/SCREENS.md"


def text_of(name):
    return (AFKV2 / name).read_text("utf-8")


@pytest.mark.parametrize("name", [
    "skills/propose-verification/SKILL.md", "skills/to-subtasks/SKILL.md", "skills/execute/SKILL.md",
    "skills/code-review/SKILL.md", "skills/code-review/CONCERNS.md", "skills/small-change/SKILL.md"])
def test_each_step_that_meets_a_screen_reads_the_guide(name):
    assert f"[{GUIDE}](../../{GUIDE})" in text_of(name)


def test_the_example_record_of_the_guide_passes_the_check_of_done():
    template = text_of(GUIDE).split("```markdown\n", 1)[1].split("```", 1)[0]
    header, *rows = table_rows(template)
    assert set(mockup_record.COLUMNS) <= set(header)
    assert [row[4] for row in rows if not mockup_record.VERDICT.fullmatch(row[4])] == []
    assert any(mockup_record.QUOTED_LINE.search(row[1]) for row in rows)


@pytest.mark.parametrize("line, readers", [
    ("Later:", ["skills/code-review/CONCERNS.md"]),
    ("Fault:", ["skills/create-change-request/SKILL.md", "skills/autopilot/SKILL.md"])])
def test_each_line_under_the_table_of_the_record_has_a_reader(line, readers):
    record = text_of(GUIDE).split("```markdown\n", 1)[1].split("```", 1)[0]
    assert f"\n{line} " in record
    assert [name for name in readers if f"`{line}`" not in text_of(name)] == []


def test_only_the_card_of_the_developer_excuses_the_comparison():
    execute = text_of("skills/execute/SKILL.md")
    assert "Only a plan whose `> App:` line reads `none · <card id>` needs no comparison" in execute
    assert "An app that does not start is a `park`" in execute


def test_the_mockup_concern_is_owed_and_its_reviewer_uses_the_running_app():
    concerns, review = text_of("skills/code-review/CONCERNS.md"), text_of("skills/code-review/SKILL.md")
    assert "A row is a candidate, not a duty; only `mockup` is owed" in concerns
    assert "before you open the record" in concerns
    assert "the address of the running app" in review


def test_no_agent_decision_overrules_the_settled_mockup():
    assert "the settled mockup included" in text_of("skills/autopilot/DOORS.md")
