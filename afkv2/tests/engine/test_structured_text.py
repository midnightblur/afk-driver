"""Structured data shows formatted on every page: a text that holds a JSON object or array, in a table cell or a
`text` component, shows indented in a block the page colours; a one-line JSON code block with no file is indented
too. Every value keeps its text as written."""

import sys
from html import unescape
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
ENGINE_DIR = PLUGIN / "engine"
for folder in (PLUGIN / "scripts", ENGINE_DIR):
    sys.path.insert(0, str(folder))

import registry  # noqa: E402
from components.text_structured import formatted_json  # noqa: E402
from shell import page  # noqa: E402

STORED = ('{"rules":[{"approver":"finance-lead","limit":1.10,"over":1E5,"tags":[]},'
          '{"approver":"cfo","limit":25000,"note":"café","any":null,"on":true,"extra":{}}]}')
PRETTY = """{
  "rules": [
    {
      "approver": "finance-lead",
      "limit": 1.10,
      "over": 1E5,
      "tags": []
    },
    {
      "approver": "cfo",
      "limit": 25000,
      "note": "café",
      "any": null,
      "on": true,
      "extra": {}
    }
  ]
}"""
DATA_OPEN = '<pre class="afkv2-data">'
DATA_JSON = '<code class="afkv2-data-text language-json" data-afkv2-lang="json">'
CODE_JSON = '<code class="afkv2-code-text language-json" data-afkv2-lang="json">'
LIBRARY = "Highlight.js v11.12.0"
LONG_PROSE = "[draft] the approver list waits for the finance lead to confirm the limits"
ROW_OPEN = '<tr id="afkv2-tr-t-rows-1">'
CELL_RULE = ".afkv2-grid th, .afkv2-grid td {"
REPEATED = '{"approver": "cfo", "approver": "finance-lead", "limit": 25000, "note": "x"}'


def drawn(component):
    assert registry.validate(component) == [], registry.validate(component)
    return registry.render_component(component)


def code_text(html, mark):
    start = html.index(mark) + len(mark)
    return unescape(html[start:html.index("</code>", start)])


def table(*cells):
    return {"type": "table", "id": "t-rows", "props": {"columns": [f"c{n}" for n in range(len(cells))],
                                                        "rows": [list(cells)]}}


def page_of(body):
    return {"schema": "afkv2.page/1",
            "session": {"id": "s1", "skill": "grill", "feature": "export", "ticket": "PROJ-1",
                        "started": "2026-01-05T09:00:00Z", "step": "Requirements grill"},
            "maps": [], "notes": [],
            "rounds": [{"n": 1, "state": "current", "banner": {"settled": [], "unlocks": [], "parked": []},
                        "items": [{"id": "i-1", "kind": "info", "body": body}]}]}


def test_json_is_indented_with_every_value_as_written():
    assert formatted_json(STORED) == PRETTY


ENCODED = '{"entries":"[{\\"currency\\":\\"USD\\",\\"over\\":1000.50}]","mode":"ANY","label":"[draft]"}'
EXPANDED = """{
  "entries": /* JSON in a string */ [
    {
      "currency": "USD",
      "over": 1000.50
    }
  ],
  "mode": "ANY",
  "label": "[draft]"
}"""


def test_a_string_that_holds_json_shows_expanded_after_a_comment():
    assert formatted_json(ENCODED) == EXPANDED


def test_short_json_prose_a_repeated_key_and_a_scalar_stay_as_written():
    for text in ('{"a": 1}', LONG_PROSE, REPEATED, '"' + "x" * 70 + '"', "[" + "1, " * 30 + "]"):
        assert formatted_json(text) is None, text


def test_short_json_that_already_spans_lines_is_indented():
    assert formatted_json('{"a":\n1}') == '{\n  "a": 1\n}'


def test_a_table_cell_that_holds_json_shows_an_indented_coloured_block():
    html = drawn(table("rule set 1", STORED))
    assert DATA_OPEN in html and code_text(html, DATA_JSON) == PRETTY
    assert "<td>rule set 1</td>" in html


def test_a_cell_block_sits_within_5_elements_of_its_row():
    """lavish names a note by the nearest id within 5 ancestors: token span, code, pre, td, tr."""
    html = drawn(table(STORED))
    row = html.index(ROW_OPEN)
    assert html[row:html.index(DATA_JSON)].count("<") == 3


def test_a_text_that_holds_json_shows_the_block_under_its_label():
    html = drawn({"type": "text", "props": {"label": "Stored value", "text": STORED}})
    assert "Stored value" in html and code_text(html, DATA_JSON) == PRETTY


def test_a_markdown_text_and_prose_stay_text():
    for props in ({"text": STORED, "markdown": True}, {"text": LONG_PROSE}):
        assert DATA_OPEN not in drawn({"type": "text", "props": props})


def test_a_one_line_json_code_block_with_no_file_is_indented():
    html = drawn({"type": "code", "props": {"language": "json", "text": STORED}})
    assert code_text(html, CODE_JSON) == PRETTY


def test_a_json_code_block_from_a_file_shows_as_written():
    html = drawn({"type": "code", "props": {"language": "json", "text": STORED, "path": "conf/rules.json"}})
    assert code_text(html, CODE_JSON) == STORED


def test_a_page_whose_only_json_is_in_a_cell_inlines_the_highlighter():
    assert LIBRARY in page.build(page_of(table(STORED)))


def test_a_table_cell_keeps_its_line_breaks():
    css = (ENGINE_DIR / "shell" / "kit.css").read_text("utf-8")
    rule = css[css.index(CELL_RULE):]
    assert "white-space: pre-wrap" in rule[:rule.index("}")]
