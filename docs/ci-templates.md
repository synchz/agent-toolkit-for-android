# CI templates for Android projects

`templates/ci/` holds three CI configurations that an Android team copies into
its own project. Each runs the same deterministic `aat` checks against the
project on every change. None of them starts a model or an interactive
session, and none needs a repository secret or credential.

| Template | CI system | Copy it to |
|---|---|---|
| [github-actions-aat-checks.yml](../templates/ci/github-actions-aat-checks.yml) | GitHub Actions | `.github/workflows/aat-checks.yml` |
| [gitlab-ci-aat-checks.yml](../templates/ci/gitlab-ci-aat-checks.yml) | GitLab CI/CD | `.gitlab-ci.yml`, or a file named in its `include:` |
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
| security-audit | `aat security-audit --root <toolkit> --format text` | Every check passes on the toolkit copy the pipeline fetched ([cli.md](cli.md#security-audit)) |

`<sha>` is the commit the CI system checked out, read with
`git rev-parse HEAD`. The security audit checks the toolkit copy, not the
Android project: it confirms that the pinned toolkit commit is intact before
its results are trusted. The evidence directory, with `inspect.json` and
`evidence.json`, is kept as a build artifact for 14 days on GitHub and
GitLab and archived on Jenkins.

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
  its own `--criterion` and `--out` file, and pass every file to `gate`, or
  run `gate` once per file.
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
  tools. The toolkit and the evidence live in `$WORKSPACE_TMP`, so the
  workspace stays clean.

Keep these properties when editing a template:

- The checkout that `aat verify` tests must be clean. The toolkit is fetched
  outside it, and nothing is written into it before the Gradle task has run.
  The GitLab verify job sets `dependencies: []` so no earlier artifact is
  unpacked into it. `aat verify --allow-dirty` exists but weakens the
  evidence.
- GitHub permissions stay at `contents: read`, both checkouts keep
  `persist-credentials: false`, and each action stays pinned to a full commit
  SHA. The pins match `.github/workflows/` of the toolkit; see
  [ci.md](ci.md#workflow).
- No step reads a secret. The checks need none.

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
`aat` invocation parses with the real command-line parser, and that the
inspect, verify and gate commands of the GitHub template pass when run on a
temporary git project whose `gradlew` is a stub. The templates have not been
run on GitHub Actions, GitLab CI/CD or Jenkins.
