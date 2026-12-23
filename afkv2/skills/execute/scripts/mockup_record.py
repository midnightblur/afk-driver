"""The record of a comparison with the mockup: `gaps(plan, contract)` lists what `<plan>/review/<subtask>.mockup.md` lacks.

The builder of a screen writes the record by core/SCREENS.md, "The record". Reader: `done` of walk.py (/afkv2:autopilot).
Run it from the worktree of the feature branch: the record names the mockup of the last commit.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path, PurePosixPath

PLUGIN = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN / "scripts"))
sys.path.insert(0, str(PLUGIN / "skills" / "autopilot" / "scripts"))

from plan_contract import plan_file, read_text, table_rows  # noqa: E402
from proof_rule import PICTURES  # noqa: E402
from start_gate import git_line, no_app_card  # noqa: E402

SCREEN = re.compile(r"Mockup: ([^\s#]+)(#\S*)?")
QUOTED_LINE = re.compile(r'PROTOTYPE "\s*([^"]+?)\s*"')
LOOK = re.compile(r"look\s*(:|$)", re.I)
VERDICT = re.compile(r"same|fixed [0-9a-f]{7,40}\b.*|overruled by \S.*")
LIMIT = re.compile(r"limit of [^:]+: \S.*")
COLUMNS = ("Screen", "Line or move", "Verdict", "State")


def gaps(plan, contract):
    """Why the comparison is not done. No gap when the contract names no screen of a mockup, or when the developer
    accepted a build with no app (`> App: none · <card>` in PLAN.md)."""
    screens = [found.groups("") for found in map(SCREEN.match, contract.bullets("Design refs")) if found]
    if not screens or no_app_card(read_text(plan_file(plan))):
        return []
    record = Path(plan) / "review" / f"{contract.id}.mockup.md"
    if not record.is_file():
        return [f"no record of the comparison at {record}"]
    text = read_text(record)
    header, *cells = table_rows(text) or [[]]
    missing = [name for name in COLUMNS if name not in header]
    if missing:
        return [f"the table of {record} has no column {', '.join(missing)}"]
    rows = [dict.fromkeys(header, "") | {name: _plain(cell) for name, cell in zip(header, row)} for row in cells]
    return [*_version_gaps(contract, {file for file, _ in screens}, text), *_contract_gaps(contract, [route for _, route in screens], rows),
            *row_gaps(rows), *_picture_gaps(rows, record.with_suffix(""))]


def row_gaps(rows):
    """What the rows lack by themselves: a verdict of the guide in each row, and a verdict on the look of each state."""
    return [*_verdict_gaps(rows), *_look_gaps(rows)]


def _version_gaps(contract, files, text):
    spec = PurePosixPath(contract.sections["Parent PRD"].strip()).parent
    versions = {file: git_line(".", "rev-parse", "--verify", "--quiet", f"HEAD:{spec / file}") for file in sorted(files)}
    return [f"the record does not name the {file} of the last commit ({version}): compare again with that one"
            for file, version in versions.items() if not version or version not in text]


def _contract_gaps(contract, routes, rows):
    """Each screen of the contract with no move, and each line of PROTOTYPE.md that the contract cites with no row. A row
    can quote more of the line than the contract does."""
    moved = [row["Screen"] for row in rows if not QUOTED_LINE.search(row["Line or move"]) and not LOOK.match(row["Line or move"])]
    quoting = [row["Line or move"] for row in rows if QUOTED_LINE.search(row["Line or move"])]
    cited = " ".join(contract.sections[name].replace("\n>", " ") for name in ("Context excerpts", "Acceptance"))
    return ([f"no row with a move on the screen {route}" for route in routes
             if not any(re.search(re.escape(route) + r"(?![\w/-])", screen) for screen in moved)]
            + [f'no row for the line PROTOTYPE "{words}"' for words in dict.fromkeys(QUOTED_LINE.findall(_plain(cited)))
               if not any(words in line for line in quoting)])


def _plain(text):
    """The words with single spaces and no code marks: a record may mark a word that the contract leaves plain."""
    return " ".join(text.replace("`", "").split())


def _verdict_gaps(rows):
    """A limit of a component excuses only a look: a move that does nothing is a gap, whatever the component."""
    return [f"the verdict {row['Verdict']!r} of {row['Line or move']!r} is not `same`, `fixed <commit>`, `overruled by <id>`"
            " or, in a row `look`, `limit of <component>: <what it cannot show>`"
            for row in rows if not VERDICT.fullmatch(row["Verdict"])
            and not (LOOK.match(row["Line or move"]) and LIMIT.fullmatch(row["Verdict"]))]


def _look_gaps(rows):
    """Each state whose pair of pictures has no verdict of its own: a row on a move says what happens, not what is seen."""
    judged = {row["State"] for row in rows if LOOK.match(row["Line or move"])}
    return [f"no row `look` or `look: <part>` for the state {state!r}: open both pictures, and name what differs"
            for state in dict.fromkeys(row["State"] for row in rows) if state not in judged]


def _picture_gaps(rows, folder):
    pictures = {path.stem for path in folder.glob("*") if path.suffix.lower() in PICTURES}
    needed = dict.fromkeys(f"{row['State']}-{side}" for row in rows for side in ("mockup", "build"))
    return [f"no picture {name} in {folder}" for name in needed if name not in pictures]
