---
description: Search the Agent Toolkit for Android capabilities by problem, synonym, category, name, alias or platform and show a short ranked list with reasons.
argument-hint: "<problem or name> [--kind agent|skill] [--pack PACK] [--platform NAME]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'
---

# Find a capability

Search request: `$ARGUMENTS`

Run this command once, with the search request as quoted words and any of the
options `--kind`, `--pack`, `--platform` or `--limit` that the request names:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find <search words> --format text
```

Do not add shell operators, redirections or other commands. The command reads
the toolkit catalog only. It does not read or change the current project and
never runs Gradle.

Report the ranked list as printed: rank, canonical name, kind, pack, whether it
is installed or only planned, the reasons and the invocation. When a result or
the output carries a notice, show the notice first: it names the canonical
name that replaces a legacy name or alias. If the list is empty, say so and
suggest a broader request or `/agent-toolkit-for-android:help`.

To load the full instructions of one result, the user selects it with
`/agent-toolkit-for-android:find --select <name>`; then run the same command
with `--select <name>` and summarise what it prints. Do not load instructions
for results the user did not select.
