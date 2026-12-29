# ORCH-04: Runtime specialist binding and mandatory security review gates

Feature record for issue
[#133](https://github.com/synchz/agent-toolkit-for-android/issues/133), the
fourth of six issues of the `v0.3.0` milestone, stacked on ORCH-03. Evidence
level: unit and stub-runtime integration tests. Nothing here was exercised in
a live Claude Code session or verified on an Android project; see
[status.md](../status.md).

## Requirement

- Issue [#133](https://github.com/synchz/agent-toolkit-for-android/issues/133),
  "[ORCH-04] Bind runtime specialist capabilities and enforce mandatory
  security review gates", milestone `v0.3.0`, target `beta`, depends on
  ORCH-03.
- Decisions DEC-05, DEC-06, DEC-10, DEC-11 and DEC-13 of
  [ADR 002](../decisions/002-contract-driven-specialist-orchestration.md);
  requirements D08, O03 to O11, A08, A13, A15 and A16; epics E04, E05, E06,
  E18 and E23.
- Keep the execution role, the canonical specialist and the selected skill
  context of a headless dispatch distinct. A validated selection reaches the
  runtime with the digests of the assets it came from and the expected output
  kind; the execution role stays the authority boundary.
- Introduce an explicit, validated task-level required-review declaration
  with `security-reviewer` as a mandatory value. No mode, budget, unavailable
  reviewer, stale approval or restart may remove, substitute or bypass it.
- Add no runtime dependency, no orchestration engine and no structural
  validator rule. Keep the headless `Agent` and `Task` restrictions.

## Use cases

### Run a task with a data specialist

- Actor: a developer running `aat orchestrate` with a plan.
- Goal: have the implementer of a persistence task work with the `data-impl`
  guidance and the `room` and `offline-first` skills.
- Flow: the plan task declares `"specialist": "data-impl"` and
  `"skills": ["room", "offline-first"]`. Before anything is dispatched the
  orchestrator checks the selection with `registry.CapabilityBinder`. The
  implementer session receives the three files' bodies in its prompt, framed
  as context that grants nothing, and keeps the implementer's tools and write
  rules. The attempt and the `agent_dispatched` event record the suggested,
  selected and supplied capabilities, their SHA-256 digests, the expected
  output kind `implementation-result` and `nativeSubagentInvoked: false`.

### Require a security review in quick mode

- Actor: a developer changing authentication code under time pressure.
- Goal: run in `quick` mode without losing the security review.
- Flow: the task declares `"requiredReviews": ["security-reviewer"]`. The
  allocation adds the security reviewer although the `quick` roster has none,
  counts it in the budget and never drops it. The task is integrated only
  after an approving, independent verdict from a read-only session given the
  canonical `android-security-reviewer` guidance, bound to the exact patch
  digest and revision.

### Stop safely when the review cannot run

- Actor: a developer whose call budget is too small, or whose toolkit catalog
  cannot supply the security reviewer.
- Goal: never get an integrated patch without the review.
- Flow: a budget that cannot hold the remaining tasks with their mandatory
  reviews halts the run before any dispatch; a reviewer whose guidance cannot
  be supplied blocks the run. `orchestrate-resume` with a larger budget, or
  once the reviewer is available, continues with the obligation intact.

### Use Vibe Mode suggestions as a validated selection

- Actor: a person running `aat vibe start --execute`.
- Goal: have the registry's suggestions shape the sessions, not only the goal
  text.
- Flow: each task's suggestions travel as `suggestedCapabilities`. A
  suggested agent that resolves and can return an implementer's result
  becomes the task's `specialist`; a suggested skill routed to it becomes a
  selected skill. Anything else is recorded as suggested only.

## Acceptance criteria

1. Validated specialist selection reaches the runtime rather than remaining
   only in task-goal prose.
2. Selected canonical specialist guidance is supplied to the assigned
   execution session.
3. Relevant selected skills are supplied within the context budget.
4. Existing execution-role authority remains unchanged.
5. Absent, disabled or unresolved required capabilities produce explicit
   blockers.
6. The runtime records suggested, selected and supplied capabilities
   distinctly.
7. Native subagent invocation is not falsely reported when guidance was
   supplied through the headless runtime.
8. Required security review cannot be dropped in quick, standard, thorough
   or enterprise mode.
9. Insufficient budget produces an explicit blocked or halted state.
10. Reviewer failure cannot satisfy the mandatory gate.
11. Checkpoint resume preserves mandatory review obligations.
12. Stale security approvals cannot satisfy the current gate.
13. Optional reviewer behaviour remains backward compatible where no
    mandatory gate applies.
14. Headless `Agent` and `Task` restrictions remain unchanged.
15. No new runtime dependency or orchestration engine is introduced.

Mandatory regression scenarios of the plan:

| Scenario | Expected outcome | Test in `scripts/test_orchestrator.py` (`MandatoryReviewCase`) |
|---|---|---|
| Mandatory security review with sufficient budget | Review is required | `test_sufficient_budget_requires_and_binds_the_security_review` |
| Mandatory review with insufficient call budget | Block or halt | `test_insufficient_call_budget_halts_before_any_dispatch` |
| Quick mode with mandatory security review | Requirement retained | `test_quick_mode_retains_the_requirement`, `test_every_mode_keeps_the_mandatory_review` |
| Security reviewer unavailable | Gate remains closed | `test_an_unavailable_security_reviewer_blocks_before_dispatch`, `test_a_security_reviewer_lost_mid_run_leaves_the_gate_closed` |
| Security reviewer rejects patch | No integration | `test_a_rejected_patch_is_not_integrated`, `test_a_failed_security_review_does_not_satisfy_the_gate` |
| Security approval becomes stale | Fresh review required | `test_a_stale_security_approval_needs_a_fresh_review`, `test_an_approval_with_a_stale_security_verdict_is_refused` |
| Resume after budget exhaustion | Mandatory obligation retained | `test_resume_after_budget_exhaustion_keeps_the_obligation`, `test_resume_refuses_a_checkpoint_that_lost_the_obligation` |
| Mandatory review from the accepted requirements or the plan policy | Every affected task carries it, in direct and Vibe Mode runs | `test_plan_policy_makes_every_task_carry_the_mandatory_review`; in `scripts/test_vibe.py`, `test_a_required_review_from_the_brief_reaches_the_orchestrated_run` and `test_a_brief_review_policy_applies_to_every_requirement` |
| Cost or time used up before the mandatory review | Halt with the gate closed; resume runs the review | `test_exhausted_cost_halts_before_the_mandatory_review` |
| Another task integrates first (rebase needed) | Rebase refused; the task runs again on the new base | `test_a_rebased_patch_needs_a_review_of_the_integrated_revision` |
| Required guidance unreadable or over the guidance budget | Blocked at the preflight, before any dispatch | `test_unreadable_required_guidance_blocks_at_the_preflight`, `test_required_guidance_over_the_budget_blocks_at_the_preflight` |
| Optional review with limited budget | Existing disclosed fallback permitted | `test_optional_review_with_a_limited_budget_keeps_the_disclosed_fallback`, and the unchanged `BudgetCase.test_budget_routing_drops_optional_roles_before_halting` |

## What was implemented

- `scripts/registry.py`: `CapabilityBinder` (`from_root`, `check`, `bind`,
  `select`), `project_enabled_packs`, `BLOCKER_CODES`,
  `MAX_SELECTED_SKILLS` (2) and `GUIDANCE_BUDGET_BYTES` (32 KiB, the DEC-03
  preload error threshold). The binder resolves names through the inventory
  and `catalog/agent-wiring.v1.json`, refuses aliases, assets without a
  wiring record, skills not routed to the specialist, specialists whose
  output kind the role cannot produce, and assets of a pack the project has
  not enabled, and reads each asset from the toolkit root only, returning
  the body without frontmatter, its byte size and the SHA-256 of the whole
  file.
- `scripts/packets.py`: `guidance`, which takes guidance items whole and in
  order within a byte budget and names what was left out.
- `scripts/runtime.py`: `ROLES[role]["outputKinds"]`; `REQUIRED_REVIEWS`
  (`security-reviewer` to `android-security-reviewer`); `required_reviews`;
  `allocate` adds a declared security review in every mode, never drops it,
  names the tasks that keep it in `retainedFor` when the optional reviewer is
  dropped, and returns `mandatory`, `mandatoryCalls` and `insufficient`;
  `review_gate_problems`; `make_request` accepts `binding` and `guidance`
  without changing tools or permission rules; `build_prompt` adds the
  guidance after the role's authority under `GUIDANCE_PREAMBLE`;
  `SUPPLIED_VIA` is `headless-prompt`. `DENIED_TOOLS` is unchanged.
- `scripts/contracts.py`: `REQUIRED_REVIEW_ROLES` and
  `required_review_problems`. No record kind gained a field.
- `scripts/orchestrator.py`: plan tasks accept `specialist`, `skills`,
  `requiredReviews` and `suggestedCapabilities`, each validated and kept only
  when declared, so an existing plan keeps its digest. `Orchestrator` takes a
  `binder`. A plan-level `requiredReviews` is the review policy of the whole
  plan: it is validated and added to every task's own declaration. `_preflight` runs on start and resume: capability blockers stop
  the run as `blocked` (`capabilityBlockers`, an `issue_raised` event of
  category `capability`), and a budget that cannot hold the remaining tasks
  with their mandatory reviews halts it. The preflight binds each required
  capability as a dispatch does, so an asset that cannot be read or does not
  fit the guidance budget blocks before any dispatch; every dispatch binds
  again. Before each mandatory review the remaining budget is checked; when
  calls, time, cost or tokens are used up the run halts with the gate
  closed, the task queued and its obligation kept for resume
  (`_halt_for_review`). `_bind` builds the
  `capabilityBinding` of every dispatch (task role, architect and each
  reviewer). `_review` records a dispatch event for every review, keeps each
  mandatory verdict in the task's `reviewGate`, and blocks the run when the
  canonical reviewer cannot be supplied. A new attempt moves earlier
  verdicts to `reviewGate.stale`. `_accept_writing` integrates only when
  `review_gate_problems` is empty. A task with a mandatory review is never
  rebased: when another task was integrated after it started, its approval
  is bound to a revision that integration would replace, so integration is
  refused and the task runs again on the new integration head, where its
  mandatory review reviews the revision that is integrated (DEC-13 point 5).
  This choice reruns the implementer as well as the review; re-reviewing a
  rebased commit was not chosen because the integrated commit would also
  need fresh independent verification. `gate_problems` is checked again by the
  final result and by `approve`. `single_agent_plan` keeps the mandatory
  reviews. The text rendering lists mandatory reviews and blockers.
- `scripts/checkpoint.py`: `review_obligation_problems`, used by `resume`
  and `approve` to refuse a checkpoint whose tasks lost the mandatory reviews
  of the plan.
- `scripts/recorder.py`: `run-summary.json` gains `capabilities` (suggested,
  selected and supplied counts, supplied via, not supplied and
  `nativeSubagentInvoked`) and `mandatory_reviews`.
- `scripts/vibe.py`: `orchestrator_plan(state, binder)` passes suggestions as
  `suggestedCapabilities` and selects a validated `specialist` and `skills`;
  the "Suggested capabilities" goal prose is removed. A JSON brief accepts
  `required_reviews` on a requirement and at the top level (the brief's
  policy for every requirement); each accepted requirement keeps it as
  `requiredReviews`, amendments preserve it, and `orchestrator_plan` gives
  every task of a story that implements such a requirement the mandatory
  review, which `load_plan` validates. `capability_binder`
  builds the binder; `_runner` gives it to the orchestrator.
- `scripts/aat.py`: `aat orchestrate` builds the binder for the project's
  enabled packs and passes it to the orchestrator.
- Tests: `CapabilityPlanCase`, `SpecialistRoutingCase` and
  `MandatoryReviewCase` in `scripts/test_orchestrator.py`;
  `MandatoryReviewAllocationCase` and `GuidanceCase` in
  `scripts/test_runtime.py`; `CapabilityBinderCase` in
  `scripts/test_registry.py`; `ReviewObligationCase` in
  `scripts/test_checkpoint.py`; `RequiredReviewCase` in
  `scripts/test_contracts.py`; `test_capability_claims_are_counted_apart` in
  `scripts/test_recorder.py`, whose orchestrated run test now also counts the
  reviewer dispatch; `CapabilitySelectionCase` in `scripts/test_vibe.py`, and
  the execution test there now asserts that suggestions are data, not prose;
  `test_capability_binding_stays_out_of_the_workflow_layer` in
  `scripts/test_boundaries.py`.
- Documentation: [orchestration.md](../orchestration.md#specialist-routing),
  [vibe-mode.md](../vibe-mode.md#execution),
  [recording-and-export.md](../recording-and-export.md#events),
  [contracts.md](../contracts.md), [security.md](../security.md),
  [security/threat-model.md](../security/threat-model.md) (SEC-15 and
  SEC-16), [status.md](../status.md), this page and its row in
  [README.md](README.md), and one CHANGELOG line.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`,
  regenerated with `python3 scripts/aat.py security-audit --root .
  --write-manifests`.

Schemas: no file under `schemas/` changed. The declaration belongs to the
orchestrator plan, which has no JSON schema, and the Vibe Mode plan keeps its
`capabilities` as suggestions, so every version 1 record keeps its meaning
(DEC-05) and no migration or fixture regeneration was needed.
`RequiredReviewCase.test_no_record_schema_gained_a_field` and the existing
schema equality tests check this.

How the criteria are met:

- Criteria 1, 2, 3 and 6: `test_a_declared_specialist_and_skills_reach_the_session`,
  `test_suggested_selected_and_supplied_are_recorded_apart`,
  `test_without_a_declaration_each_role_gets_its_own_specialist`,
  `CapabilitySelectionCase` and
  `CapabilityBinderCase.test_every_canonical_agent_fits_the_budget_with_two_routed_skills`.
- Criteria 4 and 14: `GuidanceCase.test_guidance_does_not_change_tools_rules_or_denied_tools`
  compares the request and the CLI flags of every role with and without
  guidance; the routing test checks that `Agent` and `Task` stay in
  `--disallowedTools`.
- Criterion 5: `test_required_capabilities_that_cannot_be_supplied_block_the_run`
  (absent, incompatible, disabled, unresolved),
  `test_without_a_binder_declared_capabilities_block` and
  `CapabilityBinderCase.test_blockers_name_what_cannot_be_supplied`.
- Criterion 7: every binding carries `nativeSubagentInvoked: false` and
  `supplied.via: headless-prompt`; the recorder counts both.
- Criteria 8 to 13: the regression table above, with the allocation unit
  tests and `review_gate_problems` cases in `scripts/test_runtime.py` and
  `ReviewObligationCase`.
- Criterion 15: `test_capability_binding_stays_out_of_the_workflow_layer`
  and the SBOM check of `aat security-audit` (standard library only).

## Out of scope and known limits

- A mandatory security review comes from an orchestrator plan task, the
  plan-level policy, a Vibe Mode JSON brief requirement or the brief's
  policy. No path rule makes it mandatory, and a prompt or Markdown brief
  cannot declare it; a security-sensitive path still gets only the optional
  `enterprise` reviewer.
- A task with a mandatory review that would need a rebase runs again on
  the new base, which costs another implementer call and counts as a failed
  attempt.
- When the budget cannot hold every remaining task with its mandatory
  reviews, the whole run halts, not only the affected tasks.
- Guidance is supplied as prompt text to a headless session. A skill's
  supporting files and a specialist's preloaded skills are not supplied
  unless selected. How a model uses the guidance, and its context cost in
  tokens, have not been measured; the budget is a byte count.
- A security verdict is a model's judgment bound to a digest. It is not proof
  that the patch has no defect.
- The Vibe Mode selection is validated for the implementer role only, from
  the one skill and one agent the registry suggests per task.
- Nothing was run against a live Claude Code session or an Android project.

## Tests and evidence

Run on the working tree of `feat/orch-04-specialist-routing` before the
commit, with Python 3.13.5. The results, with their exit codes, are in the
pull request body and the commit report; the full unittest list from
[CLAUDE.md](../../.claude/CLAUDE.md) was run module by module, at most four
modules per process.

- `python3 scripts/validate_toolkit.py` and `--format json`.
- `python3 scripts/aat.py security-audit --root . --format text`.
- `python3 scripts/check_feature_docs.py --base feat/orch-03-agent-handoffs
  --head HEAD --branch feat/orch-04-specialist-routing`, after the commit.

Not run: `ruff check --no-cache .` (the pinned Ruff of
[ci.md](../ci.md) is not installed here), Python 3.11, the CI workflow, a live
Claude Code session and any Android build or device.

## Follow-ups

- ORCH-05: the interactive `orchestrate` skill prepares plans that declare
  `specialist`, `skills` and `requiredReviews` for `aat orchestrate` and
  `aat vibe`.
- ORCH-06: measure, in live sessions, whether supplied guidance changes the
  result and what it costs in tokens, and run a mandatory security review
  live.
- Let a Markdown brief or a path rule declare a mandatory security review.
- Consider halting only the tasks whose mandatory review does not fit the
  budget.
