"""The live proof of skills/prototype: `prototype_live.py [--model NAME] [--plugin DIR] [--keep DIR]`.

A small web app of a borrowing desk has 6 screens. A feature lets a clerk pause a loan. It adds 1 screen, Pause rules, and it
affects 4 screens of today. No story names them: the list of loans, the page of 1 loan, the counts of the home page and the
reminders. The members and the tools do not change. A fresh headless Claude drafts the mockup by steps 1 to 3 of the skill.

Chrome then walks the mockup from its first screen, by each link, row and control of the reviewer bar. For each affected
screen, 1 screen of the mockup must hold each part that the app shows today, and words on the change of its own, and a reviewer
note must link it. Words that the untouched screen of the tools also shows, such as the reviewer bar, do not count. Each check compares with fixed words. `1-today.jpg` and
`2-mockup.jpg` show the affected screens of the app and of the mockup, and `3-checks.json` what each check saw; the 3 files
go to `AFKV2_EVIDENCE`.

Run it by hand after a change of the skill. It needs node, Chrome, a signed-in `claude`, and the browser driver that
/afkv2:setup registered. `--plugin` names another plugin folder, such as an older one. One JSON answer on stdout, and each
failed check on stderr; exit 0: each check holds.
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
from pathlib import Path
from types import SimpleNamespace

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mockup_live as live  # noqa: E402

SOURCE = HERE / "prototype"
SPEC = "specs/DEMO-1"
LIMIT_S = 1500
TOOLS = "Bash,Read,Edit,Write,Glob,Grep,Agent,ToolSearch,TaskOutput,TaskStop,mcp__chrome-devtools"
TODAY = {  # each affected screen: its route in the app, and each part that it shows today
    "the list of loans": ("#/loans", ["State", "Member", "Due before", "Clear filters", "Print list", "New loan", "Taken on", "Due back",
                                      "Shelf", "Deposit", "Rows per page"]),
    "the page of a loan": ("#/loan?id=41", ["Take back", "Extend", "Report damage", "Print receipt", "Shelf", "Taken on", "Due back", "Phone",
                                            "Member since", "Open loans", "Paid by", "Kept for damage", "History"]),
    "the home page": ("#/home", ["Out now", "Due today", "Late", "Free tools", "Latest returns", "Returned on"]),
    "the reminders": ("#/reminders", ["Send by", "Send to all", "Skip this week", "Days late", "Last reminder", "Due back"]),
}
NEW = "the new page Pause rules"
UNTOUCHED = ["Tools", "Add tool", "Bought in"]  # a screen that the feature does not affect: its words, such as the reviewer bar and the menu, say no change
CHANGE = r"[^.]{0,40}\bpaus\w*[^.]{0,40}"
PROMPT = """The developer runs /afkv2:prototype for the ticket DEMO-1, and is at the keyboard. Follow {skill}/SKILL.md.
<this skill's folder> is {skill}, and <python> is {python}.

This is a rehearsal, and these facts bind over the skill: do steps 1 to 3 only. Show nothing in lavish, take no notes, settle
nothing and commit nothing. Stop the app that you started. The developer answers no question now: write each question in your
last message, and go on with your own best reading. Your last message names the mockup file."""


def project(root):
    """The repository of the app, with its live block and the requirements of the feature."""
    work, port = root / "work", live.free_port()
    shutil.copytree(SOURCE / "app", work / "app")
    shutil.copytree(SOURCE / "specs", work / SPEC)
    live.write(work / ".afkv2" / "config.json", json.dumps({
        "spec_folder": "specs", "tracker": {"kind": "jira"}, "frontends": [{"name": "desk", "source": "app", "catalog": "catalog"}],
        "live": {"start": f"python -m http.server {port} --bind 127.0.0.1 --directory app", "address": f"http://127.0.0.1:{port}/",
                 "ready_seconds": 30}}, indent=2) + "\n")
    git = live.plan_fixture.git
    git(work, "init", "-q", "-b", "feat/demo-1")
    git(work, "config", "user.email", "demo@example.com")
    git(work, "config", "user.name", "Demo")
    git(work, "add", "-A")
    git(work, "commit", "-qm", "The app, and the requirements of DEMO-1")
    return SimpleNamespace(root=root, work=work, port=port)


def draft(world, plugin, model):
    """The mockup of a fresh agent, and what its run took."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "HERDR_", "AFKV2_"))}
    env["MCP_TOOL_TIMEOUT"] = "60000"
    command = [shutil.which("claude"), "-p", "--setting-sources", "project", "--strict-mcp-config", "--mcp-config", str(live.driver_config(world.root)),
               "--permission-mode", "acceptEdits", "--allowedTools", TOOLS, "--add-dir", str(plugin), "--add-dir", str(world.root),
               "--no-session-persistence", "--output-format", "stream-json", "--verbose", *(["--model", model] if model else [])]
    prompt = PROMPT.format(skill=(plugin / "skills" / "prototype").as_posix(), python=Path(sys.executable).as_posix())
    with (world.root / "run.jsonl").open("wb") as out:
        running = subprocess.Popen(command, cwd=world.work, env=env, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT)
        try:
            running.communicate(prompt.encode("utf-8"), timeout=LIMIT_S)
        except subprocess.TimeoutExpired:
            live.stop_tree(running.pid)
            running.wait(10)
        finally:
            live.stop_port(world.port)
    lines = [line for line in live.read(world.root / "run.jsonl").splitlines() if '"type":"result"' in line]
    assert lines, f"the agent did not finish in {LIMIT_S} s: {world.root / 'run.jsonl'}"
    result = json.loads(lines[-1])
    assert not result.get("is_error"), f"the agent did not finish: {result.get('result')}"
    live.write(world.root / "answer.md", result.get("result") or "")
    pages = list((world.work / SPEC / "prototype").glob("*.html"))
    assert len(pages) == 1, f"expected 1 mockup file, found {[page.name for page in pages]}"
    return pages[0], {"seconds": round(result["duration_ms"] / 1000), "dollars": round(result.get("total_cost_usd") or 0, 2),
                      "bytes": pages[0].stat().st_size}


def walk(world, address, name):
    folder = world.root / name
    folder.mkdir()
    return [{**seen, "picture": folder / f"{n}.png"}
            for n, seen in enumerate(json.loads(live.node(world.root, live.SOURCE / "moves.mjs", "walk", address, folder, limit=300)))]


def screen_of(seen):
    """The name of the screen of a route: `#/loan?id=41` is a state of `#/loan`."""
    return re.split(r"[?/]", seen["route"].removeprefix("#/"))[0]


def words_of(routes, without=frozenset()):
    return " ".join(part for route in routes for part in route["parts"] if part not in without)


def missing(words, parts):
    return [part for part in parts if part.lower() not in words.lower()]


def check(routes):
    """What each check saw, the failed checks, and the picture of the mockup for each affected screen."""
    seen, failed, pictures, screens = {}, [], {}, {}
    for route in routes:
        screens.setdefault(screen_of(route), []).append(route)
    if len(screens) > 1:
        screens.pop("", None)  # the start address shows a screen that also has its own route
    listed = {re.split(r"[?/]", link.removeprefix("#/"))[0] for route in routes for note in route["notes"] for link in note["links"]}
    untouched = min(screens, key=lambda one: len(missing(words_of(screens[one]), UNTOUCHED)))
    shared = {part for route in screens[untouched] for part in route["parts"]}
    for name, (_, parts) in TODAY.items():
        # Each row or card of a mockup can lead to its own state of 1 screen, so the words of all its states count.
        best = min(screens, key=lambda one: len(missing(words_of(screens[one]), parts)))
        states = screens[best]
        lost, change = missing(words_of(states), parts), re.findall(CHANGE, words_of(states, shared), re.I)
        pictures[name] = next((route["picture"] for route in states if re.search(CHANGE, words_of([route], shared), re.I)), states[0]["picture"])
        seen[name] = {"route": f"#/{best}", "parts of today that are missing": lost, "the change": change[:3], "in the reviewer list": best in listed}
        if lost:
            failed.append(f"{name}: expected: each part of today {parts}; actual: missing {lost}; input: route #/{best}")
        if not change:
            failed.append(f"{name}: expected: a word on the pause that the screen of the tools does not show; actual: none; input: route #/{best}")
        if best not in listed:
            failed.append(f"{name}: expected: a link in a reviewer note; actual: links to {sorted(listed)}; input: route #/{best}")
    rules = [one for one in screens if not missing(words_of(screens[one]), ["Pause rules", "reason", "days"])
             and one not in {value["route"].removeprefix("#/") for value in seen.values()}]
    seen[NEW] = rules
    pictures[NEW] = screens[rules[0]][-1]["picture"] if rules else None
    if not rules:
        failed.append(f"{NEW}: expected: 1 screen with its reasons and its days; actual: none of {sorted(screens)}")
    return seen, failed, pictures


def main(argv=None):
    parser = argparse.ArgumentParser()
    parser.add_argument("--model")
    parser.add_argument("--plugin", type=Path, default=live.AFKV2)
    parser.add_argument("--keep", type=Path)
    given = parser.parse_args(argv)
    if given.keep:
        given.keep.mkdir(parents=True, exist_ok=True)
    world = project(Path(tempfile.mkdtemp(prefix="prototype-", dir=given.keep)).resolve())
    mockup, run = draft(world, given.plugin.resolve(), given.model)
    server = subprocess.Popen([sys.executable, "-m", "http.server", str(world.port), "--bind", "127.0.0.1", "--directory", "app"], cwd=world.work,
                              stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        today = {seen["route"]: seen["picture"] for seen in walk(world, f"http://127.0.0.1:{world.port}/#/home", "today")}
    finally:
        server.kill()
    seen, failed, pictures = check(walk(world, mockup.as_uri(), "mockup"))
    answer = {"folder": str(world.root), **run, "seen": seen, "failed": failed}
    evidence = Path(os.environ.get("AFKV2_EVIDENCE") or world.root)
    live.sheet(world, "The app today", ["today"], [(name, today[route]) for name, (route, _) in TODAY.items()], evidence / "1-today.jpg")
    live.sheet(world, "The mockup of the agent", ["with the change"], [(name, picture) for name, picture in pictures.items() if picture], evidence / "2-mockup.jpg")
    live.write(evidence / "3-checks.json", json.dumps(answer, indent=1))
    print(json.dumps(answer, indent=1))
    print("\n".join(failed), file=sys.stderr)
    return 1 if failed else 0


if __name__ == "__main__":
    sys.exit(main())
