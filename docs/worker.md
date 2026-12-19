# Isolated worker

`scripts/worker.py` runs one task in its own checkout and returns a patch with
evidence. It uses only the standard library and local git commands, and
pushes nothing. The model and the check are passed in as functions, so
neither is imported:

- `proposer(task, feedback)` returns a unified diff. `feedback` is `None` on
  the first attempt, then the reason and failure class of the last attempt.
- `verify(worktree, head)` returns a verdict, a failure class and evidence for
  that commit, in the shape produced by the independent verifier.

## One attempt

1. A detached git worktree is added at the base revision. The caller's
   checkout, branch and local edits are never touched, and the worktree is
   removed at the end.
2. The patch is applied there. It is refused when it does not apply, is empty
   or over 1 MiB, changes more than 200 files, or changes a path outside the
   task's `allowedPaths`, inside its `protectedPaths` (the acceptance tests an
   implementation worker may not weaken), a symbolic link or a submodule. One
   bad file rejects the whole patch.

   Some paths are always protected, whether or not the task names
   `protectedPaths`: `gradlew`, `gradlew.bat`, `*.gradle*` (a file name in any
   directory, such as `app/build.gradle.kts`), `gradle/`,
   `gradle.properties` in any directory (such as `app/gradle.properties`),
   `libs.versions.toml` in any directory, `buildSrc/`, `build-logic/` and
   `.github/`. A pattern ending in `/` is a directory at the repository root,
   so `buildSrc/` and `build-logic/` cover those included builds at the root
   only. The task's own
   `protectedPaths` are added to these defaults and can never remove one.
3. The result is committed and `verify` is asked about that commit. Evidence
   for another revision is refused.
4. After a rejection or a failed check the worktree is reset and the proposer
   is called again with the feedback, up to `max_repairs` more times (default
   2). Two attempts with the same failure fingerprint stop the task early.

## Git isolation

Every git command the worker starts goes through `scripts/gitenv.py`. It
removes every inherited `GIT_*` variable (such as `GIT_DIR`, `GIT_WORK_TREE`
and `GIT_INDEX_FILE`), sets `GIT_CONFIG_NOSYSTEM=1` and points
`GIT_CONFIG_GLOBAL` at the null device, and passes `-c core.hooksPath=<null
device>` with fsmonitor, signing and automatic maintenance turned off. So no
hook of the target repository and no system or global configuration runs. Only
the commit gets an identity, always the fixed `worker` one. The repository's
own `.git/config` is still read; a filter or diff driver configured there is
not blocked, and diffs are taken with `--no-ext-diff`. The verifier and the
review bundle use the same module for their git commands.

## Outcome

`status` is `verified` or `failed`. The outcome lists every attempt with its
status, reason, fingerprint, and for checked attempts the head, verdict and
failure class. A verified outcome also holds the `patch` (it applies to the
base revision with `git apply`), the `head` and the `evidence`. An error from
the proposer is reported by class name only.

## Status

Fixture tests only (`scripts/test_worker.py`): a real temporary git
repository, a fake proposer and a fake verifier. No model and no Gradle build
ran. `aat work` ([cli.md](cli.md)) runs the worker with a patch file and the
verifier; its tests in `scripts/test_aat_workflow.py` use a stub `gradlew`.
