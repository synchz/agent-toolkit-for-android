# Status

Last updated: 24 December 2026

**Release candidate `0.2.0-rc.1`, feature-frozen.** Every agent and skill has
been exercised in a Claude Code session, and apps built with them compiled
and passed JVM tests. No capability has its own emulator or physical-device
run, and the physical-device release test has not been run.

## Capability inventory

The toolkit has 268 cataloged public surfaces:

| Surface | Count |
|---|---:|
| Canonical agents and skills | 64 (17 agents, 47 skills) |
| Compatibility aliases | 151 (28 agent IDs, 123 skill IDs) |
| Commands | 18 (11 plugin commands, 7 `aat vibe` subcommands) |
| Orchestration patterns | 20 (8 pattern engines, 12 orchestrator behaviours) |
| Harness components | 12 |
| Reference documents | 3 |

`catalog/capability-inventory.v1.json` holds the 218 agent, skill and
reference document entries. Evidence across the 268, from the validation
campaign of 20 and 21 December 2026 ([verification/validation-campaign.md](verification/validation-campaign.md)):

| Evidence | Reached by | Not reached |
|---|---|---|
| Structural | All 268: the validator and the fixture tests pass | |
| Live Claude Code | The 215 agent and skill entries (aliases through their canonical asset) and the 11 plugin commands, on Claude Code 2.1.332 with bypassed permission prompts; recorded as `exercised_in_claude: true` in the inventory | The 3 reference documents; a default-permission-mode run of any asset |
| Functional | Commands, the 20 patterns and the 12 harness components ran through `aat`, the pattern engines or the harness on a consumer target | |
| Consumer project | Field Notes, a new app, and five companion lab projects built with toolkit agents and skills in Claude Code sessions, then built and passed JVM or Robolectric tests through `aat verify` and `aat gate`; Focus Garden's tests ran as a baseline | |
| Emulator | Project level only: the Focus Garden emulator gate on API 26, 34 and 36, and the device runner's connected tests on API 34 ([verification/device-runner-emulator.md](verification/device-runner-emulator.md)) | Any run tied to one capability; the companion labs |
| Physical device | An owner smoke check of the Focus Garden debug APK on a phone, with no recorded device or scenario details | The release test in [verification/real-device-release-test.md](verification/real-device-release-test.md); `verified_on_target` is false for every inventory entry |

## Experimental and out-of-scope areas

Per issue #50:

- **Experimental:** on-device AI (ML Kit GenAI on AICore and Gemini Nano,
  LiteRT, LiteRT-LM) and the Wear OS, Glance widget, Android TV, Android
  Auto, Android XR and foldable guidance. Built and unit tested in companion
  labs only; no model ran on a device and no specialist hardware was used.
- **Optional pack disabled by default:** `pack-specialist-devices` is not
  part of the plugin and is copied into a project only with
  `aat packs enable`; see [packs.md](packs.md).
- **Out of scope:** Kotlin Multiplatform, Apple platforms and backend
  services are outside the Android-only scope of this release candidate.

## Evidence levels

| Asset | Structurally valid | Exercised in Claude | Verified in Android |
|---|---|---|---|
| `android-select-architecture` skill | Yes | Invoked through the local plugin in three temporary workspaces, stopped at the decision; see [verification/skill-architecture-selection.md](verification/skill-architecture-selection.md) | No |
| `android-architect` agent | Yes: toolkit validator requires read-only tools | Invoked through the local plugin in three temporary workspaces, read-only, no application file changed in the tested workspaces; see [verification/agent-architect-readonly.md](verification/agent-architect-readonly.md) | No |
| UI pipeline skills (`ui-from-image`, `android-ui-engineering`, `jetpack-compose`, `compose-ui-testing-patterns`, `android-accessibility`, `mobile-verification`) | Yes: toolkit validator; skill tools limited to Read, Glob and Grep | Exercised in the validation campaign, read-only on Focus Garden; see [verification/validation-campaign.md](verification/validation-campaign.md) | No |
| Android CLI and Compose performance skills (`android-cli` with [references/android-cli-commands.md](../.claude/skills/android-cli/references/android-cli-commands.md), `jetpack-compose-performance` with [references/compose-performance-categories.md](../.claude/skills/jetpack-compose-performance/references/compose-performance-categories.md)) | Yes: toolkit validator; skill tools limited to Read, Glob and Grep; catalog wiring and discovery routing tested in `scripts/test_inventory.py` and `scripts/test_registry.py`; commands and flags checked against the pages in [references.md](references.md#android-cli-and-compose-performance) | Exercised in a Claude Code session in the validation campaign; see [verification/validation-campaign.md](verification/validation-campaign.md). No `android` command was run for the catalog work | No |
| Core Android specialists of increment 5: 12 agents (`android-build-resolver`, `android-code-fixer`, `android-developer`, `android-release-engineer`, `android-reviewer`, `android-security-reviewer`, `data-impl`, `feature-planner`, `mobile-performance-reviewer`, `room-migration-planner`, `unit-test-writer`, `wiring-impl`) and 33 skills | Yes: toolkit validator; agents and skills limited to Read, Glob and Grep; `claude plugin validate . --strict` exits 0 and lists 41 skills and 16 agents | Yes: all 45 exercised in the validation campaign, read-only on Focus Garden or in sessions that built a companion project whose JVM tests passed; see [verification/validation-campaign.md](verification/validation-campaign.md). Earlier: the `gradle-troubleshooting` skill was loaded in one session on 20 December 2026, see [verification/packs-and-specialists.md](verification/packs-and-specialists.md) | No: no emulator or device run per capability |
| Optional pack (`packs/`: `pack-specialist-devices`, the only pack of this Android-only toolkit; `scripts/packs.py`; `aat packs`) | Fixture tests in `scripts/test_packs.py` and validator rules AAT-STRUCT-120 to AAT-STRUCT-125: manifests, least-privilege tools, license provenance, W14 isolation, catalog traceability, core exclusion, and the enable, status and disable lifecycle in temporary projects; see [packs.md](packs.md) | Partly: after `aat packs enable` in a temporary consumer, one session listed the pack's agent and 4 skills as project assets, and the `device-form-factor-reviewer` agent was invoked; see [verification/packs-and-specialists.md](verification/packs-and-specialists.md) | No: built and unit tested in a companion lab only ([verification/validation-campaign.md](verification/validation-campaign.md)); no Wear OS, TV, Auto or XR device or emulator. Experimental |
| T09 comparison and W08, W09, W10, W14 planners (`scripts/perfcompare.py`, `scripts/specialist_workflows.py`; `aat perf-record`, `perf-compare`, `workflow-plan`) | Fixture tests in `scripts/test_perfcompare.py` and `scripts/test_specialist_workflows.py` on made-up measurements and logs: improvement, regression failure, warning, environment mismatch and strict mode, Macrobenchmark input; failure classes and least-invasive ordering; staged migrations with checkpoints and rollback and Room chain gaps; performance remediation; isolation reports; see [cli.md](cli.md#performance-comparison) | Not applicable | No: nothing was measured on a device and no build was run |
| Orchestration patterns (`scripts/orchestration_patterns.py`; `orchestrator.run_pattern`, plan `modelRouting`; `aat pattern`) | Fixture tests in `scripts/test_orchestration_patterns.py`: the eight P1 and P2 patterns with their stop rules and gates, including consensus and voting (quorum, weighted share threshold, tie breakers) and peer-to-peer collaboration (message budget, convergence quorum, quiescence), model tier routing with risk floor and budget guardrail, pattern selection and the CLI; see [orchestration.md](orchestration.md#patterns) | Not exercised: the patterns run with scripted specialists; no live session drove them and no live `orchestrate` run used adaptive routing | Not applicable |
| Fast-path routing, DX-05 (`scripts/fast_path.py`; `aat fast-path`) | Fixture tests in `scripts/test_fast_path.py`: small single-scope requests routed to one installed skill or agent of the real registry, escalation to orchestration or Vibe Mode for schema and Room migration, multi-module, security (including identifiers, class names and file names that are or contain a security word, such as `Session.kt`, `Otp` or `LoginViewModel`), release, greenfield, broad-scope, multi-task (including two action clauses joined by "and", "&", "plus" or a comma, or by "and" before a gerund), long, unmatched and multi-step requests and for too many or sensitive named files, file counts in digits or number words above twenty and a conservative estimate for open or unreadable counts, the inclusive file, word and score limits, refused input and the text and JSON command line; see [cli.md](cli.md#fast-path-routing). The escalation phrases are heuristics | Not exercised: no live session has followed a fast-path route | Not applicable |
| UI pipeline agents (`ui-impl`, `ui-test-writer`, `test-engineer`) | Yes: toolkit validator requires read-only tools | Exercised in the validation campaign, read-only on Focus Garden; see [verification/validation-campaign.md](verification/validation-campaign.md) | No |
| UI pipeline engine (`scripts/ui_pipeline.py`; `aat ui`, `ui-test`, `visual-diff`; plugin commands `ui`, `ui-test`, `visual-diff`) | Fixture tests in `scripts/test_ui_pipeline.py` on plain data and generated PNG files: the six input modes U01 to U06, the Figma export fallback and private-asset transfer refusal, the precedence and color conflict gate, inferred wireframe values, the text-only disclaimer, untrusted text, XML screens tested without Compose migration, broken controls that fail the interaction gate despite a matching render, accessibility and motion, calibrated tolerances and the baseline hold, and emulator versus physical-device reporting; see [verification/ui-pipeline.md](verification/ui-pipeline.md) and [cli.md](cli.md#ui-pipeline). Tolerances not calibrated on a real app's renders | Not exercised in Claude | Not verified: no render, no emulator run and no physical device for this pipeline. The API 34 emulator evidence of the device runner is for another check and is not reused |
| Android Studio presets (DX-06; `scripts/studio_config.py`, `aat studio-config`, [android-studio.md](android-studio.md)) | Fixture tests in `scripts/test_studio_config.py`: text, JSON and External Tools XML parsed with `xml.etree.ElementTree`, path safety and no writes | Not applicable | Not carried out: the presets have not been imported into or run from Android Studio |
| Manual installation steps | Bash copy and removal blocks tested against temporary directories in `scripts/test_installation_docs.py`, failure paths included; PowerShell text checked, not run | Not carried out | Not carried out |
| `validate_toolkit.py` | Fixture tests pass (structural and boundary); stable rule IDs and JSON output, see [verification/structural-validator.md](verification/structural-validator.md) and [validator-rules.md](validator-rules.md) | Not applicable | Not applicable |
| Command line (`scripts/aat.py`) | Fixture tests in `scripts/test_aat.py`; stub `claude` only; `doctor` reports a missing Android SDK and Java without failing, see [cli.md](cli.md) | Not applicable | Not applicable |
| Intent shortcuts (DX-04; `scripts/cli_shortcuts.py`; `aat build`, `feature`, `fix`, `check`) | Fixture tests in `scripts/test_cli_shortcuts.py` on generated projects; `build --execute` is tested with a fake verifier only, see [cli.md](cli.md#intent-shortcuts) | Not exercised: no live session has invoked it | Not verified: no Gradle build was run through `aat build --execute` |
| Feature docs check (`scripts/check_feature_docs.py`; the `feature docs` CI job, [features/README.md](features/README.md), [ci.md](ci.md#feature-docs-check)) | Fixture tests in `scripts/test_feature_docs.py` on temporary git repositories, and the section check on the committed feature docs and pull request template. The `feature docs` CI job ran and passed on a pull request in CI run 51707080069 | Not applicable | Not applicable |
| Reference documents REF-001 `mobile-compactor`, REF-002 `mobile-pattern-extractor`, REF-003 `mobile-verifier` ([reference-docs/](reference-docs/README.md)) | Yes: contract and reference-integrity tests in `scripts/test_reference_docs.py` (required sections and behavior, links resolve, named `aat` commands and harness functions exist, not installed as agents) and the validator's link rules; `aat show` and `aat find --select` print their text | Not exercised: no Claude Code session has followed them | No |
| Capability inventory (`catalog/capability-inventory.v1.json`, `scripts/inventory.py`, `aat inventory`) | Fixture tests in `scripts/test_inventory.py`: 218 entries (45 agents, 170 skills, 3 reference documents), 218 implemented and none missing. Every remaining ID from AG-001 to AG-052 and SK-001 to SK-186 names a real asset, and REF-001 to REF-003 name the reference documents under [reference-docs/](reference-docs/README.md). Evidence: 218 structurally valid, 215 exercised in Claude (every agent and skill ID; the 3 reference documents are not), 0 verified on target; the test holds an independent table of owner, asset and consolidated IDs. The 23 IDs of the removed Kotlin Multiplatform, Apple and backend packs are no longer in the inventory; AG-052 was added for the specialist devices pack. Validator rules AAT-STRUCT-100 to AAT-STRUCT-107, see [schemas.md](schemas.md) and [cli.md](cli.md). SK-015 carries the legacy alias `android-inspector`; AG-008 and AG-010 keep `and-code-fixer` and `and-release-engineer` | Not applicable | Not applicable |
| Capability registry and discovery (`scripts/registry.py`, `catalog/discovery-routing.v1.json`; `aat find`, `show`, `agents`, `skills`, `start`, `help`, `discovery-benchmark`) | Fixture tests in `scripts/test_registry.py` and `scripts/test_discovery_commands.py`: ranking, synonyms, screenshot routing (A01), alias and consolidation notices (A12), progressive disclosure, routing metadata checks (AAT-STRUCT-108). 153 implemented entries share the asset of the entry they are consolidated into and resolve to it with a notice. The 54-prompt benchmark in `catalog/discovery-benchmark.v1.json` gives top-1 1.000 and top-3 1.000 against the 0.90 gate (an expected consolidated ID counts when its owner is found); this measures the deterministic search, not how Claude routes a request. See [cli.md](cli.md#discovery) and [verification/discovery-registry.md](verification/discovery-registry.md) | Not exercised in Claude | Not applicable |
| Agent wiring catalog (`catalog/agent-wiring.v1.json`, `schemas/agent-wiring.v1.schema.json`; `registry.Wiring`, `Registry.wiring`) | Fixture tests in `scripts/test_registry.py`, `scripts/test_validate_toolkit.py`, `scripts/test_packs.py` and `scripts/test_schemas.py`: all 47 canonical skills have one primary route (33 `preloaded`, 11 `conditional`, 3 `workflow`), all 17 agents have their output kind and recommended downstream specialists from [ADR 002](decisions/002-contract-driven-specialist-orchestration.md), and the five DEC-03 preloads are added to `android-architect`, `android-developer`, `android-release-engineer`, `feature-planner` and `wiring-impl`. Validator rules AAT-STRUCT-126 to AAT-STRUCT-133 check the catalog, preload drift, pack boundaries and preload budgets; the validator warns (AAT-STRUCT-131) that `mobile-performance-reviewer` (26.0 KiB) and `device-form-factor-reviewer` (24.9 KiB) preload more than 24 KiB of `SKILL.md` content, both unchanged by this work | Exercised for subagent invocation: case P3 in [compatibility.md](compatibility.md) ran on Claude Code 2.1.332 with the toolkit as an installed plugin (scope `local`), and each of the five agents had its declared skills in context as a subagent, with the unqualified names resolving inside the plugin. Selecting the agent as the session agent with `--agent` did not load the preloads. The other 12 agents were not run | Not applicable |
| Agent handoff sections (`## Handoffs` in all 17 agent files, `acceptedInputs` in `catalog/agent-wiring.v1.json`; `registry.parse_handoffs`, `registry.check_handoffs`) | Fixture tests in `scripts/test_validate_toolkit.py`, `scripts/test_registry.py`, `scripts/test_contracts.py` and `scripts/test_schemas.py`: every agent file has the five standard subsections and declaration lines that equal its catalog record, contract types are existing record kinds, and every agent declares `read-only` authority. Validator rules AAT-STRUCT-134 to AAT-STRUCT-136 check the section, its agreement with the catalog and supported values. No agent tool or permission changed | No: no Claude Code session read the sections | Not applicable |
| Plugin commands (`commands/`: `start`, `doctor`, `help`, `find`, `agents`, `skills`, `inspect`; `ui`, `ui-test` and `visual-diff` added in increment 4 and `vibe` added with Vibe Mode, covered by the same smoke test, not by `claude plugin validate`) | Validator rules AAT-STRUCT-110 to AAT-STRUCT-113, including the rejection of undeclared tool permissions; a clean consumer workspace smoke test runs each command line from `commands/*.md` without Claude and finds no file changed and no Gradle, wrapper or `adb` stub run . `claude plugin validate . --strict` (Claude Code 2.1.332) exits 0 on the working tree and lists the seven commands as `agent-toolkit-for-android:<name>`; see [verification/discovery-registry.md](verification/discovery-registry.md) | Yes: each of the 11 commands run in a Claude Code session in the validation campaign; see [verification/validation-campaign.md](verification/validation-campaign.md) | Not applicable |
| `aat doctor --tools` (tool versions and operating system) | Fixture tests in `scripts/test_discovery_commands.py` with stub tools, JDK release files and SDK package files; the default `doctor` output is unchanged | Not applicable | Not applicable |
| JSON output schemas (`schemas/`) | Contract tests in `scripts/test_schemas.py`, see [schemas.md](schemas.md) | Not applicable | Not applicable |
| Static project discovery (`scripts/inspect_project.py`, `aat inspect`) | Fixture tests only: `scripts/test_inspect_project.py` and the discovery test modules, with golden profiles for ten fixture trees; see [cli.md](cli.md) | Not exercised in Claude | Not verified on an Android project |
| Automatic project detection (`scripts/detect_project.py`, `aat detect`; roadmap DX-03) | Unit and command line tests in `scripts/test_detect.py` on generated project trees and the ten discovery fixtures: archetype (greenfield, brownfield single-module, brownfield multi-module, unsupported), UI stack (Compose, XML Views, hybrid, unknown), static build and setup health indicators and the suggested golden path with its next `aat` commands; see [cli.md](cli.md#detect) | Not exercised in Claude | Not verified on an Android project |
| Non-destructive onboarding (`scripts/init_project.py`, `aat init`, roadmap DX-02) | Fixture tests only: `scripts/test_init.py` (greenfield and fixture projects, preserved `CLAUDE.md`, idempotency, `--dry-run` with no writes, JSON output, path safety); see [cli.md](cli.md#init) | Not exercised in a live session | Not verified on an Android project |
| Delivery records (`scripts/contracts.py`, `schemas/records/`) | Fixture tests in `scripts/test_contracts.py`, see [contracts.md](contracts.md) | Not applicable | Not applicable |
| Business clarification (`scripts/clarification.py`, `schemas/records/clarification.v1.schema.json`; `Orchestrator.answer`, `revise_requirements`, `record_engineering_decision`) | Unit and stub-runtime integration tests in `scripts/test_clarification.py`, with record tests in `scripts/test_contracts.py` and `scripts/test_checkpoint.py`: question detection with no vague words, conflicts, a complete scope with no question, the durable `waiting_for_input` gate across a restart, partial progress only by policy, truthful owner and delegated attribution, refused automated respondents, stale revisions on answers, packets and evidence, append-only history and invalidation; see [clarification.md](clarification.md). No command line entry | Not exercised in a live session | Not applicable |
| Run recording and public-safe export (`scripts/recorder.py`, `scripts/exporter.py`, the public layer of `scripts/redaction.py`, `schemas/records/run-event.v1.schema.json`; `aat export-run`; `aat orchestrate --stream-events`) | Unit and stub-runtime integration tests in `scripts/test_recorder.py` and `scripts/test_exporter.py`: the event schema, append-only sequence and hash chain, deduplication across reopening and resume, torn-line quarantine and gap events, tamper detection, failure and repair counts, unavailable-field notes, the orchestrator recording with retries, crashes and clarifications, stream-json parsing on canned output, redaction of every category, the fail-closed residual scan, the redaction report, the SHA-256 manifest, the case study and the command line; see [recording-and-export.md](recording-and-export.md). The redaction patterns are heuristics | Not exercised in a live session: no `claude -p` run has been recorded or exported, and `--stream-events` was tested only on canned stream-json output | Not applicable |
| Vibe Mode (`scripts/vibe.py`; `aat vibe start`, `preview`, `answer`, `resume`, `amend`, `status`, `export`; plugin command `vibe`; `schemas/records/vibe-plan.v1.schema.json`, `schemas/records/requirements-traceability.v1.schema.json`) | Unit, command line and stub-runtime integration tests in `scripts/test_vibe.py`: prompt, Markdown and JSON brief intake in the `new` and `existing` modes, stable requirement ids and MVP boundaries, the durable `waiting_for_input` gate, refused automated respondents and accepted outside delegates whose longer name only contains a reserved word, attributed owner and delegated architect answers, resume, amendments with revision and digest bumps and stale plan invalidation, epic DAG ordering and cycle rejection, a multi-feature brief split into per-screen, shared state, navigation and verification epics with verification tasks in place of UI tasks, registry capability selection, traceability with orphan and coverage checks, a multi-epic plan executed to completion through the real orchestrator with the stub runtime and a stub Gradle wrapper, recording and the public-safe export; the plugin command line is run by the clean workspace smoke test of `scripts/test_discovery_commands.py`. The integrated acceptance suite `scripts/test_vibe_acceptance.py` runs fifteen deterministic scenarios across Vibe Mode, clarification, the orchestrator, the recorder and the exporter with the stub runtime, including resume after an interrupted execution without repeated work, approval refused on a business-scoped run (one with a clarification ledger) when mandatory verification evidence is missing, and refused remote or traversal export targets; see [vibe-mode.md](vibe-mode.md#evidence) | Partly: `/agent-toolkit-for-android:vibe` and `aat vibe preview` ran in a Claude Code session and the other subcommands ran end to end on Focus Garden and Field Notes in the validation campaign; see [verification/validation-campaign.md](verification/validation-campaign.md). No `--runtime claude --live` Vibe Mode run is recorded in this repository | No: no emulator or device run |
| Local run loop (`aat run`, `status`, `pause`, `resume`, `cancel`; `scripts/runstore.py`, `scripts/intake.py`) | Fixture tests in `scripts/test_runstore.py`, including crash and restart at every checkpoint and a killed child process; dry run only, no worker connected, see [cli.md](cli.md) | Not applicable | Not applicable |
| Independent verifier (`scripts/verifier.py`) | Fixture tests in `scripts/test_verifier.py`: fake runner and result files, a rejected false success claim; see [verifier.md](verifier.md) | Not applicable | Emulator only: a connected Gradle test on a consumer app through the device runner, see [verification/device-runner-emulator.md](verification/device-runner-emulator.md). Physical device pending |
| Refinement, sizing, decision records and task graph checks (`scripts/refine.py`) | Fixture tests in `scripts/test_refine.py`, see [refinement.md](refinement.md); command line: see [cli.md](cli.md) | Not applicable | Not applicable |
| Isolated worker (`scripts/worker.py`) | Fixture tests in `scripts/test_worker.py` with a real temporary git repository and fake proposer and verifier; see [worker.md](worker.md) | Not applicable | Emulator only: a scripted edit on a consumer app through the device runner, verified by a connected Gradle test, see [verification/device-runner-emulator.md](verification/device-runner-emulator.md). Physical device pending |
| Scheduler and task packets (`scripts/scheduler.py`, `scripts/packets.py`) | Fixture tests in `scripts/test_scheduler.py`, see [scheduling.md](scheduling.md); command line: see [cli.md](cli.md) | Not applicable | Not applicable |
| Optional work sources (`scripts/worksource.py`, `scripts/mcpclient.py`) | Fixture tests in `scripts/test_worksource.py`, including two mock servers over the stdio protocol; see [work-sources.md](work-sources.md). No real tracker; command line: see [cli.md](cli.md) | Not applicable | Not applicable |
| Review bundle and optional remote request (`scripts/review.py`) | Fixture tests in `scripts/test_review.py` with a real temporary git repository and a fake provider; see [review.md](review.md). No hosting provider; command line: see [cli.md](cli.md) | Not applicable | Not applicable |
| Design catalog, visual input and screenshot review checks (`scripts/designcheck.py`) | Fixture tests in `scripts/test_designcheck.py` on plain data and generated PNG files; see [design-checks.md](design-checks.md). No render, no emulator, tolerances not calibrated | Not applicable | Not verified |
| Background decision, offline sync scenarios and migration chain checks (`scripts/background.py`, `scripts/syncscenarios.py`) | Fixture tests in `scripts/test_background.py` against a reference model, with four broken variants as negative controls; see [background-sync.md](background-sync.md). Not run against an app or device | Not applicable | Not verified |
| Device matrix, privacy and performance checks (`scripts/devicematrix.py`) | Fixture tests in `scripts/test_devicematrix.py`: missing mandatory hardware proof is blocked; see [device-matrix.md](device-matrix.md). No physical-device evidence exists; the emulator run of the device runner does not count as hardware proof | Not applicable | Not verified |
| Maintenance helpers (`scripts/maintenance.py`) | Fixture tests in `scripts/test_maintenance.py`: two review provider mappings, version table check, deprecation scan, bisection, and clean install, upgrade, automatic and explicit rollback, user-edit conflicts and Windows-style paths in temporary projects; see [maintenance.md](maintenance.md). No provider, no build; install, upgrade and rollback run on Linux only | Not applicable | Not verified |
| Release plan, rollout and production watch (`scripts/release.py`) | Fixture tests in `scripts/test_release.py` including a seeded regression drill with made-up numbers; see [release-watch.md](release-watch.md). Nothing built, signed or published | Not applicable | Not verified |
| Release readiness (W12; `release.evaluate_release_readiness`, `aat release-readiness`) | Tests in `scripts/test_release.py`: automated gate aggregation, manual gates always pending, `autoPublish` false and every publication step refused. The `docs-links` gate (`release.check_markdown_links`) has fixture tests for valid links, broken links, targets outside the repository, links inside code, symbolic-linked source files and directories and unresolvable targets, and a test that this repository has no broken relative link. Run on this repository with every automated gate passing; see [verification/release-readiness-report.md](verification/release-readiness-report.md) | Not applicable | Not verified: physical-device verification, branch protection, signing and owner approval are manual gates and are pending |
| Security hardening (N01, N02, N09, T12, W11; `SECURITY.md`, [security/threat-model.md](security/threat-model.md), `scripts/security_audit.py`, `scripts/redaction.py`, `catalog/permission-manifest.v1.json`, `catalog/sbom.cdx.json`, `aat security-audit`) | Tests in `scripts/test_security_audit.py`: manifest drift, read-only defaults, CycloneDX 1.5 SBOM and stdlib-only imports, secret detection and redaction, checkpoint and artifact sanitization, fail-closed permission denial. `aat security-audit` passes 7 of 7 checks on this repository and runs in CI; see [security.md](security.md) | Not applicable: the manifest records declared tools; no Claude Code session was used to probe a denial | Not applicable |
| Demo walkthrough ([demo-walkthrough.md](demo-walkthrough.md)) | Every command block run in order on Linux with Python 3.13.5 at toolkit version `0.2.0-rc.1`, with the exit codes recorded in the page; `verify` used a stand-in wrapper, not Gradle | Not applicable: command line only | Not verified: no Gradle build and no device |
| Reliability drills (T10; `scripts/reliability.py`, `aat reliability-drills`) | Tests in `scripts/test_reliability.py`, with negative tests that disable one safeguard. Five drills, 36 cases, zero false passes on Linux with Python 3.11; see [verification/release-readiness-report.md](verification/release-readiness-report.md) | Not applicable | Not verified: the interrupted builds are injected processes, not Gradle |
| Onboarding benchmark (DX-08; `scripts/onboarding_benchmark.py`, `aat onboarding-benchmark`) | Tests in `scripts/test_onboarding_benchmark.py`, with simulated budget breaches, a failing step and cleanup checks. Symbolic links in the toolkit tree are refused; `--runs` (default 5) reports the median and p95. One run on this repository in a temporary directory on a Linux development machine passed both budgets. The clean-runner job `.github/workflows/onboarding-benchmark.yml` runs it offline on a fresh `ubuntu-latest` runner; its evidence is recorded in the pull request checks, not on this page; see [verification/onboarding-benchmark.md](verification/onboarding-benchmark.md) | Not applicable: no plugin session takes part, also not in CI, which has no Claude Code CLI or account; `doctor` reported its `claude` check as missing | Not applicable: the sample project is a skeleton and was not built |
| Evaluation scorecard and autonomy rules (`scripts/evaluation.py`) | Fixture tests in `scripts/test_evaluation.py` on made-up results; see [evaluation.md](evaluation.md). No scorecard of held-out stories published | Not applicable | Not verified |
| 13-dimension evaluation harness (N05, R05.2 scenarios; `scripts/eval_harness.py`, `evaluation.compare_arms`, `Tracer`, `BudgetManager`; `aat eval-scorecard`) | Tests in `scripts/test_evaluation.py`, including budget warnings and a hard stop that keeps both arms paired. Run on this repository: 82 local tasks and 9 deterministic benchmark scenarios (greenfield, brownfield feature, defect fix, Compose UI, Gradle recovery, Room migration, refactor, code review, interrupted recovery) per arm against a pinned deterministic baseline, every value computed from the run, each scenario with token, cache, tool call, retry, wall time and notional cost fields; see [verification/evaluation-scorecard.md](verification/evaluation-scorecard.md). The baseline is a fixed procedure, not a model | Not exercised: no Claude Code session or model took part | Not applicable |
| Device runner (`scripts/devicerunner.py`, `.github/workflows/device-runner.yml`) | Fixture tests in `scripts/test_devicerunner.py`; see [device-runner.md](device-runner.md). Workflow runs on an Android emulator at `b7d1efc` and `29e850e`, accepted, see [verification/device-runner-emulator.md](verification/device-runner-emulator.md) | Not applicable: no model is used, the worker edit is scripted | Emulator only: 36 connected tests passed on the Focus Garden consumer app, API 34 emulator. Physical device pending |
| Live orchestration (`scripts/orchestrator.py`, `scripts/runtime.py`, `scripts/checkpoint.py`; `aat orchestrate`, `orchestrate-status`, `orchestrate-pause`, `orchestrate-resume`, `orchestrate-cancel`, `orchestrate-approve`, `baseline-compare`) | Stub-runtime tests in `scripts/test_orchestrator.py`, `scripts/test_runtime.py` and `scripts/test_checkpoint.py` with a real temporary git repository and a stub `gradlew`: modes and budget ceilings, budget routing, profile cache invalidation, atomic checkpoints, crash, pause, cancel and resume without repeating accepted work, shared-file serialization, bounded retries, permission fallback, stale responses and approvals, zero-test rejection, sequential fallback disclosure, redacted records; see [orchestration.md](orchestration.md) | Live `claude -p` runs on 20 December 2026 (Claude Code 2.1.332, working tree on `c2b8c6a`): pause and resume from the checkpoint, a parallel `standard` run with independent verification and a digest-bound approval, and a single-agent baseline comparison, all on an Android-shaped fixture whose `gradlew` is a stand-in script; see [verification/live-orchestration.md](verification/live-orchestration.md). Denial, budget, retry, conflict and cancel paths not exercised live | No: no Gradle build, JVM test or device |
| Import boundaries (`scripts/boundaries.py`) | Fixture tests in `scripts/test_boundaries.py` on the real scripts directory and negative fixtures; see [architecture/module-boundaries.md](architecture/module-boundaries.md) and [verification/android-readiness.md](verification/android-readiness.md) | Not applicable | Not applicable |
| CI drop-in templates (DX-07; `templates/ci/`) | Tests in `scripts/test_ci_templates.py`: structure, no secret or credential, no `latest` tag or unpinned action, every `aat` invocation parses, the GitLab template merges into a pipeline with its own build and deploy stages, and the shell commands of all three templates run in order on a temporary project with a stub `gradlew` and a local toolkit copy, passing, and failing on an unpinned SHA, a failing task, a toolkit file changed by the build, a changed file hidden by an assume-unchanged or skip-worktree index flag, a deleted `inspect.json` and, on Jenkins, a reused workspace; the GitLab jobs remove their temporary directories. Provider linters (`actionlint`, `glab ci lint`, the Jenkins `declarative-linter`) run only when installed and are skipped otherwise; see [ci-templates.md](ci-templates.md). The GitHub Actions template ran on a GitHub-hosted runner in the Focus Garden consumer repository on the passing path; its negative paths were not exercised on GitHub, and the GitLab template and the Jenkinsfile have not been run on GitLab CI/CD or Jenkins; see [verification/dx-07-ci-templates-real-runs.md](verification/dx-07-ci-templates-real-runs.md) | Not applicable: no model is used | GitHub Actions template only: a real Gradle JVM unit test task, `:app:testDebugUnitTest`, of the Focus Garden consumer app built and ran through it on a GitHub-hosted runner, with 6 tests executed; no emulator or physical device took part. GitLab CI/CD and Jenkins: not verified, no real provider run; see [verification/dx-07-ci-templates-real-runs.md](verification/dx-07-ci-templates-real-runs.md) |
| Test suite and CI (`.github/workflows/ci.yml`) | One suite command, see [development.md](development.md); no GitHub Actions run recorded yet, see [ci.md](ci.md) | Not applicable | Not applicable |
| Live smoke runner (`scripts/live_smoke.py`) | Deterministic tests in `scripts/test_live_smoke.py`, with a stub `claude` | Live run at `c6dcbb5` on 5 December 2026, overall PASS; see [verification/epic-1-release-candidate.md](verification/epic-1-release-candidate.md). No live run recorded at a later revision | No |
| Plugin manifest (`.claude-plugin/plugin.json`) and local marketplace (`.claude-plugin/marketplace.json`) | Yes: toolkit validator and `claude plugin validate . --strict` exit 0 from the repository root, see [verification/plugin-manifest.md](verification/plugin-manifest.md) | No invocation | Not applicable |
| Local plugin install (clean consumer workspace) | Not applicable | Install, discovery and a skill and agent invocation in a minimal Android consumer skeleton at `c6dcbb5`, Claude Code 2.1.332; see [verification/epic-1-release-candidate.md](verification/epic-1-release-candidate.md) | No |
| Local plugin install, removal, replacement and rollback | Documented blocks tested with a stub `claude` in `scripts/test_installation_docs.py` | No: CLI listing only, Claude Code 2.1.332, Linux, local scope, no session; see [verification/installation-lifecycle.md](verification/installation-lifecycle.md) | No |
| Plugin loading (scratch copies, not this repository) | Not applicable | Discovery only, Claude Code 2.1.332; no invocation | Not applicable |

- **Structurally valid** means `scripts/validate_toolkit.py` exits 0. It says
  nothing about whether the instructions work.
- **Exercised in Claude** means a real Claude Code session listed and invoked
  the asset. Two earlier attempts, one in each verification pass, could not
  run because the command-line sign-in had expired. The skill was invoked on
  2 December 2026 (see
  [verification/skill-architecture-selection.md](verification/skill-architecture-selection.md)).
  The agent was invoked on 2 December 2026 (see
  [verification/agent-architect-readonly.md](verification/agent-architect-readonly.md)).
  In the validation campaign of 20 and 21 December 2026 every agent and
  skill was invoked, with bypassed permission prompts (see
  [verification/validation-campaign.md](verification/validation-campaign.md)).
- **Verified in Android** means a consumer project produced with the asset
  built and ran with recorded results. Consumer projects produced with the
  agents and skills built and passed JVM or Robolectric tests in the
  validation campaign ([verification/validation-campaign.md](verification/validation-campaign.md)), but no capability has its own emulator or
  physical-device run, so no inventory entry is verified on target. The
  device runner rows above record an emulator run on an existing consumer
  app with a scripted edit; that is not generation by the toolkit.

The suite command and the other local checks are in
[development.md](development.md). CI is described in [ci.md](ci.md).

Commands, exit codes and environment for each asset are in the record linked
from its row above. The first record, from 12 November 2026, is
[verification/bootstrap.md](verification/bootstrap.md); it is historical and
its sign-in block no longer applies. The boundary audit is recorded in
[verification/repository-boundaries.md](verification/repository-boundaries.md).

## Epic 1 release candidate (historical)

The current release candidate is `0.2.0-rc.1`; this section records the
earlier foundation candidate only.

**Partially verified.** The evidence for the foundation release candidate at
revision `0caa29f`, plugin version `0.1.0-alpha.1`, is collected in
[verification/epic-1-release-candidate.md](verification/epic-1-release-candidate.md).
Ruff passed locally. The structural validator, and the one targeted test on
Python 3.11 and 3.13 that runs it on the working copy, reported only
placeholder entries of the sandbox, none of them tracked. Still open: a
validator and test run on a clean clone, the final
regression suite, the CI result
of the final head, an Android build in a consumer, and the maintainer's
review of the release scope. The live smoke runner, a skill and agent
session, a local plugin install with invocation in a minimal Android
consumer skeleton and the two strict validate commands passed at `c6dcbb5`
on 5 December 2026. Nothing has been published, tagged or released.

Plugin loading was tried on 1 December 2026 with copies of the assets in a
scratch directory, not with this repository. A model's answer named the skill
and agent when they were loaded as a plugin; neither was invoked. Commands and
limits are in
[verification/plugin-loading-smoke.md](verification/plugin-loading-smoke.md).
Compatibility findings and the packaging recommendation are in
[compatibility.md](compatibility.md).

## Pending checks

1. Done on 5 December 2026 at `c6dcbb5`: a live run of
   `scripts/live_smoke.py` with `--live`, overall PASS; see
   [verification/epic-1-release-candidate.md](verification/epic-1-release-candidate.md).
2. The planning-only smoke test in
   [verification/smoke-test-architecture.md](verification/smoke-test-architecture.md),
   from a fresh session in this repository. It covers discovery, the skill up
   to a decision, delegation to the agent with its preloaded skill and output
   contract, and a case that should not get five modules. It generates no
   Android code.
3. Install the toolkit in a real Android consumer repository, by the local
   plugin path or by manual copy, following [installation.md](installation.md),
   and check discovery there. Local plugin install, discovery and a skill and
   agent invocation passed in a minimal Android consumer skeleton at
   `c6dcbb5`. Manual-copy discovery has not been run, and neither has
   discovery in a real Android app.
4. A full run of the skill in the consumer repository, with Gradle results.

## Open decisions

- Location, name and base package of the sample app repository.

Decided: Apache-2.0 license, copyright synchz; public repository under the
synchz GitHub account, default branch `main`, integration branch `beta`,
and `develop` between them; see [../CONTRIBUTING.md](../CONTRIBUTING.md).

## Next action

Use the toolkit in a separate sample repository: create it outside this
folder, install the architecture skill and architect agent, run the skill for
the app's first feature, build it, and record both the toolkit revision and
the sample revision. Only after that can the architecture capability be
called verified.

## Not started

Installer; hooks. The UI-testing and device-verification capabilities exist
as skills, agents and the UI pipeline engine, and were exercised in Claude
Code sessions, but have not run on an emulator or device for a single
capability. A remote marketplace install has not been run; an offline
readiness check of the manifests and a local archive install exists, with
fixture tests in `scripts/test_release.py`. The local-clone plugin install is written up in
[installation.md](installation.md). Observed in a clean workspace on Claude
Code 2.1.332: both namespaced names were discovered, with no invocation
(see
[verification/plugin-distribution.md](verification/plugin-distribution.md)).
