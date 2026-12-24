# DX-08: Clean onboarding benchmark

Feature record for pull request #122, branch
`feat/dx08-onboarding-benchmark`.

## Requirement

- The DX-08 row of the [roadmap](../roadmap.md): "A recorded benchmark on a
  clean machine: install in under 2 minutes and a first useful result in
  under 5 minutes."
- The command is specified in
  [cli.md, Onboarding benchmark](../cli.md#onboarding-benchmark), and the
  recorded run is in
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

## Acceptance criteria

- `aat onboarding-benchmark [--root PATH]` exists; `--root` defaults to the
  toolkit holding the script, and a root that is not a toolkit exits 2.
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
  `FIRST_RESULT_BUDGET_SECONDS = 300.0`. It installs with
  `maintenance.install` and runs the copied `scripts/aat.py` as isolated
  child Python processes.
- `scripts/aat.py`: the `onboarding-benchmark` subcommand, usage text and
  help line.
- `scripts/boundaries.py`: `onboarding_benchmark` added to its module
  classification.
- `scripts/security_audit.py`: the module's declared writes and processes
  for the permission manifest.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`:
  regenerated.
- `scripts/test_onboarding_benchmark.py`: new tests; `scripts/test_aat.py`:
  the command added to the root-default and usage-line checks.
- Docs: [cli.md](../cli.md#onboarding-benchmark) (command row, `--root`
  default, write behaviour and section), [roadmap.md](../roadmap.md),
  [status.md](../status.md), [development.md](../development.md),
  [ci.md](../ci.md), `.claude/CLAUDE.md`, `.github/workflows/ci.yml` (test
  module added to the suite list) and
  [verification/onboarding-benchmark.md](../verification/onboarding-benchmark.md).
- CLI change: one new subcommand. No API or JSON schema under `schemas/` was
  added or changed.

## Out of scope and known limits

- The recorded run was on a Linux development machine, not a clean external
  machine; the interpreter and checkout were already present, so nothing was
  cloned or downloaded. A run on a clean external machine is still planned
  (DX-08 row of the roadmap).
- No Claude Code plugin session takes part. In the recorded run `doctor`
  reported its required `claude` check as missing; the result depends on the
  machine.
- The sample project is a skeleton, inspected statically; no Gradle, JDK,
  Android SDK or device is used.
- One run per format was recorded; no repeated runs, percentiles or other
  machines.

## Tests and evidence

Run on the merge commit `0be7f31` (this branch merged with `beta` at
`300358a`), Linux, Python 3.13.5:

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest discover -s scripts -p "test_*.py"` | 0 | 2790 tests, OK (1 skipped), 1211.5 s |
| `python3 scripts/validate_toolkit.py` | 0 | 0 error(s), 0 warning(s), file set git |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `ok` true, 0 errors, 0 warnings |
| `python3 scripts/aat.py security-audit --root .` | 0 | 7 of 7 checks passed |
| `ruff check --no-cache .` (Ruff 0.17.6) | 0 | All checks passed |
| `python3 scripts/aat.py onboarding-benchmark --root . --format text` | 0 | Verdict pass: `install_seconds` 0.054, `first_result_seconds` 1.466; temporary directory removed |

That merge brought in `aat init` (DX-02) from `beta`. Conflicts were only
list additions on both sides: the suite lists in `.claude/CLAUDE.md`,
`.github/workflows/ci.yml`, [ci.md](../ci.md) and
[development.md](../development.md) now name both `scripts.test_init` and
`scripts.test_onboarding_benchmark`; `scripts/boundaries.py` classifies both
`init_project` and `onboarding_benchmark`; [cli.md](../cli.md) keeps both
write-behaviour sentences; the two catalog files were regenerated.

In that benchmark run `doctor` exited 0 with no required prerequisite
missing, unlike the run recorded in
[verification/onboarding-benchmark.md](../verification/onboarding-benchmark.md),
where `claude` was missing. The checks were repeated after this page was
added; see the pull request for their results on the final head.

CI run: see the pull request checks.

## Follow-ups

- Run and record the benchmark on a clean external machine, as the DX-08 row
  requires.
- Record repeated runs or more than one machine if timing variance matters.
