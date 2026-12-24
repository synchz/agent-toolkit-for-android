---
name: modularization
description: Split an Android app into Gradle modules with clear dependency direction, choosing app, feature, core, data, domain and build-logic module types, api versus implementation, cycle-free graphs, convention plugins and the effect on build speed, and decide when not to split. Use when adding a module, extracting a feature or shared code from the app module, fixing a circular dependency, reviewing module boundaries or explaining why a build is slow because of the module graph.
argument-hint: "<module-or-feature>"
allowed-tools: Read Glob Grep
---

# Modularization

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Decide and implement module boundaries so dependencies point one way and
builds stay fast. This skill does not choose the overall architecture of a new
app (`android-select-architecture`) or write convention plugin internals in
depth (`gradle-build`).

Covers: modularization.

## Module types

| Type | Example path | Contains | May depend on |
|---|---|---|---|
| app | `:app` | `Application`, `MainActivity`, navigation graph, DI root | feature, core |
| feature | `:feature:<feature>` | Screens, ViewModels, feature navigation entry | core, domain, data interfaces |
| domain | `:core:domain` or `:feature:<feature>:domain` | Use cases, pure Kotlin models | nothing Android |
| data | `:core:data` | Repositories, mappers, data sources | core:database, core:network, domain |
| core | `:core:ui`, `:core:designsystem`, `:core:database`, `:core:network`, `:core:testing` | Shared building blocks | other core modules below it |
| build-logic | `build-logic/convention` | Convention plugins | Gradle and AGP APIs only |

## Procedure

1. Profile: `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` lists modules and their declared
   dependencies with file and line. Draw the current graph before proposing a
   change.
2. Decide whether to split. Split when a part has its own team or release
   cadence, is reused, needs isolation (for example a dynamic feature), or
   when changing it recompiles too much. Do not split a small app or a single
   screen into many modules; each module adds configuration time and
   boilerplate. A second module with one consumer and no build gain is not
   worth it.
3. Fix the direction: app depends on features, features depend on core and
   domain, data depends on domain. Features never depend on other features;
   navigate through routes or an interface in a core or `api` module
   (`:feature:<feature>:api` with `:feature:<feature>:impl`).
4. Create the module with a convention plugin, for example
   `plugins { alias(libs.plugins.<app>.android.feature) }`, a `namespace` of
   `com.example.<app>.feature.<feature>` and an entry in
   `settings.gradle.kts` (`include(":feature:<feature>")`). Turn on
   `enableFeaturePreview("TYPESAFE_PROJECT_ACCESSORS")` if the project uses
   `projects.<module>` accessors.
5. Use `implementation` by default. Use `api` only when a type from the
   dependency appears in this module's public signatures. Every `api` widens
   recompilation for downstream modules.
6. Avoid cycles: Gradle fails on a project cycle, and a hidden cycle through
   shared state is still a design error. Break a cycle by extracting the
   shared contract into a lower module or by inverting the dependency with an
   interface bound in DI (`hilt-di` skill).
7. Keep resources and DI local: each module has its own `res/` with a prefix
   where collisions are likely, and its own Hilt `@Module` installed in the
   right component.
8. Move code in small steps: create the module, move one package, fix
   imports, build, commit; repeat.
9. Check the build effect: compare `./gradlew :app:assembleDebug --profile`
   before and after for a change in a leaf module; a good split recompiles
   fewer modules.

## Checklist

- [ ] Each new module has a stated reason to exist.
- [ ] Dependencies point from app to feature to core or domain, never back.
- [ ] No feature depends on another feature's implementation.
- [ ] `api` used only where types leak into public signatures.
- [ ] No cycle in `./gradlew :<module>:dependencies` output.
- [ ] Domain modules have no Android dependency.
- [ ] Every module applies a convention plugin; no copied Android blocks.
- [ ] Namespaces are unique and follow `com.example.<app>.<module>`.

## Verification

- `./gradlew projects` proves the module set Gradle sees.
- `./gradlew :<module>:dependencies --configuration debugCompileClasspath`
  proves the dependency direction of one module.
- `./gradlew :app:assembleDebug` proves the graph builds.
- `./gradlew :<module>:testDebugUnitTest` proves moved code still behaves.
- `./gradlew :app:assembleDebug --profile` before and after shows the build
  time effect; compare like with like.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task <task> --criterion <id> --revision <sha>`
  seals evidence.

Report success only with recorded exit codes. A dependency diagram drawn from
reading files is structural evidence, not a passing build.

## Stop conditions

- Stop and ask before splitting the app module wholesale or renaming
  published modules.
- Stop when a split needs a feature-to-feature dependency; propose an `api`
  module or a navigation contract instead.
- Never add modules as placeholders for future work.

## Report

1. Current graph and the problem it causes.
2. Proposed or applied modules, each with type, path and reason.
3. Dependency changes, `api` versus `implementation` decisions.
4. Build time before and after, if measured, and the command used.
5. Verification commands with exit codes, and what was not run.
