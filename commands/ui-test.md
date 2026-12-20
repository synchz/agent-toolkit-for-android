---
description: Judge a screen's UI interaction, accessibility and motion, test layers and device evidence, for Compose or XML without Compose migration, and report the emulator versus physical-device gap.
argument-hint: "<request-file> [project-path]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" ui-test *)'
---

# UI test gate

Request file and project path: `$ARGUMENTS` (the project is the current
directory when no path is given)

Run this command once, with each path as one quoted argument:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" ui-test --root <project-path> --input <request-file> --format text
```

Do not add shell operators, redirections or other commands. The command reads
the request only. It runs no test, no Gradle task and no device tool and
writes nothing.

Report whether the gate passed, each layer from T03 to T08 with its verdict,
every interaction, accessibility and motion problem, the Compose migration
statement and the device level. Always show the physical-device verification
gap when it is printed; never describe emulator evidence as a physical device
result. For writing the tests and the request, suggest the
`/agent-toolkit-for-android:compose-ui-testing-patterns` skill.
