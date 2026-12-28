---
name: coroutines-patterns
description: Write and review Kotlin coroutines and Flow in Android code with structured concurrency, the right scope (viewModelScope, lifecycleScope, an injected application scope), injected dispatchers, cooperative cancellation, exception handling with CoroutineExceptionHandler and supervisorScope, Flow operators, cold versus hot flows (StateFlow, SharedFlow, shareIn), main-safe networking calls and tests with runTest and test dispatchers. Use when adding asynchronous work or network calls, fixing leaks, races, swallowed cancellation or flaky coroutine tests, or choosing how to combine streams.
argument-hint: "<class-or-concurrency-problem>"
allowed-tools: Read Glob Grep
---

# Coroutines and Flow

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code.

Keep asynchronous Kotlin work scoped, cancellable, main-safe and testable.
This skill does not choose a background mechanism that outlives the process
(`android-background-work`) or design an HTTP client (`networking`); it sets
the coroutine rules those follow.

Covers: coroutines-patterns, concurrency-networking, coroutines-flow,
kotlin-concurrency-and-flow.

## Procedure

1. Pick the scope by lifetime, never `GlobalScope`:
   - UI-bound work: `viewModelScope` in a ViewModel,
     `viewLifecycleOwner.lifecycleScope` with `repeatOnLifecycle` in a Fragment.
   - Work that must finish after the screen closes but not after the process
     dies: an application `CoroutineScope(SupervisorJob() + dispatcher)`
     provided by DI with a qualifier such as `@ApplicationScope`.
   - Work that must survive the process: WorkManager, see
     `android-background-work`.
2. Inject dispatchers. Provide `@IoDispatcher` and `@DefaultDispatcher`
   `CoroutineDispatcher` bindings and pass them to repositories and data
   sources. Never hardcode `Dispatchers.IO` in a class you test.
3. Make suspend functions main-safe: the function that does blocking I/O
   switches with `withContext(ioDispatcher) { }`; callers never wrap it again.
   Retrofit and Room suspend functions are already main-safe.
4. Concurrency inside a function: `coroutineScope { val a = async { }; val b = async { }; combine(a.await(), b.await()) }`.
   A failure cancels siblings. Use `supervisorScope` when children fail
   independently, and handle each child's failure.
5. Cancellation is cooperative: loops call `ensureActive()` or `yield()`;
   blocking calls use cancellable APIs. Never catch `CancellationException`
   without rethrowing; `catch (e: Exception)` around a suspend call must
   rethrow it, or catch narrower types. Use `withTimeout` or
   `withTimeoutOrNull` for deadlines. Cleanup in `finally` that suspends
   needs `withContext(NonCancellable)`.
6. Exceptions: `launch` propagates to the parent and then to a
   `CoroutineExceptionHandler` installed on the root scope; `async` holds the
   exception until `await`. Map expected failures (`IOException`,
   `HttpException`) to a typed `Result` at the repository boundary.
7. Flow basics:
   - Flows are cold; each collector runs the producer. Use `flowOn(dispatcher)`
     to move upstream work, not `withContext` inside `flow { }`.
   - Operators: `map`, `filter`, `distinctUntilChanged`, `debounce` for input,
     `flatMapLatest` to cancel stale work, `combine` for latest values,
     `zip` for pairs, `catch` before terminal operators, `onStart`,
     `retryWhen` with a bounded backoff, `conflate` or `buffer` for slow
     collectors.
   - Hot flows: `StateFlow` for state with a current value, `SharedFlow` for
     broadcasts. Share a cold flow with `stateIn` or `shareIn` and a
     `SharingStarted` policy (`WhileSubscribed(5_000)` for UI).
   - Bridge callbacks with `callbackFlow { awaitClose { unregister() } }`.
8. Shared mutable state: confine it to one coroutine, use `MutableStateFlow.update`,
   or guard it with `Mutex.withLock`; avoid `synchronized` around suspend
   calls.
9. Networking concurrency: limit parallel requests with
   `Semaphore.withPermit` or `limitedParallelism`; cancel in-flight requests
   by cancelling their scope; never block the main thread on a response.
10. Test with `kotlinx-coroutines-test`: `runTest { }`, inject
    `StandardTestDispatcher(testScheduler)` and call `advanceUntilIdle()`, or
    `UnconfinedTestDispatcher` for eager collection; replace `Dispatchers.Main`
    with `Dispatchers.setMain` in a JUnit rule; use Turbine `flow.test { awaitItem() }`
    for flows; use virtual time for delays and timeouts.

## Checklist

- [ ] No `GlobalScope`, no `runBlocking` outside tests and `main` functions.
- [ ] Dispatchers are injected, not hardcoded.
- [ ] Suspend functions are main-safe.
- [ ] `CancellationException` is never swallowed.
- [ ] Parallel work uses `coroutineScope` or `supervisorScope` deliberately.
- [ ] Flows use `flowOn`, not `withContext`, to change upstream context.
- [ ] UI collects with lifecycle awareness.
- [ ] Shared mutable state is confined or guarded.
- [ ] Tests use `runTest` and test dispatchers, not `Thread.sleep`.

## Verification

- `./gradlew :<module>:testDebugUnitTest` proves coroutine and flow behavior
  under virtual time; record the exit code.
- `./gradlew lint` proves coroutine lint checks pass.
- `./gradlew :<module>:connectedDebugAndroidTest` proves lifecycle collection
  on an emulator or device.
- Enable `StrictMode` in a debug build to catch main-thread I/O during a
  manual run; report it as a manual check.

A reviewed diff is structural evidence; only a run test with exit code 0 is
a test result.

## Stop conditions

- Stop and ask before changing a public suspend or Flow API used by other
  modules.
- Never fix a race with `delay`; find the ordering.
- Never catch `Throwable` around suspend code.

## Report

1. Code reviewed or changed, with file and line.
2. Findings: scope, dispatcher, cancellation, exception and flow issues.
3. Fixes applied and why.
4. Tests added and verification commands with exit codes.
5. What was not run.
