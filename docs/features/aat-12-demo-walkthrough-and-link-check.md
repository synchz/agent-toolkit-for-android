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
  file, and no other file.
- A relative link whose target does not exist fails with its file, line and
  target. A relative link that resolves outside the repository fails.
- Links inside fenced code blocks and code spans, external links (any URL
  scheme or `//`) and in-page anchors are not checked; the fragment of a
  link is not checked.
- The check reads files only and never contacts the network.
- This repository has no broken relative link.
- The walkthrough states its limits: command line only, the `verify` sample
  uses a stand-in `gradlew`, and it is not Android verification.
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
  set of files read, and this repository having no broken links.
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

Not run: no Claude Code session, no Gradle build, no Android device or
emulator.

CI run: see the pull request checks.

## Follow-ups

- Decide whether to check link fragments against the target headings.
- Decide whether to extend the check to Markdown in `.claude/`, `commands/`,
  `packs/` and `templates/`.
- Run the walkthrough on Windows and macOS and record the results.
