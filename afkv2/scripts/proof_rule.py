"""The proofs that a test of a plan row writes on each run: 1 to 3 files, by its level.

What each level writes, for the test author: skills/execute/PROOFS.md. The rule holds only on a plan whose
VERIFICATION.md says `> Proofs: 1`, so a plan written before the rule keeps the log as its only proof.
`required(text)`: the text of VERIFICATION.md switches the rule on. `problem(level, files)`: why the files of 1 passed
run break the rule, or None. Readers: the end gate of /afkv2:autopilot and the test report of /afkv2:execute.
"""

from __future__ import annotations

from pathlib import Path

MARK = "> Proofs: 1"
MOST = 3
ARTICLE = {"acceptance": "an", "api": "an", "integration": "an", "ui-e2e": "a", "contract": "a", "unit": "a", "static": "a"}
PICTURES = (".png", ".jpg", ".jpeg", ".gif", ".webp")
# level: (fewest files, fewest pictures). A screen level shows the context or input, then the outcome.
RULES = {"acceptance": (2, 2), "ui-e2e": (2, 2), "api": (1, 0), "contract": (1, 0), "integration": (1, 0),
         "unit": (0, 0), "static": (0, 0)}


def required(text: str) -> bool:
    return any(line.strip() == MARK for line in (text or "").splitlines())


def problem(level, files) -> str | None:
    fewest, pictures = RULES.get(level, (0, 0))
    count = len(files)
    if count > MOST:
        return f"{count} proof files: a test writes 1 to {MOST}"
    seen = sum(Path(str(name)).suffix.lower() in PICTURES for name in files)
    if seen < pictures:
        return (f"{seen} picture{'' if seen == 1 else 's'}: {ARTICLE.get(level, 'a')} {level} test writes at least {pictures}, "
                f"the context or input, then the outcome")
    if count < fewest:
        return f"{count} proof files: {ARTICLE.get(level, 'a')} {level} test writes at least {fewest}"
    return None
