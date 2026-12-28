# CI templates for Android projects

`templates/ci/` holds three CI configurations that an Android team copies into
its own project. Each runs the same deterministic `aat` checks against the
project on every change. None of them starts a model or an interactive
session, and none needs a repository secret or credential.

| Template | CI system | Copy it to |
|---|---|---|
| [github-actions-aat-checks.yml](../templates/ci/github-actions-aat-checks.yml) | GitHub Actions | `.github/workflows/aat-checks.yml` |
| [gitlab-ci-aat-checks.yml](../templates/ci/gitlab-ci-aat-checks.yml) | GitLab CI/CD | A file such as `ci/aat-checks.yml`, named in the `include:` of `.gitlab-ci.yml` ([including it](#including-the-gitlab-template)) |
| [Jenkinsfile.aat-checks](../templates/ci/Jenkinsfile.aat-checks) | Jenkins declarative pipeline | `Jenkinsfile`, or the script path of a pipeline job |

These files are not toolkit assets. No skill or agent refers to them, and
they are not part of the distributable set described in
[repository-boundaries.md](repository-boundaries.md). They are text a team
copies and then owns.

## What each template runs

The checks run in this order. A failing check fails the pipeline.

| Stage | Command | Passes when |
|---|---|---|
| inspect | `aat inspect --root <project> --format text`, then `--format json` into the evidence directory | A profile is printed. The command is static: it never runs Gradle or a project script ([cli.md](cli.md#inspect)) |
| verify | `aat verify --root <project> --gradle-task <task> --criterion <id> --revision <sha> --out <evidence>` | The one Gradle task ran at the checked-out commit, on a clean checkout, and its verdict is `passed` ([verifier.md](verifier.md)) |
| gate | `aat gate --root <project> --evidence <evidence> --revision <sha>` | The sealed evidence record is intact and passed at the same commit |
| security-audit | `aat security-audit --root <toolkit> --format text` | Every policy check passes on the toolkit copy the pipeline fetched ([cli.md](cli.md#security-audit)) |

`<sha>` is the commit the CI system checked out, read with
`git rev-parse HEAD`. The security audit checks the toolkit copy, not the
Android project. The evidence, `inspect.json` and `evidence.json`, is
published from a directory the templates own, `aat-toolkit-evidence`: the
GitHub artifact `aat-toolkit-evidence`, built from
`$RUNNER_TEMP/aat-toolkit-evidence/`;
`aat-toolkit-evidence/pipeline-<CI_PIPELINE_ID>/` in the GitLab project
directory; and `inspect.json` and `evidence.json` in
`aat-toolkit-evidence/build-<BUILD_NUMBER>/` in the Jenkins workspace. Only
that is published, kept as a build artifact for 14 days on GitHub and GitLab
and archived on Jenkins. No template writes, removes or publishes any other
project path, such as an `aat-out/` directory the project uses for its own
reports. On GitLab a job fails, without changing the directory, if the
checkout already has `aat-toolkit-evidence/`, including as a symbolic link,
and uploads nothing from it: the job copies its records into a staging
folder it makes only after its own `mkdir` of `aat-toolkit-evidence`
succeeded, writes the `.aat-toolkit-complete` marker last, and only then
renames the staging folder to `pipeline-<CI_PIPELINE_ID>`, the only path its
artifacts name. It fails before the rename, leaving the path as it is, if
that path already exists, because `mv` would otherwise move the staging
folder into a consumer folder. It then checks that this folder is a real
folder holding exactly its marker and records, byte for byte, and fails
otherwise. The
artifacts use `when: on_success`: GitLab collects `artifacts:paths` when the
job ends and cannot make that depend on the marker, and the build runs with
`CI_PIPELINE_ID` set, so it could make a folder at that path itself. A job
that fails for any reason, a consumer folder at `aat-toolkit-evidence/` or
at `pipeline-<CI_PIPELINE_ID>/` included, uploads nothing, and no consumer
file or folder is moved, removed or written into. The verify job keeps the status of `aat verify`,
so a failed Gradle task fails it; its log shows the verdict, failure class
and exit code, but its records are not uploaded, and the gate job, which
needs it, does not run, so the pipeline fails without evidence artifacts.
The gate job fails unless the folder it unpacks
carries the marker. On Jenkins the first step fails, without
changing anything in it, if `aat-toolkit-evidence` is a symbolic link or
holds anything the template did not create and mark with a
`.aat-toolkit-owned` file. `post` `always` sets the pipeline variable
`aatEvidenceCopied`, which no shell step, environment variable or build
parameter can set, only after it created the folder and copied every record,
and writes the `.aat-toolkit-complete` marker in this build's folder only
after at least one record was copied into it; it fails the build when the
folder was made during the build or a copy failed. Nothing is archived,
after a success or a failure, unless that variable is true and the marker is
then found, a regular file with this build's text in a real folder; a
passing build without it fails. Only the two records are archived, never
another file in the folder. A run that passes without both files fails:
GitHub checks that both files exist and are not empty in a step that runs
only when every check before it passed, before the upload, and Jenkins
checks both files before it archives them. The GitHub upload runs also after
a failure, with `if-no-files-found: error`, which fails only when no file at
all is found. On GitLab each record comes from the job that writes it: the
inspect job fails if it cannot produce `inspect.json`, and the gate fails
without `evidence.json`.

## What the checks prove, and the trust model

Three different things are checked, and none of them stands in for another.

- **Toolkit checkout integrity.** Each template refuses a toolkit reference
  that is not a full commit id and confirms that the fetched copy is at that
  commit. On GitHub and Jenkins the Gradle task runs in the same job as the
  toolkit copy, with write access to it, so the gate and the audit each start
  by confirming that the copy still matches the pinned commit:
  `git rev-parse HEAD`, `git ls-files -v` for an index entry marked
  assume-unchanged or skip-worktree, which would hide a change from the next
  two commands, `git diff --quiet <sha> --` for changed or removed tracked
  files, and `git status --porcelain --untracked-files=all --ignored` for any
  added file, including an ignored one such as a planted `__pycache__` file.
  `PYTHONDONTWRITEBYTECODE=1` keeps the toolkit's own runs from writing one.
  On GitLab each job fetches a new copy into a temporary directory of its
  own, after the jobs before it have finished, and removes it in
  `after_script`. Separate jobs alone do not keep the Gradle task away from
  the copy the gate and the audit run. That holds only on an isolated,
  short-lived executor, one that starts each job in a new environment and
  discards it afterwards. On a shell executor every job runs as the same
  user, so a process the Gradle task left running can still write to a later
  job's copy.
- **Policy audit.** `aat security-audit` checks the toolkit's rules: its
  permission manifest and SBOM match its files, no secret-like text, no
  network egress, read-only defaults and the security documents. It is not a
  comparison of the copy with the pinned commit; the integrity check above
  is.
- **Evidence integrity.** `aat verify` seals each record with
  `evidenceSha256`, and `aat gate` refuses a record whose seal is broken or
  that is not a pass at `<sha>`. The seal is a digest, not a signature: it
  catches a record that was edited or damaged, not one written by someone
  who can also recompute the digest.

None of the templates gives **authenticated provenance**: no record is
signed, and nothing proves to a third party which machine or which toolkit
code produced it. The supported trust model is therefore that the project's
own build is not hostile to its CI job. The checks catch a build that
changes, adds or deletes toolkit files by accident or carelessly. They do not
stop a build written to defeat them, for example one that leaves a Gradle
daemon or another process running to change files later, rewrites the
toolkit's `.git` directory or edits the evidence and recomputes its seal on
GitHub or Jenkins, where it shares the job with the toolkit.

Separate jobs and temporary directories are not a security boundary by
themselves. A team that must treat the build as untrusted runs every job on
an isolated, short-lived executor that starts each job clean and discards it
afterwards, for example a GitLab Docker or virtual machine executor, a
GitHub-hosted runner or a Jenkins agent created for one build, runs the gate
and the audit in a job of their own, and keeps the verify job's results to
what that job can show. A shell executor, a persistent self-hosted runner or
a reused Jenkins agent where jobs run as the same user is suitable only for
trusted builds.

## Before the first run

Replace every value in angle brackets. A template that still holds one fails
at its first step.

| Value | Where | Replace with |
|---|---|---|
| `<toolkit-commit-sha>` | `AAT_TOOLKIT_SHA`, all three | The full 40-character commit id of the toolkit revision the team has reviewed. A branch name or tag is refused |
| `<android-ci-image>@sha256:<image-digest>` | `image`, GitLab and Jenkins | An image reference pinned by digest that holds JDK 17, the Android SDK, git and Python 3.11 or newer. A moving tag such as `latest` is not used |

The GitHub template runs on `ubuntu-latest`, which has git, Python and the
Android SDK; it installs JDK 17 with `actions/setup-java` and Python 3.13
with `actions/setup-python`.

The project must have an executable `gradlew` at its root, committed to the
repository. `aat verify` runs `./gradlew <task>` and nothing else.

## Customizing

- **Gradle task.** `AAT_GRADLE_TASK` defaults to `:app:testDebugUnitTest`.
  Change it to the module and variant of the project. The verifier accepts
  only `:<module>:test<Variant>UnitTest`, `:<module>:test`,
  `:<module>:lint<Variant>`, `:<module>:assemble<Variant>` and
  `:<module>:connected<Variant>AndroidTest`; any other task is refused as
  `task-not-allowed`. A connected test also needs an emulator or device on
  the agent, which the templates do not provide.
- **More than one task.** Repeat the verify command once per task, each with
  its own `--criterion` and `--out` file. Each `--out` file holds one
  record, a JSON object, and `aat gate --evidence` reads one file, either one
  record or a JSON array of records. Either run `gate` once per file, or
  combine the records into one array first, for example with
  `python3 -c 'import json, sys; print(json.dumps([json.load(open(f)) for f in sys.argv[1:]]))' a.json b.json > all.json`,
  and gate that file; every record in it must be accepted. On GitLab, write
  every record to `$AAT_OUT`, outside the project directory, and copy them
  into `aat-toolkit-evidence/pipeline-$CI_PIPELINE_ID/` only after the last
  verify command has run, as the
  template does for one: a record written into the checkout makes it dirty
  for the next verify command. The GitHub and Jenkins templates already
  write outside the checkout.
- **Criterion.** `AAT_CRITERION` names what the task proves, for example
  `unit-tests` or an acceptance criterion id. It is 1 to 64 letters, digits,
  `.`, `_` or `-`, starting with a letter or digit.
- **Triggers.** GitHub runs on pull requests and on pushes to `main`; change
  the `on:` block for other branches. GitLab runs on every pipeline; add
  `rules:` or `workflow:` to narrow it. Jenkins runs whenever the job is
  triggered.
- **Toolkit location.** The toolkit is fetched from
  `https://github.com/synchz/agent-toolkit-for-android` at the pinned commit.
  A team that mirrors the toolkit changes `AAT_TOOLKIT_REPOSITORY` (GitHub)
  or `AAT_TOOLKIT_URL` (GitLab, Jenkins) and keeps the commit pin.
- **Upgrading the toolkit.** Review the toolkit changes, then replace
  `AAT_TOOLKIT_SHA` with the new commit id in a change of its own.
- **Jenkins agent.** The template uses a Docker agent, which needs the Docker
  Pipeline plugin. A team without it replaces the `agent` block with
  `agent { label '<android-agent-label>' }` on an agent that has the same
  tools. The toolkit and the evidence live in a run directory that `mktemp -d`
  creates in `$WORKSPACE_TMP` for each build, named
  `aat-toolkit-run.<BUILD_TAG>.<random>` and marked with a
  `.aat-toolkit-owned` file that names the job, so the workspace stays clean,
  and the evidence is copied to `aat-toolkit-evidence/build-<BUILD_NUMBER>/`
  only in `post`. Later steps find the run directory through `AAT_RUN_DIR`.
  A run directory is removed only when it is a real directory, not a symbolic
  link, with that mark for this job and nothing but the mark, `toolkit` and
  `out` in it, and only `inspect.json` and `evidence.json` in `out`, and when
  its path is absolute, its last part is `aat-toolkit-run.*` and its parent,
  with every link resolved, is `$WORKSPACE_TMP` with every link resolved; the
  last part itself is not resolved, so a link is not followed. An
  `AAT_RUN_DIR` anywhere else is left even when it carries the mark. Such a
  directory is removed in two places: this build's in `post` `cleanup`, and
  one an earlier build of the job left, for example after an abort, in the
  first step. Anything else in
  `$WORKSPACE_TMP`, including a consumer directory or a symbolic link whose
  name matches, and the fixed `aat-toolkit` and `aat-toolkit-out-*` names
  earlier versions of the template used, is left in place, and no link is
  followed. A run directory the build changed into something else is left
  too. In the workspace the first step removes only the records an earlier
  build of the template wrote to `aat-toolkit-evidence/`, file by file, before
  any check can fail. The template marks each folder it creates there with a
  `.aat-toolkit-owned` file. If `aat-toolkit-evidence`, a `build-*` folder in
  it or a record is a symbolic link, if a folder lacks the mark or if any
  other file is there, the build fails before it removes anything, and
  nothing is archived from it. `post` creates the folder again with `mkdir`
  without `-p`, so a folder or link the build made in its place is not
  written to. A reused workspace therefore never archives an earlier build's
  records. `disableRestartFromStage()` stops a restart from a later
  stage, which would skip the stages before it.

## Including the GitLab template

The GitLab template sets no global keyword: no `image`, no `stages` and no
`variables`. GitLab merges an included file with the including one, but a
global array such as `stages` is replaced rather than appended, so a template
that set one would drop the project's stages or its own. The image, the
variables and the stage live in the hidden `.aat-toolkit` job instead, and
the four jobs run in order through `needs:`.

The jobs use the `test` stage, which GitLab defines when a pipeline has no
`stages` list. A project without its own pipeline copies the template to
`ci/aat-checks.yml` and adds this `.gitlab-ci.yml`:

```yaml
include:
  - local: ci/aat-checks.yml
```

A project with its own pipeline keeps its `stages` list. If that list has no
`test` stage, it either adds one or moves the jobs to a stage it has by
overriding the hidden job, which GitLab merges key by key. The values in angle
brackets can be overridden the same way instead of editing the copy:

```yaml
stages:
  - build
  - checks
  - deploy

include:
  - local: ci/aat-checks.yml

.aat-toolkit:
  stage: checks
  variables:
    AAT_TOOLKIT_SHA: "<toolkit-commit-sha>"

build-app:
  stage: build
  script:
    - ./gradlew assembleDebug

deploy-app:
  stage: deploy
  script:
    - ./deploy.sh
```

The jobs of the project keep their own image and variables, and the `aat`
jobs keep theirs. Each `aat` job makes a new directory with `mktemp -d`,
named after `CI_JOB_ID`, so two jobs never start from the same toolkit copy,
and its `after_script` removes that directory so a persistent shell runner
does not collect them. `before_script` writes a `.aat-toolkit-owned` mark
that names the job into it, and `after_script` removes a directory matching
`aat-<CI_JOB_ID>.*` only when it is a real directory, not a symbolic link,
with that mark and nothing but the mark, `toolkit` and `out` in it; any other
matching entry is left and no link is followed. A directory whose
`after_script` never ran, for example because the runner stopped, is not
removed by a later job. GitLab ignores the exit status of `after_script`, so
the cleanup never changes the result of the job. A new directory is not
isolation: see [the trust model](#what-the-checks-prove-and-the-trust-model).

Keep these properties when editing a template:

- The checkout that `aat verify` tests must be clean. The toolkit is fetched
  outside it, and nothing is written into it before the Gradle task has run.
  The GitLab verify job needs `aat-inspect` with `artifacts: false` so no
  earlier artifact is unpacked into it. `aat verify --allow-dirty` exists but
  weakens the evidence.
- Every toolkit command that runs after the Gradle task, in the same job, is
  preceded by the integrity check of the toolkit copy.
- GitHub permissions stay at `contents: read`, both checkouts keep
  `persist-credentials: false`, and each action stays pinned to a full commit
  SHA. The pins match `.github/workflows/` of the toolkit; see
  [ci.md](ci.md#workflow).
- No step reads a secret. The checks need none.
- Evidence is published only from `aat-toolkit-evidence`. No step writes to,
  removes or publishes another path of the project.

## What a passing run shows

A passing run shows that the project's profile was read, that one Gradle task
passed at the tested commit with sealed evidence and that the toolkit copy
was intact. It is not evidence that a toolkit skill or agent was exercised in
a session, and the unit-test task alone is not verification on an emulator or a
physical device. See [status.md](status.md#evidence-levels).

## Checks in this repository

`scripts/test_ci_templates.py` checks the three files without network access
or a CI system: that each exists and has the expected structure, that no
secret, credential, `latest` tag or unpinned action is referenced, that every
`aat` invocation parses with the real command-line parser, and that the GitLab
template sets no global keyword and merges into a pipeline with its own build
and deploy stages. It also extracts the shell commands of each template and
runs them in order, as the CI system would, on a temporary git project whose
`gradlew` is a stub and against a local git copy of the toolkit in place of
the network fetch. The whole pipeline passes, and it fails when the toolkit
SHA is not a full commit or the Gradle task fails. On GitHub and Jenkins it
fails at the gate when the stub `gradlew` changes, deletes or adds a toolkit
file; on GitLab the gate and the audit still pass on copies of their own. On
Jenkins a reused workspace never archives an earlier build's evidence, and a
passing build without evidence fails. On Jenkins an `aat-toolkit-evidence`
folder the build makes, populated with this build's `build-<BUILD_NUMBER>`
folder, the record names and a private file, fails the build and nothing of
it is archived, and a failed build archives only its two records, not
another file beside them. On Jenkins and GitLab a refused directory
publishes nothing even when it holds the exact completion marker, and a copy
that leaves no marker publishes nothing; on Jenkins `post` `cleanup` leaves a
marked directory whose real parent is not `$WORKSPACE_TMP`. On GitLab a
folder at the exact published path
`aat-toolkit-evidence/pipeline-<CI_PIPELINE_ID>/` with a private file,
committed, made by the stub `gradlew` or made after the job's own `mkdir`,
without a marker, with the exact marker text in a regular file or with a
symbolic link named `.aat-toolkit-complete` to a file holding that text,
fails the job, nothing is uploaded and the folder is left as it was, as does a job that writes no marker; a failed Gradle task
uploads nothing either. On GitLab a
checkout that already has
`aat-toolkit-evidence/` with its own `notes.txt`, `inspect.json` and
`evidence.json` fails the inspect job, and the verify job when it is
reached, and none of those files is uploaded. On Jenkins a project's own
`aat-toolkit-evidence/build-*` folders, a symbolic link in place of
`aat-toolkit-evidence`, of a `build-*` folder or of a record, and a link the
build puts there make the build fail with every consumer file unchanged; on
GitLab a linked `aat-toolkit-evidence` fails the inspect job and leaves the
link target unchanged. On each provider a project's own
`aat-out/` files, committed or ignored and including `inspect.json` and
`evidence.json`, are left unchanged and are not published; only the two
records the template wrote in `aat-toolkit-evidence` are. On GitHub and Jenkins it also fails at
the gate when the stub marks a changed toolkit file assume-unchanged or
skip-worktree, and it fails when the stub deletes `inspect.json` while
`evidence.json` stays valid. On GitLab each job's temporary directory is
removed after the job, also after a failure, and the job keeps its status. A
separate test runs the gate with another revision and sees it rejected.

Each provider's own linter is run when it is already installed: `actionlint`
on `PATH` for the GitHub template; and, only when `AAT_CI_PROVIDER_LINT=1`
is set, because they send the template to a server, `glab ci lint` for the
GitLab template and the Jenkins `declarative-linter` command
(`java -jar "$AAT_JENKINS_CLI" -s "$JENKINS_URL"`) for the Jenkinsfile.
Otherwise each test is skipped with the reason. The tests download no tool.
The toolkit's own CI installs actionlint and requires that test to run (see
[ci.md](ci.md#workflow)); the GitLab and Jenkins linters are not run there.
The GitHub Actions template, copied unchanged apart from the toolkit commit,
ran on a GitHub-hosted runner in a real consumer repository, the Focus Garden
Android app, with the Gradle JVM unit test task `:app:testDebugUnitTest`; see
[verification/dx-07-ci-templates-real-runs.md](verification/dx-07-ci-templates-real-runs.md).
That run took the passing path only: the negative paths of the template were
not exercised on GitHub and are covered only by the local simulation. No
emulator or device took part. The GitLab template and the Jenkinsfile have
not been run on GitLab CI/CD or Jenkins.
