"""The other-provider adapter: 1 headless, read-only call of the other provider's CLI.

The candidates, in order: the other provider when its CLI is on the path and signed in, then the own provider.
Codex runs its best model of `CODEX_LADDER` that its model list holds, newest first, else the default of its CLI.
Claude runs a fresh session with no conversation context, at the recorded judge model, else `FABLE`. A candidate
with no answer passes the call to the next one: 1 try each, a timeout skips the other models of its provider, and
the last candidate keeps 1 retry. The answer names the provider and the model that answered, and `tried`.
`attack --session-model ID` adds a fresh pass on the best model of the own provider when the answering model is
not of a higher tier than the session's model, or its tier is unknown. `model_tiers.json` holds the tiers.

Command: `other_provider.py which|judge|attack --session claude|codex [--input DIR] [--log PATH] [--session-model ID]`.
Answers one JSON object. Exit 0 ok, 1 refused, 2 unreadable input.
"""

from __future__ import annotations

import argparse
import json
import os
import re
import shutil
import signal
import subprocess
import sys
import tempfile
from dataclasses import dataclass
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

from afkv2_config import Refusal, data_folder  # noqa: E402

PROVIDERS = ("claude", "codex")
EFFORT = "medium"
CLI_DEFAULT = "cli-default"
FABLE = "claude-fable-5-2"
CODEX_LADDER = ("astra", "sol", "terra")
TRIED_CHARS = 300
TIERS_FILE = Path(__file__).resolve().parent / "model_tiers.json"
JUDGE_KEY = "judge_{provider}"
STATUS_SECONDS = 30
STATUS_COMMAND = {"claude": ["auth", "status"], "codex": ["login", "status"]}
CALL_SECONDS = 300
ATTEMPTS = 2
STDERR_TAIL = 500
INLINE_CHARS = 2_000_000
OUTPUT_BYTES = 20_000_000
STOP_SECONDS = 15
INPUT_ENTRIES = {"rows.json": "file", "evidence": "folder", "tests": "folder"}
IMAGE_SUFFIXES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
CHECKS = ("VC-2", "VC-4", "VC-6", "VC-7", "level", "flaky")
SCHEMA_CHECK = "verdict-schema"
FINDING_FIELDS = ("kind", "what", "where")
FINDING_KINDS = ("symptom", "blocked-scenario", "conflict", "open-pain")
ROW_FIELDS = ("row", "seen", "compare", "checks", "result")
CHECK_FIELDS = ("check", "result", "why")
RESULTS = ("pass", "fail")

_TEXT_LIST = {"type": "array", "items": {"type": "string"}}
_CHECK = {"type": "object", "additionalProperties": False, "required": list(CHECK_FIELDS),
          "properties": {"check": {"type": "string", "enum": list(CHECKS)},
                         "result": {"type": "string", "enum": list(RESULTS)}, "why": {"type": "string"}}}

# The answer of 1 judge call: 1 entry per plan row, `seen` before `compare`.
ANSWER_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["rows"],
    "properties": {"rows": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": list(ROW_FIELDS),
        "properties": {"row": {"type": "string"}, "seen": _TEXT_LIST, "compare": _TEXT_LIST,
                       "checks": {"type": "array", "items": _CHECK},
                       "result": {"type": "string", "enum": list(RESULTS)}}}}},
}

# The verdict of 1 row, as a caller stores it. An empty `seen` fails the row; `verdict-schema` names a broken answer.
# A JSON Schema holds no key order: `_verdict` fails a row whose `compare` comes before `seen`.
VERDICT_SCHEMA = {
    "type": "object", "additionalProperties": False,
    "required": ["provider", "model", "effort", "seen", "compare", "checks", "result"],
    "properties": {
        "provider": {"type": "string", "enum": list(PROVIDERS)}, "model": {"type": "string"},
        "effort": {"type": "string"}, "seen": _TEXT_LIST, "compare": _TEXT_LIST,
        "checks": {"type": "array", "items": {**_CHECK, "properties": {
            **_CHECK["properties"], "check": {"type": "string", "enum": [*CHECKS, SCHEMA_CHECK]}}}},
        "result": {"type": "string", "enum": list(RESULTS)},
    },
}

# The answer of 1 devil pass.
FINDINGS_SCHEMA = {
    "type": "object", "additionalProperties": False, "required": ["findings"],
    "properties": {"findings": {"type": "array", "items": {
        "type": "object", "additionalProperties": False, "required": list(FINDING_FIELDS),
        "properties": {"kind": {"type": "string", "enum": list(FINDING_KINDS)}, "what": {"type": "string"},
                       "where": {"type": "string"}}}}},
}

ATTACK_PROMPT = """You are the devil's advocate of a requirements grill. You see only `GRILL-LOG.md`, below and in this \
folder: its settled requirements, pains, restrictions and claim ledger. Read it. Change nothing. Attack it:
- `symptom`: a requirement that treats a symptom, not the cause.
- `blocked-scenario`: a restriction that blocks a legitimate scenario.
- `conflict`: 2 requirements that conflict.
- `open-pain`: a nearby pain that stays open.

Answer only the JSON object of the schema: 1 entry of `findings` per finding, with its `kind`, 1 sentence `what` and \
`where`, the ids or the section of the log it touches. No finding: an empty list.
"""

JUDGE_PROMPT = """You are the judge of high-level test proofs. You see only this folder: `rows.json` (the plan rows; \
each row says what you should see), `evidence/` (the screenshots, answers and logs of the test runs) and `tests/` \
(the test files). Each text file follows below; each picture is attached or in the folder. Change nothing.

For each row of `rows.json`, answer 1 entry of `rows`, with its fields in this order:
1. `row`: the row id.
2. `seen`: describe, in your own words, what you see in each evidence file of the row. Describe before you compare.
3. `compare`: compare what you saw with what the row says you should see.
4. `checks`: 1 entry per check below, each with `result` pass or fail and 1 sentence `why`:
   - VC-2 refactor: judge from the test file: the test would still pass after a change that keeps behavior, \
because it uses the public interface, not internals.
   - VC-4 outcome: the test asserts on a result, not only "no error".
   - VC-6 no logic: the expected values are literals.
   - VC-7 clear failure: a failure shows expected, actual and input.
   - level: the test has the attributes of its level and no sign of no value. API: asserts status, body and \
effect; owns its data; covers error and permission paths; polls, never sleeps. UI end to end: asserts what the user \
sees; role or label locators; waiting assertions; isolated; a trace on failure. Acceptance: business language; a \
concrete outcome; each outcome bound to its own evidence; the test prepares only what the `given` of the row says, and \
people sign in and jobs start as its `environment` says. Signs of no value: a status-only assert, fixed sleeps, \
structural selectors, a screenshot nobody asserts, a test that depends on the test before.
   - flaky: no flaky sign: no fixed sleep, no dependence on order, time or shared state.
5. `result`: pass only when what you saw matches the row and every check passes; else fail.

Answer only the JSON object of the schema, with no other field.
"""


@dataclass
class Ran:
    exit: int | None
    stdout: str
    timed_out: bool
    stderr: str = ""


def run_cli(argv, *, stdin, cwd, timeout) -> Ran:
    """Run 1 CLI call. Output goes to files, not pipes, so a child that outlives the CLI cannot hold the call
    open; on a timeout the whole process tree stops. Each stream keeps its first OUTPUT_BYTES."""
    with tempfile.TemporaryFile() as given, tempfile.TemporaryFile() as out, tempfile.TemporaryFile() as err:
        given.write((stdin or "").encode("utf-8"))
        given.seek(0)
        try:
            process = subprocess.Popen(argv, stdin=given, stdout=out, stderr=err, cwd=cwd, **_group())
        except OSError as error:
            return Ran(None, "", False, str(error))
        try:
            code = process.wait(timeout=timeout)
        except subprocess.TimeoutExpired:
            _stop_tree(process)
            return Ran(None, "", True)
        return Ran(code, _read(out), False, _read(err))


def _group() -> dict:
    if sys.platform == "win32":
        return {"creationflags": subprocess.CREATE_NEW_PROCESS_GROUP}
    return {"start_new_session": True}


def _stop_tree(process) -> None:
    try:
        if sys.platform == "win32":
            subprocess.run(["taskkill", "/T", "/F", "/PID", str(process.pid)], capture_output=True, timeout=STOP_SECONDS)
        else:
            os.killpg(process.pid, signal.SIGKILL)
    except (OSError, subprocess.TimeoutExpired):
        process.kill()
    try:
        process.wait(timeout=STOP_SECONDS)
    except subprocess.TimeoutExpired:
        pass


def _read(stream) -> str:
    stream.seek(0)
    return stream.read(OUTPUT_BYTES).decode("utf-8", "replace")


# ---------------------------------------------------------------- which

def which(session_provider, *, lookup=None, runner=run_cli) -> dict:
    """The first candidate of `candidates`."""
    return candidates(session_provider, lookup=lookup, runner=runner)[0]


def candidates(session_provider, *, lookup=None, runner=run_cli) -> list[dict]:
    """The providers and models to call, in order. Raises `Refusal` `no-provider` when no CLI can run."""
    if session_provider not in PROVIDERS:
        raise Refusal("bad-input", f"the session provider must be one of {', '.join(PROVIDERS)}, not {session_provider!r}")
    other = next(name for name in PROVIDERS if name != session_provider)
    recorded = _judge_models()
    lookup = lookup or shutil.which
    found = []
    for provider in (other, session_provider):
        cli = _executable(lookup(provider))
        if not cli or (provider == other and not _signed_in(provider, cli, runner)):
            continue
        found += [{"provider": provider, "model": model, "effort": EFFORT, "cli": cli}
                  for model in _models(provider, recorded)]
    if not found:
        raise Refusal("no-provider", f"neither {other} nor {session_provider} is on the path and signed in "
                      "(a .cmd shim does not count)")
    return found


def _models(provider, recorded) -> list[str]:
    if provider == "claude":
        return [recorded.get("claude") or FABLE]
    return codex_ladder() or [recorded.get("codex") or CLI_DEFAULT]


def codex_ladder(home=None) -> list[str]:
    """The models of Codex's model list whose last name part is a `CODEX_LADDER` tier, best tier first, newest
    version first in a tier. `home` is the Codex home, else `CODEX_HOME` or `~/.codex`. An absent or unreadable
    list gives none."""
    path = Path(home or os.environ.get("CODEX_HOME") or Path.home() / ".codex") / "models_cache.json"
    try:
        models = json.loads(path.read_text(encoding="utf-8")).get("models") or []
        slugs = [item["slug"] for item in models if isinstance(item, dict) and isinstance(item.get("slug"), str)]
    except (OSError, ValueError, AttributeError):
        return []
    ladder = []
    for tier in CODEX_LADDER:
        named = [slug for slug in slugs if slug.rsplit("-", 1)[-1].lower() == tier]
        ladder += sorted(named, key=_version, reverse=True)
    return ladder


def _version(slug) -> tuple:
    return tuple(int(part) for part in re.findall(r"\d+", slug))


def _executable(path):
    """A CLI path the adapter may run. A `.cmd` or `.bat` shim runs through cmd.exe, which reads `&` and `|` in
    an evidence file name as commands: it counts as no CLI."""
    return path if path and Path(path).suffix.lower() not in (".cmd", ".bat") else None


def _signed_in(provider, cli, runner) -> bool:
    return runner([cli, *STATUS_COMMAND[provider]], stdin="", cwd=None, timeout=STATUS_SECONDS).exit == 0


def _judge_models() -> dict:
    try:
        path = data_folder() / "install.txt"
        lines = path.read_text(encoding="utf-8").splitlines() if path.is_file() else []
    except (Refusal, OSError):
        lines = []
    record = dict(line.partition(" ")[::2] for line in lines)
    return {name: record[JUDGE_KEY.format(provider=name)].strip() for name in PROVIDERS
            if record.get(JUDGE_KEY.format(provider=name), "").strip()}


# ---------------------------------------------------------------- judge

def judge(input_folder, session_provider, *, lookup=None, runner=run_cli) -> dict:
    """1 judge call on a folder of plan rows, evidence and test files. Answers 1 verdict per row id."""
    folder = Path(input_folder).resolve()
    rows = _rows(folder)
    found = candidates(session_provider, lookup=lookup, runner=runner)
    images = sorted(str(path) for path in (folder / "evidence").rglob("*") if path.suffix.lower() in IMAGE_SUFFIXES)
    prompt = JUDGE_PROMPT + _inline(folder)
    answer, judge_cli, tried = _call_any(found, prompt, folder, ANSWER_SCHEMA, images, runner)
    given = {key: judge_cli[key] for key in ("provider", "model", "effort")}
    return {"ok": True, **given, "verdicts": _verdicts(rows, answer, given), "tried": tried}


def _rows(folder: Path) -> list[str]:
    if not folder.is_dir():
        raise Refusal("bad-input", f"no judge input folder at {folder}")
    extra = sorted(entry.name for entry in folder.iterdir() if entry.name not in INPUT_ENTRIES)
    if extra:
        raise Refusal("bad-input", f"the judge input holds only {', '.join(INPUT_ENTRIES)}; remove {', '.join(extra)}")
    for name, kind in INPUT_ENTRIES.items():
        path = folder / name
        if not (path.is_file() if kind == "file" else path.is_dir()):
            raise Refusal("bad-input", f"the judge input has no {kind} {name}")
        if kind == "folder":
            for entry in path.rglob("*"):
                if entry.is_symlink() or not entry.resolve().is_relative_to(folder):
                    raise Refusal("bad-input", f"{entry} is a link or lies outside the judge input")
    try:
        rows = json.loads((folder / "rows.json").read_text(encoding="utf-8"))
    except (OSError, ValueError) as error:
        raise Refusal("bad-input", f"rows.json is not JSON: {error}") from None
    ids = [row.get("id") if isinstance(row, dict) else None for row in rows] if isinstance(rows, list) else [None]
    if not ids or not all(isinstance(item, str) and item for item in ids) or len(set(ids)) != len(ids):
        raise Refusal("bad-input", "rows.json must be a list of plan rows, each with a unique text `id`")
    return ids


def _inline(folder: Path) -> str:
    """Each text file of the input, so the judge needs no shell to read it. A picture or other binary file is
    named only. Raises `Refusal` `bad-input` past INLINE_CHARS."""
    parts = []
    for path in sorted(item for item in folder.rglob("*") if item.is_file()):
        name = path.relative_to(folder).as_posix()
        if path.suffix.lower() in IMAGE_SUFFIXES:
            parts.append(f"\n({name}: a picture, attached or in the folder)\n")
            continue
        try:
            parts.append(f"\n<{name}>\n{path.read_text(encoding='utf-8')}\n</{name}>\n")
        except UnicodeDecodeError:
            parts.append(f"\n({name}: a binary file of {path.stat().st_size} bytes)\n")
        if sum(map(len, parts)) > INLINE_CHARS:
            raise Refusal("bad-input", f"the judge input passes {INLINE_CHARS} characters of text; cut the logs")
    return "".join(parts)


def _command(judge_cli, folder: Path, schema_file: Path, images) -> list[str]:
    if judge_cli["provider"] == "codex":
        argv = [judge_cli["cli"], "exec", "-s", "read-only", "-C", str(folder), "--skip-git-repo-check", "--ephemeral",
                "--ignore-user-config", "--ignore-rules", "--output-schema", str(schema_file), "-c", f'model_reasoning_effort="{judge_cli["effort"]}"']
        if judge_cli["model"] != CLI_DEFAULT:
            argv += ["-m", judge_cli["model"]]
        for image in images:
            argv += ["-i", image]
        return argv
    argv = [judge_cli["cli"], "-p", "--output-format", "json", "--json-schema", schema_file.read_text(encoding="utf-8"),
            "--tools", "Read,Glob,Grep", "--permission-mode", "dontAsk", "--strict-mcp-config", "--safe-mode", "--restricted",
            "--no-session-persistence", "--disable-slash-commands", "--effort", judge_cli["effort"]]
    if judge_cli["model"] != CLI_DEFAULT:
        argv += ["--model", judge_cli["model"]]
    return argv


def _call_any(found, prompt, folder: Path, schema, images, runner, accept=None):
    """Call the candidates in order until one answers: 1 try each, the last with `_call`'s retry; a timeout skips
    the other models of its provider. Answers (the answer, the candidate that answered, `tried`): 1 entry
    {provider, model, error} per candidate with no answer. Raises the last `Refusal` when none answers."""
    tried, remaining = [], list(found)
    while remaining:
        judge_cli = remaining.pop(0)
        try:
            if not remaining:
                answer, judge_cli = _call(judge_cli, prompt, folder, schema, images, runner, accept)
            else:
                answer, judge_cli = _call_once(judge_cli, prompt, folder, schema, images, runner, accept)
            return answer, judge_cli, tried
        except Refusal as refusal:
            if not remaining:
                raise
            tried.append({"provider": judge_cli["provider"], "model": judge_cli["model"],
                          "error": f"{refusal.code}: {refusal.reason[-TRIED_CHARS:]}"})
            if refusal.code == "judge-timeout":
                remaining = [item for item in remaining if item["provider"] != judge_cli["provider"]]
                if not remaining:
                    raise
    raise Refusal("no-provider", "no candidate to call")


def _call(judge_cli, prompt, folder: Path, schema, images, runner, accept=None):
    """Run the CLI; a transport failure gets 1 retry, an answer never. Answers the object as (key, value) pairs
    in their order, and `judge_cli` with the model the CLI reports when it ran its default. Raises `Refusal`
    after the second transport failure."""
    for attempt in range(ATTEMPTS):
        try:
            return _call_once(judge_cli, prompt, folder, schema, images, runner, accept)
        except Refusal:
            if attempt == ATTEMPTS - 1:
                raise


def _call_once(judge_cli, prompt, folder: Path, schema, images, runner, accept):
    with tempfile.TemporaryDirectory(prefix="afkv2-judge-") as scratch:
        schema_file = Path(scratch) / "answer-schema.json"
        schema_file.write_text(json.dumps(schema), encoding="utf-8")
        ran = runner(_command(judge_cli, folder, schema_file, images), stdin=prompt, cwd=str(folder),
                     timeout=CALL_SECONDS)
    if ran.timed_out:
        raise Refusal("judge-timeout", f"{judge_cli['provider']} gave no answer in {CALL_SECONDS} s")
    answer, model = _answer(judge_cli["provider"], ran) if ran.exit == 0 else (None, None)
    if answer is not None and accept:
        answer = accept(answer)
    if answer is None:
        tail = ran.stderr.strip()[-STDERR_TAIL:]
        raise Refusal("judge-unreadable", f"{judge_cli['provider']} exited {ran.exit} with no readable answer on stdout"
                      + (f"; stderr ends: {tail}" if tail else ""))
    if model:
        judge_cli = {**judge_cli, "model": model}
    return answer, judge_cli


class _Object(list):
    """A JSON object as its (key, value) pairs in their order, so the key order can be checked."""


def _pairs(text):
    try:
        return json.loads(text, object_pairs_hook=_Object)
    except (TypeError, ValueError):
        return None


def _is_object(value) -> bool:
    return isinstance(value, _Object)


def _answer(provider, ran: Ran):
    """(the answer object as a list of (key, value) pairs or None, the model the CLI reports or None)."""
    parsed = _pairs(ran.stdout.strip())
    if provider == "codex":
        model = next((line[len("model:"):].strip() for line in ran.stderr.splitlines() if line.startswith("model:")), None)
        return (parsed if _is_object(parsed) else None), model or None
    envelope = _claude_result(parsed)
    if envelope is None:
        return None, None
    if _is_object(envelope.get("structured_output")):
        answer = envelope["structured_output"]
    else:
        answer = _pairs(envelope["result"]) if isinstance(envelope.get("result"), str) else None
    return (answer if _is_object(answer) else None), _claude_model(envelope.get("modelUsage"))


def _claude_result(parsed):
    """The `result` message of `--output-format json`: 1 object, or the last of a verbose message list."""
    if _is_object(parsed):
        return dict(parsed)
    messages = [dict(item) for item in parsed if _is_object(item)] if isinstance(parsed, list) else []
    return next((message for message in reversed(messages) if message.get("type") == "result"), None)


def _claude_model(usage):
    """The model of `modelUsage` with the most output tokens."""
    if not _is_object(usage):
        return None
    tokens = {name: dict(value).get("outputTokens", 0) if _is_object(value) else 0 for name, value in usage}
    return max(tokens, key=lambda name: tokens[name] if isinstance(tokens[name], int) else 0) if tokens else None


def _verdicts(row_ids, answer, given) -> dict:
    top = dict(answer)
    problems = [f"field `{key}` is outside the schema" for key, _ in answer if key != "rows"]
    entries = top.get("rows") if isinstance(top.get("rows"), list) else []
    if not isinstance(top.get("rows"), list):
        problems.append("the answer has no `rows` list")
    by_row = {}
    for entry in entries:
        row = dict(entry).get("row") if _is_object(entry) else None
        if isinstance(row, str):
            by_row.setdefault(row, []).append(entry)
    return {row: _verdict(by_row.get(row, []), problems, given) for row in row_ids}


def _verdict(entries, top_problems, given) -> dict:
    problems = list(top_problems)
    pairs = entries[0] if entries else []
    keys, fields = [key for key, _ in pairs], dict(pairs)
    if not entries:
        problems.append("the judge gave no verdict for this row")
    else:
        if len(entries) > 1:
            problems.append("the judge gave more than 1 verdict for this row")
        problems += [f"field `{key}` is outside the schema" for key in keys if key not in ROW_FIELDS]
        problems += [f"field `{key}` is missing" for key in ROW_FIELDS if key not in fields]
    seen, compare = _texts(fields.get("seen")), _texts(fields.get("compare"))
    problems += [f"`{key}` is not a list of text" for key in ("seen", "compare")
                 if key in fields and len(_texts(fields[key])) != len(fields[key] if isinstance(fields[key], list) else [None])]
    if entries and not seen:
        problems.append("`seen` is empty: the judge must describe what it sees")
    if "seen" in keys and "compare" in keys and keys.index("compare") < keys.index("seen"):
        problems.append("`compare` comes before `seen`: the judge must describe before it compares")
    raw_checks = fields.get("checks") if isinstance(fields.get("checks"), list) else []
    checks = [check for check in map(_check, raw_checks) if check]
    if len(checks) != len(raw_checks):
        problems.append("a check breaks the schema `{check, result, why}`")
    named = {check["check"] for check in checks}
    if entries:
        problems += [f"check {name} is missing" for name in CHECKS if name not in named]
        if fields.get("result") not in RESULTS:
            problems.append("`result` is not pass or fail")
    checks += [{"check": SCHEMA_CHECK, "result": "fail", "why": problem} for problem in problems]
    passed = fields.get("result") == "pass" and all(check["result"] == "pass" for check in checks)
    return {**given, "seen": seen, "compare": compare, "checks": checks, "result": "pass" if passed else "fail"}


def _texts(value) -> list[str]:
    return [item for item in value if isinstance(item, str) and item.strip()] if isinstance(value, list) else []


def _check(value):
    if not _is_object(value) or sorted(key for key, _ in value) != sorted(CHECK_FIELDS):
        return None
    fields = dict(value)
    if fields["check"] not in CHECKS or fields["result"] not in RESULTS or not isinstance(fields["why"], str):
        return None
    return {key: fields[key] for key in CHECK_FIELDS}


# ---------------------------------------------------------------- attack

def attack(log_path, session_provider, *, session_model=None, lookup=None, runner=run_cli) -> dict:
    """The devil pass on a copy of the grill log alone. Answers the findings of each pass, each finding with `by`,
    the provider and model of its pass. With `session_model`, `passes` holds each pass and `higher` the pass on
    the best model of the own provider, or why it was skipped."""
    log = Path(log_path)
    try:
        text = log.read_text(encoding="utf-8")
    except (OSError, UnicodeDecodeError) as error:
        raise Refusal("bad-input", f"cannot read the grill log at {log}: {error}") from None
    found = candidates(session_provider, lookup=lookup, runner=runner)
    first = _attack_pass(text, found, runner)
    passes, higher = [first], None
    if session_model:
        higher = _higher_pass(text, first, session_provider, session_model, lookup or shutil.which, runner)
        if "findings" in higher:
            passes.append(higher)
    answer = {"ok": True, **{key: first[key] for key in ("provider", "model", "effort")},
              "findings": [{**finding, "by": f"{item['provider']}/{item['model']}"}
                           for item in passes for finding in item["findings"]],
              "tried": first["tried"]}
    if session_model:
        answer.update(passes=passes, higher=higher)
    return answer


def _attack_pass(text, found, runner) -> dict:
    with tempfile.TemporaryDirectory(prefix="afkv2-devil-") as scratch:
        folder = Path(scratch)
        (folder / "GRILL-LOG.md").write_text(text, encoding="utf-8")
        prompt = f"{ATTACK_PROMPT}\n<GRILL-LOG.md>\n{text}\n</GRILL-LOG.md>\n"
        findings, judge_cli, tried = _call_any(found, prompt, folder, FINDINGS_SCHEMA, [], runner, accept=_findings)
    return {**{key: judge_cli[key] for key in ("provider", "model", "effort")}, "findings": findings, "tried": tried}


def tier(model):
    """The tier of a model by `model_tiers.json`: the tier of the first part of its name that the table holds,
    else None."""
    table = json.loads(TIERS_FILE.read_text(encoding="utf-8"))["tiers"]
    return next((table[part] for part in re.split(r"[-_.]", str(model).lower()) if part in table), None)


def _higher_pass(text, first, session_provider, session_model, lookup, runner) -> dict:
    """The fresh pass on the best model of the own provider, run when the first answer is not of a higher tier
    than the session's model. Answers the pass, {skipped: why}, or {provider, model, error}."""
    answered, own = tier(first["model"]), tier(session_model)
    if answered is not None and own is not None and answered > own:
        return {"skipped": f"{first['model']} is of a higher tier than {session_model}"}
    best = _models(session_provider, _judge_models())[0]
    if own is None or tier(best) is None or tier(best) <= own:
        return {"skipped": f"{session_provider} has no model of a higher tier than {session_model}"}
    cli = _executable(lookup(session_provider))
    if not cli:
        return {"skipped": f"the {session_provider} CLI is not on the path"}
    try:
        return _attack_pass(text, [{"provider": session_provider, "model": best, "effort": EFFORT, "cli": cli}], runner)
    except Refusal as refusal:
        return {"provider": session_provider, "model": best, "error": f"{refusal.code}: {refusal.reason[-TRIED_CHARS:]}"}


def _findings(answer):
    """The findings of an answer that keeps the schema, else None: the answer counts as unreadable."""
    if [key for key, _ in answer] != ["findings"] or not isinstance(dict(answer)["findings"], list):
        return None
    findings = []
    for entry in dict(answer)["findings"]:
        if not _is_object(entry) or sorted(key for key, _ in entry) != sorted(FINDING_FIELDS):
            return None
        fields = dict(entry)
        if fields["kind"] not in FINDING_KINDS or not all(isinstance(fields[key], str) for key in ("what", "where")):
            return None
        findings.append({key: fields[key] for key in FINDING_FIELDS})
    return findings


# ---------------------------------------------------------------- command

UNREADABLE_CODES = frozenset({"bad-input", "usage"})


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(prog="other_provider.py")
    parser.add_argument("verb", choices=("which", "judge", "attack"))
    parser.add_argument("--session", required=True, help="the provider of this session: claude or codex")
    parser.add_argument("--input", help="judge: the input folder of rows.json, evidence/ and tests/")
    parser.add_argument("--log", help="attack: the GRILL-LOG.md path")
    parser.add_argument("--session-model", help="attack: the model id of this session")
    args = parser.parse_args(argv)
    try:
        if args.verb == "which":
            answer = {"ok": True, **which(args.session)}
        elif args.verb == "judge":
            answer = judge(_need(args.input, "--input"), args.session)
        else:
            answer = attack(_need(args.log, "--log"), args.session, session_model=args.session_model)
    except Refusal as refusal:
        answer = {"ok": False, "error": {"code": refusal.code, "reason": refusal.reason}}
    print(json.dumps(answer, indent=1))
    if answer["ok"]:
        return 0
    return 2 if answer["error"]["code"] in UNREADABLE_CODES else 1


def _need(value, flag):
    if not value:
        raise Refusal("usage", f"{flag} is required for this verb")
    return value


if __name__ == "__main__":
    sys.exit(main())
