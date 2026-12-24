"""One subtask of a run: the fresh subagent, the test-first order, its own commits, and the plan calls."""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

AFKV2 = Path(__file__).resolve().parents[1].parent
sys.path.insert(0, str(AFKV2 / "tests" / "autopilot"))
sys.path.insert(0, str(AFKV2 / "skills" / "autopilot" / "scripts"))
sys.path.insert(0, str(AFKV2 / "skills" / "execute" / "scripts"))
sys.path.insert(0, str(AFKV2 / "ports"))

import plan_contract  # noqa: E402
import plan_fixture  # noqa: E402
import tdd_log  # noqa: E402
import walk  # noqa: E402
from plan_fixture import contract_text, git  # noqa: E402
from tracker import envelope  # noqa: E402
from tracker.envelope import Refusal  # noqa: E402

REVIEW = AFKV2 / "skills" / "code-review" / "scripts" / "review_rounds.py"
FAIL = f'"{sys.executable}" -c "import sys; sys.exit(1)"'
PASS = f'"{sys.executable}" -c "import sys; sys.exit(0)"'


def call(verb, **payload):
    """One verb, as the command answers it."""
    try:
        return walk.VERBS[verb](payload)
    except Refusal as refusal:
        return envelope.fail(refusal.code, refusal.reason, **refusal.extra)


def log(verb, **payload):
    try:
        return tdd_log.VERBS[verb](payload)
    except Refusal as refusal:
        return envelope.fail(refusal.code, refusal.reason, **refusal.extra)


def code_of(answer):
    assert not answer["ok"], answer
    return answer["error"]["code"]


@pytest.fixture
def run(tmp_path, monkeypatch):
    """A plan of 3: 0001-a, then 0002-b that waits on it, then 0003-c that waits on 0002-b; 0004-d waits on nothing."""
    built = plan_fixture.build(tmp_path, {
        "0001-a": contract_text("0001-a"),
        "0002-b": contract_text("0002-b", blocked=["0001-a"]),
        "0003-c": contract_text("0003-c", blocked=["0002-b"]),
        "0004-d": contract_text("0004-d"),
    })
    monkeypatch.chdir(built.work)
    monkeypatch.setattr(walk, "ci_state", lambda change: "watching")
    return built


def finished_review(built, subtask):
    """A real review run with no findings: `begin`, `record`, `finish`. No forge call happens."""
    for verb, payload in (("begin", {"change": "7", "concerns": [{"name": "logic", "why": "the diff has code"}]}),
                          ("record", {"findings": []}), ("finish", {})):
        done = subprocess.run([sys.executable, str(REVIEW), verb], capture_output=True, timeout=60,
                              input=json.dumps({"plan": str(built.plan), "subtask": subtask, **payload}).encode("utf-8"))
        assert done.returncode == 0, done.stdout


def build_subtask(built, subtask):
    """The full work of one subtask, up to the step before `done`."""
    name = subtask[5:]
    script = f"import os, sys; sys.exit(0 if os.path.exists('src/{subtask}.py') else 1)"
    passes_once_built = f'"{sys.executable}" -c "{script}"'
    assert log("red", plan=str(built.plan), subtask=subtask, behavior=name, command=passes_once_built)["ok"]
    assert code_of(log("green", plan=str(built.plan), subtask=subtask, behavior=name)) == "not-green"
    built.commit_code(f"src/{subtask}.py", f"def build_{name}():\n    return 1\n", f"[{subtask}] {name}")
    assert log("green", plan=str(built.plan), subtask=subtask, behavior=name)["ok"]
    built.push()
    finished_review(built, subtask)


def plan_call(built, subtask="0002-b", **fields):
    payload = {"plan": str(built.plan), "subtask": subtask, "kinds": ["scope"], "question": "a file sits outside the Scope",
               "options": "A add it vs B stop", "ruling": "A", "evidence": "the file serves the same goal",
               "reversible": True, "inside_goal": True, "reverse": "revert the commit"}
    payload.update(fields)
    return call("rule", **payload)


def ledger_of(built):
    return (built.plan / "DECISIONS.md").read_text(encoding="utf-8")


def journal_of(built):
    return (built.plan / "JOURNAL.md").read_text(encoding="utf-8")


# --- fresh subagent ---------------------------------------------------------------------------------------------------


def test_the_brief_gives_the_browser_driver_to_the_builder_and_shows_no_page_to_a_human(run):
    """SDD §14 row "Hands-off brief": a page for a human waits for nobody. The words "open no page" made builders skip the browser."""
    brief = call("start", plan=str(run.plan), subtask="0001-a")["brief"].splitlines()
    lines = [line for line in brief if "No human reads a page" in line]
    assert lines == ["No human reads a page in this run: show no page to a human, and park a question. The browser driver is yours: "
                     "use the mockup and the running app in it."]


def test_each_subtask_gets_a_brief_of_its_own_with_nothing_of_an_earlier_subtask(run):
    first = call("start", plan=str(run.plan), subtask="0001-a")
    assert first["ok"] and first["base"] == git(run.work, "rev-parse", "HEAD")
    build_subtask(run, "0001-a")
    assert call("set-change", plan=str(run.plan), change="7")["ok"]
    assert call("done", plan=str(run.plan), subtask="0001-a")["ok"]
    second = call("start", plan=str(run.plan), subtask="0002-b")
    assert second["ok"]
    assert "0002-b" in second["brief"] and "0001-a" not in second["brief"]
    assert second["base"] == git(run.work, "rev-parse", "HEAD") != first["base"]
    assert second["brief"].splitlines()[0] == "Run /afkv2:execute for one subtask. This prompt is all you get from the run."
    assert second["change"] == "7" and "change: 7" in second["brief"]


def test_only_one_subtask_runs_at_a_time(run):
    assert call("start", plan=str(run.plan), subtask="0001-a")["ok"]
    assert code_of(call("start", plan=str(run.plan), subtask="0004-d")) == "subtask-in-flight"
    answer = call("next", plan=str(run.plan))
    assert answer["subtask"] == "0001-a" and answer["resume"] is True


def test_a_second_start_resumes_with_the_same_base_and_counts_the_attempt(run):
    first = call("start", plan=str(run.plan), subtask="0001-a")
    run.commit_code("src/early.py", "x = 1\n", "[0001-a] early")
    second = call("start", plan=str(run.plan), subtask="0001-a")
    assert second["base"] == first["base"]
    assert (first["attempt"], second["attempt"]) == (1, 2)
    assert second["resume"] is True and "git log" in second["brief"]


def test_a_subtask_does_not_start_before_its_blocker_is_done(run):
    assert code_of(call("start", plan=str(run.plan), subtask="0002-b")) == "blocked-by"


def test_next_takes_the_first_row_whose_blockers_are_done(run):
    assert call("next", plan=str(run.plan))["subtask"] == "0001-a"
    assert call("park", plan=str(run.plan), subtask="0001-a", reason="one-way door", fork="f", options="o", recommendation="r")["ok"]
    assert call("next", plan=str(run.plan))["subtask"] == "0004-d"


# --- test-first order -------------------------------------------------------------------------------------------------


def test_red_refuses_a_test_that_passes(run):
    assert code_of(log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=PASS)) == "not-red"


def test_red_refuses_when_code_changed_first_and_allows_a_new_test_file(run):
    (run.work / "src").mkdir()
    (run.work / "tests").mkdir()
    (run.work / "tests" / "test_a.py").write_text("x", encoding="utf-8")
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["ok"]
    (run.work / "src" / "a.py").write_text("x", encoding="utf-8")
    answer = log("red", plan=str(run.plan), subtask="0001-a", behavior="c", command=FAIL)
    assert code_of(answer) == "code-before-red" and answer["error"]["files"] == ["src/a.py"]


def test_green_needs_a_red_and_a_passing_test(run):
    assert code_of(log("green", plan=str(run.plan), subtask="0001-a", behavior="b")) == "no-red"
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["ok"]
    assert code_of(log("green", plan=str(run.plan), subtask="0001-a", behavior="b")) == "not-green"


@pytest.mark.parametrize("name, expected", [
    ("tests/test_a.py", True), ("src/a_test.go", True), ("src/a.test.ts", True), ("src/FooTest.java", True),
    ("afkv2/tests/autopilot/fakes/f.py", True), ("src/a.py", False), ("src/latest.py", False), ("README.md", False),
    ("e2e/features/orders.feature", True), ("src/features/orders/list.tsx", False)])
def test_what_counts_as_a_test_file(name, expected):
    assert tdd_log.is_test_file(name) is expected


def test_verdict_names_each_break_of_the_order(run):
    base = git(run.work, "rev-parse", "HEAD")
    assert [item["code"] for item in tdd_log.verdict(run.plan, "0001-a", base)] == ["no-tdd-record"]
    run.commit_code("src/first.py", "x = 1\n", "[0001-a] code first")
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["ok"]
    assert [item["code"] for item in tdd_log.verdict(run.plan, "0001-a", base)] == ["red-open", "code-before-red"]


@pytest.fixture
def rows_run(tmp_path, monkeypatch):
    """A `> Rules: 2` plan of 1 subtask with a Plan row column."""
    built = plan_fixture.build(tmp_path, {"0001-a": rows_contract("0001-a")}, header_extra="> Rules: 2")
    monkeypatch.chdir(built.work)
    monkeypatch.setattr(walk, "ci_state", lambda change: "watching")
    return built


OLD_HEADER = "| Tier | Check (command or method) | Proves |\n|------|---------------------------|--------|"
ROW_HEADER = "| Tier | Plan row | Check (command or method) | Proves |\n|------|----------|---------------------------|--------|"
PLAN_ROWS = ("| static | — | `git --version` | it builds |\n| unit | VR-001 | `git status --short` | the first rule |\n"
             "| unit | VR-002, VR-003 | `git status --short` | the second rule |\n| api | VR-004 | `git --version` | the answer |")


def rows_contract(subtask, rows=PLAN_ROWS):
    return contract_text(subtask, rows=rows).replace(OLD_HEADER, ROW_HEADER)


def record_of(built, subtask="0001-a"):
    return json.loads((built.plan / "review" / f"{subtask}.tdd.json").read_text(encoding="utf-8"))


def test_red_and_no_test_record_the_plan_row_the_test_and_the_level(rows_run):
    """SDD §3 row "S-4"; SDD §4: `cycles[].row`, `test`, `level`, and `no_test[].row`."""
    plan = str(rows_run.plan)
    assert log("red", plan=plan, subtask="0001-a", behavior="b", command=FAIL, row="VR-001", test="tests/test_a.py::test_b")["ok"]
    assert log("red", plan=plan, subtask="0001-a", behavior="h", command=FAIL, row="VR-004", test="tests/test_h.py::test_h", level="high")["ok"]
    assert log("no-test", plan=plan, subtask="0001-a", why="prose only", row="VR-002")["ok"]
    record = record_of(rows_run)
    assert [(item["row"], item["test"], item["level"]) for item in record["cycles"]] == [
        ("VR-001", "tests/test_a.py::test_b", "low"), ("VR-004", "tests/test_h.py::test_h", "high")]
    assert record["no_test"][0]["row"] == "VR-002" and record["no_test"][0]["why"] == "prose only"


def test_a_rules_2_plan_refuses_a_red_or_a_no_test_with_no_row(rows_run):
    plan = str(rows_run.plan)
    assert code_of(log("red", plan=plan, subtask="0001-a", behavior="b", command=FAIL)) == "bad-payload"
    assert code_of(log("no-test", plan=plan, subtask="0001-a", why="prose only")) == "bad-payload"
    assert code_of(log("red", plan=plan, subtask="0001-a", behavior="b", command=FAIL, row="VR-001", level="middle")) == "bad-payload"
    assert not (rows_run.plan / "review" / "0001-a.tdd.json").exists()


def test_an_old_call_with_no_row_still_works_on_a_plan_with_no_rules_line(run):
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["ok"]
    assert log("no-test", plan=str(run.plan), subtask="0001-a", why="prose only")["ok"]
    assert record_of(run)["cycles"][0]["row"] is None


def reads(path, text):
    """A test command that passes when `path` holds `text`."""
    script = f"import sys; sys.exit(0 if open('{path}').read() == '{text}' else 1)"
    return f'"{sys.executable}" -c "{script}"'


def test_with_no_mutation_tool_green_runs_the_test_on_the_parent_commit_where_it_must_fail(rows_run):
    """PRD §AC-021; PLAN.md D-1: a test that also passes without the code change proves nothing, naming VC-1."""
    flag = rows_run.work / "tests" / "flag.txt"
    flag.parent.mkdir()
    flag.write_text("no", encoding="utf-8")
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="b", command=reads("tests/flag.txt", "ok"), row="VR-001")["ok"]
    flag.write_text("ok", encoding="utf-8")
    answer = log("green", plan=str(rows_run.plan), subtask="0001-a", behavior="b")
    assert code_of(answer) == "passes-on-parent" and "VC-1" in answer["error"]["reason"]
    assert record_of(rows_run)["cycles"][0]["green"] is None


def test_the_parent_run_puts_back_every_code_change(rows_run):
    rows_run.commit_code("src/old.py", "old", "[0001-a] start")
    (rows_run.work / "src" / "gone.py").write_text("x", encoding="utf-8")
    git(rows_run.work, "add", "src/gone.py")
    git(rows_run.work, "commit", "-qm", "[0001-a] gone")
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="b", command=reads("src/old.py", "new"), row="VR-001")["ok"]
    (rows_run.work / "src" / "old.py").write_text("new", encoding="utf-8")
    (rows_run.work / "src" / "new.py").write_text("added", encoding="utf-8")
    (rows_run.work / "src" / "gone.py").unlink()
    assert log("green", plan=str(rows_run.plan), subtask="0001-a", behavior="b")["ok"]
    assert (rows_run.work / "src" / "old.py").read_text(encoding="utf-8") == "new"
    assert (rows_run.work / "src" / "new.py").read_text(encoding="utf-8") == "added"
    assert not (rows_run.work / "src" / "gone.py").exists()
    assert record_of(rows_run)["cycles"][0]["green"]["exit"] == 0


def test_on_a_rules_2_plan_the_level_of_a_cycle_is_the_tier_of_its_contract_row(rows_run):
    """Review f1: a low row sent as `high` would skip the parent-commit run."""
    plan = str(rows_run.plan)
    answer = log("red", plan=plan, subtask="0001-a", behavior="b", command=FAIL, row="VR-001", level="high")
    assert code_of(answer) == "bad-payload" and "low" in answer["error"]["reason"]
    assert log("red", plan=plan, subtask="0001-a", behavior="h", command=FAIL, row="VR-004")["ok"]
    assert record_of(rows_run)["cycles"][0]["level"] == "high"


def test_a_killed_parent_run_leaves_a_backup_that_the_next_call_puts_back(rows_run, monkeypatch):
    """Review f2: the uncommitted code is never only in the memory of the process."""
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="b", command=reads("src/new.py", "added"), row="VR-001")["ok"]
    (rows_run.work / "src").mkdir()
    (rows_run.work / "src" / "new.py").write_text("added", encoding="utf-8")

    put_back = tdd_log._put_back
    monkeypatch.setattr(tdd_log, "_put_back", lambda: [])
    assert log("green", plan=str(rows_run.plan), subtask="0001-a", behavior="b")["ok"]
    monkeypatch.setattr(tdd_log, "_put_back", put_back)
    assert not (rows_run.work / "src" / "new.py").exists()
    assert log("no-test", plan=str(rows_run.plan), subtask="0001-a", why="prose", row="VR-002")["ok"]
    assert (rows_run.work / "src" / "new.py").read_text(encoding="utf-8") == "added"


def test_a_high_cycle_of_a_rules_2_plan_has_no_parent_run(rows_run):
    flag = rows_run.work / "tests" / "flag.txt"
    flag.parent.mkdir()
    flag.write_text("no", encoding="utf-8")
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="h", command=reads("tests/flag.txt", "ok"), row="VR-004")["ok"]
    flag.write_text("ok", encoding="utf-8")
    assert log("green", plan=str(rows_run.plan), subtask="0001-a", behavior="h")["ok"]


def test_a_high_cycle_needs_a_green_on_a_plan_with_no_rules_line(run):
    """Review f3: no end gate runs a high test of a plan with no Rules line."""
    base = git(run.work, "rev-parse", "HEAD")
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="h", command=FAIL, level="high")["ok"]
    assert verdict_codes(run, base) == ["red-open"]


def test_a_red_head_off_the_line_still_checks_code_before_the_first_red(run):
    """Review f4: an amended red commit keeps the old check."""
    base = git(run.work, "rev-parse", "HEAD")
    run.commit_code("src/first.py", "x = 1\n", "[0001-a] code first")
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["ok"]
    git(run.work, "commit", "-q", "--amend", "-m", "[0001-a] code first, amended")
    assert verdict_codes(run, base) == ["red-open", "code-before-red"]


def test_the_refusals_of_a_test_with_no_red_name_vc_1(run):
    """Review f8; PRD §AC-020."""
    assert "VC-1" in log("green", plan=str(run.plan), subtask="0001-a", behavior="b")["error"]["reason"]
    (run.work / "src").mkdir()
    (run.work / "src" / "a.py").write_text("x", encoding="utf-8")
    assert "VC-1" in log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["error"]["reason"]


def test_a_plan_with_no_rules_line_keeps_the_old_green(run):
    flag = run.work / "tests" / "flag.txt"
    flag.parent.mkdir()
    flag.write_text("no", encoding="utf-8")
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=reads("tests/flag.txt", "ok"))["ok"]
    flag.write_text("ok", encoding="utf-8")
    assert log("green", plan=str(run.plan), subtask="0001-a", behavior="b")["ok"]


def verdict_codes(built, base, subtask="0001-a"):
    return [item["code"] for item in tdd_log.verdict(built.plan, subtask, base)]


def test_a_no_test_entry_covers_only_its_row_and_not_code_written_before_the_first_red(rows_run):
    """PRD §AC-020; SDD §6 row "I-6": 1 no-test entry no longer turns off the code-before-red check."""
    base = git(rows_run.work, "rev-parse", "HEAD")
    rows_run.commit_code("src/first.py", "x = 1\n", "[0001-a] code first")
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="b", command=FAIL, row="VR-001")["ok"]
    assert log("no-test", plan=str(rows_run.plan), subtask="0001-a", why="prose only", row="VR-002")["ok"]
    failures = tdd_log.verdict(rows_run.plan, "0001-a", base)
    early = [item for item in failures if item["code"] == "code-before-red"]
    assert len(early) == 1 and "VC-1" in early[0]["reason"] and "src/first.py" in early[0]["reason"]


def test_work_after_its_no_test_entry_is_covered(rows_run):
    base = git(rows_run.work, "rev-parse", "HEAD")
    assert log("no-test", plan=str(rows_run.plan), subtask="0001-a", why="prose only", row="VR-002")["ok"]
    rows_run.commit_code("docs/note.md", "text\n", "[0001-a] note")
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="b", command=FAIL, row="VR-001")["ok"]
    assert "code-before-red" not in verdict_codes(rows_run, base)


def test_an_old_record_reads_as_before(run):
    """SDD §4: old records read null, null, low; an old no-test entry keeps the check off."""
    base = git(run.work, "rev-parse", "HEAD")
    head = run.commit_code("src/first.py", "x = 1\n", "[0001-a] code first")
    old = {"cycles": [{"behavior": "b", "green": {"head": head, "exit": 0}, "command": FAIL, "red": {"head": head, "exit": 1}}],
           "no_test": [{"why": "prose only"}]}
    (run.plan / "review").mkdir()
    (run.plan / "review" / "0001-a.tdd.json").write_text(json.dumps(old), encoding="utf-8")
    assert tdd_log.verdict(run.plan, "0001-a", base) == []


def test_a_high_level_cycle_needs_no_green_in_its_subtask(rows_run):
    """SDD §4: its green comes at the end gate."""
    base = git(rows_run.work, "rev-parse", "HEAD")
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="h", command=FAIL, row="VR-004", level="high")["ok"]
    assert verdict_codes(rows_run, base) == []
    assert log("red", plan=str(rows_run.plan), subtask="0001-a", behavior="b", command=FAIL, row="VR-001")["ok"]
    assert verdict_codes(rows_run, base) == ["red-open"]


def test_a_subtask_with_no_behavior_says_why(run):
    base = git(run.work, "rev-parse", "HEAD")
    run.commit_code("docs/note.md", "text\n", "[0001-a] note")
    assert log("no-test", plan=str(run.plan), subtask="0001-a", why="prose only")["ok"]
    assert tdd_log.verdict(run.plan, "0001-a", base) == []


# --- own commits and the finish of a subtask --------------------------------------------------------------------------


def done_codes(answer):
    assert not answer["ok"], answer
    assert answer["error"]["code"] == "not-finished"
    return {item["code"] for item in answer["error"]["failures"]}


def test_done_needs_own_commits_and_lists_every_gap(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    codes = done_codes(call("done", plan=str(run.plan), subtask="0001-a"))
    assert {"no-own-commits", "no-tdd-record", "no-change", "no-review", "produces-missing"} <= codes
    assert run.status_of("0001-a") == "developing"


def test_a_commit_with_no_subtask_prefix_is_not_an_own_commit(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    run.commit_code("src/0001-a.py", "def a():\n    pass\n", "no prefix")
    assert "no-own-commits" in done_codes(call("done", plan=str(run.plan), subtask="0001-a"))


def test_done_refuses_an_unpushed_head_and_a_change_with_no_ci_watch(run, monkeypatch):
    call("start", plan=str(run.plan), subtask="0001-a")
    build_subtask(run, "0001-a")
    call("set-change", plan=str(run.plan), change="7")
    run.commit_code("src/later.py", "x = 1\n", "[0001-a] later")
    monkeypatch.setattr(walk, "ci_state", lambda change: "none")
    assert {"not-pushed", "no-ci-watch"} <= done_codes(call("done", plan=str(run.plan), subtask="0001-a"))


def test_a_blocking_finding_refuses_done_and_routes_to_a_park(run, monkeypatch):
    call("start", plan=str(run.plan), subtask="0001-a")
    build_subtask(run, "0001-a")
    call("set-change", plan=str(run.plan), change="7")
    monkeypatch.setattr(walk, "review_report", lambda plan, subtask: envelope.ok(left={"blocking": [{"id": "f1"}], "posted": [], "not_posted": []}, stopped_by="cap"))
    assert "review-blocking" in done_codes(call("done", plan=str(run.plan), subtask="0001-a"))


@pytest.mark.parametrize("delta, code", [({"owed": [{"id": "f1"}], "confirmed": [], "parked": []}, "delta-owed"),
                                         ({"owed": [], "confirmed": [], "parked": [{"id": "f1"}]}, "delta-parked")])
def test_an_open_delta_check_refuses_done(run, monkeypatch, delta, code):
    call("start", plan=str(run.plan), subtask="0001-a")
    build_subtask(run, "0001-a")
    call("set-change", plan=str(run.plan), change="7")
    monkeypatch.setattr(walk, "review_report", lambda plan, subtask: envelope.ok(left={"blocking": [], "posted": [], "not_posted": []}, stopped_by="cap", delta=delta))
    assert code in done_codes(call("done", plan=str(run.plan), subtask="0001-a"))


def test_done_sets_the_row_and_commits_only_on_the_run_branch(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    build_subtask(run, "0001-a")
    call("set-change", plan=str(run.plan), change="7")
    feature_before = git(run.work, "rev-parse", "HEAD")
    answer = call("done", plan=str(run.plan), subtask="0001-a")
    assert answer["ok"], answer
    assert answer["commits"] == [git(run.work, "rev-parse", "HEAD")]
    assert run.status_of("0001-a") == "done"
    assert git(run.work, "rev-parse", "HEAD") == feature_before
    assert git(run.run, "status", "--porcelain") == ""
    assert "0001-a" in git(run.run, "log", "-1", "--format=%s")


def cycle(row, green=True, level="low"):
    return {"behavior": row, "row": row, "test": "tests/t.py::t", "level": level, "command": FAIL,
            "red": {"head": "h", "exit": 1}, "green": {"head": "h", "exit": 0} if green else None}


def row_codes(record):
    contract = plan_contract.Contract("0001-a", plan_contract.sections_of(rows_contract("0001-a")))
    return sorted(((item["code"], item["row"]) for item in walk._row_failures("0001-a", contract, record)), key=str)


def test_done_row_checks_on_a_rules_2_plan():
    """PRD §AC-008, §AC-023; SDD §3 row "S-5": each low row green, each plan row a test, each test a plan row."""
    green_all = {"cycles": [cycle("VR-001"), cycle("VR-002"), cycle("VR-004", green=False, level="high")], "no_test": [{"why": "w", "row": "VR-003"}]}
    assert row_codes(green_all) == []
    assert row_codes({"cycles": [cycle("VR-001", green=False), cycle("VR-002"), cycle("VR-003"), cycle("VR-004", level="high")], "no_test": []}) == [
        ("row-not-green", "VR-001")]
    assert row_codes({"cycles": [cycle("VR-001"), cycle("VR-004", level="high")], "no_test": [{"why": "w", "row": "VR-002"}]}) == [
        ("row-no-test", "VR-003")]
    assert row_codes({"cycles": [cycle("VR-001"), cycle("VR-002"), cycle("VR-003"), cycle("VR-004", level="high"), cycle("VR-009"), cycle(None)],
                      "no_test": []}) == [("test-no-row", "VR-009"), ("test-no-row", None)]


def test_the_plan_rows_skip_a_not_applicable_row_and_keep_low_for_an_id_a_low_row_names():
    rows = "| unit | VR-001 | `git status --short` | a |\n| api | VR-001 | `git --version` | b |\n| unit | VR-005 | not applicable: hypothetical | c |"
    contract = plan_contract.Contract("0001-a", plan_contract.sections_of(rows_contract("0001-a", rows)))
    assert tdd_log.plan_rows(contract) == {"VR-001": "low"}


def test_a_low_row_with_a_cycle_marked_high_still_needs_green():
    assert row_codes({"cycles": [cycle("VR-001", green=False, level="high"), cycle("VR-002"), cycle("VR-003"), cycle("VR-004", level="high")],
                      "no_test": []}) == [("row-not-green", "VR-001")]


def test_done_refuses_the_row_gaps_of_a_rules_2_plan(tmp_path, monkeypatch):
    built = plan_fixture.build(tmp_path, {"0001-a": rows_contract("0001-a")}, header_extra="> Rules: 2\n> App: http://127.0.0.1:9")
    monkeypatch.chdir(built.work)
    monkeypatch.setattr(walk.start_gate, "app_failure", lambda where, app: None)
    assert call("start", plan=str(built.plan), subtask="0001-a")["ok"]
    assert log("red", plan=str(built.plan), subtask="0001-a", behavior="b", command=FAIL, row="VR-001")["ok"]
    codes = {(item["code"], item.get("row")) for item in call("done", plan=str(built.plan), subtask="0001-a")["error"]["failures"]}
    assert {("row-not-green", "VR-001"), ("row-no-test", "VR-002"), ("row-no-test", "VR-003"), ("row-no-test", "VR-004")} <= codes


def test_done_has_no_row_checks_on_a_plan_with_no_rules_line(run):
    assert call("start", plan=str(run.plan), subtask="0001-a")["ok"]
    assert log("red", plan=str(run.plan), subtask="0001-a", behavior="b", command=FAIL)["ok"]
    assert not {"row-not-green", "row-no-test", "test-no-row"} & done_codes(call("done", plan=str(run.plan), subtask="0001-a"))


def test_the_run_has_one_change(run):
    assert call("set-change", plan=str(run.plan), change="7")["ok"]
    assert call("set-change", plan=str(run.plan), change="7")["ok"]
    assert code_of(call("set-change", plan=str(run.plan), change="8")) == "change-differs"


def test_a_missing_consumed_anchor_refuses_the_start(tmp_path, monkeypatch):
    built = plan_fixture.build(tmp_path, {"0001-a": contract_text("0001-a", consumes=["0000-z src/none.py#def none( — a thing"])})
    monkeypatch.chdir(built.work)
    answer = call("start", plan=str(built.plan), subtask="0001-a")
    assert code_of(answer) == "contract-mismatch" and answer["error"]["producer"] == "0000-z"
    assert built.status_of("0001-a") == "pending"


def test_a_gate_that_cannot_run_refuses_the_start_of_that_subtask(tmp_path, monkeypatch):
    rows = "| e2e | `git --version` | the browser run |"
    built = plan_fixture.build(tmp_path, {"0001-a": contract_text("0001-a", rows=rows)})
    monkeypatch.chdir(built.work)
    assert code_of(call("start", plan=str(built.plan), subtask="0001-a")) == "gate-cannot-run"
    assert built.status_of("0001-a") == "pending"


def test_a_rules_2_plan_refuses_a_live_row_marked_not_applicable_at_the_subtask_start(tmp_path, monkeypatch):
    """D-29; SDD §3 row "S-3": the start of a subtask asks the rules switch, as the run's start gate does."""
    rows = "| unit | `git status --short` | the tests run |\n| e2e | not applicable: no screen | the browser run |"
    built = plan_fixture.build(tmp_path, {"0001-a": contract_text("0001-a", rows=rows)}, header_extra="> Rules: 2")
    monkeypatch.chdir(built.work)
    answer = call("start", plan=str(built.plan), subtask="0001-a")
    assert code_of(answer) == "gate-cannot-run"
    assert [item["code"] for item in answer["error"]["failures"]] == ["live-not-applicable"]
    assert built.status_of("0001-a") == "pending"


def test_a_rules_1_plan_still_skips_a_live_row_marked_not_applicable(tmp_path, monkeypatch):
    rows = "| unit | `git status --short` | the tests run |\n| e2e | not applicable: no screen | the browser run |"
    built = plan_fixture.build(tmp_path, {"0001-a": contract_text("0001-a", rows=rows)})
    monkeypatch.chdir(built.work)
    assert call("start", plan=str(built.plan), subtask="0001-a")["ok"]


def test_app_config_proves_the_live_build_once_per_run_and_not_at_each_subtask_start(tmp_path, monkeypatch):
    """D-29; SDD: the live check runs once per run. Each start is a process of its own, so the proof lives in run.json."""
    rows = "| unit | `git status --short` | the tests run |\n| e2e | `git --version` | the browser run |"
    built = plan_fixture.build(tmp_path, {"0001-a": contract_text("0001-a", rows=rows), "0002-b": contract_text("0002-b", rows=rows)},
                               header_extra="> App: config")
    monkeypatch.chdir(built.work)
    proofs = []
    monkeypatch.setattr(walk.start_gate, "live_check", lambda code: proofs.append(code) or envelope.ok(address="http://127.0.0.1:1"))
    assert call("start", plan=str(built.plan), subtask="0001-a")["ok"]
    assert call("park", plan=str(built.plan), subtask="0001-a", reason="r", fork="f", options="o", recommendation="r")["ok"]
    assert call("start", plan=str(built.plan), subtask="0002-b")["ok"]
    assert len(proofs) == 1
    assert git(built.run, "status", "--porcelain") == ""


def test_a_failed_live_proof_is_not_kept_so_the_next_start_proves_again(tmp_path, monkeypatch):
    rows = "| e2e | `git --version` | the browser run |"
    built = plan_fixture.build(tmp_path, {"0001-a": contract_text("0001-a", rows=rows)}, header_extra="> App: config")
    monkeypatch.chdir(built.work)
    answers = [envelope.fail("live-no-answer", "no answer"), envelope.ok(address="http://127.0.0.1:1")]
    monkeypatch.setattr(walk.start_gate, "live_check", lambda code: answers.pop(0))
    answer = call("start", plan=str(built.plan), subtask="0001-a")
    assert code_of(answer) == "gate-cannot-run" and answer["error"]["failures"][0]["code"] == "app-unreachable"
    assert call("start", plan=str(built.plan), subtask="0001-a")["ok"]
    assert answers == []


# --- two-way doors ----------------------------------------------------------------------------------------------------


def test_a_two_way_door_is_recorded_and_committed_on_the_run_branch(run):
    answer = call("decide", plan=str(run.plan), subtask="0001-a", fork="which name", options="A vs B", chosen="A", evidence="the contract says so", reverse="rename it")
    assert answer["ok"] and answer["id"] == "D-1"
    ledger = ledger_of(run)
    assert "## D-1 — which name" in ledger and "- Chosen: A — the contract says so" in ledger and "- To reverse: rename it" in ledger
    assert "decision(D-1)" in journal_of(run)
    assert git(run.run, "status", "--porcelain") == ""
    second = call("decide", plan=str(run.plan), subtask="0001-a", fork="next", options="A vs B", chosen="B", evidence="e", reverse="r")
    assert second["id"] == "D-2"


# --- plan calls: the orchestrator rules, the human gets the rest ------------------------------------------------------


def test_an_executor_stop_on_a_scope_call_is_ruled_and_recorded(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    answer = plan_call(run, subtask="0001-a")
    assert answer["ok"] and answer["ruled"] is True and answer["id"] == "D-1"
    ledger = ledger_of(run)
    assert "## D-1 — plan call: a file sits outside the Scope" in ledger
    assert "decided by autopilot" in ledger and "- Chosen: A — the file serves the same goal" in ledger
    assert "decision(D-1)" in journal_of(run)
    assert run.status_of("0001-a") == "developing"
    assert git(run.run, "status", "--porcelain") == ""


def test_the_ruling_reaches_the_executor_in_its_next_brief(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    plan_call(run, subtask="0001-a")
    again = call("start", plan=str(run.plan), subtask="0001-a")
    assert again["rulings"] == [{"id": "D-1", "ruling": "A", "question": "a file sits outside the Scope"}]
    assert "D-1" in again["brief"] and "a file sits outside the Scope" in again["brief"]
    assert again["attempt"] == 1


def test_the_human_gets_each_ruling_after_the_run(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    plan_call(run, subtask="0001-a")
    report = call("end", plan=str(run.plan))
    assert [item["id"] for item in report["rulings"]] == ["D-1"]
    assert report["rulings"][0]["question"] == "a file sits outside the Scope"


@pytest.mark.parametrize("fields, word", [
    ({"kinds": ["acceptance"]}, "acceptance"),
    ({"kinds": ["scope", "acceptance"]}, "acceptance"),
    ({"kinds": ["one-way"]}, "one-way"),
    ({"kinds": ["cost"]}, "cost"),
    ({"reversible": False}, "not reversible"),
    ({"inside_goal": False}, "outside the approved goal"),
])
def test_a_call_that_is_not_the_orchestrators_still_parks_with_its_dependents(run, fields, word):
    call("start", plan=str(run.plan), subtask="0001-a")
    answer = plan_call(run, subtask="0001-a", **fields)
    assert answer["ok"] and answer["ruled"] is False
    assert answer["parked"] == "0001-a" and answer["inherited"] == ["0002-b", "0003-c"]
    assert run.status_of("0001-a").startswith("blocked(") and word in run.status_of("0001-a")
    assert run.status_of("0002-b") == "blocked(waits on 0001-a)"
    assert "- Parked: 0001-a; dependents: 0002-b, 0003-c" in ledger_of(run)
    assert call("start", plan=str(run.plan), subtask="0001-a")["error"]["code"] == "parked"


def test_a_ruling_on_an_unknown_kind_refuses(run):
    assert code_of(plan_call(run, kinds=["taste"])) == "bad-payload"
    assert code_of(plan_call(run, kinds=[])) == "bad-payload"
    assert code_of(plan_call(run, kinds="scope")) == "bad-payload"


def test_a_ruled_call_needs_booleans_and_a_ruling(run):
    assert code_of(plan_call(run, reversible="yes")) == "bad-payload"
    assert code_of(plan_call(run, ruling=None)) == "bad-payload"
    assert code_of(plan_call(run, evidence=None)) == "bad-payload"


def test_an_order_ruling_moves_the_walk(run):
    answer = plan_call(run, subtask="0001-a", kinds=["subtask-order"], first="0004-d", then="0001-a")
    assert answer["ruled"] is True
    assert call("next", plan=str(run.plan))["subtask"] == "0004-d"
    assert code_of(call("start", plan=str(run.plan), subtask="0001-a")) == "blocked-by"


def test_an_order_ruling_on_the_running_subtask_sends_it_back_until_the_other_is_done(run):
    first = call("start", plan=str(run.plan), subtask="0001-a")
    assert plan_call(run, subtask="0001-a", kinds=["subtask-order"], first="0004-d", then="0001-a")["ruled"] is True
    assert run.status_of("0001-a") == "pending"
    assert call("next", plan=str(run.plan))["subtask"] == "0004-d"
    assert call("start", plan=str(run.plan), subtask="0004-d")["ok"]
    plan_contract.write_status(run.plan, "0004-d", "done")
    again = call("start", plan=str(run.plan), subtask="0001-a")
    assert again["base"] == first["base"] and again["resume"] is True


def test_an_order_ruling_against_the_graph_parks(run):
    answer = plan_call(run, subtask="0002-b", kinds=["subtask-order"], first="0003-c", then="0001-a")
    assert answer["ruled"] is False and "graph" in run.status_of("0002-b")


def test_an_order_ruling_of_a_subtask_on_itself_refuses(run):
    answer = plan_call(run, subtask="0001-a", kinds=["subtask-order"], first="0001-a", then="0001-a")
    assert code_of(answer) == "bad-payload"
    assert call("next", plan=str(run.plan))["subtask"] == "0001-a"


def test_an_order_ruling_needs_its_two_subtasks(run):
    assert code_of(plan_call(run, subtask="0001-a", kinds=["subtask-order"])) == "bad-payload"
    assert code_of(plan_call(run, subtask="0001-a", kinds=["subtask-order"], first="0004-d", then="9999-x")) == "bad-payload"


def test_a_file_owner_ruling_reaches_the_subtask_that_now_owns_the_file(run):
    answer = plan_call(run, subtask="0001-a", kinds=["file-owner"], applies_to=["0004-d"], question="who owns src/x.py")
    assert answer["ruled"] is True
    brief = call("start", plan=str(run.plan), subtask="0004-d")["brief"]
    assert "who owns src/x.py" in brief


def test_after_three_rulings_on_a_subtask_the_next_call_parks(run):
    call("start", plan=str(run.plan), subtask="0001-a")
    for _ in range(walk.RULING_CAP):
        assert plan_call(run, subtask="0001-a")["ruled"] is True
    answer = plan_call(run, subtask="0001-a")
    assert answer["ruled"] is False and "rulings" in run.status_of("0001-a")


def test_the_execute_skill_checks_its_added_comments_by_the_core_rule_before_the_report():
    execute = (AFKV2 / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    core = (AFKV2 / "core" / "CORE-BEHAVIORS.md").read_text(encoding="utf-8")
    pointer = '"Code comments" in the core behaviors'
    assert "- Code comments:" in core
    assert 0 < execute.index(pointer) < execute.index("Run `run` of `subtask_report.py`")


def test_the_execute_skill_stops_on_a_plan_call_and_only_autopilot_rules():
    execute = (AFKV2 / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    autopilot = (AFKV2 / "skills" / "autopilot" / "SKILL.md").read_text(encoding="utf-8")
    assert "`rule`" in autopilot and "`rule`" not in execute
    assert "never changes its own Scope" in execute
    assert "RESULT: stopped" in execute and "RESULT: stopped" in autopilot
    assert "fresh subagent" in autopilot
    for kind in walk.RULED_KINDS + walk.PARK_KINDS:
        assert f"`{kind}`" in autopilot and f"`{kind}`" in execute


def frontmatter(text):
    return dict(line.split(": ", 1) for line in text.split("---")[1].strip().splitlines())


def test_the_execute_skill_has_its_frontmatter_and_calls_its_verbs_and_the_skills_it_needs():
    text = (AFKV2 / "skills" / "execute" / "SKILL.md").read_text(encoding="utf-8")
    fields = frontmatter(text)
    assert fields["name"] == "execute" and fields["description"]
    for verb in tdd_log.VERBS:
        assert f"`{verb}`" in text
    for verb in ("status", "decide", "park", "set-change", "done"):
        assert f"`{verb}`" in text
    needed = ("/afkv2:code-review", "/afkv2:create-change-request", "`start`")
    for name in needed:
        assert name in text
    assert (AFKV2 / "skills" / "autopilot" / "DOORS.md").is_file() and "../autopilot/DOORS.md" in text
    source = (AFKV2 / "skills" / "execute" / "scripts" / "tdd_log.py").read_text(encoding="utf-8")
    for code in re.findall(r'Refusal\("([a-z-]+)"', source):
        if code != "bad-payload":
            assert f"`{code}`" in text


def test_the_command_answers_one_object_and_the_exit_code(run, capsys, monkeypatch):
    assert walk.main(["nothing"]) == 2
    capsys.readouterr()
    assert walk.main(["next", json.dumps({"plan": str(run.plan)})]) == 0
    assert json.loads(capsys.readouterr().out)["subtask"] == "0001-a"
    assert tdd_log.main(["nothing"]) == 2


# --- the named shell (D-43) -----------------------------------------------------------------------------------------

def test_a_test_command_runs_through_the_named_shell_never_a_hidden_cmd(monkeypatch):
    """Fails when shell=True comes back. The fake run starts no process."""
    seen = {}

    def fake_run(args, **kwargs):
        seen.update(args=args, **kwargs)
        return subprocess.CompletedProcess(args, 1, b"out\n", b"")

    import live_build
    monkeypatch.setattr(live_build, "named_shell", lambda: "/the/shell")
    monkeypatch.setattr(tdd_log.subprocess, "run", fake_run)
    assert tdd_log._run("pytest tests -q") == (1, "out")
    assert seen["args"] == ["/the/shell", "-c", "pytest tests -q"]
    assert not seen.get("shell")
    source = (AFKV2 / "skills" / "execute" / "scripts" / "tdd_log.py").read_text(encoding="utf-8")
    assert "shell=True" not in source


def test_no_named_shell_refuses_no_shell(monkeypatch):
    import afkv2_config
    import live_build

    def no_shell():
        raise afkv2_config.Refusal("no-shell", "no Git Bash")

    monkeypatch.setattr(live_build, "named_shell", no_shell)
    with pytest.raises(Refusal) as refused:
        tdd_log._run("pytest")
    assert refused.value.code == "no-shell"


PROBE = f'"{Path(sys.executable).as_posix()}" -c "import sys; print(sys.argv[1:])" /api/orders --path=/v1/x'
UNCHANGED = "['/api/orders', '--path=/v1/x']"


def test_a_tdd_command_gets_its_posix_path_arguments_unchanged():
    code, tail = tdd_log._run(PROBE)
    assert code == 0 and UNCHANGED in tail


def test_a_test_first_unit_test_names_no_plan_row_only_beside_a_unit_row_that_reads_none():
    """A unit test of test-first work has no plan row: VERIFICATION.md plans no unit row outside a critical algorithm."""
    rows = PLAN_ROWS + "\n| unit | — | `git status --short` | test-first work |"
    contract = plan_contract.Contract("0001-a", plan_contract.sections_of(rows_contract("0001-a", rows)))
    record = {"cycles": [cycle("VR-001"), cycle("VR-002"), cycle("VR-003"), cycle("VR-004", level="high"), cycle("—")],
              "no_test": []}
    assert walk._row_failures("0001-a", contract, record) == []
    assert row_codes(record) == [("test-no-row", "—")]


# --- the proofs and the test report ---------------------------------------------------------------------------------

sys.path.insert(0, str(AFKV2 / "scripts"))
import proof_rule  # noqa: E402


@pytest.mark.parametrize("level, files, expected", [
    ("api", ["req.json", "res.json"], None),
    ("api", [], "0 proof files"),
    ("integration", ["rows.csv"], None),
    ("ui-e2e", ["1.png", "2.png"], None),
    ("acceptance", ["1.png", "out.json"], "1 picture"),
    ("ui-e2e", ["1.png", "2.png", "3.png", "4.png"], "4 proof files"),
    ("unit", [], None),
    ("static", [], None),
])
def test_a_planned_test_writes_1_to_3_proofs_by_its_level(level, files, expected):
    found = proof_rule.problem(level, files)
    assert (found is None) if expected is None else (expected in found), found


def test_the_proofs_rule_holds_only_on_a_plan_that_says_so():
    assert proof_rule.required("# V\n\n> App: config\n> Proofs: 1\n")
    assert not proof_rule.required("# V\n\n> App: config\n")


import subtask_report  # noqa: E402

PY_CMD = f'"{sys.executable}"'
REPORT_CHECKS = {
    "ok.py": "print('ok')\n",
    "rows.py": "import os, pathlib\npathlib.Path(os.environ['AFKV2_EVIDENCE'], 'rows.csv').write_text('id,total\\n1,1250\\n')\n",
}


def report_run(tmp_path, monkeypatch, proofs=True, second="ok.py"):
    rows = (f"| static | — | `git --version` | it builds |\n| unit | — | `{PY_CMD} checks/ok.py` | the rule |\n"
            f"| integration | VR-001 | `{PY_CMD} checks/rows.py` | the store keeps it |\n"
            f"| integration | VR-002 | `{PY_CMD} checks/{second}` | the store reads it |\n"
            f"| api | VR-003 | `{PY_CMD} checks/ok.py` | the answer |")
    built = plan_fixture.build(tmp_path, {"0001-a": rows_contract("0001-a", rows)}, header_extra="> Rules: 2")
    files = {f"checks/{name}": text for name, text in REPORT_CHECKS.items()}
    files["docs/VERIFICATION.md"] = "# Verification plan\n\n> App: config\n" + ("> Proofs: 1\n" if proofs else "")
    for name, text in files.items():
        (built.work / name).parent.mkdir(parents=True, exist_ok=True)
        (built.work / name).write_text(text, encoding="utf-8")
    git(built.work, "add", "-A")
    git(built.work, "commit", "-qm", "checks")
    monkeypatch.chdir(built.work)
    return built


def report(built):
    try:
        return subtask_report.VERBS["run"]({"plan": str(built.plan), "subtask": "0001-a"})
    except Refusal as refusal:
        return envelope.fail(refusal.code, refusal.reason, **refusal.extra)


def test_the_report_runs_each_low_row_and_refuses_a_planned_pass_with_no_proof(tmp_path, monkeypatch):
    built = report_run(tmp_path, monkeypatch)
    answer = report(built)
    assert code_of(answer) == "report-failed"
    assert [(item["row"], item["code"]) for item in answer["error"]["failures"]] == [("VR-002", "proof")]
    stored = json.loads((built.plan / "review" / "0001-a.report.json").read_text(encoding="utf-8"))
    assert stored["head"] == git(built.work, "rev-parse", "HEAD") and stored["proofs"] is True
    assert [(row["tier"], row["plan_rows"], row["result"]) for row in stored["rows"]] == [
        ("static", [], "pass"), ("unit", [], "pass"), ("integration", ["VR-001"], "pass"),
        ("integration", ["VR-002"], "fail"), ("api", ["VR-003"], "end gate")]
    proof = stored["rows"][2]["evidence"][0]
    assert proof["path"].endswith("rows.csv") and len(proof["sha256"]) == 64
    text = (built.plan / "review" / "0001-a.report.md").read_text(encoding="utf-8")
    assert "| integration | VR-001 | pass |" in text and "rows.csv" in text and "| api | VR-003 | end gate |" in text
    assert [item["code"] for item in subtask_report.done_failures(built.plan, "0001-a")] == ["test-report-failed"]


def test_a_passed_report_at_head_lets_the_subtask_finish(tmp_path, monkeypatch):
    built = report_run(tmp_path, monkeypatch, second="rows.py")
    assert report(built)["ok"]
    assert subtask_report.done_failures(built.plan, "0001-a") == []
    built.commit_code("src/later.py", "x = 1\n", "[0001-a] later")
    assert [item["code"] for item in subtask_report.done_failures(built.plan, "0001-a")] == ["test-report-stale"]


def test_a_plan_with_no_proofs_line_needs_no_report_and_no_proof(tmp_path, monkeypatch):
    built = report_run(tmp_path, monkeypatch, proofs=False)
    assert subtask_report.done_failures(built.plan, "0001-a") == []
    assert report(built)["ok"]


# --- a test-writing subtask: its own Scope is test material (to-subtasks SLICING.md)

LIVE_ROWS = "| ui-e2e | VR-010 | `git --version` | the screen |\n| api | VR-011 | `git --version` | the answer |"


def scoped_run(tmp_path, monkeypatch, rows):
    contract = rows_contract("0001-a", rows=rows).replace("## Scope\n- src/**\n", "## Scope\n- e2e/**\n")
    built = plan_fixture.build(tmp_path, {"0001-a": contract}, header_extra="> Rules: 2")
    monkeypatch.chdir(built.work)
    monkeypatch.setattr(walk, "ci_state", lambda change: "watching")
    return built


def test_a_test_writing_subtask_counts_the_files_of_its_scope_as_test_material(tmp_path, monkeypatch):
    built = scoped_run(tmp_path, monkeypatch, LIVE_ROWS)
    base = git(built.work, "rev-parse", "HEAD")
    built.commit_code("e2e/package.json", '{"scripts": {"test:orders": "run"}}\n', "[0001-a] the test script")
    (built.work / "e2e" / "helpers.js").write_text("// support\n", encoding="utf-8")
    assert log("red", plan=str(built.plan), subtask="0001-a", behavior="h", command=FAIL, row="VR-010", level="high")["ok"]
    assert "code-before-red" not in verdict_codes(built, base)


def test_a_test_writing_subtask_still_flags_code_outside_its_scope(tmp_path, monkeypatch):
    built = scoped_run(tmp_path, monkeypatch, LIVE_ROWS)
    base = git(built.work, "rev-parse", "HEAD")
    built.commit_code("src/app.py", "x = 1\n", "[0001-a] product code")
    assert log("red", plan=str(built.plan), subtask="0001-a", behavior="h", command=FAIL, row="VR-010", level="high")["ok"]
    early = [item for item in tdd_log.verdict(built.plan, "0001-a", base) if item["code"] == "code-before-red"]
    assert early and "src/app.py" in early[0]["reason"]


def test_a_subtask_with_a_low_row_keeps_its_scope_as_code(tmp_path, monkeypatch):
    built = scoped_run(tmp_path, monkeypatch, LIVE_ROWS + "\n| unit | VR-001 | `git --version` | the rule |")
    base = git(built.work, "rev-parse", "HEAD")
    built.commit_code("e2e/package.json", "{}\n", "[0001-a] the test script")
    assert log("red", plan=str(built.plan), subtask="0001-a", behavior="b", command=FAIL, row="VR-001")["ok"]
    assert "code-before-red" in verdict_codes(built, base)


# --- an after-merge subtask: its rows run after merge, so the walk closes it with no helper (SUBTASK-CONTRACT.md)

AFTER_ROWS = ("| static | — | not applicable: this subtask writes no file | — |\n"
              "| ui-e2e | VR-040 | Method: after merge, on the environment of the merged build, run the scenario | the bell |")


def after_merge_contract(subtask, blocked=()):
    text = rows_contract(subtask, rows=AFTER_ROWS).replace("## Scope\n- src/**\n", "## Scope\n(none)\n")
    text = re.sub(r"## Produces\n(?:- .*\n)+", "## Produces\n(none)\n", text)
    blockers = "\n".join(f"- {item}" for item in blocked) or "(none)"
    text = re.sub(r"## Blocked by\n(?:.*\n)*?(?=\n## |\Z)", f"## Blocked by\n{blockers}\n", text)
    return text.replace("## Design refs\n", "## After merge\nthe environment of the merged build, after merge\n\n## Design refs\n", 1)


@pytest.fixture
def merge_run(tmp_path, monkeypatch):
    built = plan_fixture.build(tmp_path, {"0001-a": rows_contract("0001-a"),
                                          "0002-m": after_merge_contract("0002-m", blocked=["0001-a"])},
                               header_extra="> Rules: 2")
    monkeypatch.chdir(built.work)
    monkeypatch.setattr(walk, "ci_state", lambda change: "watching")
    return built


def test_the_walk_closes_an_after_merge_subtask_with_no_helper_commits_or_row_entries(merge_run):
    assert plan_contract.read_contract(merge_run.plan, "0002-m").after_merge == "the environment of the merged build, after merge"
    assert call("next", plan=str(merge_run.plan))["subtask"] == "0001-a"
    plan_contract.write_status(merge_run.plan, "0001-a", "done")
    answer = call("next", plan=str(merge_run.plan))
    assert answer["finished"] is True and answer["after_merge"] == ["0002-m"] and "0002-m" in answer["done"]
    assert dict(plan_contract.read_tracker(merge_run.plan))["0002-m"] == "done"
    journal = (merge_run.plan / "JOURNAL.md").read_text(encoding="utf-8")
    assert "after merge" in journal and "0002-m" in journal


def test_start_refuses_an_after_merge_subtask(tmp_path, monkeypatch):
    built = plan_fixture.build(tmp_path, {"0001-m": after_merge_contract("0001-m")}, header_extra="> Rules: 2")
    monkeypatch.chdir(built.work)
    assert code_of(call("start", plan=str(built.plan), subtask="0001-m")) == "after-merge"


def test_the_report_labels_the_rows_of_an_after_merge_subtask_after_merge(tmp_path, monkeypatch):
    built = plan_fixture.build(tmp_path, {"0001-a": after_merge_contract("0001-a")}, header_extra="> Rules: 2")
    monkeypatch.chdir(built.work)
    assert report(built)["ok"]
    stored = json.loads((built.plan / "review" / "0001-a.report.json").read_text(encoding="utf-8"))
    assert [(row["tier"], row["result"]) for row in stored["rows"]] == [("static", "not run"), ("ui-e2e", "after merge")]


# --- the comparison with the mockup (core/SCREENS.md) ---

SCREEN = ("- SDD: SDD.md#§8\n", "- SDD: SDD.md#§8\n- Mockup: prototype/mockup.html#/list — the list\n- Mockup: prototype/mockup.html#/form — the form\n")
QUOTED = ("> (PRD §AC-001) it works\n", "> (PRD §AC-001) it works\n> (PROTOTYPE \"the newest order first\") The list shows the newest order first.\n")
MOCKUP_RECORD = """> Mockup: prototype/mockup.html · {blob}

| Screen | Line or move | Mockup | Build | Verdict | State |
|--------|--------------|--------|-------|---------|-------|
| #/list | PROTOTYPE "the newest order first" | newest on top | newest on top | same | start |
| `#/list` | drag a row | it moves | it moves | `fixed 1a2b3c4` | moved |
| #/form | leave the name empty | an error | no error | overruled by AC-001: "it works" | moved |
| #/list | look | 3 rows under a grey head | the same | same | start |
| #/list | look: a row | a truck icon | no icon | fixed 1a2b3c4 | moved |
| #/form | look: the date field | its icon on the left | on the right | limit of DateField: its icon has 1 place | moved |
"""


@pytest.fixture
def screen_run(tmp_path, monkeypatch):
    """A subtask that builds 2 screens of a committed mockup, with a full record of its comparison and its pictures."""
    text = contract_text("0001-a").replace(*SCREEN).replace(*QUOTED)
    built = plan_fixture.build(tmp_path, {"0001-a": text}, header_extra="> App: config")
    monkeypatch.chdir(built.work)
    monkeypatch.setattr(walk, "ci_state", lambda change: "watching")
    built.commit_code("docs/prototype/mockup.html", "<html></html>", "the mockup")
    call("start", plan=str(built.plan), subtask="0001-a")
    built.record = built.plan / "review" / "0001-a.mockup.md"
    pictures = built.record.with_suffix("")
    pictures.mkdir(parents=True)
    for name in ("start-mockup.png", "start-build.png", "moved-mockup.jpg", "moved-build.png"):
        (pictures / name).write_bytes(b"picture")
    built.record.write_text(MOCKUP_RECORD.format(blob=git(built.work, "rev-parse", "HEAD:docs/prototype/mockup.html")), encoding="utf-8")
    return built


def mockup_gaps(built):
    """The reasons of `done` about the comparison."""
    answer = call("done", plan=str(built.plan), subtask="0001-a")
    return [item["reason"] for item in answer["error"]["failures"] if item["code"] == "mockup-gap"]


def test_done_takes_a_full_record_of_the_comparison(screen_run):
    assert mockup_gaps(screen_run) == []


def test_done_refuses_a_screen_with_no_record_or_an_older_mockup(screen_run):
    screen_run.commit_code("docs/prototype/mockup.html", "<html>round 2</html>", "the newer mockup")
    assert [reason for reason in mockup_gaps(screen_run) if "compare again" in reason] == mockup_gaps(screen_run) != []
    screen_run.record.unlink()
    assert ["no record" in reason for reason in mockup_gaps(screen_run)] == [True]


@pytest.mark.parametrize("old, new, words", [
    ('PROTOTYPE "the newest order first"', "the order of the rows", 'PROTOTYPE "the newest order first"'),
    ("| `#/list` | drag a row |", '| #/list | PROTOTYPE "a second line" |', "#/list"),
    ("| `#/list` | drag a row |", "| #/list | look: a dragged row |", "no row with a move on the screen #/list"),
    ("| #/form | leave", "| #/form-2 | leave", "no row with a move on the screen #/form"),
    ("| newest on top | same |", "| newest on top | close enough |", "close enough"),
    ("`fixed 1a2b3c4`", "fixed later", "fixed later"),
    ('overruled by AC-001: "it works"', "overruled", "'overruled'"),
    ("| newest on top | same | start |", "| newest on top | same | opened |", "opened"),
    ("| newest on top | same | start |", "| newest on top | same |", "no "),
    ("limit of DateField: its icon has 1 place", "limit of DateField", "'limit of DateField'"),
    ("`fixed 1a2b3c4`", "limit of List: it has no drag", "'limit of List: it has no drag' of 'drag a row'"),
    ("| #/list | look | 3 rows", "| #/list | the rows | 3 rows", "no row `look` or `look: <part>` for the state 'start'"),
    ("| Verdict | State |", "| Result | State |", "Verdict"),
])
def test_done_names_each_gap_of_the_record(screen_run, old, new, words):
    text = screen_run.record.read_text(encoding="utf-8")
    assert text.count(old) == 1
    screen_run.record.write_text(text.replace(old, new), encoding="utf-8")
    gaps = mockup_gaps(screen_run)
    assert gaps and all(words in gap for gap in gaps), gaps


def test_done_asks_a_row_for_a_line_that_only_an_acceptance_bullet_cites(screen_run):
    contract = screen_run.plan / "0001-a.md"
    contract.write_text(contract.read_text(encoding="utf-8").replace(
        "## Acceptance\n", '## Acceptance\n- [ ] A row has a menu (PROTOTYPE "the menu of a row ")\n'), encoding="utf-8")
    assert mockup_gaps(screen_run) == ['no row for the line PROTOTYPE "the menu of a row"']
    row = '| #/list | PROTOTYPE "the menu of a row" | 3 entries | 3 entries | same | moved |\n'
    screen_run.record.write_text(screen_run.record.read_text(encoding="utf-8") + row, encoding="utf-8")
    assert mockup_gaps(screen_run) == []


def test_a_row_can_quote_more_of_the_line_than_the_contract(screen_run):
    text = screen_run.record.read_text(encoding="utf-8")
    screen_run.record.write_text(text.replace('PROTOTYPE "the newest order first"', 'PROTOTYPE "Under "Orders" the list shows the newest order first."'), encoding="utf-8")
    assert mockup_gaps(screen_run) == []


def test_a_code_mark_in_a_quoted_line_is_no_difference(screen_run):
    contract = screen_run.plan / "0001-a.md"
    contract.write_text(contract.read_text(encoding="utf-8").replace(
        "## Acceptance\n", '## Acceptance\n- [ ] Save waits for a change (PROTOTYPE "the `Save` button is off")\n'), encoding="utf-8")
    row = '| #/list | PROTOTYPE "the `Save` button is off" | off | off | same | start |\n'
    screen_run.record.write_text(screen_run.record.read_text(encoding="utf-8") + row, encoding="utf-8")
    assert mockup_gaps(screen_run) == []


def test_done_refuses_a_state_that_lacks_a_picture_of_1_side(screen_run):
    (screen_run.record.with_suffix("") / "moved-build.png").unlink()
    gaps = mockup_gaps(screen_run)
    assert gaps and all("moved-build" in gap for gap in gaps), gaps


@pytest.mark.parametrize("app, asks", [("config", True), ("none", True), ("none · c-1", False)])
def test_only_an_app_that_the_developer_ruled_out_ends_the_comparison(screen_run, app, asks):
    path = screen_run.plan / "PLAN.md"
    path.write_text(path.read_text(encoding="utf-8").replace("> App: config", f"> App: {app}"), encoding="utf-8")
    screen_run.record.unlink()
    assert bool(mockup_gaps(screen_run)) is asks
