"""The Claude CLI step and the removal of the old advisor value, through an in-process fake of the claude program."""

import json

import pytest

import claude_cli
import setup
import tools
from conftest import FakeRunner


class ClaudeRunner(FakeRunner):
    """FakeRunner plus a fake claude program: no test runs the real CLI, an update or a model call."""

    def __init__(self, places):
        super().__init__(places)
        self.paths["claude"] = "/home/me/.local/bin/claude"
        self.version = "2.1.322"
        self.update_to = None

    def __call__(self, argv, env=None, timeout=300):
        if str(argv[0]).endswith("claude"):
            self.calls.append(list(argv))
            if argv[1] == "--version":
                return tools.Result(0, f"{self.version} (Claude Code)\n")
            if argv[1] == "update":
                if self.update_to:
                    old, self.version = self.version, self.update_to
                    return tools.Result(0, f"Successfully updated from {old} to version {self.version}\n")
                return tools.Result(0, "Claude is up to date!\n")
        return super().__call__(argv, env, timeout)

    def claude_calls(self, verb):
        return [c for c in self.calls if str(c[0]).endswith("claude") and c[1] == verb]


@pytest.fixture
def claude(places):
    return ClaudeRunner(places)


def releases(latest="2.1.322", stable="2.1.311"):
    return lambda url: {"latest": latest, "stable": stable}[url.rsplit("/", 1)[1]]


def write_settings(places, **values):
    places.claude_user_settings.parent.mkdir(parents=True, exist_ok=True)
    places.claude_user_settings.write_text(json.dumps(values), encoding="utf-8")


def settings(places):
    return json.loads(places.claude_user_settings.read_text(encoding="utf-8"))


# ================================================================== version

def test_a_current_cli_runs_no_update(places, claude, env):
    answer = claude_cli.check_version(places, claude, env, releases())
    assert answer["ok"] and answer["action"] == "current" and answer["channel"] == "latest"
    assert not claude.claude_calls("update")


def test_an_older_cli_is_updated_and_needs_a_new_session(places, claude, env):
    claude.version, claude.update_to = "2.1.300", "2.1.322"
    answer = claude_cli.check_version(places, claude, env, releases())
    assert answer["ok"] and answer["action"] == "updated" and answer["new_session"]
    assert answer["installed"] == "2.1.322"


def test_an_update_that_installs_nothing_is_refused_with_the_commands(places, claude, env):
    claude.version = "2.1.300"
    answer = claude_cli.check_version(places, claude, env, releases())
    assert not answer["ok"] and answer["error"]["code"] == "update-required"
    assert "winget upgrade Anthropic.ClaudeCode" in answer["commands"]


def test_the_stable_channel_is_the_target_of_a_stable_developer(places, claude, env):
    write_settings(places, autoUpdatesChannel="stable")
    claude.version = "2.1.321"
    answer = claude_cli.check_version(places, claude, env, releases(stable="2.1.321"))
    assert answer["ok"] and answer["channel"] == "stable" and answer["action"] == "current"


def test_a_stable_channel_below_the_fable_minimum_is_refused(places, claude, env):
    write_settings(places, autoUpdatesChannel="stable")
    claude.version = "2.1.311"
    answer = claude_cli.check_version(places, claude, env, releases())
    assert answer["error"]["code"] == "channel-too-old" and not claude.claude_calls("update")
    assert "default Claude judge" in answer["error"]["reason"] and "advisor" not in answer["error"]["reason"]


def test_an_unreadable_release_pointer_checks_only_the_fable_minimum(places, claude, env):
    def offline(_url):
        raise OSError("no network")
    answer = claude_cli.check_version(places, claude, env, offline)
    assert answer["ok"] and "warning" in answer


def test_no_claude_program_needs_nothing(places, claude, env):
    del claude.paths["claude"]
    assert claude_cli.check_version(places, claude, env, releases()) == {
        "ok": True, "needed": False,
        "reason": "no claude program on the path: Claude Code is not used here"}


# ================================================================== advisor leftovers

def seed(places, answer=None, backup=None):
    """The records of the removed advisor step: its answer file and its one-time settings backup.
    `backup` is a dict (the saved settings) or "absent" (no settings file then)."""
    if answer is not None:
        places.data.mkdir(parents=True, exist_ok=True)
        (places.data / "advisor-answer.txt").write_text(answer + "\n", encoding="utf-8")
    if backup is not None:
        folder = places.backup / "advisor"
        folder.mkdir(parents=True, exist_ok=True)
        if backup == "absent":
            (folder / "settings.json.absent").write_bytes(b"")
        else:
            (folder / "settings.json").write_text(json.dumps(backup), encoding="utf-8")


def no_records(places):
    return not (places.data / "advisor-answer.txt").exists() and not (places.backup / "advisor").exists()


def test_setup_removes_the_advisor_it_set_through_main(places, claude, env, repo, capsys, monkeypatch):
    """The proof: the developer's own state, through the real entry point. The release pointer is offline."""
    def offline(*_a, **_k):
        raise OSError("no network in tests")
    monkeypatch.setattr(claude_cli.urllib.request, "urlopen", offline)
    write_settings(places, model="opus[1m]", advisorModel="fable", theme="dark")
    seed(places, answer="consent-done opus[1m]")
    system = setup.System(run=claude, windows=False, is_terminal=lambda: True)
    capsys.readouterr()
    assert setup.main(["claude-cli"], env=env, system=system) == 0
    assert json.loads(capsys.readouterr().out)["advisor"] == "removed"
    assert settings(places) == {"model": "opus[1m]", "theme": "dark"} and no_records(places)
    assert setup.main(["status", "--repo", str(repo)], env=env, system=system) == 0
    assert "advisor" not in json.loads(capsys.readouterr().out)
    assert setup.main(["advisor", "--answer", "yes", "--repo", str(repo)], env=env, system=system) == 2
    capsys.readouterr()
    assert setup.main(["claude-cli"], env=env, system=system) == 0
    assert json.loads(capsys.readouterr().out)["advisor"] == "absent"


def test_an_earlier_value_in_the_backup_comes_back(places):
    write_settings(places, advisorModel="fable", theme="light")
    seed(places, answer="consent-done", backup={"advisorModel": "opus", "theme": "dark"})
    assert claude_cli.remove_advisor(places) == "restored"
    assert settings(places) == {"advisorModel": "opus", "theme": "light"} and no_records(places)


def test_a_backup_without_the_key_removes_it(places):
    write_settings(places, model="sonnet", advisorModel="fable")
    seed(places, answer="consent-open sonnet", backup={"model": "sonnet"})
    assert claude_cli.remove_advisor(places) == "removed" and settings(places) == {"model": "sonnet"}


def test_an_absent_settings_backup_removes_the_key(places):
    write_settings(places, advisorModel="fable", theme="dark")
    seed(places, answer="consent-done", backup="absent")
    assert claude_cli.remove_advisor(places) == "removed"
    assert settings(places) == {"theme": "dark"} and no_records(places)


def test_an_open_consent_with_no_backup_removes_the_key(places):
    write_settings(places, advisorModel="fable")
    seed(places, answer="consent-open sonnet")
    assert claude_cli.remove_advisor(places) == "removed" and settings(places) == {}


def test_a_fable_value_with_no_record_is_not_setups(places):
    write_settings(places, advisorModel="fable")
    before = places.claude_user_settings.read_bytes()
    assert claude_cli.remove_advisor(places) == "not-ours"
    assert places.claude_user_settings.read_bytes() == before


def test_a_declined_answer_keeps_the_key_and_drops_the_record(places):
    write_settings(places, advisorModel="fable")
    seed(places, answer="declined")
    assert claude_cli.remove_advisor(places) == "not-ours"
    assert settings(places) == {"advisorModel": "fable"} and no_records(places)


def test_a_value_the_developer_changed_stays(places):
    write_settings(places, advisorModel="opus")
    seed(places, answer="consent-done", backup="absent")
    before = places.claude_user_settings.read_bytes()
    assert claude_cli.remove_advisor(places) == "kept-changed"
    assert places.claude_user_settings.read_bytes() == before and no_records(places)


def test_no_key_answers_absent_and_drops_the_record(places):
    write_settings(places, theme="dark")
    seed(places, answer="declined")
    assert claude_cli.remove_advisor(places) == "absent" and no_records(places)


def test_nothing_at_all_creates_nothing(places):
    assert claude_cli.remove_advisor(places) == "absent"
    assert not places.claude_user_settings.exists() and not places.backup.exists()


def test_an_unreadable_settings_file_keeps_every_record(places):
    places.claude_user_settings.parent.mkdir(parents=True, exist_ok=True)
    places.claude_user_settings.write_text("{not json", encoding="utf-8")
    seed(places, answer="consent-done", backup="absent")
    assert claude_cli.remove_advisor(places) == "failed"
    assert (places.data / "advisor-answer.txt").exists() and (places.backup / "advisor").exists()


def test_a_second_run_changes_nothing(places):
    write_settings(places, model="opus[1m]", advisorModel="fable")
    seed(places, answer="consent-done opus[1m]")
    claude_cli.remove_advisor(places)
    before = places.claude_user_settings.read_bytes()
    assert claude_cli.remove_advisor(places) == "absent"
    assert places.claude_user_settings.read_bytes() == before


def test_the_cleanup_writes_nothing_for_codex(places):
    write_settings(places, advisorModel="fable")
    seed(places, answer="consent-done", backup="absent")
    claude_cli.remove_advisor(places)
    assert not places.codex_dir.exists()
