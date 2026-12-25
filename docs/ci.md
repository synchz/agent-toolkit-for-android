# Continuous integration

`.github/workflows/ci.yml` runs the same commands as this page. Run them
locally before opening a pull request. Change this page and the workflow
together.

## Commands

Run from the repository root, with Python 3.11 and with Python 3.13:

```
ruff check --no-cache .
python -c "from scripts.test_validate_toolkit import HAS_GIT; raise SystemExit(not HAS_GIT)"
python -m unittest scripts.test_validate_toolkit scripts.test_check_claude_code scripts.test_aat scripts.test_schemas scripts.test_installation_docs scripts.test_live_smoke scripts.test_discovery_workspace scripts.test_discovery_modules scripts.test_discovery_environment scripts.test_discovery_build scripts.test_discovery_sources scripts.test_discovery_test_sources scripts.test_discovery_indicators scripts.test_inspect_project scripts.test_detect scripts.test_init scripts.test_contracts scripts.test_runstore scripts.test_verifier scripts.test_refine scripts.test_worker scripts.test_scheduler scripts.test_worksource scripts.test_review scripts.test_designcheck scripts.test_background scripts.test_devicematrix scripts.test_maintenance scripts.test_release scripts.test_evaluation scripts.test_boundaries scripts.test_devicerunner scripts.test_aat_workflow scripts.test_inventory scripts.test_registry scripts.test_discovery_commands scripts.test_runtime scripts.test_checkpoint scripts.test_orchestrator scripts.test_ui_pipeline scripts.test_packs scripts.test_perfcompare scripts.test_orchestration_patterns scripts.test_specialist_workflows scripts.test_security_audit scripts.test_reliability scripts.test_onboarding_benchmark scripts.test_clarification scripts.test_recorder scripts.test_exporter scripts.test_vibe scripts.test_vibe_acceptance scripts.test_reference_docs scripts.test_studio_config scripts.test_cli_shortcuts scripts.test_feature_docs scripts.test_fast_path scripts.test_ci_templates
python scripts/validate_toolkit.py
python scripts/validate_toolkit.py --format json
python scripts/aat.py security-audit --root . --format text
```

Use `py` in place of `python` on Windows if that is how Python is installed.
Each command must exit 0.

- The **suite** is the third command. It uses the standard library only and
  needs no credentials. Invalid input lives in its fixtures and in
  `schemas/examples/invalid/`, so it cannot fail the stand-alone validator.
- The **git check** is the second command. Without a git that accepts the
  validator's read options (2.45 or newer), the git-backed tests skip instead
  of running, so CI fails first.
- The **security audit** is the last command. It checks that
  `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json` match the
  repository, that no file holds secret-like text, that no script reaches the
  network, that agents, skills and commands stay read-only and that the
  security policy pages exist. It writes nothing. After changing an agent,
  skill, command or script, run it with `--write-manifests` and commit the two
  catalog files. See [cli.md](cli.md#security-audit).
- **Ruff** is version 0.17.6. Install it outside this repository, for example
  in a virtual environment: `pip install ruff==0.17.6`. `ruff.toml` refuses any
  other version. It is not a dependency of the toolkit and `scripts/*.py` never
  import it. Only `ruff check` runs; `ruff format` is not used. `--no-cache`
  keeps Ruff from writing to the checkout.

## Workflow

- The `checks` job runs on `ubuntu-latest`, once for Python 3.11 and once
  for 3.13, with a 45-minute limit per job.
- The `feature docs` job runs on pull requests only; see
  [Feature docs check](#feature-docs-check).
- Runs on pull requests to `beta`, `develop` and `main`, and on pushes to
  `beta`, `develop` and `main`.
- Has `contents: read` permission and uses no repository secrets, including on
  pull requests from forks. Checkout does not keep its token.
- Installs actionlint 1.7.7 from its official release tarball for linux
  amd64, after checking the tarball against its published SHA-256, so the
  actionlint test of `scripts.test_ci_templates` runs instead of skipping.
  The suite step sets `AAT_REQUIRE_ACTIONLINT=1`, which makes that test fail
  if actionlint is missing. Locally the test skips without actionlint. The
  GitLab and Jenkins linters are not installed.
- Pins each action to a full commit SHA:

| Action | Tag | Commit |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | v7.1.0 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| `astral-sh/ruff-action` | v4.1.0 | `278981a28ce3188b1e39527901f38254bf3aac89` |

A failed step fails the check on the pull request. Making the check required
on `beta` is a GitHub repository setting; the workflow file cannot enforce it.

## Feature docs check

The `feature docs` job of `.github/workflows/ci.yml` runs only on
`pull_request` events, on `ubuntu-latest` with Python 3.13 and a 10-minute
limit. It checks out with `fetch-depth: 0`, so the base branch is present,
and runs:

```
python3 scripts/check_feature_docs.py --base origin/<base branch> --head HEAD --branch <head branch>
```

The branch names come from `github.base_ref` and `github.head_ref` through
step environment variables. The script compares `<base>...<head>` with
`git diff --name-only` and reads files from the head revision:

- A feature doc is a Markdown file directly under `docs/features/`, named
  `<story-id>-<slug>.md`, other than an index file: `README.md` or
  `INDEX.md` in any case, such as `readme.md` or `index.md`. Files in
  subdirectories of `docs/features/`, such as images, and files that do not
  end in `.md` are not feature docs. The `.md` suffix is matched in any
  case: a file named `x.MD` or `x.Md` is a feature doc, satisfies the gate
  and is checked for the sections like `x.md`.
- A branch whose name starts with `feat/`, `feature/` or `fix/`, in any
  case (for example `Feat/`, `FIX/` or `Feature/`), fails unless it adds or
  changes a feature doc that still exists at the head revision. Other
  branches do not need one.
- On every branch, each changed feature doc must contain the headings
  Requirement, Use cases, Acceptance criteria, What was implemented, Out of
  scope and known limits, Tests and evidence, and Follow-ups, at any level
  and in any case. Each heading must start at column 0, with `#` as the
  first character of the line; a heading indented by any number of spaces
  does not count, even where Markdown would render it, so a heading cannot
  be hidden in a code block nested in a list item. A heading in a
  blockquote, such as `> ## Requirement`, does not count either. Headings
  inside fenced code blocks and HTML comments do not count. A fence of backticks or
  tildes closes only on a line of the same character, at least as long as
  the opening run, with nothing but whitespace after it. A fence opened
  inside a list item known to be open ends at the first non-blank line
  indented less than the item's content, and a column-0 fence line there
  opens a new fence; a fence indented one to three spaces at the top level
  closes on a closing fence of any indent up to three spaces. Lines end
  only at LF, CR or CR LF, not at U+2028, U+0085 or a form feed. HTML comments,
  including ones spanning several lines, are removed before headings are
  looked for; a `<!--` inside an inline code span does not open a comment.
- Only column-0 ATX headings count. Headings inside CommonMark raw HTML
  blocks do not count: `<pre>`, `<script>`, `<style>` and `<textarea>` run
  to their closing tag, `<?` to `?>`, `<!` and a letter (such as
  `<!DOCTYPE`) to `>`, `<![CDATA[` to `]]>`, and a block tag such as
  `<div>` or `<details>`, or a complete tag alone on a line that does not
  continue a paragraph, to the next blank line. A tag line after a list
  item or block quote line, indented less than the item's content (a tag
  line never continues a block quote), ends the container and starts a
  block, even after lazy continuation lines or a fence in the container,
  so `- item` followed by `<span>` and headings hides those headings.
  Columns are counted with tab stops of four from the start of the line,
  so after `-<tab>item` the content is at column 4 and a `<span>` indented
  2 or 3 spaces ends the item. An
  unclosed HTML block runs to the end of the document. A `<!--` inside a
  `<script>`, `<style>` or `<textarea>` block is text. The check fails
  closed, not counting the heading, on a heading on the same line as the
  end of a comment (`<!-- c -->## Requirement`), on headings after a code
  span that crosses lines and contains `<!--`, on setext headings, on
  headings after a `<!--` inside any other HTML block (a browser reads it
  as a comment), and on headings right after a tag line that follows a
  paragraph indented by two or more spaces, which may be in a list item.
  A complete tag line such as `<span>` inside a list item that is known
  to be open does not hide the headings after the item: the block it
  starts ends at the first line indented less than the item's content,
  such as a column-0 heading. The item is known to be open when its first
  line follows a blank line, a column-0 heading or the start of the
  document, and every line since then is indented at least to its content
  column, with no blank line, fence, HTML block or HTML comment between.
  The content column follows the CommonMark list item rules: one column
  after the marker when the item is empty (`-` alone) or when five or more
  columns of whitespace follow the marker (`-     item`,
  `-<tab><tab>item` or `-<tab>   item`), so `  <span>` after
  `-<tab><tab>item`, or after `- a` and `  -<tab>b`, is inside the outer
  item. Any other type 6 or type 7 HTML block inside a list item runs to
  the next blank line, though Markdown ends it at the first line that
  leaves the item, so the check fails closed on the headings right after
  it. HTML blocks of types 1 to 5 (`<pre>`, `<script>`, `<style>`,
  `<textarea>`, `<!-- -->`, `<? ?>`, `<!X >` and CDATA) keep their own end
  conditions, inside a list item or not. That covers a block tag such as
  `<div>` in a list item and a tag line in a list item that the check does
  not know to be open, for example one whose first line follows paragraph
  text. A closing or self-closing tag of `pre`, `script`, `style` or
  `textarea` alone on a line, such as `</pre>` or `<pre/>`, is a tag line
  like any other, as in the CommonMark reference implementations: where it
  does not continue a paragraph, at the top level or on a line that leaves
  a list item, it starts an HTML block that runs to the next blank line.
  Only spaces and tabs count as whitespace after a list marker, so a
  no-break space or other Unicode space there is item content.
  Container tracking is approximate; when unsure, the check lets an HTML
  block start, which hides headings rather than counting them. Where that
  guess may differ from Markdown about later fences and blocks, the check
  stops counting headings for the rest of the document: on a line
  indented less than a fence indented two or three spaces whose list item
  is not known, on a line opening a fence or an HTML block with its own
  end condition inside an HTML block that Markdown may end sooner or not
  have at all, on a line opening a fence or any HTML block inside a
  comment that Markdown may end sooner (one opened inside a line of text,
  or an indented comment block in a list item that is not known to be
  open), and at the end of an HTML block with a comment still open in it.
  A heading that leaves a `<!--` open does not count.
- Exit 0 passes and 1 fails. Exit 2 means the check could not run, for
  example when the base does not resolve or git fails to read a changed
  feature doc at the head revision. A feature doc deleted on the head
  branch is not an error; it is simply not counted.

The convention and the index of feature documents are in
[features/README.md](features/README.md). Its tests,
`scripts.test_feature_docs`, are part of the suite above.
## Templates for Android projects

`templates/ci/` holds GitHub Actions, GitLab CI and Jenkins templates that run
`aat inspect`, `verify`, `gate` and `security-audit` in a consumer Android
project. They are not workflows of this repository. See
[ci-templates.md](ci-templates.md); `scripts.test_ci_templates`, part of the
suite above, checks them.

## Device runner workflow

`.github/workflows/device-runner.yml` is a separate workflow that runs
`scripts/devicerunner.py` with a connected test on an Android emulator. It
runs on demand and on pull requests to `beta` that change the runner, its
tests or the workflow. See [device-runner.md](device-runner.md). Its unit tests,
`scripts.test_devicerunner`, are part of the suite above.

## Onboarding benchmark workflow

`.github/workflows/onboarding-benchmark.yml` is a separate workflow for
DX-08. It runs on demand (`workflow_dispatch`) and on pull requests to
`beta`, `develop` and `main` that change `scripts/onboarding_benchmark.py`,
its tests, `scripts/maintenance.py` or the workflow. On a fresh
`ubuntu-latest` runner it checks out the commit, records the runner (OS,
image, CPU count, memory, disk, Python), installs the toolkit by exporting the
committed files with `git archive` into a new directory, and runs
`aat onboarding-benchmark --runs 5` from that copy in text and JSON. The
install and the benchmark run inside a network namespace with no network
(`sudo unshare --net`, then back to the runner user), and a connection
attempt in that namespace must fail. The temporary directory the benchmark
uses is listed before and after the run and must be empty afterwards. The
output is uploaded as the artifact `onboarding-benchmark-<commit>`. It uses no
secret and no Claude Code CLI. See
[verification/onboarding-benchmark.md](verification/onboarding-benchmark.md).

## Security workflows

CodeQL and the security scans run on pushes to and pull requests against
`beta`, `develop` and `main`, weekly on a schedule and on demand. Scorecard
runs on pushes to `main` only, on `branch_protection_rule` events, weekly on
a schedule and on demand (`workflow_dispatch`). Each of the three pins its
actions to a full commit SHA, sets a time limit and does not keep the
checkout token. See [security.md](security.md#continuous-integration).

- `.github/workflows/codeql.yml`: CodeQL analysis of the Python code. The
  job has `actions: read`, `contents: read` and `security-events: write`.
- `.github/workflows/security-scans.yml`, with `contents: read`:
  - Bandit 1.9.4: `bandit -r scripts/ -x 'scripts/test_*.py' -ll -ii`. Medium
    or higher severity and confidence fail. The four accepted findings carry
    a `# nosec` comment with the reason on the line above.
  - gitleaks 8.30.1, the Linux x64 release binary downloaded from the
    gitleaks releases page and checked against its published SHA-256 digest
    before it runs, with `.gitleaks.toml` (default rules plus an allowlist
    for the made-up test fixtures only). The checkout uses
    `fetch-depth: 0`. Each run makes two scans, both with
    `--verbose --redact --config .gitleaks.toml`:
    - `gitleaks git` over the history. `pull_request` passes
      `--log-opts="-m <base>..<head>"` and `push` passes
      `--log-opts="-m <before>..<after>"`; a push that creates a branch
      (`before` is all zeros), `schedule` and `workflow_dispatch` pass
      `--log-opts="-m --all --full-history"`, the full history of every ref in
      the checkout. `-m` scans each merge commit against every parent, and
      neither `--first-parent` nor `--no-merges` is used, so merge and
      second-parent commits are covered.
    - `gitleaks dir .` over the final checked-out tree, for every event.

    The event SHAs reach the script only through step environment
    variables, and each is checked to be a full 40-character SHA before
    use. No token or secret is passed to the step.
  - `python scripts/validate_toolkit.py` and
    `python scripts/aat.py security-audit --root . --format text`.
- `.github/workflows/scorecard.yml`: OpenSSF Scorecard, also on
  `branch_protection_rule`, with `read-all` at the top level and
  `security-events: write` and `id-token: write` for its job.

| Action | Tag | Commit |
|---|---|---|
| `github/codeql-action` (`init`, `analyze`, `upload-sarif`) | v4.39.7 | `536ab0cf61cdc964bbc218ac93b5274e7c297b2c` |
| `ossf/scorecard-action` | v2.6.0 | `23f22cd43608bae7a1f1fa2603d7314dee9538a5` |
| `actions/upload-artifact` | v7.0.2 | `cf430e030ddbb5b0abf93d22962f4752f3646cd9` |

Bandit and gitleaks are CI tools, like Ruff; `scripts/*.py` never import
them. To run them locally, install them outside this repository, for example
`pip install bandit==1.9.4` in a virtual environment and the gitleaks 8.30.1
release binary, then run
`gitleaks git --verbose --redact --config .gitleaks.toml --log-opts="-m --all --full-history"` and
`gitleaks dir --verbose --redact --config .gitleaks.toml .` from the
repository root.
`.github/dependabot.yml` proposes weekly action updates against `beta`.

## Not part of this CI

- `claude plugin validate` and the plugin lifecycle run recorded in
  [verification/installation-lifecycle.md](verification/installation-lifecycle.md)
  are maintainer commands. They need the Claude Code CLI.
- Live Claude Code sessions, `aat doctor` against a real `claude`, Gradle and
  Android emulator runs.
- Live runs of `scripts/live_smoke.py`. Its deterministic tests,
  `scripts.test_live_smoke`, use a stub `claude`; they are part of the local
  suite command and not yet of the CI test step. The runner itself
  starts no `claude` process without `--live`, and refuses to run when the
  `CI` environment variable is set. Live runs are maintainer runs and need no
  credential or secret in CI.

A passing run shows that the assets are structurally valid. It is not evidence
that they were exercised in Claude or verified in Android.
