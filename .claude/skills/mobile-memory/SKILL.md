---
name: mobile-memory
description: Carry Android project context between development sessions in project files, CLAUDE.md notes and decision records, save and restore checkpoints as git commits, write compaction summaries that keep Android facts (modules, AGP, Kotlin, SDK levels, libraries, decisions, open tasks), and record recurring patterns as candidate rules with a confidence score and evidence count before promoting them to a skill. Use when ending or resuming a session, before a risky change, when context grows long, or when the same fix or convention keeps recurring.
argument-hint: "<session-or-pattern>"
allowed-tools: Read Glob Grep
---

# Mobile project memory

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Keep what a later session needs in files the project owns, not in a
conversation. This skill writes notes, checkpoints and candidate rules; it
never stores secrets and does not replace decision records (see
`documentation-and-adrs`).

Covers: mobile-memory, continuous-learning, continuous-learning-v2,
mobile-checkpoint, mobile-compaction, mobile-instinct-v1, mobile-instinct-v2.

## Where memory lives

| Kind | File | Content |
|---|---|---|
| Project facts and conventions | `CLAUDE.md` or `.claude/CLAUDE.md` in the project | Build commands, module map, conventions, do and do not |
| Decisions | `docs/decisions/NNN-<slug>.md`, or the project's existing decision record directory | One record per decision |
| Session handoff | `docs/notes/<date>-<topic>.md` or the pull request text | Compaction summary |
| Candidate rules | `docs/notes/candidate-rules.md` | Pattern, confidence, evidence |
| Checkpoints | git commits on a feature branch | Working states |

## Procedure

1. Resume: read the project `CLAUDE.md`, the latest handoff note, open
   decision records and `git log --oneline -n 20`; run
   `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` to refresh build facts rather than trusting old
   notes.
2. Checkpoint: before a risky step (migration, large refactor, dependency
   bump), when the build is green, stage named files and commit with an
   imperative subject when the user allows commits. Note the SHA. To restore,
   create a new commit that reverts, or start a branch from the SHA; never
   reset or rewrite pushed history.
3. Compaction summary: when context grows long or a session ends, write a
   summary that keeps:
   - modules and their roles, AGP, Gradle, Kotlin, Compose BOM, `minSdk`,
     `targetSdk` and `compileSdk` from the build files;
   - decisions taken and their record numbers;
   - current task, acceptance criteria, done and open items;
   - the last commands run with exit codes and the last good SHA;
   - known failures and their first error line.
   Drop conversation history, file dumps and resolved dead ends.
4. Observe patterns: when the same fix, review comment or convention appears
   again, add or update a candidate rule with: rule text, scope (module or
   layer), evidence entries (date, file or commit, outcome), evidence count,
   counter-examples and a confidence score from 0 to 1.
5. Score: raise confidence with each independent confirming case, lower it
   for each counter-example; infer across sessions only from recorded
   evidence, not recollection.
6. Promote: when a rule has at least three independent confirmations, no
   unresolved counter-example and a confidence of 0.8 or more, propose it as
   a `CLAUDE.md` convention or a new skill to the user. Do not promote on
   your own.
7. Prune: remove notes that the code or a newer record contradicts.

## Checklist

- [ ] Notes live in project files, not only in the conversation.
- [ ] The summary lists versions and modules from build files.
- [ ] Each checkpoint is a commit with a recorded SHA.
- [ ] Candidate rules list evidence count, counter-examples and confidence.
- [ ] Nothing was promoted without the user's approval.
- [ ] No secrets, tokens, keystores, personal data or absolute paths.

## Verification

Record the exit code of each command:

- `git status --short` and `git log --oneline -n 5` show the checkpoint.
- `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` confirms the build facts in the summary.
- `./gradlew :<module>:testDebugUnitTest` shows the checkpoint state is
  green before relying on it.

Notes are structural evidence only; they do not show behavior.

## Stop conditions

- Never write secrets, signing passwords, `<api-key>` values or tokens into
  any note or commit.
- Never reset, amend, rebase or force-push to restore a checkpoint.
- Stop and ask before editing a shared `CLAUDE.md` section the team owns.

## Report

1. Files read on resume.
2. Checkpoints created with SHAs.
3. Compaction summary location.
4. Candidate rules added or updated, with confidence and evidence count.
5. Proposals for promotion awaiting approval.
