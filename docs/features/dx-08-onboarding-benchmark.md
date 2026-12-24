# DX-08: Clean onboarding benchmark

Feature record for pull request #122, branch
`feat/dx08-onboarding-benchmark`.

## Requirement

- The DX-08 row of the [roadmap](../roadmap.md): "A recorded benchmark on a
  clean machine: install in under 2 minutes and a first useful result in
  under 5 minutes."
- The command is specified in
  [cli.md, Onboarding benchmark](../cli.md#onboarding-benchmark), the
  clean-runner job in [ci.md](../ci.md#onboarding-benchmark-workflow), and
  the recorded runs in
  [verification/onboarding-benchmark.md](../verification/onboarding-benchmark.md).

## Use cases

1. **Actor:** a toolkit maintainer. **Goal:** check that a new user can
   install the toolkit and get a first useful result within the budgets
   before a release. **Flow:** run
   `python scripts/aat.py onboarding-benchmark --root .`; the command copies
   the toolkit into a temporary directory, installs it into a sample Android
   project skeleton, runs `doctor`, `validate`, `inspect` and `start`, prints
   each step with its timing and the verdict, removes the temporary directory
   and exits 0 for `pass` or 1 for `fail`.
2. **Actor:** a CI job or script. **Goal:** read the timings and verdict as
   data. **Flow:** run the command with `--format json`; stdout is one JSON
   document with `install_seconds`, `first_result_seconds`, `steps`,
   `verdict` and `cleanedUp`; the exit code carries the verdict.
3. **Actor:** a contributor whose change slows onboarding or breaks a first
   step. **Goal:** see which step failed or which budget was missed.
   **Flow:** the failing step is reported with `ok` false, its exit code and
   a detail line, later steps are not run, the verdict is `fail` and the exit
   code is 1; the temporary directory is still removed.
4. **Actor:** a maintainer or reviewer. **Goal:** clean-machine evidence.
   **Flow:** trigger `.github/workflows/onboarding-benchmark.yml` (Actions,
   "Run workflow", or a pull request that changes the benchmark); a fresh
   `ubuntu-latest` runner installs the toolkit offline and runs 5 timed runs;
   the job summary shows the median and p95 and the artifact holds the full
   output, the runner details and the temporary-directory listings.

## Acceptance criteria

- `aat onboarding-benchmark [--root PATH] [--runs N]` exists; `--root`
  defaults to the toolkit holding the script, and a root that is not a
  toolkit exits 2. `--runs` defaults to 5 and accepts 1 to 50; another value
  exits 2.
- Each run reports both timings; the series reports their median and
  nearest-rank p95 over all runs, the first (`cold`) run and the later
  (`warm`) runs, stops at the first failed run, and passes only when every
  requested run passed and both p95 values are within budget.
- A toolkit tree that holds a symbolic link (to a file or a directory, inside
  or outside the tree) is refused before anything is copied, the run fails
  and its temporary directory is removed; the copy keeps links as links.
- A GitHub Actions workflow on `ubuntu-latest`, triggered by
  `workflow_dispatch` and by pull requests that change the benchmark, checks
  out the commit, installs the toolkit offline into a new directory, runs the
  benchmark 5 times offline, records the runner, Python, install time, time to
  first result and full output, lists the temporary directory before and
  after, and uploads the output as an artifact.
- It records `install_seconds` (copy start to install end) and
  `first_result_seconds` (copy start to end of `aat start`, install
  included), with budgets under 120 and under 300 seconds.
- Steps run in order `install`, `doctor`, `validate`, `inspect`, `start`,
  each with `ok`, `seconds`, an exit code and a detail line.
- `doctor` counts as a result when it prints its report, even with exit 3
  for a missing prerequisite.
- The verdict is `pass` only when every step succeeded, both timings are
  within budget and the temporary directory was removed; a missing timing is
  never within budget.
- The temporary directory is removed after a pass, a failed install and a
  step that raises; the toolkit source is not changed.
- Nothing is fetched and no Gradle build is run; the module uses only the
  standard library.
- `--format text` and `--format json` both work; exit 0 for `pass`, 1 for
  `fail`.

## What was implemented

- `scripts/onboarding_benchmark.py`: the benchmark (`run_benchmark`,
  `install_toolkit`, `write_sample_project`, `evaluate_thresholds`,
  `render_text`), with `INSTALL_BUDGET_SECONDS = 120.0` and
  `FIRST_RESULT_BUDGET_SECONDS = 300.0`; the series (`run_series`,
  `series_statistics`, `summarize`, `percentile`, `render_series_text`,
  `DEFAULT_RUNS = 5`); and the symbolic-link refusal (`find_symlinks`,
  `SymlinkError`, `copytree(..., symlinks=True)`). It installs with
  `maintenance.install` and runs the copied `scripts/aat.py` as isolated
  child Python processes.
- `scripts/aat.py`: the `onboarding-benchmark` subcommand with `--runs`,
  usage text and help line.
- `.github/workflows/onboarding-benchmark.yml`: the clean-runner job.
- `scripts/boundaries.py`: `onboarding_benchmark` added to its module
  classification.
- `scripts/security_audit.py`: the module's declared writes and processes
  for the permission manifest.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`:
  regenerated.
- `scripts/test_onboarding_benchmark.py`: new tests, including symbolic
  links to an outside file and an outside directory and the statistics; `scripts/test_aat.py`:
  the command added to the root-default and usage-line checks.
- Docs: [cli.md](../cli.md#onboarding-benchmark) (command row, `--root`
  default, write behaviour and section), [roadmap.md](../roadmap.md),
  [status.md](../status.md), [development.md](../development.md),
  [ci.md](../ci.md) (suite list and the onboarding benchmark workflow),
  `.claude/CLAUDE.md`, `.github/workflows/ci.yml` (test
  module added to the suite list) and
  [verification/onboarding-benchmark.md](../verification/onboarding-benchmark.md).
- CLI change: one new subcommand with `--root` and `--runs`. No API or JSON
  schema under `schemas/` was added or changed.

## Out of scope and known limits

- The run recorded on the verification page was on a Linux development
  machine, not a clean machine. Clean-machine evidence comes from the
  clean-runner job `.github/workflows/onboarding-benchmark.yml` on a fresh
  `ubuntu-latest` runner; one run of it (workflow run
  [51667704159](https://github.com/synchz/agent-toolkit-for-android/actions/runs/51667704159)) is recorded on the verification page.
- No real Claude Code plugin install or session takes part, also not in CI:
  the runner has no Claude Code CLI, installing it needs the network and a
  session needs a signed-in account. The install measured is an export of the
  committed files and `maintenance.install` of the skills and agents, not
  `claude plugin install`. `doctor` reports `claude` as missing where the CLI
  is absent.
- "Cold" is the first run in the process; operating system caches are not
  dropped, so it is not a cold-boot measurement.
- One runner type (`ubuntu-latest`); macOS and Windows are not covered.
- The sample project is a skeleton, inspected statically; no Gradle, JDK,
  Android SDK or device is used.

## Tests and evidence

Run on commit `6bba7d7` (the review fixes: symbolic-link refusal, `--runs`
with median and p95, and the clean-runner workflow), Linux development
machine, Python 3.13.5:

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest scripts.test_onboarding_benchmark scripts.test_aat scripts.test_security_audit scripts.test_installation_docs scripts.test_reference_docs scripts.test_boundaries` | 0 | 288 tests, OK (1 skipped), on the staged tree of `6f1f7e6` and `3867642` |
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | 2804 tests, OK (1 skipped), 1249.6 s |
| `python3 scripts/validate_toolkit.py` | 0 | 0 error(s), 0 warning(s), file set git |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `ok` true, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (Ruff 0.17.6) | 0 | All checks passed |
| `python3 scripts/aat.py onboarding-benchmark --root . --format json` | 0 | Verdict pass, 5 of 5 runs; install median 0.062 s, p95 0.070 s; first result median 1.535 s, p95 1.571 s; temporary directories removed |

That benchmark run was on the development machine, not a clean one; it is
not the clean-runner evidence. The steps of
`.github/workflows/onboarding-benchmark.yml` were also run locally with a
small script that executes each `run:` block of the workflow in order,
against a clone at `3867642` with the workflow of `6bba7d7`: every step
exited 0, the network check failed to connect as intended, and the temporary
directory was empty before and after. That local run is not a GitHub Actions
run. `actionlint` was not available and was not run.

Clean-runner run: GitHub Actions workflow run
[51667704159](https://github.com/synchz/agent-toolkit-for-android/actions/runs/51667704159), conclusion success, on the pull request merge commit
`96667ba` (`ffedddb` merged with `beta` at `300358a`). Runner: Linux X64,
image ubuntu26 20261214.36.1, Ubuntu 26.04.1 LTS, 4 CPUs (AMD EPYC 9V45
96-Core Processor), MemTotal 16366600 kB; Python 3.13.18. The offline
`git archive` install step took 0.048 wall seconds for 444 files and 0
symbolic links. The text run (`benchmark.txt`, exit 0) passed 5 of 5 runs:
cold run 1 install 0.066 s and first result 1.235 s; warm runs 2-5 install
median 0.063 s, p95 0.064 s, first result median 1.210 s, p95 1.224 s; all
runs install median 0.063 s, p95 0.066 s, first result median 1.218 s, p95
1.235 s. The JSON run (exit 0) is a separate invocation and its figures,
used in the job summary, differ slightly. The network check reported
`[Errno 101] Network is unreachable`, and the temporary directory had 0
entries before and after. `doctor` exited 3 in every run because `claude` is
missing on the runner; no Claude Code plugin install or session took part.
Full record: [verification/onboarding-benchmark.md](../verification/onboarding-benchmark.md#clean-runner-run).

Earlier, on the merge commit `0be7f31` (this branch merged with `beta` at
`300358a`), the full suite passed with 2790 tests (1 skipped). That merge
brought in `aat init` (DX-02) from `beta`; conflicts were only list
additions on both sides (the suite lists in `.claude/CLAUDE.md`,
`.github/workflows/ci.yml`, [ci.md](../ci.md) and
[development.md](../development.md), the module classification in
`scripts/boundaries.py` and the write-behaviour sentences in
[cli.md](../cli.md)), and the two catalog files were regenerated.

CI run: see the pull request checks.

## Follow-ups

- A run with a real Claude Code plugin install and session, which needs a
  machine with the Claude Code CLI and a signed-in account.
