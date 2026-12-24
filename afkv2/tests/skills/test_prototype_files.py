"""Tests for prototype_files.py: start, check and settle (SDD §3), and the network check (SDD §6).

A throwaway git repository holds the config and the spec folder; each verb runs through its command line. No lavish
host, live app or browser runs here. Each failure message shows the input (the command and every change made to the
fixture), the expected value and the actual value. A settle that passes runs with the date pinned to 2026-03-14, so
the expected INDEX row is a literal.
"""

from __future__ import annotations

import json
import shutil
import subprocess
import sys
from dataclasses import dataclass
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2]
SKILL_DIR = PLUGIN / "skills" / "prototype"
SCRIPT = SKILL_DIR / "scripts" / "prototype_files.py"
FIXTURES = Path(__file__).resolve().parent / "fixtures" / "prototype"
sys.path.insert(0, str(SKILL_DIR / "scripts"))
sys.path.insert(0, str(PLUGIN / "engine"))

import prototype_files  # noqa: E402
from shell import inject  # noqa: E402

# Runs the script file as __main__, with date.today() pinned to 2026-03-14. Only the date changes: the argv, the
# answer and the exit code are those of the real command line.
PINNED_CLOCK = """
import datetime, runpy, sys
class PinnedDate(datetime.date):
    @classmethod
    def today(cls):
        return cls(2026, 3, 14)
datetime.date = PinnedDate
script = sys.argv[1]
sys.argv = sys.argv[1:]
runpy.run_path(script, run_name="__main__")
"""
CHANGES = []


@pytest.fixture(autouse=True)
def _fresh_changes():
    CHANGES.clear()


def note(change):
    """Record a change to the fixture, so that a failure message names it as input."""
    CHANGES.append(change)


@dataclass
class Ran:
    code: int
    answer: dict
    given: str


def run(cwd, *args, pinned=False):
    head = [sys.executable, "-c", PINNED_CLOCK, str(SCRIPT)] if pinned else [sys.executable, str(SCRIPT)]
    done = subprocess.run([*head, *args], cwd=cwd, capture_output=True, text=True, encoding="utf-8",
                          stdin=subprocess.DEVNULL)
    given = f"prototype_files.py {' '.join(args)}" + (f" after: {'; '.join(CHANGES)}" if CHANGES else "")
    try:
        answer = json.loads(done.stdout)
    except ValueError:
        pytest.fail(f"\ninput: {given}\nexpected: 1 JSON answer\nactual: exit {done.returncode}, "
                    f"stdout {done.stdout!r}, stderr {done.stderr!r}")
    return Ran(done.returncode, answer, given)


def expect(actual, expected, given):
    assert actual == expected, f"\ninput: {given}\nexpected: {expected!r}\nactual: {actual!r}"


def expect_in(part, whole, given):
    assert part in whole, f"\ninput: {given}\nexpected to hold: {part!r}\nactual: {whole!r}"


def expect_problem(words, ran):
    problems = ran.answer.get("error", {}).get("problems", [])
    assert any(words in problem for problem in problems), \
        f"\ninput: {ran.given}\nexpected: a problem with {words!r}\nactual: {ran.answer!r}"


def expect_refusal(ran, exit_code, code):
    expect(ran.code, exit_code, f"{ran.given} (answer {ran.answer!r})")
    expect(ran.answer.get("error", {}).get("code"), code, f"{ran.given} (answer {ran.answer!r})")


def expect_ok(ran):
    expect(ran.code, 0, f"{ran.given} (answer {ran.answer!r})")
    expect(ran.answer.get("ok"), True, f"{ran.given} (answer {ran.answer!r})")


# --- the network check (VR-017) ------------------------------------------------------------------------------------

FLAGGED = [
    ('<script src="https://cdn.example/app.js"></script>', "scheme URL in src"),
    ('<a href="http://example.test/orders">Orders</a>', "scheme URL in href"),
    ('<form action="https://example.test/save">', "scheme URL in action"),
    ("body { background: url('https://cdn.example/bg.png'); }", "scheme URL in a CSS url()"),
    ("fetch('/api/orders').then(show);", "fetch call"),
    ("const request = new XMLHttpRequest();", "XMLHttpRequest"),
    ("const socket = new WebSocket('/live');", "WebSocket"),
    ("const events = new EventSource('/stream');", "EventSource"),
    ("import('./chart.js').then(draw);", "dynamic import"),
    ('import "https://cdn.example/side.js";', "side-effect import from an address"),
    ("import { chart } from 'https://cdn.example/chart.js';", "import from an address"),
    ('<img srcset="a.png 1x, https://cdn.example/b.png 2x">', "scheme URL in a later srcset candidate"),
    ("@import 'https://cdn.example/a.css';", "CSS import"),
    ("navigator.sendBeacon('/beacon', data);", "sendBeacon"),
    ('<video poster="https://cdn.example/p.png"></video>', "scheme URL in poster"),
    ('<object data="https://cdn.example/o.svg"></object>', "scheme URL in object data"),
    ("<img srcset=https://cdn.example/a.png>", "scheme URL in an unquoted srcset"),
    # A scheme URL counts in any place (the general address rule), so each form below is flagged.
    ('<a href="#x" ping="https://track.example/p">x</a>', "scheme URL in ping"),
    ('<meta http-equiv="refresh" content="0; url=https://example.test/">', "scheme URL in a meta refresh"),
    ("const worker = new Worker('https://cdn.example/w.js');", "scheme URL in new Worker"),
    ("importScripts('https://cdn.example/w.js');", "scheme URL in importScripts"),
    ("location.assign('https://example.test/');", "scheme URL in location.assign"),
    ("location.replace('https://example.test/');", "scheme URL in location.replace"),
    ("window.open('https://example.test/');", "scheme URL in window.open"),
    ('.hero { background-image: image-set("https://cdn.example/a.png" 1x); }', "scheme URL in a CSS image-set()"),
    ('<img src="&#104;ttps://cdn.example/a.png">', "scheme URL with an entity-encoded letter"),
    ('<img src="https&#58;//cdn.example/a.png">', "scheme URL with an entity-encoded colon"),
    ('<img src="https&colon;&sol;&sol;cdn.example/a.png">', "scheme URL with named entities"),
    (r'<img src="\\host\share\a.png">', "UNC path with backslashes in src"),
    (r'<img src="https:\\cdn.example\a.png">', "scheme URL with backslashes"),
    (r"<div style='background: url(\\host\share\a.png)'></div>", "UNC path in a CSS url()"),
    ("<p>see https://example.test/help</p>", "scheme URL in the text"),
    ("const asset = load(//cdn.example/a.js);", "a //host argument with no quote"),
    (r"const share = open(\\host\share);", "a UNC argument with no quote"),
    (r'const asset = "/\cdn.example/a.js";', r"a quoted /\host value"),
]
PASSED = [
    '<a href="#orders">Orders</a>',
    '<svg xmlns="http://www.w3.org/2000/svg" viewBox="0 0 4 4"><use href="#dot"/></svg>',
    '<img src="data:image/png;base64,iVBORw0KGgo=" alt="">',
    '<a href="mailto:someone@example.test">Mail</a>',
    '<link rel="stylesheet" href="local.css">',
    'const data = "status: open";',
    '<img srcset="a.png 1x, b.png 2x">',
    '<a href="javascript:void(0)">x</a>',
    '<img src="blob:abc">',
    '<a href="tel:123">call</a>',
    '<iframe src="about:blank"></iframe>',
    '<img src="data:image/png;base64,iVBO//w0KGgo+/A=" alt="">',
    '<svg xmlns:xlink="http://www.w3.org/1999/xlink"><use xlink:href="#dot"/></svg>',
    ".dot { background: url(\"data:image/svg+xml,<svg xmlns='http://www.w3.org/2000/svg'></svg>\"); }",
    'const svg = document.createElementNS("http://www.w3.org/2000/svg", "svg");',
    '<!DOCTYPE html PUBLIC "-//W3C//DTD XHTML 1.0 Strict//EN" '
    '"http://www.w3.org/TR/xhtml1/DTD/xhtml1-strict.dtd">',
    "// a comment line in a script",
    r"const pattern = /\d+/;",
    # A regex literal that opens with a backslash class after `(` or `=` is no `//host` address.
    r'name.replace(/\s+/g,"_")',
    r"if (/\d{3}/.test(code)) ok();",
    r"const ok=/\w+@/.test(x);",
    r"text.split(/\b/);",
    "const worker = new Worker('worker.js');",
    "window.open('#orders');",
]


@pytest.mark.parametrize("snippet, why", FLAGGED, ids=[why for _, why in FLAGGED])
def test_the_network_check_flags_a_call_or_a_scheme_url_with_its_line(snippet, why):
    text = f"<p>first line</p>\n{snippet}\n<p>last line</p>\n"
    found = prototype_files.find_network_calls(text)
    expect([finding["line"] for finding in found], [2], f"{why}: {text!r}")
    expect(found[0]["text"], snippet, f"{why}: {text!r}")


@pytest.mark.parametrize("snippet", PASSED)
def test_the_network_check_passes_an_id_link_and_inline_content(snippet):
    expect(prototype_files.find_network_calls(snippet), [], repr(snippet))


def test_the_network_check_gives_one_finding_per_line():
    text = "fetch('/a'); fetch('/b'); new WebSocket('wss://x.test');\n<a href=\"#x\">x</a>\n"
    found = prototype_files.find_network_calls(text)
    expect([finding["line"] for finding in found], [1], repr(text))
    expect(found[0]["found"], ["fetch", "WebSocket", "address"], repr(text))


def test_the_network_check_flags_a_protocol_relative_address():
    text = '<img src="//cdn.example/a.png">'
    expect([finding["line"] for finding in prototype_files.find_network_calls(text)], [1], repr(text))


# --- the page-leave check: lavish annotates only the file it opened, and drops a load whose query changed ---------

LEAVES = [
    ('<a href="detail.html">Detail</a>', "a link to another file"),
    ('<a href="./detail.html?id=1">Detail</a>', "a relative link with a query"),
    ("<a href=\"${L('detail.html')}\">", "a link built in a template"),
    ('<a href="">Self</a>', "an empty href reloads the file"),
    ('<form action="save.html">', "a form that posts to a file"),
    ('<button formaction="save">Save</button>', "a formaction"),
    ("location.search = 'as=bob';", "a query write"),
    ("const q = new URLSearchParams(location.search);", "a query read"),
    ("window.location.href = 'detail.html';", "an href write"),
    ("document.location = 'detail.html';", "a location write"),
    ("location.assign('detail.html');", "assign"),
    ("location.replace('detail.html');", "replace"),
    ("location.reload();", "reload"),
    ("const path = location.pathname;", "a path read"),
]
STAYS = [
    '<a href="#/detail?id=1">Detail</a>',
    "<a href=\"#/${screen}\">",
    '<a href="javascript:void 0">x</a>',
    "location.hash = '#/detail';",
    "const route = location.hash;",
    "addEventListener('hashchange', route);",
    "if (a.href == b.href) go();",
    '<img src="logo.png" alt="">',
]


@pytest.mark.parametrize("snippet, why", LEAVES)
def test_the_page_leave_check_flags_a_load_of_another_page(snippet, why):
    found = prototype_files.find_page_leaves(f"<p>x</p>\n{snippet}\n")
    expect([finding["line"] for finding in found], [2], f"{why}: {snippet!r}")


@pytest.mark.parametrize("snippet", STAYS)
def test_the_page_leave_check_passes_hash_routes_and_inline_content(snippet):
    expect(prototype_files.find_page_leaves(snippet), [], repr(snippet))


def test_check_refuses_page_leave_naming_each_line(tmp_path):
    text = clean_lf().decode("utf-8").replace('<a href="#orders">', '<a href="orders-detail.html">')
    (tmp_path / "orders.html").write_text(text + "<script>location.reload();</script>\n", encoding="utf-8",
                                          newline="\n")
    note("orders.html is clean.html with its #orders link set to orders-detail.html on line 11, and a reload call "
         "on the last line")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "page-leave")
    lines = [finding["line"] for finding in ran.answer["error"]["lines"]]
    expect(lines, [11, text.count("\n") + 1], ran.given)
    expect_in("orders.html:11", ran.answer["error"]["reason"], ran.given)


# --- check (VR-008, VR-009) ----------------------------------------------------------------------------------------

def test_check_refuses_network_call_naming_each_line_with_a_call(tmp_path):
    shutil.copyfile(FIXTURES / "network.html", tmp_path / "orders.html")
    note("orders.html is fixtures/prototype/network.html: a CDN script on line 6, a #orders link on line 9, "
         "a fetch on line 12")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "network-call")
    expect([finding["line"] for finding in ran.answer["error"]["lines"]], [6, 12], ran.given)
    expect_in("orders.html:6", ran.answer["error"]["reason"], ran.given)
    expect_in("orders.html:12", ran.answer["error"]["reason"], ran.given)


def clean_lf():
    """clean.html with LF line ends, 657 bytes on every checkout."""
    return (FIXTURES / "clean.html").read_bytes().replace(b"\r\n", b"\n")


def test_check_answers_ok_on_a_clean_mockup(tmp_path):
    (tmp_path / "orders.html").write_bytes(clean_lf())
    note("orders.html is fixtures/prototype/clean.html with LF line ends, 657 bytes")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_ok(ran)
    expect(ran.answer["file"], "orders.html", ran.given)
    expect(ran.answer["bytes"], 657, ran.given)


def test_check_echoes_an_absolute_mockup_path(tmp_path):
    (tmp_path / "orders.html").write_bytes(clean_lf())
    note("orders.html is clean.html, given as an absolute path")
    ran = run(tmp_path, "check", "--mockup", str(tmp_path / "orders.html"))
    expect_ok(ran)
    expect(ran.answer["file"], str(tmp_path / "orders.html"), ran.given)


def test_check_refuses_a_secret_because_the_mockup_is_committed_after_it(tmp_path):
    clean = clean_lf().decode("utf-8")
    (tmp_path / "orders.html").write_text(clean.replace("<td>Made-up Buyer</td>", f"<td>{MADE_UP_KEY}</td>"), encoding="utf-8", newline="\n")
    note("orders.html is clean.html with a token shape in place of the made-up buyer")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "secrets")
    expect([(hit["file"], hit["shape"]) for hit in ran.answer["error"]["hits"]], [("orders.html", "github-token")], ran.given)
    expect(MADE_UP_KEY in json.dumps(ran.answer), False, ran.given)


def test_check_refuses_unreadable_for_a_missing_file(tmp_path):
    ran = run(tmp_path, "check", "--mockup", "none.html")
    expect_refusal(ran, 2, "unreadable")


def test_check_refuses_afkv2_runtime_on_the_tooltip_block(tmp_path):
    clean = clean_lf().decode("utf-8")
    (tmp_path / "orders.html").write_text(inject.inject(clean, {"mockup": "a made-up term"}), encoding="utf-8",
                                          newline="\n")
    expect_in(inject.MARK_START, (tmp_path / "orders.html").read_text(encoding="utf-8"), "inject.inject(clean.html)")
    note("orders.html is clean.html with the afkv2 tooltip block injected: start mark line 18, end mark line 435")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "afkv2-runtime")
    expect(ran.answer["error"]["file"], "orders.html", ran.given)
    expect(ran.answer["error"]["lines"], [18, 435], ran.given)


def test_check_refuses_a_tooltip_mark_that_shares_its_line(tmp_path):
    (tmp_path / "orders.html").write_text(f"<p>x</p>\n<p>y</p>{inject.MARK_START}<style></style>\n", encoding="utf-8")
    note("orders.html holds the tooltip start mark at the end of line 2")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "afkv2-runtime")
    expect(ran.answer["error"]["lines"], [2], ran.given)


# --- start (VR-007) ------------------------------------------------------------------------------------------------

TICKET = "PROJ-7"


def git(repo, *args):
    done = subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, stdin=subprocess.DEVNULL)
    assert done.returncode == 0, f"\ninput: git {' '.join(args)}\nexpected: exit 0\nactual: {done.stderr}"
    return done.stdout.strip()


def set_config(repo, **values):
    config = {"spec_folder": "docs", **values}
    (repo / ".afkv2" / "config.json").write_text(json.dumps(config), encoding="utf-8")
    note(f"config {json.dumps(config)}")


WEB = {"name": "web", "source": "frontend/web", "catalog": "design/web"}
ADMIN = {"name": "admin", "source": "frontend/admin", "catalog": "design/admin"}
LIVE = {"start": "python -m http.server 4999", "address": "http://127.0.0.1:4999"}


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / ".afkv2").mkdir(parents=True)
    git(root, "init", "-q", "-b", "main")
    set_config(root, frontends=[WEB])
    (root / "frontend" / "web").mkdir(parents=True)
    shutil.copytree(FIXTURES / "spec", root / "docs" / TICKET)
    CHANGES.clear()
    note("spec folder docs/PROJ-7 is fixtures/prototype/spec; config frontends [web]")
    return root


def relative(path, repo):
    """The answered path from the repository root; the raw path when it is not under it, so expect shows it."""
    try:
        return Path(path).relative_to(repo).as_posix()
    except ValueError:
        return path


def test_start_with_no_frontend_refuses_naming_the_add_frontend_command(repo):
    set_config(repo)
    ran = run(repo, "start", "--ticket", TICKET)
    expect_refusal(ran, 1, "no-frontend")
    expect_in("catalog_files.py add-frontend", ran.answer["error"]["reason"], ran.given)


def test_start_with_2_frontends_and_no_choice_refuses_pick_frontend_listing_both(repo):
    set_config(repo, frontends=[WEB, ADMIN])
    ran = run(repo, "start", "--ticket", TICKET)
    expect_refusal(ran, 1, "pick-frontend")
    expect(ran.answer["error"]["names"], ["web", "admin"], ran.given)
    expect_in("web", ran.answer["error"]["reason"], ran.given)
    expect_in("admin", ran.answer["error"]["reason"], ran.given)


def test_start_with_an_unknown_frontend_refuses_no_frontend_naming_it(repo):
    ran = run(repo, "start", "--ticket", TICKET, "--frontend", "shop")
    expect_refusal(ran, 1, "no-frontend")
    expect_in("shop", ran.answer["error"]["reason"], ran.given)
    expect_in("catalog_files.py add-frontend", ran.answer["error"]["reason"], ran.given)


def test_start_with_no_prd_refuses_missing_input_naming_to_prd(repo):
    (repo / "docs" / TICKET / "PRD.md").unlink()
    note("PRD.md deleted")
    ran = run(repo, "start", "--ticket", TICKET)
    expect_refusal(ran, 1, "missing-input")
    expect(ran.answer["error"]["writer"], "/afkv2:to-prd", ran.given)


def test_start_answers_the_paths_and_the_source_anchor(repo):
    (repo / "docs" / TICKET / "PROTOTYPE.md").unlink()
    note("PROTOTYPE.md deleted")
    ran = run(repo, "start", "--ticket", TICKET)
    expect(ran.code, 0, f"{ran.given} (answer {ran.answer!r})")
    keys = ("spec_dir", "prd", "requirement_adrs", "index", "prototype_md", "mockup_dir")
    paths = {key: relative(ran.answer[key], repo) for key in keys}
    expect([key for key in paths if "\\" in ran.answer[key]], [], f"{ran.given} (answer {ran.answer!r})")
    expect(paths, {"spec_dir": "docs/PROJ-7", "prd": "docs/PROJ-7/PRD.md",
                   "requirement_adrs": "docs/PROJ-7/adr/requirements", "index": "docs/PROJ-7/INDEX.md",
                   "prototype_md": "docs/PROJ-7/PROTOTYPE.md", "mockup_dir": "docs/PROJ-7/prototype"}, ran.given)
    expect(ran.answer["frontend"], {"name": "web", "source": "frontend/web", "catalog": "design/web"}, ran.given)
    expect(ran.answer["catalog_exists"], False, ran.given)
    expect(ran.answer["live"], None, ran.given)
    expect(ran.answer["anchor"], "source", ran.given)
    expect(ran.answer["resume"], False, ran.given)


def test_start_picks_the_named_frontend_and_answers_the_catalog_and_live_anchors(repo):
    set_config(repo, frontends=[WEB, ADMIN], live=LIVE)
    ran = run(repo, "start", "--ticket", TICKET, "--frontend", "admin")
    expect(ran.code, 0, f"{ran.given} (answer {ran.answer!r})")
    expect(ran.answer["frontend"], {"name": "admin", "source": "frontend/admin", "catalog": "design/admin"}, ran.given)
    expect(ran.answer["anchor"], "live", ran.given)
    expect(ran.answer["live"]["address"], "http://127.0.0.1:4999", ran.given)
    (repo / "design" / "admin").mkdir(parents=True)
    (repo / "design" / "admin" / "README.md").write_text("# Catalog\n", encoding="utf-8")
    note("design/admin/README.md written")
    ran = run(repo, "start", "--ticket", TICKET, "--frontend", "admin")
    expect(ran.answer["catalog_exists"], True, ran.given)
    expect(ran.answer["anchor"], "catalog", ran.given)
    expect(ran.answer["resume"], True, ran.given)
    expect(ran.answer["catalog_unchecked"], [], ran.given)


CARDS = """# Design catalog — web

## Cards

| File | Kind | State | Screenshot |
|------|------|-------|------------|
| cards/shell.html | shell | checked | shell.png |
| cards/button.html | component | {state} | {shot} |
"""


def write_catalog(repo, state):
    folder = repo / "design" / "web"
    folder.mkdir(parents=True, exist_ok=True)
    shot = "button.png" if state == "checked" else "—"
    (folder / "README.md").write_text(CARDS.format(state=state, shot=shot), encoding="utf-8")
    note(f"design/web/README.md: cards/shell.html checked, cards/button.html {state}")


def test_start_answers_each_unchecked_catalog_card(repo):
    write_catalog(repo, "unchecked")
    ran = run(repo, "start", "--ticket", TICKET)
    expect(ran.answer["anchor"], "catalog", ran.given)
    expect(ran.answer["catalog_unchecked"], ["cards/button.html"], ran.given)


def test_settle_refuses_fidelity_catalog_on_a_catalog_with_an_unchecked_card(repo):
    edit(spec(repo) / "PROTOTYPE.md", "> Fidelity: source-only", "> Fidelity: catalog")
    write_catalog(repo, "unchecked")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("fidelity catalog: the catalog has 1 unchecked card: cards/button.html", ran)
    write_catalog(repo, "checked")
    ran = settle(repo)
    expect_ok(ran)


# --- settle (VR-011, VR-002, VR-012) -------------------------------------------------------------------------------

PINNED_ROW = "| Prototype | PROTOTYPE.md | chosen 2026-03-14 |"
FIXTURE_ROW = "| Prototype | PROTOTYPE.md | — |"


def spec(repo):
    return repo / "docs" / TICKET


def prototype_row(repo):
    lines = (spec(repo) / "INDEX.md").read_text(encoding="utf-8").splitlines()
    return next(line for line in lines if line.startswith("| Prototype |"))


def settle(repo):
    """Settle after the commit of the prototype, as step 6 of the skill does it, with the date pinned."""
    git(repo, "add", "-A", "docs")
    git(repo, "-c", "user.name=t", "-c", "user.email=t@example.test", "commit", "-q", "--allow-empty", "-m", "the prototype")
    return run(repo, "settle", "--ticket", TICKET, pinned=True)


def edit(path, old, new):
    text = path.read_text(encoding="utf-8")
    assert old in text, f"\ninput: {path.name}\nexpected to hold: {old!r}\nactual: {text!r}"
    path.write_text(text.replace(old, new), encoding="utf-8")
    note(f"{path.name}: {old!r} -> {new!r}")


def test_settle_refuses_bad_prototype_for_a_story_with_no_coverage_row_then_sets_the_index_row(repo):
    edit(spec(repo) / "PRD.md", "so that I find an open order.\n",
         "so that I find an open order.\n3. As a buyer, I want to cancel an order, so that I stop a mistake.\n")
    edit(spec(repo) / "PROTOTYPE.md", "| 2 | nav Orders → status filter → Open | reachable |",
         "| 3 | nav Orders → order → Cancel | gap |")
    before = (spec(repo) / "INDEX.md").read_bytes()
    ran = run(repo, "settle", "--ticket", TICKET, pinned=True)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("no coverage row for story 2", ran)
    expect(prototype_row(repo), FIXTURE_ROW, ran.given)
    after = (spec(repo) / "INDEX.md").read_bytes()
    expect(after.decode("utf-8"), before.decode("utf-8"), f"{ran.given}: INDEX.md unchanged")
    edit(spec(repo) / "PROTOTYPE.md", "| 3 | nav Orders → order → Cancel | gap |",
         "| 2 | nav Orders → status filter → Open | reachable |\n| 3 | nav Orders → order → Cancel | gap |")
    ran = settle(repo)
    expect_ok(ran)
    expect(ran.answer["index_state"], "chosen 2026-03-14", ran.given)
    expect(prototype_row(repo), PINNED_ROW, ran.given)
    expect(sorted(ran.answer["scanned"]), ["PROTOTYPE.md", "prototype/orders.html"], ran.given)


def test_settle_refuses_a_prototype_that_the_last_commit_does_not_hold(repo):
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "not-committed")
    expect(ran.answer["error"]["files"], ["docs/PROJ-7/PROTOTYPE.md", "docs/PROJ-7/prototype/orders.html"], ran.given)
    expect(prototype_row(repo), FIXTURE_ROW, ran.given)
    expect_ok(settle(repo))
    edit(spec(repo) / "prototype" / "orders.html", "</body>", "<!-- the next round of notes -->\n</body>")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "not-committed")
    expect(ran.answer["error"]["files"], ["docs/PROJ-7/prototype/orders.html"], ran.given)


def test_settle_refuses_a_coverage_row_for_a_story_the_prd_does_not_hold(repo):
    edit(spec(repo) / "PROTOTYPE.md", "| 2 | nav Orders → status filter → Open | reachable |",
         "| 2 | nav Orders → status filter → Open | reachable |\n| 9 | nowhere | gap |")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("story 9", ran)


@pytest.mark.parametrize("old, new, words", [
    ("## Decisions", "## Choices", "Decisions"),
    ("> Frontend: web", "> Frontend: shop", "shop"),
    ("prototype/orders.html |", "prototype/list.html |", "prototype/list.html"),
    ("| 1 | nav Orders → the order list | reachable |", "| 1 | nav Orders → the order list | done |", "done"),
    ("| 1 | nav Orders → the order list | reachable |",
     "| 1 | nav Orders → the order list | reachable |\n| 1 | nav Orders | reachable |", "2 coverage rows"),
    ("> Date: 2026-11-25\n", "", "Date"),
    ("> Date: 2026-11-25", "> Date: soon", "Date"),
    ("> Fidelity: source-only", "> Fidelity: guessed", "Fidelity"),
    ("| Orders | prototype/orders.html | the Orders link of the nav bar | 1, 2 |\n", "", "Screens table has no row"),
    ("## Screens", "## PRD gaps\n\nnone\n\n## Screens", "order"),
])
def test_settle_names_each_problem_of_the_format(repo, old, new, words):
    edit(spec(repo) / "PROTOTYPE.md", old, new)
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem(words, ran)


def test_the_format_file_names_each_section_settle_reads():
    text = (SKILL_DIR / "PROTOTYPE-FORMAT.md").read_text(encoding="utf-8")
    for section in ("Screens", "Coverage", "Fidelity", "Decisions", "PRD gaps"):
        expect_in(f"| `{section}` |", text, "PROTOTYPE-FORMAT.md")
    for state in ("reachable", "gap", "retired"):
        expect_in(f"`{state}`", text, "PROTOTYPE-FORMAT.md")
    expect(prototype_files.SECTIONS, ("Screens", "Coverage", "Fidelity", "Decisions", "PRD gaps"), "SECTIONS")
    expect(prototype_files.STATES, ("reachable", "gap", "retired"), "STATES")


def test_settle_takes_live_verified_with_named_screenshots_and_refuses_it_without(repo):
    set_config(repo, frontends=[WEB], live=LIVE)
    edit(spec(repo) / "PROTOTYPE.md", "> Fidelity: source-only",
         "> Fidelity: live-verified · screenshots: shell.png, orders.png")
    ran = settle(repo)
    expect_ok(ran)
    expect(prototype_row(repo), PINNED_ROW, ran.given)
    edit(spec(repo) / "PROTOTYPE.md", " · screenshots: shell.png, orders.png", "")
    ran = run(repo, "settle", "--ticket", TICKET, pinned=True)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("screenshot", ran)


def test_settle_takes_live_verified_on_an_app_the_developer_named_with_no_live_block(repo):
    edit(spec(repo) / "PROTOTYPE.md", "> Fidelity: source-only",
         "> Fidelity: live-verified · screenshots: shell.png")
    ran = settle(repo)
    expect_ok(ran)
    expect(prototype_row(repo), PINNED_ROW, ran.given)


def test_settle_takes_source_only_with_no_live_block(repo):
    ran = settle(repo)
    expect_ok(ran)
    expect(prototype_row(repo), PINNED_ROW, ran.given)


# Built at run time, so no committed file holds a key shape.
MADE_UP_KEY = "gh" + "p_" + "Made0Up" * 5


def test_settle_refuses_secrets_in_prototype_md_itself(repo):
    edit(spec(repo) / "PROTOTYPE.md", "Differences left: none.", f"Differences left: none. {MADE_UP_KEY}")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "secrets")
    expect(ran.answer["error"]["hits"], [{"file": "PROTOTYPE.md", "line": 22, "shape": "github-token"}], ran.given)


def test_settle_with_no_index_refuses_missing_input_naming_to_prd(repo):
    (spec(repo) / "INDEX.md").unlink()
    note("INDEX.md deleted")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "missing-input")
    expect(ran.answer["error"]["writer"], "/afkv2:to-prd", ran.given)


def test_settle_refuses_secrets_with_the_file_and_line_and_keeps_the_index(repo):
    edit(spec(repo) / "prototype" / "orders.html", "<td>Made-up Buyer</td>", f"<td>{MADE_UP_KEY}</td>")
    before = (spec(repo) / "INDEX.md").read_bytes()
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "secrets")
    expect(ran.answer["error"]["hits"], [{"file": "prototype/orders.html", "line": 14, "shape": "github-token"}],
           ran.given)
    expect_in("prototype/orders.html:14", ran.answer["error"]["reason"], ran.given)
    expect(MADE_UP_KEY in json.dumps(ran.answer), False, f"{ran.given} (answer {ran.answer!r})")
    expect(prototype_row(repo), FIXTURE_ROW, ran.given)
    after = (spec(repo) / "INDEX.md").read_bytes()
    expect(after.decode("utf-8"), before.decode("utf-8"), f"{ran.given}: INDEX.md unchanged")


@pytest.mark.parametrize("old, new, code_name", [
    ("<nav id=\"nav\">", "<script src=\"https://cdn.example/a.js\"></script>\n<nav id=\"nav\">", "network-call"),
    ("</body>", f"{inject.MARK_START}\n{inject.MARK_END}\n</body>", "afkv2-runtime"),
    ("<nav id=\"nav\">", "<a href=\"detail.html\">Detail</a>\n<nav id=\"nav\">", "page-leave"),
])
def test_settle_runs_the_mockup_checks_on_every_mockup_and_keeps_the_index(repo, old, new, code_name):
    edit(spec(repo) / "prototype" / "orders.html", old, new)
    before = (spec(repo) / "INDEX.md").read_bytes()
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, code_name)
    expect(ran.answer["error"]["file"], "prototype/orders.html", ran.given)
    expect(prototype_row(repo), FIXTURE_ROW, ran.given)
    after = (spec(repo) / "INDEX.md").read_bytes()
    expect(after.decode("utf-8"), before.decode("utf-8"), f"{ran.given}: INDEX.md unchanged")


def test_settle_takes_a_mockup_cell_with_a_hash_route(repo):
    edit(spec(repo) / "PROTOTYPE.md", "| prototype/orders.html |", "| prototype/orders.html#/orders |")
    ran = settle(repo)
    expect_ok(ran)


def test_settle_refuses_a_second_html_file_in_the_mockup_folder(repo):
    shutil.copyfile(FIXTURES / "clean.html", spec(repo) / "prototype" / "detail.html")
    note("prototype/detail.html is clean.html")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("prototype/ holds 2 HTML files: detail.html, orders.html", ran)


def test_settle_checks_every_file_of_the_mockup_folder(repo):
    (spec(repo) / "prototype" / "app.js").write_text("fetch('/api/orders');\n", encoding="utf-8")
    note("prototype/app.js holds fetch('/api/orders')")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "network-call")
    expect(ran.answer["error"]["file"], "prototype/app.js", ran.given)


def test_settle_refuses_a_mockup_outside_the_mockup_folder(repo):
    (spec(repo) / "other").mkdir()
    shutil.copyfile(FIXTURES / "clean.html", spec(repo) / "other" / "orders.html")
    note("other/orders.html is clean.html")
    edit(spec(repo) / "PROTOTYPE.md", "| prototype/orders.html |", "| other/orders.html |")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("prototype/", ran)


def test_settle_keeps_a_retired_row_of_a_story_the_prd_dropped(repo):
    edit(spec(repo) / "PROTOTYPE.md", "| 2 | nav Orders → status filter → Open | reachable |",
         "| 2 | nav Orders → status filter → Open | reachable |\n| 3 | nav Orders → order → Cancel | retired |")
    ran = settle(repo)
    expect_ok(ran)
    expect(prototype_row(repo), PINNED_ROW, ran.given)
    expect_in("| 3 | nav Orders → order → Cancel | retired |",
              (spec(repo) / "PROTOTYPE.md").read_text(encoding="utf-8"), ran.given)


def test_settle_counts_only_top_level_stories(repo):
    edit(spec(repo) / "PRD.md", "so that I know what I bought.\n",
         "so that I know what I bought.\n   1. a note under story 1\n   7. another note\n")
    ran = settle(repo)
    expect_ok(ran)


def test_settle_refuses_a_file_too_large_to_scan(repo):
    (spec(repo) / "prototype" / "big.svg").write_text("<svg>" + "x" * (2 * 1024 * 1024) + "</svg>\n", encoding="utf-8")
    note("prototype/big.svg is 2 MiB")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("prototype/big.svg", ran)


# --- round 2 of the review -----------------------------------------------------------------------------------------

def test_settle_numbers_bullet_stories_by_their_position(repo):
    edit(spec(repo) / "PRD.md", "1. As a buyer, I want to see", "- As a buyer, I want to see")
    edit(spec(repo) / "PRD.md", "2. As a buyer, I want to filter", "* As a buyer, I want to filter")
    ran = settle(repo)
    expect_ok(ran)
    edit(spec(repo) / "PROTOTYPE.md", "| 2 | nav Orders → status filter → Open | reachable |\n", "")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_in("no coverage row for story 2", ran.answer["error"]["problems"], ran.given)


def test_settle_refuses_a_prd_with_no_story(repo):
    edit(spec(repo) / "PRD.md", "1. As a buyer, I want to see", "As a buyer, I want to see")
    edit(spec(repo) / "PRD.md", "2. As a buyer, I want to filter", "As a buyer, I want to filter")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("no story", ran)


def test_settle_refuses_retired_for_a_story_the_prd_holds(repo):
    edit(spec(repo) / "PROTOTYPE.md", "| 2 | nav Orders → status filter → Open | reachable |", "| 2 | — | retired |")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("story 2 is in the PRD, so it is not retired", ran)


def test_settle_lets_prototype_md_describe_the_calls_of_the_live_app(repo):
    edit(spec(repo) / "PROTOTYPE.md", "- The status filter sits above the list",
         "- The live app loads the rows with fetch() from the orders API; the mockup inlines them.\n"
         "- The status filter sits above the list")
    ran = settle(repo)
    expect_ok(ran)


def test_settle_refuses_a_mockup_path_that_climbs_out_of_the_mockup_folder(repo):
    (spec(repo) / "other").mkdir()
    shutil.copyfile(FIXTURES / "clean.html", spec(repo) / "other" / "orders.html")
    note("other/orders.html is clean.html")
    edit(spec(repo) / "PROTOTYPE.md", "| prototype/orders.html |", "| prototype/../other/orders.html |")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect_problem("mockup prototype/../other/orders.html is not a file in prototype/", ran)


def test_settle_with_no_prototype_md_refuses_bad_prototype(repo):
    (spec(repo) / "PROTOTYPE.md").unlink()
    note("PROTOTYPE.md deleted")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "bad-prototype")
    expect(ran.answer["error"]["problems"], ["no PROTOTYPE.md"], ran.given)


# --- the key of the reviewer-note style: every mockup shows it

def test_check_refuses_no_note_key_on_a_mockup_with_no_key(tmp_path):
    clean = clean_lf().decode("utf-8")
    without = "\n".join(line for line in clean.split("\n") if prototype_files.NOTE_KEY not in line)
    (tmp_path / "orders.html").write_text(without, encoding="utf-8", newline="\n")
    note("orders.html is clean.html without its note key line")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "no-note-key")
    expect_in(prototype_files.NOTE_CLASS, ran.answer["error"]["reason"], ran.given)


def test_check_does_not_take_the_key_name_in_a_style_rule_as_the_key(tmp_path):
    clean = clean_lf().decode("utf-8")
    without = "\n".join(line for line in clean.split("\n") if prototype_files.NOTE_KEY not in line)
    styled = without.replace("</style>", f"[{prototype_files.NOTE_KEY}] {{ color: red; }}\n</style>")
    (tmp_path / "orders.html").write_text(styled, encoding="utf-8", newline="\n")
    note("orders.html is clean.html with no key element and the key attribute only in a CSS selector")
    ran = run(tmp_path, "check", "--mockup", "orders.html")
    expect_refusal(ran, 1, "no-note-key")


def test_settle_refuses_no_note_key_and_keeps_the_index(repo):
    mockup = spec(repo) / "prototype" / "orders.html"
    text = mockup.read_text(encoding="utf-8")
    mockup.write_text("\n".join(line for line in text.split("\n") if prototype_files.NOTE_KEY not in line),
                      encoding="utf-8", newline="\n")
    note("prototype/orders.html without its note key line")
    ran = run(repo, "settle", "--ticket", TICKET)
    expect_refusal(ran, 1, "no-note-key")
    expect(ran.answer["error"]["file"], "prototype/orders.html", ran.given)
    expect(prototype_row(repo), FIXTURE_ROW, ran.given)


# parallel mode (core/PARALLEL.md): the prototype settles only after the grill ended and took each note

def _parallel(*args):
    script = Path(__file__).resolve().parents[2] / "scripts" / "parallel.py"
    done = subprocess.run([sys.executable, str(script), *args], capture_output=True, text=True, encoding="utf-8",
                          stdin=subprocess.DEVNULL, timeout=60)
    return json.loads(done.stdout)


def test_settle_refuses_while_the_grill_is_live_or_holds_an_unread_note(repo, tmp_path):
    _parallel("join", "--ticket", TICKET, "--session", "s-1")
    ran = run(repo, "settle", "--ticket", TICKET, pinned=True)
    expect_refusal(ran, 1, "grill-live")
    note = tmp_path / "note.md"
    note.write_text("Allow 5 approval levels", "utf-8")
    _parallel("note", "--ticket", TICKET, "--text-file", str(note))
    _parallel("leave", "--ticket", TICKET)
    ran = run(repo, "settle", "--ticket", TICKET, pinned=True)
    expect_refusal(ran, 1, "notes-unread")
    _parallel("take-notes", "--ticket", TICKET)
    expect_ok(settle(repo))
