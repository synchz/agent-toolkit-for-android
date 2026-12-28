# Local development

How to set up, test and change the toolkit itself. This page is for
contributors. If you want to use the toolkit in an Android app, start at the
[README](../README.md) and [installation.md](installation.md) instead.

Branching, review and release rules are in
[CONTRIBUTING.md](../CONTRIBUTING.md). What may enter this public repository
is in [repository-boundaries.md](repository-boundaries.md). Contributors who
work with Claude Code also read `.claude/CLAUDE.md`, the maintainer
instructions for this repository.

## Requirements

- A clone of this repository.
- Python 3.11 or newer. The scripts and tests use the standard library only;
  nothing is installed to run them. CI runs Python 3.11 and 3.13.
- git 2.45 or newer to validate a git checkout and to run the git-backed
  tests. The validator passes `--no-lazy-fetch` to its git reads. An exported
  archive or plain directory needs no git.
- Ruff 0.17.6, for lint only, installed outside this repository, for example
  in a virtual environment: `pip install ruff==0.17.6`. `ruff.toml` refuses
  any other version.

No private repository, account, token, environment variable or network
access beyond the clone is needed. Claude Code is not needed for the local
checks below.

## Setup

```
git clone --branch beta <toolkit-url>
cd agent-toolkit-for-android
```

Contributions start from `beta`; the default branch `main` holds the earlier
version.

Use `py` in place of `python` on Windows if that is how Python is installed.

## Tests

Run from the repository root. Each command must exit 0.

```
python -c "from scripts.test_validate_toolkit import HAS_GIT; raise SystemExit(not HAS_GIT)"
python -m unittest scripts.test_validate_toolkit scripts.test_check_claude_code scripts.test_aat scripts.test_schemas scripts.test_installation_docs scripts.test_live_smoke scripts.test_discovery_workspace scripts.test_discovery_modules scripts.test_discovery_environment scripts.test_discovery_build scripts.test_discovery_sources scripts.test_discovery_test_sources scripts.test_discovery_indicators scripts.test_inspect_project scripts.test_detect scripts.test_init scripts.test_contracts scripts.test_runstore scripts.test_verifier scripts.test_refine scripts.test_worker scripts.test_scheduler scripts.test_worksource scripts.test_review scripts.test_designcheck scripts.test_background scripts.test_devicematrix scripts.test_maintenance scripts.test_release scripts.test_evaluation scripts.test_boundaries scripts.test_devicerunner scripts.test_aat_workflow scripts.test_inventory scripts.test_registry scripts.test_discovery_commands scripts.test_runtime scripts.test_checkpoint scripts.test_orchestrator scripts.test_ui_pipeline scripts.test_packs scripts.test_perfcompare scripts.test_orchestration_patterns scripts.test_specialist_workflows scripts.test_security_audit scripts.test_reliability scripts.test_onboarding_benchmark scripts.test_clarification scripts.test_recorder scripts.test_exporter scripts.test_vibe scripts.test_vibe_acceptance scripts.test_reference_docs scripts.test_studio_config scripts.test_cli_shortcuts scripts.test_feature_docs scripts.test_fast_path scripts.test_ci_templates
python scripts/validate_toolkit.py
python scripts/validate_toolkit.py --format json
python scripts/aat.py security-audit --root .
ruff check --no-cache .
```

- The first command checks that your git supports the validator's read
  options. Without it the git-backed tests skip instead of running.
- The second command is the test suite. To run one module, name only that
  module, for example `python -m unittest scripts.test_aat`.
- The third and fourth commands run the structural validator on this
  repository, in text and in JSON.
- The fifth command is the security audit: the permission manifest, SBOM,
  secret scan and read-only defaults. After changing an agent, skill, command
  or script, run it once with `--write-manifests` and commit the two catalog
  files it rewrites.
- The last command is the lint check.

What each test module covers:

| Module | Covers |
|---|---|
| `scripts.test_validate_toolkit` | The structural validator, with fixture repositories |
| `scripts.test_check_claude_code` | `scripts/check_claude_code.py`, the installed-version check |
| `scripts.test_aat` | The command line `scripts/aat.py`, with a stub `claude` |
| `scripts.test_schemas` | The JSON schemas and their examples under `schemas/` |
| `scripts.test_installation_docs` | The Bash blocks in [installation.md](installation.md), with a stub `claude` and temporary directories, and the consistency of these onboarding pages |
| `scripts.test_live_smoke` | The live smoke runner `scripts/live_smoke.py`, with a stub `claude` |
| `scripts.test_discovery_workspace` | The static discovery core `scripts/discovery_core.py` and Gradle root detection `scripts/discovery_workspace.py`, with the fixture trees under `scripts/fixtures/discovery/` copied to temporary directories, and a source audit of every `scripts/discovery_*.py` |
| `scripts.test_discovery_modules` | Module discovery from the settings file, `scripts/discovery_modules.py`, and the text helpers of `scripts/discovery_core.py`, on the same fixture copies and on settings files written to temporary directories |
| `scripts.test_discovery_environment` | Environment reporting and the support summary, `scripts/discovery_environment.py`: Gradle, Android Gradle Plugin and Kotlin versions with their support levels, on the same fixture copies with plugin declarations built in the test, and on wrapper files written to temporary directories |
| `scripts.test_discovery_build` | Build script and version catalog inventory, `scripts/discovery_build.py`: plugins, module type, Android namespace and SDK levels, and the default version catalog, on the same fixture copies and on build scripts and catalogs written to temporary directories |
| `scripts.test_discovery_sources` | Language and UI indicators, `scripts/discovery_sources.py`: Kotlin and Java file counts, XML layouts and Jetpack Compose per module, on the same fixture copies and on source trees written to temporary directories |
| `scripts.test_discovery_test_sources` | Test source-set inventory, `scripts/discovery_test_sources.py`: unit, instrumented and test fixture source set directories with their Kotlin and Java file counts, and custom `sourceSets` configuration, on the same fixture copies and on source trees written to temporary directories |
| `scripts.test_discovery_indicators` | Dependency injection, persistence and networking indicators, `scripts/discovery_indicators.py`: known libraries declared by plugins, dependency coordinates and version catalog aliases, or imported in sources, per module with evidence, on the same fixture copies and on build scripts and source trees written to temporary directories |
| `scripts.test_security_audit` | `scripts/security_audit.py` and `scripts/redaction.py`: the permission manifest and its drift check, the CycloneDX SBOM, secret detection and redaction, checkpoint and artifact sanitization, permission denial and `aat security-audit`, on fixture toolkits and on this repository |
| `scripts.test_reliability` | `scripts/reliability.py` and `aat reliability-drills`: the process death, interrupted build, corrupt checkpoint, permission denial and install, upgrade and rollback drills, with negative tests that disable one safeguard and expect a reported false pass |
| `scripts.test_onboarding_benchmark` | `scripts/onboarding_benchmark.py` and `aat onboarding-benchmark`: the timing fields and step order of a real run on this repository, the 120 and 300 second budgets with simulated breaches, a failing step, removal of the temporary directory after a pass, a failure and an exception, refusal of a symbolic link to an outside file or directory with nothing copied, the nearest-rank p95, median and cold and warm statistics of a series, `--runs` limits, and the text and JSON output |
| `scripts.test_clarification` | `scripts/clarification.py` and its wiring: question detection, conflicts, the analyzer hook, respondent attribution, answer validation, requirement revision binding of questions, packets and evidence, invalidation, engineering defaults, and the `waiting_for_input` gate of the orchestrator with the stub runtime |
| `scripts.test_recorder` | `scripts/recorder.py` and its wiring: the `run-event` schema, append-only sequence and hash chain, stream copies, deduplication by key across reopening and resume, torn-line quarantine, watermark reconciliation and gap events, tamper detection, failure and repair counts in the run summary, unavailable-field notes, the orchestrator recording with the stub runtime, and the opt-in stream-json tool call capture of `scripts/runtime.py` |
| `scripts.test_exporter` | `scripts/exporter.py`, the public layer of `scripts/redaction.py` and `aat export-run`: redaction of credentials, paths, emails, user names, private identifiers and custom patterns, the fail-closed residual scan, the redaction report, the SHA-256 manifest, the case study summary and an export of a real stub-runtime run |
| `scripts.test_vibe` | `scripts/vibe.py` and `aat vibe`: prompt, Markdown and JSON brief intake in the `new` and `existing` modes, normalization and stable requirement ids, the clarification gate, refusal of automated respondents, attributed owner and delegated architect answers, resume, amendments and replanning, epic ordering and cycle rejection, registry capability selection, traceability, execution through the orchestrator with the stub runtime, recording, export, every action of the command line and the plugin command's read-only pins |
| `scripts.test_vibe_acceptance` | The integrated acceptance suite of Vibe Mode, `scripts/clarification.py`, `scripts/orchestrator.py`, `scripts/recorder.py` and `scripts/exporter.py`: fifteen end-to-end scenarios with the stub runtime and a stub Gradle wrapper, from a complete brief planned without questions to a refused remote export target and unchanged non-Vibe commands, plus checks of [repository-boundaries.md](repository-boundaries.md) and of the `references/` links of skills and packs |
| `scripts.test_reference_docs` | The reference documents REF-001 to REF-003 under [reference-docs/](reference-docs/README.md): each exists, is not empty, holds its required sections and behavior, links only to files that exist, names only `aat` commands and harness functions that exist, and is not installed as an agent; and a reference-integrity check of catalog asset paths, the plugin manifest's agents, pack assets and the relative links and skill `references/` paths of agents, skills, commands, packs, templates and documentation, with a fixture broken one reference at a time |
| `scripts.test_detect` | Automatic project detection, `scripts/detect_project.py` and `aat detect`: the greenfield, single-module, multi-module and unsupported archetypes, Compose, XML View, hybrid and unknown UI stacks, failing-build indicators (missing wrapper script, JAR or properties, wrapper files and `local.properties` that are links or lie under a linked `gradle/` or `gradle/wrapper/` directory, unreadable ones kept apart from missing ones, and a file or directory swapped for a link during detection, missing or conflicting settings files, missing module directories and build files, unresolved catalog aliases, a broken catalog), SDK location hints, the golden path and that every suggested command parses, no process or network use and the tree unchanged, no absolute path, both entry points and the text and JSON formats |
| `scripts.test_studio_config` | `scripts/studio_config.py` and `aat studio-config`: the five presets, text, JSON and well-formed External Tools XML parsed with `xml.etree.ElementTree`, no absolute path or root name in the output, nothing written, only safe standard library imports, and [android-studio.md](android-studio.md) |
| `scripts.test_cli_shortcuts` | `scripts/cli_shortcuts.py` and the intent shortcuts `aat build`, `feature`, `fix` and `check` (DX-04): default build tasks, verifier task refusal, blockers, a fake verifier for `build --execute`, W08 and defect routing of `fix`, feature scope and routes, readiness and boundary checks of `check`, both output formats, usage errors, the project tree unchanged and no process started by the plans |
| `scripts.test_feature_docs` | `scripts/check_feature_docs.py`, the feature docs check of [ci.md](ci.md#feature-docs-check): temporary git repositories with `feat/`, `feature/`, `fix/`, case-variant and `chore/` branches, files under `docs/features/` that are not feature docs (a subdirectory or a non-Markdown file), a missing section, a deleted document, an unresolvable base, and the section check on the committed `docs/features/*.md` and the pull request template |
| `scripts.test_fast_path` | `scripts/fast_path.py` and `aat fast-path` (DX-05): small single-scope requests routed to one installed skill or agent with the invocation and the ranking reasons; escalation for schema and Room migration, multi-module and architecture, security and authentication (also through camelCase and snake_case identifier parts), release and platform upgrade, greenfield, broad-scope, multi-task (also two action clauses joined by "and"), long and unmatched requests, too many or sensitive named files, and a multi-step best match; file counts in digits and number words, compounds and unreadable counts; the file, word and score limits; refused input; text and JSON output, exit codes, and that nothing is written |
| `scripts.test_inspect_project` | The static discovery command, `scripts/inspect_project.py` and `aat inspect`: the golden profiles under `scripts/fixtures/discovery-expected/` compared with the output on every fixture copy, both entry points, provenance of every evidence entry, no absolute path, no process started and the tree unchanged, usage errors, bad roots, a linked root and the text format |
| `scripts.test_init` | The onboarding command, `scripts/init_project.py` and `aat init`: a greenfield directory and a discovery fixture copy, an existing `CLAUDE.md` or `.claude/CLAUDE.md` kept byte for byte with its LF, CRLF or CR line endings and mode, idempotent reruns, the size limit at and past its boundary, `--dry-run` writing nothing in text and JSON and its unified diff, the JSON document, refusal with nothing written of links, hard links, FIFOs, wrong file types, paths that leave the root, broken markers, leftover temporary files, non-UTF-8 or oversized files and the toolkit root, a plan refused after a concurrent edit, a retargeted root link or a substituted parent directory, a report whose actions were edited after the plan (content, path, action, order) refused with nothing written, a `CLAUDE.md` replaced right before the replacement syscall put back on Linux and the rename fallback overwriting such a replacement and reporting success (the documented window), a binding that cannot be reassigned or replaced, a new directory removed when it cannot be opened, and the 0600 temporary file removed on a failed write |

Some passing validator tests print `FAILED: 1 structural error(s)` lines.
They come from fixtures that are meant to fail; the summary line of the run
is what counts.

In a git checkout the validator audits tracked files and untracked files that
are not ignored. A stray untracked file in your working copy can therefore
fail it. See "Common problems" below.

The command line runs the same validator and a prerequisite report:

```
python scripts/aat.py --version
python scripts/aat.py validate --root .
python scripts/aat.py doctor --root .
python scripts/aat.py inspect --root PATH
```

`inspect` reads an Android project at `PATH` and prints its static profile;
nothing is run or written. `doctor` runs `claude --version` once if `claude` is on PATH. See
[cli.md](cli.md).

CI and what it runs are described in [ci.md](ci.md). Passing CI shows that
the files are structurally valid, nothing more.

## Checks that need Claude Code

These are maintainer checks. They are not part of the local suite and never
run in CI.

- `claude plugin validate . --strict`, from the repository root. Its result is
  recorded in [verification/plugin-manifest.md](verification/plugin-manifest.md).
- The live smoke runner. `python scripts/live_smoke.py` without options prints
  the plan and the limits and starts no process. A live run needs `--toolkit`,
  `--expect-revision`, `--evidence-dir` and `--live`, a signed-in Claude Code,
  and makes model calls that cost money. It refuses to run when the `CI`
  environment variable is set. The evidence it writes is private; see
  [repository-boundaries.md](repository-boundaries.md). No live run is
  recorded under `docs/verification/` yet.
- The planning-only procedure in
  [verification/smoke-test-architecture.md](verification/smoke-test-architecture.md).
  It is prepared and has not been run.

## Evidence levels

Every document and report keeps three levels apart: structurally valid (the
validator passes), exercised in Claude (a real Claude Code session discovered
and invoked the asset) and verified in Android (a consumer project built with
the asset ran). Never report a higher level from evidence of a lower one. The
current state of each asset is in [status.md](status.md).

## First task

Run the local checks on a platform that has no record yet, and write down the
result.

Every recorded run of the current suite and validator is on Linux, with
Python 3.11 and 3.13 (see [compatibility.md](compatibility.md)). The only
Windows record, [verification/bootstrap.md](verification/bootstrap.md), is
from before the Python 3.11 minimum and most of the current tests. macOS,
current Windows and Python 3.12 have no record. The task needs only a clone,
Python and git, and no Claude Code session:

1. On macOS or Windows, or with Python 3.12, run every command under "Tests"
   above in a fresh clone.
2. Note the operating system, the Python and git versions, the commit
   (`git rev-parse HEAD`), each command and its exit code.
3. If a command fails, open an issue with that information. If all pass,
   propose a change that adds the result to [compatibility.md](compatibility.md)
   with the commit it ran on.

After that, two open items need Claude Code: `claude plugin details` reports
Agents (0) while discovery names the agent (see
[verification/plugin-distribution.md](verification/plugin-distribution.md)),
and the agent's skill preload inside a plugin (case P3 in
[compatibility.md](compatibility.md)) has not been run.

## Common problems

- **The validator fails on files you did not add.** It audits untracked files
  that are not ignored. Move or delete stray files, or run the validator on a
  fresh clone.
- **AAT-STRUCT-002, or the git check exits 1.** Your git is older than 2.45 or
  cannot read the checkout. Update git. Git-backed tests skip without a
  suitable git, so a green suite without the git check proves less.
- **Ruff refuses to run.** `ruff.toml` requires exactly 0.17.6. Install that
  version in a virtual environment.
- **`aat doctor` exits 3.** A required prerequisite is MISSING, UNSUPPORTED or
  UNKNOWN; read the line for each check. See [cli.md](cli.md).
