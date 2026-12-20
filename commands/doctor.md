---
description: Diagnose the prerequisites of Agent Toolkit for Android, with tool versions and operating system support, without changing anything.
argument-hint: "[project-path]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" doctor *)'
---

# Doctor

Project path: `$ARGUMENTS` (the current directory when empty)

Run this command once, with the project path as one quoted argument:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" doctor --root <project-path> --tools --format text
```

Do not add shell operators, redirections or other commands. The command reads
version files and asks `git`, `java` and `claude` for their versions; it never
runs Gradle and writes nothing.

Report each check with its status. For every MISSING, UNSUPPORTED, UNVERIFIED
or UNKNOWN check, give the fallback printed with it, for example that source
and JVM tests remain possible while device tests stay blocked without `adb`.
Do not install or change anything yourself.
