---
name: wear-compose-m3
description: Build Wear OS interfaces with Compose Material 3 for Wear (AppScaffold, ScreenScaffold, TransformingLazyColumn or ScalingLazyColumn, EdgeButton), rotary input, round screen layout, tiles with ProtoLayout, complications with a data source service, and Wear widgets, tested on a Wear OS emulator. Use when creating or reviewing a Wear OS app, list or screen, adding rotary scrolling, a tile or a complication, or building a widget for the watch. Part of the optional pack-specialist-devices.
argument-hint: "<wear-module-or-screen>"
allowed-tools: Read Glob Grep
---

# Wear OS with Compose Material 3

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

This skill belongs to the optional `pack-specialist-devices` pack, which is
off by default and is enabled with
`python3 -I -B <toolkit>/scripts/aat.py packs enable pack-specialist-devices --root .`. It builds Wear OS UI and
glanceable surfaces. Phone Compose belongs to the core `jetpack-compose` and
`material3` skills.

Covers: wear-compose-m3, wear-widgets.

Pack isolation (W14): the watch app lives in its own module (for example
`:wear`) with its own build outputs and a Wear OS emulator image; no extra
credentials. Never read signing keys or `local.properties` secrets.

## Procedure

1. Read the Wear module's `build.gradle.kts` and `AndroidManifest.xml`.
   Required: `<uses-feature android:name="android.hardware.type.watch" />`
   and the `com.google.android.wearable.standalone` meta-data set to the
   intended value. Wear Compose is not the phone Material library: use
   `androidx.wear.compose:compose-material3` and
   `androidx.wear.compose:compose-foundation`, not
   `androidx.compose.material3`. Check the current Wear Compose release notes
   for versions and API status.
2. App structure:

   ```kotlin
   AppScaffold {
       val listState = rememberTransformingLazyColumnState()
       ScreenScaffold(scrollState = listState, edgeButton = { EdgeButton(onClick = onAdd) { Text("Add") } }) { contentPadding ->
           TransformingLazyColumn(state = listState, contentPadding = contentPadding) {
               items(items, key = { it.id }) { item -> Button(onClick = { onOpen(item.id) }, modifier = Modifier.fillMaxWidth()) { Text(item.title) } }
           }
       }
   }
   ```

   `TransformingLazyColumn` is the newer list with morphing items;
   `ScalingLazyColumn` remains supported. Confirm which one and which
   parameters the version in `gradle/libs.versions.toml` provides before
   writing code. Navigation uses `SwipeDismissableNavHost` from
   `androidx.wear.compose:compose-navigation` so swipe-to-dismiss works.
3. Round screens: let `ScreenScaffold` place the time text and scroll
   indicator; use the content padding it supplies; avoid fixed widths; test
   on small round and large round emulator profiles.
4. Rotary input: scrollable lists in the Material 3 Wear scaffold handle
   rotary scrolling when given the state; check the release notes. For custom
   scrollables, use `Modifier.rotaryScrollable(<behavior>, <focusRequester>)` with a focus requester
   and request focus when the screen appears.
5. Tiles: implement a `TileService` (for example `SuspendingTileService`
   from Horologist or the androidx tiles service) returning a ProtoLayout
   built with `androidx.wear.protolayout:protolayout-material3`; declare the
   service with `androidx.wear.tiles.action.BIND_TILE_PROVIDER`, the
   `BIND_TILE_PROVIDER` permission and a preview image. Keep tile data small
   and refresh with `TileService.getUpdater(context).requestUpdate(<TileService>::class.java)`.
6. Complications: implement `SuspendingComplicationDataSourceService`,
   declare supported types (`SHORT_TEXT`, `RANGED_VALUE` and others) and
   `UPDATE_PERIOD_SECONDS` in the manifest; push updates with
   `ComplicationDataSourceUpdateRequester`. Provide `getPreviewData`.
7. Wear widgets (wear-widgets): tiles and complications are the established
   glanceable surfaces. Newer widget surfaces for Wear OS have been
   announced; check the current Wear OS release notes and developer
   documentation for the supported API and minimum Wear OS version, and use
   only documented APIs. Apply the same rules: small data, bounded refresh,
   a preview, and a tap target that opens the app.
8. Tests: Compose UI tests with `createComposeRule()` on a Wear emulator;
   rotary with `performRotaryScrollInput { rotateToScrollVertically(100f) }`;
   tiles with the tiles testing renderer when available; add a tile to the
   emulator for manual checks with
   `adb shell am broadcast -a com.google.android.wearable.app.DEBUG_SURFACE --es operation add-tile --ecn component com.example.<app>/<TileService>`.

## Checklist

- [ ] Watch feature and standalone meta-data declared.
- [ ] Wear Material 3 used, not phone Material 3.
- [ ] Lists use the scaffold's content padding and rotary works.
- [ ] Swipe-to-dismiss navigation.
- [ ] Tiles and complications declared with previews and bounded updates.
- [ ] Widget surfaces use documented APIs only.
- [ ] Tested on small and large round emulator profiles.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :wear:assembleDebug` - the Wear module builds.
- `./gradlew :wear:testDebugUnitTest` - unit tests.
- `./gradlew :wear:connectedDebugAndroidTest` - UI tests on a Wear OS
  emulator; record the emulator image and API level.
- `./gradlew lint` - Wear lint checks.
- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W14 --root .` - pack isolation holds.

An emulator pass is not a watch pass. Keep structurally valid, exercised in
Claude and verified in Android apart.

## Stop conditions

- Stop and ask before changing the standalone flag of a published app.
- Never ship a tile or complication that refreshes more often than the data
  changes.
- Never invent an API; if the documentation does not show it, report it.

## Report

1. Module, manifest and versions read.
2. Screens, lists and input findings with `path:line`.
3. Tiles, complications and widgets declared and gaps.
4. Commands run with exit codes, emulator profiles, and what was not run.
