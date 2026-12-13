# Consumer baseline

How to get a known starting point for an Android app before the toolkit
changes anything. Nothing here runs Gradle.

## Steps

1. `python scripts/aat.py doctor --root .` reports prerequisites. The
   `android-sdk` and `java` checks are informational: a missing SDK is shown
   as MISSING and does not change the exit code, so a machine without an SDK
   can still inspect a project.
2. `python scripts/aat.py inspect --root <app> --format json` prints a static
   profile: layout, modules, versions and test source sets, each with the file
   and line it came from. Save the output with the revision it describes.
3. Build and test with the commands the profile names for the variants the app
   declares. Record the command, exit code, number of executed tests and the
   revision. A run that executes no tests is not a pass.

## Reference trees

`scripts/fixtures/discovery/` holds ten sanitized layouts, with expected
profiles in `scripts/fixtures/discovery-expected/`. `single-kts` and
`multi-kts` are the single module and multi-module baselines. `missing-files`,
`conflicting-settings` and `unsupported-structure` are the broken cases, and
the profile reports them instead of guessing.

## Status

Fixture evidence only. No real app has been inspected or built through this
procedure; that stays pending until a consumer project is available.
