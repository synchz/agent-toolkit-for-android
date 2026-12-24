# ProjectProfile fields

The fields, statuses and codes of a ProjectProfile (`schemaVersion` 1), as
printed by `python3 -I -B <toolkit>/scripts/aat.py inspect`. Use this file to read a profile. It also holds the
limited rule set for a manual inspection when the command cannot run; see
[Manual inspection](#manual-inspection).

The names below follow `schemas/project-profile.v1.schema.json` in the toolkit.
A successful `python3 -I -B <toolkit>/scripts/aat.py inspect` run prints a profile built by the inspector, which
the toolkit's tests check against that schema. A single run is not validated
against the schema when it prints.

## Structures

| Structure | Properties |
|---|---|
| Observation | `status`, `value`, `reason`, `evidence` |
| Count observation | `status`, `fileCount`, `reason`, `evidence` |
| Environment entry | An observation plus `support` |
| Indicator set | `status`, `reason`, `items` (each item has `id` and `evidence`) |
| Test source sets | `status`, `reason`, `items` (each item is a test source set) |
| Evidence | `path`, `line`, `rule` |

Not every field is an observation: `discovery`, `support`, `findings`, plugin
entries and catalog entries have their own shapes, listed below.

## Observation statuses

| Status | Means | Value | Reason | Evidence |
|---|---|---|---|---|
| `detected` | A rule matched in a file that was read | The value; may be empty when the fact is a presence | Empty | At least one entry |
| `not-detected` | Every place the rule looks was read and holds nothing | Empty | What was absent | May be empty |
| `unknown` | The fact cannot be established statically, or a needed file is missing or unreadable | Empty | Why | May point at the construct that prevented it |

Evidence is a path relative to the project root, a 1-based line (0 when the
evidence is the existence of the file or directory) and the id of the rule
that matched. Evidence lists hold at most 5 entries.

A count observation's `fileCount` is greater than 0 exactly when its status is
`detected`. An indicator set's or test source sets' `items` is not empty
exactly when its status is `detected`.

## Top-level fields

| Field | Contents |
|---|---|
| `schemaVersion` | `1` |
| `tool` | `"aat inspect"` |
| `discovery` | `mode` (always `static`), `buildScriptsExecuted` (always `false`), `filesRead` (a count), `limitReached` (boolean). Produced by the inspector run; not read from a project file |
| `support` | `status` (`supported`, `partial`, `unsupported`) and sorted `reasons`. A classification derived by the inspector; not read from a project file |
| `workspace` | Observations `gradleRoot`, `settingsFile`, `rootBuildFile`, `dsl`, `wrapper`, `buildSrc` |
| `settings` | Observations `projectName` and `moduleInventory` |
| `versionCatalog` | `file` (observation), `libraries`, `plugins`; see [Version catalog](#version-catalog) |
| `environment` | `gradle`, `androidGradlePlugin`, `kotlin`: environment entries |
| `modules` | One entry per module, sorted by Gradle path: the root project and each project named by a literal `include`. A parent of an included path, such as `:core` for `:core:data`, is listed only when it is included, has a `projectDir`, or has a build file (or one that cannot be ruled out); a plain folder is not a module |
| `findings` | Sorted by path, line, code and message |

Per module: `path` (`:` for the root project), `directory` (relative to the
inspected root; empty when unknown; the root project's directory is the Gradle
root, which is not `.` when `nested-gradle-root` is reported), `declaredIn`
(evidence; empty for the root project), `buildFile` (observation),
`buildScript`, `sources`, `indicators` and `testSourceSets`.

- `buildScript`: observations `dsl`, `type`, `namespace`, `compileSdk`,
  `minSdk`, `targetSdk`, and `plugins`, a list of `id`, `version`, `applied`
  and `evidence`.
- `sources`: count observations `kotlin`, `java`, `xmlLayouts` and observation
  `compose`.
- `indicators`: indicator sets `dependencyInjection`, `persistence`,
  `networking`.
- `testSourceSets`: items with `name`, `kind` (`unit`, `instrumented` or
  `fixtures`), `directory`, `kotlinFiles`, `javaFiles` and `evidence`.
- A finding has `code`, `severity` (`unsupported`, `warning` or `info`),
  `path`, `line` and `message`.

## Evidence for each kind of fact

- A detected project observation (a version, a module, a plugin, a source
  count, a catalog entry) is reported with its `path:line` evidence.
- `discovery` and `support` are produced by the inspector, not read from a
  file; attribute them to the inspector output and give no line.
- A module's `declaredIn` may be empty (the root project). Say that no
  evidence was recorded; never invent a line number.

## Environment support levels

Each of `gradle`, `androidGradlePlugin` and `kotlin` has a `support` level.
It is `unknown` unless the version is detected.

| Component | `supported` | `unsupported` | `unverified` |
|---|---|---|---|
| Gradle | 8.0 up to below 9.0 | below 8.0 | 9.0 and newer |
| Android Gradle Plugin | 8.0 up to below 9.0 | below 8.0 | 9.0 and newer |
| Kotlin | 1.9 up to below 3.0 | below 1.9 | 3.0 and newer |

Only the major and minor numbers are compared. A version is a fixed release
(`8.4`, `8.4.2`; two to four numeric parts) or a prerelease (a fixed release,
a `-` and a qualifier). A dynamic selector (`8.+`, `[8.0,9.0)`,
`latest.release`) or a malformed text (`8.4invalid`) has support `unknown`.
The Android Gradle Plugin version is the version declared for one of the ids
`com.android.application`, `com.android.library`,
`com.android.dynamic-feature`, `com.android.test` or
`com.android.kotlin.multiplatform.library`; the Kotlin version is the version
declared for an id that starts with `org.jetbrains.kotlin.`. Several different
declared versions give `unknown` with reason `ambiguous`; none gives
`unknown` with `no-declaration-found`. The Gradle version is the one in the
`distributionUrl` of `gradle/wrapper/gradle-wrapper.properties`.

## Support status

The status is derived in this order.

1. `unsupported` when a finding has one of the codes `no-gradle-project`,
   `unsupported-build-system`, `multiple-gradle-roots` or
   `conflicting-settings-files`. The reasons are exactly those codes.
2. Otherwise `partial` when any of these holds, and the reasons are the
   codes listed here:
   - a finding has severity `unsupported`: the reason is that finding's code;
   - a module's `buildScript.type` is `unknown` with reason
     `convention-plugin`: reason `convention-plugin`;
   - a module's `buildScript.type` is `unknown` with reason
     `unresolved-alias`, `not-literal` or `ambiguous`: reason
     `module-type-unknown`;
   - a finding has code `limit-reached`: reason `discovery-limit-reached`;
   - a finding has code `unreadable-directory` or `unreadable-path`: reason
     `discovery-incomplete`;
   - `settings.moduleInventory` is `unknown`: reason
     `module-inventory-unknown`;
   - an environment entry has support `unsupported`, `unverified` or
     `unknown`: reason `environment-unsupported`, `environment-unverified` or
     `environment-unknown`.
3. Otherwise `supported`, with no reasons.

The reasons are sorted and listed once. An ordinary absence, such as a module
with no test source set, does not change the status. Support describes how
much of the project the static rules cover. It says nothing about whether the
project builds.

## Support reasons

| Code | Meaning |
|---|---|
| `no-gradle-project` | Workspace finding of the same code |
| `unsupported-build-system` | Workspace finding of the same code |
| `multiple-gradle-roots` | Workspace finding of the same code |
| `conflicting-settings-files` | Workspace finding of the same code |
| `convention-plugin` | A module's type is unknown because it applies plugins that are not recognised |
| `module-type-unknown` | A module's type is unknown because of an unresolved alias, a plugin id that is not a literal or conflicting Android plugins |
| `discovery-limit-reached` | A walk or list limit cut a search |
| `discovery-incomplete` | A directory or path could not be listed or examined |
| `module-inventory-unknown` | The module list may be incomplete |
| `environment-unsupported` | A version is below the supported range |
| `environment-unverified` | A version is newer than the rules target |
| `environment-unknown` | A version is not detected, dynamic or malformed |

Every finding with severity `unsupported` (see the finding table) is also a
support reason under its own code.

A code that this file does not list, returned by the command in a reason,
finding or support reason, is reported as it is: the code, its status or
severity and its message. It is never dropped, renamed or reworded.

## Reason codes

The `reason` of an observation that is not `detected`.

| Code | Status | Meaning |
|---|---|---|
| `file-missing` | unknown | The file that would hold the fact does not exist |
| `no-gradle-root` | unknown | No Gradle root was found; nothing below it was inspected |
| `ambiguous` | unknown | Several candidates and no static rule to choose, for example both `build.gradle` and `build.gradle.kts`, or conflicting Android plugins |
| `not-literal` | unknown | The value is computed, not a literal |
| `dynamic-include` | unknown | A settings `include` argument is not a string literal; the module list may be incomplete |
| `conditional-include` | unknown | A literal `include` is inside a block or after a condition, so it may not run; the module list may be incomplete |
| `file-too-large` | unknown | The file is over the read limit |
| `not-utf8` | unknown | The file is not valid UTF-8 |
| `unreadable` | unknown | The file or directory could not be read or listed |
| `symbolic-link` | unknown | The path is a symbolic link and was not followed |
| `not-regular-file` | unknown | The path is not a regular file |
| `parse-error` | unknown | The version catalog is not valid TOML |
| `limit-reached` | unknown | A walk or list limit stopped the search |
| `convention-plugin` | unknown | The module applies plugins that are not recognised, so build logic lives elsewhere and an absence cannot be claimed |
| `unresolved-alias` | unknown | A `libs.` reference has no entry in the catalog |
| `module-directory-missing` | unknown | The module is included but its directory does not exist |
| `no-declaration-found` | unknown | No declaration of the plugin or version was found in any file read |
| `custom-source-sets` | unknown | A `sourceSets` block exists and no standard test source set directory was found |
| `not-present` | not-detected | The optional file or directory does not exist |
| `no-android-block` | not-detected | The build script has no `android` block |
| `not-declared` | not-detected | The file or block was read and does not declare the value |
| `no-type-plugin` | not-detected | No plugin that sets a module type is applied |
| `no-source-directory` | not-detected | The module has no `src` directory |
| `no-kotlin-source` | not-detected | The source tree holds no Kotlin file |
| `no-java-source` | not-detected | The source tree holds no Java file |
| `no-layout-resource` | not-detected | The source tree holds no layout resource |
| `no-compose-indicator` | not-detected | No Compose rule matched |
| `no-known-indicator` | not-detected | No indicator rule of that category matched |
| `no-test-source-set` | not-detected | `src` exists and holds no test source set directory |

## Finding codes

| Code | Severity | When |
|---|---|---|
| `no-gradle-project` | unsupported | No settings or build file at the root or up to two levels below it |
| `unsupported-build-system` | unsupported | No Gradle root, and a Maven, Bazel or Buck file at the root |
| `multiple-gradle-roots` | unsupported | No settings file at the root and several below it at the same depth |
| `conflicting-settings-files` | unsupported | `settings.gradle` and `settings.gradle.kts` in the same Gradle root |
| `dynamic-module-inclusion` | unsupported | An `include` argument is not a string literal |
| `conditional-module-inclusion` | unsupported | A literal `include` is inside a block or after a condition, so whether the module is included cannot be decided statically |
| `composite-build` | unsupported | `includeBuild` outside `pluginManagement`, or `includeFlat`; included builds are not inspected |
| `custom-project-directory` | unsupported | A `projectDir` assignment that is not `file("<relative literal>")` |
| `conditional-project-directory` | unsupported | A `projectDir` assignment inside a block or after a condition; the directory is not known |
| `kotlin-multiplatform` | unsupported | A Kotlin Multiplatform plugin is applied |
| `settings-file-missing` | warning | The Gradle root was found through a build file only |
| `file-too-large` | warning | A file needed for an observation is over the read limit |
| `not-utf8` | warning | A file needed for an observation is not valid UTF-8 |
| `unreadable-file` | warning | A file needed for an observation could not be read |
| `unreadable-directory` | warning | A directory could not be listed; the search is incomplete |
| `unreadable-path` | warning | A path could not be examined |
| `limit-reached` | warning | A walk or list limit was reached |
| `module-directory-missing` | warning | An included module has no directory |
| `build-file-missing` | warning | A module directory has no build file |
| `conflicting-build-files` | warning | `build.gradle` and `build.gradle.kts` in one directory |
| `custom-version-catalog` | warning | A catalog other than the default one is configured; only the default is read |
| `version-catalog-parse-error` | warning | The default catalog is not valid TOML |
| `unresolved-catalog-alias` | warning | A `libs.` reference has no catalog entry |
| `conflicting-plugin-versions` | warning | One plugin is declared with different versions; none was chosen |
| `custom-source-sets` | warning | A `sourceSets` block in a module build script |
| `nested-gradle-root` | info | The Gradle root is a subdirectory of the inspected root |
| `symbolic-link-skipped` | info | A link was found and not followed |
| `unusual-file-name` | info | A file name is not valid UTF-8 or holds a control character or backslash, and was skipped |
| `included-plugin-build` | info | `includeBuild` inside `pluginManagement`; not inspected |
| `convention-plugin` | info | A module applies plugins that are not recognised |

## Version catalog

`versionCatalog.file` is an observation of `gradle/libs.versions.toml`, the
default catalog. Only that file is read; a catalog configured elsewhere gives
`custom-version-catalog`.

- `libraries`: entries with `alias`, `module` (`group:name`), `version` (empty
  when none is declared or it is not literal) and `evidence`.
- `plugins`: entries with `alias`, `id`, `version` and `evidence`.

A catalog entry is a declaration. It does not show that a module applies the
plugin or uses the library; only a module's `buildScript.plugins` entry with
`applied` true, or a dependency in a build script, shows use.

## Manual inspection

A manual inspection is a best-effort list of observations. It is not
equivalent to `python3 -I -B <toolkit>/scripts/aat.py inspect`, it is not deterministic, and it does not
reproduce every rule. Where a rule below is not applied, report the
observation as `unknown` and say it was not assessed. Read the safety rules in
the skill first; they take priority over everything here.

Apply these rules only to files that the skill's boundary rules allow.

- **Comments and strings.** Ignore text inside `//` and `/* */` comments and
  inside string literals when matching a construct. A construct whose value is
  not a literal string or number is `unknown` with reason `not-literal`.
- **Settings.** Read `settings.gradle.kts` or `settings.gradle`. A literal
  `include(":a:b")` declares module `:a:b` in directory `a/b`. An `include`
  that is not a literal gives `dynamic-include`; one inside a block or after a
  condition gives `conditional-include`. Both make the module inventory
  `unknown`. A `projectDir` assignment is used only when it is
  `file("<relative literal>")` that stays inside the project root. An absolute
  or `..` directory is not inspected and the module's directory is `unknown`.
- **Plugins.** `id("x")`, `id "x"`, `kotlin("x")` (id `org.jetbrains.kotlin.x`),
  `` `java-library` `` and `alias(libs.plugins.x)` in a `plugins` block, and
  `apply plugin: 'x'`, declare plugin `x`. A declaration followed by
  `apply false` is declared but not applied; do not report it as applied.
- **Module type.** From the applied plugins: `com.android.application`,
  `com.android.library`, `com.android.dynamic-feature`, `com.android.test`,
  `org.jetbrains.kotlin.jvm`, `java-library`, `java`; Kotlin Multiplatform
  plugins make the module unsupported (`kotlin-multiplatform`). Two Android
  type plugins are `ambiguous`. A plugin that is not recognised (not a
  `com.android.`, `org.jetbrains.kotlin.`, `com.google.`, `androidx.`,
  `app.cash.`, `io.realm.`, `io.objectbox` or `com.apollographql.` id, nor
  one of `kotlin-android`, `kotlin-kapt`, `kotlin-parcelize`, `kotlin-dsl`,
  `application`, `maven-publish`) makes the type `unknown` with reason
  `convention-plugin`.
- **Android block.** `namespace`, `compileSdk`, `minSdk` and `targetSdk` are
  read only when assigned a literal inside the `android` block.
- **Versions.** Gradle: the `distributionUrl` line of the wrapper properties.
  Android Gradle Plugin and Kotlin: the declared plugin versions. Use the
  support thresholds above; a dynamic or malformed version is `unknown`.
- **Source counts.** Count `.kt` and `.java` files under `<module>/src`, and
  `.xml` files in `src/<set>/res/layout` or `res/layout-*`. Do not count
  files in the directory of another included module nested under this one,
  nor in `build` or `node_modules` directories.
- **Compose.** Detected when the build script sets `compose = true` inside
  `android { buildFeatures { } }`, when the plugin
  `org.jetbrains.kotlin.plugin.compose` is applied, or when a Kotlin file has
  an `import androidx.compose.` line in code (not in a comment or string).
- **Test source sets.** Directories directly under `<module>/src`:
  `testFixtures` is `fixtures`; `androidTest` and `androidTest<Variant>`
  (variant starting with a capital letter) are `instrumented`; `test` and
  `test<Variant>` are `unit`. No other directory is a test source set. A
  `sourceSets` word in the build script makes an empty result `unknown`
  (`custom-source-sets`).
- **Indicators** (dependency injection, persistence, networking) are not
  assessed manually. Report them as `unknown`, not assessed.
- **Limits.** The inspector walks at most 12 directory levels and 20000
  names, reads scripts up to 1 MiB and sources up to 256 KiB, and lists at
  most 500 items. A manual inspection keeps to the same bounds; when it stops
  early, report the search as incomplete.
- **Support status.** Not computed manually as `supported`. Report which of
  the rules above were not applied, and state `partial` or `unsupported` only
  when a condition in [Support status](#support-status) is plainly met.

### Reading the default version catalog

Read `gradle/libs.versions.toml`, if it exists, as a regular file inside the
project root. In `[libraries]`, an entry is a `group:name:version` string, or
a table with `module` (or `group` and `name`) and `version`, where a version
may be a literal, `version.ref = "<key>"` pointing at `[versions]`, or a table
with `require`, `strictly` or `prefer`. In `[plugins]`, an entry is
`"id:version"` or a table with `id` and `version`. Report the alias exactly as
written, the coordinate or id, the version (empty when none), and the line of
the alias key. An entry that fits none of these forms is skipped and
reported as unknown. A catalog that is not valid TOML is `unknown` with
reason `parse-error`.
