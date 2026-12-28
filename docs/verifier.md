# Independent verifier

`scripts/verifier.py` decides whether a Gradle check passed. It does not
read a worker's report. The verdict comes from three things it observes
itself: the exit code of a command it ran, the result files that run wrote,
and the revision it tested. It uses only the standard library, starts one
process without a shell, and takes the process runner and the revision lookup
as arguments so tests need no Gradle.

## Steps of `verify`

1. The task must match an allowed pattern. The defaults are unit test
   (`:<module>:test<Variant>UnitTest`), lint, assemble and connected Android
   test tasks of any module, and the `test` task of a pure JVM module
   (`test`, `:test`, `:<module>:test` at any depth, such as
   `:core:domain:test`). A task that only starts with `test`, such as
   `testClasses` or `testFixturesJar`, is not a test task. Anything else,
   including options, extra arguments, whitespace and shell text, is
   `blocked` and nothing runs. The results of a JVM `test` task are read from
   `build/test-results/test/TEST-*.xml` with the same default result glob and
   the same removal of stale result files as any other test task. An assemble
   or lint task is a build task; see [Build and lint tasks](#build-and-lint-tasks).
2. The head of the checkout must equal the expected revision, and the tree
   must be clean unless the caller allows a dirty tree. Otherwise `blocked`.
   If the head moves while the task runs, `blocked` as `revision-moved`.
3. The state of the tracked files is read: the head, `git status --porcelain`
   without untracked files, and a hash of every tracked file on disk. If it
   cannot be read, `unavailable` as `infrastructure` and nothing runs.
4. Result files (`TEST-*.xml` under `build/test-results`) from an earlier run
   are removed first, so old files never count. A task that Gradle skips as
   up to date then fails as `no-results`. The search never follows symlinked
   directories, and a symlinked result file is removed itself and never counted.
   A result file that is tracked by git is never removed or changed: it is
   listed in the evidence as `skippedTrackedResults` and counts only if the
   task rewrites it, so the working tree stays clean. The search never enters
   a `.git` or `.gradle` file or directory at any depth, and only a file with
   a `build` directory in its path is ever removed.

   A caller may pass its own result glob (`--result-glob`, or `resultGlob` in a
   device-runner config). `result_glob_problem` refuses one that could reach
   outside a build directory: it must be relative with `/`, have no empty,
   `.` or `..` segment, contain a `build` directory segment, not name `.git`
   or `.gradle`, and end in a file name that is not only wildcards. So
   `**/*`, `**/build/**` and `local.properties` are refused, while the default
   `**/build/test-results/**/TEST-*.xml` and
   `**/build/outputs/androidTest-results/connected/**/TEST-*.xml` are
   accepted. `verify` returns `blocked`, class `result-glob-not-allowed`, for
   a refused glob before anything is removed or run; `aat` and the device
   runner refuse it as an input error (exit 2).
5. The task is run through the wrapper in the project root, with an optional
   command prefix (for example a resource guard).
6. The result files are read. Files with a DOCTYPE or entity, or that do not
   parse, make the run `failed` as `malformed-results`.
7. The tracked-file state is read again. If it differs from the state before
   the run (a tracked file was edited, added, removed or staged), the evidence
   is rejected as `blocked`, class `tree-changed`. Both state digests are kept
   in the evidence as `trackedState`.

## Verdicts and classes

| Verdict | Classes |
|---|---|
| `passed` | none: exit code 0, no failure, at least one executed test (a build or lint task: exit code 0) |
| `failed` | `test-failure`, `build-failure`, `timeout`, `no-results`, `no-tests`, `malformed-results` |
| `skipped` | `all-skipped`: every test was skipped |
| `blocked` | `task-not-allowed`, `result-glob-not-allowed`, `stale-revision`, `revision-moved`, `dirty-tree`, `tree-changed` |
| `unavailable` | `no-wrapper`, `revision-unknown`, `infrastructure` |

Only `passed` satisfies a required automatic gate. The evidence record has these
fields: criterion, command, environment, times, exit code, executed tests,
artifact hash (over the counted result files, or the build outputs of a
build task), tested revision, verdict, `trackedState` (`before` and `after`
digests) and `skippedTrackedResults`, plus `taskKind` for a build task.
Next to the sealed evidence, the result returned by `verify` carries
`executed`: true only when the Gradle process ran (it exited or timed out),
false for a refusal before the run. `exitCode` alone cannot tell, because it
stays -1 both for a refusal and after a timeout. It also carries
`removedStaleResults`, the stale result files (relative to the root) removed
in step 4. That list is kept apart from `executed`: when the Gradle process
then fails to start (`infrastructure`), `executed` is false but those files
are already gone.

## Build and lint tasks

A task whose last name starts with `assemble` or `lint` (`:app:assembleDebug`,
`:app:lintDebug`) writes no JUnit results. For such a task `verify` removes
and reads no result file: steps 4 and 6 do not apply, so a stale or broken
`TEST-*.xml` neither counts nor is deleted, and no build output is touched.
The verdict comes from the exit code: 0 is `passed`, anything else `failed` as
`build-failure`. The revision, tracked-file, wrapper, timeout and
infrastructure checks are the same as for a test task. The record carries
`taskKind: "build"` and `executedTests` 0, and `artifactSha256` is the hash of
the names and contents of the APKs under `build/outputs/apk` and the lint
reports under `build/reports/lint*` present after the run. Gradle may report
the task up to date and write nothing new, so the outputs are not required to
be fresh, and a run with no output hashes empty input. A test record has no
`taskKind`, so test records keep their earlier form and seal.

## Gate

`gate(evidence, expected_revision, claim)` accepts only evidence whose seal is
intact, with verdict `passed`, the expected revision, exit code 0, at least one
executed test (none for a build record, below) and the same `trackedState`
before and after the run, each a
non empty lowercase hex digest (a number, list or empty value is "not
recorded"). These
rules live in `scripts/evidencecheck.py` as `acceptance_problems`; the review
bundle calls the same function, so the two never disagree. A claim, such as a worker saying all tests passed, is never an input to the
decision; when the evidence is not a pass, the claim is reported as
contradicting it. A claim that is given but is not a JSON object is rejected
with the reason `claim is not an object`.

A build record needs no executed test only when its sealed `taskKind` is
`build` and its own `command` runs an assemble or lint task through the
wrapper. The field is never trusted alone: a test record that claims
`taskKind` `build` is refused with `task kind does not match the command`,
and still with `no test was executed` when it has no executed test. A build
command without `taskKind` still needs an executed test.
`contracts.check_evidence` applies the same exception to an automatic check
whose evidence command is an assemble or lint task.

## Evidence seal

Every evidence record `verify` returns carries `evidenceSha256`: the SHA-256
of the record's canonical JSON (keys sorted, separators `,` and `:` with no
spaces, ASCII only, the `evidenceSha256` field itself left out).
`verifier.verify_signature(record)` (the same function as
`evidencecheck.verify_signature`) returns the problems with that seal: a
missing digest, a digest that does not match, or a record that is not
canonical JSON. `gate` and the review bundle reject a record with any of
these, so a record edited after the verifier wrote it, for example a
`failed` verdict changed to `passed`, is not accepted.

The digest shows integrity, not origin. Anyone who can write the record can
also recompute the digest; it is not a signature with a key.

## Status

Fixture tests only (`scripts/test_verifier.py`): a fake runner writes result
files, and one test runs a real child process for the exit code and timeout.
No Gradle build has been run. `aat verify` and `aat gate` ([cli.md](cli.md))
run them from a terminal; their tests in `scripts/test_aat_workflow.py` use a
stub `gradlew`.
