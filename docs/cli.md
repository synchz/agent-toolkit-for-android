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
| `aat inventory [--root PATH] [--json] [--pack PACK] [--status STATUS]` | Checks and summarizes the capability inventory |

| Option | Meaning |
|---|---|
| `--root PATH` | Required by every command except `inventory`, whose default is the toolkit holding the script. A link to a readable directory is resolved. A path that starts with a dash is written `--root=PATH` |
| `--format` | `text` (default) or `json`. JSON is one document on stdout, with no other output there |
| `--json` | `inventory` only: the same as `--format json` |
| `--version` | Print the version and exit |
| `--help`, `-h` | Print help and exit |

Results go to stdout. Usage and internal errors are one line on stderr and do
not repeat the arguments. Output has no colour. No network connection is opened
by the CLI itself. `validate`, `doctor`, `inspect` and `inventory` write no file; the run
commands write their store; `verify`, `work` and `review` write only to an
`--out` path that is given.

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

## Exit codes

| Code | Meaning | Produced by |
|---|---|---|
| 0 | Success | `--version`, `--help`, `validate`, `doctor`, `inspect` (a profile was printed), `inventory` (the catalog is valid), the workflow commands when their result is good |
| 1 | Validation findings indicate failure, or the check a command reports failed | `validate`, `inventory`, the workflow commands |
| 2 | Invalid usage or configuration, including a bad root | Every command |
| 3 | Missing prerequisite, or an execution or environment error | `doctor`; any command after an unexpected error, as `aat: internal error (<class>)` |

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
```
