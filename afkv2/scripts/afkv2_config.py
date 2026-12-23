"""Read a repository's `.afkv2/config.json` and the proven live block of the branch; answer one JSON object.

Command: `afkv2_config.py read [--start DIR] [--no-frontends]`. `--no-frontends` skips the `frontends` list. Exit 0 ok, 1 refused, 2 unreadable input.

Git ignores the config, so a new worktree has no copy: a linked worktree with no file of its own reads the file of the
main checkout. The proven live block of each branch is a file in the git folder that all worktrees share.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import subprocess
import sys
from pathlib import Path, PurePath
from urllib.parse import quote, urlsplit

CONFIG_DIR = ".afkv2"
CONFIG_FILE = "config.json"
DATA_FOLDER_NAME = "afkv2"
TRACKER_KINDS = ("jira", "github-issues")
OWNERSHIP_GRADES = ("own", "shared")
FORGE_KINDS = ("github", "gitlab")
LIVE_READY_SECONDS = 120
LIVE_FIELDS = ("start", "address", "ready_seconds", "stop", "needs", "proven_at", "proven_head")
PROOF_FIELDS = ("proven_at", "proven_head")
LIVE_FOLDER = "live"
BRANCH_HEAD = "ref: refs/heads/"
REFTABLE_HEAD = ".invalid"  # the branch that the HEAD file names in git's reftable format, whatever is checked out
GIT_SECONDS = 60
VARIABLE_NAME = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")
FRONTEND_FIELDS = ("name", "source", "catalog")
FRONTEND_NAME = re.compile(r"[a-z0-9]+(-[a-z0-9]+)*")

EXIT_OK = 0
EXIT_REFUSED = 1
EXIT_UNREADABLE = 2
UNREADABLE_CODES = frozenset({"unreadable", "no-data-folder", "usage"})


class Refusal(Exception):
    def __init__(self, code: str, reason: str) -> None:
        super().__init__(reason)
        self.code = code
        self.reason = reason


def read_config(start: str | os.PathLike | None = None, *, with_live: bool = True, with_frontends: bool = True) -> dict:
    """Resolve the `.afkv2` values for the checkout that holds `start` (default: cwd). Each path is inside that checkout,
    also when `config_file` is the file of the main checkout. `live` is the block proven on this branch. With none,
    `live_draft` is the block proven last on another branch, without its proof: a start to try, not a proven build.

    `with_live=False` skips both, so a caller can replace a bad block.
    `with_frontends=False` skips the `frontends` list, so a caller that never reads it is not refused by a bad one."""
    try:
        config_file, repo_root = _find_config(Path(start or os.getcwd()).resolve())
        raw = _load(config_file)
        answer = {
            "ok": True,
            "repo_root": str(repo_root),
            "config_file": str(config_file),
            "spec_folder": _spec_folder(raw, repo_root),
            "tracker": _tracker(raw),
            "ownership": _ownership(raw),
            "forge": _forge(raw),
            "data_folder": str(data_folder()),
        }
        if with_frontends:
            answer["frontends"] = _check_frontends(raw.get("frontends"))
        if with_live:
            answer |= _live(raw.get("live"), repo_root, own=config_file.is_relative_to(repo_root))
        return answer
    except Refusal as refusal:
        return {"ok": False, "error": {"code": refusal.code, "reason": refusal.reason}}


def data_folder() -> Path:
    base = os.environ.get("LOCALAPPDATA")
    if not base:
        raise Refusal("no-data-folder", "LOCALAPPDATA is not set; the afkv2 data folder is %LOCALAPPDATA%\\afkv2")
    return Path(base) / DATA_FOLDER_NAME


def exit_code(answer: dict) -> int:
    if answer.get("ok"):
        return EXIT_OK
    return EXIT_UNREADABLE if answer["error"]["code"] in UNREADABLE_CODES else EXIT_REFUSED


def config_path(top: Path) -> Path:
    """The config file of the checkout at `top`: its own when it has one, else the place of it in the main checkout."""
    own, main = top / CONFIG_DIR / CONFIG_FILE, main_checkout(top)
    return own if own.is_file() or main is None else main / CONFIG_DIR / CONFIG_FILE


def main_checkout(start: Path) -> Path | None:
    """The main checkout of the linked worktree that holds `start`: the folder of the shared `.git`. None for any other
    folder, and when the shared git folder has another name, as in a submodule or a bare repository."""
    own, shared = _git_folders(start)
    return shared.parent if shared != own and shared.name == ".git" else None


def live_record(start: Path) -> Path | None:
    """The file of the live block proven on the branch that is checked out at `start`; None with no branch."""
    own, shared = _git_folders(start)
    branch = _branch(own, start)
    return shared / DATA_FOLDER_NAME / LIVE_FOLDER / f"{quote(branch, safe='')}.json" if branch else None


def _live(old_block: object, repo_root: Path, own: bool) -> dict:
    """The `live` or `live_draft` of `read_config`. `old_block` is the one that an older version kept in the config: a
    proof of this branch only when the file is the checkout's `own`."""
    record = live_record(repo_root)
    if record is not None and record.is_file():
        return {"live": live_block(_load(record))}
    if own and old_block is not None:
        return {"live": live_block(old_block)}
    records = (_git_folders(repo_root)[1] / DATA_FOLDER_NAME / LIVE_FOLDER).glob("*.json")
    for other in [*sorted(records, key=lambda path: path.stat().st_mtime, reverse=True), None]:
        try:
            block = live_block(_load(other) if other else old_block)
        except Refusal:  # a bad block of another branch never stops this one
            continue
        return {"live_draft": {name: value for name, value in block.items() if name not in PROOF_FIELDS}}
    return {}


def _git_folders(start: Path) -> tuple[Path, Path]:
    """The git folder of the checkout that holds `start`, and the one its worktrees share: the same but in a linked worktree."""
    top = next((folder for folder in (start, *start.parents) if (folder / ".git").exists()), start)
    own = top / ".git"
    if own.is_file():
        own = (top / _line(own).removeprefix("gitdir:").strip()).resolve()
    shared = _line(own / "commondir")
    return own, (own / shared).resolve() if shared else own


def _branch(git_folder: Path, checkout: Path) -> str | None:
    head = _line(git_folder / "HEAD")
    branch = head.removeprefix(BRANCH_HEAD) if head.startswith(BRANCH_HEAD) else ""
    if branch == REFTABLE_HEAD:
        try:
            done = subprocess.run(["git", "symbolic-ref", "--quiet", "--short", "HEAD"], cwd=checkout, capture_output=True, text=True,
                                  encoding="utf-8", stdin=subprocess.DEVNULL, timeout=GIT_SECONDS)
        except (OSError, subprocess.TimeoutExpired) as error:
            raise Refusal("git-failed", f"git symbolic-ref HEAD: {error}") from None
        if done.returncode > 1:  # 1 is a detached HEAD
            raise Refusal("git-failed", f"git symbolic-ref HEAD: {done.stderr.strip()}")
        branch = done.stdout.strip()
    return branch or None


def _line(file: Path) -> str:
    """The text of a one-line git file; empty when there is none."""
    try:
        return file.read_text(encoding="utf-8").strip()
    except (OSError, UnicodeDecodeError):
        return ""


def _find_config(start: Path) -> tuple[Path, Path]:
    """The config file to read, and the folder that its paths are relative to."""
    for folder in (start, *start.parents):
        if (folder / CONFIG_DIR / CONFIG_FILE).is_file() or (folder / ".git").exists():
            break
    config_file = config_path(folder)
    if not config_file.is_file():
        main = main_checkout(folder)
        raise Refusal("no-config", f"no {CONFIG_DIR}/{CONFIG_FILE} between {start} and its repository root"
                                   f"{f', and none in the main checkout {main}' if main else ''}; /afkv2:setup writes it")
    return config_file, folder


def _load(config_file: Path) -> dict:
    try:
        raw = json.loads(config_file.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, json.JSONDecodeError) as error:
        raise Refusal("unreadable", f"{config_file}: {error}") from error
    if not isinstance(raw, dict):
        raise Refusal("bad-value", f"config: {config_file} must hold one JSON object")
    return raw


def _spec_folder(raw: dict, repo_root: Path) -> str:
    value = raw.get("spec_folder")
    if not isinstance(value, str) or not value.strip():
        raise Refusal("bad-value", "spec_folder: a non-empty folder path relative to the repository root is required")
    if PurePath(value).anchor or ".." in PurePath(value).parts:
        raise Refusal("bad-value", f"spec_folder: {value!r} must stay inside the repository root")
    return str(repo_root / value)


def _tracker(raw: dict) -> dict | None:
    value = raw.get("tracker")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise Refusal("bad-value", "tracker: an object with a kind is required")
    if value.get("kind") not in TRACKER_KINDS:
        raise Refusal("bad-value", f"tracker.kind: {value.get('kind')!r} is not one of {', '.join(TRACKER_KINDS)}")
    return value


def _ownership(raw: dict) -> dict | None:
    value = raw.get("ownership")
    if value is None:
        return None
    if not isinstance(value, dict):
        raise Refusal("bad-value", "ownership: an object with own and shared lists is required")
    for grade, globs in value.items():
        if grade not in OWNERSHIP_GRADES:
            raise Refusal("bad-value", f"ownership.{grade}: not one of {', '.join(OWNERSHIP_GRADES)}")
        if not isinstance(globs, list) or not all(isinstance(g, str) and g.strip() for g in globs):
            raise Refusal("bad-value", f"ownership.{grade}: a list of non-empty path globs is required")
    return value


def _forge(raw: dict) -> str | None:
    value = raw.get("forge")
    if value is None:
        return None
    if value not in FORGE_KINDS:
        raise Refusal("bad-value", f"forge: {value!r} is not one of {', '.join(FORGE_KINDS)}")
    return value


def _check_frontends(value: object) -> list[dict]:
    """The `frontends` list as written, `[]` when absent; a bad entry refuses `bad-value` naming its field.
    Paths stay relative to the repository root."""
    if value is None:
        return []
    if not isinstance(value, list):
        raise Refusal("bad-value", "frontends: a list of {name, source, catalog} entries is required")
    names, catalogs = set(), set()
    for index, entry in enumerate(value):
        field = f"frontends[{index}]"
        if not isinstance(entry, dict):
            raise Refusal("bad-value", f"{field}: an object with name, source and catalog is required")
        for name in entry:
            if name not in FRONTEND_FIELDS:
                raise Refusal("bad-value", f"{field}.{name}: not one of {', '.join(FRONTEND_FIELDS)}")
        name = entry.get("name")
        if not isinstance(name, str) or not FRONTEND_NAME.fullmatch(name):
            raise Refusal("bad-value", f"{field}.name: {name!r} is not lower case letters, digits and dashes")
        if name in names:
            raise Refusal("bad-value", f"{field}.name: {name!r} is already the name of another frontend")
        names.add(name)
        for key in ("source", "catalog"):
            path = entry.get(key)
            if not isinstance(path, str) or not path.strip():
                raise Refusal("bad-value", f"{field}.{key}: a non-empty path relative to the repository root is required")
            if PurePath(path).anchor or ".." in PurePath(path).parts:
                raise Refusal("bad-value", f"{field}.{key}: {path!r} must stay inside the repository root")
        catalog = PurePath(entry["catalog"]).as_posix()
        if catalog.casefold() in catalogs:
            raise Refusal("bad-value", f"{field}.catalog: {catalog!r} is already the catalog of another frontend")
        catalogs.add(catalog.casefold())
    return [{key: entry[key] for key in FRONTEND_FIELDS} for entry in value]


def live_block(value: object) -> dict:
    """The `live` block with its defaults; a bad field refuses `bad-value`. `needs` holds variable names, never values."""
    if not isinstance(value, dict):
        raise Refusal("bad-value", "live: an object with start and address is required")
    for name in value:
        if name not in LIVE_FIELDS:
            raise Refusal("bad-value", f"live.{name}: not one of {', '.join(LIVE_FIELDS)}")
    start = value.get("start")
    if not isinstance(start, str) or not start.strip():
        raise Refusal("bad-value", "live.start: a non-empty command line is required")
    address = value.get("address")
    try:
        parts = urlsplit(address) if isinstance(address, str) else None
    except ValueError:
        parts = None
    if parts is None or parts.scheme not in ("http", "https") or not parts.hostname:
        raise Refusal("bad-value", f"live.address: {address!r} is not an http or https URL")
    ready = value.get("ready_seconds", LIVE_READY_SECONDS)
    if not isinstance(ready, int) or isinstance(ready, bool) or ready <= 0:
        raise Refusal("bad-value", f"live.ready_seconds: {ready!r} is not a whole number of seconds above 0")
    stop = value.get("stop")
    if stop is not None and (not isinstance(stop, str) or not stop.strip()):
        raise Refusal("bad-value", "live.stop: a non-empty command line or null is required")
    needs = value.get("needs", [])
    if not isinstance(needs, list) or not all(isinstance(n, str) and VARIABLE_NAME.fullmatch(n) for n in needs):
        raise Refusal("bad-value", "live.needs: a list of variable names is required; a value is never stored")
    for name in PROOF_FIELDS:
        if value.get(name) is not None and not isinstance(value[name], str):
            raise Refusal("bad-value", f"live.{name}: a string or null is required")
    return {"start": start, "address": address, "ready_seconds": ready, "stop": stop, "needs": list(needs),
            "proven_at": value.get("proven_at"), "proven_head": value.get("proven_head")}


class _Parser(argparse.ArgumentParser):
    def error(self, message: str) -> None:
        raise Refusal("usage", message)


def main(argv: list[str] | None = None) -> int:
    parser = _Parser(prog="afkv2_config.py", add_help=False)
    parser.add_argument("verb", choices=["read"])
    parser.add_argument("--start", default=None)
    parser.add_argument("--no-frontends", action="store_true")
    try:
        args = parser.parse_args(argv)
        answer = read_config(args.start, with_frontends=not args.no_frontends)
    except Refusal as refusal:
        answer = {"ok": False, "error": {"code": refusal.code, "reason": refusal.reason}}
    print(json.dumps(answer))
    return exit_code(answer)


if __name__ == "__main__":
    sys.exit(main())
