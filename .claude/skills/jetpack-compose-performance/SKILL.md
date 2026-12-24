---
name: jetpack-compose-performance
description: Audit and improve Jetpack Compose UI performance across seven categories, state, snapshots and stability; layouts and measurement; lazy layouts; animation and shared transitions; effects, lifecycle and threading; graphics and custom drawing; and custom modifiers with Modifier.Node, after checking the release build, R8, Baseline Profiles and Compose Compiler strong skipping. Use when a Compose screen janks, drops frames, recomposes too often, scrolls badly in a LazyColumn, or when asked to audit an app for Compose performance issues. Findings are confirmed by a baseline and post-change measurement with aat perf-record and aat perf-compare, Macrobenchmark or JankStats, or an android profiler systemtrace when the Android CLI is installed.
argument-hint: "<screen-module-or-path>"
allowed-tools: Read Glob Grep
---

# Jetpack Compose performance audit

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Find avoidable work in Compose code, propose the approved fix for each
finding and prove the gain by measurement. The rules for each category, with
their scope guards, are in
[references/compose-performance-categories.md](references/compose-performance-categories.md).
Read the section of a category before you report a finding in it or propose
code for it; the summary below is not enough to write a fix.

Covers: jetpack-compose-performance, compose-performance.

This skill follows the audit workflow of Google's official
`jetpack-compose-performance` skill in the
[android/skills](https://github.com/android/skills) repository. The text here
is the toolkit's own. A project that has the Android CLI can also install
the official skill with `android skills add jetpack-compose-performance`
(see the `android-cli` skill); ask the user first, because it writes files.

This skill is read-only. The invoking session edits code and runs every
build, benchmark and trace.

## Step 1: prerequisites before any micro-optimization

1. **Release-like build.** Never measure a debuggable build; ART runtime
   verification distorts it. Use the `release` variant, or a `benchmark`
   variant with `debuggable false`.
2. **R8 enabled** (`isMinifyEnabled = true`) for the measured variant.
3. **Baseline Profiles** for the critical journeys (cold start, main feeds),
   through the `androidx.baselineprofile` plugin and `profileinstaller`.
4. **Compose Compiler.** Find the Compose Compiler version and whether
   strong skipping mode is on; read the build files rather than assuming a
   default. Read any stability configuration file and compiler reports
   (`composeCompiler { reportsDestination = ... }`). The stability rules in
   category 1 depend on this.
5. **Compose version.** Note the Compose runtime version from
   `gradle/libs.versions.toml` or the BOM; some fixes need 1.12 or 1.13.

A missing prerequisite is the first finding. Report it before code findings.

## Step 2: exhaustive scan of the seven categories

Check every `@Composable` function, modifier chain and lazy layout item model
in scope against every category. Do not stop at the first finding.

1. **State, snapshots and stability** - defer fast state reads to layout or
   draw; no backwards writes; correct `remember` keys; `derivedStateOf` or
   `computedStateOf` only where it pays; skipping is not free under strong
   skipping.
2. **Layouts and measurement** - no `onGloballyPositioned` state loops;
   custom `Layout` for anchored content; lambda offsets; flat trees; no
   subcomposition in hot paths; few intrinsic chains.
3. **Lazy layouts** - stable, unique, saveable `key` on every lazy item (not
   the index) and a `contentType` where item structures differ;
   `itemsIndexed` over `indexOf`; `O(1)` selection; locals and flows resolved
   in the parent; plain `Column` or `Row` for small bounded lists.
4. **Animation and shared transitions** - animated values read in
   `graphicsLayer { }`, `offset { }` or `layout { }`; lambda providers;
   shared elements attached only when visible.
5. **Effects, lifecycle and threading** - no side effects in the body;
   `SideEffect` for synchronous work; heavy work off the main thread;
   lifecycle-aware collection; no impression effects in lazy items.
6. **Graphics and custom drawing** - cached drawing objects with
   `drawWithCache`; `AsyncImage` for remote images; shader uniforms in the
   right phase; `Path.rewind()`; primitive collections.
7. **Custom modifiers** - `Modifier.composed` migrated to
   `ModifierNodeElement` and `Modifier.Node`; coordinates read on demand.

## Step 3: confirm with evidence

- A finding from reading code is a hypothesis. Name the metric it should
  move: frame duration p95, jank percentage, startup time or recomposition
  count of a named composable.
- Measure a baseline before the change and a candidate after it on the same
  device, ABI, variant and iterations: Macrobenchmark with
  `FrameTimingMetric` for scrolling and animation, `StartupTimingMetric` for
  startup, JankStats in production paths. Record both runs with the same
  environment:
  `python3 -I -B <toolkit>/scripts/aat.py perf-record --root . --macrobenchmark <benchmarkData.json> --label baseline --out baseline.json --device <device> --abi <abi> --variant <variant>`
  and, after the change,
  `python3 -I -B <toolkit>/scripts/aat.py perf-record --root . --macrobenchmark <benchmarkData.json> --label candidate --out after.json --device <device> --abi <abi> --variant <variant>`.
  Compare with
  `python3 -I -B <toolkit>/scripts/aat.py perf-compare --root . --baseline baseline.json --candidate after.json`.
  `python3 -I -B <toolkit>/scripts/aat.py perf-compare` judges the median by default. For a p95 target such as
  frame duration p95, pass `--thresholds <thresholds.json>` with
  `{"metrics": {"<benchmark>.frameDurationCpuMs": {"statistic": "p95"}}}`
  (or `{"default": {"statistic": "p95"}}`) and report that metric's p95
  status.
- With the Android CLI, a Perfetto trace that includes Compose composition
  slices comes from `android profiler systemtrace start --package=<package>`
  and `android profiler systemtrace stop`. Without it, use the Macrobenchmark
  trace of each iteration or `adb shell perfetto`. Recomposition and skip
  counts come from the Android Studio Layout Inspector on a running app.
- A preview render (`android preview render`) checks the UI still looks the
  same after a fix; it measures nothing.

Full procedure for the comparison: the `performance-optimization` skill.

## Checklist

- [ ] Release build, R8, Baseline Profiles and compiler settings checked.
- [ ] All seven categories scanned for every composable in scope.
- [ ] The category reference section was read before each finding.
- [ ] No `@Stable`, `@Immutable` or `ImmutableList` added to collection models.
- [ ] Every finding names its file and line, category and target metric.
- [ ] Gains claimed only with a `python3 -I -B <toolkit>/scripts/aat.py perf-compare` pass verdict.

## Stop conditions

- Stop when the measured build is debuggable or the environments differ.
- Never disable R8, remove a feature or weaken correctness for speed.
- Never report a gain from a code reading or a preview render.

## Report

1. Prerequisites: build variant, R8, Baseline Profiles, Compose and compiler
   versions, strong skipping.
2. Findings by category: `path:line`, rule, proposed fix, target metric.
3. Categories scanned with no finding.
4. Measurement plan, or the `python3 -I -B <toolkit>/scripts/aat.py perf-compare` verdict when both runs exist.
5. What was not run, and the emulator versus physical-device label.
