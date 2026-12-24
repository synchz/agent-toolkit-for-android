# Roadmap

The release candidate is feature-frozen: no new agents, skills, commands,
runtime dependencies or orchestration mechanisms are added until it is
released. Current capabilities and their evidence are in
[status.md](status.md); this page lists planned work and the backlog items
that have since been built.

## Post-RC Developer Experience Backlog

**Planned, not implemented**, except where a row says otherwise. These items
are candidates for after the release candidate. Only the part of DX-04 its
row names exists in the toolkit today; no other item should be described as
available until it is built and recorded in [status.md](status.md).

| ID | Item | Intent |
|---|---|---|
| DX-01 | Remote marketplace distribution | Install the plugin from a remote marketplace without cloning the repository first |
| DX-02 | Non-destructive `aat init` onboarding | A guided first setup with `--dry-run` that shows every change, and that preserves an existing `CLAUDE.md` instead of replacing it |
| DX-03 | Automatic project detection | Detect greenfield versus brownfield, multi-module and failing-build projects, and suggest the matching golden path |
| DX-04 | Simplified CLI entry points | Short intent commands such as `aat build`, `aat feature`, `aat fix` and `aat review` over the existing commands. `aat build`, `feature`, `fix` and `check` now exist and are structurally tested only; see [cli.md](cli.md#intent-shortcuts) and [status.md](status.md) |
| DX-06 | Android Studio terminal workflows | Documented workflows for the Android Studio terminal, and a thin tool-window integration |
| DX-07 | Deterministic CI drop-in templates | Copyable GitHub Actions, GitLab CI and Jenkins templates that run the deterministic checks in a consumer project |
| DX-08 | Clean external onboarding benchmark | A recorded benchmark on a clean machine: install in under 2 minutes and a first useful result in under 5 minutes |

## Implemented from the backlog

| ID | Item | Where |
|---|---|---|
| DX-05 | Fast-path routing for simple tasks | `aat fast-path`; see [cli.md](cli.md#fast-path-routing) and [status.md](status.md). Structurally valid and fixture tested; not exercised in a live session |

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
