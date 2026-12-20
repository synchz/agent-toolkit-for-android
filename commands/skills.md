---
description: List the Agent Toolkit for Android skills with short routing summaries, filtered by pack, status or a search request.
argument-hint: "[search words] [--pack PACK] [--status STATUS]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" skills *)'
---

# List skills

Request: `$ARGUMENTS`

Run this command once, adding any search words and the `--pack` or `--status`
options that the request names:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" skills --format text
```

Do not add shell operators, redirections or other commands. The command reads
the toolkit catalog only and changes nothing.

Show the list as printed. Separate the installed skills, which can be invoked
now with the invocation shown, from the planned ones, which are recorded in
the catalog but not implemented. Never present a planned skill as available.
