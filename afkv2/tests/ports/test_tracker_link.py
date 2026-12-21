"""link-put: the url of a change on its ticket, once per url, on Jira and on GitHub issues."""

from __future__ import annotations

import json

import pytest

from port_fakes import FakeResp, http_error
from tracker import envelope, github_issues, jira

URL = "https://f.test/o/r/pull/12"
LINK = ("POST", "/rest/api/3/issue/PROJ-1/remotelink")
PAYLOAD = {"key": "PROJ-1", "url": URL, "title": "Add the  widget\nexport"}


def refused(call, payload):
    with pytest.raises(envelope.Refusal) as caught:
        call(payload)
    return caught.value


# Jira


@pytest.mark.parametrize("status, posted", [(201, True), (200, False)])
def test_jira_sends_one_remote_link_keyed_by_the_change_url(fake_jira, status, posted):
    client = fake_jira({LINK: FakeResp({"id": 10000, "self": "https://n.test/x"}, status=status)})
    answer = jira.link_put(PAYLOAD)
    assert answer == {"ok": True, "link_id": "10000", "url": "https://n.test/browse/PROJ-1", "posted": posted}
    [(method, path, data)] = client.writes()
    assert json.loads(data) == {"globalId": URL, "object": {"url": URL, "title": "Add the widget export"}}


def test_jira_answers_a_refused_link_as_its_status_code(fake_jira):
    fake_jira({LINK: http_error(403, b"no link permission")})
    assert refused(jira.link_put, PAYLOAD).code == "forbidden"


@pytest.mark.parametrize("change, code", [({"url": "f.test/12"}, "bad-payload"), ({"url": "https://f.test/a b"}, "bad-payload"),
                                          ({"title": " "}, "bad-payload"), ({"url": None}, "bad-payload")])
def test_jira_refuses_bad_input_before_any_call(fake_jira, change, code):
    client = fake_jira({})
    assert refused(jira.link_put, {**PAYLOAD, **change}).code == code
    assert client.calls == []


# GitHub issues


def test_github_posts_one_comment_that_starts_with_the_change_url(tools):
    tools.on("gh", "issue", "view", answer={"comments": [{"body": "afkv2 change https://f.test/o/r/pull/9", "url": "u9"}]})
    tools.on("gh", "issue", "comment", answer="https://github.com/o/r/issues/7#issuecomment-555\n")
    answer = github_issues.link_put({**PAYLOAD, "key": "7", "repo": "o/r"})
    assert answer == {"ok": True, "link_id": "555", "url": "https://github.com/o/r/issues/7#issuecomment-555", "posted": True}
    [(_, args, stdin)] = tools.calls_to("gh", "issue", "comment")
    assert args[:3] == ["issue", "comment", "7"] and "--attach" not in args
    assert stdin == f"afkv2 change {URL}\n\nAdd the widget export\n"


def test_github_posts_nothing_when_the_issue_holds_the_link(tools):
    found = {"body": f"afkv2 change {URL}\n\nold title", "url": "https://github.com/o/r/issues/7#issuecomment-41"}
    tools.on("gh", "issue", "view", answer={"comments": [found]})
    answer = github_issues.link_put({**PAYLOAD, "key": "7", "repo": "o/r"})
    assert answer == {"ok": True, "link_id": "41", "url": found["url"], "posted": False}
    assert tools.calls_to("gh", "issue", "comment") == []
