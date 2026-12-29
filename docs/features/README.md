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
other than `<script>`, `<style>` or `<textarea>` also do not count; the
check fails closed on them. A tag line such as `<span>` inside a list item
that is known to be open (its first line follows a blank line, a column-0
heading or the start of the document, and every line since is indented to
its content) ends with the item, so it does not hide the headings after
it. An item that is empty, or whose marker is followed by five or more
columns of whitespace (`-<tab><tab>item`), has its content one column
after the marker. Any other type 6 or type 7 HTML block inside a list item
runs to the next blank line, though Markdown ends it at the first line that
leaves the item, so the check fails closed on the headings right after it.
HTML blocks of types 1 to 5 (`<pre>`, `<script>`, `<style>`, `<textarea>`,
`<!-- -->`, `<? ?>`, `<!X >` and CDATA) keep their own end conditions,
inside a list item or not. A closing or self-closing tag of `pre`,
`script`, `style` or `textarea` alone on a line, such as `</pre>` or
`<pre/>`, is a tag line like any other: where it does not continue a
paragraph, at the top level or on a line that leaves a list item, it starts
an HTML block that runs to the next blank line. Only spaces and tabs count
as whitespace after a list marker, so a no-break space there is item
content. A fence opened inside a list item known to be open ends at the
first non-blank line indented less than the item's content, and a column-0
fence line there opens a new fence. Lines end only at LF, CR or CR LF, not
at U+2028, U+0085 or a form feed. Where the check cannot tell how Markdown
reads a fence, HTML block or comment, so that later fences and blocks could
be read differently, it fails closed: no heading after that point counts.
That covers a line indented less than an indented fence whose list item is
not known, a fence or HTML block opened inside an HTML block or comment
that Markdown may end sooner or not have at all, and an HTML block that
ends with a comment still open in it. A heading that leaves a `<!--` open
does not count. Files in subdirectories, such as images, index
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
| DOCS-1228 | User guide, documentation index and screenshots | [docs-1228-user-documentation.md](docs-1228-user-documentation.md) | [#128](https://github.com/synchz/agent-toolkit-for-android/pull/128) |
| DX-01 | Marketplace distribution readiness | [dx-01-marketplace-distribution-readiness.md](dx-01-marketplace-distribution-readiness.md) | [#119](https://github.com/synchz/agent-toolkit-for-android/pull/119) |
| DX-02 | Non-destructive aat init onboarding | [dx-02-aat-init-onboarding.md](dx-02-aat-init-onboarding.md) | [#110](https://github.com/synchz/agent-toolkit-for-android/pull/110) |
| DX-03 | Automatic project detection | [dx-03-automatic-project-detection.md](dx-03-automatic-project-detection.md) | [#115](https://github.com/synchz/agent-toolkit-for-android/pull/115) |
| DX-05 | Fast-path routing for simple tasks | [dx-05-fast-path-routing.md](dx-05-fast-path-routing.md) | [#116](https://github.com/synchz/agent-toolkit-for-android/pull/116) |
| DX-07 | Deterministic CI drop-in templates | [dx-07-ci-dropin-templates.md](dx-07-ci-dropin-templates.md) | [#118](https://github.com/synchz/agent-toolkit-for-android/pull/118) |
| DX-08 | Clean onboarding benchmark | [dx-08-onboarding-benchmark.md](dx-08-onboarding-benchmark.md) | [#122](https://github.com/synchz/agent-toolkit-for-android/pull/122) |
| FIX-125 | List item follow-ups in the feature docs check | [fix-125-feature-docs-list-nits.md](fix-125-feature-docs-list-nits.md) | [#126](https://github.com/synchz/agent-toolkit-for-android/pull/126) |
| ORCH-01 | Contract-driven specialist orchestration architecture and baseline | [orch-01-capability-integration-design.md](orch-01-capability-integration-design.md) | Issue [#130](https://github.com/synchz/agent-toolkit-for-android/issues/130); pull request not yet opened |
| ORCH-02 | Canonical skill wiring and context budget validation | [orch-02-skill-wiring.md](orch-02-skill-wiring.md) | Issue [#131](https://github.com/synchz/agent-toolkit-for-android/issues/131); pull request not yet opened |
| ORCH-03 | Standardized specialist handoff contracts | [orch-03-agent-handoffs.md](orch-03-agent-handoffs.md) | Issue [#132](https://github.com/synchz/agent-toolkit-for-android/issues/132); pull request not yet opened |
| ORCH-04 | Runtime specialist binding and mandatory security review gates | [orch-04-specialist-routing.md](orch-04-specialist-routing.md) | Issue [#133](https://github.com/synchz/agent-toolkit-for-android/issues/133); pull request not yet opened |
| ORCH-05 | Unified interactive coordination through the orchestrate skill | [orch-05-interactive-coordination.md](orch-05-interactive-coordination.md) | Issue [#134](https://github.com/synchz/agent-toolkit-for-android/issues/134); pull request not yet opened |
| ORCH-06 | Specialist orchestration verified through live execution and benchmarks | [orch-06-specialist-integration.md](orch-06-specialist-integration.md) | Issue [#135](https://github.com/synchz/agent-toolkit-for-android/issues/135); pull request not yet opened |
