"""/afkv2:explain: a human-only skill that hands a question to a native subagent for a plain, detailed explanation."""
from pathlib import Path

SKILL_MD = Path(__file__).resolve().parents[2] / "skills" / "explain" / "SKILL.md"
DESCRIPTION = ("call a native subagent, give it al the necessary context, have it in plain terms, explain to me in great "
               "details, optionally with examples and/or use /afkv2:visualize")


def frontmatter():
    text = SKILL_MD.read_text("utf-8")
    head = text.split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def test_only_the_human_invokes_it_and_the_description_is_the_owners_words():
    fields = frontmatter()
    assert fields["name"] == "explain"
    assert fields["description"] == f'"{DESCRIPTION}"'
    assert fields["disable-model-invocation"] == "true"


def test_the_explainer_talks_with_the_human_in_its_own_pane_and_shows_its_own_pages():
    text = SKILL_MD.read_text("utf-8")
    for needle in ("../herdr-playbook/SKILL.md", "talks with the human directly", "/afkv2:visualize", "/afkv2:use-lavish",
                   "never waits for the explainer", "H-9"):
        assert needle in text, needle
