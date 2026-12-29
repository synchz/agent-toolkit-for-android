# Orchestration

`aat orchestrate` runs a plan of tasks through specialists, each in an
isolated git worktree of the project, and keeps the whole run durable in a
run store outside the project. The commands are described in
[cli.md](cli.md#orchestration). This page describes how it works and what it
guarantees. What has been run, and at which evidence level, is in
[status.md](status.md) and
[verification/live-orchestration.md](verification/live-orchestration.md).

## Modules

| Module | Layer | Role |
|---|---|---|
| `scripts/runtime.py` | workflow | Runtime contract (`make_request`, `response_problems`, `stale_reasons`), `StubRuntime`, `ClaudeCodeRuntime`, modes, `Budget`, `allocate`, `Redactor` |
| `scripts/checkpoint.py` | workflow | Atomic checkpoints, control requests, the driver lock, artifacts, `ProfileCache` |
| `scripts/recorder.py` | workflow | The append-only structured recording of a run: events, streams, summary, watermark and integrity checks |
| `scripts/exporter.py` | workflow | The public-safe export of a recording, used by `aat export-run` |
| `scripts/orchestrator.py` | wiring | Plan loading and the run loop; wires `inspect_project`, `registry`, `scheduler`, `packets`, `worker`, `verifier`, `evidencecheck`, `review`, `evaluation` and `orchestration_patterns` (`run_pattern`, adaptive model routing) |
| `scripts/orchestration_patterns.py` | workflow | The eight P1 and P2 pattern engines, `route_model`, `select_pattern` and scripted runs (`run_spec`) |
| `scripts/vibe.py` | wiring | Vibe Mode: a parent run over the orchestrator that turns a prompt or brief into clarified requirements, a dependency-ordered multi-epic plan with traceability, and one orchestrated run of that plan; see [vibe-mode.md](vibe-mode.md) |

The workflow modules import only the standard library and other workflow
modules; `aat boundaries` checks this.

## The runtime contract

The control plane calls one method, `runtime.invoke(request)`. A request names
the run, the task, the specialist `role`, the `attempt`, the `leaseToken`, the
`baseRevision`, the task packet, the tools, the write rules, the working
directory, a timeout and a dollar ceiling. A response echoes that identity and
carries a `status` (`completed`, `failed`, `timeout`, `permission_denied`,
`blocked` or `error`), a bounded redacted `summary`, optional `claims` and
`verdict`, `permissionDenials`, `usage` (calls, cost, tokens, seconds) and the
SHA-256 of the raw output. The raw output itself is not kept.

- `StubRuntime` answers from a script and writes files the way a session
  would, refusing writes outside the granted paths. Tests and `--runtime stub`
  use it.
- `ClaudeCodeRuntime` starts one `claude -p` per request in the request's
  worktree, with a fixed argument array:
  `--permission-mode dontAsk`, `--tools` limited to the role's tools,
  `--allowedTools` with `Read`, `Grep`, `Glob` and, for a writer only,
  `Edit(<path>)` and `Write(<path>)` rules built from the task's allowed paths,
  `--disallowedTools` with `Bash`, `WebFetch`, `WebSearch`, `Agent`, `Task`
  and `NotebookEdit` (and `Edit`, `Write` for a reader), `--strict-mcp-config`,
  `--restricted`, `--no-session-persistence`, `--max-budget-usd` and
  `--output-format json`. No permission bypass argument can be built. `GIT_*`
  variables and the variables that tie a process to a running Claude Code
  session are not passed on. The output is parsed as untrusted JSON.

The orchestrator, not the model, builds and tests: specialists have no tool
that runs commands.

## Modes and budgets

| Mode | Roster | Concurrency | Attempts per task | Calls | Seconds | Cost (USD) | Tokens |
|---|---|---|---|---|---|---|---|
| `quick` | implementer | 1 | 1 | 6 | 900 | 1.00 | 400 000 |
| `standard` | implementer, reviewer | 2 | 2 | 20 | 1800 | 3.00 | 1 500 000 |
| `thorough` | architect, implementer, reviewer | 3 | 3 | 40 | 3600 | 8.00 | 4 000 000 |
| `enterprise` | architect, implementer, reviewer, security-reviewer | 4 | 3 | 80 | 7200 | 20.00 | 10 000 000 |

`allocate` gives each task the workflow's task role, a reviewer when the
roster has one, and a security reviewer when the roster has one and the task
owns a security-sensitive path (`AndroidManifest.xml`, a network security
configuration, ProGuard files, keystores). The architect runs once per run.
When the estimated calls exceed the call ceiling, optional roles are dropped
in the order security reviewer, architect, reviewer, and each drop is recorded
in `allocation.dropped`. A security review a task declares mandatory is never
dropped; see [Mandatory security review](#mandatory-security-review).

`Budget` charges every response. Before a dispatch, the calls of the task's
roles plus the calls still owed by tasks in flight must fit the call ceiling,
and the seconds, cost and token ceilings must not be reached. Otherwise no new
task starts, the tasks in flight finish, and the run stops as `halted` with
`stopReason` `budget exceeded: <calls|seconds|cost|tokens>`. The checkpoint
stays consistent; `orchestrate-resume` with higher ceilings continues it.
Each session also gets a timeout and a dollar ceiling no larger than what is
left.

Each role names the catalog entry whose guidance it follows (for example
`android-architect` for the architect). The run records whether that entry is
implemented; a role whose entry is missing uses its built-in instructions, and
the record says so.

## Interactive coordination

The `orchestrate` skill is the one interactive entry point for complex work
(DEC-07 of
[ADR 002](decisions/002-contract-driven-specialist-orchestration.md)):
`/agent-toolkit-for-android:orchestrate <request>` as an installed plugin,
`/orchestrate <request>` in a project-local or manual install. It is a skill
that runs in the main Claude Code session, not an agent and not a plugin
command, and ORCH-05 added no agent, plugin command or `aat` subcommand. The
user describes the outcome; the session selects the specialists and says
which and why.

| Step | What the session does | Writes or runs |
|---|---|---|
| Triage | A read-only request (a question, an explanation, a search, a review of named code) is answered directly or routed to one skill with `aat fast-path`. A one-layer change uses the routed skill. Anything spanning two or more layers or capabilities is complex, even when the fast path reports it eligible | Nothing; no plan and no run |
| Inspect | `aat inspect --root .` | Nothing |
| Clarify | `aat vibe preview` lists the open business questions; the user answers them | Nothing; the session never answers a business question |
| Decompose | Consults `feature-planner` for the spec, acceptance criteria and dependency-ordered tasks with `allowedPaths`, a check, a recommended `specialist`, `skills` and `requiredReviews` | Nothing |
| Select | Combines the planner's recommendation, `aat find` and each agent's `## Handoffs` section; adds `requiredReviews: ["security-reviewer"]` to security-sensitive tasks | Nothing |
| Consult | Optionally starts a read-only specialist as a subagent with a bounded packet and no write paths | Nothing |
| Prepare | Writes the plan and story outside the project and checks them with `aat refine` | A plan file, through the normal permission prompt |
| Hand off | Shows the `aat orchestrate --plan <plan.json> --plan-sha256 <agreed-digest>` command and runs it only when the user agrees; a plan whose `agreement` (answered questions, acceptance criteria, selected capabilities) or tasks changed after agreement is refused | A durable run in the run store that keeps the agreement and gives it to every session |
| Report | Labels the result `advisory`, `interactive edit` or `durable run` | Nothing |

Native delegation is one layer deep (DEC-09). Claude Code itself allows a
subagent to start further subagents when its tools permit it; the toolkit
prevents that by giving every agent only `Read`, `Glob` and `Grep`, so a
consulted specialist has no tool that starts another agent. Its recommended
downstream specialists return to the main session, which decides
(DEC-06). Headless sessions keep `Agent` and `Task` in `--disallowedTools`
(DEC-10). Domain leads are logical task groups of a plan, not agents
(DEC-08).

The skill pre-approves only `Read`, `Glob` and `Grep`. Every `aat` command,
plan file write and subagent start goes through the session's normal
permission settings. Real `claude` sessions in a run need `--runtime claude
--live`, which only the user chooses.

Advisory work is never reported as an AAT run. Planning and consultations
produce no run id, no checkpoint and no verification record; only a run that
`aat orchestrate` or `aat vibe` started has those, and only checks its
verifier recorded are reported as verified. When the user asks the session to
edit files itself, that is ordinary interactive editing, reported as such.
The decision record compares the two authorities in
[Execution authority](decisions/002-contract-driven-specialist-orchestration.md#execution-authority).

## Specialist routing

Three things stay separate in every dispatch (decision DEC-11 of
[ADR 002](decisions/002-contract-driven-specialist-orchestration.md)):

| Concept | Example | Decides |
|---|---|---|
| Execution role | `implementer` | Tools, write rules and verification obligations |
| Canonical specialist | `data-impl` | Which agent guidance applies |
| Selected skill context | `room`, `offline-first` | Which Android context the session receives |

A plan task may declare `specialist` (a canonical agent name) and `skills`
(at most two canonical skill names); Vibe Mode passes its registry
suggestions as `suggestedCapabilities`. A task that declares none gets the
role's own specialist (`android-developer` for the implementer,
`android-reviewer` for the reviewer, `android-security-reviewer` for the
security reviewer, `android-architect` for the architect and the explainer).

`registry.CapabilityBinder`, built by `aat orchestrate` and `aat vibe` from
the toolkit's own catalog, checks each selection against the capability
inventory and `catalog/agent-wiring.v1.json`:

- the specialist is an implemented canonical agent with a wiring record and
  an output kind the execution role can return (an implementer can return
  `implementation-result`, `fix-proposal` or `test-proposal`; a reviewer
  `review-findings`; a security reviewer `security-verdict`);
- every skill is an implemented canonical skill routed to that specialist;
- an asset of an optional pack counts only when the pack is enabled in the
  project (`.aat/packs.json`);
- the specialist's agent body and the skills' `SKILL.md` bodies, without
  frontmatter, fit 32 KiB (`GUIDANCE_BUDGET_BYTES`, the DEC-03 preload error
  threshold), chosen whole and in order by `packets.guidance`.

The orchestrator checks every declared selection, and the specialist of every
mandatory review, before it dispatches anything, on start and on resume. A
capability that is absent, disabled, unresolved (an alias, no wiring record,
a skill not routed to the specialist), incompatible with the role, unreadable
or over budget stops the run as `blocked`, with each blocker in
`capabilityBlockers` and an `issue_raised` event of category `capability`.
Without a binder a declared selection is a blocker too. A role's own
specialist that cannot be supplied is not a blocker: the session runs on its
built-in instructions and the binding says what was not supplied.

The guidance text reaches the session in the prompt, after the role's own
authority and before the task packet, under a preamble that says it grants no
tool, path or authority. The request's tools, write rules and the
`--disallowedTools` list, including `Agent` and `Task`, are the same with or
without guidance. Every dispatch, including each reviewer, records a
`capabilityBinding` in its attempt and its `agent_dispatched` event:

| Field | Holds |
|---|---|
| `executionRole` | The role that holds the authority |
| `suggested` | The task's `suggestedCapabilities`, never bound by themselves |
| `selected` | The specialist and skills chosen, and whether from the plan, the role or a mandatory review |
| `supplied` | `via` (`headless-prompt` or `none`), the name, inventory ID, asset path, SHA-256 of the whole file and supplied bytes of each asset, and the budget |
| `notSupplied` | Each capability that was not supplied, with its code and reason |
| `expectedOutput` | The specialist's output kind from the wiring catalog |
| `nativeSubagentInvoked` | Always `false`: guidance supplied through the headless runtime is not a native subagent invocation |

The checkpoint and the recording keep names and digests only, never the
guidance text. Whether the output was independently verified is recorded
separately, by the verification runs.

## Mandatory security review

A writing task may declare `"requiredReviews": ["security-reviewer"]`, the
one supported value (`contracts.REQUIRED_REVIEW_ROLES`, decision DEC-13). A
reading workflow refuses the declaration because it produces no patch. A
plan-level `"requiredReviews"` is the review policy of the whole plan and is
added to every task's own declaration when the plan is loaded.

- Every mode runs the review, including `quick` and `standard`, whose rosters
  have no security reviewer. `allocate` counts it, records it in
  `allocation.mandatory` with `mandatoryCalls`, and never drops it; a drop of
  the optional security reviewer names the tasks that keep it in
  `retainedFor`.
- When the calls left cannot hold every remaining task with its mandatory
  reviews, the run halts before dispatching anything, with `stopReason`
  `budget insufficient for the mandatory reviews: ...`. A run that runs out of
  calls later halts with `budget exceeded: calls`, as before. Before each
  mandatory review the remaining calls, time, cost and tokens are checked;
  when one is used up the review is not dispatched, the run halts with
  `budget exceeded before the mandatory ... review`, the gate stays closed
  and the task is queued again. Resume keeps the obligation and checks the
  budget again.
- The review session is given the canonical `android-security-reviewer`
  guidance. When it cannot be supplied the review is not dispatched, its
  verdict is recorded as `unavailable` and the run stops as `blocked`.
- Each verdict is kept in the task's `reviewGate` with the patch digest,
  revision, attempt, lease token, specialist and its SHA-256, and whether the
  session was independent (a separate read-only session that changed
  nothing). A new attempt moves earlier verdicts to `reviewGate.stale`.
- A task is integrated only when `runtime.review_gate_problems` finds an
  approving, independent verdict from the canonical specialist for the exact
  patch digest and revision. A rejection, failure, timeout, stale answer or
  missing verdict leaves the gate closed and the task is retried or fails.
- A task with a mandatory review is never rebased. When another task was
  integrated after it started, integration is refused and the task runs
  again on the new integration head, so the verdict is bound to the revision
  that is integrated.
- The final result, `orchestrate-approve` and `orchestrate-resume` check the
  gate again, and refuse a checkpoint whose tasks no longer carry the
  mandatory reviews of the plan (`checkpoint.review_obligation_problems`).
- A single-agent baseline keeps the mandatory reviews of every task.

Without a declaration nothing changes: the optional security reviewer of the
`enterprise` mode and its disclosed drop order stay as they were.

## A task, step by step

1. The scheduler leases a ready task: its dependencies are integrated, a lane
   is free and no running task owns an overlapping path. The lease has a
   fencing token that only grows.
2. A worktree is added at the current integration head. The packet holds the
   task, the cached project profile summary, the architect's notes,
   accepted dependencies and the feedback of a rejected attempt, selected by
   `packets.build` within a size budget.
3. The implementer works in that worktree. Its answer must carry the run,
   task, role, attempt, lease token and base revision the orchestrator still
   holds; otherwise it is rejected as stale.
4. The change is taken as a diff and given to `worker.run_task`, which applies
   it in a second worktree and refuses any path outside the allowed paths, a
   protected path (Gradle wrapper and build files, `gradle/`, `.github/` and
   the task's own), a link, a submodule or an empty change. The worker runs the
   checks on its commit.
5. Independent verification: every check runs again through
   `verifier.verify` in a fresh worktree at that commit, and every record goes
   through `verifier.gate` with the specialist's claim, which is compared and
   never trusted. A record with no executed test is rejected.
6. `review.build_bundle` binds the patch and the evidence to one
   `patchSha256`. Each reviewer gets a read-only worktree at that commit and
   must answer `approve`; any change it makes to the worktree rejects it. The
   approval records the digest it approves.
7. The patch is integrated on the integration head. When other work was
   integrated meanwhile, the patch is applied there; if it does not apply the
   task runs again on the new base, and if the integrated diff no longer has
   the approved digest the approval is stale and the task runs again.

A rejected attempt is retried with feedback until the mode's attempts per
task are used; the task then fails with `attempts exhausted`. A permission
denial is not retried and is reported as a permission fallback: no patch is
accepted and the task fails rather than being reported as done.

When every task is accepted, all checks run once more on the integrated head,
the final bundle is bound to its digest and the final patch is stored as an
artifact. With `--require-approval` the run waits for
`orchestrate-approve --digest`, which must name that digest and is refused when
the bundle no longer matches the repository.

## Parallel and sequential execution

Tasks run in parallel up to the mode's concurrency. The run discloses every
reason it runs sequentially, both in `execution.fallbacks` and in the text
output:

- `concurrency`: the mode or `--concurrency` allows one task at a time;
- `runtime`: the runtime cannot run sessions in parallel;
- `shared-files`: two independent tasks own a common path, so the second
  waits for the first and starts from its integrated result. Each wait that
  happens is also counted in `metrics.serializations`;
- `single-agent-baseline`: the baseline runs one task.

Gradle build files may be owned by tasks, which then serialize, but the
worker still refuses to change them unless the defaults change.

## Durable state

The run store, outside the project, holds one directory per run:
`checkpoint.json` (the full state), `record.json` (the redacted record),
`events.jsonl`, `control.json`, `lock` and `artifacts/`. Every transition
(dispatched, accepted, retry, task failed, blocked, final) saves the
checkpoint atomically: a temporary file in the same directory, flushed and
synced, then `os.replace`, then the directory is synced.

On resume, worktrees left by a stopped process are removed, every lease still
marked running is reclaimed with a new token (the attempt is recorded as
`interrupted`, and a late answer for the old token is stale), and the loop
continues. Accepted tasks are never dispatched again. A pause or cancel from
another process is a request in `control.json`, read before each dispatch and
after each answer: a pause lets the sessions in flight finish and be
checkpointed; a cancel discards their answers.

`record.json` holds the run without the plan text and without paths: states,
attempts, bounded redacted summaries, digests, usage, metrics and artifact
names. Summaries pass through `Redactor`, which replaces the project and home
paths and removes text shaped like keys and tokens.

A run started with a business scope keeps its clarification ledger in the
checkpoint. While a blocking question is open it stops in `waiting_for_input`
and dispatches no dependent task; a change that invalidates accepted work
moves it to `replan_required`. `record.json` holds only question ids,
respondents and roles. See [clarification.md](clarification.md).

Every run also writes a structured recording in `recording/` of its run
directory: transitions, clarifications, specialist dispatches and
completions, observed tool calls, verification runs, failures, repair
attempts and a run summary, each event in an append-only log with a sequence
number and a hash chain. The checkpoint saves the recording's watermark, so a
resumed run continues the same log without duplicating an event and records a
gap when a transition was saved but not recorded. Usage the runtime does not
report and tool calls that are not observable are marked as unavailable, never
filled in. A recording failure is noted in `recordingProblems` and never stops
the run. `aat export-run` writes a redacted, public-safe bundle of it. See
[recording-and-export.md](recording-and-export.md).

## Profile cache

The project profile from `inspect_project` is cached in the run store under a
fingerprint of the git HEAD, the `git status --porcelain` digest and the
SHA-256 of every Gradle build file (`settings.gradle*`, `build.gradle*`,
`gradle/libs.versions.toml`, `gradle.properties` and the wrapper properties;
`build/` and `.gradle/` directories are skipped). A changed part gives a new
key, so a stale profile is never used; the run records `hit`, `miss` or
`refreshed` with the reasons.

## Workflows

| Workflow | Kind | Task role |
|---|---|---|
| `feature`, `defect-fix`, `start-app` | Writing: verified patches | implementer |
| `explain` | Reading | explainer |
| `pr-review` | Reading, over `review.base`..`review.head` | reviewer |

A reading specialist's answer is stored as a redacted summary artifact; a
worktree it changed rejects the answer. Monitoring and resuming a run are
`orchestrate-status` and `orchestrate-resume`.

## Patterns

`scripts/orchestration_patterns.py` holds eight deterministic engines. Each one
takes plain data and the functions that do the specialist work, and decides
only order, stop rules and gates; it returns a record of every step and its
stop reason. The specialist functions are where a session would sit: in tests
and in `aat pattern run` they replay scripted answers, the way the stub
runtime does.

| Pattern | Priority | What it does | Stop rule |
|---|---|---|---|
| `evaluator_optimizer` | P1 | Evaluates a candidate (score 0 to 1 and feedback) and refines it with the feedback | Score at or above the threshold, `max_iterations` reached, or a refinement that changes nothing. The best candidate is kept |
| `generator_critic` | P1 | Generates a draft; a critic returns a structured defect list (`id`, `severity` critical, major, minor or info, `message`, `location`); the draft is revised | The approval gate opens when no critical or major defect is open; after `max_rounds` it stays closed |
| `mapreduce` | P1 | Maps every shard, in shard id order, and reduces the outputs once | Shards must have unique ids and share no path, so they are independent; a failed shard is recorded and the run is not complete |
| `blackboard` | P2 | Specialists, in name order, read a versioned board and write keyed entries; a write with a stale `expectedVersion` is a conflict | A round with no change (converged) or `max_rounds` |
| `hierarchical_team` | P2 | A lead splits the task into packets (`id`, `team`, `goal`, `allowedPaths`) for sub-teams and synthesizes their results | At most `max_packets` packets, each goal bounded, each for a known team, no path shared by packets of different teams |
| `adaptive_model_routing` | P2 | Scores complexity (files, lines, dependencies, tokens) and risk (keywords such as migration, security, signing; sensitive paths such as `AndroidManifest.xml` or schemas) and picks `fast` (haiku), `balanced` (sonnet) or `deep` (opus) | One decision with its rationale. Medium or high risk never goes below `balanced`; when the budget cannot pay for the tier it steps down one tier at a time, never below that floor, and refuses otherwise |
| `consensus_and_voting` | P2 | Asks each voter once, in name order, with its own copy of the proposal, for a ballot (`choice`, optional `rationale`, `confidence` 0 to 1, `abstain`) on one proposal, and tallies votes, weight (`weights`, default 1) and share of the non-abstaining weight | `no_quorum` when fewer than `quorum` voters (default a majority) cast a ballot; otherwise the leaders are the choices with the most weight, and several leaders are a tie that `tieBreaker` `reject` keeps, `lexicographical` breaks to the first name and `chair` breaks to the chair's choice if it is a leader (`tie`). The leader wins (`consensus`) when its share is greater than `threshold` (default 0.5) with `strictMajority` (default) or at least `threshold` without it; a threshold of 1 needs every non-abstaining ballot to name the same choice; otherwise `no_majority`. Weights that tie within a relative tolerance of 1e-9 are leaders together, and a total weight that is not finite is refused. The record holds the proposal as it was before voting and lists dissenters and abstentions |
| `peer_to_peer_collaboration` | P2 | Peers without a lead run once per round, in name order; each gets the previous round's messages addressed to it or broadcast to `*` by another peer (round 1 gets `initialMessages`) and the artifacts as they were at the start of the round, and answers `messages` (`to`, `body` of at most 4000 characters, `kind`), `artifacts` updates and `converged` | `message_budget` when a peer tries to send past `maxMessages` (the messages that fit are kept, the rest dropped and counted, the round ends); `converged` when at least `convergenceQuorum` peers (default all) answered converged in a round; `quiescent` (converged) when a round sends no message and changes no artifact; otherwise `max_rounds` |

`select_pattern` routes a task description to a pattern. `aat pattern list`,
`route` and `run` expose them; see [cli.md](cli.md#orchestration-patterns).

A plan may set `"modelRouting": "adaptive"`. Each session's model is then the
tier `route_model` picks for the task and role, with the tokens left in the
run budget as the guardrail; a security reviewer counts as high risk. When
`route_model` refuses because even the risk floor exceeds the tokens left, the
session uses the risk floor tier, the cheapest one allowed, not the runtime
default; the budget ceiling still stops the run when it is spent. Each
decision is kept in the run state under `modelRoutes`. Without the key, or
with `"fixed"`, every session uses the runtime default model and the plan
digest is unchanged.

The engines run in one process with plain functions. They are not yet driven
by live `claude -p` sessions; the live runtime is used by `aat orchestrate`
only.

## Baseline comparison

`--pattern single-agent` runs the plan as one task with the union of the
allowed paths and checks, one implementer, no reviewer and concurrency 1.
`baseline-compare` reads two records and refuses to call them comparable
unless the baseline is single-agent, the candidate multi-agent, and both
share the base commit, the runtime and the plan digest. It reports
completion, verification, latency, calls, cost, tokens, conflicts, retries,
serializations and whether the final patches are identical.

## Requirements covered

| Requirement | Where |
|---|---|
| D04, D06, D07 (workflow, verification and run-control commands) | `aat orchestrate*`, `baseline-compare`; [cli.md](cli.md#orchestration) |
| O01 to O12 as a group (orchestration, DAG scheduling, lanes, leases, checkpoints, retries, invalidation, review, sequential fallback) | `orchestrator._loop` over `scheduler.Scheduler`; the rows below for the IDs the issue names |
| O04, A07 (serialized shared-file ownership) | Path leases; `shared-files` fallback |
| O07, O10, A08 (atomic checkpoints, resume reconciliation) | `checkpoint.RunStore.save`, `Orchestrator.resume` |
| O08 (bounded retries) | `maxAttempts`; `attempts exhausted` |
| T11 (independent verification) | Fresh-worktree verification, `review.build_bundle`, reviewers |
| O12 (sequential fallback disclosure) | `execution.fallbacks` |
| W01, W02, W03, W06, W07, W13 | `explain`, `start-app`, `feature`, `defect-fix`, `pr-review`; status and resume |
| N03, N04 (external records, worktree safety) | Run store outside `--root`; isolated worktrees; `record.json` |
| N06 (profile caching) | `checkpoint.ProfileCache` |
| N07, A13 (budgets, budget routing) | `runtime.Budget`, `runtime.allocate` |
| D02, D03, D04, D08, O01, O03, O12 for ORCH-05 (one interactive entry point, planner decomposition, advisory consultation, hand-off to the control plane) | `.claude/skills/orchestrate/SKILL.md`, `.claude/agents/feature-planner.md`; [features/orch-05-interactive-coordination.md](features/orch-05-interactive-coordination.md) |
| O03 to O11, D08, A08, A13, A15, A16 for ORCH-04 (specialist binding, mandatory security review) | `registry.CapabilityBinder`, `Orchestrator._bind`, `runtime.review_gate_problems`, `checkpoint.review_obligation_problems`; [features/orch-04-specialist-routing.md](features/orch-04-specialist-routing.md) |
| A11 (zero-test rejection) | Plan check; `evidencecheck.acceptance_problems` |
| A15 (read-only defaults, permission fallback) | `runtime.tools_for`, `write_rules`; `permissionFallbacks` |
| A16 (stale responses, stale approvals) | `stale_reasons`; digest-bound approvals |
| VM-01 to VM-03, VM-05 to VM-07 (Vibe Mode intake, normalization, traceability, clarification gate, revision-bound replanning, multi-epic orchestration) | `scripts/vibe.py`, `aat vibe`; [vibe-mode.md](vibe-mode.md) |
| P1 and P2 patterns (evaluator-optimizer, generator-critic, map-reduce, blackboard, hierarchical team, adaptive model routing, consensus and voting, peer-to-peer collaboration) | `orchestration_patterns`; `orchestrator.run_pattern`; plan `modelRouting`; `scripts/test_orchestration_patterns.py` |

## Limits

- Only the `claude` CLI is a live runtime. Sessions in flight cannot be
  interrupted by pause or cancel; they finish or reach their timeout.
- A cancel request takes effect after the answers in flight come back.
- The final result is a patch in the run store and a commit object in the
  project's object database; no branch or ref is created and nothing is
  pushed.
- Gradle files stay protected by the worker; a task that must change them is
  refused.
- The token ceiling counts the tokens a runtime reports; the stub reports none.
- Specialist guidance is supplied as prompt text to a headless session. It is
  not a native subagent invocation, and a skill's supporting files are not
  supplied. Its effect on a live model has not been measured.
- A mandatory security review is declared per task, by the plan policy or,
  in Vibe Mode, by the accepted requirements of a JSON brief. No path rule
  makes it mandatory by itself.
- Interactive coordination is a skill's instructions to the main session.
  Its triage, specialist selection and labels depend on the model following
  them; the tests check the instructions and the commands they name, not a
  model's behaviour. The plan file is written by the session, and no command
  converts a planner's output into a plan.
