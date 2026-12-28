---
name: documentation-and-adrs
description: Write architecture decision records and developer documentation for an Android project that are backed by sources, with an ADR format (context, constraints, options, choice, consequences, verification, rollback), claims traced to code, build files or official Android and Kotlin documentation, and implementation choices checked against primary sources before coding. Use when recording a technical decision, writing a README, module guide or migration note, or when a claim about an API, version or behavior must be confirmed rather than recalled.
argument-hint: "<decision-or-doc>"
allowed-tools: Read Glob Grep
---

# Documentation and decision records

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Write decision records and developer documentation where every claim has a
source. This skill does not make the decision itself (see
`planning-and-task-breakdown`) and does not document end users' help pages.

Covers: documentation-and-adrs, grounded-writing, source-driven-development.

## Decision record format

Store records as `docs/decisions/NNN-<slug>.md`, numbered in order, never
renumbered. When the project already keeps decision records in another
directory (for example `docs/architecture/` or `docs/adr/`), add new records
there and follow its numbering instead. Sections:

1. Title line `# NNN: <decision as a statement>`, then `Date:` and
   `Status:` (Proposed, Accepted, Superseded by NNN, Deprecated).
2. Context: the problem and forces, with facts from the project.
3. Constraints: versions, API levels, team, deadlines, policies.
4. Options: at least two, each with benefits and costs.
5. Choice: the option taken and the reason.
6. Consequences: what becomes easier and harder.
7. Verification: the commands or checks that show the decision holds.
8. Rollback: how to undo it and what it costs.
9. Owner and Revisit: who owns it and when or on what trigger to revisit.

An accepted record is not edited in substance; supersede it with a new one.

## Procedure

1. Collect sources before writing: project files (`build.gradle.kts`,
   `gradle/libs.versions.toml`, `AndroidManifest.xml`, source files with
   line numbers), `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` output, and primary documentation
   (developer.android.com, kotlinlang.org, AndroidX release notes, library
   changelogs).
2. Source-driven check: for each API, version, default or behavior the
   document or the implementation relies on, find the primary source and
   note it. If a source is missing or older than the version in use, say so
   and mark the claim as unverified.
3. Write grounded text: each factual sentence cites its source as a file
   path with line or a named official page and the version it describes.
   Keep opinion and recommendation visibly separate from fact.
4. Use plain, imperative, short sentences; one topic per section; code
   blocks for commands and file excerpts; placeholders such as `<module>`
   instead of real secrets or personal data.
5. Keep documents next to what they describe: module notes in the module,
   decisions in `docs/decisions/` (or the project's existing decision record
   directory), and link them from the README by name.
6. Update the document in the same change as the code it describes; remove
   statements the change made false.
7. Re-read every claim against its source before finishing.

## Checklist

- [ ] Each factual claim has a source and version.
- [ ] Unverified claims are labelled as such.
- [ ] Decision record has all sections and at least two options.
- [ ] Verification and rollback are concrete commands or steps.
- [ ] No secrets, personal data, absolute paths or machine names.
- [ ] Recommendations are separate from facts.
- [ ] Commands in the text were run or are marked as not run.

## Verification

Record the exit code of each command a document claims works:

- Run each documented Gradle command, for example
  `./gradlew :<module>:testDebugUnitTest`, and record the result next to the
  claim or mark it not run.
- `python3 -I -B <toolkit>/scripts/aat.py refine --root . --story <story.md>` checks a story that references the
  decision.
- `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` confirms build facts quoted in the document.

Writing a document is structural work; it is not evidence that the
described behavior runs in Claude or on Android.

## Stop conditions

- Stop and ask when sources disagree; present both with versions.
- Never state a version, default or API behavior from memory alone.
- Never mark a decision Accepted without the owner's agreement.
- Never delete a superseded record.

## Report

1. Document or record written and its path.
2. Sources used, with versions.
3. Claims left unverified.
4. Commands run with exit codes, and what was not run.
