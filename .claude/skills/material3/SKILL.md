---
name: material3
description: Apply Material 3 in a Jetpack Compose or XML View app, MaterialTheme, light and dark color schemes, dynamic color on Android 12 and later, typography, shapes, components and Material 3 Expressive components, shapes and motion. Use when creating or changing an app theme, choosing Material components, adding dynamic color, mapping design tokens to a color scheme, or evaluating Material 3 Expressive for a screen.
argument-hint: "<theme-or-screen>"
allowed-tools: Read Glob Grep
---

# Material 3 theming and components

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Set up or change the Material 3 theme and choose components for a screen.
This skill does not build the screen itself (see `jetpack-compose` and
`android-ui-engineering`) and does not check contrast in depth (see
`android-accessibility`).

Covers: material3, m3-expressive, material3-expressive.

## Procedure

1. Read the existing theme: `ui/theme/Theme.kt`, `Color.kt`, `Type.kt`,
   `Shape.kt` in Compose, or `res/values/themes.xml` and
   `res/values-night/themes.xml` in Views. Note the parent theme
   (`Theme.Material3.*`) and the dependency `androidx.compose.material3` in
   `gradle/libs.versions.toml`.
2. Color schemes: define `lightColorScheme(...)` and `darkColorScheme(...)`
   from the design tokens, covering at least `primary`, `onPrimary`,
   `primaryContainer`, `secondary`, `tertiary`, `surface`, `onSurface`,
   `surfaceContainer*`, `error` and `outline`. Generate roles from a seed
   color with the Material Theme Builder rather than hand-picking pairs.
3. Dynamic color: on `Build.VERSION.SDK_INT >= Build.VERSION_CODES.S` use
   `dynamicLightColorScheme(context)` or `dynamicDarkColorScheme(context)`,
   with the static scheme as fallback. Make it a theme parameter so brand
   screens can opt out. In Views apply
   `DynamicColors.applyToActivitiesIfAvailable(application)`.
4. Dark theme: choose the scheme from `isSystemInDarkTheme()` unless the
   app has its own setting; never hardcode colors in composables.
5. Typography: define a `Typography(...)` with the type scale roles
   (`displayLarge` to `labelSmall`), fonts from `res/font` or downloadable
   fonts, sizes in `sp`.
6. Shapes: define `Shapes(extraSmall, small, medium, large, extraLarge)` and
   use `MaterialTheme.shapes` in components.
7. Wrap content in `MaterialTheme(colorScheme, typography, shapes)` and read
   values through `MaterialTheme.colorScheme`, `.typography` and `.shapes`.
8. Components: prefer the Material 3 component for the job (`Scaffold`,
   `TopAppBar`, `NavigationBar`, `NavigationRail`, `NavigationSuiteScaffold`,
   `Button` variants, `Card`, `ListItem`, `ModalBottomSheet`, `SnackbarHost`)
   before writing custom ones. Use the component's `colors` and `defaults`
   objects to adjust, not copies.
9. Material 3 Expressive: it adds expressive components (for example button
   groups, split buttons, loading and wavy progress indicators, floating
   toolbars), a shape library with morphing shapes and a motion scheme of
   spring-based tokens through `MotionScheme`. Check the current
   `androidx.compose.material3` release notes for which APIs are stable and
   which still need `@OptIn(ExperimentalMaterial3ExpressiveApi::class)`, and
   record the opt-in in the report. Do not raise the library version only to
   use them without a migration step.
10. Motion: take durations and easing from the theme motion scheme, and keep
    reduced motion working (see `android-accessibility`).

## Checklist

- [ ] Light and dark schemes define all roles the screens use.
- [ ] Dynamic color is guarded by API level and has a static fallback.
- [ ] No hardcoded `Color(0x...)` or hex values outside the theme files.
- [ ] Text uses `MaterialTheme.typography` roles in `sp`.
- [ ] Components come from Material 3, adjusted through their defaults.
- [ ] Expressive APIs list their opt-in and the library version checked.
- [ ] Contrast of key on-color pairs was checked.
- [ ] XML themes inherit from `Theme.Material3.*` when Views are used.

## Verification

Record the exit code of each command:

- `./gradlew :app:assembleDebug` proves the theme compiles.
- `./gradlew lint` reports API level issues such as dynamic color without a
  version check.
- `./gradlew :<module>:testDebugUnitTest` runs screenshot or theme tests
  where the project has them.
- `python3 -I -B <toolkit>/scripts/aat.py visual-diff ...` compares screens against approved references (see
  `mobile-verification`).

A compiled theme is not a verified look. Light, dark and dynamic color on a
real wallpaper need an emulator or device run; report them as not run when
they were not.

## Stop conditions

- Stop and ask when design tokens conflict with the color scheme roles.
- Never replace an existing brand theme with dynamic color without approval.
- Never mix Material 2 and Material 3 components on one screen without
  saying so.
- Never invent Expressive API names; confirm them in the release notes.

## Report

1. Theme files read and current setup.
2. Color scheme, dynamic color, typography and shape changes.
3. Components chosen per screen element, with Expressive opt-ins.
4. Commands run with exit codes.
5. Manual checks still required: dark theme, dynamic color, font scale.
