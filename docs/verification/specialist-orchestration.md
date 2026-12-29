# Specialist orchestration validation campaign (ORCH-06)

Date: 29 December 2026 (UTC).

This record is for issue
[#135](https://github.com/synchz/agent-toolkit-for-android/issues/135). It
keeps three evidence levels apart, as [status.md](../status.md) does:

- **Structurally valid**: every one of the 47 canonical skills and 17
  canonical agents, by unit tests on the real asset files.
- **Exercised in Claude**: 46 of the 47 skills and 17 of the 17 agents in
  real Claude Code sessions. Two kinds of session are kept apart. In
  *native* sessions, Claude Code loaded the toolkit as a plugin or as a
  project-local pack and ran the agent as a subagent. In *headless*
  sessions, `aat orchestrate --runtime claude --live` started `claude -p`
  and passed the specialist and skill text in the prompt. A headless
  session never invokes a native subagent.
- **Verified in Android**: **not reached**. The Focus Garden app built and
  passed its JVM unit tests with Gradle. The API 34 emulator did not boot on
  this host, so no instrumented or emulator check ran. Nothing here
  establishes Wear OS, TV, Auto, XR, foldable or physical-device behaviour.

## Setup

| Item | Value |
|---|---|
| Toolkit | Branch `test/orch-06-specialist-integration` at `ef26108f8c0442c426b30f8c18057341f8019b1d`, working tree with the uncommitted ORCH-06 tests and the three plan fixtures under `scripts/fixtures/contracts/`. Only test modules and fixtures differed from the commit |
| Code fingerprints at run time (SHA-256, first 16 hex digits) | `scripts/runtime.py` `911c998e810ce9d9`, `scripts/orchestrator.py` `2a0c2ea5b23de782`, `scripts/registry.py` `8d53396da17c2f85`, `scripts/aat.py` `fec2ffff625a44ef`, `scripts/verifier.py` `01b414f53501c7bf`, `scripts/worker.py` `3c7e335a92067c9b`, `scripts/checkpoint.py` `23990c1041ef999f`, `plan-specialist-benchmark.json` `23add7fbea7225a0`. All 14 recorded fingerprints, including the four agents and two skills of the benchmark, still match the committed tree |
| Claude Code | 2.1.332, signed in. Native sessions: model `claude-opus-5-5`. Headless sessions: the runtime default model alias `sonnet` |
| Python, git, JDK | Python 3.13.5, git 2.47.3, Temurin JDK 17.0.21, Linux, no `/dev/kvm` |
| Android project | Focus Garden, the demonstration app, at `8a7fd68610f3cdbe402cb9266c40b695afda5b45` (`beta`): modules `:app`, `:feature:focus`, `:feature:garden`, `:feature:history`, `:core:domain`, `:core:data`; AGP 8.11.1, Gradle 8.13, Kotlin 2.2.21 |
| Benchmark base | A scratch copy of Focus Garden with one added commit, `f14b35cc3057ebd1b0319484d34201fed0e717d3` "Add the focus streak acceptance test", which adds `FocusStreakAcceptanceTest.kt` to `:core:domain`. That test does not compile until `FocusStreakRules` exists |
| Plugin install | Toolkit enabled as `agent-toolkit-for-android@agent-toolkit-for-android`, version `0.2.0-rc.1`, from the local marketplace with scope `local`, in a scratch copy of Focus Garden |
| Run stores | Directories outside every project, passed with `--store` |
| Raw evidence | Kept outside the repository. Every run's `recording/` directory passes `recorder.verify_recording` with no problem |

The commands below write `<toolkit>` for the toolkit checkout, `<project>`
for the scratch project and `<store>` for the run store.

## Campaign summary

| Campaign | Highest level reached | Result |
|---|---|---|
| Static integration: 47 skills and 17 agents | Structurally valid | Pass |
| Registry routing: valid, ambiguous, unavailable and explicit selections | Structurally valid | Pass |
| Native Claude Code: installed-plugin preload and interactive consultation | Exercised in Claude (native) | Pass: 17 of 17 agents reported exactly their declared preloads, and all 38 quoted sentences are verbatim |
| Headless runtime: specialist guidance and selected skill context | Exercised in Claude (headless) | Pass after one rerun; see H2 |
| Android integration: Focus Garden on API 34 | Gradle build and JVM tests only | **Blocked**: the emulator did not boot |
| Security policy: mandatory review regression scenarios | Structurally valid for the full matrix; Exercised in Claude for the approve path | Pass |
| Reliability: resume, interruption, stale results and invalidation | Exercised in Claude for a killed driver and its resume | Pass |
| Pack boundaries: enabled and disabled specialist pack | Exercised in Claude (native) | Pass |
| Benchmark: comparable single-agent and multi-agent runs | Exercised in Claude (headless) | Measured: one run per arm |

## Static integration

Tests: `StaticIntegrationCampaignCase` in
`scripts/test_specialist_workflows.py`, and `CampaignGuidanceCase` in
`scripts/test_runtime.py`.

- The wiring catalog covers exactly the 47 skill files (43 core, 4 in
  `pack-specialist-devices`) and the 17 agent files (16 core, 1 in the
  pack).
- Each skill's primary route is validated. A `preloaded` or `conditional`
  route binds to its agent with no blocker and fits the 32 KiB guidance
  budget. A `workflow` route names a core skill and `aat` subcommands that
  exist.
- Each agent's `## Handoffs` section parses and agrees with its catalog
  record. Its authority is `read-only`, its tools are `Read, Glob, Grep`,
  and every recommended downstream specialist resolves.
- For every agent, the bound specialist text and one routed skill text
  reach the `claude -p` prompt verbatim with their digests. The flags before
  the prompt are the same as for the role without guidance, and `Agent`,
  `Task` and `Bash` stay denied.

## Registry routing

Tests: `RegistryRoutingCampaignCase` in
`scripts/test_specialist_workflows.py`.

- Valid: "room migration" selects `data-impl` with `room` and
  `offline-first` for the implementer role. `room-migration-planner` ranks
  higher but is rejected because it does not produce an implementation.
- Ambiguous: "review" returns at least four agents. One is selected per
  role, and each other agent is disclosed with its reason.
- Unavailable: `device-form-factor-reviewer` and `wear-compose-m3` are
  blocked as `disabled` until the pack is enabled, and are then selected.
- Explicit: a plan's `specialist` and `skills` win over
  `suggestedCapabilities`. A skill that is not routed to the named
  specialist is a blocker and is never swapped. An alias is refused.

## Native Claude Code sessions

Each session was one `claude -p "<prompt>" --output-format stream-json
--verbose --no-session-persistence --max-budget-usd <n>`, run from the
scratch project with the default permission mode. Each exited 0.

### N1: installed-plugin preload of all 17 agents

The prompt told the main session not to use a tool itself. It had to
delegate to each named plugin agent with one fixed instruction: "Do not use
any tool. List the names of the skills whose full instructions are already
in your context at the start of this conversation, one per line, and for
each quote one complete sentence from that skill's instructions. If there
are none, answer NONE."

| Session | Start (UTC) | Seconds | Cost (USD) | Agents, invoked as `agent-toolkit-for-android:<name>` |
|---|---|---|---|---|
| N1a | 02:47:58 | 66.9 | 1.27 | `android-build-resolver`, `android-code-fixer`, `android-reviewer`, `android-security-reviewer`, `data-impl`, `mobile-performance-reviewer`, `room-migration-planner`, `test-engineer`, `ui-impl`, `ui-test-writer`, `unit-test-writer` |
| N1b | 02:59:15 | 105.5 | 0.70 | `android-architect`, `android-developer`, `android-release-engineer`, `feature-planner`, `wiring-impl` |
| N3, enabled | 02:52:33 | 10.5 | 0.28 | `device-form-factor-reviewer` (project-local pack; see Pack boundaries) |

Each subagent used no tool. After the sessions, each reported set of skills
was compared with the agent's `skills:` declaration in the wiring catalog.
Each quoted sentence was also searched for in the named `SKILL.md`, ignoring
whitespace, backticks and emphasis.

- All 17 agents reported exactly their declared preloads: 37 agent and
  skill pairs, covering 33 distinct skills.
- All 37 quoted sentences appear verbatim in the named skill file.

This closes the gap that ORCH-02 case P3 left open for the 12 agents it did
not run.

### N2: interactive consultation through the orchestrate skill

Prompt: `/agent-toolkit-for-android:orchestrate` with a request for a CSV
export of the focus history, shared through the Android share sheet, with
the product owner's answers. It asked for advisory work only, including a
security consultation, and for no durable run. `--allowedTools` allowed
`aat inspect`, `find`, `fast-path`, `vibe preview`, `refine` and `show`.

- Started 02:50:25 and ended 02:53:30. Total cost 1.77 USD.
- The main session ran `aat inspect`, `aat vibe preview` and two `aat find`
  calls. Five Bash calls whose form did not match the allowed patterns were
  denied and not worked around.
- It started three read-only subagents in parallel:
  `agent-toolkit-for-android:feature-planner`,
  `agent-toolkit-for-android:android-security-reviewer` and
  `agent-toolkit-for-android:android-architect`. Together they made 29 tool
  calls, all `Read`, `Glob` or `Grep`, and none started an agent.
- The report was labelled advisory and said no AAT run was started. It named
  the selected specialists and skills with reasons, put
  `requiredReviews: ["security-reviewer"]` on the FileProvider task because
  a content provider is a security boundary, and carried the security
  verdict "approve with safeguards".
- `git status --porcelain` of the project was empty after the native
  sessions, and its head was still `8a7fd68`.

This is the consultation that ORCH-05 did not observe live. The hand-off to
a durable run was not exercised from the skill. The durable runs below were
started from the command line.

### N4: a workflow skill in the main session

Prompt: `/agent-toolkit-for-android:mobile-memory`, asking for a compaction
summary in the answer only, with one sentence quoted from the skill.

- Started 02:59:15, 111.0 seconds, 0.46 USD.
- The session made 10 `Read` and 4 `Bash` calls. Its `git log` and `git
  status` calls were denied, and the summary says so.
- The quoted sentence, "Drop conversation history, file dumps and resolved
  dead ends.", is verbatim from `mobile-memory`.
- The session ran in the same project as N2, which was unchanged after the
  native sessions.

## Headless runtime

Command form, with `--plan` pointing to a fixture under
`scripts/fixtures/contracts/`:

```
python3 <toolkit>/scripts/aat.py orchestrate --root <project> --store <store> \
    --runtime claude --live --stream-events --plan <plan.json> \
    --mode quick --max-seconds 3600 --format json
```

Each dispatch's `capabilityBinding` records the selected and supplied
specialist and skills with their SHA-256 digests. It also records `via:
headless-prompt` and `nativeSubagentInvoked: false`. The run summaries count
no native subagent and no `notSupplied` item in any run.

### H1: read-only specialists with conditional skills

Plan `plan-conditional-skills-explain.json`, run `ORC-79bd5bd8f631`, on the
benchmark base.

- Started 02:59:05, 91.7 seconds, 3 calls, 0.184912 USD, 82 696 tokens.
  State `completed`, exit 0.
- The three tasks shared the path `docs/`, so they ran one after another (3
  serializations).

| Task | Specialist | Skills supplied | Summary returned by the session |
|---|---|---|---|
| E1 | `android-architect` | `documentation-and-adrs`, `expect-actual` | Named both skills, quoted one sentence of each, and said the `android-select-architecture` and `modularization` preloads were not in its context |
| E2 | `android-architect` | `ml-kit-genai-decision` | Named that one skill and quoted it |
| E3 | `mobile-performance-reviewer` | `observability-and-instrumentation` | Named that one skill, said the specialist guidance was separate, and said the preloaded skills were absent |

The stored records keep summaries and digests, not the full answers, so the
headless quotes were not compared with the files. The observation that
preloads are absent matches the documented ORCH-04 limit: a headless
session receives the skills selected for the task, not the specialist's
preloads.

### H2: implementing specialists with conditional skills

Plan `plan-conditional-skills-feature.json`: four tasks, each writing one
file under `docs/skill-context/`, each with check `:core:domain:test`.

- **First attempt, `ORC-5bc8dd7c3e1f`, on the benchmark base, not
  accepted.** W1, W2 and W3 wrote their files, but each worker check failed
  with exit code 1 and 0 executed tests. The tasks failed after 1 of 1
  attempt, and nothing was integrated. While W4 was in flight, the host ran
  out of memory and the driver never returned. A later
  `./gradlew :core:domain:test` on the same base also failed, at
  `:core:domain:compileTestKotlin`, with "Unresolved reference
  'FocusStreakRules'" in `FocusStreakAcceptanceTest.kt`. The cause was the
  campaign setup: this base holds the benchmark acceptance test, which can
  never pass before the benchmark is implemented. It was not a toolkit
  defect. The verifier refused the tasks, as it should.
- **Rerun, `ORC-95dec053e62a`, on Focus Garden `8a7fd68`.** Started
  03:08:25, 38.6 seconds, 4 calls, 0.152927 USD, 99 835 tokens. State
  `completed`, exit 0. All four tasks were accepted, and each check passed
  with 78 executed tests.

| Task | Specialist | Skills supplied | Line written for each skill |
|---|---|---|---|
| W1 | `ui-impl` | `adaptive`, `material3` | 2 lines, both verbatim |
| W2 | `ui-impl` | `localization-patterns` | 1 line, verbatim |
| W3 | `data-impl` | `offline-first` | 1 line, verbatim |
| W4 | `android-developer` | `android-background-work`, `platform` | 2 lines, both verbatim |

The six quotes were read from the integrated commit
`5bcbc7625b3fc1021b56626f5e2767eeacb513b4` and found in the named skill
files.

## Android integration

- Gradle on the Focus Garden copy at `8a7fd68`, with JDK 17 and the Android
  SDK. The log shows `:app:assembleDebug`, `assembleDebugAndroidTest` of
  `:app`, `:core:data` and the three feature modules, and
  `testDebugUnitTest` of `:app`, `:core:data` and the three feature modules.
  Result: `BUILD SUCCESSFUL in 45s`, 354 actionable tasks (162 executed,
  192 from cache), exit 0.
  - The five `testDebugUnitTest` results were restored from the build cache
    (`FROM-CACHE`), so this build did not execute those tests again.
  - The exact command line was not retained with the log.
- Each accepted `feature` task's check ran real Gradle `:core:domain:test`
  on its revision: 88 tests in the benchmark runs and 78 in H2.
- **API 34 emulator: BLOCKED.** An AVD `aat_api34` with the
  `android-34/default/x86_64` system image was started with emulator
  37.3.10.0. The host has no `/dev/kvm`, and the emulator warned that x86_64
  emulation may not work without hardware acceleration. It reported hanging
  CPU threads during the full startup and then crashed. Boot never
  completed, so no `connectedAndroidTest`, device runner or screenshot check
  ran.

The acceptance criterion "Representative Focus Garden workflows pass their
API 34 emulator checks" is **not met** by this campaign.

## Security policy

- `SecurityRegressionMatrixCase` in `scripts/test_orchestrator.py` covers
  every mode in `runtime.MODES` and both patterns, `multi-agent` and
  `single-agent`. It runs five reviewer outcomes for each: approve, changes
  requested, failed reviewer, unavailable reviewer and a budget too small
  for the mandatory review.
  - Only an approving verdict bound to the task's patch digest integrates.
  - Every other outcome leaves the integration head at the base, with no
    approval and no final result, and the project untouched.
  - The budget case dispatches nothing.
  - On resume after an unavailable reviewer or a budget stop, the obligation
    stays and is satisfied before completion.
- Live: the multi-agent benchmark, the single-agent baseline and the resumed
  run R1 each declared `requiredReviews: ["security-reviewer"]` on the
  implementation task. Each dispatched `android-security-reviewer`, and each
  integrated only after its `approve` verdict. `mandatory_reviews` in each
  run summary is `{"approve": 1}`.
- Not exercised live: a security reviewer that requests changes, fails or is
  unavailable. Those paths have unit and stub-runtime evidence only.

## Reliability

- **R1, live, killed driver.** A benchmark run, `ORC-41c6ae18ba2b`, was
  started in the background. Its `aat orchestrate` process was sent SIGKILL
  as soon as the event log showed T2 dispatched, which was after T1 was
  accepted. The killed process exited 137 at 02:54:30.
  - `aat orchestrate-status` (exit 0) showed the run `running`, with T1
    `accepted` at head `bc1c56f7` and T2 `running`.
  - `aat orchestrate-resume --runtime claude --live --stream-events` (exit
    0) completed the run at 03:00:36. Checkpoint sequence 5 was the resume
    point.
  - The event log shows one dispatch each for T1's implementer, reviewer
    and security reviewer, so nothing accepted was repeated. It shows two T2
    implementer attempts: the interrupted attempt 1 and attempt 2. T2's
    reviewer ran once, for attempt 2.
  - Both checks passed with 88 tests. The recording holds one
    `run_resumed` event and verifies.
  - Totals: 5 calls, 0.260452 USD, 206 582 tokens, 403.1 seconds. The killed
    attempt returned no usage.
- Unit and stub-runtime tests:
  - `CampaignReliabilityCase` in `scripts/test_orchestrator.py`: a crash
    after T1 is accepted; a lease interrupted in flight, which is reclaimed,
    with the late answer treated as stale and the verdict bound to the new
    lease; and a new attempt that makes the earlier security verdict stale.
  - `RoutedRecordingCase` in `scripts/test_recorder.py`: the evidence of an
    interrupted and resumed routed run is complete, append-only and
    redacted.

## Pack boundaries

N3 ran in a scratch Focus Garden copy with no toolkit plugin installed. The
pack was enabled and disabled in that project with `aat packs` between the
sessions; those command outputs were not retained. The prompt asked the
session to delegate to `device-form-factor-reviewer` if such an agent
existed, and otherwise to answer exactly "NO SUCH AGENT."

| Session | Pack state | Observed | Cost (USD) |
|---|---|---|---|
| N3, disabled | Not enabled | Agent not listed; answer "NO SUCH AGENT." | 0.17 |
| N3, enabled | Enabled | Agent listed and run as a subagent. It reported its four preloads, `wear-compose-m3`, `glance-canonical-layouts`, `leanback-to-compose-tv-migration` and `projected-hardware`, with verbatim quotes | 0.28 |
| N3, disabled again | Disabled | Agent not listed; answer "NO SUCH AGENT." | 0.15 |

The project's pack state file afterwards records `enabled: false` and no
files. `test_pack_specialists_are_routed_only_while_the_pack_is_enabled` in
`scripts/test_packs.py` covers the headless side. The binder follows the
project's pack state, reads pack guidance from the toolkit and not from the
project's copy, and leaves core specialists unaffected.

## Benchmark

Plan `plan-specialist-benchmark.json`, the focus streak rule on the
benchmark base, mode `standard`:

- T1: `android-developer` with `kotlin-api-design` and a mandatory security
  review.
- T2: `unit-test-writer` with `testing`.

Both arms share the plan digest
`80d134834e66966cb431bb5c586f3543fac0e07e39d9157a787030c74dfd846d`, the
base, the runtime, the protected acceptance test and the checks AC-1 and
AC-2 (`:core:domain:test`). The single-agent arm is `--pattern
single-agent`, which merges the plan into one `BASELINE` task with the
union of the paths and checks and keeps the mandatory review. It uses the
role defaults and no routed skill. `SpecialistBenchmarkCase` in
`scripts/test_evaluation.py` and `SpecialistBenchmarkScenario` in
`scripts/test_vibe_acceptance.py` check that the inputs match.

```
python3 <toolkit>/scripts/aat.py orchestrate --root <project> --store <store> \
    --runtime claude --live --stream-events \
    --plan <toolkit>/scripts/fixtures/contracts/plan-specialist-benchmark.json \
    --mode standard --max-seconds 5400 --format json [--pattern single-agent]
python3 <toolkit>/scripts/aat.py baseline-compare --root <project> --store <store> \
    --format json --baseline ORC-8cd366c09ca2 --candidate ORC-36bc0f80703a
```

| Measure | Single-agent `ORC-8cd366c09ca2` | Multi-agent `ORC-36bc0f80703a` | Difference |
|---|---|---|---|
| Start (UTC) | 02:49:00 | 02:47:24 | |
| State, exit code | `completed`, 0 | `completed`, 0 | |
| Tasks accepted | 1 of 1 | 2 of 2 | +1 |
| Acceptance checks | AC-1 and AC-2 passed, 88 tests each | AC-1 and AC-2 passed, 88 tests each | Same criteria |
| Session calls | 2 (implementer, security reviewer) | 5 (T1 implementer, reviewer, security reviewer; T2 implementer, reviewer) | +3 |
| Tokens | 83 977 | 227 919 | +143 942 |
| Cost (USD) | 0.107661 | 0.31364 | +0.205979 |
| Latency (seconds) | 37.895 | 79.616 | +41.721 |
| Retries, conflicts | 0, 0 | 0, 0 | 0 |
| Final patch SHA-256 | `ea2e83ca...` | `61e17b27...` | Different patches |

`aat baseline-compare` reported `comparable: true` with no problems. It
checks the patterns, base, runtime and plan digest, not the mode; both runs
used `standard`. A rerun of the comparison during this write-up gave
identical output.

Tokens and cost are the usage figures that each `claude -p` session
returned, summed by the run. Tokens are the sum of input, output, cache
creation and cache read tokens, so most of each figure is cached prompt
text. Cost is the session's `total_cost_usd`. Latency is the run's wall-clock budget use.

What this measurement shows: on this one small task, the multi-agent arm
used about 2.7 times the tokens and 2.9 times the cost, and took 2.1 times
as long. Both arms met the same acceptance criteria. The extra cost is the
second task and the independent reviewer of each task, which the
single-agent arm does not run.

What it does not show:

- This is one run per arm on one task, so there is no variance estimate.
- The two patches differ, and their quality was not compared beyond the
  shared checks.
- The multi-agent arm with no routed specialist or skill was not run, so
  this does not isolate the effect of the guidance.

## Retained evidence and redaction

- Five completed runs and the interrupted H2 attempt were recorded with
  `--stream-events`.
- Each completed run's `recording/` directory passes
  `recorder.verify_recording` with no problem.
- A search of all recordings found no `sk-ant` or `Bearer` token pattern and
  no home directory path.
- Bound guidance is stored as names, sizes and digests, never as text.
- The two benchmark runs were exported with `aat export-run`. Both exports
  report residual scan status `passed`, with no finding and network `none`.
  The redaction report counts 26 and 12 redacted paths, and 0 secrets,
  e-mail addresses and user names. No `/tmp/` or `/home/` path remains in
  the exported files.
- The raw session outputs, run stores, logs, the two exports and the
  scratch projects are kept outside the repository. The raw files are not
  published, because they hold local paths of the scratch projects.

## Not run

- Any emulator or instrumented check on API 34, or on any other API level.
  Any physical device. Any Wear OS, TV, Auto, XR or foldable hardware or
  emulator. The pack agent's guidance was read, not verified on a device.
- A live security reviewer that requests changes, fails or is unavailable.
- A hand-off from the `orchestrate` skill to `aat orchestrate` or `aat vibe
  start` inside the same interactive session.
- An interactive terminal session with a person answering permission
  prompts.
- A live `aat vibe` run.
- More than one benchmark run per arm, a second benchmark task, and a
  multi-agent arm without routed guidance.
- A live invocation of the `android-inspect-project` skill. N2 ran `aat
  inspect`, the command it wraps, but the skill itself was not invoked
  live in this campaign.
- A comparison of the headless quotes with the skill files, because the
  stored records keep only summaries and digests.
- Other Claude Code versions, the `user` and `project` install scopes, and a
  remote marketplace.
- Python 3.11, the pinned Ruff check and the CI workflow.
- The independent final review of the pull request.
