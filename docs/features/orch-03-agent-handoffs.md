# ORCH-03: Standardized specialist handoff contracts

Feature record for issue
[#132](https://github.com/synchz/agent-toolkit-for-android/issues/132), the
third of six issues of the `v0.3.0` milestone, stacked on ORCH-02. Evidence
level: structurally valid, with unit and fixture tests. Nothing here was
exercised in a live Claude Code session or verified on an Android project;
see [status.md](../status.md).

## Requirement

- Issue [#132](https://github.com/synchz/agent-toolkit-for-android/issues/132),
  "[ORCH-03] Standardize specialist handoff contracts across all canonical
  agents", milestone `v0.3.0`, target `beta`, depends on ORCH-02.
- Decisions DEC-04, DEC-05 and DEC-06 of
  [ADR 002](../decisions/002-contract-driven-specialist-orchestration.md);
  requirements O03, O05, O06, O09 and O11; epics E04, E05, E06 and E17.
- Give all 17 canonical agents (16 core agents and the pack agent
  `device-form-factor-reviewer`) one standardized `## Handoffs` section
  with the subsections Required inputs, Expected outputs, Recommended
  downstream specialists, Escalation conditions and Execution authority.
  The downstream names, input contract types and output kind are written
  as deterministically parseable declaration lines that must equal the
  wiring catalog, which stays the only machine-readable graph. Validate
  this with rules `AAT-STRUCT-134` to `AAT-STRUCT-136`.

## Use cases

### Route a specialist result

- Actor: the invoking session acting as coordinator.
- Goal: know what an agent needs, what it returns, whom it recommends next
  and when it stops and returns.
- Flow: read the agent's `## Handoffs` section, or its record in
  `catalog/agent-wiring.v1.json` through `registry.Registry.wiring(name)`,
  which now also returns `acceptedInputs`. The coordinator validates any
  recommendation and decides whether to dispatch; the agent never does.

### Change a handoff without drift

- Actor: a contributor.
- Goal: change an agent's inputs, output kind or downstream specialists
  without the agent file and the catalog disagreeing.
- Flow: change the catalog record and the declaration lines together. The
  validator reports a missing or malformed section (`AAT-STRUCT-134`), a
  declaration that differs from the catalog (`AAT-STRUCT-135`) and an
  unsupported contract type, output kind, authority or specialist
  (`AAT-STRUCT-136`).

### Keep reviewers independent

- Actor: a reviewer of the toolkit.
- Goal: confirm that no handoff text grants an agent launch, write, network
  or integration authority.
- Flow: every section declares ``Authority: `read-only` ``, the only
  supported authority, and states that the agent cannot widen scope, grant
  a permission or pass execution to another specialist.

## Acceptance criteria

1. All 17 agent files contain the standardized handoff structure.
2. The downstream recommendation matrix matches the approved R1 matrix
   recorded in the catalog by ORCH-02.
3. The catalog remains the sole canonical machine-readable graph.
4. Contradictory or malformed handoff declarations fail validation.
5. Required inputs and expected outputs use existing contract primitives.
6. No agent gains additional launch, write, network or integration
   authority.
7. Reviewers remain independent and read-only.
8. Valid coordinator-controlled repair cycles remain supported.
9. Cyclic executable task plans remain rejected.
10. Unknown, stale and malformed runtime records are rejected.
11. Existing record compatibility is preserved or migrations are explicitly
    tested.
12. Rules `AAT-STRUCT-134`, `AAT-STRUCT-135` and `AAT-STRUCT-136` are
    registered, documented and tested with passing and failing fixtures.

## What was implemented

- `## Handoffs` appended to the 16 files in `.claude/agents/` and to
  `packs/pack-specialist-devices/agents/device-form-factor-reviewer.md`. Each
  section opens with a short coordinator note and holds the five
  subsections in the standard order. Four of them carry one declaration
  line at column 0, followed by explanatory bullets:
  `Contract types:`, `Output kind:`, `Downstream:` (or `Downstream: none`)
  and `Authority:`. Escalation conditions are prose. No frontmatter, tool,
  preload or permission changed, and no agent was added.
- `catalog/agent-wiring.v1.json`: every agent record gains
  `acceptedInputs`, a nonempty list of contract types. `outputKind` and
  `recommendedDownstream` are unchanged from ORCH-02. The resulting matrix:

| Agent | Contract types | Output kind | Downstream |
|---|---|---|---|
| `android-architect` | `workitem`, `clarification`, `taskspec` | `architecture-decision` | `feature-planner` |
| `android-build-resolver` | `taskspec`, `evidence` | `build-diagnosis` | `android-code-fixer`, `android-release-engineer` |
| `android-code-fixer` | `taskspec`, `evidence` | `fix-proposal` | `test-engineer`, `android-reviewer` |
| `android-developer` | `taskspec` | `implementation-result` | `unit-test-writer`, `android-reviewer` |
| `android-release-engineer` | `taskspec`, `evidence`, `policy` | `release-readiness` | none |
| `android-reviewer` | `taskspec`, `evidence` | `review-findings` | `android-security-reviewer`, `mobile-performance-reviewer` |
| `android-security-reviewer` | `taskspec`, `evidence`, `policy` | `security-verdict` | none |
| `data-impl` | `taskspec` | `implementation-result` | `wiring-impl`, `unit-test-writer` |
| `device-form-factor-reviewer` | `taskspec`, `evidence` | `review-findings` | `ui-impl`, `test-engineer` |
| `feature-planner` | `workitem`, `clarification` | `task-plan` | none |
| `mobile-performance-reviewer` | `taskspec`, `evidence` | `review-findings` | none |
| `room-migration-planner` | `workitem`, `taskspec` | `migration-plan` | `data-impl`, `unit-test-writer` |
| `test-engineer` | `taskspec`, `evidence`, `requirements-traceability` | `test-strategy` | none |
| `ui-impl` | `taskspec` | `implementation-result` | `ui-test-writer`, `wiring-impl` |
| `ui-test-writer` | `taskspec` | `test-proposal` | `test-engineer` |
| `unit-test-writer` | `taskspec` | `test-proposal` | `test-engineer` |
| `wiring-impl` | `taskspec` | `implementation-result` | `test-engineer`, `android-reviewer` |

- `schemas/agent-wiring.v1.schema.json`: the agent record requires
  `acceptedInputs`, an array of at least one item drawn from the seven
  contract types. The schema version stays 1, because the catalog is a
  toolkit input that changes together with its readers in one commit.
- `scripts/contracts.py`: `HANDOFF_KINDS`, the existing record kinds a
  coordinator may hand to a specialist (`workitem`, `taskspec`, `evidence`,
  `policy`, `clarification`, `vibe-plan`, `requirements-traceability`). No
  record kind, field or JSON schema under `schemas/records/` changed, so no
  migration is needed.
- `scripts/registry.py`: `HANDOFF_CONTRACT_TYPES` (a copy of
  `HANDOFF_KINDS`, because toolkit scripts do not import `contracts.py`),
  the `acceptedInputs` shape check, `Wiring.accepted_inputs`,
  `acceptedInputs` in `Registry.wiring`, `parse_handoffs`, which reads the
  section outside fenced code blocks without knowing the catalog, and
  `check_handoffs`, which reports `unsupported` and `disagree` problems.
  The only supported authority is `read-only`.
- `scripts/validate_toolkit.py`: rules `AAT-STRUCT-134` (section and
  declaration structure), `AAT-STRUCT-135` (disagreement with the catalog,
  checked only when the catalog shape is valid and the agent has a record)
  and `AAT-STRUCT-136` (unsupported values, checked even when the catalog is
  invalid), in `_check_handoffs`, called from the wiring check.
- Tests: `HandoffRulesCase` in `scripts/test_validate_toolkit.py`,
  `HandoffParserCase` in `scripts/test_registry.py`, `HandoffKindsCase` in
  `scripts/test_contracts.py`, and new constants and mutations for
  `acceptedInputs` in `WiringSchemaCase` of `scripts/test_schemas.py`.
- Documentation: [validator-rules.md](../validator-rules.md),
  [schemas.md](../schemas.md#agent-wiring-catalog),
  [contracts.md](../contracts.md), [status.md](../status.md),
  [catalog/README.md](../../catalog/README.md), this page and its row in
  [README.md](README.md), and one CHANGELOG line.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`,
  regenerated with `python3 scripts/aat.py security-audit --root .
  --write-manifests`.

Review fixes for pull request #138:

- `parse_handoffs` reads headings and declaration lines from the same
  Markdown text: lines inside fenced code blocks (backtick or tilde, closed
  only by a matching fence, open to the end when unclosed) and HTML comments
  are skipped for both. A backtick line whose info string holds a backtick
  does not open a fence, and an ATX heading may be indented by up to three
  spaces. A declaration line outside its own subsection is an
  `AAT-STRUCT-134` problem. Values are the whole backticked tokens, so
  `` `taskspec, evidence` `` is one value that is not a name, not two names.
- `schemas/agent-wiring.v1.schema.json`: `acceptedInputs` and
  `recommendedDownstream` carry `uniqueItems`, matching the registry, and
  the schema test evaluator supports that keyword.
- The escalation conditions of `mobile-performance-reviewer`,
  `test-engineer`, `ui-test-writer` and `device-form-factor-reviewer` now
  match their contracts: missing evidence is reported as a gap, the partial
  review, proposal or assessment continues, and only the conclusions that
  depend on the missing evidence are withheld. The performance reviewer
  accepts a baseline and candidate of different revisions and still
  rejects a comparison across devices, ABIs, variants or iterations.
- Tests: new cases in `HandoffParserCase` (fenced and commented
  declarations, indented headings, declarations outside their subsection,
  whole-token values), `EscalationConditionsCase` in
  `scripts/test_registry.py`, and two `uniqueItems` mutations in
  `WiringSchemaCase`.

How the criteria are met:

- Criteria 1, 2 and 3: `HandoffParserCase` parses every agent file and
  compares its declarations with the catalog record; the downstream lists
  come from the catalog, which this change did not alter.
- Criterion 4: `HandoffRulesCase` and `HandoffParserCase` cover a missing
  section, a missing, repeated, extra, empty or reordered subsection, a
  section ended early by a level-two heading, headings inside fenced
  blocks, fenced or commented declaration lines, declarations outside
  their subsection, values that are not whole backticked tokens, missing,
  repeated and malformed declaration lines, disagreement
  in values and in order, and unsupported values.
- Criteria 5 and 11: `HandoffKindsCase` asserts that every contract type is
  an existing record kind with a committed schema, and the existing
  `test_committed_schemas_match_the_field_tables` still passes unchanged.
- Criteria 6 and 7: no `tools:` line changed; every agent keeps `Read`,
  `Glob` and `Grep` and declares `read-only`; any other authority is
  `AAT-STRUCT-136`.
- Criteria 8 and 9: `test_a_recommendation_cycle_is_allowed` shows a
  reviewer and fixer recommending each other passes the validator, and
  `test_a_repair_cycle_as_task_dependencies_is_still_rejected` shows
  `contracts.check_graph` still rejects the same cycle as task
  dependencies.
- Criterion 10: covered by existing tests that still pass unchanged:
  `test_stale_responses_are_named` in `scripts/test_runtime.py` (stale lease
  token, attempt, base revision and task, and a response that is not an
  object), and `test_unknown_missing_and_mistyped_fields` and
  `test_unknown_version_is_refused` in `scripts/test_contracts.py`.
  `scripts/runtime.py` is unchanged.

## Out of scope and known limits

- The sections are structurally checked only. No Claude Code session has
  read them, and no claim is made that a model follows the escalation
  conditions.
- The headless runtime does not read the catalog or the handoff sections,
  and no dispatch is bound to a recommended specialist; that is ORCH-04.
  `scripts/runtime.py` and `scripts/test_runtime.py` were not changed.
- `acceptedInputs` lists the record kinds a coordinator may hand over; it
  does not make any of them mandatory for a dispatch, and no runtime check
  enforces it.
- `read-only` is the only supported authority, because every canonical
  agent has `Read`, `Glob` and `Grep` only. An agent that is given more
  tools in future needs a reviewed decision and a new authority value.
- Declaration order is significant: the lines must list values in the
  catalog order.
- Escalation conditions are prose and are not compared with anything.
- The preload budget warnings of ORCH-02 (`AAT-STRUCT-131` on
  `mobile-performance-reviewer` and `device-form-factor-reviewer`) remain;
  the handoff sections are in the agent files, not in preloaded skills, so
  the measured preload bytes did not change.

## Tests and evidence

Run with Python 3.13.5 on Linux on the staged tree `be12793` (from
`git write-tree`), which holds every change of the commit except this
section:

| Command | Exit code | Result |
|---|---|---|
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 2 warning(s) (`AAT-STRUCT-131` on `mobile-performance-reviewer` and `device-form-factor-reviewer`, unchanged from ORCH-02), file set: git |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `ok` true, 0 errors, 2 warnings, file set git |
| `python3 scripts/aat.py security-audit --root . --format text` | 0 | 7 of 7 checks passed |
| The 58 test modules of the full suite in `.claude/CLAUDE.md`, each as `python3 -m unittest scripts.<module>`, at most four at a time | 0 for each | 3303 tests, OK (4 skipped) |
| `ruff check --no-cache .` (Ruff 0.17.6 in a temporary virtual environment) | 0 | All checks passed |

The permission manifest and SBOM were regenerated with
`python3 scripts/aat.py security-audit --root . --write-manifests` (exit 0)
before the runs.

A first full-suite run, before two fixes, failed in two modules.
`scripts.test_live_smoke` failed because this page was not yet tracked by
git, so the copied toolkit had a broken link; it passed once the page was
staged. `scripts.test_validate_toolkit` found that the validator passed the
rule ID as a variable instead of a literal, and that a pack agent's
downstream names were reported as unsupported when `.claude/agents` could
not be read. Both were fixed, with a unit test for the second, before the
recorded run.

After this section was added, the validator, the JSON validator, the
security audit, `scripts.test_feature_docs` and the feature docs check
(`python3 scripts/check_feature_docs.py --base feat/orch-02-skill-wiring
--head HEAD --branch feat/orch-03-agent-handoffs`) were repeated on the
commit; their results are in the commit report, not in this page.

The review fixes for pull request #138 were checked with Python 3.13.5 on
Linux on the staged tree `846e6eb` (from `git write-tree`), which holds
every change of the fix commit except this paragraph:

| Command | Exit code | Result |
|---|---|---|
| `python3 scripts/validate_toolkit.py` | 0 | structural checks passed, 2 warning(s) (`AAT-STRUCT-131`, unchanged), file set: git |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `ok` true, 0 errors, 2 warnings |
| `python3 scripts/aat.py security-audit --root . --format text` | 0 | 7 of 7 checks passed |
| `python3 -m unittest scripts.test_registry scripts.test_schemas` | 0 | 173 tests, OK |
| `python3 -m unittest scripts.test_validate_toolkit.HandoffRulesCase scripts.test_validate_toolkit.WiringRulesCase scripts.test_contracts` | 0 | 75 tests, OK |

The full suite and Ruff were not repeated for the review fixes.

Not run: any live Claude Code session, `claude plugin validate`, the CI
workflow, the Python 3.11 matrix, Gitleaks, Bandit, CodeQL and any Android
build.

## Follow-ups

- ORCH-04: bind runtime dispatch to the catalog, including
  `acceptedInputs`, and validate recommended specialists at dispatch time.
- Decide whether a live Claude Code session should confirm that agents end
  their reports with the handoff fields, as an exercised-in-Claude record.
- Open the ORCH-03 pull request after ORCH-02 is reviewed.
