# Proofs of a test

A test of a plan row (`VR-NNN`) proves its own run: it writes 1 to 3 files into the folder that the variable `AFKV2_EVIDENCE` names. The variable is set only when the test report or the end gate runs the test; when it is not set, the test writes nothing. The rule holds on a plan whose VERIFICATION.md says `> Proofs: 1`. `scripts/proof_rule.py` (plugin root) checks it: a passed run that breaks it fails.

| Level | Files | What they show |
|-------|-------|----------------|
| `ui-e2e`, `acceptance` | 2 or 3, at least 2 pictures (`.png`, `.jpg`, `.gif`, `.webp`) | the screen with the context or the input, then the screen with the outcome; a 3rd file for a middle step that matters |
| `api` | 1 to 3 | the request and the response: method, address, body and status |
| `integration` | 1 to 3 | what the test read back from the real boundary: the query and its result rows, the file or the message |
| `contract` | 1 to 3 | the message that both sides agreed on |
| `unit`, `static` | 0 to 3 | the log is the proof |

- Name each file for what it shows, with a number for the order: `1-input.png`, `2-outcome.png`, `request.json`, `response.json`, `rows.csv`.
- Write a value a reader can compare to the row's `then`: never a hash or a count alone.
- Never write a secret: replace each token, password, cookie and key with `<redacted>` before the file is written. A proof can reach the change and the ticket.
