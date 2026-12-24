---
name: leanback-to-compose-tv-migration
description: Migrate Android TV screens from the Leanback library to Compose for TV, mapping BrowseSupportFragment, DetailsSupportFragment, PlaybackSupportFragment, GuidedStepSupportFragment, presenters and adapters to Compose lazy rows, tv-material components and Media3, with D-pad focus handling, focus restoration and TV manifest requirements. Use when replacing Leanback, building a new TV screen in Compose, fixing lost or invisible focus, or testing D-pad navigation on a TV emulator. Part of the optional pack-specialist-devices.
argument-hint: "<tv-module-or-screen>"
allowed-tools: Read Glob Grep
---

# Leanback to Compose for TV

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

This skill belongs to the optional `pack-specialist-devices` pack, which is
off by default and is enabled with
`python3 -I -B <toolkit>/scripts/aat.py packs enable pack-specialist-devices --root .`. It migrates TV screens
from Leanback to Compose one screen at a time. General Compose rules belong
to the core `jetpack-compose` skill; staged migration mechanics to
`deprecation-and-migration`.

Covers: leanback-to-compose-tv-migration.

Pack isolation (W14): the TV app keeps its own module or variant and a TV
emulator image; no extra credentials. Never read signing keys or
`local.properties` secrets.

## Procedure

1. Inventory. Read the TV module's `build.gradle.kts`, the manifest and every
   class extending a Leanback fragment or `Presenter`. List screens in the
   order a user reaches them.
2. Manifest stays valid throughout: launcher activity with
   `android.intent.category.LEANBACK_LAUNCHER`, `android:banner`,
   `<uses-feature android:name="android.software.leanback" android:required="false" />`
   for a shared phone and TV APK (or `true` for TV-only), and
   `android.hardware.touchscreen` with `required="false"`.
3. Dependencies: `androidx.tv:tv-material` for TV components. The TV lazy
   lists from `androidx.tv:tv-foundation` were superseded by standard Compose
   lazy lists in recent releases; check the current Compose for TV release
   notes and use what they recommend.
4. Map each screen:

   | Leanback | Compose for TV |
   |---|---|
   | `BrowseSupportFragment`, `ListRow`, `HeadersSupportFragment` | `LazyColumn` of rows, each a `LazyRow` of cards; navigation drawer or tabs for headers |
   | `Presenter`, `ArrayObjectAdapter`, `CardPresenter` | Immutable UI state lists and a `Card` or `CompactCard` composable |
   | `DetailsSupportFragment`, `DetailsOverviewRow` | Custom details screen with immersive background and action buttons |
   | `PlaybackSupportFragment`, `PlaybackTransportControlGlue` | Media3 ExoPlayer with a Compose player surface and custom TV controls |
   | `GuidedStepSupportFragment` | A focused list of options in a two-pane layout |
   | `SearchSupportFragment` | Search field plus results rows; voice input through the system |

5. Host the first migrated screen in the existing activity with
   `ComposeView` so Leanback and Compose coexist; switch navigation to
   Navigation Compose only when the remaining screens are migrated.
6. Focus and D-pad:
   - Every actionable element is focusable and shows a visible focus state
     (tv-material components do; custom ones use `onFocusChanged` and a
     scale or border).
   - Set the initial focus with a `FocusRequester` requested in
     `LaunchedEffect(Unit)`.
   - Restore focus when returning to a row with `Modifier.focusRestorer()`
     and stable `key` values in lazy lists.
   - Control entry and exit with `Modifier.focusProperties { }` and group
     with `Modifier.focusGroup()`.
   - Handle the back key with `BackHandler`; handle media keys with
     `onKeyEvent` only where needed.
   - No touch-only gestures; every action reachable with the D-pad.
7. Overscan and 10-foot UI: keep content inside safe padding (about 5 percent
   of each edge per TV guidelines; check current guidance), large text,
   high contrast, no dense controls.
8. Tests: Compose UI tests with
   `onRoot().performKeyInput { pressKey(Key.DirectionRight) }` and
   `assertIsFocused()`; manual checks with
   `adb shell input keyevent KEYCODE_DPAD_RIGHT` on a TV emulator.
9. Remove Leanback dependencies only after the last screen is migrated.

## Checklist

- [ ] Manifest keeps launcher, banner and required-false features.
- [ ] One screen migrated per step; coexistence through `ComposeView`.
- [ ] Every action reachable by D-pad with visible focus.
- [ ] Initial focus set and focus restored on return.
- [ ] Back key behaves like the Leanback screen it replaces.
- [ ] Content inside overscan-safe padding.
- [ ] Leanback removed only at the end.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :<tv-module>:assembleDebug` - builds with both libraries.
- `./gradlew :<tv-module>:connectedDebugAndroidTest` - D-pad focus tests on
  an Android TV emulator; record the image and API level.
- `./gradlew lint` - TV lint checks (missing banner, touchscreen required).
- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W09 --root . --input <migration.json>` - staged plan
  with checkpoints and rollback.
- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W14 --root .` - pack isolation holds.

An emulator pass is not a TV device pass. Keep structurally valid,
exercised in Claude and verified in Android apart.

## Stop conditions

- Stop and ask before migrating more than one screen in one step.
- Stop if focus cannot reach an action; do not ship touch-only UI on TV.
- Never remove the leanback feature declaration from a published TV app.

## Report

1. Leanback inventory and migration order.
2. Mapping per screen with target files.
3. Focus findings with `path:line`.
4. Commands run with exit codes, emulator image, and what was not run.
