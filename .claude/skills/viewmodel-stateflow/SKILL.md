---
name: viewmodel-stateflow
description: Expose Android screen state from a ViewModel with unidirectional data flow, an immutable UiState, StateFlow built with stateIn and SharingStarted.WhileSubscribed(5000), one-off events versus state, MVI intents, reducers and side effects, SavedStateHandle for process death, and collectAsStateWithLifecycle in Compose or repeatOnLifecycle in Views. Use when writing or reviewing a ViewModel, modelling loading, error and content states, handling user actions, choosing between MVVM and MVI, or testing a ViewModel with runTest and Turbine.
argument-hint: "<screen-or-viewmodel>"
allowed-tools: Read Glob Grep
---

# ViewModel and StateFlow

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code.

Give each screen one state holder that turns user intents and data streams
into one immutable state. This skill does not design the composables
(`jetpack-compose`) or the repositories (`room`, `offline-first`).

Covers: viewmodel-stateflow, mvi-architecture.

## Procedure

1. Model the state as one immutable type per screen:

   ```kotlin
   data class <Feature>UiState(
       val isLoading: Boolean = false,
       val items: ImmutableList<ItemUi> = persistentListOf(),
       val errorMessage: String? = null,
   )
   ```

   Use a `sealed interface` (`Loading`, `Content`, `Error`) when states are
   mutually exclusive. Never expose `MutableStateFlow` or mutable collections.
2. Model inputs as intents (MVI) or plain functions (MVVM). For MVI:
   `sealed interface <Feature>Intent`, implemented by
   `data object Refresh : <Feature>Intent` and
   `data class Select(val id: String) : <Feature>Intent`, and one `fun onIntent(intent: <Feature>Intent)`. Keep a pure reducer
   `fun reduce(state: UiState, result: Result): UiState` that is unit-tested
   without coroutines.
3. Build state from streams with `stateIn`:

   ```kotlin
   val uiState: StateFlow<<Feature>UiState> = combine(repository.items(), query) { items, q ->
       <Feature>UiState(items = items.filter { it.matches(q) }.map(::toUi).toImmutableList())
   }.stateIn(
       scope = viewModelScope,
       started = SharingStarted.WhileSubscribed(5_000),
       initialValue = <Feature>UiState(isLoading = true),
   )
   ```

   `WhileSubscribed(5000)` keeps the upstream alive across configuration
   changes and stops it when the screen is gone. For state changed by
   actions, hold a private `MutableStateFlow` and update it with
   `_state.update { it.copy(isLoading = false) }`, which is atomic.
4. Events versus state: anything the UI must render after recreation is
   state. A one-off effect (navigate, show a snackbar) is either state the UI
   consumes and acknowledges (`onMessageShown(id)`), or a
   `Channel<Effect>(Channel.BUFFERED)` exposed with `receiveAsFlow()` and
   collected once. Do not use `SharedFlow(replay = 0)` for effects that must
   not be lost.
5. Survive process death with `SavedStateHandle`: read navigation arguments
   (`savedStateHandle.toRoute<Route>()` with type-safe navigation, or
   `savedStateHandle["<key>"]`), and keep small user input with
   `savedStateHandle.getStateFlow("<key>", "")`. Do not store large lists.
6. Inject dependencies through the constructor (`@HiltViewModel` with
   `@Inject constructor`), including a `CoroutineDispatcher` when the
   ViewModel does CPU work. Launch work in `viewModelScope`; catch expected
   failures and map them to state.
7. Collect in the UI with lifecycle awareness:
   Compose `val state by viewModel.uiState.collectAsStateWithLifecycle()`;
   Views `viewLifecycleOwner.lifecycleScope.launch { repeatOnLifecycle(Lifecycle.State.STARTED) { viewModel.uiState.collect(::render) } }`.
   Pass state down and lambdas up; screens take `state` and `onIntent`.
8. Test with `runTest`, `Dispatchers.setMain(StandardTestDispatcher())` in a
   rule, fake repositories, and Turbine (`viewModel.uiState.test { }`) or
   `backgroundScope.launch { viewModel.uiState.collect() }` so
   `WhileSubscribed` starts.

## Checklist

- [ ] One public `StateFlow<UiState>` per screen; mutable state private.
- [ ] UiState is immutable, with stable collection types.
- [ ] `stateIn` uses `WhileSubscribed(5_000)` and a meaningful initial value.
- [ ] Loading, empty, error and content are all representable.
- [ ] One-off effects cannot be lost or replayed twice.
- [ ] Navigation arguments and small input come from `SavedStateHandle`.
- [ ] UI collects with `collectAsStateWithLifecycle` or `repeatOnLifecycle`.
- [ ] No Android `Context`, View or Compose types inside the ViewModel.
- [ ] Reducer and ViewModel have unit tests.

## Verification

- `./gradlew :<module>:testDebugUnitTest` proves the reducer and ViewModel
  behavior; record the exit code.
- `./gradlew :<module>:connectedDebugAndroidTest` proves the screen renders
  state and survives recreation, on an emulator or device.
- `./gradlew lint` proves lifecycle lint checks such as unsafe collection
  pass.

Reading the code is structural evidence. A passing unit test is not a
device result; report each at its own level.

## Stop conditions

- Stop and ask before converting a whole app from MVVM to MVI; change one
  screen at a time.
- Never collect flows in `init` with `GlobalScope` or without a lifecycle.
- Never hold an Activity, Fragment or View reference in a ViewModel.

## Report

1. Screen, ViewModel and pattern (MVVM or MVI).
2. UiState shape, intents and effects.
3. Changes made, with file and line.
4. Tests added and verification commands with exit codes.
5. What was not run.
