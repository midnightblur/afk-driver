import hashlib
import json
import shutil
import subprocess
import sys
from pathlib import Path

import pytest

PLUGIN = Path(__file__).resolve().parents[1]
SCRIPTS = PLUGIN / "scripts"
sys.path.insert(0, str(SCRIPTS))

import plugin_check  # noqa: E402

# v1 names are assembled at run time so this file itself passes the no-v1-name rule.
V1 = "af" + "k"
V1_ENV = V1.upper() + "_"
MARKER = "afkv2-" + "core-behaviors"
PRD_START = "afkv2:" + "prd:start"


def run_check(*args):
    done = subprocess.run(
        [sys.executable, str(SCRIPTS / "plugin_check.py"), *args],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return done.returncode, json.loads(done.stdout)


def run_tree_check(root, *args):
    done = subprocess.run(
        [sys.executable, str(root / "scripts" / "plugin_check.py"), *args],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    return done.returncode, json.loads(done.stdout)


@pytest.fixture
def tree(tmp_path):
    """A copy of the plugin tree the check can change freely."""
    root = tmp_path / "afkv2"
    shutil.copytree(PLUGIN, root, ignore=shutil.ignore_patterns("__pycache__", ".pytest_cache"))
    return root


def write_source(root, text):
    (root / "core" / "CORE-BEHAVIORS.md").write_text(text, encoding="utf-8", newline="")


def test_marker_hash_is_first_12_hex_of_sha256_over_the_text():
    body = "rule one\nrule two"
    assert plugin_check.marker_hash(body) == hashlib.sha256(body.encode("utf-8")).hexdigest()[:12]


def test_build_hook_outputs_makes_plain_and_json_variants_from_one_source():
    outputs = plugin_check.build_hook_outputs("rule one\r\nrule two\r\n\r\n")
    sha = plugin_check.marker_hash("rule one\nrule two")
    plain = f"{MARKER} begin {sha}\nrule one\nrule two\n{MARKER} end {sha}\n"
    assert outputs[plugin_check.PLAIN_VARIANT] == plain
    wrapped = json.loads(outputs[plugin_check.CLAUDE_SUBAGENT_VARIANT])
    assert wrapped == {"hookSpecificOutput": {"hookEventName": "SubagentStart", "additionalContext": plain}}
    assert set(outputs) == {plugin_check.PLAIN_VARIANT, plugin_check.CLAUDE_SUBAGENT_VARIANT}


def test_hash_in_markers_matches_text_between_the_marker_lines():
    plain = plugin_check.build_hook_outputs("a\nb\n")[plugin_check.PLAIN_VARIANT]
    lines = plain.split("\n")
    between = "\n".join(lines[1:-2])
    sha = plugin_check.marker_hash(between)
    assert lines[0] == f"{MARKER} begin {sha}"
    assert lines[-2] == f"{MARKER} end {sha}"


def test_core_size_8000_characters_passes():
    assert plugin_check.check_core_size("x" * 8000) == []


def test_core_size_8001_characters_fails():
    problems = plugin_check.check_core_size("x" * 8001)
    assert len(problems) == 1
    assert "8001" in problems[0]


def test_core_size_counts_characters_not_crlf_bytes():
    assert plugin_check.check_core_size("é\r\n" * 4000) == []


def test_tree_with_8001_character_source_fails_the_check(tree):
    write_source(tree, "x" * 8001)
    problems = plugin_check.run_checks(tree)
    assert any("8001" in p for p in problems)


def test_shipped_tree_passes_its_own_check():
    code, answer = run_check()
    assert code == 0, answer
    assert answer["ok"] is True


def test_stale_prebuilt_file_is_refused(tree):
    write_source(tree, "a changed rule\n")
    problems = plugin_check.run_checks(tree)
    assert any("stale" in p for p in problems)


def test_missing_prebuilt_file_is_refused(tree):
    (tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT).unlink()
    assert any("stale" in p or "missing" in p for p in plugin_check.run_checks(tree))


def test_unexpected_prebuilt_file_is_refused(tree):
    (tree / "hooks" / "built" / "extra.txt").write_text("x", encoding="utf-8")
    assert any("extra.txt" in p for p in plugin_check.run_checks(tree))


@pytest.mark.parametrize("variant", [plugin_check.PLAIN_VARIANT, plugin_check.CLAUDE_SUBAGENT_VARIANT])
def test_crlf_in_a_prebuilt_file_is_stale_and_build_repairs_it(tree, variant):
    built = tree / "hooks" / "built" / variant
    built.write_bytes(built.read_bytes().replace(b"\n", b"\r\n"))
    assert any(variant in p and "stale" in p for p in plugin_check.run_checks(tree))
    assert plugin_check.build(tree) == []
    assert b"\r" not in built.read_bytes()


def crlf_converted_plain_variant(tree):
    assert plugin_check.run_checks(tree) == []
    built = tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT
    built.write_bytes(built.read_bytes().replace(b"\n", b"\r\n"))
    return built


def marker_and_span_hash(raw):
    begin_line, rest = raw.split(b"\n", 1)
    span = rest[: rest.rindex(f"{plugin_check.MARKER} end".encode())]
    span = span.removesuffix(b"\n").removesuffix(b"\r")
    return begin_line.split()[-1].decode(), hashlib.sha256(span).hexdigest()[:12]


def assert_check_refuses_plain_variant(tree, capsys):
    capsys.readouterr()
    assert plugin_check.main(["check", "--root", str(tree)]) == 1
    answer = json.loads(capsys.readouterr().out)
    assert answer["ok"] is False
    assert any(plugin_check.PLAIN_VARIANT in p and "stale" in p for p in answer["problems"])


def test_check_refuses_a_built_file_with_a_cr_byte_although_it_hashes_to_its_marker(tree, capsys):
    built = crlf_converted_plain_variant(tree)
    raw = built.read_bytes()
    marker, span_hash = marker_and_span_hash(raw)
    built.write_bytes(raw.replace(marker.encode(), span_hash.encode()))
    marker, span_hash = marker_and_span_hash(built.read_bytes())
    assert marker == span_hash
    assert b"\r" in built.read_bytes()
    assert_check_refuses_plain_variant(tree, capsys)


def test_check_refuses_a_built_file_that_does_not_hash_to_its_marker(tree, capsys):
    built = crlf_converted_plain_variant(tree)
    marker, span_hash = marker_and_span_hash(built.read_bytes())
    assert marker != span_hash
    assert_check_refuses_plain_variant(tree, capsys)

    end_line = f"\n{plugin_check.MARKER} end".encode()
    built.write_bytes(built.read_bytes().replace(b"\r\n", b"\n").replace(end_line, b"x" + end_line))
    marker, span_hash = marker_and_span_hash(built.read_bytes())
    assert marker != span_hash
    assert b"\r" not in built.read_bytes()
    assert_check_refuses_plain_variant(tree, capsys)


def test_crlf_in_the_core_source_is_not_stale(tree):
    source = tree / plugin_check.CORE_SOURCE
    source.write_bytes(source.read_bytes().replace(b"\r\n", b"\n").replace(b"\n", b"\r\n"))
    assert plugin_check.run_checks(tree) == []


def test_prebuilt_file_that_cannot_be_opened_is_stale(tree, monkeypatch):
    read_bytes = Path.read_bytes

    def locked(self):
        if self.name == plugin_check.PLAIN_VARIANT:
            raise PermissionError(13, "locked by another process")
        return read_bytes(self)

    monkeypatch.setattr(Path, "read_bytes", locked)
    assert any(plugin_check.PLAIN_VARIANT in p and "stale" in p for p in plugin_check.run_checks(tree))


def test_build_rewrites_stale_files(tree):
    write_source(tree, "a changed rule\n")
    assert plugin_check.build(tree) == []
    assert plugin_check.run_checks(tree) == []
    assert "a changed rule" in (tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT).read_text(encoding="utf-8")


def test_build_refuses_an_oversized_source_and_writes_nothing(tree):
    before = (tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT).read_bytes()
    write_source(tree, "x" * 8001)
    assert plugin_check.build(tree)
    assert (tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT).read_bytes() == before


def test_missing_source_is_refused(tree):
    (tree / "core" / "CORE-BEHAVIORS.md").unlink()
    assert any("CORE-BEHAVIORS.md" in p for p in plugin_check.run_checks(tree))


@pytest.mark.parametrize(
    "relative",
    [f"scripts/{V1}_tool.py", f"{V1}-notes.md", f"skills/{V1}/x.md", f"{V1.upper()}.md"],
)
def test_v1_file_name_fails(tree, relative):
    path = tree / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("ok\n", encoding="utf-8")
    problems = plugin_check.check_no_v1_names(tree)
    assert any(relative in p.replace("\\", "/") for p in problems)


@pytest.mark.parametrize(
    "line",
    [
        f'root = os.environ["{V1_ENV}PLUGIN_ROOT"]',
        f"echo %{V1_ENV}X%",
        f'marker = "<!-- {V1}:subtasks:start -->"',
        f'key = "{V1}.draft.round"',
        f'<div class="{V1}-card">',
        f'path = "{V1}v1-thing"',
        f"cfg = Path('.{V1}') / 'config.yaml'",
        f"set D=%LOCALAPPDATA%\\{V1}\\state",
        f"D = 'C:\\{V1}'",
        f'Path("{V1}")',
        f"localStorage.getItem('{V1}')",
        f'<div class="{V1}">',
        f'<div class="{V1} card">',
        f'<div class="card {V1}">',
        f"set {V1.upper()}=1",
        f"echo %{V1.upper()}%",
        f"echo ${V1.upper()}",
        f"see skills/{V1}/x",
        f"echo ${{{V1.upper()}}}",
        f'<div className="{V1}">',
        f"{V1}\\state",
        f'<div class="my-{V1}">',
        f".card-{V1} {{ color: red }}",
        f"#{V1} {{ color: red }}",
        f'{{"key": "draft-{V1}"}}',
        f"env: MY_{V1.upper()}",
        f"set MY_{V1.upper()}=1",
        f'key = "{V1}_" + name',
        f'key = "{V1}-" + name',
        f'prefix = "{V1_ENV}"',
        f'name = f"{V1}_{{x}}"',
        f"localStorage.setItem('{V1}_' + key)",
        f'{{"prefix": "{V1}:"}}',
        f'{{"prefix": "{V1}."}}',
        f'{{"prefix": "{V1}/"}}',
        f"{V1_ENV}",
        f"_{V1} = 1",
        f"__{V1}__",
        f"self._{V1} = 1",
        f"set _{V1.upper()}=1",
        f"._{V1} {{ color: red }}",
        f'fetch("https://x/"+{V1_ENV}KEY)',
        f'{{"url":"https://x.y","env":"{V1_ENV}KEY"}}',
        f'url="https://x.y";{V1}_key=1',
        f'url = f"https://h/{{{V1_ENV}KEY}}"',
        f"curl https://x/${V1_ENV}TOKEN",
        f'u="https://h/a?t=${{{V1_ENV}T}}"',
    ],
)
@pytest.mark.parametrize("name", ["sample.py", "sample.txt"])
def test_v1_name_in_text_fails(tree, line, name):
    (tree / "scripts" / name).write_text(line + "\n", encoding="utf-8")
    assert any(f"{name}:1" in p for p in plugin_check.check_no_v1_names(tree))


def test_prose_and_binary_suffixes_are_the_recorded_sets():
    assert plugin_check.PROSE_SUFFIXES == {".md", ".txt", ".json"}
    assert plugin_check.BINARY_SUFFIXES == {
        ".png", ".jpg", ".jpeg", ".gif", ".ico", ".webp", ".woff", ".woff2", ".pdf", ".zip",
    }


@pytest.mark.parametrize(
    "suffix",
    [
        ".py", ".cmd", ".bat", ".ps1", ".psm1", ".sh", ".js", ".mjs", ".cjs", ".ts", ".jsx", ".tsx", ".vue", ".html",
        ".css", ".yaml", ".yml", ".toml", ".ini", ".cfg", ".svg", "", ".CMD", ".PY",
    ],
)
@pytest.mark.parametrize("line", [f"{V1} = 1", f"def {V1}(x):", f"run({V1})"])
def test_bare_v1_word_outside_prose_files_fails(tree, line, suffix):
    (tree / "scripts" / f"sample{suffix}").write_text(line + "\n", encoding="utf-8")
    assert any(f"sample{suffix}:1" in p for p in plugin_check.check_no_v1_names(tree))


@pytest.mark.parametrize("name", ["sample.cmd", "sample.md", "sample.json", "sample", "sample.TXT"])
@pytest.mark.parametrize(
    "data",
    [
        "set X=1\r\nrem caf\xe9\r\n".encode("latin-1"),
        "set X=1\r\n".encode("utf-16"),
        f"set {V1_ENV}X=1\r\n".encode("utf-16-le"),
        b"set X=1\x00\r\n",
    ],
)
def test_text_file_that_is_not_utf8_is_a_problem(tree, name, data):
    (tree / "scripts" / name).write_bytes(data)
    assert any(name in p and "UTF-8" in p for p in plugin_check.check_no_v1_names(tree))


@pytest.mark.parametrize("name", ["sample.py", "sample.md"])
def test_file_that_cannot_be_opened_fails_the_tree_check(tree, name, monkeypatch):
    (tree / "scripts" / name).write_text("x = 1\n", encoding="utf-8")
    read_text = Path.read_text

    def locked(self, *args, **kwargs):
        if self.name == name:
            raise PermissionError(13, "locked by another process")
        return read_text(self, *args, **kwargs)

    monkeypatch.setattr(Path, "read_text", locked)
    assert any(name in p and "cannot read" in p for p in plugin_check.run_checks(tree))


@pytest.mark.parametrize("data", [b"\xff\xfe\x00", b"png\x00 bytes", f"x {V1_ENV}Y\x00".encode()])
@pytest.mark.parametrize(
    "name",
    [
        "sample.png", "sample.PNG", "sample.jpg", "sample.jpeg", "sample.gif", "sample.ico", "sample.webp",
        "sample.woff", "sample.woff2", "sample.pdf", "sample.zip",
    ],
)
def test_binary_file_is_skipped(tree, name, data):
    (tree / "scripts" / name).write_bytes(data)
    assert plugin_check.check_no_v1_names(tree) == []
    assert plugin_check.check_marker_matching(tree) == []


@pytest.mark.parametrize(
    "line",
    [
        f'"description": "{V1.upper()} 2.0 beta: a workflow."',
        f"The {V1.upper()} 2.0 beta and the `{V1}` plugin are prose.",
        f"see https://github.com/owner/{V1}-driver for the source",
        f"Compare with {V1.upper()}. Then go on.",
        f"Run {V1.upper()}: then stop.",
        f"The tools ({V1.upper()}, Jira) stay.",
        f"{V1.upper()}",
        f"This is {V1.upper()}.",
        f"Use (the old {V1.upper()}).",
        f"Use {V1.upper()}; then stop.",
        f"Is it {V1.upper()}?",
        f"Run {V1.upper()}!",
        f"Run {V1.upper()}:",
        f"The word '{V1} is here",
    ],
)
@pytest.mark.parametrize("name", ["sample.md", "sample.txt", "sample.json", "sample.MD"])
def test_prose_passes_in_prose_files(tree, line, name):
    (tree / "scripts" / name).write_text(line + "\n", encoding="utf-8")
    assert plugin_check.check_no_v1_names(tree) == []


@pytest.mark.xfail(strict=True, reason="known gap: a name joined to a word before it is not found")
def test_v1_name_joined_to_a_word_before_it_fails(tree):
    (tree / "scripts" / "sample.py").write_text(f"not{V1} = 1\n", encoding="utf-8")
    assert plugin_check.check_no_v1_names(tree)


@pytest.mark.parametrize("line", ['x = "afkv2-core"', "set AFKV2_DATA=1", 'cls = "afkv2-card"', 'p = "afkv2"'])
def test_afkv2_names_in_code_pass(tree, line):
    (tree / "scripts" / "sample.py").write_text(line + "\n", encoding="utf-8")
    assert plugin_check.check_no_v1_names(tree) == []


@pytest.mark.parametrize(
    "line",
    [
        f'if line.startswith("{MARKER} begin"):',
        f'found = "{MARKER}" in text',
        f're.search(r"{MARKER} end ([0-9a-f]{{12}})", text)',
        f'at = text.find("{MARKER}")',
        f'const hit = body.includes("{PRD_START}");',
        f'if line.startswith("<!-- {V1}:prd:start"):',
        f"/{MARKER}/.test(line)",
        f'line[:20] == "{MARKER}"',
        f'line.slice(0, 5) === "{MARKER}"',
        f'"{MARKER}" == line[:20]',
        f'"{MARKER}" === line[0:20]',
        f'"{MARKER}" == line.strip()[:20]',
        f'"{MARKER}" == lines[0][:20]',
        f'line[:20].strip() == "{MARKER}"',
        f'line[:len("{MARKER}")] == "{MARKER}"',
        f'/{MARKER}/.exec(line)',
    ],
)
def test_prefix_or_substring_marker_match_fails(tree, line):
    (tree / "scripts" / "sample.py").write_text(line + "\n", encoding="utf-8")
    assert any("sample.py:1" in p for p in plugin_check.check_marker_matching(tree))


SETUP_COMMAND = "afkv2:" + "setup"


@pytest.mark.parametrize(
    "line",
    [
        f'assert "/{SETUP_COMMAND}" in text',
        f'assert "/{SETUP_COMMAND}" in reason and "x" in reason',
        f'assert re.search(r"^description: /{SETUP_COMMAND}", head)',
        f"# it runs in /{SETUP_COMMAND}, not here",
        f'assert "/{V1}:setup" in text',
    ],
)
def test_a_slash_command_is_not_a_marker(tree, line):
    (tree / "scripts" / "sample.py").write_text(line + "\n", encoding="utf-8")
    assert plugin_check.check_marker_matching(tree) == []


@pytest.mark.parametrize(
    "line",
    [
        f'assert "{SETUP_COMMAND}" in text',
        f'assert "/{MARKER}" in text',
        f"/{MARKER}/.test(line)",
        f"/{SETUP_COMMAND}/.test(line)",
        f'assert "/{PRD_START}" in text',
        f'assert "{PRD_START}" in text',
        f'assert "dir/{SETUP_COMMAND}" in text',
        f'assert "/dir/{SETUP_COMMAND}" in text',
        f'assert "/{V1}:behaviors:start" in text',
        f'assert "{V1}:behaviors:start" in text',
        f'assert "/{V1}-branch-name-gate" in text',
    ],
)
def test_a_marker_next_to_a_slash_still_fails(tree, line):
    (tree / "scripts" / "sample.py").write_text(line + "\n", encoding="utf-8")
    assert any("sample.py:1" in p for p in plugin_check.check_marker_matching(tree))


@pytest.mark.parametrize(
    "operator",
    [
        "startswith", "endswith", "rfind", "findall", "finditer", "index", "rindex", "count", "search",
        "match", "matchAll", "exec", "test", "sub", "subn", "split", "rsplit", "partition", "rpartition", "replace",
        "replaceAll", "removeprefix", "removesuffix", "includes", "indexOf", "lastIndexOf", "contains", "slice",
        "substring", "substr",
    ],
)
def test_every_method_operator_fails(tree, operator):
    (tree / "scripts" / "sample.py").write_text(f'x.{operator}("{MARKER}")\n', encoding="utf-8")
    assert any("sample.py:1" in p for p in plugin_check.check_marker_matching(tree))


@pytest.mark.parametrize(
    "name, line",
    [
        ("sample.js", f'line.startsWith("{MARKER}")'),
        ("sample.ps1", f'$line.StartsWith("{MARKER}")'),
        ("sample.ps1", f'$line.Substring(0,5) -eq "{MARKER}"'),
        ("sample.ps1", f'$line -Match "{MARKER}"'),
        ("sample.ps1", f'$line -cmatch "{MARKER}"'),
        ("sample.ps1", f'$line -notmatch "{MARKER}"'),
        ("sample.ps1", f'$line -ilike "{MARKER}*"'),
        ("sample.ps1", f'$line -contains "{MARKER}"'),
        ("sample.ps1", f'$line -replace "{MARKER}",""'),
        ("sample.ps1", f'$line -split "{MARKER}"'),
        ("sample.ps1", f'Select-String -Pattern "{MARKER}" x'),
        ("sample.ps1", f'sls "{MARKER}" x'),
        ("sample.cmd", f'FINDSTR /c:"{MARKER}" x'),
        ("sample.cmd", f'findstr /c:"{MARKER}" out.txt'),
        ("sample.bat", f'find "{MARKER}" x'),
        ("sample.cmd", f'if "%line:~0,20%"=="{MARKER}" echo y'),
        ("sample.cmd", f'if "!line:~0,20!"=="{MARKER}" echo y'),
        ("sample.cmd", f'if not "%line:{MARKER}=%"=="%line%" echo y'),
        ("sample.sh", f'[[ "$line" == {MARKER}* ]]'),
        ("sample.sh", f'[[ "$line" =~ {MARKER} ]]'),
        ("sample.sh", f'[ "${{line:0:20}}" = "{MARKER}" ]'),
        ("sample.sh", f'x="${{line#{MARKER}}}"'),
        ("sample.sh", f'x="${{line%{MARKER}}}"'),
        ("sample.sh", f'grep "{MARKER}" x'),
        ("sample.sh", f'sed -n "/{MARKER}/p" x'),
        ("sample.sh", f'awk "/{MARKER}/" x'),
        ("sample.py", f'strstr("{MARKER}", x)'),
        ("sample.py", f'found = "{MARKER}" in text'),
        ("sample.yaml", f'run: line.startswith("{MARKER}")'),
        ("sample.yaml", f'run: grep "{MARKER}" out.txt'),
        ("sample.yml", f"if: \"'{MARKER}' in github.event.head_commit.message\""),
        ("sample.html", f'<script>if ("{MARKER}" in text) go()</script>'),
        ("sample.psm1", f'$line -match "{MARKER}"'),
        ("sample.ps1", f'$line -in "{MARKER}"'),
        ("sample.sh", f"git log --grep {MARKER}"),
        ("sample.sh", f"git log --grep={MARKER}"),
        ("sample.CMD", f'findstr /c:"{MARKER}" x'),
        ("sample.html", f"<p>the {MARKER} text in context</p>"),
        ("sample.yaml", f"marker: {MARKER} in file"),
        ("sample.py", f'for m in ["{MARKER}"]:'),
    ],
)
def test_marker_match_in_other_spellings_fails(tree, name, line):
    (tree / "scripts" / name).write_text(line + "\n", encoding="utf-8")
    assert any(f"{name}:1" in p for p in plugin_check.check_marker_matching(tree))


@pytest.mark.parametrize(
    "name, line",
    [
        ("sample.py", f'if line == "{MARKER} begin " + sha:'),
        ("sample.py", f're.fullmatch(r"{MARKER} end ([0-9a-f]{{12}})", line)'),
        ("sample.cmd", f'type "%~dp0built\\{MARKER}.txt"'),
        ("sample.py", f'd["{PRD_START}"] == x'),
        ("sample.py", f'd["a:b"] == "{MARKER}"'),
        ("sample.py", f'"{MARKER}" == d["a:b"]'),
        ("sample.py", f"\"{MARKER}\" == d['a:b']"),
        ("sample.py", f'MARKERS = ["{PRD_START}", "{MARKER}"]'),
        ("sample.css", ".afkv2-match { color: red }"),
        ("sample.html", '<div class="afkv2-card-like"></div>'),
        ("sample.md", f'found = "{MARKER}" in text'),
        ("sample.py", 'x = "afkv2:in"'),
        ("sample.py", f'x = "{MARKER} in-use"'),
        ("sample.py", f'x = "{MARKER} in:use"'),
        ("sample.py", f'x = "{MARKER} into"'),
        ("sample.py", 'x = "afkv2-in"'),
        ("sample.py", 'y = "afkv2-core-behaviors-find"'),
        ("sample.py", 'x = "afkv2-in-use"'),
        ("sample.py", 'x = "afkv2-find-end"'),
        ("sample.py", 'm = "afkv2:find:done"'),
        ("sample.py", f'ROWS = [{{"marker": "{MARKER}"}}]'),
        ("sample.py", f'x = ["{MARKER}", {{"a": 1}}]'),
    ],
)
def test_full_line_marker_match_passes(tree, name, line):
    (tree / "scripts" / name).write_text(line + "\n", encoding="utf-8")
    assert plugin_check.check_marker_matching(tree) == []


@pytest.mark.parametrize(
    "line",
    [
        f'  "command": "grep {MARKER} x",',
        f'  "command": "findstr /c:{MARKER} x",',
    ],
)
def test_marker_match_in_a_hook_command_fails(tree, line):
    (tree / "hooks" / "hooks.json").write_text(line + "\n", encoding="utf-8")
    assert any("hooks/hooks.json:1" in p for p in plugin_check.check_marker_matching(tree))


def test_bare_v1_word_in_a_hook_command_fails(tree):
    (tree / "hooks" / "hooks.json").write_text(f'  "command": "run {V1} now",\n', encoding="utf-8")
    assert any("hooks/hooks.json:1" in p for p in plugin_check.check_no_v1_names(tree))


def test_other_json_stays_prose_for_both_rules(tree):
    (tree / "hooks" / "other.json").write_text(f'  "command": "grep {MARKER} x {V1} now",\n', encoding="utf-8")
    assert plugin_check.check_marker_matching(tree) == []
    assert plugin_check.check_no_v1_names(tree) == []


V1_FACTS_LINE = f'HOME = ".{V1}/{V1_ENV}HOME"  # {V1}\n'


def write_tree_file(root, relative, text="ok\n"):
    path = root / relative
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8", newline="")


@pytest.mark.parametrize(
    "first, second",
    [
        ("scripts/sample_mod.py", "engine/sample_mod.py"),
        ("engine/components/sample_mod.py", "hooks/sample_mod.py"),
        ("skills/one/scripts/sample_mod.py", "skills/two/scripts/sample_mod.py"),
        ("scripts/sample_mod.py", "engine/tests/sample_mod.py"),
        ("scripts/Sample_Mod.py", "engine/sample_mod.py"),
    ],
)
def test_two_script_modules_with_one_file_name_fail(tree, first, second):
    write_tree_file(tree, first)
    write_tree_file(tree, second)
    problems = plugin_check.check_unique_module_names(tree)
    assert len(problems) == 1
    assert first in problems[0] and second in problems[0]
    assert problems[0] in plugin_check.run_checks(tree)


def test_a_module_name_used_three_times_is_one_problem_naming_all_three(tree):
    paths = ["scripts/sample_mod.py", "engine/sample_mod.py", "hooks/sample_mod.py"]
    for relative in paths:
        write_tree_file(tree, relative)
    problems = plugin_check.check_unique_module_names(tree)
    assert len(problems) == 1
    assert all(relative in problems[0] for relative in paths)


def test_check_command_fails_on_a_module_name_clash(tree):
    write_tree_file(tree, "engine/plugin_check.py")
    code, answer = run_tree_check(tree, "check")
    assert code == 1
    assert any("engine/plugin_check.py" in p and "scripts/plugin_check.py" in p for p in answer["problems"])


@pytest.mark.parametrize(
    "paths",
    [
        ["scripts/__init__.py", "engine/__init__.py"],
        ["tests/one/sample_mod.py", "tests/two/sample_mod.py"],
        ["tests/plugin_check.py"],
        ["scripts/sample_mod.md", "engine/sample_mod.md"],
        ["scripts/sample_mod.py", "engine/sample_mod.pyi"],
    ],
)
def test_init_files_tests_and_other_suffixes_do_not_count_as_a_clash(tree, paths):
    for relative in paths:
        write_tree_file(tree, relative)
    assert plugin_check.check_unique_module_names(tree) == []


def test_the_one_exempt_checklist_may_name_v1_and_only_at_its_exact_path(tree):
    line = f"`codex plugin list` shows `{V1}@{V1}-toolkit` disabled\n"
    exempt = tree / "tests" / "setup" / "live" / "CODEX-SETUP-LIVE-CHECKS.md"
    exempt.parent.mkdir(parents=True, exist_ok=True)
    exempt.write_text(line, encoding="utf-8")
    assert plugin_check.check_no_v1_names(tree) == []
    for relative in ("tests/setup/live/OTHER.md", "tests/setup/CODEX-SETUP-LIVE-CHECKS.md",
                     "tests/setup/live/more/CODEX-SETUP-LIVE-CHECKS.md"):
        other = tree / relative
        other.parent.mkdir(parents=True, exist_ok=True)
        other.write_text(line, encoding="utf-8")
        assert any(p.startswith(f"{relative}:1:") for p in plugin_check.check_no_v1_names(tree))
        other.unlink()


@pytest.mark.parametrize(
    "relative",
    [
        "scripts/v1_facts.py",
        "ports/tracker/v1_facts.py",
        "skills/setup/scripts/setup_v1_facts.py",
        f"scripts/{V1}_v1_facts.py",
        "tests/test_v1_facts.py",
        "tests/ports/test_tracker_v1_facts.py",
        "tests/test_tracker_v1_facts_more.py",
        f"tests/test_{V1}_v1_facts.py",
    ],
)
def test_v1_name_in_a_v1_facts_file_passes_both_rules_of_the_name_check(tree, relative):
    write_tree_file(tree, relative, V1_FACTS_LINE)
    assert plugin_check.check_no_v1_names(tree) == []


@pytest.mark.parametrize(
    "relative",
    [
        "scripts/sample.py",
        "scripts/v1_facts_extra.py",
        "scripts/v1_facts2.py",
        "scripts/v1_fact.py",
        "scripts/v1facts.py",
        "scripts/V1_FACTS.py",
        "scripts/v1_facts.py.txt",
        "scripts/v1_facts.pyi",
        "tests/v1_facts_extra.py",
        "tests/test_v1facts.py",
        "tests/tests_v1_facts_more.py",
    ],
)
def test_same_v1_name_in_any_other_file_fails(tree, relative):
    write_tree_file(tree, relative, V1_FACTS_LINE)
    problems = plugin_check.check_no_v1_names(tree)
    assert any(p.startswith(f"{relative}:1: v1 name") for p in problems)


def test_v1_file_name_on_a_near_name_stays_a_problem(tree):
    relative = f"scripts/{V1}_v1_facts_extra.py"
    write_tree_file(tree, relative)
    assert plugin_check.check_no_v1_names(tree) == [f"{relative}: file name uses a v1 name"]


def test_a_v1_facts_file_does_not_exempt_a_v1_named_folder(tree):
    relative = f"{V1}/v1_facts.py"
    write_tree_file(tree, relative, V1_FACTS_LINE)
    assert plugin_check.check_no_v1_names(tree) == [f"{relative}: file name uses a v1 name"]


def test_a_v1_facts_file_that_is_not_utf8_stays_a_problem(tree):
    path = tree / "scripts" / "v1_facts.py"
    path.write_bytes(b"\xff\xfe\x00")
    assert plugin_check.check_no_v1_names(tree) == [f"scripts/v1_facts.py: {plugin_check.NOT_TEXT}"]


def test_the_marker_rule_still_reads_a_v1_facts_file(tree):
    relative = "scripts/v1_facts.py"
    write_tree_file(tree, relative, f'found = line.startswith("{V1}:prd:start")\n')
    assert plugin_check.check_no_v1_names(tree) == []
    assert any(p.startswith(f"{relative}:1:") for p in plugin_check.check_marker_matching(tree))


def test_check_command_passes_a_v1_facts_file_and_fails_the_same_name_elsewhere(tree):
    write_tree_file(tree, "scripts/check_v1_facts.py", V1_FACTS_LINE)
    code, answer = run_tree_check(tree, "check")
    assert code == 0, answer
    write_tree_file(tree, "scripts/v1_facts_extra.py", V1_FACTS_LINE)
    code, answer = run_tree_check(tree, "check")
    assert code == 1
    assert all("scripts/v1_facts_extra.py" in p for p in answer["problems"])


@pytest.mark.parametrize("relative", plugin_check.MANIFESTS)
def test_manifests_must_name_the_plugin_afkv2(tree, relative):
    manifest = tree / relative
    data = json.loads(manifest.read_text(encoding="utf-8"))
    data["name"] = "other"
    manifest.write_text(json.dumps(data), encoding="utf-8")
    assert any("plugin.json" in p and "afkv2" in p for p in plugin_check.run_checks(tree))


def test_unparseable_hooks_file_fails(tree):
    (tree / "hooks" / "hooks.json").write_text("{", encoding="utf-8")
    assert any("hooks.json" in p for p in plugin_check.run_checks(tree))


@pytest.mark.parametrize("value", ["null", '"SessionStart SubagentStart"', "[]"])
def test_hooks_value_that_is_no_object_is_a_problem_not_a_crash(tree, value):
    (tree / "hooks" / "hooks.json").write_text('{"hooks": ' + value + "}", encoding="utf-8")
    assert any("hooks.json" in p for p in plugin_check.run_checks(tree))


@pytest.mark.parametrize("event", plugin_check.HOOK_EVENTS)
@pytest.mark.parametrize(
    "value",
    [None, [], "missing", [{}], [1], [{"matcher": "x", "hooks": []}], [{"hooks": [{"type": "command"}]}], [{"hooks": [1]}]],
)
def test_event_with_no_registration_is_a_problem(tree, event, value):
    path = tree / "hooks" / "hooks.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    if value == "missing":
        del data["hooks"][event]
    else:
        data["hooks"][event] = value
    path.write_text(json.dumps(data), encoding="utf-8")
    assert any(f"no {event} registration" in p for p in plugin_check.run_checks(tree))


@pytest.mark.parametrize("verb", ["check", "build"])
def test_unreadable_source_answers_json(tree, verb):
    (tree / "core" / "CORE-BEHAVIORS.md").write_bytes(b"\xff\xfe bad\n")
    code, answer = run_tree_check(tree, verb)
    assert code == 1
    assert any("CORE-BEHAVIORS.md" in p for p in answer["problems"])


def test_prebuilt_file_that_does_not_decode_is_stale(tree):
    (tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT).write_bytes(b"\xff bad")
    code, answer = run_tree_check(tree, "check")
    assert code == 1
    assert any("stale" in p for p in answer["problems"])


def test_prebuilt_path_that_cannot_be_written_answers_json(tree):
    built = tree / "hooks" / "built" / plugin_check.PLAIN_VARIANT
    built.unlink()
    built.mkdir()
    code, answer = run_tree_check(tree, "build")
    assert code == 1
    assert any("cannot write" in p for p in answer["problems"])


def test_built_folder_that_is_a_file_answers_json(tree):
    built = tree / "hooks" / "built"
    shutil.rmtree(built)
    built.write_text("not a folder\n", encoding="utf-8")
    code, answer = run_tree_check(tree, "build")
    assert code == 1
    assert any("cannot write" in p for p in answer["problems"])


@pytest.mark.xfail(strict=True, reason="known gap: the rule reads one line and traces no variable")
def test_marker_held_in_a_variable_and_matched_on_another_line_fails(tree):
    (tree / "scripts" / "sample.py").write_text(f'MARK = "{MARKER}"\nfound = MARK in text\n', encoding="utf-8")
    assert plugin_check.check_marker_matching(tree)


@pytest.mark.parametrize("args", [("nonsense",), ("--help",), ("check", "-h")])
def test_every_usage_error_answers_json_with_exit_2(args):
    code, answer = run_check(*args)
    assert code == 2
    assert answer["ok"] is False
    assert set(answer["error"]) == {"code", "reason"}
    assert answer["error"]["code"] == "usage"
    assert isinstance(answer["error"]["reason"], str) and answer["error"]["reason"]


def test_check_command_answers_json_and_exits_1_on_problems(tree):
    write_source(tree, "x" * 8001)
    done = subprocess.run(
        [sys.executable, str(tree / "scripts" / "plugin_check.py")],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    answer = json.loads(done.stdout)
    assert done.returncode == 1
    assert answer["ok"] is False
    assert answer["error"]["code"] == "check-failed"
    assert answer["problems"]


def test_build_command_regenerates_and_checks(tree):
    write_source(tree, "new rule\n")
    done = subprocess.run(
        [sys.executable, str(tree / "scripts" / "plugin_check.py"), "build"],
        capture_output=True,
        text=True,
        stdin=subprocess.DEVNULL,
    )
    assert done.returncode == 0, done.stdout
    assert json.loads(done.stdout)["ok"] is True


def test_check_reads_only_the_plugin_tree_never_a_spec_folder_outside_it(tree, capsys):
    assert plugin_check.PLUGIN_ROOT == PLUGIN
    spec_folder = tree.parent / "docs" / V1 / "feature"
    spec_folder.mkdir(parents=True)
    spec_files = {
        "SPEC.md": f"Use {V1}-tool here.\n{MARKER} begin 000000000000\nbody\n{MARKER} end ffffffffffff\n",
        "sample.py": f'found = line.startswith("{MARKER} end")\n',
    }
    for name, text in spec_files.items():
        (spec_folder / name).write_text(text, encoding="utf-8", newline="")
    capsys.readouterr()
    assert plugin_check.main(["check", "--root", str(tree)]) == 0
    assert json.loads(capsys.readouterr().out)["ok"] is True

    for name in spec_files:
        shutil.copy(spec_folder / name, tree / name)
    problems = plugin_check.run_checks(tree)
    for name in spec_files:
        assert any(p.startswith(f"{name}:") for p in problems), problems


def test_codex_marketplace_lists_afkv2_beside_the_v1_plugin():
    marketplace = json.loads((PLUGIN.parent / ".agents" / "plugins" / "marketplace.json").read_text(encoding="utf-8"))
    entries = {entry["name"]: entry for entry in marketplace["plugins"]}
    policy = {"installation": "AVAILABLE", "authentication": "ON_USE"}
    assert entries[V1] == {
        "name": V1,
        "source": {"source": "local", "path": "./"},
        "policy": policy,
        "category": "Developer Tools",
    }
    assert entries["afkv2"] == {
        "name": "afkv2",
        "source": {"source": "local", "path": "./afkv2"},
        "policy": policy,
        "category": "Developer Tools",
    }


def test_marketplace_lists_afkv2_beside_the_v1_plugin():
    marketplace = json.loads((PLUGIN.parent / ".claude-plugin" / "marketplace.json").read_text(encoding="utf-8"))
    entries = {entry["name"]: entry for entry in marketplace["plugins"]}
    v1_manifest = json.loads((PLUGIN.parent / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    assert entries[V1] == {
        "name": V1,
        "source": "./",
        "version": v1_manifest["version"],
        "description": v1_manifest["description"],
    }
    assert entries["afkv2"]["source"] == "./afkv2"
    for manifest in plugin_check.MANIFESTS:
        data = json.loads((PLUGIN / manifest).read_text(encoding="utf-8"))
        assert data["version"] == entries["afkv2"]["version"]


def test_the_core_behaviors_keep_shell_commands_checkable_with_no_prompt():
    # Claude Code prompts in every mode for an rm it cannot check and for
    # PowerShell it cannot fully check, so a hands-off run would stall.
    text = (PLUGIN / "core" / "CORE-BEHAVIORS.md").read_text("utf-8")
    section = text.split("## Permission prompts", 1)[1].split("\n## ", 1)[0]
    assert "literal path" in section
    assert '"${D:?}"' in section
    assert "$(...)" in section
    assert "Bash or Python, not PowerShell" in section
