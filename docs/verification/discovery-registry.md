# Discovery registry and plugin commands verification

Record for Increment 2: the capability registry, ranked discovery search,
alias resolution, progressive disclosure, the seven plugin commands and
`aat doctor --tools`.
Evidence words: Observed means a command was run and its result was seen.
Documented means the repository documentation or code says so, and nothing was
run to show it. Not run means nothing was done.

## What was built

- `scripts/registry.py` (toolkit layer, standard library only) reads
  `catalog/capability-inventory.v1.json`, `catalog/discovery-routing.v1.json`
  and `catalog/discovery-benchmark.v1.json`. See
  [cli.md](../cli.md#discovery).
- `commands/` holds the plugin commands `start`, `doctor`, `help`, `find`,
  `agents`, `skills` and `inspect`. Each pre-approves one read-only `aat`
  subcommand and nothing else.
- `scripts/aat.py` gains `start`, `help`, `find`, `show`, `agents`, `skills`,
  `discovery-benchmark` and `doctor --tools`.
- The validator gains AAT-STRUCT-108 (routing metadata) and AAT-STRUCT-110 to
  AAT-STRUCT-113 (plugin commands and undeclared tool permissions); see
  [validator-rules.md](../validator-rules.md).
- The catalog gains one alias, `android-inspector` on SK-015. The routing
  metadata records one consolidation, SK-007 `android-architecture` into
  SK-021 `android-select-architecture`, and the former plugin name
  `android-agent-toolkit`.

## Evidence

Observed on 20 December 2026, Linux, Python 3.13.5, on the uncommitted working
tree of branch `feat/inc2-discovery-registry` based on `2c14e82`. Nothing was
committed, so no commit SHA applies to these runs.

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/aat.py discovery-benchmark` | 0 | 40 prompts, top-1 accuracy 0.9750, top-3 accuracy 1.0000, threshold 0.90 passed |
| `python3 scripts/registry.py benchmark` | 0 | The same numbers |
| `claude plugin validate . --strict` (Claude Code 2.1.332) | 0 | "Validation passed"; Provides lists the two skills, the agent and the seven commands as `agent-toolkit-for-android:<name>`. One plugin directory warning, no icon, which does not change the result |
| Clean consumer workspace, by hand | 0 for each | A new temporary Android-shaped workspace with a `gradlew` stub and `gradle`, `adb`, `emulator` and `java` stubs on PATH that append to a sentinel file when run. `start`, `doctor --tools`, `help`, `find` (a problem, an alias, `--select` of a consolidated name), `show` of a planned capability, `agents`, `skills` and `inspect` were run from the workspace. The file hashes, modes, sizes and times were unchanged and no sentinel was written. `doctor` exits 3 when `claude` is not on PATH, as documented, and 0 when it is |

The benchmark measures the deterministic search in `scripts/registry.py`. It
is not evidence of how Claude routes a natural request.

The full suite, Ruff, the validator, `aat boundaries` and `aat inventory` are
recorded in the pull request for the commit that contains this work.

## Not run

- No Claude Code session invoked any of the seven commands, `find` or a
  selected capability. Exercised in Claude: no.
- No live run of `scripts/live_smoke.py` at this revision.
- No Android build. Verified in Android: not applicable to discovery.
- Windows and macOS were not tried.
