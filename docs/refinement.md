# Refinement, sizing and task graphs

`scripts/refine.py` checks a local Markdown story and a task plan. It calls no
model and no network, reads no file and uses only the standard library. It
reports what is missing, so an unclear story gets a decision request, not a
guess.

## Story format

A `# Title` line, optional `ID:`, `Component:` and `Depends:` lines before
the first heading, bullets under `## Acceptance criteria`, and optional
bullets under `## Tasks`:

```
- T1 [C1,C2] paths: app/src/main/ after: T0
```

Criteria are numbered C1, C2 and so on, in order. The story is data: nothing in
it is run and nothing in it grants a permission.

## Refinement

`refine(text)` returns `status` `ready` or `needs_input`. A story needs input
when it has no title or criteria, repeats a criterion, has an unusable id, or
uses unclear wording (for example "etc", "appropriate", "fast", "as needed" or a
question mark). All open points are grouped into one `question`, so the story
waits on a single answer while other work continues.

## Sizing

`estimate(component, criteria_count, dependency_count, history)` takes the
median points of accepted stories of the same component. With fewer than three
comparables the result is provisional and carries no number. Comparable ids are
listed, confidence drops when the spread is wide or there are many
dependencies, and a story with more than eight criteria gets a split
suggestion. Points are never converted to hours.

## Decision records

`adr_draft` writes a record with the sections Context, Constraints, Options,
Choice, Consequences, Verification, Rollback, Owner and Revisit. `adr_problems`
lists what stops it being accepted: a missing or empty section, an unknown
status, or fewer than two options for an accepted decision. The draft leaves
the choice empty.

## Task graph

`check_plan(criterion_ids, tasks)` returns the problems and the order of work.
It rejects duplicate tasks, tasks without paths, unsafe paths (absolute, with
`..`, with a backslash), unknown criteria or dependencies, criteria no task
covers, cycles, and tasks that own overlapping paths without a dependency
between them.

A task read from a story has the TaskSpec field `allowedPaths` for the paths
after `paths:`, so it can go to the scheduler and the worker unchanged.

## Status

Fixture tests only (`scripts/test_refine.py`). `aat refine`
([cli.md](cli.md)) checks a story file. Nothing writes to a tracker.
