# DX-03: automatic project detection

Feature record for pull request #115, which adds `aat detect`. This page
covers what was built and how it was checked. The command reference is
[cli.md](../cli.md#detect).

## Requirement

- The paragraph about DX-03 in [roadmap.md](../roadmap.md). Before this
  change, the DX-03 row of the roadmap table read: "Automatic project
  detection. Detect greenfield versus brownfield, multi-module and
  failing-build projects, and suggest the matching golden path". This pull
  request removes the row from the table and adds a sentence that points to
  the command.
- Behaviour, outputs and exit codes: the [detect](../cli.md#detect) section
  of the command reference.
- Current evidence level: the "Automatic project detection" row of
  [status.md](../status.md).

## Use cases

1. **Starting from an empty or non-Gradle directory.**
   - Actor: a developer who wants to start a new Android app.
   - Goal: learn which toolkit path to take.
   - Flow: they run `aat detect --root .`. The archetype is `greenfield`,
     the golden path is `greenfield-vibe`, and the suggested commands are
     `aat doctor`, `aat vibe preview`, `aat vibe start` and
     `aat show android-select-architecture`.
2. **Adding a feature to an existing single-module app.**
   - Actor: a developer working in an existing project with one Gradle
     subproject.
   - Goal: find the feature workflow and the UI skill that fit the app's
     UI toolkit.
   - Flow: `aat detect --root .` reports `brownfield_single_module` and a
     UI stack of `compose`, `xml_views`, `hybrid` or `unknown`. The golden
     path is `brownfield-feature`, with `aat start`,
     `aat show feature-vertical-slice`, the matching UI skill
     (`jetpack-compose` or `android-ui-engineering`) and
     `aat vibe preview --mode existing`.
3. **Working in a multi-module project.**
   - Actor: a developer or maintainer of a project with two or more
     subprojects.
   - Goal: review module boundaries before adding work.
   - Flow: the archetype is `brownfield_multi_module` and the golden path is
     `multi-module-architecture`, with `aat inspect --format json`,
     `aat show modularization`, `aat show android-architect` and
     `aat vibe preview --mode existing`.
4. **Recovering a broken build setup.**
   - Actor: a developer whose project fails to build, or whose wrapper or
     settings files are missing or broken.
   - Goal: see what is wrong with the files before changing any code.
   - Flow: health indicators with severity `error` (for example
     `missing-gradlew`, `missing-wrapper-jar`, `wrapper-file-link`,
     `missing-settings` or `unresolved-catalog-alias`) set the health to
     `broken`. The golden path is `build-recovery`, with
     `aat workflow-plan W08 --root . --log <failing-build-log>` and the
     build resolver and Gradle troubleshooting assets. `followUp` names the
     path to take after the recovery.
5. **A layout the command cannot classify.**
   - Actor: a developer with a non-Gradle build, several Gradle roots, or a
     root that could not be read.
   - Goal: be told plainly that the layout needs manual review.
   - Flow: the archetype is `unsupported` and the golden path is
     `project-triage`, with `aat inspect` and
     `aat show android-inspect-project`.

## Acceptance criteria

Taken from the DX-03 roadmap item and the [detect](../cli.md#detect)
reference:

- Greenfield, single-module, multi-module and unsupported projects are told
  apart from files alone.
- The UI stack is reported as `compose`, `xml_views`, `hybrid` or
  `unknown`.
- Failing-build indicators are reported, each with a severity and a path
  relative to the root, and the overall health is `healthy`, `degraded`,
  `broken` or `not-applicable`.
- The matching golden path is suggested with the exact `aat` commands to run
  next from the project directory, and every suggested command parses.
- Detection is static. It starts no process, runs no Gradle, wrapper or
  project script, reads no environment variable, opens no network
  connection and writes no file. The output contains no absolute path, and
  the same tree always gives the same output.
- `aat detect` and `python scripts/detect_project.py` print the same bytes
  in `text` and `json` formats. Exit codes are 0 for a printed result, 2 for
  invalid usage or a bad root and 3 for an internal error.
- Wrapper files and `local.properties` are reached only through
  descriptor-relative, no-follow access. A symbolic link at the file, or at
  any directory above it, is reported, never followed and never counted as
  present. A path that cannot be examined is reported separately from a
  missing one. This criterion was added in the first review round.
- Only a regular file counts as a present wrapper file. A directory, FIFO,
  socket or device named `gradlew`, `gradlew.bat`, `gradle-wrapper.jar` or
  `gradle-wrapper.properties` is reported as `wrapper-file-not-regular`,
  with the severity of the matching missing-file indicator. For `gradlew`,
  the JAR and the properties file that is an error, so the health is
  `broken` and the golden path is `build-recovery`. This criterion was
  added in the second review round.

## What was implemented

- `scripts/detect_project.py` (new) holds the functions
  `classify_archetype`, `detect_ui_stack`, `assess_health`, `recommend`,
  `detect`, `render_text`, `render` and `main`. It builds on the static
  profile from `scripts/inspect_project.py`.
- Health checks of the wrapper files (`_wrapper_file`,
  `_wrapper_indicators`) and of `local.properties` (`_sdk_indicators`,
  `_small_text`) go through a `discovery_core.Context` that is opened on
  the root inside `detect`. `_wrapper_file` checks `gradlew`, `gradlew.bat`,
  `gradle-wrapper.jar` and `gradle-wrapper.properties`, and accepts a path
  as present only if its no-follow stat is a regular file
  (`stat.S_ISREG`).
- `scripts/discovery_core.py` gains two public `Context` methods:
  - `lstat(rel)` returns the no-follow stat outcome: `ok`, `link`,
    `missing` or `error`.
  - `read_bytes(rel, max_bytes)` is the undecoded no-follow read. The
    existing `read_text` path now uses it, with no change to its results.
- `scripts/aat.py` gains the `detect` subcommand (`run_detect`) and its
  entries in the usage text.
- `scripts/boundaries.py` adds `detect_project` to the Android layer.
- CLI: `aat detect --root PATH [--format text|json]`.
- API: `detect_project.detect(root)` returns one document with
  `schemaVersion`, `tool`, `detection`, `support`, `archetype`, `uiStack`,
  `health` and `recommendation`.
- Schema: no file was added under `schemas/`. The document carries
  `schemaVersion` 1, and its fields are described in
  [cli.md](../cli.md#detect).
- Health indicator codes added in the first review round:
  `wrapper-file-link` (severity of the matching missing-file indicator),
  `wrapper-file-unreadable` (warning), `local-properties-link` (info) and
  `local-properties-unreadable` (info). A linked `local.properties` used to
  be reported as `sdk-location-not-recorded`. It is now
  `local-properties-link`.
- Second review round:
  - New indicator `wrapper-file-not-regular`. It has the severity of the
    matching missing-file indicator: an error for `gradlew`, the JAR and
    the properties file, and information for `gradlew.bat`.
  - `gradle-wrapper.properties` is now checked by `_wrapper_file` like the
    other wrapper files, not through the profile's wrapper status. A
    missing properties file is `missing-wrapper-properties`, a linked one
    is `wrapper-file-link`, one that cannot be examined is
    `wrapper-file-unreadable` and one that is not a regular file is
    `wrapper-file-not-regular`. Before this change all four were reported
    as `missing-wrapper-properties`.
    `wrapper-distribution-unknown` is reported only when the properties
    file is a regular file.
- Tests: `scripts/test_detect.py` (new). Documentation:
  [cli.md](../cli.md#detect), [development.md](../development.md),
  [roadmap.md](../roadmap.md), [status.md](../status.md) and the test lists
  in [ci.md](../ci.md), `.claude/CLAUDE.md` and the CI workflow.
  `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json` were
  regenerated.

## Out of scope and known limits

- Detection reads files only. A project marked `healthy` can still fail to
  build, and nothing here runs Gradle to confirm the health.
- Only the presence of `sdk.dir` in `local.properties` is checked. Its
  value is never printed, and `ANDROID_HOME` is not read.
- The no-follow stat of a final path component is a single call, so no test
  covers a swap between check and use for `gradlew`, `gradlew.bat`, the
  JAR or `gradle-wrapper.properties`. Races are tested for a
  `local.properties` swapped for a link between its check and its open, and for `gradle/wrapper/` swapped for a link just
  before it is opened.
- Inspection and the health checks read the tree through two separate
  discovery contexts, so a project that changes during detection can give
  observations that do not agree. See Follow-ups.
- Like `aat inspect`, detection needs descriptor-relative `open` and `stat`
  plus `O_NOFOLLOW` and `O_DIRECTORY`, and it refuses to run on a platform
  without them.
- Evidence level: structurally valid and unit tested only. It has not been
  exercised in a Claude Code session and has not been verified on an
  Android project.

## Tests and evidence

All runs used Python 3.13.5 on Linux, from the repository root.

### Second review round (commits c0a55c6 and c820ed2)

c0a55c6 holds the fix. c820ed2 merges origin/beta at 6e1a4ed, which adds
`aat onboarding-benchmark`. In that merge, the test lists in
`.claude/CLAUDE.md`, the CI workflow, `docs/ci.md` and
`docs/development.md` were resolved to keep both `scripts.test_detect` and
`scripts.test_onboarding_benchmark`. `scripts/boundaries.py` keeps both
modules. In `docs/cli.md`, both commands are kept in the `--root` row and
the exit-code rows. The permission manifest and SBOM were regenerated with
`aat security-audit --write-manifests`.


- Reproduced before the fix on 10314ed: a directory or a FIFO standing in
  for `gradlew`, `gradlew.bat` or `gradle-wrapper.jar` gave health
  `healthy`, golden path `brownfield-feature` and no indicators, in all six
  cases.
- New tests in `scripts/test_detect.py`:
  - `NonRegularWrapperCase` has eight tests, one for each of a directory
    and a FIFO standing in for `gradlew`, `gradlew.bat`,
    `gradle-wrapper.jar` and `gradle-wrapper.properties`. Each checks the
    `wrapper-file-not-regular` severity and that no missing-file, link or
    `gradlew-not-executable` indicator is reported. For an error it also
    checks `broken` health, the `build-recovery` golden path, the
    `brownfield-feature` follow-up and the W08 command. For `gradlew.bat`
    it checks that the health stays `healthy`.
  - `LinkCase` has four new tests for the properties file: missing,
    linked, under a linked `gradle/wrapper/`, and impossible to examine.
- Mutation checks, run by hand and then reverted:
  - Disabling the `stat.S_ISREG` check in `_wrapper_file` made the eight
    `NonRegularWrapperCase` tests fail.
  - Restoring `scripts/detect_project.py` from 10314ed made 11 tests fail:
    those eight and three of the new `LinkCase` properties tests.
- `python3 -m unittest scripts.test_detect`: 78 tests, OK, exit 0.
- Targeted run: `python3 -m unittest scripts.test_detect scripts.test_inspect_project scripts.test_discovery_workspace scripts.test_discovery_modules scripts.test_discovery_environment scripts.test_discovery_build scripts.test_discovery_sources scripts.test_discovery_test_sources scripts.test_discovery_indicators scripts.test_boundaries scripts.test_reference_docs scripts.test_cli_shortcuts`
  ran 523 tests, OK, exit 0.
- `python3 -m unittest discover -s scripts -p "test_*.py"` on c0a55c6:
  2847 tests, OK (1 skipped), exit 0, about 20 minutes. The tested tree
  matches the commit.
- Targeted run on the merge before it was committed:
  `python3 -m unittest scripts.test_aat scripts.test_boundaries scripts.test_detect scripts.test_onboarding_benchmark scripts.test_security_audit scripts.test_reference_docs scripts.test_cli_shortcuts`
  ran 372 tests, OK (1 skipped), exit 0.
- `python3 -m unittest discover -s scripts -p "test_*.py"` on the merge
  c820ed2: 2882 tests, OK (1 skipped), exit 0, about 22 minutes. The tested
  tree matches the commit.
- On c0a55c6 and again on c820ed2:
  - `python3 scripts/validate_toolkit.py`: 0 warnings, exit 0.
  - `python3 scripts/aat.py security-audit --root .`: 7 of 7 checks
    passed, exit 0. On c0a55c6 this was after the permission manifest and
    SBOM were regenerated for the changed `scripts/detect_project.py`.
- On c0a55c6, `python3 scripts/validate_toolkit.py --format json` exited 0
  and `ruff check --no-cache .` passed all checks with exit 0.
- This page was updated in documentation-only commits after c0a55c6 and
  after c820ed2. The validator in text and JSON, the security audit, ruff
  and `scripts.test_reference_docs` with `scripts.test_detect` were run
  again on the final head.

### First review round

- `python3 -m unittest scripts.test_detect`: 66 tests, OK.
- Targeted run on the fix commit's tree:
  `python3 -m unittest scripts.test_detect scripts.test_inspect_project scripts.test_discovery_workspace scripts.test_discovery_modules scripts.test_discovery_environment scripts.test_discovery_build scripts.test_discovery_sources scripts.test_discovery_test_sources scripts.test_discovery_indicators scripts.test_boundaries scripts.test_reference_docs scripts.test_cli_shortcuts`
  ran 511 tests, OK, exit 0.
- The `LinkCase` tests in `scripts/test_detect.py` cover:
  - a linked `gradle/` directory and a linked `gradle/wrapper/` directory;
  - a linked `gradle-wrapper.jar`, `gradlew` and `gradlew.bat`;
  - a dangling link;
  - a linked directory above `local.properties`;
  - a wrapper file that cannot be examined and a `local.properties` that
    cannot be read;
  - two races: `local.properties` swapped for a link after its no-follow
    stat, and `gradle/wrapper/` swapped for a link just before it is
    opened.
- Mutation checks, run by hand and then reverted:
  - Removing `O_NOFOLLOW` from the file open in
    `discovery_core.Context._bytes_in` made exactly one test fail:
    `test_local_properties_swapped_for_a_link_after_its_check`.
  - Removing `O_NOFOLLOW` from the directory walk in `_open_directory`
    made four `LinkCase` tests fail.
- `python3 -m unittest discover -s scripts -p "test_*.py"` on the fix
  commit 7a6c6cc: 2743 tests, OK (1 skipped), exit 0, about 20 minutes.
- `python3 scripts/validate_toolkit.py`: 0 warnings, exit 0.
- `python3 scripts/validate_toolkit.py --format json`: exit 0.
- `python3 scripts/aat.py security-audit --root .`: 7 of 7 checks passed,
  exit 0.
- `ruff check --no-cache .`: all checks passed, exit 0.
- CI run: see the pull request checks.
- Not run, in either round: a Claude Code session (not exercised in
  Claude) and a build of an Android project (not verified in Android).

## Follow-ups

- Exercise `aat detect` in a signed-in Claude Code session and record the
  result under `docs/verification/`.
- Run it on a real Android project and compare the suggested golden path
  with a manual review.
- Consider publishing a versioned JSON schema for the detection document
  under `schemas/`.
- Share one discovery context between inspection and health assessment.
  `detect` builds the profile with `inspect_project.inspect`, which opens
  its own context, and then opens a second `discovery_core.Context` for the
  health checks. A project that changes between the two can give
  observations that do not agree. For example, the profile may find no
  Gradle version while the health check sees a regular
  `gradle-wrapper.properties`.
