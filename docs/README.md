# Documentation index

Every page of the Agent Toolkit for Android documentation, grouped by who
reads it. New users start with the [user guide](user-guide.md); the
[README](../README.md) has the overview, the status table and the quickstart.

## For users

Start here:

- [user-guide.md](user-guide.md) - install, quick start, the main workflows,
  commands, skills and agents, configuration, troubleshooting and frequently
  asked questions.
- [installation.md](installation.md) - session-only trial, persistent local
  plugin install, manual copy, `aat init`, conflict handling, update,
  rollback and removal.
- [starter-prompts.md](starter-prompts.md) - copy-paste prompts by task.
- [demo-walkthrough.md](demo-walkthrough.md) - a reproducible terminal
  walkthrough from `doctor` to `release-readiness` on a sample project.
- [troubleshooting.md](troubleshooting.md) - common problems and fixes.
- [compatibility.md](compatibility.md) - tested Claude Code, Python, git and
  operating system versions, and what was not run.

Workflows and features:

- [vibe-mode.md](vibe-mode.md) - from a product prompt or brief to
  requirements, business questions, a multi-epic plan and an orchestrated
  run.
- [clarification.md](clarification.md) - how business questions pause a run
  and who may answer them.
- [orchestration.md](orchestration.md) - `aat orchestrate`: plans of tasks run
  through specialists in isolated worktrees.
- [packs.md](packs.md) - the optional specialist devices pack and how to
  enable it.
- [android-studio.md](android-studio.md) - Android Studio terminal workflows
  and External Tools presets.
- [ci-templates.md](ci-templates.md) - GitHub Actions, GitLab CI and Jenkins
  templates for your Android project.
- [baseline.md](baseline.md) - getting a known starting point for an app.
- [recording-and-export.md](recording-and-export.md) - run recordings and
  public-safe exports.
- [security.md](security.md) - what the toolkit does and does not protect
  against, permission guidance and release verification.
- [status.md](status.md) - the evidence level each asset has reached.
- [roadmap.md](roadmap.md) - what is planned after the release candidate.

## Reference

- [cli.md](cli.md) - every `aat` command, option and exit code.
- [plugin-commands.md](plugin-commands.md) - the eleven plugin commands.
- [architecture.md](architecture.md) - how the parts fit together;
  [architecture/module-boundaries.md](architecture/module-boundaries.md) -
  module boundaries.
- [schemas.md](schemas.md) - the versioned JSON output schemas.
- [contracts.md](contracts.md) - the versioned records of the delivery loop.
- [validator-rules.md](validator-rules.md) - every rule of the structural
  validator.
- [reference-docs/](reference-docs/README.md) - reference documents for the
  main session: compaction, pattern extraction and verification
  coordination.
- [security/threat-model.md](security/threat-model.md) - assets, trust
  boundaries and controls.
- [references.md](references.md) - the sources the toolkit relies on.
- Component pages: [verifier.md](verifier.md), [worker.md](worker.md),
  [review.md](review.md), [refinement.md](refinement.md),
  [scheduling.md](scheduling.md), [work-sources.md](work-sources.md),
  [design-checks.md](design-checks.md), [device-matrix.md](device-matrix.md),
  [device-runner.md](device-runner.md), [background-sync.md](background-sync.md),
  [maintenance.md](maintenance.md), [release-watch.md](release-watch.md) and
  [evaluation.md](evaluation.md).
- [../catalog/README.md](../catalog/README.md) - the capability catalog files.
- [../templates/README.md](../templates/README.md) - the text and CI
  templates a consumer copies.

## For contributors and maintainers

- [CONTRIBUTING.md](../CONTRIBUTING.md) - branching, review and release
  rules.
- [development.md](development.md) - requirements, setup, the test commands
  and the first task for a new contributor.
- [ci.md](ci.md) - the CI and security workflows and pinned tool versions.
- [repository-boundaries.md](repository-boundaries.md) - what belongs in this
  public repository and what stays private.
- Architecture decision records in `decisions/`:
  [001](decisions/001-toolkit-and-consumer-separation.md), toolkit and
  consumer app as separate repositories, and
  [002](decisions/002-contract-driven-specialist-orchestration.md),
  contract-driven specialist orchestration, planned for `v0.3.0`.
- [features/](features/README.md) - one feature document per change, with
  its acceptance criteria and evidence.
- [verification/](verification/validation-campaign.md) - verification
  records; [status.md](status.md) links each one. The validation campaign
  record is the main one.
- [verification/specialist-orchestration.md](verification/specialist-orchestration.md) -
  the ORCH-06 specialist orchestration campaign: native and headless Claude
  Code sessions, the single-agent and multi-agent benchmark, and the blocked
  API 34 emulator checks.
- [../CHANGELOG.md](../CHANGELOG.md) - notable changes.

## Images

`images/` holds the terminal screenshots used in these pages: real output
of `aat` commands, each stored as a plain-text SVG file whose text elements
hold the captured lines unchanged (long lines are folded at a space). The
files contain no embedded images, scripts or external references. The three
Focus Garden screens in the user guide are not stored here; they load from
the screenshots published in the demonstration app's repository. The images
illustrate the documentation; they are not verification evidence.
