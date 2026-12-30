# Real-device test for develop to main

[CONTRIBUTING.md](../../CONTRIBUTING.md), merge rule 5, says `develop` merges
into `main` only after a real-device test passes. This page is that test. The
maintainer runs it once per `develop` revision proposed for `main`.

The live checks in
[epic-1-release-candidate.md](epic-1-release-candidate.md), run at `c6dcbb5`,
are earlier evidence. They covered install, discovery and invocation in a
consumer skeleton, with no Android build. They feed this test; they are not
this test.
The emulator runs of the device runner in
[device-runner-emulator.md](device-runner-emulator.md) do not replace this
test either.

| Item | Value |
|---|---|
| Revision under test | The `develop` head proposed for `main`, frozen before the test starts and checked out by its full 40-character SHA. The SHA is recorded in the private evidence, not on this page: a commit cannot contain its own SHA, so this page names no fixed revision |
| Plugin and marketplace name | `agent-toolkit-for-android`, from `.claude-plugin/plugin.json` and `.claude-plugin/marketplace.json` |
| Plugin version | `0.2.0`, from `.claude-plugin/plugin.json` |

Earlier versions of this page, kept in the git history, named an older
`develop` revision, an older plugin version and the plugin's name before the
rename. They do not apply to this test.

The frozen revision must not change while the test runs. If `develop` moves,
or the revision proposed for `main` changes in any way, including a
date-only change, the test starts again from step 1 on the new SHA, with a
new clone at a new unused path. A restarted test never reuses an earlier
clone, and step 3 replaces any plugin installed from one.

## Prerequisites

- Claude Code, signed in.
- The Android SDK with `adb`.
- Java 17, which Android Gradle Plugin 8.7.3 accepts.
- When step 5 is used: a physical Android phone with USB debugging on,
  Android API 26 or higher to match `minSdk`. It is not needed when step 6
  takes the place of step 5.
- When step 6 is used: the Google Cloud CLI (`gcloud`), signed in, and access
  to the existing Firebase project that step 6 names.

## Evidence to record

| Evidence | Where it comes from |
|---|---|
| Device manufacturer, model, Android version and API level | The `adb shell getprop` commands in step 5, or, when step 6 is used, the Test Lab device catalog entry and the Test Lab report |
| Firebase project ID, its Spark plan status and the remaining free physical-device quota, checked before submission | Step 6, only when it is used |
| Each command and its exit code | Every step |
| Screenshots of the app on the device, or the Test Lab report URL | Step 5 or step 6 |
| Toolkit revision | The full SHA printed by `git rev-parse HEAD` in the toolkit clone |
| Changes made to the consumer sample | A short note listing each added or changed file |

Raw logs and the result stay with the maintainer, outside this repository,
as [repository-boundaries.md](../repository-boundaries.md) requires.
Recording them is not a commit, so it does not create a new revision of
`develop` and the revision under test stays the revision proposed for
`main`. Before approving the `develop` to `main` pull request, the
maintainer checks that its head SHA equals the SHA in the private evidence.

## Steps

### 1. Prepare the toolkit clone and the consumer sample

Set `TOOLKIT` to an absolute path that does not exist yet, outside any
existing toolkit clone and outside the consumer sample. On a restart, choose
a new unused path; do not reuse an earlier clone. Make a clean local clone of
this repository there and check out the frozen `develop` SHA by its full
value, not by a branch name or a short hash:

```
TOOLKIT="<absolute path to a new, unused directory>"
test ! -e "$TOOLKIT"
git clone https://github.com/synchz/agent-toolkit-for-android.git "$TOOLKIT"
cd "$TOOLKIT"
git checkout --detach <full frozen develop SHA>
git rev-parse HEAD
git status --porcelain
```

Recreate the consumer skeleton from the Epic 1 check, or reuse a local copy,
outside this repository: `settings.gradle.kts` (root project
`aat-consumer-sample`, includes `:app`, Google and Maven Central),
`build.gradle.kts` (Android Gradle Plugin 8.7.3 and Kotlin 2.1.0, both
`apply false`), `app/build.gradle.kts` (applicationId and namespace
`org.example.notes`, compileSdk 35, minSdk 26, targetSdk 35, versionCode 1,
versionName 0.1), `app/src/main/AndroidManifest.xml` (label "Notes", exported
`MainActivity` with MAIN and LAUNCHER) and
`app/src/main/java/org/example/notes/MainActivity.kt` (a bare `Activity`).
Add only what a debug APK needs: a Gradle wrapper that Android Gradle Plugin
8.7.3 accepts, and any missing compile or Kotlin options. Do not turn it into
a new app.

- **Pass:** `test ! -e "$TOOLKIT"` exits 0, so the path was unused before
  the clone, `git rev-parse HEAD` prints the full frozen `develop` SHA, the
  clone is clean, and the sample has only the listed files plus the noted
  additions.
- **Fail:** a `TOOLKIT` path that already existed, any other revision, a
  dirty clone, or sample changes beyond the build needs.

### 2. Build the sample with Gradle (device step)

From the sample root:

```
./gradlew :app:assembleDebug
```

- **Pass:** exit code 0 and a debug APK, usually
  `app/build/outputs/apk/debug/app-debug.apk`.
- **Fail:** a nonzero exit code or no APK.

### 3. Install the toolkit plugin

First run `claude plugin list` in `$APP` to see whether the sample already
has the plugin, for example from an earlier clone of a restarted test. Then
use the documented guarded block of [installation.md](../installation.md)
that fits, with `APP` set to the sample:

- **Not installed.** Follow "Plugin install (local clone)" with `TOOLKIT` set
  to the clone from step 1. Its three commands are:

  ```
  claude plugin marketplace add "$CLONE" --scope local
  claude plugin install agent-toolkit-for-android@agent-toolkit-for-android --scope local
  claude plugin list
  ```

- **Installed as `agent-toolkit-for-android@agent-toolkit-for-android`.**
  Follow "Updating and rolling back the plugin" and run its replacement
  block with `TOOLKIT_NEW` set to the clone from step 1. It uninstalls the
  plugin, removes the marketplace, then adds the frozen clone, installs and
  lists.
- **Installed under the pre-rename id
  `android-agent-toolkit@android-agent-toolkit`.** Remove that install
  first as "Updating and rolling back the plugin" describes, then follow
  "Plugin install (local clone)" as above.

If a command fails, follow "If a plugin command fails" in the same page.
Start a new Claude Code session afterwards. Do not commit
`$APP/.claude/settings.local.json`; it is personal.

- **Pass:** every command run in this step exits 0 and `claude plugin list`
  shows `agent-toolkit-for-android@agent-toolkit-for-android`, version
  `0.2.0`, with "Read from" naming the clone from step 1. Version `0.2.0`
  alone is not enough: a plugin installed from an earlier clone can show
  the same version.
- **Fail:** a refusal, a nonzero exit code, the plugin missing from the
  list, or "Read from" naming any other path.

### 4. Discover and invoke the skill and the agent

In `$APP`, with no `--plugin-dir`, ask Claude Code which skills and subagent
types are available, or run the discovery session from the Epic 1 record:

```
claude -p "List the names of the available skills and subagent types whose names contain android. Do not use any tool." \
  --model sonnet --permission-mode default --output-format stream-json \
  --verbose --no-session-persistence
```

Then invoke the skill for planning only, as in the Epic 1 session: a small
offline-first notes app, delegating to the
`agent-toolkit-for-android:android-architect` agent in the foreground, and ending
with a short combined recommendation. The read-only flags used then were:

```
--permission-mode default --allowedTools Skill,Agent,Read,Glob,Grep \
--disallowedTools Bash,Write,Edit,NotebookEdit,WebFetch,WebSearch
```

Use no permission bypass. The skill's own record covers invocation up to the
architecture decision, with no scaffold or build. Treat the run as a trial:
review the architecture decision before allowing any file change. The README
quickstart command is
`/agent-toolkit-for-android:android-select-architecture . <your-first-feature-name>`.

- **Pass:** discovery lists
  `agent-toolkit-for-android:android-select-architecture` and
  `agent-toolkit-for-android:android-architect`, the skill runs, the agent is
  delegated to, and no file changes without the maintainer's review.
- **Fail:** either name is missing, an invocation fails, or a file changes
  before review.

### 5. Install and run the APK on a real device (device step)

Record the device first:

```
adb devices
adb shell getprop ro.product.manufacturer
adb shell getprop ro.product.model
adb shell getprop ro.build.version.release
adb shell getprop ro.build.version.sdk
```

Then install, launch and capture:

```
adb install -r app/build/outputs/apk/debug/app-debug.apk
adb shell am start -n org.example.notes/.MainActivity
adb exec-out screencap -p > device-launch.png
```

Do not use an emulator for this step.

- **Pass:** `adb devices` lists one physical device, API level 26 or higher,
  every command exits 0, and the screenshot shows the Notes activity open.
- **Fail:** no physical device, an install or launch error, a crash, or no
  screenshot.

### 6. Optional: Firebase Test Lab

Firebase Test Lab is for occasional real-device checks only. Use an existing
Firebase project on the Spark plan. Do not enable billing. Do not create a new
Firebase or Cloud project without explicit maintainer authorization.

Before submitting anything, confirm both of these for the intended project,
`<firebase-project-id>`, in the Firebase console:

- the project is on the Spark plan, with no billing account enabled;
- free physical-device test quota remains for the day, enough for this run.

If either condition is not confirmed, do not submit. Use step 5 instead, or
stop and report to the maintainer. Do not enable billing or switch to another
project to get past a missing condition.

Pick a physical device from the Test Lab catalog of that project. Its form
must be `PHYSICAL`, not `VIRTUAL` or `EMULATOR`, and the chosen version must
be API level 26 or higher:

```
gcloud firebase test android models list --project <firebase-project-id>
gcloud firebase test android models describe <model> --project <firebase-project-id>
```

Then submit to that verified project only, naming it explicitly with
`--project` rather than relying on the active `gcloud` configuration:

```
gcloud firebase test android run --type robo \
  --project <firebase-project-id> \
  --app app/build/outputs/apk/debug/app-debug.apk \
  --device model=<model>,version=<api>,locale=en,orientation=portrait
```

Record the project ID, the Spark plan and quota confirmation, the catalog
entry of the device (model ID, name, manufacturer, form and the API level
used), the commands, their exit codes, the test matrix outcome, the report
URL, and the device details shown in the report. This can stand in for step
5. It does not replace steps 2, 3 or 4.

- **Pass:** the Spark plan and the remaining free physical-device quota were
  confirmed before submission, the run used `--project` with that project,
  every command exits 0, and the test matrix completed with outcome Passed on
  a device whose catalog form is `PHYSICAL` at API level 26 or higher, as the
  report confirms.
- **Fail:** a submission without both confirmations, a run without
  `--project` or against another project, a nonzero exit code, a matrix that
  did not complete, an outcome other than Passed (including Failed,
  Inconclusive or Skipped), a virtual device or one below API level 26, a
  crash, or a run that needed billing.

## Overall result

The test passes when steps 1 to 5 pass, or steps 1 to 4 pass with step 6 in
place of step 5. Any failure stops the release. After a pass, the maintainer
may open the `develop` to `main` pull request.

This page is the plan, not a record of a run. It records no result: the
revision, device, date and pass or fail of each run are kept with the
private evidence, and this repository makes no claim that the test passed.
