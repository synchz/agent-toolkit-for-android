---
name: navigation
description: Configure Android navigation, Navigation Compose with type-safe serializable routes and arguments, Navigation 3 with an app-owned back stack, back handling and predictive back gestures, and deep links with verified Android App Links using assetlinks.json and autoVerify. Use when adding a destination, passing arguments between screens, choosing between Navigation Compose and Navigation 3, handling the back gesture, or routing incoming links and notifications to the right screen.
argument-hint: "<destination-or-graph>"
allowed-tools: Read Glob Grep
---

# Navigation, back handling and deep links

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Add or change destinations, arguments, back behavior and incoming links. This
skill does not design screens (see `android-ui-engineering`) or pane layouts
(see `adaptive`).

Covers: navigation, deep-linking, navigation-3, navigation-compose,
navigation-event.

## Procedure

1. Read the existing setup: the `NavHost` or `NavDisplay`, route
   definitions, `AndroidManifest.xml` intent filters and the navigation
   library entries in `gradle/libs.versions.toml`. Keep the library the
   project uses; do not mix Navigation Compose and Navigation 3 in one graph.
2. Navigation Compose (type safe): declare each route as a
   `@Serializable` object or data class, build the graph with
   `composable<Route> { entry -> entry.toRoute<Route>() }`, and navigate with
   `navController.navigate(Route(id))`. Pass ids, not whole objects; load the
   object in the destination's ViewModel from `SavedStateHandle.toRoute()`.
   Use `popUpTo<Route> { inclusive = true }`, `launchSingleTop` and
   `restoreState` for bottom navigation tabs.
3. Navigation 3: the app owns the back stack as a state list
   (`rememberNavBackStack` or a `mutableStateListOf` of keys) and renders it
   with `NavDisplay(backStack, onBack, entryProvider)`. Navigate by adding or
   removing keys. Add entry decorators for saved state and ViewModel scoping.
   Check the current release notes for API stability before adopting it.
4. Keep navigation calls out of composables' bodies: expose events or
   callbacks from the screen and call navigation from the host.
5. Back handling: rely on the library's back behavior first. For custom
   behavior use `BackHandler` or `PredictiveBackHandler` in Compose, or
   `OnBackPressedDispatcher` callbacks in Views; never override
   `onBackPressed`. Enable predictive back with
   `android:enableOnBackInvokedCallback="true"` on the application or
   activity and check animations on Android 14 and later. For the newer
   navigation event APIs check the current release notes.
6. Deep links: in Navigation Compose add
   `deepLinks = listOf(navDeepLink<Route>(basePath = "https://<host>/<path>"))`;
   in Navigation 3 parse the intent URI to keys and build the back stack
   yourself. Add the matching `<intent-filter>` with `VIEW`, `DEFAULT`,
   `BROWSABLE` and `<data android:scheme="https" android:host="<host>" />`.
7. Verified App Links: set `android:autoVerify="true"` on the filter and
   publish `https://<host>/.well-known/assetlinks.json` with the package
   name `com.example.<app>` and the SHA-256 signing certificate fingerprint
   of each release key (including the Play App Signing key).
8. Validate every incoming argument; treat links as untrusted input and
   never perform an action without user confirmation from a link alone.
9. Build a synthetic back stack for deep links so back leads to a sensible
   parent, not out of the app.

## Checklist

- [ ] Routes are typed; no string concatenation of arguments.
- [ ] Destinations receive ids and load data themselves.
- [ ] One navigation library per graph.
- [ ] Back works from every destination, including predictive back.
- [ ] Deep link filters match the routes and are tested.
- [ ] `assetlinks.json` lists every release signing fingerprint.
- [ ] Link arguments are validated and cannot trigger actions silently.

## Verification

Record the exit code of each command:

- `./gradlew :<module>:testDebugUnitTest` proves route and argument parsing
  tests.
- `./gradlew :<module>:connectedDebugAndroidTest` proves navigation UI tests
  with a `TestNavHostController` or the Navigation 3 back stack.
- `adb shell am start -W -a android.intent.action.VIEW -d "https://<host>/<path>" com.example.<app>`
  opens a deep link on an emulator or device.
- `adb shell pm get-app-links com.example.<app>` shows the verification
  state; `adb shell pm verify-app-links --re-verify com.example.<app>`
  repeats it.
- `python3 -I -B <toolkit>/scripts/aat.py ui-test --root . --input <request.json>` fails dead navigation targets.

App Link verification needs the published file and a release-signed build;
report it as not run otherwise.

## Stop conditions

- Stop and ask before migrating between Navigation Compose and Navigation 3.
- Never publish or change `assetlinks.json` without the owner's approval.
- Never accept a link that performs payment, deletion or account changes
  without confirmation.

## Report

1. Library, graph files and current routes.
2. Routes and arguments added or changed.
3. Back handling and predictive back.
4. Deep links, intent filters and App Link status.
5. Commands run with exit codes.
6. Not run and manual checks.
