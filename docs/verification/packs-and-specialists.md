# Verification: optional packs and the core Android specialists

Increment 5, phase A (issue #50): the remaining core Android specialist
agents and skills, the optional packs, the T09 performance comparison,
the W08, W09, W10 and W14 planners and the P1 and P2 orchestration patterns.

The toolkit is now Android only. When this record was made it held three
further packs for other platforms; they were removed afterwards, and the one
remaining pack is `pack-specialist-devices` (1 agent, 4 skills). The runs
below enabled all the packs that existed then. Rows about the removed packs
are summarized without their asset names; nothing about them applies to the
current toolkit.

Date: 20 December 2026. Working tree on base commit `d5b0f0a`, with the
changes of this increment uncommitted. Linux, Python 3.11.18, git 2.47.3,
Claude Code 2.1.332.

## Evidence levels reached

| Asset | Structurally valid | Exercised in Claude | Verified in Android |
|---|---|---|---|
| 12 new core agents and 33 new core skills in `.claude/` | Yes: validator exit 0 | Partly: one core skill (`gradle-troubleshooting`) loaded through the plugin in one session, below. The other 44 were not invoked | No |
| 1 agent and 4 skills of `pack-specialist-devices` in `packs/` | Yes: validator exit 0, including AAT-STRUCT-120 to AAT-STRUCT-125 | Partly: after `aat packs enable`, all 5 were listed as project assets in one session and the `device-form-factor-reviewer` agent was invoked. The 4 skills were not invoked | No |
| `aat packs`, `perf-record`, `perf-compare`, `workflow-plan`, `pattern` | Fixture tests, below | Not applicable: no model is used | No |

"Exercised" here means a session loaded the asset and quoted text that
exists only in that asset's file. It does not mean the guidance produced a
correct Android change; no Android build, test or device ran.

## Live session: what was run

A temporary consumer outside the repository held `settings.gradle.kts`,
`app/build.gradle.kts`, `app/src/main/AndroidManifest.xml` and one git
commit. The toolkit was loaded with `--plugin-dir <toolkit>`. Each session
used `--model haiku`, `--max-budget-usd 0.30`, `--permission-mode dontAsk`
and only the tools named. Total reported cost: about 0.024 USD.

### Plugin and pack setup (no model)

| Command | Exit | Observed |
|---|---|---|
| `claude plugin validate . --strict` (toolkit root) | 0 | `Validation passed`; provides 41 skills, 10 commands and 16 agents, all `agent-toolkit-for-android:` assets under `.claude/` and `commands/`. No pack asset is listed. One known `ICON_MISSING` warning |
| `aat packs enable <pack> --root <consumer>` for `pack-specialist-devices` and the three packs removed since | 0 each | For `pack-specialist-devices`, 5 `create` lines: 1 agent to `.claude/agents/`, 4 skills to `.claude/skills/<name>/SKILL.md` |
| `aat packs status --root <consumer>` | 0 | Every enabled pack `enabled`, every file `ok` |
| `aat workflow-plan W14 --root <consumer>` | 0 | `ok yes`, each enabled pack `passes 7 variable(s), withholds none` (no credential variable was set in that shell) |

### Sessions

| # | Started (UTC) | Tools allowed | Request | Exit | Observed |
|---|---|---|---|---|---|
| 1 | 04:43:23 | Read, Glob, Grep | List skills and subagent types without a plugin prefix, and count the plugin ones | 0 | Project skills listed included the 4 `pack-specialist-devices` skills (`glance-canonical-layouts`, `leanback-to-compose-tv-migration`, `projected-hardware`, `wear-compose-m3`), and project agents included `device-form-factor-reviewer`, beside the assets of the removed packs and built-in skills and agent types of the session. `pluginAgentCount` 16, which matches the plugin. `pluginSkillCount` 66, which does not match the 41 skills and 10 commands the plugin provides; it is the model's count and is not relied on. Cost 0.0060 USD |
| 2 | 04:43:45 | Skill, Read, Glob, Grep | Load a skill of one of the removed packs and quote two lines of it | 0 | The skill was loaded and both lines quoted. The skill is no longer part of the toolkit. Cost 0.0050 USD |
| 3 | 04:43:58 | Skill, Read, Glob, Grep | Load `agent-toolkit-for-android:gradle-troubleshooting`; quote its `Covers:` line and its W08 command | 0 | Tool call `Skill {"skill": "agent-toolkit-for-android:gradle-troubleshooting"}`. Answer `Covers: gradle-troubleshooting, gradle-run, android-cli, kotlin-tooling-native-build-performance.` and `aat workflow-plan W08 --root . --log build-log.txt`, equal to lines 18 to 19 and 27 of the skill. Cost 0.0052 USD |
| 4 | 04:44:12 | Agent, Read, Glob, Grep | Start the `device-form-factor-reviewer` agent and return its `Covers:` line | 0 | Tool call `Agent` with `subagent_type` `device-form-factor-reviewer`. The agent's reply, relayed as the final result: `Covers: device-form-factor-reviewer (review Wear OS, TV, Auto, XR, widget and large-screen form factor support).`, equal to lines 21 to 22 of the agent file. Cost 0.0073 USD |

After the sessions, `git status --porcelain` in the consumer showed only
`.aat/` and `.claude/`, the files `aat packs enable` wrote: the sessions
changed nothing. Then `aat packs disable <pack>` for every enabled pack exited
0 each, left no file under `.claude/`, and `aat packs status` reported every
pack `disabled`.

## Final run

Run on 20 December 2026 with Python 3.11.18 on the staged tree
`5ca7f4c7d2cf86de8ca4edaf4e5759552fa60418` (`git write-tree`, base commit
`d5b0f0a`). That tree differs from the final change only by this section of
this record.

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest scripts.test_packs scripts.test_orchestration_patterns scripts.test_perfcompare scripts.test_specialist_workflows scripts.test_inventory scripts.test_registry scripts.test_validate_toolkit scripts.test_aat scripts.test_boundaries scripts.test_orchestrator scripts.test_discovery_commands scripts.test_schemas scripts.test_installation_docs scripts.test_live_smoke scripts.test_runtime` | 0 | 990 tests, OK |
| `ruff check --no-cache .` (Ruff 0.17.6) | 0 | All checks passed |
| `python3 scripts/validate_toolkit.py` | 0 | 0 errors, 0 warnings, file set: git |
| `python3 scripts/aat.py boundaries --root .` | 0 | Boundaries respected, 46 scripts checked |
| `python3 scripts/aat.py discovery-benchmark` | 0 | 58 prompts at the time (54 since the removed packs' prompts were dropped), top-1 1.0000, top-3 1.0000, threshold 0.90 passed |
| `python3 scripts/aat.py packs validate --root <empty directory>` | 0 | `packs valid` |

## Not run

- No Android build, Gradle task, emulator or device. No consumer project was
  generated with any of these assets, so nothing is verified in Android.
- No live run of `aat orchestrate` with `"modelRouting": "adaptive"`; the
  routing is covered by stub tests only.
- The orchestration pattern engines run with scripted specialists only; no
  pattern was driven by live sessions.
- No Wear OS, TV, Auto or XR build for `pack-specialist-devices`.
- 44 core assets and the 4 `pack-specialist-devices` skills were not invoked
  in a session.
- The other test modules of the full suite (discovery, runs, verifier,
  worker, scheduler and the rest) and CI were not run for this record.

## Addendum, 24 December 2026: automated coverage of the pack and T09

This addendum adds automated fixture tests only. It does not change the
evidence levels above: no emulator, device or Android build ran, and no new
live session was started.

`scripts/test_perfcompare.py`, `ConsumerAppEndToEndCase`, uses a temporary
consumer project with `:app` and `:macrobenchmark` modules and a
`benchmarkData.json` shaped like a Macrobenchmark result (cold startup
`timeToInitialDisplayMs` and sampled `frameDurationCpuMs`). The samples are
fixtures; nothing is measured. It covers:

- `aat perf-record` from Macrobenchmark and from plain JSON input, with the
  device, ABI, build variant, revision, Python and timestamp recorded, the
  two inputs giving the same measurement set, and the revision read from the
  consumer's git checkout when `--git-sha` is not given.
- `aat perf-compare` and `perfcompare.compare()`: an improved candidate
  passes (exit 0); a regressed one fails (exit 1) with the failure threshold
  named in each metric's reasons, and a per-metric threshold file changes
  the result; a moderate regression warns (exit 0) and `--fail-on-warn`
  turns it into exit 1; a device and ABI mismatch warns, and
  `--strict-environment` or `strictEnvironment` in a thresholds file fails;
  `compareFields` limits which fields count; a missing metric and a shared
  revision are reported; noisy samples (coefficient of variation above
  `maxCvPct`) and too few samples (below `minSamples`) make the metric
  `insufficient`, which warns (exit 0) and exits 1 with `--fail-on-warn`
  from the JSON and the text output, while a noisy regression past the
  failure threshold still fails; repeated runs give the same result.

`scripts/test_packs.py` adds four cases for `pack-specialist-devices`, and
`TreeDigestCase` for the fingerprint they use to detect changes:

- `SpecialistDevicesAssetsCase`: the manifest lists the 4 skills
  (`wear-compose-m3`, `glance-canonical-layouts`,
  `leanback-to-compose-tv-migration`, `projected-hardware`) and the
  `device-form-factor-reviewer` agent with their capability IDs and the W09,
  W10 and W14 workflows; each file has a matching name, read-only tools, the
  enable command and the W14 check; catalog entries point into the pack.
- `SpecialistDevicesLifecycleCase`: in a temporary consumer project, enable
  with `--dry-run` writes nothing; enable copies all 5 assets byte for byte
  and leaves the project's own files alone; status reports a missing and an
  edited file; enable, with or without `--dry-run`, refuses (exit 2) while
  an edited pack file exists, keeps the edit, does not restore the missing
  file and leaves the recorded pack state unchanged; once the edited file is
  removed, enable restores both files; disable with `--dry-run` keeps every
  file; disable removes only the pack's files and the skill directories it
  empties, leaving an empty `.claude/skills` behind; enable, disable and
  enable again works; `--state-dir` keeps the state outside the project; a
  project asset with the same name blocks enable and nothing is written.
  After every test, the toolkit's `.claude/`, `packs/` and `.claude-plugin/`
  are checked unchanged (file contents, symbolic link targets and empty
  directories), and no pack asset appears in the core directories or the
  plugin manifest.
- `SpecialistDevicesDiscoveryCase`: each asset resolves by canonical name,
  every capability ID, plugin prefix and leading slash, with SK-186 and
  SK-071 resolving by consolidation into SK-185 and SK-072; `wear-widgets`
  and `glance-appwidget-updates-and-memory` route to the asset that took them
  over; one problem statement per asset ranks it first; the invocation names
  `aat packs enable` first; `aat find --pack` and `aat show` load the pack
  asset.
- `SpecialistDevicesWorkflowCase`: `aat workflow-plan W14` with no pack
  enabled, with the pack enabled (pack variables passed, signing and Play
  credentials withheld, no value printed) and with a pack cache directory
  that is a link (fails); W09 stages a library migration of a `:tv` module
  with a checkpoint and a rollback; W10 compares Wear startup sets, fails a
  regression with Baseline Profile remediation and passes an improvement.

Run on 24 December 2026 with Python 3.13.5 on the working tree of this change
(base commit `2a31d93`), before this table was filled in.

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest scripts.test_perfcompare` | 0 | 37 tests, OK |
| `python3 -m unittest scripts.test_packs` | 0 | 85 tests, OK |
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | 2448 tests, OK |
| `python3 scripts/validate_toolkit.py` and `--format json` | 0 each | 0 errors, 0 warnings, file set: git |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed; permission manifest and SBOM unchanged |
| `ruff check --no-cache .` (Ruff 0.17.6) | 0 | All checks passed |

Still requiring target devices, and not run:

- Wear OS, Android TV, Android Auto and Android XR builds and UI tests for
  the pack's assets, on an emulator or on hardware.
- A Macrobenchmark run on a device or emulator feeding `aat perf-record`;
  the T09 tests use fixture samples only.
- Invocation of the 4 pack skills in a live session.

### Revision after review, 24 December 2026

The earlier text said a second `aat packs enable` repairs edited files. It
does not: enable refuses (exit 2) while a pack file differs from both the
pack and the recorded copy, and changes nothing. The lifecycle tests now
cover the refusal and, separately, the restoration once the edited file is
gone. The change-detection fingerprint now records symbolic link targets and
empty directories, which showed that disable leaves an empty
`.claude/skills` in a project that had none; the tests record that
behaviour, which is unchanged. Every capability ID of the pack, SK-186 and
SK-071 included, is resolved. `aat perf-compare` is covered for noisy and
too few samples with `--fail-on-warn`. Issue #50 (R06.6) stays partially
verified: these are fixture tests and nothing ran on a device.

Run with Python 3.13.5 on the staged tree
`027c7f5cd580f7de9dfbbcebf98242dc06787b25` (`git write-tree`, base commit
`2e2e965`). That tree differs from the committed change only by this
section of this record.

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest scripts.test_perfcompare` | 0 | 39 tests, OK |
| `python3 -m unittest scripts.test_packs` | 0 | 90 tests, OK |
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | 2455 tests, OK |
| `python3 scripts/validate_toolkit.py` and `--format json` | 0 each | 0 errors, 0 warnings, file set: git |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed; permission manifest and SBOM unchanged |
| `ruff check --no-cache .` (Ruff 0.17.6) | 0 | All checks passed |
