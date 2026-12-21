"""Make each reference in page text a link that opens in a new tab: a ticket, a forge change, a commit.

`session.links` holds one URL template per kind, with `{id}` where the reference goes:

  issue   `#123`
  change  `!123`, and `#123` or `!123` after "PR", "MR", "pull request" or "merge request"
  ticket  `ABC-123`, only for a project key in `projects`
  commit  7 to 40 hex characters after "commit" or "sha", and 40 hex characters alone

`session.links.titles` maps a reference as the text writes it (`ABC-123`, `#123`, `!123`; `PR #123` takes the
title of `!123` first) to its title: the
link shows it on hover through the tooltip layer (`tips.js`). A reference with no title gets no hover text.
Another key of `titles`, such as a requirement id `AC-019` or `ADR-0004`, needs no template: it shows its title on
hover, with no link.

A kind with no template stays text. Only text between tags changes, so ids and attributes keep their
bytes. Text in a link, code, a script, a style, a form control, a fold label or an SVG stays text, and so
does a URL written in text: `https://host/browse/ABC-123` keeps its key as text.

Each link carries `data-lavish-action`. lavish catches every click in its note mode and opens the note
composer instead; it lets a click on an element inside `[data-lavish-action]` through, so the link opens.

`link_cards` links each card id in page text to that card, outside headings and outside the card itself.
"""

from __future__ import annotations

import re
from html import escape

SKIPPED = {"a", "button", "code", "label", "option", "pre", "script", "select", "style", "summary", "svg", "textarea"}
TAG = re.compile(r"(<[^>]*>)")
TAG_NAME = re.compile(r"<(/?)([A-Za-z][\w-]*)")
CHANGE_WORDS = r"(?i:\b(?:PR|MR|pull request|merge request)\s+)"
COMMIT_WORDS = r"(?i:\b(?:commits?|sha)\b:?\s+)"
# Text is escaped: a URL also ends at an escaped quote or angle bracket.
URL = re.compile(r"(https?://(?:(?!&quot;|&#x27;|&lt;|&gt;)[^\s<>\"'])+)")
LINK = ('<a class="afkv2-ref" href="{}" target="_blank" rel="noopener noreferrer" '
        'data-lavish-action="afkv2-ref">{}</a>')
TITLED_LINK = ('<a class="afkv2-ref afkv2-tip" href="{}" target="_blank" rel="noopener noreferrer" '
               'data-lavish-action="afkv2-ref" data-afkv2-tip="{}">{}</a>')
REQUIREMENT = '<span class="afkv2-req afkv2-tip" data-afkv2-tip="{}">{}</span>'
REQUIREMENT_KEY = re.compile(r"[A-Z][A-Z0-9]*-\d+")
CARD_LINK = '<a class="afkv2-card-link" href="#{0}" data-lavish-action="afkv2-card-link">{0}</a>'
HEADINGS = {"h1", "h2", "h3", "h4", "title"}
CARD_OPEN = re.compile(r'<article\b[^>]*\bdata-afkv2-item="([^"]+)"')


def _pattern(links: dict) -> re.Pattern | None:
    parts = []
    if links.get("change"):
        parts.append(rf"(?P<cw>{CHANGE_WORDS})(?P<cr>[#!]\d+)\b")
        parts.append(r"(?<![\w!&])(?P<c>!\d+)\b")
    if links.get("issue"):
        parts.append(r"(?<![\w/&#])(?P<i>#\d+)\b")
    projects = [p for p in links.get("projects") or [] if p]
    if links.get("ticket") and projects:
        keys = "|".join(re.escape(p) for p in sorted(projects, key=len, reverse=True))
        parts.append(rf"(?<![\w-])(?P<t>(?:{keys})-\d+)(?![\w-])")
    linked = projects if links.get("ticket") else []
    required = [key for key in links.get("titles") or {} if REQUIREMENT_KEY.fullmatch(key)
                and key.rsplit("-", 1)[0] not in linked]
    if required:
        names = "|".join(re.escape(key) for key in sorted(required, key=len, reverse=True))
        parts.append(rf"(?<![\w-])(?P<q>{names})(?![\w-])")
    if links.get("commit"):
        parts.append(rf"(?P<kw>{COMMIT_WORDS})(?P<k>[0-9a-f]{{7,40}})(?![\w-])")
        parts.append(r"(?<![\w-])(?P<f>[0-9a-f]{40})(?![\w-])")
    return re.compile("|".join(parts)) if parts else None


def _href(template: str, reference: str) -> str:
    return escape(template.replace("{id}", reference.lstrip("#!")))


def _replace(links: dict):
    titles = links.get("titles") or {}

    def anchor(kind: str, reference: str, title_key: str | None = None) -> str:
        title = titles.get(title_key or reference)
        if title:
            return TITLED_LINK.format(_href(links[kind], reference), escape(title), reference)
        return LINK.format(_href(links[kind], reference), reference)

    def link(match: re.Match) -> str:
        found = match.groupdict()
        if found.get("cr"):
            # "MR #5" is change 5: its title is the one of `!5`, else of `#5` (one number space on GitHub).
            number = found["cr"].lstrip("#!")
            return found["cw"] + anchor("change", found["cr"], "!" + number if "!" + number in titles else None)
        if found.get("q"):
            return REQUIREMENT.format(escape(titles[found["q"]]), found["q"])
        for group, kind in (("c", "change"), ("i", "issue"), ("t", "ticket"), ("f", "commit")):
            if found.get(group):
                return anchor(kind, found[group])
        return found["kw"] + anchor("commit", found["k"])
    return link


def linkify(html: str, links: dict | None) -> str:
    """The same HTML with every reference in its text linked; without `links` the same bytes."""
    pattern = _pattern(links or {})
    if pattern is None:
        return html
    replace, depth, out = _replace(links), 0, []
    for index, part in enumerate(TAG.split(html)):
        if index % 2:
            depth = _skip_depth(part, depth, SKIPPED)
            out.append(part)
        else:
            out.append(part if depth or not part else _outside_urls(part, lambda text: pattern.sub(replace, text)))
    return "".join(out)


def _outside_urls(text: str, change) -> str:
    """`change` applied to the text between the URLs in `text`; each URL keeps its bytes."""
    return "".join(piece if index % 2 else change(piece) for index, piece in enumerate(URL.split(text)))


def _skip_depth(part: str, depth: int, skipped: set[str]) -> int:
    tag = TAG_NAME.match(part)
    if tag and tag.group(2).lower() in skipped and not part.endswith("/>"):
        return max(depth + (-1 if tag.group(1) else 1), 0)
    return depth


def link_cards(html: str, ids) -> str:
    """The same HTML with each card id in its text a link to that card. A card's own text keeps its id
    as text; an id with no card stays text. An id of letters only or with no letter stays text: it reads as a
    plain word or number. A match never starts inside an entity such as `&#x27;`."""
    names = sorted({escape(i) for i in ids if not i.isalpha() and any(c.isalpha() for c in i)},
                   key=len, reverse=True)
    if not names:
        return html
    pattern = re.compile(r"(?<![\w.&#-])(" + "|".join(re.escape(name) for name in names) + r")(?![\w-])")
    skipped, depth, cards, out = SKIPPED | HEADINGS, 0, [], []
    for index, part in enumerate(TAG.split(html)):
        if index % 2:
            opened = CARD_OPEN.match(part)
            if opened:
                cards.append(opened.group(1))
            elif part.startswith("</article") and cards:
                cards.pop()
            depth = _skip_depth(part, depth, skipped)
            out.append(part)
        elif depth or not part:
            out.append(part)
        else:
            out.append(_outside_urls(part, lambda text: pattern.sub(
                lambda m: m.group(1) if m.group(1) in cards else CARD_LINK.format(m.group(1)), text)))
    return "".join(out)
