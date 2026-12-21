"""What changed in a card that carries an earlier card: the text of its body compared with the body of each card it
carries, by passage. A passage is a sentence inside 1 text run of the rendered HTML; ids differ between rounds, so the
text is the only common ground.

`passages(html)` lists the passages of a rendered body. `marked(html, old)` wraps each passage that no carried card
holds in a highlight, and gives a code block whose text no carried card holds the new-block attribute; inline SVG
is never compared. The page computes it at each build from the round document, so no round changes.
"""

from __future__ import annotations

import re
from html import unescape

TOKEN = re.compile(r"(<!--.*?-->|<[^>]*>)", re.S)
TAG = re.compile(r"<\s*(/?)\s*([A-Za-z][\w-]*)([^>]*)>")
# Text inside these is never split: a script, a style, a picture, a text box, and a code block that the highlighter
# rewrites at load (`shell/highlight/run.js` sets its innerHTML), so a wrapper inside it would be lost.
OPAQUE = {"script", "style", "svg", "textarea", "pre"}
LANG_CODE = "data-afkv2-lang"
SENTENCE_END = re.compile(r"(?<=[.!?])(\s+)")
WORD = re.compile(r"\w")
NEW_OPEN, NEW_CLOSE = '<mark class="afkv2-new">', "</mark>"
NEW_BLOCK = ' data-afkv2-new="1"'


def _norm(text: str) -> str:
    return " ".join(unescape(text).split())


def _walk(html: str):
    """(kind, piece, opaque name) per token: kind `tag`, `text` or `opaque` (the whole of an opaque element)."""
    tokens = TOKEN.split(html)
    i = 0
    while i < len(tokens):
        piece = tokens[i]
        tag = TAG.fullmatch(piece) if piece.startswith("<") else None
        name = tag.group(2).lower() if tag else ""
        opaque = tag and not tag.group(1) and not piece.rstrip(">").endswith("/") and (
            name in OPAQUE or (name == "code" and LANG_CODE in tag.group(3)))
        if opaque:
            depth, j = 1, i + 1
            while j < len(tokens) and depth:
                inner = TAG.fullmatch(tokens[j]) if tokens[j].startswith("<") else None
                if inner and inner.group(2).lower() == name:
                    depth += -1 if inner.group(1) else 1
                j += 1
            yield "opaque", "".join(tokens[i:j]), name
            i = j
            continue
        yield ("tag" if piece.startswith("<") else "text"), piece, ""
        i += 1


def _split(text: str) -> list[str]:
    return SENTENCE_END.split(text)


def _opaque_text(piece: str) -> str:
    return _norm(TOKEN.sub(" ", piece))


def _wrap_runs(parts: list[str], fresh: list[bool]) -> str:
    """The text run with each series of new passages, and the spaces between them, in 1 highlight."""
    out, i = [], 0
    while i < len(parts):
        if not fresh[i]:
            out.append(parts[i])
            i += 1
            continue
        j = i
        while j + 2 < len(parts) and fresh[j + 2] and not parts[j + 1].strip():
            j += 2
        run = "".join(parts[i:j + 1])
        lead, trail = len(run) - len(run.lstrip()), len(run.rstrip())
        out.append(f"{run[:lead]}{NEW_OPEN}{run[lead:trail]}{NEW_CLOSE}{run[trail:]}")
        i = j + 1
    return "".join(out)


def passages(html: str) -> list[str]:
    """The passages of a rendered body, in order: each sentence of each text run, and the text of each code block."""
    found = []
    for kind, piece, name in _walk(html):
        if kind == "text":
            found += [norm for part in _split(piece) if WORD.search(norm := _norm(part))]
        elif kind == "opaque" and name in ("pre", "code"):
            if WORD.search(text := _opaque_text(piece)):
                found.append(text)
    return found


def marked(html: str, old: set[str]) -> tuple[str, int]:
    """(the body with each passage that `old` lacks highlighted, the count of new passages)."""
    out, new = [], 0
    for kind, piece, name in _walk(html):
        if kind == "text":
            parts = _split(piece)
            fresh = [bool(WORD.search(norm := _norm(part))) and norm not in old for part in parts]
            new += sum(fresh)
            out.append(_wrap_runs(parts, fresh))
        elif kind == "opaque" and name in ("pre", "code") and WORD.search(text := _opaque_text(piece)) \
                and text not in old:
            out.append(re.sub(r"^<\s*\w+", lambda m: m.group(0) + NEW_BLOCK, piece, count=1))
            new += 1
        else:
            out.append(piece)
    return "".join(out), new


def compared(html: str, old_bodies: list[str]) -> tuple[str, int, int]:
    """(the marked body, the count of new passages, the count of passages of the carried cards that are gone)."""
    old = {p for body in old_bodies for p in passages(body)}
    body, new = marked(html, old)
    gone = len(old - set(passages(html)))
    return body, new, gone
