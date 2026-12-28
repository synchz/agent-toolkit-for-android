---
name: code-review-and-quality
description: Review Android and Kotlin code changes for correctness, safety, readability and test coverage with a fixed procedure and severity levels, simplify a change by removing unnecessary abstractions without changing behavior, and run Android lint, detekt and ktlint. Use when reviewing a diff or pull request, before a commit, when a change feels larger or more complex than its feature needs, or when setting up static analysis for a project.
argument-hint: "<diff-branch-or-path>"
allowed-tools: Read Glob Grep
---

# Code review and quality

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Review one change, report findings by severity and propose simplifications
that keep behavior. This skill does not approve its own changes and does not
replace specialist reviews such as `security-and-hardening` or
`android-accessibility`.

Covers: code-review-and-quality, code-simplification, simplify-changes.

## Severity levels

| Level | Meaning | Examples |
|---|---|---|
| Blocker | Wrong behavior, data loss, security or crash | Unhandled null from Java, missing Room migration, exported component without permission, secret in code |
| Major | Likely bug or significant maintainability cost | Main-thread I/O, leaked `Context`, swallowed `CancellationException`, missing test for new logic |
| Minor | Readability or convention issue | Unclear naming, long function, hardcoded string |
| Nit | Optional preference | Formatting a formatter would fix |

## Review procedure

1. Read the goal: the feature file, story or pull request text and its
   acceptance criteria. Review against them, not against taste.
2. Read the diff in full, then the surrounding code each hunk depends on.
3. Correctness: logic, edge cases (empty, null, large, offline, rotation,
   process death), coroutine scope and cancellation, thread safety, error
   paths, Room migrations, resource cleanup.
4. Safety: exported components, `PendingIntent` flags, input validation,
   logging of personal data or tokens, network security, permissions.
5. Tests: every new behavior has a test at the right layer (see `testing`);
   tests would fail without the change.
6. Design: dependency direction between modules, API surface (see
   `kotlin-api-design`), state ownership.
7. Readability: naming, function size, comments that explain why.
8. Write each finding with `path:line`, severity, what is wrong, why it
   matters and a concrete fix. Separate facts from opinions.

## Simplification procedure

1. Pin behavior first: existing tests must pass, or add characterization
   tests before changing code.
2. Look for: interfaces with one implementation and no test or module
   boundary reason, wrappers that only forward calls, mappers between
   identical types, unused parameters, dead branches, duplicated logic,
   speculative generality, `when` and `if` chains that a sealed type or a
   table would replace.
3. Make one simplification per step, run the tests after each, and keep
   public APIs unchanged unless the change owns them.
4. In a proposed change, remove code that the feature does not need:
   unrelated refactors, extra configuration, files for future work.
5. Stop when the next step would change behavior or the public API.

## Static analysis

- Android lint: configure in `android { lint { ... } }`, keep a
  `lint-baseline.xml` only for existing issues, and never add new issues to
  the baseline.
- detekt: `config/detekt/detekt.yml` with a baseline for existing issues.
- ktlint or the project's formatter: run the check task in CI and the
  format task locally.

## Checklist

- [ ] Review covers every acceptance criterion.
- [ ] Each finding has `path:line`, severity and a fix.
- [ ] Blockers and majors are listed first.
- [ ] New behavior has tests that fail without the change.
- [ ] Simplifications kept tests green after each step.
- [ ] No new lint, detekt or ktlint issues, and no new baseline entries.

## Verification

Record the exit code of each command:

- `./gradlew lint` (or `:<module>:lintDebug`) proves no new lint issues.
- `./gradlew detekt` and `./gradlew ktlintCheck`, when the project defines
  them, prove style and complexity rules.
- `./gradlew :<module>:testDebugUnitTest` proves behavior is unchanged after
  a simplification.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :<module>:testDebugUnitTest --criterion <id> --revision <sha>`
  seals evidence for a criterion.

A review reads code; it is not evidence that the code runs. Report the
commands that were not run.

## Stop conditions

- Stop and report when the change lacks a stated goal or criteria.
- Never approve a change you wrote or simplified yourself; ask for an
  independent review.
- Never change behavior under the name of simplification.
- Never suppress a lint or detekt rule to pass without a recorded reason.

## Report

1. Change reviewed, goal and files read.
2. Findings by severity with `path:line` and fix.
3. Simplifications proposed or applied, each with its test result.
4. Static analysis results.
5. Commands run with exit codes, and what was not run.
6. Verdict: ready, ready after fixes, or not ready.
