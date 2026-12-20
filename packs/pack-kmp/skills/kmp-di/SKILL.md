---
name: kmp-di
description: Configure dependency injection across Kotlin Multiplatform targets with Koin modules in commonMain, platform modules through expect/actual or parameters, coexistence with Hilt in the Android app, and module verification in tests. Use when wiring shared repositories and state holders for Android and iOS, starting Koin from an Android Application and from Swift, bridging Koin and Hilt, or fixing missing definitions across targets. Part of the optional pack-kmp.
argument-hint: "<shared-module>"
allowed-tools: Read Glob Grep
---

# KMP dependency injection

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-kmp` pack, which is off by default
and is enabled with `aat packs enable pack-kmp --root .`. It wires dependency
injection for shared Kotlin code. Android-only Hilt wiring belongs to the core
`hilt-di` skill; this skill covers only the boundary between Hilt and shared
code.

Covers: kmp-di.

Pack isolation (W14): build outputs stay under `build/` of the shared module;
Kotlin/Native caches stay in
`build/aat-packs/pack-kmp/konan-cache` (set `KONAN_DATA_DIR`). Never read or ask for Apple signing
material, the Android keystore or `local.properties` secrets. Do not bind
secrets into a DI graph as literals.

## Procedure

1. Read the shared module's `build.gradle.kts` and `gradle/libs.versions.toml`.
   Note whether Koin (`io.insert-koin:koin-core`) is already used and whether
   the Android app uses Hilt. Do not introduce a second framework in shared
   code if one is already there.
2. Shared module in `commonMain`:

   ```kotlin
   val sharedModule = module {
       single<HttpClient> { createHttpClient(get()) }
       single<<Feature>Repository> { Default<Feature>Repository(get(), get()) }
       factory { <Feature>StateHolder(get()) }
   }
   ```

   Use `single` for stateful shared services, `factory` for per-screen
   state holders. Constructor injection only; no service locator calls
   inside business classes.
3. Platform module: declare `expect val platformModule: Module` in
   `commonMain` and provide the `actual` in `androidMain` (SQLDelight
   `AndroidSqliteDriver` with `androidContext()`, Ktor `OkHttp` engine) and
   `iosMain` (`NativeSqliteDriver`, `Darwin` engine). Alternatively pass
   platform objects as parameters to an `initKoin(platform: Module)` function.
4. Start Koin once per process:
   - Android: in `Application.onCreate`, `startKoin { androidContext(this@<App>); modules(sharedModule, platformModule) }`.
   - iOS: export `fun doInitKoin()` (or a helper object) from `iosMain` and
     call it from the Swift `App` initializer. Expose typed getters such as
     `fun <feature>StateHolder(): <Feature>StateHolder = KoinPlatform.getKoin().get()`
     so Swift does not use Koin generics.
5. Coexistence with Hilt in the Android app: keep Hilt for Android classes.
   Provide shared objects to Hilt from a `@Module @InstallIn(SingletonComponent::class)`
   whose `@Provides` functions fetch them from Koin, so each object has one
   owner. Hilt injects the `Application` fields inside `super.onCreate()`,
   so call `startKoin` before `super.onCreate()` or make those `@Provides`
   resolve lazily (`Lazy<T>` or `Provider<T>`). Never create the same
   singleton in both graphs.
6. Android `ViewModel`: wrap the shared state holder in an Android
   `ViewModel` (with `@HiltViewModel` or Koin `viewModel { }`) that calls
   `stateHolder.clear()` in `onCleared()`.
7. Tests: in a JVM or Android host test, verify the graph. Koin offers
   `Module.verify()` (koin-test, JVM) and the older `checkModules`; check the
   current Koin documentation for which applies to the version in the
   catalog. Replace platform modules with fakes in `commonTest` using
   `startKoin { modules(sharedModule, testPlatformModule) }` and
   `stopKoin()` in `@AfterTest`.

## Checklist

- [ ] One DI framework in shared code; Hilt limited to the Android app.
- [ ] Every shared object has exactly one owning graph.
- [ ] Platform module supplied per target; no Android types in `commonMain`.
- [ ] Koin started exactly once on Android and on iOS.
- [ ] Swift sees typed getters, not Koin generics.
- [ ] Graph verified in a test; fakes used for platform modules.
- [ ] No secrets or keys bound as literals.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :shared:allTests` - shared module graph and unit tests.
- `./gradlew :app:testDebugUnitTest` - Android tests, including Hilt
  bridging modules.
- `./gradlew :app:assembleDebug` - Hilt code generation and the app build.
- `./gradlew :shared:linkDebugFrameworkIosSimulatorArm64` - the iOS
  framework exports the getters (macOS host only; report BLOCKED elsewhere).
- `aat workflow-plan W14 --root .` - pack isolation holds.

A verified graph in a host test is not proof the app starts. Record which of
structurally valid, exercised in Claude and verified in Android was reached.

## Stop conditions

- Stop and ask before replacing Hilt in the Android app; that is a
  migration for the `deprecation-and-migration` skill.
- Stop when two graphs would own the same singleton.
- Never use a global mutable service locator from Swift UI code paths.
- Never upgrade Koin and Kotlin in the same step.

## Report

1. Framework found and files read.
2. Module table: module, source set, definitions, scope.
3. Startup on Android and iOS.
4. Hilt boundary, if any.
5. Findings with `path:line` and fixes.
6. Commands run with exit codes, and what was not run.
