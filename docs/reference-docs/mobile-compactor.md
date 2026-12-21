# mobile-compactor

Reference document REF-001 of the capability inventory. Summarize a long
mobile development session into a handoff that a later session can resume
from, while keeping the decisions, constraints and evidence that still matter.

This is a procedure for the main Claude Code session. It writes no new
memory store and runs no compaction engine. The summary format is the one of
the [mobile-memory](../../.claude/skills/mobile-memory/SKILL.md) skill; this
document says which harness records to read so the summary is built from
recorded facts instead of recollection.

## Purpose

A compaction summary replaces a long conversation. It must let the next
session answer four questions without rereading the transcript:

1. What was decided, and what is still open?
2. Which constraints are still in force?
3. What was last verified, at which revision, with which evidence?
4. What is the next operation that is safe to run?

## When to use

- The conversation is long and context is about to be compacted.
- A session ends with work in progress.
- An orchestrated run stops in `waiting_for_input`, `waiting_approval`,
  `paused`, `halted` or `replan_required`, and a person will continue later.

## Inputs

Read only what exists; never infer a missing record.

| Source | What it gives | Module or page |
|---|---|---|
| Project `CLAUDE.md`, `docs/decisions/`, the latest handoff note | Conventions, decisions with their record numbers | [mobile-memory](../../.claude/skills/mobile-memory/SKILL.md) |
| `aat inspect --root <project>` | Modules, AGP, Gradle, Kotlin, SDK levels from the build files | [cli.md](../cli.md#inspect) |
| `git log --oneline -n 20`, `git status --short` | The last commits and the working state | |
| `aat orchestrate-status RUN_ID --format json` | Run state, tasks, approvals, waiting reason | [orchestrator.py](../../scripts/orchestrator.py), [orchestration.md](../orchestration.md#durable-state) |
| The sealed checkpoint of the run | The last saved state; `load_recovering` refuses a tampered one | [checkpoint.py](../../scripts/checkpoint.py) |
| The clarification ledger in the checkpoint | Open blocking questions, answers with respondent and role, requirement revision and digest | [clarification.py](../../scripts/clarification.py), [clarification.md](../clarification.md) |
| `recording/run-summary.json` and the streams of the run | Verification outcomes, failures, repair attempts, timeline | [recorder.py](../../scripts/recorder.py), [recording-and-export.md](../recording-and-export.md) |
| Sealed verifier evidence (`evidence.json` of `aat work`, `--out` of `aat verify`) | Criterion, verdict, revision, exit code, executed tests | [verifier.py](../../scripts/verifier.py), [evidencecheck.py](../../scripts/evidencecheck.py) |

## Procedure

1. Check integrity before trusting a record. A recording is used only when
   `recorder.verify_recording` reports no problem (`aat export-run` runs the
   same check). A checkpoint is used only as loaded by
   `checkpoint.RunStore.load_recovering`. An evidence record is used only
   when `evidencecheck.verify_signature` reports no problem. Name any record
   that failed a check in the summary instead of using it.
2. Capture open decisions. List every open question from
   `clarification.open_questions(ledger)`, blocking first, by question id.
   List decisions already taken with their decision record number, and
   answers with the respondent and role the ledger recorded; a delegated
   answer is never reported as the owner's.
3. Keep active constraints: the current requirement revision and digest from
   the ledger, the task's `allowedPaths` and protected paths, the run mode and
   budget ceilings, branch rules from the project `CLAUDE.md`, and any stop
   condition a skill named for this work.
4. Keep the last verified checkpoint. This is the newest state for which
   sealed evidence passes `evidencecheck.acceptance_problems` at its
   revision: the commit SHA, the criteria it covered, the Gradle task, the
   exit code and the executed test count. A run checkpoint `seq` or a commit
   without such evidence is a saved state, not a verified one; say so.
5. Capture pending test evidence: every mandatory criterion that
   `clarification.missing_evidence` reports, every record whose verdict is
   not `passed`, and every record bound to an older requirement revision
   (`clarification.evidence_problems`). These are open, not done.
6. State the next safe operation. Choose one, in this order: answer an open
   blocking question (a person, through `aat` tooling); rerun verification
   for stale or missing evidence; resume the run with
   `aat orchestrate-resume RUN_ID`; continue the next task. Never name a
   destructive operation (reset, force push, baseline overwrite) as next.
7. Remove what the next session does not need: conversation turns, file
   dumps, full logs, resolved dead ends and repeated transcripts. Keep the
   first error line of an open failure and its category from
   `issues-raised.jsonl`, not the whole log.
8. Remove secrets. Pass the summary text through
   `redaction.scan_for_secrets` (the same detectors the checkpoint and the
   recorder use); if anything is found, replace it with
   `redaction.redact_secrets` and check again. If the summary will leave the
   machine, use `aat export-run` and its `PublicRedactor` pass instead of
   writing a second redactor ([redaction.py](../../scripts/redaction.py)).
9. Write the summary where the mobile-memory skill says handoff notes live,
   only when the user allows file changes.

## Output

```markdown
# Handoff <date> <topic>

## Build facts (from aat inspect)
## Decisions taken (record numbers)
## Open decisions (question ids, blocking first)
## Active constraints (requirement revision and digest, allowed paths, budgets)
## Last verified checkpoint (SHA, criteria, task, exit code, executed tests)
## Pending test evidence (criterion, reason: missing, failed or stale)
## Known failures (category, first error line)
## Next safe operation
## Records that failed an integrity check
```

Every line states where it came from: a command with its exit code, a record
id or digest, or a file path relative to the project.

## Stop conditions

- A recording, checkpoint or evidence record fails its integrity check:
  report it, do not summarize from it.
- The secret scan still finds something after redaction: do not write the
  summary.
- The summary would need a fact that no record holds: write "not recorded",
  never a guess.

## Relies on

- [mobile-memory skill](../../.claude/skills/mobile-memory/SKILL.md):
  where notes live and the compaction summary format.
- [checkpoint.py](../../scripts/checkpoint.py): sealed checkpoints,
  `load_recovering`, `waiting_for_input`, `audit_clean`.
- [recorder.py](../../scripts/recorder.py) and
  [recording-and-export.md](../recording-and-export.md): the run recording
  and `verify_recording`.
- [clarification.py](../../scripts/clarification.py) and
  [clarification.md](../clarification.md): open questions, revision binding,
  missing and stale evidence.
- [evidencecheck.py](../../scripts/evidencecheck.py) and
  [verifier.md](../verifier.md): evidence seals and acceptance rules.
- [redaction.py](../../scripts/redaction.py) and
  [exporter.py](../../scripts/exporter.py): secret removal and public export.

## Evidence level

Structurally valid only. This document has not been followed in a recorded
Claude Code session and has not been used on an Android project.
