"""The repository config and the live proof stay out of git: the real commands, in a real clone with linked worktrees."""

import json
import os
import re
import socket
import subprocess
import sys
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

import pytest

from test_to_subtasks import rules_2_contract, write_plan

PLUGIN = Path(__file__).resolve().parents[2]
SETUP = PLUGIN / "skills" / "setup" / "scripts" / "setup.py"
READER = PLUGIN / "scripts" / "afkv2_config.py"
LIVE_BUILD = PLUGIN / "scripts" / "live_build.py"
VERIFICATION = PLUGIN / "skills" / "propose-verification" / "scripts" / "verification_files.py"
CHECK_PLAN = PLUGIN / "skills" / "to-subtasks" / "scripts" / "check_plan.py"
START_GATE = PLUGIN / "skills" / "autopilot" / "scripts" / "start_gate.py"

SERVER = """
import os, sys
from http.server import HTTPServer, SimpleHTTPRequestHandler
open(sys.argv[2], "w").write(os.getcwd())
HTTPServer(("127.0.0.1", int(sys.argv[1])), SimpleHTTPRequestHandler).serve_forever()
"""
PRD = "# PRD\n\n## Acceptance Criteria\n\n- [ ] AC-001 The order list shows each total.\n"
VERIFICATION_PLAN = {
    "ticket": "PROJ-1", "app": "config", "internal": [], "boundaries": [],
    "rows": [{"id": "VR-001", "criteria": ["AC-001"], "story": "1", "given": "an order of 2 lines", "when": "the user asks for the list",
              "then": "the total reads 12.50", "level": "api", "data": "seed orders", "environment": "the live build", "status": "active"}]}
PAGE = {"schema": "afkv2.page/2", "notes": [], "rounds": [{"n": 1, "items": []}]}


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


class Clone:
    """A main checkout and its worktrees. `log` keeps each command with its answer, as evidence for the reader of a run."""

    def __init__(self, root):
        self.root, self.main, self.log, self.ports = root, root / "shop", [], {}
        self.main.mkdir()
        self.git(self.main, "init", "-q", "-b", "main")
        for key, value in (("user.name", "t"), ("user.email", "t@example.test"), ("core.autocrlf", "false")):
            self.git(self.main, "config", key, value)
        (self.main / "server.py").write_text(SERVER, "utf-8")
        self.commit(self.main, "the app")

    def run(self, cwd, argv, payload=None):
        done = subprocess.run([str(part) for part in argv], cwd=cwd, input=json.dumps(payload) if payload else "", capture_output=True,
                              text=True, encoding="utf-8", timeout=180)
        self.log.append(f"{cwd}> {' '.join(str(part) for part in argv)}\nexit {done.returncode}\n{done.stdout}{done.stderr}")
        return done

    def git(self, cwd, *args):
        done = self.run(cwd, ["git", *args])
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()

    def tool(self, cwd, script, *args, payload=None):
        return json.loads(self.run(cwd, [sys.executable, script, *args], payload).stdout)

    def commit(self, folder, message):
        self.git(folder, "add", "-A")
        self.git(folder, "commit", "-q", "-m", message)

    def worktree(self, branch, new=True):
        folder = self.root / "shop-worktrees" / branch.rpartition("/")[2]
        self.git(self.main, "worktree", "add", "-q", *(["-b", branch, folder] if new else [folder, branch]))
        return folder

    def served_from(self, folder):
        return self.root / f"{folder.name}.served.txt"

    def prove(self, folder):
        port = self.ports.setdefault(folder.name, free_port())
        start = f'"{sys.executable}" server.py {port} "{self.served_from(folder)}"'
        block = {"start": start, "address": f"http://127.0.0.1:{port}/", "ready_seconds": 60}
        return self.tool(folder, LIVE_BUILD, "prove", "--live", json.dumps(block))

    def live(self, folder):
        return self.tool(folder, READER, "read").get("live")

    def run_branch(self, feature):
        """The plan folder of the run branch, which holds only the plan."""
        run = self.root / "shop-worktrees" / "a-run"
        self.git(self.main, "worktree", "add", "-q", "--detach", run)
        self.git(run, "checkout", "-q", "--orphan", f"{feature}-run")
        self.git(run, "rm", "-rfq", ".")
        contract = rules_2_contract("0001-a", [("api", "VR-001", "`git --version`")])
        plan = write_plan(run / "plan", {"0001-a": contract}, "> Rules: 2\n> App: config\n> Division: approved 2026-01-05")
        self.commit(run, "plan")
        return plan


@pytest.fixture
def clone(tmp_path, monkeypatch):
    monkeypatch.setenv("GIT_CONFIG_NOSYSTEM", "1")
    monkeypatch.setenv("GIT_CONFIG_GLOBAL", str(tmp_path / "no-user-ignore-rules"))
    made = Clone(tmp_path)
    yield made
    evidence = os.environ.get("AFKV2_EVIDENCE")
    if evidence:
        (Path(evidence) / "commands.txt").write_text("\n\n".join(made.log), "utf-8")


def test_two_features_share_the_settings_and_keep_their_own_live_proof_with_nothing_to_commit(clone, tmp_path):
    setup = clone.tool(clone.main, SETUP, "copy-config", "--spec-folder", "specs")
    assert setup["ok"], setup
    config = clone.main / ".afkv2" / "config.json"
    a, b = clone.worktree("feat/a"), clone.worktree("feat/b")
    for folder in (a, b):
        spec = folder / "specs" / "PROJ-1"
        spec.mkdir(parents=True)
        (spec / "PRD.md").write_text(PRD, "utf-8")
        clone.commit(folder, "the spec")
        settings = clone.tool(folder, READER, "read")
        assert settings["ok"], settings
        assert not (folder / ".afkv2").exists()
        assert (settings["config_file"], settings["repo_root"]) == (str(config), str(folder))

    with ThreadPoolExecutor(2) as pool:
        proof_a, proof_b = pool.map(clone.prove, (a, b))
    assert proof_a["ok"] and proof_b["ok"], (proof_a, proof_b)
    assert clone.live(a) == proof_a["live"] and clone.live(b) == proof_b["live"]
    assert proof_a["live"]["address"] != proof_b["live"]["address"]
    assert Path(clone.served_from(a).read_text()) == a and Path(clone.served_from(b).read_text()) == b

    (tmp_path / "plan.json").write_text(json.dumps(VERIFICATION_PLAN), "utf-8")
    (tmp_path / "page.json").write_text(json.dumps(PAGE), "utf-8")
    written = clone.tool(a, VERIFICATION, "write", "--spec-dir", a / "specs" / "PROJ-1", "--plan", tmp_path / "plan.json",
                         "--doc", tmp_path / "page.json", "--target", "main")
    assert written["ok"], written
    clone.commit(a, "the verification plan")

    clone.git(clone.main, "worktree", "remove", a)
    assert not a.exists()
    assert clone.worktree("feat/a", new=False) == a
    assert clone.live(a) == proof_a["live"]
    plan = clone.run_branch("feat/a")
    checked = clone.tool(a, CHECK_PLAN, plan)
    assert checked["ok"], checked
    clone.served_from(a).unlink()
    gate = clone.tool(a, START_GATE, "check", payload={"plan": str(plan)})
    assert [failure["code"] for failure in gate["error"]["failures"]] == ["forge-not-ready"], "this clone has no remote; all else passes"
    assert Path(clone.served_from(a).read_text()) == a

    for folder in (clone.main, a, b, plan.parent):
        assert clone.git(folder, "status", "--porcelain") == ""
    committed = clone.git(clone.main, "log", "--all", "--name-only", "--format=").split()
    assert "specs/PROJ-1/VERIFICATION.md" in committed and not [name for name in committed if name.startswith(".afkv2")]


ON_COMMIT_AND_CONFIG = {
    "skills/design-system/CATALOG-FORMAT.md": "the `frontends` entry of the repository config names, and it is committed.",
    "skills/propose-verification/SKILL.md": "outside every checkout: commit nothing.",
    "skills/setup/scripts/setup.py": 'git commit -m "Stop tracking .afkv2/config.json"',
}


def test_no_text_of_the_plugin_tells_an_agent_to_commit_the_config():
    """Each sentence that joins a commit and the config is one of the 3 known ones: the catalog, no commit, the untrack report.
    A blank line ends a sentence too, or the code of several functions reads as 1 sentence."""
    found = []
    for path in PLUGIN.rglob("*"):
        name = path.relative_to(PLUGIN).as_posix()
        if path.suffix not in (".md", ".py") or name.startswith("tests/"):
            continue
        for sentence in re.split(r"(?<=[.!?|])\s|\n\s*\n", path.read_text("utf-8")):
            sentence = " ".join(sentence.split())
            if re.search(r"\bcommit", sentence, re.I) and re.search(r"\.afkv2/config\.json|repository config|`live-prove`", sentence):
                found.append((name, sentence))
    assert sorted(name for name, _ in found) == sorted(ON_COMMIT_AND_CONFIG), found
    assert all(ON_COMMIT_AND_CONFIG[name] in sentence for name, sentence in found), found
