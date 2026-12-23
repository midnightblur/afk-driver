"""The plan check: `check_plan.py <plan folder>`. It answers one JSON object and writes nothing.

Exit 0: `{"ok": true, "subtasks": [...], "division": {"approved", "date"}, "base": ...}`.
Exit 1: `{"ok": false, "error": {"code": "plan-check-failed", "reason", "failures": [{"code", "where", "reason"}]}}`,
with every failure listed. Exit 2: the folder, PLAN.md or a contract cannot be read.

Rule codes:
  A-UNKNOWN-PRODUCER, A-FORWARD, A-NOT-PRODUCED, A-COLLISION  the contract graph
  B-GENERIC, B-SHORT, B-AMBIGUOUS                             the anchor quality
  SYNTAX, MATERIALIZED-SEAM, TRACKER                          the shape of the plan
  bad-contract, no-tracker, no-contract, unknown-blocker,     the shape of the plan, in the start gate's codes
  blocked-by-cycle, v1-plan, bad-approval
  gate-cannot-run, bad-not-applicable                         a gate the repository cannot run
  live-not-applicable                                         on a `> Rules: 2` plan, `not applicable:` on a live tier
  check-path-unowned                                          a check path with no owner in the chain
  bad-rules                                                   a `> Rules:` line that reads neither 1 nor 2
  app-none-unmarked                                           a `> App: none · <card>` line that VERIFICATION.md does not hold

On a `> Rules: 2` plan (design ADR-0003; `rules_of` of `plan_contract.py` is the one switch) the plan rows of
VERIFICATION.md, beside the `## Parent PRD` of the contracts on the base, and the `Plan row` column of each contract:
  missing-input, bad-verification                             VERIFICATION.md is absent or unreadable
  row-unknown                                                 a contract names a plan row VERIFICATION.md does not hold
  row-unowned, row-two-owners                                 a live low row has no owner, or a row has 2 or more
  row-no-test-subtask                                         a live high row is not in 1 subtask that names only high rows
  ac-no-high-row, row-on-retired-ac                           a user-visible criterion has no high row; a live row names a retired one
  contract-row-missing                                        no `Plan row` column, or a test row (any tier but static) names none
  lower-level-unmarked                                        a contract tier below the level of its plan row
A live row is `active`, or `lower:` (the developer accepted the lower level).

A plan without the division line passes: `division.approved` is false, and `/afkv2:autopilot` reads the line
itself. `base` names what the anchors and the check paths were compared with: on a run branch that is the
feature branch, because the run branch holds no code.

Lockstep copies of `start_gate.py` in `/afkv2:autopilot`, not imported; `test_to_subtasks.py` compares them:
`NOT_APPLICABLE`, `is_not_applicable`, `LIVE_TIERS`, `SPAN`, `PROGRAM`, the rule of `_programs`, `RUN_SUFFIX`,
the division line, its date check, and `_v1_failures` (of `_v1_signs`, with no run-branch sign, which reads the
checkout and not the plan). Lockstep copies of `plan_contract.py` there: `NO_ID`, `read_tracker` (of `_tracker_table`
and `read_tracker`) and `cycle_of`, whose failure codes `contracts_of` in `start_gate.py` names. `plan_contract.py`
holds a copy of the contract headings.
"""

from __future__ import annotations

import json
import re
import shutil
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from datetime import date
from functools import cached_property
from pathlib import Path

SKILL = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(SKILL.parent / "use-lavish" / "scripts"))

from grill_common import EXIT_UNREADABLE, Parser, Refusal, serve  # noqa: E402

sys.path.insert(0, str(SKILL / "scripts"))

from to_subtasks_v1_facts import V1_HEADER_MARK  # noqa: E402

sys.path.insert(0, str(SKILL.parent / "autopilot" / "scripts"))

from plan_contract import rules_of  # noqa: E402

FORMAT_FILE = SKILL / "SUBTASK-CONTRACT.md"
TEMPLATE = re.compile(r"^```markdown contract-template\n(.*?)^```$", re.S | re.M)
OPTIONAL_MARK = "<optional"
HEADING = re.compile(r"## (.+?)\s*")
FENCE = re.compile(r"\s*(```|~~~)")
SEPARATOR = re.compile(r":?-+:?")
SUBTASK_FILE = re.compile(r"^(\d{4})-[a-z0-9][a-z0-9-]*\.md$")
CONSUMES_LINE = re.compile(r"(\d{4}-[a-z0-9][a-z0-9-]*)\s+(.*)")
GENERIC_ANCHORS = {"class", "interface", "void", "function", "def", "method", "struct", "enum", "type", "record"}
MIN_ANCHOR = 12
V1_SEAM_MARK = "[materialized]"
RUN_SUFFIX = "-run"
DIVISION_MARK = "> Division:"
APPROVAL_TEXT = "> Division: approved "
APPROVAL = re.compile(re.escape(APPROVAL_TEXT) + r"(\d{4}-\d{2}-\d{2})\s*")
GIT_LIMIT_S = 60
NOT_APPLICABLE = "not applicable:"
LIVE_TIERS = {"api", "e2e", "browser", "e2e/browser", "ui-e2e", "acceptance"}
AFTER_MERGE = "After merge"
SPAN = re.compile(r"`([^`]+)`")
PROGRAM = re.compile(r"[a-z0-9][\w.-]*")
SKIP_WORDS = {"", "-", "—", "n/a", "na", "none", "skip", "skipped"}
APP_MARK = "> App:"
NO_APP = {"", "none"}
APP_CONFIG = "config"
NO_APP_MARK = "·"
CONFIG_FILE = ".afkv2/config.json"
QUOTED = re.compile(r"\"[^\"]*\"|'[^']*'")
FILE_NAME = re.compile(r"[A-Za-z_][\w-]*\.[a-z][a-z0-9]{0,4}")
NOT_A_PATH = re.compile(r"^[-/~]|^[A-Za-z]:|^origin/|://|[\"'<>{}$%=|&]")
WILDCARD = re.compile(r"[*?]")
NEXT_IS_NO_PATH = {">", ">>", "2>", "-m"}
NO_ID = {"none", "(none)", "-", "—"}
TRACKER_HEADING = "## Progress tracker"
TIER_COLUMN, PLAN_ROW_COLUMN, CHECK_COLUMN, PROVES_COLUMN = "Tier", "Plan row", "Check", "Proves"
VERIFICATION = "VERIFICATION.md"
VERIFY = "/afkv2:propose-verification"
NO_PLAN_ROW_TIERS = {"static", "unit"}  # the build gate and test-first work; VERIFICATION.md plans neither
TIER_ALIASES = {"e2e": "ui-e2e", "browser": "ui-e2e", "e2e/browser": "ui-e2e"}


def failure(code, where, reason, **extra):
    return {"code": code, "where": where, "reason": reason, **extra}


def read_text(path):
    try:
        return Path(path).read_bytes().decode("utf-8").replace("\r\n", "\n")
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal("unreadable", f"cannot read {path}: {error}", EXIT_UNREADABLE) from error


def sections_of(text):
    """Each `## ` heading outside a code fence, with the text under it."""
    found, name, lines, fenced = {}, None, [], False
    for line in text.splitlines():
        if FENCE.match(line):
            fenced = not fenced
        heading = None if fenced else HEADING.fullmatch(line)
        if heading:
            if name is not None:
                found[name] = "\n".join(lines).strip()
            name, lines = heading.group(1), []
        elif name is not None:
            lines.append(line)
    if name is not None:
        found[name] = "\n".join(lines).strip()
    return found


def contract_sections():
    """(required, optional) headings, from the one file that states them."""
    template = TEMPLATE.search(read_text(FORMAT_FILE))
    if not template:
        raise Refusal("unreadable", f"{FORMAT_FILE} has no contract template", EXIT_UNREADABLE)
    lines = template.group(1).splitlines()
    required, optional = [], []
    for index, line in enumerate(lines):
        if line.startswith("## "):
            target = optional if lines[index + 1].startswith(OPTIONAL_MARK) else required
            target.append(line[3:].strip())
    return tuple(required), tuple(optional)


def split_cells(line):
    """The cells of one table line. A `|` inside a code span stays in its cell."""
    cells, cell, in_code = [], [], False
    for char in line.strip().strip("|"):
        if char == "`":
            in_code = not in_code
        if char == "|" and not in_code:
            cells.append("".join(cell).strip())
            cell = []
        else:
            cell.append(char)
    cells.append("".join(cell).strip())
    return cells


def table_rows(text):
    """The rows of the first table in `text`, header first, with no separator line."""
    rows = []
    for line in text.splitlines():
        if not line.lstrip().startswith("|"):
            if rows:
                break
            continue
        cells = split_cells(line)
        if not all(SEPARATOR.fullmatch(cell) for cell in cells):
            rows.append(cells)
    return rows


def split_anchor(text):
    """(file, anchor) of `<file>#<anchor> — words`; the first `#` ends the file, and ` — ` ends the anchor."""
    path, mark, anchor = text.split(" — ", 1)[0].strip().partition("#")
    return (path.strip(), anchor.strip()) if mark and path.strip() and anchor.strip() else None


@dataclass(frozen=True)
class Subtask:
    id: str
    rank: int
    sections: dict

    def bullets(self, name):
        return [line[2:].strip() for line in self.sections.get(name, "").splitlines() if line.startswith("- ")]

    @property
    def blocked_by(self):
        ids = (bullet.split()[0] for bullet in self.bullets("Blocked by"))
        return [item for item in ids if item.lower() not in NO_ID]

    @property
    def scope(self):
        """The globs of `## Scope`, without a backtick or the words after the glob."""
        cut = (bullet.split(" #")[0].split(" — ")[0].strip().strip("`") for bullet in self.bullets("Scope"))
        return [glob for glob in cut if glob and not glob.startswith("#")]


def verification_rows(subtask):
    """Each `## Verification` row as {tier, plan_row, check, proves}, read by header name; None when the table has
    no `Tier` or `Check` column. The check column is the one whose header starts with `Check`."""
    table = table_rows(subtask.sections.get("Verification", ""))
    names = table[0] if table else []
    tier = names.index(TIER_COLUMN) if TIER_COLUMN in names else None
    check = next((index for index, name in enumerate(names) if name.startswith(CHECK_COLUMN)), None)
    if tier is None or check is None:
        return None
    columns = {"tier": tier, "check": check, "plan_row": names.index(PLAN_ROW_COLUMN) if PLAN_ROW_COLUMN in names else None,
               "proves": names.index(PROVES_COLUMN) if PROVES_COLUMN in names else None}
    return [{field: row[index] if index is not None and index < len(row) else None for field, index in columns.items()}
            for row in table[1:] if len(row) > max(tier, check)]


def contract_paths(plan):
    """The contract files of a plan folder, in rank order."""
    return sorted(path for path in Path(plan).iterdir() if SUBTASK_FILE.match(path.name))


def read_subtasks(plan):
    return [Subtask(path.stem, int(SUBTASK_FILE.match(path.name).group(1)), sections_of(read_text(path)))
            for path in contract_paths(plan)]


def _header_lines(plan_text):
    """The PLAN.md lines above the first `## ` heading."""
    header = []
    for line in plan_text.splitlines():
        if line.startswith("## "):
            break
        header.append(line)
    return header


def division_of(plan_text):
    """({"approved", "date"}, failures) from the header of PLAN.md."""
    lines = [line for line in _header_lines(plan_text) if line.startswith(DIVISION_MARK)]
    if not lines:
        return {"approved": False, "date": None}, []
    match = APPROVAL.fullmatch(lines[0])
    if len(lines) > 1 or not match:
        return {"approved": False, "date": None}, [failure(
            "bad-approval", "PLAN.md", f"the header needs one `{DIVISION_MARK}` line with the word approved and a date; it has: {lines}")]
    try:
        date.fromisoformat(match.group(1))
    except ValueError:
        return {"approved": False, "date": None}, [failure("bad-approval", "PLAN.md", f"the approval date {match.group(1)} is no date")]
    return {"approved": True, "date": match.group(1)}, []


def _git(cwd, *args):
    """git's stdout as bytes, or None when git refuses or gives no answer in time."""
    try:
        done = subprocess.run(["git", *args], cwd=cwd, capture_output=True, stdin=subprocess.DEVNULL, timeout=GIT_LIMIT_S)
    except (OSError, subprocess.TimeoutExpired):
        return None
    return done.stdout if done.returncode == 0 else None


def _folder_of(glob):
    """The literal folder a glob starts from; a path with no wildcard is itself."""
    wildcard = WILDCARD.search(glob)
    return glob if not wildcard else glob[:wildcard.start()].rpartition("/")[0]


def _glob_regex(glob):
    parts, index = [], 0
    while index < len(glob):
        if glob.startswith("**/", index):
            parts.append("(?:.*/)?")
            index += 3
        elif glob.startswith("**", index):
            parts.append(".*")
            index += 2
        else:
            parts.append({"*": "[^/]*", "?": "[^/]"}.get(glob[index], re.escape(glob[index])))
            index += 1
    return re.compile("".join(parts))


def scope_owns(glob, path):
    """True when a Scope glob holds the path, or the path is a folder or a glob around that Scope."""
    regex, root = _glob_regex(glob), _folder_of(glob)
    if WILDCARD.search(path):
        folder = _folder_of(path)
        return root == folder or root.startswith(f"{folder}/") or bool(regex.fullmatch(f"{folder}/x"))
    return bool(regex.fullmatch(path)) or root == path or root.startswith(f"{path}/")


class Base:
    """The code a plan stands on: the feature branch of a run branch, else the enclosing work tree."""

    def __init__(self, plan):
        self.plan = Path(plan)

    def _line(self, *args):
        out = _git(self.plan, *args)
        return out.decode("utf-8", "replace").strip() if out else None

    @cached_property
    def source(self):
        """("ref", name), ("tree", folder) or (None, None)."""
        branch = self._line("rev-parse", "--abbrev-ref", "HEAD")
        if branch and branch.endswith(RUN_SUFFIX):
            feature = branch[:-len(RUN_SUFFIX)]
            for ref in (f"refs/heads/{feature}", f"refs/remotes/origin/{feature}"):
                if self._line("rev-parse", "--verify", "--quiet", ref):
                    return "ref", ref
            return None, None
        top = self._line("rev-parse", "--show-toplevel")
        return ("tree", top) if top else (None, None)

    @property
    def name(self):
        return self.source[1]

    @cached_property
    def _tree(self):
        """Every file and folder of the feature branch."""
        out = _git(self.plan, "ls-tree", "-r", "-z", "--full-tree", "--name-only", self.source[1]) or b""
        found = set()
        for name in out.decode("utf-8", "replace").split("\0"):
            while name and name not in found:
                found.add(name)
                name = name.rpartition("/")[0]
        return found

    def has(self, path):
        """True when the file or folder, or the folder a glob starts from, is already in the base."""
        kind, where = self.source
        literal = _folder_of(path)
        if kind == "ref":
            return literal in self._tree
        return bool(kind and literal) and (Path(where) / literal).exists()

    def read(self, path):
        """The text of a file of the base, or None when it has no such file."""
        kind, where = self.source
        if kind == "ref":
            out = _git(self.plan, "show", f"{where}:{path}")
            return out.decode("utf-8", "replace").replace("\r\n", "\n") if out is not None else None
        target = Path(where) / path if kind else None
        return target.read_text("utf-8", "replace") if target and target.is_file() else None

    def read_ignored(self, path):
        """The text of a file that git ignores in the worktree of the feature branch, or None. No branch holds such a file."""
        for block in (self._line("worktree", "list", "--porcelain") or "").split("\n\n"):
            lines = block.splitlines()
            if f"branch {self.name}" in lines:
                target = Path(lines[0].removeprefix("worktree ")) / path
                ignored = target.is_file() and _git(target.parent, "check-ignore", "-q", target.name) is not None
                return target.read_text("utf-8", "replace") if ignored else None
        return None


def _anchor_failures(where, path, anchor, base):
    failures = []
    if anchor.lower() in GENERIC_ANCHORS:
        failures.append(failure("B-GENERIC", where, f"the anchor {anchor!r} is a bare keyword"))
    if len(anchor) < MIN_ANCHOR:
        failures.append(failure("B-SHORT", where, f"the anchor {anchor!r} is shorter than {MIN_ANCHOR} characters"))
    text = base.read(path)
    if text is not None and text.count(anchor) >= 2:
        failures.append(failure("B-AMBIGUOUS", where, f"the anchor {anchor!r} matches {text.count(anchor)} times in {path}"))
    return failures


def _without_seam_mark(raw, where, failures):
    if not raw.endswith(V1_SEAM_MARK):
        return raw
    failures.append(failure("MATERIALIZED-SEAM", where, f"this format has no materialized seams: {raw!r}"))
    return raw[:-len(V1_SEAM_MARK)].strip()


def _consumer_failures(subtask, ranks, produced):
    failures, where = [], f"{subtask.id}.md"
    for raw in subtask.bullets("Consumes"):
        raw = _without_seam_mark(raw, where, failures)
        line = CONSUMES_LINE.match(raw)
        reference = split_anchor(line.group(2)) if line else None
        if reference is None:
            failures.append(failure("SYNTAX", where, f"a `## Consumes` line reads `<producer id> <file>#<anchor> — <what>`: {raw!r}"))
            continue
        producer = line.group(1)
        if producer not in ranks:
            failures.append(failure("A-UNKNOWN-PRODUCER", where, f"it consumes from {producer}, which is not a subtask of this plan"))
            continue
        if ranks[producer] >= subtask.rank:
            failures.append(failure("A-FORWARD", where, f"it consumes from {producer}, which does not come earlier"))
        if producer not in produced.get(reference, []):
            failures.append(failure("A-NOT-PRODUCED", where, f"{reference[0]}#{reference[1]} is not in `## Produces` of {producer}"))
    return failures


def _graph_failures(subtasks, base):
    failures, produced = [], {}
    for subtask in subtasks:
        where = f"{subtask.id}.md"
        for raw in subtask.bullets("Produces"):
            raw = _without_seam_mark(raw, where, failures)
            reference = split_anchor(raw)
            if reference is None:
                failures.append(failure("SYNTAX", where, f"a `## Produces` bullet reads `<file>#<anchor> — <contract>`: {raw!r}"))
                continue
            produced.setdefault(reference, []).append(subtask.id)
            failures.extend(_anchor_failures(where, *reference, base))
    for (path, anchor), owners in produced.items():
        if len(set(owners)) > 1:
            failures.append(failure("A-COLLISION", "PLAN.md", f"{path}#{anchor} is produced by {', '.join(owners)}"))
    ranks = {subtask.id: subtask.rank for subtask in subtasks}
    for subtask in subtasks:
        failures.extend(_consumer_failures(subtask, ranks, produced))
    return failures


def _section_failures(subtasks):
    required, optional = contract_sections()
    failures = []
    for subtask in subtasks:
        where = f"{subtask.id}.md"
        failures += [failure("bad-contract", where, f"no section `## {name}`") for name in required if name not in subtask.sections]
        failures += [failure("bad-contract", where, f"section `## {name}` is not in the contract format")
                     for name in subtask.sections if name not in required + optional]
        if "Verification" in subtask.sections and verification_rows(subtask) is None:
            failures.append(failure("bad-contract", where, f"`## Verification` has no table with the columns `{TIER_COLUMN}` and `{CHECK_COLUMN}`"))
    return failures


def read_rows(plan_text):
    """Each tracker row as (subtask id, status), or None when PLAN.md has no table with `Subtask` and `Status` under the heading."""
    lines = plan_text.split("\n")
    start = next((index for index, line in enumerate(lines) if line.strip() == TRACKER_HEADING), None)
    if start is None:
        return None
    for index in range(start + 1, len(lines)):
        if lines[index].startswith("## "):
            return None
        if lines[index].lstrip().startswith("|"):
            cells = split_cells(lines[index])
            if "Subtask" not in cells or "Status" not in cells:
                return None
            id_column, status_column = cells.index("Subtask"), cells.index("Status")
            rows = []
            for line in lines[index + 1:]:
                if not line.lstrip().startswith("|"):
                    break
                row = split_cells(line)
                if not all(SEPARATOR.fullmatch(cell) for cell in row) and len(row) > max(id_column, status_column):
                    rows.append((row[id_column], row[status_column]))
            return rows
    return None


def read_tracker(plan_text):
    """The subtask id of each tracker row, or None as `read_rows` answers."""
    rows = read_rows(plan_text)
    return None if rows is None else [subtask for subtask, _status in rows]


def _tracker_failures(plan_text, subtasks):
    tracked = read_tracker(plan_text)
    if tracked is None:
        return [failure("no-tracker", "PLAN.md", f"`{TRACKER_HEADING}` has no table with the columns `Subtask` and `Status`")]
    files = [subtask.id for subtask in subtasks]
    return ([failure("no-contract", item, f"the tracker row {item} has no contract file") for item in tracked if item not in files]
            + [failure("TRACKER", f"{item}.md", "this contract has no tracker row") for item in files if item not in tracked]
            + [failure("unknown-blocker", subtask.id, f"`## Blocked by` names {blocker}, which has no tracker row")
               for subtask in subtasks for blocker in subtask.blocked_by if blocker not in tracked])


def cycle_of(subtasks):
    """A subtask that waits on itself through the `## Blocked by` graph, or None."""
    waits = {subtask.id: subtask.blocked_by for subtask in subtasks}
    for start in waits:
        seen, todo = set(), list(waits[start])
        while todo:
            item = todo.pop()
            if item == start:
                return start
            if item not in seen:
                seen.add(item)
                todo.extend(waits.get(item, ()))
    return None


def _cycle_failures(subtasks):
    loop = cycle_of(subtasks)
    return [failure("blocked-by-cycle", loop, "this subtask waits on itself through `## Blocked by`")] if loop else []


def _v1_failures(plan, plan_text):
    """Each sign in the plan's own files that the folder was cut for v1."""
    failures = [failure("v1-plan", "PLAN.md", f"the PLAN.md header names `{V1_HEADER_MARK}`")
                for line in _header_lines(plan_text) if V1_HEADER_MARK in line]
    return failures + [failure("v1-plan", path.name, "this file holds a materialized seam")
                       for path in sorted(Path(plan).glob("*.md")) if path.name != "PLAN.md" and V1_SEAM_MARK in read_text(path)]


def check_paths(cell):
    """Each repository path in the code spans of a check cell. The first word of a span is a path only with a `/`."""
    paths = []
    for span in SPAN.findall(cell):
        words = QUOTED.sub(" ", span).split()
        for index, raw in enumerate(words):
            if index and words[index - 1] in NEXT_IS_NO_PATH:
                continue
            word = raw.rstrip(";,").replace("\\", "/").removeprefix("./")
            if NOT_A_PATH.search(word):
                continue
            if "/" in word or (index and FILE_NAME.fullmatch(word)):
                paths.append(word.rstrip("/"))
    return list(dict.fromkeys(paths))


def _programs(cell):
    """The program of each code span that reads as a command: 2 or more words, a lower-case name first."""
    for span in SPAN.findall(cell):
        words = span.split()
        if len(words) >= 2 and PROGRAM.fullmatch(words[0]):
            yield words[0]


def is_not_applicable(cell):
    return cell.startswith(NOT_APPLICABLE) and bool(cell[len(NOT_APPLICABLE):].strip())


def _means_not_applicable(cell):
    """True when a cell says in any words that the row does not apply."""
    return re.sub(r"[^a-z]", "", cell.lower()).startswith("notapplicable") or cell.strip().lower() in SKIP_WORDS


def _app_line(plan_text):
    """The text after `> App:` in the header, or None."""
    for line in _header_lines(plan_text):
        if line.startswith(APP_MARK):
            return line[len(APP_MARK):].strip()
    return None


def _app_of(plan_text):
    """The value of the `> App:` header line; None when the repository has no app."""
    value = _app_line(plan_text)
    if value is None or value.partition(NO_APP_MARK)[0].strip().lower() in NO_APP:
        return None
    return value


def no_app_card(plan_text):
    """The card of a `> App: none · <card>` line: the developer accepted a build with no live app. Else None."""
    head, mark, card = (_app_line(plan_text) or "").partition(NO_APP_MARK)
    return (card.strip() or None) if mark and head.strip().lower() == "none" else None


def _unproven_live(app, base):
    """For `> App: config`, why the repository config on the base holds no proven live block; else None."""
    if app != APP_CONFIG:
        return None
    try:
        live = json.loads(base.read(CONFIG_FILE) or base.read_ignored(CONFIG_FILE) or "{}").get("live")
    except (ValueError, AttributeError):
        live = None
    if isinstance(live, dict) and live.get("proven_head"):
        return None
    return (f"the `{APP_MARK} {APP_CONFIG}` line needs a proven live block (`live` with `proven_head`) in {CONFIG_FILE} "
            f"on {base.name or 'the repository'}, or in the worktree of that branch when git ignores the file")


def _chain_of(subtask, by_id):
    """The subtask and every subtask it waits on, directly or through another one."""
    chain, todo = {}, [subtask.id]
    while todo:
        item = todo.pop()
        if item in by_id and item not in chain:
            chain[item] = by_id[item]
            todo.extend(by_id[item].blocked_by)
    return chain.values()


def live_not_applicable(where):
    """The refusal of `not applicable:` on a live tier of a `> Rules: 2` plan (PRD AC-029; SDD §6 I-4)."""
    return failure("live-not-applicable", where, f"a `> Rules: 2` plan never skips a live level with `{NOT_APPLICABLE}`; only the developer accepts a lower level, as a `lower:` row of VERIFICATION.md")


def _row_failures(where, tier, cell, app, unproven, owners, base, rules=1, no_app=None):
    if is_not_applicable(cell):
        return [live_not_applicable(where)] if rules == 2 and tier in LIVE_TIERS else []
    if _means_not_applicable(cell):
        return [failure("bad-not-applicable", where, f"write the cell as `{NOT_APPLICABLE} <reason>`, with these exact words and a reason")]
    fix = f"mark the row `{NOT_APPLICABLE} <reason>`, or slice again"
    failures = []
    if tier in LIVE_TIERS and not app and not (rules == 2 and no_app):
        failures.append(failure("gate-cannot-run", where, f"this tier needs a running app, and the `{APP_MARK}` line of PLAN.md names none",
                                next=f"{fix}, or name the app in the `{APP_MARK}` line"))
    if unproven and tier in LIVE_TIERS:
        failures.append(failure("gate-cannot-run", where, unproven, next="prove the live build with `/afkv2:propose-verification`"))
    failures += [failure("gate-cannot-run", where, f"the command `{program}` is not on the PATH", next=fix)
                 for program in dict.fromkeys(_programs(cell)) if not shutil.which(program)]
    failures += [failure("check-path-unowned", where, f"no Scope in the chain of this subtask owns `{path}`, and it is not in {base.name or 'the repository'}",
                         next="add the path to the Scope of this subtask or of one it waits on, or add `## Blocked by` on its owner")
                 for path in check_paths(cell)
                 if not any(scope_owns(glob, path) for glob in owners) and not base.has(path)]
    return failures


def _gate_failures(subtasks, plan_text, base):
    app, by_id, rules = _app_of(plan_text), {subtask.id: subtask for subtask in subtasks}, rules_of(plan_text)
    no_app, unproven = no_app_card(plan_text), _unproven_live(app, base)
    finished = {subtask for subtask, status in read_rows(plan_text) or [] if status == "done"}
    failures = []
    for subtask in subtasks:
        if subtask.id in finished or AFTER_MERGE in subtask.sections:
            continue
        owners = [glob for item in _chain_of(subtask, by_id) for glob in item.scope]
        for row in verification_rows(subtask) or []:
            tier = row["tier"].strip("` ").lower()
            failures += _row_failures(f"{subtask.id} tier {tier}", tier, row["check"], app, unproven, owners, base, rules, no_app)
    return failures


def _after_merge_failures(subtasks):
    """An after-merge subtask builds nothing in the run, and nothing waits on it (SUBTASK-CONTRACT.md)."""
    failures = []
    for subtask in subtasks:
        if AFTER_MERGE not in subtask.sections:
            continue
        where = f"{subtask.id}.md"
        if subtask.scope:
            failures.append(failure("after-merge-shape", where, "an after-merge subtask builds nothing: its Scope reads `(none)`"))
        if subtask.sections.get("Produces", "").strip().lower() not in NO_ID:
            failures.append(failure("after-merge-shape", where, "an after-merge subtask builds nothing: its Produces reads `(none)`"))
        for row in verification_rows(subtask) or []:
            tier = row["tier"].strip("` ").lower()
            if tier not in LIVE_TIERS and not is_not_applicable(row["check"]):
                failures.append(failure("after-merge-shape", where, f"the {tier} row runs in the run; an after-merge subtask "
                                        "holds only high-level rows, and any other row reads `not applicable: <reason>`"))
        waiting = [item.id for item in subtasks if subtask.id in item.blocked_by]
        if waiting:
            failures.append(failure("after-merge-shape", where, f"{', '.join(waiting)} waits on it; nothing waits on an "
                                    "after-merge subtask"))
    return failures


def _verification_files():
    """The VERIFICATION.md reader of propose-verification, imported only for a Rules 2 plan."""
    sys.path.insert(0, str(SKILL.parent / "propose-verification" / "scripts"))
    import verification_files
    return verification_files


def _spec_inputs(subtasks, base):
    """({rows, internal, active, retired} of the spec folder on the base, failures); VERIFICATION.md sits beside the PRD."""
    parent = next((cell for cell in (item.sections.get("Parent PRD", "").strip() for item in subtasks) if cell), None)
    folder = parent.replace("\\", "/").rpartition("/")[0] if parent else None
    verification = base.read(f"{folder}/{VERIFICATION}" if folder else VERIFICATION) if parent else None
    if verification is None:
        return None, [failure("missing-input", VERIFICATION, f"a `> Rules: 2` plan needs {VERIFICATION} beside the PRD on "
                              f"{base.name or 'the repository'}; {VERIFY} writes it", writer=VERIFY)]
    vf = _verification_files()
    with tempfile.TemporaryDirectory() as scratch:
        (Path(scratch) / VERIFICATION).write_text(verification, "utf-8")
        (Path(scratch) / "PRD.md").write_text(base.read(parent) or "", "utf-8")
        try:
            read = vf.read_verification(Path(scratch) / VERIFICATION)
        except Refusal as refusal:
            return None, [failure("bad-verification", VERIFICATION, refusal.reason)]
        active, retired = vf._criteria(Path(scratch) / "PRD.md")
    return {**read, "active": active, "retired": retired}, []


def _level_rank(vf, tier):
    tier = TIER_ALIASES.get(tier, tier)
    return vf.LEVELS.index(tier) if tier in vf.LEVELS else None


def _claims(subtasks, rows, vf):
    """({plan row id: [subtask ids that name it]}, subtasks that name a low row, failures of the contract cells)."""
    owners, low, failures = {}, set(), []
    for subtask in subtasks:
        table, where = verification_rows(subtask), f"{subtask.id}.md ## Verification"
        if not table:
            continue
        if all(row["plan_row"] is None for row in table):
            failures.append(failure("contract-row-missing", where, f"a `> Rules: 2` contract needs the column `{PLAN_ROW_COLUMN}`"))
            continue
        for row in table:
            tier, cell = row["tier"].strip("` ").lower(), (row["plan_row"] or "").strip()
            if not cell or cell.lower() in NO_ID:
                if tier not in NO_PLAN_ROW_TIERS:
                    failures.append(failure("contract-row-missing", where,
                                            f"the {tier} row names no plan row; only a {', '.join(sorted(NO_PLAN_ROW_TIERS))} row may read `—`"))
                continue
            for rid in dict.fromkeys(part.strip() for part in cell.split(",") if part.strip()):
                if rid not in rows:
                    failures.append(failure("row-unknown", where, f"the plan row {rid} is not in {VERIFICATION}"))
                    continue
                named = owners.setdefault(rid, [])
                if subtask.id not in named:
                    named.append(subtask.id)
                level = rows[rid]["level"]
                if vf.tier_of(level) == "low":
                    low.add(subtask.id)
                tier_rank, level_rank = _level_rank(vf, tier), _level_rank(vf, level)
                if tier_rank is not None and level_rank is not None and tier_rank < level_rank:
                    failures.append(failure("lower-level-unmarked", where, f"the {tier} row tests {rid} below its level {level}; only the developer "
                                            f"accepts a lower level, as `lower: {level} to {tier} · <card>` in {VERIFICATION}"))
    return owners, low, failures


def _owner_failures(live, owners, low, vf):
    failures = []
    for rid, row in live.items():
        named, high = owners.get(rid, []), vf.tier_of(row["level"]) == "high"
        if len(named) > 1:
            failures.append(failure("row-two-owners", rid, f"{rid} is named by {', '.join(named)}; a plan row has 1 owner"))
        elif not named:
            failures.append(failure("row-no-test-subtask" if high else "row-unowned", rid,
                                    f"no contract names {rid}" + ("; a high row needs a test-writing subtask" if high else "")))
        elif high and named[0] in low:
            failures.append(failure("row-no-test-subtask", rid, f"{rid} sits in {named[0]}, which also owns low rows; "
                                    "a high row goes in a test-writing subtask of its own"))
    return failures


def _criteria_failures(spec, live, vf):
    failures = [failure("row-on-retired-ac", rid, f"{rid} names the retired criterion {criterion}")
                for rid, row in live.items() for criterion in row["criteria"] if criterion in spec["retired"]]
    internal = {entry["criterion"] for entry in spec["internal"]}
    return failures + [failure("ac-no-high-row", criterion, f"the user-visible criterion {criterion} has no live high-level row in {VERIFICATION}")
                       for criterion in spec["active"] if criterion not in internal
                       and not any(criterion in row["criteria"] and vf._covers_high(row) for row in live.values())]


def _app_none_failures(plan_text, spec):
    """A `> App: none · <card>` line stands only when VERIFICATION.md holds the same card (spec 185, SDD §6 I-13)."""
    card = no_app_card(plan_text)
    head, _, held = (spec.get("app") or "").partition(NO_APP_MARK)
    if card is None or (head.strip().lower() == "none" and held.strip() == card):
        return []
    return [failure("app-none-unmarked", "PLAN.md", f"the `{APP_MARK} none {NO_APP_MARK} {card}` line needs the same line in "
                    f"{VERIFICATION}; only the developer's accept mark writes it there",
                    next=f"copy the `{APP_MARK}` line of {VERIFICATION}, or settle the card with {VERIFY}")]


def _plan_row_failures(subtasks, base, plan_text=""):
    """The plan row rules of a `> Rules: 2` plan (SDD §3 row "S-2", §6 I-2 and I-3; design ADR-0002)."""
    spec, failures = _spec_inputs(subtasks, base)
    if spec is None:
        return failures
    app_failures = _app_none_failures(plan_text, spec)
    vf = _verification_files()
    rows = {row["id"]: row for row in spec["rows"]}
    live = {rid: row for rid, row in rows.items() if row["status"] == "active" or vf.LOWER.fullmatch(row["status"] or "")}
    owners, low, failures = _claims(subtasks, rows, vf)
    return app_failures + failures + _owner_failures(live, owners, low, vf) + _criteria_failures(spec, live, vf)


def _rules_failures(plan_text, subtasks, base):
    rules = rules_of(plan_text)
    if rules is None:
        return [failure("bad-rules", "PLAN.md", "the header needs at most one `> Rules:` line, and it reads 1 or 2")]
    return _plan_row_failures(subtasks, base, plan_text) if rules == 2 else []


def check_plan(plan):
    """One answer on one plan folder; a folder it cannot read raises a Refusal with exit 2."""
    plan = Path(plan)
    if not (plan / "PLAN.md").is_file():
        raise Refusal("unreadable", f"no PLAN.md in {plan}", EXIT_UNREADABLE)
    plan_text = read_text(plan / "PLAN.md")
    subtasks, base = read_subtasks(plan), Base(plan)
    division, failures = division_of(plan_text)
    failures += (_v1_failures(plan, plan_text) + _section_failures(subtasks) + _tracker_failures(plan_text, subtasks)
                 + _cycle_failures(subtasks) + _graph_failures(subtasks, base) + _gate_failures(subtasks, plan_text, base)
                 + _after_merge_failures(subtasks)
                 + _rules_failures(plan_text, subtasks, base))
    if failures:
        return {"ok": False, "error": {"code": "plan-check-failed", "reason": f"{len(failures)} failures in this plan", "failures": failures}}
    return {"ok": True, "subtasks": [subtask.id for subtask in subtasks], "division": division, "base": base.name}


def main(argv):
    parser = Parser(add_help=False)
    parser.add_argument("plan")
    answer = check_plan(parser.parse_args(argv).plan)
    if not answer["ok"]:
        raise Refusal(answer["error"]["code"], answer["error"]["reason"], failures=answer["error"]["failures"])
    return answer


if __name__ == "__main__":
    sys.exit(serve(main))
