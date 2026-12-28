# 002: Contract-driven specialist orchestration

Date: 29 December 2026
Status: Accepted for the v0.3.0 milestone plan

This record fixes the architecture of the `v0.3.0` milestone, "Contract-Driven
Specialist Orchestration", before any runtime behaviour changes. It is a plan:
nothing it describes as planned exists yet. It changes no agent, skill,
command, script, schema, catalog or permission. What exists today is recorded
in [status.md](../status.md); the baseline below was measured on `origin/beta`
at `3c783f3`.

## Context

The toolkit has 17 canonical agents and 47 canonical skills, a capability
inventory and registry, a headless control plane (`aat orchestrate` and Vibe
Mode) and an interactive coordination skill, `orchestrate`. These parts are
not yet joined into one capability graph:

- An agent receives skills only through its `skills:` frontmatter. 19 of the
  47 skills are named in no agent's `skills:` list (see
  [Current limitations](#current-limitations)). Some of them are only
  mentioned in prose, and a mention is not a consumption route.
- Agents do not declare what they need, what they return or who should act on
  their result next. A coordinator has nothing structured to route on.
- The headless runtime assigns one of five execution roles to each dispatch.
  It records which catalog entry a role is associated with, but it supplies
  only the role's built-in instructions. Vibe Mode adds the capabilities the
  registry suggests to the task goal as prose. Neither binds a canonical
  specialist or a selected skill context to a dispatch.
- The runtime drops optional reviewers, the security reviewer first, when the
  estimated calls exceed the call ceiling. There is no way to declare that a
  security review is mandatory for a task.
- Whether a skill preloaded through an agent's `skills:` field is loaded when
  the toolkit is installed as a plugin has not been run (case P3 in
  [compatibility.md](../compatibility.md)).

The release candidate `0.2.0-rc.1` is feature-frozen. This work is therefore
planned for `v0.3.0` and starts only after that freeze is lifted.

## Decision

### Locked decisions

| ID | Decision |
|---|---|
| DEC-01 | Retain 17 canonical agents and 47 canonical skills. Introduce no new agents or skills for this milestone. |
| DEC-02 | Every canonical skill must have an explicit `preloaded`, `conditional` or `workflow` consumption route. |
| DEC-03 | Add exactly five permanent preload associations (listed below). Use selective loading for other relevant skills. |
| DEC-04 | Standardize a `## Handoffs` section across all 17 agents. Do not introduce unsupported Claude Code frontmatter fields. |
| DEC-05 | Reuse and minimally extend the existing task, runtime, evidence and checkpoint contracts. Preserve compatibility through versioned changes. |
| DEC-06 | All handoff recommendations are coordinator-mediated. Specialists cannot expand scope, grant permissions or independently transfer execution authority. |
| DEC-07 | The existing `orchestrate` skill is the unified interactive coordination entry point. Reuse `feature-planner` for decomposition, native read-only consultations for analysis, and existing `aat` CLI workflows for durable execution. |
| DEC-08 | Domain leads are logical task groupings, not additional agents. Reconsider domain-lead agents only after benchmark evidence establishes a need. |
| DEC-09 | Interactive advisory coordination supports at most one native specialist delegation layer. |
| DEC-10 | Headless specialists have zero native delegation layers. The existing `Agent` and `Task` restrictions remain unchanged. |
| DEC-11 | Separate execution role and authority from specialist capability and selected skill context. |
| DEC-12 | Deliver ORCH-01 through ORCH-06 as six serialized pull requests targeting `beta` under milestone `v0.3.0`, after the v0.2.0 release freeze is lifted. |
| DEC-13 | A mandatory security review cannot be removed, substituted or bypassed because of budget exhaustion, execution mode or reviewer unavailability. Block or halt until the required gate can be satisfied. |

### Consumption modes

| Mode | Meaning |
|---|---|
| `preloaded` | Listed in an agent's `skills:` frontmatter; knowledge needed for most of that agent's assignments |
| `conditional` | Selected for a dispatch when the task needs it; it grants no additional tool or permission |
| `workflow` | Consumed by the main session or the control plane through a named invocation path |

A mode belongs to a route, not to a skill, so one skill can have a workflow
primary route and conditional secondary consumers. An orphaned skill is one
with no validated route, not merely one absent from frontmatter.

The five permanent preload additions authorized by DEC-03:

| Agent | New preload |
|---|---|
| `android-architect` | `modularization` |
| `android-developer` | `coroutines-patterns` |
| `android-release-engineer` | `ci-cd-and-automation` |
| `feature-planner` | `feature-vertical-slice` |
| `wiring-impl` | `navigation` |

The remaining 14 skills that no agent preloads today get these primary
routes:

| Skill | Primary consumer | Mode |
|---|---|---|
| `android-background-work` | `android-developer` | conditional |
| `android-inspect-project` | Existing project inspection workflow | workflow |
| `documentation-and-adrs` | `android-architect` | conditional |
| `expect-actual` | `android-architect` | conditional |
| `kotlin-api-design` | `android-architect` | conditional |
| `localization-patterns` | `ui-impl` | conditional |
| `ml-kit-genai-decision` | `android-architect` | conditional |
| `mobile-memory` | Main-session checkpoint workflow | workflow |
| `observability-and-instrumentation` | `mobile-performance-reviewer` | conditional |
| `offline-first` | `data-impl` | conditional |
| `adaptive` | `ui-impl` | conditional |
| `material3` | `ui-impl` | conditional |
| `orchestrate` | Main-session orchestration workflow | workflow |
| `platform` | `android-developer` | conditional |

`android-architect` remains an eligible conditional consumer of
`android-inspect-project`. Secondary consumers, eligible when routed for a
relevant task and never preloaded:

| Skill | Secondary consumers |
|---|---|
| `android-background-work` | `data-impl`, `test-engineer` |
| `coroutines-patterns` | `data-impl`, `android-code-fixer`, `unit-test-writer` |
| `ci-cd-and-automation` | `android-build-resolver` |
| `documentation-and-adrs` | `feature-planner` |
| `kotlin-api-design` | `android-developer`, `android-reviewer` |
| `localization-patterns` | `ui-test-writer`, `test-engineer` |
| `observability-and-instrumentation` | `android-developer`, `android-security-reviewer` |
| `offline-first` | `android-architect`, `test-engineer` |
| `adaptive` | `device-form-factor-reviewer`, `test-engineer` |
| `navigation` | `ui-impl`, `feature-planner`, `ui-test-writer` |
| `platform` | The relevant build, security and device reviewers |

Scope qualifications: `expect-actual` does not bring Kotlin Multiplatform back
into the Android-only scope; a route to `ml-kit-genai-decision` does not mean
on-device inference has been verified; `mobile-memory` is session and project
context management, not Android heap profiling.

### Context limits

| Control | Threshold |
|---|---|
| Recommended preload count | 1 to 3 per agent |
| Default maximum preload count | 4 |
| Preloaded skill content warning | Above 24 KiB |
| Preloaded skill content error | Above 32 KiB |
| Default conditional selection | 1 to 2 skills per dispatch |
| Supporting references | Loaded selectively |

Preloaded content is measured as the UTF-8 byte length of the complete
canonical `SKILL.md` files. Exceptions need an explicit, reviewed decision with
a justification. A byte count is never reported as model token consumption.

### Handoffs

Each of the 17 agents gets the same section (DEC-04):

```markdown
## Handoffs

### Required inputs

### Expected outputs

### Recommended downstream specialists

### Escalation conditions

### Execution authority
```

The downstream names are a deterministically parseable projection of the
wiring catalog. The planned recommendation matrix:

| Agent | Role-specific output | Recommended downstream |
|---|---|---|
| `android-architect` | Architecture constraints and interface decisions | `feature-planner` |
| `android-build-resolver` | Build failure diagnosis and scoped remediation proposal | `android-code-fixer`, `android-release-engineer` |
| `android-code-fixer` | Fix proposal or scoped patch result | `test-engineer`, `android-reviewer` |
| `android-developer` | Implementation result and affected interfaces | `unit-test-writer`, `android-reviewer` |
| `android-release-engineer` | Release readiness report and blockers | Coordinator or owner |
| `android-reviewer` | Structured code review findings | Coordinator; security or performance reviewer when needed |
| `android-security-reviewer` | Security findings and independent verdict | Coordinator |
| `data-impl` | Repository, persistence and data contract result | `wiring-impl`, `unit-test-writer` |
| `device-form-factor-reviewer` | Device compatibility findings | `ui-impl`, `test-engineer` |
| `feature-planner` | Dependency-ordered tasks and acceptance criteria | Coordinator |
| `mobile-performance-reviewer` | Performance findings and recommended measurements | Coordinator |
| `room-migration-planner` | Migration plan, schema and verification requirements | `data-impl`, `unit-test-writer` |
| `test-engineer` | Test strategy and evidence assessment | Coordinator |
| `ui-impl` | UI implementation result and state contracts | `ui-test-writer`, `wiring-impl` |
| `ui-test-writer` | UI test proposals and expected behaviour | `test-engineer` |
| `unit-test-writer` | Unit test proposals and coverage targets | `test-engineer` |
| `wiring-impl` | DI, navigation and integration result | `test-engineer`, `android-reviewer` |

The output kinds are role semantics; they do not need 17 separate schemas. A
recommendation is never an executable call: the coordinator validates it and
decides whether to dispatch (DEC-06). Recommendation cycles, such as developer
to reviewer to developer, are allowed as coordinator-controlled, bounded
repair cycles; executable task dependency cycles stay prohibited. Reviewers
recommend remediation and never modify the code they review.

### Canonical catalog policy

Three representations, each with one responsibility:

| Representation | Owns |
|---|---|
| Capability inventory, `catalog/capability-inventory.v1.json` | Canonical asset identities, aliases and implementation status |
| Agent wiring catalog, `catalog/agent-wiring.v1.json` (planned, ORCH-02) | Canonical skill consumption routes and downstream specialist recommendations |
| Agent Markdown, `.claude/agents/*.md` and the pack's agent | Executable Claude Code instructions and human-readable handoff semantics |

Agent `skills:` frontmatter and the structured handoff declarations are
validated projections of the wiring catalog, not independent sources of
routing truth. The wiring catalog holds two collections, `skills` (owner,
eligible consumers, modes, workflow entry points) and `agents` (identifier,
accepted handoff contract types, recommended downstream specialists). Its
invariants:

- exactly one primary route per canonical skill;
- no duplicate skill or agent records;
- every identifier resolves through the capability inventory;
- every workflow route names a supported invocation path;
- a conditional route grants no additional tooling;
- no duplicated descriptions, aliases or permission definitions;
- pack availability stays governed by the registry and the pack metadata;
- recommendation cycles are permitted, executable dependency cycles are not.

External consumers, including a private visualizer, load the wiring catalog
directly and resolve descriptive metadata through the capability inventory.
There is no second, consumer-specific routing configuration.

### Execution authority

Native interactive and headless execution are different authorities and are
never reported as each other.

| Aspect | Native interactive (main Claude Code session) | Headless (`aat orchestrate`, `aat vibe`) |
|---|---|---|
| Entry point | The `orchestrate` skill: `/agent-toolkit-for-android:orchestrate` when installed as a plugin, `/orchestrate` in a project-local or manual install; one skill, not two (DEC-07) | `aat vibe` and `aat orchestrate` |
| Decomposition | `feature-planner`, consulted by the main session | The existing planner pipeline |
| Specialist selection | Registry-guided, by the main session | Validated registry routing (ORCH-04) |
| Native delegation | At most one layer: the main session may consult a specialist; the specialist cannot delegate further (DEC-09) | None: sessions run with `Agent` and `Task` in `--disallowedTools` (DEC-10) |
| Specialist authority | Read-only; every agent's `tools` is `Read, Glob, Grep` | The execution role's scoped policy: read-only roles, or `Edit` and `Write` under the task's allowed paths for the implementer |
| Scheduling, verification, durable restart | Not provided; advisory work is not an AAT run | Python scheduler, independent verifier, run store and checkpoints |
| Integration approval | Explicit, by the user | Bound to the revision and patch digest |

When a user asks for durable multi-agent implementation from an interactive
session, the main session prepares or submits a validated plan to `aat vibe`
or `aat orchestrate`; it does not reimplement the scheduler in the
conversation. Read-only interactive consultations may return directly to the
main session without starting a run.

In headless execution, three concepts stay separate (DEC-11):

| Concept | Example | Decides |
|---|---|---|
| Execution role | `implementer` | Authority, tools, write rules and verification obligations |
| Canonical specialist | `data-impl` | Which agent guidance applies |
| Selected skill context | `room`, `networking`, `offline-first` | Which Android context the session receives |

The execution role remains the authority boundary. Selecting a specialist or
skill never changes it. The runtime must record five distinct claims:
specialist suggested, specialist selected, guidance supplied, native subagent
actually invoked, and output independently verified.

### DEC-13 security gate policy

A task gets an explicit, validated required-review declaration, with
`security-reviewer` as a supported mandatory value. When the acceptance
contract or an applicable policy requires a security review:

1. The execution mode (`quick`, `standard`, `thorough` or `enterprise`) does
   not remove the requirement.
2. The allocator counts the required review in its budget estimate.
3. Insufficient budget blocks or halts the affected work; the review is not
   dropped.
4. Reviewer failure or unavailability leaves the gate unsatisfied.
5. Integration needs a valid independent security verdict bound to the
   current revision and patch digest; a stale approval does not count.
6. Resume preserves the requirement.

Genuinely optional reviewer allocation, including the existing disclosed drop
order, may remain where no mandatory gate applies, but it never overrides a
mandatory gate. DEC-13 is enforced by runtime and integration tests in
ORCH-04, not by a structural Markdown rule.

### Implementation issues

All six target `beta` and belong to milestone `v0.3.0`. Each pull request is
based on its accepted predecessor.

| Issue | Title | Branch | Depends on | Decisions |
|---|---|---|---|---|
| ORCH-01, [#130](https://github.com/synchz/agent-toolkit-for-android/issues/130) | Lock contract-driven specialist orchestration architecture and baseline | `feat/orch-01-capability-integration-design` | v0.2.0 freeze lifted | DEC-01 to DEC-13 |
| ORCH-02, [#131](https://github.com/synchz/agent-toolkit-for-android/issues/131) | Implement complete canonical skill wiring and context budget validation | `feat/orch-02-skill-wiring` | ORCH-01 | DEC-01, DEC-02, DEC-03 |
| ORCH-03, [#132](https://github.com/synchz/agent-toolkit-for-android/issues/132) | Standardize specialist handoff contracts across all canonical agents | `feat/orch-03-agent-handoffs` | ORCH-02 | DEC-04, DEC-05, DEC-06 |
| ORCH-04, [#133](https://github.com/synchz/agent-toolkit-for-android/issues/133) | Bind runtime specialist capabilities and enforce mandatory security review gates | `feat/orch-04-specialist-routing` | ORCH-03 | DEC-05, DEC-06, DEC-10, DEC-11, DEC-13 |
| ORCH-05, [#134](https://github.com/synchz/agent-toolkit-for-android/issues/134) | Deliver unified interactive orchestration through the existing coordinator skill | `feat/orch-05-interactive-coordination` | ORCH-04 | DEC-07, DEC-08, DEC-09, DEC-10 |
| ORCH-06, [#135](https://github.com/synchz/agent-toolkit-for-android/issues/135) | Verify specialist orchestration through live execution and comparative benchmarks | `test/orch-06-specialist-integration` | ORCH-05 | DEC-01 to DEC-13 |

Reserved structural validator rule IDs: `AAT-STRUCT-126` to `AAT-STRUCT-133`
for ORCH-02 (wiring catalog schema, primary routes, references, preload drift,
pack boundaries, the 24 KiB warning, the 32 KiB error and the four-preload
limit) and `AAT-STRUCT-134` to `AAT-STRUCT-136` for ORCH-03 (handoff section,
catalog agreement, supported contract types and downstream names). ORCH-01,
ORCH-04, ORCH-05 and ORCH-06 add no structural rule. The highest rule in use
today is `AAT-STRUCT-125`.

The milestone closes only when its acceptance and evidence gates are met, not
merely when the six pull requests have merged.

## Baseline

Measured on the working tree of `origin/beta` at `3c783f3` with a read-only
Python 3.13.5 script that lists the agent and skill files and reads
`catalog/capability-inventory.v1.json` and each agent's frontmatter.

| Item | Count |
|---|---:|
| Canonical agent files | 17: 16 in `.claude/agents/`, 1 in `packs/pack-specialist-devices/agents/` |
| Canonical skill directories with a `SKILL.md` | 47: 43 in `.claude/skills/`, 4 in `packs/pack-specialist-devices/skills/` |
| Capability inventory entries | 218: 45 agent, 170 skill, 3 reference document; all `implemented` |
| Agent IDs | 45 within AG-001 to AG-052 |
| Skill IDs | 170 within SK-001 to SK-186 |
| Reference document IDs | 3, REF-001 to REF-003, no gap |
| Distinct asset paths in the inventory | 67 (17 agents, 47 skills, 3 reference documents), every one present on disk |
| Inventory evidence | 218 structurally valid, 215 exercised in Claude, 0 verified on target |

Every one of the 17 agent files and 47 skill directories is the asset of at
least one inventory entry. The 28 agent IDs and 123 skill IDs beyond the 64
canonical assets are consolidated IDs that share the asset of their owner and
resolve to it with a notice; they are the 151 compatibility aliases counted in
[status.md](../status.md). Four entries also carry legacy name aliases: SK-015
`android-inspector`, AG-008 `and-code-fixer`, AG-010 `and-release-engineer`
and AG-040 `OpenSpec SDD Planner`.

Reconciliation with the original capability list. The inventory's
`generated_from` names the list AG-001 to AG-050 and SK-001 to SK-186, with
AG-052 added for the specialist devices pack. Not every originally named ID is
still in the inventory:

- 6 of the 50 originally named agent IDs (AG-027, AG-028, AG-029, AG-032,
  AG-044, AG-050) and AG-051 were removed with the Kotlin Multiplatform, Apple
  and backend packs. 44 of the original 50 remain, plus AG-052, giving 45.
- 16 of the 186 skill IDs (SK-035, SK-049, SK-086, SK-087, SK-090 to SK-093,
  SK-096, SK-099, SK-101, SK-109, SK-112, SK-163, SK-173, SK-174) were removed
  with the same packs. 170 remain.

Those 23 removed IDs are recorded only in `REMOVED_IDS` of
`scripts/test_inventory.py`, which asserts that they are absent; they have no
inventory entry. Every remaining ID traces to a canonical asset through the
inventory's `asset_path`. "All 50 and 186 originally named capabilities remain
traceable" therefore holds for the 44 agent and 170 skill IDs still in scope,
and the other 22 original IDs are traceable only as deliberate removals.

## Current limitations

Verified from the code at `3c783f3`:

- **Skills in no agent's `skills:` frontmatter: 19 of 47.** `adaptive`,
  `android-background-work`, `android-inspect-project`,
  `ci-cd-and-automation`, `coroutines-patterns`, `documentation-and-adrs`,
  `expect-actual`, `feature-vertical-slice`, `kotlin-api-design`,
  `localization-patterns`, `material3`, `ml-kit-genai-decision`,
  `mobile-memory`, `modularization`, `navigation`,
  `observability-and-instrumentation`, `offline-first`, `orchestrate` and
  `platform`. The other 28 are preloaded by at least one agent, and every
  `skills:` entry names an existing skill. The 19 are the five DEC-03
  additions plus the 14 routes listed above.
- **Plugin preload is unverified.** Whether an agent's `skills:` preload
  resolves when the toolkit is installed as a plugin, including unqualified
  skill names, has not been run; case P3 in
  [compatibility.md](../compatibility.md) is still open. ORCH-02 runs it.
- **The headless runtime assigns execution roles, not specialists.**
  `scripts/runtime.py` defines five roles in `ROLES` (`explainer`,
  `architect`, `implementer`, `reviewer`, `security-reviewer`), each with
  built-in instructions and a `capability` name. `build_prompt` sends the
  role's built-in instructions, the task packet and the response contract;
  it reads no agent Markdown or `SKILL.md`. `scripts/orchestrator.py`
  resolves each role's `capability` through the registry (`_capabilities` in
  `scripts/aat.py`) and records it in the dispatch event, as metadata only.
  `scripts/vibe.py` (`orchestrator_plan`) appends the registry's suggestions
  to the task goal as the prose "Suggested capabilities: ...". No dispatch is
  bound to a canonical specialist, a selected skill context or an asset
  digest.
- **Security review is optional.** `allocate` adds a security reviewer only
  in the `enterprise` roster and only for security-sensitive paths, and
  `DROP_ORDER` drops it first when the estimated calls exceed `maxCalls`.
  Nothing can declare a security review mandatory today. DEC-13 is a planned
  policy.

## Consequences

- No agent or skill is added, so the work is wiring, contracts and evidence,
  not new prompts.
- Every skill gets a route in one catalog. The validator can then check
  routes, preload drift and context budgets mechanically, instead of searching
  agent files for skill names.
- Five agents grow by one preload each, which increases their initial
  context. The budget rules bound that growth.
- Headless dispatches will carry specialist guidance and skill context, which
  changes the prompt of every headless session. Runtime records gain fields
  through versioned changes, not by changing the meaning of version 1.
- A task that requires a security review can now stop a run as blocked or
  halted where it previously continued without the reviewer. Users of
  `quick` and `standard` modes may see more halted runs.
- Interactive and headless claims stay distinct in evidence: guidance
  supplied through the headless runtime is never reported as a native
  subagent invocation.

## Alternatives considered

- **A new `android-lead` or `toolkit-orchestrator` agent.** Rejected for this
  milestone. `feature-planner`, the `orchestrate` skill and the Python control
  plane already own planning and coordination; a third owner would overlap.
  Deferred until benchmarks show a need.
- **Domain-lead agents for implementation, review or build.** Rejected; they
  are logical task groups in a plan (DEC-08).
- **Preloading every relevant skill into every agent.** Rejected: it spends
  context on irrelevant skills. Selective conditional loading is used instead.
- **An agent per skill.** Rejected as agent proliferation without distinct
  responsibilities.
- **Custom frontmatter fields for handoffs.** Rejected: Claude Code ignores
  unknown fields, so routing would silently disappear. Handoffs go in a
  Markdown section validated against the catalog.
- **Decentralized handoffs, where a specialist hands control to the next.**
  Rejected: it would bypass leases, verification and approval. Handoffs are
  coordinator-mediated.
- **Native delegation inside headless sessions, or recursive delegation.**
  Rejected: the scheduler must see every execution unit.
- **A new orchestration framework, scheduler, run store or messaging layer.**
  Rejected: the existing control plane covers the need and the toolkit stays
  standard library only.
- **Delivering this in v0.2.0.** Rejected: preload changes alter runtime
  behaviour and the release candidate is frozen.
- **Counting skill-name mentions in agent files as coverage.** Rejected: it
  measures text, not a working route.

## Risks

- **Plugin preload may not resolve.** If case P3 shows that preloaded skill
  names do not resolve in an installed plugin, the five new preloads deliver
  nothing natively. ORCH-02 must fix the declaration or binding without adding
  ownership associations.
- **Context growth.** The thresholds are byte counts, not token counts; real
  context consumption is measured only in ORCH-06.
- **Contract compatibility.** Extending runtime, checkpoint and recording
  records risks breaking resume of runs created before the change. Versioned
  migrations and tests are required.
- **Projection drift.** Frontmatter and handoff sections can diverge from the
  catalog between pull requests; rules `AAT-STRUCT-129` and `AAT-STRUCT-135`
  are planned to catch this.
- **Security gate regressions.** DEC-13 interacts with budgets, modes, retries
  and resume; a missed path would let integration proceed without a required
  review. ORCH-04 carries the regression scenarios.
- **Serialized delivery.** Six dependent pull requests mean a delay in one
  holds back the rest. Correctness or security defects found during live
  validation are fixed before the affected issue is called complete.
- **Changing nested-delegation behaviour in Claude Code.** The one-layer and
  zero-layer limits are toolkit policy, so the design does not depend on what
  a given Claude Code version allows.

## Verification

This record is documentation. Its evidence level is structurally valid only:
the baseline counts come from a read-only script over the repository and the
static checks listed in
[features/orch-01-capability-integration-design.md](../features/orch-01-capability-integration-design.md).
Nothing in it was exercised in Claude or verified in Android.
