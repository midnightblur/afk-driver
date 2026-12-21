"""The design files of propose-solution: take-over, note sync, the gate lists and refusals, the ADR Driven by section
(SDD §3 rows S-3, S-4, S-5; §6 I-6, I-8; ADR-0004 and ADR-0007 design; PRD AC-011, AC-031, AC-032, AC-034, AC-035)."""

import json
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2]
sys.path.insert(0, str(PLUGIN / "skills" / "propose-solution" / "scripts"))

import design_files  # noqa: E402
from grill_common import Refusal  # noqa: E402

LOG_HEAD = "# Grill log — PROJ-1\n\n## Requirements grill\n- Policy: x\n\n## Solution design\n- Premise: a → pending\n"
LOG_TAIL = "\n## Other\nkept\n"


def note(note_id, text, round_n=1, target="c-1", deleted=False):
    return {"id": note_id, "round": round_n, "target": target, "item": target, "text": text, "deleted": deleted}


@pytest.fixture
def files(tmp_path):
    log, doc = tmp_path / "GRILL-LOG.md", tmp_path / "pages" / "propose-solution-s-1.json"
    log.write_text(LOG_HEAD + LOG_TAIL, "utf-8")
    doc.parent.mkdir()
    return log, doc


def write_doc(doc, notes):
    doc.write_text(json.dumps({"session": {"id": "s-1"}, "rounds": [], "notes": notes}), "utf-8")


def test_sync_copies_each_new_note_word_for_word_and_skips_a_note_already_there(files):
    log, doc = files
    words = 'Keep the "old" table,\nand drop the cache.'
    write_doc(doc, [note("N-1-c-1-1", words), note("N-1-c-1-2", "gone", deleted=True)])
    assert design_files.sync_notes(doc, log) == {"ok": True, "notes": 1, "rows": 1}
    text = log.read_text("utf-8")
    row = f"- Note: N-1-c-1-1 · R1 · on c-1: {json.dumps(words, ensure_ascii=False)}"
    assert row in text and json.loads(row.split(": ", 2)[2]) == words
    head = LOG_HEAD.split("- Premise")[0]
    assert text.startswith(head) and f"- Premise: a → pending\n{row}\n" in text
    assert text.endswith(LOG_TAIL) and "gone" not in text
    write_doc(doc, [note("N-1-c-1-1", "edited later"), note("N-2-c-2-1", "Second.", 2, "c-2")])
    assert design_files.sync_notes(doc, log) == {"ok": True, "notes": 1, "rows": 2}
    text = log.read_text("utf-8")
    assert row in text and "edited later" not in text and '- Note: N-2-c-2-1 · R2 · on c-2: "Second."' in text


def test_sync_is_a_verb_and_refuses_a_missing_file(files):
    log, doc = files
    write_doc(doc, [])
    assert design_files.main(["sync", "--doc", str(doc), "--log", str(log)])["notes"] == 0
    with pytest.raises(Refusal) as refused:
        design_files.main(["sync", "--doc", str(doc.with_name("none.json")), "--log", str(log)])
    assert refused.value.code == "missing-input"


# Take-over, the gate lists and refusals: through the stated commands of SKILL.md.

from test_propose_solution import World, aspect_card, gate_failures, round_of  # noqa: E402


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


def passed_design(world):
    started = world.run("start", ticket_key="PROJ-1")
    world.walk_to_write(started)
    world.write_design()
    return started, gate_failures(world, started, expect=0)


def test_start_takes_over_the_session_whose_gate_passed(world):
    started, _ = passed_design(world)
    log = world.spec / "GRILL-LOG.md"
    again = world.run("start", ticket_key="PROJ-1")
    assert again["takeover"] == started["session"] and again["resume"] is False
    assert (again["session"], again["doc"]) == (started["session"], started["doc"])
    rows = log.read_text("utf-8").split("## Solution design", 1)[1].splitlines()
    assert rows.count(f"- Last pass: R2 · session {started['session']}") == 1


def solution_rows(world):
    return (world.spec / "GRILL-LOG.md").read_text("utf-8").split("## Solution design", 1)[1].splitlines()


def test_start_writes_the_last_pass_row_when_it_takes_over_a_log_from_before_that_row(world):
    started, _ = passed_design(world)
    log = world.spec / "GRILL-LOG.md"
    log.write_text("\n".join(line for line in log.read_text("utf-8").splitlines()
                             if not line.startswith("- Last pass:")) + "\n", "utf-8")
    assert not any(row.startswith("- Last pass:") for row in solution_rows(world))
    again = world.run("start", ticket_key="PROJ-1")
    assert again["takeover"] == started["session"]
    assert [row for row in solution_rows(world) if row.startswith("- Last pass:")] == [
        f"- Last pass: R2 · session {started['session']}"]


def test_start_resumes_a_taken_over_session_once_a_later_round_exists(world):
    started, _ = passed_design(world)
    assert world.run("start", ticket_key="PROJ-1")["takeover"] == started["session"]
    world.build(started, round_of(aspect_card("entities", "a-entities-2", carries=["a-entities"])))
    again = world.run("start", ticket_key="PROJ-1")
    assert again["resume"] is True and again["takeover"] is None and again["session"] == started["session"]


def test_a_pass_answers_stale_with_the_plan_of_the_run_branch(world, monkeypatch):
    from test_pass_history import git
    monkeypatch.setenv("GIT_CEILING_DIRECTORIES", str(world.root))
    started = walked(world)
    git(world.repo, "init", "-q", "-b", "feat-x")
    git(world.repo, "commit", "-q", "--allow-empty", "-m", "base")
    git(world.repo, "checkout", "-q", "--orphan", "feat-x-run")
    (world.repo / "plan").mkdir()
    (world.repo / "plan" / "PLAN.md").write_text("# Plan\n", "utf-8")
    git(world.repo, "add", "plan/PLAN.md")
    git(world.repo, "commit", "-q", "-m", "plan")
    git(world.repo, "checkout", "-q", "-f", "feat-x")
    assert gate_failures(world, started, expect=0)["stale"] == ["feat-x-run:plan/PLAN.md"]


def test_a_pass_answers_stale_with_the_verification_plan_when_it_exists(world):
    started = walked(world)
    (world.spec / "VERIFICATION.md").write_text("# Verification\n", "utf-8")
    assert gate_failures(world, started, expect=0)["stale"] == [(world.spec / "VERIFICATION.md").as_posix()]


def test_start_names_no_takeover_for_a_new_or_open_session(world):
    first = world.run("start", ticket_key="PROJ-1")
    assert first["takeover"] is None
    world.build(first, round_of(aspect_card("entities")))
    assert world.run("start", ticket_key="PROJ-1")["takeover"] is None


def test_a_pass_answers_stale_and_changed_each_empty_when_nothing_applies(world):
    started, passed = passed_design(world)
    assert passed["stale"] == [] and passed["changed"] == []


def test_a_pass_after_a_takeover_lists_the_points_changed_since_the_last_pass(world):
    started, _ = passed_design(world)
    world.run("start", ticket_key="PROJ-1")
    world.build(started, round_of(aspect_card("entities", "a-entities-2", carries=["a-entities"])))
    world.accept_all(started)
    passed = gate_failures(world, started, expect=0)
    assert passed["changed"] == [{"id": "a-entities", "kind": "card", "text": "The reading on entities."}]
    rows = (world.spec / "GRILL-LOG.md").read_text("utf-8").split("## Solution design", 1)[1].splitlines()
    assert [row for row in rows if row.startswith("- Last pass:")] == [f"- Last pass: R3 · session {started['session']}"]


def walked(world):
    started = world.run("start", ticket_key="PROJ-1")
    world.walk_to_write(started)
    world.write_design()
    return started


def write_page(world, started, doc):
    (world.repo / started["doc"]).write_text(json.dumps(doc), "utf-8")


def test_the_gate_refuses_each_open_question_for_others(world):
    started = walked(world)
    doc = world.doc(started)
    doc["questions"] = [{"id": "q-1", "question": "Which store?", "who": ["ops"], "state": "open"},
                        {"id": "q-2", "question": "Which font?", "who": ["design"], "state": "answered"}]
    write_page(world, started, doc)
    failures = gate_failures(world, started)
    assert "question-open: q-1: Which store? (who: ops)" in failures
    assert not any("q-2" in failure for failure in failures)


@pytest.mark.parametrize("missing", ["sec-system", "sec-transactions", "sec-patterns", "sec-performance",
                                     "sec-trace"])
def test_the_gate_refuses_a_missing_required_section(world, missing):
    started = walked(world)
    doc = world.doc(started)
    doc["sections"] = [entry for entry in doc["sections"] if entry["id"] != missing]
    write_page(world, started, doc)
    failures = gate_failures(world, started)
    assert [failure for failure in failures if failure.startswith("section-missing")] == [f"section-missing: {missing}"]


def test_a_removed_section_counts_as_missing(world):
    started = walked(world)
    doc = world.doc(started)
    next(entry for entry in doc["sections"] if entry["id"] == "sec-performance")["state"] = "removed"
    write_page(world, started, doc)
    assert "section-missing: sec-performance" in gate_failures(world, started)


def test_the_gate_refuses_while_the_proposers_state_file_records_an_open_pane(world):
    started = walked(world)
    state = (world.repo / started["doc"]).with_suffix(".proposers.json")
    state.write_text(json.dumps({"version": 1, "count": 2, "cleaned": False, "proposers": [
        {"tool": "claude", "pane": "p-1", "worktree": None}, {"tool": "codex", "pane": None, "worktree": "w-2"}]}), "utf-8")
    failures = gate_failures(world, started)
    assert "pane-open: p-1" in failures and "pane-open: w-2" in failures
    state.write_text(json.dumps({"version": 1, "count": 2, "cleaned": True, "proposers": [
        {"tool": "claude", "pane": None, "worktree": None}, {"tool": "codex", "pane": None, "worktree": None}]}), "utf-8")
    assert gate_failures(world, started, expect=0)["ok"] is True


def test_a_design_adr_without_driven_by_fails_the_gate(world):
    started = walked(world)
    adr = next((world.spec / "adr" / "design").glob("*.md"))
    text = adr.read_text("utf-8")
    assert "## Driven by\n" in text
    adr.write_text(text.replace("## Driven by\n", "## Drivers\n"), "utf-8")
    assert f"{adr.name}: no section `## Driven by`" in gate_failures(world, started)


def test_the_adr_format_shows_the_driven_by_section():
    template = (PLUGIN / "skills" / "propose-solution" / "ADR-FORMAT.md").read_text("utf-8")
    sections = [line for line in template.split("```markdown", 1)[1].split("\n```", 1)[0].splitlines()
                if line.startswith("## ")]
    assert sections[:3] == ["## Context", "## Driven by", "## Decision"]


# --- data shapes and the requirements trace (DRAFT.md "Data shapes", "Trace columns")


def sdd_text(world):
    return (world.spec / "SDD.md").read_text("utf-8")


def add_criterion(world, line):
    prd = world.spec / "PRD.md"
    text = prd.read_text("utf-8")
    prd.write_text(text.replace("- [ ] AC-001 The export writes one row per order.\n",
                                "- [ ] AC-001 The export writes one row per order.\n" + line + "\n"), "utf-8")


def test_an_entities_card_with_no_class_or_er_diagram_is_refused(world):
    from test_propose_solution import picture
    started = world.run("start", ticket_key="PROJ-1")
    card = aspect_card("entities")
    card["body"] = {**picture("a-entities"), "props": {"columns": ["Entity"], "rows": [["order"]]},
                    "children": card["body"]["children"]}
    answer = world.run("build", expect=1, doc=started["doc"], session=started["session"], ticket_key="PROJ-1",
                       round_input=world.file("round.json", round_of(card)))
    assert answer["error"]["code"] == "data-diagram"


def test_a_criterion_with_no_trace_row_fails_the_gate_on_the_page_and_in_the_sdd(world):
    started = walked(world)
    add_criterion(world, "- [ ] AC-002 The file names the day.")
    failures = gate_failures(world, started)
    assert "trace-missing: the page trace has no row for AC-002" in failures
    assert "trace-missing: §15 Requirements Trace has no row for AC-002" in failures
    assert not any("AC-001" in failure for failure in failures)


def test_a_retired_criterion_needs_no_trace_row(world):
    started = walked(world)
    add_criterion(world, "- [ ] AC-002 retired: the day is in the file name already")
    assert gate_failures(world, started, expect=0)["ok"] is True


def test_a_trace_row_with_no_fit_fails_the_gate(world):
    started = walked(world)
    text = sdd_text(world)
    row = next(line for line in text.splitlines() if line.startswith("| AC-001 |"))
    (world.spec / "SDD.md").write_text(text.replace(row, "| AC-001 | One export row per order | §4 | — |"), "utf-8")
    assert "§15 Requirements Trace: the row of AC-001 has no Fit" in gate_failures(world, started)


def test_an_sdd_with_no_data_diagram_fails_the_gate_unless_l3_is_inherited(world):
    started = walked(world)
    text = sdd_text(world)
    start = text.index("```mermaid\nerDiagram")
    stripped = text[:start] + text[text.index("```\n", start + 3) + 4:]
    (world.spec / "SDD.md").write_text(stripped, "utf-8")
    assert "§4 L3 — Data Architecture: no Mermaid classDiagram or erDiagram of the data shapes" in gate_failures(world, started)
    section = stripped[stripped.index("## §4"):stripped.index("## §5")]
    (world.spec / "SDD.md").write_text(stripped.replace(section, "## §4 L3 — Data Architecture\n\nInherited\n\n"), "utf-8")
    assert gate_failures(world, started, expect=0)["ok"] is True


def test_the_gate_refuses_a_page_with_no_trace_section(world):
    started = walked(world)
    doc = world.doc(started)
    doc["sections"] = [entry for entry in doc["sections"] if entry["id"] != "sec-trace"]
    write_page(world, started, doc)
    failures = gate_failures(world, started)
    assert "section-missing: sec-trace" in failures and "trace-missing: the page trace has no row for AC-001" in failures


# --- the read scope of each external read (DRAFT.md "External read columns")

L4 = "## §5 L4 — Cross-Cutting & Quality Attributes"
READS_HEAD = "| Read | Changes | Batched | Scope | Why |\n|------|---------|---------|-------|-----|\n"


def set_external_reads(world, text):
    sdd = sdd_text(world)
    start = sdd.index(L4)
    end = sdd.index("\n## ", start + 1)
    (world.spec / "SDD.md").write_text(sdd[:start] + L4 + "\n\nInherited.\n\n" + text + "\n" + sdd[end:], "utf-8")


def test_an_sdd_with_no_external_reads_line_fails_the_gate(world):
    started = walked(world)
    set_external_reads(world, "")
    assert ("§5 L4 — Cross-Cutting & Quality Attributes: no **External reads.** line: "
            "the table of DRAFT.md \"External read columns\", or None") in gate_failures(world, started)


def test_an_sdd_whose_design_reads_no_external_system_passes_with_none(world):
    started = walked(world)
    set_external_reads(world, "**External reads.** None.\n")
    assert gate_failures(world, started, expect=0)["ok"] is True


def test_each_external_read_states_a_known_scope_batching_and_why(world):
    started = walked(world)
    set_external_reads(world, "**External reads.**\n\n" + READS_HEAD
                       + "| vendor records | rarely | 1 call for N ids | per run | read once for all lines of the page |\n"
                       + "| company records | rarely | 1 call for N ids (adds a list read by ids in the consumer) | per run "
                         "| the other module reads 1 record per call |\n"
                       + "| currency list | rarely | 1 call, all | shared, 1 h | the list is small and changes yearly |\n"
                       + "| job owner | rarely | single (the job has 1 owner) | per run | 1 record per run |\n"
                       + "| role list | each change | 1 call, all | live each call | a revoked role must stop the run |\n")
    assert gate_failures(world, started, expect=0)["ok"] is True
    set_external_reads(world, "**External reads.**\n\n" + READS_HEAD
                       + "| currency list | rarely | 1 call, all | cached | |\n"
                       + "| vendor | rarely | in bulk | per run | read once |\n")
    failures = gate_failures(world, started)
    assert ("external-read: currency list: the scope cached is not per run, shared, <time limit> or live each call"
            in failures)
    assert "external-read: currency list: no Why" in failures
    assert ("external-read: vendor: Batched in bulk is not 1 call for N ids, 1 call, all, single (<why>) "
            "or 1 call per record") in failures


@pytest.mark.parametrize("scope", ["per run", "live each call"])
def test_a_read_of_1_call_per_record_fails_unless_the_human_accepted_it(world, scope):
    started = walked(world)
    row = "| vendor record | rarely | 1 call per record | " + scope + " | {why} |\n"
    set_external_reads(world, "**External reads.**\n\n" + READS_HEAD + row.format(why="each line needs its vendor"))
    assert ("external-read: vendor record: 1 call per record in a loop; read all records of 1 kind in 1 call by an id "
            "list, or write the human's words as `accepted: <words>` in Why") in gate_failures(world, started)
    set_external_reads(world, "**External reads.**\n\n" + READS_HEAD
                       + row.format(why="accepted: each line needs the record at its own time (R-4)"))
    assert gate_failures(world, started, expect=0)["ok"] is True


def test_a_table_with_a_missing_column_fails_the_gate(world):
    started = walked(world)
    set_external_reads(world, "**External reads.**\n\n| Read | Scope |\n|------|-------|\n| vendor | per run |\n")
    assert ("external-read: the table has no column Changes, Batched, Why; DRAFT.md \"External read columns\" names them"
            in gate_failures(world, started))


# --- the integrations of the change (core/INTEGRATIONS.md, DRAFT.md "Integration columns")

L9 = "## §14 L9 — Implementation Seams & Change Impact"
INTEGRATIONS_HEAD = ("| Consumer | Uses | Found by | Assumes | Change it sees | Keep smooth |\n"
                     "|----------|------|----------|---------|----------------|-------------|\n")
SEAMS = ("| Seam | Existing contract | Planned change | Impacted flows | Conventions | Verdict |\n"
         "|------|-------------------|----------------|----------------|-------------|---------|\n"
         "| none | — | — | — | — | fits |\n")


def set_integrations(world, text):
    sdd = sdd_text(world)
    start = sdd.index(L9)
    end = sdd.index("\n## ", start + 1)
    (world.spec / "SDD.md").write_text(sdd[:start] + L9 + "\n\n" + SEAMS + "\n" + text + "\n" + sdd[end:], "utf-8")


def test_an_sdd_with_no_integrations_line_fails_the_gate(world):
    started = walked(world)
    set_integrations(world, "")
    assert ("§14 L9 — Implementation Seams & Change Impact: no **Integrations.** line: the table of DRAFT.md "
            "\"Integration columns\", or None (searched: <what you searched>)") in gate_failures(world, started)


def test_none_passes_only_with_the_search_it_ran(world):
    started = walked(world)
    set_integrations(world, "**Integrations.** None.\n")
    assert ("integration: None names no search: write `None (searched: <what you searched>)`"
            in gate_failures(world, started))
    set_integrations(world, "**Integrations.** None (searched: callers of the order paths, client and events).\n")
    assert gate_failures(world, started, expect=0)["ok"] is True


def test_each_integration_states_what_it_assumes_and_how_it_keeps_working(world):
    started = walked(world)
    set_integrations(world, "**Integrations.**\n\n" + INTEGRATIONS_HEAD
                     + "| billing module | the order move path | search of the path | success means the order is closed "
                       "| a move can close 1 step of 3 | it reads the state in the answer and waits for closed |\n"
                     + "| report module | the order event | search of the event name | 1 event per order | none "
                       "| unchanged |\n")
    assert gate_failures(world, started, expect=0)["ok"] is True
    set_integrations(world, "**Integrations.**\n\n" + INTEGRATIONS_HEAD
                     + "| billing module | the order move path | | success means closed | a move can close 1 step | |\n")
    failures = gate_failures(world, started)
    assert "integration: billing module: no Found by" in failures
    assert ("integration: billing module: it sees a change, so Keep smooth names the old behavior kept or the "
            "mitigation") in failures


def test_an_integrations_table_with_a_missing_column_fails_the_gate(world):
    started = walked(world)
    set_integrations(world, "**Integrations.**\n\n| Consumer | Uses |\n|---|---|\n| billing | the path |\n")
    assert ("integration: the table has no column Found by, Assumes, Change it sees, Keep smooth; DRAFT.md "
            "\"Integration columns\" names them") in gate_failures(world, started)


def test_affected_integrations_lists_each_consumer_that_sees_a_change():
    markdown = (L9 + "\n\n**Integrations.**\n\n" + INTEGRATIONS_HEAD
                + "| billing module | p | s | a | a move can close 1 step | reads the state |\n"
                + "| report module | e | s | a | none | unchanged |\n\n## §15 Requirements Trace\n")
    assert design_files.affected_integrations(markdown) == ["billing module"]
    assert design_files.affected_integrations("# SDD\n") == []


def test_none_with_a_reason_is_no_change_in_the_gate_and_the_affected_list(world):
    started = walked(world)
    table = ("**Integrations.**\n\n" + INTEGRATIONS_HEAD
             + "| report module | the order event | search of the event | 1 event per order | none: the event keeps its "
               "shape | unchanged |\n")
    set_integrations(world, table)
    assert gate_failures(world, started, expect=0)["ok"] is True
    assert design_files.affected_integrations(L9 + "\n\n" + table) == []
    set_integrations(world, table.replace("none: the event", "nonew the event"))
    assert ("integration: report module: it sees a change, so Keep smooth names the old behavior kept or the "
            "mitigation") in gate_failures(world, started)


def test_the_consumer_name_is_the_text_before_its_first_colon():
    markdown = (L9 + "\n\n**Integrations.**\n\n" + INTEGRATIONS_HEAD
                + "| Report readers: the dashboards (12002), the exports | p | s | a | a move can close 1 step | reads it |\n")
    assert design_files.affected_integrations(markdown) == ["Report readers"]
