# Device runner

`scripts/devicerunner.py` runs one story through refinement, the worker and
the verifier on a git checkout of an Android project. It needs Python 3.11 or
newer and only the standard library. It uses no model and no network: the
worker step is scripted.

```
python scripts/devicerunner.py --checkout PATH --config FILE --story FILE --out DIR \
    [--patch FILE] [--base SHA] [--format text|json]
```

1. The story is checked with `refine`. A story that needs input stops here
   with exit 1 and its grouped question. The story's task (the one named by
   `taskId`, or its only task) gives the `allowedPaths`.
2. The patch is `--patch FILE`, or is built from the `edits` of the config
   (each edit writes a whole file). The same patch is proposed on every
   attempt.
3. The worker applies it in its own worktree of the checkout at `--base`
   (default `HEAD`), with the default protected paths of
   [worker.md](worker.md), and commits it. The checkout itself is not changed.
4. The verifier runs each configured check, a Gradle task, on that commit. Its
   evidence is sealed (see [verifier.md](verifier.md)).
5. Each record goes through `verifier.gate`. The run is `accepted` only when
   the worker verified the task and every criterion of the task has accepted
   evidence.

`--out DIR` receives `report.json`, `evidence.json` (the sealed records) and
`patch.diff`. Exit 0 when accepted, 1 when the story needs input, the task
failed or the gate rejected evidence, 2 for a usage or input error, 3 for an
internal error, printed as `devicerunner: internal error (<class>)`.

The config is JSON with `version` 1, `checks` (each a `criterionId` and a
Gradle `task`), and optionally `taskId`, `edits` (`path` and `content`),
`protectedPaths`, `resultGlob` (which must stay inside a `build` directory,
as described in [verifier.md](verifier.md#steps-of-verify)), `allowedTasks` (patterns that replace the
verifier defaults), `timeoutSeconds` and `maxRepairs`. Every criterion of the
task needs a check.

## Workflow

`.github/workflows/device-runner.yml` runs the runner on an emulator. It
starts on `workflow_dispatch`, and on pull requests to `beta` only when the
runner, its tests, the workflow or the files under `.github/device-runner/`
change. It runs on `ubuntu-latest` with `contents: read` and no secret:

- checks out this repository, and `synchz/focus-garden-android` into
  `focus-garden/`;
- enables KVM with a udev rule, sets up JDK 17 and Python 3.13;
- starts an API 34 `google_apis` x86_64 emulator with the `pixel_6` profile
  through `reactivecircus/android-emulator-runner` v2.38.0, and runs the
  runner with `.github/device-runner/focus-garden.json` and
  `.github/device-runner/probe-story.md`. The check is
  `:app:connectedDebugAndroidTest`; the edit adds `device-runner/PROBE.md`;
- uploads `runner-evidence/` as the `device-runner-evidence` artifact.

Every action is pinned to a full commit SHA. The workflow is separate from
`ci.yml` and is not a required check.

## Status

Fixture tests (`scripts/test_devicerunner.py`): a temporary git repository
shaped like an Android project, with Gradle replaced by a function or a stub
`gradlew` that writes a result file.

The workflow has run on an Android emulator on GitHub Actions: on the PR #42
head `b7d1efc` and on `beta` at `29e850e`. Both runs were accepted, with 36
connected tests executed and exit code 0 on the Focus Garden consumer app;
see
[verification/device-runner-emulator.md](verification/device-runner-emulator.md).
No physical-device run has been done.
