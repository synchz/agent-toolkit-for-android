---
name: localization-patterns
description: Adapt an Android app for different locales, string resources and translations, plurals and quantity strings, locale-aware number, date, currency and unit formatting, right-to-left layout, per-app language preferences with AppCompatDelegate.setApplicationLocales and locales_config.xml, and pseudolocales for testing. Use when adding user-visible text, adding a language, fixing hardcoded strings, broken plurals or RTL mirroring, or letting users pick an app language.
argument-hint: "<screen-module-or-locale>"
allowed-tools: Read Glob Grep
---

# Localization patterns

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code.

Make strings, formats and layouts correct for every supported locale. This
skill does not translate text; it prepares resources so translators and the
platform can do their part.

Covers: localization-patterns.

## Procedure

1. Inventory: list `res/values*/strings.xml`, `plurals`, `arrays`, and the
   supported locales. Search for hardcoded user-visible text in Kotlin
   (`Text("...")`, `setText("...")`, `Toast.makeText(..., "...")`) and in
   layouts (`android:text="..."`).
2. Move every user-visible string to `res/values/strings.xml` with a
   descriptive name such as `<feature>_title`. Read it with
   `stringResource(R.string.<name>)` in Compose or `getString` in Views.
3. Arguments: use positional placeholders (`%1$s`, `%2$d`) so translators can
   reorder them. Never concatenate sentence fragments. Add a
   `<!-- comment -->` or `tools:` context for translators, and mark text that
   must not be translated with `translatable="false"` or `<xliff:g>`.
4. Plurals: use `<plurals>` with `quantity` items (`zero`, `one`, `two`,
   `few`, `many`, `other` as each language needs) and
   `pluralStringResource(R.plurals.<name>, count, count)` or
   `resources.getQuantityString`. Never branch on `count == 1` in code.
5. Formatting: format numbers, currencies, percentages, dates and times with
   the user's locale (`NumberFormat.getInstance(locale)`,
   `NumberFormat.getCurrencyInstance`, `DateTimeFormatter.ofLocalizedDate`,
   `android.text.format.DateFormat.getBestDateTimePattern`,
   `MeasureFormat` or ICU `android.icu.text` APIs). Store and transmit values
   in neutral form (ISO dates, minor currency units).
6. RTL: set `android:supportsRtl="true"` in `AndroidManifest.xml`, use
   `start` and `end` instead of `left` and `right`, mirror directional icons
   with `android:autoMirrored="true"` or `LayoutDirection` checks, and wrap
   mixed-direction text with `BidiFormatter` where needed. Compose follows
   `LocalLayoutDirection` automatically when start and end are used.
7. Per-app language: list supported locales in
   `res/xml/locales_config.xml`, reference it with
   `android:localeConfig="@xml/locales_config"`, and set the language with
   `AppCompatDelegate.setApplicationLocales(LocaleListCompat.forLanguageTags("<tag>"))`.
   For Android 12 and lower with AppCompat, add the
   `AppLocalesMetadataHolderService` with `autoStoreLocales` as the AppCompat
   documentation describes. Optionally enable automatic generation through
   `androidResources { generateLocaleConfig = true }` and
   `res/resources.properties`; check the current AGP release notes.
8. Pseudolocales: enable `isPseudoLocalesEnabled = true` on the debug build
   type and test with `en-XA` (accented, expanded text) and `ar-XB`
   (mirrored RTL) to find hardcoded text, truncation and mirroring bugs.
9. Layouts: allow text to grow by at least 30 to 50 percent; avoid fixed
   widths on text containers.

## Checklist

- [ ] No hardcoded user-visible text in code or layouts.
- [ ] Placeholders are positional and sentences are not concatenated.
- [ ] Counts use `<plurals>` with the quantities each language needs.
- [ ] Numbers, dates and currencies use locale-aware formatters.
- [ ] `supportsRtl` is set and layouts use start and end.
- [ ] Directional icons mirror in RTL.
- [ ] Per-app language list matches the shipped translations.
- [ ] Pseudolocales `en-XA` and `ar-XB` were checked.

## Verification

Record the exit code of each command:

- `./gradlew lint` reports `HardcodedText`, `MissingTranslation`,
  `ExtraTranslation`, `PluralsCandidate` and `RtlHardcoded` issues.
- `./gradlew :<module>:testDebugUnitTest` proves formatting tests with fixed
  locales.
- `./gradlew :<module>:connectedDebugAndroidTest` proves UI tests in a
  pseudolocale or RTL configuration.
- `adb shell cmd locale set-app-locales com.example.<app> --locales ar-XB`
  switches the app language on Android 13 and later for a manual check.

Lint passing is structural evidence only; layout truncation and mirroring
need a run on an emulator or device.

## Stop conditions

- Stop and ask before removing a shipped locale.
- Never machine-translate strings into resource files without review.
- Never change string resource names that translators already use without
  saying so.

## Report

1. Locales supported and files read.
2. Hardcoded strings found and moved, with `path:line`.
3. Plural, formatting and RTL fixes.
4. Per-app language setup.
5. Commands run with exit codes.
6. Manual checks still required: each locale, pseudolocales, RTL.
