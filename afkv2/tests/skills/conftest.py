"""A design round of a test holds the living design that the build demands (DRAFT.md "Sections", `design-missing`).

`living_design` adds to a round input only the living sections the page lacks after it, so a test that is not about
the living design builds its rounds as before. A test of the rule itself calls `build_design_round.original`.
"""

from __future__ import annotations

import copy
import json
import sys
from pathlib import Path

import pytest

SKILLS = Path(__file__).resolve().parents[2] / "skills"
for folder in (SKILLS / "propose-solution" / "scripts", SKILLS / "use-lavish" / "scripts"):
    if str(folder) not in sys.path:
        sys.path.insert(0, str(folder))

import design_round  # noqa: E402

DATA_SHAPE = {"type": "diagram", "props": {"caption": "the order shape", "text": "erDiagram\n  ORDER { int id PK }"}}
LIVING = {
    "sec-system": {"id": "sec-system", "title": "Whole system", "state": "current", "change": {
        "cause": "finding", "text": "drafted"}, "body": {
        "type": "graph", "props": {"nodes": [{"id": "n-orders", "label": "Orders"}]},
        "children": [{"type": "text", "props": {"text": "what passes", "label": "What to see"}}]}},
    "sec-l3": {"id": "sec-l3", "title": "L3 Data Architecture", "state": "current", "change": {
        "cause": "finding", "text": "drafted"}, "body": {
        "type": "table", "props": {"columns": ["Shape", "Now", "Proposed", "Change"],
                                   "rows": [["order", DATA_SHAPE, DATA_SHAPE, "kept"]]},
        "children": [{"type": "text", "props": {"text": "the order shape", "label": "What to see"}},
                     {"type": "text", "props": {"text": "One table.", "label": "Summary"}}]}},
}


def living_design(doc_path, round_input, replace=False):
    """The round input with each living section the page lacks after the round, placed in catalog order."""
    if not isinstance(round_input, dict) or not isinstance(round_input.get("items", []), list):
        return round_input
    path = Path(doc_path)
    doc = json.loads(path.read_text("utf-8")) if path.exists() else {"rounds": []}
    if doc.get("schema") not in (None, "afkv2.page/2") and round_input.get("upgrade") is not True:
        return round_input
    if replace and doc["rounds"]:
        doc = {**doc, "rounds": doc["rounds"][:-1]}
    items = []
    for raw in round_input.get("items") or []:
        key = raw.get("aspect") if isinstance(raw, dict) else None
        items.append({"node": design_round.node_id("aspect", key)} if isinstance(key, str) else {})
    sent = round_input.get("sections") if isinstance(round_input.get("sections"), list) else []
    missing = design_round._missing_design(doc, items, sent)
    if not missing:
        return round_input
    added = []
    for sid in missing:
        entry = copy.deepcopy(LIVING[sid])
        entry["after"] = None if sid == "sec-system" else "sec-system"
        added.append(entry)
    return {**round_input, "sections": [*added, *sent]}


@pytest.fixture(autouse=True)
def living_design_rounds(monkeypatch):
    original = getattr(design_round.build_design_round, "original", design_round.build_design_round)

    def build(doc_path, session, round_input, replace=False, links=None, ticket=None):
        return original(doc_path, session, living_design(doc_path, round_input, replace), replace, links, ticket)

    build.original = original
    monkeypatch.setattr(design_round, "build_design_round", build)
