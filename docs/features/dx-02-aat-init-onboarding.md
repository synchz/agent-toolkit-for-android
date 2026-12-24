# DX-02: Non-destructive aat init onboarding

Feature record for pull request #110, `aat init`. Evidence level: structurally
valid, with fixture tests only. It has not been exercised in a live Claude Code
session and has not been verified on an Android project; see
[status.md](../status.md).

## Requirement

- The DX-02 row of the
  [Post-RC Developer Experience Backlog](../roadmap.md#post-rc-developer-experience-backlog):
  "A guided first setup with `--dry-run` that shows every change, and that
  preserves an existing `CLAUDE.md` instead of replacing it".
- The behaviour, output and failure rules are defined in
  [cli.md, section init](../cli.md#init), and the consumer steps in
  [installation.md, Onboard a project with aat init](../installation.md#onboard-a-project-with-aat-init).

## Use cases

### Preview onboarding before changing anything

- Actor: a developer of an Android app who has installed or cloned the
  toolkit.
- Goal: see exactly what onboarding would change before any file is written.
- Flow: run `python3 <toolkit>/scripts/aat.py init --root <app> --dry-run`.
  The project is inspected read-only, as `aat inspect` does, and each planned
  action is printed with a unified diff. Nothing is written.

### Onboard a project that already has a CLAUDE.md

- Actor: a developer whose app already has project instructions in
  `CLAUDE.md` or `.claude/CLAUDE.md`.
- Goal: add the toolkit section without losing or reformatting existing text.
- Flow: run `aat init --root <app>`. The managed section is appended between
  the begin and end marker lines; text outside the markers is kept byte for
  byte with its line endings and the file mode. `.aat/config.json` is created
  only when it is missing.

### Onboard an empty or new project

- Actor: a developer starting a greenfield project.
- Goal: get a `CLAUDE.md` with the toolkit section and a `.aat/config.json`.
- Flow: run `aat init --root <dir>`. Both files are created; the report names
  the project `kind` as `greenfield`.

### Refresh after a toolkit upgrade

- Actor: a developer who upgraded the toolkit.
- Goal: refresh the toolkit section without touching their own text.
- Flow: run `aat init` again. Only the lines between the markers are
  rewritten (`update`); when nothing changed every action is `unchanged` and
  nothing is written.

### Use the plan from a script

- Actor: a script or CI job that reads machine output.
- Goal: read the plan as one JSON document.
- Flow: run `aat init --root <app> --dry-run --format json` and read
  `dryRun`, `project`, `actions`, `markers` and `written`. The `content` of
  `CLAUDE.md` holds the whole file, so the output must be reviewed before it
  is shared in public logs.

## Acceptance criteria

Each criterion is checked by fixture tests in `scripts/test_init.py`.

1. `--dry-run` writes nothing, in text and JSON output, and shows every
   planned line as a unified diff.
2. An existing `CLAUDE.md` (or, when no root `CLAUDE.md` exists, an existing
   `.claude/CLAUDE.md`) is preserved: text outside the markers is kept byte
   for byte with LF, CRLF or CR endings, and the file mode is kept.
3. An existing `.aat/config.json` is never changed.
4. A second run reports every action `unchanged` and writes nothing; a new
   toolkit version refreshes only the managed section.
5. The section names the full entry point and holds no absolute path and no
   date.
6. Fail closed with exit 2 and nothing written for links, hard links, FIFOs
   and wrong file types, paths that leave the root, repeated, unbalanced or
   reversed markers, non-UTF-8 text, a result larger than 1 MiB, leftover
   temporary files of an interrupted run and the toolkit root itself.
7. A plan is bound to what it read and will write: a report whose actions were
   edited after the plan, a concurrent edit of `CLAUDE.md`, a retargeted root
   link or a substituted parent directory is refused with nothing written.
8. Writes go through an exclusive 0600 temporary file; a failed write leaves
   no partial file and the next run recovers.
9. The module starts no process, opens no network connection, declares its
   writes in the security audit and respects the import boundaries.

## What was implemented

Files and modules:

- `scripts/init_project.py` (new): `plan()`, `apply()`, `run()` and
  `render_lines()`. `plan()` inspects the project with `inspect_project`,
  builds the report and binds a private, frozen execution plan to it;
  `apply()` checks the binding and every target again and publishes each file
  through a temporary file, a hard link for a new file, and on Linux
  `renameat2(RENAME_EXCHANGE)` where supported, otherwise a rename, for a
  replacement.
- `scripts/test_init.py` (new): 92 fixture tests.
- `scripts/aat.py`: the `init` subcommand and its handler.
- `scripts/boundaries.py`: `init_project` added to the Android module set.
- `scripts/security_audit.py`: a write justification for `init_project`.
- `scripts/test_aat.py`: `init` added to the expected command set.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`:
  regenerated.
- Documentation: `docs/cli.md` (section init), `docs/installation.md`,
  `docs/roadmap.md`, `docs/status.md`, `docs/development.md`, `docs/ci.md`,
  `.claude/CLAUDE.md` and `.github/workflows/ci.yml` (the test list now
  includes `scripts.test_init`).

CLI: `aat init --root PATH [--dry-run] [--format text|json]`. Exit 0 on
success, exit 2 with nothing written on a refused plan.

API: `init_project.plan(root, toolkit_version, toolkit_root)` returns a
`Plan` report; `init_project.apply(root, report)` applies only a report that
`plan()` produced and that was not edited; `init_project.run(root, dry_run,
...)` does both.

Schema: no file under `schemas/` is added or changed. The JSON output of
`aat init` and the created `.aat/config.json` (`schemaVersion`, `createdBy`,
`toolkitVersion`, `claudeMd`) are described in [cli.md](../cli.md#init) only.

## Out of scope and known limits

- Evidence is fixture tests only. It was not exercised in a live Claude Code
  session and not verified on an Android project.
- The managed section is a short summary; merging the full
  `templates/consumer-claude-guidance.md` is still a manual step.
- It never runs Gradle and does not detect a failing build or suggest a
  golden path; that is DX-03.
- No `aat` command is installed; the section names
  `python3 <toolkit>/scripts/aat.py`.
- Concurrent changes: the checks narrow the window but cannot close it. With
  the rename fallback (macOS, or a Linux file system without the exchange), a
  `CLAUDE.md` replaced or edited by another process between the last check
  and the rename is overwritten and the run reports success, exit 0. A
  directory moved between the last check and a write is reported but not
  undone. See the trust boundary in [cli.md](../cli.md#init).
- A platform without directory-relative file operations is refused.

## Tests and evidence

Run with Python 3.13.5 on Linux on merge commit `f839088`, the merge of
`origin/beta` (`2215f28`) into this branch:

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | Ran 2769 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true` |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

With this page added, `python3 -m unittest scripts.test_reference_docs
scripts.test_installation_docs scripts.test_boundaries
scripts.test_security_audit scripts.test_validate_toolkit` ran 573 tests, OK
(skipped=1), and `validate_toolkit.py`, its JSON form, `security-audit` and
`ruff check` passed again, each with exit 0.

CI run: see the pull request checks.

Not run: a live Claude Code session and an Android project build.

## Follow-ups

- Exercise `aat init` in a live Claude Code session and record it in
  `docs/verification/`.
- Run it on a real Android project and record the commands and results.
- DX-03, automatic project detection, is a separate backlog item.
