---
name: jetpack-compose
description: Build or change declarative Android screens with Jetpack Compose and Material 3 using the project's theme, components and state holders. Use when writing composables, previews, state hoisting, theming or Compose navigation for a screen. It keeps composables stateless where possible, uses design tokens, and adds semantics for tests and accessibility. It does not migrate XML screens unless asked.
argument-hint: "<screen-or-component>"
allowed-tools: Read Glob Grep
---

# Jetpack Compose screens

Arguments supplied with this invocation: `$ARGUMENTS`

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
  catalog's motion durations and easings.
- Provide previews for each required state (loading, empty, success, error,
  offline) and for dark theme and a large font scale.
- Do not convert an XML screen to Compose unless the user asked for that
  migration.

## Checks to hand back

List the composables, previews and tests changed, the Compose UI tests to run
(`createComposeRule` or `createAndroidComposeRule`), and that `aat ui-test`
judges the interaction and accessibility gates. Do not claim anything ran.
