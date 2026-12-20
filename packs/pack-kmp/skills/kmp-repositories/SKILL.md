---
name: kmp-repositories
description: Build Kotlin Multiplatform repositories and data access in commonMain with SQLDelight drivers per platform, a shared Ktor client with a per-platform engine, and shared coroutines and Flow exposed to Swift through SKIE or wrappers, with correct dispatchers and cancellation from iOS. Use when sharing a repository, database, network client or coroutine API between Android and iOS, choosing an HTTP engine or SQL driver per target, or when Swift callers cannot cancel or observe a Flow. Part of the optional pack-kmp.
argument-hint: "<shared-module-or-repository>"
allowed-tools: Read Glob Grep
---

# KMP repositories, networking and shared coroutines

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-kmp` pack, which is off by default
and is enabled with `aat packs enable pack-kmp --root .`. It designs and
reviews shared data access in a KMP module. It does not decide which code is
shared (see the `kmp-architect` agent) and does not cover Android-only Room or
Retrofit (see the core `room` and `networking` skills).

Covers: kmp-repositories, kmp-networking, shared-coroutines.

Pack isolation (W14): build outputs stay under `build/` of the shared module;
Kotlin/Native caches stay in
`build/aat-packs/pack-kmp/konan-cache` (set `KONAN_DATA_DIR`). Never read or ask for
Apple signing material, the Android keystore or `local.properties` secrets.
Base URLs and API keys come from the app's existing configuration, never
from literals in `commonMain`.

## Procedure

1. Read the shared module's `build.gradle.kts` and `gradle/libs.versions.toml`.
   List targets and the source sets present.
2. Repository contract (kmp-repositories): declare the interface in
   `commonMain` returning domain types, `Flow<T>` for observed data and
   `suspend` functions or `Result<T>` for one-shot calls. Keep DTOs and
   database rows internal to the data package; map them at the boundary.
3. Persistence with SQLDelight: put `.sq` files under
   `src/commonMain/sqldelight/<package>/`, configure
   `sqldelight { databases { create("<Name>Database") { packageName.set("com.example.<app>.db") } } }`.
   Provide the driver per platform behind a factory:
   - `androidMain`: `AndroidSqliteDriver(<Name>Database.Schema, context, "<name>.db")`
     from `app.cash.sqldelight:android-driver`.
   - `iosMain`: `NativeSqliteDriver(<Name>Database.Schema, "<name>.db")` from
     `app.cash.sqldelight:native-driver`.
   - `jvmMain` or tests: `JdbcSqliteDriver(JdbcSqliteDriver.IN_MEMORY)` from
     `app.cash.sqldelight:sqlite-driver`, then `Schema.create(driver)`.
   Observe queries with the coroutines extensions:
   `queries.selectAll().asFlow().mapToList(ioDispatcher)`.
   Migrations are `.sqm` files numbered from 1; enable `verifyMigrations`.
4. Networking (kmp-networking): one `HttpClient` built in `commonMain` with
   `install(ContentNegotiation) { json(Json { ignoreUnknownKeys = true }) }`,
   `install(HttpTimeout)` and `expectSuccess = true` where errors are mapped.
   Pass the engine from each platform:
   - `androidMain`: `OkHttp` (`ktor-client-okhttp`) or `Android`
     (`ktor-client-android`).
   - `iosMain`: `Darwin` (`ktor-client-darwin`), configured through
     `engine { configureRequest { } }`; it follows the system TLS settings.
   - tests: `MockEngine` from `ktor-client-mock`.
   Map `ClientRequestException`, `ServerResponseException` and IO errors to a
   sealed error type in the repository, never to platform exceptions.
5. Dispatchers (shared-coroutines): inject a `CoroutineDispatcher` for IO into
   repositories instead of hardcoding it, so tests can pass a
   `StandardTestDispatcher`. `Dispatchers.IO` is available from common code
   in recent kotlinx.coroutines releases; check the release notes for the
   version in the catalog. Never block the iOS main thread; never use
   `runBlocking` in shared production code.
6. Scopes: shared state holders own a `CoroutineScope(SupervisorJob() + Dispatchers.Main)`
   and expose `close()`/`clear()` so Android (from `ViewModel.onCleared`) and
   iOS (from `deinit` or view disappearance) cancel it.
7. Exposing to Swift:
   - With SKIE: suspend functions become Swift `async` functions and `Flow`
     becomes an `AsyncSequence`; cancelling the Swift `Task` cancels the
     coroutine. Sealed classes become exhaustive Swift enums via `onEnum(of:)`.
   - With KMP-NativeCoroutines: annotate with `@NativeCoroutines` and use its
     Swift `asyncFunction`/`asyncSequence` helpers.
   - Without either: wrap a `Flow` in a class with `fun watch(block: (T) -> Unit): Closeable`
     that launches in the owned scope and returns a handle Swift calls
     `close()` on. Plain exported suspend functions cannot be cancelled from
     Swift; document that limitation.
   Check the current SKIE and Kotlin release notes for supported versions.
8. Tests in `commonTest` with `kotlinx-coroutines-test` (`runTest`), an
   in-memory SQLDelight driver on JVM/Android host tests and `MockEngine`.

## Checklist

- [ ] Repository interface in `commonMain`; no platform types in signatures.
- [ ] One SQLDelight driver per platform behind a factory; migrations verified.
- [ ] One Ktor engine per platform; `MockEngine` in tests.
- [ ] IO dispatcher injected; no `runBlocking`, no main-thread blocking on iOS.
- [ ] Every Flow exposed to Swift has a cancellation path.
- [ ] Errors mapped to a shared sealed type.
- [ ] No keys or base URLs hardcoded in `commonMain`.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :shared:allTests` - common tests on every host-runnable target.
- `./gradlew :shared:testDebugUnitTest` - Android host tests.
- `./gradlew :shared:iosSimulatorArm64Test` - iOS tests (macOS host only;
  report BLOCKED elsewhere).
- `./gradlew :shared:verifySqlDelightMigration` when migrations exist (task
  name depends on the database name; check `./gradlew :shared:tasks`).
- `aat workflow-plan W14 --root .` - pack isolation holds.

Structurally valid, exercised in Claude and verified in Android are separate
levels. A green host test run does not prove the iOS app works.

## Stop conditions

- Stop and ask before changing a database schema without a migration, or
  before deleting or recreating a user database.
- Never disable TLS validation in any engine, not even for debugging.
- Never commit keys; never move secrets into shared code.
- Upgrade Kotlin, Ktor, SQLDelight or SKIE one at a time through the
  `deprecation-and-migration` skill.

## Report

1. Module and targets inspected, files read.
2. Repository contracts and their source sets.
3. Driver and engine per platform.
4. Coroutine and Swift exposure plan, including cancellation.
5. Findings with `path:line` and fixes.
6. Commands run with exit codes, and what was not run.
