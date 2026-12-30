# RELEASE-V020: 0.2.0 release preparation

Release-preparation edits for version `0.2.0`: stable version metadata,
install instructions that target `main`, the finalized changelog section and
two documentation follow-ups. No feature, script behaviour or workflow
changes. Evidence levels follow [status.md](../status.md): the change is
structurally valid; it was not exercised in a Claude Code session and not
verified in Android.

## Requirement

The v0.2.0 release decision approved release preparation and withheld the
stable release until its gates close. Among its blocking findings, these
apply to this change:

- B02, stable version metadata: `.claude-plugin/plugin.json` still declared
  `0.2.0-rc.1`, so the installed plugin and the `aat` command line would
  report a release candidate. Set the version to `0.2.0`, verify version
  parity and finalize the `CHANGELOG.md` release section.
- B03, release documentation: the README and installation documentation
  told users to clone `beta` and said that `main` holds an older version.
  Update the stable installation instructions and the current release status,
  and leave historical verification records unchanged.

It also asked that two non-blocking documentation follow-ups be resolved in
the same preparation: N12, the final verification entry of
[docs-1228-user-documentation.md](docs-1228-user-documentation.md), and the
`owner/repo` marketplace example in
[installation.md](../installation.md#step-3-remote-marketplace-install).

## Use cases

- A user who follows the README, the user guide or the installation guide
  after the release clones the default branch, `main`, and gets the version
  the documentation describes.
- `aat --version`, the plugin manifest, the permission manifest and the SBOM
  all report `0.2.0`.
- A reader of the changelog finds the changes of the release under
  `## [0.2.0] - 2026-12-31`, with an empty `## [Unreleased]` section for the
  next changes.
- A reader of the remote marketplace example knows which revision an
  `owner/repo` marketplace add resolves to, and that the remote install has
  not been run.

## Acceptance criteria

- `python3 scripts/aat.py --version` prints `aat 0.2.0`.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json` are
  regenerated, differ from `beta` only in the version strings and the SBOM
  serial number derived from them, and the security audit passes 7 of 7.
- `CHANGELOG.md` has an empty `## [Unreleased]` section above
  `## [0.2.0] - 2026-12-31`, which keeps every earlier entry and adds the
  release-preparation line under Changed.
- The clone commands in `README.md`, `docs/installation.md` and
  `docs/user-guide.md` have no `--branch beta` and no statement that `main`
  holds an earlier version.
- The current status text of `README.md`, `docs/status.md` and `SECURITY.md`
  describes `0.2.0` as the prepared stable version, keeps "feature-frozen"
  where it was present, keeps the open physical-device release gate and does
  not claim that the release is published.
- The `owner/repo` example in `docs/installation.md` says that it resolves to
  the default branch, `main`, and keeps the statement that the remote
  install was not run.
- [docs-1228-user-documentation.md](docs-1228-user-documentation.md) has a
  Final verification entry; its earlier entries are unchanged.
- The validator passes with 0 warnings and every automated gate of
  `aat release-readiness` passes.

## What was implemented

- `.claude-plugin/plugin.json`: `version` is `0.2.0`.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`:
  regenerated with
  `python3 scripts/aat.py security-audit --root . --write-manifests`. The
  diff is the version strings (`0.2.0-rc.1` to `0.2.0`, including the SBOM
  `bom-ref`, `purl` and dependency `ref` of the toolkit component) and the
  SBOM `serialNumber`, which the audit derives from a digest of the SBOM
  body.
- `README.md`: the Status paragraph names `0.2.0` as the prepared stable
  release, feature-frozen and not yet published, and still says that the
  physical-device release gate is open. The Quickstart clone command has no
  `--branch beta`, says that it checks out the default branch, `main`, and
  keeps the advice to pin a reviewed commit.
- `docs/status.md`: the opening statement names `0.2.0` as the prepared
  stable release, feature-frozen and not yet published, and keeps the
  statement that the physical-device release test has not been run; the
  date is 31 December 2026; the first line of the historical Epic 1 section
  names `0.2.0` as the current version. Rows that describe past runs at
  `0.2.0-rc.1` are unchanged.
- `SECURITY.md`: Supported versions names `0.2.0` as the prepared stable
  release, not yet published.
- `docs/installation.md`: the prerequisite clone command has no
  `--branch beta` and says that it checks out `main`; the remote marketplace
  step says that an `owner/repo` marketplace add resolves to the default
  branch, `main`, which carries the plugin once `0.2.0` is released there,
  and still begins "Not run".
- `docs/user-guide.md`: the Install clone command is changed the same way.
  The recorded-run statements and screenshots at `0.2.0-rc.1` are unchanged.
- `CHANGELOG.md`: `## [Unreleased]` became `## [0.2.0] - 2026-12-31` with all
  its entries, a new empty `## [Unreleased]` is above it, and the
  release-preparation line is under Changed. The file has no link
  references at the bottom, so none were added.
- [docs-1228-user-documentation.md](docs-1228-user-documentation.md): a
  Final verification subsection under Tests and evidence for head
  `da6800de4504bdd9f0e7226f691db8b1d515ce2e`, and one Follow-ups line saying
  that the `--branch beta` follow-up is addressed here.
- [README.md](README.md) of this directory: a row for this document.

## Out of scope and known limits

- The physical-device release test (B01) is not part of this change and has
  not been run.
- The reconciliation of `develop` with `main` (B04) is not part of this
  change.
- No tag, GitHub Release or published artifact is created. Branch
  protection, signing and owner approval remain manual gates.
- `packs/pack-specialist-devices/pack.json` keeps its own version,
  `0.2.0-rc.1`. No check compares it with the plugin version: the validator,
  the security audit and every automated gate of `aat release-readiness`
  pass with the two versions different.
- `docs/development.md` keeps `git clone --branch beta <toolkit-url>`,
  because contributions start from `beta`.
- Historical records keep `0.2.0-rc.1`: `docs/verification/`,
  `docs/demo-walkthrough.md`, the recorded-run statements of
  `docs/user-guide.md`, the terminal screenshots in `docs/images/`, the
  earlier entries of the DOCS-1228 feature document, the fixtures of
  `scripts/test_live_smoke.py`, `docs/status.md` rows of past runs and the
  Android-only statement of `docs/compatibility.md`.
- Other pages still speak of "the release candidate" without naming a
  version, for example the experimental and roadmap paragraphs of
  `README.md`, `docs/roadmap.md` and one row of `docs/compatibility.md`.
  They were not changed.
- The remote marketplace install from `owner/repo` has not been run, and
  `main` does not carry the plugin until `0.2.0` is promoted there.

## Tests and evidence

Run locally on 31 December 2026 with Python 3.13.5, on the uncommitted
working tree on top of `beta` `3c783f3`:

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/aat.py --version` | 0 | `aat 0.2.0` |
| `python3 scripts/aat.py security-audit --root . --write-manifests` | 0 | 7 of 7 checks passed; wrote the permission manifest and the SBOM |
| `python3 scripts/validate_toolkit.py` | 0 | OK, 0 warnings, file set git |
| `python3 scripts/aat.py security-audit --root . --format text` | 0 | 7 of 7 checks passed |
| `python3 scripts/aat.py release-readiness --root .` | 0 | Toolkit version 0.2.0; every automated gate PASS, including `marketplace-distribution` (6 checks, among them `version-parity`) and `docs-links` (0 broken); the four manual gates PENDING and release not authorized |
| `python3 -m unittest scripts.test_installation_docs scripts.test_inventory scripts.test_security_audit scripts.test_release scripts.test_feature_docs` | 0 | 372 tests, OK (skipped=1) |
| `python3 scripts/check_feature_docs.py --base origin/beta --head HEAD --branch release/v0.2.0-prep` | 0 | Passed, but compared 0 changed paths: the check reads commits, and the change is not committed |
| `missing_sections` of `scripts/check_feature_docs.py` on the working-tree files of this document and of the DOCS-1228 document | 0 | No missing sections in either |
| `grep -rn 'branch beta' README.md docs/installation.md docs/user-guide.md` | 1 | No match |

Not run: the full suite of [development.md](../development.md), Ruff (not
installed), CI, the feature docs check on a commit that contains this
change, a fresh clone, any Claude Code session and any Android build.

### CI on the committed head

CI later ran on pull request #142 for the committed head
`ca9dddca053bc8a4290bf97ebba67982fe19f738`. This evidence applies to that
commit only, not to the later commit that adds the review fixes to the
installation instructions and feature documents.

| Workflow or job | Result |
|---|---|
| `ci` run 52826685185 | success |
| `security-scans` run 52826685082 | success |
| `codeql` run 52826685269 | success |
| `checks (Python 3.11)` | pass: 3214 tests, OK (skipped=3); validator OK, 0 warnings, file set git; security audit 7 of 7 checks passed |
| `checks (Python 3.13)` | pass: 3214 tests, OK (skipped=3); validator OK, 0 warnings, file set git; security audit 7 of 7 checks passed |
| `feature docs` | pass |
| `validator and security audit` | pass |
| `analyze (python)` | pass |
| `bandit` | pass |
| `gitleaks` | pass |
| CodeQL | pass |
| CodeRabbit | pass |

Not run on that head: a fresh clone, any Claude Code session and any
Android build.

## Follow-ups

- Run the physical-device release test against the final release candidate
  and record it in `docs/verification/` (B01).
- Reconcile `develop` with `main` and inspect the merge tree, including the
  CI configuration (B04).
- After `main` carries `0.2.0`, run the remote marketplace install of
  [installation.md](../installation.md#step-3-remote-marketplace-install) and
  record it before describing it as working.
- Decide whether `packs/pack-specialist-devices/pack.json` should follow the
  plugin version.
- Refresh the terminal screenshots, whose output shows `0.2.0-rc.1`, in a
  separate change if they should show the released version.
