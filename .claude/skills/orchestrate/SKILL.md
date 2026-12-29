---
name: orchestrate
description: Coordinate Android repository work across skills, specialist agents and task leads, route a request to the right skill or specialist with aat find, select only the context each task needs, build bounded task packets, delegate and integrate results, lead one assigned task, follow open pull requests until blockers clear, and choose an orchestration pattern (evaluator_optimizer, generator_critic, blackboard, mapreduce, hierarchical_team, adaptive_model_routing, consensus_and_voting, peer_to_peer_collaboration) with aat pattern and aat orchestrate. It is also the single interactive entry point for complex Android work, consulting feature-planner, selecting specialists and handing durable execution to aat orchestrate or aat vibe. Use when a request spans several layers or specialists, when work should run in parallel, or when deciding how to split, review and stop a multi-step effort.
argument-hint: "<request-or-plan>"
allowed-tools: Read Glob Grep
---

# Orchestrate skills, specialists and patterns

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Route work, delegate it in bounded packets and pick a pattern with explicit
stop rules. Agents never coordinate by existing: the invoking session starts
each specialist, passes its packet and reads its result. This skill does not
write the plan (see `planning-and-task-breakdown`).

Covers: orchestrate, context-engineering, delegation,
implement-with-subagents, lead-task, shepherd, skills, using-agent-skills.

## Entry point

Installed as a plugin, this skill is invoked as
`/agent-toolkit-for-android:orchestrate <request>`. In a project-local or
manual install it is `/orchestrate <request>`. Both are this one skill; there
is no separate orchestration agent or command. The user describes the
outcome and does not need to name a specialist: this session selects them
and says which it selected and why.

This session is the coordinator. It holds the decisions, the integration and
everything that needs the user's answers. Specialists it consults return
advice; they never coordinate, delegate or execute on their own.

## Triage

Decide first whether the request needs coordination at all.

- **Read-only request**: a question, an explanation, a search, a status, or
  a review or check of named code. Answer it, or invoke the one skill or
  agent that covers it (run
  `python3 -I -B <toolkit>/scripts/aat.py fast-path --root . --request "<request>"`
  for the route). Do not consult `feature-planner`, do not write a plan and
  do not start `python3 -I -B <toolkit>/scripts/aat.py orchestrate` or
  `python3 -I -B <toolkit>/scripts/aat.py vibe start`.
- **Small change**: one layer and one skill, where the fast path is
  eligible. Use the routed skill in this session.
- **Complex work**: anything else, and any change that spans two or more
  layers or capabilities (data, UI, wiring, background work, tests, build),
  even when the fast path reports it eligible. Continue with the steps below.
  The fast path matches phrases and can rate a comma-separated multi-layer
  request as one task; this rule overrides it.

## Interactive coordination

1. **Inspect.** Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .`
   and keep the profile for the packets below.
2. **Clarify.** When the request leaves a consequential business decision
   open (roles and permissions, business rules, offline conflicts, data
   ownership and retention, privacy and consent, authentication, payments,
   notifications, MVP boundaries or acceptance criteria), run
   `python3 -I -B <toolkit>/scripts/aat.py vibe preview --mode existing --project-root . --prompt "<request>"`
   (`--mode new` for a new app) and show its business questions to the user.
   Wait for the user's answers. Never answer a business question yourself,
   never take a recommended option or a specialist's opinion as the answer,
   and never mark the question resolved without the user. Engineering choices
   may be proposed; label them as proposals.
3. **Decompose.** Consult the `feature-planner` agent
   (`agent-toolkit-for-android:feature-planner` when installed as a plugin)
   with the request, the profile and the user's answers. It returns the spec,
   acceptance criteria with ids, and dependency-ordered tasks, each with
   `allowedPaths`, a check and a recommended specialist.
4. **Select specialists.** For each task and concern, combine the planner's
   recommendation, `python3 -I -B <toolkit>/scripts/aat.py find <problem>`
   and the "Recommended downstream specialists" in each consulted agent's
   `## Handoffs` section. Use canonical names. Add the `android-architect`
   for module or architecture changes, `room-migration-planner` for a schema
   change, and `android-security-reviewer` with
   `"requiredReviews": ["security-reviewer"]` for any task that touches
   authentication, credentials, permissions, encryption, payments, exported
   components or another security boundary. Tell the user who was selected
   and why.
5. **Consult, advisory only.** Start a selected specialist as a subagent
   only when its read-only analysis changes the plan. Give it a bounded
   packet (step 4 of the Procedure below) with no write paths. Consultations
   that share nothing may run in parallel. One layer only: every toolkit
   agent's `tools` are `Read`, `Glob` and `Grep`, it has no tool that starts
   another agent, and it is never asked to delegate. Its recommended
   downstream specialists come back to this session, which decides whether
   to consult anyone else.
6. **Prepare the plan.** Convert the tasks into an orchestrator plan
   (see Running a plan) with `specialist`, at most two `skills` routed to that
   specialist, `requiredReviews` where step 4 requires it and a check for
   every writing task. Record what the user accepted in the plan's
   `agreement` object: `questions` (each answered business question as
   `{"question", "answer"}`), `acceptanceCriteria` (non-empty) and
   `capabilities` (the selected specialists and skills, each assigned to a
   task). Write the plan and story outside the project, for example in a
   temporary directory, through the normal permission prompt. Check the
   story and its task graph with
   `python3 -I -B <toolkit>/scripts/aat.py refine --root . --story <story.md>`.
   Show the plan file and its SHA-256 (`sha256sum <plan.json>`) to the user.
7. **Hand off durable work.** Implementation and verification that must be
   durable, scheduled, verified or resumable go to the existing control
   plane. Hand off the agreed plan file itself, bound to the digest the user
   accepted; show the exact command and run it only after the user agrees:
   `python3 -I -B <toolkit>/scripts/aat.py orchestrate --root . --plan <plan.json> --plan-sha256 <agreed-digest> --require-approval`.
   A plan file that changed after agreement is refused before any run
   starts, so show the changed plan again. The run stores the plan with its
   `agreement` and gives the agreement to every session. Do not hand a plan
   agreed here to Vibe Mode: it derives its own plan from a
   prompt or brief, so the agreed tasks and reviews would not travel with
   it. Start Vibe Mode only when the user chooses its intake
   instead of this plan. Real sessions need `--runtime claude --live`, which
   only the user may choose. A plan with problems is refused before any run
   starts; fix it and show it again. Do not schedule, retry or verify tasks
   in the conversation instead.
8. **Report.** Label every result with how it was produced (see Report).

Every shell command above runs through the normal permission prompt; this
skill never asks the user to bypass or pre-approve permissions. If the user
asks this session to make the change itself instead, that is ordinary
interactive editing under the session's permissions. It is not an AAT run and
is never reported as one.

## Procedure

1. Route: run `python3 -I -B <toolkit>/scripts/aat.py find <problem>` for each sub-problem and `python3 -I -B <toolkit>/scripts/aat.py show <name>`
   for the best match. Choose skills to load and specialists to start, and
   sequence them (for example inspect, plan, implement, test, review).
   Prefer one skill over several when one covers the task.
2. Decide what to delegate: delegate independent, well-bounded work with a
   clear check; keep decisions, integration and anything needing the user's
   answers in the invoking session.
3. Select context: for each task include only the goal, its criteria, the
   files and line ranges it needs, the constraints from `python3 -I -B <toolkit>/scripts/aat.py inspect --root .`
   and the conventions that apply. Leave out unrelated history and file
   dumps.
4. Build a task packet: id, goal, criteria, `allowedPaths`, protected paths,
   checks (Gradle tasks), inputs, expected output format and stop rules.
   Read-only specialists receive no write paths.
5. Lead a task: the lead owns one packet, reports progress and blockers,
   and never widens its own scope; out-of-scope findings go to the report.
6. Integrate: read each result, check it against the packet, run its checks,
   and resolve conflicts in the invoking session. Tasks with overlapping
   paths run one after the other.
7. Shepherd open pull requests: list each with its status, failing checks,
   requested changes and blockers; propose the next action and who owns it.
   Never merge, force-push or rewrite history.

## Patterns

Run `python3 -I -B <toolkit>/scripts/aat.py pattern list` for the patterns and their spec fields,
`python3 -I -B <toolkit>/scripts/aat.py pattern route --input <task.json>` for a recommendation, and
`python3 -I -B <toolkit>/scripts/aat.py pattern run <pattern> --input <spec.json>` to run one.

| Pattern | Use when | Stop rule |
|---|---|---|
| `evaluator_optimizer` | One artifact improves under a measurable score (lint count, benchmark, rubric) | Score reaches the threshold, or `max_iterations` is reached; report the best attempt |
| `generator_critic` | Quality needs an independent review before acceptance | The critic returns a structured defect list; stop at approval gate passed or the round limit; unresolved defects are reported |
| `blackboard` | Several specialists contribute partial findings to one problem (for example a crash across layers) | Versioned shared board converges (no new entries in a round) or the round limit is hit |
| `mapreduce` | Many independent shards (modules, files, screens) get the same operation | All shards done; a deterministic reducer merges results in a fixed order; failed shards are listed |
| `hierarchical_team` | A large effort splits into sub-teams under a lead | The lead decomposes into bounded packets, sub-teams finish or block, the lead synthesizes one result |
| `adaptive_model_routing` | Tasks differ in complexity, risk and token budget | Each task gets a fast, balanced or deep tier with a written rationale; budget guardrails stop or downgrade work when exceeded |
| `consensus_and_voting` | Several independent voters must decide one proposal (for example accept or reject a design) | One ballot per voter; consensus when the quorum is met and one choice passes the weighted share threshold; ties follow the tie breaker; dissent and abstentions are reported |
| `peer_to_peer_collaboration` | Peers of equal standing refine shared artifacts by messages, with no lead | Enough peers converge, a round sends no message and changes no artifact, or the message or round budget is spent |

Choosing: start with the simplest pattern that fits. Use `mapreduce` only
when shards share no files; use `generator_critic` for any change that will
be merged; use `hierarchical_team` only when there is more work than one
lead can review.

## Running a plan

`python3 -I -B <toolkit>/scripts/aat.py orchestrate --root . --plan <plan.json>` runs a plan of tasks with
`allowedPaths` and checks. A plan may set `"modelRouting": "adaptive"` to
apply adaptive model routing per task. The orchestrator serializes tasks
that share paths and refuses a writing task without a check.

## Checklist

- [ ] Each sub-problem was routed with `python3 -I -B <toolkit>/scripts/aat.py find` or a named skill.
- [ ] Each packet has goal, criteria, paths, checks and stop rules.
- [ ] Context per packet is limited to what the task needs.
- [ ] The pattern and its stop rule are stated before work starts.
- [ ] Parallel tasks share no paths.
- [ ] Results were checked against their packets before integration.
- [ ] No agent was assumed to start or coordinate on its own.

## Verification

Record the exit code of each command:

- `python3 -I -B <toolkit>/scripts/aat.py pattern route --input <task.json>` shows the recommended pattern.
- `python3 -I -B <toolkit>/scripts/aat.py pattern run <pattern> --input <spec.json>` records the stop reason.
- `python3 -I -B <toolkit>/scripts/aat.py orchestrate --root . --plan <plan.json>` validates and runs the plan.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task <task> --criterion <id> --revision <sha>`
  seals each task's evidence.

A finished orchestration run is evidence that tasks ran and their checks
passed; it is not a physical-device verification.

## Stop conditions

- Stop when a stop rule fires; never extend iterations silently.
- Stop and ask when packets conflict or a task needs paths outside its scope.
- Never delegate secrets, credentials or decisions the user must make.
- Stop and ask while a business question from step 2 is unanswered.
- Stop when a mandatory security review cannot be satisfied; never drop it.

## Report

Start with the execution mode, one of:

- `advisory`: triage, clarification, planning and read-only consultations.
  Say "No AAT run was started." Advice is not evidence that anything was
  implemented, built or verified.
- `interactive edit`: changes made in this session under its permissions,
  with the checks this session ran. Not an AAT run.
- `durable run`: a run started with the orchestrate or vibe start command of
  step 7. Give the run id and state that
  `python3 -I -B <toolkit>/scripts/aat.py orchestrate-status <run-id>` or
  `python3 -I -B <toolkit>/scripts/aat.py vibe status --run-dir <run-dir>` prints,
  and report as verified only the checks the run's verifier recorded.

Never report a native consultation as a durable run, and never report a run
id, a verification or a completed task that a command did not print.

1. Routing: sub-problem, skill or specialist, reason.
2. Packets issued.
3. Pattern, parameters and stop reason.
4. Results integrated, conflicts and how they were resolved.
5. Commands run with exit codes; open pull requests and blockers.
6. Not run and next steps.
