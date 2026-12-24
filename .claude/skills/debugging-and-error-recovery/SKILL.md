---
name: debugging-and-error-recovery
description: Debug an Android failure systematically, reproduce it, read the stack trace from the root cause, filter logcat by package, tag and priority, bisect with git bisect, isolate the faulty component, fix the cause, add a regression test and verify. Use when an app crashes, a test fails, behavior regressed between commits, an exception appears in logcat, or a bug report needs triage. For ANR traces and jank use the performance-optimization skill; for a failing Gradle build use gradle-troubleshooting.
argument-hint: "<symptom-or-test>"
allowed-tools: Read Glob Grep
---

# Debugging and error recovery

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Turn a symptom into a proven fix with a regression test. This skill does
not tune performance or read ANR traces (see `performance-optimization`)
and does not repair build configuration (see `gradle-troubleshooting`).

Covers: debugging-and-error-recovery.

## Procedure

1. Reproduce.
   - Write the exact steps, build variant, device or emulator, API level,
     app version and data state. Confirm the failure happens at least twice.
   - Prefer a failing automated test as the reproduction:
     `./gradlew :<module>:testDebugUnitTest --tests "<Class>.<method>"`.
   - If it does not reproduce, collect more data before changing code.
   - For a crash, ANR or out-of-memory kill reported from the field, the
     Android CLI (see `android-cli`), after the user approves
     `android auth login`, reads Firebase Crashlytics:
     `android signals crashes list` for the top issues, `facets` and
     `samples` for affected devices and events,
     `describe --include=stack` for the stack trace, and
     `android signals heaps list`, `describe` and `download` for
     out-of-memory heap dumps. Without the CLI, use the Crashlytics console.
     Field data points at the failure; it is not a reproduction. Redact
     personal data before quoting it.
2. Read the stack trace.
   - Start at the last `Caused by:` block; it is the root cause. Find the
     first frame in the project's package (`com.example.<app>`).
   - Note the thread (`main`, `DefaultDispatcher-worker`), the exception
     type and message.
   - For a release crash, retrace with the matching
     `build/outputs/mapping/release/mapping.txt` using the `retrace` tool
     from the R8 distribution.
3. Read logcat.
   - `adb logcat -c` then reproduce, then
     `adb logcat --pid=$(adb shell pidof -s com.example.<app>)`.
   - Filter by tag and priority: `adb logcat <Tag>:D AndroidRuntime:E *:S`.
   - Crashes: `adb logcat -b crash`. Native crashes: look for `tombstone`
     and `DEBUG` tags; symbolize with `ndk-stack -sym <obj-dir>`.
   - Save the log: `adb logcat -d > logcat.txt`.
4. Bisect when it worked before.
   - `git bisect start`, `git bisect bad <bad-sha>`, `git bisect good <good-sha>`.
   - Automate with `git bisect run ./gradlew :<module>:testDebugUnitTest --tests "<Class>.<method>"`;
     exit code 125 skips an unbuildable commit.
   - Record the first bad commit, then `git bisect reset`.
5. Isolate.
   - Form one hypothesis at a time and test it with the smallest change:
     a breakpoint, a log line, a fake dependency or a unit test.
   - Common Android causes: lifecycle (state lost on rotation or process
     death, test with `adb shell am kill` while backgrounded), threading
     (`NetworkOnMainThreadException`, `CalledFromWrongThreadException`),
     coroutine cancellation swallowed, nullable platform types, missing
     R8 keep rules, configuration-specific resources, `IllegalStateException`
     from fragment transactions after `onSaveInstanceState`.
   - Use StrictMode in debug builds to surface disk and network on main.
6. Fix the cause, not the symptom. Do not wrap the failure in a broad
   `try/catch` or `runCatching` that hides it; catch only expected
   exceptions and keep `CancellationException` propagating.
7. Add a regression test that fails before the fix and passes after it, at
   the lowest level that reproduces the bug (unit before instrumented).
8. Verify: run the regression test, the module's test suite and, for UI or
   lifecycle bugs, the reproduction steps on an emulator or device.

## Checklist

- [ ] Reproduction steps and environment recorded.
- [ ] Root cause named, with the frame or commit that introduced it.
- [ ] Logcat or trace excerpt attached, with no personal data or tokens.
- [ ] Fix addresses the cause; no blanket exception swallowing.
- [ ] Regression test fails without the fix and passes with it.
- [ ] Neighbouring tests still pass.
- [ ] Release crash retraced with the matching mapping file.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew :<module>:testDebugUnitTest --tests "<Class>.<method>"` proves
  the regression test passes; run it once on the unfixed code to prove it
  fails.
- `./gradlew :<module>:testDebugUnitTest` proves no neighbouring test broke.
- `./gradlew :<module>:connectedDebugAndroidTest` proves device-only bugs;
  state emulator or physical device.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :<module>:testDebugUnitTest --criterion <id> --revision <sha>`
  seals the evidence at the fixed revision.

A reasoned fix without a run is a hypothesis, not a verified fix.

## Stop conditions

- Stop and ask when the failure cannot be reproduced and the only option is
  guessing.
- Never delete or clear user data, reset a database or uninstall the app on
  a user's device to make a bug go away.
- Never disable, skip or delete a failing test to get green.
- Never rewrite history during bisect; it only checks out commits.
- If the failure is an ANR or jank, stop here and hand over to
  `performance-optimization`.

## Report

1. Symptom and reproduction steps with environment.
2. Root cause with stack frame, log excerpt or first bad commit.
3. Fix applied or proposed, with files.
4. Regression test and commands run with exit codes.
5. Not verified and remaining risks.
