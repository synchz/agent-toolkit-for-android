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

Every record has `schemaVersion` 1. Unknown fields are errors.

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
- `transition` allows the forward path of the run, pausing, cancelling and
  resuming, and refuses any change out of a final state.
- `migrate` brings a version 0 work item (plain string criteria, no scope hash)
  to version 1 and refuses unknown versions.

## Status

Fixture tests only (`scripts/test_contracts.py`). Nothing stores records or
runs them yet; no command uses this module.
