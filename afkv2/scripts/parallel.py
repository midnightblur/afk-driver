"""Parallel mode: the exchange between a live requirements grill and a prototype run of the same ticket.

The contract is in `core/PARALLEL.md`. The state is in `<afkv2 data folder>/parallel/<ticket key>/`: `grill.json` (the
live grill), `notes.jsonl` (the prototype notes, append-only), `read.json` (the notes the grill took) and `seen.json`
(the settled grill cards the prototype took).

`parallel.py join --ticket T --session S`: the grill of session S is live.
`parallel.py leave --ticket T`: the grill ended.
`parallel.py status --ticket T`: `{grill_live, session, seen_at, notes, unread}`.
`parallel.py note --ticket T --text-file F`: appends the prototype note in F; refuses `no-grill` with no live grill.
`parallel.py take-notes --ticket T`: the notes the grill has not taken, then marks them taken.
`parallel.py take-settled --ticket T --log L`: the `Settled` rows of grill log L whose card the prototype has not
taken, then marks them taken. The first call is the baseline: it marks every row taken and answers none.

Every answer is 1 JSON object: `{"ok": true, ...}` or `{"ok": false, "error": {"code", "reason"}}`; exit 0 is ok,
1 is refused, 2 is unreadable input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import sys
from datetime import datetime, timedelta, timezone
from pathlib import Path

FOLDER = "parallel"
STALE = timedelta(hours=24)  # a grill that took no note for 24 hours counts as gone, also with no `leave`
TICKET = re.compile(r"[A-Za-z0-9][A-Za-z0-9._-]*")
SETTLED_ROW = re.compile(r"^- Settled: (?P<text>.*) · card (?P<card>\S+)$")


class Refusal(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code, self.reason = code, reason


def data_folder():
    """The afkv2 data folder, as `afkv2_config.data_folder` names it; this script stands alone, so a skill imports it."""
    if not os.environ.get("LOCALAPPDATA"):
        raise Refusal("no-data-folder", "LOCALAPPDATA is not set; the afkv2 data folder is %LOCALAPPDATA%\afkv2")
    return Path(os.environ["LOCALAPPDATA"]) / "afkv2"


def exit_code(answer):
    if answer.get("ok"):
        return 0
    return 2 if answer["error"]["code"] in ("unreadable", "no-data-folder", "usage") else 1


def _now():
    return datetime.now(timezone.utc)


def _folder(ticket):
    if not TICKET.fullmatch(ticket or ""):
        raise Refusal("bad-ticket", f"not a ticket key: {ticket!r}")
    return data_folder() / FOLDER / ticket


def _read(path, default):
    try:
        return json.loads(path.read_text("utf-8"))
    except FileNotFoundError:
        return default
    except (OSError, ValueError) as error:
        raise Refusal("unreadable", f"{path}: {error}") from None


def _write(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_suffix(".tmp")
    temporary.write_text(json.dumps(value, ensure_ascii=False), "utf-8")
    temporary.replace(path)


def _notes(folder):
    path = folder / "notes.jsonl"
    if not path.is_file():
        return []
    return [json.loads(line) for line in path.read_text("utf-8").splitlines() if line.strip()]


def grill_live(ticket):
    """(live, the grill record) of the ticket."""
    record = _read(_folder(ticket) / "grill.json", None)
    if not record or record.get("left"):
        return False, record
    seen = datetime.fromisoformat(record["seen_at"])
    return _now() - seen < STALE, record


def unread_notes(ticket):
    """The notes of the ticket that the grill has not taken."""
    folder = _folder(ticket)
    taken = set(_read(folder / "read.json", []))
    return [note for note in _notes(folder) if note["id"] not in taken]


def join(ticket, session):
    stamp = _now().isoformat()
    _write(_folder(ticket) / "grill.json", {"session": session, "joined_at": stamp, "seen_at": stamp})
    return {"ok": True, "grill_live": True, "session": session}


def leave(ticket):
    path = _folder(ticket) / "grill.json"
    record = _read(path, None)
    if record:
        _write(path, {**record, "left": _now().isoformat()})
    return {"ok": True, "grill_live": False}


def status(ticket):
    live, record = grill_live(ticket)
    return {"ok": True, "grill_live": live, "session": (record or {}).get("session"),
            "seen_at": (record or {}).get("seen_at"), "notes": len(_notes(_folder(ticket))),
            "unread": len(unread_notes(ticket))}


def note(ticket, text):
    if not text.strip():
        raise Refusal("bad-payload", "the note file is empty")
    live, _ = grill_live(ticket)
    if not live:
        raise Refusal("no-grill", "no live grill of this ticket takes the note: the prototype keeps the PRD binding")
    folder = _folder(ticket)
    entry = {"id": f"P-{len(_notes(folder)) + 1}", "at": _now().isoformat(), "text": text.strip()}
    folder.mkdir(parents=True, exist_ok=True)
    with (folder / "notes.jsonl").open("a", encoding="utf-8") as handle:
        handle.write(json.dumps(entry, ensure_ascii=False) + "\n")
    return {"ok": True, "id": entry["id"]}


def take_notes(ticket):
    folder = _folder(ticket)
    fresh = unread_notes(ticket)
    _write(folder / "read.json", [note["id"] for note in _notes(folder)])
    record = _read(folder / "grill.json", None)
    if record and not record.get("left"):
        _write(folder / "grill.json", {**record, "seen_at": _now().isoformat()})
    return {"ok": True, "notes": fresh}


def take_settled(ticket, log):
    folder = _folder(ticket)
    try:
        lines = Path(log).read_text("utf-8").replace("\r\n", "\n").split("\n")
    except OSError as error:
        raise Refusal("unreadable", f"{log}: {error}") from None
    first = not (folder / "seen.json").is_file()
    seen = set(_read(folder / "seen.json", []))
    rows = [match.groupdict() for match in map(SETTLED_ROW.match, lines) if match]
    fresh = [] if first else [row for row in rows if row["card"] not in seen]
    _write(folder / "seen.json", sorted(seen | {row["card"] for row in rows}))
    return {"ok": True, "baseline": first, "settled": fresh}


def main(argv):
    parser = argparse.ArgumentParser(prog="parallel.py", add_help=False)
    parser.add_argument("verb", choices=("join", "leave", "status", "note", "take-notes", "take-settled"))
    parser.add_argument("--ticket", required=True)
    parser.add_argument("--session")
    parser.add_argument("--text-file")
    parser.add_argument("--log")
    try:
        args = parser.parse_args(argv)
    except SystemExit:
        return {"ok": False, "error": {"code": "usage", "reason": "parallel.py <verb> --ticket T [...]; see the docstring"}}
    try:
        if args.verb == "join":
            if not args.session:
                raise Refusal("usage", "join needs --session")
            return join(args.ticket, args.session)
        if args.verb == "leave":
            return leave(args.ticket)
        if args.verb == "status":
            return status(args.ticket)
        if args.verb == "note":
            if not args.text_file:
                raise Refusal("usage", "note needs --text-file")
            try:
                text = Path(args.text_file).read_text("utf-8")
            except OSError as error:
                raise Refusal("unreadable", f"{args.text_file}: {error}") from None
            return note(args.ticket, text)
        if args.verb == "take-notes":
            return take_notes(args.ticket)
        if not args.log:
            raise Refusal("usage", "take-settled needs --log")
        return take_settled(args.ticket, args.log)
    except Refusal as refusal:
        return {"ok": False, "error": {"code": refusal.code, "reason": refusal.reason}}


if __name__ == "__main__":
    sys.stdout.reconfigure(encoding="utf-8")
    answer = main(sys.argv[1:])
    print(json.dumps(answer, ensure_ascii=False))
    sys.exit(exit_code(answer))
