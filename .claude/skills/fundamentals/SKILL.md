---
name: fundamentals
description: Apply Android app fundamentals, the four components Activity, Service, BroadcastReceiver and ContentProvider, the AndroidManifest.xml, activity and process lifecycle, foreground and background transitions, configuration changes, process death and saved state, intents and common Android implementation conventions. Use when adding or reviewing a component, deciding where state lives, fixing state lost on rotation or after the process is killed, handling app foreground and background events, or checking exported components and manifest entries.
argument-hint: "<component-or-file>"
allowed-tools: Read Glob Grep
---

# Android fundamentals

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code.

Get components, the manifest and lifecycle handling right. This skill does
not choose background scheduling (see `android-background-work`) or module
structure (see `android-select-architecture`).

Covers: fundamentals, android-patterns, app-lifecycle.

## Components

| Component | Use for | Key rules |
|---|---|---|
| `Activity` (`ComponentActivity`) | An entry point with UI | Single activity with Compose navigation is the default; keep logic in a `ViewModel` |
| `Service` | Work that must continue without UI | Foreground services declare `android:foregroundServiceType` and the matching permission; prefer WorkManager for deferrable work |
| `BroadcastReceiver` | System or app events | Register at runtime with `ContextCompat.registerReceiver(..., RECEIVER_NOT_EXPORTED)` where possible; finish quickly in `onReceive` |
| `ContentProvider` | Sharing data with other apps, `FileProvider` | Protect with permissions; use `FileProvider` for file URIs, never `file://` |

## Procedure

1. Read `AndroidManifest.xml` for every module (the merged manifest is in
   `build/intermediates/merged_manifests/` after a build), the `Application`
   class and each component.
2. Manifest: every component with an `<intent-filter>` declares
   `android:exported` explicitly; non-launcher components are
   `exported="false"` unless another app must reach them. Declare only the
   permissions used. Use `tools:node="remove"` to drop unwanted merged
   entries.
3. Activity lifecycle: start observing in `onStart` or with
   `repeatOnLifecycle(Lifecycle.State.STARTED)` and stop in `onStop`; do not
   hold `Activity` or `View` references in long-lived objects. In Compose use
   `collectAsStateWithLifecycle()` and `LifecycleEventEffect` or
   `LifecycleStartEffect`.
4. App foreground and background: observe
   `ProcessLifecycleOwner.get().lifecycle` for app-wide transitions, not
   per-activity counts.
5. Configuration changes: let the activity recreate; keep screen state in a
   `ViewModel` and UI element state in `rememberSaveable`. Avoid
   `android:configChanges` except for cases the platform documents (for
   example some media or game screens), and handle them fully if used.
6. Process death: the system may kill a backgrounded process. Save small
   navigation and input state in `SavedStateHandle` or `rememberSaveable`;
   persist real data in Room or DataStore. Restore from those, not from
   static fields or singletons.
7. Intents: use explicit intents inside the app; set `PendingIntent`
   mutability (`FLAG_IMMUTABLE` unless mutation is required); validate data
   from incoming intents.
8. Conventions: inject dependencies (see `hilt-di`), keep the `Application`
   class light (avoid heavy work in `onCreate`), use `Context` from the
   narrowest scope that works, run I/O off the main thread with coroutines,
   use AndroidX and Jetpack libraries over deprecated framework APIs.

## Checklist

- [ ] Every component with an intent filter sets `android:exported`.
- [ ] Only needed components are exported, each protected if exported.
- [ ] Screen state survives rotation and process death.
- [ ] No `Activity`, `View` or `Context` leaks into long-lived objects.
- [ ] Flows are collected with lifecycle awareness.
- [ ] `PendingIntent` flags state mutability.
- [ ] Foreground services declare their type and permission.
- [ ] No disk or network work on the main thread.

## Verification

Record the exit code of each command:

- `./gradlew :app:assembleDebug` proves the manifest merges.
- `./gradlew lint` reports exported components, missing foreground service
  types and main-thread issues.
- `./gradlew :<module>:testDebugUnitTest` proves `ViewModel` and
  `SavedStateHandle` restore tests.
- `./gradlew :<module>:connectedDebugAndroidTest` proves recreation tests
  with `ActivityScenario.recreate()`.
- Process death check on an emulator: put the app in the background, run
  `adb shell am kill com.example.<app>`, reopen it from recents and confirm
  the state. Enable "Don't keep activities" in developer options for
  activity recreation checks.

Report the manual process death check as not run unless it was run.

## Stop conditions

- Stop and ask before exporting a component or adding a dangerous
  permission.
- Never store user data only in memory or static fields.
- Never suppress lint security checks to pass a build.

## Report

1. Components and manifest entries read.
2. Findings with `path:line`, rule and fix.
3. State ownership: ViewModel, saved state, persistent storage.
4. Commands run with exit codes.
5. Manual checks still required.
