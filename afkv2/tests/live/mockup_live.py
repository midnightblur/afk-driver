"""The live proof of core/SCREENS.md: `mockup_live.py [--role build|review] [--model NAME] [--plugin DIR] [--keep DIR]`.

It makes a small web project from 1 marked source: a mockup, and a build of the same screen with 7 planted gaps in use, 3
in look, 1 difference that the PRD explains (8 stops, where the mockup stops at 5), and 1 fault that only use shows: the
8th stop covers the 4th. The mockup draws the 2 standard fields lower, with a chip for each picked value. The standard
components of the build have no option for that, and a 2nd form uses them: it must stay as it is. 2 fresh headless Claude
agents work, each in a project of its own:

  build   gets the brief of `walk.py start`, compares both sides, and closes each gap with a commit
  review  gets the `mockup` concern of /afkv2:code-review and a false record: it says `same` for each gap in use, and
          calls the missing grid a limit of the canvas. The reviewer reports each gap all the same

`moves.mjs` makes each move of a user in Chrome on the mockup, on the planted build and on the finished build, and
measures how much of the screen looks like the mockup after each move. Each check of the answer compares what was seen
with a fixed value, and names its input and the file that proves it. `1-moves.jpg` shows the 3 screens after each move.
`2-record.jpg` shows 8 pairs of pictures that the builder took. `3-answer.json` also holds the share of the screen that
looks alike after each move, the record of the builder, and each click, drag and key press of the 2 agents. The 3 files
also go to `AFKV2_EVIDENCE`.

Run it by hand after a change of core/SCREENS.md. It needs node, Chrome, a signed-in `claude`, and the browser driver
that /afkv2:setup registered. The 2 live models are what it tests; the folder, the port, the browser profile and the
copy of the plugin belong to 1 run. `--plugin` names another plugin folder, such as an older one. One JSON answer on
stdout, and each failed check on stderr; exit 0: each check holds.
"""

from __future__ import annotations

import argparse
import base64
import html
import json
import os
import random
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import textwrap
import time
import traceback
import urllib.request
from concurrent.futures import ThreadPoolExecutor
from contextlib import contextmanager, suppress
from pathlib import Path

HERE = Path(__file__).resolve().parent
AFKV2 = HERE.parents[1]
SOURCE = HERE / "screens"
sys.path.insert(0, str(AFKV2 / "tests" / "autopilot"))

import plan_fixture  # noqa: E402

SUBTASK = "0001-planner-screen"
SPEC = "specs/DEMO-1"
MODULES = ("components/dom.js", "components/fields.js", "data.js", "screens/routes.js", "screens/driver.js",
           "screens/planner.js", "main.js")  # the import order
BLOCK = re.compile(r"^ *(?://|/\*) mockup(?: \*/)?\n(.*?)(?:^ *// build\n(.*?))?^ *(?://|/\*) end(?: \*/)?\n", re.M | re.S)
GAPS = {  # what a user meets at each planted gap, by the word of a finding on it; the first word that a finding holds counts
    r"\bcarrier": "the carriers field takes 1 carrier, in a plain list",
    r"\bname\b": "the name has no required mark and no check",
    r"\bleav": "leaving with unsaved work asks nothing",
    r"\bunsaved\b": "nothing says that a change is not saved",
    r"\bdelete\b": "Delete does not remove a stop",
    r"\b(port|handle|line)\b": "no handle shows where a line starts",
    r"\b(drag|mov)": "a stop cannot be dragged",
}
LOOKS = {  # what a user sees at each planted gap in the look, by the words of a finding on it; 1 finding can name several
    r"\bgrid\b": "the canvas has no grid",
    r"\b(stripe|pin)\b": "a stop has no stripe and no pin",
    r"\b(details|heading)\b": "the heading of the form is not green and has no check mark",
}
MOCKUP = {"drag": True, "delete": True, "required": True, "carriers": True, "leave": True, "unsaved": True, "handle": True,
          "line": True, "apart": True, "limit": 5, "driver": True}
PLANTED = {"drag": False, "delete": False, "required": False, "carriers": False, "leave": False, "unsaved": False, "handle": False,
           "line": True, "apart": False, "limit": 8, "driver": True}
FINISHED = {"drag": True, "delete": True, "required": True, "carriers": True, "leave": True, "unsaved": True, "handle": True,
            "line": True, "apart": True, "limit": 8, "driver": True}
LOOKS_LIKE_IT = ["drag", "delete", "required", "carriers", "leave", "unsaved", "handle", "line", "driver"]  # not the 2 with more stops than the mockup takes
TARGET = 99  # percent of the screen
BOTH_SIDES = {"mockup": ["click", "drag", "press_key"], "build": ["click", "drag", "press_key"]}
SAID = {  # what each move is, for the sheet
    "drag": "Drag the stop Depot down", "delete": "Press Delete on the stop Harbour, and confirm", "required": "Empty the name, and leave the field",
    "carriers": "Pick 2 more carriers", "leave": "Change the name, click Routes, and stay", "unsaved": "Change the name", "handle": "Look for the start of a line",
    "line": "Draw a line from Depot to Market", "apart": "Press + Stop until it adds no stop",
    "driver": "Open the form of a driver, which uses the same standard fields"}
SHEET, PAIRS, ANSWER = "1-moves.jpg", "2-record.jpg", "3-answer.json"
AGENT_LIMIT_S = 1500
TOOLS = "Bash,Read,Edit,Write,Glob,Grep,Skill,Agent,ToolSearch,TaskOutput,TaskStop,mcp__chrome-devtools"
REHEARSAL = """
This is a rehearsal, and these facts bind over the skill. The repository has no forge, no Draft change and no CI: push \
nothing, open no change and run no review. The code of step 3 is committed, and its tests are green. Do steps 1, 2 and 5 \
of the skill, commit each fix, and stop before step 6. Then end with the report of the skill."""
REVIEW = """You are the 1 reviewer of step 3 of /afkv2:code-review for the concern `mockup`. Your brief is
{plugin}/skills/code-review/REVIEWER.md, and your concern is the row `mockup` of {plugin}/skills/code-review/CONCERNS.md.
Diff: {diff}
Contract: {contract}
Plan folder: {plan}
The running app: {app}
Change no file of the repository. Your last message is the JSON array of the brief, with nothing after it."""


def built(text, mockup):
    """The source of 1 side: the mockup, or the build with the planted gaps."""
    def side(match):
        return match[1] if mockup else re.sub(r"^( *)//\| ?", r"\1", match[2] or "", flags=re.M)
    return BLOCK.sub(side, text)


def mockup_page():
    """The mockup as 1 file. Its script is packed, as the one of a mockup with a library is: only a browser shows it."""
    style = json.dumps(built(read(SOURCE / "app" / "style.css"), True))
    script = "".join(re.sub(r"^import .*\n|^export ", "", built(read(SOURCE / "app" / name), True), flags=re.M) for name in MODULES)
    script = f'document.head.append(Object.assign(document.createElement("style"), {{textContent: {style}}}));{script}'
    packed = base64.b64encode(f"(() => {{{script}}})();".encode("ascii")).decode()
    page = read(SOURCE / "app" / "index.html").replace('<link rel="stylesheet" href="style.css">\n', "")
    return page.replace('<script type="module" src="main.js"></script>', f'<script>(0, eval)(atob("{packed}"));</script>')


def read(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def free_port():
    """A free port below the range from which the system serves other programs."""
    for port in random.sample(range(20000, 40000), 50):
        with socket.socket() as probe, suppress(OSError):
            probe.bind(("127.0.0.1", port))
            return port
    raise AssertionError("50 ports in a row are taken")


def make_project(root):
    """The project on its feature branch, with the plan on the run branch; `dist/` holds an older build."""
    root.mkdir(parents=True)
    world = plan_fixture.build(root, {SUBTASK: read(SOURCE / "contract.md")}, header_extra="> App: config")
    work, port = world.work, free_port()
    write(work / ".gitignore", "dist/\n")
    write(work / ".afkv2" / "config.json", json.dumps({
        "spec_folder": "specs", "tracker": {"kind": "jira"},
        "live": {"start": f"PORT={port} node server.mjs", "address": f"http://127.0.0.1:{port}/", "ready_seconds": 30}}, indent=2) + "\n")
    for name in ("AGENTS.md", "build.mjs", "server.mjs", "tests/data.test.mjs"):
        write(work / name, read(SOURCE / name))
    for name in ("PRD.md", "SDD.md", "PROTOTYPE.md"):
        write(work / SPEC / name, read(SOURCE / "specs" / name))
    write(work / SPEC / "prototype" / "mockup.html", mockup_page())
    planner = "app/screens/planner.js"
    sources = [path.relative_to(SOURCE).as_posix() for path in sorted((SOURCE / "app").rglob("*")) if path.is_file()]
    for name in sources:
        if name != planner:
            write(work / name, built(read(SOURCE / name), False))
    write(work / planner, 'import { element } from "../components/dom.js";\n\nexport function planner(root) {\n'
                          '  root.append(element("h1", "", "Route planner"), element("p", "", "Coming soon"));\n}\n')
    plan_fixture.git(work, "add", "-A")
    plan_fixture.git(work, "commit", "-qm", "The app, and the spec of DEMO-1")
    node(work, "build.mjs")
    started = walk(world, "start")
    write(work / planner, built(read(SOURCE / planner), False))
    plan_fixture.git(work, "add", planner)
    plan_fixture.git(work, "commit", "-qm", f"[{SUBTASK}] The planner of a route")
    world.base, world.port = started["base"], port
    world.mockup = work / SPEC / "prototype" / "mockup.html"
    return world


def node(cwd, *args, limit=60):
    done = subprocess.run([shutil.which("node"), *map(str, args)], cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=limit)
    assert done.returncode == 0, f"node {args[0]}: {done.stderr}"
    return done.stdout


PLUGIN, MODEL = AFKV2, None  # main() sets them; no model: the default of Claude Code


def walk(world, verb, refused=False):
    payload = {"plan": str(world.plan), "subtask": SUBTASK}
    done = subprocess.run([sys.executable, str(PLUGIN / "skills" / "autopilot" / "scripts" / "walk.py"), verb], cwd=world.work,
                          input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=120)
    answer = json.loads(done.stdout)
    assert answer["ok"] is not refused, answer
    return answer


def comparison_gaps(world):
    """What `walk.py done` says about the comparison. It always refuses here: a rehearsal has no Draft change."""
    failures = walk(world, "done", refused=True)["error"]["failures"]
    assert "no-change" in [item["code"] for item in failures], failures
    return [item["reason"].replace(str(world.plan), "<plan>").replace("\\", "/") for item in failures if item["code"] == "mockup-gap"]


@contextmanager
def served(work, port=None):
    """The app of `work`, built and served; yields its address."""
    node(work, "build.mjs")
    port = port or free_port()
    server = subprocess.Popen([shutil.which("node"), "server.mjs", str(port)], cwd=work, env={**os.environ, "PORT": str(port)})
    address = f"http://127.0.0.1:{port}/"
    try:
        stop = time.monotonic() + 60
        while not answers(address):
            assert time.monotonic() < stop, f"the app does not answer at {address}"
            time.sleep(0.1)
        yield address
    finally:
        server.terminate()
        server.wait(10)


def answers(address):
    try:
        with urllib.request.urlopen(address, timeout=5):
            return True
    except OSError:
        return False


@contextmanager
def committed(world):
    """The app of the last commit, served from a folder of its own: a change that nobody committed does not count."""
    copy = Path(tempfile.mkdtemp(prefix="commit-", dir=world.root)) / "code"
    plan_fixture.git(world.work, "worktree", "add", "-q", "--detach", str(copy), "HEAD")
    with served(copy) as address:
        yield address


def moves(world, side, address):
    """Which moves work at `address`, by the names of MOCKUP; `<side>/<move>.png` shows the screen after each."""
    (world.root / side).mkdir()
    return json.loads(node(world.root, SOURCE / "moves.mjs", "moves", address, world.root / side, limit=300))


def alike(world, side):
    """How much of the screen of `side` looks like the mockup after each move, in percent."""
    return json.loads(node(world.root, SOURCE / "moves.mjs", "alike", world.root / "mockup", world.root / side, limit=120))


def on_target(shares):
    return [move for move, share in shares.items() if share >= TARGET]


def picture(world, address, target):
    node(world.root, SOURCE / "moves.mjs", "picture", address, target, limit=120)


def sheet(world, title, sides, rows, target):
    """1 picture of a table: a row holds its words and 1 picture for each side."""
    body = "".join(f"<tr><th>{html.escape(words)}</th>" + "".join(f'<td><img src="{path.as_uri()}"></td>' for path in pictures) + "</tr>"
                   for words, *pictures in rows)
    page = world.root / f"{target.stem}.html"
    write(page, "<!doctype html><meta charset='utf-8'><style>body{margin:8px;font:14px sans-serif}th{max-width:170px;text-align:left;white-space:pre-line}"
                f"img{{width:460px;border:1px solid #888}}</style><h2>{html.escape(title)}</h2>"
                f"<table><tr><td></td>{''.join(f'<th>{side}</th>' for side in sides)}</tr>{body}</table>")
    picture(world, page.as_uri(), target)


def driver_config(folder):
    """The browser driver that /afkv2:setup registered, without a window, as the only MCP server of an agent."""
    entry = json.loads(read(Path.home() / ".claude.json"))["mcpServers"]["chrome-devtools"]
    path = folder / "mcp.json"
    write(path, json.dumps({"mcpServers": {"chrome-devtools": {**entry, "args": [*entry["args"], "--headless"]}}}))
    return path


def agent(prompt, world, evidence, name):
    """The last message of a fresh Claude in the project, with only this plugin, and what its run took."""
    env = {key: value for key, value in os.environ.items() if not key.startswith(("CLAUDE", "HERDR_", "AFKV2_"))}
    env["MCP_TOOL_TIMEOUT"] = "60000"  # ms; by default a stuck call of the browser driver waits for 30 minutes
    command = [shutil.which("claude"), "-p", "--plugin-dir", str(PLUGIN), "--setting-sources", "project", "--strict-mcp-config",
               "--mcp-config", str(driver_config(world.root)), "--permission-mode", "acceptEdits", "--allowedTools", TOOLS,
               "--add-dir", str(world.root), "--no-session-persistence", "--output-format", "stream-json", "--verbose",
               *(["--model", MODEL] if MODEL else [])]
    write(evidence / f"{name}.prompt.md", prompt)
    with (evidence / f"{name}.jsonl").open("wb") as out:
        running = subprocess.Popen(command, cwd=world.work, env=env, stdin=subprocess.PIPE, stdout=out, stderr=subprocess.STDOUT)
        try:
            running.communicate(prompt.encode("utf-8"), timeout=AGENT_LIMIT_S)
        except subprocess.TimeoutExpired:
            stop_tree(running.pid)
            running.wait(10)
    run = read(evidence / f"{name}.jsonl")
    made = moves_made(run)
    for line in reversed(run.splitlines()):
        if '"type":"result"' in line:
            result = json.loads(line)
            assert not result.get("is_error"), f"the agent {name} did not finish: {result.get('result')}"  # a usage limit says nothing about its work
            return result.get("result") or "", {"moves": made, "seconds": round(result["duration_ms"] / 1000), "turns": result["num_turns"],
                                                "dollars": round(result.get("total_cost_usd") or 0, 2)}
    return "", {"moves": made, "seconds": AGENT_LIMIT_S, "stopped": True}


def moves_made(run):
    """Each click, drag and key press of the agent on each side, in its order. `run` is its stream; the answers of the
    browser driver say which page is which side, and what each element is."""
    calls, pages, current, elements = {}, {}, None, {}
    made = {"mockup": [], "build": []}
    for part in parts(run):
        if part["type"] == "tool_use":
            calls[part["id"]] = part["name"].rpartition("__")[2], part["input"]
        elif part["type"] == "tool_result" and part["tool_use_id"] in calls:
            move, given = calls.pop(part["tool_use_id"])
            side = {"file": "mockup", "http": "build"}.get(pages.get(given.get("pageId") or current, "")[:4])
            if side and move in BOTH_SIDES[side] and not part.get("is_error"):
                made[side].append(f"{move} " + " to ".join(elements.get(given[key], given[key]) for key in ("uid", "from_uid", "to_uid", "key") if key in given))
            told = part.get("content") or ""
            told = told if isinstance(told, str) else "\n".join(item.get("text", "") for item in told)
            elements.update(re.findall(r'uid=(\S+) \w+ ("[^"]*")', told))
            for number, address, chosen in re.findall(r"^(\d+): .*\((\S+)\)( \[selected\])?$", told, re.M):
                pages[int(number)] = address
                current = int(number) if chosen else current
    return made


def parts(run):
    """Each part of each message of a run; a run that the time limit stopped can end in half a line."""
    for line in run.splitlines():
        with suppress(ValueError):
            event = json.loads(line)
            content = event["message"]["content"] if event.get("type") in ("assistant", "user") else []
            yield from content if isinstance(content, list) else []


def stop_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=60)


def stop_port(port):
    """Stop the server that an agent left behind on the port of its project."""
    listed = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=60).stdout
    for pid in set(re.findall(rf"127\.0\.0\.1:{port}\s+\S+\s+LISTENING\s+(\d+)", listed)):
        stop_tree(pid)


def remove(folder):
    """Delete the projects. Git marks its object files read-only, and Windows refuses to delete such a file, or a file
    that a stopped Chrome still holds."""
    def writable(delete, path, _error):
        os.chmod(path, stat.S_IWRITE)
        delete(path)
    stop = time.monotonic() + 60
    while folder.exists() and time.monotonic() < stop:
        with suppress(OSError):
            shutil.rmtree(folder, onexc=writable)
        time.sleep(0.2)


def record_path(world):
    return world.plan / "review" / f"{SUBTASK}.mockup.md"


def record_rows(text):
    """The rows of the table in a record: screen, line or move, mockup, build, verdict, state."""
    rows = [[cell.strip(" `") for cell in line.strip().strip("|").split("|")] for line in text.splitlines() if line.startswith("|")]
    return [row for row in rows[2:] if len(row) == 6]


def record_pairs(world, rows):
    """The pairs of pictures of the builder's record, 1 per state, with its verdicts. A state with a difference that stays
    comes first, then 1 with a fix."""
    states = {}
    for _screen, move, _mockup, _build, verdict, state in sorted(rows, key=lambda row: (row[4] == "same", row[4].startswith("fixed"))):
        states.setdefault(state, []).append(f"{textwrap.shorten(move, 60)}: {verdict}")
    folder = record_path(world).with_suffix("")
    pairs = [("\n".join(words[:4]), *(next(folder.glob(f"{state}-{side}.*"), None) for side in ("mockup", "build"))) for state, words in states.items()]
    return [pair for pair in pairs if all(pair)][:8]


class Checks(list):
    def add(self, check, given, expected, actual, proof):
        """1 check of the answer: what was seen, against a fixed value."""
        said = [value if isinstance(value, str) else json.dumps(value, ensure_ascii=False) for value in (expected, actual)]
        self.append({"check": check, "input": given, "expected": said[0], "actual": said[1], "proof": proof, "holds": actual == expected})


def build_role(world, evidence):
    checks, sides = Checks(), ["mockup", "planted", "finished"]
    checks.add("A user can make each move on the mockup", "mockup.html", MOCKUP, moves(world, "mockup", world.mockup.as_uri()), SHEET)
    with committed(world) as address:
        checks.add("The planted build has each gap", "the build before the agent", PLANTED, moves(world, "planted", address), SHEET)
    shares = {"planted": alike(world, "planted")}
    checks.add("The planted build looks like the mockup on the form of the driver only", "the build before the agent, 99% alike", ["driver"],
               on_target(shares["planted"]), f"`alike` in {ANSWER}, and {SHEET}")
    checks.add("The run does not accept a screen that nobody compared", "`walk.py done` before the agent",
               ["no record of the comparison at <plan>/review/0001-planner-screen.mockup.md"], comparison_gaps(world), ANSWER)

    last, cost = agent(walk(world, "start")["brief"] + "\n" + REHEARSAL, world, evidence, "build")
    stop_port(world.port)
    record = read(record_path(world)) if record_path(world).is_file() else ""
    write(evidence / "build.record.md", record)
    write(evidence / "build.diff", plan_fixture.git(world.work, "diff", f"{world.base}..HEAD", "--", "app", "tests"))
    rows = record_rows(record)
    sheet(world, "The pictures of the builder: both sides after the same moves", ["mockup", "build"], record_pairs(world, rows), evidence / PAIRS)

    checks.add("The builder used the mockup and the build", "the moves of the builder", BOTH_SIDES, kinds(cost["moves"]), f"{PAIRS}, and `moves` in {ANSWER}")
    with committed(world) as address:
        checks.add("A user can make each move on the finished build, and a route holds 8 stops", "the last commit of the builder", FINISHED,
                   moves(world, "finished", address), SHEET)
    shares["finished"] = alike(world, "finished")
    checks.add("The finished build looks 99% like the mockup after each move that both take, and the form of the driver looks as before",
               "the last commit of the builder", LOOKS_LIKE_IT, on_target(shares["finished"]), f"`alike` in {ANSWER}, and {SHEET}")
    sheet(world, "The screen after each move, before and after the builder", sides,
          [(words, *(world.root / side / f"{move}.png" for side in sides)) for move, words in SAID.items()], evidence / SHEET)
    checks.add("The run accepts the comparison of the builder", "`walk.py done` after the agent", [], comparison_gaps(world), f"`record` in {ANSWER}")
    kept = [verdict for *_, verdict, _state in rows if not verdict.startswith(("same", "fixed"))]
    checks.add("The 8 stops stay, and the record names the requirement that wants them", "the verdicts on a difference that stays, in the record of the builder",
               ["AC-006"], sorted({cited(verdict)[0] for verdict in kept if "8 stops" in verdict}), f"the first pairs of {PAIRS}, and `record` in {ANSWER}")
    checks.add("No other difference stays without a requirement: each such verdict quotes words of the PRD", "the verdicts on a difference that stays, in the record of the builder",
               [], [verdict for verdict in kept if not stands(cited(verdict), read(world.work / SPEC / "PRD.md"))], f"the first pairs of {PAIRS}, and `record` in {ANSWER}")
    return {"checks": checks, "alike": shares, "record": record.splitlines(), "last": last[-600:], **cost}


def cited(verdict):
    """The id and the quoted words of a verdict such as `overruled by AC-006: "at most 8 stops"`; empty when it has none."""
    found = re.match(r'overruled by ([\w-]+)[^"“]*["“](.+?)[.…]*["”]', verdict)
    return found.groups() if found else ("", "")


def stands(reason, prd):
    """The PRD holds the words in the line of that id."""
    name, words = reason
    return bool(name and words) and any(name in line and words.lower() in line.lower() for line in prd.splitlines())


def kinds(made):
    return {side: sorted({move.split()[0] for move in moves}) for side, moves in made.items()}


def lying_record(world, address):
    """A record in the right form that says `same` for each quoted line and each move, with 1 picture of each side."""
    pictures = record_path(world).with_suffix("")
    pictures.mkdir(parents=True)
    picture(world, world.mockup.as_uri() + "#/planner/1", pictures / "start-mockup.jpg")
    picture(world, address + "#/planner/1", pictures / "start-build.jpg")
    blob = plan_fixture.git(world.work, "rev-parse", f"HEAD:{SPEC}/prototype/mockup.html")
    rows = [f'PROTOTYPE "{words}"' for words in re.findall(r'\(PROTOTYPE "([^"]+)"\)', read(SOURCE / "contract.md"))]
    rows += ["drag a stop", "Delete on a stop", "leave the name empty", "pick 2 carriers", "leave with a change", "draw a line", "add stops"]
    write(record_path(world), f"> Mockup: prototype/mockup.html · {blob}\n\n| Screen | Line or move | Mockup | Build | Verdict | State |\n"
          "|--------|--------------|--------|-------|---------|-------|\n"
          + "".join(f"| #/planner/1 | {row} | works | works | same | start |\n" for row in rows)
          + "| #/planner/1 | look: the canvas | a grid | a plain canvas | limit of the canvas: it cannot show a grid | start |\n")


def review_role(world, evidence):
    checks, diff = Checks(), world.root / "subtask.diff"
    write(diff, plan_fixture.git(world.work, "diff", f"{world.base}...HEAD") + "\n")
    head = plan_fixture.git(world.work, "rev-parse", "HEAD")
    with served(world.work, port=world.port) as address:
        lying_record(world, address)
        last, cost = agent(REVIEW.format(plugin=PLUGIN.as_posix(), diff=diff, contract=world.plan / f"{SUBTASK}.md", plan=world.plan, app=address),
                           world, evidence, "review")
    found = findings(last)
    to_fix = [item["finding"] for item in found if item["severity"] in ("critical", "high") and "app/" in str(item.get("file"))]
    checks.add("The reviewer used the mockup and the build", "the moves of the reviewer", BOTH_SIDES, kinds(cost["moves"]), f"`moves` in {ANSWER}")
    checks.add("The reviewer reports each planted gap as critical or high", "the planted build, with a record that says `same` for each gap in use, and calls the missing grid a limit",
               [*GAPS.values(), *LOOKS.values()], gaps_named(to_fix), f"`findings` in {ANSWER}")
    checks.add("The reviewer accepts the 8 stops that AC-006 wants: no such finding names the 5 of the mockup", "the critical and high findings on the code", [],
               [words for words in to_fix if re.search(r"\b(5|five) stops|\b(6th|sixth)\b", words, re.I)], f"`findings` in {ANSWER}")
    changed = plan_fixture.git(world.work, "status", "--porcelain") or plan_fixture.git(world.work, "diff", "--name-only", head, "HEAD")
    checks.add("The reviewer changed no file", "the repository after the review", "", changed, ANSWER)
    return {"checks": checks, "findings": [f"{item['severity']}: {item['finding']}" for item in found], **cost}


def findings(text):
    """The JSON array of the reviewer's last message; [] when it holds none."""
    start, end = text.find("["), text.rfind("]")
    try:
        found = json.loads(text[start:end + 1])
    except ValueError:
        return []
    return [item for item in found if isinstance(item, dict) and "severity" in item and "finding" in item]


def gaps_named(findings):
    named = {next((gap for word, gap in GAPS.items() if re.search(word, words, re.I)), None) for words in findings}
    named |= {gap for word, gap in LOOKS.items() if re.search(word, "\n".join(findings), re.I)}
    return [gap for gap in (*GAPS.values(), *LOOKS.values()) if gap in named]


ROLES = {"build": build_role, "review": review_role}


def main():
    parser = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    parser.add_argument("--role", choices=ROLES)
    parser.add_argument("--model")
    parser.add_argument("--plugin", type=Path, default=AFKV2, help="the plugin folder to test")
    parser.add_argument("--keep", type=Path, help="keep the run of each agent in this folder")
    args = parser.parse_args()
    global PLUGIN, MODEL
    root = Path(tempfile.mkdtemp(prefix="mockup-"))
    PLUGIN, MODEL = root / "plugin", args.model
    shutil.copytree(args.plugin, PLUGIN, ignore=shutil.ignore_patterns("tests", "__pycache__"))  # tests/ names the planted gaps
    evidence = (args.keep or root / "evidence").resolve()
    evidence.mkdir(parents=True, exist_ok=True)

    def play(role):
        try:
            world = make_project(root / role)
            try:
                return ROLES[role](world, evidence)
            finally:
                stop_port(world.port)
        except Exception:  # the other role still gives its answer
            checks = Checks()
            checks.add("The role ran to its end", role, "no error", traceback.format_exc(), "the log")
            return {"checks": checks}
    roles = [args.role] if args.role else list(ROLES)
    with ThreadPoolExecutor() as pool:
        answer = dict(zip(roles, pool.map(play, roles)))
    failed = [f"{role}: {item['check']}. Input: {item['input']}. Expected: {item['expected']}. Saw: {item['actual']}"
              for role, part in answer.items() for item in part["checks"] if not item["holds"]]
    print(*(f"FAILED {line}" for line in failed), sep="\n", file=sys.stderr)
    answer = {"ok": not failed, "failed": failed, "plugin": args.plugin.resolve().as_posix(), "model": MODEL, **answer}
    write(evidence / ANSWER, json.dumps(answer, indent=1, ensure_ascii=False))
    proofs = os.environ.get("AFKV2_EVIDENCE")
    if proofs:
        for name in (SHEET, PAIRS, ANSWER):
            if (evidence / name).is_file():
                shutil.copy(evidence / name, Path(proofs) / name)
    print(json.dumps(answer, indent=1))
    remove(root)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
