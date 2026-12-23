"""read_ticket.py over the real GitHub tracker port: only the `gh` command is a stub."""

import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parents[2] / "skills" / "grill-requirements" / "scripts" / "read_ticket.py"

ISSUE = {"number": 7, "title": "Export orders to a file", "state": "OPEN", "url": "https://example.invalid/issues/7",
         "body": "Users need their orders in a file.",
         "comments": [{"author": {"login": "ana"}, "body": "One file per order.", "createdAt": "2026-01-02T09:00:00Z"}]}

STUB = """import json, sys
args = sys.argv[1:]
issue = json.loads({issue!r})
if {failure!r}:
    sys.exit({failure!r})
if args[:2] == ["issue", "view"]:
    print(json.dumps({{name: issue.get(name) for name in args[args.index("--json") + 1].split(",")}}))
elif args[:2] in (["issue", "list"], ["search", "issues"]):
    print("[]")
else:
    sys.exit("the stub does not know: " + " ".join(args))
"""


def _stub_gh(folder, failure):
    folder.mkdir()
    script = folder / "gh_stub.py"
    script.write_text(STUB.format(issue=json.dumps(ISSUE), failure=failure), "utf-8")
    if os.name == "nt":
        (folder / "gh.cmd").write_text(f'@"{sys.executable}" "{script}" %*\n', "utf-8")
    else:
        command = folder / "gh"
        command.write_text(f'#!/bin/sh\nexec "{sys.executable}" "{script}" "$@"\n', "utf-8")
        command.chmod(0o755)
    return folder


def _read(tmp_path, failure=""):
    """Run the script in a GitHub repository; `failure` is what `gh` says when it refuses."""
    repo = tmp_path / "repo"
    (repo / ".afkv2").mkdir(parents=True)
    (repo / ".afkv2" / "config.json").write_text(json.dumps(
        {"forge": "github", "tracker": {"kind": "github-issues", "repo": "acme/shop"}, "spec_folder": "docs"}), "utf-8")
    subprocess.run(["git", "init", "-q", str(repo)], check=True)
    out = tmp_path / "ticket.json"
    env = {**os.environ, "PATH": f"{_stub_gh(tmp_path / 'bin', failure)}{os.pathsep}{os.environ['PATH']}"}
    run = subprocess.run([sys.executable, str(SCRIPT), "--ticket", "7", "--out", str(out)],
                         cwd=repo, env=env, capture_output=True, text=True, encoding="utf-8", timeout=60)
    return run, out


def test_a_github_issue_reads_with_its_title_text_and_comments(tmp_path):
    run, out = _read(tmp_path)

    assert run.returncode == 0, run.stdout + run.stderr
    assert json.loads(run.stdout)["unread_links"] == []
    ticket = json.loads(out.read_text("utf-8"))
    assert ticket["title"] == "Export orders to a file"
    assert ticket["status"] == "OPEN"
    assert ticket["description"] == "Users need their orders in a file."
    assert [(c["author"], c["text"]) for c in ticket["comments"]] == [("ana", "One file per order.")]


@pytest.mark.parametrize("failure, code", [
    ("GraphQL: Could not resolve to an issue or pull request with the number of 7.", "not-found"),
    ("HTTP 403: Resource not accessible by personal access token", "forbidden"),
])
def test_an_issue_that_gh_refuses_is_refused_and_writes_no_ticket(tmp_path, failure, code):
    run, out = _read(tmp_path, failure)

    answer = json.loads(run.stdout)
    assert (run.returncode, answer["ok"], answer["error"]["code"]) == (1, False, code), run.stdout + run.stderr
    assert failure in answer["error"]["reason"]
    assert not out.exists()
