---
name: expect-actual
description: Bridge common Kotlin Multiplatform code to Android and other platform implementations with expect and actual declarations, decide when an interface with dependency injection is the better choice, and define shared data models in commonMain with kotlinx.serialization and no platform types. Use when shared code needs a platform API (time, UUID, file system, logging, settings), when adding a model used by Android and other targets, or when reviewing a KMP module's source sets. It covers the Android side of shared code only.
argument-hint: "<declaration-or-model>"
allowed-tools: Read Glob Grep
---

# expect and actual, shared models

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Connect common code to platform code and keep shared models portable. This
skill covers the Android side and the common contract. Project setup for
other targets, their platform integration and publishing are outside this
toolkit, which covers Android only.

Covers: expect-actual, shared-models.

## Choosing the mechanism

| Need | Prefer |
|---|---|
| A small platform function or value (current time source, random UUID, platform name) | `expect fun` or `expect val` with an `actual` per target |
| A platform type alias for an existing class | `expect class` with `actual typealias` |
| A service with state, several methods, or one that tests must fake | `interface` in `commonMain`, implementations in platform source sets, bound with DI |
| A library already offers it (kotlinx-datetime, kotlinx-io, Okio) | Use the library; no new declaration |

Interfaces with DI are easier to fake and evolve; use `expect` only where an
interface adds nothing.

## Procedure

1. Read the KMP module build file: the `kotlin { }` targets
   (`androidTarget()` or the Android KMP library plugin, `jvm()`, iOS
   targets), source sets (`commonMain`, `androidMain`, `iosMain`) and
   dependencies in `gradle/libs.versions.toml`.
2. Write the `expect` declaration in `commonMain` with KDoc stating the
   contract. Provide an `actual` in every target's source set with the same
   package and signature; the Android `actual` lives in `androidMain`.
3. Keep `expect` declarations minimal: functions or simple classes, no
   platform types in their signatures. `expect class` with constructors and
   members is still flagged in some Kotlin versions; check the current
   Kotlin release notes and the required opt-in flag.
4. For services, declare `interface <Name>` in `commonMain`, implement
   `Android<Name>` in `androidMain` with `Context` passed in through DI, and
   provide a fake in `commonTest`.
5. Shared models: put them in `commonMain` as `@Serializable data class`
   with `val` properties. Use Kotlin types only: `String`, numbers,
   `kotlinx.datetime.Instant`, enums, `List`, nullable fields with defaults.
   Never use `android.*`, `java.*` (for example `java.util.Date`,
   `java.io.File`) or `Parcelable` in shared models; map to platform types at
   the edge.
6. Serialization: configure one `Json { ignoreUnknownKeys = true }` instance,
   name fields with `@SerialName`, give new fields defaults so old payloads
   decode, and version payloads when shape changes.
7. Keep domain models separate from transport and database models when
   their lifecycles differ; write mappers in the module that owns each edge.
8. Test common code in `commonTest` with `kotlin.test`, and Android
   `actual` code in `androidUnitTest` or `androidInstrumentedTest`.

## Checklist

- [ ] Each `expect` has an `actual` for every declared target.
- [ ] An interface with DI was considered and rejected for a reason.
- [ ] No platform types in `commonMain` signatures or models.
- [ ] Shared models are `@Serializable`, immutable, with defaults for new
      fields.
- [ ] Fakes exist in `commonTest` for platform services.
- [ ] Common and Android tests both run.

## Verification

Record the exit code of each command:

- `./gradlew :<module>:compileKotlinMetadata` or the module's common compile
  task proves `commonMain` has no platform references.
- `./gradlew :<module>:allTests` or `:<module>:testDebugUnitTest` (task
  names depend on targets and plugin) proves common and Android tests.
- `./gradlew :app:assembleDebug` proves the Android app links the module.
- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W14 --root .` checks isolation of enabled packs.

Building other targets such as iOS needs their toolchain; report those as
not run when it is missing.

## Stop conditions

- Stop and ask before changing a serialized field name that stored or
  transmitted data uses.
- Never put Android types into `commonMain` to make a build pass.
- Never add a target to the module without the owner's approval.

## Report

1. Module, targets and source sets read.
2. Declarations added or reviewed, with the mechanism and reason.
3. Shared models and serialization choices.
4. Commands run with exit codes, and targets not built.
