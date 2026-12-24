# AAT-12: demo walkthrough and Markdown link check

Pull request #121 into `beta`. This page records what the change adds, how it
was checked and what it leaves out. Evidence levels follow
[status.md](../status.md): the work is structurally valid and tested with
fixtures; it was not exercised in a Claude Code session and not verified in
Android.

## Requirement

- Release readiness and its automated gates:
  [cli.md, Release readiness](../cli.md#release-readiness) and
  [release-watch.md, Release readiness](../release-watch.md#release-readiness).
  This change adds the `docs-links` gate to that list.
- The demo walkthrough row in [status.md](../status.md) and the Level 4 list
  in the [README](../../README.md) that links the walkthrough.
- There is no `aat-12` row in [roadmap.md](../roadmap.md); the sections above
  are the definition this change follows.

## Use cases

1. Release readiness catches a broken documentation link.
   - Actor: a maintainer preparing a release candidate.
   - Goal: know before release that no relative link in the documentation
     points at a missing file or outside the repository.
   - Flow: run `python3 scripts/aat.py release-readiness --root .`; the
     `docs-links` line reports the number of files, relative links and broken
     links, and names the first five broken links with file and line; the
     command exits 1 when the gate fails.
2. A new user follows a reproducible walkthrough of the command line.
   - Actor: a developer evaluating the toolkit.
   - Goal: see what each main `aat` command prints, without installing the
     plugin or building an Android app.
   - Flow: follow [demo-walkthrough.md](../demo-walkthrough.md) from the
     toolkit clone: create a temporary sample project, then run `doctor`,
     `inspect`, `start`, `find`, `show`, `workflow-plan`, `verify`, `gate`,
     `security-audit` and `release-readiness`, and remove the sample project.
3. A contributor checks links from code.
   - Actor: a contributor or a test.
   - Goal: get the broken links as data.
   - Flow: call `release.check_markdown_links(root)` and read
     `{"ok", "files", "links", "problems"}`; each problem has `file`, `line`,
     `target` and `reason`.

## Acceptance criteria

- `aat release-readiness` runs a `docs-links` automated gate alongside the
  validator, `boundaries`, `security-audit`, `reliability-drills` and
  `evaluation` gates, and `release.AUTOMATED_GATES` names it.
- The gate reads `README.md`, `CONTRIBUTING.md` and every `docs/**/*.md`
  file, and no other file. Each source is resolved to its real path first; a
  source whose real path is outside the repository, for example through a
  symbolic link, is reported as `source is outside the repository` and is
  never read.
- A relative link whose target does not exist fails with its file, line and
  target. A relative link that resolves outside the repository fails.
- Links inside fenced code blocks and code spans, external links (any URL
  scheme or `//`) and in-page anchors are not checked; the fragment of a
  link is not checked.
- A fence opens with up to three spaces of indentation, or up to three spaces
  beyond the content indentation of an enclosing list item, so a fence
  indented four or more spaces inside a list item is code. A fence closes
  only on a run of the same character, at least as long, followed by
  nothing but whitespace; a line such as three backticks followed by
  `kotlin` inside a block does not close it.
- An inline link needs its closing parenthesis, after an optional title in
  double quotes, single quotes or parentheses; `See [x](missing.md for
  details.` is not a link.
- A destination that starts on the line after the link text, or after a
  reference definition's label, is checked. The problem names the line where
  the link or definition starts.
- A link is skipped only when it is itself inside a code span; backticks
  inside a destination are kept as part of the file name.
- Markdown backslash escapes in a destination are decoded, then
  percent-encoding, so `foo\(bar\).md` names `foo(bar).md`.
- The check reads files only and never contacts the network.
- This repository has no broken relative link.
- The walkthrough states its limits: command line only, the `verify` sample
  uses a stand-in `gradlew`, and it is not Android verification.
- The walkthrough's sample repository is created with
  `git init --object-format=sha1`, so its commit id has the 40 hexadecimal
  characters `aat verify --revision` accepts, and its commit passes
  `-c commit.gpgsign=false`, so it works when signing is configured but not
  available. The prerequisites name Git 2.29 or newer.
- The walkthrough says that `doctor` exit 0 means no required check failed,
  not that every check is OK, and tells readers to read the unverified count.
- Release readiness still never publishes: `autoPublish` false,
  `publishBlocked` true and manual gates pending.

## What was implemented

- `scripts/release.py`: `check_markdown_links(root)`,
  `markdown_link_sources(root)`, `markdown_links(text)` and the helper
  `_local_path(target)`; a `docs-links` entry in `AUTOMATED_GATES`.
- `scripts/aat.py`: `_release_readiness` runs `check_markdown_links` and adds
  a `docs-links` result with the file, link and broken-link counts.
- `scripts/test_release.py`: tests for valid links, broken links with file,
  line and target, targets outside the repository, links inside code, the
  set of files read, and this repository having no broken links; for fences
  indented inside list items, the required closing parenthesis, destinations
  on the next line, closing fences with trailing text, backticks inside
  destinations, backslash escapes, and sources linked from outside the
  repository never being read (`README.md`, `CONTRIBUTING.md` and a `docs/`
  file). `DemoWalkthroughCase` checks the walkthrough's prerequisites, its
  sample `git` commands, which it runs under a Git configuration that
  defaults to SHA-256 and requires signing with no signing program, and its
  `doctor` exit-code wording.
- `docs/demo-walkthrough.md`: new walkthrough page.
- `docs/cli.md`, `docs/release-watch.md`, `docs/status.md`, `README.md`:
  describe the gate and link the walkthrough.
- `catalog/permission-manifest.v1.json`, `catalog/sbom.cdx.json`:
  regenerated with `aat security-audit --write-manifests`.
- This page, `docs/features/aat-12-demo-walkthrough-and-link-check.md`.
- CLI: no new command or option. `aat release-readiness` prints one more
  automated line, `docs-links`, and its exit code also depends on that gate.
- API: new public functions in `scripts/release.py` listed above.
- Schema: no schema file changed. The release readiness report gains a
  `docs-links` gate entry.

## Out of scope and known limits

- External links (http, https and other schemes) are never fetched or
  checked.
- Link fragments and in-page anchors are not checked against headings.
- Markdown outside `README.md`, `CONTRIBUTING.md` and `docs/` (for example
  skill, agent, command, pack and template files) is not checked.
- The link reader is not a full CommonMark parser. Indented code blocks
  (four spaces outside a list) and HTML blocks are read as ordinary text, and
  a lazy continuation line can end a list item early for fence detection;
  each of these can report a link that is not one, never skip a real one.
  Raw HTML links such as `<a href="...">` are not checked.
- The walkthrough was recorded on Linux; it needs a shell with `mktemp` and
  was not run on Windows. Its counts grow as the repository grows.
- The `verify` and `gate` steps of the walkthrough use a stand-in `gradlew`,
  not Gradle. No Android build ran and no device was used.
- No Claude Code session took part.

## Tests and evidence

Run in this worktree with Python 3.13.5 on Linux after merging `origin/beta`
(2215f28) into the branch.

On the merge commit `22b9a0c` (before this page was added):

- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0,
  `Ran 2683 tests`, `OK (skipped=1)`.
- `python3 scripts/validate_toolkit.py`: exit 0, `OK: structural checks
  passed, 0 warning(s), file set: git`.
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`.
- `python3 scripts/aat.py security-audit --root .`: exit 0, `security audit
  passed (7 of 7 checks passed)`; the permission manifest and SBOM match.
- `ruff check --no-cache .`: exit 0, `All checks passed!`.

With this page added, `release.check_markdown_links(".")` returned
`ok` true with 68 files, 619 relative links and 0 problems. The checks rerun
on the commit that adds this page are recorded in the pull request
Verification section.

After the review of `451d5d1`, `origin/beta` (300358a) was merged into the
branch and the link reader and the walkthrough were fixed as described in
the acceptance criteria above. Each fix has a regression test in
`scripts/test_release.py`; all of them fail on the code before the fix.
`python3 -m unittest scripts.test_release` ran 49 tests, OK, on the fixed
tree. The full checks on the resulting commit are recorded in the pull
request Verification section.

Not run: no Claude Code session, no Gradle build, no Android device or
emulator.

CI run: see the pull request checks.

## Follow-ups

- Decide whether to check link fragments against the target headings.
- Decide whether to extend the check to Markdown in `.claude/`, `commands/`,
  `packs/` and `templates/`.
- Run the walkthrough on Windows and macOS and record the results.
