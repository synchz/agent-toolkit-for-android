# Independent verifier

`scripts/verifier.py` decides whether a Gradle check passed. It does not
read a worker's report. The verdict comes from three things it observes
itself: the exit code of a command it ran, the result files that run wrote,
and the revision it tested. It uses only the standard library, starts one
process without a shell, and takes the process runner and the revision lookup
as arguments so tests need no Gradle.

## Steps of `verify`

1. The task must match an allowed pattern. The defaults are unit test, lint,
   assemble and connected Android test tasks of any module. Anything else,
   including options and shell text, is `blocked` and nothing runs.
2. The head of the checkout must equal the expected revision, and the tree
   must be clean unless the caller allows a dirty tree. Otherwise `blocked`.
   If the head moves while the task runs, `blocked` as `revision-moved`.
3. Result files (`TEST-*.xml` under `build/test-results`) from an earlier run
   are removed first, so old files never count. A task that Gradle skips as
   up to date then fails as `no-results`. The search never follows symlinked
   directories, and a symlinked result file is removed itself and never counted.
4. The task is run through the wrapper in the project root, with an optional
   command prefix (for example a resource guard).
5. The result files are read. Files with a DOCTYPE or entity, or that do not
   parse, make the run `failed` as `malformed-results`.

## Verdicts and classes

| Verdict | Classes |
|---|---|
| `passed` | none: exit code 0, no failure, at least one executed test |
| `failed` | `test-failure`, `build-failure`, `timeout`, `no-results`, `no-tests`, `malformed-results` |
| `skipped` | `all-skipped`: every test was skipped |
| `blocked` | `task-not-allowed`, `stale-revision`, `revision-moved`, `dirty-tree` |
| `unavailable` | `no-wrapper`, `revision-unknown`, `infrastructure` |

Only `passed` satisfies a required automatic gate. The evidence record has these
fields: criterion, command, environment, times, exit code, executed tests,
artifact hash (over the counted result files), tested revision and verdict.

## Gate

`gate(evidence, expected_revision, claim)` accepts only evidence with verdict
`passed`, the expected revision, exit code 0 and at least one executed test.
A claim, such as a worker saying all tests passed, is never an input to the
decision; when the evidence is not a pass, the claim is reported as
contradicting it.

## Status

Fixture tests only (`scripts/test_verifier.py`): a fake runner writes result
files, and one test runs a real child process for the exit code and timeout.
No Gradle build has been run. `aat verify` (see [cli.md](cli.md)) reaches the verifier; `scripts/test_aat_wiring.py` runs it against a real git repository whose wrapper is a small shell script, so it shows the command line, the verifier, a real process and real result files work together, but not an Android build.
