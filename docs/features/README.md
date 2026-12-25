# Feature documents

Every pull request from a `feat/`, `feature/` or `fix/` branch (the prefix
in any case, for example `Feat/` or `FIX/`) adds or updates one feature
document, `docs/features/<story-id>-<slug>.md`, directly in this directory,
with these sections as Markdown headings: Requirement, Use cases,
Acceptance criteria, What was implemented, Out of scope and known limits,
Tests and evidence, and Follow-ups. Each section heading must start at
column 0 (`## Requirement`, with no spaces before the `#`); an indented
heading, a heading in a blockquote (`> ## Requirement`) or one in an
indented code block does not count, even inside a list item. Headings
inside fenced code blocks or HTML comments do not count; a `<!--` inside inline code
does not start a comment. Only column-0 ATX headings count: headings
inside raw HTML blocks, such as `<pre>`, `<script>`, `<details>` or
`<div>` up to their end as CommonMark defines it, do not count, and neither
do setext headings (text underlined with `=` or `-`). A tag line such as
`<span>` right after a list item or block quote line, and not indented into
it, starts such a block; a tab counts to the next tab stop of four columns,
so after `-<tab>item` a `<span>` indented 2 or 3 spaces is not in the item. A heading on the same line as the end of a comment
(`<!-- c -->## Requirement`), any heading after a code span that crosses
lines and contains `<!--`, and headings after a `<!--` inside an HTML block
other than `<script>`, `<style>` or `<textarea>` also do not count, and
neither do headings right after an HTML block that starts inside a list
item; the check fails closed on them. Files in subdirectories, such as images, index
files (`README.md` or `INDEX.md`, in any case) and files that do not end in
`.md` are not feature documents. The `.md` suffix matches in any case, so
`x.MD` is a feature document and is checked like `x.md`. The
`feature docs` job of `.github/workflows/ci.yml` runs
`scripts/check_feature_docs.py` on each pull request to check this; see
[ci.md](../ci.md#feature-docs-check). Add a row to the table below for each
new document.

| Story | Feature | Document | PR |
|---|---|---|---|
| AAT-12 | Demo walkthrough and Markdown link check | [aat-12-demo-walkthrough-and-link-check.md](aat-12-demo-walkthrough-and-link-check.md) | [#121](https://github.com/synchz/agent-toolkit-for-android/pull/121) |
| DX-01 | Marketplace distribution readiness | [dx-01-marketplace-distribution-readiness.md](dx-01-marketplace-distribution-readiness.md) | [#119](https://github.com/synchz/agent-toolkit-for-android/pull/119) |
| DX-02 | Non-destructive aat init onboarding | [dx-02-aat-init-onboarding.md](dx-02-aat-init-onboarding.md) | [#110](https://github.com/synchz/agent-toolkit-for-android/pull/110) |
| DX-03 | Automatic project detection | [dx-03-automatic-project-detection.md](dx-03-automatic-project-detection.md) | [#115](https://github.com/synchz/agent-toolkit-for-android/pull/115) |
| DX-05 | Fast-path routing for simple tasks | [dx-05-fast-path-routing.md](dx-05-fast-path-routing.md) | [#116](https://github.com/synchz/agent-toolkit-for-android/pull/116) |
| DX-07 | Deterministic CI drop-in templates | [dx-07-ci-dropin-templates.md](dx-07-ci-dropin-templates.md) | [#118](https://github.com/synchz/agent-toolkit-for-android/pull/118) |
| DX-08 | Clean onboarding benchmark | [dx-08-onboarding-benchmark.md](dx-08-onboarding-benchmark.md) | [#122](https://github.com/synchz/agent-toolkit-for-android/pull/122) |
