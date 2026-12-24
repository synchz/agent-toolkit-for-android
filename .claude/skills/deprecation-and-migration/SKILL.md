---
name: deprecation-and-migration
description: Plan and run staged Android migrations with a checkpoint commit and a rollback per stage, using the W09 plan. Covers AGP and Gradle upgrades including AGP 9, Kotlin and K2, Compose BOM, Hilt and DI, Room schema versions, targetSdk behavior changes, Play Billing Library upgrades, Java to Kotlin conversion, XML Views to Jetpack Compose, kotlinx.collections.immutable, and moving a Gradle build or plugin to a Kotlin toolchain. Use when replacing deprecated APIs, bumping a major version or answering a Play Console deadline. One major step at a time.
argument-hint: "<migration-kind> <from> <to>"
allowed-tools: Read Glob Grep
---

# Deprecation and staged migration (W09)

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Replace deprecated APIs and move versions forward in small stages, each with
a checkpoint and a rollback. This skill does not fix an unrelated failing
build (`gradle-troubleshooting`) or redesign a screen (`jetpack-compose`).

Covers: deprecation-and-migration, agp-9-upgrade,
kotlin-tooling-agp9-migration, kotlin-tooling-gradle-to-kotlin-toolchain-plugin,
kotlin-tooling-gradle-to-kotlin-toolchain-project,
kotlin-tooling-immutable-collections-0-5-x-migration,
kotlin-tooling-java-to-kotlin, migrate-xml-views-to-jetpack-compose,
play-billing-library-version-upgrade.

## Procedure

1. Profile: `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` gives current versions with file and line.
   Read the current release notes and migration guide of the target; do not
   rely on remembered version facts.
2. Write the migration input and get the plan:

   ```json
   {
     "kind": "room",
     "from": "5",
     "to": "6",
     "modules": [":core:database"],
     "supportedVersions": [3, 4, 5],
     "migrations": [
       {"from": 3, "to": 4, "destructive": false, "approved": true},
       {"from": 4, "to": 5, "destructive": false, "approved": true},
       {"from": 5, "to": 6, "destructive": false, "approved": false}
     ]
   }
   ```

   `kind` is one of `agp`, `gradle`, `kotlin`, `compose`, `hilt`, `room`,
   `targetSdk`, `library`. `supportedVersions` and `migrations` apply to
   `room` only. Run `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W09 --root . --input migration.json`.
3. Establish a green baseline before stage one: the build and tests pass at
   the current versions. Record the commit SHA.
4. Execute one stage at a time, in the plan's order. One major version per
   stage; never bump several majors or several libraries in one stage.
5. After each stage, run the stage's verification, then make a checkpoint
   commit. Rollback of a stage is `git revert <stage-commit>`; never rewrite
   history.

## Migration kinds

- **AGP and Gradle (AGP 9)**: upgrade the Gradle wrapper first
  (`./gradlew wrapper --gradle-version <version>`), then AGP in
  `gradle/libs.versions.toml`. Read the AGP release notes for removed DSL,
  new defaults and the required JDK. For AGP 9, check whether built-in Kotlin
  support replaces the `org.jetbrains.kotlin.android` plugin, move
  `kotlinOptions` to `kotlin { compilerOptions { } }`, and replace removed
  variant APIs with `androidComponents`. Run the AGP Upgrade Assistant output
  as a reference, not as the plan.
- **Kotlin and K2**: bump the Kotlin plugin, the Compose compiler plugin and
  KSP together as one stage, because they must match. Fix new K2 diagnostics;
  move kapt processors to KSP where available as a separate stage.
- **Compose BOM**: bump `platform(libs.androidx.compose.bom)`; fix deprecated
  Material 3 and foundation APIs the compiler reports; rerun screenshot and UI
  tests.
- **Hilt and DI**: bump Hilt, its Gradle plugin and its KSP or kapt processor
  together; check `@HiltViewModel`, `hiltViewModel()` import moves.
- **Room**: bump the version and the schema separately. Each schema change has
  a `Migration(from, to)` or an `@AutoMigration` and a `MigrationTestHelper`
  test. A destructive step needs explicit user approval; see the `room` skill.
- **targetSdk**: read the behavior changes page for the target API: for
  example foreground service types, exact alarm permission, notification
  permission, edge-to-edge, predictive back, implicit intent and
  `PendingIntent` mutability rules. Each behavior change is a checklist row
  with a test or a manual check.
- **Library (Play Billing)**: read the Play Billing release notes and the
  Play Console deprecation date. Replace removed APIs (for example the move
  from SKU details to `ProductDetails` and `queryProductDetailsAsync`), keep
  `enablePendingPurchases` configured as the version requires, acknowledge or
  consume every purchase, and test with license testers on a test track.
- **Library (kotlinx.collections.immutable)**: follow the library's
  migration notes; replace deprecated builders and extension functions the
  compiler flags, and keep `ImmutableList` in public UI state types.
- **Java to Kotlin**: convert one class per stage, smallest leaf classes
  first. Fix platform types with explicit nullability, replace static utility
  classes with top-level functions or `object`, keep `@JvmStatic`,
  `@JvmOverloads` and `@JvmField` where Java callers remain, and keep
  behavior identical; refactor in a later stage.
- **XML Views to Compose**: migrate bottom-up, one screen or component per
  stage. Host Compose in Views with `ComposeView` and
  `ViewCompositionStrategy.DisposeOnViewTreeLifecycleDestroyed`; host
  remaining Views in Compose with `AndroidView`. Reuse the existing ViewModel
  and theme bridge, keep resource ids used by tests until the tests move, and
  migrate only when the user asks.
- **Gradle to a Kotlin toolchain**: port one plugin at a time; list each
  Gradle plugin, its inputs and outputs, and its equivalent in the target
  toolchain's current documentation. Migrate a whole project module by module
  and keep the Gradle build working until each module builds and tests the
  same way under the new toolchain.

## Checklist

- [ ] Baseline green and its SHA recorded before stage one.
- [ ] One major step per stage; each stage has a checkpoint commit.
- [ ] Rollback for each stage named (`git revert <stage-commit>`).
- [ ] Release notes and migration guide read for every target version.
- [ ] Deprecation warnings counted before and after.
- [ ] Room: every version pair has a migration and a test; destructive steps approved.
- [ ] targetSdk: every behavior change has a test or a named manual check.

## Verification

- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W09 --root . --input migration.json` proves the plan is
  consistent (stages, checkpoints, Room approvals); it is structural only.
- Per stage: `./gradlew :app:assembleDebug`, `./gradlew :<module>:testDebugUnitTest`,
  `./gradlew lint`.
- Room and UI stages: `./gradlew :<module>:connectedDebugAndroidTest` on an
  emulator or device.
- Final: `./gradlew :app:assembleRelease` proves R8 still passes.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task <task> --criterion <id> --revision <sha>`
  seals evidence per stage.

A stage is done only when its commands ran with recorded exit code 0. Never
report a device or Play result from a host build.

## Stop conditions

- Stop when a stage fails twice; revert the stage and report.
- Stop and ask before any destructive Room migration or
  `fallbackToDestructiveMigration`; never delete user data silently.
- Never combine several majors in one stage or skip the baseline.
- Never disable tests or lint checks to pass a stage.

## Report

1. Migration kind, from, to, modules and the W09 plan summary.
2. Stages: change, checkpoint SHA, rollback command, verification exit codes.
3. Behavior changes and how each was tested.
4. Remaining deprecations, what was not run and open risks.
