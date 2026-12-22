"""Fixtures: a temporary home, data folder, repository and plugin tree, and an
in-process fake for every outside command except git."""

from __future__ import annotations

import json
import os
import re
import subprocess
import sys
from pathlib import Path
from typing import Mapping

import pytest

SCRIPTS = Path(__file__).resolve().parents[2] / "skills" / "setup" / "scripts"
sys.path.insert(0, str(SCRIPTS))
sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "scripts"))

import tools  # noqa: E402
from places import Places  # noqa: E402
import setup  # noqa: E402
from setup_test_v1_facts import (  # noqa: E402
    BEHAVIORS_END, BEHAVIORS_START, BRANCH_GATE_MARKER, NEW_ID, PRECOMMIT_MARKER, STUB_INSTALL_NOTE, STUB_ROOT_LINE,
    V1_CONFIG_FOLDER, V1_ID)

SHA = "0123456789ab"


def git_env(home: Path) -> dict:
    """git with no user or system config, so a developer's ignore rules stay out."""
    env = dict(os.environ)
    env.update({"HOME": str(home), "USERPROFILE": str(home), "XDG_CONFIG_HOME": str(home / ".config"),
                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": str(home / ".gitconfig-test")})
    return env


class FakeRunner(tools.Runner):
    """git runs for real; codex, npm, winget and the shell probes are fakes."""

    def __init__(self, places: Places):
        self.places = places
        self.calls: list[list[str]] = []
        self.paths: dict[str, str] = {"bash": "/bin/bash", "rg": "/tools/rg/rg"}
        self.shell_has_rg: dict[str, bool] = {"bash": True}
        self.lavish: str | None = "0.1.63"
        self.mermaid: str | None = None
        self.mermaid_install_env: Mapping[str, str] | None = None
        self.codex_cli = True
        self.winget_installs = True
        self.npm_fails = False
        self.npm_ls_fails = False
        self.git_common_dir_fails = False
        self.python_version = "Python 3.12.4\n"
        self.icacls_fails = False

    def which(self, name, env=None):
        if name == "git":
            return super().which(name, env)
        return self.paths.get(name)

    def __call__(self, argv, env=None, timeout=300):
        argv = list(argv)
        self.calls.append(argv)
        self.last_env = env
        name = os.path.basename(argv[0]).split(".")[0]
        if name == "git":
            if self.git_common_dir_fails and "--git-common-dir" in argv:
                return tools.Result(128, "", "fatal: detected dubious ownership")
            done = subprocess.run(argv, capture_output=True, text=True, env=git_env(self.places.home))
            return tools.Result(done.returncode, done.stdout, done.stderr)
        if name == "icacls":
            return tools.Result(5, "", "Access is denied.") if self.icacls_fails else tools.Result(0)
        if name == "codex":
            return self._codex()
        if name == "npm":
            return self._npm(argv)
        if name == "mmdc":
            return tools.Result(0, f"{self.mermaid}\n") if "mmdc" in self.paths else tools.Result(127, "", "mmdc not found")
        if name == "winget":
            if self.winget_installs:
                self.paths["rg"] = "/winget/links/rg"
                return tools.Result(0, "installed")
            return tools.Result(1, "", "winget failed")
        if name in self.shell_has_rg:
            return tools.Result(0 if self.shell_has_rg[name] else 1)
        if name in ("python3", "python", "py"):
            return tools.Result(0, self.python_version) if name in self.paths else tools.Result(127)
        return tools.Result(127, "", f"{name} not faked")

    def _codex(self):
        if not self.codex_cli or not self.places.codex_config.exists():
            return tools.Result(127, "", "codex not found")
        tables = re.findall(r'\[plugins\."([^"]+)"\]\r?\n(?:enabled = (true|false))?',
                            self.places.codex_config.read_bytes().decode("utf-8"))
        rows = ["PLUGIN              STATUS               VERSION  SOURCE"]
        for plugin_id, value in sorted(tables):
            status = "installed, disabled" if value == "false" else "installed, enabled"
            rows.append(f"{plugin_id:<20}{status:<21}1.0.0    local")
        return tools.Result(0, "\n".join(rows) + "\n")

    def _npm(self, argv):
        if tools.MERMAID_PACKAGE in " ".join(argv):
            return self._npm_mermaid(argv)
        if argv[1] == "ls":
            if self.npm_ls_fails:
                return tools.Result(127, "", "npm not found")
            if not self.lavish:
                return tools.Result(1, "{}")
            return tools.Result(0, json.dumps({"dependencies": {"lavish-axi": {"version": self.lavish}}}))
        if self.npm_fails:
            return tools.Result(1, "", "npm failed")
        if argv[1] == "install":
            self.lavish = argv[3].split("@", 1)[1]
        elif argv[1] == "uninstall":
            self.lavish = None
        return tools.Result(0)

    def _npm_mermaid(self, argv):
        if argv[1] == "ls":
            if self.npm_ls_fails:
                return tools.Result(127, "", "npm not found")
            if not self.mermaid:
                return tools.Result(1, "{}")
            return tools.Result(0, json.dumps({"dependencies": {tools.MERMAID_PACKAGE: {"version": self.mermaid}}}))
        if self.npm_fails:
            return tools.Result(1, "", "npm failed")
        package = argv[3]
        self.mermaid = package.rsplit("@", 1)[1] if package.count("@") > 1 else "11.4.2"
        self.mermaid_install_env = self.last_env
        self.paths["mmdc"] = "/npm/mmdc"
        return tools.Result(0)


class FakeUserEnv:
    """The user environment store as a dict; no test writes the real one."""

    def __init__(self, **values):
        self.values = dict(values)
        self.broken = False

    def get(self, name):
        return self.values.get(name)

    def set(self, name, value):
        if self.broken:
            raise OSError("access denied")
        self.values[name] = value

    def delete(self, name):
        if self.broken:
            raise OSError("access denied")
        self.values.pop(name, None)


@pytest.fixture
def env(tmp_path):
    home = tmp_path / "home"
    home.mkdir()
    return {"USERPROFILE": str(home), "HOME": str(home), "LOCALAPPDATA": str(tmp_path / "local"),
            "PATH": os.environ.get("PATH", "")}


@pytest.fixture
def places(env):
    return Places.from_env(env)


@pytest.fixture
def runner(places):
    return FakeRunner(places)


@pytest.fixture
def system(runner):
    return setup.System(run=runner, windows=False, add_to_user_path=lambda _f: False,
                        is_terminal=lambda: True)


@pytest.fixture
def repo(tmp_path):
    path = tmp_path / "repo"
    path.mkdir()
    subprocess.run(["git", "init", "-q", str(path)], check=True, env=git_env(tmp_path / "home"))
    return path


@pytest.fixture
def git(tmp_path):
    """Runs git in a folder with no user config, and answers its output."""
    def run(folder, *args):
        done = subprocess.run(["git", "-c", "user.name=t", "-c", "user.email=t@example.test", *map(str, args)], cwd=folder,
                              capture_output=True, text=True, env=git_env(tmp_path / "home"), stdin=subprocess.DEVNULL)
        assert done.returncode == 0, done.stderr
        return done.stdout.strip()
    return run


@pytest.fixture
def worktree(repo, git):
    """A linked worktree of `repo`."""
    git(repo, "commit", "-q", "--allow-empty", "-m", "start")
    folder = repo.parent / "repo-worktrees" / "a"
    git(repo, "worktree", "add", "-q", "-b", "feat/a", folder)
    return folder


@pytest.fixture
def plugin_root(tmp_path):
    root = tmp_path / "plugin"
    (root / "hooks").mkdir(parents=True)
    (root / "hooks" / "core-behaviors.txt").write_text(
        f"afkv2-core-behaviors begin {SHA}\nrule one\nafkv2-core-behaviors end {SHA}\n",
        encoding="utf-8")
    return root


def end_marker(sha: str = SHA) -> str:
    return f"afkv2-core-behaviors end {sha}"


def v1_block(eol: str = "\n") -> str:
    return eol.join([BEHAVIORS_START, "v1 rule", BEHAVIORS_END]) + eol


def v1_stub(hook: str) -> bytes:
    marker = PRECOMMIT_MARKER if hook == "pre-commit" else BRANCH_GATE_MARKER
    return (f"#!/usr/bin/env bash\n# {marker} {STUB_INSTALL_NOTE}\n"
            f"{STUB_ROOT_LINE}\nexec bash /v1/hooks/gate \"$@\"\n").encode("utf-8")


def hooks_dir(repo: Path) -> Path:
    return repo / ".git" / "hooks"


def write_codex_config(places: Places, v1_on: bool = True, new_on: bool = True) -> str:
    text = ("model = \"x\"\n\n"
            f"[plugins.\"{V1_ID}\"]\nenabled = {str(v1_on).lower()}\n\n"
            f"[plugins.\"{NEW_ID}\"]\nenabled = {str(new_on).lower()}\n")
    places.codex_config.parent.mkdir(parents=True, exist_ok=True)
    places.codex_config.write_text(text, encoding="utf-8")
    return text


V1_CONFIG = (b"tracker: github-issues\nforge: github\ngithub-issues:\n  repo: o/r\ngithub:\n  remote: origin\n"
             b"repo-files:\n  spec-dir: 'docs/specs/{workId}'\n")


def make_world(places: Places, repo: Path) -> dict[Path, bytes]:
    """A machine on v1: blocks in both files, stubs, a v1 config, both plugins on."""
    files = {}
    for provider, text in (("claude", "mine\r\n" + v1_block("\r\n") + "more\r\n"),
                           ("codex", v1_block() + "codex\n")):
        path = places.instruction_file(provider)
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(text.encode())
        files[path] = path.read_bytes()
    for hook in ("pre-commit", "reference-transaction"):
        (hooks_dir(repo) / hook).write_bytes(v1_stub(hook))
        files[hooks_dir(repo) / hook] = v1_stub(hook)
    (repo / V1_CONFIG_FOLDER).mkdir()
    (repo / V1_CONFIG_FOLDER / "config.yaml").write_bytes(V1_CONFIG)
    files[repo / V1_CONFIG_FOLDER / "config.yaml"] = V1_CONFIG
    places.claude_user_settings.write_text(
        json.dumps({"enabledPlugins": {V1_ID: True, NEW_ID: True}}), encoding="utf-8")
    files[places.claude_user_settings] = places.claude_user_settings.read_bytes()
    write_codex_config(places)
    files[places.codex_config] = places.codex_config.read_bytes()
    return files


def prepared_world(places: Places, repo: Path) -> dict[Path, bytes]:
    """`make_world` after setup's install record, with both hooks fired since."""
    files = make_world(places, repo)
    setup.write_install_record(places, {"path": "/py", "version": "3.12"}, "/rg")
    fire(places, "claude")
    fire(places, "codex")
    return files


def fire(places: Places, provider: str, later: float = 5.0) -> None:
    """Write a fired record newer than the install record."""
    record = places.fired_record(provider)
    record.parent.mkdir(parents=True, exist_ok=True)
    record.write_text("fired\n", encoding="utf-8")
    installed = setup.read_install_record(places).get("installed")
    if installed:
        from datetime import datetime
        stamp = datetime.fromisoformat(installed).timestamp() + later
        os.utime(record, (stamp, stamp))
