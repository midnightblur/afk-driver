"""The input of link-put, the same on every tracker: the ticket key, the url of the change and its title."""

from __future__ import annotations

from urllib.parse import urlparse

from .envelope import Refusal, need

FIRST_LINE = "afkv2 change "


def request(payload):
    """(key, url, title). Checks only what needs no tracker call."""
    key, url, title = need(payload, "key"), need(payload, "url"), need(payload, "title")
    parsed = urlparse(url) if isinstance(url, str) else None
    if not parsed or parsed.scheme not in ("http", "https") or not parsed.netloc or any(c.isspace() for c in url):
        raise Refusal("bad-payload", f"`url` must be an http or https url with no space, not {url!r}")
    if not isinstance(title, str) or not title.strip():
        raise Refusal("bad-payload", "`title` must be a text that is not blank")
    return str(key), url, " ".join(title.split())


def marker(url):
    """The first line of the change comment on a tracker with no link object: one comment per change url."""
    return FIRST_LINE + url
