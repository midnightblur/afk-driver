"""The test report of one subtask: `subtask_report.py run [json-payload]`, or the payload on stdin, from the worktree
of the feature branch.

`run` runs each low-tier row of the contract's `## Verification` table that has a command, with `AFKV2_EVIDENCE`
naming a folder of its own, and writes `<plan>/review/<subtask>.report.json` and `.report.md`: per row its tier, its
plan rows, what ran, the exit code, the log and each proof file with its sha256. A live-tier row runs at the end gate
of /afkv2:autopilot; a method or `not applicable` row does not run. On a plan whose VERIFICATION.md says
`> Proofs: 1`, a passed row that names a plan row must hold its proofs (skills/execute/PROOFS.md, `scripts/proof_rule.py`).
It refuses `report-failed`, after it wrote the report, when a row failed.
`done_failures(plan, subtask)`: why the report stops `done` of a `> Proofs: 1` plan: missing, failed, or older than HEAD.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[3]
sys.path.insert(0, str(PLUGIN / "ports"))
sys.path.insert(0, str(PLUGIN / "skills" / "autopilot" / "scripts"))
sys.path.insert(0, str(PLUGIN / "scripts"))

from tracker import envelope  # noqa: E402
from tracker.envelope import Refusal, need, ok  # noqa: E402
from plan_contract import read_contract  # noqa: E402
from start_gate import LIVE_TIERS  # noqa: E402
import gate_record  # noqa: E402
import proof_rule  # noqa: E402

VERIFICATION = "VERIFICATION.md"
NO_ROW = {"", "-", "—", "none"}
GIT_SECONDS = 60


def _git(*args):
    done = subprocess.run(["git", *args], capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=GIT_SECONDS)
    return done.stdout.strip() if done.returncode == 0 else None


def _paths(plan, subtask):
    review = Path(plan) / "review"
    return review / f"{subtask}.report.json", review / f"{subtask}.report.md", review / subtask / "report"


def _proofs_required(plan):
    """True when the VERIFICATION.md of the plan's spec folder says `> Proofs: 1`; False when none is found."""
    import walk  # the walk imports this module; a late import keeps the order free

    root = _git("rev-parse", "--show-toplevel")
    try:
        path = Path(root) / walk._spec_dir(plan, root) / VERIFICATION if root else None
    except Refusal:
        return False
    return bool(path and path.is_file() and proof_rule.required(path.read_text(encoding="utf-8")))


def _plan_rows(cell):
    return [item for item in (part.strip().strip("`") for part in (cell or "").split(",")) if item.lower() not in NO_ROW]


def _file(path):
    return {"path": Path(path).as_posix(), "sha256": gate_record.file_digest(path)}


def run(payload):
    import end_gate  # the runner of the end gate: the same shell, environment, time limit and evidence folder

    plan, subtask = Path(str(need(payload, "plan"))), str(need(payload, "subtask"))
    contract = read_contract(plan, subtask)
    json_path, md_path, folder = _paths(plan, subtask)
    shutil.rmtree(folder, ignore_errors=True)
    folder.mkdir(parents=True, exist_ok=True)
    proofs, repo, head = _proofs_required(plan), Path(_git("rev-parse", "--show-toplevel") or "."), _git("rev-parse", "HEAD")
    rows, failures = [], []
    for n, row in enumerate(contract.rows, 1):
        tier, ids = row.tier.strip("` ").lower(), _plan_rows(row.plan_row)
        entry = {"tier": tier, "plan_rows": ids, "check": row.check.strip(), "exit": None, "log": None, "evidence": [],
                 "proof": None}
        command = end_gate._command(row.check)
        if tier in LIVE_TIERS:
            rows.append({**entry, "result": "after merge" if contract.after_merge else "end gate"})
            continue
        if command is None:
            rows.append({**entry, "result": "not run"})
            continue
        done = end_gate._run_once({"id": f"{n:02d}-{tier}", "command": command, "level": tier}, folder, repo, 1,
                                  proofs and bool(ids))
        entry.update(exit=done["exit"], log=_file(done["log"]), evidence=[_file(item) for item in done["evidence"]],
                     proof=done.get("proof"))
        entry["result"] = "pass" if done["exit"] == 0 and not entry["proof"] else "fail"
        rows.append(entry)
        if entry["result"] == "fail":
            name = ", ".join(ids) or f"the {tier} row"
            failures.append({"row": name, "code": "proof" if entry["proof"] else "exit",
                             "reason": entry["proof"] or f"{command} exited {done['exit']}; see {done['log']}"})
    report = {"subtask": subtask, "head": head, "proofs": proofs, "rows": rows}
    json_path.write_text(json.dumps(report, indent=1) + "\n", encoding="utf-8")
    md_path.write_text(_markdown(report), encoding="utf-8")
    if failures:
        raise Refusal("report-failed", f"{len(failures)} rows failed; the report is at {md_path}", failures=failures,
                      report=str(md_path))
    return ok(report=str(md_path), head=head, rows=len(rows))


def _markdown(report):
    lines = [f"# Test report — {report['subtask']}", "", f"> Head: {report['head']}",
             f"> Proofs: {'required' if report['proofs'] else 'not required'}", "",
             "| Tier | Plan rows | Result | Ran | Proofs |", "|------|-----------|--------|-----|--------|"]
    for row in report["rows"]:
        files = row["evidence"] or ([row["log"]] if row["log"] else [])
        proof = ", ".join(f"{Path(item['path']).name} (sha256 {item['sha256'][:12]})" for item in files) or "—"
        if row["proof"]:
            proof = f"{proof}; {row['proof']}"
        check = " ".join(row["check"].split()).replace("|", "\\|")
        lines.append(f"| {row['tier']} | {', '.join(row['plan_rows']) or '—'} | {row['result']} | {check} | {proof} |")
    return "\n".join(lines) + "\n"


def done_failures(plan, subtask):
    """Why the test report stops `done`: none on a plan with no `> Proofs: 1`; else missing, failed or stale."""
    if not _proofs_required(plan):
        return []
    json_path, md_path, _ = _paths(plan, subtask)
    if not json_path.is_file():
        return [{"code": "no-test-report", "reason": f"no test report at {json_path}: run `run` of subtask_report.py"}]
    report = json.loads(json_path.read_text(encoding="utf-8"))
    if any(row["result"] == "fail" for row in report["rows"]):
        return [{"code": "test-report-failed", "reason": f"a row of {md_path} failed: fix it and run the report again"}]
    if report["head"] != _git("rev-parse", "HEAD"):
        return [{"code": "test-report-stale", "reason": f"{md_path} ran at {report['head']}, not at HEAD: run it again"}]
    return []


VERBS = {"run": run}


def main(argv=None):
    return envelope.serve(VERBS, sys.argv[1:] if argv is None else argv)


if __name__ == "__main__":
    sys.exit(main())
