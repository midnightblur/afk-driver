"""parallel.py: a live requirements grill and a prototype run of the same ticket exchange notes and settled points at
each round (core/PARALLEL.md)."""

from __future__ import annotations

import json
import os
import subprocess
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPT = PLUGIN / "scripts" / "parallel.py"
TICKET = "ABC-12"

LOG = """# Grill log — ABC-12

## Requirements grill

- Session: s-1 · page document pages/grill-s-1.json
- Settled: The approver list allows 3 levels · settled by mark agree R2 · card R2-c1
- Open: The cap on vendors · card R2-c2
- Settled: A threshold names 1 currency · decided-by agent R3 · accepted 2026-01-02 · A: cited · reverse: easy · card R3-c4
"""


def run(*args):
    done = subprocess.run([sys.executable, str(SCRIPT), *args], capture_output=True, text=True, encoding="utf-8",
                          env={**os.environ}, stdin=subprocess.DEVNULL, timeout=60)
    answer = json.loads(done.stdout)
    assert done.returncode == (0 if answer["ok"] else 1 if answer["error"]["code"] not in ("unreadable", "usage") else 2)
    return answer


def note_file(tmp_path, text):
    path = tmp_path / "note.md"
    path.write_text(text, "utf-8")
    return str(path)


def test_with_no_live_grill_a_note_is_refused_and_the_prototype_keeps_the_prd(tmp_path):
    assert run("status", "--ticket", TICKET)["grill_live"] is False
    assert run("note", "--ticket", TICKET, "--text-file", note_file(tmp_path, "Show +N more"))["error"]["code"] == "no-grill"


def test_the_grill_takes_each_note_once_and_the_status_counts_the_unread(tmp_path):
    run("join", "--ticket", TICKET, "--session", "s-1")
    assert run("note", "--ticket", TICKET, "--text-file", note_file(tmp_path, "Allow 5 levels\nimpact: AC-3"))["id"] == "P-1"
    assert run("note", "--ticket", TICKET, "--text-file", note_file(tmp_path, "Vendors by company"))["id"] == "P-2"
    status = run("status", "--ticket", TICKET)
    assert (status["grill_live"], status["session"], status["notes"], status["unread"]) == (True, "s-1", 2, 2)
    taken = run("take-notes", "--ticket", TICKET)["notes"]
    assert [(note["id"], note["text"]) for note in taken] == [("P-1", "Allow 5 levels\nimpact: AC-3"), ("P-2", "Vendors by company")]
    assert run("take-notes", "--ticket", TICKET)["notes"] == []
    run("note", "--ticket", TICKET, "--text-file", note_file(tmp_path, "Third"))
    assert [note["id"] for note in run("take-notes", "--ticket", TICKET)["notes"]] == ["P-3"]


def test_a_grill_that_left_or_went_quiet_for_a_day_is_not_live(tmp_path):
    run("join", "--ticket", TICKET, "--session", "s-1")
    run("leave", "--ticket", TICKET)
    assert run("status", "--ticket", TICKET)["grill_live"] is False
    run("join", "--ticket", TICKET, "--session", "s-2")
    record = Path(os.environ["LOCALAPPDATA"]) / "afkv2" / "parallel" / TICKET / "grill.json"
    old = (datetime.now(timezone.utc) - timedelta(hours=25)).isoformat()
    record.write_text(json.dumps({"session": "s-2", "joined_at": old, "seen_at": old}), "utf-8")
    assert run("status", "--ticket", TICKET)["grill_live"] is False
    run("take-notes", "--ticket", TICKET)
    assert run("status", "--ticket", TICKET)["grill_live"] is True


def test_the_prototype_takes_each_settled_grill_card_once(tmp_path):
    log = tmp_path / "GRILL-LOG.md"
    log.write_text(LOG, "utf-8")
    log.write_text(LOG.split("- Settled: A threshold")[0], "utf-8")
    baseline = run("take-settled", "--ticket", TICKET, "--log", str(log))
    assert (baseline["baseline"], baseline["settled"]) == (True, [])
    log.write_text(LOG, "utf-8")
    first = run("take-settled", "--ticket", TICKET, "--log", str(log))
    assert first["baseline"] is False and [row["card"] for row in first["settled"]] == ["R3-c4"]
    assert first["settled"][0]["text"].startswith("A threshold names 1 currency")
    assert run("take-settled", "--ticket", TICKET, "--log", str(log))["settled"] == []
    log.write_text(LOG.replace("- Open: The cap on vendors · card R2-c2",
                               "- Settled: The cap on vendors is 10 · settled by note R4 · reading: 10 · card R2-c2"), "utf-8")
    assert [row["card"] for row in run("take-settled", "--ticket", TICKET, "--log", str(log))["settled"]] == ["R2-c2"]


def test_a_bad_ticket_key_is_refused():
    assert run("status", "--ticket", "../x")["error"]["code"] == "bad-ticket"
