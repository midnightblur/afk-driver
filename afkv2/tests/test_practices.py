"""practices.py: the practices of a repository live in its AGENTS.md files; `find` reads them, `add` writes 1 after
the developer's sign on the page."""

from __future__ import annotations

import json
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "practices.py"

ROOT_AGENTS = """# Repo

Some rules.

## Practices

### Scoped config
- Applies: a setting an admin scopes to the whole tenant, a company, or a company and vendor
- Rule: scope GLOBAL, COMPANY or COMPANY_VENDOR; the most specific wins; the vendor picker is filtered by company
- Example: `svc/RuleScope.java:3`

## Other
Text after.
"""

MODULE_AGENTS = """# Module

## Practices

### Paged table
- Applies: a list of records an admin browses
- Rule: the standard table with its filter row, sticky header and paging footer
- Example: `svc/ui/Table.vue:1`
"""


def git(repo, *args):
    subprocess.run(["git", *args], cwd=repo, check=True, capture_output=True)


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    (root / "svc" / "ui").mkdir(parents=True)
    (root / "other").mkdir()
    (root / "AGENTS.md").write_text(ROOT_AGENTS, "utf-8")
    (root / "svc" / "ui" / "AGENTS.md").write_text(MODULE_AGENTS, "utf-8")
    (root / "svc" / "RuleScope.java").write_text("a\nb\nc\nd\n", "utf-8")
    (root / "svc" / "ui" / "Table.vue").write_text("<table/>\n", "utf-8")
    (root / "other" / "AGENTS.md").write_text("# Other\n\nNo practices.\n", "utf-8")
    git(root, "init", "-q")
    git(root, "add", ".")
    return root


def call(repo, verb, *args, payload=None):
    run = subprocess.run([sys.executable, str(SCRIPT), verb, *args], cwd=repo, capture_output=True, text=True,
                         encoding="utf-8", input=None if payload is None else json.dumps(payload), timeout=60)
    answer = json.loads(run.stdout)
    assert run.returncode == (0 if answer["ok"] else 1 if answer["error"]["code"] != "bad-payload" else 2), run.stderr
    return answer


def page(tmp_path, card, text, signal="sign"):
    item = {"id": card, "kind": "signoff", "title": "Add a practice",
            "body": {"type": "text", "id": f"{card}-text", "props": {"text": text}},
            "state": "settled_by_mark" if signal == "sign" else "open", "settled": {"by": "mark", "signal": signal}}
    doc = tmp_path / "page.json"
    doc.write_text(json.dumps({"rounds": [{"items": [item]}]}), "utf-8")
    return doc


def entry(tmp_path, signal="sign", **change):
    fields = {"folder": "svc", "name": "Approval levels", "applies": "a document an approver group signs in order",
              "rule": "levels in order, each names approver groups; any 1 member approves",
              "example": "svc/RuleScope.java:2", "card": "c-practice"}
    fields.update(change)
    text = f"Add practice {fields['name']}: {fields['rule']}"
    return {**fields, "doc": str(page(tmp_path, fields["card"], text, signal))}


def test_find_with_no_path_lists_every_practice_of_the_repository(repo):
    answer = call(repo, "find")
    assert answer["ok"] is True
    assert [(item["name"], item["file"]) for item in answer["practices"]] == [
        ("Scoped config", "AGENTS.md"), ("Paged table", "svc/ui/AGENTS.md")]
    assert answer["practices"][0]["example"] == "svc/RuleScope.java:3"
    assert "most specific wins" in answer["practices"][0]["rule"]


def test_find_with_a_path_reads_only_the_files_from_the_root_to_that_folder(repo):
    answer = call(repo, "find", "--path", "svc/RuleScope.java")
    assert answer["read"] == ["AGENTS.md"]
    assert [item["name"] for item in answer["practices"]] == ["Scoped config"]
    deeper = call(repo, "find", "--path", "svc/ui")
    assert deeper["read"] == ["AGENTS.md", "svc/ui/AGENTS.md"]


def test_add_after_the_sign_writes_the_entry_into_the_folder_agents_file(repo, tmp_path):
    answer = call(repo, "add", payload=entry(tmp_path))
    assert answer["ok"] is True and answer["file"] == "svc/AGENTS.md" and answer["created"] is True
    found = call(repo, "find", "--path", "svc")["practices"]
    assert [item["name"] for item in found] == ["Scoped config", "Approval levels"]


def test_add_appends_to_the_practices_section_and_keeps_the_rest(repo, tmp_path):
    answer = call(repo, "add", payload=entry(tmp_path, folder="."))
    assert answer["ok"] is True and answer["created"] is False
    text = (repo / "AGENTS.md").read_text("utf-8")
    assert text.index("### Approval levels") < text.index("## Other")
    assert text.endswith("## Other\nText after.\n")


def test_add_creates_the_section_in_a_file_without_one(repo, tmp_path):
    assert call(repo, "add", payload=entry(tmp_path, folder="other"))["ok"] is True
    text = (repo / "other" / "AGENTS.md").read_text("utf-8")
    assert text.startswith("# Other\n\nNo practices.\n") and "## Practices\n\n### Approval levels\n" in text


@pytest.mark.parametrize("change, code", [
    ({"signal": "note"}, "no-sign"),
    ({"name": "Scoped config", "folder": "."}, "duplicate"),
    ({"example": "svc/Missing.java:1"}, "bad-example"),
    ({"example": "svc/RuleScope.java:99"}, "bad-example"),
    ({"folder": "../outside"}, "bad-folder"),
])
def test_add_refuses_and_writes_nothing(repo, tmp_path, change, code):
    before = (repo / "AGENTS.md").read_text("utf-8")
    answer = call(repo, "add", payload=entry(tmp_path, **change))
    assert answer["ok"] is False and answer["error"]["code"] == code
    assert (repo / "AGENTS.md").read_text("utf-8") == before and not (repo / "svc" / "AGENTS.md").exists()


def test_add_refuses_a_card_that_does_not_show_the_entry(repo, tmp_path):
    payload = entry(tmp_path)
    payload["rule"] = "another rule than the developer signed"
    assert call(repo, "add", payload=payload)["error"]["code"] == "not-signed-text"


def test_the_core_behaviors_point_at_the_practices():
    text = (PLUGIN / "core" / "CORE-BEHAVIORS.md").read_text("utf-8")
    assert "- Practices:" in text and "core/PRACTICES.md" in text


@pytest.mark.parametrize("path", ["skills/grill-requirements/SKILL.md", "skills/propose-solution/SKILL.md",
                                  "skills/prototype/SKILL.md", "skills/code-review/REVIEWER.md",
                                  "skills/review-qa-tests/SKILL.md"])
def test_each_proposing_or_judging_skill_points_at_the_practices(path):
    assert '"Practices" in the core behaviors' in (PLUGIN / path).read_text("utf-8")
