"""The disk side of propose-verification, from the repository root (SDD §8 row "propose-verification files").

`verification_files.py start --ticket KEY [--target REF]`: the session paths, and the live state of the repository
  config: {block, proven_here}. Refuses `missing-input` naming the writer of a missing PRD, SDD or grill log.
  `prototype` and `prototype_exists`: PROTOTYPE.md, an optional input kept out of `WRITERS`; a missing one is no refusal.
  `prototype_exists` is true only when the INDEX.md `Prototype` row says `chosen`; an unsettled file counts as absent.
  The newest session with a page document and no `written` row resumes.
`verification_files.py sync --doc FILE --log FILE`: copies each new note of the page into this skill's log section.
`verification_files.py coverage --spec-dir DIR --plan FILE`: the walk of a draft plan for the page, refusing no gap:
  each active criterion with its text, its live rows and its state (covered, internal or gap), each active worked
  example with its rows or its named gap, the critical algorithms, and `gaps`: each id with no proof yet.
`verification_files.py write --spec-dir DIR --plan FILE --doc FILE [--target REF]`: writes VERIFICATION.md.
  Format and refusal codes: VERIFICATION-FORMAT.md. On a pass it writes the INDEX.md row and, for a page with a
  session, the `written` row of the log.

`--target` names the branch the feature merges into; by default the first of origin/HEAD, origin/main,
origin/master, main and master that exists. A commit of this feature is HEAD, or a commit of HEAD that the target
does not hold. A proof at the branch point counts only when the first commit of the feature wrote it, or the feature
has no commit yet (decision D-15).
`read_verification(path)` reads every section of VERIFICATION.md; `read_rows(path)` reads only the plan rows.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from datetime import datetime, timezone
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
PLUGIN = SKILL.parents[1]
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(SKILL.parent / "to-prd" / "scripts"))
sys.path.insert(0, str(SKILL.parent / "use-lavish" / "scripts"))
sys.path.insert(0, str(SKILL.parent / "propose-solution" / "scripts"))

import afkv2_config  # noqa: E402
import prd_files  # noqa: E402
from grill_common import Parser, Refusal, page_documents, read_json, serve, write_text  # noqa: E402
from page_home import ticket_slug  # noqa: E402
from round_document import holds_sign_mark, session_notes  # noqa: E402

SKILL_NAME = "propose-verification"
DOC_PREFIX = f"{SKILL_NAME}-"
PROPOSERS_SUFFIX = ".proposers.json"
SECTION = "## Verification plan"
WRITTEN = "- Settled: verification written"
NOTE_ROW = re.compile(r"^- Note: (\S+) · ")
FILE_NAME = "VERIFICATION.md"
INDEX_ROW = "Verification plan"
PROTOTYPE_NAME = "PROTOTYPE.md"
WRITERS = {"PRD.md": "/afkv2:to-prd", "SDD.md": "/afkv2:propose-solution", "GRILL-LOG.md": "/afkv2:grill-requirements"}
TARGETS = ("origin/HEAD", "origin/main", "origin/master", "main", "master")
GIT_SECONDS = 60

LEVELS = ("static", "unit", "integration", "contract", "api", "ui-e2e", "acceptance")
HIGH = frozenset({"api", "ui-e2e", "acceptance"})
# The levels a live row may hold. A retired row keeps any level of LEVELS, so an older plan retires its rows in place.
PLAN_LEVELS = ("integration", "contract", "api", "ui-e2e", "acceptance")
OUT_OF_PLAN = {"unit": "unit tests come with test-first work; only a critical algorithm plans a unit row",
               "static": "the build gate of each subtask runs the static checks"}
ALGORITHM_LEVELS = frozenset({"unit"})
EXAMPLE_ID = re.compile(r"WE-\d{2,}")
RETIRED_TEXT = re.compile(r"^(?:—\s*)?retired:")
PLAN_FIELDS = ("ticket", "app", "rows", "internal", "boundaries", "examples", "algorithms")
ALGORITHM_FIELDS = ("name", "design", "why", "reference", "generated", "invariants", "rows")
ALGORITHM_COLUMNS = ("Algorithm", "Design", "Why", "Reference cases", "Generated inputs", "Invariants", "Rows")
ALGORITHM_TEXT = ("name", "design", "why", "reference", "invariants")
EXAMPLE_COLUMNS = ("Example", "Rows", "Gap", "Alternative")
COVERAGE_COLUMNS = ("Criterion", "Rows", "Levels", "Proof")
ROW_ID = re.compile(r"VR-\d{3}")
CRITERION_ID = re.compile(r"AC-\d{3,}")
RETIRED = re.compile(r"retired: \S.*")
LOWER = re.compile(rf"lower: ({'|'.join(LEVELS)}) to ({'|'.join(LEVELS)}) · (\S+)")
EMPTY = "—"

ROWS_HEADING, INTERNAL_HEADING, BOUNDARIES_HEADING = "Plan rows", "Criteria with no user-visible outcome", "Boundaries"
COVERAGE_HEADING, EXAMPLES_HEADING, ALGORITHMS_HEADING = "Coverage", "Worked examples", "Critical algorithms"
COLUMNS = ("Id", "Criteria", "Story", "Given", "When", "Then", "Level", "Tier", "Data", "Environment", "Status")
FIELDS = ("id", "criteria", "story", "given", "when", "then", "level", "tier", "data", "environment", "status")
TEXT_FIELDS = ("given", "when", "then")
OPTIONAL_FIELDS = ("story", "data", "environment")
# What the developer accepts with a lower level. A change of one of these fields needs a new mark.
ACCEPTED_FIELDS = ("criteria", "given", "when", "then", "level", "status")
CELL_SPLIT = re.compile(r"(?<!\\)\|")


def tier_of(level):
    return "high" if level in HIGH else "low"


# --- the live state (SDD §6 I-13) ---------------------------------------------------------------------------------

def _git(repo_root, *args):
    """The stripped output, or None when git refuses."""
    try:
        done = subprocess.run(["git", *args], cwd=repo_root, capture_output=True, text=True, stdin=subprocess.DEVNULL,
                              timeout=GIT_SECONDS)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout.strip() if done.returncode == 0 else None


def _target_ref(repo_root, target):
    refs = [target] if target else list(TARGETS)
    ref = next((name for name in refs if _git(repo_root, "rev-parse", "--verify", "--quiet", f"{name}^{{commit}}")), None)
    if ref is None:
        raise Refusal("no-target", f"none of {', '.join(refs)} names a commit; pass --target with the branch the "
                                   f"feature merges into")
    return ref


def _feature_commits(repo_root, ref):
    """HEAD and each commit of HEAD that the target does not hold."""
    head = _git(repo_root, "rev-parse", "HEAD")
    if head is None:
        raise Refusal("git-failed", f"{repo_root}: git rev-parse HEAD failed")
    listed = _git(repo_root, "rev-list", f"{ref}..HEAD") or ""
    return {head, *listed.split()}


def _proven_head_at(repo_root, commit):
    """The proven_head of the live block in the config that `commit` holds, or None."""
    text = _git(repo_root, "show", f"{commit}:{afkv2_config.CONFIG_DIR}/{afkv2_config.CONFIG_FILE}")
    try:
        live = json.loads(text).get("live") if text else None
    except (ValueError, AttributeError):
        return None
    return live.get("proven_head") if isinstance(live, dict) else None


def _config_ignored(repo_root):
    """Git ignores the config, so no commit can hold its live block."""
    return _git(repo_root, "check-ignore", "-q", f"{afkv2_config.CONFIG_DIR}/{afkv2_config.CONFIG_FILE}") is not None


def _config(repo_root):
    config = afkv2_config.read_config(repo_root, with_frontends=False)
    if not config["ok"]:
        raise Refusal(config["error"]["code"], config["error"]["reason"])
    return config


def live_state(repo_root, target=None):
    """{block, proven_here}: the config holds a live block, and its proof ran at a commit of this feature. A proof at
    the branch point counts when the first commit of the feature's first-parent line wrote it (decision D-15), or when git
    ignores the config."""
    live = _config(repo_root).get("live")
    if live is None:
        return {"block": False, "proven_here": False}
    head = live.get("proven_head")
    full = _git(repo_root, "rev-parse", "--verify", "--quiet", f"{head}^{{commit}}") if head else None
    if full is None:
        return {"block": True, "proven_here": False}
    ref = _target_ref(repo_root, target)
    if full in _feature_commits(repo_root, ref):
        return {"block": True, "proven_here": True}
    own = (_git(repo_root, "rev-list", "--reverse", "--first-parent", f"{ref}..HEAD") or "").split()
    first = own[0] if own else None
    return {"block": True, "proven_here": first is not None and _git(repo_root, "rev-parse", f"{first}^") == full
            and (_config_ignored(repo_root) or _proven_head_at(repo_root, first) == head)}


# --- start and sync -----------------------------------------------------------------------------------------------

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


def _ensure_section(log):
    text = Path(log).read_text("utf-8")
    if not re.search(rf"^{re.escape(SECTION)}$", text, re.M):
        write_text(log, text.rstrip("\n") + f"\n\n{SECTION}\n")


def _written(log, session):
    return any(line.startswith(WRITTEN) and line.endswith(f"· session {session}") for line in _section_parts(log)[1])


def _sessions(pages):
    """The sessions with a page document or a proposers state file, oldest first."""
    stems = {path.stem for path in page_documents(pages, DOC_PREFIX)}
    stems |= {path.name[:-len(PROPOSERS_SUFFIX)] for path in Path(pages).glob(f"{DOC_PREFIX}*{PROPOSERS_SUFFIX}")}
    return sorted(stem[len(DOC_PREFIX):] for stem in stems if "." not in stem)


def _new_session(pages):
    stamp = datetime.now(timezone.utc).strftime("%Y%m%d-%H%M%S")
    session, attempt = f"s-{stamp}", 1
    while any((pages / f"{DOC_PREFIX}{session}{suffix}").exists() for suffix in (".json", PROPOSERS_SUFFIX)):
        attempt += 1
        session = f"s-{stamp}-{attempt}"
    return session


def start(argv):
    parser = Parser(add_help=False)
    parser.add_argument("--ticket")
    parser.add_argument("--target")
    args = parser.parse_args(argv)
    if not args.ticket:
        raise Refusal("missing-input", "missing ticket key; the invocation of this skill gives it",
                      missing="ticket key", writer="the invocation of this skill")
    config = _config(None)
    spec_dir = Path(config["spec_folder"]) / ticket_slug(args.ticket)
    for name, writer in WRITERS.items():
        if not (spec_dir / name).is_file():
            raise Refusal("missing-input", f"missing {spec_dir / name}; {writer} writes it", missing=str(spec_dir / name),
                          writer=writer)
    log, pages = spec_dir / "GRILL-LOG.md", spec_dir / "pages"
    _ensure_section(log)
    sessions = _sessions(pages)
    resumed = sessions[-1] if sessions and not _written(log, sessions[-1]) else None
    session = resumed or _new_session(pages)
    doc, raw_file = pages / f"{DOC_PREFIX}{session}.json", pages / f"{DOC_PREFIX}{session}.raw.txt"
    verification, prototype = spec_dir / FILE_NAME, spec_dir / PROTOTYPE_NAME
    return {"ok": True, "ticket": args.ticket, "spec_dir": spec_dir.as_posix(), "prd": (spec_dir / "PRD.md").as_posix(),
            "sdd": (spec_dir / "SDD.md").as_posix(), "log": log.as_posix(),
            "requirement_adrs": (spec_dir / "adr" / "requirements").as_posix(),
            "design_adrs": (spec_dir / "adr" / "design").as_posix(), "verification": verification.as_posix(),
            "verification_exists": verification.is_file(), "prototype": prototype.as_posix(),
            "prototype_exists": prd_files.prototype_chosen(spec_dir, prototype), "doc": doc.as_posix(), "session": session,
            "resume": resumed is not None, "raw_file": raw_file.as_posix(),
            "live": live_state(config["repo_root"], args.target)}


def sync(argv):
    parser = Parser(add_help=False)
    for name in ("--doc", "--log"):
        parser.add_argument(name, required=True)
    args = parser.parse_args(argv)
    for path in (args.doc, args.log):
        if not Path(path).is_file():
            raise Refusal("missing-input", f"missing {path}", missing=str(path))
    doc = read_json(args.doc)
    head, rows, tail = _section_parts(args.log)
    known = {found.group(1) for found in map(NOTE_ROW.match, rows) if found}
    new = [f"- Note: {note['id']} · R{note['round']} · on {note['target']}: {json.dumps(note['text'], ensure_ascii=False)}"
           for note in session_notes(doc) if note["id"] not in known]
    if new:
        _write_section(args.log, head, rows + new, tail)
    return {"ok": True, "notes": len(new), "rows": len(known) + len(new)}


# --- the plan rows ------------------------------------------------------------------------------------------------

def _text(value):
    return isinstance(value, str) and bool(value.strip())


def _marked(doc, card):
    """True when a card of the page is settled by the developer's accept mark; an option letter accepts nothing."""
    return any(item.get("id") == card and item.get("state") == "settled_by_mark"
               and (item.get("settled") or {}).get("by") == "mark"
               and (item.get("settled") or {}).get("signal") == "accept"
               for rnd in (doc or {}).get("rounds") or [] for item in rnd.get("items") or [])


def _keeps_accept(entry, stored):
    """True when the current file holds the same row, so the accept behind its `lower:` status still stands."""
    return stored is not None and all(_cell(entry[field]) == _cell(stored[field]) for field in ACCEPTED_FIELDS)


def _check_row(raw, doc, current):
    """The checked row. `current` holds the rows of the file that this write replaces, by id."""
    where = f"row {raw.get('id') if isinstance(raw, dict) else raw!r}"
    if not isinstance(raw, dict) or not isinstance(raw.get("id"), str) or not ROW_ID.fullmatch(raw["id"]):
        raise Refusal("bad-row", f"{where}: id is `VR-NNN`, 3 digits")
    unknown = sorted(set(raw) - set(FIELDS))
    if unknown:
        raise Refusal("bad-row", f"{where}: unknown fields {unknown}")
    level = raw.get("level")
    if level not in LEVELS:
        raise Refusal("bad-row", f"{where}: level {level!r} is not one of {', '.join(LEVELS)}")
    if raw.get("tier") not in (None, tier_of(level)):
        raise Refusal("tier-mismatch", f"{where}: level {level} is tier {tier_of(level)}, not {raw['tier']!r}")
    for field in TEXT_FIELDS:
        if not _text(raw.get(field)):
            raise Refusal("bad-row", f"{where}: {field} is 1 sentence")
    if isinstance(raw.get("story"), int) and not isinstance(raw["story"], bool):
        raw = {**raw, "story": str(raw["story"])}
    for field in OPTIONAL_FIELDS:
        if raw.get(field) is not None and not _text(raw[field]):
            raise Refusal("bad-row", f"{where}: {field} is text or null")
    criteria = raw.get("criteria")
    if not isinstance(criteria, list) or not all(isinstance(c, str) and CRITERION_ID.fullmatch(c) for c in criteria):
        raise Refusal("bad-row", f"{where}: criteria is a list of `AC-NNN` ids")
    if not criteria and tier_of(level) == "high":
        raise Refusal("bad-row", f"{where}: a high-level row names the criteria it proves")
    status = raw.get("status", "active")
    lower = LOWER.fullmatch(status) if isinstance(status, str) else None
    if not (status == "active" or (isinstance(status, str) and RETIRED.fullmatch(status)) or lower):
        raise Refusal("bad-row", f"{where}: status is `active`, `retired: <why>` or `lower: <from> to <to> · <card>`")
    if lower:
        higher, lowered, card = lower.groups()
        if LEVELS.index(lowered) >= LEVELS.index(higher) or lowered != level:
            raise Refusal("bad-row", f"{where}: `lower:` goes from a higher level to the row's level {level}")
    entry = {"id": raw["id"], "criteria": list(criteria), "story": raw.get("story"), "given": raw["given"].strip(),
            "when": raw["when"].strip(), "then": raw["then"].strip(), "level": level, "tier": tier_of(level),
            "data": raw.get("data"), "environment": raw.get("environment"), "status": status}
    if lower and not _marked(doc, card) and not _keeps_accept(entry, current.get(entry["id"])):
        raise Refusal("lower-level-unmarked", f"{where}: card {card} holds no accept mark of the developer on this page, "
                                              f"and the current {FILE_NAME} does not hold the same row")
    return entry


def _live(entry):
    """An active row, or a `lower:` row the developer accepted."""
    return entry["status"] == "active" or bool(LOWER.fullmatch(entry["status"]))


def _covers_high(entry):
    """An active high-level row, or a `lower:` row from a high level."""
    if entry["status"] == "active":
        return entry["tier"] == "high"
    lower = LOWER.fullmatch(entry["status"])
    return bool(lower) and lower.group(1) in HIGH


def _definitions(prd, prefix):
    """{id: text} of the active ids and the set of retired ids of one PRD family, `AC-` or `WE-`, in file order."""
    active, retired = {}, set()
    for identifier, text in prd_files.definitions(Path(prd).read_text("utf-8")):
        if identifier and identifier.startswith(prefix):
            if RETIRED_TEXT.match(text.strip()):
                retired.add(identifier)
            else:
                active[identifier] = text.strip().lstrip("—").strip()
    return active, retired


def _criteria(prd):
    """(active ids, retired ids) of the PRD's acceptance criteria."""
    active, retired = _definitions(prd, "AC-")
    return list(active), retired


def _check_levels(rows, algorithms):
    """Refuse a live row below the plan levels; a unit row stays live only when a critical algorithm names it."""
    named = {rid for entry in algorithms for rid in entry["rows"]}
    for entry in rows:
        if not _live(entry) or entry["level"] in PLAN_LEVELS:
            continue
        if entry["level"] in ALGORITHM_LEVELS and entry["id"] in named:
            continue
        raise Refusal("level-not-planned", f"row {entry['id']}: a live {entry['level']} row is out of the plan: "
                                           f"{OUT_OF_PLAN[entry['level']]}. Retire it in place with `retired: <why>`")


def _check_algorithms(algorithms, rows):
    if not isinstance(algorithms, list):
        raise Refusal("bad-payload", f"algorithms is a list of {{{', '.join(ALGORITHM_FIELDS)}}}")
    by_id = {entry["id"]: entry for entry in rows}
    checked = []
    for entry in algorithms:
        if (not isinstance(entry, dict) or set(entry) != set(ALGORITHM_FIELDS)
                or not all(_text(entry.get(field)) for field in ALGORITHM_TEXT)
                or not (entry.get("generated") is None or _text(entry["generated"]))
                or not isinstance(entry.get("rows"), list) or not all(isinstance(rid, str) for rid in entry["rows"])):
            raise Refusal("bad-payload", f"algorithm {entry!r}: {{{', '.join(ALGORITHM_FIELDS)}}}, each text, "
                                         f"`generated` text or null, `rows` a list of row ids")
        if not any(rid in by_id and _live(by_id[rid]) for rid in entry["rows"]):
            raise Refusal("algorithm-uncovered", f"algorithm {entry['name'].strip()}: it names no live row")
        checked.append({**{field: entry[field].strip() for field in ALGORITHM_TEXT},
                        "generated": entry["generated"].strip() if entry["generated"] else None,
                        "rows": list(entry["rows"])})
    return [{field: entry[field] for field in ALGORITHM_FIELDS} for entry in checked]


def _check_examples(examples, rows, active, retired):
    """Each active worked example of the PRD maps to a live row, or names its gap and the best alternative."""
    if not isinstance(examples, list):
        raise Refusal("bad-payload", "examples is a list of {example, rows} or {example, gap, alternative}")
    by_id = {entry["id"]: entry for entry in rows}
    checked, seen = [], set()
    for entry in examples:
        mapped = isinstance(entry, dict) and set(entry) == {"example", "rows"} and isinstance(entry.get("rows"), list)
        gap = (isinstance(entry, dict) and set(entry) == {"example", "gap", "alternative"}
               and _text(entry.get("gap")) and _text(entry.get("alternative")))
        if not (mapped or gap) or not isinstance(entry.get("example"), str) or entry["example"] in seen:
            raise Refusal("bad-payload", f"example {entry!r}: {{example, rows}} or {{example, gap, alternative}}, "
                                         f"once per example")
        seen.add(entry["example"])
        if entry["example"] not in active and entry["example"] not in retired:
            raise Refusal("example-unknown", f"{entry['example']} is not a worked example of the PRD")
        if mapped and not any(isinstance(rid, str) and rid in by_id and _live(by_id[rid]) for rid in entry["rows"]):
            raise Refusal("example-uncovered", f"{entry['example']}: its rows {entry['rows']} hold no live row")
        checked.append({"example": entry["example"], "rows": list(entry["rows"]) if mapped else [],
                        "gap": entry["gap"].strip() if gap else None,
                        "alternative": entry["alternative"].strip() if gap else None})
    missing = [example for example in active if example not in seen]
    if missing:
        raise Refusal("example-uncovered", f"{', '.join(missing)}: each active worked example maps to a live row, or "
                                           f"names its gap and the best alternative")
    return checked


def _unsigned(doc):
    """The `signoff` cards of the page that no later card carries and that hold no `sign` mark of the developer."""
    items = [item for rnd in (doc or {}).get("rounds") or [] for item in rnd.get("items") or []]
    carried = {card for item in items for card in item.get("carries") or []}
    return [item.get("id") for item in items if item.get("kind") == "signoff" and item.get("id") not in carried
            and not holds_sign_mark({"state": item.get("state"), "settled": item.get("settled")})]


def _walk(spec_dir, rows, internal, examples):
    """The coverage of each active criterion and each active worked example, by the live rows."""
    criteria, _ = _definitions(Path(spec_dir) / "PRD.md", "AC-")
    found, _ = _definitions(Path(spec_dir) / "PRD.md", "WE-")
    live = [entry for entry in rows if _live(entry)]
    walked = []
    for criterion, text in criteria.items():
        named = [entry for entry in live if criterion in entry["criteria"]]
        state = ("internal" if criterion in internal else
                 "covered" if any(_covers_high(entry) for entry in named) else "gap")
        walked.append({"criterion": criterion, "text": text, "state": state, "why": internal.get(criterion),
                       "rows": named})
    listed = {entry["example"]: entry for entry in examples}
    walked_examples = []
    for example, text in found.items():
        entry = listed.get(example) or {"rows": [], "gap": None, "alternative": None}
        named = [row for row in live if row["id"] in entry.get("rows", [])]
        state = "covered" if named else "named-gap" if entry.get("gap") else "gap"
        walked_examples.append({"example": example, "text": text, "state": state, "rows": named,
                                "gap": entry.get("gap"), "alternative": entry.get("alternative")})
    return walked, walked_examples


def _draft_row(raw):
    """A draft row for the walk, with the defaults `write` would give; no refusal."""
    level = raw.get("level")
    return {**raw, "criteria": [c for c in raw.get("criteria") or [] if isinstance(c, str)],
            "status": raw.get("status", "active"), "tier": tier_of(level)}


def coverage(spec_dir, plan):
    """The walk of a draft plan: every active criterion and worked example with its live rows and its state."""
    if not isinstance(plan, dict):
        raise Refusal("bad-payload", "the plan is one object")
    rows = [_draft_row(raw) for raw in plan.get("rows") or [] if isinstance(raw, dict) and isinstance(raw.get("id"), str)]
    internal = {entry["criterion"]: entry.get("why") for entry in plan.get("internal") or []
                if isinstance(entry, dict) and isinstance(entry.get("criterion"), str)}
    examples = [entry for entry in plan.get("examples") or [] if isinstance(entry, dict) and "example" in entry]
    criteria, walked_examples = _walk(spec_dir, rows, internal, examples)
    return {"ok": True, "criteria": criteria, "examples": walked_examples, "algorithms": plan.get("algorithms") or [],
            "gaps": [entry["criterion"] for entry in criteria if entry["state"] == "gap"]
            + [entry["example"] for entry in walked_examples if entry["state"] == "gap"]}


def _check_internal(internal, known):
    if not isinstance(internal, list):
        raise Refusal("bad-payload", "internal is a list of {criterion, why}")
    exempt = {}
    for entry in internal:
        if (not isinstance(entry, dict) or set(entry) != {"criterion", "why"} or not _text(entry.get("why"))
                or not isinstance(entry.get("criterion"), str)):
            raise Refusal("bad-payload", f"internal entry {entry!r}: {{criterion, why}}")
        if entry["criterion"] not in known:
            raise Refusal("criterion-unknown", f"internal names {entry['criterion']}, which the PRD does not hold")
        exempt[entry["criterion"]] = entry["why"].strip()
    return exempt


def _check_boundaries(boundaries, rows):
    if not isinstance(boundaries, list):
        raise Refusal("bad-payload", "boundaries is a list of {boundary, contract, rows, ticket}")
    by_id = {entry["id"]: entry for entry in rows}
    checked = []
    for entry in boundaries:
        if (not isinstance(entry, dict) or set(entry) != {"boundary", "contract", "rows", "ticket"}
                or not _text(entry.get("boundary")) or not isinstance(entry.get("contract"), bool)
                or not isinstance(entry.get("rows"), list)):
            raise Refusal("bad-payload", f"boundary {entry!r}: {{boundary, contract, rows, ticket}}")
        if not all(isinstance(rid, str) for rid in entry["rows"]):
            raise Refusal("bad-payload", f"boundary {entry['boundary']}: rows is a list of row ids")
        named = [by_id.get(rid) for rid in entry["rows"]]
        if None in named:
            raise Refusal("boundary-uncovered", f"boundary {entry['boundary']}: rows {entry['rows']} name an unknown row")
        active = [row for row in named if _live(row)]
        if entry["contract"] and not any(row["level"] == "contract" for row in active):
            raise Refusal("boundary-uncovered", f"boundary {entry['boundary']}: it has contract tests, so it needs an "
                                                f"active contract row")
        if not entry["contract"] and not (_text(entry.get("ticket")) and any(row["tier"] == "high" for row in active)):
            raise Refusal("boundary-uncovered", f"boundary {entry['boundary']}: no contract test, so it needs a "
                                                f"proposed ticket and an active row at the API level or higher")
        checked.append({**entry, "boundary": entry["boundary"].strip(),
                        "ticket": entry["ticket"].strip() if _text(entry.get("ticket")) else None})
    return checked


def _check_integrations(sdd, boundaries, rows):
    """Each integration of SDD §14 that sees a change has a boundary naming its consumer, with an active row at the API
    level or higher (core/INTEGRATIONS.md)."""
    import design_files
    consumers = design_files.affected_integrations(sdd.read_text("utf-8")) if sdd.is_file() else []
    by_id = {entry["id"]: entry for entry in rows}
    for consumer in consumers:
        named = [entry for entry in boundaries if consumer.lower() in entry["boundary"].lower()]
        live = [by_id[rid] for entry in named for rid in entry["rows"] if rid in by_id and _live(by_id[rid])]
        if not any(row["tier"] == "high" and consumer.lower() in f"{row['given']} {row['when']}".lower() for row in live):
            raise Refusal("integration-uncovered", f"integration {consumer}: it sees a change, so it needs a boundary "
                                                   "that names it, with an active row at the API level or higher whose "
                                                   "given or when names it: the row runs its own calls")


def _app_line(app, doc, repo_root, target, current):
    """The text after `> App: `. `current` is that text in the file that this write replaces, or None."""
    if app == "config":
        if not live_state(repo_root, target)["proven_here"]:
            raise Refusal("live-unproven", "the live block of the repository config was not proven at a commit of "
                                           "this feature: run live_build.py prove, and commit the config unless git ignores it")
        live = _config(repo_root)["live"]
        return f"config · proven at {live['proven_head']} on {live['proven_at']}"
    if isinstance(app, dict) and set(app) == {"none"} and _text(app["none"]):
        line = f"none · {app['none']}"
        if line != current and not _marked(doc, app["none"]):
            raise Refusal("live-unproven", f"`App: none` needs the developer's mark on card {app['none']}")
        return line
    raise Refusal("bad-payload", f"app is \"config\" or {{\"none\": <card id>}}, not {app!r}")


# --- the file -----------------------------------------------------------------------------------------------------

def _cell(value):
    if value is None or value == "" or value == []:
        return EMPTY
    text = ", ".join(value) if isinstance(value, list) else str(value)
    return " ".join(text.split()).replace("|", "\\|")


def _table(header, lines):
    rows = [f"| {' | '.join(header)} |", f"|{'|'.join('---' for _ in header)}|"]
    return "\n".join([*rows, *(f"| {' | '.join(_cell(value) for value in line)} |" for line in lines)])


def _count(number, one, many):
    return f"{number} {one if number == 1 else many}"


def _coverage_line(criteria, examples):
    visible = [entry for entry in criteria if entry["state"] != "internal"]
    covered = sum(entry["state"] == "covered" for entry in visible)
    internal = len(criteria) - len(visible)
    line = (f"> Coverage: {covered} of {len(visible)} user-visible criteria have a live high-level row; "
            f"{_count(internal, 'has', 'have')} no user-visible outcome; ")
    if not examples:
        return line + "the PRD has no active worked example"
    mapped = sum(entry["state"] == "covered" for entry in examples)
    gaps = sum(entry["state"] == "named-gap" for entry in examples)
    return (line + f"{mapped} of {len(examples)} worked examples {'has' if mapped == 1 else 'have'} rows, "
            f"{_count(gaps, 'is', 'are')} a named gap")


def _coverage_lines(criteria):
    lines = []
    for entry in criteria:
        ids = [row["id"] for row in entry["rows"]]
        levels = list(dict.fromkeys(row["level"] for row in entry["rows"]))
        lowered = [row["status"] for row in entry["rows"] if LOWER.fullmatch(row["status"]) and _covers_high(row)]
        proof = (f"no user-visible outcome: {entry['why']}" if entry["state"] == "internal" else
                 f"accepted lower level: {', '.join(lowered)}"
                 if entry["state"] == "covered" and not any(row["status"] == "active" and row["tier"] == "high"
                                                            for row in entry["rows"]) else entry["state"])
        lines.append([entry["criterion"], ids, levels, proof])
    return lines


def _render(ticket, app_line, rows, exempt, boundaries, walked=None, examples=(), algorithms=()):
    today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
    criteria, walked_examples = walked or ([], [])
    return "\n".join([
        f"# Verification plan — {ticket}", "", "> Parent PRD: PRD.md", "> Parent SDD: SDD.md", f"> App: {app_line}",
        "> Proofs: 1", f"> Last updated: {today}", "", f"## {COVERAGE_HEADING}", "", _coverage_line(criteria, walked_examples), "",
        _table(COVERAGE_COLUMNS, _coverage_lines(criteria)), "", f"## {EXAMPLES_HEADING}", "",
        _table(EXAMPLE_COLUMNS, [[entry["example"], entry["rows"], entry["gap"], entry["alternative"]]
                                 for entry in examples]), "", f"## {ALGORITHMS_HEADING}", "",
        _table(ALGORITHM_COLUMNS, [[entry[field] for field in ALGORITHM_FIELDS] for entry in algorithms]), "",
        f"## {ROWS_HEADING}", "",
        _table(COLUMNS, [[row[field] for field in FIELDS] for row in rows]), "", f"## {INTERNAL_HEADING}", "",
        _table(("Criterion", "Why"), list(exempt.items())), "", f"## {BOUNDARIES_HEADING}", "",
        _table(("Boundary", "Contract test", "Rows", "Ticket"),
               [[entry["boundary"], "yes" if entry["contract"] else "no", entry["rows"], entry["ticket"]]
                for entry in boundaries]), ""])


def write_verification(spec_dir, plan, doc, *, repo_root=None, target=None, session=None):
    """Check the plan, then write `<spec_dir>/VERIFICATION.md`; write nothing on a refusal (SDD §6 I-2, I-13)."""
    spec_dir = Path(spec_dir)
    if not isinstance(plan, dict) or not _text(plan.get("ticket")) or not isinstance(plan.get("rows"), list):
        raise Refusal("bad-payload", f"the plan is one object with {', '.join(PLAN_FIELDS)}")
    unknown = sorted(set(plan) - set(PLAN_FIELDS))
    if unknown:
        raise Refusal("bad-payload", f"unknown plan fields {unknown}")
    path = spec_dir / FILE_NAME
    current = read_verification(path) if path.is_file() else {"rows": [], "app": None}
    stored = {entry["id"]: entry for entry in current["rows"]}
    rows = [_check_row(raw, doc, stored) for raw in plan["rows"]]
    ids = [row["id"] for row in rows]
    repeated = sorted({rid for rid in ids if ids.count(rid) > 1})
    if repeated:
        raise Refusal("bad-row", f"ids repeat: {', '.join(repeated)}")
    dropped = [rid for rid in stored if rid not in ids]
    if dropped:
        raise Refusal("row-dropped", f"{', '.join(dropped)} stand in {path}: retire a row in place, never drop it")
    active, retired = _criteria(spec_dir / "PRD.md")
    for row in rows:
        unknown = [c for c in row["criteria"] if c not in active and c not in retired]
        if unknown:
            raise Refusal("criterion-unknown", f"row {row['id']}: {', '.join(unknown)} is not in the PRD")
        stale = [c for c in row["criteria"] if c in retired]
        if stale and not row["status"].startswith("retired:"):
            raise Refusal("criterion-retired", f"row {row['id']}: {', '.join(stale)} is retired in the PRD")
    algorithms = _check_algorithms(plan.get("algorithms", []), rows)
    _check_levels(rows, algorithms)
    exempt = _check_internal(plan.get("internal", []), set(active) | retired)
    covered = {c for row in rows if _covers_high(row) for c in row["criteria"]}
    missing = [c for c in active if c not in exempt and c not in covered]
    if missing:
        raise Refusal("ac-no-high-row", f"{', '.join(missing)} has a user-visible outcome and no active high-level row",
                      criteria=missing)
    boundaries = _check_boundaries(plan.get("boundaries", []), rows)
    _check_integrations(spec_dir / "SDD.md", boundaries, rows)
    examples = _check_examples(plan.get("examples", []), rows, *_definitions(spec_dir / "PRD.md", "WE-"))
    unsigned = _unsigned(doc)
    if unsigned:
        raise Refusal("section-unsigned", f"{', '.join(unsigned)}: a section card settles only by the developer's "
                                          f"`sign` mark")
    walked = _walk(spec_dir, rows, exempt, examples)
    root = Path(repo_root) if repo_root else Path(_config(spec_dir)["repo_root"])
    app_line = _app_line(plan.get("app"), doc, root, target, current["app"])
    index = spec_dir / "INDEX.md"
    if index.is_file() and not any(line.startswith("|") for line in index.read_text("utf-8").splitlines()):
        raise Refusal("bad-index", f"{index} has no artifact table")
    write_text(path, _render(plan["ticket"].strip(), app_line, rows, exempt, boundaries, walked, examples, algorithms))
    if index.is_file():
        prd_files.set_row(index, INDEX_ROW, FILE_NAME, "draft")
    session = session or ((doc or {}).get("session") or {}).get("id")
    log = spec_dir / "GRILL-LOG.md"
    if session and log.is_file():
        _ensure_section(log)
        head, lines, tail = _section_parts(log)
        today = datetime.now(timezone.utc).strftime("%Y-%m-%d")
        _write_section(log, head, [*lines, f"{WRITTEN} {today} · session {session}"], tail)
    return {"ok": True, "verification": path.as_posix(), "rows": len(rows),
            "high": sum(row["tier"] == "high" for row in rows), "index_missing": not index.is_file()}


def _cells(line):
    return [cell.strip().replace("\\|", "|") for cell in CELL_SPLIT.split(line.strip().strip("|"))]


def _section_table(markdown, heading):
    """The header and the body rows of the first table under `## heading`, or None without the section."""
    found = re.search(rf"^## {re.escape(heading)}\n(.*?)(?=^## |\Z)", markdown, re.S | re.M)
    if not found:
        return None
    lines = [line for line in found.group(1).splitlines() if line.strip().startswith("|")]
    if len(lines) < 2:
        return [], []
    return _cells(lines[0]), [_cells(line) for line in lines[2:]]


def _optional_table(markdown, heading, columns):
    """The rows of an optional section as dicts by column name; [] without the section."""
    table = _section_table(markdown, heading)
    if not table:
        return []
    header, body = table
    return [{name: (None if values.get(name, EMPTY) == EMPTY else values.get(name)) for name in columns}
            for values in (dict(zip(header, cells)) for cells in body)]


def read_verification(path):
    """Every part of VERIFICATION.md: {rows, internal, boundaries, examples, algorithms, app}, in the shapes of the
    plan file, and `app` as the text after `> App: `, or None. A file written before a section existed reads it as []."""
    path = Path(path)
    try:
        markdown = path.read_text("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal("unreadable", f"{path}: {error}") from error
    internal = [{"criterion": entry["Criterion"], "why": entry["Why"]}
                for entry in _optional_table(markdown, INTERNAL_HEADING, ("Criterion", "Why"))]
    boundaries = [{"boundary": entry["Boundary"], "contract": entry["Contract test"] == "yes",
                   "rows": [rid.strip() for rid in (entry["Rows"] or "").split(",") if rid.strip()],
                   "ticket": entry["Ticket"]}
                  for entry in _optional_table(markdown, BOUNDARIES_HEADING, ("Boundary", "Contract test", "Rows", "Ticket"))]
    examples = [{"example": entry["Example"], "rows": _ids(entry["Rows"]), "gap": entry["Gap"],
                 "alternative": entry["Alternative"]}
                for entry in _optional_table(markdown, EXAMPLES_HEADING, EXAMPLE_COLUMNS)]
    algorithms = [{**{field: entry[column] for field, column in zip(ALGORITHM_FIELDS, ALGORITHM_COLUMNS)},
                   "rows": _ids(entry["Rows"])}
                  for entry in _optional_table(markdown, ALGORITHMS_HEADING, ALGORITHM_COLUMNS)]
    app = re.search(r"^> App: (.+)$", markdown, re.M)
    return {"rows": _read_rows(path, markdown), "internal": internal, "boundaries": boundaries,
            "examples": examples, "algorithms": algorithms, "app": app.group(1).strip() if app else None}


def _ids(cell):
    return [rid.strip() for rid in (cell or "").split(",") if rid.strip()]


def read_rows(path):
    """The plan rows of VERIFICATION.md, read by header name: one dict per row with the keys of FIELDS."""
    return read_verification(path)["rows"]


def _read_rows(path, markdown):
    table = _section_table(markdown, ROWS_HEADING)
    if table is None:
        raise Refusal("bad-verification", f"{path} has no `## {ROWS_HEADING}` section")
    header, body = table
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        raise Refusal("bad-verification", f"{path}: the plan rows table has no column {', '.join(missing)}")
    rows = []
    for cells in body:
        values = dict(zip(header, cells))
        entry = {field: (None if values.get(column, EMPTY) == EMPTY else values.get(column))
                 for field, column in zip(FIELDS, COLUMNS)}
        entry["criteria"] = [c.strip() for c in (entry["criteria"] or "").split(",") if c.strip()]
        rows.append(entry)
    return rows


def write(argv):
    parser = Parser(add_help=False)
    for name in ("--spec-dir", "--plan", "--doc"):
        parser.add_argument(name, required=True)
    parser.add_argument("--target")
    args = parser.parse_args(argv)
    return write_verification(args.spec_dir, read_json(args.plan), read_json(args.doc), target=args.target)


def coverage_verb(argv):
    parser = Parser(add_help=False)
    for name in ("--spec-dir", "--plan"):
        parser.add_argument(name, required=True)
    args = parser.parse_args(argv)
    return coverage(args.spec_dir, read_json(args.plan))


VERBS = {"start": start, "sync": sync, "coverage": coverage_verb, "write": write}


def main(argv):
    if not argv or argv[0] not in VERBS:
        raise Refusal("usage", f"the verbs are {', '.join(VERBS)}", 2)
    return VERBS[argv[0]](argv[1:])


if __name__ == "__main__":
    sys.exit(serve(main))
