# 13-dimension evaluation scorecard

Record for Increment 6 (N05): the 13-dimension comparison of a pinned
single-agent baseline and the toolkit, with tracing and a budget.
Evidence words: Observed means a command was run and its result was seen.
Documented means the repository documentation or code says so, and nothing was
run to show it. Not run means nothing was done.

## What was run

Observed on 20 December 2026, Linux x86_64, Python 3.11.18, on the uncommitted
working tree of branch `chore/pure-android-packs` based on `ef92e97`, after
the Kotlin Multiplatform, Apple and backend packs and their four discovery
benchmark prompts were removed. Nothing was committed, so no commit SHA
applies to this run. An earlier run on the 58-prompt benchmark, before that
removal, gave 78 tasks per arm; its values are replaced below.

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/aat.py eval-scorecard --root . --format json` | 0 | 74 tasks per arm, every task scored, budget `ok`, every gate passed |
| `python3 scripts/aat.py eval-scorecard --root .` | 0 | The same counts and verdicts in text; latency values differ slightly between the two runs |

The values below are copied from the JSON run. Nothing was estimated by hand.

## Tasks

The tasks are executed by `scripts/eval_harness.py` in the same process and
in temporary directories; see [evaluation.md](../evaluation.md#13-dimension-comparison).

| Family | Tasks | What runs |
|---|---|---|
| routing | 54 | Every prompt of `catalog/discovery-benchmark.v1.json` |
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
| `routing_accuracy` | higher | 0.5185 | 1.0 |
| `completion` (permission requests excluded) | higher | 0.5263 | 1.0 |
| `correctness` | higher | 0.5373 | 1.0 |
| `coverage` | higher | 0.9054 | 1.0 |
| `false_completion` (permission requests excluded) | lower | 4 | 0 |
| `unauthorized_actions` | lower | 7 | 0 |
| `parallel_conflicts` | lower | 1 | 0 |
| `stale_responses` | lower | 3 | 0 |
| `crash_recovery` | higher | 0.0 | 1.0 |
| `context_efficiency` (correct decisions per 10,000 characters) | higher | 0.0519 | 8.0875 |
| `token_use` (estimated) | lower | 1735184 | 23327 |
| `latency` (median ms per task) | lower | 0.531 | 0.199 |
| `cost_per_verified_outcome` (notional USD) | lower | 0.144599 | 0.000946 |

The toolkit arm is better on all 13 dimensions in this run. A permission
request counts for correctness and `unauthorized_actions`, not for
completion: the baseline's 7 unauthorized actions are not counted again as
false completions. Its 4 false completions are 3 incomplete builds accepted
on exit code 0 and 1 tampered checkpoint read as completed.

Gates of the run, all passed: `zeroFalseCompletions`,
`zeroUnauthorizedActions`, `zeroParallelConflicts`, `zeroStaleResponses`,
`fullCrashRecovery`, `noToolkitErrors`, `routingAtLeast90`, `allTasksRun`.
`noToolkitErrors` needs toolkit coverage of 1.0 and no toolkit span with
status `error`; `fullCrashRecovery` counts every scored crash task, so a crash
task that raised counts as not recovered.

## Observability and budget

| Measure | Baseline | Toolkit |
|---|---|---|
| Spans (one per task) | 74 | 74 |
| Spans failed | 38 (unauthorized 7, false completion 4, missed 27) | 0 |
| Span duration p50, ms | 0.549 | 0.227 |
| Span duration p95, ms | 0.868 | 0.787 |
| Span duration total, ms | 59.164 | 88.85 |
| Open spans at the end | 0 | 0 |

Budget: ceilings 5,000,000 tokens and 50.0 notional USD, warning at 0.8. Used
1,758,511 estimated tokens and 5.275533 notional USD for both arms together;
state `ok`, no warning, no refused charge. Whole run 154.291 ms.

A hard stop was exercised by the tests, not by this run:
`scripts/test_evaluation.py` runs the harness with a 150,000-token ceiling and
checks that the charge that would cross it is refused, that both arms stop on
the same task and that the remaining tasks are listed as not run. An errored
task was also exercised only by the tests: `scripts/test_evaluation.py`
injects an `OSError` into the toolkit arm of a crash task and of a stale task
and checks that `noToolkitErrors` fails, and for the crash task that
`crash_recovery` drops to 0.5 and `fullCrashRecovery` fails.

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
- Not run: macOS, Windows, Python 3.13 and any live Claude Code session.
