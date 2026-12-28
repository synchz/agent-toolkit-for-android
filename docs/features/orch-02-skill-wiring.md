# ORCH-02: Canonical skill wiring and context budget validation

Feature record for issue
[#131](https://github.com/synchz/agent-toolkit-for-android/issues/131), the
second of six issues of the `v0.3.0` milestone, stacked on ORCH-01. Evidence
level: structurally valid, with unit and fixture tests. Nothing here was
exercised in a live Claude Code session or verified on an Android project;
see [status.md](../status.md).

## Requirement

- Issue [#131](https://github.com/synchz/agent-toolkit-for-android/issues/131),
  "[ORCH-02] Implement complete canonical skill wiring and context budget
  validation", milestone `v0.3.0`, target `beta`, depends on ORCH-01.
- Decisions DEC-01, DEC-02 and DEC-03 of
  [ADR 002](../decisions/002-contract-driven-specialist-orchestration.md);
  requirements D02, D08, O01, A12 and A13; epics E01, E02 and E23.
- Give every one of the 47 canonical skills an explicit `preloaded`,
  `conditional` or `workflow` consumption route in one machine-readable
  catalog, record the downstream recommendations of all 17 agents, add
  exactly the five DEC-03 preloads, and validate routes, preload drift, pack
  boundaries and preload budgets with rules `AAT-STRUCT-126` to
  `AAT-STRUCT-133`.

## Use cases

### Find who consumes a skill

- Actor: a maintainer, a coordinator or an external reader such as a
  visualizer.
- Goal: know the primary consumer of a skill, its mode and the eligible
  secondary consumers.
- Flow: load `catalog/agent-wiring.v1.json` and resolve names through the
  capability inventory, or call `registry.Registry.wiring(name)`, which also
  accepts an alias, an ID or a former name and returns a notice.

### Change an agent's preloads safely

- Actor: a contributor.
- Goal: add or move a preload without the frontmatter and the catalog
  drifting apart or an agent's initial context growing unchecked.
- Flow: change the route in the catalog and the agent's `skills:` together;
  the validator reports drift (`AAT-STRUCT-129`), more than four preloads
  (`AAT-STRUCT-133`) and preloaded content above 24 KiB (`AAT-STRUCT-131`,
  warning) or 32 KiB (`AAT-STRUCT-132`).

### Keep the optional pack optional

- Actor: a contributor or reviewer.
- Goal: no core agent depends on the disabled `pack-specialist-devices`.
- Flow: the validator reports a core agent that consumes a pack skill or
  recommends a pack agent, a pack skill outside its pack, and a core skill
  whose primary route needs the pack (`AAT-STRUCT-130`).

## Acceptance criteria

1. All 47 canonical skills have a validated primary consumption route.
2. Every approved secondary route is valid.
3. Zero orphaned skills, duplicate records or unresolved references.
4. Exactly the five authorized new preload associations are added.
5. All 17 agent preload declarations are checked against the catalog.
6. All preload counts and content sizes satisfy the agreed policy: at most
   four preloads, no agent above 32 KiB, and a warning above 24 KiB.
7. Disabled packs are not required by core agents.
8. Old canonical names and compatibility aliases remain functional.
9. External visualizers can consume the catalog without a second routing
   configuration.
10. Rules `AAT-STRUCT-126` to `AAT-STRUCT-133` are registered, documented and
    tested with passing and failing fixtures for missing routes, invalid
    identifiers, duplicate ownership, preload drift, prohibited pack
    references and budget violations.
11. Real installed-plugin preload test P3 is executed on the supported Claude
    Code version, and native preload namespace behaviour is documented from
    evidence. See Out of scope and known limits: this criterion is not met in
    this change.

## What was implemented

- `catalog/agent-wiring.v1.json` (new): schema version 1, tool
  `agent-toolkit-for-android`. `skills` holds one record for each of the 47
  canonical skills with one `primary` route and its `secondary` routes;
  `agents` holds one record for each of the 17 agents with its `outputKind`
  and `recommendedDownstream`; `exceptions` is empty. Primary routes: 33
  `preloaded`, 11 `conditional` and 3 `workflow` (`project-inspection` for
  `android-inspect-project`, `main-session-checkpoint` for `mobile-memory`,
  `main-session-orchestration` for `orchestrate`). The 14 remaining routes,
  the secondary consumers and the downstream matrix are those of ADR 002.
  Where several agents already preloaded one skill, one is the primary
  consumer and the others are secondary `preloaded` routes:
  `jetpack-compose-performance` (primary `mobile-performance-reviewer`,
  also `android-reviewer` and `ui-impl`), `room` (primary `data-impl`, also
  `room-migration-planner`) and `android-accessibility` (primary
  `test-engineer`, also `ui-test-writer`). `platform`'s secondary consumers,
  "the relevant build, security and device reviewers", are
  `android-build-resolver`, `android-security-reviewer` and
  `device-form-factor-reviewer`. The catalog repeats no description, alias,
  pack or permission.
- `schemas/agent-wiring.v1.schema.json` (new): Draft 2020-12, closed at every
  level, with a route defined as one of an agent route or a workflow route.
- The five DEC-03 preloads, in frontmatter and in the sentence of each body
  that names the preloaded skills: `modularization` for `android-architect`,
  `coroutines-patterns` for `android-developer`, `ci-cd-and-automation` for
  `android-release-engineer`, `feature-vertical-slice` for `feature-planner`
  and `navigation` for `wiring-impl`. No other agent changes.
- `scripts/registry.py`: one shared reader and checker. `load_wiring`,
  `check_wiring` (problem codes `schema`, `route`, `reference` and
  `boundary`), `canonical_assets`, `preload_map`, the `Wiring` reader
  (`primary`, `routes`, `skills_of`, `preloads`, `downstream`,
  `output_kind`, `exception`) and `Registry.wiring(name)`, which resolves an
  alias, ID, former name or plugin-qualified name through the existing
  registry before reading the catalog. Canonical names come from the
  capability inventory and pack membership from its entries, so pack
  availability stays with the registry and `pack.json`.
- `scripts/validate_toolkit.py`: rules `AAT-STRUCT-126` to `AAT-STRUCT-133`
  in `check_agent_wiring`. Preload budgets are measured from each agent's
  `skills:` frontmatter as the UTF-8 byte length of the complete `SKILL.md`
  files, a pack agent's own pack skills first, and are checked even when the
  catalog is invalid. A frontmatter value that is not a cataloged skill is
  shown only as a fingerprint.
- Tests: `WiringCatalogCase` and `WiringValidatorCase` in
  `scripts/test_registry.py`, `WiringRulesCase` in
  `scripts/test_validate_toolkit.py`, `PackWiringCase` in
  `scripts/test_packs.py`, and `WiringSchemaCase` in
  `scripts/test_schemas.py`, whose small schema evaluator now supports
  `oneOf` and a `.` inside a character class. Tests that compare every
  finding of a copy of the repository leave out exactly the two known
  budget warnings (`BUDGET_WARNING_PATHS` in
  `scripts/test_validate_toolkit.py`).
- Documentation: [catalog/README.md](../../catalog/README.md),
  [validator-rules.md](../validator-rules.md),
  [schemas.md](../schemas.md#agent-wiring-catalog),
  [compatibility.md](../compatibility.md), [status.md](../status.md), this
  page and its row in [README.md](README.md), and one CHANGELOG line.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`,
  regenerated with `python3 scripts/aat.py security-audit --root .
  --write-manifests`.

Preloaded content measured on the final tree (UTF-8 bytes of the complete
`SKILL.md` files, frontmatter included; a byte count is not a token count):

| Agent | Preloads | Skills | Bytes | KiB |
|---|---:|---|---:|---:|
| `android-architect` | 2 | `android-select-architecture`, `modularization` | 18324 | 17.9 |
| `android-build-resolver` | 2 | `gradle-troubleshooting`, `gradle-build` | 15811 | 15.4 |
| `android-code-fixer` | 1 | `debugging-and-error-recovery` | 6390 | 6.2 |
| `android-developer` | 3 | `fundamentals`, `viewmodel-stateflow`, `coroutines-patterns` | 17572 | 17.2 |
| `android-release-engineer` | 2 | `shipping-and-launch`, `ci-cd-and-automation` | 14006 | 13.7 |
| `android-reviewer` | 2 | `code-review-and-quality`, `jetpack-compose-performance` | 13521 | 13.2 |
| `android-security-reviewer` | 1 | `security-and-hardening` | 8746 | 8.5 |
| `data-impl` | 2 | `room`, `networking` | 13418 | 13.1 |
| `device-form-factor-reviewer` | 4 | `wear-compose-m3`, `glance-canonical-layouts`, `leanback-to-compose-tv-migration`, `projected-hardware` | 25529 | 24.9 |
| `feature-planner` | 2 | `planning-and-task-breakdown`, `feature-vertical-slice` | 10632 | 10.4 |
| `mobile-performance-reviewer` | 3 | `performance-optimization`, `jetpack-compose-performance`, `android-cli` | 26617 | 26.0 |
| `room-migration-planner` | 2 | `room`, `deprecation-and-migration` | 14565 | 14.2 |
| `test-engineer` | 2 | `mobile-verification`, `android-accessibility` | 9827 | 9.6 |
| `ui-impl` | 4 | `ui-from-image`, `android-ui-engineering`, `jetpack-compose`, `jetpack-compose-performance` | 24159 | 23.6 |
| `ui-test-writer` | 2 | `compose-ui-testing-patterns`, `android-accessibility` | 9231 | 9.0 |
| `unit-test-writer` | 1 | `testing` | 7348 | 7.2 |
| `wiring-impl` | 2 | `hilt-di`, `navigation` | 12774 | 12.5 |

No agent exceeds four preloads or 32 KiB, so no exception is recorded. Two
agents exceed the 24 KiB warning threshold and the validator warns about
them: `mobile-performance-reviewer` (26.0 KiB) and
`device-form-factor-reviewer` (24.9 KiB). Neither preload set is changed by
this work. The five agents that gained a preload are all below 18 KiB.

## Out of scope and known limits

- **Case P3 was not run (BLOCKED).** This change was made in a session
  without the Claude Code CLI, so no installed-plugin session loaded an
  agent to show whether its preloaded skills, including the five new ones,
  are in context. Acceptance criterion 11 is therefore not met, native
  preload namespace behaviour is not documented from evidence, and the
  preload names stay unqualified like the existing ones.
  [compatibility.md](../compatibility.md) records the case as blocked.
- The validator now ends with "2 warning(s)" on the repository instead of
  "0 warning(s)". The terminal image in [user-guide.md](../user-guide.md),
  which shows 0 warnings, predates this change and was not regenerated.
- No `## Handoffs` section, handoff validation or contract types; those are
  ORCH-03 (rules `AAT-STRUCT-134` to `AAT-STRUCT-136`). The catalog's
  `agents` records hold no accepted contract types yet.
- No runtime change: the headless runtime does not read the catalog, and no
  dispatch is bound to a specialist or a selected skill; that is ORCH-04.
- Byte counts are not token counts; real context consumption is measured in
  ORCH-06.
- The `workflow` entry points are names the catalog and validator agree on;
  the validator does not run them.
- Independent review of the exact pull request head is a review step, not
  part of this change.

## Tests and evidence

Run with Python 3.13.5 on Linux on commit `080279b` (tree `2c27481`), the
commit that holds every change except this section:

| Command | Exit code | Result |
|---|---|---|
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 2 warning(s) (`AAT-STRUCT-131` on `mobile-performance-reviewer` and `device-form-factor-reviewer`), file set: git |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `ok` true, 0 errors, 2 warnings, file set git |
| `python3 scripts/aat.py security-audit --format text` | 0 | 7 of 7 checks passed |
| `python3 -m unittest scripts.test_registry scripts.test_validate_toolkit scripts.test_packs scripts.test_schemas scripts.test_inventory scripts.test_feature_docs scripts.test_reference_docs scripts.test_security_audit` | 0 | Ran 902 tests, OK (1 skipped) |
| The 58 test modules of the full suite in `.claude/CLAUDE.md`, each as `python3 -m unittest scripts.<module>` | 0 for each | 3277 tests, OK (4 skipped) |
| `python3 scripts/check_feature_docs.py --base feat/orch-01-capability-integration-design --head HEAD --branch feat/orch-02-skill-wiring` | 0 | 24 changed paths; feature doc changed and has all 7 sections |
| `ruff check --no-cache .` (Ruff 0.17.6 in a temporary virtual environment) | 0 | All checks passed |
| `release.check_markdown_links(".")`, the `docs-links` gate | 0 | 87 files, 911 relative links, no problem |

The permission manifest and SBOM were regenerated with
`python3 scripts/aat.py security-audit --root . --write-manifests` (exit 0)
before the commit. The full suite was run module by module, eight at a time,
rather than as one `unittest` command.

The commit that adds this section changes only this file; the validator,
the security audit and the feature docs check were repeated on it.

Not run: case P3 or any other live Claude Code session (no Claude Code CLI in
this environment), `claude plugin validate`, the CI workflow, the Python 3.11
matrix, Gitleaks, Bandit, CodeQL and any Android build.

## Follow-ups

- Run case P3 on the supported Claude Code version with the toolkit
  installed as a plugin, record the result in
  [compatibility.md](../compatibility.md) and, if unqualified preload names
  do not resolve, fix the declaration or binding without adding skill
  ownership.
- Decide whether `mobile-performance-reviewer` and
  `device-form-factor-reviewer` should move a preload to a conditional route
  to clear the `AAT-STRUCT-131` warnings, as a separate reviewed change.
- Regenerate the validator image in [user-guide.md](../user-guide.md).
- ORCH-03, [#132](https://github.com/synchz/agent-toolkit-for-android/issues/132):
  handoff sections projected from this catalog and rules `AAT-STRUCT-134` to
  `AAT-STRUCT-136`.
