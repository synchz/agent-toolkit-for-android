---
description: Compare rendered PNG screenshots with immutable reference images under calibrated tolerances and hold any baseline update until a reviewer other than the author approves its exact digest.
argument-hint: "<spec-file> [project-path]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" visual-diff *)'
---

# Visual diff

Spec file and project path: `$ARGUMENTS` (the project is the current
directory when no path is given)

Run this command once, with each path as one quoted argument:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" visual-diff --root <project-path> --input <spec-file> --format text
```

Do not add shell operators, redirections or other commands. The command reads
the PNG files the spec names inside the project. It renders nothing, runs no
build and writes nothing; it never updates a reference image.

Report each pair's verdict and changed share, the tolerance and whether it is
calibrated, and each baseline update as held or approved with its problems.
Do not approve a baseline update yourself and do not suggest widening a
tolerance to make a diff pass. A visual match does not prove behavior; suggest
`/agent-toolkit-for-android:ui-test` as well.
