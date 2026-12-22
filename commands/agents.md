---
description: List the Agent Toolkit for Android agents with short routing summaries, filtered by pack, status or a search request.
argument-hint: "[search words] [--pack PACK] [--status STATUS]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" agents *)'
---

# List agents

Request: `$ARGUMENTS`

Run this command once, adding any search words and the `--pack` or `--status`
options that the request names. `--status` accepts `installed`, `planned` or
a catalog status (`implemented`, `partially_implemented`, `missing`,
`blocked`, `verified`):

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" agents --format text
```

Do not add shell operators, redirections or other commands. The command reads
the toolkit catalog only and changes nothing.

Show the list as printed. Separate the installed agents, which can be asked
for by name now, from the planned ones, which are recorded in the catalog but
not implemented. Never present a planned agent as available.
