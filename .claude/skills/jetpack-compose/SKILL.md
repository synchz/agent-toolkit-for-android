---
name: jetpack-compose
description: Build or change declarative Android screens with Jetpack Compose and Material 3 using the project's theme, components and state holders. Use when writing composables, previews, state hoisting, theming or Compose navigation for a screen. It keeps composables stateless where possible, uses design tokens, and adds semantics for tests and accessibility. It does not migrate XML screens unless asked.
argument-hint: "<screen-or-component>"
allowed-tools: Read Glob Grep
---

# Jetpack Compose screens

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Apply these rules to Compose code for a screen or component. For a screen
built from a design, start from a ready screen contract (`ui-from-image`
skill) and the plan of the `android-ui-engineering` skill.

## Rules

- Split each screen into a stateful route composable that collects state from
  the state holder (`collectAsStateWithLifecycle` when the project uses it)
  and a stateless screen composable that takes immutable UI state and event
  lambdas. Previews and tests use the stateless one.
- Hoist state. A composable owns only transient UI state, kept with
  `remember` or `rememberSaveable` when it must survive configuration change.
- Read colors, typography and shapes from `MaterialTheme` or the project's
  own theme object; take spacing from the project's tokens. No literal that
  the screen contract left as an open decision.
- Pass `Modifier` as the first optional parameter and apply it to the root.
- Give interactive elements `Modifier.semantics` or a test tag only where the
  text or content description does not identify them; tests should find
  nodes the way users do.
- Every clickable element has a real `onClick`, a content description or
  visible label, `Modifier.minimumInteractiveComponentSize()` or an equal
  48 dp target, and a role when it is not a standard component.
- Respect reduced motion: read the animator duration scale or the project's
  motion setting and end animations at once when motion is reduced. Use the
  catalog's motion durations and easings; see
  [references/motion-tokens.md](references/motion-tokens.md).
- Provide previews for each required state (loading, empty, success, error,
  offline) and for dark theme and a large font scale.
- Do not convert an XML screen to Compose unless the user asked for that
  migration.

## Checks to hand back

List the composables, previews and tests changed, the Compose UI tests to run
(`createComposeRule` or `createAndroidComposeRule`), and that `python3 -I -B <toolkit>/scripts/aat.py ui-test`
judges the interaction and accessibility gates. Do not claim anything ran.

## State, effects, components, motion and focus

Covers: compose-state-and-effects, compose-best-practices,
compose-component-design, compose-animations, compose-focus-navigation.

- **State and effects.** Read state as late as possible (pass lambdas such as
  `{ offset }` to layout modifiers). Use `LaunchedEffect(key)` for suspend
  work tied to a key, `DisposableEffect` for listeners that need cleanup,
  `rememberUpdatedState` for a callback read inside a long-lived effect,
  `derivedStateOf` only when a derived value changes less often than its
  inputs, and `snapshotFlow` to turn state into a Flow. Never launch a
  coroutine or write state during composition.
- **Structure.** Keep composables small and named for what they show. Keep
  UI state classes flat and immutable (`val` properties); under strong
  skipping do not add `@Stable`, `@Immutable` or `ImmutableList` to models
  that hold collections (see `jetpack-compose-performance`). Give lazy list
  items a stable, unique and saveable `key` (an `Int`, `Long` or `String` id
  from the data; the index is not a stable identity), and a `contentType`
  where item structures differ.
- **Component API.** A reusable component takes `modifier: Modifier =
  Modifier` first among optional parameters, slot lambdas
  (`content: @Composable () -> Unit`) for flexible content, explicit
  `enabled`, `colors` and `contentPadding` parameters with defaults in a
  `<Component>Defaults` object, and no state holder or ViewModel parameter.
- **Animations.** Prefer `animate*AsState` for one value, `updateTransition`
  for several values driven by one state, `AnimatedVisibility` and
  `AnimatedContent` for enter and exit, and `Animatable` for gesture-driven
  motion. Use the catalog's durations and easings
  ([references/motion-tokens.md](references/motion-tokens.md)) and honor
  reduced motion.
- **Focus and directional navigation.** Use `FocusRequester` with
  `Modifier.focusRequester`, `focusProperties { next = ...; down = ... }` and
  `Modifier.focusGroup()` for keyboard and D-pad order; request focus from a
  `LaunchedEffect`, never during composition; make every focusable element
  show a visible focus indication.

Checklist:

- [ ] No state write or coroutine launch in composition
- [ ] Lazy items have stable, unique, saveable keys (not the index)
- [ ] Reusable components expose `modifier` and slot parameters
- [ ] Each animation has a reduced-motion path
- [ ] Keyboard and D-pad order checked with a hardware keyboard or emulator

Verification: run `./gradlew :<module>:testDebugUnitTest` and the Compose UI
tests (`./gradlew :<module>:connectedDebugAndroidTest`). When the Android CLI
is installed, `android preview list :<module>` and
`android preview render :<module> --fqn=<fqn> --component-tree` render the
previews on the host as a quick check (see `android-cli`); that is host
rendered evidence, not a device run. When recomposition or jank is the
concern, use the `jetpack-compose-performance` skill for the code audit and
`performance-optimization` for the measurement. Record exit codes; do not
claim a run that did not happen.
