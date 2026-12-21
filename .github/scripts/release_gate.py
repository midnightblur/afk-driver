"""Refuse a release whose version files disagree.

    python .github/scripts/release_gate.py v2.0.0

The tag, the afkv2 entry of .claude-plugin/marketplace.json, both afkv2 plugin
manifests and the newest CHANGELOG.md heading must name the same version.
Exit 0 when they agree, 1 with one line per mismatch otherwise.
"""
import json
import re
import sys
from pathlib import Path


def versions(root: Path) -> dict[str, str]:
    market = json.loads((root / ".claude-plugin" / "marketplace.json").read_text("utf-8"))
    found = {f".claude-plugin/marketplace.json ({p['name']})": p.get("version", "") for p in market["plugins"]}
    for manifest in ("afkv2/.claude-plugin/plugin.json", "afkv2/.codex-plugin/plugin.json"):
        found[manifest] = json.loads((root / manifest).read_text("utf-8")).get("version", "")
    heading = re.search(r"^## \[([^\]]+)\]", (root / "CHANGELOG.md").read_text("utf-8"), re.MULTILINE)
    found["CHANGELOG.md newest heading"] = heading.group(1) if heading else ""
    return found


def main() -> int:
    if len(sys.argv) != 2:
        print(__doc__.strip(), file=sys.stderr)
        return 1
    want = sys.argv[1].removeprefix("v")
    bad = [f"{where}: {got or 'missing'} (tag says {want})" for where, got in versions(Path.cwd()).items() if got != want]
    for line in bad:
        print(f"release_gate: {line}", file=sys.stderr)
    return 1 if bad else 0


if __name__ == "__main__":
    sys.exit(main())
