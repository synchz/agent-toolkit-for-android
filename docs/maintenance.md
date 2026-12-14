# Maintenance helpers

`scripts/maintenance.py` holds four checks for keeping an app healthy. It works
on plain data, contacts no provider, runs no build and uses only the standard
library.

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

## Status

Fixture tests only (`scripts/test_maintenance.py`). No provider was contacted,
no real build ran during a bisection, and no compatibility table is shipped.
There is no command line entry.
