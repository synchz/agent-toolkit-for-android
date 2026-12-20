---
name: kmp-navigation
description: Share navigation logic across Android and iOS in Kotlin Multiplatform with a shared navigation state holder, Compose Multiplatform navigation with type-safe serializable routes, and iOS interop where SwiftUI hosts a shared Compose screen or drives NavigationStack from shared state. Use when deciding how screens and back stack are shared, adding navigation to a Compose Multiplatform app, embedding ComposeUIViewController in SwiftUI, or syncing back navigation between platforms. Part of the optional pack-kmp.
argument-hint: "<shared-module-or-flow>"
allowed-tools: Read Glob Grep
---

# KMP navigation

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-kmp` pack, which is off by default
and is enabled with `aat packs enable pack-kmp --root .`. It shares navigation
decisions between Android and iOS. Android-only Navigation Compose belongs to
the core `navigation` skill.

Covers: kmp-navigation.

Pack isolation (W14): build outputs stay under `build/` of the shared module;
Kotlin/Native caches stay in
`build/aat-packs/pack-kmp/konan-cache` (set `KONAN_DATA_DIR`). Never read or ask for Apple signing
material, the Android keystore or `local.properties` secrets.

## Choose the model

| Model | When | Shared | Platform |
|---|---|---|---|
| Shared navigation state | Native UI on both platforms (Compose and SwiftUI) | Route types and a back stack `StateFlow` | Each UI renders the stack |
| Compose Multiplatform navigation | Shared Compose UI accepted on iOS | `NavHost`, routes, screens | iOS hosts one `ComposeUIViewController` |
| Mixed | Some flows shared, others native | Routes and a flow-level state holder | Host decides per flow |

Pick the simplest model that matches what is shared. Say which one and why.

## Procedure

1. Read the shared module's `build.gradle.kts`, any existing navigation code
   and the iOS entry point. Note the UI toolkit per platform.
2. Routes: declare them once in `commonMain` as `@Serializable` types
   (`@Serializable data object <Feature>List`,
   `@Serializable data class <Feature>Detail(val id: String)`). Keep
   arguments small and stable; pass ids, not objects.
3. Shared navigation state (native UIs): a state holder in `commonMain`
   exposes `val backStack: StateFlow<List<Route>>` and functions `navigate`,
   `pop` and `popTo`. Business decisions (where to go after save) live here.
   - Android: map the stack to Navigation Compose or render it directly;
     handle system back with `BackHandler` calling `pop()`.
   - iOS: bind `NavigationStack(path:)` to the stack through an observable
     wrapper; when SwiftUI pops (swipe back), call `popTo` so both sides agree.
     Exposing `StateFlow` to Swift follows the `kmp-repositories` skill
     (SKIE `AsyncSequence` or a wrapper with a cancel handle).
4. Compose Multiplatform navigation: use the JetBrains multiplatform port
   of Navigation Compose (`org.jetbrains.androidx.navigation:navigation-compose`)
   with `NavHost(navController, startDestination = <Feature>List) { composable<<Feature>List> { } }`
   and `navController.navigate(<Feature>Detail(id))`. Check the current
   Compose Multiplatform release notes for the artifact version matching the
   Compose Multiplatform plugin, and for the status of newer navigation
   libraries before adopting them. Decompose and Voyager are alternatives
   when already present; do not add a second navigation library.
5. iOS host for shared Compose UI: in `iosMain`,
   `fun MainViewController(): UIViewController = ComposeUIViewController { App() }`.
   In Swift, wrap it in a `UIViewControllerRepresentable` and place it in the
   SwiftUI scene. Disable SwiftUI navigation around it so only one back stack
   exists; iOS swipe-back inside Compose follows the library's support, which
   the user must check on a device.
6. Deep links: parse incoming URLs in shared code into a route list; Android
   passes `Intent.data`, iOS passes `onOpenURL`. Validate every parameter;
   treat links as untrusted input.
7. State restoration: routes must be serializable so the stack can be saved
   (`rememberSaveable` or `SavedStateHandle` on Android, scene storage on iOS).
8. Tests in `commonTest`: navigate, pop and deep-link parsing against the
   state holder with `runTest`. UI navigation tests per platform follow the
   `compose-ui-testing-patterns` skill and the `ios-testing` skill of
   `pack-apple` if enabled.

## Checklist

- [ ] One navigation model chosen and stated.
- [ ] Routes declared once, serializable, carrying ids only.
- [ ] Exactly one owner of the back stack per flow.
- [ ] iOS swipe-back and Android system back update the shared state.
- [ ] Deep-link parameters validated in shared code.
- [ ] Navigation logic tested in `commonTest`.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :shared:allTests` - shared navigation state and deep-link tests.
- `./gradlew :app:connectedDebugAndroidTest` - Android navigation UI tests
  on an emulator or device.
- `./gradlew :shared:linkDebugFrameworkIosSimulatorArm64` - the iOS
  framework with the host entry point links (macOS host only).
- `aat workflow-plan W14 --root .` - pack isolation holds.

Keep structurally valid, exercised in Claude and verified in Android apart.
An iOS link is not an iOS run; report iOS runtime as not verified unless an
iOS test ran.

## Stop conditions

- Stop and ask before replacing an existing navigation library.
- Stop if both SwiftUI and Compose would own the same back stack.
- Never pass tokens, personal data or whole objects in route arguments.

## Report

1. Model chosen and reason.
2. Route table: route, arguments, owning platform or shared.
3. Back and deep-link handling per platform.
4. Findings with `path:line` and fixes.
5. Commands run with exit codes, and what was not run.
