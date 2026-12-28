---
name: android-background-work
description: Choose and implement the right Android background mechanism, a coroutine scope, WorkManager, a foreground service with its declared type or an exact alarm, and configure constraints, expedited work, unique work, backoff and periodic intervals. Use when adding sync, upload, download, reminders, scheduled jobs or long-running tasks, when work is killed or delayed in Doze, or when testing workers with the WorkManager test helpers. It also checks foreground service type declarations and exact alarm permissions.
argument-hint: "<task-or-worker>"
allowed-tools: Read Glob Grep
---

# Android background work

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Pick one scheduling mechanism per task, implement it with the platform's
current restrictions in mind and test it without waiting for real time. This
skill does not design the data layer (see the `offline-first` and `room`
skills) or coroutine structure in general (see `coroutines-patterns`).

Covers: android-background-work.

## Decision table

| Need | Mechanism |
|---|---|
| Work tied to a screen or user session, stops when it ends | `viewModelScope` or `lifecycleScope` coroutine |
| Deferrable, must survive process death and reboot, may wait for constraints | WorkManager `OneTimeWorkRequest` |
| Must start soon and finish quickly, user-visible importance | WorkManager `setExpedited(OutOfQuotaPolicy.RUN_AS_NON_EXPEDITED_WORK_REQUEST)` |
| Repeats, tolerates inexact timing | `PeriodicWorkRequest`, minimum interval 15 minutes |
| Long-running, user aware, ongoing notification (playback, navigation, call, active upload) | Foreground service with a declared `foregroundServiceType` |
| Must fire at an exact wall-clock time (alarm clock, calendar reminder) | `AlarmManager.setExactAndAllowWhileIdle` or `setAlarmClock` |

Prefer the lowest row that is not needed: a coroutine before WorkManager,
WorkManager before a foreground service, inexact before exact alarms.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` and read `gradle/libs.versions.toml` for
   `androidx.work:work-runtime-ktx`, `work-testing` and the `targetSdk`.
   Behavior of foreground services and exact alarms depends on `targetSdk`;
   check the current release notes for the level the project targets.
2. Classify the task with the decision table. Write down why the cheaper
   mechanisms do not fit.
3. For WorkManager, implement a `CoroutineWorker`:
   - Keep `doWork()` idempotent; it can run more than once.
   - Return `Result.success()`, `Result.retry()` for transient failures and
     `Result.failure()` for permanent ones. Pass small data via `Data`
     (limit about 10 KB); store larger payloads in Room or files.
   - Inject dependencies with `@HiltWorker` and `@AssistedInject` plus
     `HiltWorkerFactory`, or a custom `WorkerFactory`. Disable the default
     initializer in `AndroidManifest.xml` when using on-demand
     `Configuration.Provider`.
4. Configure the request:
   - `Constraints.Builder().setRequiredNetworkType(NetworkType.CONNECTED)`,
     `setRequiresBatteryNotLow`, `setRequiresStorageNotLow` as the task needs.
   - `setBackoffCriteria(BackoffPolicy.EXPONENTIAL, 30, TimeUnit.SECONDS)`
     (minimum backoff is 10 seconds).
   - Use `enqueueUniqueWork(name, ExistingWorkPolicy.KEEP or REPLACE or
     APPEND_OR_REPLACE, request)` or `enqueueUniquePeriodicWork(name,
     ExistingPeriodicWorkPolicy.KEEP or UPDATE, request)` so repeated calls
     do not stack duplicates.
   - Tag requests and observe them with `getWorkInfosForUniqueWorkFlow`.
   - Expedited workers must implement `getForegroundInfo()` for older API
     levels.
5. For a foreground service:
   - Declare `<service android:foregroundServiceType="dataSync|mediaPlayback|location|...">`
     in `AndroidManifest.xml` and the matching
     `android.permission.FOREGROUND_SERVICE_<TYPE>` permission plus
     `FOREGROUND_SERVICE`.
   - Call `ServiceCompat.startForeground(service, id, notification, type)`
     within the allowed window after `startForegroundService`.
   - Request `POST_NOTIFICATIONS` at runtime on API 33 and higher.
   - Respect background start restrictions; start from a visible activity or
     an allowed exemption, otherwise use WorkManager.
   - From WorkManager, long work can call `setForeground(ForegroundInfo(...))`
     with a type.
6. For exact alarms, declare `SCHEDULE_EXACT_ALARM` (revocable, check
   `alarmManager.canScheduleExactAlarms()` and handle
   `ACTION_SCHEDULE_EXACT_ALARM_PERMISSION_STATE_CHANGED`) or
   `USE_EXACT_ALARM` only for alarm clock or calendar apps under Play policy.
   Re-register alarms after `BOOT_COMPLETED`. Use a `PendingIntent` with
   `FLAG_IMMUTABLE`.
7. Test:
   - Unit test workers with `TestListenableWorkerBuilder<MyWorker>(context)`
     and `worker.doWork()`.
   - Integration test with `WorkManagerTestInitHelper.initializeTestWorkManager`
     and `SynchronousExecutor`, then `TestDriver.setAllConstraintsMet`,
     `setInitialDelayMet` and `setPeriodDelayMet`.
   - Inspect live jobs with `adb shell dumpsys jobscheduler` and force Doze
     with `adb shell dumpsys deviceidle force-idle`.

## Checklist

- [ ] The chosen mechanism is the cheapest one that satisfies the task, with
      the reason recorded.
- [ ] Workers are idempotent and return `retry` only for transient errors.
- [ ] Unique work names prevent duplicate enqueues.
- [ ] Periodic work uses at least a 15 minute interval.
- [ ] Constraints match the real requirement; no unconditional network work.
- [ ] Every foreground service declares `foregroundServiceType` and its
      matching permission.
- [ ] Exact alarms check `canScheduleExactAlarms()` and have a fallback.
- [ ] Every `PendingIntent` uses `FLAG_IMMUTABLE` unless mutability is required.
- [ ] Worker tests use `work-testing`, not `Thread.sleep`.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew :<module>:testDebugUnitTest` proves worker logic and request
  configuration under the test driver.
- `./gradlew :app:lint` proves manifest checks such as missing foreground
  service types and exact alarm permissions are reported.
- `./gradlew :<module>:connectedDebugAndroidTest` proves behavior on an
  emulator or device; say which.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :<module>:testDebugUnitTest --criterion <id> --revision <sha>`
  seals the evidence.

A file that looks right is structurally valid only. Doze, reboot and process
death behavior is verified in Android only after a device run.

## Stop conditions

- Stop and ask before adding a foreground service type whose Play policy
  declaration the team has not made.
- Never request `USE_EXACT_ALARM` for an app that is not an alarm or calendar.
- Never use a foreground service to bypass background limits.
- Never cancel or prune existing unique work without confirming that pending
  user data is not lost.

## Report

1. Task, chosen mechanism and rejected alternatives with reasons.
2. Files changed or proposed, with manifest entries and permissions.
3. Request configuration: constraints, backoff, uniqueness, interval.
4. Tests added and the commands run with exit codes.
5. What was not verified, such as Doze, reboot or OEM battery behavior.
