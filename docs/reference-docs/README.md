# Reference documents

Reference documents are coordinator procedures for the main Claude Code
session. Each one describes how to combine skills, `aat` commands and harness
modules that already exist in this toolkit for one recurring job. They add no
engine of their own: every rule they state is enforced, where it is enforced
at all, by the module they link to.

| ID | Document | Job |
|---|---|---|
| REF-001 | [mobile-compactor.md](mobile-compactor.md) | Summarize a long mobile session while keeping its decisions, constraints and last verified checkpoint |
| REF-002 | [mobile-pattern-extractor.md](mobile-pattern-extractor.md) | Extract a reusable development pattern from accepted work, with evidence |
| REF-003 | [mobile-verifier.md](mobile-verifier.md) | Map acceptance criteria to build outputs, tests and screenshots, and flag stale evidence and unmet prerequisites |

## Why they live here

- They are not agents. An agent under `.claude/agents/` is a separate context
  that Claude Code can delegate to and that the plugin manifest must list.
  A reference document is read by the main session, which keeps the decision,
  every file change and every check. So none of them is listed in
  `.claude-plugin/plugin.json`, and none of them has frontmatter.
- They are not skills. A skill is a procedure Claude Code loads by itself
  from `.claude/skills/<name>/SKILL.md`, and everything it needs must sit in
  its own directory. These documents link to many harness modules and pages
  across the repository, which a skill must not do.
- They cannot live under `.claude/`. The boundary audit of the validator
  publishes only `.claude/skills/`, `.claude/agents/` and `.claude/CLAUDE.md`
  (see [repository-boundaries.md](../repository-boundaries.md)); any other
  path under `.claude/` is refused as private.
- `docs/` is public, its relative links are checked by the validator, and the
  plugin root is the repository root, so a plugin install carries these files.

## How they are found

The capability inventory lists each one with `kind` `reference_doc` and its
`asset_path` in this directory. `aat show REF-001` (or the canonical name,
`aat show mobile-compactor`) and `aat find --select mobile-compactor` print the
document text; see [cli.md](../cli.md#discovery). A reference document has no
plugin invocation: ask the main session to follow it, for example "follow the
mobile-verifier reference document for this story".

A manual copy of skills and agents into a consumer project does not include
these documents. They name `aat` commands and modules of this toolkit, so they
are useful only where the toolkit is installed as a plugin or checked out.

## Evidence

The three documents are structurally checked: they exist, they hold their
required sections, and every relative link in them resolves
(`scripts/test_reference_docs.py`, and the validator's link rules). None of
them has been followed in a recorded Claude Code session, and none has been
used on an Android project. See [status.md](../status.md).
