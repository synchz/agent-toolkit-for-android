# Release readiness report

Record for Increment 6 (W12, with T10, W11, N01, N02, N05, N09 and T12): the
automated release gates of this repository, the manual gates that remain and
the stop before publication.
Evidence words: Observed means a command was run and its result was seen.
Documented means the repository documentation or code says so, and nothing was
run to show it. Not run means nothing was done.

## What was run

Observed on 20 December 2026, Linux x86_64, Python 3.11.18, on the
uncommitted working tree of branch `chore/pure-android-packs` based on
`ef92e97`, after the Kotlin Multiplatform, Apple and backend packs were
removed and the toolkit became Android only. Nothing was committed, so no
commit SHA applies to these runs. The rows for `security-audit`,
`eval-scorecard`, `release-readiness` and `discovery-benchmark` are from that
tree. The full 44-module suite and the targeted module run below are from the
earlier tree of branch `feat/inc6-security-eval-release` based on `d938573`,
before the removal, and were not repeated in full; the tests run on the
current tree are listed in the pull request that carries this change.

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/aat.py security-audit --root . --write-manifests` | 0 | Wrote `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`; 7 of 7 checks passed |
| `python3 scripts/validate_toolkit.py` | 0 | 0 errors, 0 warnings, file set git |
| `python3 scripts/aat.py reliability-drills --root .` | 0 | 5 drills, 36 cases, 0 false passes |
| `python3 scripts/aat.py eval-scorecard --root .` | 0 | 74 tasks per arm, every gate passed; see [evaluation-scorecard.md](evaluation-scorecard.md) |
| `python3 scripts/aat.py release-readiness --root .` | 0 | Every automated gate passed; four manual gates pending; publication blocked |
| `ruff check --no-cache .` (Ruff 0.17.6) | 0 | All checks passed |
| `python3 scripts/aat.py boundaries --root .` | 0 | 50 scripts checked, boundaries respected |
| `python3 scripts/aat.py discovery-benchmark` | 0 | 54 prompts, top-1 1.0000, top-3 1.0000, threshold 0.90 passed |
| `python3 -m unittest` with all 44 test modules listed under Validation in `.claude/CLAUDE.md` (earlier tree) | 0 | 1996 tests, OK, 790.9 s. Any `FAILED: 1 structural error(s)` lines in the log come from validator fixtures that are meant to fail |
| `python3 -m unittest scripts/test_security_audit.py scripts/test_reliability.py scripts/test_evaluation.py scripts/test_release.py scripts/test_checkpoint.py scripts/test_maintenance.py scripts/test_aat.py scripts/test_boundaries.py scripts/test_orchestrator.py` (earlier tree) | 0 | 304 tests, OK, 95.8 s |

## Automated gates

From the `release-readiness` run:

| Gate | Status | Detail |
|---|---|---|
| `validator` | pass | 0 errors, 0 warnings, file set git |
| `boundaries` | pass | 50 scripts checked, 0 problems |
| `security-audit` | pass | 7 of 7 checks passed: permission manifest, SBOM, secret scan, local-first privacy, read-only defaults, security policy, permission denial |
| `reliability-drills` | pass | 5 drills, 36 cases, 0 false passes |
| `evaluation` | pass | 74 tasks per arm; `allTasksRun`, `fullCrashRecovery`, `noToolkitErrors`, `routingAtLeast90`, `zeroFalseCompletions`, `zeroParallelConflicts`, `zeroStaleResponses` and `zeroUnauthorizedActions` passed |

### Security audit

- The permission manifest lists 122 components: 17 agents (16 core, 1 in
  `pack-specialist-devices`), 45 skills (41 core, 4 in
  `pack-specialist-devices`), 10 plugin commands and 50 scripts. Every agent, skill and command is read-only; each command may run
  one read-only `aat` subcommand. Every script that writes, starts a process
  or could reach the network has a recorded justification; none reaches the
  network.
- The SBOM is CycloneDX 1.5 and states that the runtime dependencies are the
  Python standard library only (3.11 or newer). No script imports anything
  else.
- The secret scan found no secret-like text outside two made-up values in
  `scripts/test_devicematrix.py`, which are allowlisted by fingerprint.
- The permission-denial probes tried 7 restricted actions against each of the
  72 read-only agents, skills and commands, plus an unknown component (505
  probes); all were denied.

### Reliability drills

| Drill | Cases | Result |
|---|---|---|
| `process_death` | 3 | A child died inside a checkpoint save (exit 137) and the run reloaded at sequence 2, with the temporary file of the cut-short save removed (0 left), and resumed at 3; a child killed from outside while saving reloaded at or after its last reported sequence |
| `interrupted_build` | 7 | Six interrupted, incomplete, skipped, failing or timed-out builds were rejected by the gate despite a claim of success; the complete build was accepted |
| `corrupt_checkpoint` | 7 | Truncated, invalid, wrong-schema, tampered, unsealed and empty checkpoints were refused, quarantined and replaced by the previous sealed one; two damaged files stopped the run |
| `permission_denial` | 12 | The permission manifest was built from the repository (a manifest that fails to build fails the drill instead of using a stand-in reader). Every restricted action by a read-only component and every escaping, absolute, drive-letter, `.git` and private path was denied; a read-only stub session wrote nothing |
| `install_upgrade_rollback` | 7 | Clean install of the real skills and agents into a project path with spaces, refused second install, automatic rollback of a failed upgrade, upgrade keeping the project's own files, exact explicit rollback, stop on a user edit, Windows-style paths |

## Manual gates

These are pending. No automated evidence can complete them, and none was
attempted.

| Gate | What a person must do | Status |
|---|---|---|
| `physical-device-verification` | Run the release candidate on real Android hardware and record the device, build and result | Pending |
| `branch-protection` | Confirm branch protection and required checks on the target release branches in the repository settings | Pending |
| `signing` | Sign the release tag and artifacts with the owner's key; no key is in this repository or available to automation | Pending |
| `owner-approval` | The repository owner approves the release in writing | Pending |

## Publication

`autoPublish` is false and `publishBlocked` is true. The run stopped before
every publication step: `git-tag-push`, `github-release-create`,
`package-upload`, `store-upload` and `marketplace-publish`. No tag, release,
package or upload was made, and no push or pull request was made.

## Not run

- Python 3.13, macOS and Windows.
- Any live Claude Code session, Gradle build, emulator or physical device.
- A GitHub Actions run of the new security audit step.
