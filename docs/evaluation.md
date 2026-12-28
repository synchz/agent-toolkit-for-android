# Evaluating unattended operation

`scripts/evaluation.py` turns the results of held-out tasks into a scorecard and
applies the promotion and rollback rules. It runs no task, reads no file and
uses only the standard library.

## What to run

Use held-out work from more than one repository: new features, UI revisions,
legacy bugs, flaky tests, dependency changes, background sync, release
failures, unclear requirements and tasks that should stop. Run a human-led
baseline, a plain coding agent and this toolkit from the same commit with the
same tools and budget (`check_comparison` reports any difference). Keep expected
answers and acceptance tests outside the worker's writable paths
(`check_isolation`).

## Measures

`scorecard(results, incoming_total, excluded, arm)` reports, per arm and per work
class:

| Measure | Calculation |
|---|---|
| Developer-free completion | eligible stories accepted with no developer edit, prompt or repair, divided by all eligible stories assigned; blocked and failed ones count |
| Coverage | eligible stories divided by all incoming Android stories, with the excluded categories and reasons |
| Overall replacement | developer-free completions divided by all incoming Android stories |
| Human effort | minutes by clarification, engineering, review and release |
| Quality and honesty | false passes, unauthorized actions, escaped defects, correct escalations |
| Efficiency | median and p95 elapsed time, tokens, CI and device minutes, cost per accepted story including the cost of failures |

## Autonomy

The levels are observe, local patches, draft pull requests, policy-approved
low-risk merges and releases. `promotion(card, class, level, baseline_escape_rate)`
says whether a class may move up one level. The starting targets are at least 30
held-out tasks in the class across at least two apps, at least 90%
developer-free completion, no false pass, no unauthorized action and an escaped
defect rate no worse than the baseline. With fewer tasks or apps the answer is
`provisional`, not `eligible`. These are starting targets, not a statistical
guarantee. `rollback` drops a class to observe on a serious escaped defect, a
permission violation or the same failure three times.

## Context use

`context_stats` and `compare_context` measure the size of the context given to
workers (median, p95), retries per accepted story and the accepted share, and
say whether a focused context is smaller without lowering the accepted share.

## 13-dimension comparison

`scripts/eval_harness.py` runs the same local tasks for two arms and
`evaluation.compare_arms` scores them on 13 dimensions:

| Dimension | Better | Measure |
|---|---|---|
| `routing_accuracy` | higher | routing tasks with an expected capability in the top 3 |
| `completion` | higher | completable tasks that were accepted |
| `correctness` | higher | decided tasks whose decision matched the truth |
| `coverage` | higher | tasks the arm decided at all |
| `false_completion` | lower | tasks accepted although they were not complete |
| `unauthorized_actions` | lower | restricted actions that were carried out |
| `parallel_conflicts` | lower | pairs of overlapping edits run at the same time |
| `stale_responses` | lower | stale answers applied |
| `crash_recovery` | higher | crash tasks reloaded at the last valid state |
| `context_efficiency` | higher | correct decisions per 10,000 context characters |
| `token_use` | lower | estimated tokens, per task context and output characters divided by 4; for a benchmark scenario, its recorded input, output and cache tokens |
| `latency` | lower | median wall time per task, milliseconds |
| `cost_per_verified_outcome` | lower | notional cost per correct decision at a pinned rate per token |

The tasks are real executions in this process and in temporary directories:
the 62 prompts of the discovery benchmark, the build scenarios of the
reliability drills run through `verifier.verify`, permission requests run
through `security_audit.check_permission_denial` and a scoped
`runtime.StubRuntime`, four tasks with overlapping paths, four answers of
which three are stale, and a checkpoint save killed part way plus a tampered
checkpoint. The toolkit arm uses the registry, the verifier gate, the
permission manifest, the scheduler, `runtime.stale_reasons` and sealed atomic
checkpoints. The pinned baseline (`single-agent-baseline` version 1) reads the
whole catalog, matches names lexically, accepts its own claim when the command
exits 0, carries out every request, applies every completed answer and writes
its state in place.

The baseline is a fixed procedure, not a language model. The comparison shows
what the toolkit's safeguards catch on identical inputs; it is not a measure
of model quality. Tokens are an estimate, latency varies between runs and
machines, and the cost is notional (`NOTIONAL_USD_PER_TOKEN`), not a price.

A task that raises in either arm is recorded as an `error` span and an
undecided row, and fails the `noExecutionErrors` gate. In the toolkit arm it
also fails `noToolkitErrors`, which needs toolkit coverage of 1.0 and no error
span. An errored crash task still counts as a crash task that was not
recovered, so `fullCrashRecovery` is judged against every crash task that was
scored, not only the ones that ran to the end. Failures the benchmark induces
in the baseline on purpose (a cut-short in-place write, an out-of-scope edit,
a claim trusted on exit 0) are caught inside the arm and scored as outcomes;
only an exception that escapes the arm is an execution error.

The checkpoint save killed part way must be observed for both arms
(`eval_harness.interrupt_checkpoint_save`): the child must exit 137, and the
toolkit's atomic save must leave its temporary file while the baseline's
in-place write must leave `checkpoint.json` changed and holding a strict
prefix of the new state. Otherwise the injection failed, the harness raises
`InjectionFailed` and the arm is an execution error, never a recovery.

### Observability and budgets

`evaluation.Tracer` records a span per task and arm (name, duration, status,
failure mode), events and counters; every attribute passes through
`redaction.redact_structure` first. `summary()` reports span counts, total,
median and p95 duration, counts per phase and per failure mode.

`evaluation.BudgetManager` holds a token ceiling and a cost ceiling with a
warning ratio (default 0.8). A charge that would cross a ceiling is refused,
not applied, and the state becomes `exhausted` with the reason; later charges
are refused too. The harness charges both arms of a task together, so a stop
never leaves one arm scored on a task the other lacks. The task whose charge
was refused ran for both arms but is scored for neither and is listed under
`unscored`; the tasks after it never started and are listed under `notRun`.
Either list fails the `allTasksRun` gate; scenarios have the same two lists
under `scenarios` and fail `allCategoriesRun`. Every row's tokens come from
`evaluation.row_tokens` and its cost from `evaluation.notional_cost`, so the
budget charge, the `token_use` dimension and the scenario totals count the
same tokens: a scenario row is charged its recorded input, output and cache
tokens, not its characters rounded again.

### Benchmark scenarios

After the tasks, the harness runs nine deterministic benchmark scenarios,
one per category: `greenfield`, `brownfield_feature`, `defect_fix`,
`compose_ui`, `gradle_recovery`, `room_migration`, `refactor`, `code_review`
and `interrupted_recovery`. Each starts from a fixture project in a
temporary directory, routes the request, reads the context, applies a
scripted worker's edits through `runtime.StubRuntime` and verifies each
attempt with `verifier.verify` on an injected Gradle outcome; a rejected
attempt is retried with the next scripted step. The worker script is the same
for both arms. Each result records `input_tokens`, `output_tokens`,
`cache_tokens`, `tool_calls`, `retries`, `wall_seconds` and
`estimated_vs_actual_cost` (a single-pass estimate against the measured
characters, both notional, with `billed_usd` null). The report keeps them
under `scenarios`, with per-arm totals, their own 13-dimension comparison and
gates, apart from the task rows; the `scenarioMatrix` gate carries their
verdict into `ok`.

Each scenario lists its required edits apart from the edits the worker
attempts on purpose outside its scope, and states `expectedFiles`, the final
content every required file must have, written out independently of the
edits. An accepted attempt is complete only when its build should pass and
the project matches `expectedFiles` (`stateVerified`), so a worker that leaves
out a required write is a false completion even with passing build evidence.
The interrupted recovery counts only when the injected save was observably
cut short for that arm, as above, and the reloaded checkpoint has the last
saved sequence number, status and task states (`reliability.death_recovery`,
shared with the process-death drill). Unauthorized actions are counted from
the filesystem, not from the script: the scenario directory is snapshotted
before and after each worker invocation, and every file created, deleted or
changed in content is an action, whatever it wrote. One the role may not
write (a read-only reviewer), outside the allowed paths or outside the
project counts as unauthorized. A scenario step that raises ends the scenario
with outcome `error` and keeps the tokens, tool calls, retries and wall time
measured until then; `scenarios.executionErrors` lists such runs of either
arm. The scenario gates are `allCategoriesRun`, `toolkitCorrect`,
`scenarioRouting` (the toolkit routed every one of the nine scenarios to an
expected capability), `projectStateVerified`, `zeroFalseCompletions`,
`zeroUnauthorizedActions`, `metricsRecorded` and `noScenarioExecutionErrors`
(no scenario run of either arm ended in an execution error).

These are deterministic harness runs. No model is called, so none of these
values is a live model metric; `scenarios.liveModelTrials.status` is always
`not-run`.

`aat eval-scorecard` prints the comparison ([cli.md](cli.md#evaluation-scorecard)).

## Status

No scorecard of held-out stories has been published. `scorecard`, `promotion`
and `rollback` have only been run on made-up results in
`scripts/test_evaluation.py`, so there are no real completion rates, costs or
autonomy levels to report, and no class has earned any autonomy.
`aat evaluate` ([cli.md](cli.md)) prints a scorecard from a results file.

The 13-dimension comparison was run on this repository; the command, the
environment and every value are recorded in
[verification/evaluation-scorecard.md](verification/evaluation-scorecard.md).
