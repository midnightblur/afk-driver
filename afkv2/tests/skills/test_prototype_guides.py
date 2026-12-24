"""The prototype guides: SKILL.md and its canvas rules MOCKUP.md (SDD §5, §6, §8; ticket 207 VR-004, VR-005, VR-006,
VR-016).

A static row proves the rule is written in the file that owns it: the plan lowered these rows to static, and the
quality of the rules is proved by the owner's live check. Each check finds the section that owns the rule and compares
on normalized text (lowercase, whitespace collapsed, backticks and quotes removed), so a change of case, line wrap or
quoting keeps it green. Every verb the guides name must exist in its script. Each failure names the file, the section,
the expected phrase and the actual section text.
"""

import re
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[2]
HOME = PLUGIN / "skills" / "prototype"
SKILL_MD = HOME / "SKILL.md"
MOCKUP_MD = HOME / "MOCKUP.md"
QUOTES = str.maketrans("", "", "`\"'\u2018\u2019\u201c\u201d")


def _norm(text):
    """Lowercase, quotes and backticks removed, whitespace collapsed to 1 space."""
    return " ".join(text.translate(QUOTES).lower().split())


def _text(path):
    assert path.is_file(), f"input: {path}\nexpected: the file exists\nactual: no file"
    return path.read_text("utf-8")


def _section(path, heading):
    """The normalized text under `heading` up to the next heading of the same or a higher level."""
    text = _text(path)
    level, title = heading.split(" ", 1)
    headings = re.findall(r"^(#+ +.*?)[ \t]*$", text, re.M)
    found = next((m for m in re.finditer(rf"^{level} +(.*?)[ \t]*$", text, re.M)
                  if _norm(m.group(1)) == _norm(title)), None)
    assert found, f"file: {path.name}\nexpected: heading {heading!r}\nactual headings: {headings}"
    rest = text[found.end():]
    stop = re.search(rf"^#{{1,{len(level)}}} ", rest, re.M)
    return _norm(rest[:stop.start()] if stop else rest)


def _states(path, heading, phrase, present=True):
    """Assert that section `heading` of `path` holds `phrase` (or lacks it when `present` is false)."""
    section = _section(path, heading)
    held = _norm(phrase) in section
    assert held is present, (f"file: {path.name}\nsection: {heading}\n"
                             f"expected: {'holds' if present else 'lacks'} {phrase!r}\nactual: {section[:600]!r}")


# --- VR-005 (PRD AC-001): a PRD with no screen story stops with no_ui and writes nothing

def test_no_screen_story_stops_with_no_ui():
    gate = "## No screen, no mockup"
    _states(SKILL_MD, gate, "`no_ui`")
    _states(SKILL_MD, gate, "no story adds or changes a screen")
    _states(SKILL_MD, gate, "writes no file")
    _states(SKILL_MD, gate, "leaves the `INDEX.md` Prototype row as it is")


# --- VR-006 (PRD AC-014): "chat only", at any time, ends lavish and takes every later note in chat

def test_the_mockup_covers_each_existing_screen_that_the_feature_affects():
    for phrase in ("a feature changes more screens than its stories name", "in every frontend",
                   "open each changed screen in the running app", "each screen that you checked and that does not change"):
        _states(SKILL_MD, "## The affected screens", phrase)
    _states(SKILL_MD, "## No screen, no mockup", "find the affected screens")
    _states(SKILL_MD, "## Steps", "the mockup lacks an affected screen, or holds it only as a stub: draw it by step 3")
    for phrase in ("first draw the screen as it is today", "never draw a shorter version", "lists every new and every changed screen"):
        _states(MOCKUP_MD, "## Changed screens", phrase)


def test_chat_only_ends_lavish_for_the_run():
    chat_only = "### Chat only"
    _states(SKILL_MD, chat_only, '"chat only"')
    _states(SKILL_MD, chat_only, "at any time")
    _states(SKILL_MD, chat_only, '"chat only", at any time: run `end` when lavish shows a mockup')
    _states(SKILL_MD, chat_only, "every later note of this run in chat")
    _states(SKILL_MD, chat_only, "never shows the mockup in lavish again")
    _states(SKILL_MD, "## Notes loop", "Show the mockup in lavish only when the developer did not ask for chat only.")
    _states(SKILL_MD, "### In lavish", "chat only", present=False)


# --- VR-016 (PRD AC-007, AC-013): clickable from the entry screen, and each note gets an edit or a reply

def test_each_note_gets_an_edit_or_a_reply_and_a_new_show():
    loop, lavish, chat = "## Notes loop", "### In lavish", "### In chat"
    _states(SKILL_MD, loop, "Give each note an edit of the mockup or a reply, never neither.")
    _states(SKILL_MD, loop, "names its element by the `selector`, the `tag` and the `text`")
    _states(SKILL_MD, lavish, "Show the edited mockup: lavish reloads the saved file in the open session")
    _states(SKILL_MD, lavish, "first give each note of the notes file an edit of the mockup or a reply")
    _states(SKILL_MD, chat, "`file://` path")
    _states(SKILL_MD, chat, "an edit of the mockup or a reply")
    _states(SKILL_MD, chat, "reload the mockup after each edit")
    _states(SKILL_MD, lavish, "`status` `user-ended`")
    _states(SKILL_MD, lavish, 'go on by "In chat"')
    # the Codex Stop hook clears the waiting record after each wait, and only `show` writes it
    _states(SKILL_MD, lavish, "On Codex, run `show` before you end each turn")
    # `show` reuses the open tab by its tab record; only `end` forgets the record when the Stop hook saw the end
    _states(SKILL_MD, lavish, "To show it again, run `end`, then `show`: lavish then opens a new tab.")
    _states(SKILL_MD, lavish, "`notes-unwritten` | the notes are in the `notes` field of the refusal")
    _states(SKILL_MD, lavish, "When the developer does not see the mockup, run `end`, then `show`.")


def test_mockup_is_clickable_from_the_entry_screen_inside_the_shell():
    shell = "## App shell and neighbours"
    _states(MOCKUP_MD, shell, "clickable from the entry screen")
    _states(MOCKUP_MD, shell, "inside the app shell")
    _states(MOCKUP_MD, shell, "stub")
    _states(MOCKUP_MD, shell, "neighbour")


# the PRD and its requirement ADRs bind the mockup: a note against a settled point is flagged, never applied silently

def test_the_prd_and_its_requirement_adrs_bind_the_draft_and_each_note():
    bound = "## Bound to the PRD"
    _states(SKILL_MD, bound, "The PRD and the requirement ADRs in `requirement_adrs` bind the mockup.")
    _states(SKILL_MD, bound, "contradicts a settled point")
    _states(SKILL_MD, bound, "make no edit for it")
    _states(SKILL_MD, bound, "cite its id")
    _states(SKILL_MD, bound, "step 5")
    _states(SKILL_MD, "## Steps", "Keep `spec_dir`, `prd`, `requirement_adrs`,")
    _states(SKILL_MD, "## Steps", 'by "Bound to the PRD"')
    _states(SKILL_MD, "### In lavish", 'check it by "Bound to the PRD"')
    _states(SKILL_MD, "### In chat", 'check it by "Bound to the PRD"')


# lavish (0.1.86) annotates only the file it opened, refuses a load with a changed query, and drops the hash when it
# reloads after an edit; window.name survives that reload (proved in a scratch lavish session)

def test_the_mockup_is_1_file_that_routes_by_its_hash():
    routes = "## Screens and routes"
    _states(MOCKUP_MD, "# Mockup rules", "1 self-contained HTML file in the `prototype/` folder")
    _states(MOCKUP_MD, "# Mockup rules", "per screen in the", present=False)
    _states(MOCKUP_MD, routes, "Route each screen by the hash: `#/<screen>`")
    _states(MOCKUP_MD, routes, "Never read or write `location.search` or `location.pathname`.")
    _states(MOCKUP_MD, routes, "Never link to another file")
    _states(MOCKUP_MD, routes, "Keep the route in `window.name` at each render")
    _states(MOCKUP_MD, routes, "An unknown route shows the entry screen.")
    _states(MOCKUP_MD, "## Regions", "Start each `id` with its screen")
    _states(MOCKUP_MD, "## Variants", "`variant=<name>` parameter of the hash route")
    _states(SKILL_MD, "## Steps", "merge the screens and their edits into 1 file")
    _states(SKILL_MD, "## Notes loop", "all in the 1 file")
    _states(HOME / "PROTOTYPE-FORMAT.md", "## Screens table", "`prototype/orders.html#/detail`")
    _states(HOME / "PROTOTYPE-FORMAT.md", "## Checks at settle", "`page-leave`")


def test_every_verb_the_guides_name_exists():
    """Each `<script> <verb>` the guides name is a `cmd_<verb>` of that script; the notes loop calls `wait`."""
    scripts = HOME / "scripts"
    named = re.findall(r"(\w+)\.py\"? ([\w-]+)", _text(SKILL_MD) + _text(MOCKUP_MD))
    assert ("mockup_show", "wait") in named, (f"input: SKILL.md + MOCKUP.md\nexpected: names mockup_show.py wait\n"
                                              f"actual: {sorted(set(named))}")
    for script, verb in named:
        if script == "parallel":  # the shared exchange of core/PARALLEL.md, at the plugin root
            choices = re.search(r"choices=\(([^)]*)\)", _text(PLUGIN / "scripts" / "parallel.py")).group(1)
            assert f'"{verb}"' in choices, f"input: parallel.py\nexpected: verb {verb}\nactual: {choices}"
            continue
        source = _text(scripts / f"{script}.py")
        assert re.search(rf"^def cmd_{verb}\(", source, re.M), (f"input: {script}.py\nexpected: def cmd_{verb}(\n"
                                                                f"actual: {re.findall(r'^def (cmd_\w+)', source, re.M)}")


# --- VR-004 (PRD AC-008, AC-020; SDD §8): only made-up rows, at most 50 per screen, an id on each region

def test_only_made_up_rows_at_most_50_per_screen():
    data = "## Made-up data"
    _states(MOCKUP_MD, data, "every row is made up")
    _states(MOCKUP_MD, data, "Use at most 50 rows per screen.")
    _states(MOCKUP_MD, data, "1 JSON script")
    _states(MOCKUP_MD, data, "never a record copied from the live app or its database")
    _states(MOCKUP_MD, "## Regions", "an `id` on every region the developer may note")
    _states(SKILL_MD, "## Steps", "made-up data")
    _states(SKILL_MD, "## Steps", "never copy a record")


# --- the live app: the run starts it only on a free address, and stops only what it started (SDD §7; D-7)

def test_live_app_starts_on_a_free_address_and_stops_only_what_the_run_started():
    _states(SKILL_MD, "## Steps", "already answers before the start: start no app")
    _states(SKILL_MD, "## Steps", "Stop only an app that step 2 of this run started")


def test_the_screen_check_comes_before_a_frontend_refusal():
    steps = _section(SKILL_MD, "## Steps")
    start = steps.split(_norm("2. **Anchor.**"))[0]
    gate, refusal = _norm('by "No screen, no mockup"'), _norm("`no-frontend`")
    message = (f"file: {SKILL_MD.name}\nsection: ## Steps, before step 2\n"
               f"expected: {gate!r} before {refusal!r}\nactual: {start[:600]!r}")
    assert gate in start, message
    assert refusal in start, message
    assert start.index(gate) < start.index(refusal), message
    cells = [cell.strip() for cell in start.split("|")]
    check, stop = _norm("first check for a screen"), _norm("Then")
    for code in ("no-frontend", "pick-frontend"):
        row = cells[cells.index(code) + 1] if code in cells else ""
        row_message = (f"file: {SKILL_MD.name}\nsection: ## Steps, step 1 refusal row {code}\n"
                       f"expected: {check!r} before {stop!r}\nactual: {row!r}")
        assert check in row and row.index(check) < row.index(stop), row_message


# --- an unchecked catalog card is a lead, not the look; fidelity catalog needs every card checked

def test_an_unchecked_catalog_card_is_a_lead_not_the_look():
    _states(SKILL_MD, "## Steps", "copy each checked card as it is")
    _states(SKILL_MD, "## Steps", "a card of `catalog_unchecked` is a lead, not the look")
    _states(HOME / "PROTOTYPE-FORMAT.md", "## Header", "every card of the catalog is checked")


def test_the_prototype_asks_for_a_running_app_when_the_config_starts_none():
    _states(SKILL_MD, "## Steps", "ask the developer once for the address of a running app")
    _states(SKILL_MD, "## Steps", "An address the developer gives is their app: start no app and stop none there")


# --- a note against a settled point gets an impact assessment, and a requirement change leaves with it;
# a mockup decision that implies data or behaviour names it for the design

def test_a_note_against_a_settled_point_gets_an_impact_assessment():
    bound = "## Bound to the PRD"
    _states(SKILL_MD, bound, "an impact assessment")
    _states(SKILL_MD, bound, "every acceptance criterion, ADR, worked example, validation and use case it touches or breaks")
    _states(SKILL_MD, bound, "what else must change")
    _states(SKILL_MD, bound, "a recommendation")
    _states(SKILL_MD, bound, "stop with `prd_change`")
    _states(SKILL_MD, bound, "the round 0 input of `/afkv2:grill-requirements`")
    _states(SKILL_MD, "## Steps", "| `prd_change` |")


def test_a_decision_that_implies_data_or_behaviour_names_it():
    _states(HOME / "PROTOTYPE-FORMAT.md", "## Sections", "`Implies:`")


# --- Each region of the mockup takes the component of the anchor, with all its parts, read at run time

def test_each_region_takes_the_anchor_component_with_all_its_parts():
    rule = "## Components of the anchor"
    _states(MOCKUP_MD, rule, "read at run time")
    _states(MOCKUP_MD, rule, "with every part of it")
    _states(MOCKUP_MD, rule, "never draw your own")
    _states(SKILL_MD, "## Steps", "the parts of each component")
    _states(SKILL_MD, "## Steps", "Component walk")
    _states(SKILL_MD, "## Steps", "drops a part of its anchor component")


# a mockup keeps help text in a tooltip, and marks each text for the reviewer in 1 style with a key

def test_help_text_sits_in_a_tooltip_and_reviewer_notes_have_their_own_style_and_key():
    section = "## Help text and notes to the reviewer"
    _states(MOCKUP_MD, section, "contextual tooltip")
    _states(MOCKUP_MD, section, "labels, values, states, error messages and empty states")
    _states(MOCKUP_MD, section, "`mockup-note`")
    _states(MOCKUP_MD, section, "`data-mockup-note-key`")
    _states(MOCKUP_MD, "# Mockup rules", "Help text and notes to the reviewer")

# each element that shows data holds every shape of that data, and the made-up data holds 1 record of each shape

def test_each_data_element_holds_every_shape_of_its_data():
    section = "## Data shapes"
    _states(MOCKUP_MD, section, "an empty value, 1 item, a long list, a long text, a large number and many rows")
    _states(MOCKUP_MD, section, "never cut a value without a way to read it all")
    _states(MOCKUP_MD, section, "at least 1 record of each shape")
    _states(SKILL_MD, "## Steps", "Data-shape walk")

# parallel mode (core/PARALLEL.md): a note on the look stays in the mockup; a note on behaviour goes to a live grill

def test_a_look_note_stays_in_the_mockup_and_a_behaviour_note_goes_to_a_live_grill():
    bound = "## Bound to the PRD"
    _states(SKILL_MD, bound, "changes only the look, the layout, a text or a UX detail")
    _states(SKILL_MD, bound, "It needs no grill")
    _states(SKILL_MD, bound, "In parallel mode, a grill of the same ticket is live")
    _states(SKILL_MD, "## Steps", "run `parallel-status`")
    _states(SKILL_MD, "## Notes loop", "run `take-settled` first")


def test_the_shown_the_committed_and_the_settled_mockup_are_1_file():
    _states(SKILL_MD, "## Steps", "Only this file is the mockup: a version that you build from parts elsewhere goes into it "
                                  "before you show it.")
    _states(SKILL_MD, "## Notes loop", "commit the mockup after each round of notes")
    _states(SKILL_MD, "## Steps", "Run `settle`. Its secret scan comes first; then it refuses `not-committed`: commit the files that it "
                                  "names, run `settle` again, and commit `INDEX.md`.")
