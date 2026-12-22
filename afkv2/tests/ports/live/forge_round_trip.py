"""Live round-trip on a throwaway Draft pull request whose CI finished: `forge_round_trip.py <pull request number>`.

It removes its own comments. It marks the pull request Ready for a moment and leaves it Draft: never pass one that people review.
"""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
import time
from pathlib import Path

CLI = Path(__file__).resolve().parents[3] / "ports" / "forge" / "forge_cli.py"
MARKER = "afkv2 forge port round-trip, removed by the check"
NO_SUCH_LINE = 987654
CRLF_TEXT = f"{MARKER} (line ends)\r\nsecond line\nthird é\r\n"
NO_SUCH_JOB = "afkv2 no such job"
START_SECONDS = 10
STATES = {"success": "success", "failure": "failed", "timed_out": "failed", "stale": "failed", "startup_failure": "failed",
          "cancelled": "canceled", "skipped": "not-started", "neutral": "not-started"}


def forge(verb, **payload):
    done = subprocess.run([sys.executable, str(CLI), verb], input=json.dumps(payload).encode("utf-8"), capture_output=True, timeout=180)
    answer = json.loads(done.stdout.decode("utf-8"))
    assert done.returncode == (0 if answer["ok"] else 1), done.stderr.decode("utf-8", "replace")
    return answer


def good(verb, **payload):
    answer = forge(verb, **payload)
    assert answer["ok"], answer
    print(f"ok {verb}")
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


def remove(path):
    subprocess.run(["gh", "api", "-X", "DELETE", path], check=True, capture_output=True, timeout=60)


def check_runs(repo, head):
    """The check runs of a commit as GitHub shows them, read past the port; the newest has the highest id."""
    done = subprocess.run(["gh", "api", "--paginate", f"repos/{repo}/commits/{head}/check-runs?per_page=100&filter=all",
                           "--jq", ".check_runs[] | {id, name, status, conclusion, html_url}"], check=True, capture_output=True, timeout=60)
    return sorted((json.loads(line) for line in done.stdout.decode("utf-8").splitlines()), key=lambda run: run["id"])


def jobs_and_draft_flag(change, repo, head):
    """Run `job-view`, `job-start`, `change-draft` and `change-ready`, and answer each request with its answer."""
    seen = []

    def call(verb, **payload):
        answer = forge(verb, id=change, **payload)
        seen.append({"method": f"forge_cli.py {verb}", "address": f"{repo}#{change}", "body": payload, "status": "ok" if answer["ok"] else "refused",
                     "response": answer})
        return answer

    before = check_runs(repo, head)
    assert before and all(run["status"] == "completed" for run in before), "wait until the CI of the pull request finished"
    newest = before[-1]
    viewed = call("job-view", job=[newest["name"], NO_SUCH_JOB])
    assert viewed["ok"] and viewed["head_sha"] == head, viewed
    assert viewed["jobs"][0] == {"name": newest["name"], "state": STATES.get(newest["conclusion"], "running"), "url": newest["html_url"]}, viewed
    assert viewed["jobs"][1]["state"] == "missing", viewed

    started = call("job-start", job=newest["name"])
    assert not started["ok"] and started["error"]["code"] == "not-supported", started
    assert started["error"]["url"] == newest["html_url"], started
    time.sleep(START_SECONDS)
    after = check_runs(repo, head)
    assert after == before, after
    seen.append({"method": "GET", "address": f"repos/{repo}/commits/{head}/check-runs", "body": None, "status": 200,
                 "response": {"before job-start": before, "after job-start": after}})

    try:
        assert call("change-draft")["was_draft"] is True
        assert call("change-ready")["ok"] and call("change-view")["draft"] is False
        assert call("change-draft")["was_draft"] is False and call("change-view")["draft"] is True
    except BaseException:
        print(f"pull request {change} may still be Ready: set it to Draft by hand unless the next line says that it is", file=sys.stderr)
        print(f"change-draft: {forge('change-draft', id=change)}", file=sys.stderr)
        raise
    for entry in seen:
        print(f"{entry['status']} {entry['method']}")
    return seen


def main(change):
    assert good("auth-status")["authenticated"] is True
    view = good("change-view", id=change)
    assert view["id"] == change and view["draft"] is True and view["state"] == "opened" and view["head_sha"]
    repo = re.search(r"github\.com/([^/]+/[^/]+)/pull", view["url"]).group(1)

    diff = good("change-diff", id=change)
    assert diff["lines"] > 0
    path, line = first_added_line(diff["diff"])

    plain = good("change-comment", id=change, text=f"{MARKER} (plain)")
    inline = fallback = accepted = line_ends = None
    try:
        line_ends = good("change-comment", id=change, text=CRLF_TEXT)
        kept = [note for note in good("note-list", id=change)["notes"] if note["id"] == line_ends["comment"]]
        assert kept and kept[0]["body"] == CRLF_TEXT, ascii(kept)
        assert plain["inline"] is False and plain["comment"]
        inline = good("change-comment", id=change, text=f"{MARKER} (inline)", file=path, line=line, require_inline=True)
        assert inline["inline"] is True and inline["thread"] == inline["comment"]

        notes = good("note-list", id=change)
        found = [note for note in notes["notes"] if note["id"] == plain["comment"]]
        assert found and MARKER in found[0]["body"] and found[0]["edited"] is False

        threads = good("thread-list", id=change)
        thread = [item for item in threads["threads"] if item["id"] == inline["thread"]]
        assert thread and thread[0]["line"] == line and thread[0]["new_path"] == path and thread[0]["side"] == "new"

        off_diff = forge("change-comment", id=change, text=f"{MARKER} (refused)", file=path, line=NO_SUCH_LINE, require_inline=True)
        accepted = off_diff.get("comment")
        assert not off_diff["ok"] and off_diff["error"]["code"] == "position-rejected", off_diff
        fallback = good("change-comment", id=change, text=f"{MARKER} (fallback)", file=path, line=NO_SUCH_LINE)
        assert fallback["inline"] is False and fallback["reason"] and fallback["comment"]
    finally:
        remove(f"repos/{repo}/issues/comments/{plain['comment']}")
        if line_ends:
            remove(f"repos/{repo}/issues/comments/{line_ends['comment']}")
        if inline:
            remove(f"repos/{repo}/pulls/comments/{inline['comment']}")
        if fallback:
            remove(f"repos/{repo}/issues/comments/{fallback['comment']}")
        if accepted:
            remove(f"repos/{repo}/pulls/comments/{accepted}")

    left = [note for note in good("note-list", id=change)["notes"] if MARKER in note["body"]]
    assert not left, left

    status = good("ci-status", id=change)
    assert status["status"] in ("", "success", "failed", "canceled", "running") and status["url"] == view["url"]
    waited = forge("ci-wait", id=change, budget=0)
    final = ("success", "failed", "canceled")
    assert status["status"] not in final or waited.get("status") == status["status"], waited
    assert waited.get("status") in (*final, "running") or waited["error"]["code"] == "unreadable", waited
    seen = jobs_and_draft_flag(change, repo, view["head_sha"])
    if os.environ.get("AFKV2_EVIDENCE"):
        Path(os.environ["AFKV2_EVIDENCE"], "1-jobs-and-draft-flag.json").write_text(json.dumps(seen, indent=1), encoding="utf-8")
    print(json.dumps({"change": change, "inline_path": path, "inline_line": line, "ci": status["status"]}))
    return 0


if __name__ == "__main__":
    sys.exit(main(sys.argv[1]))
