# Plugin commands

The toolkit's plugin commands are the files in the `commands/` directory at
the repository root. Claude Code loads every Markdown file there as a
command, so this page lives under `docs/` instead of a `commands/README.md`.

Type a command in a Claude Code session that has the plugin loaded (see
[installation.md](installation.md)). Every command has the
`agent-toolkit-for-android:` prefix, so it never shadows a built-in command
such as `/help`. A manual copy installs no plugin commands.

Each command runs one read-only `aat` subcommand,
`python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" <subcommand>`, and its
frontmatter pre-approves only that command line. None of them writes a file,
runs Gradle or opens a network connection. The `vibe` command pre-approves
only `vibe preview` and `vibe status`.

| Command | Arguments | What it does | Terminal equivalent |
|---|---|---|---|
| `/agent-toolkit-for-android:start` | `[project-path]` | Reports installed packs, missing tools and project facts, and suggests a safe first capability, without changing any file | `aat start --root PATH` |
| `/agent-toolkit-for-android:doctor` | `[project-path]` | Diagnoses the prerequisites, with tool versions and operating system support, without changing anything | `aat doctor --tools --root PATH` |
| `/agent-toolkit-for-android:help` | `[topic]` | Explains the commands, discovery, aliases and evidence levels, or one help topic | `aat help [TOPIC]` |
| `/agent-toolkit-for-android:find` | `<problem or name> [--kind agent\|skill] [--pack PACK] [--platform NAME]` | Searches the capabilities by problem, synonym, category, name, alias or platform and shows a short ranked list with reasons | `aat find QUERY` |
| `/agent-toolkit-for-android:agents` | `[search words] [--pack PACK] [--status STATUS]` | Lists the agents with short routing summaries | `aat agents` |
| `/agent-toolkit-for-android:skills` | `[search words] [--pack PACK] [--status STATUS]` | Lists the skills with short routing summaries | `aat skills` |
| `/agent-toolkit-for-android:inspect` | `[project-path]` | Inspects an Android project statically and summarises its build layout, modules, versions and findings without running Gradle or any project script | `aat inspect --root PATH` |
| `/agent-toolkit-for-android:ui` | `<request-file> [project-path]` | Normalizes a screen request from Figma, a screenshot, plain English, an existing screen, a wireframe or mixed sources into one screen contract | `aat ui --root PATH --input FILE` |
| `/agent-toolkit-for-android:ui-test` | `<request-file> [project-path]` | Judges a screen's UI interaction, accessibility and motion, test layers and device evidence, for Compose or XML without Compose migration, and reports the emulator versus physical-device gap | `aat ui-test --root PATH --input FILE` |
| `/agent-toolkit-for-android:visual-diff` | `<spec-file> [project-path]` | Compares rendered PNG screenshots with immutable reference images under calibrated tolerances and holds any baseline update until a reviewer other than the author approves its exact digest | `aat visual-diff --root PATH --input FILE` |
| `/agent-toolkit-for-android:vibe` | `<prompt-or-brief-file> [project-path]` or `status <run-dir>` | Vibe Mode: previews the requirements, business questions, multi-epic plan and traceability of a prompt or brief, or reports an existing run, without changing any file | `aat vibe preview`, `aat vibe status` |

The interactive coordination entry point,
`/agent-toolkit-for-android:orchestrate`, is not a plugin command: it is the
`orchestrate` skill, which Claude Code namespaces with the plugin name like
every plugin skill. There is no `commands/orchestrate.md`. Unlike the
commands above it can lead to writing work, but only through `aat orchestrate`
or `aat vibe start`, which it runs after the user agrees and through the
normal permission prompt; see
[orchestration.md](orchestration.md#interactive-coordination).

The descriptions above follow the `description` field of each command file.
In the terminal, `aat` means `python3 <toolkit>/scripts/aat.py`; every
option is in [cli.md](cli.md), and the discovery commands are described in
[cli.md](cli.md#discovery). The evidence for the commands is in
[status.md](status.md).

See also the [user guide](user-guide.md#commands).
