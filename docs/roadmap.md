# Roadmap

The release candidate is feature-frozen: no new agents, skills, commands,
runtime dependencies or orchestration mechanisms are added until it is
released. Current capabilities and their evidence are in
[status.md](status.md); this page lists planned work and the backlog items
that have since been built.

## Post-RC Developer Experience Backlog

**Planned, not implemented**, except where a row says otherwise. These items
are candidates for after the release candidate. Only DX-02, DX-05, DX-07 and
the part of DX-04 its row names exist in the toolkit today; no other item
should be described as available until it is built and recorded in
[status.md](status.md). DX-02 is built as `aat init`, with fixture tests only;
see [status.md](status.md) and [cli.md](cli.md#init). DX-07 is implemented,
see [ci-templates.md](ci-templates.md).
DX-03, automatic project detection, has left the backlog: it is
`aat detect`, described in [cli.md](cli.md#detect) and recorded in
[status.md](status.md).

| ID | Item | Intent |
|---|---|---|
| DX-01 | Remote marketplace distribution | Install the plugin from a remote marketplace without cloning the repository first |
| DX-02 | Non-destructive `aat init` onboarding | A guided first setup with `--dry-run` that shows every change, and that preserves an existing `CLAUDE.md` instead of replacing it |
| DX-04 | Simplified CLI entry points | Short intent commands such as `aat build`, `aat feature`, `aat fix` and `aat review` over the existing commands. `aat build`, `feature`, `fix` and `check` now exist and are structurally tested only; see [cli.md](cli.md#intent-shortcuts) and [status.md](status.md) |
| DX-07 | Deterministic CI drop-in templates | Implemented: copyable GitHub Actions, GitLab CI and Jenkins templates that run the deterministic checks in a consumer project; see [ci-templates.md](ci-templates.md) |
| DX-08 | Clean external onboarding benchmark | A recorded benchmark on a clean machine: install in under 2 minutes and a first useful result in under 5 minutes. The `aat onboarding-benchmark` command (5 runs by default, with median and p95), a run on a development machine and the clean-runner job `.github/workflows/onboarding-benchmark.yml` on a fresh `ubuntu-latest` runner exist; one clean-runner run ([51667704159](https://github.com/synchz/agent-toolkit-for-android/actions/runs/51667704159)) passed both budgets and is recorded in [verification/onboarding-benchmark.md](verification/onboarding-benchmark.md#clean-runner-run) (see [status.md](status.md)). No real Claude Code plugin install or session runs in that job, because CI has no Claude Code CLI or signed-in account |

## Implemented from the backlog

| ID | Item | Where |
|---|---|---|
| DX-05 | Fast-path routing for simple tasks | `aat fast-path`; see [cli.md](cli.md#fast-path-routing) and [status.md](status.md). Structurally valid and fixture tested; not exercised in a live session |

## Planned milestone v0.3.0: Contract-Driven Specialist Orchestration

**Implemented on stacked branches, not yet merged into `beta`.** Each of the
six issues has a feature record under [features/](features/README.md) and a
draft pull request, #136 to #141, listed in the table below. They are merged only after the release
candidate's feature freeze is lifted; until then the freeze above applies.
The ORCH-06 validation campaign is
recorded in
[verification/specialist-orchestration.md](verification/specialist-orchestration.md).
Its API 34 emulator checks are blocked, so the milestone is not verified in
Android. The milestone adds no agent or skill. It connects the existing 17 agents and 47 skills
through one wiring catalog, standard handoff contracts and runtime specialist
binding, and makes a required security review a gate that cannot be dropped.
The decisions are in
[decisions/002-contract-driven-specialist-orchestration.md](decisions/002-contract-driven-specialist-orchestration.md).

Six issues, delivered as serialized pull requests to `beta`, each based on
the accepted one before it:

| Issue | Item | Depends on | Pull request |
|---|---|---|---|
| ORCH-01, [#130](https://github.com/synchz/agent-toolkit-for-android/issues/130) | Architecture decision and baseline (documentation only) | Freeze lifted | Draft [#136](https://github.com/synchz/agent-toolkit-for-android/pull/136) |
| ORCH-02, [#131](https://github.com/synchz/agent-toolkit-for-android/issues/131) | Canonical skill wiring and context budget validation | ORCH-01 | Draft [#137](https://github.com/synchz/agent-toolkit-for-android/pull/137) |
| ORCH-03, [#132](https://github.com/synchz/agent-toolkit-for-android/issues/132) | Standard handoff contracts across all agents | ORCH-02 | Draft [#138](https://github.com/synchz/agent-toolkit-for-android/pull/138) |
| ORCH-04, [#133](https://github.com/synchz/agent-toolkit-for-android/issues/133) | Runtime specialist binding and mandatory security review gates | ORCH-03 | Draft [#139](https://github.com/synchz/agent-toolkit-for-android/pull/139) |
| ORCH-05, [#134](https://github.com/synchz/agent-toolkit-for-android/issues/134) | Unified interactive orchestration through the `orchestrate` skill | ORCH-04 | Draft [#140](https://github.com/synchz/agent-toolkit-for-android/pull/140) |
| ORCH-06, [#135](https://github.com/synchz/agent-toolkit-for-android/issues/135) | Live execution and comparative benchmarks | ORCH-05 | Draft [#141](https://github.com/synchz/agent-toolkit-for-android/pull/141) |

## Open release gates

These belong to the current release candidate, not to the backlog, and need
hardware or people rather than new code:

- Physical Android device verification of the release candidate.
- On-device AI and specialist hardware checks (Wear OS, Android TV, Android
  Auto, Android XR, foldables).
- Signing, branch protection and the maintainer's release approval; see
  [verification/release-readiness-report.md](verification/release-readiness-report.md).
- An independent external security audit, which has not been completed; see
  [security.md](security.md).
