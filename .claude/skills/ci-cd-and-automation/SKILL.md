---
name: ci-cd-and-automation
description: Automate Android builds, tests and delivery with GitHub Actions, actions/setup-java, gradle/actions/setup-gradle caching, lint, unit tests and assemble jobs, emulator tests with reactivecircus/android-emulator-runner or Gradle managed devices, artifacts and test reports, secrets for signing, and a branch, commit and versioning workflow. Use when creating or reviewing a CI workflow, when CI is slow or flaky, when adding instrumented tests to CI, or when defining branch naming, commit messages, tags and version numbers.
argument-hint: "<workflow-or-job>"
allowed-tools: Read Glob Grep
---

# CI/CD and automation

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Build a CI pipeline that runs the same Gradle tasks a developer runs
locally, fails fast and never exposes secrets. This skill writes workflow
files and conventions; it does not push, merge, tag or publish. Release
gates are in `shipping-and-launch`.

Covers: ci-cd-and-automation, ci-cd-patterns, git-workflow-and-versioning.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` and read `.github/workflows/*.yml`,
   `gradle/wrapper/gradle-wrapper.properties`, `gradle.properties` and the
   JVM toolchain. Extend existing workflows instead of adding parallel ones.
2. Base job in `.github/workflows/android.yml`:
   - Trigger on `pull_request` and `push` to protected branches; set
     `concurrency: { group: ${{ github.workflow }}-${{ github.ref }}, cancel-in-progress: true }`.
   - `permissions: contents: read` by default.
   - Steps: `actions/checkout`, `actions/setup-java` with
     `distribution: temurin` and the project's JDK, then
     `gradle/actions/setup-gradle` for wrapper validation and caching
     (cache writes only from the default branch).
   - Pin actions to a full commit SHA or at least a major tag; check the
     current release of each action.
3. Checks as separate steps or jobs so failures are clear:
   `./gradlew lint`, `./gradlew testDebugUnitTest`,
   `./gradlew assembleDebug`, plus `ktlintCheck` or `detekt` if configured.
   Use `--stacktrace`; avoid `--no-daemon` changes that differ from local.
4. Instrumented tests:
   - With `reactivecircus/android-emulator-runner`: enable KVM on
     `ubuntu-latest`, set `api-level`, `arch: x86_64`, `target`,
     `disable-animations: true`, and `script: ./gradlew connectedDebugAndroidTest`;
     cache the AVD snapshot.
   - Or Gradle managed devices: declare
     `testOptions.managedDevices.localDevices { create("pixel6Api34") { device = "Pixel 6"; apiLevel = 34; systemImageSource = "aosp-atd" } }`
     and run `./gradlew pixel6Api34DebugAndroidTest`.
   - Retry flaky tests only with a recorded reason; quarantine, do not delete.
5. Artifacts: upload test reports (`**/build/reports/`, `**/build/test-results/`),
   lint reports and APK or AAB with `actions/upload-artifact` and
   `if: always()` for reports; set retention days.
6. Secrets:
   - Store keystore (base64), passwords and service account JSON in GitHub
     encrypted secrets or environments with required reviewers.
   - Decode the keystore into `$RUNNER_TEMP`, pass values as environment
     variables to Gradle, and never `echo` them.
   - Never run secret-using jobs on `pull_request` from forks; do not use
     `pull_request_target` with checkout of untrusted code.
7. Delivery: a separate release workflow on tag or manual
   `workflow_dispatch` builds `bundleRelease`, uploads the mapping file and
   hands the bundle to the Play upload step the team chose. Use an
   environment with approval for production.
8. Branch, commit and versioning workflow (git-workflow-and-versioning):
   - Short-lived feature branches from the integration branch, named
     `feat/<issue>-<slug>` or `fix/<issue>-<slug>`; merge by pull request
     with required checks.
   - Commit subjects in imperative mood, one change per commit; follow the
     convention the repository already uses (plain or Conventional Commits).
   - Semantic versioning for `versionName`; `versionCode` from a
     monotonically increasing source (CI run number or a computed value).
   - Tag releases `v<MAJOR>.<MINOR>.<PATCH>` only when a release is approved.
   - Protect default branches: no force push, required reviews and checks.

## Checklist

- [ ] Workflow uses `setup-java` and `setup-gradle` with caching.
- [ ] Lint, unit tests and assemble run on every pull request.
- [ ] Instrumented tests run on an emulator or managed device with
      animations disabled.
- [ ] Reports uploaded even on failure.
- [ ] Least-privilege `permissions`; actions pinned.
- [ ] Secrets only in encrypted secrets or environments; never printed or
      exposed to fork pull requests.
- [ ] Concurrency cancels superseded runs.
- [ ] Branch naming, commit style and versioning rules written down and
      enforced by branch protection.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew lint testDebugUnitTest assembleDebug` locally proves the
  commands the workflow runs succeed at this revision.
- `./gradlew pixel6Api34DebugAndroidTest` (or the managed device task
  defined) proves instrumented tests on a managed emulator.
- `actionlint` on `.github/workflows/` (if installed) proves workflow syntax.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task testDebugUnitTest --criterion <id> --revision <sha>`
  seals local evidence.

A workflow file that parses is structurally valid only. CI is proven only
by a run on the hosted runner with its URL and conclusion recorded.

## Stop conditions

- Never push, open or merge a pull request, create a tag or trigger a
  release workflow unless the user asks for that specific action.
- Never write a secret value into a workflow, log or repository file; use
  `<secret-name>` placeholders.
- Never disable a failing check or lower required checks to make a pipeline
  pass.
- Stop and ask before changing branch protection or deployment environments.

## Report

1. Workflows found and changed, with file names.
2. Jobs, triggers, caching and device strategy.
3. Secrets referenced by name only, and how they are scoped.
4. Branch, commit and versioning rules.
5. Commands run with exit codes; what was not run, including hosted CI.
