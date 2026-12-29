# Starter prompts

Copy-paste prompts for common Android tasks, grouped by what you want to do.
Open Claude Code in your Android app repository with the toolkit loaded (see
[installation.md](installation.md)), then paste a prompt and replace each
`<placeholder>`.

Plugin commands are namespaced as `/agent-toolkit-for-android:<command>`.
A manual copy installs only the `android-select-architecture` skill and the
`android-architect` agent, under their plain names, and no plugin commands.
Every prompt below that uses a plugin command or names any other skill or
agent requires the plugin installation path (path 1 or 2 in
[installation.md](installation.md)). The agents read and report only; they never
edit files. Skills run in your main session with its permissions, so review
what they propose before you accept a change.

These prompts are examples, not recorded runs. The agents and skills they
reach were exercised in Claude Code sessions in the validation campaign, but
not with these exact prompts; see [status.md](status.md).

## 1. Project onboarding and health check

```
/agent-toolkit-for-android:start
```

```
/agent-toolkit-for-android:doctor
```

```
Inspect this Android project statically with the android-inspect-project
skill. Summarise the modules, Gradle and AGP versions, UI toolkit and test
source sets, each with the file it came from. Do not run Gradle.
```

```
Use the android-architect agent to review the current module structure and
dependency direction. List boundary violations with file and line, and the
checks I should run. Do not edit anything.
```

## 2. Building a new Android app (Vibe Mode)

Preview, which writes nothing:

```
/agent-toolkit-for-android:vibe "<one-paragraph product description, with what is out of scope>"
```

Full lifecycle, from a terminal in the app directory:

```
python3 "/absolute/path/to/agent-toolkit-for-android/scripts/aat.py" vibe start --project-root . --run-dir ../vibe-run --prompt "<product description>"
```

Then check the run, and answer its business questions yourself as the owner:

```
/agent-toolkit-for-android:vibe status ../vibe-run
```

See [vibe-mode.md](vibe-mode.md) for answering, resuming and executing a
run.

## 3. Adding a feature to an existing app

One entry point for work that spans several layers. You do not need to name
an agent; the session selects them, asks the business questions the request
leaves open and starts an `aat` run only when you agree:

```
/agent-toolkit-for-android:orchestrate Add <feature> with <persistence>,
<UI>, <background work> and automated tests.
```

```
Use the feature-planner agent to turn this request into a spec, acceptance
criteria and ordered tasks with a check for each: <feature description>.
Follow the existing architecture and state management.
```

```
Implement <feature> as a vertical slice with the feature-vertical-slice
skill: data source and repository, use case, ViewModel UiState and the
screen, with a test and a green build after each step. Stop after each step
and show me the result.
```

```
/agent-toolkit-for-android:find add offline sync to an existing repository
```

## 4. Bug fixing and crash investigation

```
Use the android-code-fixer agent to triage this crash. Find the root cause,
propose a minimal fix and a regression test. Do not edit files.

<paste the stack trace or logcat excerpt>
```

```
Use the debugging-and-error-recovery skill to reproduce and isolate this
bug: <steps to reproduce, expected and actual behaviour>. Write the failing
test first.
```

## 5. Compose / XML UI implementation and visual verification

```
Use the ui-from-image skill to turn this <screenshot | Figma export |
description> into a screen contract for <screen name>, using the project's
design tokens. Show me the contract before any code.
```

```
Implement <screen name> from its ready screen contract with the
android-ui-engineering skill, in the toolkit the screen already uses. If the
screen is XML, change it in place with Views and do not migrate it to Compose.
```

```
Check the accessibility of <screen name> with the android-accessibility
skill: content descriptions, 48 dp touch targets, contrast, focus order and
font scaling. Report findings with file and line.
```

```
Use the test-engineer agent to review the visual diff and device evidence
for <screen name> and state which verification level the change reached.
```

## 6. Unit, Robolectric and instrumentation testing

```
Use the unit-test-writer agent to propose JVM unit tests for <ViewModel or
use case>, with runTest, a StandardTestDispatcher, Turbine for flows and
fakes over mocks.
```

```
Use the testing skill to decide which of these belong in local JVM tests,
Robolectric or instrumented tests, and set up the missing source set:
<classes or behaviours to test>.
```

```
Use the ui-test-writer agent to propose Compose UI tests (or Espresso for
XML) for the clicks, inputs and navigation of <screen name>.
```

## 7. Code, architecture and security review

```
Use the android-reviewer agent to review the diff between <base branch> and
HEAD. Answer approve or changes_requested with path and line findings.
```

```
Use the android-security-reviewer agent to audit exported components,
PendingIntent mutability, network security config, secrets in source and
WebView settings before release.
```

```
Use the mobile-performance-reviewer agent to find startup and scrolling
bottlenecks in <screen or flow>, and tell me what to measure before and after
a change.
```

## 8. Gradle build and dependency recovery

```
Use the android-build-resolver agent to classify this Gradle failure and
propose fixes, least invasive first. Do not edit files.

<paste the first error and the lines around it>
```

```
Use the gradle-troubleshooting skill to recover this failing build:
<task that fails, for example assembleDebug>. Start from the first error.
```

```
Use the deprecation-and-migration skill to plan an upgrade of <AGP | Kotlin |
Compose BOM | targetSdk> to <version>, one major step at a time with a
checkpoint and rollback per stage.
```
