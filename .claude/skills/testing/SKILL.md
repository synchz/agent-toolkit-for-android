---
name: testing
description: Choose, set up and write Android tests across the test pyramid, local JVM unit tests, Robolectric, instrumented tests, Compose and Espresso UI tests, end-to-end user journeys and Gradle managed devices, with a test-driven red-green-refactor loop. Use when planning test coverage for a feature, adding test dependencies to gradle/libs.versions.toml, writing a failing test before a fix, running tests on an emulator or device, or verifying a complete journey in a running app.
argument-hint: "<feature-or-module>"
allowed-tools: Read Glob Grep
---

# Android testing

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Plan, configure and write tests for one feature or module, and state which
evidence level they reach. This skill does not replace the UI interaction
gate in `compose-ui-testing-patterns` or the visual checks in
`mobile-verification`; it decides which test goes where and how it runs.

Covers: testing, android-device-testing, android-e2e-verification,
mobile-testing, test-driven-development, testing-setup.

## Test pyramid

| Layer | Source set | Runs on | Typical tools | Gradle task |
|---|---|---|---|---|
| Unit (most tests) | `src/test/` | JVM | JUnit 4 or 5, kotlinx-coroutines-test, Turbine, fakes | `:<module>:testDebugUnitTest` |
| JVM with Android framework | `src/test/` | JVM | Robolectric, AndroidX Test core | `:<module>:testDebugUnitTest` |
| Instrumented integration | `src/androidTest/` | Emulator or device | AndroidX Test runner, Room in-memory database, Hilt testing | `:<module>:connectedDebugAndroidTest` |
| UI | `src/androidTest/` or Robolectric | Emulator, device or JVM | Compose UI test, Espresso | `:<module>:connectedDebugAndroidTest` |
| End to end journey | `src/androidTest/` or a dedicated test module | Emulator or device | UI Automator, Compose UI test, Macrobenchmark module for startup | `:app:connectedDebugAndroidTest` |

The task names are those of an Android module with a `debug` variant. A pure
JVM Kotlin module (the `org.jetbrains.kotlin.jvm` plugin, for example a
`:core:domain` module) has no variants: run its unit tests with
`:<module>:test` and compile it with `:<module>:compileKotlin`;
`testDebugUnitTest` and `compileDebugKotlin` do not exist there.

Prefer fakes over mocks for repositories and data sources you own. Keep
end-to-end tests few and focused on the critical journeys.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` or read the module build files to learn the
   existing test source sets, runners and libraries. Reuse what exists.
2. Test setup: add only missing dependencies to `gradle/libs.versions.toml`
   and reference them with `testImplementation` or
   `androidTestImplementation` aliases. Set
   `testInstrumentationRunner = "androidx.test.runner.AndroidJUnitRunner"`
   (or the Hilt test runner when Hilt is used) in `defaultConfig`. Enable
   `testOptions.unitTests.isIncludeAndroidResources = true` only when
   Robolectric needs resources. Check the current release notes for versions;
   do not guess them.
3. Coverage plan: list the behaviors of the feature and assign each to the
   lowest layer that can prove it. ViewModel state and domain rules go to
   unit tests, DAO queries and migrations to instrumented tests, clicks and
   navigation to UI tests, one critical path per journey to end to end.
4. Test-driven loop for each behavior:
   - Red: write one test that states the expected behavior and run it; it
     must fail for the expected reason, not a compile error elsewhere.
   - Green: write the smallest production change that passes it.
   - Refactor: clean up with the test still passing; run the module suite.
5. Coroutines and flows: use `runTest`, a `StandardTestDispatcher` or
   `UnconfinedTestDispatcher` injected into the code under test, and Turbine
   or `first()` for flows. Replace `Dispatchers.Main` with
   `Dispatchers.setMain` in a JUnit rule.
6. Device runs: list devices with `adb devices`, start an emulator with the
   project's API level, disable animations
   (`adb shell settings put global animator_duration_scale 0`, and the
   window and transition scales) and run the connected task. For repeatable
   runs define Gradle managed devices in `testOptions.managedDevices` and run
   `./gradlew :<module>:<device>DebugAndroidTest`.
7. End-to-end journey: script the journey from launch to the outcome a user
   sees, use test tags or resource ids, wait on idling or conditions rather
   than `Thread.sleep`, and reset app data between runs with
   `adb shell pm clear com.example.<app>` on a test build only.
8. Record each command, exit code, device or emulator name and API level.

## Checklist

- [ ] Every behavior in scope has a test at the lowest layer that proves it.
- [ ] Each new test was seen failing before the fix or feature made it pass.
- [ ] No test depends on wall clock, network or test order.
- [ ] Test dependencies come from `gradle/libs.versions.toml`.
- [ ] Instrumented runs name the device or emulator and its API level.
- [ ] Animations were disabled for UI and end-to-end runs.
- [ ] Flaky tests are fixed or reported, never retried silently.

## Verification

Run from the project root and record the exit code of each command:

- `./gradlew :<module>:testDebugUnitTest` (Android module) or
  `./gradlew :<module>:test` (pure JVM Kotlin module) proves local tests pass
  on the JVM.
- `./gradlew :<module>:connectedDebugAndroidTest` (Android module only)
  proves instrumented tests pass on the attached emulator or device.
- `./gradlew :<module>:<device>DebugAndroidTest` (Android module only)
  proves the run on a Gradle managed device.
- A pure JVM Kotlin module has neither device task; its tests run with
  `./gradlew :<module>:test`.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :<module>:testDebugUnitTest --criterion <id> --revision <sha>`
  seals the evidence for one acceptance criterion; pass `:<module>:test` for
  a pure JVM Kotlin module.
- `python3 -I -B <toolkit>/scripts/aat.py ui-test --root . --input <request.json>` runs the UI interaction gate.

A passing test run with zero executed tests is not evidence. An emulator run
is not a physical-device result. Keep structurally valid, exercised in Claude
and verified in Android apart; a claim of success needs the recorded exit
code.

## Stop conditions

- Stop and ask when the expected behavior is unclear; do not encode a guess
  in a test.
- Never delete or weaken an existing test to make a change pass.
- Never run `pm clear` or reset data on a device that holds user data.
- Never add `@Ignore` or retries to hide a failure without reporting it.

## Report

1. Scope: feature or module, and files read.
2. Coverage plan: behavior, layer, test file.
3. Setup changes: dependencies, runner, managed devices.
4. Test-driven log: test, red result, green result.
5. Commands run with exit codes, device and API level.
6. Evidence level reached and what was not run.
