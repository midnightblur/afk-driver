"""Live round-trip of the forge port on a Draft pull request of the real GitHub.

`forge_round_trip.py` opens a throwaway pull request and closes it. It branches from the pushed head of the current branch
and adds 1 file, a `pytest.ini` that makes the `tests` workflow collect its tests and run none: the round trip needs real
check runs, not their test results. The pull request closes and its branch goes away on every outcome, within TIME_LIMIT
and before a caller with a 30-minute limit stops the run.

`forge_round_trip.py <pull request number>` uses an open Draft pull request whose CI succeeded. It marks the pull request
Ready for a moment and leaves it Draft: never pass one that people review.

Both remove their own comments.
"""

from __future__ import annotations

import base64
import json
import os
import re
import subprocess
import sys
import time
import uuid
from pathlib import Path

CLI = Path(__file__).resolve().parents[3] / "ports" / "forge" / "forge_cli.py"
MARKER = "afkv2 forge port round-trip, removed by the check"
NO_SUCH_LINE = 987654
CRLF_TEXT = f"{MARKER} (line ends)\r\nsecond line\nthird é\r\n"
JOB = "afkv2 (rest)"
NO_SUCH_JOB = "afkv2 no such job"
TIME_LIMIT = 1500
INTERVAL = 15
WORKFLOW = "tests"
NO_BRANCH = "Reference does not exist"
QUICK_CI = "[pytest]\naddopts = --collect-only\n"


def check(what, got, expected):
    """Fail unless `got` equals `expected`; the log and the failure both show the two values."""
    line = f"{what}: expected {expected!a}, got {got!a}"
    assert got == expected, line
    print(f"pass {line}", flush=True)


def forge(verb, **payload):
    done = subprocess.run([sys.executable, str(CLI), verb], input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=180)
    answer = json.loads(done.stdout.decode("utf-8"))
    assert done.returncode == (0 if answer["ok"] else 1), f"{verb} {payload}: exit {done.returncode} with {answer}: {done.stderr.decode('utf-8', 'replace')}"
    return answer


def good(verb, **payload):
    answer = forge(verb, **payload)
    check(f"{verb} {json.dumps(payload)}: error", answer.get("error"), None)
    return answer


def refused(verb, **payload):
    answer = forge(verb, **payload)
    assert not answer["ok"], f"{verb} {payload}: expected a refusal, got {answer}"
    return answer


def first_added_line(diff):
    """A path and line the pull request adds: the place an inline comment can stand."""
    path, line = None, None
    for text in diff.splitlines():
        if text.startswith("+++ b/"):
            path = text[6:]
        elif text.startswith("@@"):
            line = int(re.search(r"\+(\d+)", text).group(1))
        elif path and line is not None and text.startswith("+") and not text.startswith("+++"):
            return path, line
        elif path and line is not None and not text.startswith("-"):
            line += 1
    raise AssertionError("the diff adds no line")


def gh(method, path, **fields):
    args = ["gh", "api", "-X", method, path] + (["--input", "-"] if fields else [])
    done = subprocess.run(args, input=json.dumps(fields).encode("utf-8") if fields else None, capture_output=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(f"gh api {method} {path}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def output(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=60).stdout.decode("utf-8").strip()


def check_runs(repo, head):
    """The check runs of a commit as GitHub shows them, read past the port; the newest has the highest id."""
    done = subprocess.run(["gh", "api", "--paginate", f"repos/{repo}/commits/{head}/check-runs?per_page=100&filter=all",
                           "--jq", ".check_runs[] | {id, name, status, conclusion, html_url}"], check=True, capture_output=True, timeout=60)
    return sorted((json.loads(line) for line in done.stdout.decode("utf-8").splitlines()), key=lambda run: run["id"])


def shown(runs):
    return [f"{run['id']} {run['name']}: {run['status']}, {run['conclusion']}" for run in runs]


def jobs_and_draft_flag(change, repo, head):
    """Run `job-view`, `job-start`, `change-draft` and `change-ready`, and give each request with its answer, and the check runs before `job-start`."""
    seen = []

    def call(run, verb, **payload):
        answer = run(verb, id=change, **payload)
        seen.append({"method": f"forge_cli.py {verb}", "address": f"{repo}#{change}", "body": payload, "status": "ok" if answer["ok"] else "refused",
                     "response": answer})
        return answer

    def is_draft():
        return call(good, "change-view")["draft"]

    before = check_runs(repo, head)
    check(f"GitHub, commit {head}: check runs that did not finish", [run["name"] for run in before if run["status"] != "completed"], [])
    check(f"GitHub, commit {head}: a check run named {JOB!r} exists", JOB in [run["name"] for run in before], True)
    newest = [run for run in before if run["name"] == JOB][-1]
    check(f"GitHub, commit {head}: conclusion of {JOB!r}", newest["conclusion"], "success")

    viewed = call(good, "job-view", job=[JOB, NO_SUCH_JOB])
    check("job-view: commit, against the head on GitHub", viewed["head_sha"], head)
    check("job-view: names and states", [(job["name"], job["state"]) for job in viewed["jobs"]],
          [("afkv2 (rest)", "success"), ("afkv2 no such job", "missing")])
    check(f"job-view: link of {JOB!r}, against GitHub", viewed["jobs"][0]["url"], newest["html_url"])

    error = call(refused, "job-start", job=JOB)["error"]
    check(f"job-start {JOB!r}: error code", error["code"], "not-supported")
    check(f"job-start {JOB!r}: link, against GitHub", error["url"], newest["html_url"])

    try:
        check("change-draft on a Draft: was_draft", call(good, "change-draft")["was_draft"], True)
        call(good, "change-ready")
        check("change-view after change-ready: draft", is_draft(), False)
        check("change-draft on a Ready one: was_draft", call(good, "change-draft")["was_draft"], False)
        check("change-view at the end: draft", is_draft(), True)
    except BaseException:
        print(f"pull request {change} may still be Ready: set it to Draft by hand unless the next line says that it is", file=sys.stderr)
        print(f"change-draft: {forge('change-draft', id=change)}", file=sys.stderr)
        raise
    return seen, before


def round_trip(change):
    check("auth-status: authenticated", good("auth-status")["authenticated"], True)
    view = good("change-view", id=change)
    check(f"change-view {change}: id, draft and state", (view["id"], view["draft"], view["state"]), (change, True, "opened"))
    repo = re.search(r"github\.com/([^/]+/[^/]+)/pull", view["url"]).group(1)
    head = gh("GET", f"repos/{repo}/pulls/{change}")["head"]["sha"]
    check(f"change-view {change}: head commit, against GitHub", view["head_sha"], head)

    seen, before = jobs_and_draft_flag(change, repo, head)

    path, line = first_added_line(good("change-diff", id=change)["diff"])

    plain = good("change-comment", id=change, text=f"{MARKER} (plain)")
    inline = fallback = accepted = line_ends = None
    try:
        check("plain comment: inline", plain["inline"], False)
        line_ends = good("change-comment", id=change, text=CRLF_TEXT)
        notes = {note["id"]: note for note in good("note-list", id=change)["notes"]}
        check("note-list: text of the comment with mixed line ends", notes.get(line_ends["comment"], {}).get("body"), CRLF_TEXT)
        found = notes.get(plain["comment"], {})
        check("note-list: text and edited flag of the plain comment", (found.get("body"), found.get("edited")),
              ("afkv2 forge port round-trip, removed by the check (plain)", False))

        inline = good("change-comment", id=change, text=f"{MARKER} (inline)", file=path, line=line, require_inline=True)
        check("inline comment: inline", inline["inline"], True)
        check("inline comment: its thread is the comment", inline["thread"], inline["comment"])
        threads = {item["id"]: item for item in good("thread-list", id=change)["threads"]}
        thread = threads.get(inline["thread"], {})
        check("thread-list: place of the inline comment", (thread.get("new_path"), thread.get("line"), thread.get("side")), (path, line, "new"))

        off_diff = forge("change-comment", id=change, text=f"{MARKER} (refused)", file=path, line=NO_SUCH_LINE, require_inline=True)
        accepted = off_diff.get("comment")
        check(f"inline comment on line {NO_SUCH_LINE}: error code", off_diff.get("error", {}).get("code"), "position-rejected")
        fallback = good("change-comment", id=change, text=f"{MARKER} (fallback)", file=path, line=NO_SUCH_LINE)
        check(f"comment on line {NO_SUCH_LINE} with a fallback: inline", fallback["inline"], False)
        check(f"comment on line {NO_SUCH_LINE} with a fallback: gives a reason", bool(fallback["reason"]), True)
    finally:
        gh("DELETE", f"repos/{repo}/issues/comments/{plain['comment']}")
        if line_ends:
            gh("DELETE", f"repos/{repo}/issues/comments/{line_ends['comment']}")
        if inline:
            gh("DELETE", f"repos/{repo}/pulls/comments/{inline['comment']}")
        if fallback:
            gh("DELETE", f"repos/{repo}/issues/comments/{fallback['comment']}")
        if accepted:
            gh("DELETE", f"repos/{repo}/pulls/comments/{accepted}")

    check("note-list: comments of this script that are left", [note["body"] for note in good("note-list", id=change)["notes"] if MARKER in note["body"]], [])

    status = good("ci-status", id=change)
    check("ci-status: status and link", (status["status"], status["url"]), ("success", view["url"]))
    check("ci-wait with no budget: status", good("ci-wait", id=change, budget=0)["status"], "success")
    # GitHub shows a new run some seconds after its start, so this read comes last.
    after = check_runs(repo, head)
    check(f"GitHub, commit {head}: check runs after job-start, against those before it", shown(after), shown(before))
    seen.append({"method": "GET", "address": f"repos/{repo}/commits/{head}/check-runs", "body": None, "status": 200,
                 "response": {"before job-start": before, "after job-start": after}})
    if os.environ.get("AFKV2_EVIDENCE"):
        Path(os.environ["AFKV2_EVIDENCE"], "1-jobs-and-draft-flag.json").write_text(json.dumps(seen, indent=1), encoding="utf-8")


def wait_for_ci(repo, head, deadline):
    """Return when the `tests` workflow and each check run of `head` are complete."""
    while time.monotonic() < deadline:
        runs = gh("GET", f"repos/{repo}/actions/runs?head_sha={head}")["workflow_runs"]
        checks = check_runs(repo, head)
        if any(run["name"] == WORKFLOW for run in runs) and checks and all(item["status"] == "completed" for item in [*runs, *checks]):
            return
        time.sleep(INTERVAL)
    raise TimeoutError(f"the CI of {head} did not finish within {TIME_LIMIT} s")


def clean_up(repo, number, branch):
    """Close the pull request and delete its branch; the answer names what is left."""
    left = []
    if number:
        try:
            gh("PATCH", f"repos/{repo}/pulls/{number}", state="closed")
        except (RuntimeError, subprocess.SubprocessError) as error:
            left.append(f"pull request {number}: {error}")
    try:
        gh("DELETE", f"repos/{repo}/git/refs/heads/{branch}")
    except (RuntimeError, subprocess.SubprocessError) as error:
        if NO_BRANCH not in str(error):
            left.append(f"branch {branch}: {error}")
    return left


def throwaway():
    deadline = time.monotonic() + TIME_LIMIT
    repo = output("gh", "repo", "view", "--json", "nameWithOwner", "--jq", ".nameWithOwner")
    base, start = output("git", "rev-parse", "--abbrev-ref", "HEAD"), output("git", "rev-parse", "HEAD")
    pushed = gh("GET", f"repos/{repo}/git/ref/heads/{base}")["object"]["sha"]
    assert pushed == start, f"push {base} first: the forge has {pushed}, not {start}"
    branch, number = f"tmp/forge-round-trip-{uuid.uuid4().hex[:8]}", None
    try:
        gh("POST", f"repos/{repo}/git/refs", ref=f"refs/heads/{branch}", sha=start)
        head = gh("PUT", f"repos/{repo}/contents/pytest.ini", message="test: throwaway commit of the forge round trip", branch=branch,
                  content=base64.b64encode(QUICK_CI.encode("utf-8")).decode("ascii"))["commit"]["sha"]
        number = str(gh("POST", f"repos/{repo}/pulls", title="Throwaway: forge round trip", head=branch, base=base, draft=True,
                        body="A live test opened this pull request. It closes by itself: do not review it.")["number"])
        print(f"pull request {number}, commit {head}", flush=True)
        wait_for_ci(repo, head, deadline)
        round_trip(number)
    finally:
        left = clean_up(repo, number, branch)
        for item in left:
            print(f"remove by hand: {item}", file=sys.stderr)
    return int(bool(left))


def main(numbers):
    if not numbers:
        return throwaway()
    round_trip(numbers[0])
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
