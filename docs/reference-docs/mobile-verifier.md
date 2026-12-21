# mobile-verifier

Reference document REF-003 of the capability inventory. Coordinate the build,
test and quality checks of an Android change: map every acceptance criterion
to the build output, test result or screenshot that proves it, and flag
evidence that is stale and prerequisites that are not met.

This is a procedure for the main Claude Code session. It does not decide a
verdict itself. Verdicts come from the independent verifier
([verifier.py](../../scripts/verifier.py)), the shared acceptance rules
([evidencecheck.py](../../scripts/evidencecheck.py)), the UI pipeline and the
device matrix. This document says which of them answers each criterion and
how to read their results together. It is not the `test-engineer` agent,
which reviews UI evidence in its own context; the main session may ask for
that agent as an independent opinion.

## Purpose

Produce one verification map for a change: each criterion, the check that
answers it, the evidence record, and whether that evidence is current at the
tested revision and requirement revision. A criterion without current,
accepted evidence is open, whatever anyone claims.

## When to use

- Before reporting a story, task or pull request as done.
- Before `aat review` binds a patch to its evidence, or before a release plan
  names the checks that passed for its artifact.
- When a run or a worker reports success and the claim must be checked.

## Inputs

- The acceptance criteria with their ids: the story of `aat run` or
  `aat refine`, the `checks` of an orchestration plan (`criterionId` and
  Gradle `task`), or a TaskSpec (see [contracts.md](../contracts.md)).
- The expected revision: a full commit SHA. A branch name is not a revision.
- The requirement binding, when the work has a business scope: the
  requirement revision and digest from the clarification ledger
  ([clarification.md](../clarification.md#revision-binding)).
- Existing evidence: sealed verifier records, `aat ui-test` and
  `aat visual-diff` results, device-matrix evidence and the
  `verification-runs.jsonl` stream of a recorded run.

## Criterion map

Map each criterion to exactly one kind of proof first, and add others only
when the criterion asks for them.

| Criterion asks for | Proof | Check that produces it | Page |
|---|---|---|---|
| Behavior covered by unit or JVM tests | JUnit results with at least one executed test | `aat verify --gradle-task :<module>:testDebugUnitTest`, or `:<module>:test` for a pure JVM module such as `:core:domain` | [verifier.md](../verifier.md) |
| Behavior on a device or emulator | Connected test results | `aat verify --gradle-task :<module>:connectedDebugAndroidTest`, or `aat work` on the device runner | [verifier.md](../verifier.md), [device-runner.md](../device-runner.md) |
| The app builds (APK) | A sealed build record (`taskKind` `build`) with exit code 0 at the revision; for a release, the artifact SHA-256 that every required check is bound to | `aat verify --gradle-task :app:assembleDebug`; for a release `release.check_release_plan` | [verifier.md](../verifier.md#build-and-lint-tasks), [release-watch.md](../release-watch.md#release-plan) |
| Lint or static analysis is clean | A sealed build record (`taskKind` `build`) for the lint task with exit code 0 at the revision | `aat verify --gradle-task :<module>:lintDebug` | [verifier.md](../verifier.md#build-and-lint-tasks) |
| A screen looks as approved | Visual diff of rendered images against immutable reference images | `aat visual-diff` | [mobile-verification skill](../../.claude/skills/mobile-verification/SKILL.md), [cli.md](../cli.md#ui-pipeline) |
| A screen behaves and is accessible | T05 interaction gate and T07 accessibility checks | `aat ui-test` | [cli.md](../cli.md#ui-pipeline) |
| It works on the required API levels or hardware | Device matrix rows with evidence at the revision | `aat device-matrix` | [device-matrix.md](../device-matrix.md) |
| Startup, frame or memory did not regress | Baseline and candidate measurements on the same device | `aat perf-compare` | [cli.md](../cli.md#performance-comparison) |

The `aat verify` cells omit the other required options. The full form is
`aat verify --root PATH --gradle-task TASK --criterion ID --revision SHA`,
with `--out FILE` to keep the sealed record.

For a test task `aat verify` reads only JUnit `TEST-*.xml` results and
removes old ones before the task runs. An assemble or lint task writes no test
results: it is judged on its exit code, its record carries `taskKind`
`build`, and `aat gate` accepts it with no executed test. Such a record proves
that the task succeeded at the revision, not that any behavior is correct; a
criterion about behavior still needs a test result.

A screenshot proves appearance only. A criterion about behavior needs a test
result even when every visual diff passes.

## Procedure

1. List the criteria with their ids. A criterion that is untestable or
   missing is a clarification question, not a verification gap
   (`clarification.detect_questions`).
2. Map each criterion with the table above. Write the Gradle task, the
   request file or the matrix row for each.
3. Check prerequisites before running anything, and record each one that is
   not met as `unmet prerequisite`:
   - no open blocking question for the task
     (`clarification.task_blockers`);
   - the checkout is at the expected revision and clean
     (otherwise the verifier returns `blocked` as `stale-revision` or
     `dirty-tree`);
   - the Gradle wrapper exists (otherwise `unavailable` as `no-wrapper`);
   - the task is one of the verifier's allowed tasks (otherwise `blocked`
     as `task-not-allowed`): unit test, lint, assemble and connected
     Android test tasks of any module, and the `test` task of a pure JVM
     module (`test`, `:test`, `:<module>:test`); names that only start
     with `test`, extra arguments and options stay blocked;
   - approved reference images exist for every visual criterion, and at
     least two approved pairs for a calibrated tolerance;
   - a physical device is available when a matrix row is
     `mandatory-hardware`; an emulator cannot stand in for it.
4. Run the checks with the commands in the table, one criterion at a
   time, only after the user approves each command. Keep the sealed record
   of each `aat verify` run (`--out FILE`), and the command, exit code and
   output of each build or lint run.
5. Accept evidence only through the gate: `aat gate --evidence FILE
   --revision SHA` applies `evidencecheck.acceptance_problems` (seal intact,
   `passed`, the expected revision, exit code 0, at least one executed test,
   tracked files unchanged). With a business scope, also apply
   `clarification.verification_problems` with the criteria, so a criterion
   without a record is reported missing. A recorded build or lint command
   is not gate evidence; list it as supporting.
6. Flag stale evidence. A record is stale when any of these holds, and a
   stale record satisfies no criterion:
   - its `revision` is not the expected revision;
   - it is bound to an older requirement revision or digest
     (`clarification.evidence_problems`);
   - its seal fails (`evidencecheck.verify_signature`);
   - a visual diff or UI test request named images or files that changed
     after it ran;
   - a release check is not bound to the planned artifact SHA-256.
7. Compare claims with evidence. A worker's or an agent's "all tests passed"
   is passed to `aat gate --claim FILE` and reported as contradicted when the
   evidence disagrees. It is never evidence itself.
8. State the level reached for the change as a whole, keeping the three
   levels of the toolkit apart, and for UI the four levels of the
   mobile-verification skill. Name what was not run.

## Output

| Criterion | Proof | Check | Evidence (digest) | Revision | Verdict | Status |
|---|---|---|---|---|---|---|
| `<id>` | `<kind>` | `<command>` | `<evidenceSha256>` | `<sha>` | `passed` | accepted, supporting, stale, missing, failed or unmet prerequisite |

Followed by: the unmet prerequisites, the stale records with the reason, the
claims that were contradicted, the verification level reached and the checks
that were not run.

## Stop conditions

- Never report a criterion as met from a claim, a log excerpt or evidence
  at another revision.
- Never widen a visual tolerance, add an unexplained mask or approve a
  baseline change from the session that made it.
- Never report physical-device verification from emulator evidence.
- A release is never authorized here: `release.evaluate_release_readiness`
  keeps publication blocked and lists the manual gates.

## Relies on

- [verifier.py](../../scripts/verifier.py) and [verifier.md](../verifier.md):
  verdicts, failure classes, allowed tasks, the gate.
- [evidencecheck.py](../../scripts/evidencecheck.py): seals and the one set of
  acceptance rules.
- [clarification.py](../../scripts/clarification.py): blockers, requirement
  binding, missing and stale evidence.
- [release.py](../../scripts/release.py) and
  [release-watch.md](../release-watch.md): checks bound to one artifact.
- [mobile-verification skill](../../.claude/skills/mobile-verification/SKILL.md):
  visual diffs, baseline approval and UI evidence levels.
- [device-matrix.md](../device-matrix.md): API level and hardware rows.
- [recorder.py](../../scripts/recorder.py): `verification-runs.jsonl` of a
  recorded run.

## Evidence level

Structurally valid only. This document has not been followed in a recorded
Claude Code session and has not been used on an Android project.
