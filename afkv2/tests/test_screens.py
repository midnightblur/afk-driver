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
    header, *cells = table_rows(template)
    rows = [dict(zip(header, row, strict=True)) for row in cells]
    assert set(mockup_record.COLUMNS) <= set(header)
    assert mockup_record.row_gaps(rows) == []
    assert any(mockup_record.QUOTED_LINE.search(row["Line or move"]) for row in rows)


@pytest.mark.parametrize("line, readers", [
    ("Later:", ["skills/code-review/CONCERNS.md"]),
    ("Fault:", ["skills/create-change-request/SKILL.md", "skills/autopilot/SKILL.md"])])
def test_each_line_under_the_table_of_the_record_has_a_reader(line, readers):
    record = text_of(GUIDE).split("```markdown\n", 1)[1].split("```", 1)[0]
    assert f"\n{line} " in record
    assert [name for name in readers if f"`{line}`" not in text_of(name)] == []


def test_the_developer_reads_each_difference_that_stays():
    assert "each `overruled`, `limit` and `Fault:`" in text_of("skills/autopilot/SKILL.md")
    assert "each `overruled` and each `limit` row" in text_of("skills/create-change-request/SKILL.md")


def test_no_step_leaves_the_look_to_a_later_one():
    slicing = text_of("skills/to-subtasks/SLICING.md")
    assert "No subtask holds only the look of a part that another one builds, and none leaves it to a later one" in slicing
    assert "The look of a part that you build is never `Later:`" in text_of(GUIDE)


def test_a_script_for_the_later_passes_brings_no_new_program():
    assert "the end-to-end tool that the repository already has" in text_of(GUIDE)
    assert "Install nothing for it" in text_of(GUIDE)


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
