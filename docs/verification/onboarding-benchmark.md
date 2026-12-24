# Onboarding benchmark

Record for DX-08: the timed clean install and first useful result of
`aat onboarding-benchmark`, run on this repository on a development machine,
and the clean-runner job that runs it on a fresh GitHub-hosted runner.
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
under 300 seconds. Nothing is fetched and no build is run. A toolkit tree that
holds a symbolic link is refused before anything is copied.

`--runs N` (default 5) repeats the run, each in its own temporary directory,
and reports the median and nearest-rank p95 of both timings over all runs,
over the first run (`cold`) and over the later runs (`warm`). Cold means
first in the process only: operating system caches are not dropped, and the
checkout was just written, so its files may already be cached.

## Clean-runner job

`.github/workflows/onboarding-benchmark.yml` runs on a fresh `ubuntu-latest`
GitHub-hosted runner, on demand (`workflow_dispatch`) and on pull requests to
`beta`, `develop` and `main` that change `scripts/onboarding_benchmark.py`,
`scripts/test_onboarding_benchmark.py`, `scripts/maintenance.py` or the
workflow. It:

1. checks out the commit into a new workspace, without keeping the token;
2. sets up Python 3.13 and records the runner: date, commit, runner image,
   kernel, `/etc/os-release`, CPU count and model, memory, disk and the
   Python version (`environment.txt`);
3. installs the toolkit offline into a new directory: `git archive` of the
   committed files, as a clean clone has them, timed with its file and
   symbolic-link counts (`install.txt`);
4. lists the benchmark's temporary directory (`tmp-before.txt`), checks that
   a network connection fails in a network namespace set up the same way
   as the one the benchmark runs in (`network-check.txt`), runs
   `aat onboarding-benchmark --root <fresh copy> --runs 5` from the fresh
   copy in text (`benchmark.txt`) and JSON (`benchmark.json`), and lists the
   temporary directory again (`tmp-after.txt`); the job fails if it is not
   empty or if either run exits nonzero;
5. writes the median and p95 table to the job summary (`summary.md`) and
   uploads every file above as the artifact `onboarding-benchmark-<commit>`.

The install and the benchmark run with `sudo unshare --net` and then
`setpriv` back to the runner user, with a cleared environment, so they have
no network access. The clean-runner evidence (runner specification, Python
version, install time, time to first result with median and p95, full output
and the temporary-directory listings) is recorded in the pull request checks
and the artifact of that workflow run. No result of this job is written on
this page yet.

What the job does not cover: it does not install or start Claude Code. The
Claude Code CLI is not on the runner, installing it needs the network, and a
session needs a signed-in account, which CI does not have; so no
`claude plugin marketplace add`, `claude plugin install` or skill invocation
takes part, and `doctor` is expected to report its `claude` check as missing.
The install measured is the export of the committed files plus
`maintenance.install` inside the benchmark, not the Claude Code plugin install
of [installation.md](../installation.md). Setting up the runner itself
(checkout and Python) is outside the timings.

## Development-machine run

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

- The development-machine run above was not on a clean machine: the Python
  interpreter, the operating system file cache and the repository checkout
  were already present, so its install time does not include cloning or
  downloading anything. It was one run of each format, before `--runs`
  existed. Clean-machine evidence comes from the clean-runner job above and
  is recorded in the pull request checks.
- No real Claude Code plugin install or session runs anywhere in this
  benchmark, including CI: the Claude Code CLI is not installed there and no
  signed-in account is available. `doctor` counts as a result because it
  printed its report, even with `claude` missing.
- The sample project is a skeleton. It is inspected statically and not
  built; no Gradle, JDK, Android SDK or device is used.
- The clean runner is one GitHub-hosted `ubuntu-latest` machine per workflow
  run; no other operating system or machine type is covered.
