# Android readiness report

Status: **not ready for release.** This report says what exists, what was
checked, and what could not be checked. It follows the three evidence levels in
[../status.md](../status.md): structurally valid, exercised in Claude, verified
in Android. Nothing here reports a higher level than the evidence supports.

## What was checked

| Check | Result |
|---|---|
| Structural validator on this revision | Run before each change; see the pull request that carries this file for the exact commit, command and exit code |
| Import boundary test (`scripts/test_boundaries.py`) | Added with this report; covers the scripts present in the tree |
| Test suite for the scripts present in the tree | Run per change. The whole suite takes several minutes and is run by CI |

## Not available, so not checked

These are required for a release and have not been run in full. None of
them can be satisfied by a simulated or fixture run. Where an emulator run
now gives partial evidence, the row says so.

| Check | Why it is not available |
|---|---|
| Build and tests of a real Android consumer app | Emulator only: the device runner built the Focus Garden consumer app and ran its connected tests on GitHub Actions, see [device-runner-emulator.md](device-runner-emulator.md). No build of an app generated with the toolkit's skills or agents is recorded, and nothing ran on a physical device |
| Device and emulator evidence | Emulator evidence exists: the device runner passed on an API 34 emulator on GitHub Actions, see [device-runner-emulator.md](device-runner-emulator.md). Physical-device evidence is still missing, so mandatory hardware rows would be blocked by the device matrix gate |
| Visual comparison on approved screens | Nothing was rendered; tolerances are uncalibrated |
| Background, sync and migration behaviour in an app | Scenarios run against a model only |
| Verifier invoked by the Gradle path of a real app | Run on an emulator only: through the device runner, the verifier ran `./gradlew :app:connectedDebugAndroidTest` on a checkout of the Focus Garden consumer app, 36 tests, exit code 0, verdict `passed`; see [device-runner-emulator.md](device-runner-emulator.md). The worker edit was scripted, not generated, and no physical device was used |
| Live Claude Code session for each new asset | Not run; live runs are behind an explicit flag and are off by default |
| Clean installation and upgrade in a consumer | Only the earlier skeleton install is recorded in [epic-1-release-candidate.md](epic-1-release-candidate.md) |
| Measured evaluation (completion rate, cost, autonomy level) | No held-out tasks have been run, so no class has earned autonomy |
| Full suite on the integrated revision | Run by CI per pull request; an integrated run after all changes merge is still needed |

## Scope notes

- Work sources, review providers and release stores are optional and were tested
  only with mock servers or fake providers.
- The command line has entries for the validator, doctor and inspector. Most of
  the newer modules are libraries without a command line entry yet.

## Future extraction checklist

Do not extract on green tests. After Android completion a separate project can:

1. Pick only units that the boundary test shows import nothing outside their
   layer (see [../architecture/module-boundaries.md](../architecture/module-boundaries.md)).
2. Move a unit with its tests and keep the old import path through a wrapper.
3. Rerun the same Android acceptance suite against the wrappers.
4. Retire a wrapper only after that run passes.
