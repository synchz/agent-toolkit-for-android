---
name: orchestrate
description: Coordinate Android repository work across skills, specialist agents and task leads, route a request to the right skill or specialist with aat find, select only the context each task needs, build bounded task packets, delegate and integrate results, lead one assigned task, follow open pull requests until blockers clear, and choose an orchestration pattern (evaluator_optimizer, generator_critic, blackboard, mapreduce, hierarchical_team, adaptive_model_routing, consensus_and_voting, peer_to_peer_collaboration) with aat pattern and aat orchestrate. Use when a request spans several layers or specialists, when work should run in parallel, or when deciding how to split, review and stop a multi-step effort.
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

## Report

1. Routing: sub-problem, skill or specialist, reason.
2. Packets issued.
3. Pattern, parameters and stop reason.
4. Results integrated, conflicts and how they were resolved.
5. Commands run with exit codes; open pull requests and blockers.
6. Not run and next steps.
