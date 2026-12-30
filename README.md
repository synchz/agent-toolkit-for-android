# Agent Toolkit for Android

Claude Code skills, agents, plugin commands and a standard-library Python
CLI (`aat`) for Android developers. It helps you start a new Kotlin app,
add features to an existing one, and fix, review or improve it, with
deterministic checks and honest records of what was actually verified.

New here? Read the [Quickstart](#quickstart), then the
[user guide](docs/user-guide.md), which walks through installation, the main
workflows, commands, skills and agents, configuration and troubleshooting.

Contents:

- [Status](#status) - what has been verified, and at which level
- [Quickstart](#quickstart) - install, the first command and its output
- [Golden paths](#golden-paths) - a new app, a new feature, a fix or review
- [Explore the toolkit](#explore-the-toolkit) - commands, workflows, assets
  and the full catalog
- [Compatibility](#compatibility) and [Security and trust](#security-and-trust)
- [Documentation](#documentation) - user guide, guides and reference, and
  contributor pages; the [documentation index](docs/README.md) lists every
  page
- [Demonstration app](#demonstration-app), [Limitations](#limitations) and
  [Roadmap](#roadmap)

## Status

Version `0.2.0` is the feature-frozen stable release described here. This
file does not record whether it is published; the `v0.2.0` tag and its
GitHub Release do. Every asset passes the structural validator. In the December 2026 validation campaign every agent
and skill was exercised in a Claude Code session, and apps built with them
compiled and passed their JVM tests; emulator evidence is project level only,
and this repository records no passed physical-device release test
([record](docs/verification/validation-campaign.md)).

| Level | Meaning | Current state |
|---|---|---|
| Structurally valid | The files exist and pass the structural validator | Every agent, skill, command and pack asset |
| Exercised in Claude | A real Claude Code session discovered and invoked the asset | All 64 canonical agents and skills, and the 151 aliases through their canonical asset, on Claude Code 2.1.332 with bypassed permission prompts; the three reference documents were not followed in a session ([campaign record](docs/verification/validation-campaign.md), [skill record](docs/verification/skill-architecture-selection.md), [agent record](docs/verification/agent-architect-readonly.md)) |
| Consumer project | Code produced with the asset built and its JVM tests passed | Field Notes, a new app, and five companion lab projects built with Gradle and passed JVM or Robolectric tests through `aat verify`; Focus Garden's own tests ran as a baseline ([record](docs/verification/validation-campaign.md)) |
| Verified in Android | A consumer project produced with the asset built and ran on an emulator or device | Not reached for any single capability. Project level only: the Focus Garden emulator gate (API 26, 34 and 36) and the device runner's connected tests on API 34 ([record](docs/verification/device-runner-emulator.md)), and an owner smoke check of Focus Garden on a phone with no recorded details. No result of the physical-device release test is recorded in this repository |
| Planned | Not started | See [docs/roadmap.md](docs/roadmap.md) |

Details, pending checks and the evidence for each asset are in
[docs/status.md](docs/status.md).

## Quickstart

Prerequisites: Claude Code, git, Python 3.11 or newer and an Android app
repository (new or existing). Only Claude Code 2.1.332 on Linux has been
tested; see [docs/compatibility.md](docs/compatibility.md).

1. Clone the toolkit:

   ```
   git clone https://github.com/synchz/agent-toolkit-for-android.git
   ```

   This checks out the default branch, `main`. For a long-term installation
   you may want to pin a reviewed commit with `git checkout <commit>` in the
   clone.

   The default branch is the stable installation target. If the clone of
   `main` has no `.claude-plugin/plugin.json` or `scripts/aat.py`, version
   0.2.0 has not reached `main`; to preview it, clone `beta` and pin a
   reviewed commit instead:

   ```
   git clone --branch beta https://github.com/synchz/agent-toolkit-for-android.git
   cd agent-toolkit-for-android
   git checkout <commit>
   ```

2. In your Android app repository, start Claude Code with the toolkit loaded
   for this session, using the absolute path of the clone:

   ```
   claude --plugin-dir /abs/path/to/agent-toolkit-for-android
   ```

3. Run `/agent-toolkit-for-android:start` (or
   `/agent-toolkit-for-android:doctor` to check prerequisites first) and
   describe your Android task in plain language.

`--plugin-dir` loads the plugin for one session only and changes no settings
file. Loading it was observed on Claude Code 2.1.332
([docs/compatibility.md](docs/compatibility.md)); the `aat` commands behind
`start` and `doctor` are covered by a smoke test without Claude. Each of the
11 plugin commands ran in a Claude Code session in the validation campaign,
on Claude Code 2.1.332 with bypassed permission prompts
([docs/verification/validation-campaign.md](docs/verification/validation-campaign.md));
a run in the default permission mode is not recorded. For daily work,
install the toolkit persistently as a local plugin, following
"Plugin install (local clone)" in [docs/installation.md](docs/installation.md).

### What to expect

`/agent-toolkit-for-android:start` runs `aat start`, a read-only report, on
your project. You can run the same report from a terminal; there is no `aat`
on your `PATH`, so give the script path:

```
python3 /path/to/agent-toolkit-for-android/scripts/aat.py start --root <your-app>
```

![Terminal output of aat start on a sample project: the toolkit version, the core-android pack installed, the specialist pack optional and off, tool checks with Java and the Android SDK missing, two Gradle modules found, suggested next steps, and a final line saying nothing was changed and no build was run](docs/images/terminal-aat-start-sample-project.svg)

*`aat start` on a small sample Gradle project, `demo-app`. The `next` lines
suggest the first capability to use. The output depends on your machine and
project: here Java and the Android SDK were not installed, so they are
reported as MISSING.*

`python3 scripts/aat.py doctor --root .` in the clone checks the
prerequisites; exit code 3 means a required one is missing:

![Terminal output of aat doctor: Python, platform, root, git and claude are OK; the Android SDK and Java are MISSING but not required; the summary reports 0 required prerequisites not met](docs/images/terminal-aat-doctor.svg)

*`aat doctor` in the toolkit clone. The lines depend on your machine; Java
and the Android SDK are needed to build an app, not to run the toolkit.*

More output, with an explanation of each line, is in the
[user guide](docs/user-guide.md#quick-start).

A good first task on a new or early-stage app is the architecture skill:

```
/agent-toolkit-for-android:android-select-architecture . <your-first-feature-name>
```

After a manual copy the command is `/android-select-architecture`. Review
the architecture decision Claude writes before you let it change anything.
If something does not work, see
[docs/troubleshooting.md](docs/troubleshooting.md). Copy-paste prompts for
common tasks are in [docs/starter-prompts.md](docs/starter-prompts.md).

## Golden paths

1. **Build a new Android app (Vibe Mode).** Describe the product.
   `/agent-toolkit-for-android:vibe "<product prompt>"` previews the
   requirements, the business questions and the multi-epic plan without
   writing anything, and `/agent-toolkit-for-android:vibe status <run-dir>`
   reports a run. The full lifecycle runs from a terminal in the app
   repository, with the toolkit script given by its quoted absolute path
   and `--project-root .` pointing at the app. The first step is
   `vibe start`, which by default stops once the plan is ready and uses the
   stub runtime:

   ```
   python3 "/absolute/path/to/agent-toolkit-for-android/scripts/aat.py" vibe start --project-root . --run-dir ../vibe-run --prompt "<product prompt>"
   ```

   To execute the plan with real Claude Code sessions when no business
   question is open, add `--runtime claude --live --execute` to `vibe start`.
   When questions stop the run in `waiting_for_input`, answer them and
   resume:

   ```
   python3 "/absolute/path/to/agent-toolkit-for-android/scripts/aat.py" vibe status --run-dir ../vibe-run
   python3 "/absolute/path/to/agent-toolkit-for-android/scripts/aat.py" vibe answer --run-dir ../vibe-run --question-id <id> --answer "<text>" --respondent owner:product-owner --role owner
   python3 "/absolute/path/to/agent-toolkit-for-android/scripts/aat.py" vibe resume --run-dir ../vibe-run --project-root . --execute --runtime claude --live
   ```

   See [docs/vibe-mode.md](docs/vibe-mode.md).
2. **Add a feature to an existing Android app.** Run
   `/agent-toolkit-for-android:start` in the app, then ask for the feature.
   The feature planner, feature vertical slice, UI engineering, data and
   wiring assets plan it layer by layer, each step with a check.
3. **Fix, review or improve an existing Android app.** Paste a crash, a
   failing Gradle log or a diff. The code fixer, build resolver, reviewer,
   security reviewer and performance reviewer agents report findings and
   proposed fixes; they read only and edit nothing.

## Explore the toolkit

The catalog is large, so it is described in four levels. Start at level 1;
go further only when you need to.

### Level 1: five entry commands and three golden paths

| Command | What it does |
|---|---|
| `/agent-toolkit-for-android:start` | Read-only first step: installed packs, missing tools, project facts and a suggested first capability |
| `/agent-toolkit-for-android:doctor` | Prerequisites, tool versions and operating system support, without changing anything |
| `/agent-toolkit-for-android:find` | Ranked search of the capabilities by problem, synonym, name, alias or platform |
| `/agent-toolkit-for-android:vibe` | Vibe Mode preview of a product prompt or brief, or the status of a run |
| `/agent-toolkit-for-android:help` | The commands, discovery, aliases and evidence levels |

The golden paths are listed above. The other plugin commands are `agents`,
`skills`, `inspect`, `ui`, `ui-test` and `visual-diff`.

### Level 2: core workflows and packs

- **Architecture and modules**: architecture selection, modularization,
  Gradle build structure.
- **Features**: feature planning, vertical slices, Compose and XML UI from a
  screen contract, data layer, dependency injection, navigation.
- **Verification**: unit, Robolectric and instrumentation tests, UI
  interaction and accessibility gates, visual diffs, sealed Gradle evidence
  through `aat verify`.
- **Recovery and review**: crash triage, Gradle build recovery, code,
  architecture, security, performance and release-readiness review.
- **Orchestration**: `aat orchestrate` runs a plan of tasks in isolated
  worktrees within budgets; see [docs/orchestration.md](docs/orchestration.md).
- **Optional pack**: `pack-specialist-devices` (Wear OS, Glance widgets,
  Android TV, Android Auto, Android XR, foldables), off by default and enabled
  per project; see [docs/packs.md](docs/packs.md).

### Level 3: canonical assets and compatibility aliases

The toolkit has 268 cataloged public surfaces: 64 canonical agents and
skills, 151 compatibility aliases, 18 commands (11 plugin commands and 7
`aat vibe` subcommands), 20 orchestration patterns (8 pattern engines and 12
orchestrator behaviours), 12 harness components and 3 reference documents.
The capability inventory, `catalog/capability-inventory.v1.json`, holds the
218 agent, skill and reference document entries, as
`python3 scripts/aat.py inventory` reports:

- **64 canonical assets**: 17 agents (16 core and 1 in the pack) and 47
  skills (43 core and 4 in the pack). These are the files that exist.
- **151 compatibility aliases**: 28 agent IDs and 123 skill IDs from the
  original requirement list, each consolidated into a canonical asset and
  still resolvable by `aat find` and `aat show`.
- **3 reference documents**: REF-001 to REF-003.

Outside the inventory are the 18 commands, 20 orchestration patterns and 12
harness components. Use the canonical names; an alias prints a notice naming
its canonical asset.

Experimental in this release candidate (issue #50): on-device AI with ML Kit
GenAI on AICore and Gemini Nano, LiteRT and LiteRT-LM, and the Wear OS,
Glance widget, Android TV, Android Auto, Android XR and foldable guidance.
They were built and unit tested in companion labs only; no model ran on a
device and no specialist hardware was used. The specialist pack is disabled
by default. Kotlin Multiplatform, Apple platforms and backend services are
outside the Android-only scope of this release candidate.

### Level 4: full catalog and CLI reference

- [docs/cli.md](docs/cli.md) - every `aat` command.
- [docs/demo-walkthrough.md](docs/demo-walkthrough.md) - a reproducible
  terminal walkthrough from `doctor` to `release-readiness` on a sample
  project.
- `python3 scripts/aat.py find --all` - the full catalog, with routing
  summaries; `aat agents` and `aat skills` list each kind.
- [catalog/](catalog/README.md) - the inventory, the routing metadata, the
  discovery benchmark, the permission manifest and the SBOM.
- The capability table below, with the evidence for each group.

| Asset | Type | Inputs | Output | Evidence |
|---|---|---|---|---|
| [`android-select-architecture`](.claude/skills/android-select-architecture/SKILL.md) | Skill | Project path, app/package name, first feature name and scope, existing files, environment, preferences | Inspection summary, recorded architecture decision, module scaffold, check results, open gaps | Structural validation; invoked through the local plugin up to the decision, no scaffold or build ([record](docs/verification/skill-architecture-selection.md)) |
| [`android-architect`](.claude/agents/android-architect.md) | Agent (read-only) | A recommend or review request, project path, feature names | Recommended boundaries or review findings, trade-offs, checks for the caller to run | Structural validation; invoked through the local plugin, read-only, no application file changed in the tested workspaces ([record](docs/verification/agent-architect-readonly.md)). Not a sandbox |
| [`ui-from-image`](.claude/skills/ui-from-image/SKILL.md), [`android-ui-engineering`](.claude/skills/android-ui-engineering/SKILL.md), [`jetpack-compose`](.claude/skills/jetpack-compose/SKILL.md), [`compose-ui-testing-patterns`](.claude/skills/compose-ui-testing-patterns/SKILL.md), [`android-accessibility`](.claude/skills/android-accessibility/SKILL.md), [`mobile-verification`](.claude/skills/mobile-verification/SKILL.md) | Skills | A Figma node or export, screenshot, description, existing Compose or XML screen, wireframe, or a mix; test results; reference images | A screen contract, a screen plan in its own toolkit, interaction and accessibility tests, visual diff and device verification reports | Structural validation; exercised in Claude Code sessions in the validation campaign ([campaign](docs/verification/validation-campaign.md)); not verified on an emulator or device for these skills ([record](docs/verification/ui-pipeline.md)) |
| [`ui-impl`](.claude/agents/ui-impl.md), [`ui-test-writer`](.claude/agents/ui-test-writer.md), [`test-engineer`](.claude/agents/test-engineer.md) | Agents (read-only) | A ready screen contract, a screen, or test and device evidence | An implementation plan, proposed tests and an `aat ui-test` request, or a verification review with the physical-device gap | Structural validation; exercised in Claude Code sessions in the validation campaign ([campaign](docs/verification/validation-campaign.md)); not verified on an emulator or device |
| [`ui_pipeline.py`](scripts/ui_pipeline.py) | `aat ui`, `ui-test`, `visual-diff` and plugin commands of the same names | A JSON request or spec and the project's files | A screen contract with provenance, UI gate verdicts for T03 to T08, visual diff verdicts and held baseline updates | Fixture tests on plain data and generated PNG files ([docs/cli.md](docs/cli.md#ui-pipeline)) |
| Core Android specialists: 12 agents ([`android-build-resolver`](.claude/agents/android-build-resolver.md), [`android-code-fixer`](.claude/agents/android-code-fixer.md), [`android-developer`](.claude/agents/android-developer.md), [`android-release-engineer`](.claude/agents/android-release-engineer.md), [`android-reviewer`](.claude/agents/android-reviewer.md), [`android-security-reviewer`](.claude/agents/android-security-reviewer.md), [`data-impl`](.claude/agents/data-impl.md), [`feature-planner`](.claude/agents/feature-planner.md), [`mobile-performance-reviewer`](.claude/agents/mobile-performance-reviewer.md), [`room-migration-planner`](.claude/agents/room-migration-planner.md), [`unit-test-writer`](.claude/agents/unit-test-writer.md), [`wiring-impl`](.claude/agents/wiring-impl.md)) and 33 skills in [`.claude/skills/`](.claude/skills/) for build recovery, migrations, performance, architecture and modularization, offline-first data, dependency injection, security, networking, debugging, testing and release readiness | Agents (read-only) and skills | A request, the project's files, a build log or measurements | Findings, ordered plans and proposed code, each with the commands that verify it | Structural validation; all exercised in Claude Code sessions in the validation campaign, read-only on Focus Garden or in sessions that built a companion project whose JVM tests passed ([campaign](docs/verification/validation-campaign.md)); not verified on an emulator or device per capability ([record](docs/verification/packs-and-specialists.md)). Every remaining requirement ID from AG-001 to AG-052 and SK-001 to SK-186 maps to one of these assets or to a pack asset, overlapping names consolidated with their names still resolvable |
| [Optional pack](docs/packs.md) in [`packs/`](packs/): `pack-specialist-devices` (Wear OS, Glance widgets, Android TV, Android Auto, Android XR, foldables) | 1 agent and 4 skills outside the plugin, off by default | `aat packs enable pack-specialist-devices --root <project>` | The pack's agent and skills copied into the project's `.claude/`, with W14 isolation of credentials, variables and build directories | Fixture tests; in one Claude session all 5 were listed after enabling and the agent was invoked; built and unit tested in a companion lab ([campaign](docs/verification/validation-campaign.md)). Experimental: not verified on any device ([record](docs/verification/packs-and-specialists.md)) |
| [`perfcompare.py`](scripts/perfcompare.py), [`specialist_workflows.py`](scripts/specialist_workflows.py), [`orchestration_patterns.py`](scripts/orchestration_patterns.py) | `aat perf-record`, `perf-compare`, `workflow-plan`, `pattern` | Measurement sets, a build log, a migration or performance input, a pattern spec | The T09 verdict with environment mismatch flags; W08, W09, W10 and W14 plans; P1 and P2 pattern records and model tier decisions | Fixture tests on made-up data; nothing measured, built or run ([docs/cli.md](docs/cli.md#performance-comparison)) |
| [`validate_toolkit.py`](scripts/validate_toolkit.py) | Maintainer script | Toolkit root | Exit 0 or a list of structural errors | Fixture tests ([record](docs/verification/structural-validator.md)) |
| [`aat.py`](scripts/aat.py) | Command line | Toolkit root, or an Android project for `inspect` | Validator result, a prerequisite report, or a static project profile | Fixture tests with a stub `claude` ([docs/cli.md](docs/cli.md)) |
| [Plugin commands](commands/) | `/agent-toolkit-for-android:start`, `doctor`, `help`, `find`, `agents`, `skills`, `inspect` | A problem statement, name or project path | The output of the matching read-only `aat` command | Structural validation and a clean-workspace smoke test without Claude; each of the 11 plugin commands run in a Claude Code session in the validation campaign ([campaign](docs/verification/validation-campaign.md), [docs/cli.md](docs/cli.md#discovery)) |
| [`registry.py`](scripts/registry.py) | Capability discovery | A problem statement, name, alias or filters | Ranked short routing summaries; full instructions only for a selected capability; alias and migration notices | Fixture tests and a 62-prompt deterministic benchmark ([docs/cli.md](docs/cli.md#discovery)) |
| [`inspect_project.py`](scripts/inspect_project.py) | Static discovery | Android project directory | One project profile, JSON or text; nothing is run or written | Fixture tests with golden profiles; not exercised in Claude, not verified on an Android project ([docs/cli.md](docs/cli.md)) |
| JSON schemas (`schemas/`) | Output contracts | Validator, `aat doctor` and `aat inspect` JSON output | Draft 2020-12 schemas with examples | Contract tests ([docs/schemas.md](docs/schemas.md)) |
| [`orchestrator.py`](scripts/orchestrator.py) | `aat orchestrate` and run control | A project, a JSON plan of tasks, a mode, the stub or (with `--live`) the Claude Code runtime | Verified patches from isolated worktrees, digest-bound approvals, a redacted run record outside the project | Stub tests; live Claude runs on an Android-shaped fixture, not on a buildable app ([docs/orchestration.md](docs/orchestration.md), [record](docs/verification/live-orchestration.md)) |
| [`vibe.py`](scripts/vibe.py) | `aat vibe start`, `preview`, `answer`, `resume`, `amend`, `status`, `export` and the plugin command `vibe` (preview and status only) | A product prompt or a Markdown or JSON brief, `new` or `existing` project mode, owner and delegated architect identities, a preset | Normalized requirements with stable ids and MVP boundaries, business questions that pause the run until the owner or a delegate answers, a dependency-ordered multi-epic plan with skills and agents per task, `requirements-traceability.json`, one orchestrated run of the plan, a recording and a public-safe export | Stub-runtime tests, including a multi-epic plan run to completion through the orchestrator on an Android-shaped fixture; the plugin command `vibe` and `aat vibe preview` run in a Claude Code session and the other subcommands run end to end on Focus Garden and Field Notes in the validation campaign ([campaign](docs/verification/validation-campaign.md)); not verified on an emulator or device ([docs/vibe-mode.md](docs/vibe-mode.md)) |
| [`recorder.py`](scripts/recorder.py), [`exporter.py`](scripts/exporter.py) | Run recording and `aat export-run` | An orchestrated run; for export, its run id and optional names, values and patterns to redact | An append-only private recording of events, clarifications, specialist runs, verification runs and issues with a run summary; a redacted local export bundle with a redaction report, a SHA-256 manifest and a case study summary | Stub tests only; no live run recorded or exported ([docs/recording-and-export.md](docs/recording-and-export.md)) |
| [Reference documents](docs/reference-docs/README.md): [`mobile-compactor`](docs/reference-docs/mobile-compactor.md), [`mobile-pattern-extractor`](docs/reference-docs/mobile-pattern-extractor.md), [`mobile-verifier`](docs/reference-docs/mobile-verifier.md) | Coordinator procedures for the main session, not agents or skills; `aat show REF-001` prints one | A long session or run, accepted changes, or acceptance criteria with their evidence | A handoff summary with open decisions, constraints, the last verified checkpoint and the next safe operation; a candidate rule with trigger, transformation, counterexample, scope and evidence; a criterion-to-evidence map with stale evidence and unmet prerequisites flagged | Structural validation and contract tests only; not exercised in Claude, not verified in Android |
| [`security_audit.py`](scripts/security_audit.py), [`reliability.py`](scripts/reliability.py), [`eval_harness.py`](scripts/eval_harness.py) | `aat security-audit`, `reliability-drills`, `eval-scorecard`, `release-readiness` | The toolkit root | Permission manifest and SBOM checks, secret and privacy scans; five failure drills with zero false passes; a 13-dimension baseline and toolkit comparison; automated release gates with the manual gates listed and publication always stopped | Tests and local runs on this repository; no device, signing or publication ([SECURITY.md](SECURITY.md), [scorecard](docs/verification/evaluation-scorecard.md), [readiness](docs/verification/release-readiness-report.md)) |
| [`live_smoke.py`](scripts/live_smoke.py) | Maintainer script, opt-in | A toolkit clone and revision, `--live` | Pass or fail per check, redacted private evidence | Stub tests only; no live run recorded ([docs/development.md](docs/development.md)) |

Use `--format json` for machine-readable validator output; see [docs/validator-rules.md](docs/validator-rules.md).
Run `python scripts/aat.py validate --root .` or `doctor --root .` from a terminal, or `inspect --root PATH` on an Android project; see [docs/cli.md](docs/cli.md).
Run `python scripts/aat.py find <problem>` to search the capability catalog, or `start --root PATH` for a read-only first step.

## Compatibility

- Claude Code plugin; tested on Claude Code 2.1.332, Linux, local plugin
  scope. Claude Code only: no adapters for other assistants.
- Python 3.11 or newer; the scripts use the standard library only, with no
  third-party runtime dependency.
- The optional pack is not part of the plugin and is copied into a project
  only on request.
- Details and what was not run: [docs/compatibility.md](docs/compatibility.md).

## Security and trust

- [SECURITY.md](SECURITY.md) - how to report a vulnerability, supported
  versions, read-only defaults, local-first privacy and non-goals.
- [docs/security/threat-model.md](docs/security/threat-model.md) - assets,
  trust boundaries and controls for SEC-01 to SEC-14.
- [catalog/permission-manifest.v1.json](catalog/permission-manifest.v1.json)
  and [catalog/sbom.cdx.json](catalog/sbom.cdx.json) - every component with
  its digest and declared permissions, and a CycloneDX SBOM;
  `python3 scripts/aat.py security-audit --root .` fails on any drift.
- CI workflows pin every action to a full commit SHA and run CodeQL, Bandit,
  gitleaks and OpenSSF Scorecard alongside the validator and the audit.
- The permission manifest and the Markdown instructions are auditable
  declarations, not an OS sandbox. Claude Code's permission prompts and your
  operating system decide what a session can actually do.
- An independent external security audit has not been completed.

[docs/security.md](docs/security.md) has the boundary matrix, permission
guidance, release verification and an evaluation guide for teams.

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

- [docs/user-guide.md](docs/user-guide.md) - the user guide: install, quick
  start, workflows, commands, skills and agents, configuration,
  troubleshooting and frequently asked questions.
- [docs/README.md](docs/README.md) - an index of every documentation page.
- [docs/plugin-commands.md](docs/plugin-commands.md) - the eleven plugin
  commands and their terminal equivalents.
- [docs/installation.md](docs/installation.md) - session-only trial,
  persistent local plugin install, manual copy, conflict handling, upgrade,
  rollback and removal.
- [docs/starter-prompts.md](docs/starter-prompts.md) - copy-paste prompts by
  task.
- [docs/android-studio.md](docs/android-studio.md) - Android Studio terminal
  workflows, External Tools import and keybindings (`aat studio-config`).
- [templates/consumer-claude-guidance.md](templates/consumer-claude-guidance.md) -
  a section to merge into your app's existing `CLAUDE.md`. Do not replace your
  file with it, and do not copy this repository's `.claude/CLAUDE.md`, which
  is for toolkit maintainers.
- [docs/ci-templates.md](docs/ci-templates.md) - GitHub Actions, GitLab CI
  and Jenkins templates that run the deterministic `aat` checks in your
  Android project; [templates/README.md](templates/README.md) lists every
  template.
- [docs/compatibility.md](docs/compatibility.md) - supported and tested
  versions and platforms.
- [docs/troubleshooting.md](docs/troubleshooting.md) - common problems.
- [docs/security.md](docs/security.md) - what the toolkit does and does not
  protect against; [SECURITY.md](SECURITY.md) says how to report a
  vulnerability.
- [docs/architecture.md](docs/architecture.md) - how the parts fit together.
- [docs/cli.md](docs/cli.md) - the `aat` command line.
- [docs/vibe-mode.md](docs/vibe-mode.md) - Vibe Mode: from a product prompt
  or brief to clarified requirements, a traced multi-epic plan and an
  orchestrated run.
- [docs/packs.md](docs/packs.md) - the optional specialist devices pack
  (Wear OS, Glance widgets, Android TV, Android Auto, Android XR, foldables),
  its isolation rules and how to enable it.
- [docs/reference-docs/](docs/reference-docs/README.md) - reference
  documents for the main session: session compaction, pattern extraction and
  verification coordination over the existing harness.
- [docs/roadmap.md](docs/roadmap.md) - what is planned after the release
  candidate.

For contributors:

- [CONTRIBUTING.md](CONTRIBUTING.md) - branching, review and release rules.
- [docs/development.md](docs/development.md) - requirements, setup, the test
  commands and the first task for a new contributor.
- [docs/ci.md](docs/ci.md) - the CI and security workflows and the pinned
  tool versions.
- [docs/repository-boundaries.md](docs/repository-boundaries.md) - what
  belongs in this public repository and what stays private.
- `.claude/CLAUDE.md` - instructions for maintainers working on this
  repository with Claude Code.

## Demonstration app

[Focus Garden](https://github.com/synchz/focus-garden-android) is the
separate onboarding demonstration app. The device runner workflow builds it
and runs its connected tests on an API 34 emulator
([record](docs/verification/device-runner-emulator.md)); it has not been
run on a physical device through the toolkit. Three of its screens, from an
API 34 emulator in its CI, are shown in the
[user guide](docs/user-guide.md#the-demonstration-app), loaded from the
screenshots published in the Focus Garden repository; they illustrate the
app and are not device evidence for any toolkit capability.

## Limitations

- Apps built with the toolkit compiled and passed JVM or Robolectric tests,
  but no capability has its own emulator or physical-device run, and no
  result of the physical-device release test is recorded in this repository.
- Android verification recorded here is emulator only. On-device AI and
  specialist hardware checks (Wear OS, TV, Auto, XR, foldables) remain open
  and need real hardware.
- The Claude Code sessions of the validation campaign used bypassed
  permission prompts; a run in the default permission mode is pending. The
  reference documents have not been followed in a session.
  [docs/status.md](docs/status.md) lists the evidence per asset.
- Tested on Claude Code 2.1.332, Linux, local plugin scope only. Other
  versions, macOS, Windows, user and project scope and a remote marketplace
  have not been run.
- Discovery after a manual copy has not been run, and the PowerShell install
  blocks have not been run.
- The agent's preload of the skill inside a plugin (case P3 in
  [docs/compatibility.md](docs/compatibility.md)) has not been run.
- Each Claude scenario was run once; results may vary between runs.
- The validator checks structure, metadata, local links and the publishable
  file set. It says nothing about instruction quality or Android correctness.
- An independent external security audit has not been completed.
- No hooks are shipped.

What each record did not run is listed in its "Not run" or limits section;
the records are linked from [docs/status.md](docs/status.md).

## Roadmap

The release candidate is feature-frozen. The planned post-release developer
experience work, DX-01 to DX-08, is listed in
[docs/roadmap.md](docs/roadmap.md). Only DX-02 (`aat init`), DX-05
(fast-path routing, `aat fast-path`), DX-06 (the Android Studio presets),
DX-07 (the CI drop-in templates) and the part of DX-04 its row names are
implemented; the rest is not.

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
