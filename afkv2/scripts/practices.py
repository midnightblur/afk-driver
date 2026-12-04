"""The practices of a repository: the one reader and writer of the `## Practices` section of its AGENTS.md files.

The format is in `core/PRACTICES.md`. Run from inside the repository, in the worktree of the branch.

`practices.py find [--path P ...]`: with no path, every practice of every AGENTS.md of the repository; with paths,
only the AGENTS.md files from the repository root down to the folder of each path. Writes nothing.
`practices.py add`: 1 JSON object on stdin, `{folder, name, applies, rule, example, doc, card}`. Writes the entry into
`<folder>/AGENTS.md` only when card `card` of page document `doc` holds the developer's sign mark and shows the name
and the rule. Creates the file or the section when missing. Commits nothing.

Every answer is 1 JSON object: `{"ok": true, ...}` or `{"ok": false, "error": {"code", "reason"}}`; exit 0 is ok,
1 is refused, 2 is unreadable input.
"""

from __future__ import annotations

import json
import re
import subprocess
import sys
from pathlib import Path

PLUGIN = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(PLUGIN / "skills" / "use-lavish" / "scripts"))

import round_document  # noqa: E402

FILE = "AGENTS.md"
SECTION = "## Practices"
FIELDS = ("applies", "rule", "example")
LABELS = {"applies": "Applies", "rule": "Rule", "example": "Example"}
EXAMPLE = re.compile(r"`?([^`:]+):(\d+)`?")
UNREADABLE = ("bad-payload", "usage")


class Refusal(Exception):
    def __init__(self, code, reason):
        super().__init__(reason)
        self.code, self.reason = code, reason


def repo_root(start):
    run = subprocess.run(["git", "rev-parse", "--show-toplevel"], cwd=start, capture_output=True, text=True,
                         encoding="utf-8", timeout=60)
    if run.returncode != 0:
        raise Refusal("no-repository", f"{start} is not inside a git repository")
    return Path(run.stdout.strip()).resolve()


def _agents_files(root):
    run = subprocess.run(["git", "ls-files", "--cached", "--others", "--exclude-standard", "--", f"*{FILE}", FILE],
                         cwd=root, capture_output=True, text=True, encoding="utf-8", timeout=60)
    names = {line for line in run.stdout.splitlines() if Path(line).name == FILE and (root / line).is_file()}
    return sorted(names, key=lambda name: (name.count("/"), name))


def parse(text):
    """The entries of the `## Practices` section: `### <name>`, then 1 `- Label: value` line per field."""
    entries, inside, current = [], False, None
    for line in text.splitlines():
        if line.startswith("## "):
            inside = line.strip() == SECTION
            current = None
            continue
        if not inside:
            continue
        if line.startswith("### "):
            current = {"name": line[4:].strip(), **{field: "" for field in FIELDS}}
            entries.append(current)
            continue
        found = re.match(r"- (Applies|Rule|Example):\s*(.*)", line.strip())
        if current is not None and found:
            field = {label: field for field, label in LABELS.items()}[found.group(1)]
            value = found.group(2).strip()
            current[field] = value.strip("`") if field == "example" else value
    return entries


def find(start, paths=()):
    root = repo_root(start)
    files = _agents_files(root)
    if paths:
        folders = set()
        for raw in paths:
            target = (Path(start) / raw).resolve()
            if root != target and root not in target.parents:
                raise Refusal("bad-path", f"{raw} is outside the repository")
            folder = target if target.is_dir() else target.parent
            while True:
                folders.add(folder.relative_to(root).as_posix())
                if folder == root:
                    break
                folder = folder.parent
        files = [name for name in files if Path(name).parent.as_posix() in folders]
    practices = []
    for name in files:
        for item in parse((root / name).read_text("utf-8")):
            practices.append({**item, "file": name})
    return {"ok": True, "root": str(root), "read": files, "practices": practices}


def _signed_card(doc, card):
    items = [item for rnd in round_document.read_json(Path(doc)).get("rounds", []) for item in rnd.get("items", [])
             if item.get("id") == card]
    if not items or not round_document.holds_sign_mark(items[-1]):
        raise Refusal("no-sign", f"card {card} holds no sign mark of the developer: nothing was written")
    return items[-1]


def _shown(card, value):
    words = lambda text: " ".join(str(text).split())  # noqa: E731
    return words(value) in words(json.dumps({"t": card.get("title"), "b": card.get("body")}, ensure_ascii=False)
                                 .replace("\\n", " "))


def _entry_text(fields, newline):
    lines = [f"### {fields['name']}"] + [f"- {LABELS[field]}: " + (f"`{fields[field]}`" if field == "example"
                                                                    else fields[field]) for field in FIELDS]
    return newline.join(lines) + newline


def add(start, payload):
    missing = [key for key in ("folder", "name", *FIELDS, "doc", "card") if not str(payload.get(key) or "").strip()]
    if missing:
        raise Refusal("bad-payload", f"missing: {', '.join(missing)}")
    fields = {key: " ".join(str(payload[key]).split()) for key in ("name", *FIELDS)}
    root = repo_root(start)
    folder = (root / payload["folder"]).resolve()
    if root != folder and root not in folder.parents:
        raise Refusal("bad-folder", f"{payload['folder']} is outside the repository")
    if not folder.is_dir():
        raise Refusal("bad-folder", f"{payload['folder']} is no folder of the repository")
    found = EXAMPLE.fullmatch(fields["example"])
    example = (root / found.group(1)).resolve() if found else None
    if not found or not example.is_file() or root not in example.parents:
        raise Refusal("bad-example", f"{fields['example']} names no file of the repository as <path>:<line>")
    if not 1 <= int(found.group(2)) <= len(example.read_text("utf-8", errors="replace").splitlines()):
        raise Refusal("bad-example", f"{found.group(1)} has no line {found.group(2)}")
    fields["example"] = f"{example.relative_to(root).as_posix()}:{found.group(2)}"
    card = _signed_card(payload["doc"], payload["card"])
    unshown = [key for key in ("name", "rule") if not _shown(card, fields[key])]
    if unshown:
        raise Refusal("not-signed-text", f"card {payload['card']} does not show the {' and the '.join(unshown)}: "
                                         "show the exact entry on the page and ask again")
    target = folder / FILE
    created = not target.is_file()
    text = "" if created else target.read_bytes().decode("utf-8")
    if any(item["name"].lower() == fields["name"].lower() for item in parse(text)):
        raise Refusal("duplicate", f"{target.relative_to(root).as_posix()} already holds the practice {fields['name']}")
    newline = "\r\n" if "\r\n" in text else "\n"
    target.write_bytes(_insert(text, _entry_text(fields, newline), newline).encode("utf-8"))
    return {"ok": True, "file": target.relative_to(root).as_posix(), "created": created, "entry": fields}


def _insert(text, entry, newline):
    lines = text.splitlines(keepends=True)
    start = next((index for index, line in enumerate(lines) if line.strip() == SECTION), None)
    if start is None:
        body = text if not text or text.endswith(("\n", "\r\n")) else text + newline
        gap = newline if body else ""
        return f"{body}{gap}{SECTION}{newline}{newline}{entry}"
    end = next((index for index in range(start + 1, len(lines)) if lines[index].startswith("## ")), len(lines))
    head = lines[:end]
    while head and not head[-1].strip():
        head.pop()
    if head and not head[-1].endswith(("\n", "\r\n")):
        head[-1] += newline
    tail = lines[end:]
    return "".join(head) + newline + entry + (newline if tail else "") + "".join(tail)


def main(argv):
    try:
        if not argv or argv[0] not in ("find", "add"):
            raise Refusal("usage", "practices.py find [--path P ...] | add (JSON on stdin)")
        if argv[0] == "find":
            rest, paths = argv[1:], []
            while rest:
                if rest[0] != "--path" or len(rest) < 2:
                    raise Refusal("usage", f"unknown argument {rest[0]}")
                paths.append(rest[1])
                rest = rest[2:]
            answer = find(Path.cwd(), paths)
        else:
            try:
                payload = json.loads(sys.stdin.read() or "null")
            except json.JSONDecodeError as error:
                raise Refusal("bad-payload", f"stdin is no JSON: {error}") from None
            if not isinstance(payload, dict):
                raise Refusal("bad-payload", "stdin must hold 1 JSON object")
            answer = add(Path.cwd(), payload)
    except Refusal as refusal:
        answer = {"ok": False, "error": {"code": refusal.code, "reason": refusal.reason}}
    except OSError as error:
        answer = {"ok": False, "error": {"code": "io-error", "reason": f"{type(error).__name__}: {error}"}}
    print(json.dumps(answer, ensure_ascii=False))
    if answer["ok"]:
        return 0
    return 2 if answer["error"]["code"] in UNREADABLE else 1


if __name__ == "__main__":
    sys.exit(main(sys.argv[1:]))
