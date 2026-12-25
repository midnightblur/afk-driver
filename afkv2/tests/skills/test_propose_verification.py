"""Tests for the propose-verification skill: the session paths, the notes copy, and VERIFICATION.md.

A throwaway git repository holds the config, the spec folder and the feature branch. No herdr, no page host and no
live build run here.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2]
SKILL_DIR = PLUGIN / "skills" / "propose-verification"
SCRIPT = SKILL_DIR / "scripts" / "verification_files.py"
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import verification_files as vf  # noqa: E402
from grill_common import Refusal  # noqa: E402

TICKET = "PROJ-7"
PRD = """# PRD — sample

## Acceptance Criteria

- [ ] AC-001 The list page → shows each order with its total.
- [ ] AC-002 A bad order id → the API answers 404.
- [ ] AC-003 retired: merged into AC-001
- [ ] AC-004 The order store keeps a total in cents.
"""


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, done.stderr
    return done.stdout.strip()


def commit(repo, name, text="x\n"):
    (repo / name).write_text(text, encoding="utf-8")
    git(repo, "add", name)
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", name)
    return git(repo, "rev-parse", "HEAD")


class Repo(type(Path())):
    """The repository path, with the commit the target branch holds."""
    old_head = None


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q", "-b", "main")
    (root / ".afkv2").mkdir()
    (root / ".afkv2" / "config.json").write_text(json.dumps({"spec_folder": "docs", "tracker": {"kind": "jira"}}),
                                                 encoding="utf-8")
    old = commit(root, "base.txt")
    git(root, "checkout", "-q", "-b", "feat/x")
    spec = root / "docs" / TICKET
    (spec / "pages").mkdir(parents=True)
    (spec / "PRD.md").write_text(PRD, encoding="utf-8")
    (spec / "SDD.md").write_text("# SDD\n", encoding="utf-8")
    (spec / "GRILL-LOG.md").write_text("# Grill log\n\n## Requirements\n", encoding="utf-8")
    (spec / "INDEX.md").write_text("# PROJ-7\n\n| Artifact | Where | State |\n|---|---|---|\n| PRD | PRD.md | draft |\n",
                                   encoding="utf-8")
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "spec")
    root = Repo(root)
    root.old_head = old
    return root


def set_live(repo, proven_head):
    config = json.loads((repo / ".afkv2" / "config.json").read_text(encoding="utf-8"))
    config["live"] = {"start": "python -m http.server 4999", "address": "http://127.0.0.1:4999", "ready_seconds": 30,
                      "stop": None, "needs": [], "proven_at": "2026-11-11", "proven_head": proven_head}
    (repo / ".afkv2" / "config.json").write_text(json.dumps(config), encoding="utf-8")


def row(rid, criteria, level, **extra):
    base = {"id": rid, "criteria": criteria, "story": "1", "given": "an order of 2 lines",
            "when": "the user opens the list", "then": "the order shows its total, 12.50", "level": level,
            "data": "seed orders | 2 lines", "environment": "the live build", "status": "active"}
    return {**base, **extra}


def plan(**extra):
    base = {"ticket": TICKET, "app": "config",
            "rows": [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "api"),
                     row("VR-003", ["AC-004"], "integration"),
                     row("VR-004", [], "static", status="retired: the build gate of each subtask runs it")],
            "internal": [{"criterion": "AC-004", "why": "a storage detail no user sees"}],
            "boundaries": []}
    return {**base, **extra}


def doc_with(item_id, state="settled_by_mark", by="mark"):
    item = {"id": item_id, "kind": "confirm", "state": state, "title": "t"}
    if state.startswith("settled"):
        item["settled"] = {"by": by, "round": 1, "signal": "accept"}
    return {"schema": "afkv2.page/2", "notes": [], "rounds": [{"n": 1, "items": [item]}]}


def write(repo, payload, doc=None):
    return vf.write_verification(repo / "docs" / TICKET, payload, doc or doc_with("c-none"), repo_root=repo,
                                 target="main")


def refused(code, repo, payload, doc=None):
    with pytest.raises(Refusal) as caught:
        write(repo, payload, doc)
    assert caught.value.code == code, caught.value.reason
    return caught.value


# --- write and read_rows ---------------------------------------------------------------------------------------

def test_write_then_read_rows_round_trips_every_field(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    answer = write(repo, plan())
    path = Path(answer["verification"])
    assert path == repo / "docs" / TICKET / "VERIFICATION.md"
    text = path.read_text(encoding="utf-8")
    assert "Owner" not in text
    assert "> App: config" in text
    rows = vf.read_rows(path)
    assert [r["id"] for r in rows] == ["VR-001", "VR-002", "VR-003", "VR-004"]
    first = rows[0]
    assert first["criteria"] == ["AC-001"] and first["level"] == "ui-e2e" and first["tier"] == "high"
    assert first["given"] == "an order of 2 lines" and first["then"] == "the order shows its total, 12.50"
    assert first["data"] == "seed orders | 2 lines" and first["environment"] == "the live build"
    assert first["status"] == "active" and first["story"] == "1"
    assert rows[2]["tier"] == "low" and rows[3]["criteria"] == []
    assert set(first) == {"id", "criteria", "story", "given", "when", "then", "level", "tier", "data",
                          "environment", "status"}


def test_write_sets_the_index_row(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    write(repo, plan())
    spec = repo / "docs" / TICKET
    assert "| Verification plan | VERIFICATION.md | draft |" in (spec / "INDEX.md").read_text(encoding="utf-8")


def test_read_rows_reads_columns_by_header_name(tmp_path):
    path = tmp_path / "VERIFICATION.md"
    path.write_text("# Verification plan\n\n## Plan rows\n\n"
                    "| Level | Id | Tier | Criteria | Story | Given | When | Then | Data | Environment | Status | Later |\n"
                    "|---|---|---|---|---|---|---|---|---|---|---|---|\n"
                    "| api | VR-009 | high | AC-002, AC-005 | — | g | w | t \\| more | — | env | retired: gone | x |\n",
                    encoding="utf-8")
    [only] = vf.read_rows(path)
    assert only["id"] == "VR-009" and only["level"] == "api" and only["criteria"] == ["AC-002", "AC-005"]
    assert only["then"] == "t | more" and only["story"] is None and only["data"] is None
    assert only["status"] == "retired: gone"


def test_read_rows_refuses_a_file_without_a_needed_column(tmp_path):
    path = tmp_path / "VERIFICATION.md"
    path.write_text("## Plan rows\n\n| Id | Level |\n|---|---|\n| VR-001 | api |\n", encoding="utf-8")
    with pytest.raises(Refusal) as caught:
        vf.read_rows(path)
    assert caught.value.code == "bad-verification"


def test_a_second_write_keeps_each_old_id(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    write(repo, plan())
    rows = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "api")]
    refused("row-dropped", repo, plan(rows=rows))
    rows += [row("VR-003", ["AC-004"], "unit", status="retired: the store keeps no total"),
             row("VR-004", [], "static", status="retired: no lint rule")]
    write(repo, plan(rows=rows))
    assert [r["status"] for r in vf.read_rows(repo / "docs" / TICKET / "VERIFICATION.md")][2].startswith("retired:")


# --- the row rules -----------------------------------------------------------------------------------------------

def test_each_user_visible_criterion_needs_an_active_high_row(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "integration")]
    reason = refused("ac-no-high-row", repo, plan(rows=rows)).reason
    assert "AC-002" in reason and "AC-001" not in reason
    retired = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "api", status="retired: dropped")]
    assert "AC-002" in refused("ac-no-high-row", repo, plan(rows=retired)).reason


def test_a_criterion_with_no_user_visible_outcome_needs_no_high_row(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "api")]
    write(repo, plan(rows=rows))
    refused("ac-no-high-row", repo, plan(rows=rows, internal=[]))


def test_a_retired_criterion_needs_no_row_and_takes_no_active_row(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001", "AC-003"], "ui-e2e"), row("VR-002", ["AC-002"], "api")]
    assert "AC-003" in refused("criterion-retired", repo, plan(rows=rows)).reason


def test_an_unknown_criterion_refuses(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001", "AC-099"], "ui-e2e"), row("VR-002", ["AC-002"], "api")]
    assert "AC-099" in refused("criterion-unknown", repo, plan(rows=rows)).reason
    refused("criterion-unknown", repo, plan(internal=[{"criterion": "AC-098", "why": "x"}]))


@pytest.mark.parametrize("bad, code", [
    ({"id": "VR-1"}, "bad-row"),
    ({"level": "smoke"}, "bad-row"),
    ({"tier": "low"}, "tier-mismatch"),
    ({"then": " "}, "bad-row"),
    ({"criteria": []}, "bad-row"),
    ({"status": "parked"}, "bad-row"),
    ({"status": "lower: ui-e2e to api"}, "bad-row"),
    ({"status": "lower: api to ui-e2e · c-low"}, "bad-row"),
])
def test_a_bad_row_refuses(repo, bad, code):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [{**row("VR-001", ["AC-001"], "ui-e2e"), **bad}, row("VR-002", ["AC-002"], "api")]
    refused(code, repo, plan(rows=rows))


def test_a_reused_id_refuses(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-001", ["AC-002"], "api")]
    refused("bad-row", repo, plan(rows=rows))


def test_a_lower_level_needs_the_developers_mark(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "api", status="lower: ui-e2e to api · c-low"), row("VR-002", ["AC-002"], "api")]
    refused("lower-level-unmarked", repo, plan(rows=rows), doc_with("c-low", state="open"))
    refused("lower-level-unmarked", repo, plan(rows=rows), doc_with("c-other"))
    write(repo, plan(rows=rows), doc_with("c-low"))
    stored = vf.read_rows(repo / "docs" / TICKET / "VERIFICATION.md")[0]
    assert stored["status"] == "lower: ui-e2e to api · c-low" and stored["level"] == "api"


@pytest.mark.parametrize("change", [
    {"then": "the order shows no total"}, {"given": "an empty order"}, {"when": "the user sorts the list"},
    {"criteria": ["AC-001", "AC-002"]}, {"status": "lower: ui-e2e to api · c-second"},
    {"level": "integration", "status": "lower: ui-e2e to integration · c-low"}, {"id": "VR-009"}])
def test_a_changed_lower_row_needs_a_new_mark(repo, change):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    lower = row("VR-001", ["AC-001"], "api", status="lower: ui-e2e to api · c-low")
    other = row("VR-002", ["AC-002"], "api")
    write(repo, plan(rows=[lower, other]), doc_with("c-low"))
    path = repo / "docs" / TICKET / "VERIFICATION.md"
    before = path.read_bytes()
    refused("lower-level-unmarked", repo, plan(rows=[{**lower, **change}, other]), doc_with("c-new"))
    assert path.read_bytes() == before


def test_an_active_row_of_the_file_gives_no_accept_to_a_lower_one(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "api"), row("VR-002", ["AC-002"], "api")]
    write(repo, plan(rows=rows))
    rows[0]["status"] = "lower: ui-e2e to api · c-low"
    refused("lower-level-unmarked", repo, plan(rows=rows), doc_with("c-new"))


def test_an_accepted_row_with_a_pipe_and_a_line_break_keeps_its_accept(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "api", status="lower: ui-e2e to api · c-low", then="shows a | b,\n and  c"),
            row("VR-002", ["AC-002"], "api")]
    write(repo, plan(rows=rows), doc_with("c-low"))
    write(repo, plan(rows=rows), doc_with("c-new"))
    write(repo, plan(rows=vf.read_rows(repo / "docs" / TICKET / "VERIFICATION.md")), doc_with("c-new"))


def test_a_lower_level_below_high_still_covers_its_criterion(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "integration", status="lower: ui-e2e to integration · c-low"),
            row("VR-002", ["AC-002"], "api")]
    write(repo, plan(rows=rows), doc_with("c-low"))


# --- the boundaries (contract level) -----------------------------------------------------------------------------

def test_a_boundary_with_a_contract_test_needs_an_active_contract_row(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    boundary = {"boundary": "orders API to the portal", "contract": True, "rows": ["VR-002"], "ticket": None}
    refused("boundary-uncovered", repo, plan(boundaries=[boundary]))
    rows = [*plan()["rows"], row("VR-005", ["AC-002"], "contract")]
    write(repo, plan(rows=rows, boundaries=[{**boundary, "rows": ["VR-005"]}]))


def test_a_boundary_with_no_contract_test_needs_a_ticket_and_the_api_floor(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    boundary = {"boundary": "orders API to the portal", "contract": False, "rows": ["VR-002"],
                "ticket": "set up a contract test between the orders API and the portal"}
    write(repo, plan(boundaries=[boundary]))
    text = (repo / "docs" / TICKET / "VERIFICATION.md").read_text(encoding="utf-8")
    assert "set up a contract test between the orders API and the portal" in text
    refused("boundary-uncovered", repo, plan(boundaries=[{**boundary, "ticket": None}]))
    refused("boundary-uncovered", repo, plan(boundaries=[{**boundary, "rows": ["VR-003"]}]))
    refused("boundary-uncovered", repo, plan(boundaries=[{**boundary, "rows": ["VR-077"]}]))


# --- the live build (SDD §6 I-13) --------------------------------------------------------------------------------

def test_no_live_block_refuses_live_unproven(repo):
    assert "live" in refused("live-unproven", repo, plan()).reason


def test_a_block_proven_before_the_feature_refuses(repo):
    set_live(repo, repo.old_head)
    refused("live-unproven", repo, plan())


def test_a_block_proven_at_an_earlier_commit_of_the_feature_passes(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    commit(repo, "later.txt")
    answer = write(repo, plan())
    assert "> App: config" in Path(answer["verification"]).read_text(encoding="utf-8")


def test_a_block_proven_at_a_commit_outside_the_branch_refuses(repo):
    set_live(repo, "0" * 40)
    refused("live-unproven", repo, plan())


def test_app_none_needs_the_developers_mark(repo):
    payload = plan(app={"none": "c-none"})
    refused("live-unproven", repo, payload, doc_with("c-none", state="open"))
    refused("live-unproven", repo, payload, doc_with("c-none", state="settled_by_note", by="note"))
    answer = write(repo, payload, doc_with("c-none"))
    assert "> App: none · c-none" in Path(answer["verification"]).read_text(encoding="utf-8")


def test_a_later_session_keeps_an_accepted_app_none(repo):
    write(repo, plan(app={"none": "c-none"}), doc_with("c-none"))
    answer = write(repo, plan(app={"none": "c-none"}), doc_with("c-new"))
    assert "> App: none · c-none" in Path(answer["verification"]).read_text(encoding="utf-8")
    refused("live-unproven", repo, plan(app={"none": "c-other"}), doc_with("c-new"))


def test_a_bad_app_value_refuses(repo):
    refused("bad-payload", repo, plan(app="maybe"))


# --- start and sync ----------------------------------------------------------------------------------------------

def test_start_names_the_writer_of_a_missing_sdd(repo, monkeypatch):
    (repo / "docs" / TICKET / "SDD.md").unlink()
    monkeypatch.chdir(repo)
    with pytest.raises(Refusal) as caught:
        vf.start(["--ticket", TICKET])
    assert caught.value.code == "missing-input" and caught.value.extra["writer"] == "/afkv2:propose-solution"


def test_start_answers_the_session_paths_and_the_live_state(repo, monkeypatch):
    monkeypatch.chdir(repo)
    answer = vf.start(["--ticket", TICKET])
    spec = (repo / "docs" / TICKET).resolve()
    assert Path(answer["verification"]) == spec / "VERIFICATION.md" and answer["verification_exists"] is False
    assert Path(answer["doc"]).parent == spec / "pages"
    assert Path(answer["doc"]).name == f"propose-verification-{answer['session']}.json"
    assert answer["resume"] is False and answer["live"] == {"block": False, "proven_here": False}
    assert "## Verification plan" in (spec / "GRILL-LOG.md").read_text(encoding="utf-8")
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    assert vf.start(["--ticket", TICKET, "--target", "main"])["live"] == {"block": True, "proven_here": True}
    set_live(repo, repo.old_head)
    assert vf.start(["--ticket", TICKET, "--target", "main"])["live"] == {"block": True, "proven_here": False}


def test_start_resumes_an_open_session_and_not_a_written_one(repo, monkeypatch):
    monkeypatch.chdir(repo)
    first = vf.start(["--ticket", TICKET])
    Path(first["doc"]).write_text(json.dumps(doc_with("c-1")), encoding="utf-8")
    again = vf.start(["--ticket", TICKET])
    assert again["resume"] is True and again["session"] == first["session"]
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    vf.write_verification(repo / "docs" / TICKET, plan(), doc_with("c-1"), repo_root=repo, target="main",
                          session=first["session"])
    assert vf.start(["--ticket", TICKET])["resume"] is False


def test_sync_copies_each_new_note_once(repo, monkeypatch):
    monkeypatch.chdir(repo)
    answer = vf.start(["--ticket", TICKET])
    doc = doc_with("c-1")
    doc["notes"] = [{"id": "N-1-c-1-1", "round": 1, "target": "c-1", "item": "c-1", "text": "use 2 orders",
                     "deleted": False}]
    Path(answer["doc"]).write_text(json.dumps(doc), encoding="utf-8")
    log = Path(answer["log"])
    assert vf.sync(["--doc", answer["doc"], "--log", str(log)])["notes"] == 1
    assert vf.sync(["--doc", answer["doc"], "--log", str(log)])["notes"] == 0
    assert '- Note: N-1-c-1-1 · R1 · on c-1: "use 2 orders"' in log.read_text(encoding="utf-8")


# --- the command line ----------------------------------------------------------------------------------------------

def test_the_write_command_answers_one_json_object(repo, tmp_path):
    payload_file, doc_file = tmp_path / "plan.json", tmp_path / "doc.json"
    payload_file.write_text(json.dumps(plan()), encoding="utf-8")
    doc_file.write_text(json.dumps(doc_with("c-1")), encoding="utf-8")
    argv = [sys.executable, str(SCRIPT), "write", "--spec-dir", str(repo / "docs" / TICKET), "--plan",
            str(payload_file), "--doc", str(doc_file), "--target", "main"]
    done = subprocess.run(argv, cwd=repo, capture_output=True, text=True)
    assert done.returncode == 1 and json.loads(done.stdout)["error"]["code"] == "live-unproven"
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    done = subprocess.run(argv, cwd=repo, capture_output=True, text=True)
    assert done.returncode == 0, done.stdout
    answer = json.loads(done.stdout)
    assert answer["ok"] is True and answer["rows"] == 4


def test_a_later_session_keeps_an_accepted_lower_level_through_the_command(repo, tmp_path):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    spec = repo / "docs" / TICKET

    def run(rows, card):
        payload_file, doc_file = tmp_path / "plan.json", tmp_path / "doc.json"
        payload_file.write_text(json.dumps(plan(rows=rows)), encoding="utf-8")
        doc_file.write_text(json.dumps(doc_with(card)), encoding="utf-8")
        done = subprocess.run([sys.executable, str(SCRIPT), "write", "--spec-dir", str(spec), "--plan", str(payload_file),
                               "--doc", str(doc_file), "--target", "main"], cwd=repo, capture_output=True, text=True,
                              encoding="utf-8", stdin=subprocess.DEVNULL)
        return json.loads(done.stdout)

    rows = [row("VR-001", ["AC-001"], "api", status="lower: ui-e2e to api · c-low"), row("VR-002", ["AC-002"], "api")]
    assert run(rows, "c-low")["ok"] is True
    before = vf.read_rows(spec / "VERIFICATION.md")[0]
    answer = run([*rows, row("VR-003", ["AC-002"], "ui-e2e")], "c-new")
    assert answer["ok"] is True, answer
    stored = vf.read_rows(spec / "VERIFICATION.md")
    assert [entry["id"] for entry in stored] == ["VR-001", "VR-002", "VR-003"] and stored[0] == before


# --- the page session (SDD §3 row S-13) ------------------------------------------------------------------------------

ROUND = {"banner": {"settled": [], "unlocks": [], "parked": []},
         "items": [{"id": "c-1", "kind": "confirm", "body": {"type": "text", "id": "c-1-body", "props": {"text": "x"}}}]}


@pytest.mark.parametrize("skill, step", [("propose-verification", "Verification plan"), ("small-change", "Small change")])
def test_a_version_2_page_of_each_new_writer_passes_the_engine_check(tmp_path, skill, step):
    sys.path.insert(0, str(PLUGIN / "skills" / "use-lavish" / "scripts"))
    import round_document as rd
    doc_path = tmp_path / f"{skill}-s-1.json"
    session = {"id": "s-1", "skill": rd._skill_of(doc_path, "s-1"), "feature": TICKET, "ticket": TICKET}
    assert session["skill"] == skill
    rd.build_round_document(doc_path, session, ROUND)
    stored = json.loads(doc_path.read_text(encoding="utf-8"))["session"]
    assert (stored["skill"], stored["step"]) == (skill, step)


# --- the verification proposers (SDD §8 row "proposer engine"; design ADR-0008) ---------------------------------------

def test_the_verification_proposers_run_the_engine_with_their_own_adapter(tmp_path):
    from test_proposers import BASE, FakeRunner
    import verification_proposers as vp
    runner = FakeRunner(tmp_path)
    pages = tmp_path / "repo" / "docs" / "pages"
    pages.mkdir(parents=True)
    doc = pages / "propose-verification-s-1.json"
    brief = tmp_path / "brief.md"
    brief.write_text("Draft the verification plan.", encoding="utf-8")
    assert vp.VERBS == vp.engine.VERBS and vp.FAILURES == vp.engine.FAILURES
    assert vp.main(["plan", "--doc", str(doc)], runner=runner)["count"] == 2
    assert (pages / "propose-verification-s-1.proposers.json").is_file()
    answer = vp.main(["start", "--doc", str(doc), "--brief", str(brief), "--base", BASE], runner=runner)
    assert [Path(entry["worktree"]).name for entry in answer["proposers"]] == [
        "verifier-propose-verification-s-1-claude", "verifier-propose-verification-s-1-codex"]
    with pytest.raises(Refusal) as caught:
        vp.main(["start", "--doc", str(doc), "--brief", str(brief), "--base", BASE], runner=runner)
    assert caught.value.code == "same-tool" and "verification proposers" in caught.value.reason


# --- the skill guide ---------------------------------------------------------------------------------------------------

STEP_BLOCK = re.compile(r"```sh step=([\w-]+)\n(.*?)\n\s*```", re.S)
COMMAND = re.compile(r'"<this skill\'s folder>/((?:\.\./)*[\w/.-]+\.py)" ([\w-]+)')


def test_the_guide_names_the_skill_and_only_real_commands():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    assert text.startswith("---\nname: propose-verification\n")
    steps = dict(STEP_BLOCK.findall(text))
    for name in ("start", "proposers-plan", "proposers-start", "proposers-wait", "proposers-critique",
                 "proposers-cleanup", "live-check", "live-prove", "build", "present", "wait", "ingest",
                 "apply-readings", "sync", "write", "end"):
        assert name in steps, name
    for name, command in steps.items():
        found = COMMAND.search(command)
        assert found, f"{name}: {command}"
        script = (SKILL_DIR / found.group(1)).resolve()
        assert script.is_file(), f"{name}: {script}"
        if script.name == "verification_proposers.py":
            import verification_proposers as vp
            assert found.group(2) in vp.VERBS, name
        else:
            assert f'"{found.group(2)}"' in script.read_text(encoding="utf-8"), f"{name}: {found.group(2)}"
    for link in re.findall(r"\]\(([^)#]+)", text):
        assert (SKILL_DIR / link).resolve().is_file(), link


def test_the_guide_records_an_accept_given_in_chat():
    text = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    step = text.split("8. **Read the answer.**")[1].split("9. **Save the state.**")[0]
    chat = next(part for part in step.split("\n\n") if "in chat" in part)
    for part in ("--no-show", "<card id> accept", "<card id> sign", "[round R-<n>]", "`raw_file`", "`ingest`"):
        assert part in chat, part


# --- review round 1 ------------------------------------------------------------------------------------------------

def test_only_an_accept_mark_settles_a_lower_level_or_no_app(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "api", status="lower: ui-e2e to api · c-low"), row("VR-002", ["AC-002"], "api")]
    picked = doc_with("c-low")
    picked["rounds"][0]["items"][0]["settled"]["signal"] = "a"
    refused("lower-level-unmarked", repo, plan(rows=rows), picked)
    picked["rounds"][0]["items"][0]["id"] = "c-none"
    refused("live-unproven", repo, plan(app={"none": "c-none"}), picked)


def test_a_marked_lower_row_at_the_api_level_is_a_boundary_floor(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "api", status="lower: ui-e2e to api · c-low")]
    boundary = {"boundary": "orders API to the portal", "contract": False, "rows": ["VR-002"], "ticket": "a contract test"}
    write(repo, plan(rows=rows, boundaries=[boundary]), doc_with("c-low"))


def test_a_retired_row_covers_no_boundary(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [*plan()["rows"], row("VR-005", ["AC-002"], "contract", status="retired: moved"),
            row("VR-006", ["AC-002"], "api", status="retired: moved")]
    contract = {"boundary": "orders API to the portal", "contract": True, "rows": ["VR-005"], "ticket": None}
    refused("boundary-uncovered", repo, plan(rows=rows, boundaries=[contract]))
    floor = {**contract, "contract": False, "rows": ["VR-006"], "ticket": "a contract test"}
    refused("boundary-uncovered", repo, plan(rows=rows, boundaries=[floor]))


def test_a_lower_row_from_a_low_level_covers_no_criterion(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "integration", status="lower: contract to integration · c-low"),
            row("VR-002", ["AC-002"], "api")]
    refused("ac-no-high-row", repo, plan(rows=rows), doc_with("c-low"))


def test_a_lower_row_holds_its_to_level():
    with pytest.raises(Refusal) as caught:
        vf._check_row(row("VR-001", ["AC-001"], "ui-e2e", status="lower: acceptance to api · c-low"), doc_with("c-low"), {})
    assert caught.value.code == "bad-row"


def test_a_retired_row_may_name_a_retired_criterion(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [*plan()["rows"], row("VR-005", ["AC-003"], "integration", status="retired: merged into AC-001")]
    write(repo, plan(rows=rows))


def test_a_refusal_writes_no_file(repo):
    refused("live-unproven", repo, plan())
    assert not (repo / "docs" / TICKET / "VERIFICATION.md").exists()


@pytest.mark.parametrize("extra", [{"internal": [{"criterion": ["AC-004"], "why": "x"}]},
                                   {"boundaries": [{"boundary": "b", "contract": True, "rows": [["VR-002"]],
                                                    "ticket": None}]}])
def test_a_wrong_type_refuses_bad_payload(repo, extra):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    refused("bad-payload", repo, plan(**extra))


def test_a_story_number_is_text(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "ui-e2e", story=1), row("VR-002", ["AC-002"], "api")]
    write(repo, plan(rows=rows))
    assert vf.read_rows(repo / "docs" / TICKET / "VERIFICATION.md")[0]["story"] == "1"


def test_a_block_proven_at_the_branch_point_passes_once_the_feature_wrote_it(repo):
    config = (repo / ".afkv2" / "config.json").read_text(encoding="utf-8")
    git(repo, "checkout", "-q", "-b", "feat/fresh", "main")
    (repo / ".afkv2").mkdir(exist_ok=True)
    (repo / ".afkv2" / "config.json").write_text(config, encoding="utf-8")
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    assert vf.live_state(repo, "main") == {"block": True, "proven_here": True}
    git(repo, "add", ".afkv2/config.json")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "live block")
    assert vf.live_state(repo, "main") == {"block": True, "proven_here": True}
    git(repo, "checkout", "-q", "main")
    git(repo, "merge", "-q", "--ff-only", "feat/fresh")
    git(repo, "checkout", "-q", "-b", "feat/next")
    assert vf.live_state(repo, "main")["proven_here"] is False


def test_a_block_proven_at_the_branch_point_counts_in_a_config_that_git_ignores(repo):
    git(repo, "checkout", "-q", "main")
    commit(repo, ".gitignore", "/.afkv2/\n")
    git(repo, "checkout", "-q", "-b", "feat/fresh")
    (repo / ".afkv2").mkdir(exist_ok=True)
    (repo / ".afkv2" / "config.json").write_text(json.dumps({"spec_folder": "docs"}), encoding="utf-8")
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    commit(repo, "first-of-the-feature.txt")
    assert vf.live_state(repo, "main") == {"block": True, "proven_here": True}
    set_live(repo, repo.old_head)
    assert vf.live_state(repo, "main")["proven_here"] is False


def test_start_resumes_a_session_that_stopped_in_the_proposers(repo, monkeypatch):
    monkeypatch.chdir(repo)
    first = vf.start(["--ticket", TICKET])
    Path(first["doc"]).with_suffix(".proposers.json").write_text("{}", encoding="utf-8")
    again = vf.start(["--ticket", TICKET])
    assert again["resume"] is True and again["session"] == first["session"]


def test_read_verification_reads_every_section(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    boundary = {"boundary": "orders API to the portal", "contract": False, "rows": ["VR-002"], "ticket": "a contract test"}
    write(repo, plan(boundaries=[boundary]))
    read = vf.read_verification(repo / "docs" / TICKET / "VERIFICATION.md")
    assert [entry["id"] for entry in read["rows"]] == ["VR-001", "VR-002", "VR-003", "VR-004"]
    assert read["internal"] == [{"criterion": "AC-004", "why": "a storage detail no user sees"}]
    assert read["boundaries"] == [{**boundary}]
    assert read["app"].startswith("config · proven at ")


# --- review round 2 ------------------------------------------------------------------------------------------------

def test_a_branch_point_proof_still_counts_after_the_target_is_merged_in(repo):
    config = (repo / ".afkv2" / "config.json").read_text(encoding="utf-8")
    git(repo, "checkout", "-q", "-b", "feat/fresh", "main")
    (repo / ".afkv2").mkdir(exist_ok=True)
    (repo / ".afkv2" / "config.json").write_text(config, encoding="utf-8")
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    git(repo, "add", ".afkv2/config.json")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "live block")
    git(repo, "checkout", "-q", "main")
    commit(repo, "later-on-main.txt")
    git(repo, "checkout", "-q", "feat/fresh")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "merge", "-q", "--no-edit", "main")
    assert vf.live_state(repo, "main") == {"block": True, "proven_here": True}


def test_an_index_with_no_table_refuses_before_any_write(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    (repo / "docs" / TICKET / "INDEX.md").write_text("# PROJ-7\n", encoding="utf-8")
    refused("bad-index", repo, plan())
    assert not (repo / "docs" / TICKET / "VERIFICATION.md").exists()


def test_the_write_command_takes_the_session_from_the_page(repo, tmp_path, monkeypatch):
    monkeypatch.chdir(repo)
    started = vf.start(["--ticket", TICKET])
    doc = {**doc_with("c-1"), "session": {"id": started["session"]}}
    Path(started["doc"]).write_text(json.dumps(doc), encoding="utf-8")
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    payload_file = tmp_path / "plan.json"
    payload_file.write_text(json.dumps(plan()), encoding="utf-8")
    vf.write(["--spec-dir", str(repo / "docs" / TICKET), "--plan", str(payload_file), "--doc", started["doc"],
              "--target", "main"])
    log = (repo / "docs" / TICKET / "GRILL-LOG.md").read_text(encoding="utf-8")
    assert f"· session {started['session']}" in log
    assert vf.start(["--ticket", TICKET])["resume"] is False


def test_an_unknown_target_refuses_no_target(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    with pytest.raises(Refusal) as caught:
        vf.write_verification(repo / "docs" / TICKET, plan(), doc_with("c-1"), repo_root=repo, target="nosuch")
    assert caught.value.code == "no-target"


def test_a_file_that_is_not_utf8_refuses_unreadable(tmp_path):
    path = tmp_path / "VERIFICATION.md"
    path.write_bytes(b"\xff\xfe\x00bad")
    with pytest.raises(Refusal) as caught:
        vf.read_rows(path)
    assert caught.value.code == "unreadable"


def test_the_written_file_has_the_fixed_header_and_app_line(repo):
    proven = git(repo, "rev-parse", "HEAD")
    set_live(repo, proven)
    text = Path(write(repo, plan())["verification"]).read_text(encoding="utf-8")
    assert "| Id | Criteria | Story | Given | When | Then | Level | Tier | Data | Environment | Status |" in text
    assert f"> App: config · proven at {proven} on 2026-11-11" in text


# --- the plan levels: unit tests come with test-first work, static checks with the build gate ---------------------

EXAMPLES = """
## Worked examples

### WE-01 — frequent: an order of 2 lines

### WE-02 — edge: an empty order

### WE-03 — retired: merged into WE-01
"""


def algorithm(**extra):
    base = {"name": "Order total rounding", "design": "SDD section 5", "why": "a wrong cent loses money",
            "reference": "3 orders with known totals", "generated": "random line lists of 0 to 50 lines",
            "invariants": "the total is the sum of the lines, in cents", "rows": ["VR-003"]}
    return {**base, **extra}


def with_examples(repo):
    prd = repo / "docs" / TICKET / "PRD.md"
    prd.write_text(prd.read_text(encoding="utf-8") + EXAMPLES, encoding="utf-8")


@pytest.mark.parametrize("level, status", [("unit", "active"), ("static", "active"),
                                           ("unit", "lower: integration to unit · c-low")])
def test_a_live_row_below_the_plan_levels_refuses_level_not_planned(repo, level, status):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [*plan()["rows"][:2], row("VR-003", ["AC-004"], level, status=status)]
    assert "retire" in refused("level-not-planned", repo, plan(rows=rows), doc_with("c-low")).reason


def test_a_retired_unit_or_static_row_keeps_its_id(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [*plan()["rows"], row("VR-005", ["AC-004"], "unit", status="retired: unit tests come with test-first work")]
    write(repo, plan(rows=rows))
    assert vf.PLAN_LEVELS == ("integration", "contract", "api", "ui-e2e", "acceptance")


def test_a_unit_row_is_planned_only_for_a_critical_algorithm(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [*plan()["rows"], row("VR-005", ["AC-004"], "unit")]
    refused("level-not-planned", repo, plan(rows=rows))
    write(repo, plan(rows=rows, algorithms=[algorithm(rows=["VR-005"])]))
    static = [*plan()["rows"], row("VR-005", [], "static")]
    refused("level-not-planned", repo, plan(rows=static, algorithms=[algorithm(rows=["VR-005"])]))


# --- the worked examples of the PRD ----------------------------------------------------------------------------

def test_each_active_worked_example_maps_to_a_live_row_or_a_named_gap(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    with_examples(repo)
    assert "WE-01" in refused("example-uncovered", repo, plan()).reason
    one = [{"example": "WE-01", "rows": ["VR-001"]}]
    assert "WE-02" in refused("example-uncovered", repo, plan(examples=one)).reason
    gap = {"example": "WE-02", "gap": "an empty order cannot be saved", "alternative": "VR-002 proves the refusal"}
    write(repo, plan(examples=[*one, gap]))
    read = vf.read_verification(repo / "docs" / TICKET / "VERIFICATION.md")
    assert read["examples"] == [{"example": "WE-01", "rows": ["VR-001"], "gap": None, "alternative": None},
                                {"example": "WE-02", "rows": [], "gap": gap["gap"], "alternative": gap["alternative"]}]


@pytest.mark.parametrize("entry, code", [
    ({"example": "WE-09", "rows": ["VR-001"]}, "example-unknown"),
    ({"example": "WE-02", "rows": ["VR-004"]}, "example-uncovered"),
    ({"example": "WE-02", "rows": ["VR-099"]}, "example-uncovered"),
    ({"example": "WE-02", "gap": "no way to test it"}, "bad-payload"),
    ({"example": "WE-02", "rows": ["VR-001"], "gap": "x", "alternative": "y"}, "bad-payload"),
])
def test_a_bad_example_entry_refuses(repo, entry, code):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    with_examples(repo)
    refused(code, repo, plan(examples=[{"example": "WE-01", "rows": ["VR-001"]}, entry]))


def test_a_prd_with_no_worked_examples_needs_no_example_entry(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    write(repo, plan())


# --- the critical algorithms ----------------------------------------------------------------------------------

def test_each_critical_algorithm_needs_a_live_row_and_its_strategy(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    refused("algorithm-uncovered", repo, plan(algorithms=[algorithm(rows=["VR-004"])]))
    refused("algorithm-uncovered", repo, plan(algorithms=[algorithm(rows=[])]))
    refused("bad-payload", repo, plan(algorithms=[algorithm(invariants=" ")]))
    refused("bad-payload", repo, plan(algorithms=[{**algorithm(), "owner": "x"}]))
    write(repo, plan(algorithms=[algorithm(generated=None)]))
    read = vf.read_verification(repo / "docs" / TICKET / "VERIFICATION.md")
    assert read["algorithms"] == [algorithm(generated=None)]


# --- the coverage proof ---------------------------------------------------------------------------------------

def test_the_written_file_proves_the_coverage_of_each_criterion_and_example(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    with_examples(repo)
    examples = [{"example": "WE-01", "rows": ["VR-001", "VR-002"]},
                {"example": "WE-02", "gap": "an empty order cannot be saved", "alternative": "VR-002"}]
    write(repo, plan(examples=examples))
    text = (repo / "docs" / TICKET / "VERIFICATION.md").read_text(encoding="utf-8")
    assert "> Coverage: 2 of 2 user-visible criteria have a live high-level row; 1 has no user-visible outcome; " \
           "1 of 2 worked examples has rows, 1 is a named gap" in text
    assert "| AC-001 | VR-001 | ui-e2e | covered |" in text
    assert "| AC-004 | VR-003 | integration | no user-visible outcome: a storage detail no user sees |" in text
    assert "AC-003" not in text.split("## Coverage", 1)[1].split("## ", 1)[0]


def test_coverage_answers_the_walk_and_each_gap_without_refusing(repo):
    with_examples(repo)
    rows = [row("VR-001", ["AC-001"], "ui-e2e"), row("VR-002", ["AC-002"], "integration")]
    answer = vf.coverage(repo / "docs" / TICKET, plan(rows=rows, examples=[{"example": "WE-01", "rows": ["VR-001"]}]))
    by_id = {entry["criterion"]: entry for entry in answer["criteria"]}
    assert by_id["AC-001"]["state"] == "covered" and by_id["AC-001"]["rows"][0]["id"] == "VR-001"
    assert by_id["AC-001"]["text"] == "The list page → shows each order with its total."
    assert by_id["AC-002"]["state"] == "gap" and by_id["AC-004"]["state"] == "internal"
    assert "AC-003" not in by_id
    assert [entry["example"] for entry in answer["examples"]] == ["WE-01", "WE-02"]
    assert answer["examples"][1]["state"] == "gap"
    assert answer["gaps"] == ["AC-002", "WE-02"]


# --- the sign-off of each section -----------------------------------------------------------------------------

def signoff_doc(*cards):
    items = [{"id": "c-none", "kind": "confirm", "state": "settled_by_mark", "title": "t",
              "settled": {"by": "mark", "round": 1, "signal": "accept"}}]
    for card_id, signed, carries in cards:
        item = {"id": card_id, "kind": "signoff", "state": "settled_by_mark" if signed else "open", "title": "t",
                "carries": carries}
        if signed:
            item["settled"] = {"by": "mark", "round": 1, "signal": "sign"}
        items.append(item)
    return {"schema": "afkv2.page/2", "notes": [], "rounds": [{"n": 1, "items": items}]}


def test_each_section_card_needs_the_developers_sign_mark(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    assert "s-story-1" in refused("section-unsigned", repo, plan(), signoff_doc(("s-story-1", False, []))).reason
    write(repo, plan(), signoff_doc(("s-story-1", False, []), ("s-story-1b", True, ["s-story-1"])))


def test_the_round_walks_the_whole_plan_and_asks_a_sign_per_section():
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    walk = skill.split("4. **Work one round.**", 1)[1].split("5. **Prove the live build.**", 1)[0]
    assert "verification_files.py\" coverage --spec-dir" in walk
    for card in ("| Coverage proof | `info` |", "| 1 per story | `signoff` |", "| Critical algorithms | `signoff` |"):
        assert card in walk, card
    assert "settles only by the developer's `sign` mark" in walk
    levels = (SKILL_DIR / "LEVELS.md").read_text(encoding="utf-8")
    assert "Never plan a `static` row" in levels and "Plan a `unit` row only for a critical algorithm" in levels


def test_a_plan_starts_from_what_the_change_affects():
    skill = (SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
    draft = (SKILL_DIR / "DRAFT.md").read_text(encoding="utf-8")
    assert skill.index("| What the change affects | `signoff` |") < skill.index("| 1 per story | `signoff` |")
    assert 'each existing aspect of the product that the change affects, by [DRAFT.md](DRAFT.md) "What the change affects"' in skill
    assert draft.index("## What the change affects") < draft.index("## The draft")
    critique = draft.split("## The critique", 1)[1].split("## The reconcile", 1)[0]
    assert "an existing aspect that the change affects and the plan misses" in critique
    assert "start with an item halfway" in critique


def test_the_judge_holds_an_acceptance_test_to_the_start_and_the_sign_in_of_its_row():
    prompt = (SKILL_DIR.parents[1] / "scripts" / "other_provider.py").read_text(encoding="utf-8")
    assert "the test prepares only what the `given` of the row says" in prompt


def test_the_coverage_proof_names_a_criterion_proven_only_at_an_accepted_lower_level(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    rows = [row("VR-001", ["AC-001"], "integration", status="lower: ui-e2e to integration · c-low"),
            row("VR-002", ["AC-002"], "api")]
    write(repo, plan(rows=rows), doc_with("c-low"))
    text = (repo / "docs" / TICKET / "VERIFICATION.md").read_text(encoding="utf-8")
    assert "| AC-001 | VR-001 | integration | accepted lower level: lower: ui-e2e to integration · c-low |" in text
    assert "| AC-002 | VR-002 | api | covered |" in text


def test_the_written_file_switches_the_proofs_rule_on(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    write(repo, plan())
    head = (repo / "docs" / TICKET / "VERIFICATION.md").read_text(encoding="utf-8").split("## ", 1)[0]
    assert "\n> Proofs: 1\n" in head


# --- an integration that sees a change gets a live run of its own flow (core/INTEGRATIONS.md)

SDD_INTEGRATIONS = """# SDD

## §14 L9 — Implementation Seams & Change Impact

**Integrations.**

| Consumer | Uses | Found by | Assumes | Change it sees | Keep smooth |
|----------|------|----------|---------|----------------|-------------|
| billing module | the order move path | search of the path | success means closed | a move can close 1 step of 3 | it reads the state |
| report module | the order event | search of the event | 1 event per order | none | unchanged |

## §15 Requirements Trace
"""


def test_an_affected_integration_needs_a_boundary_with_a_live_high_level_row(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    (repo / "docs" / TICKET / "SDD.md").write_text(SDD_INTEGRATIONS, encoding="utf-8")
    caught = refused("integration-uncovered", repo, plan())
    assert "billing module" in caught.reason and "report module" not in caught.reason
    contract = {"boundary": "orders API to the billing module", "contract": True, "rows": ["VR-005"], "ticket": None}
    rows = [*plan()["rows"], row("VR-005", ["AC-002"], "contract")]
    refused("integration-uncovered", repo, plan(rows=rows, boundaries=[contract]))
    retired = [*rows, row("VR-006", ["AC-002"], "api", status="retired: static")]
    refused("integration-uncovered", repo, plan(rows=retired, boundaries=[{**contract, "rows": ["VR-005", "VR-006"]}]))
    other_caller = [*rows, row("VR-006", ["AC-002"], "api")]
    refused("integration-uncovered", repo, plan(rows=other_caller, boundaries=[{**contract, "rows": ["VR-005", "VR-006"]}]))
    live = [*rows, row("VR-006", ["AC-002"], "api", when="the billing module moves the order, as it does in its batch")]
    write(repo, plan(rows=live, boundaries=[{**contract, "rows": ["VR-005", "VR-006"]}]))


def test_a_long_consumer_cell_is_named_by_the_text_before_its_colon(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    long_cell = "billing module: the batch closer (12002), the nightly retry and the month-end report"
    (repo / "docs" / TICKET / "SDD.md").write_text(SDD_INTEGRATIONS.replace("| billing module |", f"| {long_cell} |"),
                                                   encoding="utf-8")
    contract = {"boundary": "orders API to the billing module", "contract": True, "rows": ["VR-005", "VR-006"],
                "ticket": None}
    rows = [*plan()["rows"], row("VR-005", ["AC-002"], "contract"),
            row("VR-006", ["AC-002"], "api", when="the billing module moves the order, as it does in its batch")]
    write(repo, plan(rows=rows, boundaries=[contract]))


def test_an_sdd_with_no_integrations_line_adds_no_check(repo):
    set_live(repo, git(repo, "rev-parse", "HEAD"))
    write(repo, plan())
