"""A card that carries an earlier card shows what changed: each passage of its body that no carried card holds is
highlighted, and 1 line says how many passages are new and how many are gone. Computed at each build; no round
changes. Version 2 pages only, the head card of the current round only."""

import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
for folder in (PLUGIN / "scripts", PLUGIN / "engine", Path(__file__).resolve().parent):
    sys.path.insert(0, str(folder))

import engine  # noqa: E402
from shell import card_diff, page  # noqa: E402
from test_page_marks_185 import HISTORY, element  # noqa: E402
from test_page_parts_v2 import document  # noqa: E402

# The marks of the page HTML, each on a line of its own (plugin_check: a marker is never matched by part).
NEW_OPEN = '<mark class="afkv2-new">'
DIFF_LINE = 'class="afkv2-diff-line"'
NEW_BLOCK = 'data-afkv2-new="1"'
OLD_TEXT = "The export holds every row. The file is a CSV."
NEW_TEXT = "The export holds every row. The file is an XLSX sheet."


def build(doc):
    return page.build(engine.READERS[doc["schema"]](doc))


def body_text(text):
    return {"type": "text", "props": {"text": text}}


def carried_document(old=OLD_TEXT, new=NEW_TEXT):
    """Round 3 is current; its card i-format carries the round 1 card i-scope."""
    doc = document()
    doc["rounds"][0]["items"][0]["body"] = body_text(old)
    head = doc["rounds"][2]["items"][0]
    head["body"], head["carries"] = body_text(new), ["i-scope"]
    return doc


def own_body(html, element_id):
    """The card's own part: its heading, line and body, before its history."""
    own = element(html, element_id)
    return own[:own.index(HISTORY)] if HISTORY in own else own


# --- the pure comparison

def test_a_passage_the_carried_card_lacks_is_highlighted_and_a_kept_one_is_not():
    old = card_diff.passages(f"<p>{OLD_TEXT}</p>")
    body, new = card_diff.marked(f"<p>{NEW_TEXT}</p>", set(old))
    assert new == 1
    assert body == f"<p>The export holds every row. {NEW_OPEN}The file is an XLSX sheet.</mark></p>"


def test_the_count_of_gone_passages_counts_each_carried_passage_the_card_dropped():
    _, new, gone = card_diff.compared("<p>Kept.</p>", ["<p>Kept. Dropped one. Dropped two.</p>"])
    assert (new, gone) == (0, 2)


def test_tags_attributes_and_entities_are_never_split_or_marked():
    html = '<td id="r-1" data-afkv2-tip="a. b">Fish &amp; chips. <code>x.y</code> done.</td>'
    body, _ = card_diff.marked(html, {"Fish & chips."})
    assert body == (f'<td id="r-1" data-afkv2-tip="a. b">Fish &amp; chips. <code>{NEW_OPEN}x.y</mark></code> '
                    f'{NEW_OPEN}done.</mark></td>')


def test_a_code_block_and_a_picture_are_never_split_and_a_changed_code_block_gets_the_new_block_mark():
    html = ('<pre class="afkv2-data"><code data-afkv2-lang="json">{"a": 1}</code></pre>'
            '<svg><text>Box. Arrow.</text></svg>')
    body, new = card_diff.marked(html, set())
    assert new == 1 and NEW_OPEN not in body
    assert body == html.replace("<pre", f"<pre {NEW_BLOCK}", 1)
    same, none = card_diff.marked(html, set(card_diff.passages(html)))
    assert none == 0 and same == html


# --- the page

def test_the_head_card_highlights_the_changed_passage_and_says_what_changed():
    own = own_body(build(carried_document()), "i-format")
    assert f"{NEW_OPEN}The file is an XLSX sheet.</mark>" in own
    assert "The export holds every row." in own and f"{NEW_OPEN}The export holds" not in own
    assert DIFF_LINE in own
    assert "1 passage is new or changed since round 1" in own and "1 passage of round 1 is gone" in own


def test_a_carried_card_with_no_change_says_so():
    own = own_body(build(carried_document(new=OLD_TEXT)), "i-format")
    assert NEW_OPEN not in own and "No change since round 1" in own


def test_the_cards_in_the_history_and_a_card_that_carries_nothing_show_no_highlight():
    html = build(carried_document())
    history = element(html, "i-format")[element(html, "i-format").index(HISTORY):]
    assert NEW_OPEN not in history and DIFF_LINE not in history
    assert NEW_OPEN not in element(html, "i-closed") and DIFF_LINE not in element(html, "i-closed")


def test_a_carrying_card_of_an_earlier_round_shows_no_highlight():
    doc = carried_document()
    doc["rounds"][1]["items"][1]["carries"] = ["i-scope"]
    doc["rounds"][2]["items"][0].pop("carries")
    doc["rounds"][1]["items"][1]["body"] = body_text(NEW_TEXT)
    html = build(doc)
    assert NEW_OPEN not in html and DIFF_LINE not in html


def test_the_same_document_builds_the_same_bytes():
    assert build(carried_document()) == build(carried_document())


def test_a_version_1_page_shows_no_highlight():
    doc = {"schema": "afkv2.page/1",
           "session": {"id": "s1", "skill": "grill", "feature": "export", "started": "2026-01-05T09:00:00Z"},
           "maps": [], "notes": [],
           "rounds": [{"n": 1, "state": "settled", "banner": {"settled": [], "unlocks": [], "parked": []},
                       "items": [{"id": "i-a", "kind": "confirm", "title": "First", "body": body_text(OLD_TEXT)}]},
                      {"n": 2, "state": "current", "banner": {"settled": [], "unlocks": [], "parked": []},
                       "items": [{"id": "i-b", "kind": "confirm", "title": "Second", "carries": ["i-a"],
                                  "body": body_text(NEW_TEXT)}]}]}
    html = build(doc)
    assert NEW_OPEN not in html and DIFF_LINE not in html


def test_new_passages_in_a_row_share_1_highlight():
    body, new = card_diff.marked("<p>Kept. New one. New two.</p>", {"Kept."})
    assert new == 2
    assert body == f"<p>Kept. {NEW_OPEN}New one. New two.</mark></p>"
