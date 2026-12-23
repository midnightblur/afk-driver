import json
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from datetime import date
from pathlib import Path

import pytest

SCRIPTS = Path(__file__).resolve().parents[1] / "scripts"
sys.path.insert(0, str(SCRIPTS))

import live_build  # noqa: E402
from afkv2_config import Refusal, live_record  # noqa: E402

TOOL = SCRIPTS / "live_build.py"
PY = f'"{sys.executable}"'

FAKE_SERVER = """
import os, sys
from http.server import BaseHTTPRequestHandler, HTTPServer
port, status, pid_file = int(sys.argv[1]), int(sys.argv[2]), sys.argv[3]
open(pid_file, "w").write(str(os.getpid()))
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(status)
        self.end_headers()
        if self.path == "/quit":
            open(pid_file + ".quit", "w").write("quit")
            os._exit(0)
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", port), Handler).serve_forever()
"""


def free_port():
    with socket.socket() as sock:
        sock.bind(("127.0.0.1", 0))
        return sock.getsockname()[1]


def alive(pid):
    if sys.platform == "win32":
        import ctypes

        kernel = ctypes.windll.kernel32
        handle = kernel.OpenProcess(0x1000, False, pid)
        if not handle:
            return False
        code = ctypes.c_ulong()
        kernel.GetExitCodeProcess(handle, ctypes.byref(code))
        kernel.CloseHandle(handle)
        return code.value == 259
    try:
        import os

        os.kill(pid, 0)
    except OSError:
        return False
    return True


def answers(address):
    try:
        urllib.request.urlopen(address, timeout=1)
    except urllib.error.HTTPError:
        return True
    except OSError:
        return False
    return True


def git(repo, *args):
    return subprocess.run(["git", *args], cwd=repo, capture_output=True, text=True, check=True, stdin=subprocess.DEVNULL).stdout.strip()


@pytest.fixture
def repo(tmp_path):
    root = tmp_path / "repo"
    root.mkdir()
    git(root, "init", "-q")
    (root / "server.py").write_text(FAKE_SERVER, encoding="utf-8")
    write_config(root, None)
    git(root, "add", "-A")
    git(root, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-m", "seed")
    return root


def write_config(root, live, **extra):
    config = {"spec_folder": "docs", "forge": "github", **extra}
    if live is not None:
        config["live"] = live
    (root / ".afkv2").mkdir(exist_ok=True)
    (root / ".afkv2" / "config.json").write_text(json.dumps(config), encoding="utf-8")


def config_bytes(root):
    return (root / ".afkv2" / "config.json").read_bytes()


def proven(root):
    """The block kept for the branch at `root`, or None."""
    record = live_record(root)
    return json.loads(record.read_text(encoding="utf-8")) if record.is_file() else None


def server_block(root, port=None, status=200, **fields):
    port = port or free_port()
    pid_file = root.parent / "server.pid"
    block = {"start": f"{PY} server.py {port} {status} \"{pid_file}\"", "address": f"http://127.0.0.1:{port}/", "ready_seconds": 20}
    return {**block, **fields}


def server_pid(root):
    return int((root.parent / "server.pid").read_text())


def test_prove_starts_waits_stops_and_keeps_the_block_outside_the_checkout(repo):
    block = server_block(repo, needs=["API_TOKEN"])
    write_config(repo, block, tracker={"kind": "jira", "project": "ABC"})
    git(repo, "-c", "user.name=t", "-c", "user.email=t@t", "commit", "-q", "-a", "-m", "a config that git tracks")
    before = config_bytes(repo)
    answer = live_build.prove(repo)
    assert answer["ok"] is True, answer
    assert proven(repo) == {**block, "stop": None, "proven_at": date.today().isoformat(), "proven_head": git(repo, "rev-parse", "HEAD")}
    assert answer["live"] == proven(repo)
    assert config_bytes(repo) == before and git(repo, "status", "--porcelain") == ""
    assert not alive(server_pid(repo))
    assert not answers(block["address"])


def test_each_branch_keeps_its_own_proof_and_the_build_starts_in_its_worktree(repo, monkeypatch):
    started, trees = [], [repo.parent / "a", repo.parent / "b"]
    monkeypatch.setattr(live_build, "_prove", lambda root, block: started.append(root))
    for tree in trees:
        git(repo, "worktree", "add", "-q", "-b", f"feat/{tree.name}", str(tree))
        (tree / ".afkv2" / "config.json").unlink()
        answer = live_build.prove(tree, live={"start": tree.name, "address": "http://127.0.0.1:9"})
        assert answer["ok"] is True, answer
    assert started == trees
    assert [proven(tree)["start"] for tree in trees] == ["a", "b"]
    assert proven(repo) is None


def test_a_checkout_on_no_branch_refuses_before_the_build_starts(repo):
    git(repo, "checkout", "-q", "--detach")
    answer = live_build.prove(repo, live=server_block(repo))
    assert answer["error"]["code"] == "no-branch"
    assert not (repo.parent / "server.pid").exists()


def test_a_block_proven_on_another_branch_does_not_start(repo, monkeypatch):
    monkeypatch.setattr(live_build, "_prove", lambda root, block: None)
    assert live_build.prove(repo, live=server_block(repo))["ok"] is True
    git(repo, "checkout", "-q", "-b", "fix/other")
    with pytest.raises(Refusal) as refused:
        live_build.start_live(repo)
    assert refused.value.code == "live-undefined"


def test_any_http_answer_is_ready(repo):
    write_config(repo, server_block(repo, status=500))
    assert live_build.prove(repo)["ok"] is True


def test_check_runs_the_proof_and_writes_nothing(repo):
    write_config(repo, server_block(repo))
    before = config_bytes(repo)
    answer = live_build.check(repo)
    assert answer["ok"] is True, answer
    assert config_bytes(repo) == before and proven(repo) is None
    assert not alive(server_pid(repo))


def test_check_of_a_proposed_block_writes_nothing(repo):
    before = config_bytes(repo)
    assert live_build.check(repo, live=server_block(repo))["ok"] is True
    assert config_bytes(repo) == before and proven(repo) is None


@pytest.mark.parametrize("verb", ["prove", "check"])
def test_a_missing_block_refuses_live_undefined(repo, verb):
    answer = getattr(live_build, verb)(repo)
    assert answer["error"]["code"] == "live-undefined"


def test_a_start_that_exits_refuses_live_start_failed(repo):
    write_config(repo, {"start": f"{PY} -c \"print('boom'); raise SystemExit(3)\"", "address": f"http://127.0.0.1:{free_port()}/"})
    answer = live_build.prove(repo)
    assert answer["error"]["code"] == "live-start-failed"
    assert "boom" in answer["error"]["reason"]
    assert proven(repo) is None


def test_no_answer_in_time_refuses_live_no_answer_and_leaves_no_process(repo):
    pid_file = repo.parent / "sleeper.pid"
    sleeper = f"import os, time; open(r'{pid_file}', 'w').write(str(os.getpid())); time.sleep(120)"
    write_config(repo, {"start": f"{PY} -c \"{sleeper}\"", "address": f"http://127.0.0.1:{free_port()}/", "ready_seconds": 2})
    started = time.monotonic()
    answer = live_build.prove(repo)
    assert answer["error"]["code"] == "live-no-answer"
    assert time.monotonic() - started < 30
    assert not alive(int(pid_file.read_text()))
    assert proven(repo) is None


def test_a_stop_command_stops_the_build(repo):
    block = server_block(repo)
    block["stop"] = f"{PY} -c \"import urllib.request as u; u.urlopen('{block['address']}quit', timeout=5)\""
    write_config(repo, block)
    answer = live_build.prove(repo)
    assert answer["ok"] is True, answer
    assert proven(repo)["stop"] == block["stop"]
    assert (repo.parent / "server.pid.quit").exists()
    assert not alive(server_pid(repo))


def test_a_failed_stop_refuses_live_stop_failed_and_leaves_no_process(repo):
    write_config(repo, server_block(repo, stop=f"{PY} -c \"raise SystemExit(4)\""))
    answer = live_build.prove(repo)
    assert answer["error"]["code"] == "live-stop-failed"
    assert proven(repo) is None
    assert not alive(server_pid(repo))


def test_needs_values_are_never_written(repo, monkeypatch):
    monkeypatch.setenv("API_TOKEN", "s3cret-value")
    write_config(repo, server_block(repo, needs=["API_TOKEN"]))
    assert live_build.prove(repo)["ok"] is True
    assert "s3cret-value" not in live_record(repo).read_text(encoding="utf-8")
    assert proven(repo)["needs"] == ["API_TOKEN"]


def test_a_bad_proposed_block_is_refused(repo):
    answer = live_build.prove(repo, live={"start": "x", "address": "http://x", "needs": ["A=b"]})
    assert answer["error"]["code"] == "bad-value"


def test_start_live_and_stop_live(repo):
    block = server_block(repo)
    write_config(repo, block)
    handle = live_build.start_live(repo)
    try:
        assert answers(block["address"])
    finally:
        live_build.stop_live(handle)
    assert not answers(block["address"])
    assert not alive(server_pid(repo))


def test_start_live_refuses_without_a_block(repo):
    with pytest.raises(Refusal) as refused:
        live_build.start_live(repo)
    assert refused.value.code == "live-undefined"


def run_tool(*args, cwd):
    done = subprocess.run([sys.executable, str(TOOL), *args], cwd=cwd, capture_output=True, text=True, stdin=subprocess.DEVNULL, timeout=120)
    return done.returncode, json.loads(done.stdout)


def test_command_prove_and_check(repo):
    write_config(repo, server_block(repo))
    code, answer = run_tool("check", cwd=repo)
    assert (code, answer["ok"]) == (0, True)
    assert proven(repo) is None
    code, answer = run_tool("prove", "--start", str(repo), cwd=repo.parent)
    assert (code, answer["ok"]) == (0, True)
    assert proven(repo)["proven_head"] == git(repo, "rev-parse", "HEAD")


def test_command_takes_a_proposed_block(repo):
    code, answer = run_tool("check", "--live", json.dumps(server_block(repo)), cwd=repo)
    assert (code, answer["ok"]) == (0, True)


def test_command_refusal_exits_1_and_usage_exits_2(repo):
    code, answer = run_tool("prove", cwd=repo)
    assert (code, answer["error"]["code"]) == (1, "live-undefined")
    code, answer = run_tool("check", "--live", "{not json", cwd=repo)
    assert (code, answer["error"]["code"]) == (2, "usage")
    code, answer = run_tool("launch", cwd=repo)
    assert (code, answer["error"]["code"]) == (2, "usage")


NOT_HTTP = r"""
import os, socket, sys
port, pid_file = int(sys.argv[1]), sys.argv[2]
open(pid_file, "w").write(str(os.getpid()))
server = socket.socket()
server.setsockopt(socket.SOL_SOCKET, socket.SO_REUSEADDR, 1)
server.bind(("127.0.0.1", port))
server.listen(5)
while True:
    conn, _ = server.accept()
    try:
        conn.recv(1024)
        conn.sendall(b"SSH-2.0-garbage\r\n\r\n")
    finally:
        conn.close()
"""


def test_a_reply_that_is_not_http_is_no_answer_and_leaves_no_process(repo):
    (repo / "nothttp.py").write_text(NOT_HTTP, encoding="utf-8")
    pid_file = repo.parent / "nothttp.pid"
    port = free_port()
    write_config(repo, {"start": f"{PY} nothttp.py {port} \"{pid_file}\"", "address": f"http://127.0.0.1:{port}/", "ready_seconds": 3})
    answer = live_build.check(repo)
    assert answer["ok"] is False
    assert answer["error"]["code"] == "live-no-answer"
    assert not alive(int(pid_file.read_text()))


def test_a_hanging_stop_command_refuses_in_time_and_leaves_no_process(repo, monkeypatch):
    monkeypatch.setattr(live_build, "STOP_SECONDS", 2)
    pid_file = repo.parent / "stopper.pid"
    stopper = f"import os, time; open(r'{pid_file}', 'w').write(str(os.getpid())); time.sleep(120)"
    write_config(repo, server_block(repo, stop=f"{PY} -c \"{stopper}\""))
    started = time.monotonic()
    answer = live_build.check(repo)
    assert answer["error"]["code"] == "live-stop-failed"
    assert time.monotonic() - started < 40
    assert not alive(int(pid_file.read_text()))
    assert not alive(server_pid(repo))


def test_a_proposed_block_replaces_a_bad_stored_block(repo):
    write_config(repo, {"start": "serve", "address": "http://x", "ready_seconds": 0})
    live_record(repo).parent.mkdir(parents=True)
    live_record(repo).write_text("{not json", encoding="utf-8")
    block = server_block(repo)
    answer = live_build.prove(repo, live=block)
    assert answer["ok"] is True, answer
    assert proven(repo)["start"] == block["start"]


def test_an_address_that_answers_before_the_start_refuses(repo):
    port = free_port()
    other = subprocess.Popen([sys.executable, str(repo / "server.py"), str(port), "200", str(repo.parent / "other.pid")],
                             stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    try:
        deadline = time.monotonic() + 20
        while not answers(f"http://127.0.0.1:{port}/") and time.monotonic() < deadline:
            time.sleep(0.2)
        write_config(repo, {"start": f"{PY} -c \"import time; time.sleep(60)\"", "address": f"http://127.0.0.1:{port}/"})
        answer = live_build.check(repo)
        assert answer["error"]["code"] == "live-start-failed"
        assert "already answers" in answer["error"]["reason"]
    finally:
        other.kill()
        other.wait()


def test_a_failed_write_of_the_proof_refuses_and_leaves_no_temporary_file(repo, monkeypatch):
    write_config(repo, server_block(repo))

    def refuse(*args):
        raise PermissionError("locked")

    monkeypatch.setattr(live_build.os, "replace", refuse)
    answer = live_build.prove(repo)
    assert answer["error"]["code"] == "proof-write-failed"
    assert list(live_record(repo).parent.iterdir()) == []


def test_a_block_that_no_file_can_hold_refuses_and_leaves_no_temporary_file(repo):
    block = server_block(repo)
    answer = live_build.prove(repo, live={**block, "start": block["start"] + " # \ud83d"})
    assert answer["error"]["code"] == "proof-write-failed"
    assert list(live_record(repo).parent.iterdir()) == []


def test_a_branch_name_too_long_for_a_file_name_refuses_and_names_the_file(repo):
    """Each of these letters takes 9 characters in the name of the proof file."""
    write_config(repo, server_block(repo))
    git(repo, "checkout", "-q", "-b", "feature/" + "\u754c" * 28)
    error = live_build.prove(repo)["error"]
    assert error["code"] == "proof-write-failed" and "feature%2F" in error["reason"]


@pytest.mark.skipif(sys.platform != "win32", reason="the job object holds a detached process on Windows")
def test_a_detached_server_is_stopped_with_the_build(repo):
    port = free_port()
    pid_file = repo.parent / "detached.pid"
    write_config(repo, {"start": f"{PY} server.py {port} 200 \"{pid_file}\" & {PY} -c \"import time; time.sleep(60)\"",
                        "address": f"http://127.0.0.1:{port}/", "ready_seconds": 20})
    answer = live_build.check(repo)
    assert answer["ok"] is True, answer
    assert not alive(int(pid_file.read_text()))
    assert not answers(f"http://127.0.0.1:{port}/")


@pytest.mark.skipif(sys.platform != "win32", reason="the job object holds a detached process on Windows")
def test_a_start_that_detaches_and_exits_leaves_no_process(repo):
    port = free_port()
    pid_file = repo.parent / "orphan.pid"
    sleeper = f"import os, time; open(r'{pid_file}', 'w').write(str(os.getpid())); time.sleep(60)"
    write_config(repo, {"start": f"{PY} -c \"{sleeper}\" &", "address": f"http://127.0.0.1:{port}/", "ready_seconds": 5})
    answer = live_build.check(repo)
    assert answer["ok"] is False
    deadline = time.monotonic() + 5
    while not pid_file.exists() and time.monotonic() < deadline:
        time.sleep(0.2)
    if pid_file.exists():
        assert not alive(int(pid_file.read_text()))


REDIRECT = r"""
import sys
from http.server import BaseHTTPRequestHandler, HTTPServer
class Handler(BaseHTTPRequestHandler):
    def do_GET(self):
        self.send_response(302)
        self.send_header("Location", "http://127.0.0.1:1/login")
        self.end_headers()
    def log_message(self, *args):
        pass
HTTPServer(("127.0.0.1", int(sys.argv[1])), Handler).serve_forever()
"""


def test_a_redirect_is_an_answer(repo):
    (repo / "redirect.py").write_text(REDIRECT, encoding="utf-8")
    port = free_port()
    write_config(repo, {"start": f"{PY} redirect.py {port}", "address": f"http://127.0.0.1:{port}/", "ready_seconds": 20})
    answer = live_build.check(repo)
    assert answer["ok"] is True, answer


def test_prove_outside_git_refuses_before_the_build_starts(tmp_path):
    root = tmp_path / "plain"
    root.mkdir()
    (root / "server.py").write_text(FAKE_SERVER, encoding="utf-8")
    write_config(root, server_block(root))
    (root / ".git").write_text("gitdir: nowhere", encoding="utf-8")
    answer = live_build.prove(root)
    assert answer["error"]["code"] == "no-branch"
    assert not (tmp_path / "server.pid").exists()


def test_a_stop_command_that_stops_nothing_refuses(repo, monkeypatch):
    monkeypatch.setattr(live_build, "STOP_SECONDS", 2)
    write_config(repo, server_block(repo, stop=f"{PY} -c \"pass\""))
    answer = live_build.check(repo)
    assert answer["error"]["code"] == "live-stop-failed"
    assert "still answers" in answer["error"]["reason"]
    assert not alive(server_pid(repo))


def outside_server(repo, port):
    """A server this test starts itself: outside the process tree and the job of any start."""
    pid_file = repo.parent / "outside.pid"
    process = subprocess.Popen([sys.executable, str(repo / "server.py"), str(port), "200", str(pid_file)],
                               stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL)
    deadline = time.monotonic() + 20
    while not answers(f"http://127.0.0.1:{port}/") and time.monotonic() < deadline:
        time.sleep(0.2)
    return process


needs_listener_tool = pytest.mark.skipif(sys.platform != "win32" and shutil.which("lsof") is None,
                                         reason="off Windows the listener is found with lsof")


@needs_listener_tool
def test_a_server_outside_the_process_tree_is_stopped_by_its_port(repo, monkeypatch, tmp_path):
    """A start that detached its server before the job held it: the kill of the tree misses it, the port does not."""
    monkeypatch.setattr(live_build, "STOP_SECONDS", 3)
    port = free_port()
    server = outside_server(repo, port)
    try:
        output = tempfile_output(tmp_path)
        handle = live_build.LiveHandle(repo, {"start": "exit 0", "stop": None, "address": f"http://127.0.0.1:{port}/",
                                              "ready_seconds": 5}, live_build._spawn("exit 0", repo, output), output)
        live_build.stop_live(handle)
        assert server.wait(timeout=20) is not None
        assert not answers(f"http://127.0.0.1:{port}/")
    finally:
        if server.poll() is None:
            server.kill()


@needs_listener_tool
def test_a_failed_stop_command_still_leaves_no_listener(repo, monkeypatch, tmp_path):
    monkeypatch.setattr(live_build, "STOP_SECONDS", 3)
    port = free_port()
    server = outside_server(repo, port)
    try:
        output = tempfile_output(tmp_path)
        live = {"start": "exit 0", "stop": f"{PY} -c \"pass\"", "address": f"http://127.0.0.1:{port}/", "ready_seconds": 5}
        handle = live_build.LiveHandle(repo, live, live_build._spawn("exit 0", repo, output), output)
        with pytest.raises(Refusal) as refused:
            live_build.stop_live(handle)
        assert refused.value.code == "live-stop-failed" and "still answers" in refused.value.reason
        assert server.wait(timeout=20) is not None
    finally:
        if server.poll() is None:
            server.kill()


def test_the_listener_of_a_remote_host_is_never_stopped(monkeypatch):
    asked = []
    monkeypatch.setattr(live_build, "_listener_pids", lambda port: asked.append(port) or [])
    live_build._stop_listener("http://build.example.test:8080/")
    live_build._stop_listener("https://localhost/")
    assert asked == [443]


NETSTAT = """
Active Connections

  Proto  Local Address          Foreign Address        State           PID
  TCP    0.0.0.0:8080           0.0.0.0:0              ABHÖREN         4100
  TCP    127.0.0.1:8080         127.0.0.1:51000        ESTABLISHED     4100
  TCP    127.0.0.1:51000        127.0.0.1:8080         ESTABLISHED     5200
  TCP    [::]:8080              [::]:0                 LISTENING       4200
  TCP    0.0.0.0:18080          0.0.0.0:0              LISTENING       4300
  TCP    0.0.0.0:445            0.0.0.0:0              LISTENING       4
"""


def test_netstat_listeners_reads_listening_lines_of_the_port_in_any_language(monkeypatch):
    monkeypatch.setattr(live_build.os, "getpid", lambda: 1)
    assert live_build.netstat_listeners(NETSTAT, 8080) == [4100, 4200]
    assert live_build.netstat_listeners(NETSTAT, 445) == []


def test_netstat_listeners_never_names_its_own_process(monkeypatch):
    monkeypatch.setattr(live_build.os, "getpid", lambda: 4200)
    assert live_build.netstat_listeners(NETSTAT, 8080) == [4100]


# --- the named shell (D-43): no suspended start, no hidden cmd.exe ---------------------------------------------------

class _Captured(Exception):
    pass


def test_a_start_runs_through_the_named_shell_with_no_suspended_process(repo, monkeypatch, tmp_path):
    """Fails when CREATE_SUSPENDED, a resume call or shell=True comes back. The fake start runs no process."""
    seen = {}

    def fake_popen(args, **kwargs):
        seen.update(args=args, **kwargs)
        raise _Captured()

    monkeypatch.setattr(live_build, "named_shell", lambda: "/the/shell")
    monkeypatch.setattr(live_build.subprocess, "Popen", fake_popen)
    with pytest.raises(_Captured):
        live_build._spawn("serve --port 1", repo, tempfile_output(tmp_path))
    assert seen["args"] == ["/the/shell", "-c", "serve --port 1"]
    assert not seen.get("shell")
    assert not seen.get("creationflags", 0) & 0x00000004
    source = (SCRIPTS / "live_build.py").read_text(encoding="utf-8")
    for word in ("CREATE_SUSPENDED", "ResumeThread", "NtResumeProcess", "shell=True", '"shell": True'):
        assert word not in source


def tempfile_output(tmp_path):
    return open(tmp_path / "output.log", "w+b")


def test_the_named_shell_is_bin_sh_off_windows():
    assert live_build.named_shell(platform="linux", environ={}) == "/bin/sh"


def test_on_windows_bash_on_the_path_is_used_but_never_the_wsl_launcher(tmp_path):
    wsl = tmp_path / "Windows" / "System32" / "bash.exe"
    git_bash = tmp_path / "Git" / "usr" / "bin" / "bash.exe"
    for path in (wsl, git_bash):
        path.parent.mkdir(parents=True)
        path.write_text("", encoding="utf-8")
    environ = {"LOCALAPPDATA": str(tmp_path / "none"), "PATH": f"{wsl.parent};{git_bash.parent}", "PATHEXT": ".EXE"}
    assert live_build.named_shell(platform="win32", environ=environ).lower() == str(git_bash).lower()


def _touch(path):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("", encoding="utf-8")
    return path


@pytest.mark.parametrize("git_folder", [("Git", "cmd"), ("Git", "mingw64", "bin")])
def test_on_windows_git_on_the_path_finds_the_git_bash_of_its_install(tmp_path, git_folder):
    git = _touch(tmp_path.joinpath(*git_folder) / "git.exe")
    bash = _touch(tmp_path / "Git" / "bin" / "bash.exe")
    environ = {"LOCALAPPDATA": str(tmp_path / "none"), "PATH": str(git.parent)}
    assert live_build.named_shell(platform="win32", environ=environ).lower() == str(bash).lower()


def test_on_windows_the_program_files_git_bash_is_the_last_source(tmp_path):
    bash = _touch(tmp_path / "Program Files" / "Git" / "bin" / "bash.exe")
    environ = {"LOCALAPPDATA": str(tmp_path / "none"), "PATH": "", "ProgramFiles": str(tmp_path / "Program Files")}
    assert live_build.named_shell(platform="win32", environ=environ).lower() == str(bash).lower()


def test_on_windows_the_windowsapps_bash_is_never_used(tmp_path):
    _touch(tmp_path / "Microsoft" / "WindowsApps" / "bash.exe")
    environ = {"LOCALAPPDATA": str(tmp_path / "none"), "PATH": str(tmp_path / "Microsoft" / "WindowsApps")}
    with pytest.raises(Refusal):
        live_build.named_shell(platform="win32", environ=environ)


def test_on_windows_no_git_bash_refuses_no_shell(tmp_path):
    with pytest.raises(Refusal) as refused:
        live_build.named_shell(platform="win32", environ={"LOCALAPPDATA": str(tmp_path), "PATH": ""})
    assert refused.value.code == "no-shell"


PROBE = f'"{Path(sys.executable).as_posix()}" -c "import sys; print(sys.argv[1:])" /api/orders --path=/v1/x'
UNCHANGED = "['/api/orders', '--path=/v1/x']"


def test_the_named_shell_passes_a_posix_path_argument_unchanged(tmp_path):
    out = tmp_path / "out.log"
    with out.open("wb") as output:
        spawned = live_build._spawn(PROBE, tmp_path, output)
        spawned.process.wait(timeout=60)
    assert UNCHANGED in out.read_text(encoding="utf-8")
