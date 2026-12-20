# Device runner on an Android emulator

This records two runs of `.github/workflows/device-runner.yml`, which runs
`scripts/devicerunner.py` on a checkout of the consumer app
`synchz/focus-garden-android` with a connected Android test. Both runs
passed. The main record is the run on `beta` after PR #42 was merged; the
run on the PR #42 head before the merge is listed under "Earlier run at
b7d1efc".

**This is an Android emulator on a GitHub Actions runner, not a physical
device.** No model is used: the worker step is the fixed, scripted edit in
`.github/device-runner/focus-garden.json`, which adds the file
`device-runner/PROBE.md` to the consumer checkout. The skills and agents of
this toolkit were not involved.

## Run on beta at 29e850e

| Item | Value |
|---|---|
| Toolkit revision | `beta` at `29e850e687472a6c75b597d5092a6ce8e2aa0a1c` (`29e850e`), the merge of PR #42 |
| Trigger | `workflow_dispatch` |
| Run | https://github.com/synchz/agent-toolkit-for-android/actions/runs/50514524579 |
| Job | `device runner (API 34)`, conclusion success |
| Date and times | 19 December 2026, 17:01:19Z to 17:06:45Z (22:31 to 22:36 IST) |
| Consumer repository | `synchz/focus-garden-android` at `fb59e9e5d0525649a818fa169248990f8c302dc9` (`fb59e9e`) |
| Runner | `ubuntu-latest` (the log prints image `ubuntu-26.04`, version 20261214.36.1) |
| Acceleration | KVM, enabled by the udev rule in the workflow |
| Emulator | API 34, `google_apis`, `x86_64`, `pixel_6` profile, Android emulator 37.3.10 |
| Emulator action | `reactivecircus/android-emulator-runner` v2.38.0, pinned to `a421e43855164a8197daf9d8d40fe71c6996bb0d` |
| JDK | 17 (Temurin 17.0.21+2) |
| Python | 3.13 (3.13.18) |

### Command

The workflow step runs, inside the emulator action:

```
python scripts/devicerunner.py --checkout focus-garden \
    --config .github/device-runner/focus-garden.json \
    --story .github/device-runner/probe-story.md --out runner-evidence
```

The config has one check, criterion `C1`, run by the verifier through the
consumer's Gradle wrapper:

```
./gradlew :app:connectedDebugAndroidTest
```

The job log printed:

```text
status accepted
task T1
head 9d4045b235e7685a7646e3b63cf0e2c6b7985eef
worker verified
gate C1 accepted
```

### Result

The values below are read from `report.json` and `evidence.json` in the
uploaded artifact.

| Field | Value |
|---|---|
| Report `status` | `accepted` |
| Task | `T1`, `allowedPaths` `device-runner/` |
| `base` | `fb59e9e5d0525649a818fa169248990f8c302dc9` |
| Worker commit (`head`, evidence `revision`) | `9d4045b235e7685a7646e3b63cf0e2c6b7985eef` |
| Worker `status` | `verified`, one attempt, verdict `passed` |
| Evidence `command` | `./gradlew :app:connectedDebugAndroidTest` |
| Evidence `environment` | platform `Linux-x86_64`, toolchain `gradle-wrapper` |
| Check times | 17:02:50Z to 17:06:39Z |
| `executedTests` | 36 |
| `exitCode` | 0 |
| `verdict` | `passed` |
| `skippedTrackedResults` | empty |
| `trackedState` before and after | identical: `7f026b36cd0cf00e10e51140c336ff05fb5a472978d80c077c7c82abc6f584f1` |
| Gate `C1` | accepted, `reasons` empty |
| `unprovenCriteria` | empty |
| `patch.diff` | adds `device-runner/PROBE.md`, one line; no app code |

### Evidence digests

| Item | SHA-256 |
|---|---|
| Artifact `device-runner-evidence`, artifact id 17320317442 (zip digest reported by the upload) | `b957649ecf280e792ecf146a86f69a719439d54e8550a1902879a6a6c1f728a7` |
| `report.json` | `6d1485c7a24f99dda2c53d5368fd3c066dfb83b5cb97516e5ee815def7146b42` |
| `evidence.json` | `06b3dc7d05860e4b71f10d15461724d429b1927a12c6bde1354a50761719f83c` |
| `patch.diff` | `07747c0daa1d65effdbef9be163c3539a8330184d83a5843b03b354d893b186f` |
| Evidence seal `evidenceSha256` | `8fc606c1cc6cc619a645a6f18810958c7edb0c16aa715c89cadc8b09aca00bc6` |
| `artifactSha256` (counted result files) | `06dda7047a3bef5d4cd61eb506339f8fb07026ad40cd553e93be1ac0a416ea95` |

The evidence seal was recomputed from `evidence.json` as described in
[../verifier.md](../verifier.md#evidence-seal) and matches.

## Earlier run at b7d1efc

The same workflow ran on the PR #42 `pull_request` event, on the head
`b7d1efca73adef75b53957b70d2d6983c00779c1` (`b7d1efc`) before the merge:
https://github.com/synchz/agent-toolkit-for-android/actions/runs/50512682772.
It used the same consumer base `fb59e9e` and had the same outcome: report
`status` `accepted`, worker `verified`, gate `C1` accepted with no reasons,
`unprovenCriteria` empty, 36 executed tests, exit code 0, verdict `passed`,
and the same `patch.diff`.

| Field | Value |
|---|---|
| Check times | 19 December 2026, 16:45:04Z to 16:51:39Z |
| Worker commit | `a34ff3ad2b22eee7ea63f4a6147f16f2afa79bb4` |
| `trackedState` before and after | identical: `2685ae2fea7f16bcad873a31d9c1023267b7f45d955f3c54abde0a44980e3b51` |
| `evidenceSha256` | `88fe681241b04e11ed78ff4a041caa1a4f4381ff95951a935fc40d22cacbf881` (seal recomputed, matches) |
| `artifactSha256` | `a42ad83545737c1d4c26d8038fb1df4abae4c8a81f539523114fe468d333479e` |
| `report.json` | `58e64093038044b11b55fae0ca3a2b1cf735c5375efb8911868c7a8289246e2e` |
| `evidence.json` | `9e740b5c11de2497354f2ef55c09d1d23da0348002f7200c44f3b95389075162` |
| `patch.diff` | `07747c0daa1d65effdbef9be163c3539a8330184d83a5843b03b354d893b186f` |

The worker commit differs between the two runs although the base and the
patch are the same; no other field of the report differs apart from times,
digests and the worker fingerprint.

## Raw evidence

[../repository-boundaries.md](../repository-boundaries.md) keeps consumer
app evidence outside this repository. Only the summary values and digests
above are recorded here. The artifacts were uploaded with a retention of 14
days.

## What this does not show

- Behaviour on a physical device. Both runs used an emulator.
- That the skills or agents of this toolkit generate working Android code.
  The worker edit is fixed and scripted, and no model ran.
- The mandatory hardware rows of the device matrix
  ([../device-matrix.md](../device-matrix.md)); an emulator does not
  satisfy them.
- The real-device test in
  [real-device-release-test.md](real-device-release-test.md), which
  [CONTRIBUTING.md](../../CONTRIBUTING.md) merge rule 5 requires before
  `develop` merges into `main`. That test has not been run.
- Other consumer apps, API levels, system images or runner images.
