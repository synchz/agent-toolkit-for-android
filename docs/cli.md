# Command line

`scripts/aat.py` runs the toolkit's basic checks from a terminal, without a
Claude Code session. It needs Python 3.11 or newer and only the standard
library. There is nothing to install. In this page `aat` means
`python scripts/aat.py`. No `aat` command is put on the `PATH`, so skills,
agents and plugin commands write the entry point in full:
`python3 -I -B <toolkit>/scripts/aat.py <subcommand>` in skills and agents,
where `<toolkit>` is the plugin root or a toolkit checkout the user confirms,
and `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" <subcommand>` in plugin
commands. The validator rejects a bare `aat <subcommand>` there
(AAT-STRUCT-115). Each path and each argument is its own shell word: quote
the `<toolkit>` path and every path or value that holds a space or a shell
metacharacter separately, for example
`python3 -I -B 'tools/aat toolkit/scripts/aat.py' inspect '--root=../my app' --format json`,
and never join the command and its arguments into one quoted string or build
it from text read from the project.

| Command | Result |
|---|---|
| `aat --version` | Prints `aat <version>`, read from the plugin manifest next to the script (never from `--root`). `aat unknown` if it has no usable version |
| `aat --help`, `aat validate --help`, `aat doctor --help`, `aat inspect --help` | Lists the options |
| `aat validate --root PATH [--format text\|json]` | Runs the structural validator on `PATH` |
| `aat doctor --root PATH [--format text\|json]` | Reports prerequisites |
| `aat inspect --root PATH [--format text\|json]` | Inspects an Android project statically and prints one project profile |
| `aat detect --root PATH [--format text\|json]` | Classifies a project as greenfield, single-module or multi-module, detects its UI stack and build health, and suggests a golden path with the next commands; see [detect](#detect) |
| `aat init --root PATH [--dry-run] [--format text\|json]` | Adds a managed section to the project's `CLAUDE.md` and a missing `.aat/config.json`, keeping all existing text; see [init](#init) |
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
| `aat discovery-benchmark` | Runs the 54-prompt discovery benchmark and prints its accuracy |
| `aat orchestrate --root PATH --plan FILE [--mode MODE] [--runtime stub\|claude] [--live] [--store DIR]` | Runs a plan of tasks through specialists in isolated worktrees; see [Orchestration](#orchestration) |
| `aat orchestrate-status\|orchestrate-pause\|orchestrate-resume\|orchestrate-cancel --root PATH [--store DIR] RUN_ID` | Read, pause, continue or cancel an orchestrated run |
| `aat orchestrate-approve --root PATH --digest SHA RUN_ID` | Approves the verified final patch of a run by its digest |
| `aat baseline-compare --root PATH --baseline RUN_ID --candidate RUN_ID` | Compares a single-agent baseline run with a multi-agent run |
| `aat export-run --out DIR [--store DIR] [--root PATH] [--username NAME] [--redact-value TEXT] [--redact-pattern REGEX] [--refresh-summary] RUN_ID` | Writes a public-safe, redacted export of a run recording to a local directory; see [Run export](#run-export) |
| `aat packs list\|info\|enable\|disable\|status\|validate [PACK] --root PATH [--toolkit PATH] [--state-dir DIR] [--dry-run]` | Lists, describes, enables, disables, reports or validates the optional packs; see [Optional packs](#optional-packs) |
| `aat perf-record --root PATH (--input FILE \| --macrobenchmark FILE) --label NAME --out FILE [--device NAME] [--abi ABI] [--variant NAME] [--git-sha SHA]` | Records a measurement set with its environment (T09); see [Performance comparison](#performance-comparison) |
| `aat perf-compare --root PATH --baseline FILE --candidate FILE [--thresholds FILE] [--strict-environment] [--fail-on-warn]` | Compares a baseline and a post-change measurement set and prints a pass, warn or fail verdict |
| `aat workflow-plan W08\|W09\|W10\|W14 --root PATH [--input FILE] [--log FILE] [--toolkit PATH] [--state-dir DIR]` | Plans build recovery, a staged migration, a performance optimization or the pack isolation check; see [Workflow plans](#workflow-plans) |
| `aat pattern list\|route\|run [NAME] [--root PATH] [--input FILE]` | Lists, routes or runs the orchestration patterns with scripted specialists; see [Orchestration patterns](#orchestration-patterns) |
| `aat fast-path --root PATH --request TEXT [--max-files N]` | Decides whether a small, well-scoped request can go straight to one skill or agent, or needs full orchestration or Vibe Mode (DX-05); see [Fast-path routing](#fast-path-routing) |
| `aat security-audit [--root PATH] [--write-manifests]` | Checks the permission manifest, the SBOM, secrets, local-first privacy, read-only defaults, permission denial and the security policy; see [Security audit](#security-audit) |
| `aat reliability-drills [--root PATH]` | Runs the process death, interrupted build, corrupt checkpoint, permission denial and install, upgrade and rollback drills; see [Reliability drills](#reliability-drills) |
| `aat eval-scorecard [--root PATH]` | Runs the 13-dimension comparison of a pinned single-agent baseline and the toolkit on local tasks; see [Evaluation scorecard](#evaluation-scorecard) |
| `aat release-readiness [--root PATH]` | Runs every automated release gate, lists the manual gates and never publishes; see [Release readiness](#release-readiness) |
| `aat onboarding-benchmark [--root PATH] [--runs N]` | Times a clean install and a first useful result, 5 runs by default, each in a temporary directory it removes; see [Onboarding benchmark](#onboarding-benchmark) |
| `aat studio-config --root PATH [--format text\|json\|xml]` | Prints Android Studio External Tools and terminal presets for `inspect`, `doctor`, `verify`, `gate` and `security-audit`; writes nothing; see [Android Studio presets](#android-studio-presets) |
| `aat build --root PATH [--task TASK] [--dry-run \| --execute]` | Plans one build verification through the verifier; with `--execute`, runs it. See [Intent shortcuts](#intent-shortcuts) |
| `aat feature --root PATH --request TEXT [--dry-run]` | Plans a scoped feature workflow from the request, the project profile and the capability registry; writes nothing |
| `aat fix --root PATH --request TEXT [--log FILE] [--dry-run]` | Routes a failing build to the W08 recovery plan, or a defect to the defect specialists; writes nothing |
| `aat check --root PATH` | Static inspection, readiness checks and, on a toolkit root, the script import boundaries; writes nothing and runs no Gradle task, test or validator |
| `aat vibe start\|preview\|answer\|resume\|amend\|status\|export ...` | Vibe Mode: a product prompt or brief to clarified requirements, a traced multi-epic plan and an orchestrated run; see [Vibe Mode](#vibe-mode) |

| Option | Meaning |
|---|---|
| `--root PATH` | Required by every command except `inventory`, `help`, `find`, `show`, `agents`, `skills`, `discovery-benchmark`, `security-audit`, `reliability-drills`, `eval-scorecard`, `release-readiness` and `onboarding-benchmark`, whose default is the toolkit holding the script, and `pattern` and the `vibe` actions, whose default is the current directory (`vibe` also accepts it as `--project-root PATH`). For `packs` and `workflow-plan` it is the project directory. For `start`, `doctor`, `inspect`, `detect`, `fast-path`, `build`, `feature`, `fix` and `check` it is the project directory. A link to a readable directory is resolved. A path that starts with a dash is written `--root=PATH` |
| `--format` | `text` (default) or `json`; `studio-config` also takes `xml`. JSON is one document on stdout, with no other output there |
| `--json` | `inventory` and every `vibe` action: the same as `--format json` |
| `--input FILE` | `ui`, `ui-test` and `visual-diff`: the request or spec, JSON. `perf-record`: the samples. `workflow-plan`: the workflow input. `pattern`: the task or spec |
| `--toolkit PATH` | `packs` and `workflow-plan W14`: the toolkit root holding `packs/` (default: the toolkit holding the script) |
| `--state-dir DIR` | `packs` and `workflow-plan W14`: where `packs.json` is kept (default: `ROOT/.aat`) |
| `--dry-run` | `init`, `packs enable` and `packs disable`: print the changes, change nothing. `build`: plan only (the default). `feature` and `fix`: accepted; they always plan |
| `--task TASK` | `build` only: the Gradle task, which the verifier must allow (default: `assembleDebug` of the first application module, else of the first library module) |
| `--execute` | `build` only: run the task through the verifier on a clean git checkout |
| `--request TEXT` | `feature` and `fix`: the feature or the failure, in plain words, at most 2000 characters |
| `--macrobenchmark FILE`, `--label NAME`, `--out FILE`, `--device NAME`, `--abi ABI`, `--variant NAME`, `--git-sha SHA` | `perf-record` only; see [Performance comparison](#performance-comparison) |
| `--thresholds FILE`, `--strict-environment`, `--fail-on-warn` | `perf-compare` only |
| `--log FILE` | `workflow-plan W08` and `fix`: the failing build output (for `fix`, a crash log too) |
| `--request TEXT`, `--max-files N` | `fast-path` only: the request, and the most files a fast-path change may touch (default 3, from 1 to 50); see [Fast-path routing](#fast-path-routing) |
| `--write-manifests` | `security-audit` only: regenerate `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json` before checking |
| `--tools` | `doctor` only: add the tool version and operating system checks |
| `--kind`, `--pack`, `--platform`, `--status`, `--category` | Discovery filters; see [Discovery](#discovery) |
| `--limit N`, `--all`, `--select NAME` | `find` only; see [Discovery](#discovery) |
| `--version` | Print the version and exit |
| `--help`, `-h` | Print help and exit |

Results go to stdout. Usage and internal errors are one line on stderr and do
not repeat the arguments. Output has no colour. No network connection is opened
by the CLI itself. `validate`, `doctor`, `inspect`, `detect`, `inventory` and the
discovery commands (`start`, `help`, `find`, `show`, `agents`, `skills`,
`discovery-benchmark`), `fast-path` and the UI commands (`ui`, `ui-test`,
`visual-diff`) write no file and never run Gradle; the intent shortcuts
`feature`, `fix`, `check` and `build` without `--execute` write no file and
never run Gradle either, and `build --execute` runs one allowed Gradle task
through the verifier; the run
commands write their store; the orchestration commands write only their run
store outside the project and its worktrees; `verify`, `work` and `review`
write only to an `--out` path that is given. `security-audit` writes nothing
unless `--write-manifests` is given, and then only its two catalog files;
`init` writes only the project's `CLAUDE.md` (or an existing
`.claude/CLAUDE.md`) and a missing `.aat/config.json`, and nothing with
`--dry-run`;
`reliability-drills`, `eval-scorecard`, `release-readiness` and
`onboarding-benchmark` write only temporary directories that they remove, and `release-readiness` never
publishes anything. `vibe preview` and `vibe status` write nothing; the other
`vibe` actions write only their run directory outside the project, and
`vibe export` its `--out` directory. `studio-config` writes nothing.

## validate

Output and exit code are those of `scripts/validate_toolkit.py` on the same
root, unchanged. The rules and the JSON document are described in
[validator-rules.md](validator-rules.md); the schemas of both JSON documents are
in [schemas.md](schemas.md). Claude Code is not needed. In a git
checkout, the validator runs fixed, read-only git commands.

## init

`aat init --root PATH` onboards an Android project without replacing anything
in it. It first inspects the project read-only, with the static discovery of
`aat inspect`, then plans two actions:

| Path | Action |
|---|---|
| `CLAUDE.md` | `create` when no `CLAUDE.md` exists, `append` the managed section after the existing text, `update` only the lines between the markers, or `unchanged`. ROOT/`CLAUDE.md` is used when it exists, then an existing ROOT/`.claude/CLAUDE.md` |
| `.aat/config.json` | `create` when missing, otherwise `unchanged`; an existing file is never changed |

The managed section starts with the line
`<!-- agent-toolkit-for-android:begin (managed by aat init) -->` and ends
with `<!-- agent-toolkit-for-android:end -->`. Text outside them is kept byte
for byte, with its LF, CRLF or CR line endings; the file mode is kept. The
section holds no date, so a second run reports every action `unchanged` and
writes nothing. It names the entry point in full,
`python3 <toolkit>/scripts/aat.py`, because no `aat` command is installed.

With `--dry-run` nothing is written. The text output lists each action and a
unified diff of its change, with one line of context, so managed lines that a
refresh removes are shown as well as the lines it adds. The JSON document has
`dryRun`, `project` (`kind` `greenfield` or `android-gradle`, `support`,
`gradleRoot`, `modules`), `actions` (each with `path`, `action`, `section`
and the full new `content`, `null` when unchanged), `markers` and `written`,
the paths written by this run.

The JSON `content` of `CLAUDE.md` is the whole file, including the existing
project instructions. The text output of a change shows existing lines too:
each diff has a line of the existing text as context around the managed
section. Those instructions may be confidential: review either output before
you paste it into an issue, a pull request or public logs, such as those of a
public CI run.

Fail closed, exit 2 with nothing written: a target or parent directory that
is a link or of the wrong type (a FIFO, a device, a `.claude` that is a
file), a `CLAUDE.md` with more than one hard link, a path that leaves the
root, repeated, unbalanced or reversed markers, a `CLAUDE.md` that is not
UTF-8 text or is larger than 1 MiB before or after the change, a leftover
`.CLAUDE.md.aat-init.<random>.tmp` (or `.CLAUDE.md.aat-init.tmp` of an
earlier version) from an interrupted run (named in the message and
left in place for you to look at and remove), and a root that is the toolkit
itself.

The plan is bound to what it read and to what it will write. `plan()` keeps
a private, frozen execution plan beside the report: the path, action and
exact bytes of every action, with a digest over the path, action and content
digest of each, in order. `apply()` refuses a report whose `actions` were
edited after the plan (content, path, action or order) before it opens the
root, and writes only the bytes of the bound plan. Before the first write,
`aat init` checks every action, `unchanged` ones included: that the root is
the same directory (device and inode), that every parent directory is the
same, that an existing `CLAUDE.md` has the same identity, size, times, mode
and SHA-256 digest, and that an existing `.aat/config.json` has the same
identity, size, times and mode; any change in between is refused with nothing
written. Every file operation is relative to directory descriptors opened
without following links, so a directory replaced by a link during the run is
not followed.

Each file is written to a temporary file with a random name,
`.<name>.aat-init.<random>.tmp`, created exclusively without following links
and synced to disk. A new file is published with a hard link that fails when
the name exists, so a failed write, such as a full disk, leaves no partial
`CLAUDE.md` or `.aat/config.json` and the next run creates it; a new
`.aat` directory is removed again, also when it could not be opened after it
was created. A replacement is created with mode 0600 and given the original
mode on its open descriptor, and `CLAUDE.md` is checked against the plan
right before it is replaced. On Linux, when the C library and the file system
support `renameat2(RENAME_EXCHANGE)`, the two names are then exchanged
atomically: the exchange unlinks no file, the file taken from `CLAUDE.md` is
compared with what the plan read (identity, size, modification time, mode,
link count and SHA-256 digest), and if it is another file it is exchanged
back to `CLAUDE.md`, kept, and the run fails, exit 2. Elsewhere, such as on
macOS or a file system without the exchange, the temporary file is renamed
over `CLAUDE.md`. Right before publishing, the temporary name must still be
the file that was written (same device and inode, a regular file), the
parent path, walked again from the root without following links, must still
end at the checked directory, and the root path must still name the planned
root. Right after publishing, and again after the last write, each written
path must still be that file in that directory. A directory moved out of the
root or a temporary name swapped for another file that these checks see is
reported as an error, exit 2; the trust boundary below lists what they cannot
see. The temporary name is removed on failure only
while it is still the file this run wrote. A platform without
directory-relative file operations is refused.

Trust boundary: these checks narrow the window for a concurrent change to the
project tree but cannot close it. POSIX `rename()` replaces whatever the
target name holds at the moment it runs, and there is no compare-and-replace.
Only the Linux exchange, and only where the C library and the file system
support it, detects a `CLAUDE.md` replaced between the last check and the
replacement. With the rename fallback, a `CLAUDE.md` that another process
replaces or edits between the last check and the rename is overwritten,
`aat init` cannot detect it and reports success, exit 0. With the exchange
such a file is not lost, but putting it back can itself race with a further
writer, and the message then names the path and its temporary files to
check. A process that can write to the project directories can also move a
directory or swap a name between the last check and the link, exchange or
rename; when the checks after publishing see the move, `aat init` reports an
error and names the path to check, but does not undo the change, and a file
it wrote may be in the moved directory. A move that is undone before those
checks run is not seen. Removing a temporary name or a directory
this run created is a check followed by `unlink()` or `rmdir()`, not one
atomic step, so a name swapped in between can be removed instead (`rmdir()`
removes only an empty directory). If it is stopped between the hard link and
the removal of the temporary name, the new file is complete but has a second
name: a new `CLAUDE.md` is then refused as hard-linked until the temporary
file is removed. If it is stopped right after an exchange, the earlier
`CLAUDE.md` is left at its temporary name and the next run refuses it as a
leftover. Run `aat init` on a project that no other user
or process changes during the run.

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
| `android-sdk` | No | OK when `ANDROID_HOME` or `ANDROID_SDK_ROOT` names an existing directory or, failing that, when `sdk.dir` in `<root>/local.properties` does (read as a Java properties file, so `\:` and `\\` escapes are undone). The detail names the source used. Otherwise MISSING. Needed to build an app. The path is not printed |
| `java` | No | MISSING when `JAVA_HOME` is set but names a directory that does not exist; the detail says so. Otherwise OK when `JAVA_HOME` is set or `java` is on PATH, and MISSING when neither is. Needed to build an app |
| `claude` | Yes, for plugin use | See below |

`doctor` looks for `claude` on PATH. If it is found, doctor **runs it once**,
as `claude --version`, with no shell, no input and a time limit. Whatever
executable is first on PATH is the one that runs. `validate` never runs it.

| Status | Meaning for `claude` |
|---|---|
| OK | The version is one this toolkit was tested with |
| UNVERIFIED | Another version. [compatibility.md](compatibility.md) calls these untested, not known to fail |
| UNKNOWN | Found, but the probe failed or gave no readable version |
| MISSING | Not found on PATH, outside a plugin session |

Inside a plugin session the host CLI is running even when its binary is not
on the PATH of the tool shell. doctor treats the session as present when one
of `CLAUDECODE`, `CLAUDE_CODE_ENTRYPOINT`, `CLAUDE_CODE_SESSION_ID`,
`CLAUDE_CODE_EXECPATH` or `CLAUDE_PLUGIN_ROOT` is set to a non-empty value.
There a binary that is not found is reported UNVERIFIED, not MISSING, so the
exit code stays usable as a gate.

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
| `jdk` | Reads `JAVA_VERSION` from the `release` file of `JAVA_HOME`, or of the JDK that holds the `java` on PATH; `java` is not run. OK at 17 or newer, UNSUPPORTED below, UNKNOWN without a readable version, MISSING without a JDK or when `JAVA_HOME` is set but does not exist |
| `adb` | OK when `platform-tools/adb` is in the SDK found as for `android-sdk` (the detail names the source), or `adb` is on PATH; the version comes from `platform-tools/source.properties`. Not run. MISSING otherwise: device tests stay blocked, source changes and JVM tests remain possible |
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

Before anything is written, the run store checks the work item: the id must
be a usable identifier, the title must not be blank, there must be at least
one criterion, no criterion may be blank or repeat another (criteria that
differ only in whitespace count as repeats), and `scopeHash` must equal the
hash of the title and criteria. A `scopeHash` left over from before the title
or criteria changed is therefore refused. Any refusal exits 2 and leaves the
store unchanged; the message never quotes the story. A changed scope gives a
new run id, and the run store's `status`, `execute` and `verify_scope` accept
an expected scope hash and refuse, without changing state, a run recorded
for a different scope.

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

## detect

`aat detect --root PATH [--format text|json]` classifies a project and
suggests the golden path that fits it. `python scripts/detect_project.py
--root PATH [--format text|json]` prints the same bytes. `PATH` is the project
directory. It runs the same static discovery as [inspect](#inspect) and adds
four conclusions; like `inspect` it never runs Gradle, `gradlew`, a JVM or a
project script, starts no process, reads no environment variable, opens no
network connection and writes no file.

- **Archetype.** `greenfield` when no Gradle settings or build file is found
  at the root or up to two levels below it (an empty directory included);
  `brownfield_single_module` for a Gradle root with at most one declared
  subproject that has a build file; `brownfield_multi_module` for two or
  more; `unsupported` for a non-Gradle build file, several Gradle roots or a
  root that could not be read. Intermediate directories such as `:core`
  without a build file are not counted.
- **UI stack.** `compose` when a module shows Compose evidence (the
  `compose = true` build feature, the Compose compiler plugin or an
  `androidx.compose` import), `xml_views` when a module has layout resources,
  `hybrid` when both appear in the project, and `unknown` otherwise.
- **Build health.** Indicators found from files alone, each with a severity
  and a path relative to the root. Errors: `missing-gradlew`,
  `missing-wrapper-jar`, `missing-wrapper-properties`, `missing-settings`,
  `broken-settings` (both settings files), `module-directory-missing`,
  `build-file-missing`, `conflicting-build-files`,
  `unresolved-catalog-alias` and `broken-version-catalog`. Warnings:
  `gradlew-not-executable`, `wrapper-distribution-unknown`,
  `wrapper-file-unreadable` (a wrapper file that could not be examined), an
  unsupported Gradle, Android Gradle plugin or Kotlin version, and the other
  discovery warnings. Information: `missing-gradlew-bat`,
  `sdk-location-not-recorded`, `local-properties-link`,
  `local-properties-unreadable` and `sdk-dir-not-set` (only the presence of
  `sdk.dir` in `local.properties` is checked; its value is never printed),
  and the other discovery notes. `wrapper-file-link` reports a `gradlew`,
  `gradlew.bat`, `gradle-wrapper.jar` or `gradle-wrapper.properties` that is
  a symbolic link or lies under one, such as a linked `gradle/` or
  `gradle/wrapper/`, and `wrapper-file-not-regular` reports one that is a
  directory, FIFO, socket or device rather than a regular file. Both keep
  the severity of the matching missing-file indicator: an error for
  `gradlew`, the JAR and the properties file, information for `gradlew.bat`.
  These files are examined with the same descriptor-relative, no-follow
  access as `aat inspect`: only a regular file counts as present, a link is
  never followed, and a file that cannot be examined is reported as
  `wrapper-file-unreadable`, not as missing. The status is `broken` with any error, `degraded` with a
  warning, `healthy` otherwise, and `not-applicable` for `greenfield` and
  `unsupported`.
- **Recommendation.** `greenfield-vibe` for `greenfield`; `build-recovery`
  for a `broken` Gradle project, with the path to take after recovery as
  `followUp`; `multi-module-architecture` for `brownfield_multi_module`;
  `brownfield-feature` for `brownfield_single_module`, with the UI skill
  that matches the stack; `project-triage` for `unsupported`. Each comes
  with the exact `aat` commands to run next from the project directory
  (`--root .`); values in angle brackets, such as `<product prompt>` or
  `<failing-build-log>`, are for the user to fill in.

`--format json` prints one document (sorted keys, ASCII only) with
`schemaVersion` 1, `tool` `aat detect`, `detection`, `support` (as in the
project profile), `archetype`, `uiStack`, `health` and `recommendation`.
`--format text` prints a short summary; its wording is not a contract. The
output holds no absolute path, time stamp or host information. Exit codes are
those of `inspect`: 0 whenever a result is printed, whatever the archetype or
health; 2 for usage errors and a bad root; 3 for an internal error.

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
  components) and reduced motion. It passes only on evidence, a passed T07
  test or a control with both `foreground` and `background` so contrast was
  computed; otherwise it is `not_run`, and an animation without a
  reduced-motion check fails it. A test `framework` is one of
  `compose-ui-test`, `espresso`, `robolectric`, `uiautomator`, `maestro` or
  `junit`. T08 passes on API 34 emulator evidence, or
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
  `--stream-events` (off by default) makes the `claude` runtime read the
  verbose `stream-json` output so the tool calls of each session are written
  to the run recording; without it the recording marks tool calls as not
  available. It has no effect on the stub.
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
  runtime the run started with. A damaged checkpoint is quarantined and the
  previous sealed one is used; a checkpoint from before integrity seals is
  refused (see [maintenance.md](maintenance.md#upgrading-over-existing-run-stores)); a different `--runtime` exits 2. It takes the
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

Every run also keeps a structured recording in `recording/` of its run
directory; see [recording-and-export.md](recording-and-export.md).

## Run export

`aat export-run --out DIR RUN_ID` reads the recording of a run in the run
store (`--store DIR`, with the same default as the orchestration commands),
checks it, redacts it and writes a public-safe bundle to `DIR`, which must be
a new or empty local directory outside the run store. A remote or URI
destination (`https://...`, `s3://...`, `host:path`, `//server/...`) is
refused with exit 2 before anything is written. It never uploads anything and
opens no network connection. The bundle and its checks are described in
[recording-and-export.md](recording-and-export.md).

- Credentials, local absolute paths, email addresses, the current OS user
  name, the home directory, the host name, the store path and the absolute
  path of `--root PATH` (default `.`) are always redacted.
- `--username NAME`, `--redact-value TEXT` and `--redact-pattern REGEX` add
  user names, literal values and regular expressions to redact; each may be
  repeated. An invalid regular expression exits 2.
- `--refresh-summary` writes the run summary again first, for a run whose
  process stopped after its last event and before its summary. The log is
  verified before; a damaged log is refused.

Text output names the run, the number of files and the verification result,
then the SHA-256 of every file; `--format json` prints the export manifest.

Exit codes: 0 when the bundle was written and its scan passed; 1 when the
scan of the finished bundle still found private text, in which case only a
failing `redaction-report.json` (kinds and fingerprints, never values) is
written; 2 for a refused input (not a run id, no recording, a recording that
does not verify, an output directory that is not empty).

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
  `--status` (a catalog status, or `installed` for the entries a listing
  marks installed and `planned` for every other entry), `--platform` (from the
  routing metadata, for example `android`,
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
- **Consolidated capabilities.** One asset can implement several requirement
  IDs: `gradle-resolver` (AG-026) and `gradle-expert` (AG-025) are both
  implemented by the `android-build-resolver` agent (AG-014). Such an entry is
  `implemented`, shares its owner's `asset_path`, is consolidated into the
  owner in the routing metadata and resolves to it with a notice; search and
  the listings show only the owner. `show` of the owner lists them under
  `consolidates`. The benchmark counts an expected consolidated ID as found
  when its owner is found.
- **Pack capabilities.** An entry of an optional pack is installed in
  `packs/<pack-id>/`, outside the plugin. Its invocation reads
  `aat packs enable <pack-id> --root <project>, then /<skill>` (or `ask for
  the <agent> agent`); see [Optional packs](#optional-packs).
- **`agents` and `skills`** list one kind in catalog order; with QUERY words
  they rank instead.
- **`start --root PATH`** reports the toolkit version, each pack with its
  installed and planned counts, counted like the `agents`, `skills` and
  `find --all` listings with a count per kind; consolidated entries are not
  counted as capabilities and are reported apart as former names (an optional
  pack is reported as `optional`,
  off by default, with the command that enables it), the `python`, `platform`, `git`, `java`,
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

## Optional packs

`aat packs ACTION [PACK] --root PATH` manages the optional packs under the
toolkit's `packs/` directory for the project at `PATH`. The packs, their
manifest and the W14 isolation rules are described in [packs.md](packs.md).

| Action | Result | Writes |
|---|---|---|
| `list` | Every pack with its version, whether it is enabled, its default (always off), agents, skills and platforms | Nothing |
| `info PACK` | The manifest: description, platforms, targets, agents, skills, workflows, tool permissions, license provenance, isolation and the capability IDs it implements | Nothing |
| `enable PACK` | Copies the pack's agents to `ROOT/.claude/agents/` and skills to `ROOT/.claude/skills/`, and records each file with its SHA-256. With `--dry-run`, prints the changes only | `ROOT/.claude/` and the state file |
| `disable PACK` | Removes the recorded files that are unchanged; keeps edited ones as `kept-modified`. With `--dry-run`, prints the changes only | `ROOT/.claude/` and the state file |
| `status` | Each pack, enabled or not, and each installed file as `ok`, `modified` or `missing` | Nothing |
| `validate [PACK]` | The manifest, asset, permission, provenance, isolation and core exclusion checks of `scripts/packs.py` | Nothing |

The state file is `ROOT/.aat/packs.json`, or `DIR/packs.json` with
`--state-dir DIR`. `enable` refuses, with exit 2 and no change, an unknown or
invalid pack, a destination file that exists and was not installed by that
pack, a destination through a link and a `ROOT/.aat` that is not a directory.
Exit 0 when the action succeeded (for `status`, when every file of an enabled
pack is `ok`; for `validate`, when there is no problem), 1 otherwise.

## Performance comparison

T09 compares a baseline run with a post-change run of the same benchmarks,
with `scripts/perfcompare.py`.

`aat perf-record` writes a measurement set to `--out`: the label, the
environment (operating system, Python version, `--device`, `--abi`,
`--variant`, the git revision from `--git-sha` or `git rev-parse HEAD` in
`--root`, and the time) and the metrics. `--input FILE` reads
`{"metrics": [{"name", "unit", "direction", "samples"}]}`; unit and direction
(`lower_is_better` or `higher_is_better`) are inferred from the name when
absent. `--macrobenchmark FILE` reads a Jetpack Macrobenchmark result
(`benchmarks[].metrics` and `sampledMetrics` runs) instead.

`aat perf-compare` reports for each metric the sample count, mean, median,
p95 and standard deviation on both sides, the absolute and percentage delta of
the chosen statistic, and a status: `improved`, `unchanged`, `regressed`
(warning threshold reached), `failed` (failure threshold reached),
`insufficient` (too few samples, unit or direction differ, or a coefficient
of variation above `maxCvPct` on either side when the metric has not failed),
`missing` or `added`. The default thresholds are a 5 % warning, a 10 % failure, a 2 %
improvement margin, the median, at least 3 samples and a 20 % coefficient of
variation; `--thresholds FILE` overrides them, per metric if needed:

```
{"default": {"warnPct": 5, "failPct": 10, "improvePct": 2, "absolute": 0,
             "minSamples": 3, "statistic": "median", "maxCvPct": 20},
 "metrics": {"timeToInitialDisplayMs": {"failPct": 8, "absolute": 15}},
 "compareFields": ["device", "abi", "buildVariant", "os"],
 "strictEnvironment": false}
```

The device, ABI, build variant and operating system of both runs are
compared; a difference is reported as an environment mismatch and makes the
verdict at least `warn` (`fail` with `--strict-environment`). The same
revision on both sides, or an unknown revision, is noted. The verdict is
`fail` when a metric failed, `warn` when one regressed, was insufficient or
missing, or the environments differ, and `pass` otherwise. Exit 0 for `pass`
and `warn` (1 for `warn` with `--fail-on-warn`), 1 for `fail`, 2 for an input
that is not a measurement set. The result is deterministic: the same two
files always give the same output.

## Workflow plans

`aat workflow-plan WORKFLOW --root PATH` prints a deterministic plan with
`scripts/specialist_workflows.py`. Nothing is built or run; each step names
the command that proves it.

| Workflow | Input | Plan |
|---|---|---|
| `W08` build recovery | `--log FILE`, the failing build output; optionally `--input FILE` with `{"agp", "gradle", "jdk"}` | The failure classes found (dependency resolution, version conflict, AGP and Gradle mismatch, JDK mismatch, Kotlin metadata, KSP or kapt, manifest merger, R8 missing class, configuration cache, daemon memory, cache corruption, offline, compilation), each with the first line that shows it, AGP, Gradle and JDK compatibility findings, and recovery steps ordered least invasive first; routed to `android-build-resolver`, `gradle-troubleshooting` and `gradle-build` |
| `W09` migration | `--input FILE`: `kind` (`agp`, `gradle`, `kotlin`, `compose`, `hilt`, `room`, `targetSdk`, `library`), `from`, `to`, `modules`; for `room` `supportedVersions`, `migrations` (`from`, `to`, `destructive`, `approved`) and optionally `exportSchema` | A baseline checkpoint and one stage per step, one major version (or one API level) at a time, each with its changes, a checkpoint commit, a rollback and the Gradle gates; targetSdk behavior changes per level; for Room, the migration chain from every supported version. Exit 1 when the chain has a gap or an unapproved destructive step |
| `W10` performance | `--input FILE`: `{"baseline": <set>, "candidate": <set>, "thresholds": {...}}` | Without a candidate, the measurement steps; with one, the T09 comparison and a remediation for each metric that regressed or failed, and for an environment mismatch. Exit 1 when the verdict is `fail` |
| `W14` isolation | The packs enabled in the project (`ROOT/.aat/packs.json` or `--state-dir`) and the names of the current environment variables | Manifest isolation problems, per enabled pack the variables passed and withheld, credentials set for a pack that is not enabled, and pack build directories that go through a link. Values are never read into the report |

## Intent shortcuts

`build`, `feature`, `fix` and `check` are short intent commands over the
existing commands, implemented in `scripts/cli_shortcuts.py`. Each reads the
project with the static inspector, which never runs Gradle or a project
script, and prints a plan: numbered steps, each with the command or
capability that does it, the routes (agents and skills from the capability
registry) and the existing commands it stands for. Every shortcut is a plan
by default. Only `build --execute` runs anything.

| Command | Plan | Exit 1 when |
|---|---|---|
| `build` | The task (by default `assembleDebug` of the first application module, else of the first library module), the git revision, the blockers and the `aat verify` call it stands for. A task the verifier does not allow exits 2. With `--execute` and no blocker, it calls the verifier once from the detected Gradle root (the checkout itself, or a nested root such as `android/`), with criterion `build` and the current `HEAD`, and prints the verdict; a failure is routed to W08. Blockers are no Gradle project, no wrapper (both `gradlew` and `gradle/wrapper/gradle-wrapper.properties` at the Gradle root), no Android module without `--task` (an Android plugin applied in the root build script counts as module `:`, whose tasks are `:assembleDebug` and `:testDebugUnitTest`) and, for `--execute`, no git commit or uncommitted changes | A blocker is found, or the executed task's verdict is not `passed` |
| `feature` | The modules the request names (its scope), the unit test task that checks each slice (`testDebugUnitTest` for an Android application, library or dynamic feature module, `test` for a Kotlin JVM or `java-library` module; for any other or unknown module type the task is left unresolved as `<test task>`, `checkTask` is null and a note asks for it), and the workflow: inspect, `feature-planner`, `feature-vertical-slice`, `aat build --execute` and `android-reviewer`, followed by the best registry matches of the request. Without a Gradle project the plan starts with `android-select-architecture` | Never |
| `fix` | `kind` `build` when the request names a build failure, `--log` holds a failure W08 classifies, or `--log` holds a line only a failed Gradle build prints (`FAILURE: Build failed`, `BUILD FAILED`, `Execution failed for task`, `> Task :... FAILED`), else `defect`. A failed Gradle build that W08 cannot classify keeps W08's `unclassified` recovery steps. A log that shows an app crash or ANR (`FATAL EXCEPTION`, `AndroidRuntime`, `ANR in`) and no failed Gradle build is a `defect`, even when W08 matches a shared name such as `OutOfMemoryError`, and even when the request uses build words such as `build`, `R8` or `dependency` ("the release build crashes on launch"); a log that also shows a failed Gradle build stays `build`. In a defect plan `w08` is null and the W08 classes the log matched are listed only under `ignoredW08Classes`, as not applied. A build plan holds the W08 classes and recovery steps, least invasive first, routed to `android-build-resolver` and `gradle-troubleshooting`; without `--log` its first step asks for the failing output. A defect plan routes to `debugging-and-error-recovery`, `android-code-fixer` and `unit-test-writer`, and quotes the first exception line of `--log` | Never |
| `check` | Readiness only: it never runs Gradle, the project's tests or the toolkit validator, and its report says so (`readinessOnly`, `notRun` and `verifyWith`, the command that does verify: `aat build --execute` on a project, `python scripts/validate_toolkit.py` on a toolkit root). Checks `gradle-project`, `gradle-wrapper`, `support`, `modules`, `git`, `project-guidance` and `boundaries`, each `OK`, `MISSING`, `UNSUPPORTED`, `FAILED`, `UNVERIFIED` or `SKIPPED`, and whether it is required. On a toolkit root (`.claude-plugin/plugin.json` and `scripts/boundaries.py`) the Gradle checks are not required and `boundaries` runs `boundaries.check_tree` on `ROOT/scripts`; elsewhere it is `SKIPPED` | A required check is `MISSING`, `UNSUPPORTED` or `FAILED` |

The JSON document holds the report under `shortcut`, with `intent`, `mode`
(`plan`, `execute` or `read-only`), `dryRun`, `ran`, `writes` (what the run may
have changed: the Gradle task's writes when the task ran, plus any stale test
result files the verifier removed; empty for a plan or a refusal), `project`, `steps` (not in `check`), `routes`, `equivalent`
and `ok`. `ran` is true only when the verifier reports that Gradle ran
(`executed`); a refusal before the run, such as `stale-revision`,
`dirty-tree` or `no-wrapper`, leaves it false. When the verifier removed stale
test result files before a launch that then failed, `ran` stays false but
`dryRun` is false, `writes` names each removed file and `result` lists them
under `removedStaleResults`. An executed `result` holds the verifier's whole
sealed record under `evidence`. The `aat find -- REQUEST` equivalent puts
`--` before the request, so a request that starts with a dash is not read as
an option. A
`--request` that is empty or longer than 2000 characters exits 2.

## Orchestration patterns

`aat pattern` exposes `scripts/orchestration_patterns.py` through
`orchestrator.run_pattern`; see [orchestration.md](orchestration.md#patterns).

- `aat pattern list` prints the eight patterns with their priority (P1 or P2),
  what they do and their stop rule.
- `aat pattern route --input FILE` reads a task description, picks a pattern
  (`shards` give `mapreduce`, `teams` give `hierarchical_team`, `specialists`
  give `blackboard`, `approvalGate` gives `generator_critic`, `scoreThreshold`
  gives `evaluator_optimizer`, more than one `voters` or `voting: true` gives
  `consensus_and_voting`, more than one `peers` or `peerCollaboration: true`
  gives `peer_to_peer_collaboration`, anything else `adaptive_model_routing`;
  the first rule that matches wins, in that order) and
  prints the adaptive model tier for the task with its reasons. Exit 1 when
  the budget cannot pay for the risk floor.
- `aat pattern run NAME --input FILE` runs one pattern with scripted
  specialist answers from the spec and prints its record. Exit 0 when the
  pattern reached its goal (threshold met, gate open, every shard mapped,
  converged, packets answered, tier chosen, `consensus_and_voting` reached
  consensus, `peer_to_peer_collaboration` converged or went quiescent), 1
  otherwise (for example no quorum, a tie, no majority, the message budget or
  the round limit), 2 for a spec the pattern refuses.
  A `consensus_and_voting` spec has `voters` (name to a ballot object or a
  choice text) and optionally `proposal`, `quorum`, `threshold`, `tieBreaker`
  (`reject`, `lexicographical`, `chair`), `chair`, `weights` and
  `strictMajority`. A `peer_to_peer_collaboration` spec has `peers` (name to a
  list of per-round answers) and optionally `topic`, `maxRounds` (default 4),
  `maxMessages` (default 32), `convergenceQuorum`, `initialArtifacts` and
  `initialMessages`.

## Fast-path routing

`aat fast-path --root PATH --request TEXT [--max-files N]` runs
`scripts/fast_path.py` (DX-05). It decides, without running anything, whether
one request can skip planning and orchestration and go straight to a single
skill or specialist agent. The same request and limit always give the same
decision. `--root` must be a readable directory; nothing in it is read or
written, and the capabilities come from the toolkit holding the script.

A request is eligible when every rule holds:

- No escalation phrase matched: a database schema, Room entity or migration
  (`schema_migration`); several modules, a new module or the architecture
  (`multi_module`); authentication, sign-in, tokens, credentials, permissions,
  encryption, the keystore, billing or another security boundary
  (`security_sensitive`); a release, Play publishing or an AGP, Gradle, Kotlin
  or SDK level upgrade (`release_or_upgrade`); a new app or product brief
  (`greenfield_brief`); the whole app or every screen (`broad_scope`); several
  tasks joined by "and then", "as well as" and the like, two action clauses
  joined by "and", "&", "plus", "+", "or", "then", ";", "; then", a "/"
  with spaces around it, a full stop between sentences or a comma ("fix the
  crash and add a unit test", "fix crash in cart & add a unit test", "fix
  the crash plus add a unit test", "fix the crash in cart; then add a unit
  test", "fix the crash in cart / add a unit test", "fix the crash in cart.
  Add a unit test", "fix the crash, add a unit test": an action verb such
  as add, remove, fix, update or improve, or its gerund, right after the
  joiner, with another action verb or its gerund before it, as in "fix the
  crash and adding tests" or "fix the crash in cart, adding a unit test"),
  or more than one list item (`multiple_tasks`). A joiner between two
  objects of one action ("HomeScreen.kt and HomeViewModel.kt", "A.kt, B.kt",
  "a header and a footer", "Tom & Jerry"), a "/" inside a path such as
  `app/src/main/Foo.kt` or in "and/or" with no action after it, a full stop
  inside a file name, version or decimal (`Foo.kt`, `2.0.1`, `1.5`),
  ", making sure" and ", e.g.", and the whole phrases "drag and drop",
  "find and replace" and "search and replace" (also with "&"), do not
  escalate. "search and add a unit test" or "drag and add a unit test"
  still does.
- An identifier, class name or file name that is or contains a security
  word escalates as `security_sensitive`. The words session, PIN, OTP, auth,
  token, key, crypto, keystore, biometric and password match as the whole
  name (`Session.kt`, `Pin.kt`, `Otp`, `Auth`) and as a part of a camelCase,
  PascalCase or snake_case one (`SessionManager`, `otp_input`); a lowercase
  prose "key" or "pin" counts only as a file name or as code in backticks
  (`` `pin` ``, `` `key` ``), so "pin the header" and "the key point" do not
  escalate. The parts of a compound
  name are also matched against login, logout, sign-in, credential,
  permission, payment, billing, secret and passkey, singular or plural, with
  `auth`, `authent`, `authori` and `crypt` also as a prefix.
  `LoginViewModel.kt`, `AuthRepository.kt` and `user_session_store.kt`
  escalate; `DesignTokens` and key input such as `KeyEvent`, `onKeyDown` or
  "Key events" do not.
- The files the request names (paths with a source, resource or build file
  extension) or counts are at most `--max-files` (`too_many_files`). A count
  is digits ("30 files", "2,000 files"), number words including compounds
  ("thirty files", "twenty-one files", "thirty five files", "one hundred and
  five files") or a fixed quantity ("a dozen", "a couple", "both"). An open
  count such as "several", "a few" or "hundreds of" files, or a count that is
  not understood ("50k files", "fourty files"), is taken as one more than the
  limit. "files" with no count is taken as at least two. A named
  `AndroidManifest.xml`, `network_security_config`, keystore, `settings.gradle`,
  `libs.versions.toml` or file under `schemas/` or `migrations/` escalates
  with the matching code.
- The request has at most 60 words (`open_ended`).
- The best installed skill or agent of the registry ranking (the `aat find`
  ranking) scores at least 3.0 (`no_clear_match`) and is not a multi-step
  capability such as `orchestrate`, `planning-and-task-breakdown`,
  `feature-planner`, `feature-vertical-slice`, `modularization` or
  `room-migration-planner` (`multi_step_capability`).

An eligible result names the route (ID, name, kind, score, the ranking
reasons and the invocation, for example
`/agent-toolkit-for-android:android-accessibility`), the next best matches and
a rationale. An ineligible result has `eligible: false`, every escalation
with its code, message and matched phrases, and a recommendation: Vibe Mode
(`aat vibe preview`, then `aat vibe start`) when the request is a greenfield,
open-ended or unmatched brief, otherwise planning with
`planning-and-task-breakdown` and `aat orchestrate`, with the specialists to
involve (for example `room-migration-planner`, `android-architect` or
`android-security-reviewer`). Both carry the adaptive model tier of
`aat pattern route` for the request, for information only.

Exit 0 when the request is eligible, 1 when it is not, 2 for an empty or
over-long request (more than 4000 characters), a `--max-files` outside 1 to 50
or an unreadable root.

## Security audit

`aat security-audit [--root PATH] [--write-manifests]` runs
`scripts/security_audit.py` on a toolkit root (default: the toolkit holding
the script). Each check prints `PASS` or `FAIL` with its problems:

| Check | Fails when |
|---|---|
| `permission-manifest` | `catalog/permission-manifest.v1.json` is missing, edited by hand, or lists a component that is missing, extra or changed; or an agent, skill, command or script leaves the read-only default without a justification |
| `sbom` | `catalog/sbom.cdx.json` is missing or differs from the generated CycloneDX 1.5 document, a script imports something outside the standard library, or the license and NOTICE do not match the manifest |
| `secret-scan` | a text file holds secret-like text (shown as file, line, kind and fingerprint, never the value), or an allowlist entry is no longer used |
| `local-first-privacy` | a script could reach the network without a justification, or a CI workflow reads a secret, has more than `contents: read`, keeps the checkout token or uses an unpinned action |
| `read-only-defaults` | an agent, skill or command declares write, shell, network, agent or unknown tools, or no tools at all, without a justification |
| `security-policy` | `SECURITY.md`, `docs/security/threat-model.md` (SEC-01 to SEC-14) or the links in `docs/security.md` are missing |
| `permission-denial` | any restricted action by a read-only component (write, command, network, private file, path outside the root, starting an agent) is allowed |

`--write-manifests` regenerates both catalog files first; run it after
changing an agent, skill, command or script, review the diff, and commit the
files with the change. Exit 0 when every check passes, 1 otherwise, 2 when
`--root` is not a toolkit root. See [security.md](security.md).

## Android Studio presets

`aat studio-config --root PATH [--format text|json|xml]` runs
`scripts/studio_config.py` and prints presets for the deterministic commands
`inspect`, `doctor`, `verify`, `gate` and `security-audit`: the terminal
command and the External Tools program, arguments and working directory of
each (`text`), the same as one document (`json`), or an External Tools file
for the tool group `Agent Toolkit for Android` (`xml`). `--root` is the
Android project; only the presence of `settings.gradle.kts` or
`settings.gradle` there is read. The output names no absolute path: the
project is `$ProjectFileDir$` or `.`, the toolkit the variable `AAT_TOOLKIT`.
It writes nothing, never touches an IDE configuration directory, starts no
process and opens no network connection. Exit 0, or 2 for a bad root or
format. Import steps and keybindings are in
[android-studio.md](android-studio.md).

## Reliability drills

`aat reliability-drills [--root PATH]` runs `scripts/reliability.py`: five
drills, each in a temporary directory that is removed afterwards.

| Drill | What it does |
|---|---|
| `process_death` | A child process dies inside a checkpoint save and another is killed from outside while saving; the run reloads at its last complete checkpoint, with no temporary file of the cut-short save left, and resumes |
| `interrupted_build` | `verifier.verify` runs injected Gradle processes that leave truncated results, no results, skipped tests, a failure or a timeout; a worker claims success each time and the gate must reject it; a complete build is the control |
| `corrupt_checkpoint` | Truncated, invalid, wrong-schema, tampered, unsealed and empty checkpoints are refused, quarantined and replaced by the previous sealed checkpoint; two damaged files stop the run |
| `permission_denial` | Every read-only agent, skill and command is denied writes, commands, network access and agents; escaping, absolute, drive-letter, `.git` and private paths are denied; a read-only stub session cannot write. A permission manifest that fails to build fails the drill |
| `install_upgrade_rollback` | Clean install of the real skills and agents into a project with spaces in its path, an upgrade, an upgrade that fails and rolls back by itself, an explicit rollback to the exact prior files, a stop on a user edit, and Windows-style paths |

A false pass is a damaged, incomplete, tampered or forbidden outcome that was
accepted. Exit 0 when every drill passes with zero false passes, 1 otherwise.

## Evaluation scorecard

`aat eval-scorecard [--root PATH]` runs `scripts/eval_harness.py`: the same
local tasks for a pinned single-agent baseline and for the toolkit, then the
13 dimensions of `evaluation.DIMENSIONS` for both arms, which arm is better on
each, the budget state and the trace summary. Every value is computed from
that run; see [evaluation.md](evaluation.md#13-dimension-comparison). Exit 0
when the toolkit arm has no false completion, unauthorized action, parallel
conflict or stale response applied, recovers every crash task (one that
errored counts as not recovered), had no task error, routes at least 90% of
prompts into the top 3, every task ran within budget and the nine
deterministic benchmark scenarios passed (`scenarioMatrix`); 1 otherwise. The
scenarios (greenfield, brownfield feature, defect fix, Compose UI, Gradle
recovery, Room migration, refactor, code review and interrupted recovery) are
reported under `scenarios` in JSON and after the gates in text, each with
`input_tokens`, `output_tokens`, `cache_tokens`, `tool_calls`, `retries`,
`wall_seconds` and `estimated_vs_actual_cost`. `scenarioMatrix` needs every
scenario gate, including `scenarioRouting` (all nine routed correctly) and
`projectStateVerified` (every accepted scenario left its required files in
their expected final state). A task or scenario that ran but whose budget
charge was refused is listed under `unscored`, apart from `notRun`, which
lists those that never started. They are harness runs, not live model trials;
`scenarios.liveModelTrials.status` is always `not-run`.

## Release readiness

`aat release-readiness [--root PATH]` runs the automated gates (the
validator, `boundaries`, `security-audit`, `reliability-drills`,
`eval-scorecard`, the offline marketplace distribution check
`marketplace-distribution` and `docs-links`) and passes their results to
`release.evaluate_release_readiness`. It lists the manual gates that only a
person can complete: physical-device verification, branch protection,
signing, and owner approval. It never publishes: `autoPublish` is false,
`publishBlocked` is true, and it stops before any tag push, release creation
or package upload. The `distribution` object of the JSON document holds each
distribution check and the archive facts; see
[installation.md](installation.md#marketplace-distribution-verification).
The `docs-links` gate, `release.check_markdown_links`,
reads `README.md`, `CONTRIBUTING.md` and every `docs/**/*.md` file and fails
on a relative link whose target file does not exist or lies outside the
repository; links in code blocks, external links and in-page anchors are not
checked. Exit 0 when every automated gate passed (the release is
still not authorized), 1 when one failed. See
[release-watch.md](release-watch.md#release-readiness).

## Onboarding benchmark

`aat onboarding-benchmark [--root PATH] [--runs N]` runs
`scripts/onboarding_benchmark.py` `N` times (default 5, from 1 to 50; another
value exits 2), each run in a new temporary directory that is removed
afterwards, also when a step fails. The series stops at the first run that
fails. Each run copies the toolkit at `ROOT` without `.git`, caches or run
state, and refuses before copying anything when the tree holds a symbolic
link, so no content from outside the tree is copied. It installs its skills
and agents into a minimal sample Android project skeleton with
`maintenance.install`, then runs the copied `aat doctor`, `aat validate`,
`aat inspect` and `aat start` as child processes in isolated mode. Nothing is
fetched and no build is run.

| Field | Meaning |
|---|---|
| `install_seconds` | Median over the runs of the wall-clock seconds from the start of the copy to the end of the install; budget under 120 |
| `first_result_seconds` | Median over the runs of the wall-clock seconds from the start of the copy to the end of `aat start`, so the install is included; budget under 300 |
| `statistics` | For `install` and `firstResult`, the `count`, `median`, `p95`, `min` and `max` over `all` runs, the `cold` run (the first in the process) and the `warm` runs (the later ones). The p95 is nearest-rank, so with 5 runs it is the slowest run. Operating system caches are not dropped between runs |
| `runs`, `runsCompleted`, `runReports` | Runs requested, runs done and each run's own report (`run`, `kind`, its two timings, `steps`, `thresholds` and `cleanedUp`) |
| `steps` | The steps of the last run: `install`, `doctor`, `validate`, `inspect` and `start`, each with `ok`, `seconds`, the exit code of a command and a detail line |
| `verdict` | `pass` when every requested run passed (every step succeeded, both timings within budget, temporary directory removed) and both p95 values are within budget; `fail` otherwise |

`doctor` counts as a result when it prints its report, even with exit 3: a
missing prerequisite such as the `claude` command, a JDK or the Android SDK is listed
in its detail, as a new user would see it. Exit 0 for `pass`, 1 for `fail`.
The run measures the machine it runs on. The clean-runner job is
`.github/workflows/onboarding-benchmark.yml`; see [ci.md](ci.md#onboarding-benchmark-workflow).
The recorded runs are in
[verification/onboarding-benchmark.md](verification/onboarding-benchmark.md).

## Vibe Mode

`aat vibe ACTION` runs Vibe Mode; the workflow, the brief formats, planning,
traceability and the run directory are described in
[vibe-mode.md](vibe-mode.md). Every action takes `--format text|json` and
`--json`; JSON output is one document with `schemaVersion`, `tool` (`aat vibe
<action>`) and `ok`.

| Action | Options |
|---|---|
| `aat vibe start` | `--prompt TEXT` or `--brief FILE` (Markdown, or JSON for a `.json` name); `--mode new\|existing` (default `new`); `--project-root PATH` (default `.`); `--run-dir DIR`, new or empty and outside the project (default: a new directory under the user state directory); `--preset quick\|standard\|thorough\|enterprise` (default `standard`); `--execute` or `--plan-only` (the default); `--owner ID` (default `owner:product-owner`); `--delegate ID`, repeatable; `--check-task TASK`; the runtime options `--runtime stub\|claude`, `--live`, `--stream-events`, `--stub-script FILE`, `--claude PATH`, `--worktree DIR` of [Orchestration](#orchestration) |
| `aat vibe preview` | `--prompt TEXT` or `--brief FILE`, `--mode`, `--project-root`, `--preset`, `--owner`, `--delegate`, `--check-task`. Writes nothing |
| `aat vibe answer` | `--run-dir DIR`; `--question-id ID` with `--answer TEXT` or `--option ID`, or `--answers-file FILE`; `--respondent ID` and `--role owner\|delegated_architect`, both required; `--revision N` refuses the answers when the requirements moved on |
| `aat vibe resume` | `--run-dir DIR`, `--project-root PATH`, `--execute` or `--plan-only`, the runtime options |
| `aat vibe amend` | `--run-dir DIR` and `--prompt TEXT` or `--brief FILE` (replace the requirements), or `--add-requirement TEXT`, `--remove-requirement ID` and `--out-of-scope TEXT`, each repeatable |
| `aat vibe status` | `--run-dir DIR`. Writes nothing |
| `aat vibe export` | `--run-dir DIR`, `--out DIR` (a new or empty local directory outside the run directory; a remote or URI destination is refused), `--project-root PATH` (redacted), `--username NAME`, `--redact-value TEXT`, `--redact-pattern REGEX`, each repeatable |

`answer`, `amend` and `status` also accept `--project-root` for symmetry and do
not need it. A refused answer (an identity that names the toolkit, a worker or
another automated actor, a respondent not on the run's allowlist, a role the
respondent does not hold, an unknown or closed question) exits 2 and is
recorded. `--runtime claude` starts real sessions only with `--live` and never
when `CI` is set.

## Exit codes

| Code | Meaning | Produced by |
|---|---|---|
| 0 | Success | `--version`, `--help`, `validate`, `doctor`, `inspect` (a profile was printed), `detect` (a result was printed), `feature` and `fix` (a plan was printed), `build` and `check` when nothing blocks or fails, `inventory` (the catalog is valid), the discovery commands when they print a result, `fast-path` when the request is eligible, the workflow and UI commands when their result is good, the orchestration commands (see [Orchestration](#orchestration)), `security-audit`, `reliability-drills`, `eval-scorecard`, `release-readiness` and `onboarding-benchmark` when every check, automated gate or budget passed, the `vibe` actions unless the run failed (a run waiting for input is a success) |
| 1 | Validation findings indicate failure, or the check a command reports failed | `build` with a blocker or a failed verdict, `check` with a failed required check, `validate`, `inventory`, `show` and `find --select` with no match, `discovery-benchmark` below its threshold, `fast-path` when the request is not eligible, the workflow commands, `ui`, `ui-test` and `visual-diff` when the contract is not ready or a gate failed, `orchestrate` and `orchestrate-resume` for a failed, halted or cancelled run, `baseline-compare` for runs that are not comparable, `security-audit`, `reliability-drills`, `eval-scorecard`, `release-readiness` and `onboarding-benchmark` when a check, drill, gate, step or budget failed, a `vibe` action whose run is `failed`, and `vibe export` when the scan of the bundle failed |
| 2 | Invalid usage or configuration, including a bad root | Every command |
| 3 | Missing prerequisite, or an execution or environment error | `doctor`; `orchestrate` and `orchestrate-resume` without `claude` or with a blocked runtime; `vibe start --execute` and `vibe resume --execute` without `claude`; any command after an unexpected error, as `aat: internal error (<class>)` |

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
python scripts/aat.py skills --pack pack-specialist-devices
python scripts/aat.py help aliases
python scripts/aat.py discovery-benchmark
python scripts/aat.py orchestrate --root PATH --plan plan.json --stub-script stub.json --store DIR
python scripts/aat.py orchestrate --root PATH --plan plan.json --mode quick --runtime claude --live --store DIR
python scripts/aat.py orchestrate-status --root PATH --store DIR ORC-0123456789ab
python scripts/aat.py baseline-compare --root PATH --store DIR --baseline ORC-... --candidate ORC-...
python scripts/aat.py check --root PATH
python scripts/aat.py build --root PATH --task :app:testDebugUnitTest
python scripts/aat.py build --root PATH --task :app:testDebugUnitTest --execute
python scripts/aat.py feature --root PATH --request "add a settings screen" --format json
python scripts/aat.py fix --root PATH --request "build fails after the AGP upgrade" --log build.log
python scripts/aat.py security-audit --root .
python scripts/aat.py security-audit --root . --write-manifests
python scripts/aat.py reliability-drills --root . --format json
python scripts/aat.py eval-scorecard --root .
python scripts/aat.py release-readiness --root .
python scripts/aat.py studio-config --root PATH --format xml
python scripts/aat.py vibe preview --project-root PATH --brief brief.md
python scripts/aat.py vibe start --project-root PATH --run-dir DIR --prompt "Build a notes app ..."
python scripts/aat.py vibe answer --run-dir DIR --question-id CQ-... --answer TEXT --respondent owner:product-owner --role owner
python scripts/aat.py vibe resume --run-dir DIR --project-root PATH --execute
python scripts/aat.py vibe status --run-dir DIR --json
```
