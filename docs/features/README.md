# Feature documents

Every pull request from a `feat/`, `feature/` or `fix/` branch (the prefix
in any case, for example `Feat/` or `FIX/`) adds or updates one feature
document, `docs/features/<story-id>-<slug>.md`, directly in this directory,
with these sections as Markdown headings: Requirement, Use cases,
Acceptance criteria, What was implemented, Out of scope and known limits,
Tests and evidence, and Follow-ups. Files in subdirectories, such as images,
and files that do not end in `.md` are not feature documents. The
`feature docs` job of `.github/workflows/ci.yml` runs
`scripts/check_feature_docs.py` on each pull request to check this; see
[ci.md](../ci.md#feature-docs-check). Add a row to the table below for each
new document.

| Story | Feature | Document | PR |
|---|---|---|---|
| DX-02 | Non-destructive aat init onboarding | [dx-02-aat-init-onboarding.md](dx-02-aat-init-onboarding.md) | [#110](https://github.com/synchz/agent-toolkit-for-android/pull/110) |
| DX-08 | Clean onboarding benchmark | [dx-08-onboarding-benchmark.md](dx-08-onboarding-benchmark.md) | [#122](https://github.com/synchz/agent-toolkit-for-android/pull/122) |
