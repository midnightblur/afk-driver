"""Diagram text (ADR-0006 design, PRD AC-031 to AC-033, SDD §9b row "Diagram renderer"): each diagram text renders
once per text and theme through the renderer into the data folder's cache, each picture with its own SVG id, and
falls back to the text with 1 line of why. Every test uses a stub renderer: no test runs mermaid-cli."""

import hashlib
import json
import re
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[2]
ENGINE_DIR = PLUGIN / "engine"
for folder in (PLUGIN / "scripts", ENGINE_DIR, PLUGIN / "skills" / "setup" / "scripts"):
    sys.path.insert(0, str(folder))

import diagrams  # noqa: E402
import engine  # noqa: E402
import registry  # noqa: E402
import tools  # noqa: E402
from shell import page  # noqa: E402

FLOW = "flowchart LR\n  a[Start] -->|go| b{Choice}\n  b --> c[End]"
STATES = "stateDiagram-v2\n  [*] --> open\n  open --> settled"
CAPTION = "An order moves from open to settled"
SVG_ROOT = re.compile(r'<svg id="([^"]+)"')
ID_ATTR = re.compile(r'\sid="([^"]+)"')
# The marks of the diagram HTML and CSS, each on a line of its own (plugin_check: a marker is never matched by part).
THEME_DIV = 'class="afkv2-diagram-theme afkv2-diagram-theme--{}"'
LIGHT_HIDDEN = re.compile(r"\.afkv2-diagram-theme--light\s*\{\s*display:\s*none")
LIGHT_SHOWN = re.compile(r':root\[data-theme="light"\] \.afkv2-diagram-theme--light\s*\{\s*display:\s*block')
DARK_HIDDEN = re.compile(r':root\[data-theme="light"\] \.afkv2-diagram-theme--dark\s*\{\s*display:\s*none')
FALLBACK = re.compile(r'<pre class="afkv2-diagram-text"><code>(.*?)</code></pre><p class="afkv2-diagram-why">([^<]*)</p>',
                      re.S)


class StubRenderer:
    """mermaid-cli as an in-process stub: it writes a small SVG with the id, the theme and the text it was given,
    a marker and a gradient that the drawing names, ids that nothing names, and an id twice, as a mind map has."""

    def __init__(self, code=0, stderr="", timeout=False):
        self.calls, self.code, self.stderr, self.timeout = [], code, stderr, timeout

    def __call__(self, argv, timeout):
        self.calls.append({"argv": list(argv), "timeout": timeout})
        if self.timeout:
            raise subprocess.TimeoutExpired(argv, timeout)
        value = dict(zip(argv[1::2], argv[2::2]))
        if self.code == 0:
            svg_id, theme, text = value["-I"], value["-t"], Path(value["-i"]).read_text("utf-8")
            Path(value["-o"]).write_text(
                f'<svg id="{svg_id}" xmlns="http://www.w3.org/2000/svg"><style>#{svg_id} .node{{fill:red}}</style>'
                f'<defs><marker id="{svg_id}_arrow"></marker><linearGradient id="shade"></linearGradient></defs>'
                f'<g id="flowchart-a-0" class="node"><rect fill="url(#shade)"></rect></g>'
                f'<g id="{svg_id}-node_1"></g><g id="{svg_id}-node_1"><use href="#{svg_id}-node_1"></use></g>'
                f'<g id="{svg_id}-lone"></g>'
                f'<path marker-end="url(#{svg_id}_arrow)"></path><text>{theme}: {len(text)}</text></svg>', "utf-8")
        return self.code, self.stderr


@pytest.fixture
def renderer(monkeypatch):
    """A renderer on the path and its browser config, as setup leaves them."""
    stub = StubRenderer()
    config = engine.data_folder() / diagrams.CONFIG_FILE
    config.parent.mkdir(parents=True, exist_ok=True)
    config.write_text("{}", "utf-8")
    monkeypatch.setattr(diagrams, "find_renderer", lambda: "mmdc")
    monkeypatch.setattr(diagrams, "call_renderer", stub)
    return stub


def diagram(text=FLOW, **extra):
    return {"type": "diagram", "props": {"caption": CAPTION, "text": text}, **extra}


def page_of(*bodies):
    items = [{"id": f"i-{k}", "kind": "info", "body": body} for k, body in enumerate(bodies)]
    return {"schema": "afkv2.page/1",
            "session": {"id": "s1", "skill": "grill", "feature": "export", "ticket": "PROJ-1",
                        "started": "2026-01-05T09:00:00Z", "step": "Requirements grill"},
            "maps": [], "notes": [],
            "rounds": [{"n": 1, "state": "current", "banner": {"settled": [], "unlocks": [], "parked": []},
                        "items": items}]}


def built(doc):
    with diagrams.page_run() as counts:
        html = page.build(doc)
    return html, dict(counts)


# --- the picture (AC-031)

def test_a_diagram_shows_as_a_picture_in_each_theme_with_its_caption(renderer):
    component = diagram(id="d-flow")
    assert registry.validate(component) == []
    html = registry.render_component(component)
    assert SVG_ROOT.findall(html) == ["d-flow--dark", "d-flow--light"]
    assert THEME_DIV.format("dark") in html
    assert THEME_DIV.format("light") in html
    assert f"<figcaption" in html and CAPTION in html
    assert [call["argv"][call["argv"].index("-t") + 1] for call in renderer.calls] == ["dark", "default"]


def test_each_render_has_the_browser_config_a_transparent_background_and_60_s(renderer):
    registry.render_component(diagram())
    config = str(engine.data_folder() / diagrams.CONFIG_FILE)
    for call in renderer.calls:
        argv = call["argv"]
        assert argv[0] == "mmdc" and argv[argv.index("-p") + 1] == config
        assert argv[argv.index("-b") + 1] == "transparent" and call["timeout"] == 60


def test_the_page_css_shows_the_picture_of_the_theme_it_uses():
    css = (ENGINE_DIR / "shell" / "diagram.css").read_text("utf-8")
    assert LIGHT_HIDDEN.search(css)
    assert LIGHT_SHOWN.search(css)
    assert DARK_HIDDEN.search(css)


@pytest.mark.parametrize("bad", [{"text": ""}, {"caption": ""}, {"caption": "c" * 161}, {"text": "x" * 20001},
                                 {"kind": "flowchart"}])
def test_a_diagram_refuses_props_outside_its_rules(bad):
    props = {"caption": CAPTION, "text": FLOW, **bad}
    assert registry.validate({"type": "diagram", "props": props}) != []


def test_a_diagram_without_a_caption_is_refused():
    assert registry.validate({"type": "diagram", "props": {"text": FLOW}}) != []


# --- distinct SVG ids (SDD §9b row "Diagram renderer")

def test_a_page_with_2_diagrams_holds_distinct_svg_ids_one_per_diagram_and_theme(renderer):
    html, _ = built(page_of(diagram(FLOW), diagram(STATES)))
    roots = SVG_ROOT.findall(html)
    assert len(roots) == 4 and len(set(roots)) == 4


def test_the_same_text_twice_on_a_page_still_holds_distinct_ids(renderer):
    html, _ = built(page_of(diagram(FLOW, id="d-one"), diagram(FLOW)))
    roots = SVG_ROOT.findall(html)
    assert len(roots) == 4 and len(set(roots)) == 4
    every = ID_ATTR.findall(html)
    assert len(every) == len(set(every)), [i for i in every if every.count(i) > 1]


def test_each_id_inside_a_picture_starts_with_its_svg_id_and_each_reference_follows(renderer):
    html = registry.render_component(diagram(id="d-flow"))
    dark = html[html.index('<svg id="d-flow--dark"'):html.index("</svg>")]
    assert all(found.startswith("d-flow--dark") for found in ID_ATTR.findall(dark))
    assert "url(#d-flow--dark_arrow)" in dark and "#d-flow--dark .node" in dark
    shade = re.search(r'<linearGradient id="([^"]+)"', dark).group(1)
    assert f"url(#{shade})" in dark
    assert "flowchart-a-0" not in dark and "lone" not in dark, "an id nothing names is dropped: a note lands on the diagram"
    assert dark.count('id="d-flow--dark-node_1"') == 1, "an id the renderer wrote twice is kept once"


def test_a_note_on_a_picture_lands_on_the_diagram():
    kind = registry.lookup("diagram")
    assert kind.targets({"id": "d-flow", **diagram()["props"]}) == {"d-flow--dark": "d-flow", "d-flow--light": "d-flow"}


def test_the_same_document_builds_the_same_bytes(renderer):
    doc = page_of(diagram(FLOW), diagram(FLOW))
    assert built(doc)[0] == built(doc)[0]


# --- the cache (AC-032, SDD §10 row "Diagram render")

def test_a_second_render_of_the_same_page_makes_0_renderer_calls(renderer):
    doc = page_of(diagram(FLOW), diagram(STATES))
    first, counts = built(doc)
    assert len(renderer.calls) == 4 and counts == {"rendered": 2, "cached": 0, "as_text": 0, "out_of_time": 0}
    second, counts = built(doc)
    assert len(renderer.calls) == 4 and counts == {"rendered": 0, "cached": 2, "as_text": 0, "out_of_time": 0}
    assert first == second


def test_a_picture_is_named_by_a_hash_of_the_text_the_theme_and_the_renderer_version(renderer):
    registry.render_component(diagram(FLOW))
    cache = engine.data_folder() / diagrams.CACHE_FOLDER
    names = sorted(path.name for path in cache.iterdir())
    wanted = sorted(hashlib.sha256("\0".join([diagrams.RENDERER_VERSION, theme, FLOW]).encode("utf-8")).hexdigest()
                    + ".svg" for theme in ("dark", "default"))
    assert names == wanted


def test_a_changed_text_renders_again(renderer):
    built(page_of(diagram(FLOW)))
    built(page_of(diagram(FLOW + "\n  c --> a")))
    assert len(renderer.calls) == 4


def test_the_renderer_version_is_the_setup_pin():
    assert diagrams.RENDERER_VERSION == tools.MERMAID_VERSION


# --- the text fallback (AC-033)

def _fallback(html):
    found = FALLBACK.search(html)
    assert found, html
    assert "<svg" not in html
    return found.group(1), found.group(2)


def test_no_renderer_on_the_path_shows_the_text_with_why(monkeypatch):
    monkeypatch.setattr(diagrams, "find_renderer", lambda: None)
    monkeypatch.setattr(diagrams, "call_renderer", lambda *a: pytest.fail("no renderer must be called"))
    html, counts = built(page_of(diagram("flowchart LR\n  a --> b & c")))
    text, why = _fallback(html)
    assert text == "flowchart LR\n  a --&gt; b &amp; c"
    assert "not on the path" in why and "/afkv2:setup" in why and "\n" not in why
    assert counts == {"rendered": 0, "cached": 0, "as_text": 1, "out_of_time": 0}


def test_no_browser_config_shows_the_text_with_why(monkeypatch):
    monkeypatch.setattr(diagrams, "find_renderer", lambda: "mmdc")
    monkeypatch.setattr(diagrams, "call_renderer", lambda *a: pytest.fail("no renderer must be called"))
    _, why = _fallback(registry.render_component(diagram()))
    assert diagrams.CONFIG_FILE in why and "/afkv2:setup" in why


def test_a_renderer_failure_shows_the_text_with_its_last_error_line(renderer):
    renderer.code, renderer.stderr = 1, "Error: Parse error on line 2:\n  a -->\nExpecting 'NODE', got 'EOF'\n"
    html, counts = built(page_of(diagram()))
    _, why = _fallback(html)
    assert "exit 1" in why and "Expecting &#x27;NODE&#x27;, got &#x27;EOF&#x27;" in why
    assert counts == {"rendered": 0, "cached": 0, "as_text": 1, "out_of_time": 0}
    assert not list((engine.data_folder() / diagrams.CACHE_FOLDER).glob("*.svg")), "a failure is not cached"


def test_a_renderer_timeout_shows_the_text_with_why(renderer):
    renderer.timeout = True
    _, why = _fallback(registry.render_component(diagram()))
    assert "60 s" in why


def test_a_failure_is_tried_again_at_the_next_render(renderer):
    renderer.code = 1
    built(page_of(diagram()))
    renderer.code = 0
    _, counts = built(page_of(diagram()))
    assert counts == {"rendered": 1, "cached": 0, "as_text": 0, "out_of_time": 0}


# --- the counts in the render answer (SDD §3 row "present")

def test_render_answers_the_diagram_counts(renderer, capsys, tmp_path):
    repo = tmp_path / "repo"
    (repo / ".afkv2").mkdir(parents=True)
    (repo / ".git").mkdir()
    (repo / ".afkv2" / "config.json").write_text(json.dumps({"spec_folder": "specs"}), "utf-8")
    pages = repo / "specs" / "PROJ-1" / "pages"
    pages.mkdir(parents=True)
    path = pages / "grill-s1.json"
    path.write_text(json.dumps(page_of(diagram(FLOW), diagram(STATES))), "utf-8")
    assert engine.main(["render", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["diagrams"] == {"rendered": 2, "cached": 0, "as_text": 0, "out_of_time": 0}
    assert engine.main(["render", str(path)]) == 0
    assert json.loads(capsys.readouterr().out)["diagrams"] == {"rendered": 0, "cached": 2, "as_text": 0, "out_of_time": 0}


# --- an element id that is not safe in HTML or CSS (review f1 of 0010)

UNSAFE = 'd-x"><i data-marker="1"></i><b x="'


@pytest.mark.parametrize("element", [UNSAFE, "1 flow", "d.flow#2"])
def test_an_element_id_unsafe_in_html_or_css_never_reaches_the_picture_raw(renderer, element):
    html = registry.render_component(diagram(id=element))
    assert "data-marker" not in html.replace("data-marker=&quot;", "")
    roots = SVG_ROOT.findall(html)
    assert len(roots) == 2 and all(re.fullmatch(r"[A-Za-z][A-Za-z0-9_-]*", root) for root in roots), roots
    targets = registry.lookup("diagram").targets({"id": element, **diagram()["props"]})
    assert {targets.get(root) for root in roots} == {element}, "a note on the picture still lands on its diagram"


# --- one renderer time budget per page (review f2 of 0010)

class Clock:
    def __init__(self):
        self.now = 1000.0

    def __call__(self):
        return self.now


def test_after_a_renderer_timeout_the_rest_of_the_page_shows_as_text_with_no_more_calls(renderer):
    renderer.timeout = True
    html, counts = built(page_of(diagram(FLOW), diagram(STATES), diagram("flowchart LR; x --> y")))
    assert len(renderer.calls) == 1
    assert counts == {"rendered": 0, "cached": 0, "as_text": 3, "out_of_time": 3}
    assert html.count("The diagram shows as text:") == 3


def test_a_page_spends_at_most_its_renderer_budget_and_each_call_waits_only_for_what_is_left(renderer, monkeypatch):
    clock = Clock()
    monkeypatch.setattr(diagrams, "clock", clock)
    stub = renderer

    def slow(argv, timeout):
        clock.now += 40
        return stub(argv, timeout)

    monkeypatch.setattr(diagrams, "call_renderer", slow)
    html, counts = built(page_of(diagram(FLOW), diagram(STATES)))
    assert diagrams.PAGE_BUDGET_S == 90
    assert [call["timeout"] for call in stub.calls] == [60, 50, 10]
    assert counts == {"rendered": 1, "cached": 0, "as_text": 1, "out_of_time": 1}
    assert "90 s" in FALLBACK.search(html).group(2)


# --- the tip layer leaves pictures and code alone (review round 2 of 0010)

SKIP_LIST = re.compile(r"p\.closest\('([^']+)'\)")
DIFF_CLASS = ".afkv2-diff"


def test_the_tip_layer_wraps_no_word_inside_a_diagram_picture_or_a_code_block():
    """A tip span is HTML: inside SVG text the browser draws nothing, so the word would vanish from the picture."""
    skipped = SKIP_LIST.search((ENGINE_DIR / "shell" / "tips.js").read_text("utf-8")).group(1).split(",")
    assert {"svg", "pre", DIFF_CLASS} <= set(skipped), skipped


WIDE_HOLDER = '<div class="afkv2-diagram-picture" style="--afkv2-diagram-width: 412.5px">'
PLAIN_HOLDER = '<div class="afkv2-diagram-picture">'
NATURAL_RULE = re.compile(r"td \.afkv2-diagram-theme svg \{ min-width: var\(--afkv2-diagram-width, 20rem\); \}")


def test_a_picture_carries_its_natural_width_so_a_table_cell_keeps_it(renderer, monkeypatch):
    drawn = '<svg id="{}" width="100%" style="max-width: 412.5px; background-color: transparent;"></svg>'
    monkeypatch.setattr(diagrams, "_pictures", lambda text, run: ([(t, drawn.format(diagrams.TOKEN)) for t, _ in diagrams.THEMES], True))
    html = diagrams.diagram_picture(FLOW, "d-wide")
    assert WIDE_HOLDER in html
    assert NATURAL_RULE.search((ENGINE_DIR / "shell" / "diagram.css").read_text("utf-8"))


def test_a_picture_with_no_natural_width_has_no_width_style(renderer):
    html = diagrams.diagram_picture(FLOW, "d-plain")
    assert PLAIN_HOLDER in html


# --- a box colour that fights the theme (rect blocks of a sequence diagram)

SEQ_BOX = "sequenceDiagram\n  participant A\n  participant B\n  rect {}\n    A->>B: write\n  end"
LIGHT_BOX = "rgb(232, 240, 254)"
DARK_BOX = "rgb(30, 40, 70)"
TINT = "rgba(110, 150, 255, 0.14)"


def box_of(text):
    return re.search(r"^\s*rect\s+(.*)$", text, re.M).group(1)


def alpha_of(colour):
    return float(re.fullmatch(r"rgba\([^,]+,[^,]+,[^,]+,\s*([\d.]+)\)", colour).group(1))


def test_an_opaque_light_box_becomes_a_translucent_tint_in_the_dark_picture_only():
    text = SEQ_BOX.format(LIGHT_BOX)
    assert diagrams.themed(text, "default") == text
    dark = box_of(diagrams.themed(text, "dark"))
    assert dark.startswith("rgba(") and alpha_of(dark) < 0.5


def test_an_opaque_dark_box_becomes_a_translucent_tint_in_the_light_picture_only():
    text = SEQ_BOX.format(DARK_BOX)
    assert diagrams.themed(text, "dark") == text
    light = box_of(diagrams.themed(text, "default"))
    assert light.startswith("rgba(") and alpha_of(light) < 0.5


def test_a_translucent_box_and_a_text_with_no_sequence_stay_as_written():
    tinted = SEQ_BOX.format(TINT)
    flow = "flowchart LR\n  rect rgb(232, 240, 254)\n  a --> b"
    for theme in ("dark", "default"):
        assert diagrams.themed(tinted, theme) == tinted
        assert diagrams.themed(flow, theme) == flow


def test_the_rewrite_is_stable_when_applied_twice():
    for colour in (LIGHT_BOX, DARK_BOX):
        for theme in ("dark", "default"):
            once = diagrams.themed(SEQ_BOX.format(colour), theme)
            assert diagrams.themed(once, theme) == once


def test_two_light_boxes_of_different_lightness_stay_apart_in_the_dark_picture():
    outer = box_of(diagrams.themed(SEQ_BOX.format(LIGHT_BOX), "dark"))
    inner = box_of(diagrams.themed(SEQ_BOX.format("rgb(214, 228, 250)"), "dark"))
    assert outer != inner


def test_the_renderer_gets_the_rewritten_text_and_the_cache_is_named_by_it(renderer):
    text = SEQ_BOX.format(LIGHT_BOX)
    seen = []
    stub = diagrams.call_renderer

    def reading(argv, timeout):
        value = dict(zip(argv[1::2], argv[2::2]))
        seen.append((value["-t"], Path(value["-i"]).read_text("utf-8")))
        return stub(argv, timeout)

    diagrams.call_renderer = reading
    try:
        registry.render_component(diagram(text))
    finally:
        diagrams.call_renderer = stub
    assert dict(seen) == {"dark": diagrams.themed(text, "dark"), "default": text}
    names = {path.name for path in (engine.data_folder() / diagrams.CACHE_FOLDER).iterdir()}
    assert names == {diagrams.cache_name("dark", diagrams.themed(text, "dark")), diagrams.cache_name("default", text)}


def test_export_reuses_the_light_picture_of_a_boxed_text(renderer, tmp_path):
    text = SEQ_BOX.format(DARK_BOX)
    registry.render_component(diagram(text))
    calls = len(renderer.calls)
    diagrams.export(text, tmp_path / "pictures" / "flow.svg", tmp_path / "SDD.md")
    assert len(renderer.calls) == calls
