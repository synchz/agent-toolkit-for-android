# Troubleshooting

Problems when installing or using the toolkit in an Android app. Problems
with the toolkit's own tests are under "Common problems" in
[development.md](development.md).

Only Claude Code 2.1.332 on Linux has been tested. On another version or
platform, a difference may be a real incompatibility; see
[compatibility.md](compatibility.md).

## A plugin command failed

Follow "If a plugin command fails" in [installation.md](installation.md). It
says how to see what is left and how to recover without rerunning a block
that would uninstall first.

## The skill or agent is not listed after a plugin install

- Start a new Claude Code session in the app repository after installing.
- Look for the namespaced names,
  `agent-toolkit-for-android:android-select-architecture` and
  `agent-toolkit-for-android:android-architect`, not the plain names.
- Run `claude plugin list` in the app directory and check that "Read from"
  names your toolkit clone. The clone must stay in place while the plugin is
  installed.
- `claude plugin details agent-toolkit-for-android` has shown Agents (0) while a
  session named the agent. This was observed and is unexplained; it does not
  by itself mean the agent is missing. See
  [verification/plugin-distribution.md](verification/plugin-distribution.md).

## The skill or agent is not listed after a manual copy

Claude Code watches the `.claude/skills/` and `.claude/agents/` folders that
existed when the session started. If either was created later, restart
Claude Code in the app repository; for skills, `/reload-skills` is the
documented alternative.
Manual-copy discovery has not been run for this toolkit. See "After you copy"
in [installation.md](installation.md).

## Both a plugin and a manual copy are installed

A project copy of the agent shadows the plugin agent, and the skill may be
listed under both names. Pick one path and remove the other. See "Do not
install both ways" in [installation.md](installation.md).

## `aat doctor` reports a problem

`python scripts/aat.py doctor --root <toolkit clone>` prints one line per
check. Exit 3 means a required check is MISSING, UNSUPPORTED or UNKNOWN, for
example Python older than 3.11 or no `claude` on PATH. UNVERIFIED for
`claude` means a version this toolkit was not tested with; it does not change
the exit code. See [cli.md](cli.md).

## Files are left after removal

The cached plugin copy and `.claude/settings.local.json` in your app may
stay after removal. Both are described, with what to do, under "Leftovers
observed after removal" in [installation.md](installation.md).
