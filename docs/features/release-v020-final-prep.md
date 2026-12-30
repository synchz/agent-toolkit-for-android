# RELEASE-V020-FINAL: final 0.2.0 release preparation

Final documentation edits before the `0.2.0` release: the real-device test
plan targets the frozen `develop` head proposed for `main` under the current
plugin name and version, the changelog date stays at the intended release
date, and the release documents read correctly both before and after
publication. No code, test, schema or CI change. Evidence levels follow
[status.md](../status.md): the change is structurally valid; it was not
exercised in a Claude Code session and not verified in Android.

## Requirement

The approved plan for the final `0.2.0` preparation set this order:
one release preparation branch from `beta` that merges `main` and keeps the
full `develop` CI workflow, with merge ancestry preserved; then review,
merge into `beta`, promotion to `develop` and green post-merge CI; then a
frozen `develop` SHA, full verification including Firebase Test Lab on the
free quota with no billing, private evidence, owner approval, the merge to
`main`, a check of an identical tree and green CI, a signed tag and
publication. It excludes pull requests #136 to #141. For this change it
requires:

- Modernize the real-device test plan,
  [real-device-release-test.md](../verification/real-device-release-test.md),
  which is the test of merge rule 5 in
  [CONTRIBUTING.md](../../CONTRIBUTING.md#merge-rules).
- Reconcile the changelog date. A date-only change after testing would need
  a retest, so the intended date is final before the test and the actual
  publication time goes in the GitHub Release.
- Finalize the release documents. Wording must be accurate before and after
  publication: describe `0.2.0` without claiming it is published, keep the
  preview instructions conditional on whether `0.2.0` has reached `main`,
  and do not claim that device verification passed.

Review of pull request #144 added two requirements for the test plan: a
clone at a new, unused absolute path for each run, including a restart, and
a pass condition that the installed plugin is read from that clone, not
from an earlier one.

The earlier preparation is recorded in
[release-v020-prep.md](release-v020-prep.md).

## Use cases

- **Maintainer running the release test.** Goal: test exactly the revision
  proposed for `main`. Flow: freeze the `develop` head, clone the
  repository, check out the full SHA, install the plugin as
  `agent-toolkit-for-android@agent-toolkit-for-android` version `0.2.0`,
  run the steps and keep the result in the private evidence, then compare
  the SHA with the head of the `develop` to `main` pull request.
- **User reading the documentation before publication.** Goal: know what
  to clone. Flow: clone the default branch; if it has no
  `.claude-plugin/plugin.json` or `scripts/aat.py`, `0.2.0` has not reached
  `main`, so clone `beta` and pin a reviewed commit to preview it.
- **User reading the same documentation after publication.** Goal: install
  the stable release. Flow: clone the default branch, which carries the
  plugin; nothing on the page has become false, and publication is read from
  the `v0.2.0` tag and GitHub Release.

## Acceptance criteria

- `docs/verification/real-device-release-test.md` names no fixed revision,
  no `0.1.0-alpha.1` and no `android-agent-toolkit` name; it checks out the
  full frozen `develop` SHA, records it in the private evidence, uses
  `agent-toolkit-for-android` and version `0.2.0`, and keeps the Firebase
  Test Lab restrictions and the pass and fail rules of every step.
- The plugin and marketplace names in that page match
  `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`, the skill,
  agent and command names and the guarded block of
  [installation.md](../installation.md#plugin-install-local-clone).
- `CHANGELOG.md` keeps `## [0.2.0] - 2026-12-31`.
- `README.md`, `SECURITY.md`, `docs/status.md`, `docs/installation.md` and
  `docs/user-guide.md` do not say that `0.2.0` is or is not published, make
  the `beta` preview conditional on `main` lacking the plugin files, keep the
  default-branch clone as the stable path and do not claim that the
  physical-device release test passed.
- Historical verification records are unchanged.
- The validator passes and `scripts.test_installation_docs` passes.

## What was implemented

- `docs/verification/real-device-release-test.md`: the revision table names
  the frozen `develop` head proposed for `main`, checked out by full SHA and
  recorded privately, with the plugin and marketplace name and version
  `0.2.0`; a note that a moved `develop` or any change to the proposed
  revision, including a date-only change, restarts the test; step 1 clones
  and checks out the full SHA; steps 3 and 4 use the
  `agent-toolkit-for-android` names; the evidence section says that the
  result is kept privately, so recording it creates no new revision, and
  that the maintainer compares the SHA with the head of the `develop` to
  `main` pull request; the closing result placeholder became a statement
  that this page records no result. Step 4 no longer says that the skill's
  scaffolding has never been run; it points to the skill's own record,
  which stops at the decision. The prerequisites, step 2, step 5, step 6
  (Firebase Test Lab: Spark plan, no billing, no new project without
  authorization) and the overall result rule are unchanged.
- `README.md`: the Status paragraph says that the file does not record
  whether `0.2.0` is published and that this repository records no passed
  physical-device release test; the Verified in Android row and the
  Limitations say that no result of that test is recorded here; the
  Quickstart preview advice is conditional.
- `SECURITY.md`: Supported versions no longer says "not yet published".
- `docs/status.md`: the opening statement is reworded the same way; the
  historical Epic 1 section's first line (line 145) names `0.2.0` as the
  current version without "prepared", and its closing sentence now says
  that nothing was published, tagged or released for that candidate.
- `docs/installation.md`: the opening says that a remote marketplace
  install has not been run, in place of "not available yet"; the clone
  prerequisite's preview advice is conditional; Step 3 says that an
  `owner/repo` add carries the plugin only if `0.2.0` has reached `main`.
- `docs/user-guide.md`: the Install preview advice is conditional; the
  screenshot caption and the device question say that no result of the
  physical-device release test is recorded here.
- `CHANGELOG.md`: one line under the `0.2.0` Changed list; the date stays
  2026-12-31.
- [README.md](README.md) of this directory: a row for this document.
- Review follow-up: step 1 of the test plan sets `TOOLKIT` to a
  placeholder for an absolute, unused path outside any toolkit clone and
  the sample, checks with `test ! -e "$TOOLKIT"` that it is unused, and
  requires a new path on a restart. Step 3 first runs `claude plugin list`
  and, if the sample already has the plugin, replaces it with the
  replacement block of "Updating and rolling back the plugin" in
  [installation.md](../installation.md), or removes a pre-rename install
  first as that section says. Its pass condition now requires "Read from"
  to name the frozen clone; version `0.2.0` alone is not enough. The index
  row and the changelog line link pull request #144.

## Out of scope and known limits

- No release test, Firebase Test Lab run, Android build or Claude Code
  session was run; no result of the real-device test exists in this
  repository.
- No push, merge, promotion, tag or GitHub Release. The merge of `main`
  into this branch is the earlier commit
  `5d178f9aa0ff0a4d61fcf70d8cdb7614ad5c2893`, which this change keeps.
- Nothing from pull requests #136 to #141 is included.
- `docs/status.md` row "Test suite and CI" still says that no GitHub
  Actions run is recorded, although the CI runs on pull request #142 are
  listed in [release-v020-prep.md](release-v020-prep.md). It was not
  changed here.
- Historical records keep their old names, versions and revisions, for
  example `docs/verification/` other than the test plan, and the
  pre-rename rollback of `docs/installation.md`.

## Tests and evidence

Run locally on 31 December 2026 with Python 3.13.5, on the staged tree of
this change on top of `5d178f9`, before the commit:

| Command | Exit | Result |
|---|---|---|
| `git diff --cached --check` | 0 | No whitespace errors |
| `python3 scripts/validate_toolkit.py` | 0 | OK: structural checks passed, 0 warnings, file set git |
| `python3 -m unittest scripts.test_installation_docs` | 0 | 71 tests, OK |

Not run: the full suite of [development.md](../development.md), the
security audit, Ruff, CI, any Claude Code session, any Android build, the
real-device release test and Firebase Test Lab. The feature docs check runs
after the commit and is reported with the pull request.

The review follow-up was checked the same way on its own staged tree; its
results are reported with the pull request.

## Follow-ups

- Freeze the `develop` head after promotion and run the real-device release
  test on its full SHA, keeping the evidence private.
- Correct the "Test suite and CI" row of `docs/status.md` in a separate
  change if the CI runs on pull request #142 should count as recorded.
