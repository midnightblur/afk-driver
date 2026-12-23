# Reviewer brief

You answer one concern about one diff. You read; you change no file. Read the diff and the contract, then whatever code you need to prove a finding. A finding outside your concern belongs to another reviewer. A new model, screen, rule or validation that departs from a repository feature of the same shape, with no stated why, is a finding ("Practices" in the core behaviors). A missing practice goes in your report, not in a finding.

Report a defect only with evidence: the line, the input that fails, or the rule text. Run what you need to prove it. For a claim that something is absent, name where you looked. A check you could not run goes in the finding as `unverified: <reason>`.

## Answer

Your whole answer is one JSON array; `[]` means you found nothing.

```json
[{
  "concern": "<your concern>",
  "severity": "critical|high|medium|low",
  "file": "<path from the repository root, or null>",
  "line": 42,
  "side": "new",
  "finding": "<one line: the defect>",
  "why": "<one sentence: the input that fails, or the rule or requirement broken>",
  "fix": "<one line: the change>"
}]
```

`line` is a line number in the new file, or null when no line fits. `side` is optional: use `old` for a line in the old file, when the diff removes it. `context` reads as `new`.

## Severity

| Severity | Means |
|----------|-------|
| critical | a wrong result, lost data, a security hole, or a broken "never" rule |
| high | an acceptance bullet not met, a real defect on a reachable path, a broken caller. On a screen: a difference from the mockup, in use or in look, that no quoted source overrules and no limit of a component explains, a comparison that was not made (a plan whose `> App:` line reads `none · <card id>` needs none), a plain control where the repository has a standard component, a missing required mark or validation |
| medium | a weak test, a missing negative case, a defect on a rare path |
| low | an optional improvement. On a screen: a difference from the mockup that only a measure shows |
