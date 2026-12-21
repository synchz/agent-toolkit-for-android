# Agent Toolkit for Android

A small set of Claude Code skills and agents for Android developers. The aim
is to take a new Kotlin/Compose project from architecture choices to
implemented, checked features, with honest records of what was actually
verified. Today the toolkit covers the first step, architecture selection;
the rest is on the roadmap below.

## Status

Early beta. One capability exists: an architecture skill and a read-only
architect agent. Both pass the structural validator and were invoked in
Claude Code through the local plugin install. Neither has been used to
generate or build an Android project.

| Level | Meaning | Current state |
|---|---|---|
| Structurally valid | The files exist and pass the structural validator | Architecture skill, architect agent |
| Exercised in Claude | A real Claude Code session discovered and invoked the asset | Both, through the local plugin, on Claude Code 2.1.332; the skill stopped at the architecture decision ([skill record](docs/verification/skill-architecture-selection.md), [agent record](docs/verification/agent-architect-readonly.md)) |
| Verified in Android | A consumer project produced with the asset built and ran | Not yet |
| Planned | Not started | See the roadmap below |

Details, pending checks and the evidence for each asset are in
[docs/status.md](docs/status.md).

## Quickstart

Prerequisites: Claude Code, a local clone of this repository, and an Android
app repository (new or early-stage) that you want to structure. The toolkit
is Claude Code only. Only Claude Code 2.1.332 on Linux has been tested; see
[docs/compatibility.md](docs/compatibility.md).

1. Install the toolkit as a local plugin into your app, following
   "Plugin install (local clone)" in [docs/installation.md](docs/installation.md).
   Copying the skill and agent into your app's `.claude/` folder is the
   second path, described on the same page; discovery after a manual copy
   has not been run.
2. Start a new Claude Code session in your app repository and run:

   ```
   /agent-toolkit-for-android:android-select-architecture . <your-first-feature-name>
   ```

   After a manual copy the command is `/android-select-architecture`. You can
   also ask in plain language, for example "choose a module structure for
   this app before I build the first feature".
3. Review the architecture decision Claude writes before you let it change
   anything.

The skill's scaffolding and Gradle check steps have never been run. Treat the
first run as a trial and check its output. If something does not work, see
[docs/troubleshooting.md](docs/troubleshooting.md).

## Capabilities

| Asset | Type | Inputs | Output | Evidence |
|---|---|---|---|---|
| [`android-select-architecture`](.claude/skills/android-select-architecture/SKILL.md) | Skill | Project path, app/package name, first feature name and scope, existing files, environment, preferences | Inspection summary, recorded architecture decision, module scaffold, check results, open gaps | Structural validation; invoked through the local plugin up to the decision, no scaffold or build ([record](docs/verification/skill-architecture-selection.md)) |
| [`android-architect`](.claude/agents/android-architect.md) | Agent (read-only) | A recommend or review request, project path, feature names | Recommended boundaries or review findings, trade-offs, checks for the caller to run | Structural validation; invoked through the local plugin, read-only, no application file changed in the tested workspaces ([record](docs/verification/agent-architect-readonly.md)). Not a sandbox |
| [`ui-from-image`](.claude/skills/ui-from-image/SKILL.md), [`android-ui-engineering`](.claude/skills/android-ui-engineering/SKILL.md), [`jetpack-compose`](.claude/skills/jetpack-compose/SKILL.md), [`compose-ui-testing-patterns`](.claude/skills/compose-ui-testing-patterns/SKILL.md), [`android-accessibility`](.claude/skills/android-accessibility/SKILL.md), [`mobile-verification`](.claude/skills/mobile-verification/SKILL.md) | Skills | A Figma node or export, screenshot, description, existing Compose or XML screen, wireframe, or a mix; test results; reference images | A screen contract, a screen plan in its own toolkit, interaction and accessibility tests, visual diff and device verification reports | Structural validation only; not exercised in Claude, not verified in Android ([record](docs/verification/ui-pipeline.md)) |
| [`ui-impl`](.claude/agents/ui-impl.md), [`ui-test-writer`](.claude/agents/ui-test-writer.md), [`test-engineer`](.claude/agents/test-engineer.md) | Agents (read-only) | A ready screen contract, a screen, or test and device evidence | An implementation plan, proposed tests and an `aat ui-test` request, or a verification review with the physical-device gap | Structural validation only; not exercised in Claude |
| [`ui_pipeline.py`](scripts/ui_pipeline.py) | `aat ui`, `ui-test`, `visual-diff` and plugin commands of the same names | A JSON request or spec and the project's files | A screen contract with provenance, UI gate verdicts for T03 to T08, visual diff verdicts and held baseline updates | Fixture tests on plain data and generated PNG files ([docs/cli.md](docs/cli.md#ui-pipeline)) |
| Core Android specialists: 12 agents ([`android-build-resolver`](.claude/agents/android-build-resolver.md), [`android-code-fixer`](.claude/agents/android-code-fixer.md), [`android-developer`](.claude/agents/android-developer.md), [`android-release-engineer`](.claude/agents/android-release-engineer.md), [`android-reviewer`](.claude/agents/android-reviewer.md), [`android-security-reviewer`](.claude/agents/android-security-reviewer.md), [`data-impl`](.claude/agents/data-impl.md), [`feature-planner`](.claude/agents/feature-planner.md), [`mobile-performance-reviewer`](.claude/agents/mobile-performance-reviewer.md), [`room-migration-planner`](.claude/agents/room-migration-planner.md), [`unit-test-writer`](.claude/agents/unit-test-writer.md), [`wiring-impl`](.claude/agents/wiring-impl.md)) and 33 skills in [`.claude/skills/`](.claude/skills/) for build recovery, migrations, performance, architecture and modularization, offline-first data, dependency injection, security, networking, debugging, testing and release readiness | Agents (read-only) and skills | A request, the project's files, a build log or measurements | Findings, ordered plans and proposed code, each with the commands that verify it | Structural validation; one skill loaded in a Claude session, the rest not exercised; not verified in Android ([record](docs/verification/packs-and-specialists.md)). Every remaining requirement ID from AG-001 to AG-052 and SK-001 to SK-186 maps to one of these assets or to a pack asset, overlapping names consolidated with their names still resolvable |
| [Optional pack](docs/packs.md) in [`packs/`](packs/): `pack-specialist-devices` (Wear OS, Glance widgets, Android TV, Android Auto, Android XR, foldables) | 1 agent and 4 skills outside the plugin, off by default | `aat packs enable pack-specialist-devices --root <project>` | The pack's agent and skills copied into the project's `.claude/`, with W14 isolation of credentials, variables and build directories | Fixture tests; in one Claude session all 5 were listed after enabling and the agent was invoked; not verified on any device ([record](docs/verification/packs-and-specialists.md)) |
| [`perfcompare.py`](scripts/perfcompare.py), [`specialist_workflows.py`](scripts/specialist_workflows.py), [`orchestration_patterns.py`](scripts/orchestration_patterns.py) | `aat perf-record`, `perf-compare`, `workflow-plan`, `pattern` | Measurement sets, a build log, a migration or performance input, a pattern spec | The T09 verdict with environment mismatch flags; W08, W09, W10 and W14 plans; P1 and P2 pattern records and model tier decisions | Fixture tests on made-up data; nothing measured, built or run ([docs/cli.md](docs/cli.md#performance-comparison)) |
| [`validate_toolkit.py`](scripts/validate_toolkit.py) | Maintainer script | Toolkit root | Exit 0 or a list of structural errors | Fixture tests ([record](docs/verification/structural-validator.md)) |
| [`aat.py`](scripts/aat.py) | Command line | Toolkit root, or an Android project for `inspect` | Validator result, a prerequisite report, or a static project profile | Fixture tests with a stub `claude` ([docs/cli.md](docs/cli.md)) |
| [Plugin commands](commands/) | `/agent-toolkit-for-android:start`, `doctor`, `help`, `find`, `agents`, `skills`, `inspect` | A problem statement, name or project path | The output of the matching read-only `aat` command | Structural validation and a clean-workspace smoke test without Claude; not exercised in a Claude session ([docs/cli.md](docs/cli.md#discovery)) |
| [`registry.py`](scripts/registry.py) | Capability discovery | A problem statement, name, alias or filters | Ranked short routing summaries; full instructions only for a selected capability; alias and migration notices | Fixture tests and a 54-prompt deterministic benchmark ([docs/cli.md](docs/cli.md#discovery)) |
| [`inspect_project.py`](scripts/inspect_project.py) | Static discovery | Android project directory | One project profile, JSON or text; nothing is run or written | Fixture tests with golden profiles; not exercised in Claude, not verified on an Android project ([docs/cli.md](docs/cli.md)) |
| JSON schemas (`schemas/`) | Output contracts | Validator, `aat doctor` and `aat inspect` JSON output | Draft 2020-12 schemas with examples | Contract tests ([docs/schemas.md](docs/schemas.md)) |
| [`orchestrator.py`](scripts/orchestrator.py) | `aat orchestrate` and run control | A project, a JSON plan of tasks, a mode, the stub or (with `--live`) the Claude Code runtime | Verified patches from isolated worktrees, digest-bound approvals, a redacted run record outside the project | Stub tests; live Claude runs on an Android-shaped fixture, not on a buildable app ([docs/orchestration.md](docs/orchestration.md), [record](docs/verification/live-orchestration.md)) |
| [`vibe.py`](scripts/vibe.py) | `aat vibe start`, `preview`, `answer`, `resume`, `amend`, `status`, `export` and the plugin command `vibe` (preview and status only) | A product prompt or a Markdown or JSON brief, `new` or `existing` project mode, owner and delegated architect identities, a preset | Normalized requirements with stable ids and MVP boundaries, business questions that pause the run until the owner or a delegate answers, a dependency-ordered multi-epic plan with skills and agents per task, `requirements-traceability.json`, one orchestrated run of the plan, a recording and a public-safe export | Stub-runtime tests, including a multi-epic plan run to completion through the orchestrator on an Android-shaped fixture; not exercised in Claude, not verified in Android ([docs/vibe-mode.md](docs/vibe-mode.md)) |
| [`recorder.py`](scripts/recorder.py), [`exporter.py`](scripts/exporter.py) | Run recording and `aat export-run` | An orchestrated run; for export, its run id and optional names, values and patterns to redact | An append-only private recording of events, clarifications, specialist runs, verification runs and issues with a run summary; a redacted local export bundle with a redaction report, a SHA-256 manifest and a case study summary | Stub tests only; no live run recorded or exported ([docs/recording-and-export.md](docs/recording-and-export.md)) |
| [Reference documents](docs/reference-docs/README.md): [`mobile-compactor`](docs/reference-docs/mobile-compactor.md), [`mobile-pattern-extractor`](docs/reference-docs/mobile-pattern-extractor.md), [`mobile-verifier`](docs/reference-docs/mobile-verifier.md) | Coordinator procedures for the main session, not agents or skills; `aat show REF-001` prints one | A long session or run, accepted changes, or acceptance criteria with their evidence | A handoff summary with open decisions, constraints, the last verified checkpoint and the next safe operation; a candidate rule with trigger, transformation, counterexample, scope and evidence; a criterion-to-evidence map with stale evidence and unmet prerequisites flagged | Structural validation and contract tests only; not exercised in Claude, not verified in Android |
| [`security_audit.py`](scripts/security_audit.py), [`reliability.py`](scripts/reliability.py), [`eval_harness.py`](scripts/eval_harness.py) | `aat security-audit`, `reliability-drills`, `eval-scorecard`, `release-readiness` | The toolkit root | Permission manifest and SBOM checks, secret and privacy scans; five failure drills with zero false passes; a 13-dimension baseline and toolkit comparison; automated release gates with the manual gates listed and publication always stopped | Tests and local runs on this repository; no device, signing or publication ([SECURITY.md](SECURITY.md), [scorecard](docs/verification/evaluation-scorecard.md), [readiness](docs/verification/release-readiness-report.md)) |
| [`live_smoke.py`](scripts/live_smoke.py) | Maintainer script, opt-in | A toolkit clone and revision, `--live` | Pass or fail per check, redacted private evidence | Stub tests only; no live run recorded ([docs/development.md](docs/development.md)) |

Use `--format json` for machine-readable validator output; see [docs/validator-rules.md](docs/validator-rules.md).
Run `python scripts/aat.py validate --root .` or `doctor --root .` from a terminal, or `inspect --root PATH` on an Android project; see [docs/cli.md](docs/cli.md).
Run `python scripts/aat.py find <problem>` to search the capability catalog, or `start --root PATH` for a read-only first step.

## Workflow

Each capability is designed to follow the same five steps.

1. **Inspect** - read the project and the environment before deciding.
2. **Plan** - choose and record a decision, with alternatives and reasons.
3. **Implement** - change only what the plan lists.
4. **Verify** - run real checks; record commands and results.
5. **Report** - say what passed, what failed and what was not run.

How the skill, the agent and your Claude session relate is described in
[docs/architecture.md](docs/architecture.md).

## Documentation

For users of the toolkit:

- [docs/installation.md](docs/installation.md) - local plugin install,
  manual copy, conflict handling, update, rollback and removal.
- [templates/consumer-claude-guidance.md](templates/consumer-claude-guidance.md) -
  a section to merge into your app's existing `CLAUDE.md`. Do not replace your
  file with it, and do not copy this repository's `.claude/CLAUDE.md`, which
  is for toolkit maintainers.
- [docs/compatibility.md](docs/compatibility.md) - supported and tested
  versions and platforms.
- [docs/troubleshooting.md](docs/troubleshooting.md) - common problems.
- [docs/security.md](docs/security.md) - what the toolkit does and does not
  protect against; [SECURITY.md](SECURITY.md) says how to report a
  vulnerability.
- [docs/architecture.md](docs/architecture.md) - how the parts fit together.
- [docs/vibe-mode.md](docs/vibe-mode.md) - Vibe Mode: from a product prompt
  or brief to clarified requirements, a traced multi-epic plan and an
  orchestrated run.
- [docs/packs.md](docs/packs.md) - the optional specialist devices pack
  (Wear OS, Glance widgets, Android TV, Android Auto, Android XR, foldables),
  its isolation rules and how to enable it.
- [docs/reference-docs/](docs/reference-docs/README.md) - reference
  documents for the main session: session compaction, pattern extraction and
  verification coordination over the existing harness.

For contributors:

- [CONTRIBUTING.md](CONTRIBUTING.md) - branching, review and release rules.
- [docs/development.md](docs/development.md) - requirements, setup, the test
  commands and the first task for a new contributor.
- [docs/ci.md](docs/ci.md) - the CI workflow and the pinned Ruff version.
- [docs/repository-boundaries.md](docs/repository-boundaries.md) - what
  belongs in this public repository and what stays private.
- `.claude/CLAUDE.md` - instructions for maintainers working on this
  repository with Claude Code.

## Sample application

There is no sample application yet. It will be a separate repository and will
be linked here once it exists and has been built.

## Limitations

- No Android project has been generated or built with the toolkit. The
  skill's scaffold and Gradle steps have not been run.
- Tested on Claude Code 2.1.332, Linux, local plugin scope only. Other
  versions, macOS, Windows, user and project scope and a remote marketplace
  have not been run.
- Discovery after a manual copy has not been run, and the PowerShell install
  blocks have not been run.
- The agent's preload of the skill inside a plugin (case P3 in
  [docs/compatibility.md](docs/compatibility.md)) has not been run.
- `claude plugin details` reports Agents (0) while discovery names the agent;
  this is unexplained.
- Each Claude scenario was run once; results may vary between runs.
- The architecture skill targets new or early-stage Kotlin/Compose apps. It
  does not migrate legacy code.
- The validator checks structure, metadata, local links and the publishable
  file set. It says nothing about instruction quality or Android correctness.
- No hooks are shipped.

What each record did not run is listed in its "Not run" or limits section;
the records are linked from [docs/status.md](docs/status.md).

## Roadmap

Planned, not built. Each step adds a toolkit capability and then demonstrates
it in the separate sample repository.

| Step | Toolkit capability | Demonstration |
|---|---|---|
| 1 | Architecture skill and architect agent (implemented; exercised in Claude through the plugin; not verified in Android) | Generate and verify an architecture foundation |
| 2 | Feature skill and builder agent | Add a first feature |
| 3 | Persistence skill | Local database storage |
| 4 | Unit-testing skill and test agent | Behavioural tests |
| 5 | Feature workflow improvements | Edit and complete flows |
| 6 | UI-testing and device-verification skills (UI pipeline skills, agents and `aat ui`, `ui-test`, `visual-diff` implemented; not exercised in Claude; not verified in Android) | User journeys on a device |
| 7 | Security and release-verification skills | Local data review, minified build |
| 8 | Packaging and beta documentation | Clean install and reproducibility |

## Attribution

The toolkit's structure and approach were informed by several public
projects. No files were copied from them. See
[docs/references.md](docs/references.md).

## Trademark

Android is a trademark of Google LLC. This project is an independent
open-source project and is not affiliated with or endorsed by Google LLC.

## License

Copyright 2026 synchz. Licensed under the Apache License, Version 2.0. See
[LICENSE](LICENSE) and [NOTICE](NOTICE). The software is provided "as is",
without warranties of any kind.

Skills and agents you copy into your own project remain under this license;
keep the notice when you redistribute them. Code that Claude generates in
your project while following them is yours.
