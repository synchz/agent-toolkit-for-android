---
description: Explain the Agent Toolkit for Android commands, discovery, aliases and evidence levels, or one help topic.
argument-hint: "[topic]"
allowed-tools:
  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" help *)'
---

# Toolkit help

Topic: `$ARGUMENTS`

Run this command once. Add the topic as one quoted word when one was given:

```
python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" help --format text
```

Do not add shell operators, redirections or other commands. The command
prints fixed help text and changes nothing.

Present the help in your own words, keeping command names and options exact.
If the user asked a question the help does not answer, say so and suggest
`/agent-toolkit-for-android:find` with their question.
