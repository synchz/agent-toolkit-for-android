---
description: Vibe Mode. Turn a product prompt or brief into normalized requirements, business clarification questions, a dependency-ordered multi-epic plan with skills and agents per task, and requirement-to-check traceability, or report an existing Vibe Mode run, without changing any file.
argument-hint: "<prompt-or-brief-file> [project-path] | status <run-dir>"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" vibe preview *)'
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" vibe status *)'
---

# Vibe Mode

Arguments: `$ARGUMENTS`

When the arguments start with `status`, run this command once, with the run
directory as one quoted argument:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" vibe status --run-dir <run-dir> --format text
```

Otherwise run this command once. Pass a brief file with `--brief <file>` or
the product prompt as one quoted `--prompt` argument; add `--mode existing`
when the project already holds an Android Gradle build:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" vibe preview --project-root <project-path> --brief <brief-file> --format text
```

Do not add shell operators, redirections or other commands. Both commands
read files only. They never run Gradle, the wrapper or any project script,
start no session and write nothing.

Report the run state, the requirements with their ids and MVP boundary, every
pending clarification question with its options, the epic order with its
dependencies, the tasks with their suggested skills and agents, and the
traceability coverage and problems.

Never answer a clarification question yourself and never pick an option for
the user: only the owner or a delegated architect named at start may answer,
in their own name and role. Starting, answering, resuming, amending and
exporting a run write its run directory, so they are not run from this
command. When the user asks for one, show the matching `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" vibe start`,
`answer`, `resume`, `amend` or `export` command line from docs/vibe-mode.md
and let the user run it or approve it.
