# ORCH-01: Contract-driven specialist orchestration architecture and baseline

Feature record for issue
[#130](https://github.com/synchz/agent-toolkit-for-android/issues/130), the
first of six issues of the `v0.3.0` milestone. Evidence level: documentation
only, with static checks. Nothing here was exercised in a live Claude Code
session or verified on an Android project; see [status.md](../status.md).

## Requirement

- Issue [#130](https://github.com/synchz/agent-toolkit-for-android/issues/130),
  "[ORCH-01] Lock contract-driven specialist orchestration architecture and
  baseline", milestone `v0.3.0`, target `beta`.
- Record the architecture decision, implementation boundaries and baseline
  evidence before any runtime behaviour changes, in
  [ADR 002](../decisions/002-contract-driven-specialist-orchestration.md).
- Decisions DEC-01 to DEC-13; requirements D02, D08 and O01 to O12; epics
  E01, E04, E06 and E23.

## Use cases

### Implement a later ORCH issue against a fixed design

- Actor: a contributor taking ORCH-02 to ORCH-06.
- Goal: know which decisions are locked, which files and rule IDs belong to
  the issue, and what it depends on.
- Flow: read ADR 002, sections Locked decisions and Implementation issues,
  and the reserved validator rule IDs.

### Review a pull request of the milestone

- Actor: a reviewer of an ORCH pull request.
- Goal: check the change against the decisions, the catalog policy, the
  execution authority split and the DEC-13 gate.
- Flow: compare the diff with ADR 002; a change that adds an agent, a
  frontmatter field, native delegation in headless sessions or a way to drop
  a mandatory security review contradicts a locked decision.

### Know what exists today

- Actor: a user or maintainer reading the architecture.
- Goal: tell planned orchestration apart from what the toolkit does now.
- Flow: [architecture.md](../architecture.md) and
  [roadmap.md](../roadmap.md) mark the work as planned for `v0.3.0`; ADR 002,
  sections Baseline and Current limitations, states the measured counts and
  the gaps verified in the code.

## Acceptance criteria

1. ADR 002 documents all 13 locked decisions, DEC-01 to DEC-13.
2. All six implementation issues, #130 to #135, are recorded with their
   branches, dependencies, decisions, target `beta` and milestone `v0.3.0`.
3. The baseline reconciles 17 agents and 47 skills with the capability
   inventory, from a script run, and reports any discrepancy with the
   expected figures.
4. The traceability of the originally named agent and skill capabilities
   through the canonical mappings and aliases is stated as measured.
5. Native interactive and headless execution authority are distinguished.
6. The canonical graph ownership policy (capability inventory, wiring
   catalog, agent Markdown) is recorded.
7. The current plugin preload and runtime specialist-routing limitations are
   documented from the code.
8. The DEC-13 security gate policy is recorded explicitly.
9. No runtime behaviour, agent frontmatter or permission setting changes: no
   file under `.claude/`, `packs/`, `scripts/`, `catalog/`, `schemas/`,
   `templates/` or `.github/` is modified.

## What was implemented

Documentation only:

- [docs/decisions/002-contract-driven-specialist-orchestration.md](../decisions/002-contract-driven-specialist-orchestration.md)
  (new): context, the 13 decisions, consumption modes and the planned skill
  routes, context limits, the handoff structure and recommendation matrix,
  the canonical catalog policy, the execution authority split, the DEC-13
  policy, the six issues and reserved rule IDs, the baseline, current
  limitations, consequences, alternatives and risks.
- This page (new) and its row in [README.md](README.md).
- [docs/architecture.md](../architecture.md): a subsection on the planned
  orchestration, marked as planned for `v0.3.0`.
- [docs/roadmap.md](../roadmap.md): a section for the `v0.3.0` milestone.
  The statement that the release candidate is feature-frozen is unchanged.
- [docs/README.md](../README.md): the decisions entry lists ADR 001 and ADR
  002.
- [CHANGELOG.md](../../CHANGELOG.md): one line under Unreleased, Added.

No script, schema, catalog file, agent, skill, command, template, workflow or
permission manifest is changed, so the permission manifest and SBOM were not
regenerated.

Baseline measured on `origin/beta` at `3c783f3`:

| Item | Measured |
|---|---|
| Agents | 17 files: 16 in `.claude/agents/`, 1 in the pack |
| Skills | 47 directories: 43 in `.claude/skills/`, 4 in the pack |
| Inventory | 218 entries: 45 agent, 170 skill, 3 reference document, all implemented |
| ID ranges | 45 IDs within AG-001 to AG-052, 170 within SK-001 to SK-186, REF-001 to REF-003 complete |
| Skills in no agent's `skills:` | 19 |

Discrepancy with the expected figures: none in the counts above. The
expectation that all 50 originally named agent capabilities and 186
originally named skill capabilities remain traceable does not hold literally:
6 of the original agent IDs (and the later AG-051) and 16 skill IDs were
removed with the Kotlin Multiplatform, Apple and backend packs and are
recorded only as `REMOVED_IDS` in `scripts/test_inventory.py`. 44 of the 50
original agent IDs and 170 of the 186 skill IDs remain and resolve to a
canonical asset. ADR 002, section Baseline, lists them.

## Out of scope and known limits

- No wiring catalog, schema, validator rule, preload, handoff section or
  runtime change; those are ORCH-02 to ORCH-04.
- No interactive orchestration change; that is ORCH-05.
- No live Claude Code session, plugin preload test (case P3), benchmark or
  Android build; those are ORCH-02 and ORCH-06.
- The baseline is a snapshot of `3c783f3`. Later changes on `beta` can change
  the counts.
- The reconciliation script is not committed; the counts it reports are also
  asserted by `scripts/test_inventory.py`.
- Independent architecture review of the exact pull request head is a review
  step, not part of this change.

## Tests and evidence

Run with Python 3.13.5 on Linux on the uncommitted working tree based on
`3c783f3`:

| Command | Exit code | Result |
|---|---|---|
| Read-only reconciliation script over `.claude/`, `packs/` and `catalog/capability-inventory.v1.json` | 0 | The counts in What was implemented |
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 0 warning(s), file set: git |
| `python3 scripts/aat.py security-audit --root . --format text` | 0 | 7 of 7 checks passed |
| `python3 scripts/check_feature_docs.py --base origin/beta --head HEAD --branch feat/orch-01-capability-integration-design` | 1 | 0 changed paths: the check compares commits and the changes are not committed |
| The same check in a temporary clone with these seven files committed on top of `3c783f3` | 0 | Feature doc changed; all 7 sections present |
| `release.check_markdown_links(".")`, the `docs-links` gate | 0 | 86 files, 894 relative links, no problem |
| `python3 -m unittest scripts.test_reference_docs scripts.test_installation_docs scripts.test_feature_docs` | 0 | Ran 185 tests, OK |

Not run: the full unit test suite, `validate_toolkit.py --format json`, Ruff,
a live Claude Code session, the CI workflow and any Android build. No commit
exists yet, so no result here is tied to a commit SHA; the checks must be
repeated on the pull request head.

## Follow-ups

- ORCH-02, [#131](https://github.com/synchz/agent-toolkit-for-android/issues/131):
  the wiring catalog, its schema, the five preloads, rules `AAT-STRUCT-126` to
  `AAT-STRUCT-133` and plugin preload case P3.
- ORCH-03, [#132](https://github.com/synchz/agent-toolkit-for-android/issues/132):
  handoff sections in all 17 agents and rules `AAT-STRUCT-134` to
  `AAT-STRUCT-136`.
- ORCH-04, [#133](https://github.com/synchz/agent-toolkit-for-android/issues/133):
  runtime specialist binding and the DEC-13 gate.
- ORCH-05, [#134](https://github.com/synchz/agent-toolkit-for-android/issues/134):
  unified interactive coordination through the `orchestrate` skill.
- ORCH-06, [#135](https://github.com/synchz/agent-toolkit-for-android/issues/135):
  live execution, benchmarks and the milestone verification record.
- Consider recording the removed capability IDs in a document or the
  inventory itself, so their traceability does not depend on a test file.
