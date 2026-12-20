# Maintenance helpers

`scripts/maintenance.py` holds four checks for keeping an app healthy and the
install, upgrade and rollback of the toolkit's skills and agents in a project.
The checks work on plain data; the installation functions write only under the
project root they are given. Nothing contacts a provider or runs a build, and
only the standard library is used.

## Review provider mappings

`normalize_thread(mapping, payload)` turns a review thread from any provider
into one shape: id, state (`open` or `resolved`), file, line, body and author. A
mapping gives a JSON Pointer for each field and a map from the provider's state
values to `open` or `resolved`. Two providers with different layouts give the
same normalized thread through two mappings and no code change. A missing
field, a state the mapping does not know and a line that is not a positive
integer are errors, never guesses. State values are compared as given, so a
mapping lists the exact values (for example the strings `"true"` and `"false"`).
`check_mapping` reports an incomplete mapping.

## Version compatibility

`check_versions(versions, table)` applies a compatibility table to the project's
Android Gradle plugin, Gradle, JDK and Kotlin versions. The table is supplied by
the project, taken from the official release notes of its own toolchain, because
those facts change and this repository does not carry them. The most specific
AGP prefix wins, versions are compared as numbers, and an AGP version missing
from the table is reported, not accepted.

## Deprecation scan

`scan_deprecations(files)` finds removed dependency configurations, `jcenter()`
and the removed synthetic view plugin in build files, with the file, line and
suggested replacement. Comment lines are skipped. A project can pass its own
rules.

## Regression isolation

`bisect(commits, passes)` finds the first failing commit with a binary search,
calling a check function that the caller supplies (for example the independent
verifier). It first requires the oldest commit to pass and the newest to fail,
and says `not-a-regression` or `no-good-baseline` otherwise. `route_repair`
maps the files of the culprit commit to their owners, most specific path first,
or to the lead. The search assumes one change from passing to failing.

## Install, upgrade and rollback

`install(source, project, version)`, `upgrade(source, project, version)`,
`rollback(project)` and `verify_installation(project)` copy the toolkit's
skills and agents (`.claude/skills/` and `.claude/agents/`) into a project and
record each file's SHA-256 digest in `.aat/install-manifest.json`. They write
only those toolkit files, the manifest and `.aat/backups/`.

- A clean install refuses to run twice and refuses to overwrite a file that
  already exists; a copy that fails part way is undone.
- An upgrade first checks the installed files. A file the user changed, or a
  new toolkit file whose path the project already uses, stops it as
  `conflict` with nothing written. Otherwise the installed files are backed
  up, files the new version dropped are removed and the new files are copied.
  Files the toolkit did not install, such as `.claude/settings.json`,
  `CLAUDE.md` or the project's own skills, are never touched. If the copy
  fails the backup is restored and the result is `rolled-back`.
- A rollback restores the latest backup exactly, removes it and verifies the
  digests.
- Paths are handled as relative POSIX paths. Backslashes are read as
  separators, so Windows-style paths work; absolute paths, drive letters, `~`
  and `..` are refused, and a linked `.claude` or `.aat` stops every step.

## Upgrading over existing run stores

Run checkpoints (`checkpoint.json` in an orchestration run store, outside the
project) are sealed with `integritySha256` from this version on. A checkpoint
written by an earlier version has no seal. When it is the only checkpoint of
its run (no `checkpoint.prev.json`), `aat orchestrate-resume`,
`aat orchestrate-approve` and every other load refuse it with the message
"checkpoint predates integrity seals ... start a new run". It is not accepted
and sealed, because a seal added on load would also bless a checkpoint whose
seal was stripped, and it is not moved to `quarantine/`, because it is not
damaged: the file stays where it is for inspection. Finish or cancel
in-flight runs before upgrading, or start them again afterwards.

An unsealed checkpoint next to a `checkpoint.prev.json` cannot be a legacy
file, since the sealing store keeps a previous checkpoint after its second
save; it is treated as tampered, quarantined and replaced by the previous
sealed checkpoint.

## Status

Fixture tests only (`scripts/test_maintenance.py`). No provider was contacted,
no real build ran during a bisection, and no compatibility table is shipped.
The installation functions are exercised on temporary projects by
`scripts/test_maintenance.py` and by the `install_upgrade_rollback` drill of
`aat reliability-drills` with this repository's real skills and agents, on
Linux with Python 3.11; macOS and Windows runs are not recorded. They have
no command line entry of their own, and the documented installation methods
in [installation.md](installation.md) are unchanged.
