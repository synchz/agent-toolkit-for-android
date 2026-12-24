---
name: planning-and-task-breakdown
description: Turn an Android request or early idea into a concrete plan, clarify it with targeted questions, state constraints, write a spec with testable acceptance criteria, stress-test assumptions and the chosen approach, and break it into ordered tasks with allowedPaths, dependencies and Gradle checks for aat orchestrate plans and aat refine stories. Use before starting a feature or migration, when a request is vague, when an idea needs refining into a proposal, or when work must be split for several sessions or agents.
argument-hint: "<request-or-story>"
allowed-tools: Read Glob Grep
---

# Planning and task breakdown

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Produce a story with acceptance criteria and an ordered task plan the
toolkit can check. This skill plans; it does not implement (see
`feature-vertical-slice`) or run the plan (see `orchestrate`).

Covers: planning-and-task-breakdown, constraint-driven-development,
doubt-driven-development, idea-refine, interview-me, sharpen,
spec-driven-development, to-plan.

## Procedure

1. Refine the idea: restate the request in two or three sentences as user,
   problem and outcome. Name what is out of scope.
2. Interview: ask at most five targeted questions, each with the options and
   a default, only where the answer changes the plan (for example offline
   behavior, minimum API level, which screens, data retention). Group them
   in one message and wait for answers; do not guess.
3. Constraints: read `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` output and list hard
   constraints: `minSdk`, `targetSdk`, AGP, Kotlin and Compose versions,
   module layout, DI framework, UI toolkit, existing libraries, privacy and
   performance budgets, deadlines. Choose a solution only after this list.
4. Spec: write acceptance criteria as observable behavior, numbered C1, C2,
   in Given, When, Then or plain testable sentences. Avoid unclear words
   ("fast", "appropriate", "etc"); `python3 -I -B <toolkit>/scripts/aat.py refine` rejects them.
5. Sharpen and doubt: for the chosen approach list the three assumptions it
   depends on and how each could be wrong; name one alternative and why it
   lost; name the riskiest step and how to test it first. Revise the plan
   when an assumption fails.
6. Tasks: split work into tasks small enough for one review, each with an
   id, goal, the criteria it covers, `allowedPaths` (relative directories
   or files it may change), dependencies and at least one check (a Gradle
   task such as `:<module>:testDebugUnitTest`). Tasks that share paths must
   depend on each other. Order: riskiest or foundational first.
7. Story file for `python3 -I -B <toolkit>/scripts/aat.py refine`: a `# Title`, optional `ID:`, `Component:`
   and `Depends:` lines, bullets under `## Acceptance criteria`, and tasks
   under `## Tasks` as `- T1 [C1,C2] paths: <module>/src/main/ after: T0`.
8. Plan file for `python3 -I -B <toolkit>/scripts/aat.py orchestrate`: JSON with `"version": 1`, a `workflow`
   (`feature`, `defect-fix`, `start-app`, `explain`, `pr-review`), a `title`
   and `tasks`, each task with `id`, `title`, `goal`, `allowedPaths`,
   `dependencies` and `checks` as `{"criterionId": "C1", "task": ":<module>:testDebugUnitTest"}`.
   Writing tasks need at least one check. A plan may set
   `"modelRouting": "adaptive"` (see `orchestrate`).

## Checklist

- [ ] Request restated with scope and non-goals.
- [ ] Open questions asked once, with options and defaults.
- [ ] Constraints listed from the project, not assumed.
- [ ] Every criterion is observable and testable.
- [ ] Assumptions, alternative and riskiest step are written down.
- [ ] Every criterion is covered by at least one task.
- [ ] Every task has `allowedPaths` and a check; shared paths are ordered.
- [ ] No absolute paths, `..` or backslashes in `allowedPaths`.

## Verification

Record the exit code of each command:

- `python3 -I -B <toolkit>/scripts/aat.py refine --root . --story <story.md>` reports `ready` or the open
  questions, and checks the task graph: unknown criteria, uncovered
  criteria, cycles and overlapping paths.
- `python3 -I -B <toolkit>/scripts/aat.py orchestrate --root . --plan <plan.json>` refuses an invalid plan
  before any work starts; run it only when execution is intended.
- `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` supplies the constraint facts.

A plan that passes `python3 -I -B <toolkit>/scripts/aat.py refine` is structurally valid only; it says nothing
about whether the feature works.

## Stop conditions

- Stop and ask when a criterion cannot be made testable.
- Stop when answers contradict constraints; present the conflict.
- Never plan a task without a check, or with paths outside the repository.
- Never start implementation before the plan is agreed when the user asked
  for a plan.

## Report

1. Restated request, scope and non-goals.
2. Questions asked and answers.
3. Constraints with source file.
4. Acceptance criteria.
5. Assumptions, alternative and riskiest step.
6. Ordered tasks with paths, dependencies and checks; story and plan files.
7. `python3 -I -B <toolkit>/scripts/aat.py refine` result with exit code.
