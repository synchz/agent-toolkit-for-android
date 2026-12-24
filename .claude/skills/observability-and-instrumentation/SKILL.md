---
name: observability-and-instrumentation
description: Add Android observability, structured logging without personal data, crash reporting with mapping file upload, metrics, tracing with androidx.tracing sections, and analytics events with a consistent naming schema, typed parameters and user consent. Use when adding logs, crash reporting, performance traces, product analytics or tracking plans, when reviewing whether logs leak PII or tokens, or when events are inconsistent or fire without consent.
argument-hint: "<feature-or-signal>"
allowed-tools: Read Glob Grep
---

# Observability and instrumentation

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Give each feature the signals needed to diagnose it in production and to
measure it, without leaking personal data. This skill does not choose a
vendor for the team and does not tune performance (see
`performance-optimization`).

Covers: observability-and-instrumentation, analytics-patterns.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` and grep for `Log.`, `Timber`, `println`,
   `FirebaseCrashlytics`, `Sentry`, `Analytics`, `logEvent` and `Trace` to
   find the existing logging, crash, analytics and tracing stack. Extend
   it; do not add a second one.
2. Logging:
   - Route all logs through one facade (for example Timber with a `DebugTree`
     in debug and a crash-reporter tree in release that forwards only
     warnings and errors).
   - Use stable tags per component and structured messages:
     `event=sync_failed reason=timeout attempt=3`.
   - Never log tokens, passwords, emails, phone numbers, precise location,
     full URLs with query parameters or request bodies. Hash or drop
     identifiers.
   - Strip verbose and debug logs from release with R8
     (`-assumenosideeffects class android.util.Log { *** d(...); *** v(...); }`
     in `proguard-rules.pro`) or by the facade.
3. Crash reporting:
   - Initialize once in `Application.onCreate` or via App Startup.
   - Upload R8 mapping files (`build/outputs/mapping/release/mapping.txt`)
     and native symbols from CI so stack traces are readable.
   - Record non-fatal errors only for unexpected states, with keys that
     carry no PII (screen, feature, build flavor).
   - Respect collection opt-out until consent is given where required.
4. Metrics:
   - Name metrics `<area>_<measure>_<unit>`, for example
     `sync_duration_ms`, `image_cache_hit_ratio`.
   - Record app start, screen render and key-journey durations; use
     `reportFullyDrawn()` for startup.
   - For release performance tracking use JankStats or the vendor's
     performance SDK; compare builds with `python3 -I -B <toolkit>/scripts/aat.py perf-record` and
     `python3 -I -B <toolkit>/scripts/aat.py perf-compare`.
5. Tracing:
   - Add `androidx.tracing:tracing-ktx` and wrap hot paths with
     `trace("<Feature>.load") { ... }` or `beginAsyncSection` and
     `endAsyncSection` for suspending work.
   - Keep section names short and constant; never put user data in them.
   - Capture with Perfetto or Android Studio System Trace; enable app
     tracing in non-debuggable builds through the profileable flag.
6. Analytics (analytics-patterns):
   - Keep a tracking plan in the repository: event name, trigger,
     parameters with types, owner and purpose.
   - Name events `object_action` in snake_case, past tense or noun form
     consistently, for example `checkout_started`, `item_added`; parameters
     in snake_case with bounded values.
   - Expose a typed API: `sealed interface AnalyticsEvent` with one data
     class per event and an `AnalyticsTracker` interface injected with
     `hilt-di`; implementations map to vendors.
   - Gate collection on consent: default to disabled where law or policy
     requires, store the choice, call the vendor's enable and disable APIs,
     and honour withdrawal immediately.
   - Do not send free text or identifiers that identify a person; declare
     collected data in the Play Data safety form.
   - Test with a fake tracker that records events and assert names and
     parameters.

## Checklist

- [ ] One logging facade; no `println` or direct `Log` in feature code.
- [ ] No PII, tokens or full URLs in logs, crash keys, trace names or events.
- [ ] Debug and verbose logs removed from release builds.
- [ ] Mapping files and native symbols uploaded per release.
- [ ] Metrics and trace sections follow a fixed naming scheme.
- [ ] Every analytics event is in the tracking plan with typed parameters.
- [ ] Collection respects consent and withdrawal.
- [ ] Analytics behavior covered by unit tests with a fake tracker.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew :<module>:testDebugUnitTest` proves event names, parameters and
  consent gating against the fake tracker.
- `./gradlew :app:assembleRelease` proves logging rules compile with R8;
  inspect `build/outputs/mapping/release/` for the mapping file.
- `adb logcat --pid=$(adb shell pidof -s com.example.<app>)` on a release
  build shows no debug logs or personal data; record what was checked.
- `python3 -I -B <toolkit>/scripts/aat.py perf-record --root . --input <samples.json> --label baseline --out baseline.json`
  records trace-derived measurements with environment metadata.

Seeing an event in a vendor dashboard is a manual check; report it as such.

## Stop conditions

- Stop and ask before adding a new analytics or crash vendor or a new data
  type that changes the privacy policy or Data safety declaration.
- Never log or send credentials, tokens or personal data, even in debug.
- Never enable collection before consent where consent is required.

## Report

1. Existing stack found and files read.
2. Signals added: logs, crash keys, metrics, traces, events.
3. Tracking plan changes and consent handling.
4. PII review findings with `path:line`.
5. Commands run with exit codes; what was not run.
