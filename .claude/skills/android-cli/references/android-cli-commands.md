# Android CLI command reference (toolkit subset)

The commands and flags below were checked against the official Android CLI
pages on developer.android.com and the Android Developers Blog post of
15 December 2026 announcing preview, signals, profiler and analyze. Anything
not listed here was not verified for this toolkit: run `android <command> -h`
and read its help before using it. Placeholders such as `<module>` and
`<package>` stand for the consumer project's values.

## Global options

| Option | Meaning |
|---|---|
| `-h`, `--help` | Help for the tool or a command, for example `android preview render -h` |
| `--sdk=<path>` | Use this Android SDK for the command; `android info` shows the default |
| `-v`, `--verbose` | Verbose output; repeat (`-vv`, `-vvv`) for more |
| `-V`, `--version` | Print the version and exit |
| `--no-metrics` | Do not collect usage data for this run |

Defaults: put flags, one per line, in `~/.androidrc` (macOS, Linux) or
`%USERPROFILE%\.androidrc` (Windows).

Install check: `command -v android` or `which android` prints a path when the
CLI is installed.

## Setup and skills

| Command | Purpose |
|---|---|
| `android update` | Install or update to the latest release |
| `android init` | Install or update the base `android-cli` skill |
| `android auth login` | Sign in to a Google account; needed by `signals` and `device remote` |
| `android skills list` | List available skills |
| `android skills find <term>` | Search skills, for example `android skills find compose` |
| `android skills add <name>` | Install or update one skill; `--all` installs every official skill; `--project=<path>` installs into a project root instead of globally |
| `android skills update --all` | Update every installed skill |

`android skills add` overwrites an installed copy of the same skill. Rename a
customized skill's directory to keep local changes.

## Compose previews: `android preview`

Builds the target, then works on its `@Preview` functions (including custom
MultiPreview annotations) without an emulator or IDE.

Build reference (positional, optional): `[system://][path]?[target]`. In a
Gradle workspace the target is `[<project>][@<variant>]`, for example `:app`,
`:app@freeDebug` or `@freeDebug`. The variant defaults to `debug`; name it
when the module has flavors and no `debug` variant. Arguments after `--` go
to the build system verbatim.

### `android preview list`

| Option | Meaning |
|---|---|
| `--all` | Include previews of dependent workspace modules (skips `.gradle`, `third_party` and `external`) |
| `--build-system=<name>` | `gradle`, `bazel` or a custom system from `.androidconfig`; detected by default |
| `--build-working-dir=<dir>` | Directory to resolve the build from; current directory by default |
| `--build-workspace=<dir>` | Workspace root; detected by default |
| `-f`, `--format=text\|json` | One fully qualified name per line (`text`, default) or JSON |

Example: `android preview list :app --all --format=json`

### `android preview render`

| Option | Meaning |
|---|---|
| `--fqn=<fqn>` | Fully qualified preview name, for example `com.example.app.HomeScreenKt.HomeScreenPreview`; at least one is required and it may repeat |
| `--component-tree` | Also write a JSON file with bounds, component names, source locations, semantics, parameters and modifiers |
| `--no-image` | Skip the PNG; requires `--component-tree` |
| `-o`, `--output=<dir-or-file>` | Output directory, or a `.png` or `.json` path; a temporary directory by default |
| `-f`, `--format=text\|json` | Format of the printed result; `text` by default |
| `--daemon` | Keep the renderer running in the background; it stops after 10 minutes idle |
| `--build-system=<name>`, `--build-working-dir=<dir>`, `--build-workspace=<dir>` | As for `list` |

The command prints the absolute paths of the PNG and JSON files it wrote.

Example:

```
android preview render :app --daemon --component-tree \
  --fqn=com.example.app.HomeScreenKt.HomeScreenPreview \
  --output=build/aat-previews
```

### `android preview release`

Stops the background renderer started with `--daemon` and frees its
resources.

## Field signals: `android signals`

Reads Firebase Crashlytics data for an app after `android auth login`.

| Command | Purpose |
|---|---|
| `android signals context` | List the projects and apps the account can read; use `--firebase-app` with the app ID to pick the app |
| `android signals crashes list` | Top crash, ANR and non-fatal issues by user impact |
| `android signals crashes facets` | Break an issue's events down by a dimension such as device or OS version |
| `android signals crashes samples` | List sample events of an issue |
| `android signals crashes describe --include=stack` | Describe an issue with its full stack trace |
| `android signals heaps list`, `describe`, `download` | Heap dumps Crashlytics collected for out-of-memory crashes, downloaded as Perfetto traces |

The exact arguments of each subcommand (issue identifiers, dimensions,
limits, output paths) are given by `android signals crashes <subcommand> -h`
and `android signals heaps <subcommand> -h`; read them before running one.

## Profiling: `android profiler`

Works on a connected device or emulator. Each recording runs in a profiling
session that a background daemon keeps alive and that restores the device
when it ends.

### `android profiler systemtrace`

Records CPU scheduling, thread slices, the frame lifecycle, GPU counters,
memory usage, Vulkan timing and Jetpack Compose composition into a Perfetto
trace.

| Subcommand | Purpose |
|---|---|
| `prepare` | Put the device and app into a profiling state without recording; `--launch` launches the app now |
| `start` | Start a recording; `--package=<package>` targets an app (omit it to trace the whole system), `--launch` starts the app for a startup trace, `--output=<file>.perfetto-trace` names the file |
| `stop` | Stop the recording and pull the trace; `--keep-session` keeps the session for another segment |

Without `--session`, commands use the only active session.

```
android profiler systemtrace start --package=com.example.<app> --launch --output=startup.perfetto-trace
android profiler systemtrace stop
```

### `android profiler heapdump`

`capture` takes a JVM heap snapshot of a process:

| Option | Meaning |
|---|---|
| `--process=<package>` | The process to dump |
| `--gc` | Run garbage collection first |
| `--type=hprof\|perfetto` | `.hprof` (default) needs API 29 or higher and a debuggable app, unless the device runs a `userdebug` or `eng` build; `perfetto` needs API 31 or higher and writes a `.perfetto-java-heap-dump` |
| `--output=<file>` | Output path |

Both formats open in the Android Studio memory profiler.

### `android profiler session`

| Subcommand | Purpose |
|---|---|
| `list` | List active profiling sessions |
| `status` | Query a session's status |
| `terminate` | End a session and restore the device; use it when a trace or capture is stuck |

## Artifacts: `android analyze`

```
android analyze [--analysis=basic,permissions,optimization] [-f json|textproto] <path>...
```

Inspects one or more `.apk`, `.aab`, `.aar` or `.jar` files.

| Category | Reports |
|---|---|
| `basic` | Package name, version name and version code of an app |
| `permissions` | Permissions declared with `<uses-permission>` or `<uses-permission-sdk-23>`, with API ranges; all modules of a bundle; not available for `.jar` |
| `optimization` | Apps: AGP version, uncompressed DEX size, R8 shrinking and optimization settings and ratios, R8 resource optimization status, DEX markers. Libraries: D8, R8 and bundled DEX sizes, keep ratio, kept versus total classes, methods and fields, keep rules with their impact, blocked consumer keep rules, packaged `.so` files and optimization warnings |

All categories run by default. Without `-f` the output is a human-readable
summary; `-f json` suits scripts and CI. Example:
`android analyze --analysis=permissions -f json app-release.apk`.

## Devices and input

| Command | Purpose |
|---|---|
| `android device remote projects` | Find a ready Google Cloud project for Android Device Streaming (after `android auth login`) |
| `android device remote models` | Browse available physical device models |
| `android device remote create` | Reserve a physical device |
| `android device hub` | Open a desktop window that mirrors and controls adb-connected devices |
| `android input` | Tap, scroll, swipe and type with accessibility selectors such as `'text=Submit'` or `'id=email_input,class=EditText'`; see `android input -h` for the action names |

## Sources

- [Overview of Android CLI](https://developer.android.com/tools/agents/android-cli)
- [android preview render](https://developer.android.com/tools/agents/android-cli/commands/preview_render)
- [android preview list](https://developer.android.com/tools/agents/android-cli/commands/preview_list)
- [android profiler systemtrace](https://developer.android.com/tools/agents/android-cli/commands/profiler_systemtrace)
- [android profiler heapdump](https://developer.android.com/tools/agents/android-cli/commands/profiler_heapdump)
- [android profiler session](https://developer.android.com/tools/agents/android-cli/commands/profiler_session)
- [android analyze](https://developer.android.com/tools/agents/android-cli/commands/analyze)
- [android skills add](https://developer.android.com/tools/agents/android-cli/commands/skills_add)
- [What's new in Android CLI and skills](https://developer.android.com/blog/posts/android-cli-skills-compose-previews-crashlytics-profiling), Android Developers Blog, 15 December 2026
