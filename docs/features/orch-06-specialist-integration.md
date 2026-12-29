# ORCH-06: Specialist orchestration verified through live execution and benchmarks

Feature record for issue
[#135](https://github.com/synchz/agent-toolkit-for-android/issues/135), the
last of six issues of the `v0.3.0` milestone, stacked on ORCH-05.

Evidence levels reached:

- Unit and stub-runtime tests for every canonical skill and agent.
- Native and headless Claude Code sessions for 46 of the 47 skills and all
  17 agents.
- A Gradle build of Focus Garden.

The API 34 emulator checks did not run, because the emulator did not boot
on the host. The full record is
[verification/specialist-orchestration.md](../verification/specialist-orchestration.md).

## Requirement

- Issue [#135](https://github.com/synchz/agent-toolkit-for-android/issues/135),
  "[ORCH-06] Verify specialist orchestration through live execution and
  comparative benchmarks", milestone `v0.3.0`, target `beta`, depends on
  ORCH-05.
- Decisions DEC-01 to DEC-13 of
  [ADR 002](../decisions/002-contract-driven-specialist-orchestration.md);
  requirements O01 to O12, A07, A08 and A11 to A16; epics E07, E12, E21 and
  E23.
- Run the validation campaign:
  - static integration;
  - registry routing;
  - native Claude Code;
  - headless runtime;
  - Android integration on API 34;
  - security policy;
  - reliability;
  - pack boundaries;
  - a comparable single-agent and multi-agent benchmark.
- Use the existing test and evaluation infrastructure, and put new scenarios
  in the established fixture directories.
- Add no structural validator rule.

## Use cases

### Check that every specialist still gets its guidance

- Actor: a maintainer changing an agent, a skill or the wiring catalog.
- Goal: know that each of the 47 skills is still reachable and each of the
  17 agents still has a valid handoff contract before merging.
- Flow: the maintainer runs the unittest suite. `StaticIntegrationCampaignCase`
  binds every skill route and every agent. `CampaignGuidanceCase` checks
  that the text reaches a headless session verbatim with the same flags.

### Decide whether multi-agent orchestration pays for itself

- Actor: a maintainer or adopter.
- Goal: compare token use, cost, latency and completion of the single-agent
  and multi-agent patterns on the same task.
- Flow: run `aat orchestrate --runtime claude --live` with
  `plan-specialist-benchmark.json` once with `--pattern single-agent` and
  once without. Then run `aat baseline-compare --baseline <single>
  --candidate <multi>`, which refuses runs whose base, runtime or plan digest
  differ, or whose patterns are not single-agent and multi-agent.

### Recover an interrupted run

- Actor: a developer whose `aat orchestrate` process was killed.
- Goal: finish the run without paying again for accepted tasks.
- Flow: `aat orchestrate-status` shows the accepted tasks and the one in
  flight. `aat orchestrate-resume` reclaims the interrupted lease, starts a
  new attempt for that task only and keeps the earlier approvals.

## Acceptance criteria

1. 47/47 canonical skills have validated consumption paths.
2. 17/17 canonical agents have validated handoff contracts.
3. Runtime guidance and skill consumption are demonstrated through real
   Claude Code sessions.
4. Native and headless execution claims are distinguished in recorded
   evidence.
5. Representative Focus Garden workflows pass their API 34 emulator checks.
6. Each canonical capability has traceable evidence or an honestly
   documented verification limitation.
7. Mandatory security review cannot be bypassed in any tested execution
   mode.
8. Interrupted runs resume without repeating accepted tasks unnecessarily.
9. Single-agent and multi-agent benchmarks use comparable inputs and
   acceptance criteria.
10. Actual token, cost, latency and task completion measurements are
    recorded.
11. Existing installation, upgrade, rollback and removal checks remain
    passing.
12. Complete redacted execution evidence is retained.
13. Independent final review identifies no unresolved blocking findings.

Hardware-dependent capabilities keep their hardware verification status. An
API 34 phone emulator does not establish Wear OS, TV, Auto, XR or other
physical-device compatibility.

New structural validator IDs: none.

## What was implemented

Tests, added to the eight test modules the issue names, with no new harness:

- `scripts/test_specialist_workflows.py`:
  - `StaticIntegrationCampaignCase`: the campaign covers 47 skills and 17
    agents; every skill route binds within the guidance budget or names a
    supported workflow path; every agent's handoff contract parses, agrees
    with the catalog, is read-only and resolves its downstream specialists;
    every output kind has an execution role.
  - `RegistryRoutingCampaignCase`: valid, ambiguous, unavailable and
    explicit selections.
- `scripts/test_runtime.py`, `CampaignGuidanceCase`: for every agent, the
  specialist text and one routed skill text reach the `claude -p` prompt
  verbatim with their digests. The flags before the prompt are those of the
  bare role. Usage is read from the session result.
- `scripts/test_orchestrator.py`:
  - `SecurityRegressionMatrixCase`: every mode and both patterns, each with
    five security reviewer outcomes, and resume of the stopped outcomes.
  - `CampaignReliabilityCase`: a crash after acceptance, a lease interrupted
    in flight with a stale late answer, and a new attempt that makes the
    earlier verdict stale.
- `scripts/test_recorder.py`, `RoutedRecordingCase`: the evidence of an
  interrupted and resumed routed run is complete, verifies, and holds names
  and digests but no guidance text or local path.
- `scripts/test_packs.py`,
  `test_pack_specialists_are_routed_only_while_the_pack_is_enabled`: the
  project binder follows the pack state and reads pack guidance from the
  toolkit.
- `scripts/test_reliability.py`, `CampaignInstallCase`: install, upgrade and
  rollback keep all 16 core agents and 43 core skills byte for byte, and
  install no pack.
- `scripts/test_evaluation.py`, `SpecialistBenchmarkCase`: both benchmark
  arms share inputs, acceptance criteria, protected paths and the mandatory
  review. The comparison reads measured usage and refuses other bases,
  runtimes or plans.
- `scripts/test_vibe_acceptance.py`, `SpecialistBenchmarkScenario`: the
  benchmark plan runs end to end in both arms with the stub runtime, and the
  existing comparison accepts the pair.

Fixtures in `scripts/fixtures/contracts/`:

- `plan-specialist-benchmark.json`: the focus streak rule and its unit
  tests, with routed specialists, skills and a mandatory security review.
- `plan-conditional-skills-explain.json`: three read-only tasks with
  conditional skills.
- `plan-conditional-skills-feature.json`: four implementing tasks with
  conditional skills.

Documentation:

- [verification/specialist-orchestration.md](../verification/specialist-orchestration.md);
- [compatibility.md](../compatibility.md#orch-06-specialist-integration);
- [status.md](../status.md) and [roadmap.md](../roadmap.md);
- the verification entry in [docs/README.md](../README.md);
- this page and its row in [README.md](README.md);
- one CHANGELOG line.

No Python module under `scripts/` other than the eight test modules
changed. No agent, skill, plugin command, schema or validator rule changed,
so the permission manifest and SBOM were not regenerated.

How the criteria stand:

| # | Status | Evidence |
|---|---|---|
| 1 | Met | `test_every_skill_route_binds_or_names_a_supported_invocation_path`. Live: 46 of 47 skills (33 preloaded, 11 conditional, `orchestrate` and `mobile-memory` as workflows). The exception is `android-inspect-project`: its command, `aat inspect`, ran live, but the skill itself was not invoked |
| 2 | Met | `test_every_agent_handoff_contract_is_projected_and_resolves`, which binds every preload of each agent and checks the DEC-03 preload limit and the guidance budget of each dispatch selection. Live: all 17 agents ran as native subagents (N1, N3) |
| 3 | Met | N1 and N3: 17 of 17 agents reported exactly their declared preloads, with 37 verbatim quotes. H2: 4 implementing tasks wrote 6 verbatim quotes of their supplied skills. H1: 3 read-only tasks named their supplied skills |
| 4 | Met | Native and headless sessions are reported apart. Each headless dispatch records `via: headless-prompt` and `nativeSubagentInvoked: false`, and each run summary counts 0 native subagents |
| 5 | **Not met** | The API 34 emulator did not boot on this host, which has no `/dev/kvm`. The Gradle build succeeded, but its unit test results came from the build cache. Recorded as BLOCKED |
| 6 | Met | The coverage tables and the Not run list of the verification record |
| 7 | Met for the tested modes | `SecurityRegressionMatrixCase` across all modes and both patterns. Live approve path in the three runs with a mandatory review. A live rejection or unavailable reviewer was not run |
| 8 | Met | Live R1: driver killed after T1 accepted. Resume dispatched no T1 role again and only a new T2 attempt. Also `CampaignReliabilityCase` |
| 9 | Met | Same plan digest, base, runtime, mode, protected test and checks. `baseline-compare`, which checks the plan digest, base, runtime and patterns, reported `comparable: true`. Mode is not one of its checks; both runs used `standard` |
| 10 | Met, one run per arm | Single-agent 83 977 tokens, 0.107661 USD, 37.9 s, 1 of 1 accepted. Multi-agent 227 919 tokens, 0.31364 USD, 79.6 s, 2 of 2 accepted |
| 11 | Met | `CampaignInstallCase`, and the existing `scripts.test_maintenance`, `scripts.test_reliability` and `scripts.test_installation_docs` pass |
| 12 | Met | Every completed recording verifies. No token or home path pattern was found. Raw outputs are kept outside the repository |
| 13 | Not done | This is the pull request review, which has not happened |

## Out of scope and known limits

- **Android emulator.** Criterion 5 is not met. No emulator,
  instrumented test, screenshot or physical device was run. The pack
  agent's guidance for Wear OS, TV, Auto, XR and foldables was read by a
  session, not checked on any hardware.
- **Benchmark size.**
  - One run per arm on one small task gives no variance and no general
    conclusion.
  - The patches of the two arms differ, and only the shared checks judged
    them.
  - No multi-agent run without routed guidance was made, so the effect of
    the guidance alone is not measured.
- **Headless preloads.** A headless session receives the skills selected for
  its task, not the specialist's `skills:` preloads. This was observed live
  in H1 and is the documented ORCH-04 behaviour. A plan that needs a preload
  in a headless run must name it in `skills`.
- **Headless quotes.** The stored records keep summaries and digests, not
  full answers, so H1's quotes could not be compared with the skill files.
- **H2 rerun.** The first H2 attempt ran on the benchmark base. That base
  holds the benchmark acceptance test, which does not compile before the
  benchmark is implemented, so every check failed and the verifier refused
  the tasks. The rerun on Focus Garden `8a7fd68` passed. Both runs are
  recorded.
- **Security paths.** A live security reviewer that requests changes, fails
  or is unavailable was not exercised.
- **Durable hand-off.** The hand-off from the `orchestrate` skill to a
  durable run inside one interactive session was not exercised.
- **Pack commands.** The `aat packs enable` and `disable` outputs of the N3
  sessions were not retained. Only the resulting state file was.

## Tests and evidence

Review revision: `test_every_agent_handoff_contract_is_projected_and_resolves`
bound only the first two preloads of each agent and asserted no byte budget.
It now binds every preload and asserts two limits, because they differ. The
preloaded skill content of an agent stays within `PRELOAD_ERROR_BYTES`
(32 KiB, DEC-03, rule AAT-STRUCT-132) unless an approved wiring exception
lifts it. A headless dispatch supplies the specialist and at most
`MAX_SELECTED_SKILLS` (2) skills, so every such selection of its preloads must
fit `GUIDANCE_BUDGET_BYTES` (32 KiB). The four agents with more than two
preloads are within both limits; the largest, `mobile-performance-reviewer`,
has 23 903 bytes of preloaded skill content. The B141-01 emulator criterion
stays open.

The checks ran on the working tree of `test/orch-06-specialist-integration`
before the commit, with Python 3.13.5. The results, with their exit codes,
are in the commit report.

- The full unittest list from [CLAUDE.md](../../.claude/CLAUDE.md), in
  batches of at most four modules per process.
- `python3 scripts/validate_toolkit.py` and `--format json`.
- `python3 scripts/aat.py security-audit --root . --format text`.
- After the commit: `python3 scripts/check_feature_docs.py --base
  feat/orch-05-interactive-coordination --head HEAD --branch
  test/orch-06-specialist-integration`.

Live sessions, on 29 December 2026, Claude Code 2.1.332. Details are in the
[verification record](../verification/specialist-orchestration.md).

| Case | Kind | Run or session | Result | Cost (USD) |
|---|---|---|---|---|
| N1a, N1b | Native, installed plugin | 16 core agents as subagents | All reported their declared preloads, with verbatim quotes | 1.27, 0.70 |
| N2 | Native, installed plugin | `/agent-toolkit-for-android:orchestrate`, advisory | `feature-planner`, `android-security-reviewer` and `android-architect` consulted read-only. No run started, no file changed | 1.77 |
| N3 | Native, project-local pack | Pack disabled, enabled, disabled | Agent absent, present with its 4 preloads, absent | 0.17, 0.28, 0.15 |
| N4 | Native, installed plugin | `/agent-toolkit-for-android:mobile-memory` | Summary in the answer, verbatim quote, no file changed | 0.46 |
| H1 | Headless | `ORC-79bd5bd8f631` | 3 of 3 accepted, supplied skills named | 0.184912 |
| H2 | Headless | `ORC-5bc8dd7c3e1f`, then `ORC-95dec053e62a` | First: checks failed on a wrong base. Rerun: 4 of 4 accepted, 6 verbatim quotes | 0.101622, 0.152927 |
| B1 | Headless | `ORC-8cd366c09ca2`, single-agent | Completed, mandatory review approved | 0.107661 |
| B2 | Headless | `ORC-36bc0f80703a`, multi-agent | Completed, mandatory review approved | 0.31364 |
| R1 | Headless | `ORC-41c6ae18ba2b`, killed and resumed | Completed, accepted work not repeated | 0.260452 |
| A1 | Android | Focus Garden Gradle build | `BUILD SUCCESSFUL`, exit 0 (unit test results from the build cache) | |
| A2 | Android | API 34 emulator | BLOCKED: no boot | |

Not run:

- the pinned `ruff check --no-cache .`, because that Ruff is not installed
  here;
- Python 3.11;
- the CI workflow;
- any emulator, instrumented or device check;
- a live failing or unavailable security reviewer;
- a live `aat vibe` run;
- an interactive terminal session;
- other Claude Code versions and install scopes;
- the independent final review.

## Follow-ups

- Run the Focus Garden API 34 emulator checks on a host with hardware
  acceleration, through the device runner, and record them against this
  campaign.
- Repeat the benchmark with several runs per arm and more than one task, and
  add a multi-agent arm without routed guidance to separate the effect of
  the guidance from that of the extra reviewers.
- Keep the full headless answers of a campaign run, redacted, so that the
  quotes of headless sessions can be checked like the native ones.
- Decide whether a headless dispatch should also supply a specialist's
  declared preloads when the plan names none.
- Exercise a live security reviewer that requests changes, and a hand-off
  from the `orchestrate` skill to a durable run.
