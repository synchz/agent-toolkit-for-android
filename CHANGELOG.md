# Changelog

All notable changes to this project are documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.1.0/).
Each line links its pull request and, where one exists, its feature document
under [docs/features/](docs/features/README.md).

## [Unreleased]

## [0.2.0] - 2026-12-31

### Added

- Expand evaluation harness benchmark scenarios across all 9 Android workflows ([#104](https://github.com/synchz/agent-toolkit-for-android/pull/104)).
- Add end-to-end perf-compare and specialist pack verification tests ([#106](https://github.com/synchz/agent-toolkit-for-android/pull/106)).
- Add non-destructive aat init onboarding command with dry-run support ([#110](https://github.com/synchz/agent-toolkit-for-android/pull/110); [feature doc](docs/features/dx-02-aat-init-onboarding.md)).
- Add simplified intent CLI entry points (build, feature, fix, check) ([#114](https://github.com/synchz/agent-toolkit-for-android/pull/114)).
- Add automatic project detection and golden-path recommendations ([#115](https://github.com/synchz/agent-toolkit-for-android/pull/115); [feature doc](docs/features/dx-03-automatic-project-detection.md)).
- Add fast-path routing for small well-scoped Android tasks ([#116](https://github.com/synchz/agent-toolkit-for-android/pull/116); [feature doc](docs/features/dx-05-fast-path-routing.md)).
- Add aat studio-config for Android Studio External Tools and terminal presets ([#117](https://github.com/synchz/agent-toolkit-for-android/pull/117)).
- Add deterministic CI drop-in templates for GitHub Actions, GitLab CI and Jenkins ([#118](https://github.com/synchz/agent-toolkit-for-android/pull/118); [feature doc](docs/features/dx-07-ci-dropin-templates.md)).
- Add marketplace distribution manifest validation and offline install readiness checks ([#119](https://github.com/synchz/agent-toolkit-for-android/pull/119); [feature doc](docs/features/dx-01-marketplace-distribution-readiness.md)).
- Add end-to-end demo walkthrough and release-readiness link verification ([#121](https://github.com/synchz/agent-toolkit-for-android/pull/121); [feature doc](docs/features/aat-12-demo-walkthrough-and-link-check.md)).
- Add clean external onboarding timing benchmark and verification record ([#122](https://github.com/synchz/agent-toolkit-for-android/pull/122); [feature doc](docs/features/dx-08-onboarding-benchmark.md)).
- Add the feature documentation convention, the feature docs index in [docs/features/README.md](docs/features/README.md), a pull request template, this changelog and the `feature docs` CI check, `scripts/check_feature_docs.py`.
- Add user documentation: a user guide, a documentation index, a plugin commands page, README files for `catalog/` and `templates/`, a README contents list and quickstart output, terminal screenshots stored as plain-text SVG renderings of real `aat` output, and links to the Focus Garden emulator screenshots published in the demonstration app's repository ([feature doc](docs/features/docs-1228-user-documentation.md)).

### Changed

- Prepare the 0.2.0 release: set the plugin version to 0.2.0, point the install instructions at `main`, and record the final documentation verification ([feature doc](docs/features/release-v020-prep.md)).
- Finalize the 0.2.0 release preparation: test the frozen `develop` head by full SHA in the real-device test plan, under the current plugin name and version, and make the release documents accurate before and after publication ([#144](https://github.com/synchz/agent-toolkit-for-android/pull/144); [feature doc](docs/features/release-v020-final-prep.md)).
- Record the real GitHub Actions runs of the DX-07 CI template, the native linter results for the three templates and an emulator perf-compare run for issue #50 ([feature doc](docs/features/dx-07-ci-dropin-templates.md); [CI templates record](docs/verification/dx-07-ci-templates-real-runs.md); [perf record](docs/verification/issue-50-emulator-perf-compare.md)).

### Deprecated

### Removed

### Fixed

- Match gitleaks test-fixture allowlist on relative and absolute paths ([#105](https://github.com/synchz/agent-toolkit-for-android/pull/105)).
- Require evidence for a passing T07 verdict in aat ui-test ([#107](https://github.com/synchz/agent-toolkit-for-android/pull/107)).
- Correct doctor prerequisite checks and inspect module counting ([#108](https://github.com/synchz/agent-toolkit-for-android/pull/108)).
- Align skill allowed-tools and command references with the runnable CLI ([#109](https://github.com/synchz/agent-toolkit-for-android/pull/109)).
- Count headings after a tag line inside an open list item in the feature docs check, a follow-up to [#125](https://github.com/synchz/agent-toolkit-for-android/pull/125), in [#126](https://github.com/synchz/agent-toolkit-for-android/pull/126) ([feature doc](docs/features/fix-125-feature-docs-list-nits.md)).

### Security
