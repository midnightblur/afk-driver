"""/afkv2:explain: a human-only skill that hands a question to a native subagent for a plain, detailed explanation."""
from pathlib import Path

SKILL_MD = Path(__file__).resolve().parents[2] / "skills" / "explain" / "SKILL.md"
DESCRIPTION = ("/afkv2:explain — hands a topic to an explainer agent in its own herdr pane beside this one, with the"
               " context of this conversation. The explainer talks with the developer directly, in plain terms and i"
               "n detail, with worked examples and pages by /afkv2:visualize, while this session goes on with its wo"
               "rk. Use to have a question, a concept, a change, a decision or a piece of code explained.")


def frontmatter():
    text = SKILL_MD.read_text("utf-8")
    head = text.split("---\n")[1]
    return dict(line.split(": ", 1) for line in head.strip().splitlines())


def test_only_the_human_invokes_it_and_the_description_names_the_skill_and_its_use():
    fields = frontmatter()
    assert fields["name"] == "explain"
    assert fields["description"] == DESCRIPTION
    assert fields["disable-model-invocation"] == "true"


def test_the_explainer_talks_with_the_human_in_its_own_pane_and_shows_its_own_pages():
    text = SKILL_MD.read_text("utf-8")
    for needle in ("../herdr-playbook/SKILL.md", "talks with the human directly", "/afkv2:visualize", "/afkv2:use-lavish",
                   "never waits for the explainer", "H-9"):
        assert needle in text, needle
