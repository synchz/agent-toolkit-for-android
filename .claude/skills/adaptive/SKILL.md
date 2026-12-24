---
name: adaptive
description: Adapt an Android app to window size and device posture, window size classes, canonical layouts such as list-detail and supporting pane, foldable hinge and tabletop posture, keyboard, mouse and stylus input on large screens, and edge-to-edge drawing with enableEdgeToEdge and window insets. Use when a screen must work on tablets, foldables, desktop windows or multi-window, when targeting a recent targetSdk that enforces edge-to-edge, or when content is hidden behind system bars or the display cutout.
argument-hint: "<screen-or-module>"
allowed-tools: Read Glob Grep
---

# Adaptive layouts and edge-to-edge

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Make one screen or app layout respond to the window, not to the device type,
and draw edge to edge with correct insets. This skill does not redesign the
visual style (see `material3`) or the navigation graph (see `navigation`).

Covers: adaptive, edge-to-edge.

## Procedure

1. Read the activity setup, `AndroidManifest.xml` (`screenOrientation`,
   `resizeableActivity`, `configChanges`) and the top-level composable or
   layout. Note `targetSdk`; check the current behavior changes page for
   which API level enforces edge-to-edge.
2. Window size classes: compute them with
   `currentWindowAdaptiveInfo().windowSizeClass` (material3-adaptive) or
   `calculateWindowSizeClass(activity)`. Branch on width class (compact,
   medium, expanded) and only on height class for short windows. Never branch
   on "is tablet" or physical screen size.
3. Navigation chrome: use `NavigationSuiteScaffold` so compact windows get a
   bottom bar and larger ones a rail or drawer.
4. Canonical layouts: use `ListDetailPaneScaffold` for list-detail,
   `SupportingPaneScaffold` for main plus supporting content, and a feed grid
   (`LazyVerticalGrid` with `GridCells.Adaptive`) for feeds. Drive pane state
   with the matching navigator and handle back between panes.
5. Foldables: read `WindowInfoTracker.getOrCreate(context).windowLayoutInfo`
   for `FoldingFeature`; handle `state` (flat, half opened), `orientation` and
   `isSeparating` to avoid placing content across the hinge, and support
   tabletop posture where it helps (media, camera).
6. Large-screen input: support keyboard navigation and focus, shortcuts with
   `onKeyEvent` or `onPreviewKeyEvent`, mouse hover and right click, stylus,
   and drag and drop where content moves between apps.
7. Remove orientation and aspect ratio locks unless the product requires
   them; keep state across resize with `rememberSaveable` and a `ViewModel`.
8. Edge-to-edge: call `enableEdgeToEdge()` in `onCreate` before
   `setContent` (ComponentActivity, activity 1.8 or later). In Compose apply
   insets with `Scaffold` `contentPadding`, `Modifier.safeDrawingPadding()`,
   `windowInsetsPadding(WindowInsets.systemBars)` or `imePadding()`; in Views
   use `ViewCompat.setOnApplyWindowInsetsListener` with
   `WindowInsetsCompat.Type.systemBars()` and `displayCutout()`.
9. Keep lists scrolling behind bars with `contentPadding` instead of
   clipping; keep tappable controls out of gesture areas
   (`WindowInsets.systemGestures`). Set status bar icon contrast through
   `enableEdgeToEdge(statusBarStyle, navigationBarStyle)`.

## Checklist

- [ ] Layout decisions use window size classes, not device type.
- [ ] Compact, medium and expanded widths each have a defined layout.
- [ ] List-detail or supporting pane uses the canonical scaffold where it fits.
- [ ] Folding features are handled or explicitly out of scope.
- [ ] Keyboard focus order and shortcuts work on large screens.
- [ ] `enableEdgeToEdge()` runs before content is set.
- [ ] No content or control sits under the status bar, navigation bar,
      cutout or keyboard.
- [ ] State survives resize, rotation and fold changes.

## Verification

Record the exit code of each command:

- `./gradlew :app:assembleDebug` proves the change compiles.
- `./gradlew lint` reports locked orientation and resizability issues.
- `./gradlew :<module>:connectedDebugAndroidTest` on a phone, a tablet and a
  foldable emulator proves layout tests per window class.
- `python3 -I -B <toolkit>/scripts/aat.py ui-test --root . --input <request.json>` checks interactions per size.
- `python3 -I -B <toolkit>/scripts/aat.py visual-diff ...` compares compact and expanded references.

Compose previews with `@PreviewScreenSizes` are design aids, not evidence.
Report which window sizes and postures ran on an emulator and which on a
physical device.

## Stop conditions

- Stop and ask before removing an orientation lock a product decision set.
- Never hide system bars permanently to avoid inset work.
- Never branch on device model names.

## Report

1. Files read, targetSdk and current orientation and resize settings.
2. Layout per width class and the canonical layout chosen.
3. Posture and input handling.
4. Inset handling per screen edge.
5. Commands run with exit codes and window sizes covered.
6. Manual checks still required.
