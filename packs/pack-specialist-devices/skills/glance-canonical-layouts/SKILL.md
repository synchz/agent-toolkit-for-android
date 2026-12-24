---
name: glance-canonical-layouts
description: Build Android home screen app widgets with Jetpack Glance using canonical widget layouts (list, grid, image and text, toolbar), responsive SizeMode, GlanceTheme, appwidget-provider metadata and previews, and manage refreshes and memory with update, updateAll, WorkManager scheduling, updatePeriodMillis limits, bitmap size limits and session time limits. Use when creating or reviewing a Glance widget, a widget does not update, updates too often, crashes on large images, or needs a picker preview. Part of the optional pack-specialist-devices.
argument-hint: "<widget-or-module>"
allowed-tools: Read Glob Grep
---

# Glance widgets, canonical layouts, updates and memory

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

This skill belongs to the optional `pack-specialist-devices` pack, which is
off by default and is enabled with
`python3 -I -B <toolkit>/scripts/aat.py packs enable pack-specialist-devices --root .`. It builds and reviews
app widgets with Jetpack Glance. Background scheduling details belong to the
core `android-background-work` skill.

Covers: glance-canonical-layouts, glance-appwidget-updates-and-memory.

Pack isolation (W14): widget code stays in the app or a `:widget` module
with its own outputs; no extra credentials. Never read signing keys or
`local.properties` secrets.

## Procedure

1. Read the module's `build.gradle.kts` (`androidx.glance:glance-appwidget`,
   `androidx.glance:glance-material3`), `AndroidManifest.xml` and
   `res/xml/<widget>_info.xml`. Check the current Glance release notes for
   versions and API status.
2. Wiring:
   - `class <Feature>Widget : GlanceAppWidget()` overriding
     `provideGlance(context, id)` and calling `provideContent { GlanceTheme { Content() } }`.
   - `class <Feature>WidgetReceiver : GlanceAppWidgetReceiver()` returning
     the widget; registered in the manifest with
     `android.appwidget.action.APPWIDGET_UPDATE` and
     `android:resource="@xml/<widget>_info"` meta-data.
   - Provider XML: `minWidth`/`minHeight`, `targetCellWidth`/`targetCellHeight`,
     `resizeMode`, `widgetCategory="home_screen"`, `previewLayout` or
     `previewImage`, `description`, and `updatePeriodMillis`.
3. Canonical layouts (glance-canonical-layouts): pick one and adapt it
   rather than inventing a structure.

   | Layout | Use | Glance building blocks |
   |---|---|---|
   | List | Items with title and action | `Scaffold`, `TitleBar`, `LazyColumn` with `items(key)` |
   | Grid | Image tiles | `LazyVerticalGrid(GridCells.Adaptive(<min-size>))` |
   | Image and text | One highlighted item | `Image`, `Text`, `Column` with `ContentScale.Crop` |
   | Toolbar | Quick actions | `Row` of `CircleIconButton` or `SquareIconButton` |

   Use `SizeMode.Responsive(setOf(<small-size>, <large-size>))` with two to four
   sizes, and read `LocalSize.current` to drop secondary content at small
   sizes. Colors from `GlanceTheme.colors` so dynamic color and dark theme
   work. Glance composables come from `androidx.glance.*`, not
   `androidx.compose.ui`.
4. Actions: `actionStartActivity<MainActivity>()` with parameters for deep
   links, `actionRunCallback<<Feature>Action>()` for in-place work. Every
   tappable element has a `contentDescription` where it is an icon.
5. Updates (glance-appwidget-updates-and-memory):
   - Push on data change: `<Feature>Widget().update(context, glanceId)` or
     `updateAll(context)` from the repository or a worker.
   - Periodic refresh: `updatePeriodMillis` has a floor of 30 minutes; for
     anything else schedule a `PeriodicWorkRequest` or a unique one-off
     `CoroutineWorker` that loads data and calls `updateAll`.
   - Store widget state with `PreferencesGlanceStateDefinition` or read
     from the app's repository; do not keep it in memory.
   - `provideGlance` runs in a session with a time limit; load data before
     `provideContent` and keep work short. Check the Glance documentation
     for the current limit.
6. Memory: widgets render through RemoteViews in the launcher process. Total
   bitmap memory is bounded (roughly the screen size in bytes times a
   factor; check the `AppWidgetManager` documentation); downscale images to
   the cell size before passing `ImageProvider(bitmap)`, prefer resource or
   icon images, and limit list items. Large bitmaps fail at runtime, not at
   build time.
7. Previews: Android 15 and later support generated previews in the
   picker; Glance exposes them through `providePreview` with
   `AppWidgetManager.setWidgetPreview` (check current APIs). Keep
   `previewLayout` for older versions. Design-time previews use
   `androidx.glance:glance-preview` with `@Preview` and the Glance
   experimental opt-in.
8. Tests: unit-test content with `glance-appwidget-testing`
   (`runGlanceAppWidgetUnitTest { provideComposable { Content() }; onNode(hasText("<title>")).assertExists() }`).

## Checklist

- [ ] Receiver registered; provider XML complete with description and preview.
- [ ] A canonical layout used; responsive sizes defined.
- [ ] Colors from `GlanceTheme`; icon actions have descriptions.
- [ ] Updates pushed on data change; periodic work bounded.
- [ ] Images downscaled; list length bounded.
- [ ] Unit tests for each size mode.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :<module>:testDebugUnitTest` - Glance unit tests.
- `./gradlew :<module>:assembleDebug` and `./gradlew lint`.
- Manual on an emulator: add the widget, resize through each size, trigger
  an update and check `adb logcat` for RemoteViews or bitmap errors.
- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W14 --root .` - pack isolation holds.

Keep structurally valid, exercised in Claude and verified in Android apart;
a manual emulator check is recorded as such, not as a device result.

## Stop conditions

- Stop and ask before raising update frequency above what the data needs.
- Never pass full-resolution photos to a widget.
- Never put personal data on a widget without the user's explicit setting.

## Report

1. Widget, provider XML and versions read.
2. Layout chosen and sizes.
3. Update and memory findings with `path:line`.
4. Commands run with exit codes, and what was not run.
