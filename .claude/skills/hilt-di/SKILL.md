---
name: hilt-di
description: Wire Android dependency injection with Hilt (@HiltAndroidApp, @AndroidEntryPoint, @HiltViewModel, @Module with @Binds and @Provides, @InstallIn components, scopes, qualifiers, KSP setup) and replace bindings in tests with @TestInstallIn and HiltAndroidRule, or configure Koin modules (single, factory, viewModel, scopes) and verify them with checkModules or verify. Use when adding or reviewing DI, fixing missing binding or duplicate binding errors, choosing a scope, or migrating kapt to KSP.
argument-hint: "<module-or-binding>"
allowed-tools: Read Glob Grep
---

# Dependency injection with Hilt or Koin

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Set up and review dependency injection in the framework the project already
uses. Do not migrate between Hilt and Koin unless the user asks; a migration
goes through `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W09`. This skill does not decide module
boundaries (see `modularization` and `android-select-architecture`).

Covers: hilt-di, koin-patterns.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` and grep `gradle/libs.versions.toml` and the
   module `build.gradle.kts` files for `hilt`, `dagger`, `koin`, `ksp` and
   `kapt`. Use the framework found. If both appear, report it and ask.
2. Hilt setup:
   - Apply `com.google.dagger.hilt.android` and `com.google.devtools.ksp`
     plugins; add `hilt-android` and `ksp(libs.hilt.compiler)`. Prefer KSP
     over kapt; the Hilt and KSP versions must be compatible with the
     Kotlin version, so check the current release notes.
   - Annotate the `Application` subclass with `@HiltAndroidApp` and register
     it in `AndroidManifest.xml`.
   - Annotate activities and fragments with `@AndroidEntryPoint`; a fragment's
     host activity must also be annotated.
   - Annotate view models with `@HiltViewModel` and `@Inject constructor`;
     obtain them with `hiltViewModel()` in Compose (`hilt-navigation-compose`)
     or `by viewModels()`.
3. Bindings:
   - Constructor injection (`@Inject constructor`) first.
   - `@Binds` in an `abstract` module to bind an interface to its
     implementation; `@Provides` in an `object` module for third-party types
     such as `Retrofit`, `OkHttpClient` or a Room database.
   - `@InstallIn(SingletonComponent::class)` for app-wide,
     `ViewModelComponent` for view model scoped, `ActivityRetainedComponent`
     or `ActivityComponent` only when needed.
   - Scope annotation must match the component: `@Singleton`,
     `@ViewModelScoped`, `@ActivityRetainedScoped`. Unscoped is the default;
     scope only what holds state or is expensive.
   - Distinguish same-type bindings with qualifiers: `@Qualifier annotation
     class IoDispatcher`, or `@Named` as a last resort.
   - Use `@AssistedInject` with `@AssistedFactory` for runtime parameters and
     `@HiltWorker` for WorkManager workers.
   - Use `@EntryPoint` only for classes Hilt cannot inject, such as a
     `ContentProvider`.
4. Hilt tests:
   - Add `hilt-android-testing` and `kspAndroidTest(libs.hilt.compiler)`
     (and `kspTest` for Robolectric).
   - Use a custom runner that returns `HiltTestApplication` and set it as
     `testInstrumentationRunner`.
   - Annotate the test with `@HiltAndroidTest`, add
     `@get:Rule val hiltRule = HiltAndroidRule(this)` with the lowest
     `order`, and call `hiltRule.inject()`.
   - Replace production modules for all tests with
     `@TestInstallIn(components = [SingletonComponent::class], replaces = [NetworkModule::class])`,
     or per test with `@UninstallModules` plus `@BindValue`.
5. Koin setup:
   - `startKoin { androidLogger(); androidContext(this@App); modules(appModule) }`
     in `Application.onCreate`.
   - Declare `val dataModule = module { single<Repo> { RepoImpl(get()) };
     factory { Mapper() }; viewModel { <Feature>ViewModel(get(), get()) } }`,
     or `singleOf(::RepoImpl) { bind<Repo>() }` and `viewModelOf(::<Feature>ViewModel)`.
   - `single` is one instance per Koin container; `factory` is new on each
     request; `viewModel` ties to the Android view model lifecycle.
   - Use `named("io")` qualifiers for same-type definitions and
     `scope<<Feature>Activity> { scoped { ... } }` for scoped instances.
   - Obtain with `koinViewModel()` in Compose or `by viewModel()`.
6. Koin tests:
   - Verify the graph in a unit test: `appModule.verify()` (koin-test,
     JVM) or `checkModules { }` inside `koinApplication` for older APIs;
     check which one the project's Koin version supports.
   - Replace definitions with `loadKoinModules(module { single<Repo> { FakeRepo() } })`
     or `KoinTestRule`, and `stopKoin()` after each test.
7. Read compile errors such as `[Dagger/MissingBinding]` and
   `[Dagger/DuplicateBindings]` from the first error line; fix the binding,
   not the consumer.

## Checklist

- [ ] One DI framework per app, matching what the project uses.
- [ ] Interfaces are bound with `@Binds` or `bind<...>()`, not exposed
      implementations.
- [ ] Each scope matches its component; nothing heavier than needed is
      `@Singleton`.
- [ ] Same-type bindings use qualifiers.
- [ ] No `Context` of an activity held by a singleton; use
      `@ApplicationContext`.
- [ ] KSP is used instead of kapt when the processor supports it.
- [ ] Tests replace network and database bindings with fakes.
- [ ] Koin graphs are checked with `verify` or `checkModules` in a unit test.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew :app:kspDebugKotlin` (or `:app:compileDebugKotlin`) proves the
  Hilt graph compiles; missing bindings fail here.
- `./gradlew :<module>:testDebugUnitTest` proves Koin `verify` tests and
  Robolectric Hilt tests pass.
- `./gradlew :app:connectedDebugAndroidTest` proves `@HiltAndroidTest`
  instrumented tests pass on an emulator or device; say which.
- On failure, run `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W08 --root . --log <build-log.txt>`.

A compiled graph is not runtime proof for Koin; only a test or app run
shows it resolves.

## Stop conditions

- Stop and ask before switching frameworks or moving kapt to KSP across many
  modules at once; plan it with `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W09`.
- Never bump Hilt, Dagger or Koin by several major versions in one step.
- Never inject secrets as literals in a module; read them from build
  configuration supplied by the environment.

## Report

1. Framework and versions found, with file and line.
2. Bindings added or changed, with component and scope.
3. Test replacements added.
4. Commands run with exit codes, and what was not run.
5. Open risks: scope leaks, missing qualifiers, kapt remaining.
