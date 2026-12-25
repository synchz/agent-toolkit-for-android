# DX-07: Deterministic CI drop-in templates

Pull request #118, branch `feat/dx07-ci-dropin-templates`, into `beta`.

## Requirement

The DX-07 row of the
[Post-RC Developer Experience Backlog](../roadmap.md#post-rc-developer-experience-backlog):
"Copyable GitHub Actions, GitLab CI and Jenkins templates that run the
deterministic checks in a consumer project". There is no separate spec file.
The behaviour the templates must have is set out in
[ci-templates.md](../ci-templates.md), and how the toolkit's own CI runs the
template tests is in [ci.md](../ci.md#workflow).

## Use cases

1. **Add the checks to a GitHub project.**
   - Actor: an Android team that uses GitHub Actions.
   - Goal: run `aat inspect`, `verify`, `gate` and `security-audit` on every
     pull request without a secret or a model.
   - Flow: copy `templates/ci/github-actions-aat-checks.yml` to
     `.github/workflows/aat-checks.yml`, replace `<toolkit-commit-sha>` with a
     reviewed full commit id, set `AAT_GRADLE_TASK` and `AAT_CRITERION`, and
     commit. Each run uploads the artifact `aat-toolkit-evidence` with
     `inspect.json` and `evidence.json`.
2. **Include the checks in an existing GitLab pipeline.**
   - Actor: an Android team with its own `.gitlab-ci.yml` and stages.
   - Goal: add the checks without losing the project's `stages`, image or
     variables.
   - Flow: copy `templates/ci/gitlab-ci-aat-checks.yml` to a file such as
     `ci/aat-checks.yml`, name it in `include:`, and override the hidden
     `.aat-toolkit` job for the stage, `AAT_TOOLKIT_SHA` and the image pinned
     by digest ([Including the GitLab template](../ci-templates.md#including-the-gitlab-template)).
3. **Run the checks on Jenkins.**
   - Actor: an Android team with a Jenkins declarative pipeline.
   - Goal: archive per-build evidence without touching the project's own
     files.
   - Flow: copy `templates/ci/Jenkinsfile.aat-checks` to `Jenkinsfile` or the
     job's script path, replace the toolkit commit and the image digest, and
     run the job. Evidence is archived from
     `aat-toolkit-evidence/build-<BUILD_NUMBER>/`.
4. **Upgrade the toolkit.**
   - Actor: the team that owns a copied template.
   - Goal: move to a newer toolkit revision on purpose.
   - Flow: review the toolkit changes, then replace `AAT_TOOLKIT_SHA` with the
     new full commit id in a change of its own.

## Acceptance criteria

Taken from the roadmap row and from [ci-templates.md](../ci-templates.md);
each is checked by `scripts/test_ci_templates.py`.

- Three templates exist under `templates/ci/`, one each for GitHub Actions,
  GitLab CI/CD and Jenkins, and nothing else is in that directory.
- Each runs the four checks in order: `inspect`, `verify`, `gate`,
  `security-audit`. A failing check fails the pipeline.
- No template reads a secret or credential, uses a `latest` tag or an
  unpinned action; actions are pinned to the same full commit SHAs as the
  toolkit's own workflows, and images are pinned by digest.
- The toolkit is fetched at a full 40-character commit id; a placeholder,
  branch or tag fails the first step.
- Every `aat` invocation parses with the real command-line parser.
- On GitHub and Jenkins, a build that changes, deletes or adds a toolkit file,
  or hides a change with an assume-unchanged or skip-worktree index flag,
  fails before the gate.
- Evidence is published only from `aat-toolkit-evidence`; a consumer's own
  `aat-out/` and other paths are left unchanged and not published. A passing
  run without both records fails.
- The GitLab template sets no global keyword and merges into a pipeline with
  its own build and deploy stages; each job removes its temporary directory
  in `after_script`, and only when that directory carries the mark
  `before_script` wrote for the job, is not a symbolic link and holds nothing
  but the mark, `toolkit` and `out`. A consumer directory or a symbolic link
  whose name matches `aat-<CI_JOB_ID>.*`, and the link's target, survive.
- On Jenkins, a symbolic link or unmarked content in `aat-toolkit-evidence`
  fails the build with consumer files unchanged, and a reused workspace never
  archives an earlier build's evidence.
- On Jenkins, the toolkit copy and the records live in a run directory that
  `mktemp -d` creates per build in `$WORKSPACE_TMP`, named
  `aat-toolkit-run.<BUILD_TAG>.<random>` with an ownership mark naming the
  job. Only a run directory verified as the template's (mark present, not a
  symbolic link, expected contents) is removed: this build's in `post`
  `cleanup`, and an earlier build's stale one in the first step. A consumer
  directory or a symbolic link whose name matches `aat-toolkit-run.*` or the
  old `aat-toolkit-out-*`, and the link's target, survive; no link is
  followed.
- The toolkit's CI installs a checksum-verified actionlint and requires the
  actionlint test to run there (`AAT_REQUIRE_ACTIONLINT=1`).

## What was implemented

- `templates/ci/github-actions-aat-checks.yml`,
  `templates/ci/gitlab-ci-aat-checks.yml` and
  `templates/ci/Jenkinsfile.aat-checks`: the templates.
- `scripts/test_ci_templates.py`: structure, pinning, secret, parser and
  include tests, and runs of each template's shell commands, in order, on a
  temporary git project with a stub `gradlew` against a local git copy of the
  toolkit. Provider linters run only when installed (`actionlint`) or when
  `AAT_CI_PROVIDER_LINT=1` is set (`glab ci lint`, the Jenkins
  `declarative-linter`).
- `.github/workflows/ci.yml`: an "Install actionlint" step (version 1.7.7,
  SHA-256 checked before extraction) and `AAT_REQUIRE_ACTIONLINT=1` on the
  test suite step, which also runs `scripts.test_ci_templates`.
- Documentation: [ci-templates.md](../ci-templates.md) (new), and updates to
  [ci.md](../ci.md), [development.md](../development.md),
  [architecture.md](../architecture.md),
  [repository-boundaries.md](../repository-boundaries.md),
  [roadmap.md](../roadmap.md), [status.md](../status.md), the README and
  `.claude/CLAUDE.md` (the test list).
- CLI, API and schema changes: none. The templates call the existing
  `aat inspect`, `verify`, `gate` and `security-audit` commands. No skill,
  agent or plugin command refers to the templates, and they are not part of
  the distributable set.

Merging `beta` at 2215f28 (pull request #117, DX-06) into this branch
conflicted in the test lists of `.claude/CLAUDE.md`,
`.github/workflows/ci.yml`, `docs/ci.md` and `docs/development.md`, which now
list both `scripts.test_studio_config` and `scripts.test_ci_templates`, and in
`docs/roadmap.md`, which keeps beta's removal of the DX-06 row and this
branch's DX-07 row. The README sentence on which DX items are implemented now
names DX-06 as well.

Merging `beta` at 300358a (pull request #110, DX-02) into this branch
conflicted in the same four test lists, which now list both `scripts.test_init`
and `scripts.test_ci_templates`, and in `docs/roadmap.md`, which now names
DX-02, the part of DX-04 its row names and DX-07 as implemented. The generated
catalog files merged without conflict, and regenerating them made no change.
The README sentence on which DX items are implemented now names DX-02 as well.

Merging `beta` at 6e1a4ed (pull request #122, DX-08) into this branch
conflicted in the same four test lists, which now list both
`scripts.test_onboarding_benchmark` and `scripts.test_ci_templates`, and in
`docs/roadmap.md`, which keeps this branch's DX-07 row and beta's DX-08 row.
The generated catalog files merged without conflict, and regenerating them
made no change.

Merging `beta` at d005029 (pull request #121) into this branch, after the
temporary-directory fix below, had no conflicts.

Merging `beta` at 149a745 (pull request #115, DX-03) into this branch
conflicted in the same four test lists, which now list both
`scripts.test_detect` and `scripts.test_ci_templates`, and in
`docs/roadmap.md`, which keeps both this branch's DX-07 sentence and beta's
DX-03 sentence. Regenerating the catalog files made no change.

A later review found that the Jenkins first step ran
`rm -rf "$WORKSPACE_TMP/aat-toolkit" "$WORKSPACE_TMP"/aat-toolkit-out-*`,
which removed any consumer directory or symbolic link with a matching name;
this was reproduced locally. The GitLab `after_script` had the same pattern
with `rm -rf "${TMPDIR:-/tmp}/aat-$CI_JOB_ID".*`. Both now remove only a
directory verified as the template's own, as the acceptance criteria above
describe. The GitHub template removes nothing: it writes only to a
`$RUNNER_TEMP` subdirectory, which the runner provides per job. Regression
tests in `scripts/test_ci_templates.py`:
`JenkinsPipelineRun.test_consumer_directories_matching_the_run_name_survive`,
`test_symlink_matching_the_run_name_and_its_target_survive`,
`test_stale_run_directory_of_an_earlier_build_is_removed`,
`test_run_directory_is_new_per_build_and_removed_after_it`,
`test_run_directory_changed_by_the_build_is_left_in_place`,
`GitLabPipelineRun.test_after_script_keeps_matching_entries_it_did_not_create`,
and the structural tests
`JenkinsStructure.test_evidence_is_per_build_and_removed_only_when_owned`,
`JenkinsStructure.test_toolkit_lives_in_a_new_run_directory_outside_the_workspace`
and `GitLabStructure.test_after_script_removes_only_this_jobs_directory`.
Each of the new pipeline and structural tests fails or errors against the
previous templates.

## Out of scope and known limits

- No real provider pipeline run: the templates have not been run on GitHub
  Actions, GitLab CI/CD or Jenkins infrastructure. The tests run their shell
  commands locally with a stub `gradlew`, so they do not show that the
  complete pipelines work on a real runner, executor or Jenkins controller.
  In particular, the Jenkins `script { env.AAT_RUN_DIR = sh(returnStdout:
  true, ...) }` step and the `post` `cleanup` condition are simulated by the
  test harness, not run by Jenkins.
- No native provider linter has run: `glab ci lint` for the GitLab template
  and the Jenkins `declarative-linter` for the Jenkinsfile were not run,
  locally or in the toolkit's CI. Their tests are skipped unless the tool is
  installed and `AAT_CI_PROVIDER_LINT=1` is set. actionlint runs in the
  toolkit's CI and is skipped locally when it is not on `PATH`.
- A GitLab job directory whose `after_script` never ran, for example because
  the runner stopped, is not removed by a later job.
- No record is signed: the evidence seal is a digest, not authenticated
  provenance. The supported trust model is a project build that is not
  hostile to its CI job; see
  [the trust model](../ci-templates.md#what-the-checks-prove-and-the-trust-model).
- On a GitLab shell executor, separate jobs and temporary directories are not
  isolation.
- No emulator or device is provided, so a connected test task needs the team's
  own agent setup. A passing run is not evidence of a skill or agent exercised
  in Claude, nor of an emulator or physical-device run.
- `docs/development.md` has no row for `scripts.test_ci_templates` in its
  table of test modules.

## Tests and evidence

Run on 8c103fe (tree c0dee71), which holds the temporary-directory fix on top
of the merge of `beta` at 6e1a4ed, with Python 3.13.5, Linux:

- `python3 -m unittest scripts.test_ci_templates`: exit 0, 96 tests, OK,
  3 skipped (actionlint was not on `PATH` and `AAT_CI_PROVIDER_LINT` was not
  set, so the three provider linter tests did not run).
- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0, 2900
  tests, OK, 4 skipped; the skipped tests were not listed by name.
- `python3 scripts/validate_toolkit.py`: exit 0, 0 warning(s).
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`,
  0 errors, 0 warnings.
- `python3 scripts/aat.py security-audit --root .`: exit 0, 7 of 7 checks
  passed. `--write-manifests` made no change to the permission manifest or
  the SBOM.
- `ruff check --no-cache .` (ruff 0.17.6): exit 0, all checks passed.

The commit that updates this page changes only this page; the validator, the
security audit, Ruff and `scripts.test_ci_templates` were run again against
it, and those results go in the pull request's Verification section. The
full suite was not run again on that commit.

CI run: see the pull request checks.

## Follow-ups

- Run each template once on its real CI system and record the commands and
  results in a record under `docs/verification/`.
- Run `glab ci lint` on the GitLab template and the Jenkins
  `declarative-linter` on the Jenkinsfile, and record the results.
- Add a `scripts.test_ci_templates` row to the test module table in
  [development.md](../development.md).
