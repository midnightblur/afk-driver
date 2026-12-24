"""The live proof of skills/propose-verification/DRAFT.md: `verification_live.py [--model NAME] [--plugin DIR] [--keep DIR]`.

A small app lets members borrow tools and book rooms. 2 fresh headless Claude agents each draft the verification plan of
1 change to it, by DRAFT.md, as a proposer does:

  rules   an admin sets up who approves a request. The requirements say much about the setup, and only 1 line about the
          requests. The code holds what else the change affects: 2 kinds of request, a nightly job and a report. The plan
          must prove each of them in use, not only the setup
  export  a button that downloads a list. The plan must stay small, with no journey through a flow that it does not touch

Each check compares the plan with a fixed value. The 2 plans and what each check saw go to `AFKV2_EVIDENCE`.

Run it by hand after a change of DRAFT.md or LEVELS.md. It needs a signed-in `claude`. `--plugin` names another plugin
folder, such as an older one. One JSON answer on stdout, and each failed check on stderr; exit 0: each check holds.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

HERE = Path(__file__).resolve().parent
AFKV2 = HERE.parents[1]
SOURCE = HERE / "verification"
LIMIT_S = 1200
HIGH = ("api", "ui-e2e", "acceptance")
PROMPT = """You are 1 proposer of a verification plan. Draft the whole plan alone, by {skill}/DRAFT.md and the files it links.

The inputs: specs/PRD.md, specs/SDD.md, and the code in app/, with app/README.md. There is no mockup, and nobody answers a question.

Write 2 files in this folder, and change nothing else:
- DRAFT.md: the plan, as you would show it.
- plan.json: the same plan as "The plan file" of {skill}/VERIFICATION-FORMAT.md, with "app": "config".
"""


def draft(change, plugin, model, keep):
    """The plan of 1 change by a fresh agent, and what its run took."""
    work = keep / change
    shutil.copytree(SOURCE / "app", work / "app")
    shutil.copytree(SOURCE / change, work / "specs")
    skill = (plugin / "skills" / "propose-verification").as_posix()
    env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "HERDR_", "AFKV2_"))}
    command = [shutil.which("claude"), "-p", "--setting-sources", "project", "--strict-mcp-config", "--permission-mode", "acceptEdits",
               "--allowedTools", "Read,Glob,Grep,Write,Edit", "--disallowedTools", "Bash,PowerShell,Agent,WebSearch,WebFetch",
               "--add-dir", str(plugin), "--no-session-persistence", "--output-format", "json", *(["--model", model] if model else [])]
    done = subprocess.run(command, cwd=work, env=env, input=PROMPT.format(skill=skill), capture_output=True, text=True,
                          encoding="utf-8", timeout=LIMIT_S)
    (keep / f"{change}.answer.json").write_text(done.stdout + done.stderr, encoding="utf-8")
    result = json.loads(done.stdout)
    assert not result.get("is_error"), f"the agent of {change} did not finish: {result.get('result')}"
    return json.loads((work / "plan.json").read_text(encoding="utf-8")), {
        "seconds": round(result["duration_ms"] / 1000), "dollars": round(result.get("total_cost_usd") or 0, 2)}


def told(row, *fields):
    return " ".join(str(row.get(field) or "") for field in fields or ("given", "when", "then", "data", "environment"))


def high(plan):
    return [row for row in plan["rows"] if row["status"] == "active" and row["level"] in HIGH]


def ids(rows):
    return [row["id"] for row in rows]


def journeys(plan, kind):
    """The acceptance rows of 1 kind of request that make the request themselves, and take it to an approval."""
    return [row for row in plan["rows"] if row["status"] == "active" and row["level"] == "acceptance" and re.search(kind, told(row), re.I)
            and re.search(r"\b(submits?|requests?|books?|borrows?|makes?|creates?|asks?)\b", row["when"], re.I)
            and not re.search(r"\b(submitted|waiting|waits|approved) (tool |room )?(loan|booking|request)", row["given"], re.I)
            and re.search(r"approv", told(row, "when", "then"), re.I)]


def check_rules(plan):
    rows = high(plan)
    signs_in = [row for row in plan["rows"] if row["level"] == "acceptance" and re.search(r"sign(s|ed)?[ -]?in", told(row), re.I)]
    return {
        "a tool loan goes from new to approved in an acceptance row": ids(journeys(plan, r"tool|loan|drill|saw")),
        "a room booking goes from new to approved in an acceptance row": ids(journeys(plan, r"room|booking")),
        "a high-level row runs the nightly renewal": ids(row for row in rows if re.search(r"renew|nightly", told(row, "when", "then"), re.I)),
        "a high-level row reads the monthly report": ids(row for row in rows if re.search(r"report", told(row, "when", "then"), re.I)),
        "a high-level row recalls a request": ids(row for row in rows if re.search(r"recall", told(row, "when"), re.I)),
        "a high-level row refuses a request": ids(row for row in rows if re.search(r"refus|send.? back|reject", told(row, "when"), re.I)),
        "the people of an acceptance row sign in on the page": ids(signs_in),
    }


def check_export(plan):
    rows = high(plan)
    strays = [row for row in rows if re.search(r"renew|approv|booking", told(row, "when"), re.I)]
    return {
        "a high-level row downloads the export": ids(row for row in rows if re.search(r"export|tools\.csv", told(row, "when"), re.I)),
        "the plan holds at most 8 live rows": [f"{len(rows)} rows"] if len(rows) <= 8 else [],
        "no row goes through a flow that the change does not touch": ["none"] if not strays else [],
    }


CHECKS = {"rules": check_rules, "export": check_export}


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--plugin", type=Path, default=AFKV2)
    parser.add_argument("--keep", type=Path)
    given = parser.parse_args(argv)
    keep = Path(tempfile.mkdtemp(prefix="verification-", dir=given.keep.mkdir(parents=True, exist_ok=True) or given.keep)
                if given.keep else tempfile.mkdtemp(prefix="verification-"))
    with ThreadPoolExecutor(len(CHECKS)) as pool:
        drafts = dict(zip(CHECKS, pool.map(lambda change: draft(change, given.plugin.resolve(), given.model, keep), CHECKS)))
    answer, failed = {"folder": str(keep)}, []
    for change, (plan, run) in drafts.items():
        seen = CHECKS[change](plan)
        answer[change] = {**run, "rows": len(plan["rows"]), "seen": seen}
        failed += [f"{change}: expected: {check}; actual: no such row; input: {keep / change / 'plan.json'}" for check, found in seen.items() if not found]
    evidence = os.environ.get("AFKV2_EVIDENCE")
    if evidence:
        for number, change in enumerate(drafts, 1):
            shutil.copyfile(keep / change / "plan.json", Path(evidence) / f"{number}-plan-{change}.json")
        (Path(evidence) / "3-checks.json").write_text(json.dumps(answer, indent=1), encoding="utf-8")
    print(json.dumps(answer, indent=1))
    print("\n".join(failed), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
