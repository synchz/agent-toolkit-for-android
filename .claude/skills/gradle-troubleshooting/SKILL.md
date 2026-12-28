---
name: gradle-troubleshooting
description: Recover a failing Android Gradle build by reading the first error, classifying it (dependency resolution, version catalog, AGP Gradle JDK mismatch, Kotlin metadata, KSP or kapt, duplicate class, manifest merger, R8 missing class, configuration cache, daemon out of memory, cache corruption, offline) and applying the least invasive fix first, with the W08 recovery plan. Use when assembleDebug, a test task or sync fails, when a build is slow, when Kotlin/Native compile time grows, or when you need to run Gradle tasks, adb or the Android command line tools and interpret their output.
argument-hint: "<build-log-or-failing-task>"
allowed-tools: Read Glob Grep
---

# Gradle build recovery (W08)

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Trace a failing or slow Gradle build to its configuration or dependency cause
and fix it with the smallest change that works. This skill does not upgrade
AGP, Gradle or Kotlin as a fix; a version upgrade is a migration and belongs
to the `deprecation-and-migration` skill. Build configuration design belongs
to the `gradle-build` skill.

Covers: gradle-troubleshooting, gradle-run,
kotlin-tooling-native-build-performance.

## Procedure

1. Capture the full log once, with the failing task named exactly:
   `./gradlew <task> --stacktrace > build-log.txt 2>&1`. Use `--info` only
   when the stacktrace does not name the cause. Use `--scan` only after the
   user consents, because it uploads build data to an external service.
2. Get the recovery plan: `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W08 --root . --log build-log.txt`.
   It classifies the failure and orders steps least invasive first. Follow
   its order unless the log shows a clearer cause, and say so.
3. Read the first error, not the last. Later errors are usually caused by the
   first. Note the task (`:<module>:compileDebugKotlin`), the file and line.
4. Classify and apply the matching fix:

   | Class | Signal in the log | First fix |
   |---|---|---|
   | Dependency resolution | `Could not resolve`, `Could not find` | Check the coordinates in `gradle/libs.versions.toml` and the repositories in `settings.gradle.kts` (`dependencyResolutionManagement`) |
   | Version catalog | `Invalid catalog definition`, unresolved `libs.` accessor | Fix the alias or `version.ref` in `gradle/libs.versions.toml` |
   | AGP, Gradle, JDK mismatch | `requires Java 17`, `Minimum supported Gradle version` | Align `gradle/wrapper/gradle-wrapper.properties`, the AGP version and the JDK used by Gradle (`org.gradle.java.home` or the IDE JDK); check the AGP compatibility table in the current release notes |
   | Kotlin metadata | `incompatible version of Kotlin`, `metadata is 2.x, expected` | Align the Kotlin Gradle plugin with the libraries compiled against a newer Kotlin |
   | KSP or kapt | `[ksp]` or `kapt` errors, missing generated class | Check that the KSP version matches the Kotlin version; fix the annotated source the processor names |
   | Duplicate class | `Duplicate class <fqcn> found in modules` | Run `dependencyInsight` on both artifacts; exclude or align the duplicate, do not add `pickFirst` blindly |
   | Manifest merger | `Manifest merger failed` | Read `build/intermediates/merged_manifest` report; fix the attribute or add a scoped `tools:replace` with a reason |
   | R8 missing class | `Missing class` in `minifyReleaseWithR8` | Read `build/outputs/mapping/release/missing_rules.txt`; add the narrowest `-keep` or `-dontwarn` to `proguard-rules.pro` |
   | Configuration cache | `Configuration cache problems found` | Read the HTML report under `build/reports/configuration-cache`; fix the task that reads project state at execution time |
   | Daemon out of memory | `OutOfMemoryError`, `Metaspace`, daemon disappeared | Raise `org.gradle.jvmargs` in `gradle.properties` moderately; then `./gradlew --stop` |
   | Cache corruption | `Could not read` from `caches`, corrupt zip or transform | Only after diagnosis, delete the single named cache entry or the project `build` folder |
   | Offline | `No cached version available for offline mode` | Remove `--offline` or `org.gradle.offline`, or restore network access |

5. Inspect dependencies when the class is resolution, duplicate class or
   metadata: `./gradlew :<module>:dependencies --configuration debugRuntimeClasspath`
   and `./gradlew :<module>:dependencyInsight --dependency <group:artifact> --configuration debugRuntimeClasspath`.
6. Stop stale daemons before retrying a memory or JDK fix: `./gradlew --stop`.
7. Re-run only the failing task. Change one thing per attempt and record it.
8. Clean caches last. `./gradlew clean` and removing a named entry under the
   Gradle user home are allowed only after the log points at stale or corrupt
   outputs; never delete the whole Gradle user home as a first step.

## Running Gradle and the Android command line tools

- Prefer the wrapper `./gradlew` (or `gradlew.bat` on Windows) over a global
  `gradle`. List tasks with `./gradlew :<module>:tasks --all`.
- Read results by outcome: `BUILD SUCCESSFUL` with the exit code, test reports
  under `build/reports/tests`, lint under `build/reports/lint-results-*.html`.
- Install and inspect with adb: `adb devices`, `adb install -r <apk>`,
  `adb shell am start -n com.example.<app>/.MainActivity`,
  `adb logcat -d *:E`, `adb shell dumpsys package com.example.<app>`.
- SDK tools: `sdkmanager --list_installed`, `avdmanager list avd`,
  `apkanalyzer manifest print <apk>` to confirm what was packaged.

## Kotlin/Native and slow builds

- Measure first: `./gradlew <task> --profile` writes a report under
  `build/reports/profile`; a build scan needs consent as above.
- Enable the build cache and configuration cache in `gradle.properties`
  (`org.gradle.caching=true`, `org.gradle.configuration-cache=true`) when the
  build supports them.
- For Kotlin/Native, build only the target you need, for example
  `linkDebugFrameworkIosSimulatorArm64` instead of `assemble`, keep
  `kotlin.native.cacheKind` at its default unless the release notes say
  otherwise, and give the daemon enough memory for the linker.
- Avoid `kapt` where a KSP processor exists; kapt adds stub generation.

## Checklist

- [ ] The first error was quoted with its task, file and line.
- [ ] The failure class was named and matches the W08 plan or the deviation was explained.
- [ ] One change per attempt, each recorded with its result.
- [ ] No version upgrade was used as a fix without a migration plan.
- [ ] `--scan` was used only with consent.
- [ ] Caches were cleaned only after diagnosis, and only the named entry.
- [ ] The originally failing task now passes with exit code 0.

## Verification

- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W08 --root . --log build-log.txt` proves the failure was
  classified; it does not prove a fix.
- `./gradlew <failing-task>` re-run after the fix proves recovery only with
  its recorded exit code 0.
- `./gradlew :app:assembleDebug` and `./gradlew :<module>:testDebugUnitTest`
  prove the fix did not break the rest of the build.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task <task> --criterion <id> --revision <sha>`
  seals the evidence for a revision.

A passing local build is "verified in Android" for that build only. A plan or
a read log is structural evidence and must be reported as such.

## Stop conditions

- Stop and ask before bumping AGP, Gradle, Kotlin or the JDK, before using
  `--scan`, and before deleting anything outside the project `build` folders.
- Stop when two fixes in a row fail; report the log and the attempts.
- Never commit credentials to `gradle.properties` or `local.properties`; use
  `<repo-token>` placeholders and environment variables.
- Never disable a failing test, lint check or R8 to make a build pass.

## Report

1. Failing task, first error and failure class.
2. W08 plan summary and any deviation.
3. Attempts in order: change, command, exit code.
4. Final state and the verification commands with exit codes.
5. What was not run and remaining risk.
