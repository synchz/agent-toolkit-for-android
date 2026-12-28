---
name: performance-optimization
description: Measure and improve Android app performance with a baseline and a post-change comparison on the same device, ABI and build variant, using Macrobenchmark (StartupTimingMetric, FrameTimingMetric), Baseline Profiles, JankStats, Perfetto and system traces, the Android Studio profiler, LeakCanary and heap dumps, ANR traces and main-thread work, and Compose stability, skippability and lazy list keys. Use when startup is slow, scrolling janks, the app freezes or shows ANRs, memory grows, Compose recomposes too often, or when comparing benchmark runs with aat perf-record, aat perf-compare and the W10 plan.
argument-hint: "<symptom-or-metric>"
allowed-tools: Read Glob Grep
---

# Performance optimization (W10, T09)

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Measure first, change one thing, measure again under the same conditions and
accept the change only when the comparison says so. This skill does not tune
memory caches in depth (`mobile-memory`) or move work to the background
(`android-background-work`).

Covers: performance-optimization, android-benchmark-comparison,
android-profiler, anr-audit-and-fix.

Related skills: `jetpack-compose-performance` audits Compose code across its
seven categories; `android-cli` gives the `android profiler`,
`android analyze` and `android signals` command lines used below. Check
`command -v android` first; every step here also works without the CLI.

## Procedure

1. Name the symptom as a metric: cold startup time, frame duration p95 or
   jank percentage on a named journey, ANR rate, retained heap after a
   journey, or recomposition count of a composable.
2. Plan: write `perf.json` naming the metric, the journey, the device, the
   build variant and the thresholds, then run
   `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W10 --root . --input perf.json`. The plan runs the T09
   comparison at its end.
3. Measure the baseline on a release-like variant (`benchmark` or
   `nonMinifiedRelease` build type, `debuggable false`) on a physical device
   or a fixed emulator image, never on a debug build:
   - Macrobenchmark module (`com.android.test` plugin) with
     `MacrobenchmarkRule.measureRepeated(packageName = "com.example.<app>",
     metrics = listOf(StartupTimingMetric()), startupMode = StartupMode.COLD,
     iterations = 10)`; use `FrameTimingMetric()` for scrolling journeys.
   - Run `./gradlew :<benchmark-module>:connectedBenchmarkAndroidTest`; the
     results land in `build/outputs/connected_android_test_additional_output`
     as `<name>-benchmarkData.json`.
   - Record: `python3 -I -B <toolkit>/scripts/aat.py perf-record --root . --macrobenchmark <benchmarkData.json> --label baseline --out baseline.json`,
     or `--input samples.json` for manual samples.
4. Find the cause before changing code:
   - **Traces**: capture a Perfetto system trace (Macrobenchmark writes one
     per iteration, or `adb shell perfetto` with a config); look for long
     `Choreographer#doFrame`, `inflate`, binder calls, lock contention and
     GC on the main thread. Add `trace("<section>") { }` from
     `androidx.tracing` around suspect code.
   - **Android CLI, when installed**: `android profiler systemtrace start
     --package=<package>` and `android profiler systemtrace stop` record a
     Perfetto trace that includes the frame lifecycle and Compose
     composition (add `--launch` to trace startup);
     `android profiler heapdump capture --process=<package> --output=dump.hprof`
     takes an HPROF heap dump, the default, which needs API 29 or higher and
     a debuggable app unless the device runs a `userdebug` or `eng` build; on
     API 31 or higher,
     `android profiler heapdump capture --process=<package> --type=perfetto --output=dump.perfetto-java-heap-dump`
     takes a Perfetto heap dump instead; `android profiler session terminate` ends a stuck
     session and restores the device. These traces diagnose; they do not
     replace the Macrobenchmark baseline and candidate.
   - **Field data, when installed and signed in**: `android signals crashes list`
     and `android signals heaps list` show Crashlytics ANR, crash and
     out-of-memory issues; reproduce one locally before fixing it.
   - **Profiler**: Android Studio CPU profiler (system trace or sampled
     callstacks) and memory profiler on a profileable build
     (`<profileable android:shell="true"/>` in `AndroidManifest.xml`).
   - **Jank in production paths**: `JankStats.createAndTrack(window, listener)`
     with `PerformanceMetricsState` to label states.
   - **Memory**: LeakCanary in debug (`debugImplementation`), heap dump with
     `adb shell am dumpheap <pid> <path>`, look for retained Activities,
     Fragments, ViewModels and Bitmaps.
   - **ANR**: read `adb bugreport` or `/data/anr/` traces and the Play Console
     ANR clusters; find disk, network, `SharedPreferences.commit`, database or
     lock waits on `main`. Enable `StrictMode.ThreadPolicy` with
     `detectDiskReads().detectDiskWrites().detectNetwork()` in debug.
   - **Compose**: generate compiler reports
     (`composeCompiler { reportsDestination = layout.buildDirectory.dir("compose_compiler") }`),
     find unstable parameters and non-skippable composables, and check
     recomposition counts in the Layout Inspector. For a full code audit use
     the `jetpack-compose-performance` skill.
   - **Release artifact**: `android analyze --analysis=optimization -f json <apk-or-aab>`
     reports DEX size and R8 shrinking and optimization ratios; run it on
     the baseline and candidate artifacts to see a size or R8 change.
     Without the CLI, use `apkanalyzer` or the Android Studio APK Analyzer.
5. Apply the smallest fix that addresses the measured cause:
   - Startup: defer initializers, use App Startup lazily, avoid work in
     `Application.onCreate`, add a Baseline Profile
     (`androidx.baselineprofile` plugin, `BaselineProfileRule.collect`,
     `profileinstaller` dependency) and, where useful, a startup profile.
   - Main thread: move I/O to `Dispatchers.IO` through an injected dispatcher;
     use `apply` instead of `commit`; never block on `runBlocking` in UI code.
   - Compose: follow the `jetpack-compose-performance` skill. In short: give
     lazy items a stable, unique and saveable `key` (an id from the data,
     not the index) and a `contentType` where item structures differ, defer fast state reads
     with lambda modifiers (`Modifier.offset { }`, `graphicsLayer { }`), and
     `remember` expensive work. Under strong skipping, do not add
     `@Stable`, `@Immutable` or `ImmutableList` to models that hold
     collections; structural equality on a collection can cost more than the
     recomposition it skips.
   - Lists in Views: `DiffUtil` and stable ids in `RecyclerView`.
6. Measure the candidate with the same device, ABI, variant, iteration count
   and journey, then record it with `--label candidate --out after.json`.
7. Compare: `python3 -I -B <toolkit>/scripts/aat.py perf-compare --root . --baseline baseline.json --candidate after.json`.
   Accept only a `pass` verdict with no environment mismatch flag. A `warn`
   needs a stated reason; a `fail` means revert the change.

## Checklist

- [ ] Symptom stated as a metric with a threshold.
- [ ] Baseline and candidate on the same device, ABI, variant and iterations.
- [ ] Measured on a non-debuggable, release-like build.
- [ ] Cause shown in a trace, profile, heap dump or compiler report before the fix.
- [ ] One change per comparison.
- [ ] Baseline Profile generated and packaged when startup is in scope.
- [ ] No I/O, network or lock waits on the main thread in the journey.
- [ ] Lazy list items have stable, unique, saveable keys (not the index).
- [ ] `python3 -I -B <toolkit>/scripts/aat.py perf-compare` verdict and environment flags recorded.

## Verification

- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W10 --root . --input perf.json` proves the plan is
  complete; it measures nothing.
- `./gradlew :<benchmark-module>:connectedBenchmarkAndroidTest` produces the
  measurements on a device; record its exit code.
- `python3 -I -B <toolkit>/scripts/aat.py perf-compare --root . --baseline baseline.json --candidate after.json`
  proves the delta only when both files carry matching environment metadata.
- `./gradlew :app:assembleRelease` proves the release build still packages
  with R8 and the Baseline Profile.
- `./gradlew :<module>:testDebugUnitTest` proves behavior did not change.

Numbers from an emulator are not physical-device results. A code reading is
not a measurement. State the evidence level of every claim.

## Stop conditions

- Stop when there is no baseline; do not optimize blind.
- Stop when the environments differ; re-measure rather than compare.
- Never report a percentage improvement without `python3 -I -B <toolkit>/scripts/aat.py perf-compare` output.
- Never remove features, disable R8 or weaken correctness to gain speed.

## Report

1. Symptom, metric, journey, device, ABI and variant.
2. Evidence of the cause: trace, profile, heap dump or compiler report.
3. Change made and why it addresses the cause.
4. `python3 -I -B <toolkit>/scripts/aat.py perf-compare` table: median, p95, delta, verdict, mismatch flags.
5. Verification commands with exit codes, and what was not run.
