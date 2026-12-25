# DX-05: Fast-path routing for simple tasks

Feature record for pull request #116, `aat fast-path`. Evidence level:
structurally valid, with fixture tests only. It has not been exercised in a
live Claude Code session and has not been verified on an Android project; see
[status.md](../status.md).

## Requirement

- The DX-05 row of the
  [Post-RC Developer Experience Backlog](../roadmap.md#post-rc-developer-experience-backlog):
  "Route a small, well-scoped change to a single skill or agent without the
  full Vibe Mode ceremony". The row now sits under
  [Implemented from the backlog](../roadmap.md#implemented-from-the-backlog).
- The rules, output and exit codes are defined in
  [cli.md, section Fast-path routing](../cli.md#fast-path-routing).

## Use cases

### Route a small change straight to one capability

- Actor: a developer working on an Android app with the toolkit installed.
- Goal: send a small, single-scope request, such as adding a content
  description to an image, to the right skill or agent without planning.
- Flow: run `python3 <toolkit>/scripts/aat.py fast-path --root <app> --request
  "<request>"`. The request is ranked against the installed skills and agents
  of the capability registry (the `aat find` ranking). When every rule holds,
  the output names the route, its invocation (for example
  `/agent-toolkit-for-android:android-accessibility`), the ranking reasons, the
  next best matches and a rationale, and the command exits 0.

### Escalate a request that is not small

- Actor: the same developer, with a request that touches a schema, several
  modules, a security boundary, a release, the whole app, many files or
  several tasks.
- Goal: learn that the request needs planning, and which specialists to
  involve.
- Flow: run the same command. The output has `eligible: false`, every
  escalation with its code, message and matched phrases, and a
  recommendation: planning with `planning-and-task-breakdown` and
  `aat orchestrate`, with specialists such as `room-migration-planner`,
  `android-architect` or `android-security-reviewer`. The command exits 1.

### Send a new app idea to Vibe Mode

- Actor: a developer with a product brief rather than one change.
- Goal: be sent to requirement clarification instead of a single skill.
- Flow: a greenfield, open-ended (more than 60 words) or unmatched request is
  answered with a Vibe Mode recommendation, `aat vibe preview` then
  `aat vibe start`, and exit 1.

### Use the decision from a script

- Actor: a script or CI job that reads machine output.
- Goal: read the decision as one JSON document.
- Flow: run with `--format json` and read `eligible`, `mode`, `route`,
  `escalations`, `estimatedFiles` and `recommendation`. `--max-files N` (1 to
  50, default 3) sets the file limit.

## Acceptance criteria

Each criterion is checked by fixture tests in `scripts/test_fast_path.py`.

1. A small single-scope request is routed to one installed skill or agent of
   the real registry, with its invocation, ranking reasons and rationale.
2. A request escalates with the matching code for a schema or Room migration,
   several modules or the architecture, a security boundary, a release or
   platform upgrade, a greenfield brief, a broad scope, several tasks, more
   than 60 words, no clear match, a multi-step best match, too many files or a
   sensitive named file.
3. Two action clauses joined by "and", "&", "plus" or a comma ("fix the
   crash in the cart screen and add a unit test", "fix crash in cart & add a
   unit test", "fix the crash plus add a unit test", "fix the crash, add a
   unit test"), or by "and" before a gerund ("fix the crash and adding
   tests"), escalate as `multiple_tasks`; a joiner between two objects of one
   action ("fix the crash in HomeScreen.kt and HomeViewModel.kt", "fix the
   crash in HomeScreen.kt, HomeViewModel.kt", "add a header and a footer",
   "the Tom & Jerry card") does not. In the third review round the joiners
   ";", "; then", "then", "+", "or", a "/" with spaces around it, a full stop
   between two sentences and a gerund after a comma were added ("fix the
   crash in cart; add a unit test", "fix the crash in cart then add a unit
   test", "fix the crash in cart / add a unit test", "fix the crash in cart.
   Add a unit test", "fix the crash in cart, adding a unit test"). A path
   such as `app/src/main/Foo.kt`, a version or decimal, "and/or" with no
   action after it and a comma list of objects stay eligible. Only the whole
   phrases "drag and drop", "find and replace" and "search and replace", with
   "and" or "&", are exempt; "fix the crash in search and add a unit test"
   and "fix the crash in drag and add a unit test" escalate.
4. File counts in digits or number words are read above twenty, including
   compounds: 21, 30, 40, 50 and 100, "twenty-one", "thirty five", "one
   hundred and five", "2,000". An open count ("several", "a few", "hundreds
   of") or a count that is not understood ("50k", "fourty") is taken as one
   more than the limit; "files" with no count is taken as at least two. The
   comparison honours a custom `--max-files`.
5. An identifier, class name or file name that is or contains a security
   word escalates as `security_sensitive` and names
   `android-security-reviewer`. The explicit word list (session, PIN, OTP,
   auth, token, key, crypto, keystore, biometric, password) matches as the
   whole name, with or without a file extension (`Session.kt`, `Pin.kt`,
   `Otp.kt`, `Session`, `Pin`, `Otp`), and as a part of a compound name
   (`SessionManager`, `user_otp_store.kt`); compound names also match
   further parts (for example `LoginViewModel.kt`, `AuthRepository.kt`).
   `DesignTokens`, `KeyEvent`, `onKeyDown` and `ProfileViewModel` do not.
   A lowercase "pin" or "key" counts as prose ("pin the header", "the key
   point") unless it is a file name or, since the third review round, code
   in backticks ("fix the crash in `pin`", "fix the crash when `key` is
   null"), which escalates.
6. The file, word and score limits are inclusive; empty, over-long or
   wordless requests and a `--max-files` outside 1 to 50 are refused with
   exit 2.
7. The same request and limit always give the same decision; nothing is
   written, no process is started and no network module is imported.

## What was implemented

Files and modules:

- `scripts/fast_path.py` (new): `evaluate()`, `render()`, `check_request()`,
  `escalation_hits()`, `file_references()`, `file_estimate()`, and, in this
  first review round, `action_conjunctions()` (action clauses joined by
  "and"), `number_value()` (digits, number words and compounds),
  `identifier_parts()` and `security_identifiers()` (security parts of
  identifiers and file names). In the second review round,
  `SECURITY_NAME_WORDS` (the explicit security word list, matched as a whole
  identifier, class name or file name and as a part of one), `gerund()` and
  `ACTION_JOIN_RE` (actions joined by "&", "plus" or a comma, and gerunds
  after a joiner). In the third review round, `ACTION_JOIN_RE` and
  `_joiner_text()` (the joiners ";", "then", "+", "or", a spaced "/" and a
  full stop between sentences, and a gerund after a comma),
  `ONE_FEATURE_PHRASES` (the whole phrases "drag and drop", "find and
  replace" and "search and replace", which replace the earlier exemption of
  any "and" after drag, find or search) and `CODE_SPAN_RE` (a security word
  in backticks is code whatever its case).
- `scripts/test_fast_path.py` (new): fixture tests over the real registry and
  fixed candidate lists, and command-line tests.
- `scripts/aat.py`: the `fast-path` subcommand, its handler `_fast_path()` and
  `FAST_PATH_CANDIDATES`.
- `scripts/boundaries.py`: `fast_path` added to the workflow module set.
- `scripts/test_aat.py`: `fast-path` added to the expected command set.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`:
  regenerated.
- Documentation: `docs/cli.md` (section Fast-path routing), `docs/roadmap.md`,
  `docs/status.md`, `docs/development.md`, `docs/ci.md`, `README.md`,
  `.claude/CLAUDE.md` and `.github/workflows/ci.yml` (the test list now
  includes `scripts.test_fast_path`), and this page.

CLI: `aat fast-path --root PATH --request TEXT [--max-files N]
[--format text|json]`. Exit 0 when eligible, 1 when not, 2 for a refused
request, limit or root.

API: `fast_path.evaluate(request, candidates, max_files=3,
plugin="agent-toolkit-for-android")` returns the decision as a dictionary;
`fast_path.render(result)` returns its text lines.

Schema: no file under `schemas/` is added or changed. The JSON output
(`schemaVersion` 1) is described in [cli.md](../cli.md#fast-path-routing)
only.

## Out of scope and known limits

- Evidence is fixture tests only. No live Claude Code session has followed a
  fast-path route, and no Android project was used.
- The escalation rules are word and pattern heuristics, not an understanding
  of the request. Two actions whose second verb is outside the action list
  are not detected; a joiner before a listed verb that is used as a noun can
  escalate a single task. "or" between two verbs ("fix or remove the
  banner") and a full stop before a second sentence that starts with a verb
  escalate even when they describe one change; a "/" or "+" without spaces
  around it ("fix/add") is not read as a joiner.
- Identifier matching splits only identifiers that carry case or underscore
  boundaries; an all-lowercase compound such as `loginviewmodel` is not split.
  Any identifier with a `key` part escalates except the listed keyboard input
  parts, so some harmless names escalate. A capitalized security word in
  prose, such as "Pin" or "Key" at the start of a sentence, is read as a
  class name and escalates.
- The file estimate comes from the request text only; the project is not read.
- `--root` must be a readable directory, but nothing in it is read; the
  candidates come from the toolkit holding the script.

## Tests and evidence

Run with Python 3.13.5 on Linux on the tree of commit `fd4a35f`, after the
merge of `origin/beta` (`300358a`) as `7565bd4`:

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest scripts.test_fast_path` | 0 | Ran 53 tests, OK |
| `python3 -m unittest scripts.test_fast_path scripts.test_reference_docs scripts.test_installation_docs scripts.test_aat scripts.test_boundaries scripts.test_security_audit scripts.test_validate_toolkit` | 0 | Ran 704 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

On the tree of commit `f0ae292` (fixes and the first version of this page):

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | Ran 2822 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

The commit that adds this table changes only this page; after it,
`python3 -m unittest scripts.test_reference_docs scripts.test_installation_docs`,
`validate_toolkit.py` and `security-audit` were run again.

Second review round. `origin/beta` (`6e1a4ed`) was merged as `013d961`; the
fixes are commit `092624f`. Run with Python 3.13.5 on Linux on the tree of
`092624f`:

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest scripts.test_fast_path` | 0 | Ran 59 tests, OK |
| `python3 -m unittest scripts.test_fast_path scripts.test_reference_docs scripts.test_installation_docs scripts.test_aat scripts.test_boundaries scripts.test_security_audit scripts.test_validate_toolkit` | 0 | Ran 710 tests, OK (skipped=1) |
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | Ran 2863 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

The commit that adds this table changes only this page; after it,
`python3 -m unittest scripts.test_reference_docs scripts.test_installation_docs`,
`validate_toolkit.py` and `security-audit` were run again.

`origin/beta` then moved to `d005029`, which was merged as `184e333` (only
the generated permission manifest and SBOM conflicted; they were regenerated
with `security-audit --write-manifests`). On the tree of `184e333`:

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | Ran 2891 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

The commit after the merge changes only this page; after it,
`python3 -m unittest scripts.test_reference_docs scripts.test_installation_docs`,
`validate_toolkit.py` and `security-audit` were run again.

`origin/beta` then moved to `149a745`, which was merged as `867ec45` (test lists, `docs/cli.md` and the regenerated manifest and SBOM conflicted; both sides were kept); on its tree the full suite ran 2969 tests, OK (skipped=1), and the validator, security audit and Ruff passed.

Third review round. `origin/beta` had not moved (`149a745` is already an
ancestor), so nothing was merged. The fixes are commit `0b5a67e`. Run with
Python 3.13.5 on Linux on the tree of `0b5a67e`:

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest scripts.test_fast_path` | 0 | Ran 72 tests, OK |
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | Ran 2982 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

The commit that adds this table changes only this page; after it,
`python3 -m unittest scripts.test_reference_docs scripts.test_installation_docs`,
`validate_toolkit.py` and `security-audit` were run again.

`origin/beta` then moved to `6da1c4b`, which was merged as `fc3cc29` (only the regenerated manifest and SBOM conflicted; both were regenerated with `security-audit --write-manifests`); on its tree the full suite ran 3011 tests, OK (skipped=1), and the validator, security audit and Ruff passed.

CI run: see the pull request checks.

Not run: a live Claude Code session and an Android project build.

## Follow-ups

- Exercise `aat fast-path` in a live Claude Code session and record it in
  `docs/verification/`.
- Consider an all-lowercase identifier split if real requests show it
  matters.
