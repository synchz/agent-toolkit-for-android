# mobile-pattern-extractor

Reference document REF-002 of the capability inventory. Extract a reusable
development pattern from accepted Android work, and record it only when the
evidence supports it.

This is a procedure for the main Claude Code session. It adds no pattern
store. Candidate rules are kept, scored and promoted exactly as the
[mobile-memory](../../.claude/skills/mobile-memory/SKILL.md) skill says
(`docs/notes/candidate-rules.md` in the project, promotion only with the
user's approval). This document says what counts as an accepted example and
what a candidate rule must state.

## Purpose

Turn edits that keep recurring in accepted work into one candidate rule that
names its trigger, its transformation, a counterexample and its scope, so a
later session can apply it, or decline to, on evidence.

## When to use

- The same fix, review comment or convention has appeared in more than one
  accepted change.
- A session is being compacted (see [mobile-compactor.md](mobile-compactor.md))
  and the same edit was made several times in it.
- Before proposing a new `CLAUDE.md` convention or a new skill.

## Inputs: accepted examples only

An example counts only when it was accepted by a check outside the session
that made it:

| Example | Accepted when | Module or page |
|---|---|---|
| A task of an orchestrated run | The run record lists it as accepted, its patch artifact is named by digest in `artifact_refs`, and the verification run in `verification-runs.jsonl` passed | [orchestrator.py](../../scripts/orchestrator.py), [recorder.py](../../scripts/recorder.py), [recording-and-export.md](../recording-and-export.md) |
| A reviewed change | `aat review` bound the patch and its evidence to one digest and the approval names that digest | [review.md](../review.md) |
| A worker task | `aat work` verified it and `aat gate` accepted every criterion | [device-runner.md](../device-runner.md), [verifier.md](../verifier.md#gate) |
| A merged commit | It is on the project's main line and its checks passed at that SHA | |

Rejected, failed, stale or unreviewed attempts are not examples. They may
still be counterexamples (see below). Evidence bound to an older requirement
revision does not count (`clarification.evidence_problems`, see
[clarification.md](../clarification.md#revision-binding)).

## Procedure

1. Collect accepted examples. For orchestrated runs, read the recording only
   after `recorder.verify_recording` reports no problem, and take the patch
   artifacts the accepted tasks name. For commits, use `git show <sha>`.
2. Find repeated edits. Compare the diffs hunk by hunk and group hunks that
   make the same change to the same kind of code: the same API replaced, the
   same annotation added, the same test shape introduced, the same review
   finding fixed. Identical text is not required; the same transformation is.
   A group needs at least two accepted examples from different tasks or
   commits before it is a candidate.
3. Describe the candidate rule with all of these:
   - Trigger: the code shape or situation that calls for the rule, specific
     enough to search for (for example "a `ViewModel` exposing a
     `MutableStateFlow` publicly").
   - Transformation: the edit, as a before and after for one example, in
     placeholders such as `<feature>` rather than project names.
   - Counterexample: a case that matches the trigger where the rule must not
     be applied, or an accepted change that did the opposite. If none was
     found, write "none found in N examples"; never invent one.
   - Scope: the modules, layers, source sets or build variants where it
     holds, and those it was not observed in.
4. Attach evidence: one entry per example with the run id and task id, or the
   commit SHA, the evidence digest (`evidenceSha256`) or review digest, and
   the outcome. Count only independent examples; two tasks of one patch are
   one example.
5. Score it as the mobile-memory skill says: raise confidence for each
   independent confirming example, lower it for each counterexample. Record
   the evidence count and the confidence from 0 to 1.
6. Record it as a candidate in the project's candidate rules file, only when
   the user allows file changes. A rule without at least two evidence
   entries is not recorded.
7. Propose promotion only when the mobile-memory thresholds hold (at least
   three independent confirmations, no unresolved counterexample, confidence
   of 0.8 or more). Promotion is the user's decision.

## Pattern record

```markdown
### <short rule name>

- Trigger: <code shape or situation>
- Transformation: <before> -> <after>
- Counterexample: <case, or "none found in N examples">
- Scope: <modules, layers, source sets>; not observed in <...>
- Evidence (<count>):
  - <run id>/<task id> or <commit sha>, digest <sha256>, <outcome>
- Confidence: <0 to 1>
- Status: candidate | proposed | promoted | retired
```

## Stop conditions

- Fewer than two accepted examples: report the observation, record nothing.
- An example's evidence fails its seal or is bound to an older requirement
  revision: drop that example and say so.
- An example's diff holds secret-like text (`redaction.scan_for_secrets`):
  do not quote it; describe the transformation in placeholders.
- Never promote a rule, edit a shared `CLAUDE.md` section or create a skill
  without the user's approval.

## Relies on

- [mobile-memory skill](../../.claude/skills/mobile-memory/SKILL.md):
  candidate rules, scoring and promotion thresholds.
- [recorder.py](../../scripts/recorder.py) and
  [recording-and-export.md](../recording-and-export.md): accepted tasks,
  artifacts and verification runs of a recorded run.
- [evidencecheck.py](../../scripts/evidencecheck.py) and
  [verifier.md](../verifier.md): which evidence is intact and accepted.
- [clarification.py](../../scripts/clarification.py): evidence bound to the
  current requirement revision.
- [redaction.py](../../scripts/redaction.py): secret scan before quoting.

## Evidence level

Structurally valid only. This document has not been followed in a recorded
Claude Code session and has not been used on an Android project.
