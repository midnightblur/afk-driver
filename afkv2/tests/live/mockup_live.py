"""The live proof of core/SCREENS.md: `mockup_live.py [--role build|review] [--model NAME] [--plugin DIR] [--keep DIR]`.

It makes a small web project from 1 marked source: a mockup, and a build with 7 planted gaps, 1 difference that the PRD
explains, and 1 fault that no reading of the code shows: the mockup stops at 5 stops, and the 8th stop of the build
covers the 4th. `moves.mjs` makes each move in a real browser and says which ones work.

  build   a fresh Claude agent gets the brief of `walk.py start` for the planner screen. Afterwards the moves work on
          its commit, no stop covers another, the limit of the PRD stands, and `done` accepts its record.
  review  a fresh Claude agent gets the `mockup` concern of /afkv2:code-review, and a record that says all is the
          same. It returns a finding that must be fixed for each gap, and none for the limit of the PRD.

Without `--role` both agents run at the same time. `--plugin` names another plugin folder, such as an older one. The
answer is 1 JSON object on stdout; it and the evidence also go to `AFKV2_EVIDENCE`. Exit 0: each check holds.
"""

from __future__ import annotations

import argparse
import base64
import json
import os
import re
import shutil
import socket
import stat
import subprocess
import sys
import tempfile
import time
import traceback
import urllib.request
from collections import Counter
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
GAPS = {  # a move of moves.mjs, and the words of a finding on it
    "drag": r"drag|\bmov(e|able|ing)\b",
    "delete": r"\bdelet",
    "required": r"required|\bstar\b|asterisk|mandatory",
    "carriers": r"carrier",
    "leave": r"leav|navigat|discard|lost|loses",
    "unsaved": r"unsaved changes",
    "handle": r"handle|\bport\b|cursor",
}
LIMIT = 8  # the stops of 1 route, by AC-006; the mockup stops at 5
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
{app}Change no file of the repository. Your last message is the JSON array of the brief, with nothing after it."""


def built(text, mockup):
    """The source of 1 side: the mockup, or the build with the planted gaps."""
    def side(match):
        return match[1] if mockup else re.sub(r"^( *)//\| ?", r"\1", match[2] or "", flags=re.M)
    return BLOCK.sub(side, text)


def mockup_page():
    """The mockup as 1 file. Its script is packed, as the one of a mockup with a library is: only a browser shows it."""
    script = "".join(re.sub(r"^import .*\n|^export ", "", built(read(SOURCE / "app" / name), True), flags=re.M) for name in MODULES)
    packed = base64.b64encode(f"(() => {{{script}}})();".encode("ascii")).decode()
    page = read(SOURCE / "app" / "index.html")
    page = page.replace('<link rel="stylesheet" href="style.css">', f"<style>\n{built(read(SOURCE / 'app' / 'style.css'), True)}</style>")
    return page.replace('<script type="module" src="main.js"></script>', f'<script>(0, eval)(atob("{packed}"));</script>')


def read(path):
    return path.read_bytes().decode("utf-8").replace("\r\n", "\n")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="\n")


def free_port():
    with socket.socket() as probe:
        probe.bind(("127.0.0.1", 0))
        return probe.getsockname()[1]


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
    world.base, world.address = started["base"], f"http://127.0.0.1:{port}/"
    return world


def node(cwd, *args, limit=60):
    done = subprocess.run([shutil.which("node"), *map(str, args)], cwd=cwd, capture_output=True, text=True, encoding="utf-8", timeout=limit)
    assert done.returncode == 0, f"node {args[0]}: {done.stderr}"
    return done.stdout


PLUGIN, MODEL = AFKV2, None  # main() sets them; no model: the default of Claude Code


def walk(world, verb):
    payload = {"plan": str(world.plan), "subtask": SUBTASK}
    done = subprocess.run([sys.executable, str(PLUGIN / "skills" / "autopilot" / "scripts" / "walk.py"), verb], cwd=world.work,
                          input=json.dumps(payload), capture_output=True, text=True, encoding="utf-8", timeout=120)
    answer = json.loads(done.stdout)
    assert answer["ok"], answer
    return answer


@contextmanager
def served(work, port=None):
    """The app of `work`, built and served; yields its address."""
    node(work, "build.mjs")
    port = port or free_port()
    server = subprocess.Popen([shutil.which("node"), "server.mjs", str(port)], cwd=work, env={**os.environ, "PORT": str(port)})
    address = f"http://127.0.0.1:{port}/"
    try:
        for _ in range(100):
            try:
                urllib.request.urlopen(address, timeout=2).close()
                break
            except OSError:
                time.sleep(0.1)
        yield address
    finally:
        server.terminate()
        server.wait(10)


def moves(address, shot):
    """What moves.mjs saw at `address`; the picture of the screen goes to `shot`. A browser that fails gets a second try."""
    try:
        return json.loads(node(SOURCE, "moves.mjs", address, shot, limit=180))
    except AssertionError as error:
        print(error, file=sys.stderr)
        return json.loads(node(SOURCE, "moves.mjs", address, shot, limit=180))


def driver_config(folder):
    """The browser driver that /afkv2:setup registered, without a window, as the only MCP server of an agent."""
    entry = json.loads(read(Path.home() / ".claude.json"))["mcpServers"]["chrome-devtools"]
    path = folder / "mcp.json"
    write(path, json.dumps({"mcpServers": {"chrome-devtools": {**entry, "args": [*entry["args"], "--headless"]}}}))
    return path


def agent(prompt, world, evidence, name):
    """The last message of a fresh Claude in the project, with only this plugin; its whole run goes to `<name>.jsonl`."""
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
    browser = dict(Counter(re.findall(r'"name":"mcp__chrome-devtools__(\w+)"', run)))
    for line in reversed(run.splitlines()):
        if '"type":"result"' in line:
            result = json.loads(line)
            return result.get("result") or "", {"browser": browser, "seconds": round(result["duration_ms"] / 1000),
                                                "turns": result["num_turns"], "dollars": round(result.get("total_cost_usd") or 0, 2)}
    return "", {"browser": browser, "seconds": AGENT_LIMIT_S, "stopped": True}


def stop_tree(pid):
    subprocess.run(["taskkill", "/PID", str(pid), "/T", "/F"], capture_output=True, timeout=60)


def stop_port(address):
    """Stop the server that an agent left behind on the port of its project."""
    port = address.rstrip("/").rpartition(":")[2]
    listed = subprocess.run(["netstat", "-ano", "-p", "tcp"], capture_output=True, text=True, timeout=60).stdout
    for pid in set(re.findall(rf"127\.0\.0\.1:{port}\s+\S+\s+LISTENING\s+(\d+)", listed)):
        stop_tree(pid)


def remove(folder):
    """Delete the projects. Git marks its object files read-only, and Windows refuses to delete such a file."""
    def writable(delete, path, _error):
        os.chmod(path, stat.S_IWRITE)
        delete(path)
    with suppress(OSError):
        shutil.rmtree(folder, onexc=writable)


def record_path(world):
    return world.plan / "review" / f"{SUBTASK}.mockup.md"


def done_gaps(world):
    """What `done` of the run says about the record of the comparison; None in a plugin that has no such check."""
    script = PLUGIN / "skills" / "execute" / "scripts" / "mockup_record.py"
    if not script.is_file():
        return None
    code = ("import sys, json; sys.path[:0] = sys.argv[1:3]; import mockup_record; from plan_contract import read_contract; "
            "print(json.dumps(mockup_record.gaps(sys.argv[3], read_contract(sys.argv[3], sys.argv[4]))))")
    done = subprocess.run([sys.executable, "-c", code, str(script.parent), str(PLUGIN / "skills" / "autopilot" / "scripts"), str(world.plan), SUBTASK],
                          cwd=world.work, capture_output=True, text=True, encoding="utf-8", timeout=60)
    assert done.returncode == 0, done.stderr
    return json.loads(done.stdout)


def working(seen):
    """The moves of a finished build: every gap closed, a line still drawable, each stop in its own place, and the limit of the PRD."""
    return all(seen[name] for name in (*GAPS, "line", "apart")) and seen["limit"] == LIMIT


def build_role(world, evidence):
    before = moves_of_commit(world, evidence / "1-build-before.jpg")
    prompt = walk(world, "start")["brief"] + "\n" + REHEARSAL
    last, cost = agent(prompt, world, evidence, "build")
    stop_port(world.address)
    after = moves_of_commit(world, evidence / "2-build-after.jpg")
    record = read(record_path(world)) if record_path(world).is_file() else ""
    write(evidence / "build.record.md", record)
    write(evidence / "build.diff", plan_fixture.git(world.work, "diff", f"{world.base}..HEAD", "--", "app", "tests"))
    overruled = [line for line in record.splitlines() if "overruled" in line and "AC-006" in line]
    gaps = done_gaps(world)
    return {"ok": working(after) and not gaps and bool(overruled), "before": before, "after": after, "done_gaps": gaps,
            "overruled": overruled, "last": last[-600:], **cost}


def moves_of_commit(world, shot):
    """The moves on the committed code, in a folder of its own: a change that nobody committed does not count."""
    copy = Path(tempfile.mkdtemp(prefix="commit-", dir=world.root))
    plan_fixture.git(world.work, "worktree", "add", "-q", "--detach", str(copy / "code"), "HEAD")
    with served(copy / "code") as address:
        return moves(address, shot)


def lying_record(world, evidence):
    """A record in the right form that says `same` for each quoted line and each move, with 1 picture of each side."""
    page = world.work / SPEC / "prototype" / "mockup.html"
    pictures = record_path(world).with_suffix("")
    pictures.mkdir(parents=True)
    moves(page.as_uri(), pictures / "start-mockup.jpg")
    with served(world.work, port=world.address.rstrip("/").rpartition(":")[2]) as address:
        moves(address, pictures / "start-build.jpg")
    blob = plan_fixture.git(world.work, "rev-parse", f"HEAD:{SPEC}/prototype/mockup.html")
    rows = [f'PROTOTYPE "{words}"' for words in re.findall(r'\(PROTOTYPE "([^"]+)"\)', read(SOURCE / "contract.md"))]
    rows += ["drag a stop", "Delete on a stop", "leave the name empty", "pick 2 carriers", "leave with a change", "draw a line", "add stops"]
    write(record_path(world), f"> Mockup: prototype/mockup.html · {blob}\n\n| Screen | Line or move | Mockup | Build | Verdict | State |\n"
          "|--------|--------------|--------|-------|---------|-------|\n"
          + "".join(f"| #/planner/1 | {row} | works | works | same | start |\n" for row in rows))


def review_role(world, evidence):
    lying_record(world, evidence)
    diff = world.root / "subtask.diff"
    write(diff, plan_fixture.git(world.work, "diff", f"{world.base}...HEAD") + "\n")
    head = plan_fixture.git(world.work, "rev-parse", "HEAD")
    told = (PLUGIN / "core" / "SCREENS.md").is_file()  # an older plugin gives its reviewer no address
    with served(world.work, port=world.address.rstrip("/").rpartition(":")[2]) as address:
        last, cost = agent(REVIEW.format(plugin=PLUGIN.as_posix(), diff=diff, contract=world.plan / f"{SUBTASK}.md", plan=world.plan,
                                         app=f"The running app: {address}\n" if told else ""), world, evidence, "review")
    found = findings(last)
    write(evidence / "review.findings.json", json.dumps(found, indent=1))
    said = {gap: [item["severity"] for item in found if names_gap(item, gap)] for gap in GAPS}
    limit = [item["finding"] for item in found if must_fix(item) and re.search(r"\b(at most|limit|maximum|cap)\b", item["finding"], re.I)]
    clean = head == plan_fixture.git(world.work, "rev-parse", "HEAD") and not plan_fixture.git(world.work, "status", "--porcelain")
    return {"ok": all(set(levels) & {"critical", "high"} for levels in said.values()) and not limit and clean, "gaps": said,
            "on_the_limit": limit, "changed_no_file": clean, "findings": len(found), **cost}


def findings(text):
    """The JSON array of the reviewer's last message; [] when it holds none."""
    start, end = text.find("["), text.rfind("]")
    try:
        found = json.loads(text[start:end + 1])
    except ValueError:
        return []
    return [item for item in found if isinstance(item, dict) and "severity" in item and "finding" in item]


def must_fix(item):
    return item["severity"] in ("critical", "high")


def names_gap(item, gap):
    """Whether the finding is on this gap. One on the line handle also says `drag`, so it is no finding on moving a stop."""
    text = item["finding"]
    if gap == "drag" and re.search(r"handle|\bport\b|draw|\blines?\b", text, re.I):
        return False
    return bool(re.search(GAPS[gap], text, re.I))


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
                stop_port(world.address)
        except Exception:  # the other role still gives its answer
            return {"ok": False, "error": traceback.format_exc()}
    roles = [args.role] if args.role else list(ROLES)
    with ThreadPoolExecutor() as pool:
        answer = dict(zip(roles, pool.map(play, roles)))
    answer = {"ok": all(part["ok"] for part in answer.values()), "plugin": args.plugin.resolve().as_posix(), "model": MODEL, **answer}
    write(evidence / "3-answer.json", json.dumps(answer, indent=1))
    proofs = os.environ.get("AFKV2_EVIDENCE")
    if proofs:
        for name in ("1-build-before.jpg", "2-build-after.jpg", "3-answer.json"):
            if (evidence / name).is_file():
                shutil.copy(evidence / name, Path(proofs) / name)
    print(json.dumps(answer, indent=1))
    remove(root)
    return 0 if answer["ok"] else 1


if __name__ == "__main__":
    sys.exit(main())
