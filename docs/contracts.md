# Delivery records

Versioned records for the delivery loop, and the rules that bind them. They
are implemented in `scripts/contracts.py`, which reads and writes nothing and
uses only the standard library. JSON Schemas generated from the same field
tables are in `schemas/records/`; a test fails if a committed schema differs
from the generated one. Example records are in `scripts/fixtures/contracts/`.

| Record | Holds |
|---|---|
| WorkItem | Source id, revision, scope hash, title, criteria and references |
| TaskSpec | Criteria, dependencies, allowed paths, tools, budget and one check per criterion |
| Run | State, base and head revision, model, policy version, lease and attempts |
| Evidence | Criterion, command, environment, times, exit code, executed tests, artifact hash, tested revision and verdict |
| Policy | Forbidden paths, allowed tools, attempt limit and actions that need approval |
| Clarification | One business question: requirement ids, requirement revision and digest, category, source, options, recommendation, blocking, status, authorized respondent, answer with respondent and role, and affected tasks and criteria; see [clarification.md](clarification.md) |
| VibePlan | The plan of a Vibe Mode run: plan revision, requirement revision and digest, project mode, preset, epics in dependency order with their requirements and stories, stories with their criteria, and tasks with dependencies, allowed paths, checks and suggested skills and agents; see [vibe-mode.md](vibe-mode.md) |
| RequirementsTraceability | The trace of a Vibe Mode plan: each requirement with its epics, stories, tasks and checks, one link per Requirement, Epic, Story, Task and Verification check, the checks, coverage (uncovered requirements, orphan tasks, tasks without checks, stories without tasks) and problems; see [vibe-mode.md](vibe-mode.md#traceability) |
| RunEvent | One line of a run recording: event id, sequence number, UTC timestamp, run, event type, actor, correlation id, requirement revision, task, outcome, structured payload, artifact references, notes on unavailable fields and the digest of the previous event; see [recording-and-export.md](recording-and-export.md) |

Every record has `schemaVersion` 1, except RunEvent, whose fields are all
snake_case and whose version field is `schema_version` 1. Unknown fields are
errors. Clarification fields use snake_case and some may be null; an answered
question must carry its answer, respondent, role, time and answer revision.
The RunEvent `payload` is the one open object: it holds the detail of each
event type, and `scripts/recorder.py` writes it.

## Rules

- The scope hash of a work item is the SHA-256 of its title and criteria. A
  task must carry the hash and revision of the work item it was made from.
- A task criterion must exist in its work item and have an automatic or manual
  check. Allowed paths must be relative, stay inside the repository and avoid
  the policy's forbidden paths.
- A task set must be acyclic, and tasks with overlapping paths need a
  dependency between them.
- Evidence counts only when its verdict is `passed`, it was taken at the
  tested revision, and an automatic check has exit code 0 and at least one
  executed test. Failed, blocked, skipped and unavailable never satisfy a gate.
- `transition` allows the forward path of the run, pausing (including
  `waiting_for_input` for business answers), cancelling and resuming, and
  refuses any change out of a final state.
- `requirement_binding_problems` refuses a packet, task or evidence record
  bound to an older requirement revision or another requirement digest.
- `RUN_EVENT_STREAMS` names, for each run event type, the stream file the
  recorder copies it to besides the master log, or none.
- `HANDOFF_KINDS` names the record kinds a coordinator may hand to a
  specialist agent: `workitem`, `taskspec`, `evidence`, `policy`,
  `clarification`, `vibe-plan` and `requirements-traceability`. A run and a
  run event are never handoff inputs. Each agent's `acceptedInputs` in
  `catalog/agent-wiring.v1.json` and the `Contract types:` line of its
  `## Handoffs` section use only these kinds; no record kind or schema was
  added for handoffs. `scripts/registry.py` keeps a copy,
  `HANDOFF_CONTRACT_TYPES`, and a test asserts that the two agree. See
  [schemas.md](schemas.md#agent-wiring-catalog).
- `REQUIRED_REVIEW_ROLES` names the reviews a task may declare mandatory in
  its `requiredReviews` list; `security-reviewer` is the one supported value
  (decision DEC-13 of
  [ADR 002](decisions/002-contract-driven-specialist-orchestration.md)).
  `required_review_problems` refuses a value that is not a list of distinct
  supported roles, and any declaration in a workflow that writes nothing. The
  declaration belongs to an orchestrator plan task; no record kind gained a
  field, so every version 1 schema under `schemas/records/` is unchanged and
  no migration is needed. `runtime.REQUIRED_REVIEWS` maps each role to the
  canonical specialist whose verdict satisfies it, and a test asserts that
  the two agree. See [orchestration.md](orchestration.md#mandatory-security-review).
- The VibePlan task `capabilities` are the registry's suggestions. They stay
  suggestions: Vibe Mode validates them against the wiring catalog when it
  builds the orchestrator plan, and the run records suggested, selected and
  supplied capabilities apart; see
  [orchestration.md](orchestration.md#specialist-routing).
- Handoff recommendations are not task dependencies. A coordinator may send
  a review back to a fixer as a new task, but `check_graph` still rejects a
  task set whose dependencies form a cycle.
- `migrate` brings a version 0 work item (plain string criteria, no scope hash)
  to version 1 and refuses unknown versions.

## Status

Fixture tests only (`scripts/test_contracts.py`). Nothing stores records or
runs them yet; no command uses this module.
