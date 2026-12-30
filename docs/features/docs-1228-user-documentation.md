# DOCS-1228: User documentation and screenshots

## Requirement

A new user opening the repository should quickly see what the toolkit is, how
to install it, how to run the first command and what output to expect. A user
guide should then take them through the rest: the main workflows, the
commands, the skills and agents, configuration, troubleshooting and common
questions. The change is documentation only: no capability, script, test,
workflow, schema, skill, agent, command or pack changes.

## Use cases

- A developer who has never used the toolkit reads the README, installs it
  and runs `/agent-toolkit-for-android:start`, and knows from a screenshot
  what a normal report looks like, including the lines that depend on their
  machine.
- A user wants one page that explains the golden paths (Vibe Mode, a new
  feature, a fix or review) and verification, and links to the detailed
  pages.
- A user looks inside `catalog/` or `templates/` and wants to know what each
  file is for.
- A user or contributor wants an index of every documentation page, grouped
  by audience.

## Acceptance criteria

1. The README opens with a short description, a pointer to the user guide
   and a contents list, and its Quickstart shows the real output of
   `aat start` and `aat doctor` as images with captions that say the output
   depends on the machine.
2. The README keeps the constraints enforced by
   `scripts/test_installation_docs.py`: the Quickstart and Documentation
   sections, the plugin install text and command order, the split of user and
   contributor links, the verification record links and the Status table
   with unchanged evidence wording.
3. `docs/user-guide.md` covers installation, quick start, the main workflows,
   commands, skills and agents with canonical names and aliases,
   configuration, troubleshooting and frequently asked questions, and links
   to the existing pages instead of copying them.
4. `docs/README.md` indexes the documentation for users, for reference and
   for contributors and maintainers.
5. `catalog/README.md` and `templates/README.md` describe each file in their
   directory and link to the detailed pages.
6. The terminal images are renderings of captured real command output, with
   the command output lines themselves unchanged (the normalizations are
   listed under What was implemented); the app images are genuine Focus
   Garden emulator captures; no caption claims device verification of
   a toolkit capability.
7. Every relative link and image in the changed Markdown files resolves, and
   every anchor exists.
8. The structural validator, the security audit and the listed unit tests
   pass.

## What was implemented

- `README.md`: a short pointer to the user guide and a contents list; a
  "What to expect" subsection in the Quickstart with the `aat start` and
  `aat doctor` screenshots; links to the user guide, the documentation index
  and the plugin commands page in the user part of Documentation; a link to
  `templates/README.md` and `catalog/README.md`; a pointer to the Focus Garden
  screenshots under Demonstration app. The Status table, evidence wording and
  the other sections are unchanged.
- `docs/user-guide.md`: the user guide, with eleven terminal screenshots and
  three Focus Garden screenshots. The Focus Garden images are HTML `<img>`
  elements, 260 pixels wide, that load the screenshots published in the
  demonstration app's repository at a fixed `beta` commit (`d35f31b`); their
  sha256 values equal those of the captures in the app's CI screenshot
  artifact. This repository does not store them.
- `docs/README.md`: the documentation index.
- `docs/plugin-commands.md`: the eleven plugin commands, from the
  `description` and `argument-hint` frontmatter of each command file, with
  their terminal equivalents.
- `catalog/README.md` and `templates/README.md`.
- `docs/images/`: eleven terminal images (`terminal-aat-*.svg`). Each is a
  plain-text SVG: a dark background, and one `<text>` element per captured
  line in a monospace font, with the command line in green. Lines longer
  than the image width are folded at the last space within the limit, as
  before. The files contain no `<image>` element, data URI, script, style
  sheet, embedded font or external reference. A check parsed each file and
  confirmed that the text of each `<text>` element, with folded rows
  rejoined, equals the capture file line for line, for all 11 files.
  Provenance of the captures: in the captures of `inspect`, `start`,
  `detect`, `packs list` and `agents`, the toolkit clone path on the command
  line was replaced by `/path/to/agent-toolkit-for-android`; the `[exit N]`
  marker added when capturing was omitted; long lines were
  folded at a space. The command output lines themselves were not changed.
- `CHANGELOG.md`: one line under Unreleased, Added.

### Review round on 99a93ca

Two independent reviews of the pull request at `99a93ca` asked for one
blocking change and several clarifications. This round changes:

- B01: the clone commands in `README.md`, `docs/user-guide.md` and
  `docs/installation.md` now use `git clone --branch beta`, with one line
  saying the release candidate is on `beta` while `main` holds the earlier
  version; `docs/development.md` uses `git clone --branch beta <toolkit-url>`
  with a short note. The README suggests pinning a reviewed commit with
  `git checkout <commit>` for a long-term installation. No documentation
  test checks the clone command, so no test changed. Historical verification
  records were not changed.
- The README Quickstart and `docs/installation.md` Path 1 now match
  `docs/status.md`: each of the 11 plugin commands ran in a Claude Code
  session in the validation campaign, on Claude Code 2.1.332 with bypassed
  permission prompts, and a run in the default permission mode is not
  recorded.
- `docs/user-guide.md`: the Quick start says it uses the session-only trial
  and names the next step for the persistent install and the manual copy;
  Vibe Mode states the git checkout requirement, the default stub runtime
  and that no live Vibe Mode execution is recorded; Verify states that
  `aat ui-test` and `aat visual-diff` judge supplied evidence and run no
  tests, Gradle or device tool; the network answer adds that Claude Code and
  the Gradle builds and project scripts the toolkit runs can access the
  network and that the toolkit provides no network isolation; the exit codes
  match `docs/cli.md`; aliases are said to be resolved by the discovery
  commands, not necessarily as slash commands.
- `README.md` and `docs/cli.md` name a 62-prompt discovery benchmark,
  matching `catalog/discovery-benchmark.v1.json` and
  `python3 scripts/aat.py discovery-benchmark` (`prompts 62`).
- `docs/features/README.md`: the PR column of this row names #128.
- A plain-text copy of the onboarding output and a "Before your first
  build" subsection were suggested as optional and were not added.

## Out of scope and known limits

- `commands/README.md` and `packs/README.md` were not added. Claude Code and
  the validator treat every Markdown file in `commands/` as a plugin command,
  and the validator allows only `pack.json`, `agents/` and `skills/` in
  `packs/`. A trial run of `python3 scripts/validate_toolkit.py` with those
  two files failed with AAT-STRUCT-020, AAT-STRUCT-112 and AAT-STRUCT-124, and
  the security audit reported `command:README` missing from the SBOM. The
  plugin command reference is `docs/plugin-commands.md` instead, and the pack
  is described in the existing `docs/packs.md`.
- Image format history. PNG files under `docs/images/` each added one
  AAT-STRUCT-005 warning, because the validator reads files as UTF-8 text to
  scan them for secrets; the 14 warnings made 80 tests fail and the
  `validator` gate of `aat release-readiness` fail. SVG files that wrapped
  the PNG images as base64 data URIs removed the warnings, but the secret
  scan of the security audit reported each one as kind `inline-image`, so
  the audit and the `security-audit` gate failed. The current plain-text
  SVG files and the remote Focus Garden images pass both.
- Before the pull request was opened, the terminal SVG files were checked
  for rendering in a local headless Chrome browser only (one file). After it
  was opened, GitHub display was checked in review: the blob pages of
  `README.md` and `docs/user-guide.md` on this branch render the terminal
  SVG files inline, and the three remote Focus Garden images render inline.
- The Focus Garden images depend on the demonstration app's public
  repository. If that repository or commit became unavailable, the user
  guide would show the alt text only.
- The terminal images show the output of one Linux machine on 28 December
  2026, at toolkit version `0.2.0-rc.1`, with Java and the Android SDK not
  installed. Where the toolkit clone path appeared on the command line, it is
  shown as `/path/to/agent-toolkit-for-android`; the capture-only `[exit N]`
  marker is omitted, and lines longer than the image width are folded at a
  space. The command output lines themselves are unchanged.
- The Focus Garden images come from the CI of the separate demonstration
  app, on an API 34 emulator, as published in that app's repository. They are illustrations, not evidence for any
  toolkit capability.
- At `99a93ca` the README Quickstart and `docs/installation.md` still said
  that no Claude session had invoked the slash commands, while
  `docs/status.md` records the 11 plugin commands as run in the validation
  campaign. The review round corrected both pages to match `docs/status.md`;
  `docs/status.md` and the verification records were not changed.
- `docs/status.md` and the verification records were not updated for the
  62-prompt discovery benchmark; see Follow-ups.
- No Claude Code session and no Android build were run for this change.

## Tests and evidence

The change was committed as `ae78181` and `99a93ca`, on top of `beta`
0b969c6. The local runs below were made on the working tree before the first
commit, on 28 December 2026 with Python 3.13.5.

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/validate_toolkit.py` | 0 | OK, 0 warnings, file set git |
| `python3 scripts/aat.py security-audit --root . --format text` | 0 | 7 of 7 checks passed, including `secret-scan` |
| `python3 -m unittest scripts.test_inventory scripts.test_installation_docs` | 0 | 130 tests, OK |
| `python3 scripts/aat.py release-readiness --root .` | 0 | Every automated gate PASS, including `validator` with 0 warnings, `security-audit` with 7 of 7 checks and `docs-links` with 0 broken links; the four manual gates PENDING and release not authorized |

Earlier runs on the same base: with PNG files, the validator reported 14
AAT-STRUCT-005 warnings and 80 tests failed in
`scripts.test_validate_toolkit`, `scripts.test_aat`, `scripts.test_inventory`
and `scripts.test_schemas`; with SVG files wrapping the PNG images, the
security audit exited 1 with 6 of 7 checks passed.

Later results, in GitHub Actions CI (not local): CI on `ae78181` and on
`99a93ca` passed all checks. On `99a93ca`, both `checks (Python 3.11)` and
`checks (Python 3.13)` ran 3214 tests, OK (skipped=3), with the validator at
0 warnings and the security audit at 7 of 7 checks. GitHub display was
checked in review on the pushed branch: the blob pages of `README.md` and
`docs/user-guide.md` render the terminal SVG files inline, and the three
remote Focus Garden images render inline.

Not run locally: the full suite of [development.md](../development.md); the
test counts above are from the CI `checks` jobs. Also not run: Ruff (not
installed locally), any Claude Code session and any Android build.

### Review round on 99a93ca

The documentation changes of the review round (see What was implemented)
were checked locally on the uncommitted working tree on top of `99a93ca`,
with Python 3.13.5:

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/validate_toolkit.py` | 0 | OK, 0 warnings, file set git |
| `python3 scripts/aat.py security-audit --root . --format text` | 0 | 7 of 7 checks passed |
| `python3 -m unittest scripts.test_installation_docs scripts.test_inventory` | 0 | 130 tests, OK |
| Relative link and anchor check of the changed Markdown files | 0 | 327 relative links and images, 0 missing targets, 0 missing anchors |

Not run for this round: the full suite, Ruff, CI on the new tree, a fresh
clone of `beta` following the corrected instructions, any Claude Code
session and any Android build.

### Final verification

Subsequent verification included CI on the final PR head
da6800de4504bdd9f0e7226f691db8b1d515ce2e and a separate fresh-clone check on
beta at 0b969c6. A new Claude Code session and an Android build were not run
for this documentation change.

- Fresh clone: `git clone --branch beta` checked out `beta` at `0b969c6`,
  which contains `.claude-plugin/plugin.json`, `scripts/aat.py` and the
  plugin commands, and `aat --version` printed `aat 0.2.0-rc.1`. A clone
  without `--branch` checked out `main` at `88b8282`, which has neither file.
- CI run 52215980339 passed, including a successful rerun of
  `checks (Python 3.13)` after a transient HTTP 503 in its Lint step.
- Both `checks (Python 3.11)` and `checks (Python 3.13)` ran 3214 tests, OK
  (skipped=3), with the validator at 0 warnings and the security audit at 7
  of 7 checks.

The pull request was squash-merged into `beta` as `3c783f3`.

## Follow-ups

- Drop the `--branch beta` flag from the clone instructions when `main` is
  released.
- The `--branch beta` follow-up is addressed in the 0.2.0 release
  preparation ([release-v020-prep.md](release-v020-prep.md)).
- `docs/status.md` and the verification records
  (`docs/verification/release-readiness-report.md` and
  `docs/verification/evaluation-scorecard.md`) still name a 54-prompt
  discovery benchmark, while the benchmark now has 62 prompts. Update
  `docs/status.md` in a separate change; the verification records describe
  past runs and should be superseded by a new record, not edited.
- Record a run of the plugin commands in Claude Code's default permission
  mode.
- Refresh the terminal screenshots when the output of `start`, `doctor`,
  `find` or `help` changes.
