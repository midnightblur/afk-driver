"""Live round-trip on a Draft pull request that this script opens and closes: `throwaway_round_trip.py`.

It branches from the pushed head of the current branch and adds 1 file, a `pytest.ini` that makes the `tests` workflow
collect its tests and run none: the round trip needs real check runs, not their test results. The pull request closes
and its branch goes away on every outcome, within TIME_LIMIT and before a caller with a 30-minute limit stops the run.
"""

from __future__ import annotations

import base64
import json
import subprocess
import sys
import time
import uuid

import forge_round_trip

TIME_LIMIT = 1500
INTERVAL = 15
WORKFLOW = "tests"
NO_BRANCH = "Reference does not exist"
QUICK_CI = "[pytest]\naddopts = --collect-only\n"


def gh(method, path, **fields):
    args = ["gh", "api", "-X", method, path] + (["--input", "-"] if fields else [])
    done = subprocess.run(args, input=json.dumps(fields).encode("utf-8") if fields else None, capture_output=True, timeout=60)
    if done.returncode != 0:
        raise RuntimeError(f"gh api {method} {path}: {done.stderr.decode('utf-8', 'replace').strip()}")
    return json.loads(done.stdout) if done.stdout.strip() else None


def output(*args):
    return subprocess.run(args, check=True, capture_output=True, timeout=60).stdout.decode("utf-8").strip()


def wait_for_ci(repo, head, deadline):
    """Return when the `tests` workflow and each check run of `head` are complete."""
    while time.monotonic() < deadline:
        runs = gh("GET", f"repos/{repo}/actions/runs?head_sha={head}")["workflow_runs"]
        checks = forge_round_trip.check_runs(repo, head)
        if any(run["name"] == WORKFLOW for run in runs) and checks and all(item["status"] == "completed" for item in [*runs, *checks]):
            return
        time.sleep(INTERVAL)
    raise TimeoutError(f"the CI of {head} did not finish within {TIME_LIMIT} s")


def remove(repo, number, branch):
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


def main():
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
        code = forge_round_trip.main(number)
    finally:
        left = remove(repo, number, branch)
        for item in left:
            print(f"remove by hand: {item}", file=sys.stderr)
    return code or bool(left)


if __name__ == "__main__":
    sys.exit(main())
