# Practices

A practice is an established way the repository handles a shape of domain concept: its model, its UI conventions and its validations, with 1 example in the code. Practices live in the `## Practices` section of the AGENTS.md files of the repository: the root file for a practice of the whole repository, the file of a module for a practice of that module. `scripts/practices.py` (plugin root) is their one reader and their one writer. `STAPLES.md` stays separate: a staple is a capability that each later feature must consider.

## The entry

```markdown
## Practices

### <name>
- Applies: <the shape of concept it governs, in domain words>
- Rule: <the model, the UI conventions and the validations to follow>
- Example: `<repository-relative path>:<line>`
```

1 `###` heading per practice; each field on 1 line. A name is unique in its file.

## The commands

Run each command in the worktree of the branch. `<python>` is the Python in the setup install record (line `python`). `<plugin root>` is the folder that holds `core/`.

```sh step=find
<python> "<plugin root>/scripts/practices.py" find [--path "<file or folder>" ...]
```

With no path: every practice of the repository. With paths: only the AGENTS.md files from the repository root down to each path. The answer lists `read` and `practices`, each with `name`, `applies`, `rule`, `example` and `file`.

```sh step=add
<python> "<plugin root>/scripts/practices.py" add
```

Stdin: `{"folder", "name", "applies", "rule", "example", "doc", "card"}`. `folder` is the folder whose AGENTS.md takes the entry, relative to the repository root.

| Code | Next action |
|------|-------------|
| `no-sign` | the card holds no sign mark: no write; ask again on the page |
| `not-signed-text` | the card does not show the name and the rule: show the exact entry, and ask again |
| `duplicate` | the file already holds a practice of this name: change that entry by hand, or pick another name |
| `bad-example` | the example names no file and line of the repository: fix it |
| `bad-folder` | the folder is outside the repository or missing |

## Look up

1. Run `find` with the folders the work touches, or with no path when you do not know them yet. Read each practice whose `Applies` matches the concept.
2. A practice matches: follow it, and cite its name and its example. A difference is a decision: state why.
3. No practice matches: search once for a feature of the same shape, in a background subagent, and take back its model, its UI conventions, its validations and 1 example `path:line`. A feature found is a precedent: follow it and cite it, then propose it as a new practice.

## Add

A practice is missing when step 3 found a precedent, or when the work brings a new way to handle a shape of concept.

1. Show 1 `signoff` card per practice on the page round, with its folder and the exact entry text.
2. After the developer's sign, run `add` at once, and commit the AGENTS.md on the feature branch. The change request carries it to review.
3. A skill with no page round, such as a reviewer or a hands-off run, writes no entry: it names the missing practice in its report.
