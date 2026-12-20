# Command line

`scripts/aat.py` runs the toolkit's basic checks from a terminal, without a
Claude Code session. It needs Python 3.11 or newer and only the standard
library. There is nothing to install. In this page `aat` means
`python scripts/aat.py`.

| Command | Result |
|---|---|
| `aat --version` | Prints `aat <version>`, read from the plugin manifest next to the script (never from `--root`). `aat unknown` if it has no usable version |
| `aat --help`, `aat validate --help`, `aat doctor --help`, `aat inspect --help` | Lists the options |
| `aat validate --root PATH [--format text\|json]` | Runs the structural validator on `PATH` |
| `aat doctor --root PATH [--format text\|json]` | Reports prerequisites |
| `aat inspect --root PATH [--format text\|json]` | Inspects an Android project statically and prints one project profile |
| `aat run --root PATH --fixture FILE --dry-run [--cost-ceiling N] [--store FILE]` | Records a run from a local story and works through it |
| `aat status --root PATH RUN_ID`, `aat pause`, `aat resume`, `aat cancel` | Read or change the state of a run |
| `aat verify --root PATH --gradle-task TASK --criterion ID --revision SHA` | Runs one allowed Gradle task and prints sealed evidence |
| `aat gate --root PATH --evidence FILE --revision SHA [--claim FILE]` | Accepts or rejects evidence for a revision |
| `aat work --root PATH --task FILE --patch FILE` | Applies a patch for one task in a worktree, verifies and gates it |
| `aat review --root PATH --base SHA --head SHA --evidence FILE [--out DIR]` | Builds a review bundle |
| `aat refine --root PATH --story FILE` | Checks a story and its task plan |
| `aat schedule --root PATH --tasks FILE [--lanes N] [--heavy-slots N]` | Lists the tasks that may start now |
| `aat bindings --root PATH --config FILE [--advertised FILE]` | Checks a work source binding file |
| `aat evaluate --root PATH --results FILE --incoming N [--arm NAME]` | Prints the scorecard of held-out task results |
| `aat device-matrix --root PATH --matrix FILE --evidence FILE --revision SHA` | Judges a device matrix for one revision |
| `aat boundaries --root PATH` | Checks the import boundaries of `ROOT/scripts` |
| `aat ui --root PATH --input FILE` | Normalizes a screen request from up to six UI sources into one screen contract; see [UI pipeline](#ui-pipeline) |
| `aat ui-test --root PATH --input FILE` | Judges the UI interaction, accessibility and motion, and device gates of a screen |
| `aat visual-diff --root PATH --input FILE` | Compares rendered PNG files with immutable reference images and holds baseline updates |
| `aat inventory [--root PATH] [--json] [--pack PACK] [--status STATUS]` | Checks and summarizes the capability inventory |
| `aat start --root PATH` | Read-only onboarding: installed packs, tools, project facts and a first step |
| `aat help [TOPIC]` | Explains the commands, discovery, aliases, evidence levels and safety |
| `aat find [QUERY...] [--kind KIND] [--pack PACK] [--platform NAME] [--status STATUS] [--category NAME] [--limit N] [--all] [--select NAME]` | Ranked capability search with short routing summaries |
| `aat show NAME` | Loads the full instructions of one capability, chosen by name, alias or ID |
| `aat agents [QUERY...] [--pack PACK] [--status STATUS]`, `aat skills ...` | Lists agents or skills with short routing summaries |
| `aat discovery-benchmark` | Runs the 40-prompt discovery benchmark and prints its accuracy |
| `aat orchestrate --root PATH --plan FILE [--mode MODE] [--runtime stub\|claude] [--live] [--store DIR]` | Runs a plan of tasks through specialists in isolated worktrees; see [Orchestration](#orchestration) |
| `aat orchestrate-status\|orchestrate-pause\|orchestrate-resume\|orchestrate-cancel --root PATH [--store DIR] RUN_ID` | Read, pause, continue or cancel an orchestrated run |
| `aat orchestrate-approve --root PATH --digest SHA RUN_ID` | Approves the verified final patch of a run by its digest |
| `aat baseline-compare --root PATH --baseline RUN_ID --candidate RUN_ID` | Compares a single-agent baseline run with a multi-agent run |

| Option | Meaning |
|---|---|
| `--root PATH` | Required by every command except `inventory`, `help`, `find`, `show`, `agents`, `skills` and `discovery-benchmark`, whose default is the toolkit holding the script. For `start`, `doctor` and `inspect` it is the project directory. A link to a readable directory is resolved. A path that starts with a dash is written `--root=PATH` |
| `--format` | `text` (default) or `json`. JSON is one document on stdout, with no other output there |
| `--json` | `inventory` only: the same as `--format json` |
| `--input FILE` | `ui`, `ui-test` and `visual-diff`: the request or spec, JSON |
| `--tools` | `doctor` only: add the tool version and operating system checks |
| `--kind`, `--pack`, `--platform`, `--status`, `--category` | Discovery filters; see [Discovery](#discovery) |
| `--limit N`, `--all`, `--select NAME` | `find` only; see [Discovery](#discovery) |
| `--version` | Print the version and exit |
| `--help`, `-h` | Print help and exit |

Results go to stdout. Usage and internal errors are one line on stderr and do
not repeat the arguments. Output has no colour. No network connection is opened
by the CLI itself. `validate`, `doctor`, `inspect`, `inventory` and the
discovery commands (`start`, `help`, `find`, `show`, `agents`, `skills`,
`discovery-benchmark`) and the UI commands (`ui`, `ui-test`, `visual-diff`)
write no file and never run Gradle; the run
commands write their store; the orchestration commands write only their run
store outside the project and its worktrees; `verify`, `work` and `review`
write only to an `--out` path that is given.

## validate

Output and exit code are those of `scripts/validate_toolkit.py` on the same
root, unchanged. The rules and the JSON document are described in
[validator-rules.md](validator-rules.md); the schemas of both JSON documents are
in [schemas.md](schemas.md). Claude Code is not needed. In a git
checkout, the validator runs fixed, read-only git commands.

## doctor

Text output is one line per check, `<id> <STATUS> <detail>`, then a summary.
JSON output has `schemaVersion`, `tool`, `ok` and `checks`; each check has
`id`, `required`, `status` and `detail`. `ok` is true exactly when the exit
code is 0. The checks, in order:

| Check | Required | Statuses |
|---|---|---|
| `python` | Yes | OK at 3.11 or newer, otherwise UNSUPPORTED |
| `platform` | No | OK on Linux and macOS, otherwise UNVERIFIED |
| `root` | Yes | OK. A bad root exits 2 before any check |
| `git` | No | OK or MISSING. Needed to validate a git checkout |
| `android-sdk` | No | OK when `ANDROID_HOME` or `ANDROID_SDK_ROOT` names an existing directory, otherwise MISSING. Needed to build an app. The path is not printed |
| `java` | No | OK when `java` is on PATH or `JAVA_HOME` is set, otherwise MISSING. Needed to build an app |
| `claude` | Yes, for plugin use | See below |

`doctor` looks for `claude` on PATH. If it is found, doctor **runs it once**,
as `claude --version`, with no shell, no input and a time limit. Whatever
executable is first on PATH is the one that runs. `validate` never runs it.

| Status | Meaning for `claude` |
|---|---|
| OK | The version is one this toolkit was tested with |
| UNVERIFIED | Another version. [compatibility.md](compatibility.md) calls these untested, not known to fail |
| UNKNOWN | Found, but the probe failed or gave no readable version |
| MISSING | Not found on PATH |

UNSUPPORTED is not used for `claude`. A required check that is MISSING,
UNSUPPORTED or UNKNOWN gives exit 3. UNVERIFIED does not change the exit code.

`doctor --tools` adds five checks after `claude` for tool versions and
operating system support. None is required, so they never change the exit
code, and each one that is not OK names the fallback that remains. Without
`--tools` the output is exactly the seven checks above.

| Check | Statuses |
|---|---|
| `os` | OK on Linux and macOS, otherwise UNVERIFIED. The detail gives the system, kernel release and machine |
| `git-version` | Runs `git --version` once, with no shell and a time limit. OK at 2.45 or newer (the validator's git read options), UNVERIFIED below it, UNKNOWN when the version cannot be read, MISSING when `git` is not on PATH |
| `jdk` | Reads `JAVA_VERSION` from the `release` file of `JAVA_HOME`, or of the JDK that holds the `java` on PATH; `java` is not run. OK at 17 or newer, UNSUPPORTED below, UNKNOWN without a readable version, MISSING without a JDK |
| `adb` | OK when `platform-tools/adb` is in the SDK named by `ANDROID_HOME` or `ANDROID_SDK_ROOT`, or `adb` is on PATH; the version comes from `platform-tools/source.properties`. Not run. MISSING otherwise: device tests stay blocked, source changes and JVM tests remain possible |
| `emulator` | As `adb`, for `emulator/emulator`. MISSING: emulator runs stay blocked |

The `claude` probe is unchanged. With `--tools`, `doctor` starts at most two
processes, `claude --version` and `git --version`.

## Runs

`run`, `status`, `pause`, `resume` and `cancel` use a local run store, one
SQLite file, by default `.aat/runs.sqlite` under `--root` (override with
`--store FILE`). The default path is refused with exit 2 when `.aat` or
`runs.sqlite` is a symlink or resolves outside `--root`. Keep it out of version control. `--root` is the project
directory. If `ROOT/.aat` exists and is not a directory, every command that
needs it exits 2 with `aat: ROOT/.aat exists and is not a directory`. A
`--store` whose directory is a file, or a store path that is a directory,
also exits 2.

`aat run --fixture FILE --dry-run` reads a Markdown story (a `# Title`
line, an optional `ID: <id>` line, and bullets under an `## Acceptance
criteria` heading), records one task per criterion and works through them.
The story is data: nothing in it is run. The same story gives the same run
id, so repeating the command does not duplicate tasks. Without `--dry-run`
the command exits 2: no worker is connected yet. A dry run starts no
process and opens no network connection.

Every state change is one transaction. If the process is killed, `aat resume
RUN_ID` continues: a finished task is never repeated, and a lease whose
holder is gone is reclaimed with a higher fencing token. `pause` and `cancel`
take effect after the current task. `--cost-ceiling N` (default 100) fails the
run when the next task would pass N; each task costs 1. Exit 2 reports a
refusal such as an unknown run or an unreadable story. Text output is five
lines; `--format json` prints one document with `tool` set to `aat run`.

## inspect

`aat inspect --root PATH` reads an Android project and prints one project
profile. `python scripts/inspect_project.py --root PATH [--format text|json]`
prints the same bytes. `PATH` is the project directory, not a toolkit root; a
link to a directory is resolved.

Discovery is static. It reads files as text. It never runs Gradle, `gradlew`,
a JVM or a project script, starts no process, reads no environment variable,
opens no network connection and writes no file. Build scripts are not
evaluated; only literal constructs are read, and anything else is reported as
unknown or as a finding. A project whose build logic lives in plugins is
reported as `partial` rather than guessed, with the support reason
`convention-plugin`. The same status is given, with its own reason, when a
module type cannot be resolved from an unresolved alias, a plugin id that is
not a literal or conflicting Android plugins (`module-type-unknown`), when a
limit cut a search (`discovery-limit-reached`) and when a directory could not
be listed (`discovery-incomplete`). An ordinary absence, such as a module with
no test source set, does not change the status.

- Files are read through a directory descriptor opened on the root: each path
  component is opened without following links, relative to the descriptor of
  its parent, so a directory replaced by a link while the command runs is not
  followed outside the root. A platform without this support gets exit 3
  instead of a weaker read. A search is bounded by a limit on the names read
  from each directory and in total (20000), and a directory over the limit
  contributes nothing. A directory or file that cannot be read gives an
  `unknown` observation with the reason `unreadable` and a finding, never
  `not-detected`.
- `--format json` (the default is `text`) prints one document: sorted keys,
  two-space indent, ASCII only, one final line break and nothing else on
  stdout. Its shape is the project profile of [schemas.md](schemas.md).
- `--format text` prints a short summary: the support status and reasons, the
  Gradle root, the module count, one line per module with its type and DSL, the
  environment versions with their support levels and one line per finding. The
  wording is not a contract.
- The output holds no absolute path, time stamp or host information. Two runs
  on the same tree print the same bytes, whatever the directory they are in.
- Exit 0 whenever a profile is printed, whatever its support status: an
  unsupported project is a result, not an error. Exit 2 for usage errors and
  for a root that is missing, not a directory or unreadable, with the same
  messages as `validate`. Exit 3 for an internal error, as
  `aat: internal error (<class>)`. Messages never repeat the root path.
- A directory that is not a Gradle project still gives a profile, with
  unknown values and a support status other than `supported`.

## Workflow commands

`verify`, `gate`, `work`, `review`, `refine`, `schedule`, `bindings`,
`evaluate`, `device-matrix` and `boundaries` are thin layers over one module
each. They read their inputs from files (JSON, or Markdown for a story; paths
are relative to the current directory), call the module and print its
result. With `--format json` the document is the module's result with
`schemaVersion`, `tool` (for example `aat gate`) and `ok` added. Exit 0 when
the result is good, 1 when the check the command reports failed, 2 for an
unusable input (a file that cannot be read, invalid JSON, a revision that is
not a full commit id, a refusal by the module), with one line on stderr that
names no path.

| Command | Module | Exit 0 when |
|---|---|---|
| `verify` | `verifier.verify` ([verifier.md](verifier.md)) | The verdict is `passed` |
| `gate` | `verifier.gate` | Every evidence record is accepted (seal intact, passed at `--revision`) |
| `work` | `devicerunner.execute`, over `worker.run_task` ([device-runner.md](device-runner.md)) | The worker verified the task and the gate accepted every criterion |
| `review` | `review.build_bundle` ([review.md](review.md)) | The bundle is ready |
| `refine` | `refine.refine`, `plan_tasks`, `check_plan` ([refinement.md](refinement.md)) | The story is ready and its task plan has no problem |
| `schedule` | `scheduler.Scheduler` ([scheduling.md](scheduling.md)) | Always, after printing the ready tasks |
| `bindings` | `worksource.check_config`, `validate_bindings` ([work-sources.md](work-sources.md)) | No problem is found |
| `evaluate` | `evaluation.scorecard` ([evaluation.md](evaluation.md)) | Always, after printing the scorecard |
| `device-matrix` | `devicematrix.evaluate` ([device-matrix.md](device-matrix.md)) | The matrix passes |
| `boundaries` | `boundaries.check_tree` | No import crosses a layer |

- `verify` runs `--gradle-task` (one of the verifier's allowed tasks) through
  the wrapper in `--root` at `--revision`, for `--criterion`. `--timeout N`
  (default 1800 seconds), `--result-glob GLOB` and `--allow-dirty` are passed
  to the verifier. A glob that could reach outside a Gradle `build` directory,
  such as `**/*`, is refused with exit 2 (see
  [verifier.md](verifier.md#steps-of-verify)). `--out FILE` also writes the sealed evidence record.
- `gate` reads one record or a list from `--evidence` (for example the
  `evidence.json` of `work`) and an optional `--claim FILE`, which is compared
  and never trusted.
- `work` reads a TaskSpec from `--task` (see [contracts.md](contracts.md); its
  `allowedPaths` are used unchanged, its `protectedPaths` are added to the
  worker defaults, and each automatic check's `command` is the Gradle task),
  proposes the `--patch FILE` unchanged on each attempt, and verifies each
  check on the worker's commit. `--base SHA` (default `HEAD`),
  `--max-repairs N` (default 0), `--timeout N` and `--result-glob GLOB` apply.
  `--out DIR` writes `report.json`, `evidence.json` and `patch.diff`. The
  checkout at `--root` is not changed.
- `review` binds the patch between `--base` and `--head` to the evidence;
  `--out DIR` writes `patch.diff`, `bundle.json` and `summary.md`.
- `schedule` reads a JSON list of tasks with `id`, `allowedPaths`,
  `dependencies` and `heavy`; `--lanes N` (default 2) and `--heavy-slots N`
  (default 1).
- `bindings` checks `--config` alone, or against `--advertised FILE`, a JSON
  object mapping a connection to its tool descriptions.
- `evaluate` scores `--results` for `--arm NAME` (default `aat`) against
  `--incoming N` stories.
- `device-matrix` judges `--matrix` rows with `--evidence` records at
  `--revision`. A malformed matrix exits 2.
- `boundaries` checks `ROOT/scripts`; a root without it exits 2.

## UI pipeline

`ui`, `ui-test` and `visual-diff` are thin layers over
`scripts/ui_pipeline.py`, which reuses `designcheck` and `devicematrix`. Each
reads one JSON file given with `--input`. Paths inside it are relative to
`--root`, the Android project; a path with `..`, an absolute path or a link
that leads outside the project is refused with exit 2. They open no network
connection, upload nothing, run no build, test or device tool and write no
file. With `--format json` the document is `{"contract": ...}` for `ui` and
`{"result": ...}` for the other two, with `schemaVersion`, `tool` and `ok`
added. Exit 0 when the result is good, 1 when it is not, 2 for an unusable
input, with one line on stderr that names no path.

| Command | Function | Exit 0 when |
|---|---|---|
| `ui` | `ui_pipeline.build_contract` | The contract status is `ready` |
| `ui-test` | `ui_pipeline.ui_test_gate` | Every required layer passed |
| `visual-diff` | `ui_pipeline.visual_diff` | Every pair passed and no baseline update is held |

- `ui` takes one of six modes: `figma` (U01), `screenshot` (U02),
  `plain_english` (U03), `existing_screen` (U04), `wireframe` (U05) and
  `mixed` (U06). Sources are merged by a fixed precedence: `figma`,
  `screenshot`, `existing_screen`, `wireframe`, `plain_english`, with an
  explicit value always above an inferred one. A color or token conflict
  between explicit sources blocks the contract until `resolutions` names the
  source to follow (A03). A Figma node that is not accessible needs an
  explicit local export; nothing is fetched (A02). Wireframe visuals are
  labeled inferred (A04). A request with no visual reference carries a
  fidelity disclaimer (A05). An existing XML screen stays XML unless
  `migrateToCompose` is set (A06). Every string read from a source is
  returned as untrusted data; text with an embedded instruction is
  quarantined until listed in `acceptedText`. Transfers of design assets are
  refused unless `policy.localOnly` is false and the https endpoint is listed
  in `policy.allowedEndpoints`. The status is `ready`, `needs_decision` or
  `blocked`.
- `ui-test` reports T03 to T08. The T05 interaction gate fails on an unbound
  handler, a primary action disabled without an enabling condition, a dead
  navigation target, a wrong state after an interaction, an interactive
  control never exercised, or a test framework that cannot drive the
  screen's toolkit (Espresso for XML, Compose UI tests for Compose), even when
  `staticRender.match` is true (A09). T07 checks content descriptions, 48 dp
  touch targets, WCAG contrast (4.5:1, or 3:1 for large text and non-text
  components) and reduced motion. T08 passes on API 34 emulator evidence, or
  on real-device evidence with `requirePhysicalDevice`; the device report
  keeps the two apart and prints a physical-device verification gap until a
  real device passed (A14). `requiredLayers` defaults to T05 and T07.
- `visual-diff` compares each pair with the `strict`, `standard` (default) or
  `relaxed` profile, an explicit tolerance, or a tolerance calibrated on at
  least two approved pairs; `masks` exclude rectangles. A baseline update is
  held, and the command exits 1, until a reviewer other than `author`
  approves the SHA-256 of the exact candidate image (A10). The command never
  writes a reference image.

The request formats are described in the `ui-from-image`,
`compose-ui-testing-patterns` and `mobile-verification` skills. See
[verification/ui-pipeline.md](verification/ui-pipeline.md) for what has been
verified.

## Orchestration

`orchestrate`, `orchestrate-status`, `orchestrate-pause`, `orchestrate-resume`,
`orchestrate-cancel`, `orchestrate-approve` and `baseline-compare` drive a
plan of tasks through specialists with `scripts/orchestrator.py`. The design,
the modes and the invariants are in [orchestration.md](orchestration.md).

Every one of them takes `--root PATH` (the project, a git checkout with a
commit), `--store DIR` and `--format text|json`. The run store holds the
checkpoints, the redacted run records, patches and the profile cache. It must
lie outside the project: a `--store` inside `--root` exits 2. The default is
`$XDG_STATE_HOME/agent-toolkit-for-android/orchestrator`, or
`~/.local/state/agent-toolkit-for-android/orchestrator` without
`XDG_STATE_HOME`. Nothing is written in the project checkout: every
specialist works in an isolated git worktree, kept below the run directory or
below `--worktree DIR`, and removed afterwards.

- `aat orchestrate --plan FILE` starts a run. The plan is JSON:

  ```
  {"version": 1, "workflow": "feature", "title": "Greeting",
   "tasks": [{"id": "T1", "title": "...", "goal": "...",
              "allowedPaths": ["app/src/main/java/<feature>/"],
              "dependencies": [],
              "checks": [{"criterionId": "C1", "task": ":app:testDebugUnitTest"}]}],
   "resultGlob": "**/build/test-results/**/TEST-*.xml"}
  ```

  `workflow` is `feature`, `defect-fix` or `start-app` (writing: an
  implementer per task, verified patches) or `explain` or `pr-review`
  (reading: one read-only specialist per task; `pr-review` takes
  `"review": {"base": SHA, "head": SHA}`). A writing task without an
  automatic check is refused unless it sets `"requiresTests": false`, so no
  task can pass on zero executed tests. A Gradle task outside the verifier's
  allowed tasks (or the plan's `allowedTasks`) is refused.
- `--mode quick|standard|thorough|enterprise` (default `standard`) picks the
  roster, the concurrency, the attempts per task and the budget ceilings.
  `--concurrency N`, `--max-attempts N`, `--max-calls N`, `--max-seconds N`,
  `--max-cost-usd X` and `--max-tokens N` override them.
- `--runtime stub|claude` (default `stub`). The stub answers from
  `--stub-script FILE` and needs no model. `claude` starts real `claude -p`
  sessions and is refused with exit 2 unless `--live` is given, and refused
  when the `CI` variable is set. `--claude PATH` names the executable;
  without it and without `claude` on PATH the command exits 3.
- `--pattern single-agent` runs the whole plan as one task for one agent, the
  baseline for `baseline-compare`. The default is `multi-agent`.
- `--require-approval` stops a verified run in `waiting_approval` until
  `aat orchestrate-approve --digest SHA RUN_ID` names the SHA-256 of the
  verified final patch. Any other digest is refused as a stale approval.
- `aat orchestrate-status RUN_ID` prints the run and, when the final patch is
  bound, whether it is still current and its approval still valid.
- `aat orchestrate-pause RUN_ID` and `aat orchestrate-cancel RUN_ID` ask a
  live driver to stop after the sessions in flight (a cancel discards their
  answers), or change the state at once when no driver is alive.
- `aat orchestrate-resume RUN_ID` continues a `running` (interrupted),
  `paused`, `halted` or `blocked` run from its last checkpoint, with the
  runtime the run started with; a different `--runtime` exits 2. It takes the
  other runtime options above and the budget options, which raise the
  ceilings.
  Accepted tasks are never run again.
- `aat baseline-compare --baseline RUN_ID --candidate RUN_ID` compares a
  single-agent run with a multi-agent run of the same plan, at the same base
  commit, with the same runtime: completion, verification, latency, calls,
  cost, tokens, conflicts, retries and the final patch digest.

Text output starts with `run`, `state`, the workflow line and the
`execution` line; every sequential fallback is printed as `fallback <reason>:
<detail>`. `--format json` prints the redacted run record with `tool` set,
for example `aat orchestrate`.

Exit codes: 0 when the run is `completed`, `waiting_approval` or `paused`, and
for status, pause, cancel and a comparable `baseline-compare`; 1 when the run
is `failed`, `halted` (a budget ceiling) or `cancelled`, or the two runs are
not comparable; 2 for a refused input (an invalid plan, an unknown run, a
store inside the project, `claude` without `--live`, a stale approval); 3
when `claude` is missing or the runtime is `blocked` (sign-in or usage limit).

## inventory

Reads `ROOT/catalog/capability-inventory.v1.json`, checks it with
`scripts/inventory.py` (the rules behind AAT-STRUCT-100 to AAT-STRUCT-107 of
the validator; see [schemas.md](schemas.md)) and prints counts by kind, pack,
status, evidence level and provenance origin. `--pack PACK` and
`--status STATUS` count only the matching entries; the checks always cover the
whole catalog. Text output starts with `inventory valid` or
`inventory invalid`, then one `<group> <value> <count>` line per count and one
`problem <code> <id>: <message>` line per problem. JSON output has
`schemaVersion`, `tool` (`aat inventory`), `ok`, `catalog`, `filters`,
`summary`, `capabilities` (the matching entries, in catalog order) and
`problems`. Exit 0 when the catalog is valid, 1 when it has a problem
(including invalid JSON), 2 when it does not exist or cannot be read. It reads
files only.

## Discovery

The discovery commands read the toolkit catalog
(`catalog/capability-inventory.v1.json`), the routing metadata
(`catalog/discovery-routing.v1.json`) and, for the benchmark,
`catalog/discovery-benchmark.v1.json`, through `scripts/registry.py`. They are
the terminal side of the plugin commands `/agent-toolkit-for-android:start`,
`doctor`, `help`, `find`, `agents`, `skills` and `inspect` in `commands/`.
They read files only: no Gradle, no wrapper, no project script, no network
and no file written.

- **Progressive disclosure.** `find`, `agents` and `skills` print short
  routing summaries only: `id`, `canonical_name`, `kind`, `pack`, `status`,
  `installed`, `summary`, `platforms`, `invocation` (installed entries only),
  `notice`, and for a search `score` and `reasons`. No instruction file is
  opened. The instructions of one capability are read only after an explicit
  choice, with `aat show NAME` or `aat find --select NAME`: the SKILL.md or
  agent file and the paths of a skill's supporting files. A planned
  capability, whose `asset_path` is null, prints its catalog entry and says
  that it is not implemented.
- **Ranking.** A field-weighted BM25 score over the canonical name, aliases,
  summary, search terms, categories and platforms of each entry, with synonym
  expansion of the query (for example screenshot, mockup and UI diff reach the
  image-to-UI and visual test capabilities). A query that is exactly a name,
  alias or ID ranks that entry first. Ties are broken by ID, so the output is
  stable. `--limit N` (default 10) caps the list; `--all` shows every match,
  and `aat find --all` without a query browses the whole catalog.
- **Filters.** `--kind` (`agent`, `skill`, `reference_doc`), `--pack`,
  `--status`, `--platform` (from the routing metadata, for example `android`,
  `ios`, `kmp`, `wear`) and `--category` (a routing category such as `visual`,
  `testing` or `security`).
- **Aliases and migration notices.** A catalog alias, such as
  `android-inspector`, resolves to its canonical entry with a notice that
  names the canonical name. A consolidated entry resolves to the entry that
  replaced it: `android-architecture` (SK-007) gives
  `android-select-architecture` (SK-021) and says so. The former plugin name
  `android-agent-toolkit` is accepted, as a whole query or as a
  `android-agent-toolkit:` prefix, with a notice that the plugin is now
  `agent-toolkit-for-android`. Nothing is replaced silently.
- **`agents` and `skills`** list one kind in catalog order; with QUERY words
  they rank instead.
- **`start --root PATH`** reports the toolkit version, each pack with its
  installed and planned counts, the `python`, `platform`, `git`, `java`,
  `android-sdk` and `claude` checks (`claude` is looked up on PATH, not run),
  the project facts from the same static discovery as `inspect`, and two
  suggested first capabilities: `android-inspect-project` then
  `android-architect` for a Gradle project, `android-select-architecture`
  then `android-architect` otherwise. Exit 0 whenever it prints.
- **`help [TOPIC]`** prints the topics `commands`, `discovery`, `aliases`,
  `evidence` and `safety`, or one of them.
- **`discovery-benchmark`** runs every labeled prompt through `find` with its
  filters and prints the top-1 and top-3 accuracy and the rank of each
  prompt. Exit 0 when the top-3 accuracy reaches the dataset threshold
  (0.90), 1 otherwise. `python scripts/registry.py benchmark` prints the same.

Exit codes: 0 when a result is printed (an empty search included); 1 for
`show` or `find --select` with no matching name, after suggestions, and for a
benchmark below its threshold; 2 for a usage error, an unknown help topic, a
`--limit` below 1, `find` with neither a query nor `--all`, or a catalog that
is missing, unreadable or invalid. JSON output adds `schemaVersion`, `tool`
(for example `aat find`) and `ok` to the result.

## Exit codes

| Code | Meaning | Produced by |
|---|---|---|
| 0 | Success | `--version`, `--help`, `validate`, `doctor`, `inspect` (a profile was printed), `inventory` (the catalog is valid), the discovery commands when they print a result, the workflow and UI commands when their result is good, the orchestration commands (see [Orchestration](#orchestration)) |
| 1 | Validation findings indicate failure, or the check a command reports failed | `validate`, `inventory`, `show` and `find --select` with no match, `discovery-benchmark` below its threshold, the workflow commands, `ui`, `ui-test` and `visual-diff` when the contract is not ready or a gate failed, `orchestrate` and `orchestrate-resume` for a failed, halted or cancelled run, `baseline-compare` for runs that are not comparable |
| 2 | Invalid usage or configuration, including a bad root | Every command |
| 3 | Missing prerequisite, or an execution or environment error | `doctor`; `orchestrate` and `orchestrate-resume` without `claude` or with a blocked runtime; any command after an unexpected error, as `aat: internal error (<class>)` |

Deviation: some validator findings describe an execution or environment
problem, which the table above would place under 3. Examples are
AAT-STRUCT-001 (a check failed internally), AAT-STRUCT-002 (git cannot audit
the checkout) and AAT-STRUCT-004 (a directory cannot be opened, or the root
was replaced). The validator reports these as errors and exits 1, and
`aat validate` keeps that code so the two never disagree. Read `ruleId` in the
JSON output to tell them apart.

## Examples

```
python scripts/aat.py --version
python scripts/aat.py validate --root .
python scripts/aat.py validate --root . --format json
python scripts/aat.py doctor --root .
python scripts/aat.py inspect --root PATH
python scripts/aat.py inspect --root PATH --format json
python scripts/inspect_project.py --root PATH --format json
python scripts/aat.py inventory --json
python scripts/aat.py inventory --status implemented
python scripts/aat.py start --root PATH
python scripts/aat.py doctor --root PATH --tools
python scripts/aat.py find make this screenshot interactive
python scripts/aat.py find android-inspector --format json
python scripts/aat.py find --select android-architecture
python scripts/aat.py agents --status implemented
python scripts/aat.py skills --pack pack-kmp
python scripts/aat.py help aliases
python scripts/aat.py discovery-benchmark
python scripts/aat.py orchestrate --root PATH --plan plan.json --stub-script stub.json --store DIR
python scripts/aat.py orchestrate --root PATH --plan plan.json --mode quick --runtime claude --live --store DIR
python scripts/aat.py orchestrate-status --root PATH --store DIR ORC-0123456789ab
python scripts/aat.py baseline-compare --root PATH --store DIR --baseline ORC-... --candidate ORC-...
```
