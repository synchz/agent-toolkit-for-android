---
name: feature-vertical-slice
description: Build one Android feature end to end across UI, state, domain and data layers in small verifiable steps, from data source and repository through use case and ViewModel UiState to a Compose or XML screen and navigation entry, with a test and a green build after each step. Use when implementing a new feature or user story, adding a screen backed by new data, coordinating changes across several modules, or when a change must be delivered incrementally rather than in one large diff.
argument-hint: "<feature>"
allowed-tools: Read Glob Grep
---

# Feature vertical slice

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Deliver one feature through every layer it touches, one small verified step
at a time. This skill sequences the work and names the specialist skill for
each layer; it does not plan the story (see `planning-and-task-breakdown`)
or choose the module structure (see `android-select-architecture`).

Covers: feature-vertical-slice, feature-builder, incremental-implementation.

## Procedure

1. Start from a ready story: acceptance criteria C1 to Cn, constraints and the
   module layout from `python3 -I -B <toolkit>/scripts/aat.py inspect --root .`. Pick the thinnest slice that
   satisfies one criterion end to end; leave the rest for later slices.
2. Map the slice to files, following the existing structure, for example:
   - data: `<module>/data/<Feature>RemoteDataSource.kt`, DAO and entity,
     `<Feature>RepositoryImpl.kt` (see `networking`, `room`, `offline-first`)
   - domain: `<Feature>Repository` interface, optional
     `Get<Feature>UseCase` only when logic is shared or non-trivial
   - state: `<Feature>ViewModel` with `<Feature>UiState`
     (see `viewmodel-stateflow`)
   - UI: `<Feature>Screen` and `<Feature>Route` composables
     (see `jetpack-compose`, `android-ui-engineering`)
   - wiring: DI module (see `hilt-di`) and navigation entry
     (see `navigation`)
3. Work bottom up in steps. Each step changes one layer, adds its test and
   ends with a green build:
   1. Model and data source with a unit test against a fake or
      `MockWebServer`.
   2. Repository with a test using fake data sources.
   3. Use case, if any, with a unit test.
   4. ViewModel with `runTest` and Turbine tests for loading, content,
      empty and error states.
   5. Screen with a stateless composable, previews and a UI test.
   6. DI binding and navigation entry; run the app.
4. Keep each step a separate commit when commits are requested, with an
   imperative subject naming the layer and feature.
5. Behind a flag: if the feature is not ready for users after a step, gate
   its entry point with a feature flag or keep it unreachable from
   navigation.
6. After the slice works, repeat for the next criterion, reusing the layers
   already built.
7. Finish with the full module test suite, lint and a debug build.

## Checklist

- [ ] The slice covers one criterion end to end.
- [ ] Dependency direction is UI to state to domain to data, never back.
- [ ] Each step ended with its tests and a build passing.
- [ ] UiState covers loading, content, empty and error.
- [ ] The screen composable is stateless and previewable.
- [ ] DI and navigation wiring were added last.
- [ ] No unrelated refactors in the slice.
- [ ] Every criterion has a named test.

## Verification

Record the exit code after each step and at the end:

- `./gradlew :<module>:testDebugUnitTest` proves data, domain and ViewModel
  tests per step.
- `./gradlew :<module>:connectedDebugAndroidTest` proves the screen and its
  interactions on an emulator or device.
- `./gradlew :app:assembleDebug` proves the wiring compiles.
- `./gradlew lint` reports new issues.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :<module>:testDebugUnitTest --criterion C1 --revision <sha>`
  seals the evidence for a criterion.
- `python3 -I -B <toolkit>/scripts/aat.py ui-test --root . --input <request.json>` runs the interaction gate.

A green unit suite does not show the feature works in the app; report the
in-app run separately, and as not run when it was not.

## Stop conditions

- Stop and ask when a step needs a new module, dependency or permission not
  in the plan.
- Stop when a step's tests fail twice for unclear reasons; report instead of
  piling changes on top.
- Never skip the test of a layer to reach the UI faster.
- Never change unrelated features in the slice.

## Report

1. Story, criterion and slice chosen.
2. Files per layer.
3. Step log: change, test added, command, exit code.
4. Wiring: DI and navigation.
5. Evidence level reached and what was not run.
6. Remaining criteria and next slice.
