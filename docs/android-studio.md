# Android Studio workflows

This page shows how to run the toolkit's deterministic commands from Android
Studio: in its Terminal tool window, and as External Tools in its menus. The
presets come from one read-only command, `aat studio-config --root PATH`:

```
python3 scripts/aat.py studio-config --root PATH [--format text|json|xml]
```

`studio-config` prints presets for five commands: `aat inspect`,
`aat doctor`, `aat verify`, `aat gate` and `aat security-audit`. It writes no
file. It never opens or changes an Android Studio configuration directory or
the project, starts no process and opens no network connection. Its only
check of `--root` is whether `settings.gradle.kts` or `settings.gradle`
exists there, reported as `android project yes` or `no`. The output holds no
absolute path: the project is the IDE macro `$ProjectFileDir$` (or `.` in the
terminal), and the toolkit is `$AAT_TOOLKIT$` in the IDE and `$AAT_TOOLKIT`
in the terminal. You define it once, as described below.

| Format | Output |
|---|---|
| `text` (default) | Each preset with its terminal command and its External Tools program, arguments and working directory |
| `json` | One document with `presets`, `externalToolsXml`, `androidProject`, `toolSet` and `toolkitVariable` |
| `xml` | An External Tools file for the tool group `Agent Toolkit for Android`, built with the standard library's XML writer |

Evidence: the generator, its three formats and its read-only behaviour are
covered by `scripts/test_studio_config.py`. The presets have not been
imported into or run from an Android Studio installation; see
[status.md](status.md).

## Point at the toolkit

The presets find `scripts/aat.py` through a variable named `AAT_TOOLKIT`
that holds the path of your toolkit clone.

- **Terminal**: export it in your shell profile, for example
  `export AAT_TOOLKIT="<path to the toolkit clone>"`, or add it under
  **Settings | Tools | Terminal | Environment variables**.
- **External Tools**: add a path variable named `AAT_TOOLKIT` under
  **Settings | Appearance & Behavior | Path Variables**. If your Android
  Studio version leaves `$AAT_TOOLKIT$` unexpanded in External Tools, edit
  each tool's arguments and put the toolkit path in its place.

On macOS, **Settings** is under the **Android Studio** menu; elsewhere it is
under **File**. If Python is started as `py` or `python` on your machine,
change the program `python3` in each tool or command.

## Terminal workflow

Open the Terminal tool window (**View | Tool Windows | Terminal**). It starts
in the project root, so every preset uses `--root .`. Print the commands:

```
python3 "$AAT_TOOLKIT/scripts/aat.py" studio-config --root .
```

The terminal presets, in the usual order of a change:

| Step | Preset | Command |
|---|---|---|
| 1 | `aat doctor` | `python3 "$AAT_TOOLKIT/scripts/aat.py" doctor --root . --tools` |
| 2 | `aat inspect` | `python3 "$AAT_TOOLKIT/scripts/aat.py" inspect --root .` |
| 3 | `aat verify` | `python3 "$AAT_TOOLKIT/scripts/aat.py" verify --root . --gradle-task :app:testDebugUnitTest --criterion unit-tests --revision "$(git rev-parse HEAD)" --out build/aat-evidence.json` |
| 4 | `aat gate` | `python3 "$AAT_TOOLKIT/scripts/aat.py" gate --root . --evidence build/aat-evidence.json --revision "$(git rev-parse HEAD)"` |
| 5 | `aat security-audit` | `python3 "$AAT_TOOLKIT/scripts/aat.py" security-audit --root "$AAT_TOOLKIT"` |

- `doctor` and `inspect` change nothing and never run Gradle.
- `verify` runs one allowed Gradle task when the head of the checkout is
  the given commit and no tracked file has changed, and writes its evidence
  to `build/aat-evidence.json`. Change
  `--gradle-task` and `--criterion` to the task and acceptance criterion you
  check; [verifier.md](verifier.md) lists the allowed tasks. The `build/`
  directory must exist; a Gradle build of the project creates it.
- `gate` accepts or rejects that evidence for the same commit.
- `security-audit` checks the toolkit itself, not the project. The preset
  never passes `--write-manifests`, so it writes nothing.

Commands, options and exit codes are described in [cli.md](cli.md).

## Import the External Tools

1. Close Android Studio. It reads External Tools files when it starts and
   may overwrite the file when it exits.
2. Save the XML preset as a file named after its tool group:

   ```
   python3 "$AAT_TOOLKIT/scripts/aat.py" studio-config --root . --format xml > "Agent Toolkit for Android.xml"
   ```

3. Move that file into the `tools` directory of your Android Studio
   configuration directory. Create `tools` if it does not exist. The
   configuration directory is, for an Android Studio version `<version>`:
   - Linux: `~/.config/Google/AndroidStudio<version>/`
   - macOS: `~/Library/Application Support/Google/AndroidStudio<version>/`
   - Windows: `%APPDATA%\Google\AndroidStudio<version>\`

   The generator never writes there; this step is yours, so you can read
   the file first.
4. Start Android Studio and define the `AAT_TOOLKIT` path variable if you
   have not already.
5. Open **Settings | Tools | External Tools**. The group
   `Agent Toolkit for Android` lists `aat inspect`, `aat doctor`,
   `aat verify`, `aat gate` and `aat security-audit`.

To add the tools by hand instead, click **+** in **Settings | Tools |
External Tools** and copy the program, arguments and working directory of
each preset from the text output.

Each tool runs with the project root as its working directory and shows its
output in the Run tool window. `aat verify` and `aat gate` contain the
`$Prompt$` macro, so Android Studio asks for the commit to check when they
start; paste the full 40-character id from `git rev-parse HEAD`. After a tool
finishes, Android Studio reloads files from disk, so the evidence written by
`aat verify` appears in the project view.

To remove the tools, delete the group in **Settings | Tools | External
Tools**, or delete the file from the `tools` directory while Android Studio
is closed.

## Run the tools

The tools appear under **Tools | External Tools** and in the project view's
context menu under **External Tools**. They can also be found by name with
**Help | Find Action**.

## Keybindings and task flow

Assign shortcuts under **Settings | Keymap**: expand **External Tools |
Agent Toolkit for Android**, select a tool and choose **Add Keyboard
Shortcut**. The keymap warns when a shortcut is already taken; pick another
one rather than removing a built-in binding.

A suggested layout, one key per step of the flow above:

| Tool | Suggested shortcut |
|---|---|
| `aat doctor` | Ctrl+Alt+Shift+1 |
| `aat inspect` | Ctrl+Alt+Shift+2 |
| `aat verify` | Ctrl+Alt+Shift+3 |
| `aat gate` | Ctrl+Alt+Shift+4 |
| `aat security-audit` | Ctrl+Alt+Shift+5 |

On macOS, use Cmd in place of Ctrl if that suits your keymap. These are
suggestions, not defaults: neither Android Studio nor the toolkit sets them.

A typical session:

1. Run `aat doctor` once per machine or after a tool upgrade.
2. Run `aat inspect` when you open an unfamiliar project or change its
   build layout.
3. Commit the change, then run `aat verify` for the commit.
4. Run `aat gate` on the evidence before you report the change as done.
5. Run `aat security-audit` after you update the toolkit clone.
