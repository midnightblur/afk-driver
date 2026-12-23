"""Ported from the v1 forge tests: what each forge answers, with gh and glab mocked in-process."""

from __future__ import annotations

import io
import json
import os
import subprocess
import sys
from pathlib import Path

import pytest

from forge import common, forge_cli

KINDS = ("gitlab", "github")
TOOL = {"gitlab": "glab", "github": "gh"}
VIEW = {"gitlab": ("mr", "view"), "github": ("pr", "view")}


def call(capsys, kind, verb, **payload):
    code = forge_cli.forge_main([verb, json.dumps({"forge": kind, **payload})])
    return code, json.loads(capsys.readouterr().out)


def good(capsys, kind, verb, **payload):
    code, answer = call(capsys, kind, verb, **payload)
    assert code == 0 and answer["ok"] is True, answer
    return answer


def refused(capsys, kind, verb, **payload):
    code, answer = call(capsys, kind, verb, **payload)
    assert code == 1 and answer["ok"] is False, answer
    return answer["error"]


def github_project(tools):
    tools.on("gh", "repo", "view", answer={"nameWithOwner": "acme/widget"})
    tools.on("gh", "pr", "view", answer={"number": 7, "headRefOid": "head7"})


def gitlab_project(tools):
    tools.on("glab", "mr", "view", answer={"iid": 7, "web_url": "https://gitlab.example/acme/widget/-/merge_requests/7",
                                           "diff_refs": {"base_sha": "base", "start_sha": "start", "head_sha": "head"}})
    tools.on("glab", "api", "projects/:id", answer={"path_with_namespace": "acme/widget"})


def gitlab_edits(*note_ids, edited=()):
    return {"data": {"project": {"mergeRequest": {"notes": {"nodes": [
        {"id": f"gid://gitlab/Note/{ident}", "author": {"id": "gid://gitlab/User/1"},
         "lastEditedBy": {"id": "gid://gitlab/User/9"} if ident in edited else None} for ident in note_ids]}}}}}


def github_threads(*groups):
    return {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [
        {"id": f"RT{root}", "isResolved": resolved, "comments": {"nodes": [{"databaseId": root, "lastEditedAt": None}]}}
        for root, resolved in groups]}}}}}


def test_every_forge_answers_the_same_verb_set():
    from forge import github, gitlab
    assert set(github.VERBS) == set(gitlab.VERBS) == {
        "auth-status", "change-view", "change-diff", "change-create-draft", "change-update-body",
        "change-ready", "change-comment", "note-list", "thread-list", "ci-status", "ci-wait", "change-list",
        "job-view", "job-start", "change-draft"}


@pytest.mark.parametrize("verb", ["change-fetch", "change-state", "change-reviewers", "change-close",
                                  "thread-reply", "thread-resolve", "commit-changes", "no-such-verb"])
def test_a_verb_the_chain_does_not_call_is_unknown(capsys, verb):
    code, answer = call(capsys, "github", verb)
    assert code == 2 and answer["error"]["code"] == "unknown-verb"


POSITION = {"new_line": 5, "new_path": "a.txt", "old_path": "a.txt"}


def gitlab_pages(tools):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer=gitlab_edits(1, 2))
    note = '{"id":%d,"body":"b","author":{"username":"x"},"position":{"new_line":5,"new_path":"a.txt"}}'
    tools.on("glab", "api", "--paginate", answer=(
        '[{"id":"a","notes":[' + note % 1 + ']}]\n'
        '[{"id":"b","notes":[' + note % 2 + ']}]\n'))


def github_pages(tools):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=github_threads((1, False), (2, False)))
    tools.on("gh", "api", "--paginate", answer=(
        '[{"id":1,"body":"one","path":"a.txt","user":{"login":"x"}}]\n'
        '[{"id":2,"body":"two","path":"b.txt","user":{"login":"y"}}]\n'))


TWO_PAGES = {"gitlab": gitlab_pages, "github": github_pages}


@pytest.mark.parametrize("kind", KINDS)
def test_thread_list_reads_every_page(capsys, tools, kind):
    TWO_PAGES[kind](tools)
    assert good(capsys, kind, "thread-list", id="7")["count"] == 2


def gitlab_note_pages(tools, nodes):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer=nodes)
    tools.on("glab", "api", "--paginate", answer=(
        '[{"id":2,"body":"later","author":{"username":"b"},"created_at":"2025-02-02","updated_at":"2025-02-02","system":false}]\n'
        '[{"id":1,"body":"first","author":{"username":"a"},"created_at":"2025-02-01","updated_at":"2025-02-01","system":false},'
        '{"id":3,"body":"system","system":true}]\n'))


def github_note_pages(tools, nodes):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=nodes)
    tools.on("gh", "api", "--paginate", answer=(
        '[{"id":2,"body":"later","user":{"login":"b"},"created_at":"2025-02-02","updated_at":"2025-02-02"}]\n'
        '[{"id":1,"body":"first","user":{"login":"a"},"created_at":"2025-02-01","updated_at":"2025-02-01"}]\n'))


def github_comment_nodes(*nodes):
    return {"data": {"repository": {"pullRequest": {"comments": {"nodes": list(nodes)}}}}}


NOTE_PAGES = {"gitlab": gitlab_note_pages, "github": github_note_pages}
EDITED_NOTES = {
    "gitlab": gitlab_edits(1, 2, edited=(1,)),
    "github": github_comment_nodes({"databaseId": 2, "lastEditedAt": None}, {"databaseId": 1, "lastEditedAt": "2025-02-03T00:00:00Z"}),
}
NOTE_MISSING_EDIT_FIELD = {
    "gitlab": {"data": {"project": {"mergeRequest": {"notes": {"nodes": [
        {"id": "gid://gitlab/Note/1", "lastEditedBy": None, "author": {"id": "gid://gitlab/User/1"}},
        {"id": "gid://gitlab/Note/2", "author": {"id": "gid://gitlab/User/1"}}]}}}}},
    "github": github_comment_nodes({"databaseId": 1, "lastEditedAt": None}, {"databaseId": 2}),
}


@pytest.mark.parametrize("kind", KINDS)
def test_note_list_is_paginated_normalized_and_oldest_first(capsys, tools, kind):
    NOTE_PAGES[kind](tools, EDITED_NOTES[kind])
    assert good(capsys, kind, "note-list", id="7") == {
        "ok": True, "count": 2,
        "notes": [
            {"id": "1", "author": "a", "body": "first", "created_at": "2025-02-01", "updated_at": "2025-02-01", "edited": True},
            {"id": "2", "author": "b", "body": "later", "created_at": "2025-02-02", "updated_at": "2025-02-02", "edited": False},
        ]}


@pytest.mark.parametrize("kind", KINDS)
def test_a_note_without_an_edit_state_is_refused(capsys, tools, kind):
    NOTE_PAGES[kind](tools, {"gitlab": gitlab_edits(), "github": github_comment_nodes()}[kind])
    assert refused(capsys, kind, "note-list", id="7")["code"] == "bad-answer"


@pytest.mark.parametrize("kind", KINDS)
def test_note_list_fails_when_the_graphql_call_fails(capsys, tools, kind):
    NOTE_PAGES[kind](tools, (1, "", "gh: Bad credentials (HTTP 401)"))
    answer = refused(capsys, kind, "note-list", id="7")
    assert answer["code"] == "auth"


@pytest.mark.parametrize("kind", KINDS)
def test_note_list_fails_when_graphql_omits_the_edit_field(capsys, tools, kind):
    NOTE_PAGES[kind](tools, NOTE_MISSING_EDIT_FIELD[kind])
    assert refused(capsys, kind, "note-list", id="7")["code"] == "bad-answer"


@pytest.mark.parametrize("kind,errored", [
    ("gitlab", {**gitlab_edits(1, 2), "errors": [{"message": "no"}]}),
    ("github", {**github_comment_nodes({"databaseId": 1, "lastEditedAt": None}, {"databaseId": 2, "lastEditedAt": None}),
                "errors": [{"message": "no"}]}),
])
def test_a_graphql_answer_with_errors_is_a_bad_answer(capsys, tools, kind, errored):
    NOTE_PAGES[kind](tools, errored)
    assert refused(capsys, kind, "note-list", id="7")["code"] == "bad-answer"


def gitlab_line_thread(tools, edits):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer=edits)
    tools.on("glab", "api", "--paginate", answer=[{"id": "d1", "notes": [
        {"id": 1, "type": "DiffNote", "resolved": False, "body": "x", "created_at": "2025-03-01", "position": POSITION},
        {"id": 2, "type": "DiffNote", "resolved": True, "body": "y", "created_at": "2025-03-02", "position": POSITION}]}])


def github_line_thread(tools, nodes):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=nodes)
    tools.on("gh", "api", "--paginate", answer=[
        {"id": 1, "body": "x", "path": "a.txt", "line": 5, "side": "RIGHT", "created_at": "2025-03-01", "user": {"login": "a"}},
        {"id": 2, "in_reply_to_id": 1, "body": "y", "path": "a.txt", "line": 5, "side": "RIGHT", "created_at": "2025-03-02",
         "user": {"login": "b"}}])


def github_thread_nodes(*comments, resolved=False):
    return {"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": [
        {"id": "T1", "isResolved": resolved, "comments": {"nodes": list(comments)}}]}}}}}


LINE_THREAD = {"gitlab": gitlab_line_thread, "github": github_line_thread}
FIRST_NOTE_EDITED = {
    "gitlab": gitlab_edits(1, 2, edited=(1,)),
    "github": github_thread_nodes({"databaseId": 1, "lastEditedAt": "2025-03-03T00:00:00Z"}, {"databaseId": 2, "lastEditedAt": None}),
}
THREAD_MISSING_EDIT_FIELD = {
    "gitlab": NOTE_MISSING_EDIT_FIELD["gitlab"],
    "github": github_thread_nodes({"databaseId": 1, "lastEditedAt": None}, {"databaseId": 2}),
}


@pytest.mark.parametrize("kind", KINDS)
def test_thread_list_carries_the_forge_edit_flag_per_note(capsys, tools, kind):
    LINE_THREAD[kind](tools, FIRST_NOTE_EDITED[kind])
    thread = good(capsys, kind, "thread-list", id="7")["threads"][0]
    assert [(note["id"], note["edited"]) for note in thread["notes"]] == [(1, True), (2, False)]


@pytest.mark.parametrize("kind", KINDS)
def test_thread_list_fails_when_the_graphql_call_fails(capsys, tools, kind):
    LINE_THREAD[kind](tools, (1, "", "gh: Bad credentials (HTTP 401)"))
    assert refused(capsys, kind, "thread-list", id="7")["code"] == "auth"


@pytest.mark.parametrize("kind", KINDS)
def test_thread_list_fails_when_graphql_omits_the_edit_field(capsys, tools, kind):
    LINE_THREAD[kind](tools, THREAD_MISSING_EDIT_FIELD[kind])
    assert refused(capsys, kind, "thread-list", id="7")["code"] == "bad-answer"


def test_gitlab_thread_is_resolved_when_a_note_is(capsys, tools):
    gitlab_line_thread(tools, gitlab_edits(1, 2))
    assert good(capsys, "gitlab", "thread-list", id="7")["threads"][0]["resolved"] is True


def test_github_replies_join_their_root_in_time_order(capsys, tools):
    github_line_thread(tools, github_thread_nodes({"databaseId": 1, "lastEditedAt": None}, {"databaseId": 2, "lastEditedAt": None}))
    answer = good(capsys, "github", "thread-list", id="7")
    assert answer["count"] == 1 and [note["body"] for note in answer["threads"][0]["notes"]] == ["x", "y"]


def test_gitlab_note_list_holds_replies_and_leaves_out_line_and_system_notes(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "mr", "view", answer={"iid": 7})
    tools.on("glab", "api", "graphql", answer=gitlab_edits(1, 2, 3, 4, 5))
    tools.on("glab", "api", "--paginate", answer=[
        {"id": 1, "type": None, "body": "plain"},
        {"id": 2, "type": "DiscussionNote", "body": "reply"},
        {"id": 3, "type": "DiffNote", "body": "on a line"},
        {"id": 4, "system": True, "body": "system"},
        {"id": 5, "type": None, "body": "on a line, no type", "position": POSITION}])
    assert [note["body"] for note in good(capsys, "gitlab", "note-list", id="7")["notes"]] == ["plain", "reply"]


def test_gitlab_a_note_is_on_a_line_by_its_type_or_its_position(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer=gitlab_edits(1, 2))
    tools.on("glab", "api", "--paginate", answer=[
        {"id": "no-type", "notes": [{"id": 1, "type": None, "body": "a", "position": POSITION}]},
        {"id": "no-position", "notes": [{"id": 2, "type": "DiffNote", "body": "b"}]}])
    assert sorted(thread["id"] for thread in good(capsys, "gitlab", "thread-list", id="7")["threads"]) == ["no-position", "no-type"]


def test_gitlab_a_comment_on_a_line_with_no_type_is_inline(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "mr", "view", answer={"iid": 7, "diff_refs": {"base_sha": "b", "start_sha": "s", "head_sha": "h"}})
    tools.on("glab", "api", "-X", "POST", answer={"id": "d", "notes": [{"id": 55, "position": POSITION}]})
    answer = good(capsys, "gitlab", "change-comment", id="7", text="t", file="a.py", line=3, require_inline=True)
    assert answer["inline"] is True and answer["comment"] == "55"
    assert not tools.calls_to("glab", "api", "-X", "DELETE")


def test_gitlab_thread_list_leaves_out_plain_and_system_notes(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer=gitlab_edits(1, 2, 3))
    tools.on("glab", "api", "--paginate", answer=[
        {"id": "plain", "individual_note": True, "notes": [{"id": 1, "type": None, "body": "p"}]},
        {"id": "system", "individual_note": True, "notes": [{"id": 2, "system": True, "body": "s"}]},
        {"id": "line", "notes": [{"id": 3, "type": "DiffNote", "body": "l", "position": POSITION}]}])
    answer = good(capsys, "gitlab", "thread-list", id="7")
    assert answer["count"] == 1 and answer["threads"][0]["id"] == "line"


@pytest.mark.parametrize("by,author,edited", [
    ({"id": "gid://gitlab/User/9"}, {"id": "gid://gitlab/User/1"}, True),
    (None, {"id": "gid://gitlab/User/1"}, False),
    ({"id": "gid://gitlab/User/9"}, None, True),
])
def test_gitlab_edit_state_reads_the_editor_alone(capsys, tools, by, author, edited):
    gitlab_note_pages(tools, {"data": {"project": {"mergeRequest": {"notes": {"nodes": [
        {"id": "gid://gitlab/Note/1", "lastEditedBy": by, "author": author},
        {"id": "gid://gitlab/Note/2", "lastEditedBy": None, "author": {"id": "gid://gitlab/User/1"}}]}}}}})
    assert good(capsys, "gitlab", "note-list", id="7")["notes"][0]["edited"] is edited


def test_gitlab_hidden_authors_are_named(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer={"data": {"project": {"mergeRequest": {"notes": {"nodes": [
        {"id": "gid://gitlab/Note/1", "author": None, "lastEditedBy": None}]}}}}})
    tools.on("glab", "api", "--paginate", answer='[{"id":1,"body":"x"}]')
    assert "cannot read users" in refused(capsys, "gitlab", "note-list", id="7")["reason"]


CHANGE_META = {
    "github": {"number": 7, "url": "https://github.example/acme/widget/pull/7", "headRefOid": "head7", "baseRefOid": "base7",
               "headRefName": "topic", "baseRefName": "main", "isCrossRepository": True, "state": "OPEN", "isDraft": True,
               "title": "t", "author": {"login": "a"}, "headRepository": {"nameWithOwner": "fork/widget"}},
    "gitlab": {"iid": 7, "web_url": "https://gitlab.example/acme/widget/-/merge_requests/7", "sha": "head7",
               "diff_refs": {"base_sha": "base7", "head_sha": "head7"}, "source_branch": "topic", "target_branch": "main",
               "source_project_id": 8, "target_project_id": 9, "state": "opened", "draft": True, "title": "t",
               "author": {"username": "a"}, "source_project": {"web_url": "https://gitlab.example/fork/widget"}},
}


@pytest.mark.parametrize("kind", KINDS)
def test_change_view_carries_immutable_refs_and_blob_source(capsys, tools, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer=CHANGE_META[kind])
    answer = good(capsys, kind, "change-view", id="7")
    assert answer["head_sha"] == "head7" and answer["base_sha"] == "base7"
    assert answer["head_ref"] == {"github": "pull/7/head", "gitlab": "merge-requests/7/head"}[kind]
    assert answer["cross_fork"] is True
    assert answer["blob_base"] == {"github": "https://github.com/fork/widget/blob",
                                   "gitlab": "https://gitlab.example/fork/widget/-/blob"}[kind]


@pytest.mark.parametrize("kind", KINDS)
def test_change_view_has_the_same_shape_and_words_on_both_forges(capsys, tools, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer=CHANGE_META[kind])
    answer = good(capsys, kind, "change-view", id="7")
    assert set(answer) == {"ok", "id", "url", "title", "draft", "state", "source", "target", "author", "head_sha",
                           "base_sha", "head_ref", "cross_fork", "blob_base", "pipeline"}
    assert answer["state"] == "opened" and answer["draft"] is True and answer["id"] == "7"


@pytest.mark.parametrize("state,word", [("OPEN", "opened"), ("MERGED", "merged"), ("CLOSED", "closed")])
def test_github_state_words_are_the_gitlab_words(capsys, tools, state, word):
    tools.on("gh", "pr", "view", answer={"number": 7, "state": state})
    assert good(capsys, "github", "change-view", id="7")["state"] == word


@pytest.mark.parametrize("title", ["Draft: x", "WIP: x"])
def test_gitlab_draft_title_prefix_counts(capsys, tools, title):
    tools.on("glab", "mr", "view", answer={"iid": 7, "title": title})
    assert good(capsys, "gitlab", "change-view", id="7")["draft"] is True


@pytest.mark.parametrize("kind,stderr", [("github", "no pull requests found for branch x"),
                                         ("gitlab", "no open merge request available for x"),
                                         ("gitlab", "404 Not Found")])
def test_a_missing_change_is_not_found(capsys, tools, kind, stderr):
    tools.on(TOOL[kind], *VIEW[kind], answer=(1, "", stderr))
    error = refused(capsys, kind, "change-view", id="x")
    assert error["code"] == "not-found" and stderr in error["reason"]


def test_gitlab_change_view_resolves_the_source_project_blob_prefix(capsys, tools):
    tools.on("glab", "mr", "view", answer={"iid": 7, "sha": "head7", "diff_refs": {"base_sha": "base7"},
                                           "source_project_id": 8, "target_project_id": 9})
    tools.on("glab", "api", "projects/8", answer={"web_url": "https://gitlab.example/fork/widget"})
    assert good(capsys, "gitlab", "change-view", id="7")["blob_base"] == "https://gitlab.example/fork/widget/-/blob"


def _two_commit_repo(path: Path) -> tuple[str, str]:
    def git(*args):
        return subprocess.run(["git", "-C", str(path), *args], check=True, capture_output=True, text=True).stdout.strip()
    path.mkdir()
    git("init", "-q")
    git("config", "user.email", "t@example.invalid")
    git("config", "user.name", "t")
    (path / "f.txt").write_text("one\n", encoding="utf-8")
    git("add", "f.txt")
    git("commit", "-qm", "base")
    base = git("rev-parse", "HEAD")
    (path / "f.txt").write_text("one\ntwo\n", encoding="utf-8")
    git("commit", "-qam", "head")
    return base, git("rev-parse", "HEAD")


def test_github_change_diff_builds_the_diff_from_local_commits(capsys, tools, tmp_path, monkeypatch):
    base, head = _two_commit_repo(tmp_path / "repo")
    monkeypatch.chdir(tmp_path / "repo")
    tools.on("gh", "pr", "view", answer={"baseRefOid": base, "headRefOid": head})
    tools.on("gh", "pr", "diff", answer=(1, "", "stream error"))
    answer = good(capsys, "github", "change-diff", id="7")
    assert "diff --git a/f.txt b/f.txt" in answer["diff"] and "\n+two\n" in answer["diff"]
    assert answer["lines"] == answer["diff"].count("\n")


def test_github_change_diff_falls_back_to_the_forge_without_the_commits(capsys, tools, tmp_path, monkeypatch):
    base, _ = _two_commit_repo(tmp_path / "repo")
    monkeypatch.chdir(tmp_path / "repo")
    tools.on("gh", "pr", "view", answer={"baseRefOid": base, "headRefOid": "f" * 40})
    tools.on("gh", "pr", "diff", answer="forge diff body\n")
    assert good(capsys, "github", "change-diff", id="7")["diff"] == "forge diff body\n"


def test_github_change_diff_reports_the_forge_error_text(capsys, tools, tmp_path, monkeypatch):
    base, _ = _two_commit_repo(tmp_path / "repo")
    monkeypatch.chdir(tmp_path / "repo")
    tools.on("gh", "pr", "view", answer={"baseRefOid": base, "headRefOid": "f" * 40})
    tools.on("gh", "pr", "diff", answer=(1, "diff text", "stream CANCEL"))
    assert refused(capsys, "github", "change-diff", id="7")["reason"] == "stream CANCEL"


def test_gitlab_change_diff_keeps_the_text(capsys, tools):
    tools.on("glab", "mr", "diff", answer="diff é\n")
    answer = good(capsys, "gitlab", "change-diff", id="7")
    assert answer == {"ok": True, "diff": "diff é\n", "lines": 1, "bytes": 7}
    assert "--color=never" in tools.calls[0][1]


def posted(tools, tool="gh"):
    call_ = [c for c in tools.calls if c[0] == tool and c[1][:3] == ["api", "-X", "POST"]][-1]
    return call_[1], json.loads(call_[2])


def test_github_change_comment_maps_old_side_and_returns_ids(capsys, tools):
    github_project(tools)
    tools.on("gh", "api", "-X", answer={"id": 41, "html_url": "https://github.example/c/41"})
    answer = good(capsys, "github", "change-comment", id="7", text="x", old_path="before.txt", new_path="after.txt",
                  old_line=8, side="old")
    assert answer == {"ok": True, "inline": True, "thread": "41", "comment": "41", "url": "https://github.example/c/41"}
    args, sent = posted(tools)
    assert "repos/acme/widget/pulls/7/comments" in args
    assert sent == {"body": "x", "commit_id": "head7", "path": "before.txt", "line": 8, "side": "LEFT"}


@pytest.mark.parametrize("side", ["new", "context"])
def test_github_change_comment_maps_new_and_context_to_right(capsys, tools, side):
    github_project(tools)
    tools.on("gh", "api", "-X", answer={"id": 41, "html_url": "u"})
    good(capsys, "github", "change-comment", id="7", text="x", old_path="before.txt", new_path="after.txt",
         line=9, old_line=8, side=side)
    _, sent = posted(tools)
    assert (sent["path"], sent["line"], sent["side"]) == ("after.txt", 9, "RIGHT")


def test_github_plain_comment_uses_issue_comment_api(capsys, tools):
    github_project(tools)
    tools.on("gh", "api", "-X", answer={"id": 42, "html_url": "https://github.example/n/42"})
    assert good(capsys, "github", "change-comment", id="7", text="plain") == {
        "ok": True, "inline": False, "thread": "", "comment": "42", "url": "https://github.example/n/42"}
    args, sent = posted(tools)
    assert "repos/acme/widget/issues/7/comments" in args and sent == {"body": "plain"}


def test_github_comment_text_reaches_gh_on_stdin_never_on_the_command_line(capsys, tools):
    github_project(tools)
    tools.on("gh", "api", "-X", answer={"id": 42})
    good(capsys, "github", "change-comment", id="7", text="secret é text")
    args, _ = posted(tools)
    assert not any("secret" in arg for arg in args)


REJECTED = {"github": "gh: Validation Failed (HTTP 422): line must be part of the diff",
            "gitlab": "glab: 400 Bad Request: line_code can't be blank"}
INLINE_PATH = {"github": "pulls/7/comments", "gitlab": "merge_requests/7/discussions"}


def reject_the_position(tools, kind):
    """The forge refuses the post at a line, and takes a plain note."""
    def answer(args, _):
        if any(INLINE_PATH[kind] in arg for arg in args):
            return (1, "", REJECTED[kind])
        return {"id": 90, "html_url": "https://forge.example/n/90", "web_url": "https://forge.example/n/90"}
    {"github": github_project, "gitlab": gitlab_project}[kind](tools)
    tools.on(TOOL[kind], "api", "-X", answer=answer)


@pytest.mark.parametrize("kind", KINDS)
def test_a_rejected_position_with_require_inline_leaves_no_comment(capsys, tools, kind):
    reject_the_position(tools, kind)
    error = refused(capsys, kind, "change-comment", id="7", text="x", file="a.txt", line=9, require_inline=True)
    assert error["code"] == "position-rejected"
    assert len([call_ for call_ in tools.calls if call_[1][:3] == ["api", "-X", "POST"]]) == 1


@pytest.mark.parametrize("kind", KINDS)
def test_a_rejected_position_without_require_inline_lands_as_a_plain_note(capsys, tools, kind):
    reject_the_position(tools, kind)
    answer = good(capsys, kind, "change-comment", id="7", text="x", file="a.txt", line=9)
    assert answer["inline"] is False and answer["thread"] == "" and answer["comment"] == "90"
    assert answer["url"] == "https://forge.example/n/90" and "plain note" in answer["reason"]


@pytest.mark.parametrize("kind", KINDS)
def test_a_forge_failure_at_a_line_is_not_a_rejected_position(capsys, tools, kind):
    {"github": github_project, "gitlab": gitlab_project}[kind](tools)
    tools.on(TOOL[kind], "api", "-X", answer=(1, "", "HTTP 500: server error"))
    assert refused(capsys, kind, "change-comment", id="7", text="x", file="a.txt", line=9)["code"] == "server-error"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fields", [
    {"file": "a.txt"},
    {"file": "a.txt", "line": "many"},
    {"file": "a.txt", "line": 0},
    {"file": "a.txt", "side": "old", "line": 9},
    {"file": "a.txt", "side": "context", "line": 9},
    {"file": "a.txt", "side": "left", "line": 9},
])
def test_a_bad_position_is_refused_before_anything_is_posted(capsys, tools, kind, fields):
    assert refused(capsys, kind, "change-comment", id="7", text="x", **fields)["code"] == "bad-position"
    assert tools.calls == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("verb,payload", [
    ("change-view", {}), ("change-comment", {"id": "7"}), ("change-create-draft", {}), ("change-update-body", {"id": "7"}),
    ("change-view", {"id": "--web"}),
])
def test_missing_or_flag_like_arguments_are_bad_payload(capsys, tools, kind, verb, payload):
    code, answer = call(capsys, kind, verb, **payload)
    assert code == 2 and answer["error"]["code"] == "bad-payload" and tools.calls == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("body", ["", "   \n", None, 7])
def test_change_update_body_never_wipes_the_body(capsys, tools, kind, body):
    code, answer = call(capsys, kind, "change-update-body", id="7", body=body)
    assert code == 2 and answer["error"]["code"] == "bad-payload" and tools.calls == []


def test_github_change_update_body_goes_on_stdin(capsys, tools):
    tools.on("gh", "pr", "view", answer={"isDraft": True})
    tools.on("gh", "pr", "edit", answer="")
    assert good(capsys, "github", "change-update-body", id="7", body="new é") == {
        "ok": True, "id": "7", "was_draft": "true", "draft_restored": False}
    edit = tools.calls_to("gh", "pr", "edit")[0]
    assert edit[2] == "new é" and "--body-file" in edit[1]


@pytest.mark.parametrize("kind", KINDS)
def test_a_failed_first_read_of_the_draft_flag_writes_nothing(capsys, tools, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer=lambda *_: (1, "", "boom"))
    assert refused(capsys, kind, "change-update-body", id="7", body="new")["code"] == "cli-failed"
    assert [call_[1][:2] for call_ in tools.calls] == [list(VIEW[kind])]


def gitlab_writes(tools):
    tools.on("glab", "mr", "update", answer="")
    tools.on("glab", "api", "-X", "PUT", answer={"iid": 7})


def test_gitlab_a_failed_read_after_the_write_sets_the_flag_again(capsys, tools):
    views = iter([{"iid": 7, "draft": True}, (1, "", "boom"), {"iid": 7, "draft": True}])
    tools.on("glab", "mr", "view", answer=lambda *_: next(views))
    gitlab_writes(tools)
    assert good(capsys, "gitlab", "change-update-body", id="7", body="new")["draft_restored"] is True
    assert ["mr", "update", "7", "--draft"] in [call_[1] for call_ in tools.calls]


def test_gitlab_change_update_body_restores_the_draft_flag(capsys, tools):
    views = iter([{"iid": 7, "draft": True}, {"iid": 7, "draft": False}, {"iid": 7, "draft": True}])
    tools.on("glab", "mr", "view", answer=lambda *_: next(views))
    gitlab_writes(tools)
    assert good(capsys, "gitlab", "change-update-body", id="7", body="new") == {
        "ok": True, "id": "7", "was_draft": "true", "draft_restored": True}
    assert ["mr", "update", "7", "--draft"] in [call_[1] for call_ in tools.calls]


def test_gitlab_change_update_body_goes_on_stdin_and_never_on_the_command_line(capsys, tools):
    tools.on("glab", "mr", "view", answer={"iid": 7, "draft": False})
    gitlab_writes(tools)
    good(capsys, "gitlab", "change-update-body", id="branch-name", body="new é", repo="o/r")
    put = tools.calls_to("glab", "api", "-X", "PUT")[0]
    assert "projects/o%2Fr/merge_requests/7" in put[1] and "--input" in put[1]
    assert json.loads(put[2]) == {"description": "new é"}
    assert not any("new é" in " ".join(call_[1]) for call_ in tools.calls)
    assert not any("--description" in call_[1] for call_ in tools.calls)


@pytest.mark.parametrize("extra,command", [
    ({}, "glab mr update 7 --draft"), ({"repo": "o/r"}, "glab mr update 7 -R o/r --draft")])
def test_gitlab_a_failed_draft_restore_is_refused(capsys, tools, extra, command):
    views = iter([{"iid": 7, "draft": True}, {"iid": 7, "draft": False}, {"iid": 7, "draft": True}])
    tools.on("glab", "mr", "view", answer=lambda *_: next(views))
    tools.on("glab", "api", "-X", "PUT", answer={"iid": 7})
    tools.on("glab", "mr", "update", answer=lambda args, _: (1, "", "nope") if "--draft" in args else "")
    error = refused(capsys, "gitlab", "change-update-body", id="7", body="new", **extra)
    assert error["code"] == "draft-lost" and error["id"] == "7" and command in error["reason"]


@pytest.mark.parametrize("first", [{"work_in_progress": True}, {"title": "Draft: x"}])
def test_gitlab_the_body_write_reads_the_draft_flag_as_change_view_does(capsys, tools, first):
    views = iter([{"iid": 7, **first}, {"iid": 7}, {"iid": 7}])
    tools.on("glab", "mr", "view", answer=lambda *_: next(views))
    gitlab_writes(tools)
    assert good(capsys, "gitlab", "change-update-body", id="7", body="new") == {
        "ok": True, "id": "7", "was_draft": "true", "draft_restored": True}


def test_gitlab_a_kept_draft_flag_needs_no_restore(capsys, tools):
    tools.on("glab", "mr", "view", answer={"iid": 7, "draft": True})
    gitlab_writes(tools)
    assert good(capsys, "gitlab", "change-update-body", id="7", body="new")["draft_restored"] is False
    assert not any("--draft" in call_[1] for call_ in tools.calls)


def test_gitlab_change_update_body_leaves_a_ready_change_ready(capsys, tools):
    tools.on("glab", "mr", "view", answer={"iid": 7, "draft": False})
    gitlab_writes(tools)
    assert good(capsys, "gitlab", "change-update-body", id="7", body="new")["draft_restored"] is False
    assert not any("--draft" in call_[1] for call_ in tools.calls)


def test_gitlab_context_comment_sends_both_lines_and_paths(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", answer={"id": "discussion-1", "notes": [
        {"id": 51, "type": "DiffNote", "web_url": "https://gitlab.example/n/51"}]})
    assert good(capsys, "gitlab", "change-comment", id="7", text="x", old_path="before.txt", new_path="after.txt",
                line=9, old_line=8, side="context") == {
        "ok": True, "inline": True, "thread": "discussion-1", "comment": "51", "url": "https://gitlab.example/n/51"}
    args, sent = posted(tools, "glab")
    assert "projects/:id/merge_requests/7/discussions" in args and "--input" in args
    position = sent["position"]
    assert position["old_path"] == "before.txt" and position["new_path"] == "after.txt"
    assert position["old_line"] == 8 and position["new_line"] == 9
    assert (position["base_sha"], position["start_sha"], position["head_sha"]) == ("base", "start", "head")


@pytest.mark.parametrize("side,present,absent", [("new", "new_line", "old_line"), ("old", "old_line", "new_line")])
def test_gitlab_change_comment_maps_each_one_sided_line(capsys, tools, side, present, absent):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", answer={"id": "d", "notes": [{"id": 51, "type": "DiffNote"}]})
    good(capsys, "gitlab", "change-comment", id="7", text="x", old_path="before.txt", new_path="after.txt",
         line=9, old_line=8, side=side)
    position = posted(tools, "glab")[1]["position"]
    assert present in position and absent not in position


def test_gitlab_payload_repo_reaches_the_api_path(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", answer={"id": 55})
    good(capsys, "gitlab", "change-comment", id="7", text="x", repo="acme/widget")
    args, _ = posted(tools, "glab")
    assert "projects/acme%2Fwidget/merge_requests/7/notes" in args


def test_gitlab_required_inline_degradation_is_deleted(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", "POST", answer={"id": "discussion-1", "notes": [{"id": 52, "type": None}]})
    tools.on("glab", "api", "-X", "DELETE", answer="{}")
    error = refused(capsys, "gitlab", "change-comment", id="7", text="x", file="a.txt", line=9, require_inline=True)
    assert error["code"] == "position-rejected" and error["cleaned"] is True
    assert "/notes/52" in tools.calls_to("glab", "api", "-X", "DELETE")[0][1][3]


def test_gitlab_required_inline_cleanup_failure_reports_orphan_note(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", "POST", answer={"id": "discussion-1", "notes": [{"id": 53, "type": None}]})
    tools.on("glab", "api", "-X", "DELETE", answer=(1, "", "nope"))
    error = refused(capsys, "gitlab", "change-comment", id="7", text="x", file="a.txt", line=9, require_inline=True)
    assert error == {"code": "position-rejected", "note": "53",
                     "reason": "the position degraded to a plain note and cleanup failed"}


def test_gitlab_degraded_position_reports_a_written_plain_note(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", answer={"id": "discussion-1", "notes": [
        {"id": 54, "type": None, "web_url": "https://gitlab.example/n/54"}]})
    answer = good(capsys, "gitlab", "change-comment", id="7", text="x", file="a.txt", line=9)
    assert answer["inline"] is False and answer["thread"] == "" and answer["comment"] == "54" and "reason" in answer


def test_gitlab_plain_comment_builds_a_canonical_note_url(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "-X", answer={"id": 55, "body": "x"})
    assert good(capsys, "gitlab", "change-comment", id="7", text="x") == {
        "ok": True, "inline": False, "thread": "", "comment": "55",
        "url": "https://gitlab.example/acme/widget/-/merge_requests/7#note_55"}


@pytest.mark.parametrize("kind", KINDS)
def test_a_comment_answer_without_an_id_is_a_bad_answer(capsys, tools, kind):
    {"github": github_project, "gitlab": gitlab_project}[kind](tools)
    tools.on(TOOL[kind], "api", "-X", answer={})
    assert refused(capsys, kind, "change-comment", id="7", text="x")["code"] == "bad-answer"


def test_gitlab_thread_list_exposes_locator_url_and_note_times(capsys, tools):
    gitlab_project(tools)
    tools.on("glab", "api", "graphql", answer=gitlab_edits(61))
    tools.on("glab", "api", "--paginate", answer=[{"id": "d1", "notes": [{
        "id": 61, "type": "DiffNote", "resolved": False, "body": "x", "created_at": "2025-03-01", "updated_at": "2025-03-02",
        "web_url": "https://gitlab.example/n/61",
        "position": {"new_line": 5, "old_line": 4, "old_path": "old.txt", "new_path": "new.txt"}}]}])
    thread = good(capsys, "gitlab", "thread-list", id="7")["threads"][0]
    assert {key: thread[key] for key in ("side", "line", "old_line", "old_path", "new_path", "url")} == {
        "side": "context", "line": 5, "old_line": 4, "old_path": "old.txt", "new_path": "new.txt",
        "url": "https://gitlab.example/n/61"}
    note = thread["notes"][0]
    assert (note["created_at"], note["updated_at"], note["edited"]) == ("2025-03-01", "2025-03-02", False)


def test_github_thread_list_joins_graphql_resolution(capsys, tools):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=github_threads((71, True)))
    tools.on("gh", "api", "--paginate", answer=[
        {"id": 71, "body": "root", "path": "a.txt", "line": 5, "original_line": 4, "side": "RIGHT", "created_at": "2025-03-01",
         "updated_at": "2025-03-02", "html_url": "https://github.example/c/71", "user": {"login": "a"}}])
    thread = good(capsys, "github", "thread-list", id="7")["threads"][0]
    assert thread["id"] == "71" and thread["resolved"] is True
    assert thread["side"] == "new" and thread["line"] == 5
    assert thread["new_path"] == "a.txt" and thread["url"] == "https://github.example/c/71"
    assert thread["notes"][0]["created_at"] == "2025-03-01"


def test_github_thread_list_uses_all_graphql_pages(capsys, tools):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=json.dumps(github_threads((71, False))) + "\n" + json.dumps(github_threads((72, True))))
    tools.on("gh", "api", "--paginate", answer=[
        {"id": 71, "body": "one", "path": "a.txt", "line": 5, "side": "RIGHT", "user": {"login": "a"}},
        {"id": 72, "body": "two", "path": "b.txt", "line": 6, "side": "RIGHT", "user": {"login": "a"}}])
    assert [(t["id"], t["resolved"]) for t in good(capsys, "github", "thread-list", id="7")["threads"]] == [
        ("71", False), ("72", True)]


@pytest.mark.parametrize("comment,expected", [
    ({"line": 5, "original_line": 4, "side": "RIGHT"}, {"line": 5, "old_line": None}),
    ({"line": 5, "original_line": 4, "side": "LEFT"}, {"line": None, "old_line": 5}),
    ({"line": None, "original_line": 4, "side": "LEFT"}, {"line": None, "old_line": 4}),
])
def test_github_thread_list_normalizes_lines_by_side(capsys, tools, comment, expected):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=github_threads((71, False)))
    tools.on("gh", "api", "--paginate", answer=[{"id": 71, "body": "root", "path": "a.txt", "user": {"login": "a"}, **comment}])
    thread = good(capsys, "github", "thread-list", id="7")["threads"][0]
    assert {"line": thread["line"], "old_line": thread["old_line"]} == expected


def test_github_a_root_comment_without_a_thread_is_refused(capsys, tools):
    github_project(tools)
    tools.on("gh", "api", "graphql", answer=github_threads())
    tools.on("gh", "api", "--paginate", answer=[{"id": 71, "body": "root"}])
    assert "71" in refused(capsys, "github", "thread-list", id="7")["reason"]


def ci_answer(kind, status):
    if kind == "gitlab":
        return {"iid": 7, "head_pipeline": {"status": status, "web_url": "https://gitlab.example/p/1"}}
    return {"number": 7, "url": "https://github.example/pull/7", "statusCheckRollup": [{"conclusion": status}]}


RUNNING_WORD = {"gitlab": "running", "github": "IN_PROGRESS"}


@pytest.fixture
def no_sleep(monkeypatch):
    slept = []
    monkeypatch.setattr(common.time, "sleep", slept.append)
    return slept


@pytest.mark.parametrize("kind", KINDS)
def test_ci_wait_with_no_budget_still_reads_once(capsys, tools, no_sleep, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer=ci_answer(kind, RUNNING_WORD[kind]))
    answer = good(capsys, kind, "ci-wait", id="7", budget=0)
    assert answer["status"] == "running" and "budget" in answer["reason"]
    assert len(tools.calls) == 1 and no_sleep == []


@pytest.mark.parametrize("kind,word", [("gitlab", "success"), ("github", "SUCCESS")])
def test_ci_wait_with_no_budget_answers_a_final_status(capsys, tools, no_sleep, kind, word):
    tools.on(TOOL[kind], *VIEW[kind], answer=ci_answer(kind, word))
    assert good(capsys, kind, "ci-wait", id="7", budget=0)["status"] == "success"


@pytest.mark.parametrize("kind", KINDS)
def test_ci_wait_reads_once_more_when_the_budget_ends_and_never_sleeps_past_it(capsys, tools, no_sleep, kind):
    reads = iter([ci_answer(kind, RUNNING_WORD[kind]), ci_answer(kind, {"gitlab": "failed", "github": "FAILURE"}[kind])])
    tools.on(TOOL[kind], *VIEW[kind], answer=lambda *_: next(reads))
    answer = good(capsys, kind, "ci-wait", id="7", budget=100, interval=180)
    assert answer["status"] == "failed" and answer["elapsed"] == 100 and no_sleep == [100]


@pytest.mark.parametrize("kind", KINDS)
def test_ci_wait_spends_the_budget_then_stops(capsys, tools, no_sleep, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer=ci_answer(kind, RUNNING_WORD[kind]))
    answer = good(capsys, kind, "ci-wait", id="7", budget=3, interval=1)
    assert answer["status"] == "running" and answer["elapsed"] == 3 and no_sleep == [1, 1, 1]


@pytest.mark.parametrize("kind", KINDS)
def test_ci_wait_with_no_budget_and_no_status_is_unreadable(capsys, tools, no_sleep, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer="")
    assert refused(capsys, kind, "ci-wait", id="7", budget=0)["code"] == "unreadable"
    assert len(tools.calls) == 1


def test_ci_wait_a_failed_last_read_keeps_the_running_answer(capsys, tools, no_sleep):
    reads = iter([ci_answer("gitlab", "running"), (1, "", "boom")])
    tools.on("glab", "mr", "view", answer=lambda *_: next(reads))
    answer = good(capsys, "gitlab", "ci-wait", id="7", budget=1, interval=1)
    assert answer["status"] == "running" and "budget" in answer["reason"]


def test_ci_wait_on_a_change_with_no_checks_is_unreadable_when_the_budget_ends(capsys, tools, no_sleep):
    tools.on("glab", "mr", "view", answer={"iid": 7})
    assert refused(capsys, "gitlab", "ci-wait", id="7", budget=1, interval=1)["code"] == "unreadable"
    assert no_sleep == [1]


@pytest.mark.parametrize("kind", KINDS)
def test_ci_wait_reports_an_unreadable_pipeline(capsys, tools, no_sleep, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer="")
    error = refused(capsys, kind, "ci-wait", id="7", budget=30, interval=1)
    assert error["code"] == "unreadable" and len(no_sleep) == 2


def test_ci_wait_a_good_read_resets_the_error_count(capsys, tools, no_sleep):
    reads = iter(["", "", ci_answer("gitlab", "running"), "", "", ci_answer("gitlab", "success")])
    tools.on("glab", "mr", "view", answer=lambda *_: next(reads))
    assert good(capsys, "gitlab", "ci-wait", id="7", budget=30, interval=1)["status"] == "success"


@pytest.mark.parametrize("kind,conclusion", [("gitlab", "success"), ("github", "SUCCESS")])
def test_ci_wait_reports_success(capsys, tools, no_sleep, kind, conclusion):
    tools.on(TOOL[kind], *VIEW[kind], answer=ci_answer(kind, conclusion))
    assert good(capsys, kind, "ci-wait", id="7", budget=30, interval=1)["status"] == "success"


@pytest.mark.parametrize("kind,conclusion,status", [("gitlab", "failed", "failed"), ("github", "FAILURE", "failed"),
                                                    ("gitlab", "canceled", "canceled"), ("github", "CANCELLED", "canceled")])
def test_ci_wait_a_failed_run_is_a_readable_answer(capsys, tools, no_sleep, kind, conclusion, status):
    tools.on(TOOL[kind], *VIEW[kind], answer=ci_answer(kind, conclusion))
    assert good(capsys, kind, "ci-wait", id="7", budget=30, interval=1)["status"] == status


def test_ci_wait_a_zero_interval_still_advances_the_clock(capsys, tools, no_sleep):
    tools.on("glab", "mr", "view", answer=ci_answer("gitlab", "running"))
    assert good(capsys, "gitlab", "ci-wait", id="7", budget=2, interval=0)["elapsed"] == 2


def test_ci_wait_bad_numbers_are_bad_payload(capsys, tools):
    code, answer = call(capsys, "gitlab", "ci-wait", id="7", budget="soon")
    assert code == 2 and answer["error"]["code"] == "bad-payload"


def test_ci_wait_stops_at_once_when_the_command_is_absent(capsys, monkeypatch, no_sleep):
    from tracker import shell
    monkeypatch.setattr(shell.shutil, "which", lambda _: None)
    assert refused(capsys, "gitlab", "ci-wait", id="7", budget=30, interval=1)["code"] == "unavailable"
    assert no_sleep == []


@pytest.mark.parametrize("kind,checks,status", [
    ("github", [], ""),
    ("github", [{"conclusion": "SUCCESS"}, {"status": "IN_PROGRESS"}], "running"),
    ("github", [{"conclusion": "SUCCESS"}, {"conclusion": "NEUTRAL"}], "success"),
    ("github", [{"conclusion": "FAILURE"}, {"status": "IN_PROGRESS"}], "failed"),
    ("github", [{"conclusion": "SUCCESS"}, {"conclusion": "SKIPPED"}], "success"),
    ("github", [{"state": "SUCCESS"}], "success"),
    ("github", [{"state": "ERROR"}], "failed"),
    ("github", [{"conclusion": "STALE"}], "failed"),
    ("github", [{"conclusion": "ACTION_REQUIRED"}], "running"),
    ("github", [{"state": "EXPECTED"}], "running"),
    ("github", [{"conclusion": "A_NEW_WORD"}], "running"),
    ("github", [{"conclusion": "SUCCESS"}, {"state": "PENDING"}], "running"),
    ("github", [{"conclusion": "CANCELLED"}, {"conclusion": "SUCCESS"}], "canceled"),
])
def test_github_rollup(capsys, tools, kind, checks, status):
    tools.on("gh", "pr", "view", answer={"number": 7, "url": "u", "statusCheckRollup": checks})
    assert good(capsys, kind, "ci-status", id="7") == {"ok": True, "status": status, "url": "u"}


@pytest.mark.parametrize("word,status", [
    ("success", "success"), ("skipped", "success"), ("failed", "failed"), ("canceled", "canceled"),
    ("created", "running"), ("waiting_for_resource", "running"), ("preparing", "running"), ("waiting_for_callback", "running"),
    ("pending", "running"), ("running", "running"), ("canceling", "running"), ("manual", "running"), ("scheduled", "running"),
    ("a_new_word", "running"), ("", ""),
])
def test_gitlab_pipeline_words_become_the_contract_words(capsys, tools, word, status):
    tools.on("glab", "mr", "view", answer=ci_answer("gitlab", word))
    assert good(capsys, "gitlab", "ci-status", id="7")["status"] == status
    assert good(capsys, "gitlab", "change-view", id="7")["pipeline"] == {"status": status}


@pytest.mark.parametrize("word,status", [("skipped", "success"), ("failed", "failed"), ("canceled", "canceled")])
def test_gitlab_ci_wait_ends_on_a_final_contract_word(capsys, tools, no_sleep, word, status):
    tools.on("glab", "mr", "view", answer=ci_answer("gitlab", word))
    assert good(capsys, "gitlab", "ci-wait", id="7", budget=30, interval=1)["status"] == status
    assert no_sleep == []


def test_gitlab_ci_wait_keeps_waiting_on_a_manual_pipeline(capsys, tools, no_sleep):
    tools.on("glab", "mr", "view", answer=ci_answer("gitlab", "manual"))
    assert good(capsys, "gitlab", "ci-wait", id="7", budget=2, interval=1)["status"] == "running"


def test_gitlab_ci_status_reads_the_head_pipeline(capsys, tools):
    tools.on("glab", "mr", "view", answer=ci_answer("gitlab", "running"))
    assert good(capsys, "gitlab", "ci-status", id="7") == {"ok": True, "status": "running", "url": "https://gitlab.example/p/1"}


GITLAB_URL = "https://gitlab.example/x/y/-/merge_requests/7"


def gitlab_create(tools, **project):
    """Answers the create call; the users and the project read answer too."""
    tools.on("glab", "api", "-X", "POST", answer=lambda _args, sent: {
        "iid": 7, "web_url": GITLAB_URL, "title": json.loads(sent)["title"], "draft": True})
    tools.on("glab", "api", "projects/:id", answer={"default_branch": "trunk", **project})
    tools.on("git", "branch", "--show-current", answer="here\n")
    for ident, name in ((11, "octocat"), (12, "a"), (13, "b")):
        tools.on("glab", "api", f"users?username={name}", answer=[{"id": ident, "username": name}])


def created(tools):
    call_ = tools.calls_to("glab", "api", "-X", "POST")[0]
    return call_[1], json.loads(call_[2])


def test_github_change_create_draft_passes_the_assignee_when_set(capsys, tools):
    url = "https://github.com/x/y/pull/7"
    tools.on("gh", "pr", "create", answer=f"created\n{url}\n")
    answer = good(capsys, "github", "change-create-draft", title="t", target="main", source="b", body="x", assignee="octocat")
    assert answer == {"ok": True, "url": url, "id": "7", "draft": True}
    args = tools.calls[0][1]
    assert args[args.index("--assignee") + 1] == "octocat" and "--draft" in args
    assert args[args.index("--title") + 1] == "t"
    assert args[args.index("--base") + 1] == "main" and args[args.index("--head") + 1] == "b"


def test_gitlab_change_create_draft_sends_every_field_on_stdin(capsys, tools):
    gitlab_create(tools)
    answer = good(capsys, "gitlab", "change-create-draft", title="t", target="main", source="b", body="x", assignee="octocat", reviewer=["a", "b"])
    assert answer == {"ok": True, "url": GITLAB_URL, "id": "7", "draft": True}
    args, sent = created(tools)
    assert "projects/:id/merge_requests" in args and "--input" in args
    assert sent == {"title": "Draft: t", "description": "x", "target_branch": "main", "source_branch": "b",
                    "assignee_ids": [11], "reviewer_ids": [12, 13]}
    assert not any("--description" in call_[1] or "x" in call_[1] for call_ in tools.calls)


def test_gitlab_change_create_draft_takes_the_defaults_glab_took(capsys, tools):
    gitlab_create(tools)
    good(capsys, "gitlab", "change-create-draft", body="x", title="t")
    _, sent = created(tools)
    assert sent == {"title": "Draft: t", "description": "x", "target_branch": "trunk", "source_branch": "here"}


def test_gitlab_change_create_draft_reads_the_named_project(capsys, tools):
    gitlab_create(tools)
    tools.on("glab", "api", "projects/o%2Fr", answer={"default_branch": "dev"})
    good(capsys, "gitlab", "change-create-draft", body="x", title="t", repo="o/r")
    args, sent = created(tools)
    assert "projects/o%2Fr/merge_requests" in args and sent["target_branch"] == "dev"


@pytest.mark.parametrize("title", ["Draft: t", "draft: t", "WIP: t"])
def test_gitlab_a_title_that_is_a_draft_gets_no_second_prefix(capsys, tools, title):
    gitlab_create(tools)
    good(capsys, "gitlab", "change-create-draft", body="x", title=title, target="m", source="b")
    assert created(tools)[1]["title"] == title


def test_gitlab_an_unknown_person_creates_nothing(capsys, tools):
    gitlab_create(tools)
    tools.on("glab", "api", "users?username=nobody", answer=[])
    tools.on("glab", "api", "users?username=near", answer=[{"id": 9, "username": "nearly"}])
    for name in ("nobody", "near"):
        error = refused(capsys, "gitlab", "change-create-draft", body="x", title="t", target="m", source="b", reviewer=name)
        assert error["code"] == "not-found" and name in error["reason"]
    assert not tools.calls_to("glab", "api", "-X", "POST")


@pytest.mark.parametrize("project", ["[]", {}, {"default_branch": ""}])
def test_gitlab_a_project_with_no_default_branch_creates_nothing(capsys, tools, project):
    gitlab_create(tools)
    tools.on("glab", "api", "projects/:id", answer=project)
    assert refused(capsys, "gitlab", "change-create-draft", body="x", title="t", source="b")["code"] == "bad-answer"
    assert not tools.calls_to("glab", "api", "-X", "POST")


def test_gitlab_a_detached_head_with_no_source_creates_nothing(capsys, tools):
    gitlab_create(tools)
    tools.on("git", "branch", "--show-current", answer="\n")
    code, answer = call(capsys, "gitlab", "change-create-draft", body="x", title="t", target="m")
    assert code == 2 and answer["error"]["code"] == "bad-payload"
    assert not tools.calls_to("glab", "api", "-X", "POST")


def test_github_change_create_draft_sends_the_body_on_stdin(capsys, tools):
    tools.on("gh", "pr", "create", answer="https://github.com/x/y/pull/7")
    good(capsys, "github", "change-create-draft", title="t", body="the body")
    assert tools.calls[0][2] == "the body" and "--body-file" in tools.calls[0][1]


def test_github_change_create_draft_omits_the_assignee_when_unset(capsys, tools):
    tools.on("gh", "pr", "create", answer="https://github.com/x/y/pull/7")
    good(capsys, "github", "change-create-draft", title="t", body="x")
    assert "--assignee" not in tools.calls[0][1]


def test_github_change_create_draft_joins_a_reviewer_list(capsys, tools):
    tools.on("gh", "pr", "create", answer="https://x.test/a/pull/7")
    good(capsys, "github", "change-create-draft", body="x", title="t", reviewer=["a", "b"])
    args = tools.calls[0][1]
    assert args[args.index("--reviewer") + 1] == "a,b"


def test_github_change_create_draft_without_a_url_is_a_bad_answer(capsys, tools):
    tools.on("gh", "pr", "create", answer="done")
    assert refused(capsys, "github", "change-create-draft", body="x", title="t")["code"] == "bad-answer"


@pytest.mark.parametrize("answer", ["done", {"iid": 7}, {"web_url": GITLAB_URL}])
def test_gitlab_change_create_draft_without_a_url_or_a_number_is_a_bad_answer(capsys, tools, answer):
    gitlab_create(tools)
    tools.on("glab", "api", "-X", "POST", answer=answer)
    assert refused(capsys, "gitlab", "change-create-draft", body="x", title="t", target="m", source="b")["code"] == "bad-answer"


@pytest.mark.parametrize("kind", KINDS)
def test_change_ready(capsys, tools, kind):
    tools.on(TOOL[kind], "pr" if kind == "github" else "mr", answer="")
    assert good(capsys, kind, "change-ready", id="7") == {"ok": True, "id": "7", "draft": False}
    assert {"github": "ready", "gitlab": "--ready"}[kind] in tools.calls[0][1]


@pytest.mark.parametrize("kind", KINDS)
def test_auth_status(capsys, tools, kind):
    tools.on(TOOL[kind], "auth", "status", answer="logged in")
    tools.on(TOOL[kind], "api", "user", answer={{"github": "login", "gitlab": "username"}[kind]: "me"})
    assert good(capsys, kind, "auth-status") == {"ok": True, "authenticated": True, "user": "me"}


@pytest.mark.parametrize("kind", KINDS)
def test_auth_status_not_logged_in_is_an_answer_not_a_refusal(capsys, tools, kind):
    tools.on(TOOL[kind], "auth", "status", answer=(1, "", "not logged in"))
    answer = good(capsys, kind, "auth-status")
    assert answer["authenticated"] is False and "auth login" in answer["reason"]


@pytest.mark.parametrize("kind", KINDS)
def test_payload_repo_reaches_the_command(capsys, tools, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer=CHANGE_META[kind])
    good(capsys, kind, "change-view", id="7", repo="o/r")
    args = tools.calls[0][1]
    assert args[args.index("--repo" if kind == "github" else "-R") + 1] == "o/r"


@pytest.mark.parametrize("kind", KINDS)
def test_an_answer_keeps_text_outside_the_console_encoding(tools, capsys, kind):
    tools.on(TOOL[kind], *VIEW[kind], answer={**CHANGE_META[kind], "title": "emoji \U0001f389"})
    assert good(capsys, kind, "change-view", id="7")["title"] == "emoji \U0001f389"


# ------------------------------------------------- real processes: more than 240 threads, bytes kept

CRLF_BODY = "first line\r\nsecond line\nthird é\r\n\r\nlast\r\n"
BIG_BODY = "paragraph of a long description\r\n" * 2000
THREADS = 245
PAGE = 100


def pages_of(items):
    return "".join(json.dumps(items[start:start + PAGE]) + "\n" for start in range(0, len(items), PAGE))


def github_thread_pages(piped):
    """245 threads of a root and a reply, over 3 pages of REST and 5 of GraphQL: more than the argument limit in all."""
    piped.on("gh", "repo", "view", answer={"nameWithOwner": "acme/widget"})
    piped.on("gh", "pr", "view", answer={"number": 7})
    comments, graph = [], ""
    for start in range(0, THREADS, PAGE // 2):
        nodes = [{"id": f"RT{n}", "isResolved": False, "comments": {"nodes": [
            {"databaseId": 2 * n + 1, "lastEditedAt": None}, {"databaseId": 2 * n + 2, "lastEditedAt": None}]}}
            for n in range(start, min(start + PAGE // 2, THREADS))]
        graph += json.dumps({"data": {"repository": {"pullRequest": {"reviewThreads": {"nodes": nodes}}}}}) + "\n"
    for n in range(THREADS):
        root = {"id": 2 * n + 1, "path": "a.txt", "line": 1, "side": "RIGHT", "user": {"login": "x"},
                "created_at": f"2026-01-01T{n:06d}", "body": CRLF_BODY + "x" * 300}
        reply = {"id": 2 * n + 2, "in_reply_to_id": 2 * n + 1, "path": "a.txt", "user": {"login": "y"},
                 "created_at": f"2026-01-02T{n:06d}", "body": f"reply {n}"}
        comments += [root, reply]
    piped.on("gh", "api", "graphql", answer=graph)
    piped.on("gh", "api", "--paginate", answer=pages_of(comments))


def gitlab_thread_pages(piped):
    piped.on("glab", "mr", "view", answer={"iid": 7, "web_url": "https://gitlab.example/a/-/merge_requests/7"})
    piped.on("glab", "api", "projects/:id", answer={"path_with_namespace": "acme/widget"})
    discussions, graph = [], ""
    for start in range(0, 2 * THREADS, PAGE):
        nodes = [{"id": f"gid://gitlab/Note/{n + 1}", "author": {"id": "gid://gitlab/User/1"}, "lastEditedBy": None}
                 for n in range(start, min(start + PAGE, 2 * THREADS))]
        graph += json.dumps({"data": {"project": {"mergeRequest": {"notes": {"nodes": nodes}}}}}) + "\n"
    for n in range(THREADS):
        position = {"new_line": 1, "new_path": "a.txt", "old_path": "a.txt"}
        discussions.append({"id": f"d{n}", "notes": [
            {"id": 2 * n + 1, "type": "DiffNote", "position": position, "author": {"username": "x"},
             "created_at": f"2026-01-01T{n:06d}", "body": CRLF_BODY + "x" * 300},
            {"id": 2 * n + 2, "type": "DiffNote", "position": position, "author": {"username": "y"},
             "created_at": f"2026-01-02T{n:06d}", "body": f"reply {n}"}]})
    piped.on("glab", "api", "graphql", answer=graph)
    piped.on("glab", "api", "--paginate", answer=pages_of(discussions))


THREAD_PAGES = {"github": github_thread_pages, "gitlab": gitlab_thread_pages}


@pytest.mark.parametrize("kind", KINDS)
def test_more_than_240_threads_arrive_whole_through_real_processes(capsys, piped, kind):
    THREAD_PAGES[kind](piped)
    answer = good(capsys, kind, "thread-list", id="7")
    assert answer["count"] == THREADS and len(answer["threads"]) == THREADS
    assert sum(len(json.dumps(thread)) for thread in answer["threads"]) > 40_000
    for thread in answer["threads"]:
        assert len(thread["notes"]) == 2 and thread["notes"][0]["body"].startswith(CRLF_BODY)
    listing = [call_ for call_ in piped.calls if "--paginate" in call_["args"] and "graphql" not in call_["args"]]
    assert len(listing) == 1 and "per_page=100" in " ".join(listing[0]["args"])
    assert all(sum(map(len, call_["args"])) < 2000 for call_ in piped.calls)


def sent_body(raw, key):
    """The text in the bytes a write sent: JSON for an API call, the raw body for `--body-file -`."""
    return json.loads(raw.decode("utf-8"))[key] if key else raw.decode("utf-8")


def github_body_rules(piped, body=None):
    piped.on("gh", "repo", "view", answer={"nameWithOwner": "acme/widget"})
    piped.on("gh", "pr", "view", answer={"number": 7, "isDraft": False, "headRefOid": "head7", "body": body or CRLF_BODY})
    piped.on("gh", "pr", "edit", answer="")
    piped.on("gh", "pr", "create", answer="https://github.com/x/y/pull/7\n")
    piped.on("gh", "api", "-X", "POST", answer={"id": 90, "html_url": "https://github.example/n/90"})


def gitlab_body_rules(piped, body=None):
    piped.on("glab", "mr", "view", answer={"iid": 7, "draft": False, "description": body or CRLF_BODY, "web_url": "https://gitlab.example/a/-/merge_requests/7",
                                           "diff_refs": {"base_sha": "b", "start_sha": "s", "head_sha": "h"}})
    piped.on("glab", "api", "projects/:id", answer={"default_branch": "main", "path_with_namespace": "acme/widget"})
    piped.on("glab", "api", "-X", "PUT", answer={"iid": 7})
    piped.on("glab", "api", "-X", "POST", answer={"iid": 7, "id": 90, "web_url": "https://gitlab.example/a/-/merge_requests/7",
                                                  "title": "Draft: t", "draft": True})


BODY_RULES = {"github": github_body_rules, "gitlab": gitlab_body_rules}
WRITES = [
    ("github", "change-update-body", {"id": "7", "body": ...}, ("pr", "edit"), None),
    ("github", "change-create-draft", {"title": "t", "body": ...}, ("pr", "create"), None),
    ("github", "change-comment", {"id": "7", "text": ...}, ("api", "-X", "POST"), "body"),
    ("gitlab", "change-update-body", {"id": "7", "body": ...}, ("api", "-X", "PUT"), "description"),
    ("gitlab", "change-create-draft", {"title": "t", "target": "m", "source": "b", "body": ...}, ("api", "-X", "POST"), "description"),
    ("gitlab", "change-comment", {"id": "7", "text": ...}, ("api", "-X", "POST"), "body"),
]


@pytest.mark.parametrize("body", [CRLF_BODY, BIG_BODY], ids=["crlf", "past-the-argument-limit"])
@pytest.mark.parametrize("kind,verb,payload,write,key", WRITES)
def test_a_body_reaches_the_forge_byte_for_byte_and_never_as_an_argument(capsys, piped, kind, verb, payload, write, key, body):
    BODY_RULES[kind](piped, body)
    good(capsys, kind, verb, **{name: body if value is ... else value for name, value in payload.items()})
    assert sent_body(piped.sent(*write)[-1], key) == body
    assert all(sum(map(len, call_["args"])) < 2000 for call_ in piped.calls)


def test_the_body_bytes_on_the_pipe_are_the_utf8_of_the_text_with_no_line_end_change(capsys, piped):
    BODY_RULES["github"](piped)
    good(capsys, "github", "change-update-body", id="7", body=CRLF_BODY)
    assert piped.sent("pr", "edit")[-1] == CRLF_BODY.encode("utf-8")


NOTE_READS = {
    "github": lambda piped, body: (
        piped.on("gh", "repo", "view", answer={"nameWithOwner": "acme/widget"}),
        piped.on("gh", "pr", "view", answer={"number": 7}),
        piped.on("gh", "api", "graphql", answer={"data": {"repository": {"pullRequest": {"comments": {
            "nodes": [{"databaseId": 1, "lastEditedAt": None}]}}}}}),
        piped.on("gh", "api", "--paginate", answer=[{"id": 1, "body": body, "user": {"login": "x"}}])),
    "gitlab": lambda piped, body: (
        piped.on("glab", "mr", "view", answer={"iid": 7}),
        piped.on("glab", "api", "projects/:id", answer={"path_with_namespace": "acme/widget"}),
        piped.on("glab", "api", "graphql", answer=gitlab_edits(1)),
        piped.on("glab", "api", "--paginate", answer=[{"id": 1, "body": body, "author": {"username": "x"}}])),
}


@pytest.mark.parametrize("kind", KINDS)
def test_a_crlf_body_round_trips_unchanged(capsys, piped, kind):
    BODY_RULES[kind](piped)
    good(capsys, kind, "change-comment", id="7", text=CRLF_BODY)
    received = sent_body(piped.sent("api", "-X", "POST")[-1], "body")
    NOTE_READS[kind](piped, received)
    assert good(capsys, kind, "note-list", id="7")["notes"][0]["body"] == CRLF_BODY


@pytest.mark.parametrize("kind", KINDS)
def test_a_diff_with_crlf_keeps_its_bytes(capsys, piped, kind):
    raw = "+line\r\n+é\r\n".encode("utf-8")
    piped.on("gh", "pr", "view", answer={"baseRefOid": "", "headRefOid": ""})
    piped.on(TOOL[kind], "pr" if kind == "github" else "mr", "diff", answer=raw)
    assert good(capsys, kind, "change-diff", id="7")["diff"] == raw.decode("utf-8")


def test_a_payload_on_stdin_keeps_its_line_ends(capsys, piped, monkeypatch):
    BODY_RULES["github"](piped)
    payload = json.dumps({"forge": "github", "id": "7", "body": CRLF_BODY}).encode("utf-8")
    monkeypatch.setattr(sys, "stdin", io.TextIOWrapper(io.BytesIO(payload), encoding="utf-8"))
    assert forge_cli.forge_main(["change-update-body"]) == 0
    capsys.readouterr()
    assert piped.sent("pr", "edit")[-1] == CRLF_BODY.encode("utf-8")


def view_answer(kind, body):
    return {"gitlab": {"iid": 7, "draft": False, "description": body}, "github": {"isDraft": False, "body": body}}[kind]


def body_writes(tools, kind):
    if kind == "github":
        tools.on("gh", "pr", "edit", answer="")
        tools.on("gh", "pr", "create", answer="https://github.com/x/y/pull/7\n")
    else:
        gitlab_create(tools)
        tools.on("glab", "api", "-X", "PUT", answer={"iid": 7})


BODY_VERBS = [("change-update-body", {"id": "7"}), ("change-create-draft", {"title": "t", "target": "m", "source": "b"})]


def test_every_verb_names_its_fields():
    assert set(forge_cli._FIELDS) == set(forge_cli.VERBS)


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("verb,payload", [
    ("change-update-body", {"id": "7", "body": "x", "description": "y"}),
    ("change-update-body", {"id": "7", "body": "x", "Body": ""}),
    ("change-create-draft", {"title": "t", "body": "x", "draft": False}),
    ("change-ready", {"id": "7", "body": ""}),
    ("change-comment", {"id": "7", "text": "x", "lines": 3}),
])
def test_an_unknown_field_is_refused_before_any_forge_call(capsys, tools, kind, verb, payload):
    code, answer = call(capsys, kind, verb, **payload)
    assert code == 2 and answer["error"]["code"] == "bad-payload" and tools.calls == []


@pytest.mark.parametrize("extra", ["--body-file", "--draft", "{}"])
def test_an_argument_after_the_payload_is_refused_before_any_forge_call(capsys, tools, extra):
    payload = json.dumps({"forge": "github", "id": "7", "body": "x"})
    assert forge_cli.forge_main(["change-update-body", payload, extra]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "bad-payload" and tools.calls == []


@pytest.mark.parametrize("kind", KINDS)
def test_a_flag_in_place_of_the_payload_is_refused_before_any_forge_call(capsys, tools, kind):
    assert forge_cli.forge_main(["change-update-body", "--body", ""]) == 2
    assert json.loads(capsys.readouterr().out)["error"]["code"] == "bad-payload" and tools.calls == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fields", [{}, {"body": ""}, {"body": "  \n"}, {"body": None}, {"body": 7}])
def test_a_create_never_writes_an_empty_description(capsys, tools, kind, fields):
    code, answer = call(capsys, kind, "change-create-draft", title="t", target="m", source="b", **fields)
    assert code == 2 and answer["error"]["code"] == "bad-payload" and tools.calls == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("verb,payload", BODY_VERBS)
def test_a_body_write_reads_the_description_back(capsys, tools, kind, verb, payload):
    body_writes(tools, kind)
    tools.on(TOOL[kind], *VIEW[kind], answer={"iid": 7})
    good(capsys, kind, verb, body="the text", **payload)
    assert len(tools.calls_to(TOOL[kind], *VIEW[kind])) >= 1
    last = [call_[1][:2] for call_ in tools.calls if call_[0] == TOOL[kind]][-1]
    assert tuple(last) == VIEW[kind]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("verb,payload", BODY_VERBS)
@pytest.mark.parametrize("shown", ["", "another text"])
def test_a_body_the_forge_did_not_keep_is_refused_and_named_by_change(capsys, tools, kind, verb, payload, shown):
    body_writes(tools, kind)
    tools.on(TOOL[kind], *VIEW[kind], answer=view_answer(kind, shown))
    error = refused(capsys, kind, verb, body="secret words", **payload)
    assert error["code"] == "body-not-kept" and error["id"] == "7"
    assert "secret words" not in json.dumps(error) and "another text" not in json.dumps(error)


@pytest.mark.parametrize("kind", KINDS)
def test_an_update_whose_read_back_fails_is_refused(capsys, tools, kind):
    body_writes(tools, kind)
    views = iter([view_answer(kind, "old"), (1, "", "boom")])
    tools.on(TOOL[kind], *VIEW[kind], answer=lambda *_: next(views))
    error = refused(capsys, kind, "change-update-body", id="7", body="new")
    assert error["code"] == "body-not-kept" and "read back" in error["reason"]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("shown", ["a\nb", "a\r\nb\n", "a\nb  \n\n"])
def test_changed_line_ends_or_an_end_trim_is_no_lost_write(capsys, tools, kind, shown):
    body_writes(tools, kind)
    tools.on(TOOL[kind], *VIEW[kind], answer=view_answer(kind, shown))
    good(capsys, kind, "change-update-body", id="7", body="a\r\nb")


def gitlab_pipeline(tools, pipeline, head="new"):
    tools.on("glab", "mr", "view", answer={"iid": 7, "sha": head, "head_pipeline": pipeline})


@pytest.mark.parametrize("word", ["failed", "success", "canceled", "skipped"])
def test_gitlab_a_final_pipeline_of_another_commit_reads_running(capsys, tools, word):
    gitlab_pipeline(tools, {"status": word, "sha": "old", "ref": "feature"})
    assert good(capsys, "gitlab", "ci-status", id="7")["status"] == "running"
    assert good(capsys, "gitlab", "change-view", id="7")["pipeline"]["status"] == "running"
    assert good(capsys, "gitlab", "ci-wait", id="7", budget=0)["status"] == "running"


@pytest.mark.parametrize("ref", ["feature", "refs/merge-requests/7/head"])
def test_gitlab_a_pipeline_of_the_change_head_keeps_its_word(capsys, tools, ref):
    gitlab_pipeline(tools, {"status": "failed", "sha": "new", "ref": ref})
    assert good(capsys, "gitlab", "ci-status", id="7")["status"] == "failed"


@pytest.mark.parametrize("ref", ["refs/merge-requests/7/merge", "refs/merge-requests/7/train"])
def test_gitlab_a_merged_results_pipeline_keeps_its_word(capsys, tools, ref):
    gitlab_pipeline(tools, {"status": "success", "sha": "merge-commit", "ref": ref})
    assert good(capsys, "gitlab", "ci-status", id="7")["status"] == "success"


@pytest.mark.parametrize("ref", ["refs/merge-requests/7/head", "feature/merge", "feature/train"])
def test_gitlab_a_ref_with_no_merge_commit_of_its_own_reads_running(capsys, tools, ref):
    gitlab_pipeline(tools, {"status": "success", "sha": "old", "ref": ref})
    assert good(capsys, "gitlab", "ci-status", id="7")["status"] == "running"


@pytest.mark.parametrize("pipeline", [{"status": "failed"}, {"status": "failed", "sha": ""}])
def test_gitlab_a_pipeline_that_names_no_commit_keeps_its_word(capsys, tools, pipeline):
    gitlab_pipeline(tools, pipeline)
    assert good(capsys, "gitlab", "ci-status", id="7")["status"] == "failed"


def github_change(number, state, fork=False):
    return {"number": number, "url": f"https://github.com/acme/widget/pull/{number}", "state": state,
            "headRefOid": f"c{number}", "baseRefName": f"t{number}", "isCrossRepository": fork}


def gitlab_change(number, state, fork=False):
    return {"iid": number, "web_url": f"https://gitlab.example/acme/widget/-/merge_requests/{number}", "state": state,
            "sha": f"c{number}", "target_branch": f"t{number}", "source_project_id": 2 if fork else 1, "target_project_id": 1}


CHANGE_LIST = {"github": ("pr", "list"), "gitlab": ("mr", "list")}
BRANCH_CHANGES = {
    "github": [github_change(3, "OPEN"), github_change(12, "OPEN", fork=True), github_change(9, "MERGED"), github_change(5, "CLOSED")],
    "gitlab": [gitlab_change(3, "locked"), gitlab_change(12, "opened", fork=True), gitlab_change(9, "merged"), gitlab_change(5, "closed")],
}
CHANGE_URL = {"github": "https://github.com/acme/widget/pull/{}", "gitlab": "https://gitlab.example/acme/widget/-/merge_requests/{}"}


@pytest.mark.parametrize("kind", KINDS)
def test_change_list_answers_every_change_of_the_branch_newest_first(capsys, tools, kind):
    tools.on(TOOL[kind], *CHANGE_LIST[kind], answer=BRANCH_CHANGES[kind])
    answer = good(capsys, kind, "change-list", branch="feat/x")
    assert answer["changes"] == [
        {"id": str(number), "url": CHANGE_URL[kind].format(number), "state": state, "head_sha": f"c{number}", "target": f"t{number}"}
        for number, state in ((9, "merged"), (5, "closed"), (3, "opened"))]
    assert answer["count"] == 3


@pytest.mark.parametrize("kind,expected", [
    ("github", ["pr", "list", "--head", "feat/x", "--state", "all", "--limit", "100", "--repo", "acme/widget", "--json"]),
    ("gitlab", ["mr", "list", "--source-branch", "feat/x", "--all", "--per-page", "100", "-R", "acme/widget", "-F", "json"]),
])
def test_change_list_asks_the_forge_for_one_page_of_every_state(capsys, tools, kind, expected):
    tools.on(TOOL[kind], *CHANGE_LIST[kind], answer=[])
    good(capsys, kind, "change-list", branch="feat/x", repo="acme/widget")
    assert tools.calls_to(TOOL[kind], *CHANGE_LIST[kind])[0][1][:len(expected)] == expected


@pytest.mark.parametrize("kind", KINDS)
def test_change_list_of_a_branch_with_no_change_is_empty(capsys, tools, kind):
    tools.on(TOOL[kind], *CHANGE_LIST[kind], answer=[])
    assert good(capsys, kind, "change-list", branch="feat/x") == {"ok": True, "changes": [], "count": 0}


@pytest.mark.parametrize("kind", KINDS)
def test_change_list_refuses_a_full_page_as_too_many(capsys, tools, kind):
    make = github_change if kind == "github" else gitlab_change
    tools.on(TOOL[kind], *CHANGE_LIST[kind], answer=[make(number, "MERGED" if kind == "github" else "merged") for number in range(1, 101)])
    assert refused(capsys, kind, "change-list", branch="feat/x")["code"] == "too-many"


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("payload", [{}, {"branch": ""}, {"branch": "-x"}, {"branch": ["feat/x"]}])
def test_change_list_without_a_branch_is_bad_input(capsys, tools, kind, payload):
    code, answer = call(capsys, kind, "change-list", **payload)
    assert code == 2 and answer["error"]["code"] == "bad-payload"
    assert not tools.calls_to(TOOL[kind])


@pytest.mark.parametrize("kind", KINDS)
def test_change_list_forge_failure_is_the_port_code(capsys, tools, kind):
    tools.on(TOOL[kind], *CHANGE_LIST[kind], answer=(1, "", "HTTP 401: Bad credentials"))
    assert refused(capsys, kind, "change-list", branch="feat/x")["code"] == "auth"


HAND_BUILT = Path(__file__).parent / "hand_built"
CHANGE_7 = {"gitlab": "https://gitlab.example/x/y/-/merge_requests/7", "github": "https://github.example/x/y/pull/7"}
NO_JOB_URL = {"gitlab": "https://gitlab.example/x/y/-/pipelines/50", "github": "https://github.example/x/y/pull/7/checks"}
GITLAB_STATES = {
    "success": "success", "failed": "failed", "canceled": "canceled", "manual": "not-started", "skipped": "not-started",
    "created": "running", "pending": "running", "preparing": "running", "running": "running", "scheduled": "running",
    "waiting_for_resource": "running", "waiting_for_callback": "running", "canceling": "running", "a_new_word": "running",
}
GITHUB_STATES = {
    "completed success": "success", "completed failure": "failed", "completed timed_out": "failed", "completed stale": "failed",
    "completed startup_failure": "failed", "completed cancelled": "canceled", "completed skipped": "not-started",
    "completed neutral": "not-started", "completed action_required": "running", "completed a_new_word": "running",
    "queued": "running", "in_progress": "running", "waiting": "running", "requested": "running", "pending": "running",
}
RAW_STATES = {"gitlab": GITLAB_STATES, "github": GITHUB_STATES}
RAW_WORD = {"gitlab": {"success": "success", "failed": "failed", "canceled": "canceled", "not-started": "manual", "running": "running"},
            "github": {"success": "completed success", "failed": "completed failure", "canceled": "completed cancelled",
                       "not-started": "completed skipped", "running": "in_progress"}}


def saved(name):
    return json.loads((HAND_BUILT / name).read_text(encoding="utf-8"))


def write_proof(name, value):
    folder = os.environ.get("AFKV2_EVIDENCE")
    if folder:
        Path(folder, name).write_text(json.dumps(value, indent=1), encoding="utf-8")


def job_url(kind, ident):
    return f"https://{kind}.example/x/y/jobs/{ident}"


def forge_job(kind, ident, name, raw):
    if kind == "gitlab":
        return {"id": ident, "name": name, "status": raw, "web_url": job_url(kind, ident)}
    status, _, conclusion = raw.partition(" ")
    return {"id": ident, "name": name, "status": status, "conclusion": conclusion or None, "html_url": job_url(kind, ident)}


def as_pages(kind, pages):
    """The stdout of a paginated call: 1 JSON document per page."""
    total = sum(len(page) for page in pages)
    return "\n".join(json.dumps(page if kind == "gitlab" else {"total_count": total, "check_runs": page}) for page in pages)


JOBS_CALL = {"gitlab": ("api", "--paginate", "projects/9/pipelines/50/jobs?per_page=100"),
             "github": ("api", "--paginate", "repos/x/y/commits/a1/check-runs?per_page=100&filter=all")}


def change_with_jobs(tools, kind, *pages, **view):
    """An open Draft change at commit a1 whose job list holds `pages`, each a list of (id, name, raw state)."""
    if kind == "gitlab":
        tools.on("glab", "mr", "view", answer={
            "iid": 7, "web_url": CHANGE_7[kind], "sha": "a1", "state": "opened", "draft": True,
            "head_pipeline": {"id": 50, "project_id": 9, "sha": "a1", "status": "success", "web_url": NO_JOB_URL[kind]}, **view})
    else:
        tools.on("gh", "repo", "view", answer={"nameWithOwner": "x/y"})
        tools.on("gh", "pr", "view", answer={"number": 7, "url": CHANGE_7[kind], "headRefOid": "a1", "state": "OPEN", "isDraft": True, **view})
    tools.on(TOOL[kind], *JOBS_CALL[kind], answer=as_pages(kind, [[forge_job(kind, *job) for job in page] for page in pages]))


def writes(tools):
    return [args for _, args, _ in tools.calls if "-X" in args or args[:2] in (["mr", "update"], ["pr", "ready"], ["workflow", "run"], ["run", "rerun"])]


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_reads_each_raw_state_as_one_word(capsys, tools, kind):
    raw = RAW_STATES[kind]
    change_with_jobs(tools, kind, [(number, word, word) for number, word in enumerate(raw, start=1)])
    answer = good(capsys, kind, "job-view", id="7", job=list(raw))
    assert {job["name"]: job["state"] for job in answer["jobs"]} == raw


def test_job_view_gives_the_same_keys_on_both_forges(capsys, tools):
    asked = {"id": "7", "job": ["on page 2", "full-build", "nobody"]}
    answers, proof = {}, []
    for kind in KINDS:
        word = RAW_WORD[kind]
        pages = [[(12, "full-build", word["failed"]), (11, "lint", word["success"])],
                 [(3, "full-build", word["success"]), (2, "on page 2", word["not-started"])]]
        change_with_jobs(tools, kind, *pages)
        answers[kind] = good(capsys, kind, "job-view", **asked)
        proof.append({"forge": kind, "request": asked, "jobs on the forge, per page [id, name, raw state]": pages, "answer": answers[kind]})
        assert answers[kind] == {"ok": True, "id": "7", "head_sha": "a1", "count": 3, "jobs": [
            {"name": "on page 2", "state": "not-started", "url": job_url(kind, 2)},
            {"name": "full-build", "state": "failed", "url": job_url(kind, 12)},
            {"name": "nobody", "state": "missing", "url": NO_JOB_URL[kind]}]}
        assert len(tools.calls_to(TOOL[kind], "api")) == 1 and not writes(tools)
    write_proof("job-view.json", proof)


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_the_newest_run_decides_in_any_order(capsys, tools, kind):
    word = RAW_WORD[kind]
    change_with_jobs(tools, kind, [(3, "full-build", word["success"])], [(12, "full-build", word["running"]), (4, "full-build", word["failed"])])
    assert good(capsys, kind, "job-view", id="7", job="full-build")["jobs"] == [
        {"name": "full-build", "state": "running", "url": job_url(kind, 12)}]


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_takes_a_name_exactly_and_once(capsys, tools, kind):
    change_with_jobs(tools, kind, [(1, "Full-Build", RAW_WORD[kind]["success"])])
    answer = good(capsys, kind, "job-view", id="7", job=["full-build", "Full-Build", "full-build"])
    assert [(job["name"], job["state"]) for job in answer["jobs"]] == [("full-build", "missing"), ("Full-Build", "success")]


def test_job_view_reads_the_recorded_gitlab_answer_of_a_fork(capsys, tools):
    recorded = saved("forge-jobs-recorded.json")["gitlab"]
    pipeline = recorded["merge_request"]["head_pipeline"]
    tools.on("glab", "mr", "view", answer=recorded["merge_request"])
    tools.on("glab", "api", "--paginate", f"projects/{pipeline['project_id']}/pipelines/{pipeline['id']}/jobs?per_page=100",
             answer="\n".join(json.dumps(page) for page in recorded["job_pages"]))
    answer = good(capsys, "gitlab", "job-view", id="4829", job=["govulncheck", "lint", "tests:unit"], repo="gitlab-org/cli")
    assert [job["state"] for job in answer["jobs"]] == ["not-started", "failed", "success"]
    assert answer["head_sha"] == recorded["merge_request"]["sha"] and answer["jobs"][0]["url"].endswith("/-/jobs/19230591511")


def test_job_view_reads_the_recorded_github_answer(capsys, tools):
    recorded = saved("forge-jobs-recorded.json")["github"]
    tools.on("gh", "pr", "view", answer={"number": 233, "url": "u", "headRefOid": recorded["head_sha"]})
    tools.on("gh", "api", "--paginate", f"repos/x/y/commits/{recorded['head_sha']}/check-runs?per_page=100&filter=all",
             answer="".join(json.dumps(page) for page in recorded["check_run_pages"]))
    answer = good(capsys, "github", "job-view", id="233", job=["afkv2 (engine)", "afkv2 (skills-run)"], repo="x/y")
    assert [job["state"] for job in answer["jobs"]] == ["success", "success"] and answer["jobs"][0]["url"].endswith("/job/157822618135")


def test_gitlab_job_view_reads_running_while_the_pipeline_is_of_an_older_commit(capsys, tools):
    change_with_jobs(tools, "gitlab", [(1, "full-build", "success")], sha="a2")
    answer = good(capsys, "gitlab", "job-view", id="7", job="full-build")
    assert answer["head_sha"] == "a2" and answer["jobs"] == [{"name": "full-build", "state": "running", "url": NO_JOB_URL["gitlab"]}]


def test_gitlab_job_view_with_no_pipeline_reads_missing(capsys, tools):
    change_with_jobs(tools, "gitlab", [], head_pipeline=None)
    assert good(capsys, "gitlab", "job-view", id="7", job="full-build")["jobs"] == [
        {"name": "full-build", "state": "missing", "url": CHANGE_7["gitlab"] + "/pipelines"}]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fields", [
    {}, {"job": ""}, {"job": "  "}, {"job": []}, {"job": ["a", " "]}, {"job": ["a", 1]}, {"job": {"a": 1}}, {"job": 7},
    {"job": "a", "budget": "soon"}, {"job": "a", "budget": -1}, {"job": "a", "budget": True}, {"job": "a", "budget": 1.5},
    {"job": "a", "interval": 0}, {"job": "a", "interval": [1]}, {"job": "a", "wait": 1}])
def test_job_view_a_bad_request_is_bad_payload_and_reads_nothing(capsys, tools, kind, fields):
    code, answer = call(capsys, kind, "job-view", id="7", **fields)
    assert code == 2 and answer["error"]["code"] == "bad-payload" and tools.calls == []


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_a_failed_read_with_no_budget_gives_the_code_of_the_port(capsys, tools, no_sleep, kind):
    change_with_jobs(tools, kind, [])
    tools.on(TOOL[kind], *JOBS_CALL[kind], answer=(1, "", f"{TOOL[kind]}: HTTP 403"))
    assert refused(capsys, kind, "job-view", id="7", job="a")["code"] == "forbidden"
    assert no_sleep == []


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("text", ["7", '{"message": "x"}', '[{"name": "a"}]', '{"check_runs": [1]}'])
def test_job_view_a_job_list_of_another_shape_is_a_bad_answer(capsys, tools, kind, text):
    change_with_jobs(tools, kind, [])
    tools.on(TOOL[kind], *JOBS_CALL[kind], answer=text)
    assert refused(capsys, kind, "job-view", id="7", job="a")["code"] == "bad-answer"


def jobs_over_time(tools, kind, *reads):
    """The job list per read: a raw word for the job `a`, None for no job, or a (exit, stdout, stderr) failure."""
    change_with_jobs(tools, kind, [])
    left = iter(reads)

    def answer(*_):
        read = next(left)
        if isinstance(read, tuple):
            return read
        return as_pages(kind, [[forge_job(kind, 1, "a", RAW_WORD[kind][read])] if read else []])
    tools.on(TOOL[kind], *JOBS_CALL[kind], answer=answer)


BOOM = (1, "", "boom")


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("last", ["success", "failed", "canceled"])
def test_job_view_with_a_budget_waits_for_the_final_state(capsys, tools, no_sleep, kind, last):
    jobs_over_time(tools, kind, None, "not-started", "running", last)
    answer = good(capsys, kind, "job-view", id="7", job="a", budget=1000)
    assert answer["jobs"][0]["state"] == last and answer["elapsed"] == 540 and no_sleep == [180] * 3 and "reason" not in answer


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_waits_until_each_named_job_is_final(capsys, tools, no_sleep, kind):
    word = RAW_WORD[kind]
    change_with_jobs(tools, kind, [(1, "a", word["success"]), (2, "b", word["running"])])
    answer = good(capsys, kind, "job-view", id="7", job=["a", "b"], budget=3, interval=2)
    assert [job["state"] for job in answer["jobs"]] == ["success", "running"]
    assert answer["elapsed"] == 3 and "budget" in answer["reason"] and no_sleep == [2, 1]


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_ends_the_wait_after_3_failed_reads_in_a_row(capsys, tools, no_sleep, kind):
    jobs_over_time(tools, kind, BOOM, BOOM, "running", BOOM, BOOM, BOOM)
    error = refused(capsys, kind, "job-view", id="7", job="a", budget=1000, interval=1)
    assert error["code"] == "unreadable" and error["elapsed"] == 5 and "boom" in error["reason"]


def test_job_view_a_failed_last_read_keeps_the_last_readable_answer(capsys, tools, no_sleep):
    jobs_over_time(tools, "gitlab", "running", BOOM)
    answer = good(capsys, "gitlab", "job-view", id="7", job="a", budget=1, interval=1)
    assert answer["jobs"][0]["state"] == "running" and "budget" in answer["reason"]


def test_job_view_a_budget_with_no_readable_answer_is_unreadable(capsys, tools, no_sleep):
    jobs_over_time(tools, "gitlab", BOOM, BOOM)
    assert refused(capsys, "gitlab", "job-view", id="7", job="a", budget=1, interval=1)["code"] == "unreadable"


@pytest.mark.parametrize("kind", KINDS)
def test_job_view_with_no_budget_reads_once(capsys, tools, no_sleep, kind):
    jobs_over_time(tools, kind, "running")
    answer = good(capsys, kind, "job-view", id="7", job="a")
    assert "elapsed" not in answer and "reason" not in answer and no_sleep == []


STARTS = "forge-starts-hand-made.json"
START_CALL = {"play": ("api", "-X", "POST", "projects/9/jobs/501/play"), "retry": ("api", "-X", "POST", "projects/9/jobs/501/retry")}


def gitlab_starts(tools, **answers):
    """Answers the 2 start calls of the job 501 as saved; `answers` replaces 1 of them."""
    for action, prefix in START_CALL.items():
        tools.on("glab", *prefix, answer=answers.get(action, saved(STARTS)[action]))


def refused_start(reason):
    answer = saved(STARTS)["refused"][reason]
    return answer["exit"], answer["stdout"], answer["stderr"]


@pytest.mark.parametrize("raw,action", [("manual", "play"), ("skipped", "play"), ("failed", "retry"), ("canceled", "retry")])
def test_gitlab_job_start_plays_or_retries_the_newest_run(capsys, tools, raw, action):
    change_with_jobs(tools, "gitlab", [(400, "full-build", "success"), (501, "full-build", raw), (900, "lint", "running")])
    gitlab_starts(tools)
    answer = good(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert answer == {"ok": True, "id": "7", "head_sha": "a1", "job": "full-build", "started": True, "state": "running",
                      "url": saved(STARTS)[action]["web_url"]}
    assert [tuple(args) for args in writes(tools)] == [START_CALL[action]]


@pytest.mark.parametrize("raw,state", [(raw, state) for raw, state in GITLAB_STATES.items() if state in ("running", "success")])
def test_gitlab_job_start_writes_nothing_while_the_job_runs_or_after_it_succeeded(capsys, tools, raw, state):
    change_with_jobs(tools, "gitlab", [(501, "full-build", raw)])
    answer = good(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert (answer["started"], answer["state"], answer["url"]) == (False, state, job_url("gitlab", 501)) and not writes(tools)


def test_gitlab_job_start_writes_nothing_while_the_pipeline_is_of_an_older_commit(capsys, tools):
    change_with_jobs(tools, "gitlab", [(501, "full-build", "manual")], sha="a2")
    answer = good(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert (answer["started"], answer["state"], answer["head_sha"]) == (False, "running", "a2") and not writes(tools)


def test_gitlab_job_start_of_no_such_job_is_not_found(capsys, tools):
    change_with_jobs(tools, "gitlab", [(1, "lint", "success")])
    error = refused(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert error["code"] == "not-found" and "full-build" in error["reason"] and error["url"] == NO_JOB_URL["gitlab"] and not writes(tools)


@pytest.mark.parametrize("raw,action", [("manual", "play"), ("failed", "retry")])
@pytest.mark.parametrize("why,code", [("no-right", "forbidden"), ("not-playable", "bad-request"), ("too-many", "rate-limited")])
def test_gitlab_job_start_a_refused_start_gives_the_link_of_the_job(capsys, tools, raw, action, why, code):
    change_with_jobs(tools, "gitlab", [(501, "full-build", raw)])
    gitlab_starts(tools, **{action: refused_start(why)})
    error = refused(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert (error["code"], error["url"]) == (code, job_url("gitlab", 501))
    assert refused_start(why)[2].strip() in error["reason"]


@pytest.mark.parametrize("said", [[], "", {}, {"id": 501}])
def test_gitlab_job_start_an_answer_that_shows_no_started_job_gives_the_link(capsys, tools, said):
    change_with_jobs(tools, "gitlab", [(501, "full-build", "manual")])
    gitlab_starts(tools, play=said)
    error = refused(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert (error["code"], error["url"]) == ("bad-answer", job_url("gitlab", 501))


@pytest.mark.parametrize("raw", [*GITHUB_STATES, None])
def test_github_job_start_starts_nothing(capsys, tools, raw):
    change_with_jobs(tools, "github", [(5, "full-build", raw)] if raw else [])
    error = refused(capsys, "github", "job-start", id="7", job="full-build")
    assert error["code"] == "not-supported" and not writes(tools)
    assert error["url"] == (job_url("github", 5) if raw else NO_JOB_URL["github"])


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("fields", [{}, {"job": " "}, {"job": ["full-build"]}, {"job": 7}, {"job": "a", "budget": 1}])
def test_job_start_a_bad_request_is_bad_payload_and_calls_nothing(capsys, tools, kind, fields):
    code, answer = call(capsys, kind, "job-start", id="7", **fields)
    assert code == 2 and answer["error"]["code"] == "bad-payload" and tools.calls == []


def test_job_start_the_requests_and_answers_on_both_forges(capsys, tools):
    proof = []
    for kind, raw, said in (("gitlab", "manual", None), ("gitlab", "failed", None), ("gitlab", "running", None),
                            ("gitlab", "manual", "no-right"), ("github", "completed skipped", None)):
        tools.calls.clear()
        change_with_jobs(tools, kind, [(501, "full-build", raw)])
        gitlab_starts(tools, **({"play": refused_start(said)} if said else {}))
        _, answer = call(capsys, kind, "job-start", id="7", job="full-build")
        proof.append({"forge": kind, "raw state before": raw, "writes on the forge": [" ".join(args) for args in writes(tools)], "answer": answer})
    write_proof("job-start.json", proof)
    assert [len(entry["writes on the forge"]) for entry in proof] == [1, 1, 0, 1, 0]
    assert [entry["answer"].get("started") or entry["answer"].get("error", {}).get("code") for entry in proof] == [
        True, True, None, "forbidden", "not-supported"]


DRAFT_WRITE = {"gitlab": ["mr", "update", "7", "--draft"], "github": ["pr", "ready", "7", "--undo"]}


def draft_change(tools, kind, *reads, write=""):
    """The change as each read in turn shows it: (draft, open state), or a (exit, stdout, stderr) failure."""
    left = iter(reads)

    def view(*_):
        read = next(left)
        if len(read) == 3:
            return read
        draft, state = read
        if kind == "gitlab":
            return 0, json.dumps({"iid": 7, "draft": draft, "state": state, "title": "t"}), ""
        return 0, json.dumps({"number": 7, "isDraft": draft, "state": {"opened": "OPEN"}.get(state, state.upper())}), ""
    tools.on(TOOL[kind], *VIEW[kind], answer=view)
    tools.on(TOOL[kind], *DRAFT_WRITE[kind][:2], answer=write)


@pytest.mark.parametrize("kind", KINDS)
def test_change_draft_sets_the_flag_and_reads_it_back(capsys, tools, kind):
    draft_change(tools, kind, (False, "opened"), (True, "opened"))
    assert good(capsys, kind, "change-draft", id="7") == {"ok": True, "id": "7", "draft": True, "was_draft": False}
    assert writes(tools) == [DRAFT_WRITE[kind]]


@pytest.mark.parametrize("kind", KINDS)
def test_change_draft_writes_nothing_to_a_draft_change(capsys, tools, kind):
    draft_change(tools, kind, (True, "opened"))
    assert good(capsys, kind, "change-draft", id="7") == {"ok": True, "id": "7", "draft": True, "was_draft": True}
    assert not writes(tools)


@pytest.mark.parametrize("kind", KINDS)
def test_change_draft_refuses_when_the_change_still_reads_ready(capsys, tools, kind):
    draft_change(tools, kind, (False, "opened"), (False, "opened"))
    error = refused(capsys, kind, "change-draft", id="7")
    assert (error["code"], error["id"]) == ("draft-not-set", "7") and writes(tools) == [DRAFT_WRITE[kind]]


@pytest.mark.parametrize("kind", KINDS)
@pytest.mark.parametrize("state", ["merged", "closed"])
@pytest.mark.parametrize("draft", [True, False])
def test_change_draft_refuses_a_change_that_is_not_open(capsys, tools, kind, state, draft):
    draft_change(tools, kind, (draft, state))
    error = refused(capsys, kind, "change-draft", id="7")
    assert (error["code"], error["change_state"]) == ("change-not-open", state) and not writes(tools)


@pytest.mark.parametrize("kind", KINDS)
def test_change_draft_a_failed_read_or_write_is_never_ok(capsys, tools, kind):
    failure = (1, "", "HTTP 403")
    for reads, write in (((failure,), ""), (((False, "opened"),), failure), (((False, "opened"), failure), "")):
        draft_change(tools, kind, *reads, write=write)
        assert refused(capsys, kind, "change-draft", id="7")["code"] == "forbidden"


@pytest.mark.parametrize("kind", KINDS)
def test_change_draft_takes_the_named_repository(capsys, tools, kind):
    draft_change(tools, kind, (False, "opened"), (True, "opened"))
    good(capsys, kind, "change-draft", id="7", repo="x/y")
    assert all("x/y" in args for _, args, _ in tools.calls) and len(tools.calls) == 3


def test_change_draft_the_requests_and_answers_on_both_forges(capsys, tools):
    proof = []
    for kind in KINDS:
        for reads in (((False, "opened"), (True, "opened")), ((False, "opened"), (False, "opened")), ((False, "merged"),)):
            tools.calls.clear()
            draft_change(tools, kind, *reads)
            _, answer = call(capsys, kind, "change-draft", id="7")
            proof.append({"forge": kind, "reads of the forge [draft, state]": reads,
                          "writes on the forge": [" ".join(args) for args in writes(tools)], "answer": answer})
    write_proof("change-draft.json", proof)
    assert [entry["answer"].get("draft") or entry["answer"]["error"]["code"] for entry in proof] == [True, "draft-not-set", "change-not-open"] * 2


def merged_results(tools, parents, raw, ref="refs/merge-requests/7/merge"):
    """The pipeline of a merge commit: its jobs name the parents of that commit."""
    pipeline = {"id": 50, "project_id": 9, "sha": "merge1", "ref": ref, "status": "success", "web_url": NO_JOB_URL["gitlab"]}
    change_with_jobs(tools, "gitlab", head_pipeline=pipeline)
    job = forge_job("gitlab", 501, "full-build", raw) | {"commit": {"id": "merge1", "parent_ids": parents}}
    tools.on("glab", *JOBS_CALL["gitlab"], answer=[job])
    gitlab_starts(tools)


@pytest.mark.parametrize("ref", ["refs/merge-requests/7/merge", "refs/merge-requests/7/train"])
@pytest.mark.parametrize("parents,state", [(["base", "a1"], "success"), (["base", "older"], "running"), ([], "running")])
def test_gitlab_job_view_of_a_merge_commit_counts_only_with_the_head_as_parent(capsys, tools, ref, parents, state):
    merged_results(tools, parents, "success", ref)
    answer = good(capsys, "gitlab", "job-view", id="7", job="full-build")
    assert answer["head_sha"] == "a1" and answer["jobs"][0]["state"] == state


@pytest.mark.parametrize("parents,started", [(["base", "a1"], True), (["base", "older"], False)])
def test_gitlab_job_start_on_a_merge_commit_starts_only_with_the_head_as_parent(capsys, tools, parents, started):
    merged_results(tools, parents, "manual")
    assert good(capsys, "gitlab", "job-start", id="7", job="full-build")["started"] is started
    assert len(writes(tools)) == started


@pytest.mark.parametrize("raw,state", [("success", "success"), ("failed", "failed"), ("canceling", "running")])
def test_gitlab_job_start_gives_the_state_of_the_new_job_and_a_link(capsys, tools, raw, state):
    change_with_jobs(tools, "gitlab", [(501, "full-build", "manual")])
    gitlab_starts(tools, play={"id": 501, "name": "full-build", "status": raw})
    answer = good(capsys, "gitlab", "job-start", id="7", job="full-build")
    assert (answer["state"], answer["url"]) == (state, job_url("gitlab", 501))


def test_github_job_start_with_unreadable_checks_still_gives_the_link(capsys, tools):
    change_with_jobs(tools, "github", [])
    tools.on("gh", *JOBS_CALL["github"], answer=(1, "", "gh: Forbidden (HTTP 403)"))
    error = refused(capsys, "github", "job-start", id="7", job="full-build")
    assert (error["code"], error["url"]) == ("not-supported", NO_JOB_URL["github"])


@pytest.mark.parametrize("kind,head", [("gitlab", {"sha": None}), ("github", {"headRefOid": ""})])
def test_job_view_with_no_head_commit_is_a_bad_answer(capsys, tools, kind, head):
    change_with_jobs(tools, kind, [], **head)
    assert refused(capsys, kind, "job-view", id="7", job="a")["code"] == "bad-answer"
    assert not tools.calls_to(TOOL[kind], "api")


def test_gitlab_job_view_reads_the_head_commit_of_the_diff_and_the_named_project(capsys, tools):
    change_with_jobs(tools, "gitlab", sha=None, diff_refs={"head_sha": "a1"}, head_pipeline={"id": 50, "sha": "a1"})
    tools.on("glab", "api", "--paginate", "projects/x%2Fy/pipelines/50/jobs?per_page=100", answer=[{"id": 1, "name": "a", "status": "success"}])
    answer = good(capsys, "gitlab", "job-view", id="7", job="a", repo="x/y")
    assert answer["head_sha"] == "a1" and answer["jobs"] == [{"name": "a", "state": "success", "url": ""}]


@pytest.mark.parametrize("reads,was_draft", [
    ([{"draft": False, "title": "WIP: x"}, {"draft": True, "title": "Draft: WIP: x"}], False),
    ([{"draft": False, "title": "x", "state": "locked"}, {"draft": True, "title": "Draft: x"}], False),
    ([{"title": "Draft: x"}], True)])
def test_gitlab_change_draft_trusts_the_flag_before_the_title(capsys, tools, reads, was_draft):
    left = iter(reads)
    tools.on("glab", "mr", "view", answer=lambda *_: (0, json.dumps({"iid": 7, "state": "opened", **next(left)}), ""))
    tools.on("glab", "mr", "update", answer="")
    assert good(capsys, "gitlab", "change-draft", id="7")["was_draft"] is was_draft
    assert len(writes(tools)) == len(reads) - 1
