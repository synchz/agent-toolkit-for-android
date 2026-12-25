# DX-07 CI templates: real runs and native linters

Record for [DX-07](../features/dx-07-ci-dropin-templates.md), the CI drop-in
templates under `templates/ci/`. It records one real GitHub Actions run of
`templates/ci/github-actions-aat-checks.yml` in a consumer project, the native
linter results for the three templates, and the provider runs that are still
outstanding. Evidence words: Observed means a command was run and its result
was seen. Documented means the provider documentation or the template itself
says so. Not run means nothing was done.

The toolkit revision under test is `beta` at
`fb6d55a78a25f253673507f6e917bb9908da1773` (`fb6d55a`) in every section below.
No template, script or workflow of the toolkit was changed for these runs.

## GitHub Actions run in a consumer project

Observed. The consumer is `synchz/focus-garden-android`. The workflow
`.github/workflows/aat-checks.yml` there is
`templates/ci/github-actions-aat-checks.yml` copied unchanged, except that
`<toolkit-commit-sha>` was replaced by
`fb6d55a78a25f253673507f6e917bb9908da1773`.

| Item | Value |
|---|---|
| Pull request | Draft pull request https://github.com/synchz/focus-garden-android/pull/25 |
| Branch | `ci/dx07-github-template-check` |
| Head | `e8079b349a360464726e5086d5b6de5417a483a2` (`e8079b3`) |
| Base | Focus Garden `develop` at `9dfa8e00b4b5e311f9813cf37c946face70c5fd1` (`9dfa8e0`) |
| Run | https://github.com/synchz/focus-garden-android/actions/runs/51847641208 |
| Event | `pull_request` |
| Conclusion | success |
| Times | 25 December 2026, 21:03:27Z to 21:05:44Z (job log) |
| Runner | image `ubuntu-26.04`, version 20261214.36.1, runner 2.338.2 |
| JDK | Temurin 17.0.21+2 |
| Python | CPython 3.13.18 |
| Verified revision | `9ec1382ed08c1a34da970968d4c585ac500f7a22` (`9ec1382`), the pull request merge ref `refs/pull/25/merge`, "Merge e8079b3... into 9dfa8e0..." |
| `AAT_GRADLE_TASK` | `:app:testDebugUnitTest` |
| `AAT_CRITERION` | `unit-tests` |

### Steps and output

Each step below is a step of the template; the quoted lines are from the job
log.

| Step | Result in the log |
|---|---|
| Require a pinned toolkit commit | passed with `AAT_TOOLKIT_SHA: fb6d55a78a25f253673507f6e917bb9908da1773` |
| Check out the consumer | `HEAD is now at 9ec1382 Merge e8079b3... into 9dfa8e0...` |
| Check out the toolkit | `HEAD is now at fb6d55a`, fetched at the full commit id |
| Confirm the toolkit commit | passed |
| Inspect | `modules: 5`; `gradle: 8.13, support supported`; `androidGradlePlugin: 8.11.1, support supported`; `kotlin: 2.2.21, support supported` |
| Verify | `verdict passed`, `revision 9ec1382ed08c1a34da970968d4c585ac500f7a22`, `exit code 0`, `executed tests 6` |
| Gate | `gate accepted`, `unit-tests accepted` |
| Security audit | `security audit passed (7 of 7 checks passed)` |
| Require complete evidence | passed: both records present and not empty |
| Upload aat evidence | artifact `aat-toolkit-evidence`, artifact ID 17873255474, `if-no-files-found: error`, retention 14 days |

The five modules the inspect step listed are the root project, `:app`
(`android-application`), `:core:data` (`android-library`), `:core:domain`
(`kotlin-jvm`) and `:feature:focus` (`android-library`), all with the Kotlin
DSL.

### Artifact contents

Observed: the artifact `aat-toolkit-evidence` was downloaded and holds
exactly `inspect.json` and `evidence.json`.

`inspect.json`: `discovery.mode` `static`, `buildScriptsExecuted` false,
88 files read, `limitReached` false, no findings; Gradle `8.13` from
`gradle/wrapper/gradle-wrapper.properties` line 3, Android Gradle Plugin
`8.11.1` and Kotlin `2.2.21` from the version catalog aliases.

`evidence.json`:

| Field | Value |
|---|---|
| `criterionId` | `unit-tests` |
| `command` | `./gradlew :app:testDebugUnitTest` |
| `revision` | `9ec1382ed08c1a34da970968d4c585ac500f7a22` |
| `environment` | platform `Linux-x86_64`, toolchain `gradle-wrapper` |
| `startedAt` to `finishedAt` | 2026-12-25T21:03:32Z to 2026-12-25T21:05:32Z |
| `exitCode` | 0 |
| `executedTests` | 6 |
| `verdict` | `passed` |
| `skippedTrackedResults` | empty |
| `trackedState` before and after | identical: `21702579250ed9d925ddef4bb6d7d5f70c2dc1d6f465836ebeb145060625ac3b` |
| `artifactSha256` | `86a3dca1f699b5f7a385cc9b78cc0ed287e7873e22de19ac64263512f38c3033` |
| `evidenceSha256` | `8355fe761409da556b39a0902fd8a726116947799d63f9cc774b20c6de489784` |

### Second run on a later head

Observed: a second `aat checks` run on the later head
`a82d566f60ee89aba1322dd7fbfec05bd16ada02` (`a82d566`) of the same pull
request, run 51848570835
(https://github.com/synchz/focus-garden-android/actions/runs/51848570835),
also succeeded. Its log and artifact were not downloaded, so only its
conclusion is recorded here.

### What this run shows and does not show

It shows that the GitHub Actions template, copied unchanged apart from the
toolkit commit, runs end to end on a GitHub-hosted runner in a real Android
project: the pinned-commit checks, `aat inspect`, `aat verify` with a real
Gradle unit test task, `aat gate`, `aat security-audit` and the artifact
upload. It is a JVM unit test task, not a connected test: no emulator or
device ran in this workflow. The negative paths of the template, such as a
changed toolkit copy or a missing record, were not exercised on GitHub; they
are covered only by the local simulation in `scripts/test_ci_templates.py`.
No skill or agent of the toolkit was involved, so this is not evidence of an
asset exercised in Claude.

## Native linters

Observed, run locally on `beta` at `fb6d55a`.

| Tool and version | Target | Exit | Result |
|---|---|---|---|
| actionlint 1.7.7, with its shellcheck integration | `templates/ci/github-actions-aat-checks.yml` | 0 | no findings |
| shellcheck 0.10.0 | the 7 `run` blocks extracted from the GitHub template | 0 | no findings |
| shellcheck 0.10.0 | the 27 script blocks extracted from `templates/ci/gitlab-ci-aat-checks.yml` | 1 | two info-level SC2015 notes, at lines 113 and 177 of the template |
| yamllint 1.38.0, `-d relaxed` | the GitHub and GitLab templates | 0 | line-length warnings only (lines longer than 80 characters) |
| Jenkins `declarative-linter` through `jenkins-cli` over HTTP, on a local Jenkins 2.580.3 with Pipeline: Declarative 2.2296 and Docker Pipeline 711 | `templates/ci/Jenkinsfile.aat-checks` | 0 | `Jenkinsfile successfully validated.` |

The two SC2015 notes are on the guard
`[ ! -e PATH ] && [ ! -L PATH ] || { ... exit 1; }`. SC2015 warns that
`A && B || C` is not an if-then-else, because `C` also runs when `B` fails.
Here that is the wanted behaviour: the brace block must run, and fail the
job, when either test fails, that is, when the path exists or is a symbolic
link. The notes are not a defect, and the template was not changed.

Observed: without the Docker Pipeline plugin, the same Jenkins
`declarative-linter` reports `Invalid agent type docker`. The `docker` agent
type of a declarative pipeline is provided by that plugin, so a consumer's
Jenkins controller needs Docker Pipeline installed to load the template.

Not run: ktlint and detekt. The toolkit has no Kotlin sources of its own; the
only Kotlin files are 12 fixture files under `scripts/fixtures`, so these
linters were not run.

## Outstanding

Not run:

- `glab ci lint` for `templates/ci/gitlab-ci-aat-checks.yml`. No GitLab
  account, `glab` CLI or GitLab runner was available on the machine used for
  this record. It needs a GitLab project and a signed-in `glab`; the
  toolkit's test runs it only when `glab` is installed and
  `AAT_CI_PROVIDER_LINT=1` is set.
- A real GitLab CI/CD pipeline run of the GitLab template. It needs a GitLab
  project with a runner that can pull the pinned image, with the template
  included and its hidden `.aat-toolkit` job overridden as
  [Including the GitLab template](../ci-templates.md#including-the-gitlab-template)
  describes. The runner behaviour the tests simulate, such as the expansion
  of `$CI_PIPELINE_ID` in `artifacts:paths`, the upload of the dot-named
  marker and the order of `after_script` before the upload, remains
  unobserved.
- A real Jenkins pipeline run of the Jenkinsfile. The `declarative-linter`
  run above validates its syntax only; no Jenkins controller ran it as a
  pipeline. It needs a Jenkins controller with Pipeline: Declarative and
  Docker Pipeline installed and an agent that can run Docker. The steps the
  tests simulate, such as `env.AAT_RUN_DIR` from `sh(returnStdout: true)`,
  the `aatEvidenceCopied` variable, the marker checks in `post` and
  `archiveArtifacts`, remain unobserved.

## Evidence levels

The templates are not skills or agents, so the levels apply to them only in
part. The GitHub Actions template reached a real provider run in a consumer
Android project, with a Gradle unit test task that built and ran; that is a
JVM run, not an emulator or device run. The GitLab template and the
Jenkinsfile have been linted (the GitLab template with shellcheck and
yamllint only) and simulated locally, and have not run on their CI systems.
