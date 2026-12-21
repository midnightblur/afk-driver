"""Jira Cloud REST v3: the client ported from v1, the reads, the publish verbs, the proof comment and the meeting
comments on it. No create or transition."""

from __future__ import annotations

import base64
import functools
import hashlib
import json
import mimetypes
import os
import re
import struct
import urllib.error
import urllib.parse
import urllib.request
from pathlib import Path
from typing import NamedTuple

from . import adf, change_link, meeting, proof, v1_facts
from .envelope import Refusal, code_for_status, need, ok

TIMEOUT_SECONDS = 60
CRED_KEYS = ("JIRA_BASE_URL", "JIRA_EMAIL", "JIRA_API_TOKEN")
CREDENTIAL_SERVER = "tracker"
BEGIN_LINE = "afkv2:prd:start"
END_LINE = "afkv2:prd:end"
WHOLE = "whole"
PICTURE_NAME = re.compile(r"afkv2-fig-[0-9a-f]{8}-\d+\.png")
DEFAULT_FIELDS = ("summary,status,issuetype,assignee,reporter,priority,created,updated,labels,components,"
                  "description,comment,issuelinks")
SEARCH_FIELDS = "summary,status,issuetype,assignee,priority,updated,labels,fixVersions"
SEARCH_PAGE = 100
SEARCH_LIMIT = 1000
_RECEIPT = re.compile(r"[0-9a-f]{64}")
COMMENT_TEXT_LIMIT = 1_000_000
COMMENT_PAGE = 100
_FIGURE_NODES = {"mediaSingle", "mediaGroup", "media"}
_READ_ATTRS = {"level", "language"}
_BEGINS = {BEGIN_LINE: "afkv2", **{line: "v1" for line in v1_facts.BLOCK_BEGIN_LINES}}
_ENDS = {END_LINE: "afkv2", v1_facts.BLOCK_END_LINE: "v1"}


def _walk_for_jira_env(obj):
    if isinstance(obj, dict):
        server = obj.get(CREDENTIAL_SERVER)
        if isinstance(server, dict) and isinstance(server.get("env"), dict):
            return server["env"]
        for value in obj.values():
            found = _walk_for_jira_env(value)
            if found:
                return found
    return None


def _claude_env():
    path = Path.home() / ".claude.json"
    try:
        return _walk_for_jira_env(json.loads(path.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def _codex_env():
    path = Path.home() / ".codex" / "config.toml"
    try:
        import tomllib
        data = tomllib.loads(path.read_text(encoding="utf-8"))
    except (ImportError, OSError, ValueError):
        return None
    return _walk_for_jira_env(data.get("mcp_servers") or data.get("mcpServers") or {})


def resolve_creds_env():
    """The values found per field: exported variables, then the Claude config, then the Codex config."""
    found = {key: os.environ[key] for key in CRED_KEYS if os.environ.get(key)}
    for env in (_claude_env(), _codex_env()):
        for key in CRED_KEYS:
            if env and key not in found and env.get(key):
                found[key] = env[key]
    return found


def load_creds():
    found = resolve_creds_env()
    missing = [key for key in CRED_KEYS if key not in found]
    if missing:
        raise Refusal("no-credentials", f"no value for {', '.join(missing)} in the environment, "
                                        "the Claude user config or the Codex config")
    return found["JIRA_BASE_URL"].rstrip("/"), found["JIRA_EMAIL"], found["JIRA_API_TOKEN"]


class _NoRedirect(urllib.request.HTTPRedirectHandler):
    def redirect_request(self, *args, **kwargs):
        return None


class Jira:
    def __init__(self, base, email, token):
        self.base = base
        self.auth = "Basic " + base64.b64encode(f"{email}:{token}".encode()).decode()

    def _req(self, method, path, data=None, headers=None, follow=True):
        url = path if path.startswith("http") else self.base + path
        request = urllib.request.Request(url, data=data, method=method, headers={
            "Authorization": self.auth, "Accept": "application/json", **(headers or {})})
        if follow:
            return urllib.request.urlopen(request, timeout=TIMEOUT_SECONDS)
        return urllib.request.build_opener(_NoRedirect).open(request, timeout=TIMEOUT_SECONDS)

    def get_json(self, path):
        return json.loads(self._req("GET", path).read())

    def get_issue(self, key, fields):
        query = urllib.parse.urlencode({"fields": fields})
        return self.get_json(f"/rest/api/3/issue/{_segment(key)}?{query}")

    def update_description(self, key, description):
        body = json.dumps({"fields": {"description": description}}).encode()
        self._req("PUT", f"/rest/api/3/issue/{_segment(key)}", data=body, headers={"Content-Type": "application/json"})

    def delete_attachment(self, attachment_id):
        """True when deleted; False when Jira no longer has it."""
        try:
            self._req("DELETE", f"/rest/api/3/attachment/{_segment(attachment_id)}")
        except urllib.error.HTTPError as error:
            if error.code == 404:
                return False
            raise
        return True

    def upload_attachment(self, key, filepath, name=None, mime="image/png"):
        boundary = "----afkv2PrdBoundary7MA4YWxkTrZu0gW"
        name = name or os.path.basename(filepath)
        with open(filepath, "rb") as file:
            payload = file.read()
        body = b"".join([
            f"--{boundary}\r\n".encode(),
            f'Content-Disposition: form-data; name="file"; filename="{name}"\r\n'.encode(),
            f"Content-Type: {mime}\r\n\r\n".encode(),
            payload, b"\r\n",
            f"--{boundary}--\r\n".encode(),
        ])
        answer = self._req("POST", f"/rest/api/3/issue/{_segment(key)}/attachments", data=body, headers={
            "X-Atlassian-Token": "no-check", "Content-Type": f"multipart/form-data; boundary={boundary}"})
        items = json.loads(answer.read())
        if not (isinstance(items, list) and items and isinstance(items[0], dict) and items[0].get("id")):
            raise ValueError("the upload answer names no attachment id")
        return items[0]["id"]

    def attachment_settings(self):
        return self.get_json("/rest/api/3/attachment/meta")

    def comments(self, key):
        """Every comment of the work item, page by page."""
        found, start = [], 0
        while True:
            query = urllib.parse.urlencode({"startAt": start, "maxResults": COMMENT_PAGE})
            page = self.get_json(f"/rest/api/3/issue/{_segment(key)}/comment?{query}")
            items = page.get("comments") or []
            found += items
            start += len(items)
            if not items or start >= int(page.get("total") or 0):
                return found

    def post_comment(self, key, document):
        body = json.dumps({"body": document}).encode()
        answer = self._req("POST", f"/rest/api/3/issue/{_segment(key)}/comment", data=body,
                           headers={"Content-Type": "application/json"})
        data = json.loads(answer.read())
        if not (isinstance(data, dict) and data.get("id")):
            raise ValueError("the comment answer names no comment id")
        return str(data["id"])

    def edit_comment(self, key, comment_id, document):
        body = json.dumps({"body": document}).encode()
        self._req("PUT", f"/rest/api/3/issue/{_segment(key)}/comment/{_segment(comment_id)}", data=body,
                  headers={"Content-Type": "application/json"})

    def put_remote_link(self, key, url, title):
        """(created, link id). Jira matches the globalId: the same url updates its link, and sets null each field not sent."""
        body = json.dumps({"globalId": url, "object": {"url": url, "title": title}}).encode()
        answer = self._req("POST", f"/rest/api/3/issue/{_segment(key)}/remotelink", data=body,
                           headers={"Content-Type": "application/json"})
        created = getattr(answer, "status", None) == 201
        data = json.loads(answer.read())
        if not (isinstance(data, dict) and data.get("id") is not None):
            raise ValueError("the remote link answer names no link id")
        return created, str(data["id"])

    def myself(self):
        """The account of the credentials."""
        return self.get_json("/rest/api/3/myself")

    def resolve_media_uuid(self, attachment_id):
        """Jira gives the media id only in the Location of the 303 on the attachment content."""
        try:
            answer = self._req("GET", f"/rest/api/3/attachment/content/{_segment(attachment_id)}", follow=False)
            location = answer.headers.get("Location", "")
        except urllib.error.HTTPError as error:
            location = error.headers.get("Location", "")
        found = re.search(r"/file/([0-9a-fA-F-]{36})", location or "")
        if not found:
            raise ValueError(f"no media id in the answer for attachment {attachment_id}")
        return found.group(1)


def client():
    return Jira(*load_creds())


def _segment(value):
    return urllib.parse.quote(str(value), safe="")


def _rest(function):
    """Answer a REST failure as the named code of the status table."""
    @functools.wraps(function)
    def wrapped(payload):
        try:
            return function(payload)
        except urllib.error.HTTPError as error:
            body = error.read().decode("utf-8", "replace")[:2000]
            raise Refusal(code_for_status(error.code), f"Jira answered {error.code}: {body}") from None
        except (urllib.error.URLError, OSError) as error:
            raise Refusal("network", f"Jira did not answer: {type(error).__name__}: {error}") from None
        except ValueError as error:
            raise Refusal("bad-answer", f"Jira answered no readable JSON: {error}") from None
    return wrapped


def png_size(path):
    with open(path, "rb") as file:
        head = file.read(24)
    if len(head) < 24 or head[:8] != b"\x89PNG\r\n\x1a\n":
        return None
    width, height = struct.unpack(">II", head[16:24])
    return int(width), int(height)


def description_hash(description):
    """The stale check compares this: it survives a change of key order only."""
    text = json.dumps(description, sort_keys=True, separators=(",", ":"), ensure_ascii=False)
    return hashlib.sha256(text.encode("utf-8")).hexdigest()


def node_text(node):
    if node.get("type") == "hardBreak":
        return "\n"
    if node.get("type") == "text":
        return node.get("text") or ""
    return "".join(node_text(child) for child in node.get("content") or [] if isinstance(child, dict))


class ManagedBlock(NamedTuple):
    start: int
    end: int
    family: str


def _lines_of(node):
    return [line.strip() for line in node_text(node).split("\n")]


def _marker_in(line):
    return line in _BEGINS or line in _ENDS


def _holds_marker(node):
    """A marker anywhere in this node. A code block quotes a marker and holds none."""
    if node.get("type") in ("paragraph", "heading"):
        return any(_marker_in(line) for line in _lines_of(node))
    return any(_holds_marker(child) for child in node.get("content") or [] if isinstance(child, dict))


def _sole_line(node):
    if node.get("type") != "paragraph":
        return None
    lines = _lines_of(node)
    return lines[0] if len(lines) == 1 and _marker_in(lines[0]) else None


def find_managed_block(content):
    """The one block in `content` by full lines; None when there is none; `bad-block` otherwise."""
    begins, ends = [], []
    for index, node in enumerate(content):
        line = _sole_line(node)
        if line in _BEGINS:
            begins.append((index, _BEGINS[line]))
        elif line in _ENDS:
            ends.append((index, _ENDS[line]))
        elif _holds_marker(node):
            raise Refusal("bad-block", f"a block line stands inside top-level node {index}, not alone on its own line")
    if len(begins) > 1 or len(ends) > 1:
        raise Refusal("bad-block", "2 or more block lines of one kind: the description holds a doubled block")
    if begins and not ends:
        raise Refusal("bad-block", "a begin line without an end line")
    if ends and not begins:
        raise Refusal("bad-block", "an end line without a begin line")
    if not begins:
        return None
    (start, family), (end, end_family) = begins[0], ends[0]
    if end < start:
        raise Refusal("bad-block", "the end line stands before the begin line")
    if family != end_family:
        raise Refusal("bad-block", "the begin and end lines come from different block families")
    return ManagedBlock(start, end, family)


def _media_ids(node):
    found = []
    if node.get("type") == "media":
        media = (node.get("attrs") or {}).get("id")
        if media:
            found.append(media)
    for child in node.get("content") or []:
        if isinstance(child, dict):
            found.extend(_media_ids(child))
    return found


def _canonical_node(node):
    """Type, text and every mark. Of the other attributes only those that change how text reads: Jira adds its own on read."""
    kept = {key: node[key] for key in ("type", "text", "marks") if key in node}
    attrs = {key: value for key, value in (node.get("attrs") or {}).items() if key in _READ_ATTRS}
    children = _canonical_nodes(node.get("content") or [])
    return {**kept, **({"attrs": attrs} if attrs else {}), **({"content": children} if children else {})}


def _canonical_nodes(nodes):
    return [_canonical_node(node) for node in nodes if isinstance(node, dict) and node.get("type") not in _FIGURE_NODES]


def block_text(nodes):
    """Canonical JSON of a block, so a link-only edit changes it. The picture hashes cover figures, so a preview
    without pictures gives the same text."""
    kept = _canonical_nodes(nodes)
    return json.dumps(kept, sort_keys=True, separators=(",", ":"), ensure_ascii=False) if kept else ""


def _summary(family, nodes):
    """What a read-back compares: Jira may add attributes to a node on read, so never the nodes."""
    return {"family": family,
            "text": block_text(nodes),
            "media_ids": [media for node in nodes for media in _media_ids(node)]}


def _content_of(description):
    content = (description or {}).get("content")
    return content if isinstance(content, list) else []


def preview_for(payload, key):
    """The preview the receipt names. Any miss is `bad-receipt`: the human saw no such preview."""
    receipt = payload.get("receipt")
    if not isinstance(receipt, str) or not _RECEIPT.fullmatch(receipt):
        raise Refusal("bad-receipt", "the payload needs `receipt`, 64 lowercase hex characters")
    path = payload.get("preview")
    if not path:
        raise Refusal("bad-receipt", "the payload needs `preview`, the path of the preview file")
    try:
        preview = json.loads(Path(path).read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refusal("bad-receipt", f"the preview file cannot be read: {error}") from None
    if not isinstance(preview, dict):
        raise Refusal("bad-receipt", "the preview file is not one JSON object")
    if preview.get("receipt") != receipt:
        raise Refusal("bad-receipt", "the receipt does not match the preview")
    if preview.get("ticket_key") != key:
        raise Refusal("bad-receipt", f"the preview is for {preview.get('ticket_key')}, not for {key}")
    return preview


def _check_text_is_previewed(payload, key, preview, nodes):
    hashes = preview.get("picture_hashes") or []
    seen = hashlib.sha256((key + block_text(nodes) + "".join(hashes)).encode("utf-8")).hexdigest()
    if seen != payload["receipt"]:
        raise Refusal("bad-receipt", "this text and these pictures are not what the receipt covers: show a new preview")


def _new_nodes(value):
    nodes = value.get("content") if isinstance(value, dict) else value
    if not isinstance(nodes, list) or not nodes or not all(isinstance(node, dict) for node in nodes):
        raise Refusal("bad-payload", "`adf` must be a non-empty list of ADF nodes, or a doc that holds one")
    return nodes


def _line_node(text):
    return {"type": "paragraph", "content": [{"type": "text", "text": text, "marks": [{"type": "em"}]}]}


@_rest
def issue_get(payload):
    key = need(payload, "key")
    asked = payload.get("fields") or DEFAULT_FIELDS
    names = [name.strip() for name in asked.split(",")] if isinstance(asked, str) else list(asked)
    if "description" not in names:
        names.append("description")
    jira = client()
    data = jira.get_issue(key, ",".join(names))
    fields = dict(data.get("fields") or {})
    description = fields.pop("description", None)
    content = _content_of(description)
    answer = ok(key=data.get("key") or key, id=data.get("id"), fields=fields, description=description,
                description_hash=description_hash(description), block=None, site=jira.base,
                whole=_summary(WHOLE, content))
    try:
        block = find_managed_block(content)
    except Refusal as refusal:
        answer["block_problem"] = refusal.reason
    else:
        if block:
            answer["block"] = _summary(block.family, content[block.start + 1:block.end])
            answer["block_range"] = [block.start, block.end]
    return answer


@_rest
def issue_search(payload):
    """A JQL search, page by page through `nextPageToken`, up to `max_results` issues."""
    query = need(payload, "query")
    if not isinstance(query, str) or not query.strip():
        raise Refusal("bad-payload", "`query` is a JQL text")
    try:
        limit = int(SEARCH_LIMIT if payload.get("max_results") is None else payload["max_results"])
    except (TypeError, ValueError):
        raise Refusal("bad-payload", "`max_results` must be a number") from None
    if limit < 1:
        raise Refusal("bad-payload", "`max_results` must be 1 or more")
    asked = payload.get("fields") or SEARCH_FIELDS
    fields = asked if isinstance(asked, str) else ",".join(asked)
    jira, issues, token, more = client(), [], None, False
    while len(issues) < limit:
        form = {"jql": query, "fields": fields, "maxResults": min(SEARCH_PAGE, limit - len(issues))}
        if token:
            form["nextPageToken"] = token
        page = jira.get_json("/rest/api/3/search/jql?" + urllib.parse.urlencode(form))
        issues += page.get("issues") or []
        token = page.get("nextPageToken")
        more = bool(token) and not page.get("isLast", not token)
        if not more or not page.get("issues"):
            break
    return ok(issues=issues[:limit], count=len(issues[:limit]), truncated=more or len(issues) > limit)


def adf_text(payload):
    """The canonical text of any ADF node list, as the receipt of a whole description covers it."""
    return ok(block_text=block_text(_new_nodes(need(payload, "adf"))))


def md_to_adf(payload):
    figures, nodes = payload.get("figures"), None
    if figures is not None and not isinstance(figures, dict):
        raise Refusal("bad-payload", "`figures` must map a figure index to a list of ADF nodes")
    if figures is not None:
        try:
            nodes = {int(index): value for index, value in figures.items()}
        except ValueError:
            raise Refusal("bad-payload", "`figures` keys must be figure indexes") from None
    content = adf.md_to_adf_content(need(payload, "markdown"), nodes)
    return ok(content=content, figure_token=adf.FIG_TOKEN, block_text=block_text(content))


@_rest
def attachment_list(payload):
    data = client().get_issue(need(payload, "key"), "attachment")
    items = [{"id": item.get("id"), "filename": item.get("filename"), "mimeType": item.get("mimeType"),
              "size": item.get("size"), "created": item.get("created"),
              "author": (item.get("author") or {}).get("displayName"), "content": item.get("content")}
             for item in (data.get("fields") or {}).get("attachment") or []]
    if payload.get("media"):
        jira = client()
        for item in items:
            name = item["filename"] or ""
            if PICTURE_NAME.fullmatch(name) or v1_facts.PICTURE_NAME.fullmatch(name):
                try:
                    item["media_id"] = jira.resolve_media_uuid(item["id"])
                except (ValueError, urllib.error.HTTPError):
                    item["media_id"] = None
    return ok(attachments=items, count=len(items))


@_rest
def attachment_put(payload):
    key, png = need(payload, "key"), need(payload, "png")
    preview = preview_for(payload, key)
    path, tag = Path(png), payload["receipt"][:8]
    expected = re.compile(rf"afkv2-fig-{tag}-\d+\.png")
    if not expected.fullmatch(path.name):
        raise Refusal("bad-name", f"{path.name} does not match afkv2-fig-{tag}-<n>.png")
    try:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
    except OSError as error:
        raise Refusal("bad-payload", f"the picture cannot be read: {error}") from None
    if digest not in (preview.get("picture_hashes") or []):
        raise Refusal("bad-receipt", f"the preview did not show {path.name}: its hash is not in `picture_hashes`")
    jira = client()
    attachment_id = jira.upload_attachment(key, str(path))
    try:
        media_id = jira.resolve_media_uuid(attachment_id)
    except (urllib.error.URLError, OSError, ValueError) as error:
        raise Refusal("no-media-id", f"attachment {attachment_id} is on the ticket, but its media id is unknown: {error}",
                      attachment_id=attachment_id) from None
    width, height = png_size(path) or (None, None)
    return ok(key=key, attachment_id=attachment_id, media_id=media_id, filename=path.name, width=width, height=height)


@_rest
def attachment_delete(payload):
    attachment_id = str(need(payload, "id"))
    jira = client()
    try:
        name = jira.get_json(f"/rest/api/3/attachment/{_segment(attachment_id)}").get("filename") or ""
    except urllib.error.HTTPError as error:
        if error.code == 404:
            return ok(id=attachment_id, filename=None, deleted=False)
        raise
    if not (PICTURE_NAME.fullmatch(name) or v1_facts.PICTURE_NAME.fullmatch(name)):
        raise Refusal("not-a-picture", f"attachment {attachment_id} ({name}) is not a picture of a published block")
    return ok(id=attachment_id, filename=name, deleted=jira.delete_attachment(attachment_id))


@_rest
def description_put(payload):
    key, value, expect_hash = need(payload, "key"), need(payload, "adf"), need(payload, "expect_hash")
    preview = preview_for(payload, key)
    if preview.get("description_hash") != expect_hash:
        raise Refusal("bad-receipt", "`expect_hash` is not the description hash the preview showed")
    nodes = _new_nodes(value)
    _check_text_is_previewed(payload, key, preview, nodes)
    jira = client()
    description = (jira.get_issue(key, "description").get("fields") or {}).get("description")
    if description_hash(description) != expect_hash:
        raise Refusal("stale", "the description changed after the preview: show a new preview")
    content = _content_of(description)
    block = find_managed_block(content)
    if any(_holds_marker(node) for node in nodes):
        raise Refusal("bad-block", "the new text holds a block line: it would break the next publish")
    if payload.get("whole") is True:
        new_content = nodes
        jira.update_description(key, {**(description or {"type": "doc", "version": 1}), "content": new_content})
        return ok(key=key, replaced=block.family if block else None, block=_summary(WHOLE, nodes))
    framed = [_line_node(BEGIN_LINE), *nodes, _line_node(END_LINE)]
    if block:
        new_content = [*content[:block.start], *framed, *content[block.end + 1:]]
    else:
        new_content = [*content, *framed]
    document = {**(description or {"type": "doc", "version": 1}), "content": new_content}
    jira.update_description(key, document)
    return ok(key=key, replaced=block.family if block else None, block=_summary("afkv2", nodes))


def _comment_text(comment):
    content = _content_of((comment or {}).get("body"))
    return "\n".join(node_text(node) for node in content if isinstance(node, dict))


def _comment_document(body, media_ids):
    lines = [{"type": "paragraph", "content": [{"type": "text", "text": line}]} for line in body.split("\n") if line.strip()]
    figures = [{"type": "mediaSingle", "attrs": {"layout": "center"},
                "content": [{"type": "media", "attrs": {"type": "file", "id": media, "collection": ""}}]}
               for media in media_ids]
    return {"type": "doc", "version": 1, "content": [*lines, *figures]}


def _attach_pictures(jira, key, paths, receipt):
    """The media id of each picture. A picture a failed post already attached, same name and size, is used again."""
    present = {item.get("filename"): item for item in
               (jira.get_issue(key, "attachment").get("fields") or {}).get("attachment") or []}
    names, media_ids, short = [], [], receipt[:8]
    for n, path in enumerate(paths, start=1):
        name = f"afkv2-proof-{short}-{n}{path.suffix.lower()}"
        kept = present.get(name)
        if kept and kept.get("id") and kept.get("size") == path.stat().st_size:
            attachment_id = kept["id"]
        else:
            mime = mimetypes.guess_type(path.name)[0] or "application/octet-stream"
            attachment_id = jira.upload_attachment(key, str(path), name=name, mime=mime)
        try:
            media_ids.append(jira.resolve_media_uuid(attachment_id))
        except (urllib.error.URLError, OSError, ValueError) as error:
            raise Refusal("no-media-id", f"attachment {attachment_id} is on the ticket, but its media id is unknown: "
                                         f"{error}", attachment_id=attachment_id) from None
        names.append(name)
    return names, media_ids


def _comment_url(jira, key, comment_id):
    return f"{jira.base}/browse/{_segment(key)}?focusedCommentId={_segment(comment_id)}"


@_rest
def comment_put(payload):
    key, body, paths, receipt = proof.request(payload)
    size = len(json.dumps(_comment_document(body, []), ensure_ascii=False).encode("utf-8"))
    if size > COMMENT_TEXT_LIMIT:
        raise Refusal("too-large", f"the comment is {size} bytes of rich text; Jira takes at most {COMMENT_TEXT_LIMIT}")
    jira = client()
    if paths:
        settings = jira.attachment_settings()
        if not settings.get("enabled"):
            raise Refusal("not-supported", "attachments are off on this Jira site")
        proof.check_sizes(paths, int(settings.get("uploadLimit") or 0), "this Jira site")
    found = next((item for item in jira.comments(key) if proof.holds_receipt(_comment_text(item), receipt)), None)
    if found:
        return ok(comment_id=str(found.get("id")), url=_comment_url(jira, key, found.get("id")), attached=[],
                  posted=False)
    names, media_ids = _attach_pictures(jira, key, paths, receipt)
    comment_id = jira.post_comment(key, _comment_document(body, media_ids))
    return ok(comment_id=comment_id, url=_comment_url(jira, key, comment_id), attached=names, posted=True)


@_rest
def link_put(payload):
    key, url, title = change_link.request(payload)
    jira = client()
    created, link_id = jira.put_remote_link(key, url, title)
    return ok(link_id=link_id, url=f"{jira.base}/browse/{_segment(key)}", posted=created)


_INLINE = {"text", "hardBreak", "mention", "emoji", "inlineCard", "date", "status", "placeholder"}


def _is_empty_paragraph(node):
    return node.get("type") == "paragraph" and not node_text(node).strip()


def _meeting_expand(comment):
    """The one dated `expand` node a meeting comment holds at its top level; None for any other comment."""
    nodes = [node for node in _content_of((comment or {}).get("body")) if isinstance(node, dict)]
    nodes = [node for node in nodes if not _is_empty_paragraph(node)]
    if len(nodes) != 1 or nodes[0].get("type") != "expand":
        return None
    return nodes[0] if meeting.is_dated((nodes[0].get("attrs") or {}).get("title")) else None


def _plain_lines(node):
    children = [child for child in node.get("content") or [] if isinstance(child, dict)]
    if not children or all(child.get("type") in _INLINE for child in children):
        return [node_text(node)]
    return [line for child in children for line in _plain_lines(child)]


def _meeting_list(jira, key):
    me = (jira.myself() or {}).get("accountId")
    listed = []
    for item in jira.comments(key):
        expand = _meeting_expand(item)
        if expand is None:
            continue
        content = [node for node in expand.get("content") or [] if isinstance(node, dict)]
        author = (item.get("author") or {}).get("accountId")
        listed.append({"title": expand["attrs"]["title"], "comment_id": str(item.get("id")),
                       "comment_hash": meeting.sha256(block_text(content)), "own": bool(me) and author == me,
                       "url": _comment_url(jira, key, item.get("id")), "created": item.get("created"),
                       "text": "\n".join(line for node in content for line in _plain_lines(node))})
    return meeting.oldest_first(listed)


@_rest
def meeting_comments(payload):
    """The meeting comments of the work item, oldest meeting first."""
    key = need(payload, "key")
    return ok(comments=_meeting_list(client(), key))


@_rest
def meeting_comment_put(payload):
    """Post the meeting comment of a title, or edit the one that exists, after the stale and ownership checks."""
    key, title, receipt, expect_hash = meeting.request(payload)
    nodes = _new_nodes(need(payload, "adf"))
    text = block_text(nodes)
    meeting.check_receipt(key, title, text, receipt)
    document = {"type": "doc", "version": 1, "content": [{"type": "expand", "attrs": {"title": title}, "content": nodes}]}
    size = len(json.dumps(document, ensure_ascii=False).encode("utf-8"))
    if size > COMMENT_TEXT_LIMIT:
        raise Refusal("too-large", f"the comment is {size} bytes of rich text; Jira takes at most {COMMENT_TEXT_LIMIT}")
    new_hash = meeting.sha256(text)
    jira = client()
    action, found = meeting.choose(_meeting_list(jira, key), title, new_hash, expect_hash)
    if action == "unchanged":
        return ok(comment_id=found["comment_id"], url=found["url"], action=action, comment_hash=new_hash)
    if action == "edit":
        jira.edit_comment(key, found["comment_id"], document)
        action = "edited"
    else:
        jira.post_comment(key, document)
        action = "posted"
    kept = meeting.read_back(_meeting_list(jira, key), title, new_hash)
    return ok(comment_id=kept["comment_id"], url=kept["url"], action=action, comment_hash=new_hash)
