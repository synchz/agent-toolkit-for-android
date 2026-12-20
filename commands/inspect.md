---
description: Inspect an existing Android project statically and summarise its build layout, modules, versions and findings without running Gradle or any project script.
argument-hint: "[project-path]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" inspect *)'
---

# Inspect

Project path: `$ARGUMENTS` (the current directory when empty)

Run this command once, with the project path as one quoted argument:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" inspect --root <project-path> --format text
```

Do not add shell operators, redirections or other commands. The command reads
files as text. It never runs Gradle, the wrapper, a JVM or any project script
and writes nothing.

Summarise the support status and its reasons, the modules with their types,
the environment versions and each finding. Report unknown values as unknown;
do not guess them. For a detailed report with the file and line of each fact,
suggest the `/agent-toolkit-for-android:android-inspect-project` skill.
