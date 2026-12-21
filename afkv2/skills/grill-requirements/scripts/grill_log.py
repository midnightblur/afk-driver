"""Write this skill's section of GRILL-LOG.md and the glossary, from the repository root.

  row  --log L --kind K (--text T | --text-file F)     one agent row, overwritten in place
  sync --doc D --log L                                 rows that come from the page document
  term --log L --term T (--glossary G --definition D | --pending)
  gate --doc D --log L                                 the mechanical part of the exit gate; on a version 2 page
                                                       also its questions for others, stories and worked examples;
                                                       a pass answers `stale` and `changed`, each empty when nothing,
                                                       and writes the gate row and the `Last pass` row

Row grammar: GRILL-LOG-FORMAT.md. Other sections of the file stay byte for byte.
"""

from __future__ import annotations

import json
import os
import re
import subprocess  # noqa: F401  the grill tests reach git through grill_log.subprocess
import sys
import time  # noqa: F401  and the clock through grill_log.time
from datetime import datetime, timezone
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "use-lavish" / "scripts"))
sys.path.insert(0, str(Path(__file__).resolve().parents[3] / "scripts"))

from grill_common import Parser, Refusal, page_documents, read_json, serve, write_text  # noqa: E402
from round_document import (ASKING, _carried, _components, card_notes, current_round,  # noqa: E402
                            format_1, is_version_2, returning, signature_missing, steer_targets, steers)
import pass_history  # noqa: E402
from pass_history import GIT_LIMIT_S, RUN_SUFFIX, last_pass, last_pass_row  # noqa: E402,F401

SECTION = "## Requirements grill"
KEYED_KINDS = {"Ledger", "Term", "Policy", "Staples", "Integrations", "Spinoff", "Takeover"}
SINGLE_KINDS = {"Round 0", "Examples", "Devil", "Escape"}
REQUIRED_KINDS = ("Policy", "Staples", "Integrations", "Examples", "Devil")
# An Integrations row (core/INTEGRATIONS.md): the search that found none, or what the consumer assumes, the change it
# sees and how it keeps working.
INTEGRATIONS_ROW = re.compile(r"^(none \(searched: \S.*\)|[^→]+ → [^;]+; [^;]+; \S.*)$")
# A pending row may cite what is read so far: the claim is half read, half inferred.
STATUS_ROW = re.compile(r"^.+ → (pending( \(.+\))?|(verified|refuted) \(.+\)|unverified-external\b.*)$")
# A takeover row: the round and the time of one entry of `session.takeovers`, as take-over answers them.
TAKEOVER_ROW = re.compile(r"^R[1-9][0-9]* · \d{4}-\d{2}-\d{2}T\d{2}:\d{2}(:\d{2})?Z$")
GATE_PASSED = "- Settled: exit gate passed"
EXAMPLE_KINDS = ("frequent", "edge", "risky")
# The documents a later skill writes, as (file, record folder) pairs of the spec folder (decision D-25).
LATER_WRITERS = (("PRD.md", "adr/requirements"), ("SDD.md", "adr/design"), ("VERIFICATION.md", None))
GENERATED = re.compile(r"^- (Session|Steer): |^- (Settled|Open|Carried|Info): .* · card \S+$")


def ensure_section(log, ticket=None):
    log = Path(log)
    text = log.read_text("utf-8") if log.exists() else f"# Grill log — {ticket}\n"
    if not re.search(rf"^{re.escape(SECTION)}$", text, re.M):
        write_text(log, text.rstrip("\n") + f"\n\n{SECTION}\n")


def _split(log):
    """(text before the section's rows, row blocks, text after the section)."""
    text = Path(log).read_text("utf-8")
    found = re.search(rf"^{re.escape(SECTION)}\n", text, re.M)
    if not found:
        raise Refusal("no-section", f"{log} has no {SECTION} section")
    rest = text[found.end():]
    following = re.search(r"^## ", rest, re.M)
    end = following.start() if following else len(rest)
    blocks = []
    for line in rest[:end].splitlines():
        if not line.strip():
            continue
        if line.startswith("  ") and blocks:
            blocks[-1].append(line)
        else:
            blocks.append([line])
    return text[:found.end()], blocks, rest[end:]


def _join(head, blocks, tail):
    rows = "\n".join(line for block in blocks for line in block)
    middle = f"\n{rows}\n" if rows else ""
    return head + middle + ("\n" + tail if tail else "")


def exit_gate_passed(log, session):
    log = Path(log)
    if not log.exists():
        return False
    return any(line.startswith(GATE_PASSED) and line.endswith(f"· session {session}")
               for line in log.read_text("utf-8").splitlines())


def _row_key(kind, text):
    if kind in SINGLE_KINDS:
        return f"- {kind}: "
    return f"- {kind}: {text.split(' → ')[0]}"


def write_row(log, kind, text):
    if kind not in KEYED_KINDS | SINGLE_KINDS:
        raise Refusal("unknown-kind", f"{kind!r} is not one of {sorted(KEYED_KINDS | SINGLE_KINDS)}")
    value = json.dumps(text, ensure_ascii=False) if kind == "Round 0" else " ".join(text.split())
    if kind in ("Ledger", "Term") and not STATUS_ROW.match(value):
        raise Refusal("bad-row", f"a {kind} row reads `<text> → pending [(<citation>)] | verified (<citation>) | "
                                 f"refuted (<citation>) | unverified-external (<who acknowledged>)`: {text!r}")
    if kind == "Integrations" and not INTEGRATIONS_ROW.match(value):
        raise Refusal("bad-row", "an Integrations row reads `none (searched: <what you searched>)` or `<consumer> → "
                                 f"<what it assumes>; <the change it sees>; <how it keeps working>`: {text!r}")
    if kind == "Takeover" and not TAKEOVER_ROW.match(value):
        raise Refusal("bad-row", f"a Takeover row reads `R<n> · <at>`, the round and the time take-over answers: {text!r}")
    row = f"- {kind}: {value}"
    key = _row_key(kind, value)
    head, blocks, tail = _split(log)
    matches = [i for i, block in enumerate(blocks)
               if block[0] == key or block[0].startswith(key + " → ") or (kind in SINGLE_KINDS and block[0].startswith(key))]
    if matches:
        blocks[matches[0]] = [row]
    else:
        blocks.append([row])
    write_text(log, _join(head, blocks, tail))
    return {"ok": True, "row": row}


def _field_text(item, name, prefix=""):
    """The text of a decided field. A field with a label carries its grade as a badge; an older card has the
    grade or the prefix in its text already."""
    for component in _components(item["body"]):
        if component.get("id") == f"{item['id']}-{name}":
            props = component.get("props") or {}
            if not props.get("label"):
                return props.get("text")
            return f"{props['badge']}: {props['text']}" if props.get("badge") else prefix + props["text"]
    return None


def _note_lines(doc, item, targets):
    """The rows of the notes that name the card, from the session list."""
    return [f"  owner note on {item['id']} ({note['id']}): {json.dumps(note['text'], ensure_ascii=False)}"
            for note in card_notes(doc, item, targets)]


def _accepted_date(doc, round_n):
    for rnd in doc["rounds"]:
        if rnd["n"] == round_n and rnd.get("responses"):
            return rnd["responses"][0]["received"][:10]
    return "date not recorded"


def _how_settled(doc, item):
    settled = item["settled"]
    if settled["by"] == "note":
        return f"settled by note R{settled['round']} · reading: {settled['reading']}"
    if item["kind"] != "decided":
        return f"settled by mark {settled['signal']} R{settled['round']}"
    tail = [f"decided-by agent R{settled['round']}", f"accepted {_accepted_date(doc, settled['round'])}"]
    tail += [value for value in (_field_text(item, "evidence"), _field_text(item, "reverse", "reverse: ")) if value]
    return " · ".join(tail)


def _item_row(doc, item, is_current, targets):
    title, card, notes = pass_history.card_text(item), f"· card {item['id']}", _note_lines(doc, item, targets)
    if item.get("settled") and item["state"] in ("settled_by_mark", "settled_by_note"):
        return [f"- Settled: {title} · {_how_settled(doc, item)} {card}", *notes]
    if is_current and item["kind"] in ASKING:
        return [f"- Open: {title} {card}", *notes]
    if not notes:
        return None
    kind = "Carried" if item["kind"] in ASKING else "Info"
    return [f"- {kind}: {title} {card}", *notes]


def _document_rows(doc):
    session = doc["session"]["id"]
    rows = [[f"- Session: {session} · page document pages/grill-{session}.json"]]
    current, targets = current_round(doc), steer_targets(doc)
    for rnd in doc["rounds"]:
        for item in rnd["items"]:
            row = _item_row(doc, item, rnd is current, targets)
            if row:
                rows.append(row)
    rows += [[f"- Steer: {note['target']} ({note['id']}): {json.dumps(note['text'], ensure_ascii=False)}"]
             for note in steers(doc)]
    return rows


def _session_documents(doc_path):
    """This document and every older grill document beside it, oldest session first."""
    doc_path = Path(doc_path)
    docs = [format_1(read_json(doc_path))]
    docs += [format_1(read_json(path)) for path in page_documents(doc_path.parent, "grill-")
             if path.resolve() != doc_path.resolve()]
    return sorted(docs, key=lambda doc: (doc["session"]["started"], doc["session"]["id"]))


def sync(doc_path, log):
    """Overwrite the rows that come from the documents; keep every agent row. A sync voids an old gate pass."""
    head, blocks, tail = _split(log)
    kept = [block for block in blocks if not GENERATED.match(block[0]) and not block[0].startswith(GATE_PASSED)]
    rows = [row for doc in _session_documents(doc_path) for row in _document_rows(doc)]
    write_text(log, _join(head, kept + rows, tail))
    return {"ok": True, "rows": len(rows)}


def write_term(log, term, glossary, definition):
    if glossary is None or definition is None:
        return write_row(log, "Term", f"{term} → pending")
    path = Path(glossary)
    text = path.read_text("utf-8") if path.exists() else "# Glossary\n"
    entry = f"**{term}**:\n{' '.join(definition.split())}\n"
    pattern = re.compile(rf"^\*\*{re.escape(term)}\*\*:[^\n]*\n(?:(?!`)[^\n]+\n?)*", re.M)
    if pattern.search(text):
        text = pattern.sub(lambda _: entry, text, count=1)
    else:
        text = text.rstrip("\n") + f"\n\n{entry}"
    write_text(path, text)
    try:
        shown = Path(os.path.relpath(path)).as_posix()
    except ValueError:
        shown = path.as_posix()
    return write_row(log, "Term", f"{term} → verified ({shown})")


def _doc_failures(doc):
    current = current_round(doc)
    if current is None:
        return ["the document has no current round"]
    failures = []
    if not current.get("responses"):
        failures.append(f"round {current['n']} has no answer")
    for item in current["items"]:
        waiting = item["kind"] in ASKING and item["state"] in ("open", "blocked")
        if waiting or item["state"] == "needs_reading":
            failures.append(f"point {item['id']} is {item['state']}")
    failures += [f"point {item['id']} returned and has no new card" for item in returning(doc)]
    failures += [f"sign-off card {item['id']} is {item['state']} and holds no sign mark"
                 for rnd in doc["rounds"] for item in rnd["items"]
                 if signature_missing(item) and not _carried(doc, item, rnd["n"])]
    return failures


def _v2_failures(doc):
    """The end check of a version 2 page's lists (SDD §3 row "grill end check"); each failure starts with its code. A
    page with no story and no worked example keeps today's check: the log's Examples row (decision D-24)."""
    failures = []
    for question in doc.get("questions") or []:
        if pass_history.is_open(question):
            failures.append(("question-open", pass_history.question_line(question)))
        if question.get("state") == "dropped" and not ((question.get("dropped") or {}).get("reason") or "").strip():
            failures.append(("drop-no-reason", f"{question['id']}: {question['question']}"))
    stories, examples = doc.get("stories") or [], doc.get("examples") or []
    covered = {story_id for example in examples for story_id in example.get("stories") or []}
    failures += [("story-without-example", f"{story['id']}: {story['text']}") for story in stories
                 if story["id"] not in covered]
    if stories or examples:
        kinds = {example.get("kind") for example in examples}
        failures += [("kind-missing", f"no worked example of kind {kind}") for kind in EXAMPLE_KINDS if kind not in kinds]
    return [f"{code}: {text}" for code, text in failures]


def _log_failures(blocks):
    rows = [block[0] for block in blocks]
    failures = []
    for row in rows:
        kind = row[2:].split(":", 1)[0]
        if kind in ("Ledger", "Term") and " → pending" in row:
            failures.append(f"pending: {row[2:]}")
        if kind == "Ledger" and " → refuted" in row:
            failures.append(f"refuted and not settled again: {row[2:]}")
    for kind in REQUIRED_KINDS:
        if not any(row.startswith(f"- {kind}: ") for row in rows):
            failures.append(f"no {kind} row")
    return failures


def keep_last_pass(doc_path, log):
    """A log from before the `Last pass` row: write the row for a session whose end check passed. The current round of
    its page is the passed round, because a sync after a new round removes the gate row."""
    head, blocks, tail = _split(log)
    row = pass_history.missing_last_pass_row(read_json(doc_path), [block[0] for block in blocks])
    if row:
        write_text(log, _join(head, blocks + [[row]], tail))


def _changed(doc, passed):
    return pass_history.changed(doc, passed)


def _later_documents(spec_dir):
    """Each document of the ticket that a later skill wrote and that exists, and the plan of the run branch."""
    return pass_history.stale(spec_dir, LATER_WRITERS)


def active_staples(text):
    """The names of the `active` entries under `## Staples` of a STAPLES.md: each `### <name>` entry with a
    `- **Status:** active` line."""
    names, name, section = [], None, False
    for line in text.replace("\r\n", "\n").splitlines():
        if line.startswith("## "):
            section = line[3:].strip() == "Staples"
            name = None
        elif section and line.startswith("### "):
            name = line[4:].strip()
        elif section and name and re.match(r"^- \*\*Status:\*\*\s*active\b", line.strip()):
            names.append(name)
            name = None
    return names


def _staple_failures(blocks, staples):
    """Each active staple of each STAPLES.md with no `Staples` row: in, or out with why."""
    rows = [block[0][len("- Staples: "):] for block in blocks if block[0].startswith("- Staples: ")]
    failures = []
    for path in staples:
        try:
            text = Path(path).read_text(encoding="utf-8")
        except OSError as error:
            raise Refusal("unreadable", f"{path}: {error}", 2) from error
        failures += [f"staple-unresolved: {name} ({path}) has no Staples row: 1 row per staple, named by its exact `###` heading, in, or out with why"
                     for name in active_staples(text) if not any(row.startswith(f"{name} → ") for row in rows)]
    return failures


def _parallel_failures(doc):
    """Each prototype note of the ticket that the grill has not taken (core/PARALLEL.md)."""
    import parallel
    ticket = doc["session"].get("ticket") or doc["session"].get("feature")
    try:
        unread = parallel.unread_notes(ticket) if ticket else []
    except parallel.Refusal as refusal:
        return [f"prototype-notes-unknown: {refusal.reason}"]
    return [f"prototype-note-unread: {note['id']}: run take-notes, and grill the note" for note in unread]


def gate(doc_path, log, staples=()):
    doc = format_1(read_json(doc_path))
    head, blocks, tail = _split(log)
    failures = (_doc_failures(doc) + (_v2_failures(doc) if is_version_2(doc) else []) + _log_failures(blocks)
                + _staple_failures(blocks, staples) + _parallel_failures(doc))
    if failures:
        raise Refusal("exit-gate", f"{len(failures)} exit-gate checks failed", failures=failures)
    today, session = datetime.now(timezone.utc).strftime("%Y-%m-%d"), doc["session"]["id"]
    passed = pass_history.passed_round([block[0] for block in blocks], session)
    blocks = [block for block in blocks
              if not block[0].startswith(GATE_PASSED) and last_pass(block[0], session) is None]
    blocks += [[f"{GATE_PASSED} {today} · session {session}"], [last_pass_row(doc)]]
    write_text(log, _join(head, blocks, tail))
    return {"ok": True, "passed": today, "stale": _later_documents(Path(doc_path).parent.parent),
            "changed": _changed(doc, passed)}


def main(argv):
    parser = Parser(add_help=False)
    parser.add_argument("verb", choices=["row", "sync", "term", "gate"])
    parser.add_argument("--log", required=True)
    parser.add_argument("--doc")
    parser.add_argument("--kind")
    parser.add_argument("--text")
    parser.add_argument("--text-file")
    parser.add_argument("--term")
    parser.add_argument("--glossary")
    parser.add_argument("--definition")
    parser.add_argument("--pending", action="store_true")
    parser.add_argument("--staples", action="append", default=[])
    args = parser.parse_args(argv)
    if args.verb == "row":
        if args.text_file:
            try:
                args.text = Path(args.text_file).read_bytes().decode("utf-8")
            except OSError as error:
                raise Refusal("unreadable", f"{args.text_file}: {error}", 2) from error
        if not args.kind or args.text is None:
            raise Refusal("usage", "row needs --kind and --text or --text-file", 2)
        return write_row(args.log, args.kind, args.text)
    if args.verb == "term":
        if not args.term or not (args.pending or (args.glossary and args.definition)):
            raise Refusal("usage", "term needs --term and either --pending or --glossary with --definition", 2)
        return write_term(args.log, args.term, args.glossary, args.definition)
    if not args.doc:
        raise Refusal("usage", f"{args.verb} needs --doc", 2)
    return sync(args.doc, args.log) if args.verb == "sync" else gate(args.doc, args.log, staples=args.staples)


if __name__ == "__main__":
    sys.exit(serve(main))
