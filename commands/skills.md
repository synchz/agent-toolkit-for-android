---
description: List the Agent Toolkit for Android skills with short routing summaries, filtered by pack, status or a search request.
argument-hint: "[search words] [--pack PACK] [--status STATUS]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" skills *)'
---

# List skills

Request: `$ARGUMENTS`

Run this command once, adding any search words and the `--pack` or `--status`
options that the request names. `--status` accepts `installed`, `planned` or
a catalog status (`implemented`, `partially_implemented`, `missing`,
`blocked`, `verified`):

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" skills --format text
```

Do not add shell operators, redirections or other commands. The command reads
the toolkit catalog only and changes nothing.

Show the list as printed. Separate the installed skills, which can be invoked
now with the invocation shown, from the planned ones, which are recorded in
the catalog but not implemented. Never present a planned skill as available.

This command only lists skills from the catalog. It is not the consolidated
`skills` capability (SK-169): `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find skills` and `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" show skills` resolve
that name to the `orchestrate` skill, which routes a task to the right skill
or specialist. Suggest that skill when the user wants a task routed rather
than a list.
