"""Tests for the to-prd skill.

The sequence tests take every command from the fenced `sh step=...` blocks of SKILL.md, so a command the skill
states is a command that ran. The tracker port, config reader and renderer are recorded fakes (fakes/) in a throwaway
plugin tree. When the real port is present, `test_real_port_*` runs the same sequence through it, against a local
HTTP stand-in for Jira. No test sends anything to a real tracker.
"""

import base64
import hashlib
import importlib.util
import json
import os
import re
import shlex
import shutil
import subprocess
import sys
import threading
from datetime import datetime, timezone
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2]
SKILLS = PLUGIN / "skills"
SKILL_DIR = SKILLS / "to-prd"
SKILL_MD = SKILL_DIR / "SKILL.md"
FAKES = Path(__file__).resolve().parent / "fakes"
sys.path.insert(0, str(SKILL_DIR / "scripts"))

import prd_files  # noqa: E402
import publish  # noqa: E402

_spec = importlib.util.spec_from_file_location("fake_v1_facts", FAKES / "fake_v1_facts.py")
V1 = importlib.util.module_from_spec(_spec)
_spec.loader.exec_module(V1)

STEP = re.compile(r"^ *```sh step=([\w-]+)\n *(.*?)\n *```", re.S | re.M)
WRITE_VERBS = {"attachment-put", "attachment-delete", "description-put"}
KEY = "PROJ-1"
DIAGRAM = "flowchart LR\n  A[start] --> B[end]"
BEGIN = "afkv2:prd:start"
END = "afkv2:prd:end"

PRD = f"""# PRD — shop

## Problem Statement

A buyer cannot see the total.

## Solution

The basket shows the total.

## User Stories

1. As a buyer, I want the total, so that I can decide.

## Acceptance Criteria

- [ ] AC-001 The basket shows the total.
- [ ] AC-002 An empty basket shows zero.

## Worked examples

### WE-01 — frequent: one item

```mermaid
{DIAGRAM}
```

Total 5 for 1 item.

## Access & validation policy

Buyer only.

## Implementation Decisions

None.

## Testing Decisions

Behaviour.

## Out of Scope

Tax.

## Further Notes

None.
"""


def skill_steps():
    return dict(STEP.findall(SKILL_MD.read_text("utf-8")))


def picture(answer, number=1):
    return publish.picture_name(answer["receipt"], number)


def paragraph(text):
    return {"type": "paragraph", "content": [{"type": "text", "text": text}]}


def doc(*texts):
    return {"type": "doc", "version": 1, "content": [paragraph(text) for text in texts]}


class World:
    def __init__(self, root, config=None):
        self.root, self.plugin, self.repo = root, root / "plugin", root / "repo"
        self.calls, self.state_file = root / "calls.log", root / "jira.json"
        for skill in ("to-prd", "grill-requirements", "use-lavish"):
            shutil.copytree(SKILLS / skill, self.plugin / "skills" / skill, ignore=shutil.ignore_patterns("__pycache__"))
        for fake, target in (("fake_jira_port.py", "ports/tracker/cli.py"), ("fake_v1_facts.py", "ports/tracker/fake_v1_facts.py"),
                             ("fake_config.py", "scripts/afkv2_config.py")):
            (self.plugin / target).parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(FAKES / fake, self.plugin / target)
        self.repo.mkdir()
        (self.repo / ".afkv2").mkdir()
        (self.repo / ".afkv2" / "config.json").write_text(
            json.dumps(config or {"spec_folder": "specs", "tracker": {"kind": "jira"}}), "utf-8")
        self.spec = self.repo / "specs" / KEY
        (self.spec / "pages").mkdir(parents=True)
        (self.spec / "pages" / "grill-s-1.json").write_text("{}", "utf-8")
        self.log = self.spec / "GRILL-LOG.md"
        self.log.write_text("## Requirements grill\n- Settled: exit gate passed 2026-10-30 · session s-1\n", "utf-8")
        self.prd = self.spec / "PRD.md"
        self.prd.write_text(PRD, "utf-8")
        self.run_dir = self.spec / "run"
        self.published = self.repo / "data" / "published-tickets.txt"
        bin_dir = root / "bin"
        bin_dir.mkdir()
        shutil.copy(FAKES / "fake_mmdc.py", bin_dir / "fake_mmdc.py")
        (bin_dir / "mmdc.cmd").write_text(f'@"{sys.executable}" "%~dp0fake_mmdc.py" %*\r\n', "utf-8")
        script = bin_dir / "mmdc"
        script.write_text(f'#!/bin/sh\nexec "{sys.executable}" "$(dirname "$0")/fake_mmdc.py" "$@"\n', "utf-8")
        script.chmod(0o755)
        self.renderer_config = root / "local" / "afkv2" / "puppeteer-config.json"
        self.renderer_config.parent.mkdir(parents=True)
        self.renderer_config.write_text("{}", "utf-8")
        self.env = {"FAKE_CALL_LOG": str(self.calls), "FAKE_JIRA_STATE": str(self.state_file),
                    "LOCALAPPDATA": str(root / "local"), "PATH": f"{bin_dir}{os.pathsep}{os.environ['PATH']}"}
        self.set_ticket(None)

    def set_ticket(self, description, attachments=()):
        self.state_file.write_text(json.dumps({
            "issues": {KEY: {"description": description, "attachments": list(attachments)}}, "next": 100}), "utf-8")

    def ticket(self):
        return json.loads(self.state_file.read_text("utf-8"))["issues"][KEY]

    def edit_ticket(self, text):
        state = json.loads(self.state_file.read_text("utf-8"))
        state["issues"][KEY]["description"]["content"].append(paragraph(text))
        self.state_file.write_text(json.dumps(state), "utf-8")

    def run(self, step, expect=0, **values):
        command = skill_steps()[step]
        filled = {"python": Path(sys.executable), "this skill's folder": self.plugin / "skills" / "to-prd",
                  **values, **{k.replace("_", " "): v for k, v in values.items()}}
        for name, value in filled.items():
            command = command.replace(f"<{name}>", Path(value).as_posix() if isinstance(value, Path) else str(value))
        left = re.findall(r"<[^<>]+>", command)
        assert not left, f"{step}: unfilled {left}"
        run = subprocess.run(shlex.split(command), cwd=self.repo, capture_output=True, text=True, timeout=120,
                             env={**os.environ, **self.env}, encoding="utf-8")
        assert run.returncode == expect, f"{step}: {run.returncode}\n{run.stdout}\n{run.stderr}"
        return json.loads(run.stdout)

    def preview(self, expect=0, ticket=KEY):
        return self.run("preview", expect=expect, ticket_key=ticket, prd=self.prd, run_dir=self.run_dir)

    def publish(self, answer, expect=0, receipt=None):
        return self.run("publish", expect=expect, preview=Path(answer["preview"]), receipt=receipt or answer["receipt"])

    def preview_and_publish(self):
        answer = self.preview()
        return answer, self.publish(answer)

    def verbs(self):
        return [line.split()[0] for line in self.calls.read_text("utf-8").splitlines()] if self.calls.exists() else []

    def clear_calls(self):
        self.calls.unlink(missing_ok=True)

    def writes(self):
        return [verb for verb in self.verbs() if verb in WRITE_VERBS]

    def names(self):
        return [item["filename"] for item in self.ticket()["attachments"]]

    def lines(self):
        return self.published.read_text("utf-8").splitlines() if self.published.exists() else []

    def block_nodes(self):
        content = self.ticket()["description"]["content"]
        texts = [publish_text(node) for node in content]
        return content[texts.index(BEGIN) + 1:texts.index(END)]

    def block_text(self):
        return "\n".join(publish_text(node) for node in self.block_nodes())


def publish_text(node):
    if node.get("type") == "text":
        return node.get("text") or ""
    return "".join(publish_text(child) for child in node.get("content") or [])


@pytest.fixture
def world(tmp_path):
    return World(tmp_path)


# --- unit ---


def test_ids_present_reads_whole_ids():
    assert publish.check_ids_present("AC-001 and WE-01", "WE-01 then AC-001") == ["AC-001", "WE-01"]
    with pytest.raises(publish.Refusal) as refused:
        publish.check_ids_present("AC-001 and WE-02", "AC-0011 and WE-020 and XWE-02")
    assert refused.value.code == "missing-ids"
    assert refused.value.extra["missing"] == ["AC-001", "WE-02"]


def _para(*children):
    return {"type": "paragraph", "content": list(children)}


def _text(text, **extra):
    return {"type": "text", "text": text, **extra}


def test_visible_text_keeps_block_children_apart_and_inline_runs_whole():
    """Shapes as the tracker port converts them: list items and table cells hold paragraphs, marks split text nodes."""
    def cell(kind, *children):
        return {"type": kind, "attrs": {}, "content": [_para(*children)]}
    nodes = [
        {"type": "bulletList", "content": [{"type": "listItem", "content": [_para(_text("AC-003 reads it"))]},
                                           {"type": "listItem", "content": [_para(_text("AC-004 writes"))]}]},
        {"type": "table", "content": [{"type": "tableRow", "content": [cell("tableHeader", _text("AC-001")),
                                                                       cell("tableCell", _text("user logs in"))]},
                                      {"type": "tableRow", "content": [cell("tableCell", _text("AC-002")),
                                                                       cell("tableCell", _text("x"))]}]},
        _para(_text("AC-"), _text("005", marks=[{"type": "strong"}]), _text(" split by a mark")),
        _para(_text("AC-006"), {"type": "hardBreak"}, _text("WE-01 after a line break")),
    ]
    markdown = "AC-001 AC-002 AC-003 AC-004 AC-005 AC-006 WE-01"
    assert publish.check_ids_present(markdown, publish._visible_text(nodes)) == sorted(markdown.split())


def test_receipt_is_the_sha256_of_key_text_and_picture_hashes():
    expected = hashlib.sha256(b"PROJ-1the textaabb").hexdigest()
    assert publish.compute_receipt("PROJ-1", "the text", ["aa", "bb"]) == expected
    assert publish.compute_receipt("PROJ-2", "the text", ["aa", "bb"]) != expected
    assert publish.compute_receipt("PROJ-1", "other", ["aa", "bb"]) != expected
    assert publish.compute_receipt("PROJ-1", "the text", ["bb", "aa"]) != expected


def test_picture_name_carries_8_characters_of_the_receipt():
    assert publish.picture_name("abcdef0123456789", 2) == "afkv2-fig-abcdef01-2.png"
    assert publish.PICTURE_NAME.fullmatch(publish.picture_name("abcdef0123456789", 2))


def test_published_line_has_the_three_fields():
    now = datetime(2026, 10, 30, 12, 0, 5, tzinfo=timezone.utc)
    assert publish.published_line(now, "PROJ-1", "abcdef0123") == "2026-10-30T12:00:05Z PROJ-1 abcdef01"


def test_extract_mermaid_takes_only_top_level_fences():
    text = "a\n\n```mermaid\nX --> Y\n```\n\n````markdown\n```mermaid\nnot a figure\n```\n````\n\n```\nmermaid\n```\n\n~~~mermaid\nZ\n~~~\nb"
    body, sources = publish.extract_mermaid(text, "T{}T")
    assert sources == ["X --> Y", "Z"]
    assert "T0T" in body and "T1T" in body and "not a figure" in body
    assert "X --> Y" not in body


def test_extract_mermaid_refuses_an_open_fence():
    with pytest.raises(publish.Refusal) as refused:
        publish.extract_mermaid("```mermaid\nX", "T{}T")
    assert refused.value.code == "bad-prd"


def test_check_refuses_missing_sections_and_ids():
    good = PRD
    assert prd_files.id_problems(good) == []
    assert any("Worked examples" in item for item in prd_files.id_problems(good.replace("## Worked examples", "## Examples")))
    assert any("no id on" in item for item in prd_files.id_problems(good.replace("AC-002 ", "")))
    assert any("defined twice" in item for item in prd_files.id_problems(good.replace("AC-002", "AC-001")))
    assert any("no id on" in item for item in prd_files.id_problems(good.replace("WE-01 ", "")))
    assert any("no acceptance" in item for item in prd_files.id_problems(good.replace("- [ ] AC-001 The basket shows the total.\n", "").replace("- [ ] AC-002 An empty basket shows zero.\n", "")))


@pytest.mark.parametrize("change, word", [
    (lambda text: text.replace("- [ ] AC-002 An empty basket shows zero.\n", ""), "AC-002 is gone"),
    (lambda text: text.replace("### WE-01 ", "### WE-02 "), "WE-01 is gone"),
    (lambda text: text.replace("AC-001 The basket", "AC-X The basket").replace("AC-002 An empty", "AC-001 An empty").replace("AC-X The basket", "AC-002 The basket"), "never renumbered"),
    (lambda text: text.replace("- [ ] AC-001", "- [ ] AC-003 A new first line.\n- [ ] AC-001").replace("AC-002 An empty basket shows zero.", "AC-002 retired: not wanted"), None),
])
def test_ids_are_never_renumbered(change, word):
    problems = prd_files.renumber_problems(PRD, change(PRD))
    if word:
        assert any(word in item for item in problems), problems
    else:
        assert problems == []


def test_a_new_id_below_the_highest_is_a_reused_id():
    old = PRD.replace("- [ ] AC-002 An empty", "- [ ] AC-009 Late.\n- [ ] AC-002 An empty")
    new = old.replace("- [ ] AC-002 An empty", "- [ ] AC-005 Reused gap.\n- [ ] AC-002 An empty")
    assert any("never reused" in item for item in prd_files.renumber_problems(old, new))


def test_2_criteria_with_one_text_stay_valid_when_nothing_moved():
    old = PRD.replace("AC-002 An empty basket shows zero.", "AC-002 The basket shows the total.")
    assert prd_files.renumber_problems(old, old) == []


def test_check_compares_with_the_last_commit(world):
    def git(*args):
        subprocess.run(["git", *args], cwd=world.repo, check=True, capture_output=True)

    git("init", "-q")
    assert world.run("check", prd=world.prd)["compared_with_commit"] is False
    git("add", "specs/PROJ-1/PRD.md")
    git("-c", "user.name=t", "-c", "user.email=t@example.invalid", "commit", "-q", "-m", "prd")
    assert world.run("check", prd=world.prd)["compared_with_commit"] is True
    world.prd.write_text(PRD.replace("- [ ] AC-002 An empty basket shows zero.\n", ""), "utf-8")
    assert "AC-002 is gone" in world.run("check", expect=1, prd=world.prd)["error"]["reason"]


def test_every_section_of_the_check_stands_in_the_format():
    text = (SKILL_DIR / "PRD-FORMAT.md").read_text("utf-8")
    for name in prd_files.SECTIONS:
        assert f"| {name} |" in text


def test_only_this_skill_names_a_jira_write_verb():
    for path in SKILLS.rglob("*"):
        if not path.is_file() or "__pycache__" in path.parts or path.is_relative_to(SKILL_DIR):
            continue
        text = path.read_text("utf-8", "replace")
        assert not any(verb in text for verb in WRITE_VERBS), f"{path} names a Jira write verb"


def test_skill_has_the_frontmatter_and_the_order():
    text = SKILL_MD.read_text("utf-8")
    assert re.match(r"---\nname: to-prd\ndescription: \S", text)
    order = [text.index(f"step={step}") for step in ("start", "check", "index", "preview", "publish")]
    assert order == sorted(order)
    assert "ask" in text[text.index("step=preview"):text.index("step=publish")].lower()


# --- start and INDEX.md ---


def test_start_answers_the_paths(world):
    answer = world.run("start", ticket_key=KEY)
    assert Path(answer["prd"]) == Path(world.prd)
    assert Path(answer["run_dir"]) == Path(world.run_dir)
    assert answer["tracker_kind"] == "jira" and answer["resume"] is True
    assert answer["session"] == "s-1"


def test_start_refuses_a_grill_that_did_not_pass_its_gate(world):
    world.log.write_text("## Requirements grill\n- Open: a point · card c1\n", "utf-8")
    error = world.run("start", expect=1, ticket_key=KEY)["error"]
    assert error["code"] == "missing-input" and error["writer"] == "/afkv2:grill-requirements"


def test_start_refuses_a_gate_of_an_older_session(world):
    (world.spec / "pages" / "grill-s-2.json").write_text("{}", "utf-8")
    assert world.run("start", expect=1, ticket_key=KEY)["error"]["code"] == "missing-input"


def test_start_refuses_a_pending_row_and_lists_external_claims(world):
    gate = world.log.read_text("utf-8")
    world.log.write_text(gate + "- Ledger: a claim → unverified-external (human acknowledged)\n", "utf-8")
    assert world.run("start", ticket_key=KEY)["unverified_external"] == ["a claim"]
    world.log.write_text(gate + "- Ledger: b claim → pending\n", "utf-8")
    assert world.run("start", expect=1, ticket_key=KEY)["error"]["missing"] == ["b claim"]


def test_index_is_seeded_from_the_format_and_keeps_other_rows(world):
    adr_dir = world.spec / "adr" / "requirements"
    adr_dir.mkdir(parents=True)
    (adr_dir / "0001-a.md").write_text("# a\n", "utf-8")
    summary = world.root / "summary.txt"
    summary.write_text("The basket shows a total.\n", "utf-8")
    index = world.spec / "INDEX.md"
    answer = world.run("index", index=index, ticket_key=KEY, summary_file=summary, adr_dir=adr_dir)
    assert answer["requirement_adrs"] == 1
    text = index.read_text("utf-8")
    assert text.startswith(f"# {KEY} — start here\n\nThe basket shows a total.\n")
    assert "| PRD | PRD.md | draft |" in text and "| Requirement ADRs | adr/requirements/ | 1 records |" in text
    assert "| SDD | SDD.md | — |" in text and "## Reading order" in text

    prd_files.set_row(index, "SDD", "SDD.md", "draft")
    summary.write_text("A new summary.\n", "utf-8")
    world.run("index", index=index, ticket_key=KEY, summary_file=summary, adr_dir=adr_dir)
    text = index.read_text("utf-8")
    assert "| SDD | SDD.md | draft |" in text and "A new summary." in text and "The basket shows" not in text


# --- the publish sequence ---


def test_first_publish_appends_and_keeps_the_rest_in_order(world):
    before = doc("Context from PO")
    world.set_ticket(before)
    answer = world.preview()
    assert world.writes() == []
    assert world.ticket()["description"] == before
    assert answer["action"] == "appends the block at the end of the description"
    assert answer["already_published"] is False
    assert world.verbs() == ["issue-get", "md-to-adf", "md-to-adf", "attachment-list"]
    world.clear_calls()

    done = world.publish(answer)
    assert world.verbs() == ["issue-get", "attachment-list", "attachment-put", "md-to-adf", "description-put",
                             "issue-get", "attachment-list"]
    assert done["published"] is True and done["replaced"] is None
    content = world.ticket()["description"]["content"]
    assert content[0] == before["content"][0]
    assert publish_text(content[1]) == BEGIN and publish_text(content[-1]) == END
    assert world.names() == [picture(answer)]


def test_a_ticket_with_no_description_gets_the_block(world):
    done = world.preview_and_publish()[1]
    assert done["published"] is True
    assert "AC-001" in world.block_text()


def test_a_no_answer_writes_nothing(world):
    world.set_ticket(doc("Context"))
    state = world.state_file.read_bytes()
    world.preview()
    assert world.state_file.read_bytes() == state
    assert not (world.lines())


def test_preview_page_shows_the_exact_text_and_the_pictures(world):
    answer = world.preview()
    page = Path(answer["page"]).read_text("utf-8")
    picture = Path(answer["pictures"][0])
    assert answer["page_url"].startswith("file:")
    assert base64.b64encode(picture.read_bytes()).decode("ascii") in page
    preview = json.loads(Path(answer["preview"]).read_text("utf-8"))
    for line in filter(None, map(publish_text, json.loads(preview["block_text"]))):
        assert line.replace("&", "&amp;") in page
    assert answer["receipt"][:8] in page
    assert picture.name == publish.picture_name(answer["receipt"], 1)
    assert preview["picture_hashes"] == [hashlib.sha256(picture.read_bytes()).hexdigest()]
    assert (world.run_dir / ".gitignore").read_text("utf-8") == "*\n"


def test_preview_page_escapes_the_text():
    html_text = publish._html([paragraph('<script>alert("x")</script>')], {})
    assert "<script>" not in html_text and "&lt;script&gt;" in html_text


def test_v1_block_is_replaced_and_v1_pictures_go_after_the_read_back(world):
    before = {"type": "doc", "version": 1, "content": [
        paragraph("Before"), paragraph(V1.BEGIN_LINE_NOTE), paragraph("old PRD"), paragraph(V1.END_LINE), paragraph("After")]}
    attachments = [{"id": "1", "filename": V1.PICTURE}, {"id": "2", "filename": V1.SECOND_PICTURE},
                   {"id": "3", "filename": V1.LOOKALIKE_PICTURE}, {"id": "4", "filename": "design.pdf"}]
    world.set_ticket(before, attachments)
    answer = world.preview()
    assert answer["action"] == "replaces the v1 block"
    world.clear_calls()
    done = world.publish(answer)
    assert done["replaced"] == "v1"
    assert sorted(done["deleted"]) == sorted([V1.PICTURE, V1.SECOND_PICTURE])
    verbs = world.verbs()
    assert verbs.index("description-put") < len(verbs) - 1 - verbs[::-1].index("issue-get") < verbs.index("attachment-delete")
    assert set(world.names()) == {V1.LOOKALIKE_PICTURE, "design.pdf", picture(answer)}
    content = world.ticket()["description"]["content"]
    assert content[0] == before["content"][0] and content[-1] == before["content"][-1]
    assert "old PRD" not in json.dumps(content)


def test_republish_replaces_the_pictures_and_adds_no_copy(world):
    world.set_ticket(doc("Context"))
    first = world.preview_and_publish()[0]
    world.prd.write_text(PRD.replace("A[start]", "A[begin]").replace("Total 5", "Total 6"), "utf-8")
    second, done = world.preview_and_publish()
    assert done["replaced"] == "afkv2"
    assert second["receipt"] != first["receipt"]
    assert world.names() == [picture(second)]
    assert done["deleted"] == [picture(first)]
    text = json.dumps(world.ticket()["description"])
    assert text.count(BEGIN) == 1
    assert "Total 6" in text and "Total 5" not in text


def test_rerun_after_success_writes_nothing(world):
    world.set_ticket(doc("Context"))
    answer, _ = world.preview_and_publish()
    assert len(world.lines()) == 1
    world.clear_calls()
    state = world.state_file.read_bytes()
    done = world.publish(answer)
    assert done["published"] is False and done["already_published"] is True
    assert world.writes() == [] and world.state_file.read_bytes() == state
    assert len(world.lines()) == 1

    again = world.preview()
    assert again["already_published"] is True and again["receipt"] == answer["receipt"]
    assert world.writes() == []


def test_rerun_with_a_renderer_that_varies_keeps_the_receipt(world):
    world.env["FAKE_MMDC_VARY"] = "1"
    answer, _ = world.preview_and_publish()
    world.clear_calls()
    again = world.preview()
    assert again["receipt"] == answer["receipt"] and again["already_published"] is True


def test_equal_text_with_another_picture_is_not_already_published(world):
    answer, _ = world.preview_and_publish()
    state = json.loads(world.state_file.read_text("utf-8"))
    for item in state["issues"][KEY]["description"]["content"]:
        for child in item.get("content") or []:
            if child.get("type") == "media":
                child["attrs"]["id"] = "someone-elses-media"
    world.state_file.write_text(json.dumps(state), "utf-8")
    assert world.preview()["already_published"] is False


def test_each_publish_appends_one_line(world):
    world.set_ticket(doc("Context"))
    first = world.preview_and_publish()[0]
    world.prd.write_text(PRD.replace("Total 5", "Total 6"), "utf-8")
    second = world.preview_and_publish()[0]
    lines = world.lines()
    assert [line.split()[1:] for line in lines] == [[KEY, first["receipt"][:8]], [KEY, second["receipt"][:8]]]
    assert all(re.fullmatch(r"\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ", line.split()[0]) for line in lines)


def test_index_row_reads_published_after_the_read_back(world):
    index = world.spec / "INDEX.md"
    index.write_text("# PROJ-1\n\n## Artifacts\n\n| Artifact | Where | State |\n|---|---|---|\n| PRD | PRD.md | draft |\n", "utf-8")
    world.env["FAKE_JIRA_CORRUPT"] = "text"
    answer = world.preview()
    world.publish(answer, expect=1)
    assert "| PRD | PRD.md | draft |" in index.read_text("utf-8")
    del world.env["FAKE_JIRA_CORRUPT"]
    world.preview_and_publish()
    assert re.search(r"\| PRD \| PRD\.md \| published to Jira \d{4}-\d\d-\d\d \|", index.read_text("utf-8"))


def test_stale_after_the_preview_uploads_nothing_and_asks_again(world):
    world.set_ticket(doc("Context"))
    answer = world.preview()
    world.edit_ticket("the PO edited")
    world.clear_calls()
    assert world.publish(answer, expect=1)["error"]["code"] == "stale"
    assert world.writes() == []
    again = world.preview()
    world.publish(again)
    assert "the PO edited" in json.dumps(world.ticket()["description"])
    assert world.block_text()


def test_stale_at_the_write_writes_no_block_and_the_rerun_adds_no_copy(world):
    world.set_ticket(doc("Context"))
    answer = world.preview()
    world.env["FAKE_JIRA_EDIT_ON_PUT"] = "edited at that moment"
    assert world.publish(answer, expect=1)["error"]["code"] == "stale"
    del world.env["FAKE_JIRA_EDIT_ON_PUT"]
    assert BEGIN not in json.dumps(world.ticket()["description"])
    assert len(world.names()) == 1
    world.clear_calls()
    again = world.preview()
    assert again["receipt"] == answer["receipt"]
    done = world.publish(again)
    assert "attachment-put" not in world.verbs()
    assert done["published"] is True and len(world.names()) == 1


@pytest.mark.parametrize("texts, word", [
    (["x", BEGIN, "y"], "without an end"),
    (["x", END, "y"], "without a begin"),
    ([BEGIN, "a", END, BEGIN, "b", END], "doubled"),
])
def test_bad_block_is_named_and_nothing_is_written(world, texts, word):
    world.set_ticket(doc(*texts))
    state = world.state_file.read_bytes()
    error = world.preview(expect=1)["error"]
    assert error["code"] == "bad-block" and word in error["reason"]
    assert world.writes() == [] and world.state_file.read_bytes() == state


def test_bad_block_from_the_port_is_named(world):
    answer = world.preview()
    world.env["FAKE_JIRA_FAIL"] = "description-put:bad-block"
    assert world.publish(answer, expect=1)["error"]["code"] == "bad-block"
    assert world.lines() == []


def test_a_marker_as_a_part_of_a_line_is_no_block(world):
    world.set_ticket(doc(f"see {BEGIN} in the notes"))
    assert world.preview()["action"].startswith("appends")


def test_wrong_receipt_is_refused_and_nothing_is_written(world):
    answer = world.preview()
    world.clear_calls()
    assert world.publish(answer, expect=1, receipt="0" * 64)["error"]["code"] == "bad-receipt"
    assert world.verbs() == []


def test_a_changed_picture_or_preview_is_refused(world):
    answer = world.preview()
    picture = Path(answer["pictures"][0])
    good = picture.read_bytes()
    picture.write_bytes(good + b"x")
    assert world.publish(answer, expect=1)["error"]["code"] == "bad-receipt"
    picture.write_bytes(good)
    preview_file = Path(answer["preview"])
    preview = json.loads(preview_file.read_text("utf-8"))
    preview["block_text"] = "other"
    preview_file.write_text(json.dumps(preview), "utf-8")
    assert world.publish(answer, expect=1)["error"]["code"] == "bad-receipt"
    assert world.verbs().count("attachment-put") == 0


# The receipt covers marks: block text is the port's canonical JSON (decision D-74).

CANONICAL_NODES = [
    {"type": "heading", "attrs": {"level": 2, "localId": "added-by-jira"}, "content": [{"type": "text", "text": "Ziel é"}]},
    {"content": [{"marks": [{"type": "link", "attrs": {"href": "https://a.example"}}], "type": "text", "text": "see"}],
     "attrs": {"localId": "added-by-jira"}, "type": "paragraph"},
    {"type": "mediaSingle", "attrs": {"layout": "center", "width": 640},
     "content": [{"type": "media", "attrs": {"type": "file", "id": "media-1", "collection": ""}}]},
    {"type": "codeBlock", "attrs": {"language": "python"}, "content": [{"type": "text", "text": "x"}]},
]
CANONICAL_TEXT = ('[{"attrs":{"level":2},"content":[{"text":"Ziel é","type":"text"}],"type":"heading"},'
                  '{"content":[{"marks":[{"attrs":{"href":"https://a.example"},"type":"link"}],"text":"see","type":"text"}],"type":"paragraph"},'
                  '{"attrs":{"language":"python"},"content":[{"text":"x","type":"text"}],"type":"codeBlock"}]')


def linked_prd(href="https://a.example"):
    return PRD.replace("Buyer only.", f"Buyer only, see [the rule]({href}).")


def test_the_fake_port_gives_the_canonical_block_text(monkeypatch):
    monkeypatch.syspath_prepend(str(FAKES))
    spec = importlib.util.spec_from_file_location("fake_jira_port", FAKES / "fake_jira_port.py")
    port = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(port)
    assert port.block_text(CANONICAL_NODES) == CANONICAL_TEXT
    assert port.block_text(CANONICAL_NODES[2:3]) == ""


def test_a_link_only_edit_changes_the_receipt(world):
    world.prd.write_text(linked_prd(), "utf-8")
    first = world.preview()
    world.prd.write_text(linked_prd("https://b.example"), "utf-8")
    assert world.preview()["receipt"] != first["receipt"]


def test_a_link_changed_after_the_preview_is_refused_and_not_written(world):
    world.prd.write_text(linked_prd(), "utf-8")
    answer = world.preview()
    block = world.run_dir / "block.md"
    block.write_text(block.read_text("utf-8").replace("https://a.example", "https://b.example"), "utf-8")
    assert world.publish(answer, expect=1)["error"]["code"] == "bad-receipt"
    assert "description-put" not in world.verbs() and world.ticket()["description"] is None


def test_the_port_refuses_a_link_the_receipt_does_not_cover(world):
    world.prd.write_text(linked_prd(), "utf-8")
    answer = world.preview()
    preview = json.loads(Path(answer["preview"]).read_text("utf-8"))

    def port(verb, payload):
        done = subprocess.run([sys.executable, str(world.plugin / "ports" / "tracker" / "cli.py"), verb], input=json.dumps(payload),
                              capture_output=True, text=True, encoding="utf-8", env={**os.environ, **world.env})
        return json.loads(done.stdout)

    def put(markdown):
        nodes = port("md-to-adf", {"markdown": markdown, "figures": {"0": [publish._figure_node("media-1")]}})["content"]
        return port("description-put", {"key": KEY, "adf": nodes, "expect_hash": preview["description_hash"],
                                        "receipt": answer["receipt"], "preview": answer["preview"]})

    block = (world.run_dir / "block.md").read_text("utf-8")
    assert put(block.replace("https://a.example", "https://b.example"))["error"]["code"] == "bad-receipt"
    assert put(block)["ok"] is True


def test_a_publish_with_a_picture_keeps_the_receipt_of_the_preview(world):
    answer, done = world.preview_and_publish()
    assert done["published"] is True and done["uploaded"] == [picture(answer)]
    preview = json.loads(Path(answer["preview"]).read_text("utf-8"))
    assert "media" not in preview["block_text"] and "preview-0" not in preview["block_text"]
    assert [node["content"][0]["attrs"]["id"] for node in world.block_nodes() if node["type"] == "mediaSingle"] == ["media-101"]


def test_an_unchanged_rerun_with_a_link_and_a_picture_writes_nothing(world):
    world.prd.write_text(linked_prd(), "utf-8")
    first, _ = world.preview_and_publish()
    world.clear_calls()
    again = world.preview()
    assert again["receipt"] == first["receipt"] and again["already_published"] is True
    assert world.publish(again)["already_published"] is True
    assert world.writes() == []


def test_attributes_jira_adds_on_read_still_read_as_published(world):
    world.prd.write_text(linked_prd(), "utf-8")
    first, _ = world.preview_and_publish()
    state = json.loads(world.state_file.read_text("utf-8"))
    for node in state["issues"][KEY]["description"]["content"]:
        node["attrs"] = {**(node.get("attrs") or {}), "localId": "added-by-jira", "width": 640}
    world.state_file.write_text(json.dumps(state), "utf-8")
    world.clear_calls()
    again = world.preview()
    assert again["receipt"] == first["receipt"] and again["already_published"] is True
    assert world.publish(again)["already_published"] is True and world.writes() == []


def test_an_edit_of_a_link_on_the_ticket_is_not_already_published(world):
    world.prd.write_text(linked_prd(), "utf-8")
    world.preview_and_publish()
    state_text = world.state_file.read_text("utf-8")
    assert "https://a.example" in state_text
    world.state_file.write_text(state_text.replace("https://a.example", "https://b.example"), "utf-8")
    assert world.preview()["already_published"] is False


def _adf_tracker(nodes):
    def tracker(verb, payload):
        if verb == "issue-get":
            return {"description_hash": "h", "block": None}
        return {"figure_token": "FIG{}END", "content": nodes, "block_text": json.dumps(nodes)}
    return tracker


def test_an_id_only_in_a_link_target_is_missing(tmp_path):
    prd = tmp_path / "PRD.md"
    prd.write_text("AC-001 The total.\n", "utf-8")
    nodes = [{"type": "paragraph", "content": [{"type": "text", "text": "The total.", "marks": [
        {"type": "link", "attrs": {"href": "https://a.example/AC-001"}}]}]}]
    with pytest.raises(publish.Refusal) as refused:
        publish.build_preview(KEY, prd, tmp_path / "run", tracker=_adf_tracker(nodes))
    assert refused.value.code == "missing-ids"


def test_an_id_on_a_later_line_of_a_code_block_is_present(world):
    world.prd.write_text(PRD + "\n```text\nfirst line\nAC-009\n```\n", "utf-8")
    assert world.preview()["ok"] is True


def test_the_preview_warns_when_jira_may_refuse_the_length(world):
    assert world.preview()["over_jira_limit"] is False
    world.prd.write_text(PRD + "\n" + "A long paragraph of plain words.\n\n" * 1100, "utf-8")
    assert world.preview()["over_jira_limit"] is True


def test_real_port_block_text_is_the_canonical_form():
    tree = PORT_TREE
    pytest.importorskip("markdown_it")
    code = ("import json, sys; sys.path.insert(0, sys.argv[1]); from tracker.jira import block_text; "
            "sys.stdout.buffer.write(block_text(json.load(sys.stdin)).encode('utf-8'))")
    done = subprocess.run([sys.executable, "-c", code, str(tree.parent)], input=json.dumps(CANONICAL_NODES).encode("utf-8"), capture_output=True)
    assert done.returncode == 0, done.stderr.decode("utf-8", "replace")
    assert done.stdout.decode("utf-8") == CANONICAL_TEXT


def test_bad_receipt_from_the_port_stops_the_publish(world):
    answer = world.preview()
    world.env["FAKE_JIRA_FAIL"] = "description-put:bad-receipt"
    assert world.publish(answer, expect=1)["error"]["code"] == "bad-receipt"
    assert BEGIN not in json.dumps(world.ticket()["description"] or {})
    assert world.lines() == []


@pytest.mark.parametrize("corrupt, field", [("text", "text"), ("media", "media ids")])
def test_read_back_mismatch_is_a_failed_publish_and_old_pictures_stay(world, corrupt, field):
    world.set_ticket(doc("Context"), [{"id": "1", "filename": V1.PICTURE}])
    answer = world.preview()
    world.env["FAKE_JIRA_CORRUPT"] = corrupt
    error = world.publish(answer, expect=1)["error"]
    assert error["code"] == "read-back-mismatch" and field in error["differs"]
    assert V1.PICTURE in world.names()
    assert "attachment-delete" not in world.verbs()
    assert world.lines() == []


def test_short_sections_around_the_block_stay_unchanged(world):
    before = {"type": "doc", "version": 1, "content": [
        paragraph("TBD"), paragraph(BEGIN), paragraph("old"), paragraph(END), paragraph("x")]}
    world.set_ticket(before)
    world.preview_and_publish()
    content = world.ticket()["description"]["content"]
    assert json.dumps(content[0]) == json.dumps(before["content"][0])
    assert json.dumps(content[-1]) == json.dumps(before["content"][-1])


def test_short_description_with_no_block_stays(world):
    before = doc("TBD")
    world.set_ticket(before)
    world.preview_and_publish()
    assert world.ticket()["description"]["content"][0] == before["content"][0]


def test_a_missing_id_refuses_before_any_write(world):
    world.env["FAKE_JIRA_DROP"] = "AC-002"
    error = world.preview(expect=1)["error"]
    assert error["code"] == "missing-ids" and error["missing"] == ["AC-002"]
    assert world.writes() == []


def test_an_id_lost_after_the_preview_refuses_before_the_write(world):
    answer = world.preview()
    world.env["FAKE_JIRA_DROP"] = "WE-01"
    error = world.publish(answer, expect=1)["error"]
    assert error["code"] == "missing-ids" and error["missing"] == ["WE-01"]
    assert "description-put" not in world.verbs()


def test_upload_failure_writes_no_block(world):
    world.set_ticket(doc("Context"))
    answer = world.preview()
    world.env["FAKE_JIRA_FAIL"] = "attachment-put:server-error"
    assert world.publish(answer, expect=1)["error"]["code"] == "server-error"
    assert "description-put" not in world.verbs()


def test_write_failure_after_uploads_is_safe_to_run_again(world):
    world.set_ticket(doc("Context"))
    answer = world.preview()
    world.env["FAKE_JIRA_FAIL"] = "description-put:server-error"
    world.publish(answer, expect=1)
    del world.env["FAKE_JIRA_FAIL"]
    done = world.publish(answer)
    assert done["published"] is True and done["uploaded"] == []
    assert len(world.names()) == 1


def test_a_lost_upload_record_leaves_no_copy(world):
    world.set_ticket(doc("Context"))
    answer = world.preview()
    world.env["FAKE_JIRA_FAIL"] = "description-put:server-error"
    world.publish(answer, expect=1)
    del world.env["FAKE_JIRA_FAIL"]
    (world.run_dir / "uploads.json").unlink()
    done = world.publish(answer)
    assert done["uploaded"] and done["deleted"]
    assert len(world.names()) == 1


def _block_media(world):
    state = json.loads(world.state_file.read_text("utf-8"))
    return [child["attrs"]["id"] for item in state["issues"][KEY]["description"]["content"]
            for child in item.get("content") or [] if child.get("type") == "media"]


def test_no_upload_record_does_not_count_as_published_and_the_picture_in_use_stays(world):
    first, _ = world.preview_and_publish()
    old_media = _block_media(world)
    world.prd.write_text(PRD.replace(DIAGRAM, DIAGRAM + "\n  B --> C[more]"), "utf-8")
    second = world.preview()
    assert second["receipt"] != first["receipt"]
    world.env["FAKE_JIRA_FAIL"] = "description-put:server-error"
    world.publish(second, expect=1)
    del world.env["FAKE_JIRA_FAIL"]
    (world.run_dir / "uploads.json").unlink()
    assert _block_media(world) == old_media and picture(first) in world.names()

    world.clear_calls()
    again = world.preview()
    assert again["receipt"] == second["receipt"] and again["already_published"] is False
    assert world.writes() == []
    done = world.publish(again)
    assert done["published"] is True and done["already_published"] is False
    assert _block_media(world) != old_media
    assert picture(first) in done["deleted"] and world.names() == [picture(second)]


def test_a_failed_delete_is_reported_and_the_next_run_removes_it(world):
    world.set_ticket(doc("Context"), [{"id": "1", "filename": V1.PICTURE}])
    answer = world.preview()
    world.env["FAKE_JIRA_FAIL"] = "attachment-delete:server-error"
    done = world.publish(answer)
    assert done["published"] is True and done["not_deleted"][0]["filename"] == V1.PICTURE
    assert len(world.lines()) == 1
    del world.env["FAKE_JIRA_FAIL"]
    again = world.publish(answer)
    assert again["already_published"] is True and again["deleted"] == [V1.PICTURE]
    assert len(world.lines()) == 1


def test_a_prd_with_no_diagram_publishes_with_no_picture(world):
    world.prd.write_text(PRD.replace(f"```mermaid\n{DIAGRAM}\n```\n", ""), "utf-8")
    answer, done = world.preview_and_publish()
    assert answer["pictures"] == [] and done["published"] is True and world.names() == []
    world.clear_calls()
    assert world.publish(answer)["already_published"] is True


def test_2_equal_diagrams_get_2_pictures(world):
    world.prd.write_text(PRD.replace("Total 5", f"```mermaid\n{DIAGRAM}\n```\n\nTotal 5"), "utf-8")
    answer, _ = world.preview_and_publish()
    assert len(answer["pictures"]) == 2 and len(world.names()) == 2


def test_a_render_failure_is_named(world):
    world.env["FAKE_MMDC_FAIL"] = "1"
    error = world.preview(expect=1)["error"]
    assert error["code"] == "render-failed" and "refused" in error["reason"]
    assert world.writes() == []


def with_renderer_config(tmp_path, monkeypatch):
    config = tmp_path / "local" / "afkv2" / "puppeteer-config.json"
    config.parent.mkdir(parents=True)
    config.write_text("{}", "utf-8")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    return config


def refusal_with_no_download(tmp_path, monkeypatch):
    calls = []
    monkeypatch.setattr(publish.subprocess, "run", lambda command, **kwargs: calls.append(command))
    with pytest.raises(publish.Refusal) as refused:
        publish.render_mermaid("x", tmp_path / "out.png", tmp_path)
    assert refused.value.code == "no-renderer" and "run /afkv2:setup" in refused.value.reason
    assert refused.value.extra == {"setup": "/afkv2:setup"}
    assert calls == [] and not (tmp_path / "diagram.mmd").exists()
    return refused.value.reason


def test_no_mmdc_refuses_and_downloads_nothing(tmp_path, monkeypatch):
    with_renderer_config(tmp_path, monkeypatch)
    monkeypatch.setattr(publish.shutil, "which", lambda name: name if name == "npx" else None)
    assert "`mmdc` is not on the path" in refusal_with_no_download(tmp_path, monkeypatch)


def test_no_config_file_refuses_and_downloads_nothing(tmp_path, monkeypatch):
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.setattr(publish.shutil, "which", lambda name: name)
    assert "puppeteer-config.json is missing" in refusal_with_no_download(tmp_path, monkeypatch)


def test_no_local_app_data_folder_refuses(tmp_path, monkeypatch):
    monkeypatch.delenv("LOCALAPPDATA", raising=False)
    monkeypatch.setattr(publish.shutil, "which", lambda name: name)
    assert "puppeteer-config.json is missing" in refusal_with_no_download(tmp_path, monkeypatch)


def test_mmdc_gets_the_config_file(tmp_path, monkeypatch):
    config = with_renderer_config(tmp_path, monkeypatch)
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command)
        return subprocess.CompletedProcess(command, 0, "", "")

    monkeypatch.setattr(publish.shutil, "which", lambda name: name)
    monkeypatch.setattr(publish.subprocess, "run", fake_run)
    publish.render_mermaid("x", tmp_path / "out.png", tmp_path)
    assert calls[0][:3] == ["mmdc", "-p", str(config)]


def test_a_preview_with_no_mmdc_writes_nothing(world, tmp_path):
    empty = tmp_path / "no-programs"
    empty.mkdir()
    world.env["PATH"] = str(empty)
    error = world.preview(expect=1)["error"]
    assert (error["code"], error["setup"]) == ("no-renderer", "/afkv2:setup")
    assert world.writes() == []


def test_a_preview_with_no_config_file_writes_nothing(world):
    world.renderer_config.unlink()
    error = world.preview(expect=1)["error"]
    assert (error["code"], error["setup"]) == ("no-renderer", "/afkv2:setup")
    assert world.writes() == []


def test_the_skill_states_no_download_at_publish():
    text = SKILL_MD.read_text("utf-8")
    assert "npx" not in text and "no-renderer" in text and "npx" not in Path(publish.__file__).read_text("utf-8")


def test_a_failed_mmdc_does_not_fall_back_to_a_download(tmp_path, monkeypatch):
    calls = []

    def fake_run(command, **kwargs):
        calls.append(command[0])
        return subprocess.CompletedProcess(command, 1, "", "syntax error in the diagram")

    with_renderer_config(tmp_path, monkeypatch)
    monkeypatch.setattr(publish.shutil, "which", lambda name: name)
    monkeypatch.setattr(publish.subprocess, "run", fake_run)
    with pytest.raises(publish.Refusal) as refused:
        publish.render_mermaid("x", tmp_path / "out.png", tmp_path)
    assert calls == ["mmdc"] and "syntax error" in refused.value.reason


def test_a_tracker_with_no_publish_path_publishes_nothing(tmp_path):
    world = World(tmp_path, {"spec_folder": "specs", "tracker": {"kind": "gitlab-issues"}})
    assert world.preview(expect=1)["error"]["code"] == "no-publish"
    assert world.verbs() == []


# --- GitHub issues: the real port in-process, gh mocked ---


class GitHubIssue:
    """The real tracker port with `gh issue view` and `gh issue edit` over one body in memory."""

    def __init__(self, monkeypatch, body=""):
        sys.path.insert(0, str(PORT_TREE.parent))
        from tracker import cli, envelope, settings, shell
        self.cli, self.envelope, self.shell = cli, envelope, shell
        self.body, self.edits, self.verbs = body, [], []
        monkeypatch.setattr(settings, "read_config", lambda: {"tracker": {"kind": "github-issues", "repo": "o/r"}})
        monkeypatch.setattr(shell, "run_tool", self._gh)

    def _gh(self, tool, args, *, stdin_text=None, timeout=None):
        assert tool == "gh", f"no fake for {tool}"
        if args[:2] == ["issue", "view"]:
            return self.shell.Done(0, json.dumps({"number": 7, "body": self.body, "comments": []}), "")
        if args[:3] == ["api", "--paginate", "--slurp"]:
            return self.shell.Done(0, json.dumps([[]]), "")
        if args[:2] == ["api", "user"]:
            return self.shell.Done(0, json.dumps({"login": "me"}), "")
        if args[:2] == ["issue", "edit"]:
            self.body = stdin_text
            self.edits.append(list(args))
            return self.shell.Done(0, "", "")
        return self.shell.Done(1, "", f"no fake for gh {' '.join(args)}")

    def __call__(self, verb, payload):
        self.verbs.append(verb)
        try:
            return self.cli.VERBS[verb](payload)
        except self.envelope.Refusal as refusal:
            raise publish.Refusal(refusal.code, refusal.reason) from None


@pytest.fixture
def github(world, monkeypatch):
    return GitHubIssue(monkeypatch, "Text of the human.")


def gh_preview(world, issue):
    return publish.build_preview("7", world.prd, world.run_dir, tracker=issue, kind=publish.GITHUB)


def gh_publish(world, issue, answer):
    return publish_after_yes_now(answer["preview"], answer["receipt"], world.published, issue)


GH_START = "<!-- afkv2:prd:start -->"
GH_END = "<!-- afkv2:prd:end -->"


def publish_after_yes_now(preview, receipt, log, issue):
    return publish.publish_after_yes(preview, receipt, log, tracker=issue, now=datetime(2026, 11, 11, tzinfo=timezone.utc))


def test_github_publish_puts_the_prd_as_markdown_and_keeps_the_body(world, github):
    answer = gh_preview(world, github)
    assert github.edits == [] and answer["pictures"] == [] and answer["already_published"] is False
    assert answer["action"] == "appends the block at the end of the issue body"
    done = gh_publish(world, github, answer)
    assert done["published"] is True and done["uploaded"] == [] and done["deleted"] == []
    lines = github.body.splitlines()
    assert lines[:3] == ["Text of the human.", "", GH_START] and lines[3].startswith("# PRD")
    assert lines[-1] == GH_END and f"```mermaid\n{DIAGRAM}\n```" in github.body
    assert "attachment-put" not in github.verbs and "md-to-adf" not in github.verbs
    assert len(world.lines()) == 1


def test_github_preview_page_shows_the_exact_markdown(world, github):
    page = Path(gh_preview(world, github)["page"]).read_text("utf-8")
    assert "```mermaid" in page and "AC-001 The basket shows the total." in page


def test_github_rerun_after_success_writes_nothing(world, github):
    gh_publish(world, github, gh_preview(world, github))
    again = gh_preview(world, github)
    assert again["already_published"] is True and again["action"] == "replaces the afkv2 block"
    done = gh_publish(world, github, again)
    assert done["already_published"] is True and len(github.edits) == 1 and len(world.lines()) == 1


def test_github_republish_replaces_only_the_block(world, github):
    gh_publish(world, github, gh_preview(world, github))
    github.body += "\n\nA later comment of the human."
    world.prd.write_text(PRD.replace("An empty basket shows zero.", "An empty basket shows 0."), "utf-8")
    gh_publish(world, github, gh_preview(world, github))
    starts = [line for line in github.body.splitlines() if line == GH_START]
    assert len(starts) == 1 and "shows 0." in github.body
    assert github.body.startswith("Text of the human.") and github.body.endswith("A later comment of the human.")


def test_github_body_changed_after_the_preview_is_stale(world, github):
    answer = gh_preview(world, github)
    github.body += " edited"
    with pytest.raises(publish.Refusal) as refused:
        gh_publish(world, github, answer)
    assert refused.value.code == "stale" and github.edits == []


def test_github_bad_block_is_refused_at_the_preview(world, github):
    github.body = "<!-- afkv2:prd:start -->\nno end"
    with pytest.raises(publish.Refusal) as refused:
        gh_preview(world, github)
    assert refused.value.code == "bad-block" and github.edits == []


def test_github_wrong_receipt_is_refused(world, github):
    answer = gh_preview(world, github)
    with pytest.raises(publish.Refusal) as refused:
        publish_after_yes_now(answer["preview"], "0" * 64, world.published, github)
    assert refused.value.code == "bad-receipt" and github.edits == []


def test_github_changed_block_file_is_refused_by_the_port(world, github):
    answer = gh_preview(world, github)
    (world.run_dir / "block.md").write_text(PRD + "\nadded after the yes\n", "utf-8")
    with pytest.raises(publish.Refusal) as refused:
        gh_publish(world, github, answer)
    assert refused.value.code == "bad-receipt" and github.edits == []


def test_github_missing_id_is_refused(world, github, monkeypatch):
    real = github.cli.VERBS["block-text"]
    monkeypatch.setitem(github.cli.VERBS, "block-text",
                        lambda payload: {**real(payload), "block_text": real(payload)["block_text"].replace("AC-002", "")})
    with pytest.raises(publish.Refusal) as refused:
        gh_preview(world, github)
    assert refused.value.code == "missing-ids"


def test_github_read_back_mismatch_is_a_failed_publish(world, github, monkeypatch):
    answer = gh_preview(world, github)
    real_gh = github._gh

    def corrupting(tool, args, **kwargs):
        done = real_gh(tool, args, **kwargs)
        if args[:2] == ["issue", "edit"]:
            github.body = github.body.replace("shows zero", "shows nothing")
        return done
    monkeypatch.setattr(github.shell, "run_tool", corrupting)
    with pytest.raises(publish.Refusal) as refused:
        gh_publish(world, github, answer)
    assert refused.value.code == "read-back-mismatch" and world.lines() == []


def test_github_index_row_names_github(world, github):
    index = world.spec / "INDEX.md"
    index.write_text("# PROJ-1\n\n## Artifacts\n\n| Artifact | Where | State |\n|---|---|---|\n| PRD | PRD.md | draft |\n", "utf-8")
    gh_publish(world, github, gh_preview(world, github))
    assert "| PRD | PRD.md | published to GitHub 2026-11-11 |" in index.read_text("utf-8")


def test_github_warns_over_the_body_limit(world, github):
    world.prd.write_text(PRD + "\n" + "A long paragraph of plain words.\n\n" * 2200, "utf-8")
    assert gh_preview(world, github)["over_github_limit"] is True


def test_a_crlf_prd_gives_the_same_receipt(world):
    first = world.preview()["receipt"]
    world.prd.write_bytes(PRD.replace("\n", "\r\n").encode("utf-8"))
    assert world.preview()["receipt"] == first


# --- the real port against a local stand-in for Jira ---


PORT_TREE = PLUGIN / "ports" / "tracker"


class _LocalJira(BaseHTTPRequestHandler):
    issue = {"description": None}
    attachments = {}
    counter = [0]

    def log_message(self, *args):
        pass

    def _send(self, code, body=None, headers=()):
        self.send_response(code)
        for name, value in headers:
            self.send_header(name, value)
        data = b"" if body is None else json.dumps(body).encode("utf-8")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        path = self.path.split("?")[0]
        if path.endswith("/comment"):
            return self._send(200, {"startAt": 0, "maxResults": 100, "total": 0, "comments": []})
        if path.endswith("/myself"):
            return self._send(200, {"accountId": "me"})
        if path.startswith("/rest/api/3/issue/"):
            fields = {"description": self.issue["description"],
                      "attachment": [{"id": key, "filename": name} for key, name in self.attachments.items()]}
            return self._send(200, {"key": KEY, "id": "1", "fields": fields})
        number = path.rsplit("/", 1)[1]
        if "/attachment/content/" in path:
            location = f"http://127.0.0.1/file/{'0' * 32}{int(number):04d}/binary"
            location = location.replace("0" * 36, "00000000-0000-0000-0000-" + f"{int(number):012d}")
            return self._send(303, None, [("Location", location)])
        if number in self.attachments:
            return self._send(200, {"id": number, "filename": self.attachments[number]})
        return self._send(404, {})

    def do_PUT(self):
        body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
        type(self).issue = {"description": body["fields"]["description"]}
        self._send(204)

    def do_POST(self):
        data = self.rfile.read(int(self.headers["Content-Length"]))
        name = re.search(rb'filename="([^"]+)"', data).group(1).decode()
        self.counter[0] += 1
        key = str(self.counter[0])
        self.attachments[key] = name
        self._send(200, [{"id": key, "filename": name}])

    def do_DELETE(self):
        self.attachments.pop(self.path.rsplit("/", 1)[1], None)
        self._send(204)


@pytest.fixture
def real_port_world(tmp_path):
    tree = PORT_TREE
    pytest.importorskip("markdown_it")
    world = World(tmp_path)
    target = world.plugin / "ports" / "tracker"
    shutil.rmtree(target)
    shutil.copytree(tree, target, ignore=shutil.ignore_patterns("__pycache__"))
    _LocalJira.issue = {"description": doc("Context from PO", "TBD")}
    _LocalJira.attachments = {}
    _LocalJira.counter[0] = 0
    server = ThreadingHTTPServer(("127.0.0.1", 0), _LocalJira)
    threading.Thread(target=server.serve_forever, daemon=True).start()
    world.env.update(JIRA_BASE_URL=f"http://127.0.0.1:{server.server_address[1]}", JIRA_EMAIL="test@example.invalid",
                     JIRA_API_TOKEN="not-a-token", NO_PROXY="127.0.0.1", no_proxy="127.0.0.1")
    yield world
    server.shutdown()
    server.server_close()


def test_real_port_runs_the_same_sequence(real_port_world):
    world = real_port_world
    before = json.loads(json.dumps(_LocalJira.issue["description"]["content"]))
    first, done = world.preview_and_publish()
    assert done["published"] is True and done["replaced"] is None
    content = _LocalJira.issue["description"]["content"]
    assert content[:2] == before
    assert list(_LocalJira.attachments.values()) == [picture(first)]

    again = world.publish(first)
    assert again["already_published"] is True and len(_LocalJira.attachments) == 1

    world.prd.write_text(PRD.replace("A[start]", "A[begin]").replace("Total 5", "Total 6"), "utf-8")
    second, redone = world.preview_and_publish()
    assert redone["replaced"] == "afkv2"
    assert list(_LocalJira.attachments.values()) == [picture(second)]
    assert _LocalJira.issue["description"]["content"][:2] == before
    assert json.dumps(_LocalJira.issue).count(BEGIN) == 1

    world.prd.write_text(PRD.replace("Total 5", "Total 7"), "utf-8")
    fresh = world.preview()
    _LocalJira.issue["description"]["content"].append(paragraph("edited"))
    assert world.publish(fresh, expect=1)["error"]["code"] == "stale"


def test_real_port_a_link_only_edit_changes_the_receipt(real_port_world):
    world = real_port_world
    world.prd.write_text(linked_prd(), "utf-8")
    first, done = world.preview_and_publish()
    assert done["published"] is True
    world.clear_calls()
    assert world.publish(first)["already_published"] is True and world.writes() == []
    world.prd.write_text(linked_prd("https://b.example"), "utf-8")
    assert world.preview()["receipt"] != first["receipt"]


def test_real_port_replaces_a_v1_block(real_port_world):
    world = real_port_world
    outside = [paragraph("Before"), paragraph("After")]
    _LocalJira.issue = {"description": {"type": "doc", "version": 1, "content": [
        outside[0], paragraph(V1.BEGIN_LINE), paragraph("old PRD"), paragraph(V1.END_LINE), outside[1]]}}
    _LocalJira.attachments = {"900": V1.PICTURE, "901": "design.pdf"}
    _LocalJira.counter[0] = 901
    answer = world.preview()
    assert answer["action"] == "replaces the v1 block"
    done = world.publish(answer)
    assert done["replaced"] == "v1" and done["deleted"] == [V1.PICTURE]
    content = _LocalJira.issue["description"]["content"]
    assert content[0] == outside[0] and content[-1] == outside[1]
    assert sorted(_LocalJira.attachments.values()) == sorted(["design.pdf", picture(answer)])


def test_crlf_in_the_index_format_file_changes_nothing(tmp_path, monkeypatch):
    template = prd_files._template("PROJ-1")
    copy = tmp_path / prd_files.FORMAT_FILE.name
    copy.write_bytes(prd_files.FORMAT_FILE.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    monkeypatch.setattr(prd_files, "FORMAT_FILE", copy)
    assert prd_files._template("PROJ-1") == template


# --- the ticket description standard: the whole description, live nodes kept ---

SITE = "https://jira.example"


def _media_single(media):
    return {"type": "mediaSingle", "attrs": {"layout": "center"},
            "content": [{"type": "media", "attrs": {"type": "file", "id": media, "collection": "c"}}]}


def _owner_description():
    """A groomed description: owner text, a screenshot, a table, a card link, a picture group, an old v1 block."""
    return {"type": "doc", "version": 1, "content": [
        paragraph("At a glance: the basket shows the total."),
        {"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "1. Business case"}]},
        paragraph("Buyers leave when they cannot see the total."),
        _media_single("owner-media-1"),
        {"type": "table", "attrs": {"layout": "default"}, "content": [{"type": "tableRow", "content": [
            {"type": "tableCell", "attrs": {"colwidth": [120]}, "content": [paragraph("Item")]}]}]},
        {"type": "paragraph", "content": [{"type": "inlineCard", "attrs": {"url": "https://x.example/card"}}]},
        {"type": "mediaGroup", "content": [{"type": "media", "attrs": {"type": "file", "id": "owner-media-2",
                                                                       "collection": "c"}}]},
        paragraph(V1.BEGIN_LINE), paragraph("old PRD"), paragraph(V1.END_LINE)]}


TICKET = f"""{{{{keep 0-6}}}}

## 4. Acceptance criteria

The basket shows 5 for 1 item of 5. See PROJ-12 for the price list.

## 5. Worked examples

```mermaid
{DIAGRAM}
```

## 9. Meetings

Each meeting is a comment (Meeting A, 2026-11-16).
"""


def _ticket_world(world, text=TICKET):
    world.set_ticket(_owner_description(), [{"id": "1", "filename": V1.PICTURE}, {"id": "2", "filename": "screen.png"}])
    world.ticket_file = world.spec / "TICKET.md"
    world.ticket_file.write_text(text, "utf-8")
    return world


def _outline(world, expect=0):
    return world.run("outline", expect=expect, ticket_key=KEY, run_dir=world.run_dir)


def _ticket_preview(world, expect=0):
    return world.run("preview-ticket", expect=expect, ticket_key=KEY, prd=world.prd, ticket_file=world.ticket_file,
                     run_dir=world.run_dir)


def _linked(nodes):
    found = []
    for node in nodes:
        for mark in node.get("marks") or []:
            if mark.get("type") == "link":
                found.append((node.get("text"), mark["attrs"]["href"]))
        found.extend(_linked(node.get("content") or []))
    return found


def expect(actual, expected, about):
    """One assertion whose failure names the input, the expected value and the actual value."""
    assert actual == expected, f"{about}: expected {expected!r}, got {actual!r}"


KEPT_TYPES = ["paragraph", "heading", "paragraph", "mediaSingle", "table", "paragraph", "mediaGroup"]
CARD = {"type": "inlineCard", "attrs": {"url": "https://x.example/card"}}


def test_whole_publish_keeps_owner_nodes_exact_and_drops_the_old_block(world):
    """The high-level proof: outline, preview, publish, read back, through the skill's own commands."""
    _ticket_world(world)
    outline = json.loads(Path(_outline(world)["outline"]).read_text("utf-8"))
    expect([node["in_block"] for node in outline["nodes"]], [False] * 7 + [True] * 3, "outline in_block per node")
    answer = _ticket_preview(world)
    expect(world.writes(), [], "ticket writes of the preview")
    expect(answer["action"], "replaces the whole description", "preview action")
    expect(answer["dropped"], [], "preview dropped nodes for {{keep 0-6}}")
    expect(answer["over_jira_limit"], False, f"over_jira_limit at {answer['text_length']} characters")

    done = world.publish(answer)
    expect((done["published"], done["replaced"]), (True, "v1"), "publish answer (published, replaced)")
    content = world.ticket()["description"]["content"]
    expect([node["type"] for node in content[:7]], KEPT_TYPES, "types of the 7 kept owner nodes")
    expect(content[3]["content"][0]["attrs"]["id"], "owner-media-1", "media id of the kept screenshot")
    expect(content[4]["content"][0]["content"][0]["attrs"], {"colwidth": [120]}, "attrs of the kept table cell")
    expect(content[5]["content"][0], CARD, "the kept card link")
    expect(content[6]["content"][0]["attrs"]["id"], "owner-media-2", "media id of the kept picture group")
    lines = [publish_text(node) for node in content]
    for gone in ("old PRD", V1.BEGIN_LINE_NOTE, V1.BEGIN_LINE, V1.END_LINE, BEGIN, END):
        expect(gone in lines, False, f"line {gone!r} in the published description")
    expect(("PROJ-12", "https://jira.example/browse/PROJ-12") in _linked(content), True,
           f"PROJ-12 link mark among {_linked(content)}")
    names = sorted(world.names())
    expect(names[1], "screen.png", "the owner's attachment")
    expect(bool(re.fullmatch(r"afkv2-fig-[0-9a-f]{8}-1\.png", names[0])), True, f"new picture name {names[0]!r}")
    expect(done["deleted"], [V1.PICTURE], "pictures deleted after the read-back")

    world.clear_calls()
    again = world.publish(answer)
    expect((again["already_published"], world.writes()), (True, []), "a second publish of the same preview")


def test_a_bare_ticket_key_becomes_a_link_mark_and_other_text_stays():
    nodes = [paragraph("Waits for PROJ-12 and AC-001."), {"type": "codeBlock", "content": [
        {"type": "text", "text": "PROJ-13"}]}]
    linked = publish.link_ticket_keys(nodes, ["PROJ"], SITE)
    assert [child.get("text") for child in linked[0]["content"]] == ["Waits for ", "PROJ-12", " and AC-001."]
    assert _linked(linked) == [("PROJ-12", f"{SITE}/browse/PROJ-12")]
    assert linked[1] == nodes[1]


def test_a_key_already_in_a_link_keeps_its_link():
    nodes = [{"type": "paragraph", "content": [{"type": "text", "text": "PROJ-12", "marks": [
        {"type": "link", "attrs": {"href": "https://other.example"}}]}]}]
    assert publish.link_ticket_keys(nodes, ["PROJ"], SITE) == nodes


def test_wiki_link_text_is_refused(world):
    _ticket_world(world, TICKET.replace("See PROJ-12", f"See [PROJ-12|{SITE}/browse/PROJ-12]"))
    _outline(world)
    assert _ticket_preview(world, expect=1)["error"]["code"] == "wiki-link"


@pytest.mark.parametrize("heading", ["Update 2026-11-24", "Scope update", "Meeting summary", "3. Update",
                                     "Notes of 2026-11-17", "History", "Changelog"])
def test_a_dated_or_ledger_section_is_refused(world, heading):
    _ticket_world(world, TICKET + f"\n## {heading}\n\nWe moved the date.\n")
    _outline(world)
    assert _ticket_preview(world, expect=1)["error"]["code"] == "dated-section"


def test_meetings_pointer_and_an_inline_source_pass():
    nodes = [{"type": "heading", "attrs": {"level": 1}, "content": [{"type": "text", "text": "9. Meetings"}]},
             paragraph("Match and post are the minimum (Meeting A, 2026-11-16)."),
             {"type": "heading", "attrs": {"level": 2}, "content": [{"type": "text", "text": "3.6 Results log"}]}]
    publish.check_no_dated_sections(nodes)


def test_the_size_limit_counts_visible_text_of_the_whole_description():
    assert publish.over_jira_limit([paragraph("a" * publish.JIRA_TEXT_LIMIT)]) is False
    assert publish.over_jira_limit([paragraph("a" * (publish.JIRA_TEXT_LIMIT + 1))]) is True
    marked = {"type": "text", "text": "word ", "marks": [{"type": "strong"}, {"type": "link", "attrs": {
        "href": "https://a.example/" + "x" * 200}}]}
    heavy = [{"type": "paragraph", "content": [marked] * 40}] * 50
    assert len(json.dumps(heavy)) > 3 * publish.JIRA_TEXT_LIMIT
    assert publish.over_jira_limit(heavy) is False


def test_the_preview_warns_when_the_whole_description_is_too_long(world):
    _ticket_world(world, TICKET + "\n" + "A long paragraph of plain words.\n\n" * 1000)
    _outline(world)
    assert _ticket_preview(world)["over_jira_limit"] is True


def test_a_dropped_media_node_is_refused(world):
    _ticket_world(world, TICKET.replace("{{keep 0-6}}", "{{keep 0-2}}\n\n{{keep 4-5}}"))
    _outline(world)
    refused = _ticket_preview(world, expect=1)["error"]
    assert refused["code"] == "drops-media" and refused["nodes"] == [3, 6]


def test_a_dropped_afkv2_picture_is_not_the_owners(world):
    """A picture an earlier publish uploaded (its media id in uploads.json, any receipt) may be dropped and redrawn."""
    _ticket_world(world, TICKET.replace("{{keep 0-6}}", "{{keep 0-2}}\n\n{{keep 4-5}}"))
    _outline(world)
    world.run_dir.mkdir(parents=True, exist_ok=True)
    (world.run_dir / "uploads.json").write_text(json.dumps({"receipt": "0" * 64, "pictures": {
        "afkv2-fig-00000000-1.png": {"attachment_id": "9", "media_id": "owner-media-1"}}}), "utf-8")
    refused = _ticket_preview(world, expect=1)["error"]
    assert refused["code"] == "drops-media" and refused["nodes"] == [6]


def test_a_dropped_picture_named_as_afkv2_on_the_ticket_is_not_the_owners(world):
    """With no upload log in the run folder, as for a meeting run, the ticket's afkv2 picture names decide."""
    _ticket_world(world, TICKET.replace("{{keep 0-6}}", "{{keep 0-2}}\n\n{{keep 4-5}}"))
    world.set_ticket(_owner_description(), [{"id": "2", "filename": "screen.png", "media_id": "owner-media-2"},
                                            {"id": "9", "filename": "afkv2-fig-00000000-1.png", "media_id": "owner-media-1"}])
    _outline(world)
    refused = _ticket_preview(world, expect=1)["error"]
    assert refused["code"] == "drops-media" and refused["nodes"] == [6]


def test_a_kept_afkv2_picture_keeps_its_attachment(world):
    """A `{{keep}}` of an earlier afkv2 picture: the publish must not delete the file the description still shows."""
    _ticket_world(world)
    world.set_ticket(_owner_description(), [{"id": "1", "filename": V1.PICTURE},
                                            {"id": "9", "filename": "afkv2-fig-00000000-1.png", "media_id": "owner-media-1"}])
    _outline(world)
    done = world.publish(_ticket_preview(world))
    expect(done["published"], True, "publish answer")
    names = world.names()
    kept = "afkv2-fig-00000000-1.png"
    expect(sum(name == kept for name in names), 1, f"kept picture among attachments {names}")
    expect(names.count(V1.PICTURE), 0, f"unused v1 picture among attachments {names}")


def test_a_dropped_picture_with_an_afkv2_alt_is_not_the_owners():
    node = {"type": "mediaSingle", "content": [{"type": "media", "attrs": {
        "type": "file", "id": "m-1", "collection": "", "alt": "afkv2-fig-0123abcd-2.png"}}]}
    assert publish._afkv2_picture(node, set()) is True
    assert publish._afkv2_picture(_media_single("m-1"), set()) is False
    assert publish._afkv2_picture(_media_single("m-1"), {"m-1"}) is True


def test_dropped_text_is_named_in_the_preview(world):
    _ticket_world(world, TICKET.replace("{{keep 0-6}}", "{{keep 1-6}}"))
    _outline(world)
    dropped = _ticket_preview(world)["dropped"]
    assert [(item["index"], item["text"]) for item in dropped] == [(0, "At a glance: the basket shows the total.")]


def test_a_node_of_the_old_block_cannot_be_kept(world):
    _ticket_world(world, TICKET.replace("{{keep 0-6}}", "{{keep 0-8}}"))
    _outline(world)
    assert _ticket_preview(world, expect=1)["error"]["code"] == "keeps-block"


def test_a_description_changed_after_the_outline_is_stale(world):
    _ticket_world(world)
    _outline(world)
    world.edit_ticket("an owner edit")
    assert _ticket_preview(world, expect=1)["error"]["code"] == "stale"


def test_a_preview_without_an_outline_is_refused(world):
    _ticket_world(world)
    assert _ticket_preview(world, expect=1)["error"]["code"] == "no-outline"


def test_a_keep_line_past_the_last_node_is_refused(world):
    _ticket_world(world, TICKET.replace("{{keep 0-6}}", "{{keep 0-6}}\n\n{{keep 40}}"))
    _outline(world)
    assert _ticket_preview(world, expect=1)["error"]["code"] == "bad-ticket"


def test_real_port_whole_publish_keeps_owner_nodes(real_port_world):
    world = _ticket_world(real_port_world)
    _LocalJira.issue = {"description": _owner_description()}
    _LocalJira.attachments = {"900": V1.PICTURE, "901": "screen.png"}
    _LocalJira.counter[0] = 901
    _outline(world)
    answer = _ticket_preview(world)
    done = world.publish(answer)
    expect((done["published"], done["replaced"], done["deleted"]), (True, "v1", [V1.PICTURE]),
           "real port publish (published, replaced, deleted)")
    content = _LocalJira.issue["description"]["content"]
    expect([node["type"] for node in content[:7]], KEPT_TYPES, "types of the 7 kept owner nodes")
    expect(content[3]["content"][0]["attrs"]["id"], "owner-media-1", "media id of the kept screenshot")
    expect(content[6]["content"][0]["attrs"]["id"], "owner-media-2", "media id of the kept picture group")
    expect(content[5]["content"][0], CARD, "the kept card link")
    lines = [publish_text(node) for node in content]
    expect(("old PRD" in lines, V1.END_LINE in lines), (False, False), "old block lines in the description")
    links = [href for text, href in _linked(content) if text == "PROJ-12"]
    expect([bool(re.fullmatch(r"http://127\.0\.0\.1:\d+/browse/PROJ-12", href)) for href in links], [True],
           f"PROJ-12 link targets {links}")
    expect(world.publish(answer)["already_published"], True, "a second publish of the same preview")


# --- the preview on a page: 1 card with the exact text, 1 sign-off card for the yes ---


def _built_round(world, answer):
    """Build the preview's round input into a page document with the page writer, as the skill's step 8 does."""
    doc = world.root / "pages" / "use-lavish-s-20260101-000000.json"
    doc.parent.mkdir()
    run = subprocess.run([sys.executable, str(SKILLS / "use-lavish" / "scripts" / "round_document.py"), "build",
                          "--doc", str(doc), "--session", "s-20260101-000000", "--ticket", KEY,
                          "--round-input", answer["round_input"], "--private"],
                         cwd=world.repo, capture_output=True, text=True, encoding="utf-8", timeout=120,
                         env={**os.environ, **world.env})
    assert run.returncode == 0, f"build: exit {run.returncode}\n{run.stdout}\n{run.stderr}"
    return json.loads(doc.read_text("utf-8"))


def _items(page):
    return {item["id"]: item for rnd in page["rounds"] for item in rnd["items"]}


def test_the_jira_preview_round_shows_the_exact_text_and_asks_for_a_sign(world):
    _ticket_world(world)
    _outline(world)
    answer = _ticket_preview(world)
    items = _items(_built_round(world, answer))
    expect(sorted(items), ["i-preview", "i-publish"], "cards of the preview round")
    expect(items["i-publish"]["kind"], "signoff", "kind of the publish card")
    shown = items["i-preview"]["body"]["html"]
    for words in ("The basket shows 5 for 1 item of 5.", "Buyers leave when they cannot see the total.",
                  "replaces the whole description", answer["receipt"][:8], "data:image/png;base64,"):
        expect(words in shown, True, f"{words!r} in the preview card")
    page = Path(answer["page"]).read_text("utf-8")
    expect(shown.split('<div class="ticket-preview">', 1)[1].removesuffix("</div>") in page, True,
           "the card holds the same text as the preview file")


def test_the_github_preview_round_shows_the_markdown(world, github):
    answer = gh_preview(world, github)
    items = _items(_built_round(world, answer))
    expect("AC-001 The basket shows the total." in items["i-preview"]["body"]["html"], True, "the PRD text in the card")
    expect(items["i-publish"]["kind"], "signoff", "kind of the publish card")


def test_the_skill_takes_the_sign_on_the_publish_card_as_the_yes():
    text = SKILL_MD.read_text("utf-8")
    for words in ("round_input", "`i-publish`", "page_url"):
        expect(words in text, True, f"{words!r} in SKILL.md")


# --- a ticket file with no PRD, and a GitHub issue body as a ticket file ---


def test_a_ticket_file_preview_needs_no_prd_and_the_publish_skips_the_index(world):
    _ticket_world(world)
    _outline(world)
    index = world.prd.parent / "INDEX.md"
    before = index.read_text("utf-8") if index.exists() else None
    command = [sys.executable, str(world.plugin / "skills" / "to-prd" / "scripts" / "publish.py"), "preview",
               "--ticket", KEY, "--ticket-file", str(world.ticket_file), "--run-dir", str(world.run_dir)]
    run = subprocess.run(command, cwd=world.repo, capture_output=True, text=True, encoding="utf-8", timeout=120,
                         env={**os.environ, **world.env})
    expect(run.returncode, 0, f"preview with no --prd\n{run.stdout}\n{run.stderr}")
    answer = json.loads(run.stdout)
    expect(json.loads(Path(answer["preview"]).read_text("utf-8"))["index"], None, "index of the preview")
    expect(world.publish(answer)["published"], True, "publish of a preview with no PRD")
    expect(index.read_text("utf-8") if index.exists() else None, before, "INDEX.md after the publish")


def test_the_outline_lists_the_meeting_comments_oldest_first(world):
    _ticket_world(world)
    state = json.loads(world.state_file.read_text("utf-8"))
    state["issues"][KEY]["meetings"] = [{"title": "2026-11-01 — Kickoff", "text": "The total holds tax."},
                                        {"title": "2026-11-15 — Review", "text": "The total holds no tax."}]
    world.state_file.write_text(json.dumps(state), "utf-8")
    answer = _outline(world)
    expect(Path(answer["meetings"]).read_text("utf-8"),
           "## 2026-11-01 — Kickoff\n\nThe total holds tax.\n\n## 2026-11-15 — Review\n\nThe total holds no tax.\n\n",
           "meetings.md of the outline")


def test_a_github_ticket_file_replaces_the_whole_body(world, github):
    github.body = f"Text of the human.\n\n{GH_START}\nold PRD\n{GH_END}\n"
    outlined = publish.outline("7", world.run_dir, tracker=github, kind=publish.GITHUB)
    expect(Path(outlined["live_body"]).read_text("utf-8"), github.body, "live-body.md")
    ticket = world.spec / "TICKET.md"
    ticket.write_text("Text of the human.\n\n## Requirements\n\n- The basket shows the total.\n", "utf-8")
    answer = publish.build_github_ticket_preview("7", None, ticket, world.run_dir, tracker=github)
    expect((answer["action"], answer["replaces_block"], answer["already_published"]),
           ("replaces the whole issue body", "afkv2", False), "GitHub ticket preview (action, block, published)")
    done = gh_publish(world, github, answer)
    expect((done["published"], done["replaced"]), (True, "afkv2"), "GitHub whole publish (published, replaced)")
    expect(github.body, "Text of the human.\n\n## Requirements\n\n- The basket shows the total.", "the new issue body")
    expect(gh_publish(world, github, answer)["already_published"], True, "a second publish of the same preview")


def test_a_github_ticket_file_refuses_keep_lines_and_dated_headings(world, github):
    publish.outline("7", world.run_dir, tracker=github, kind=publish.GITHUB)
    ticket = world.spec / "TICKET.md"
    for text, code in (("{{keep 0}}\n\nNew text.\n", "bad-ticket"), ("## Update 2026-11-20\n\nNew text.\n", "dated-section")):
        ticket.write_text(text, "utf-8")
        with pytest.raises(publish.Refusal) as refused:
            publish.build_github_ticket_preview("7", None, ticket, world.run_dir, tracker=github)
        expect(refused.value.code, code, f"GitHub ticket preview of {text!r}")
