# Validation campaign, December 2026

A maintainer validation campaign ran the toolkit against Android consumer
projects on 20 and 21 December 2026. This page is the public summary. The
raw logs, transcripts and per-entry evidence files stay in the maintainer's
private archive outside this repository, as
[repository-boundaries.md](../repository-boundaries.md) requires; this page
holds counts and results only.

| Item | Value |
|---|---|
| Toolkit revisions under test | `beta` at `cc4406a`, `36ebbc9`, `899ae1d`, `dbb5c6f` and `26e9de3`; ledger reconciled against `beta` at `819bfb0` |
| Plugin version at those revisions | `0.1.0-alpha.1` (the release candidate is now `0.2.0-rc.1`) |
| Claude Code | 2.1.332, Linux, `--plugin-dir` sessions |
| Consumer targets | Focus Garden (`synchz/focus-garden-android`, existing app, `beta` at `4270638`); Field Notes (a new app generated in the campaign); five isolated companion lab projects (Android integration, engineering recovery, legacy modernization, on-device AI, specialist devices) |

## Surfaces covered

The campaign ledger holds 268 public surfaces:

| Surface | Count | Notes |
|---|---:|---|
| Canonical agents and skills | 64 | 17 agents (16 core, 1 in the pack) and 47 skills (43 core, 4 in the pack) |
| Compatibility aliases | 151 | 28 agent IDs and 123 skill IDs consolidated into a canonical asset; exercised through that asset only |
| Commands | 18 | 11 plugin commands and 7 `aat vibe` subcommands |
| Orchestration patterns | 20 | 8 pattern engines in `scripts/orchestration_patterns.py` and 12 behaviours of the orchestrator and its runtime |
| Harness components | 12 | Execution, context, development, testing, visual verification, security and permissions, evaluation, recovery, observability, compatibility, budget and release readiness |
| Reference documents | 3 | REF-001 to REF-003 |

The first two rows and the last are the 218 entries of
`catalog/capability-inventory.v1.json`.

## Results by evidence kind

| Evidence kind | Entries | What ran |
|---|---:|---|
| Live Claude Code session, read-only | 113 | `aat find` and `aat show` discovery, then a read-only Claude Code session that invoked the installed canonical asset on Focus Garden; the project was left clean. Focus Garden's own `:core:domain:test` ran through `aat verify` and `aat gate` (78 tests) as the project baseline |
| Consumer project build and JVM tests | 153 | A Claude Code implementation session built Field Notes or a companion lab with toolkit agents and skills, then `aat verify` and `aat gate` ran Gradle build, lint and JVM or Robolectric test tasks on it, for example `./gradlew :app:assembleDebug` with exit code 0 on Field Notes. For commands, patterns and harness components: the `aat` command, pattern engine or harness ran on the target |
| Discovery only | 2 | Reference documents REF-001 and REF-002; REF-003 has a functional check. None was followed in a Claude Code session |

In the inventory, the 215 agent and skill entries are recorded as
`exercised_in_claude: true`, and the three reference documents as false.

## Emulator and device evidence

- **Focus Garden, project level.** Its emulator gate on GitHub Actions
  passed on API 26, 34 and 36 for the tree merged as `4270638`. The earlier
  device runner runs are in [device-runner-emulator.md](device-runner-emulator.md).
  These runs are not tied to any one capability.
- **Companion labs.** No emulator run was recorded.
- **Physical device.** The owner reported an install-and-run smoke check of
  the Focus Garden debug APK built at `4270638` on their own phone. Device
  model, Android version and per-scenario results were not recorded, so this
  is not the release test in
  [real-device-release-test.md](real-device-release-test.md), which is still
  not run.

For that reason no inventory entry has `verified_on_target: true`: the
per-entry emulator and device level is pending for all 268 surfaces.

## Not run or still open

- Every session used Claude Code's bypass-permissions mode. A run in the
  default permission mode, which would show the least-privilege boundary
  holding, is pending for 228 entries.
- Emulator runs tied to a capability: pending for 114 entries.
- Detailed physical-device scenarios (pause and resume, background, process
  death, reboot, rotation, TalkBack, font scaling, performance): pending.
- Specialist hardware behaviour (Wear OS, Glance widgets, Android TV, Android
  Auto, Android XR, foldables): pending for 9 entries. Built and unit tested
  in a companion lab only; Experimental.
- On-device model inference (ML Kit GenAI with AICore and Gemini Nano,
  LiteRT, LiteRT-LM): pending for 6 entries. Built and unit tested in a
  companion lab only; no model was run on a device; Experimental.
- Reference documents: not followed in a Claude Code session.
- Consolidated aliases were exercised through their canonical asset only,
  not as separate assets.
