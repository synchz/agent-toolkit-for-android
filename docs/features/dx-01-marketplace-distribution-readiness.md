# DX-01: Marketplace distribution readiness

Feature record for pull request #119, the offline marketplace distribution
readiness check. Evidence level: structurally valid, with fixture tests only.
No remote marketplace install has been run, no live Claude Code session
installed the plugin from the archive, and nothing was verified on an Android
project; see [status.md](../status.md).

## Requirement

- The DX-01 row of the
  [Post-RC Developer Experience Backlog](../roadmap.md#post-rc-developer-experience-backlog):
  "Install the plugin from a remote marketplace without cloning the
  repository first". This pull request delivers the offline readiness part
  only: the checks that must pass before a remote install is offered. The
  remote install itself stays planned.
- The checks and the manual steps are defined in
  [installation.md, Marketplace distribution verification](../installation.md#marketplace-distribution-verification),
  and the gate in [cli.md, Release readiness](../cli.md#release-readiness)
  and [release-watch.md](../release-watch.md#release-readiness).

## Use cases

### Check that the plugin can be distributed before offering it

- Actor: a toolkit maintainer preparing a release.
- Goal: know, without a network connection or a Claude Code session, whether
  the plugin and marketplace manifests are complete and whether the files
  they name install cleanly.
- Flow: run `python3 scripts/aat.py release-readiness --root . --format json`
  from the toolkit clone. Read the `marketplace-distribution` gate and the
  `distribution` object, which holds one entry per check with its
  `problems`, and the archive sha256 and file count.

### Catch a broken manifest edit

- Actor: a contributor who changes `.claude-plugin/plugin.json`,
  `.claude-plugin/marketplace.json`, an agent or a skill.
- Goal: find a missing or malformed field, an asset path that leaves the
  plugin, an unlisted agent, a duplicate marketplace entry or a pack asset
  that would leak into the plugin before the change is merged.
- Flow: run `release-readiness`, or `python3 -m unittest scripts.test_release`;
  `test_this_repository_is_ready_for_distribution` runs the check on the
  repository itself. A failing check names the field or file.

### Rehearse the install offline

- Actor: a maintainer.
- Goal: confirm that the payload a marketplace would copy is exactly the
  files the manifests name, and that the installed copy passes the same
  checks.
- Flow: the `offline-install` check writes a reproducible zip in a
  temporary directory, extracts it in a second temporary directory with
  absolute, `..` and link members refused, compares each file byte for byte
  and runs the manifest checks again on the installed copy. Both
  directories are removed.

## Acceptance criteria

Each criterion is checked by fixture tests in `scripts/test_release.py`
(`DistributionCase` and `ReadinessCliCase`).

1. `plugin.json` is strict JSON (no duplicate keys, no `NaN`) with a
   nonblank `name`, `version`, `description`, `license`, `author.name`,
   `skills`, `commands` and a nonempty `agents` list; a missing field is
   named in the problem.
2. The plugin name is lowercase letters, digits and single hyphens and the
   version is a strict Semantic Versioning 2.0.0 version, both matched in
   full, so a trailing newline, a leading zero (`01.2.3`, `1.2.3-01`) or an
   empty identifier (`1.2.3-rc..1`) is refused.
3. The plugin version equals the version `aat --version` reports, and a
   `version` in the marketplace entry equals it too.
4. `marketplace.json` is required, as the structural validator requires it;
   a missing file fails `marketplace-manifest` and the install is not run.
   It has a `name`, an `owner.name` and exactly one `plugins` entry named like the plugin; repeated names are
   refused. That entry's `source` is `./`, the repository root; a
   subdirectory, absolute, `..` or non-path source is refused.
5. Every `skills`, `commands` and `agents` value is a `./` path string inside
   the plugin, without `..` or backslash; an explicit `null` fails. Before
   any manifest, asset or pack directory is read or walked, every path
   component from the toolkit root down, the last one included, is checked
   without following it and must not be a symbolic link or a Windows
   junction, so a linked `.claude`, `.claude-plugin`, `.claude/agents`,
   `.claude/skills` or `commands` directory is refused whether it points
   inside or outside the toolkit; the real path must also stay inside the
   toolkit. Every payload file is checked again before the archive is
   written. Every skill has a `SKILL.md`, the commands directory holds a
   command and every agent file next to a listed agent is listed.
6. No manifest value names `packs/`, no shipped file lies under `packs/`, no
   listed agent or shipped skill directory shares a name with a pack agent or
   skill, and every pack keeps `default_enabled` false. Commands and skill
   reference files are not compared with pack names.
7. The offline install runs only when the manifest checks pass, makes no
   network call, leaves the source tree unchanged, produces the same archive
   sha256 on a second run and reports a corrupted or missing installed file.
8. `aat release-readiness` reports the `marketplace-distribution` gate and
   the `distribution` object, and still never publishes.

## What was implemented

Files and modules:

- `scripts/release.py`: `check_distribution()`, `distribution_gate()`,
  `build_archive()` and `extract_archive()`, with the private helpers
  `_load_json()`, `_unsafe_path()`, `_plugin_problems()`, `_marketplace_problems()`,
  `_version_problems()`, `_asset_problems()`, `_pack_problems()` and
  `_install_problems()`, and the `PLUGIN_NAME`, `VERSION`, `PLUGIN_SOURCE`
  and `DISTRIBUTION_CHECKS` constants.
- `scripts/test_release.py`: the `DistributionCase` fixture tests and the
  readiness command test.
- `scripts/aat.py`: `release-readiness` runs `check_distribution` and adds
  the gate and the `distribution` object.
- `scripts/security_audit.py`: a write justification for `release`, which
  writes only in a temporary directory it removes.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`:
  regenerated.
- Documentation: `docs/installation.md` (Marketplace distribution
  verification), `docs/cli.md` (Release readiness), `docs/release-watch.md`
  and `docs/status.md`.

Review fixes in this round, in `scripts/release.py`: the name and version
patterns are matched with `fullmatch` and the version follows Semantic
Versioning 2.0.0; `_marketplace_problems()` requires exactly one entry per
plugin name and accepts only the `./` source; `_asset_problems()` validates
an explicit `null` and returns the listed agent and skill directory names;
`_pack_problems()` compares only those names; `check_distribution()` no
longer resolves a subdirectory plugin root.

Review fixes in the second round (B06 and N02), in `scripts/release.py`:
`_unsafe_path()` checks every path component with the structural
validator's `is_link_or_junction()` and then the real path;
`_load_json()`, `_asset_problems()`, `_pack_problems()` and
`_install_problems()` call it before reading or walking a path, so a linked
parent directory fails the static checks and the offline install is never
attempted. `marketplace.json` is now required, matching the structural
validator, instead of being optional; this was the smaller change, because
the validator already fails a tree without it and this repository ships
one, so no consumer-visible behaviour changes. `docs/installation.md`
describes both. `origin/beta` `d005029` was merged in; the `docs-links` gate
it adds and the `marketplace-distribution` gate are both listed in
`docs/cli.md` and `docs/release-watch.md`.

Review fix in the third round (B07), in `scripts/release.py`:
`_pack_problems()` now calls `_unsafe_path()` on the packs directory before
it resolves any shipped path against it, so a linked or looping `packs`
directory is refused without being followed. `_resolves_inside()` catches
the `RuntimeError` that Python 3.12 raises for a symbolic link loop, and
`OSError`, and returns None; `_pack_problems()` reports such a path as
"cannot be resolved" in `pack-leakage` instead of letting the exception
reach `aat release-readiness`.

CI timeout: the `checks` jobs in `.github/workflows/ci.yml` (Python 3.11
and 3.13) now have `timeout-minutes: 45` instead of 30. On head `2e79630`
the Python 3.13 job was cancelled at the 30-minute limit on its first
attempt and passed in about 19 minutes on a rerun. The suite is not
sharded. `docs/ci.md` states the new limit, and
`test_ci_checks_job_timeout_is_45_minutes_and_documented` in
`scripts/test_installation_docs.py` checks both.

CLI: no new command or option. `aat release-readiness` gains the
`marketplace-distribution` automated gate and a `distribution` object in its
JSON output.

API: `release.check_distribution(root, expected_version, install=True)`
returns `ok`, `checks` (one per `DISTRIBUTION_CHECKS` entry with `id`, `ok`
and `problems`), `archive` (`archiveSha256`, `files`, `bytes` when the
install ran) and `network: false`. `release.distribution_gate(report)` turns
it into a gate result.

Schema: no file under `schemas/` is added or changed.

## Out of scope and known limits

- No remote marketplace install was run; step 3 of
  [installation.md](../installation.md#step-3-remote-marketplace-install) is
  Not run.
- The check does not run Claude Code and does not prove that a session
  discovers the installed assets.
- Only a marketplace `source` of `./` is supported. A plugin in a
  subdirectory of the marketplace repository, or a GitHub or URL source, is
  refused rather than archived.
- The archive is a rehearsal of what a marketplace copies; it is not the
  format Claude Code uses for its plugin cache.
- Nothing was verified on an Android project.

## Tests and evidence

CI timeout change: run on Linux on commit `b223942`, on top of `7410def`;
`origin/beta` was already an ancestor after `git fetch origin`, so nothing
was merged. The full suite ran on the tree of `b223942`.

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest scripts.test_release` (Python 3.13.5) | 0 | Ran 85 tests, OK |
| `python3.12 -m unittest scripts.test_release` (Python 3.12.16) | 0 | Ran 85 tests, OK |
| `python3 -m unittest discover -s scripts -p "test_*.py"` (Python 3.13.5) | 0 | Ran 2939 tests in 1261 s, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

The new test fails with `timeout-minutes: 30` in the workflow and passes
with 45. The 45-minute limit has not yet run in GitHub Actions. This page
was updated after these runs; the documentation tests and the validator
were run again with it, see the pull request summary.

Third review round (B07): run on Linux on commit `3410fdf`, on top of
`2e79630`; `origin/beta` `149a745` was already an ancestor, so nothing was
merged. The full suite ran on the tree of `3410fdf`.

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest scripts.test_release` (Python 3.13.5) | 0 | Ran 85 tests, OK |
| `python3.12 -m unittest scripts.test_release` (Python 3.12.16) | 0 | Ran 85 tests, OK |
| `python3 -m unittest discover -s scripts -p "test_*.py"` (Python 3.13.5) | 0 | Ran 2938 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

Before the fix, a script against `2e79630` reproduced the finding: with
`packs` a symbolic link to itself, or to `other`, a link back to `packs`,
`check_distribution()` raised `RuntimeError: Symlink loop` on Python
3.12.16 and returned a failed report on Python 3.13.5. After the fix both
versions return a failed report with `packs goes through the symbolic link
packs` in `pack-leakage`, and the offline install is not run. The new tests
`test_looping_pack_directory_is_refused_without_an_exception` and
`test_unresolvable_shipped_path_is_a_pack_leakage_problem` fail on the code
before the fix (on 3.12.16 the first raises `RuntimeError`; on both
versions the second fails) and pass after it on both versions. This page was
updated after these runs; the documentation tests and the validator were
run again with it, see the pull request summary.

Second review round: run with Python 3.13.5 on Linux on commit `485ab1f`
(the B06 and N02 fixes, on top of merge commit `e655738`, the merge of
`origin/beta` `d005029` into this branch). The full suite ran on the tree of
`485ab1f`.

| Command | Exit code | Result |
|---|---|---|
| `python3 -m unittest scripts.test_release` | 0 | Ran 83 tests, OK |
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | Ran 2858 tests, OK (skipped=1) |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s) |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `"ok": true`, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (ruff 0.17.6) | 0 | All checks passed |

Before the B06 fix, a script against the merged code reproduced the
finding: with `.claude` replaced by a symbolic link to a directory inside
the toolkit, or `.claude/agents` replaced the same way, all six checks
passed and the offline install ran; with `.claude-plugin` linked to an
external directory, its manifests were read and only the install's
containment check failed. After the fix each case fails `plugin-manifest`
or `asset-paths`, naming the linked component, and the install is not
attempted. The new tests in `DistributionCase`
(`test_linked_parent_directory_is_rejected_before_install`,
`test_linked_pack_directory_is_reported`,
`test_unsafe_path_checks_every_component_and_the_real_path`,
`test_payload_paths_are_rechecked_before_the_archive_is_written` and
`test_marketplace_is_required`) fail on the code before the fix and pass
after it. This page was updated after these runs; the documentation tests
and the validator were run again with it, see the pull request summary.

The first round ran on commit `bef80d9` with the same commands: 210
targeted tests and 2791 tests in the full suite, all OK (skipped=1).

Merged `origin/beta` at `149a745` (#115) in `7945d1c`; only the two catalog
files conflicted and were regenerated. The full suite ran on that commit: 2936
tests, OK (skipped=1).

CI run: see the pull request checks.

Not run: a live Claude Code session, a remote marketplace install and an
Android project build. The symbolic link tests were run on Linux only; the
Windows junction branch of `is_link_or_junction()` was not exercised.

## Follow-ups

- Run step 3, the remote marketplace install, on the published revision and
  record the Claude Code version, revision and exit codes in
  `docs/verification/`.
- Decide whether a subdirectory plugin source should be supported, which
  would need the nested `.claude-plugin/plugin.json` in the archive.
