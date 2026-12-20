# Live orchestration smoke run

Date: 20 December 2026 (UTC).

Evidence level: **Exercised in Claude** for `aat orchestrate` with the Claude
Code runtime, on an Android-shaped fixture. **Not verified in Android**: the
fixture is not buildable, its `gradlew` is a stand-in script (see below), and
no Gradle, JDK, emulator or device was used.

## Setup

| Item | Value |
|---|---|
| Toolkit | Branch `feat/inc3-live-orchestration`, working tree on `c2b8c6a` with the uncommitted changes of this increment |
| Code fingerprints (SHA-256, first 16 hex digits) | `scripts/runtime.py` `f9c9bfcf377d0fdf`, `scripts/checkpoint.py` `f4b96d9acd1b3d50`, `scripts/orchestrator.py` `6f590818c24c9259`, `scripts/aat.py` `8bf894009008798a` (see the note on `aat.py` under Run 1) |
| Claude Code | 2.1.332, signed in; model alias `sonnet` (the runtime default) |
| Python, git | Python 3.13.5, git 2.47.3, Linux |
| Fixture | A new temporary directory outside the toolkit repository, removed after the run: a git repository with `settings.gradle.kts`, `build.gradle.kts`, `app/build.gradle.kts`, `gradle/libs.versions.toml`, `app/src/main/AndroidManifest.xml`, `Greeting.kt` and `Farewell.kt` (each an empty Kotlin `object`), `.gitignore` with `build/`. Base commit `e4dba811e086c72319a2666a9bc7d1c98df11053` |
| Fixture `gradlew` | A shell script, not Gradle. For `:app:testGreetingUnitTest` it checks with `grep -F` that `Greeting.kt` holds `fun greet(name: String): String` and `Hello, $name!`; for `:app:testFarewellUnitTest` the same for `farewell` and `Goodbye, $name!`. It writes one JUnit file with two test cases and fails when either check fails |
| Plan | `feature` workflow, two independent tasks: T1 (owns `app/src/main/java/com/example/greeting/`, check C1 `:app:testGreetingUnitTest`) and T2 (owns `.../farewell/`, check C2 `:app:testFarewellUnitTest`) |
| Run store | A directory outside the fixture, given with `--store` |

The commands below write `<project>` for the fixture and `<store>` for the run
store.

## Probe of the session flags

Before the runs, one manual `claude -p` session (model `haiku`, not through
the orchestrator) was started in a scratch git repository with the flags the
runtime builds: `--permission-mode dontAsk`, `--tools Read,Grep,Glob,Edit,Write`,
`--allowedTools Read Grep Glob "Edit(app/src/main/**)" "Write(app/src/main/**)"`,
`--disallowedTools Bash WebFetch WebSearch Agent Task NotebookEdit`,
`--restricted`, `--strict-mcp-config`, `--no-session-persistence`,
`--max-budget-usd 0.20`, `--output-format json`. It was asked to append a
line to `app/src/main/A.kt` and to `top.txt`. Exit code 0, 5 turns, reported
cost 0.0014 USD. `app/src/main/A.kt` was changed; the `Edit` of `top.txt` was
denied and listed in `permission_denials`; `top.txt` was unchanged. After
this probe `--restricted` was added to the runtime's isolation flags.

## Run 1: pause and resume from the checkpoint

```
aat orchestrate --root <project> --store <store> --runtime claude --live \
    --plan plan.json --mode standard --concurrency 1          # in the background
aat orchestrate-pause --root <project> --store <store> ORC-f9dd223a0c11
aat orchestrate-status --root <project> --store <store> --format json ORC-f9dd223a0c11
aat orchestrate-resume --root <project> --store <store> --runtime claude --live ORC-f9dd223a0c11
```

| Step | Start (UTC) | Exit | Seconds | Observed |
|---|---|---|---|---|
| `orchestrate` | 01:29:36 | 0 | 9.9 | `state paused (pause requested)`; T1 accepted, attempt 1; T2 queued; 2 calls, 0.04 USD |
| `orchestrate-pause` (sent while T1 was in flight) | 01:29:36 | 0 | 0.1 | The driver was alive, so a request was written; the printed state was still `running` |
| `orchestrate-status` | 01:29:46 | 0 | 0.1 | `paused`, T1 `accepted`, T2 `queued` |
| `orchestrate-resume` | 01:37:59 | 0 | 9.8 | `state completed`; T1 attempts 1, T2 attempts 1; 4 calls in total, 0.068631 USD, 66 661 tokens; final patch `75839c21bce81b9c07197c1311185a550d440a30f50a4623e5fe475c331a4d3f`, verified |

Events of the run (from `events.jsonl`, checkpoint sequence numbers in
brackets): `dispatched T1` [3] 01:29:36.384, `pause-requested` 01:29:41.789,
`accepted T1` [4] 01:29:46.147, `paused` [5] 01:29:46.148, `resumed`
01:37:59.331, `dispatched T2` [7] 01:37:59.343, `accepted T2` [8]
01:38:08.930, `completed` [9]. T1 was dispatched once, with lease token 1;
after the resume only T2 was dispatched, with lease token 2. The record shows
`resumedFromSeq` 5.

The first resume attempt, at 01:29:46, exited 2 with
`aat: usage error: unknown option or argument`: the driver passed `--runtime`,
which `orchestrate-resume` did not accept then. Nothing was changed by that
attempt. `orchestrate-resume` was then given a `--runtime` option that must
match the runtime the run started with (the `aat.py` fingerprint above is
after this change), and the resume above was run with it. Runs 2 and 3 ran
before that change; the change touches only the `orchestrate-resume` option
parsing.

## Run 2: parallel multi-agent run with independent verification and digest-bound approval

```
aat orchestrate --root <project> --store <store> --runtime claude --live \
    --plan plan.json --mode standard --require-approval --format json
aat orchestrate-approve --root <project> --store <store> --digest aaaa...aaaa ORC-1df147797858
aat orchestrate-approve --root <project> --store <store> --digest 75839c21...4d3f ORC-1df147797858
aat orchestrate-status --root <project> --store <store> --format json ORC-1df147797858
```

| Step | Start (UTC) | Exit | Seconds | Observed |
|---|---|---|---|---|
| `orchestrate` | 01:29:46 | 0 | 13.8 | `waiting_approval`; execution parallel, up to 2; profile cache `hit` (the fingerprint of Run 1's `miss`); 4 calls, 0.060624 USD, 66 419 tokens |
| `orchestrate-approve` with a digest of 64 `a` | 01:30:00 | 2 | 0.1 | `aat: stale approval: the digest is not the digest of the verified patch` |
| `orchestrate-approve` with the final digest | 01:30:00 | 0 | 0.1 | `state completed`, `approved by person` |
| `orchestrate-status` | 01:30:00 | 0 | 0.1 | `final.current` true, `final.approvalValid` true |

- Both implementers were dispatched 7 ms apart (01:29:46.483 and .490). T2
  was accepted at 01:29:55.590 and T1 at 01:30:00.126, so T1's patch was
  applied on top of T2's integrated commit; its diff kept the approved
  digest, so the approval stayed valid.
- Each implementer session: 1 call, 3 turns, about 20 300 tokens, 0.0153 to
  0.0156 USD, 4.6 to 5.0 seconds; each claimed `testsClaimed` 0 and listed
  only its own file.
- Independent verification ran each check again in a fresh worktree at the
  task's commit: C1 and C2 each `passed` with 2 executed tests, accepted by
  the gate; evidence digests `0c6cebd0...` (C1) and `8e526871...` (C2).
- Each reviewer session (read-only tools) answered `approve`; the approvals
  name the task digests `a0ff75f96bb85d59...` (T1) and `504517f7a899a558...`
  (T2). The reviewer roles' catalog entries (`android-reviewer`, and
  `android-developer` for the implementer) are `missing`; the run recorded
  that the roles used their built-in instructions.
- The final check ran C1 and C2 again on the integrated head; the final patch
  adds `fun greet(name: String): String = "Hello, $name!"` and
  `fun farewell(name: String): String = "Goodbye, $name!"` and nothing else.

## Run 3: single-agent baseline and comparison

```
aat orchestrate --root <project> --store <store> --runtime claude --live \
    --plan plan.json --mode standard --pattern single-agent --format json
aat baseline-compare --root <project> --store <store> \
    --baseline ORC-5f80ef3c7679 --candidate ORC-1df147797858
```

| Step | Start (UTC) | Exit | Seconds | Observed |
|---|---|---|---|---|
| `orchestrate --pattern single-agent` | 01:30:00 | 0 | 6.3 | `completed`; one task `BASELINE`, one implementer, no reviewer; C1 and C2 each passed with 2 tests |
| `baseline-compare` (text and JSON) | 01:30:06 | 0 | 0.1 | `comparable yes`, `same patch yes` |

| Metric | Single-agent baseline | Multi-agent (Run 2) |
|---|---|---|
| Completed, verification passed | yes, yes | yes, yes |
| Tasks accepted | 1 of 1 | 2 of 2 |
| Latency (orchestrator seconds) | 6.174 | 13.705 |
| Calls | 1 | 4 |
| Reported cost (USD) | 0.022215 | 0.060624 |
| Reported tokens | 22 145 | 66 419 |
| Conflicts, retries | 0, 0 | 0, 0 |
| Final patch SHA-256 | `75839c21bce81b9c...` | `75839c21bce81b9c...` |

On this two-line task the multi-agent run cost about 2.7 times the baseline
and took about 2.2 times as long, for the same patch; its extra calls are the
two reviewers. One run of each is not a measurement of either pattern; it
shows that the comparison runs on real records.

## Checks after the runs

- The fixture checkout was unchanged: HEAD `e4dba811...` (the base),
  `git status --porcelain` empty, one worktree listed.
- `record.json` of each run and the printed JSON documents contained neither
  the fixture path, the store path nor the home directory (checked with
  `grep`).
- The fixture and the run store were deleted afterwards.

## Changes after the runs

After these runs, review hardening changed `scripts/runtime.py`,
`scripts/checkpoint.py`, `scripts/orchestrator.py` and `scripts/aat.py`, so
the fingerprints in Setup describe the code that ran live, not the current
code. The changes are: an exclusive driver lock, no process signal off POSIX,
`--worktree` refused inside `--root`, bounded and redacted claims in
`record.json`, a blocked architect retried on resume, and the bypass check
limited to flags before `--`. They are covered by the unit tests in
`scripts/test_checkpoint.py`, `scripts/test_runtime.py`,
`scripts/test_orchestrator.py` and `scripts/test_aat.py`; the live runs were
not repeated.

## Not run

- No permission denial, budget halt, retry, stale answer, integration
  conflict or cancel happened in these live runs; those paths are covered by
  the stub tests in `scripts/test_orchestrator.py` only.
- No `thorough` or `enterprise` run, no `explain` or `pr-review` workflow and
  no crash (killed process) was run live.
- No real Gradle build, JVM test, emulator or device.
- No run in CI: the Claude runtime needs `--live` and refuses when `CI` is set.
