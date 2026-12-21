"""The disk side of propose-solution, from the repository root.

`design_files.py start --ticket KEY`: the paths of the spec folder; refuses a missing input and names its writer.
  `prototype` and `prototype_exists`: PROTOTYPE.md, an optional input; a missing one is no refusal.
  `prototype_exists` is true only when the INDEX.md `Prototype` row says `chosen`; an unsettled file counts as absent.
  The newest session open, or passed with a round after its `Last pass` round: `resume` true. The newest session
  passed its design gate and its page stays at that round: `takeover` names it, and `session` and `doc` are its own,
  so new input adds a round to that page; a log with no `Last pass` row for it gets one (the only write of start
  besides the section heading).
`design_files.py row --log FILE --kind K --text T`: one row of this skill's section of the grill log.
  A `Takeover` row reads `- Takeover: R<n> · <at>`: the entry that `take-over` added; one row per takeover.
`design_files.py sync --doc FILE --log FILE`: copies each new note of the page document into this skill's section.
  A `Note` row reads `- Note: <note id> · R<round> · on <element id>: <the human's words as one JSON string>`;
  a note id already in the section is skipped, so a row keeps the words it was first copied with.
`design_files.py gate --doc FILE --spec-dir DIR`: the mechanical part of the design gate; lists every failure.
  A pass answers `stale`, VERIFICATION.md and the plan of the run branch when each exists, and `changed`, the
  points changed since the session's last passed gate; each list is empty when nothing applies.
  It writes the gate row and the `Last pass` row.
  Failures include `question-open` per open question for others, `section-missing` per absent whole-system,
  transactions, patterns, performance or trace section, and `pane-open` per proposer pane or worktree that the proposers state file holds open.
"""

from __future__ import annotations

import json
import re
import sys
from datetime import datetime, timezone
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL.parent / "to-prd" / "scripts"))
sys.path.insert(0, str(SKILL.parent / "grill-requirements" / "scripts"))
sys.path.insert(0, str(SKILL.parent / "use-lavish" / "scripts"))

import design_round as dr  # noqa: E402
import grill_log  # noqa: E402
import grill_start  # noqa: E402
import pass_history  # noqa: E402
import prd_files  # noqa: E402
import section_rules  # noqa: E402
from grill_common import Parser, Refusal, page_documents, read_json, serve, write_text  # noqa: E402
from round_document import session_notes  # noqa: E402

TO_PRD = "/afkv2:to-prd"
SECTION = "## Solution design"
KINDS = {"Premise", "Spinoff", "Escape", "Takeover"}
NOTE_ROW = re.compile(r"^- Note: (\S+) · ")
PREMISE = re.compile(r"^- Premise: (.+) → (pending|refuted)\b", re.M)
GATE_PASSED = "- Settled: design gate passed"
DOC_PREFIX = f"{dr.SKILL_NAME}-"
TEMPLATE = re.compile(r"^```markdown sdd-template\n(.*?)^```$", re.S | re.M)
FENCE = re.compile(r"^```.*?^```$", re.S | re.M)
BLOCKERS = re.compile(r"\bTBD\b|\bTODO\b|\bFIXME\b|\bXXX\b|\?\?\?|\bADR-NNNN\b|_?FILL[_-]?IN_?|\[\?\]"
                      r"|<\?>|<placeholder>|<fill>|<TICKET-ID>|<NNNN>|<service>"
                      r"|\{Feature Name\}|\{YYYY-MM-DD\}|\{who\}|\{system\}"
                      r"|\(decide later\)|\(unresolved\)|\(open\)")
BLOCKING_LAYER = re.compile(r"L[2-79]\b")
BLOCKING_ANSWER = re.compile(r"yes\b", re.I)
EMPTY_CELLS = {"", "—", "-"}
ADR_NAME = re.compile(r"^(\d{4})-.+\.md$")
ADR_SECTIONS = ("Driven by", "Decision", "Alternatives Considered")
SDD_NAME = "SDD.md"
PROTOTYPE_NAME = "PROTOTYPE.md"
# The section kinds of the catalog in DRAFT.md that every design page holds (PRD P-01, P-04, P-05).
REQUIRED_KINDS = ("system", "transactions", "patterns", "performance", "trace")
# The later documents of a design are only the plan of the run branch: no later writer has a file in the spec folder.
LATER_WRITERS = (("VERIFICATION.md", None),)
OPEN_QUESTIONS = "§13 Open Questions"
TRACE = "§15 Requirements Trace"
DATA = "§4 L3 — Data Architecture"
MERMAID_DATA = re.compile(r"^```mermaid[ \t]*\n\s*(?:classDiagram|erDiagram)(?!\w)", re.M)
REGISTER = "§0 Binding Contract"
CROSS_CUTTING = "§5 L4 — Cross-Cutting & Quality Attributes"
EXTERNAL_READS = "**External reads.**"
READ_COLUMNS = "External read columns"
READ_SCOPE = re.compile(r"per run|shared, \S.*|live each call")
READ_BATCHED = re.compile(r"1 call for N ids(?: \(adds \S.*\))?|1 call, all|single \(\S.*\)|1 call per record")
PER_RECORD = "1 call per record"
CHANGE_IMPACT = "§14 L9 — Implementation Seams & Change Impact"
INTEGRATIONS = "**Integrations.**"
INTEGRATION_COLUMNS = "Integration columns"
INTEGRATION_NONE = re.compile(r"[ \t]*None \(searched: \S.*\)\.?[ \t]*(?:\n|$)")
NO_CHANGE = re.compile(r"none(?:: \S.*)?", re.IGNORECASE)


def sees_change(cell):
    """False for an empty Change it sees cell, `none` and `none: <reason>`."""
    cell = cell.strip()
    return cell not in EMPTY_CELLS and not NO_CHANGE.fullmatch(cell)


def consumer_name(cell):
    """The short name of a Consumer cell: its text before the first `:`."""
    return cell.split(":", 1)[0].strip()


def _new_session(pages):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    session, attempt = f"s-{stamp}", 1
    while (pages / f"{DOC_PREFIX}{session}.json").exists():
        attempt += 1
        session = f"s-{stamp}-{attempt}"
    return session


def gate_passed(log, session):
    return any(line.startswith(GATE_PASSED) and line.endswith(f"· session {session}")
               for line in Path(log).read_text("utf-8").splitlines())


def _newest_session(pages):
    sessions = sorted(path.stem[len(DOC_PREFIX):] for path in page_documents(pages, DOC_PREFIX))
    return sessions[-1] if sessions else None


def _sessions(pages, log):
    """(resumed, takeover) for the newest document: open, or past its passed gate by a later round, resumes; passed
    and still at its `Last pass` round, a run with new input takes it over."""
    session = _newest_session(pages)
    passed = session is not None and gate_passed(log, session)
    rows = _section_parts(log)[1] if passed else []
    return pass_history.resume_or_take_over(session, passed, pages / f"{DOC_PREFIX}{session}.json", rows)


def _open_session(pages, log):
    """The session a run resumes, else None."""
    return _sessions(pages, log)[0]


def keep_last_pass(doc_path, log):
    """A log from before the `Last pass` row: write the row of a taken-over session, at the current round of its page."""
    head, rows, tail = _section_parts(log)
    row = pass_history.missing_last_pass_row(read_json(doc_path), rows)
    if row:
        _write_section(log, head, [*rows, row], tail)


def ensure_section(log):
    log = Path(log)
    text = log.read_text("utf-8")
    if not re.search(rf"^{re.escape(SECTION)}$", text, re.M):
        write_text(log, text.rstrip("\n") + f"\n\n{SECTION}\n")


def start(argv):
    parser = Parser(add_help=False)
    parser.add_argument("--ticket")
    args = parser.parse_args(argv)
    if not args.ticket:
        raise Refusal("missing-input", "missing ticket key; the invocation of this skill gives it",
                      missing="ticket key", writer="the invocation of this skill")
    paths = prd_files.start(["--ticket", args.ticket])
    spec_dir, prd = Path(paths["spec_dir"]), Path(paths["prd"])
    if not prd.is_file():
        raise Refusal("missing-input", f"missing {prd}; {TO_PRD} writes it", missing=str(prd), writer=TO_PRD)
    log, pages = Path(paths["log"]), spec_dir / "pages"
    ensure_section(log)
    resumed, takeover = _sessions(pages, log)
    session = resumed or takeover or _new_session(pages)
    doc, raw_file = pages / f"{DOC_PREFIX}{session}.json", pages / f"{DOC_PREFIX}{session}.raw.txt"
    if takeover:
        keep_last_pass(doc, log)
    sdd, prototype = spec_dir / SDD_NAME, spec_dir / PROTOTYPE_NAME
    return {"ok": True, "ticket": args.ticket, "spec_dir": spec_dir.as_posix(), "prd": prd.as_posix(), "log": log.as_posix(),
            "requirement_adrs": (spec_dir / "adr" / "requirements").as_posix(), "sdd": sdd.as_posix(),
            "sdd_exists": sdd.exists(), "prototype": prototype.as_posix(), "prototype_exists": prd_files.prototype_chosen(spec_dir, prototype), "adr_dir": (spec_dir / "adr" / "design").as_posix(), "doc": doc.as_posix(),
            "session": session, "resume": bool(resumed), "takeover": takeover, "raw_file": raw_file.as_posix(),
            "raw_pending": grill_start._raw_pending(raw_file, doc), "unverified_external": paths["unverified_external"]}


def _section_parts(log):
    """(text up to the section's first row, its rows, the text after the section)."""
    text = Path(log).read_text("utf-8")
    found = re.search(rf"^{re.escape(SECTION)}\n", text, re.M)
    if not found:
        raise Refusal("no-section", f"{log} has no {SECTION} section")
    rest = text[found.end():]
    following = re.search(r"^## ", rest, re.M)
    end = following.start() if following else len(rest)
    return text[:found.end()], [line for line in rest[:end].splitlines() if line.strip()], rest[end:]


def _write_section(log, head, rows, tail):
    body = "\n" + "\n".join(rows) + "\n" if rows else ""
    write_text(log, head + body + ("\n" + tail if tail else ""))


def _upsert(log, key, row):
    head, rows, tail = _section_parts(log)
    rows = [row if line == key or line.startswith(key + " → ") else line for line in rows]
    if row not in rows:
        rows.append(row)
    _write_section(log, head, rows, tail)


def row(argv):
    parser = Parser(add_help=False)
    for name in ("--log", "--kind", "--text"):
        parser.add_argument(name, required=True)
    args = parser.parse_args(argv)
    if args.kind not in KINDS:
        raise Refusal("unknown-kind", f"{args.kind!r} is not one of {sorted(KINDS)}")
    value = " ".join(args.text.split())
    if args.kind == "Premise" and not grill_log.STATUS_ROW.match(value):
        raise Refusal("bad-row", f"a Premise row reads `<claim> → pending [(<citation>)] | verified (<citation>) | refuted (<citation>) | "
                                 f"unverified-external (human acknowledged)`: {args.text!r}")
    if args.kind == "Takeover" and not grill_log.TAKEOVER_ROW.match(value):
        raise Refusal("bad-row", f"a Takeover row reads `R<n> · <at>`, the round and the time take-over answers: {args.text!r}")
    text = f"- {args.kind}: {value}"
    key = f"- {args.kind}: " if args.kind == "Escape" else f"- {args.kind}: {value.split(' → ')[0]}"
    if args.kind == "Escape":
        head, rows, tail = _section_parts(args.log)
        _write_section(args.log, head, [line for line in rows if not line.startswith(key)] + [text], tail)
    else:
        _upsert(args.log, key, text)
    return {"ok": True, "row": text}


def sync_notes(doc_path, log):
    """Append a `Note` row for each live note of the document whose id the section does not hold yet."""
    for path in (doc_path, log):
        if not Path(path).is_file():
            raise Refusal("missing-input", f"missing {path}", missing=str(path))
    doc = read_json(doc_path)
    head, rows, tail = _section_parts(log)
    known = {found.group(1) for found in map(NOTE_ROW.match, rows) if found}
    new = [f"- Note: {note['id']} · R{note['round']} · on {note['target']}: {json.dumps(note['text'], ensure_ascii=False)}"
           for note in session_notes(doc) if note["id"] not in known]
    if new:
        _write_section(log, head, rows + new, tail)
    return {"ok": True, "notes": len(new), "rows": len(known) + len(new)}


def sync(argv):
    parser = Parser(add_help=False)
    for name in ("--doc", "--log"):
        parser.add_argument(name, required=True)
    args = parser.parse_args(argv)
    return sync_notes(args.doc, args.log)


def sdd_template():
    found = TEMPLATE.search((SKILL / "SDD-FORMAT.md").read_text("utf-8"))
    if not found:
        raise Refusal("bad-format", "SDD-FORMAT.md has no SDD template")
    return found.group(1)


def sdd_headings():
    return re.findall(r"^## (§.+)$", sdd_template(), re.M)


def _cells(line):
    return [cell.strip() for cell in line.strip().strip("|").split("|")]


def blocker_problems(markdown):
    problems = []
    title_block, *sections = re.split(r"^## ", FENCE.sub("", markdown), flags=re.M)
    for heading, text in [("title block", title_block), *((part.splitlines()[0], part) for part in sections)]:
        problems += [f"{heading}: blocker `{token}`" for token in sorted(set(BLOCKERS.findall(text)))]
    return problems


def _open_question_problems(markdown):
    problems = []
    for line in (prd_files._section(markdown, OPEN_QUESTIONS) or "").splitlines():
        cells = _cells(line) if line.startswith("|") else []
        if len(cells) > 2 and BLOCKING_LAYER.match(cells[1]) and BLOCKING_ANSWER.match(cells[2]):
            problems.append(f"{OPEN_QUESTIONS}: an open question blocks the executor: {cells[0]}")
    return problems


def _register_problems(markdown, doc):
    rows = {}
    for line in (prd_files._section(markdown, REGISTER) or "").splitlines():
        found = re.match(r"^\| (HL-\d)\b", line)
        if found:
            rows[found.group(1)] = _cells(line)
    problems = []
    for key in dr.group_keys("locked"):
        cells = rows.get(key)
        if cells is None:
            problems.append(f"{key}: no row in the §0 register")
            continue
        status, signer, wording = (cells + ["", "", ""])[2:5]
        node = dr.node_id("locked", key)
        asked = bool(dr._cards(doc, node))
        if status == "signed":
            if signer in EMPTY_CELLS or wording in EMPTY_CELLS:
                problems.append(f"{key}: signed needs who, date and the human's words")
            if not dr.is_settled(doc, node):
                problems.append(f"{key}: signed, but no card holds its signature")
        elif status == "n/a":
            if asked:
                problems.append(f"{key}: n/a, but a card asks it")
            if wording in EMPTY_CELLS:
                problems.append(f"{key}: n/a needs its reason")
        else:
            problems.append(f"{key}: status is {status or 'empty'}; the register holds signed or n/a")
    return problems


def live_criteria(spec_dir):
    """The acceptance criterion ids of the PRD that are not retired."""
    prd = Path(spec_dir) / "PRD.md"
    markdown = prd.read_text("utf-8").replace("\r\n", "\n") if prd.is_file() else ""
    return [identifier for identifier, text in prd_files.definitions(markdown)
            if identifier and identifier.startswith("AC-") and "retired:" not in text]


def _trace_problems(doc, markdown, criteria):
    """Each live criterion with no row in the page trace or in SDD §15, and each §15 row with no Fit."""
    page = set()
    for entry in section_rules._active(doc.get("sections") or []):
        if entry["id"] == "sec-trace":
            page |= section_rules.trace_ids(entry.get("body"))
    sdd, empty_fit = set(), []
    for line in (prd_files._section(markdown, TRACE) or "").splitlines():
        cells = _cells(line) if line.startswith("|") else []
        ids = section_rules.CRITERION_ID.findall(cells[0]) if cells else []
        sdd |= set(ids)
        if ids and (len(cells) < 4 or cells[3] in EMPTY_CELLS):
            empty_fit.append(cells[0])
    no_page, no_sdd = [key for key in criteria if key not in page], [key for key in criteria if key not in sdd]
    return ([f"trace-missing: the page trace has no row for {', '.join(no_page)}"] if no_page else []) \
        + ([f"trace-missing: {TRACE} has no row for {', '.join(no_sdd)}"] if no_sdd else []) \
        + [f"{TRACE}: the row of {row} has no Fit" for row in empty_fit]


def _data_problems(markdown):
    body = (prd_files._section(markdown, DATA) or "").strip()
    if body in ("Inherited", "Inherited.", "None", "None.") or MERMAID_DATA.search(body):
        return []
    return [f"{DATA}: no Mermaid classDiagram or erDiagram of the data shapes"]


def _external_read_problems(markdown):
    """The read scope of each external read in SDD §5, by DRAFT.md "External read columns"."""
    body = prd_files._section(markdown, CROSS_CUTTING) or ""
    if EXTERNAL_READS not in body:
        return [f"{CROSS_CUTTING}: no {EXTERNAL_READS} line: the table of DRAFT.md \"{READ_COLUMNS}\", or None"]
    rest = body.split(EXTERNAL_READS, 1)[1]
    if re.match(r"[ \t]*None\.?[ \t]*(?:\n|$)", rest):
        return []
    table = []
    for line in rest.strip().splitlines():
        if line.startswith("|"):
            table.append(_cells(line))
        elif table:
            break
    header = table[0] if table else []
    missing = [column for column, _ in section_rules._table(READ_COLUMNS) if column not in header]
    if missing:
        return [f"external-read: the table has no column {', '.join(missing)}; DRAFT.md \"{READ_COLUMNS}\" names them"]
    problems = []
    for cells in table[2:]:
        row = dict(zip(header, cells))
        read, scope, batched, why = row.get("Read", ""), row.get("Scope", ""), row.get("Batched", ""), row.get("Why", "")
        if not READ_SCOPE.fullmatch(scope):
            problems.append(f"external-read: {read}: the scope {scope or 'empty'} is not per run, shared, <time limit> "
                            "or live each call")
        if not READ_BATCHED.fullmatch(batched):
            problems.append(f"external-read: {read}: Batched {batched or 'empty'} is not 1 call for N ids, 1 call, all, "
                            "single (<why>) or 1 call per record")
        if why in EMPTY_CELLS:
            problems.append(f"external-read: {read}: no Why")
        elif batched == PER_RECORD and not why.startswith("accepted:"):
            problems.append(f"external-read: {read}: 1 call per record in a loop; read all records of 1 kind in 1 call "
                            "by an id list, or write the human's words as `accepted: <words>` in Why")
    return problems


def _integration_table(markdown):
    """(header, rows) of the `**Integrations.**` table of SDD §14; None when the line is missing, ([], []) for None."""
    body = prd_files._section(markdown, CHANGE_IMPACT) or ""
    if INTEGRATIONS not in body:
        return None
    rest = body.split(INTEGRATIONS, 1)[1]
    table = []
    for line in rest.strip().splitlines():
        if line.startswith("|"):
            table.append(_cells(line))
        elif table:
            break
    return (table[0], [dict(zip(table[0], cells)) for cells in table[2:]]) if table else ([], [])


def affected_integrations(markdown):
    """The consumer name of each integration of SDD §14 that sees a change."""
    found = _integration_table(markdown.replace("\r\n", "\n"))
    return [consumer_name(row.get("Consumer", "")) for row in (found or ([], []))[1] if sees_change(row.get("Change it sees", ""))]


def _integration_problems(markdown):
    """Each integration of SDD §14, by DRAFT.md "Integration columns" and core/INTEGRATIONS.md."""
    found = _integration_table(markdown)
    if found is None:
        return [f"{CHANGE_IMPACT}: no {INTEGRATIONS} line: the table of DRAFT.md \"{INTEGRATION_COLUMNS}\", "
                "or None (searched: <what you searched>)"]
    header, rows = found
    if not header:
        rest = (prd_files._section(markdown, CHANGE_IMPACT) or "").split(INTEGRATIONS, 1)[1]
        return [] if INTEGRATION_NONE.match(rest) else [
            "integration: None names no search: write `None (searched: <what you searched>)`"]
    missing = [column for column, _ in section_rules._table(INTEGRATION_COLUMNS) if column not in header]
    if missing:
        return [f"integration: the table has no column {', '.join(missing)}; DRAFT.md \"{INTEGRATION_COLUMNS}\" names them"]
    problems = []
    for row in rows:
        name = consumer_name(row.get("Consumer", "")) or "a row"
        for column in ("Consumer", "Uses", "Found by", "Assumes", "Change it sees"):
            if row.get(column, "").strip() in EMPTY_CELLS:
                problems.append(f"integration: {name}: no {column}")
        keep = row.get("Keep smooth", "").strip()
        if sees_change(row.get("Change it sees", "")) and (keep in EMPTY_CELLS or keep.lower() in ("none", "unchanged")):
            problems.append(f"integration: {name}: it sees a change, so Keep smooth names the old behavior kept or the "
                            "mitigation")
    return problems


def _sdd_problems(path, doc):
    if not path.is_file():
        return [f"no {SDD_NAME}: write it by SDD-FORMAT.md"]
    markdown = path.read_text("utf-8").replace("\r\n", "\n")
    problems = [f"no section `## {heading}`" for heading in sdd_headings()
                if prd_files._section(markdown, heading) is None]
    return (problems + blocker_problems(markdown) + _open_question_problems(markdown) + _register_problems(markdown, doc)
            + _data_problems(markdown) + _external_read_problems(markdown) + _integration_problems(markdown)
            + _trace_problems(doc, markdown, live_criteria(path.parent)))


def _adr_problems(paths):
    problems = []
    for path in paths:
        found = ADR_NAME.match(path.name)
        if not found:
            problems.append(f"{path.name}: the name must be `NNNN-<title>.md`")
            continue
        text = path.read_text("utf-8").replace("\r\n", "\n")
        title = f"# ADR-{found.group(1)} — "
        if not text.startswith(title):
            problems.append(f"{path.name}: the title must start `{title}`")
        if not re.search(r"^> Status: \S", text, re.M):
            problems.append(f"{path.name}: no `> Status:` line")
        problems += [f"{path.name}: no section `## {name}`" for name in ADR_SECTIONS if not re.search(rf"^## {name}$", text, re.M)]
    return problems


def _fork_problems(doc, records):
    problems = []
    for rnd in doc["rounds"]:
        for item in rnd["items"]:
            settled = item["state"] in ("settled_by_mark", "settled_by_note")
            if item["kind"] == "debate" and settled and not re.search(rf"(?<![\w-]){re.escape(item['id'])}(?![\w-])", records):
                problems.append(f"fork {item['id']} stands in no ADR and not in {SDD_NAME}")
    return problems


def _page_problems(doc, doc_path):
    """The open questions for others, the absent required sections and the open proposer resources (SDD §6 I-6, I-8)."""
    present = {entry["id"] for entry in section_rules._active(doc.get("sections") or [])}
    required = [row["id"] for row in section_rules.catalog() if row["kind"] in REQUIRED_KINDS]
    return ([f"question-open: {pass_history.question_line(question)}" for question in pass_history.open_questions(doc)]
            + [f"section-missing: {sid}" for sid in required if sid not in present]
            + [f"pane-open: {name}" for name in dr._open_resources(dr.proposers_state(doc_path))])


def _premise_problems(log):
    head, rows, tail = _section_parts(log)
    return [f"{state}: {claim}" for claim, state in PREMISE.findall("\n".join(rows))]


def gate(argv):
    parser = Parser(add_help=False)
    for name in ("--doc", "--spec-dir"):
        parser.add_argument(name, required=True)
    args = parser.parse_args(argv)
    doc, spec_dir = read_json(args.doc), Path(args.spec_dir)
    log, sdd, adr_dir = spec_dir / "GRILL-LOG.md", spec_dir / SDD_NAME, spec_dir / "adr" / "design"
    adrs = sorted(adr_dir.glob("*.md"))
    records = "\n".join(path.read_text("utf-8") for path in [*adrs, sdd] if path.is_file())
    failures = [*grill_log._doc_failures(doc), *dr.unfinished(doc), *_page_problems(doc, args.doc), *_premise_problems(log),
                *_sdd_problems(sdd, doc), *_adr_problems(adrs), *_fork_problems(doc, records)]
    if failures:
        raise Refusal("design-gate", f"{len(failures)} design-gate checks failed", failures=failures)
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    head, rows, tail = _section_parts(log)
    session_id = doc["session"]["id"]
    session = f"· session {session_id}"
    passed = pass_history.passed_round(rows, session_id)
    rows = [line for line in rows if not (line.startswith(GATE_PASSED) and line.endswith(session))
            and pass_history.last_pass(line, session_id) is None]
    _write_section(log, head, [*rows, f"{GATE_PASSED} {today} {session}", pass_history.last_pass_row(doc)], tail)
    index = spec_dir / "INDEX.md"
    if index.is_file():
        prd_files.set_row(index, "SDD", SDD_NAME, "draft")
        prd_files.set_row(index, "Design ADRs", "adr/design/", f"{len(adrs)} records" if adrs else "—")
    return {"ok": True, "passed": today, "design_adrs": len(adrs), "index_missing": not index.is_file(),
            "stale": pass_history.stale(spec_dir, LATER_WRITERS), "changed": pass_history.changed(doc, passed)}


VERBS = {"start": start, "row": row, "sync": sync, "gate": gate}


def main(argv):
    if not argv or argv[0] not in VERBS:
        raise Refusal("usage", f"the verbs are {', '.join(VERBS)}", 2)
    return VERBS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(serve(main))
