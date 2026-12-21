"""The page server that lavish starts never holds a worktree: gc can remove the worktree of the session that opened it."""

import json
import os
import shutil
import signal
import sys
import time
from pathlib import Path

import pytest

sys.path.insert(0, str(Path(__file__).resolve().parents[2] / "engine"))
import launcher
from shell import inject

PAGE = "<!doctype html>\n<html><body><p>Page</p></body></html>\n"
# The stub host acts as lavish does: it records its argument vector, then starts a detached server
# that outlives it, with no working folder of its own. The server writes its folder and sleeps.
SERVER = ("import os, sys, time\nfrom pathlib import Path\n"
          "Path(sys.argv[1]).write_text(os.getcwd(), 'utf-8')\ntime.sleep(60)\n")
STUB = f"""import json, os, subprocess, sys
from pathlib import Path
here = Path(sys.argv[0]).parent
(here / 'argv.json').write_text(json.dumps(sys.argv[1:]))
flags = 0x00000008 | 0x00000200 | 0x01000000 if os.name == 'nt' else 0
server = subprocess.Popen([sys.executable, '-c', {SERVER!r}, str(here / 'server-folder.txt')],
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                          creationflags=flags, start_new_session=os.name != 'nt')
(here / 'server.pid').write_text(str(server.pid))
print('opened')
"""


@pytest.fixture
def host(tmp_path, monkeypatch):
    """A `.py` stub of lavish-axi behind the real `upstream`, and a worktree that holds the page."""
    seed = tmp_path / "seed.json"
    seed.write_text("{}", "utf-8")
    monkeypatch.setattr(inject, "SEED", seed)
    monkeypatch.setattr(inject, "PLUGIN_GLOSSARY", tmp_path / "none.md")
    monkeypatch.setenv("LOCALAPPDATA", str(tmp_path / "local"))
    monkeypatch.delenv("LAVISH_AXI_HOST", raising=False)
    package = tmp_path / "bin" / "node_modules" / "lavish-axi"
    package.mkdir(parents=True)
    (package / "stub.py").write_text(STUB, "utf-8")
    manifest = {"name": "lavish-axi", "version": launcher.PIN, "bin": {"lavish-axi": "stub.py"}}
    (package / "package.json").write_text(json.dumps(manifest), "utf-8")
    if os.name == "nt":
        shim = package.parents[1] / "lavish-axi.cmd"
        shim.write_text("@exit /b 1\r\n", "utf-8")
        found = {"lavish-axi": str(shim), "node": sys.executable}
    else:
        shim = package.parents[1] / "lavish-axi"
        shim.write_text(f"#!{sys.executable}\nimport runpy, sys\nsys.argv[0] = {str(package / 'stub.py')!r}\n"
                        f"runpy.run_path(sys.argv[0], run_name='__main__')\n", "utf-8")
        shim.chmod(0o755)
        found = {"lavish-axi": str(shim)}
    monkeypatch.setattr(launcher.shutil, "which", lambda name: found.get(name) or shutil.which(name))
    worktree = tmp_path / "worktree"
    (worktree / ".git").mkdir(parents=True)
    (worktree / "docs").mkdir()
    (worktree / "docs" / "page.html").write_text(PAGE, "utf-8")
    yield worktree, package
    pid = package / "server.pid"
    if pid.is_file():
        try:
            os.kill(int(pid.read_text()), signal.SIGTERM)
        except OSError:
            pass


def server_folder(package: Path) -> str:
    record = package / "server-folder.txt"
    for _ in range(200):
        if record.is_file() and record.read_text("utf-8"):
            return record.read_text("utf-8")
        time.sleep(0.05)
    raise AssertionError("the stub server never wrote its folder")


def test_a_page_opened_from_a_worktree_leaves_the_worktree_removable(host, monkeypatch):
    worktree, package = host
    monkeypatch.chdir(worktree)

    code, out = launcher.run(["open", os.path.join("docs", "page.html"), "--no-open"])

    assert (code, out.strip()) == (0, "opened")
    folder = Path(server_folder(package)).resolve()
    monkeypatch.chdir(package.parents[2])
    shutil.rmtree(worktree)
    assert not worktree.exists()
    assert folder == Path.home().resolve()
    page = Path(json.loads((package / "argv.json").read_text("utf-8"))[0])
    assert page == (worktree / "docs" / "page.html").resolve()


def test_a_relative_reply_file_reaches_the_host_as_an_absolute_path(host, monkeypatch):
    worktree, package = host
    monkeypatch.chdir(worktree)
    (worktree / "reply.md").write_text("Answer", "utf-8")

    code, _ = launcher.run(["reply", os.path.join("docs", "page.html"), "--agent-reply-file", "reply.md"])

    assert code == 0
    argv = json.loads((package / "argv.json").read_text("utf-8"))
    assert argv[:2] == ["reply", str((worktree / "docs" / "page.html").resolve())]
    assert argv[2:] == ["--agent-reply-file", str((worktree / "reply.md").resolve())]
