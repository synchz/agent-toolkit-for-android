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
     The inspect and verify jobs upload
     `aat-toolkit-evidence/pipeline-<CI_PIPELINE_ID>/` when they succeed.
3. **Run the checks on Jenkins.**
   - Actor: an Android team with a Jenkins declarative pipeline.
   - Goal: archive per-build evidence without touching the project's own
     files.
   - Flow: copy `templates/ci/Jenkinsfile.aat-checks` to `Jenkinsfile` or the
     job's script path, replace the toolkit commit and the image digest, and
     run the job. `inspect.json` and `evidence.json` are archived from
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
- No template publishes a directory whose ownership it refused. On Jenkins
  nothing is archived, after a success or a failure, unless `post` `always`
  created this build's folder and copied every record into it, which it
  records in the pipeline variable `aatEvidenceCopied`, and the
  `.aat-toolkit-complete` marker that `always` writes only after that is
  then found with this build's text; only `inspect.json` and
  `evidence.json` are archived. On GitLab the jobs upload only
  `aat-toolkit-evidence/pipeline-<CI_PIPELINE_ID>/`, which exists only after
  their own `mkdir aat-toolkit-evidence` succeeded, the records were copied
  into a staging folder and the `.aat-toolkit-complete` marker was written
  there, when the staging folder is renamed to it; after the rename the job
  checks that the folder holds exactly its marker and records, and its
  artifacts use `when: on_success`; the gate job requires the marker. A
  consumer folder at `aat-toolkit-evidence/` or at the published path,
  committed or made during the job, fails the job and none of its files is
  uploaded, a forged marker in it included. A failed job, a failed Gradle
  task included, uploads nothing, and the gate job is not run.
- On Jenkins, the toolkit copy and the records live in a run directory that
  `mktemp -d` creates per build in `$WORKSPACE_TMP`, named
  `aat-toolkit-run.<BUILD_TAG>.<random>` with an ownership mark naming the
  job. Only a run directory verified as the template's (mark present, not a
  symbolic link, expected contents) and whose real parent is the real
  `$WORKSPACE_TMP` (the last part of its path not resolved) is removed; a
  marked directory anywhere else survives. It is removed in two places: this
  build's in `post`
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

Merging `beta` at 6da1c4b (pull request #119, DX-01) into this branch had no
conflicts.

Merging `beta` at c961fd3 (pull request #116, DX-05) into this branch
conflicted in the four test lists, which now list both `scripts.test_fast_path`
and `scripts.test_ci_templates`, and in `README.md` and `docs/roadmap.md`,
which keep both this branch's DX-07 text and beta's DX-05 text.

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

A seventh review found that both templates could still publish consumer
files after refusing their directory. On Jenkins, `post` `unsuccessful`
archived `aat-toolkit-evidence/build-<BUILD_NUMBER>/*.json` whenever the run
directory existed, also after `post` `always` had refused a folder the build
made, so a file such as `private.json` there was archived; this was
reproduced with the template's own steps. On GitLab, `artifacts: when:
always` with `paths: aat-toolkit-evidence/` uploaded a directory the checkout
already had after `mkdir` refused it, `notes.txt`, `inspect.json` and
`evidence.json` included; this was reproduced in the simulated pipeline.
Jenkins now archives only the two records, and only when the pipeline
variable `aatEvidenceCopied`, which `post` `always` sets after a successful
copy and which no shell step, environment variable or build parameter can
set, is true; the copy runs with `set -eu`, so a failed copy fails the build
and archives nothing. GitLab now writes each job's records into
`aat-toolkit-evidence/pipeline-$CI_PIPELINE_ID/`, created only after its
`mkdir aat-toolkit-evidence` succeeded, uploads only that folder, and the
gate reads its `evidence.json` from there. The ownership checks of the
previous round are unchanged, and the structural test that the two Jenkins
`aat_run_owned` checks are identical is kept. Regression tests in
`scripts/test_ci_templates.py`:
`JenkinsPipelineRun.test_evidence_directory_made_by_the_build_is_not_archived`,
`JenkinsPipelineRun.test_only_the_two_records_are_archived_after_a_failure`,
`GitLabPipelineRun.test_refused_evidence_directory_is_not_uploaded_by_inspect`,
`GitLabPipelineRun.test_refused_evidence_directory_is_not_uploaded_by_verify`,
the updated `GitLabPipelineRun.test_existing_toolkit_evidence_directory_is_not_overwritten`,
and the structural checks in
`JenkinsStructure.test_evidence_is_per_build_and_removed_only_when_owned`
and `EvidenceDirectory.test_each_template_publishes_only_the_toolkit_directory`.
Each of the four new pipeline tests failed against the previous templates.

A second review of the same head added three requirements, folded into this
round. (a) The Jenkins `post` `cleanup` removed `AAT_RUN_DIR` when it carried
this job's mark and only template files, wherever it was. Both Jenkins
removals now also require `aat_run_inside`: an absolute path whose last part
is `aat-toolkit-run.*` and whose parent, resolved with `cd -P` and `pwd -P`,
equals `$WORKSPACE_TMP` resolved the same way; the last part is not
resolved, so a link named like a run directory is not followed. The stale
cleanup only scans `"$WORKSPACE_TMP"/aat-toolkit-run.*`, so it cannot be
pointed elsewhere, but it applies the same check. (b) Publication now needs a
completion marker. On Jenkins `post` `always` copies only `inspect.json` and
`evidence.json` and then writes `build-<BUILD_NUMBER>/.aat-toolkit-complete`
when it copied at least one of them; `success` and `unsuccessful` check, only
when `aatEvidenceCopied` is true, that the marker is a regular file with this
build's text in real, unlinked folders, and archive nothing without it; a
passing build without it fails. The first step of a later build accepts and
removes that marker with the other records. On GitLab each job copies its
records into `aat-toolkit-evidence/.aat-toolkit-staging/`, writes the marker
there and only then renames the folder to `pipeline-$CI_PIPELINE_ID/`, the
only uploaded path, so a job that stops before the marker uploads nothing;
GitLab's `artifacts:paths` cannot test a file, so the rename is the gate. The
gate job checks the marker before it reads the evidence. (c) One test per CI
system shows that a refused directory publishes nothing even when it holds
the exact marker text. The structural test that the two Jenkins
`aat_run_owned` checks are identical now also covers the two
`aat_run_inside` checks and the two marker checks. Regression tests in
`scripts/test_ci_templates.py`:
`JenkinsPipelineRun.test_cleanup_keeps_an_owned_directory_outside_workspace_tmp`,
`test_cleanup_removes_its_directory_through_a_linked_workspace_tmp`,
`test_stale_run_directory_in_a_linked_workspace_tmp_is_removed`,
`test_refused_directory_with_a_forged_marker_publishes_nothing`,
`test_build_without_the_completion_marker_archives_nothing`,
`GitLabPipelineRun.test_refused_directory_with_a_forged_marker_publishes_nothing`,
`test_job_that_stops_before_the_marker_uploads_nothing`,
`test_gate_refuses_evidence_without_the_marker`, and the updated
`JenkinsStructure.test_evidence_is_per_build_and_removed_only_when_owned`.

A re-review of 91654d5 found that GitLab still uploaded a consumer folder at
the published path. Both jobs declared `artifacts: when: always` with
`paths: aat-toolkit-evidence/pipeline-$CI_PIPELINE_ID/`, and the runner
collects that path when the job ends, whatever the marker says. The earlier
reasoning, that a consumer would have to predict a future pipeline id, was
wrong: the Gradle task runs with `CI_PIPELINE_ID` in its environment, so a
build can make `aat-toolkit-evidence/pipeline-$CI_PIPELINE_ID/` during the
job, and a committed folder needs only a guessed id. Reproduced in the
simulated pipeline on 91654d5: a committed
`aat-toolkit-evidence/pipeline-4242/private.json`, and the same folder made
by the stub `gradlew`, with or without the exact marker text, made the job
fail and was uploaded; a folder made after the template's `mkdir
aat-toolkit-evidence` even let the job pass, because `mv` moved the staging
folder into it. The fix: (a) `aat-inspect` and `aat-verify` now use
`artifacts: when: on_success`, so a failed job uploads nothing; GitLab
cannot make an upload depend on a file, so failure artifacts cannot be
published safely. (b) After the rename each job checks, in a step that is
the same in both jobs, that `pipeline-$CI_PIPELINE_ID` is a real folder,
not a symbolic link, that holds this pipeline's marker and, for each record
in `$AAT_OUT`, a regular file with the same bytes (`cmp -s`), and nothing
else; otherwise the job fails with "nothing is uploaded". (c) The verify job
still exits with the status of `aat verify`, so a failed Gradle task fails
it; its log keeps the verdict, failure class and exit code, but its records
are no longer uploaded. `aat-gate` needs `aat-verify`, so GitLab does not
run it when verify fails, and the pipeline fails; if a project made verify
`allow_failure`, the gate would run without the folder and fail at the
marker check. (d) Before the rename each job also fails, with "already
exists" and "nothing is uploaded", if `pipeline-$CI_PIPELINE_ID` already
exists as a folder, file or symbolic link, because `mv` into an existing
folder would move the staging folder inside it and so change the consumer's
folder. No consumer file or folder is moved, removed, overwritten or written
into. Regression
tests in `scripts/test_ci_templates.py`, all on the real
`pipeline-4242` path, each asserting that no consumer file is uploaded and
that every consumer file is unchanged, with uploads modelled as GitLab does
them (paths collected when the job ends, only on success with
`on_success`, always with `always`):
`GitLabPipelineRun.test_consumer_folder_at_the_published_path_before_the_job_uploads_nothing`,
`test_consumer_folder_made_during_the_gradle_run_uploads_nothing`,
`test_missing_completion_marker_uploads_nothing`,
`test_forged_completion_marker_uploads_nothing` (it replaces
`test_refused_directory_with_a_forged_marker_publishes_nothing`, which
planted the marker in `.aat-toolkit-staging`; the forged marker is a
regular file with the exact text in one pass and a symbolic link to a file
with that text in the other),
`test_publication_check_is_the_same_in_both_jobs`, the renamed
`test_failing_gradle_task_fails_verify_and_uploads_nothing`, and the
updated `test_gate_refuses_evidence_without_the_marker`, which now replaces
the verify job with one that passes without writing the marker. The four
new pipeline tests failed against the template of 91654d5. The Jenkins and
GitHub templates are unchanged.

A follow-up commit on top of 8c0aac6 adds the refusal before the rename
described in (d) to both jobs, and the symbolic-link forged marker: the
`consumer_folder` helper can make `.aat-toolkit-complete` as a link to a
file holding the marker text, a committed link is made with the `Link`
fixture of `make_project`, and
`test_consumer_folder_made_during_the_gradle_run_uploads_nothing` and
`test_forged_completion_marker_uploads_nothing` run with both forms.
`assert_no_consumer_upload` now also checks that a consumer folder at the
published path holds only its own files, that is, that the template moved
nothing into it, and that a forged link is still the same link. Before this
commit, a folder that appeared after the template's `mkdir` received the
staging folder from `mv`, and the job then failed at the check after the
rename; with it the job fails before the rename and the folder is left
exactly as it was. The marker is never required to come from the job: a
failed job uploads nothing at all, whatever the folder holds. `aat-inspect`
runs no Gradle task, so the "made during the Gradle run" case reaches only
`aat-verify`; the other cases run against both jobs. Against the template
of 8c0aac6, with the new test file, six subtests failed, all of them a
folder made after the template's `mkdir`:
`test_missing_completion_marker_uploads_nothing` for both jobs and
`test_forged_completion_marker_uploads_nothing` for both jobs and both
marker forms, each because the consumer folder then also held the
template's staging folder. Nothing was uploaded in any of them, and the
symbolic-link cases made by the Gradle task or committed already passed
there.

## Out of scope and known limits

- GitHub Actions has two successful real runs, GitLab CI/CD and Jenkins
  have none. The GitHub template, copied unchanged apart from the toolkit
  commit, passed on a GitHub-hosted runner in the consumer Focus Garden on
  toolkit `fb6d55a`: run 51847641208 is documented in detail, and for the
  later run 51848570835 only its conclusion, success, is recorded; see
  [dx-07-ci-templates-real-runs.md](../verification/dx-07-ci-templates-real-runs.md).
  Both runs took the passing path only; the template's failure paths on
  GitHub are covered by the local simulation alone. The GitLab template and
  the Jenkinsfile have not run on a GitLab runner or a Jenkins controller.
  The tests run their shell commands locally with a stub `gradlew`, so they
  do not show that those pipelines work on a real runner, executor or
  controller.
  In particular, the Jenkins `script { env.AAT_RUN_DIR = sh(returnStdout:
  true, ...) }` step, the `post` `always` step that sets `aatEvidenceCopied`
  from an `sh(returnStatus: true, ...)` status and calls `error`, the
  `def aatComplete = aatEvidenceCopied && sh(returnStatus: true, ...) == 0`
  marker checks in `post` `success` and `unsuccessful`, the guard in
  `unsuccessful`, the comma-separated `archiveArtifacts` patterns and the
  `post` `cleanup` condition are simulated by the test harness, not run by
  Jenkins. The GitLab runner's expansion of `$CI_PIPELINE_ID` in
  `artifacts:paths`, which GitLab documents, its upload of the dot-named
  marker inside that folder and the order of `after_script` before the
  upload are also simulated.
- On GitLab, a failed `aat-inspect` or `aat-verify` job uploads nothing,
  also when the Gradle task failed: its records are not kept as artifacts,
  and only the job log shows the verdict, failure class and exit code. This
  is deliberate, because `artifacts:paths` cannot depend on the marker, and
  a consumer folder at the published path, which a build can make because
  `CI_PIPELINE_ID` is in its environment, would otherwise be uploaded. A
  verify job whose Gradle task failed therefore leaves `aat-gate` and
  `aat-security-audit` unrun, and the pipeline fails without evidence
  artifacts. The refusal before the rename, the rename, the check after it
  and the upload are separate steps, so a process the build left running
  could still create or change the folder in between; on a shell executor
  that is outside the trust model.
- Native linters ran locally on `fb6d55a`, outside the toolkit's tests:
  actionlint 1.7.7 with shellcheck on the GitHub template (no findings),
  shellcheck 0.10.0 on the run and script blocks of the GitHub and GitLab
  templates (no findings for GitHub; one info-level SC2015 note for GitLab,
  on the guard at template line 113, whose behaviour is intended), yamllint 1.38.0 in relaxed mode
  (line-length warnings only) and the Jenkins `declarative-linter` on
  Jenkins 2.580.3 (`Jenkinsfile successfully validated.`). The Jenkins
  linter needs the Docker Pipeline plugin, which provides the `docker` agent
  type; without it the linter reports `Invalid agent type docker`, so a
  consumer controller needs that plugin. `glab ci lint` for the GitLab
  template has not run. In the toolkit's own tests, the `glab ci lint` and
  `declarative-linter` tests are still skipped unless the tool is installed
  and `AAT_CI_PROVIDER_LINT=1` is set; actionlint runs in the toolkit's CI
  and is skipped locally when it is not on `PATH`.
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

Run on 000ccf7 (tree e6232c1), which holds the GitLab success-only upload
and publication check on top of 91654d5, with Python 3.13.5, Linux:

- `python3 -m unittest scripts.test_ci_templates`: exit 0, 112 tests, OK,
  3 skipped (actionlint was not on `PATH` and `AAT_CI_PROVIDER_LINT` was not
  set, so the three provider linter tests did not run). It ran on the
  working tree whose staged tree was e6232c1, just before the commit.
- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0, 3123
  tests in 1600 s, OK, 4 skipped; the skipped tests were not listed by name.
- `python3 scripts/validate_toolkit.py`: exit 0, 0 warning(s).
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`,
  0 errors, 0 warnings.
- `python3 scripts/aat.py security-audit --root . --format text`: exit 0,
  7 of 7 checks passed. `--write-manifests` made no change to the permission
  manifest or the SBOM.
- `ruff check --no-cache .` (ruff 0.17.6): exit 0, all checks passed.
- The feature docs check, `check_feature_docs.py --base origin/beta`, is not
  in this branch or in `beta`; the copy from the unmerged
  `chore/feature-docs-gate` branch passed (exit 0, all 7 sections).
- Against the template of 91654d5, with the new test file, 14 subtests and
  tests failed: the four new pipeline tests in each of their cases,
  `test_publication_check_is_the_same_in_both_jobs` and
  `test_failing_gradle_task_fails_verify_and_uploads_nothing`.
- Not run: any real GitHub Actions, GitLab CI/CD or Jenkins execution,
  `glab ci lint` and the Jenkins `declarative-linter`.
  Later, on `fb6d55a`, the GitHub template ran on GitHub Actions and the
  Jenkins `declarative-linter` and other native linters ran locally; see
  [dx-07-ci-templates-real-runs.md](../verification/dx-07-ci-templates-real-runs.md).

Earlier round:

Run on 2c857cf (tree f56045f), which holds the run-directory containment and
completion-marker changes on top of 2d6cd8d, with Python 3.13.5, Linux:

- `python3 -m unittest scripts.test_ci_templates`: exit 0, 108 tests, OK,
  3 skipped (actionlint was not on `PATH` and `AAT_CI_PROVIDER_LINT` was not
  set, so the three provider linter tests did not run). It ran on the staged
  tree f56045f just before the commit.
- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0, 3018
  tests in 1530 s, OK, 4 skipped; the skipped tests were not listed by name.
  A draft of this page was in the working tree for part of that run.
- `python3 scripts/validate_toolkit.py`: exit 0, 0 warning(s).
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`,
  0 errors, 0 warnings.
- `python3 scripts/aat.py security-audit --root . --format text`: exit 0,
  7 of 7 checks passed. `--write-manifests` made no change to the permission
  manifest or the SBOM.
- `ruff check --no-cache .` (ruff 0.17.6): exit 0, all checks passed.
- Against the templates of 2d6cd8d, with the new test file, the new
  `test_cleanup_keeps_an_owned_directory_outside_workspace_tmp` removed the
  marked directory in six of its seven cases (the seventh, a link named like
  a run directory, was already refused and failed only on the new message),
  `test_build_without_the_completion_marker_archives_nothing`,
  `test_job_that_stops_before_the_marker_uploads_nothing` and
  `test_gate_refuses_evidence_without_the_marker` failed, and the updated
  structural test failed. The two forged-marker tests and the two
  tests with a linked `WORKSPACE_TMP` passed there too: they show behaviour the
  previous templates already had and that the change keeps.

The commit that updates this page changes only this page; the full suite,
the validator, the security audit, Ruff and `scripts.test_ci_templates` were
run again against it, and those results go in the pull request's
Verification section.

CI run: see the pull request checks.

## Follow-ups

- Run the GitLab template in a GitLab project with a runner, and the
  Jenkinsfile on a Jenkins controller with Pipeline: Declarative and Docker
  Pipeline installed, and record the commands and results in
  [dx-07-ci-templates-real-runs.md](../verification/dx-07-ci-templates-real-runs.md).
  The GitHub Actions runs and the native linter results are recorded there.
- Run `glab ci lint` on the GitLab template, which needs a GitLab project and
  a signed-in `glab`, and record the result.
- Add a `scripts.test_ci_templates` row to the test module table in
  [development.md](../development.md).
