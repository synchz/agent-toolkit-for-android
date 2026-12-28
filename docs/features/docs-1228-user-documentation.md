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
6. The terminal images are renderings of captured real command output with
   no line edited, added or removed; the app images are genuine Focus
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
- `CHANGELOG.md`: one line under Unreleased, Added.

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
- The terminal SVG files were checked for rendering in a local headless
  Chrome browser only (one file). That GitHub displays them and the remote
  Focus Garden images was not checked.
- The Focus Garden images depend on the demonstration app's public
  repository. If that repository or commit became unavailable, the user
  guide would show the alt text only.
- The terminal images show the output of one Linux machine on 28 December
  2026, at toolkit version `0.2.0-rc.1`, with Java and the Android SDK not
  installed. The path of the toolkit clone is shown as
  `/path/to/agent-toolkit-for-android`. Lines longer than the image width are
  folded at a space; no character is changed.
- The Focus Garden images come from the CI of the separate demonstration
  app, on an API 34 emulator, as published in that app's repository. They are illustrations, not evidence for any
  toolkit capability.
- The README Quickstart still says that no Claude session has invoked the
  slash commands themselves, while `docs/status.md` records the 11 plugin
  commands as run in the validation campaign. This change does not alter
  evidence wording; see Follow-ups.
- No Claude Code session and no Android build were run for this change.

## Tests and evidence

Run on the uncommitted working tree on 28 December 2026 with Python 3.13.5,
based on `beta` 0b969c6. Nothing was committed, so no commit SHA applies.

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

Not run: the full suite of [development.md](../development.md), including
`scripts.test_validate_toolkit`, `scripts.test_aat` and
`scripts.test_schemas` on the current tree; Ruff (not installed); any Claude
Code session and any Android build.

## Follow-ups

- Check on GitHub that the terminal SVG files and the remote Focus Garden
  images display in the README and the user guide once the branch is
  pushed.
- Reconcile the README Quickstart sentence about plugin commands not yet
  being invoked in a Claude session with `docs/status.md` and
  `docs/installation.md`, in a change that reviews the evidence records.
- `README.md` and `docs/cli.md` name a 54-prompt discovery benchmark, while
  `python3 scripts/aat.py discovery-benchmark` reported `prompts 62` on this
  tree; update the count in a separate change.
- Refresh the terminal screenshots when the output of `start`, `doctor`,
  `find` or `help` changes.
