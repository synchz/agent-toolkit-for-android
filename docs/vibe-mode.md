# Vibe Mode

Vibe Mode takes one product prompt, Markdown brief or JSON brief and carries
it to an orchestrated Android run: intake, normalized requirements, business
clarification, a dependency-ordered multi-epic plan, requirement-to-check
traceability, execution through the orchestrator, recording and export. It is
implemented in `scripts/vibe.py` and run with `aat vibe`; the plugin command
`/agent-toolkit-for-android:vibe` previews a prompt or brief and reports a run.

Vibe Mode adds no gate of its own in place of an existing one. Execution goes
through `scripts/orchestrator.py` in the chosen mode with every gate of that
mode; see [orchestration.md](orchestration.md).

## Workflow

1. **Intake** (`aat vibe start`). `--mode new` starts a greenfield scope
   profile (Android, Kotlin, Jetpack Compose, an `:app` module and a note when
   the root already holds a Gradle build). `--mode existing` reads the project
   statically with `scripts/inspect_project.py` (no Gradle, no wrapper) and
   combines its profile (modules, support level, the application module and
   its unit test task) with the enhancement scope; a root without a Gradle
   project is refused.
2. **Normalization.** Requirements get stable ids `REQ-001`, `REQ-002`, and
   so on, their acceptance criteria get ids such as `REQ-001-AC1`, and the MVP
   boundary lists in-scope requirement ids and out-of-scope items. Every
   requirements document carries the `requirementRevision` and
   `requirementDigest` of the clarification ledger, and
   `issuedRequirementIds`, every id any revision has issued: a new
   requirement never takes the id of one removed by an earlier amendment.
   A brief that repeats an epic id is refused.
3. **Clarification.** `scripts/clarification.py` asks the business questions
   the scope leaves open (see [clarification.md](clarification.md)). With a
   blocking question open the run stops in `waiting_for_input`: no plan is
   made, no task starts and nothing is answered by the toolkit.
4. **Answers** (`aat vibe answer`). Only the owner named with `--owner` or a
   delegated architect named with `--delegate` answers, in their true role.
   An identity naming the toolkit, a worker, the orchestrator or another
   automated actor is refused, and so is a delegate answering as the owner.
   Each refusal is recorded. Every batch of answers moves the requirement
   revision on.
5. **Planning** (`aat vibe resume`). Once no blocking question is open, the
   run is planned: epics, stories, tasks, checks and capabilities (below).
   The plan is bound to the current requirement revision and digest.
6. **Execution** (`--execute`). The plan runs through the orchestrator. Its
   store is `orchestrator/` inside the run directory.
7. **Change** (`aat vibe amend`). A requirement or scope change moves the
   requirement revision on, invalidates questions about changed requirements,
   asks new ones, moves the current plan to `stale/` and the run to
   `replan_required` (or `waiting_for_input`). An orchestrated run of the old
   plan is marked superseded and left in its store. `aat vibe resume` plans
   again at the new revision.
8. **Status and export** (`aat vibe status`, `aat vibe export`).

## Inputs

A prompt (`--prompt TEXT`) is read line by line:

- bullets and sentences are requirements; an indented bullet is an
  acceptance criterion of the bullet above it;
- a first sentence such as `Build a habit tracker app where people track
  daily habits.` gives the title, and the part after `where`, `that`,
  `which` or `with` is a requirement;
- `Out of scope: ...`, `Later: ...`, `Non-goals: ...` and similar sentences
  are exclusions; `(later)` after a requirement keeps it outside the MVP;
- `AC: ...` adds a criterion to the requirement before it;
- `Epic: <title>` starts an epic for the lines that follow.
- a standalone label line such as `Requirements:` (a few words and a final
  colon, nothing after it) is skipped; it is not a requirement. In a
  Markdown brief the skip applies outside epic and story sections; there
  such a line is kept as text.

A Markdown brief (`--brief FILE`) uses headings:

```
# Recipe box

## Requirements
- REQ-007: A person saves a recipe with a name and ingredients
  - When the name is empty the recipe is rejected with an error

## Epic: Cooking mode
Depends on: Recipe library
Paths: app/src/main/cooking

### Story: Step through a recipe
- When the last step is done a finished message is shown

## Epic EPIC-005: Recipe library
Requirements: REQ-007

## Out of scope
- Meal planning

## Decisions
- validation and duplicate actions: Duplicate names are allowed
```

A story without `Requirements:` becomes a requirement of its own; a story
outside an epic is a single-story brief. `## Decisions` bullets name a
business category of [clarification.md](clarification.md) and state the rule,
so its question is not asked.

A JSON brief (a file ending in `.json`) has the keys `title`, `summary`,
`prompt`, `requirements` (text, or `{id, text, acceptance_criteria, mvp}`),
`epics` (`{id, title, depends_on, requirement_ids, requirements, stories,
allowed_paths}`, each story `{title, text, acceptance_criteria,
requirement_ids}`), `out_of_scope`, `acceptance_criteria` and `decisions`
(`{category, text}`). Unknown keys are refused.

## Planning

- **Epics.** The epics a brief names come first; every other in-scope
  requirement goes to a themed epic: accounts and access, payments and
  subscriptions, notifications and background work, data, storage and sync
  (including shared Room-backed state and repositories), settings and
  preferences, core features, navigation between screens, or verification
  and tests. A requirement that starts with "verify" or "verification" and names
  what the work is checked by or for (automated or named tests, lint, the
  build, behavior, regressions, new or unchanged screens), asks to add, write
  or run tests, or starts with a kind of automated test is a verification
  requirement; "Verify the PIN", "Verification of email addresses", "Verify
  email addresses with a test email", "Add a test purchase flow" and "Add test
  and debug menus" are product features. When the core requirements name two
  or more different screens with capitalized names, such as "Garden screen"
  and "History screen", each screen is its own core epic and core
  requirements that name no screen stay in "Core features"; one named screen
  or none keeps a single core epic. A name made only of verbs or technology
  words ("Edit screen" in "Tap Save on the Edit screen", "Compose screen") is
  not a screen, and such words and words like "Users" are dropped from the
  front of a name ("Users Tap Garden screen" names "Garden screen"). When the
  brief splits per screen, a data requirement that names a screen ("The
  Garden screen persists the selected plant") stays with that screen's epic,
  and that epic's capability hint includes the data hint. A greenfield
  run starts with a project foundation epic. Themed epics depend on the
  foundation and on the themes they build on (core features after accounts
  and data, payments after accounts, notifications after core features,
  navigation after core features and data, verification after every other
  epic). Epic dependencies must form a directed acyclic graph: a cycle or an
  unknown epic is refused with its path, and the epics are ordered
  topologically.
- **Stories and tasks.** A story per requirement unless the brief names
  stories. Each story has a logic task and, when its text describes a screen,
  list, form or other interface, a UI task after it. A story whose
  requirements are all verification requirements has one verification task
  instead, titled "Verify with unit tests, UI tests, build and lint: ...",
  and never a UI task. The `vibe-plan` version 1 task kinds are `foundation`,
  `logic` and `ui`, so a verification task is recorded with the kind `logic`;
  its title and its capabilities (ranked for tests, build and lint) mark it.
  The first task of a story depends on the last tasks of every story of the
  epics it depends on.
- **Checks.** Each task carries one check per acceptance criterion of its
  story: the criterion id and the Gradle task given with `--check-task`, by
  default the application module's `testDebugUnitTest`. An answer to an
  acceptance criteria question adds criteria, one per line or `;`, with ids
  such as `REQ-002-QA1`. The greenfield foundation task carries one
  engineering check, `EPIC-001-AC1`, which covers no requirement.
- **Capabilities.** For each task `scripts/registry.py` ranks the installed,
  implemented skills and agents for the task's words, its epic's theme and
  its kind; the first skill and the first agent are recorded and named in the
  task goal the orchestrator sends. When the catalog cannot be read the plan
  is still made and the run notes it.
- **Allowed paths.** The application module's `src` directory, the paths an
  epic gives, or for the foundation the module, the root build files and
  `gradle/`.

The plan is `vibe-plan.json`, a `vibe-plan` record
(`schemas/records/vibe-plan.v1.schema.json`).

## Traceability

`requirements-traceability.json` is a `requirements-traceability` record
(`schemas/records/requirements-traceability.v1.schema.json`). Each row links a
requirement to its epics, stories, tasks and checks, `links` holds one entry
per Requirement, Epic, Story, Task and Verification check, and `coverage`
counts the covered in-scope requirements and lists uncovered requirements,
orphan tasks, tasks without checks and stories without tasks. A requirement
is covered only by a check of one of its own acceptance criteria (from the
brief or a clarification answer); the foundation check and the checks of
other requirements in the same story do not count, and a link from a
requirement to a task without such a check has a null `checkId`. The coverage
problems block execution: a plan with any
of these problems is kept for review but never executed.
`vibe.traceability_problems(trace, plan)` checks a trace against its plan.

## Execution

`--execute` on `start` or `resume` builds one orchestrator plan (workflow
`start-app` for a new project, `feature` for an existing one) whose task
dependencies carry the epic order, and starts it in the `--preset` mode:
`quick`, `standard`, `thorough` or `enterprise`. The orchestrator needs a git
checkout with a commit. The business scope goes with it, with the recorded
answers as decisions and each requirement's tasks, so its packets and evidence
are bound to the same requirements. `--runtime stub` (the default) runs the
stub runtime; `--runtime claude` starts real sessions only with `--live` and
never when `CI` is set.

Each task's registry suggestions travel to the orchestrator as
`suggestedCapabilities`, not as goal prose. `vibe.orchestrator_plan`
validates them with the toolkit's `registry.CapabilityBinder` for the
implementer role: a suggested agent that resolves and can return an
implementer's result becomes the task's `specialist`, and a suggested skill
routed to the effective specialist in `catalog/agent-wiring.v1.json` is
selected in `skills`. Anything else is only recorded as suggested, and the
session gets the implementer's own specialist, `android-developer`. Each
dispatch then records the suggested, selected and supplied capabilities
apart; see [orchestration.md](orchestration.md#specialist-routing). The
`vibe-plan` record is unchanged: its tasks keep `capabilities` as the
suggestions. A JSON brief may declare `"required_reviews":
["security-reviewer"]` on a requirement, or at the top level as the policy of
every requirement in the brief. The accepted requirement keeps it as
`requiredReviews`, amendments preserve it, and every task of a story that
implements it carries the mandatory review in the orchestrator plan and its
checkpoint ([orchestration.md](orchestration.md#mandatory-security-review)).
A prompt or Markdown brief cannot declare it.

The orchestrated run's state is folded into the Vibe Mode run:

| Orchestrated run | Vibe Mode run |
|---|---|
| `completed` | `completed` |
| `failed`, `cancelled` | `failed` |
| `replan_required` | `replan_required` |
| `running`, `paused`, `halted`, `blocked`, `waiting_approval` | `running` |

The orchestrated run of a plan has a fixed id, derived from the Vibe Mode
run id and the plan revision (`vibe.orchestrator_run_id`). When a process
stops after that run was created but before its state was folded into the
Vibe Mode run, `aat vibe resume --execute` finds the run in the store and
continues it, recording an `orchestration_progress` event with status
`resumed`, so accepted tasks are kept and not done again.

A run waiting for approval names the `aat orchestrate-approve` command for its
verified patch digest, with `--store <run-dir>/orchestrator`. `aat vibe resume
--execute` continues a resumable orchestrated run; without `--execute` it
reads the orchestrated run's state again.

## States

| State | Meaning |
|---|---|
| `waiting_for_input` | A blocking question is open, or the answers are in and `resume` has not planned yet |
| `planned` | A current plan exists |
| `running` | The orchestrated run has not finished |
| `replan_required` | Answers or an amendment made the plan stale |
| `completed` | The orchestrated run completed |
| `failed` | The orchestrated run failed or was cancelled |

## Commands

| Command | What it does |
|---|---|
| `aat vibe start (--prompt TEXT \| --brief FILE) [--mode new\|existing] [--project-root PATH] [--run-dir DIR] [--preset PRESET] [--execute \| --plan-only] [--owner ID] [--delegate ID] [--check-task TASK] [runtime options]` | Intake, clarification, plan and, with `--execute`, orchestration |
| `aat vibe preview (--prompt TEXT \| --brief FILE) [--mode new\|existing] [--project-root PATH] [--preset PRESET] [--owner ID] [--delegate ID]` | What `start` would ask and plan; writes nothing |
| `aat vibe answer --run-dir DIR (--question-id ID (--answer TEXT \| --option ID) \| --answers-file FILE) --respondent ID --role owner\|delegated_architect [--revision N]` | Records answers, all or none |
| `aat vibe resume --run-dir DIR [--project-root PATH] [--execute \| --plan-only] [runtime options]` | Re-validates, plans when stale, executes or continues |
| `aat vibe amend --run-dir DIR (--prompt TEXT \| --brief FILE \| --add-requirement TEXT \| --remove-requirement ID \| --out-of-scope TEXT)` | Applies a requirement or scope change |
| `aat vibe status --run-dir DIR` | State, requirements, pending questions, epic progress, traceability; writes nothing |
| `aat vibe export --run-dir DIR --out DIR [--username NAME] [--redact-value TEXT] [--redact-pattern REGEX]` | Public-safe export of the recording |

Every action takes `--format text|json` and `--json`. The runtime options are
those of `aat orchestrate`: `--runtime stub|claude`, `--live`,
`--stream-events`, `--stub-script FILE`, `--claude PATH` and `--worktree DIR`.
Options, exit codes and the JSON envelope are in [cli.md](cli.md#vibe-mode).

An answers file is a JSON list, or `{"answers": [...]}`, of
`{"question_id", "answer"}` or `{"question_id", "option_id", "text"}`.
An `option_id`, given there, as `answer.option_id` or with `--option`, must
name one of the question's options; any other is refused with a non-zero exit
code and nothing is recorded. When no `text` is given, the option's label is
stored as the answer text; when both are given, both are kept.

Example:

```
aat vibe start --project-root . --run-dir ../vibe-run --prompt "Build a notes app where people keep short notes. Out of scope: sharing."
aat vibe status --run-dir ../vibe-run
aat vibe answer --run-dir ../vibe-run --question-id CQ-... --answer "When the title is empty an error is shown" --respondent owner:product-owner --role owner
aat vibe resume --run-dir ../vibe-run --project-root .
aat vibe resume --run-dir ../vibe-run --project-root . --execute
aat vibe export --run-dir ../vibe-run --out ../vibe-export
```

## Plugin command

`/agent-toolkit-for-android:vibe <prompt-or-brief> [project-path]` runs
`aat vibe preview`, and `/agent-toolkit-for-android:vibe status <run-dir>`
runs `aat vibe status`. Those two actions are the only ones the command
pre-approves, because they write nothing. The command never answers a
question; it shows the `start`, `answer`, `resume`, `amend` or `export`
command line for the user to run or approve.

## From the orchestrate skill

The interactive entry point, `/agent-toolkit-for-android:orchestrate`
(`/orchestrate` in a project-local or manual install), uses Vibe Mode in two
places; see
[orchestration.md](orchestration.md#interactive-coordination). To clarify,
it runs `aat vibe preview` on the request and shows the business questions
to the user, who answers them; the session never answers one itself. To hand
off durable work whose business scope should travel with the run, it shows
the `aat vibe start --execute` command and runs it only when the user agrees,
so the clarification gate of this page applies unchanged. Its planning and
consultations before that start no Vibe Mode run.

## Run directory

The run directory must lie outside the project and be new or empty. Without
`--run-dir`, `start` makes one under the user state directory
(`$XDG_STATE_HOME/agent-toolkit-for-android/vibe/<run-id>`, or
`~/.local/state/...`). It holds:

| Path | Holds |
|---|---|
| `vibe-run.json` | The sealed run state: requirements, clarification ledger, plan, plan history, execution summary |
| `requirements.json` | The normalized requirements with their revision and digest |
| `vibe-plan.json` | The current plan |
| `requirements-traceability.json` | The current trace |
| `stale/` | Plans and traces made stale by answers or amendments |
| `recording/` | The run recording |
| `orchestrator/` | The orchestrator store, once executed |

A state whose seal does not match, or whose clarification ledger fails its
integrity check, is refused.

## Recording and export

Every run is recorded from the start with `scripts/recorder.py` (see
[recording-and-export.md](recording-and-export.md)): `run_started`,
`intake_recorded`, the clarification events (`clarification_opened`,
`clarification_asked`, `clarification_answered`,
`clarification_answer_refused`, invalidated and superseded questions),
`requirements_revised`, `plan_created`, `plan_invalidated`,
`orchestration_progress` with per-epic progress, `issue_raised`,
`run_transition`, `run_finished` and `export_written`. The orchestrated run
keeps its own recording in its store.

`aat vibe export` refreshes the run summary, writes the public-safe bundle of
`scripts/exporter.py` (events, streams, summary, case study, redaction report
and a manifest with SHA-256 checksums) to a new or empty local directory
outside the run directory, and records the export. The project root, the run
directory, the user name, the home directory and the host name are always
redacted. Every external respondent (a delegated architect or reviewer
`<namespace>:<id>`, such as `external:project-architect`) is replaced as a
whole, namespace included, with a deterministic `<REDACTED_RESPONDENT_<n>>`
token: the same identity gets the same token in `events.jsonl`,
`clarifications.jsonl`, the summary, the report and wherever its id appears
in plain text, including the run's `respondents` list. `owner:<id>` becomes
`owner:[REDACTED:username]`, and the toolkit's own actors keep their kind.
`exporter.verify_export` fails when a respondent field still holds a raw
identity, or any value still reads `<namespace>:[REDACTED:username]` for a
namespace that is not `owner`, `vibe` or a toolkit actor; given the raw
identities with `respondents=`, it also fails on any plain-text occurrence.
Nothing is uploaded: a remote or URI destination, or one inside the
run directory, is refused before anything is written, and the refusal is
recorded as an `export_written` event with status `refused`. A failed
redaction scan is recorded with status `failed`. The run directory is a
private master record and the bundle is the public-safe layer; see
[repository-boundaries.md](repository-boundaries.md#run-evidence).

## Evidence

Structurally valid and covered by `scripts/test_vibe.py`: intake of prompts,
Markdown and JSON briefs in both project modes, normalization and stable ids,
the clarification gate, refusal of automated respondents, attributed answers,
resume, amendments and replanning, epic ordering and cycle rejection,
registry capability selection, traceability and its problem detection,
execution through the real orchestrator with the stub runtime and a stub
Gradle wrapper, recording, export and every command line action.

`scripts/test_vibe_acceptance.py` runs fifteen integrated scenarios across
Vibe Mode, clarification, the orchestrator, the recorder and the exporter: a
complete brief planned without questions; incomplete and conflicting briefs
that block planning and execution; a question raised mid-run that halts its
task; a wait that survives a restart; attributed answers that resume the
work; an amendment or changed answer that makes plans, packets and evidence
stale; refused automated answers and dispatches; greenfield and brownfield
multi-epic runs in dependency order; failures and refusals in the record;
resume after an interruption without repeated work; a redacted, checksummed
export that fails closed; missing mandatory evidence that blocks approval;
refused remote and traversal export targets; and unchanged non-Vibe
commands. It also checks [repository-boundaries.md](repository-boundaries.md)
and the `references/` links of skills and packs. Structurally valid only.

Not exercised in a live Claude Code session and not verified in an Android
build: no `--runtime claude --live` Vibe Mode run has been recorded. See
[status.md](status.md).
