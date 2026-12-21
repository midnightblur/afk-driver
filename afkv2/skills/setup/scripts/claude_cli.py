"""The Claude CLI on the path: its version against its release channel, and the advisor value of an earlier setup.

Codex is out of scope: nothing here reads or writes under the Codex folder.
Facts (Claude Code docs): Fable 5.2, the default Claude judge (`scripts/other_provider.py`), needs v2.1.321 or
later; `autoUpdatesChannel` is `latest` (default) or `stable` (setup). The advisor is deprecated and turns off in
January 2027 (code.claude.com/docs/en/advisor, read 2026-12-21), so setup no longer sets it and removes the
`advisorModel` value that an earlier setup set.
"""

from __future__ import annotations

import json
import re
import urllib.request
from pathlib import Path
from typing import Callable, Mapping

from places import Places, has_backup, write_atomic
import tools

ADVISOR = "fable"
FABLE_MIN_VERSION = (2, 1, 321)
RELEASES = "https://downloads.claude.ai/claude-code-releases/{channel}"  # not documented: a miss is a warning
CHANNELS = ("latest", "stable")
UPDATE_COMMANDS = ("claude update", "winget upgrade Anthropic.ClaudeCode", "brew upgrade claude-code",
                   "npm install -g @anthropic-ai/claude-code@latest")
VERSION = re.compile(r"(\d+)\.(\d+)\.(\d+)")

Fetch = Callable[[str], str]


def fetch_text(url: str) -> str:
    with urllib.request.urlopen(url, timeout=15) as answer:  # noqa: S310 - fixed https URL
        return answer.read(64).decode("ascii", "replace")


def _version(text: str) -> tuple[int, int, int] | None:
    found = VERSION.search(text or "")
    return tuple(int(n) for n in found.groups()) if found else None


def _text(version: tuple[int, int, int] | None) -> str | None:
    return ".".join(map(str, version)) if version else None


def _settings(path: Path) -> dict:
    if not path.exists():
        return {}
    data = json.loads(path.read_text(encoding="utf-8"))
    if not isinstance(data, dict):
        raise ValueError(f"{path} is not a JSON object")
    return data


def _error(code: str, reason: str, **extra) -> dict:
    return {"ok": False, "error": {"code": code, "reason": reason}, **extra}


# ================================================================== version

def _installed(run: tools.Runner, cli: str, env: Mapping[str, str]) -> tuple[int, int, int] | None:
    got = run([cli, "--version"], env=env, timeout=60)
    return _version(got.out) if got.code == 0 else None


def check_version(places: Places, run: tools.Runner, env: Mapping[str, str], fetch: Fetch = fetch_text) -> dict:
    """Compare the installed CLI with the newest release of its own channel; when it is older, run
    `claude update` once. The session that runs setup keeps the old version until a new session starts."""
    cli = run.which("claude", env)
    if not cli:
        return {"ok": True, "needed": False, "reason": "no claude program on the path: Claude Code is not used here"}
    installed = _installed(run, cli, env)
    if not installed:
        return _error("no-version", "`claude --version` printed no version")
    channel = _settings(places.claude_user_settings).get("autoUpdatesChannel") or "latest"
    channel = channel if channel in CHANNELS else "latest"
    try:
        newest = _version(fetch(RELEASES.format(channel=channel)))
    except OSError:
        newest = None
    answer = {"installed": _text(installed), "channel": channel, "newest": _text(newest),
              "fable_minimum": _text(FABLE_MIN_VERSION)}
    target = max(t for t in (newest, FABLE_MIN_VERSION) if t)
    if installed >= target:
        return {"ok": True, "action": "current", **answer,
                **({"warning": "the newest release could not be read; only the Fable minimum was checked"}
                   if not newest else {})}
    if channel == "stable" and newest and newest < FABLE_MIN_VERSION:
        return _error("channel-too-old", f"the stable channel serves {_text(newest)}, and Fable 5.2, the default Claude judge, needs "
                      f"{_text(FABLE_MIN_VERSION)}: set autoUpdatesChannel to latest with /config, then run setup "
                      "again", **answer)
    got = run([cli, "update"], env=env, timeout=600)
    after = _installed(run, cli, env)
    answer["update_output"] = (got.out or got.err).strip()[-300:]
    if after and after >= target:
        return {"ok": True, "action": "updated", **answer, "installed": _text(after), "new_session": True}
    return _error("update-required", f"Claude Code {_text(after or installed)} is older than {_text(target)}, and "
                  "`claude update` did not install a newer version. Update with the command of your install "
                  "method, then run setup again", commands=list(UPDATE_COMMANDS), **answer)


# ================================================================== advisor leftovers

def _answer_file(places: Places) -> Path:
    return places.data / "advisor-answer.txt"


def _backup(places: Places) -> Path:
    return places.backup / "advisor" / "settings.json"


def remove_advisor(places: Places) -> str:
    """Take out the `advisorModel` value that the removed advisor step set, then delete that step's answer file
    and settings backup. Setup owns the value when it is still Fable and a backup or a yes (`consent-...`) is on
    record. Answers restored (the backup held an earlier value), removed, kept-changed (another value after a
    yes), not-ours (Fable with no yes on record), absent (no key) or failed (unreadable settings; nothing is
    deleted). Only the one key of the user settings changes."""
    answer_path, saved = _answer_file(places), _backup(places)
    answer = answer_path.read_text(encoding="utf-8").strip() if answer_path.exists() else ""
    backed_up = has_backup(saved)
    path = places.claude_user_settings
    try:
        settings = _settings(path)
        before = _settings(saved) if saved.exists() else {}
    except (ValueError, OSError):
        return "failed"
    value = settings.get("advisorModel")
    if value is None:
        action = "absent"
    elif value != ADVISOR:
        action = "kept-changed" if backed_up or answer.startswith("consent-") else "not-ours"
    elif not backed_up and not answer.startswith("consent-"):
        action = "not-ours"
    else:
        if before.get("advisorModel") is not None:
            settings["advisorModel"] = before["advisorModel"]
            action = "restored"
        else:
            settings.pop("advisorModel")
            action = "removed"
        try:
            write_atomic(path, (json.dumps(settings, indent=2, ensure_ascii=False) + "\n").encode("utf-8"))
        except OSError:
            return "failed"
    for leftover in (answer_path, saved, saved.with_name(saved.name + ".absent")):
        leftover.unlink(missing_ok=True)
    if saved.parent.exists() and not any(saved.parent.iterdir()):
        saved.parent.rmdir()
    return action
