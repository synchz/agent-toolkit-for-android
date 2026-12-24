---
name: gradle-build
description: Configure and structure Android Gradle builds with Kotlin DSL, version catalogs in gradle/libs.versions.toml, convention plugins in build-logic, a JVM toolchain, the configuration cache, build types, product flavors and variants, and the Kotlin toolchain and compiler options. Use when adding a module or dependency, sharing build logic, setting compileSdk or minSdk, writing a Gradle or Kotlin build plugin, packaging or testing a Kotlin toolchain project, or looking for the right build tooling. It does not debug a failing build; use the gradle-troubleshooting skill for that.
argument-hint: "<module-or-build-change>"
allowed-tools: Read Glob Grep
---

# Gradle build configuration

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Set up or change how an Android project builds: dependencies, shared build
logic, toolchains, variants and caching. This skill does not recover a broken
build (`gradle-troubleshooting`), upgrade AGP, Gradle or Kotlin majors
(`deprecation-and-migration`) or decide module boundaries (`modularization`).

Covers: gradle-build, gradle-patterns, kotlin-tooling-kotlin-toolchain,
kotlin-tooling-kotlin-toolchain-plugin-authoring, tooling.

## Procedure

1. Profile the project first: `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` reports the build files,
   AGP, Gradle and Kotlin versions, modules and catalog entries with file and
   line. Do not guess versions; read them.
2. Dependencies go through the version catalog `gradle/libs.versions.toml`:
   `[versions]`, `[libraries]` with `version.ref`, `[bundles]` for sets used
   together, `[plugins]` for plugin ids. Reference them as
   `implementation(libs.<alias>)` and `alias(libs.plugins.<alias>)`. Use a BOM
   with `platform(libs.<bom>)` for Compose or other BOM families.
3. Repositories are declared once in `settings.gradle.kts` under
   `pluginManagement` and `dependencyResolutionManagement` with
   `repositoriesMode.set(RepositoriesMode.FAIL_ON_PROJECT_REPOS)`.
4. Shared build logic lives in an included build `build-logic/` registered with
   `includeBuild("build-logic")` in `pluginManagement`. Write convention
   plugins as classes implementing `Plugin<Project>` in
   `build-logic/convention/src/main/kotlin`, registered in
   `build-logic/convention/build.gradle.kts` under `gradlePlugin { plugins { } }`
   with ids such as `<app>.android.library` and `<app>.android.feature`. Avoid
   `buildSrc` for new projects and avoid `subprojects { }` or `allprojects { }`
   blocks that configure other modules.
5. Pin the JVM toolchain once in the convention plugin:
   `kotlin { jvmToolchain(17) }` or the level the current AGP release notes
   require, so every module compiles with the same JDK regardless of the
   machine. Set `compileOptions` source and target compatibility to match.
6. Kotlin toolchain: apply the Kotlin Gradle plugin through the catalog, set
   compiler options with `kotlin { compilerOptions { } }` (for example
   `freeCompilerArgs`, `allWarningsAsErrors` only when the code base is clean),
   and keep the Kotlin version, the Compose compiler plugin
   `org.jetbrains.kotlin.plugin.compose` and KSP on matching versions. For a
   project built with a standalone Kotlin toolchain instead of Gradle,
   configure, test and package it with the commands its current documentation
   names, and do not mix both build systems in one module.
7. Android settings per module: `namespace = "com.example.<app>.<module>"`,
   `compileSdk`, `minSdk`, `targetSdk` (application only). Keep these values in
   the convention plugin, not repeated in every module.
8. Variants: `buildTypes { debug { } release { isMinifyEnabled = true;
   proguardFiles(getDefaultProguardFile("proguard-android-optimize.txt"),
   "proguard-rules.pro") } }`. Add `productFlavors` with a
   `flavorDimensions` entry only when builds truly differ. Use
   `androidComponents { beforeVariants { } }` to disable unused variants.
   Enable `buildFeatures { buildConfig = true }` only where `BuildConfig` is
   read.
9. Caching and speed in `gradle.properties`: `org.gradle.caching=true`,
   `org.gradle.configuration-cache=true`, `org.gradle.parallel=true`,
   `org.gradle.jvmargs` sized to the machine. Tasks must not read
   `project` at execution time; use `Provider` and `@Input` or
   `@InputFiles` annotated properties so they are cacheable.
10. Plugin authoring basics: give each plugin one responsibility, expose an
    extension (`project.extensions.create<Extension>("<name>")`) with
    `Property<T>` fields, register tasks lazily with `tasks.register`, never
    `tasks.create`, and test the plugin with Gradle TestKit
    (`GradleRunner.create().withPluginClasspath()`).

## Tooling map

| Need | Tool |
|---|---|
| Find a build fact | `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` |
| List tasks | `./gradlew :<module>:tasks --all` |
| Dependency graph | `./gradlew :<module>:dependencies` |
| Build speed | `./gradlew <task> --profile` |
| Failing build | `gradle-troubleshooting` skill |
| Version upgrade | `deprecation-and-migration` skill |

## Checklist

- [ ] Every dependency and plugin version comes from `gradle/libs.versions.toml`.
- [ ] No repository is declared in a module build file.
- [ ] Shared configuration is in a convention plugin, not copied.
- [ ] One JVM toolchain level for all modules.
- [ ] Kotlin, Compose compiler plugin and KSP versions match.
- [ ] Release build type has R8 enabled and `proguard-rules.pro` reviewed.
- [ ] Custom tasks are registered lazily and declare inputs and outputs.
- [ ] No secrets in `gradle.properties` or build files; use `<api-key>` placeholders read from the environment.

## Verification

- `./gradlew help --configuration-cache` proves configuration succeeds and is
  cache compatible.
- `./gradlew :app:assembleDebug` and `./gradlew :app:assembleRelease` prove
  both build types compile and package.
- `./gradlew :<module>:testDebugUnitTest` and, for a plugin,
  `./gradlew -p build-logic test` prove behavior.
- `./gradlew lint` proves no new lint errors.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task <task> --criterion <id> --revision <sha>`
  records sealed evidence.

Report a success only with the command's recorded exit code. Reading build
files is structural evidence; a passing build is verified in Android for that
revision only.

## Stop conditions

- Stop and ask before changing AGP, Gradle or Kotlin major versions.
- Stop when a change would affect every module unless the user asked for a repo-wide change.
- Never hardcode keys, tokens or signing passwords; reference
  `<keystore-password>` from the environment or a local untracked file.
- Never disable R8 or lint to fix a build.

## Report

1. Build files changed, with the reason for each.
2. Catalog entries added or changed.
3. Convention plugins added or changed and the modules that apply them.
4. Verification commands with exit codes, and what was not run.
