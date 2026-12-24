# Onboarding benchmark

Record for DX-08: the timed clean install and first useful result of
`aat onboarding-benchmark`, run on this repository.
Evidence words: Observed means a command was run and its result was seen.
Not run means nothing was done.

## What the benchmark does

`scripts/onboarding_benchmark.py` works in a new temporary directory and
removes it afterwards:

1. `install`: copies the toolkit tree without `.git`, caches or run state,
   writes a minimal sample Android project skeleton (a Gradle settings file,
   root and `app` build scripts, a version catalog, a wrapper properties file,
   a manifest and one Kotlin activity) and installs the toolkit's skills and
   agents into it with `maintenance.install`.
2. `doctor`, `validate`, `inspect` and `start`: the copied `scripts/aat.py`,
   each run as a child Python process in isolated mode, against the sample
   project (`doctor`, `inspect`, `start`) or the copied toolkit (`validate`).

`install_seconds` runs from the start of the copy to the end of the install.
`first_result_seconds` runs from the start of the copy to the end of `start`,
so it includes the install. Both are wall-clock times from
`time.perf_counter`, rounded to milliseconds. The budgets are under 120 and
under 300 seconds. Nothing is fetched and no build is run.

## What was run

Observed on 24 December 2026, Linux x86_64, Python 3.13.5, on the uncommitted
working tree of branch `feat/dx08-onboarding-benchmark` based on `9658d05`,
with this change applied. The only difference between the measured tree and
the committed one is the measured numbers written into this page after the
run.

| Command | Exit | Result |
|---|---|---|
| `python3 scripts/aat.py onboarding-benchmark --root . --format text` | 0 | Verdict pass: `install_seconds` 0.049, `first_result_seconds` 1.389 |
| `python3 scripts/aat.py onboarding-benchmark --root . --format json` | 0 | Verdict pass: `install_seconds` 0.062, `first_result_seconds` 1.453 |

## Measured output

The text run printed:

```
onboarding benchmark passed: install 0.049 s (budget 120 s), first result 1.389 s (budget 300 s)
PASS install 0.049 s: 434 file(s) copied, 67 skill and agent file(s) installed, version 0.2.0-rc.1
PASS doctor 0.083 s: exit 3, 7 check(s), required prerequisite(s) not met: claude
PASS validate 0.948 s: exit 0, 0 error(s), 0 warning(s), file set tree
PASS inspect 0.131 s: exit 0, gradle root detected, 2 module(s)
PASS start 0.178 s: exit 0, gradle project found, 2 next step(s): android-inspect-project
python 3.13.5 on linux; temporary directory removed; nothing was fetched and no build was run
```

The JSON run, step by step:

| Step | Result | Seconds | Detail |
|---|---|---|---|
| `install` | pass | 0.062 | 434 file(s) copied, 67 skill and agent file(s) installed, version 0.2.0-rc.1 |
| `doctor` | pass | 0.082 | exit 3, 7 check(s), required prerequisite(s) not met: claude |
| `validate` | pass | 1.026 | exit 0, 0 error(s), 0 warning(s), file set tree |
| `inspect` | pass | 0.109 | exit 0, gradle root detected, 2 module(s) |
| `start` | pass | 0.174 | exit 0, gradle project found, 2 next step(s): android-inspect-project |

JSON totals: `install_seconds` 0.062 (budget 120.0, within budget true),
`first_result_seconds` 1.453 (budget 300.0, within budget true), `verdict` `pass`,
`cleanedUp` true. After both runs no `aat-onboarding-` directory was left in
the temporary directory.

## Earlier failing run

An earlier run on the same day, before this page existed, failed as it
should: `docs/cli.md` already linked this page, the copied validator reported
one broken link, `validate` exited 1, `inspect` and `start` were not run and
`first_result_seconds` was not measured. The temporary directory was removed.

## Limits

- This machine is a development machine, not a clean external
  machine. The Python interpreter, the operating system file cache and the
  repository checkout were already present, so the install time does not
  include cloning or downloading anything.
- `doctor` reported its required `claude` check as missing. The benchmark
  counts `doctor` as a result because it printed its report; no plugin
  session, plugin install or skill invocation took part.
- The sample project is a skeleton. It was inspected statically and was not
  built; no Gradle, JDK, Android SDK or device was used.
- One run of each format; no repeated runs, percentiles or other machines.
