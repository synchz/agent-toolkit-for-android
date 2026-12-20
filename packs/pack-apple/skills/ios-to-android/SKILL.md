---
name: ios-to-android
description: Translate iOS app patterns into native Android equivalents, SwiftUI to Jetpack Compose, @State and @Observable to ViewModel and StateFlow, Combine to Kotlin Flow, Core Data and SwiftData to Room, URLSession to Retrofit or Ktor, UserDefaults to DataStore, Keychain to Android Keystore, NavigationStack to Navigation Compose, and background tasks to WorkManager. Use when porting an iOS feature to Android, reviewing an Android port for iOS idioms that do not fit, or planning which parts could be shared through Kotlin Multiplatform instead. Part of the optional pack-apple.
argument-hint: "<ios-feature-or-file>"
allowed-tools: Read Glob Grep
---

# iOS to Android translation

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-apple` pack, which is off by default
and is enabled with `aat packs enable pack-apple --root .`. It maps an iOS
feature to idiomatic Android code. It does not copy Swift line by line and
does not design shared KMP code (see the `kmp-architect` agent of `pack-kmp`).

Covers: ios-to-android.

Pack isolation (W14): read Swift sources only. Never read or carry over
Apple signing material, App Store Connect keys or entitlements secrets into
the Android project; Android signing and `local.properties` stay untouched.

## Mapping

| iOS | Android | Notes |
|---|---|---|
| SwiftUI `View` | `@Composable` function | Stateless composable plus a state holder; see `jetpack-compose` |
| `@State` (view-private) | `remember { mutableStateOf() }` / `rememberSaveable` | Saveable for values that must survive recreation |
| `@Observable` model, `ObservableObject` | `ViewModel` exposing `StateFlow<UiState>` | See `viewmodel-stateflow`; collect with `collectAsStateWithLifecycle()` |
| `@Binding` | Value plus `onValueChange` lambda | State hoisting |
| `@Environment` | `CompositionLocal` for UI values; DI (Hilt) for services | Do not pass services through CompositionLocal |
| `.task {}` | `LaunchedEffect(key)` or ViewModel init in `viewModelScope` | |
| Combine `Publisher` | `Flow`; `@Published` to `MutableStateFlow` | `sink` to `collect`; `AnyCancellable` to scope cancellation |
| `async`/`await`, `Task` | `suspend` functions, coroutines in a scope | See `coroutines-patterns` |
| `actor` | `Mutex` or confinement to one dispatcher | |
| Core Data, SwiftData | Room entities, DAOs, `Flow` queries | See `room`; migrations required |
| `URLSession`, `Codable` | Retrofit or Ktor client with kotlinx.serialization | See `networking` |
| `UserDefaults` | Preferences or Proto DataStore | Not SharedPreferences for new code |
| Keychain | Android Keystore with encrypted storage | See `security-and-hardening` |
| `NavigationStack`, `navigationDestination` | Navigation Compose with type-safe routes | See `navigation` |
| `BGTaskScheduler` | WorkManager | See `android-background-work` |
| `UNUserNotificationCenter` | `NotificationManagerCompat` with channels, `POST_NOTIFICATIONS` | |
| `Info.plist` permissions | `AndroidManifest.xml` permissions plus runtime requests | |
| Size classes | Window size classes | See `adaptive` |
| XCTest, Swift Testing | JUnit, Compose UI tests | See `testing` |

## Procedure

1. Read the iOS feature: views, models, services, persistence, navigation
   and tests. List its behaviors as user-visible acceptance criteria, not as
   Swift structure.
2. Inspect the Android project with `aat inspect --root .` (run by the
   invoking session) to learn its architecture, DI and UI toolkit. Follow
   the Android project's conventions over the iOS structure.
3. Map each element with the table. Where behavior differs by platform
   (back navigation, process death, permissions model, notification
   channels, edge-to-edge), design the Android behavior explicitly instead
   of imitating iOS.
4. Handle Android-only concerns iOS code does not show: configuration
   changes, process death (`SavedStateHandle`), the system back gesture,
   runtime permissions, Doze for background work, and `minSdk` gates.
5. Port tests as behavior tests: each iOS test becomes a JVM unit test for
   the ViewModel or repository, or a Compose UI test for the screen.
6. When the same logic would be written twice (validation, parsing, rules),
   note it as a candidate for KMP sharing if `pack-kmp` is enabled; do not
   introduce KMP without the user's decision.

## Checklist

- [ ] Behaviors listed before code is mapped.
- [ ] Android project conventions followed, not Swift structure.
- [ ] State survives configuration change and process death.
- [ ] Permissions, notifications and background work use Android models.
- [ ] Secrets stored with Android Keystore, never copied from iOS config.
- [ ] Each iOS test has an Android counterpart.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :<module>:testDebugUnitTest` - ported unit tests pass.
- `./gradlew :<module>:connectedDebugAndroidTest` - UI tests on an emulator
  or device.
- `./gradlew :app:assembleDebug` and `./gradlew lint` - builds and lints.
- `aat workflow-plan W14 --root .` - pack isolation holds.

Keep structurally valid, exercised in Claude and verified in Android apart.

## Stop conditions

- Stop and ask when an iOS behavior has no Android equivalent that the user
  has approved (for example a platform-specific design).
- Never copy API keys, endpoints marked private or entitlements secrets.
- Never weaken TLS or store tokens in plain preferences.

## Report

1. iOS feature read and behaviors listed.
2. Mapping table for this feature with Android file targets.
3. Platform differences and decisions.
4. Tests to port.
5. Commands run with exit codes, and what was not run.
