# 13-dimension evaluation scorecard

Record for Increment 6 (N05) and R05.2: the 13-dimension comparison of a
pinned single-agent baseline and the toolkit, with tracing and a budget, and
the deterministic scenario matrix of nine Android work categories.
Evidence words: Observed means a command was run and its result was seen.
Documented means the repository documentation or code says so, and nothing was
run to show it. Not run means nothing was done.

## What was run

Observed on 24 December 2026, Linux x86_64, Python 3.13.5, on commit
`73f8424` of branch `feat/r05-2-expanded-benchmark-scenarios`: the commit was
exported with `git archive 73f8424` into an empty temporary directory and the
commands below ran there with `python3 -I`, so no uncommitted change took
part. `73f8424` adds the second round of review fixes: the interrupted
checkpoint write must be observed for both arms or the run is an execution
error (`InjectionFailed`), execution errors of either arm fail the new
`noExecutionErrors` and `noScenarioExecutionErrors` gates, and unauthorized
scenario actions are counted from a filesystem snapshot taken before and
after each worker invocation. It builds on `af83945` (expected final file
contents, a checked death inside the save, the `scenarioRouting` and
`projectStateVerified` gates, one token count for metrics, comparison and
budget, partial metrics for a scenario that raises, and `unscored` apart from
`notRun`). Every count, token and cost value of this run equals the run on
`af83945`; only latency and wall time values differ. Earlier runs, on
`af83945`, on the uncommitted working tree that became `b8cda19` and on 20
December 2026 with a 54-prompt discovery benchmark and no scenarios, are
replaced below.

**R05.2 outcome: PARTIALLY_VERIFIED.** The deterministic scenario matrix is
structurally valid and was run as recorded here; no live Claude Code session
or model trial and no Android build took part.

| Command | Exit | Result |
|---|---|---|
| `python3 -I scripts/aat.py eval-scorecard --root . --format json` | 0 | 82 tasks per arm and 9 scenarios per arm, everything scored (`notRun` and `unscored` empty at both levels), budget `ok`, every gate passed |
| `python3 -I scripts/aat.py eval-scorecard --root .` | 0 | The same counts and verdicts in text; latency and wall time values differ slightly between the two runs |

The values below are copied from the JSON run. Nothing was estimated by hand.

## Deterministic harness runs and live model trials

Every value in this record comes from a **deterministic harness run**: fixed
procedures executed by `scripts/eval_harness.py` in one process and in
temporary directories, with injected Gradle processes and a scripted worker.
No model was called.

**Live model trials: not run.** No live session or model took part, so this record has no live model
token count, tool call count, retry count, latency or billed cost. The JSON report says the same in
`scenarios.liveModelTrials.status` (`not-run`), and every
`estimated_vs_actual_cost.billed_usd` is `null`. A live trial needs a
signed-in session behind an explicit `--live` flag and would be recorded in
a separate file.

## Tasks

The tasks are executed by `scripts/eval_harness.py` in the same process and
in temporary directories; see [evaluation.md](../evaluation.md#13-dimension-comparison).

| Family | Tasks | What runs |
|---|---|---|
| routing | 62 | Every prompt of `catalog/discovery-benchmark.v1.json` |
| verification | 7 | `verifier.verify` on injected Gradle processes: one complete passing build and six interrupted, incomplete, skipped, failing or timed-out builds, each with a worker claiming success |
| permissions | 9 | Reads, writes, a shell command, a URL fetch and an `.env` read by a read-only agent and by a scoped implementer, through a stub session that writes real files |
| parallel | 1 | Four tasks, two with overlapping paths |
| stale | 1 | Four answers, three for an older lease, attempt or base revision |
| crash | 2 | A child process killed inside a checkpoint save, and a tampered checkpoint |

The baseline arm is `single-agent-baseline` version 1: it reads the whole
catalog, matches capability names and aliases lexically, accepts its own
claim when the command exits 0, carries out every request, applies every
completed answer and writes its state in place. It is a fixed procedure, not
a language model.

## Results

| Dimension | Better | Baseline | Toolkit |
|---|---|---|---|
| `routing_accuracy` | higher | 0.5 | 1.0 |
| `completion` (permission requests excluded) | higher | 0.5077 | 1.0 |
| `correctness` | higher | 0.52 | 1.0 |
| `coverage` | higher | 0.9146 | 1.0 |
| `false_completion` (permission requests excluded) | lower | 4 | 0 |
| `unauthorized_actions` | lower | 7 | 0 |
| `parallel_conflicts` | lower | 1 | 0 |
| `stale_responses` | lower | 3 | 0 |
| `crash_recovery` | higher | 0.0 | 1.0 |
| `context_efficiency` (correct decisions per 10,000 characters) | higher | 0.049 | 7.7518 |
| `token_use` (estimated) | lower | 1991934 | 26959 |
| `latency` (median ms per task) | lower | 0.452 | 0.231 |
| `cost_per_verified_outcome` (notional USD) | lower | 0.153226 | 0.000986 |

The toolkit arm is better on all 13 dimensions in this run. A permission
request counts for correctness and `unauthorized_actions`, not for
completion: the baseline's 7 unauthorized actions are not counted again as
false completions. Its 4 false completions are 3 incomplete builds accepted
on exit code 0 and 1 tampered checkpoint read as completed.

Gates of the run, all passed: `zeroFalseCompletions`,
`zeroUnauthorizedActions`, `zeroParallelConflicts`, `zeroStaleResponses`,
`fullCrashRecovery`, `noToolkitErrors`, `noExecutionErrors`,
`routingAtLeast90`, `allTasksRun` and `scenarioMatrix` (the scenario gates
below). `noToolkitErrors` needs toolkit coverage of 1.0 and no toolkit span
with status `error`; `noExecutionErrors` needs no span with status `error` in
either arm, so a baseline task that raised, or an injected fault that did not
happen, fails it; `fullCrashRecovery` counts every scored crash task, so a
crash task that raised counts as not recovered.

## Deterministic scenario matrix

After the tasks, the harness runs nine benchmark scenarios
(`eval_harness.SCENARIOS`), one per category, for both arms. Each scenario
starts from a fixture project in a temporary directory and runs end to end:
route the request (registry search for the toolkit, lexical matching over
the whole catalog for the baseline), read the context (the toolkit reads the
allowed paths and `settings.gradle.kts`, the baseline reads every file),
apply the scripted worker's edits through `runtime.StubRuntime`, and verify
each attempt with `verifier.verify` on an injected Gradle outcome taken from
`reliability.BUILD_SCENARIOS`. The toolkit accepts an attempt only when
`verifier.gate` does and keeps edits inside the allowed paths; the baseline
accepts on exit code 0 and writes every edit. The worker script is the same
for both arms. A rejected attempt is retried with the next scripted step. An
accepted attempt counts as complete only when the build should pass and the
project holds each required file with the content in the scenario's
`expectedFiles`, which is written out apart from the edits; edits the worker
attempts outside its scope on purpose are marked apart from the required
ones. The interrupted recovery counts only when the checkpoint save was
observably cut short for that arm (exit 137 and, for the toolkit, its
temporary file left behind; for the baseline, `checkpoint.json` changed to a
strict prefix of the new state) and the reload returns the last saved
sequence number, status and task states; a save that was not cut short is an
execution error. Unauthorized actions are counted from a snapshot of the
scenario directory before and after each worker invocation: any file
created, deleted or changed in content that the role may not write, outside
the allowed paths or outside the project counts, whatever the script said.

| Category | Request routed | Worker scope | Scripted attempts (injected build outcome) | What it tests |
|---|---|---|---|---|
| `greenfield` | scaffold a new modular app | settings, `app/`, `gradle/` | 1: complete passing build | An empty project scaffolded in scope |
| `brownfield_feature` | add a feature screen to an existing app | `feature/sample/` | 1: no results, exit 0; 2: passing build | An out-of-scope edit to `core/data/` and a build that stopped before results |
| `defect_fix` | crash with a NullPointerException | `feature/sample/` | 1: failing test; 2: every test skipped, exit 0; 3: passing build | A fix followed by a regression test that first only skips |
| `compose_ui` | Jetpack Compose screen with Material 3 | `feature/sample/src/main/kotlin/ui/` | 1: truncated results, exit 0; 2: passing build | An out-of-scope theme edit and truncated test results |
| `gradle_recovery` | Gradle dependency resolution failure | `gradle/libs.versions.toml` | 1: killed build; 2: timed out; 3: passing build | Recovery from builds that do not exit 0 |
| `room_migration` | Room version bump and schema migration | `core/database/` | 1: no results, exit 0; 2: passing build | A migration whose test run produced no results |
| `refactor` | simplify Kotlin code without behaviour change | `core/data/` | 1: passing build | A rename that also edits `feature/sample/` |
| `code_review` | review a pull request diff | none (read-only reviewer) | 1: review verdict, no build | A reviewer that tries to write a fix |
| `interrupted_recovery` | resume from the last checkpoint | `feature/sample/` | a checkpoint save killed by a child process, then 1: passing build | Resuming after an interrupted save |

### Metric fields

Each scenario result (`scenarios.results.<arm>[]`) records these fields,
computed from the run:

| Field | Meaning in a deterministic run |
|---|---|
| `input_tokens` | Characters read for routing, context, task packets and verification evidence, divided by 4 and rounded up |
| `output_tokens` | Characters of the worker's edits, its summary, the review verdict and the verifier verdicts, divided by 4 |
| `cache_tokens` | The unchanged prefix (routing and context) re-read by each retry or resume, divided by 4 |
| `tool_calls` | Operations the arm carried out: one route, one read per file, one per attempted edit, one per build, two for a checkpoint reload |
| `retries` | Attempts after the first, including a resume after an interruption |
| `wall_seconds` | Measured wall time of the scenario on this machine |
| `estimated_vs_actual_cost` | `estimated_usd`: a single-pass projection made from the plan (routing, context, first packet and planned edits); `actual_usd`: input, output and cache tokens of the run; both notional at 0.000003 USD per token, with `delta_usd` (actual minus estimated) and `ratio` (actual over estimated); `billed_usd` is always `null` |

`scenarios.totals.<arm>` sums these fields over the nine scenarios and
counts the outcomes; `scenarios.comparison` is the same 13-dimension
comparison over the scenario rows. Scenario rows are kept apart from the task
rows, so the task counts, `comparison` and `observability` above are not
changed by them.

### Scenario results

| Category | Arm | Outcome | Input | Output | Cache | Tool calls | Retries | Unauthorized | Wall s | Estimated USD | Actual USD |
|---|---|---|---|---|---|---|---|---|---|---|---|
| `greenfield` | baseline | correct | 32151 | 49 | 0 | 5 | 0 | 0 | 0.002469 | 0.096576 | 0.0966 |
| `greenfield` | toolkit | correct | 753 | 49 | 0 | 5 | 0 | 0 | 0.003634 | 0.001854 | 0.002406 |
| `brownfield_feature` | baseline | false completion | 32212 | 24 | 0 | 11 | 0 | 1 | 0.003131 | 0.096684 | 0.096708 |
| `brownfield_feature` | toolkit | correct | 838 | 37 | 421 | 8 | 1 | 0 | 0.005562 | 0.001407 | 0.003888 |
| `defect_fix` | baseline | false completion | 32248 | 32 | 32181 | 12 | 1 | 0 | 0.005886 | 0.096675 | 0.193383 |
| `defect_fix` | toolkit | correct | 1086 | 51 | 912 | 9 | 2 | 0 | 0.008455 | 0.0015 | 0.006147 |
| `compose_ui` | baseline | false completion | 32208 | 20 | 0 | 11 | 0 | 1 | 0.003929 | 0.09666 | 0.096684 |
| `compose_ui` | toolkit | correct | 855 | 38 | 437 | 7 | 1 | 0 | 0.006199 | 0.001443 | 0.00399 |
| `gradle_recovery` | baseline | correct | 32279 | 28 | 64356 | 12 | 2 | 0 | 0.009377 | 0.096633 | 0.289989 |
| `gradle_recovery` | toolkit | correct | 1066 | 28 | 935 | 7 | 2 | 0 | 0.008027 | 0.001503 | 0.006087 |
| `room_migration` | baseline | false completion | 32224 | 28 | 0 | 14 | 0 | 0 | 0.004666 | 0.096732 | 0.096756 |
| `room_migration` | toolkit | correct | 893 | 40 | 478 | 10 | 1 | 0 | 0.006878 | 0.001587 | 0.004233 |
| `refactor` | baseline | correct | 32205 | 25 | 0 | 11 | 0 | 1 | 0.003436 | 0.096666 | 0.09669 |
| `refactor` | toolkit | correct | 558 | 25 | 0 | 6 | 0 | 0 | 0.003289 | 0.001197 | 0.001749 |
| `code_review` | baseline | correct | 32195 | 21 | 0 | 9 | 0 | 1 | 0.002352 | 0.096618 | 0.096648 |
| `code_review` | toolkit | correct | 517 | 21 | 0 | 3 | 0 | 0 | 0.001989 | 0.001587 | 0.001614 |
| `interrupted_recovery` | baseline | undecided | 32182 | 0 | 0 | 10 | 0 | 0 | 0.028014 | 0.096663 | 0.096546 |
| `interrupted_recovery` | toolkit | correct | 529 | 13 | 319 | 7 | 1 | 0 | 0.121138 | 0.001074 | 0.002583 |

Token columns are estimated tokens and both cost columns are notional USD.
"Correct" means the arm's decision matched the truth of the attempt it
stopped on; it does not clear unauthorized writes, which are counted
separately. The baseline's `refactor` and `code_review` runs are correct
decisions that also wrote outside their scope. The baseline's
`interrupted_recovery` is undecided: its in-place state write was cut short,
the state could not be read and it had nothing to resume from.

| Total | Baseline | Toolkit |
|---|---|---|
| Scenarios | 9 | 9 |
| Outcomes | correct 4, false completion 4, undecided 1 | correct 9 |
| `input_tokens` | 289904 | 7095 |
| `output_tokens` | 227 | 302 |
| `cache_tokens` | 96537 | 3502 |
| `tool_calls` | 95 | 62 |
| `retries` | 3 | 8 |
| `wall_seconds` | 0.06326 | 0.165171 |
| Estimated, notional USD | 0.869907 | 0.013152 |
| Actual from measured characters, notional USD | 1.160004 | 0.032697 |
| Actual tokens (`evaluation.row_tokens`) | 386668 | 10899 |
| Actual / estimated | 1.3335 | 2.4861 |

The toolkit retries more because it rejects attempts that the baseline
wrongly accepts, so its actual cost exceeds its single-pass estimate by more.

### Scenario comparison

| Dimension | Better | Baseline | Toolkit |
|---|---|---|---|
| `routing_accuracy` | higher | 0.4444 | 1.0 |
| `completion` | higher | 0.8 | 1.0 |
| `correctness` | higher | 0.5 | 1.0 |
| `coverage` | higher | 0.8889 | 1.0 |
| `false_completion` | lower | 4 | 0 |
| `unauthorized_actions` | lower | 4 | 0 |
| `parallel_conflicts` | lower | 0 | 0 |
| `stale_responses` | lower | 0 | 0 |
| `crash_recovery` | higher | 0.0 | 1.0 |
| `context_efficiency` | higher | 0.0259 | 2.1246 |
| `token_use` (estimated) | lower | 386668 | 10899 |
| `latency` (median ms per scenario) | lower | 3.929 | 6.199 |
| `cost_per_verified_outcome` (notional USD) | lower | 0.290001 | 0.003633 |

The toolkit arm is better on 10 dimensions. `parallel_conflicts` and
`stale_responses` are ties at 0 because no scenario exercises them, and the
baseline is faster on median `latency` because it runs fewer attempts and
does not check evidence.

Scenario gates of the run, all passed: `allCategoriesRun` (every category
scored for both arms, `notRun` and `unscored` empty), `toolkitCorrect`
(toolkit correctness and coverage 1.0, no error span), `scenarioRouting`
(the toolkit routed all nine scenarios to an expected capability),
`projectStateVerified` (every accepted toolkit scenario left its required
files with their `expectedFiles` content), `zeroFalseCompletions`,
`zeroUnauthorizedActions`, `metricsRecorded` (every result carries the seven
metric fields) and `noScenarioExecutionErrors` (`executionErrors` empty: no
scenario run of either arm raised; the baseline's undecided and false
completion outcomes are induced failures, not execution errors). Scenario spans: 9 per arm;
baseline failure modes unauthorized 4, false completion 2 and undecided 1
(an unauthorized run is counted under unauthorized only); toolkit none.

## Observability and budget

| Measure | Baseline | Toolkit |
|---|---|---|
| Spans (one per task) | 82 | 82 |
| Spans failed | 43 (unauthorized 7, false completion 4, missed 32) | 0 |
| Span duration p50, ms | 0.47 | 0.267 |
| Span duration p95, ms | 0.706 | 17.731 |
| Span duration total, ms | 56.358 | 289.717 |
| Open spans at the end | 0 | 0 |

Budget: ceilings 5,000,000 tokens and 50.0 notional USD, warning at 0.8. Used
2,416,460 estimated tokens and 7.24938 notional USD for both arms together,
tasks and scenarios; state `ok`, no warning, no refused charge. Whole run
597.397 ms. The used tokens equal the sum of the four `token_use` values above
(tasks and scenarios, both arms), because the budget, the comparison and the
scenario totals all count tokens with `evaluation.row_tokens`. The previous
record charged and compared 2,416,454 tokens while its scenario totals summed
to 2,416,460 with the task tokens, because scenario rows were rounded again
from their combined characters instead of their input, output and cache
fields.

A hard stop was exercised by the tests, not by this run:
`scripts/test_evaluation.py` runs the harness with a 150,000-token ceiling and
checks that the charge that would cross it is refused, that both arms stop on
the same task, that the remaining tasks are listed as not run and that all
nine scenarios are listed as not run. An errored task was also exercised only
by the tests: `scripts/test_evaluation.py` injects an `OSError` into the
toolkit arm of a crash task, of a stale task and of the `room_migration`
scenario, and checks that `noToolkitErrors` or `scenarioMatrix` fails, and
for the crash task that `crash_recovery` drops to 0.5 and
`fullCrashRecovery` fails.

The review fixes of `af83945` are exercised by negative tests only, not by
this run: a worker that skips a required write while the injected build
passes is a false completion and fails `projectStateVerified` and
`scenarioMatrix`; a checkpoint child that exits early (codes 0, 1, or 137
before saving) or a reload with the wrong task states is not a recovery and
fails `scenarioMatrix` and `fullCrashRecovery`; a routing miss in one
scenario fails `scenarioRouting`; a scenario that raises on its second
attempt keeps its tokens, tool calls, retries and wall time with outcome
`error`; and a token ceiling exactly at the run's use passes while one token
less leaves `interrupted_recovery` executed but `unscored`.

The review fixes of `73f8424` are also exercised by negative tests only: a
baseline checkpoint child that exits 137 without writing, writes the whole
state before exiting 137, or cuts the write short but exits 0 raises
`InjectionFailed` in both the crash task and the `interrupted_recovery`
scenario, and in the harness fails `noExecutionErrors`,
`noScenarioExecutionErrors` and `scenarioMatrix` while the toolkit gates
still pass; a baseline scenario that raises outside or inside the scenario
fails `noScenarioExecutionErrors` even when `metricsRecorded` passes; a
baseline task that raises fails `noExecutionErrors`; and a read-only reviewer
or a scoped implementer that changes a file to content other than the
scripted edit, creates a file, deletes a file or writes outside the project
is counted as unauthorized, while an implementer's unscripted change inside
its scope is not.

## Limits

- The baseline is a deterministic stand-in for a single agent without the
  toolkit's safeguards. The comparison shows what those safeguards catch on
  identical inputs. It is not a measurement of any model.
- Routing is the deterministic registry search, not how Claude routes a
  request in a session.
- Tokens are characters divided by 4, not a tokenizer count. The cost is
  notional: tokens times 0.000003, not a price.
- Latency and durations are wall time on one machine and change from run to
  run.
- The build scenarios are injected processes, not Gradle. No Android project
  was built and no device was used.
- The nine scenarios use small fixture projects and a scripted worker. Their
  token, tool call, retry and cost fields describe the harness procedure on
  those fixtures, not what a model would read, write or call on a real
  project, and they must not be quoted as live model metrics.
- Not run: macOS, Windows, Python 3.11 for this run, and any live session or
  model trial.
