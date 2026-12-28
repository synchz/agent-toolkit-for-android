# Maintaining Agent Toolkit for Android

These are instructions for working on the toolkit itself. They are not
instructions for an Android app that uses the toolkit; that guidance lives in
[templates/consumer-claude-guidance.md](../templates/consumer-claude-guidance.md).
Never copy this file into a consumer project.

## Scope

- This repository contains reusable Claude Code assets for Android
  development: skills, agents, a validator and documentation.
- Claude Code only. Do not add adapters for other assistants.
- No Android application, Gradle project or sample app lives here. The
  demonstration app is a separate repository. See
  [docs/decisions/001-toolkit-and-consumer-separation.md](../docs/decisions/001-toolkit-and-consumer-separation.md).
- What is public, what stays in a maintainer's private workspace and what a
  consumer copies is set out in
  [docs/repository-boundaries.md](../docs/repository-boundaries.md).
- Add one capability at a time. Do not create placeholder skills, agents,
  hooks or scripts for future work.

## Layout

- `.claude/skills/<name>/` - canonical skills. Anything a skill needs must be
  inside its own directory, because consumers copy that directory alone.
- `.claude/agents/<name>.md` - canonical agents.
- `commands/<name>.md` - plugin commands (`/agent-toolkit-for-android:<name>`).
  They live at the repository root, not in `.claude/commands/`, so they are
  not loaded as project commands of this repository and never shadow
  built-in commands such as `/help`. Each one runs a read-only `aat`
  subcommand, or only the read-only actions of one (`vibe preview` and
  `vibe status`); the manifest `commands` value is `./commands/`.
- `packs/<pack-id>/` - optional capability packs. The toolkit is Android
  only; the one pack is `pack-specialist-devices` (Wear OS, Glance widgets,
  Android TV, Android Auto, Android XR and foldables): a `pack.json` manifest
  and the pack's own `agents/` and `skills/`. It is not part of the plugin;
  the manifest never names it and it is `default_enabled: false`.
  `aat packs enable` copies it into a consumer project on request.
  `scripts/packs.py` holds the rules; see [docs/packs.md](../docs/packs.md).
- `catalog/` - the capability inventory, the discovery routing metadata and
  the discovery benchmark; `scripts/registry.py` searches them.
- `templates/` - text consumers merge into their own files.
- `docs/` - how the toolkit works, how to install it, current status, sources,
  decisions and verification records.
- `scripts/` - the structural validator and its tests.
- `schemas/` - versioned schemas of the JSON output, with examples; see
  [docs/schemas.md](../docs/schemas.md).
- `.claude-plugin/plugin.json` - plugin manifest. The repository root is the
  plugin root; the manifest points at the `.claude/` paths and `commands/`
  above, so each asset has one copy. Its `agents` list must name every agent
  file.
- `.claude-plugin/marketplace.json` - local marketplace. It lists one plugin
  whose `source` is `./`, the repository root, so a local install uses the
  same files. Keep its plugin `name` equal to the manifest `name`.
- `.claude/CLAUDE.md` - this file. It lives here, not at the root, because
  Claude Code does not load a `CLAUDE.md` at a plugin root and
  `claude plugin validate` warns about one; Claude Code reads
  `.claude/CLAUDE.md` as project instructions.

## Rules for reusable assets

- Portable: no absolute paths, no references to folders outside this
  repository, no dependence on the author's machine.
- Generic: use placeholders such as `<feature>`; never hardcode an example
  app's name, package or feature.
- Use only frontmatter fields documented for Claude Code skills and
  subagents. Check the current official documentation before adding a field,
  and update the field lists in `scripts/validate_toolkit.py` to match.
- Quote any frontmatter value that contains a colon followed by a space.
- Agents do not coordinate by existing. Describe who invokes what; do not
  write instructions that assume automatic orchestration.

## Evidence

Keep three levels distinct in every document and report:

1. **Structurally valid** - the validator passes.
2. **Exercised in Claude** - a real Claude Code session discovered and invoked
   the asset.
3. **Verified in Android** - a consumer project generated with the asset built
   and ran, with recorded commands and results.

Never report a higher level from evidence of a lower one. Record what was run,
its exit code and what was not run in `docs/verification/`, and keep
[docs/status.md](../docs/status.md) current. The README lists only capabilities
that exist.

## Validation

The scripts and tests require Python 3.11 or newer, standard library only. Run
from the repository root before proposing a commit:

```
python -m unittest scripts.test_validate_toolkit scripts.test_check_claude_code scripts.test_aat scripts.test_schemas scripts.test_installation_docs scripts.test_live_smoke scripts.test_discovery_workspace scripts.test_discovery_modules scripts.test_discovery_environment scripts.test_discovery_build scripts.test_discovery_sources scripts.test_discovery_test_sources scripts.test_discovery_indicators scripts.test_inspect_project scripts.test_detect scripts.test_init scripts.test_contracts scripts.test_runstore scripts.test_verifier scripts.test_refine scripts.test_worker scripts.test_scheduler scripts.test_worksource scripts.test_review scripts.test_designcheck scripts.test_background scripts.test_devicematrix scripts.test_maintenance scripts.test_release scripts.test_evaluation scripts.test_boundaries scripts.test_devicerunner scripts.test_aat_workflow scripts.test_inventory scripts.test_registry scripts.test_discovery_commands scripts.test_runtime scripts.test_checkpoint scripts.test_orchestrator scripts.test_ui_pipeline scripts.test_packs scripts.test_perfcompare scripts.test_orchestration_patterns scripts.test_specialist_workflows scripts.test_security_audit scripts.test_reliability scripts.test_onboarding_benchmark scripts.test_clarification scripts.test_recorder scripts.test_exporter scripts.test_vibe scripts.test_vibe_acceptance scripts.test_reference_docs scripts.test_studio_config scripts.test_cli_shortcuts scripts.test_feature_docs scripts.test_fast_path scripts.test_ci_templates
python scripts/validate_toolkit.py
python scripts/validate_toolkit.py --format json
python scripts/aat.py security-audit --root . --format text
```

After changing an agent, skill, plugin command or script, regenerate the
permission manifest and SBOM with
`python scripts/aat.py security-audit --root . --write-manifests` and commit
them with the change.

[docs/ci.md](../docs/ci.md) lists these with the pinned Ruff check and the CI
workflow. Keep that page and `.github/workflows/ci.yml` in step. Ruff is a
developer and CI tool; never import it from `scripts/*.py`.

Use `py` in place of `python` on Windows if that is how Python is installed.
When adding a validator rule, add a failing fixture test for it and tag the
rule `CLAUDE` only if the official documentation states it; everything else
is `TOOLKIT`. Do not present a toolkit convention as a Claude requirement.

Runtime behaviour is checked with
[docs/verification/smoke-test-architecture.md](../docs/verification/smoke-test-architecture.md),
which needs a signed-in Claude Code session.

## Git

- Work on a feature or fix branch from `beta`. Changes flow from `beta` to
  `develop` by pull request, and from `develop` to `main` only after a
  real-device test. `main` is the default stable branch. See
  [CONTRIBUTING.md](../CONTRIBUTING.md). Do not reset, force-checkout or rewrite
  history.
- Do not push, create remotes, merge, tag releases or publish anything unless
  the user asks for that specific action. Naming a feature does not by itself
  authorize pushing or opening a pull request; see Scope of a task below.

## Contributor workflow

### Scope of a task

- Implement only the assigned feature.
- Create a branch and local commits when requested.
- Push the feature branch and open its pull request only when the task
  explicitly authorizes publication.
- Authorization to open a pull request does not authorize merging, tagging or
  releasing.

### Branch

- Create the branch from an up to date `origin/beta`, without tracking it:

  ```
  git fetch origin
  git switch --no-track -c feat/epic-<N>-f<NN>-<MM>-<slug> origin/beta
  ```

- The slug is 2 to 5 lowercase hyphenated words. Examples:
  `feat/epic-1-f01-14-live-smoke-tests` and
  `feat/epic-2-f02-03-gradle-discovery`. A task may batch two features, for
  example `feat/epic-1-f01-12-13-tests-ci`.
- [CONTRIBUTING.md](../CONTRIBUTING.md) names `feature/<issue>-<slug>`; planned
  roadmap features use the `feat/epic-...` form above.
- One feature per branch and one pull request per branch, except a batch the
  task names. Several features in parallel use one git worktree each.
- Never commit to or push `beta`, `develop` or `main`.

### Implement

- Read the spec and acceptance criteria in the feature file first.
- Change only what the feature needs. Follow the Scope and Rules for reusable
  assets sections above.
- Add or update tests for each acceptance criterion.
- Put findings outside the feature in the Limits part of the pull request, not
  in the diff.

### Before each commit

- Run the targeted tests for the changed code and
  `python scripts/validate_toolkit.py`. Also run `ruff check --no-cache .` once
  the repository has a Ruff configuration (`ruff.toml`).
- Run the full suite documented in [CONTRIBUTING.md](../CONTRIBUTING.md), and
  every script listed under Validation above, before marking the pull request
  ready for review.
- When the full suite is run separately, open a draft pull request and list
  the full suite as NOT RUN.
- Repeat the required checks after every revision.
- Do not mark the pull request ready or merge it until all required
  verification is complete.
- Never report a check as passed unless it ran. Record the command, exit code
  and Python version, and list what was not run. Checks that run before a
  commit apply to the tested tree (`git write-tree` after staging); report
  them against the resulting commit only when its tree matches.
- Live Claude Code or model runs happen only behind an explicit `--live` flag
  that is off by default, and never in CI. Report BLOCKED rather than pass
  when the session or authorization is missing.

### Commits

- Stage named files, never `git add -A` or `git add .`. Check
  `git diff --cached` before committing.
- Keep commits small and focused. The subject is one imperative sentence with
  no type prefix, like the history of `beta`.
- Plain forward commits only: no `--amend`, rebase, `reset` of pushed commits,
  force-push or `--force-with-lease`, no branch deletion, no tags and no
  merging, including `gh pr merge`.
- If `beta` has moved and the branch needs it, or a conflict appears, stop and
  report instead of resolving it by rewriting history.
- No co-author, "Generated with" or other tool trailers or bylines in commit
  messages or pull request text. Do not change git config.
- No secrets, keys, tokens, `.env` files, home directory paths, machine names
  or user names in any file, commit message or pull request text.

### Pull request

- When publication is authorized, push only the feature branch. Write the
  body to a file outside the repository, for example under `$TMPDIR`, and pass
  it to `gh`:

  ```
  git push -u origin <branch>
  gh pr create \
    --draft \
    --base beta \
    --head <branch> \
    --title "<title>" \
    --body-file <file>
  ```

- The title is one imperative sentence with the feature id in parentheses, for
  example "Add a single test-suite command (F01.12)".
- The body opens with a summary paragraph saying what changes and what is
  unchanged, followed by these bold-labelled parts:
  - **Changes**: what the pull request changes.
  - **Verification**: exact commands, exit codes, Python versions and the
    commit SHA each ran on, and a plain statement of what was not run.
  - **Limits**: what the pull request does not do.
- Write plain factual prose. Make no claim without a run behind it.

### After opening the pull request

- Print its URL and stop. Do not start another feature, respond to review by
  rewriting history, or merge.
- Wait for review. Changes requested in review are new commits on the same
  branch when the task asks for them.
