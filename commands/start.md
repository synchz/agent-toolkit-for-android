---
description: Start with Agent Toolkit for Android in the current project. Reports installed packs, missing tools and project facts, and suggests a safe first capability, without changing any file.
argument-hint: "[project-path]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" start *)'
---

# Start

Project path: `$ARGUMENTS` (the current directory when empty)

Run this command once, with the project path as one quoted argument:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" start --root <project-path> --format text
```

Do not add shell operators, redirections or other commands. The command reads
files only. It never runs Gradle, the wrapper or any project script and
writes nothing.

Summarise the output in this order: the toolkit version and installed packs,
missing or unverified tools, the project facts, and the suggested first
capability with its invocation. Offer that suggestion as the next step; do not
start it, edit files or run builds unless the user asks.
