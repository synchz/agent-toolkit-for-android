# ORCH-05: Unified interactive coordination through the orchestrate skill

Feature record for issue
[#134](https://github.com/synchz/agent-toolkit-for-android/issues/134), the
fifth of six issues of the `v0.3.0` milestone, stacked on ORCH-04. Evidence
level: unit and stub-runtime integration tests, plus three live Claude Code
sessions with the toolkit as an installed plugin (see Tests and evidence).
Nothing here was verified on an Android build or device; see
[status.md](../status.md).

## Requirement

- Issue [#134](https://github.com/synchz/agent-toolkit-for-android/issues/134),
  "[ORCH-05] Deliver unified interactive orchestration through the existing
  coordinator skill", milestone `v0.3.0`, target `beta`, depends on ORCH-04.
- Decisions DEC-07, DEC-08, DEC-09 and DEC-10 of
  [ADR 002](../decisions/002-contract-driven-specialist-orchestration.md);
  requirements D02, D03, D04, D08, O01, O03 and O12; epics E04, E08, E13 and
  E23.
- Make the existing `orchestrate` skill the one interactive entry point for
  complex Android work, invoked as `/agent-toolkit-for-android:orchestrate`
  when installed as a plugin and `/orchestrate` in a project-local or manual
  install. Reuse `feature-planner` for decomposition, native read-only
  consultations for analysis and the existing `aat orchestrate` and
  `aat vibe` workflows for durable execution.
- Add no agent, no plugin command, no `aat` subcommand and no structural
  validator rule.

## Use cases

### Start a multi-layer feature without naming specialists

- Actor: a developer in Claude Code in an Android app repository with the
  plugin installed.
- Goal: add an offline-first task list with Room, Compose UI, sync and tests
  from one command.
- Flow: the developer types `/agent-toolkit-for-android:orchestrate` and the
  request. The session triages it as complex, inspects the project, shows
  the open business questions from `aat vibe preview` and waits for the
  answers, consults `feature-planner` for acceptance criteria and
  dependency-ordered tasks, selects `data-impl`, `ui-impl`,
  `unit-test-writer` and their skills, and says which it selected and why.
  It reports the result as advisory, with no AAT run started.

### Hand the plan to the control plane

- Actor: the same developer, once the plan is agreed.
- Goal: have the work implemented and verified durably.
- Flow: the session writes the orchestrator plan, with `specialist`,
  `skills` and `requiredReviews` per task, outside the project, checks the
  story with `aat refine`, and shows the `aat orchestrate --plan` or
  `aat vibe start --execute` command. It runs it only when the developer
  agrees, through the normal permission prompt. The run is scheduled,
  verified, checkpointed and recorded by the existing orchestrator; the
  session reports its run id and state from `aat orchestrate-status`.

### Ask a simple question

- Actor: a developer with a read-only question.
- Goal: an answer, without a plan or a run.
- Flow: the session triages the request as read-only, answers it directly
  or routes it to one skill with `aat fast-path`, consults no planner and
  starts no run.

## Acceptance criteria

1. A user can initiate complex work from one interactive entry point.
2. The user does not need to know or manually select specialist names.
3. The existing `feature-planner` supplies task decomposition and acceptance
   criteria.
4. Relevant advisory specialists are automatically recommended or consulted.
5. Native interactive specialists remain read-only and cannot recursively
   delegate.
6. Durable implementation and verification use the existing AAT control
   plane.
7. Simple read-only requests do not unnecessarily start orchestration runs.
8. Missing consequential business decisions remain subject to existing
   clarification gates.
9. Normal Claude Code permission prompts are respected.
10. Interactive advisory work is not falsely represented as a durable AAT
    execution run.
11. Installed-plugin invocation is tested using the namespaced command.
12. No new agent, CLI command or plugin command is introduced.

New structural validator IDs: none.

## What was implemented

- `.claude/skills/orchestrate/SKILL.md`: an Entry point section with both
  invocation forms; a Triage section that answers read-only requests
  directly or through `aat fast-path`, keeps one-layer changes in one skill,
  and treats any request spanning two or more layers as complex even when
  the fast path reports it eligible; an Interactive coordination section of
  eight steps (inspect, clarify with `aat vibe preview`, decompose with
  `feature-planner`, select specialists with the planner, `aat find` and the
  `## Handoffs` sections, consult read-only specialists one layer deep,
  prepare and check the plan with `aat refine`, hand off to
  `aat orchestrate` or `aat vibe start --execute` after the user agrees, and
  report); two stop conditions (an unanswered business question, an
  unsatisfiable mandatory security review); and a Report section that
  starts with the execution mode, `advisory`, `interactive edit` or
  `durable run`. The description now names the entry point. `allowed-tools`
  is unchanged: `Read Glob Grep`.
- `.claude/agents/feature-planner.md`: business questions kept apart from
  engineering assumptions and never answered by the planner; per task a
  `specialist`, at most two routed `skills`, `requiredReviews` for
  security-sensitive tasks and recommended read-only consultations; the plan
  fields named; a Specialists part in the output contract; two checklist
  lines. Tools, preloads and the `## Handoffs` section are unchanged.
- Tests: `InteractiveEntryPointCase` and `InteractiveCoordinationCase` in
  `scripts/test_specialist_workflows.py`; `InteractiveAdvisoryScenario` and
  `InteractiveHandoffScenario` in `scripts/test_vibe_acceptance.py`.
- Documentation: [orchestration.md](../orchestration.md#interactive-coordination),
  [vibe-mode.md](../vibe-mode.md#from-the-orchestrate-skill),
  [user-guide.md](../user-guide.md#add-a-feature-to-an-existing-app),
  [starter-prompts.md](../starter-prompts.md#3-adding-a-feature-to-an-existing-app),
  [plugin-commands.md](../plugin-commands.md),
  [compatibility.md](../compatibility.md#orch-05-interactive-coordination),
  [references.md](../references.md), [status.md](../status.md), this page
  and its row in [README.md](README.md), and one CHANGELOG line.
- `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json`,
  regenerated with `python3 scripts/aat.py security-audit --root .
  --write-manifests`.

No Python module under `scripts/` other than the two test modules changed,
and no schema changed.

How the criteria are met:

- Criterion 1: `test_the_installed_plugin_invocation_is_the_namespaced_skill`
  and the live cases I1 to I3.
- Criteria 2 and 4: `test_specialists_are_selected_from_the_registry_not_from_the_user`,
  `test_a_planner_shaped_plan_loads_and_binds_to_canonical_specialists`, and
  live case I3.
- Criterion 3: `test_the_steps_run_in_order_and_decomposition_is_the_feature_planner`,
  `test_the_feature_planner_supplies_tasks_criteria_and_specialists`, and
  live case I3.
- Criterion 5: `test_native_specialists_are_read_only_and_cannot_delegate`
  checks all 17 agent files, the skill's one-layer rule and the headless
  `Agent` and `Task` denial. The existing validator rules on agent tools
  (AAT-STRUCT-045, AAT-STRUCT-113 and AAT-STRUCT-121) still apply.
- Criterion 6: `test_durable_work_goes_to_the_existing_control_plane` and
  `InteractiveHandoffScenario`, where the planner-shaped task runs as one
  orchestrated run with `data-impl` guidance supplied through the headless
  prompt.
- Criterion 7: `test_a_simple_read_only_request_takes_one_route_without_a_run`,
  `InteractiveAdvisoryScenario` (the read-only steps leave the run store
  absent and the project unchanged), and live case I1.
- Criterion 8: `test_business_questions_stay_with_the_user` and
  `InteractiveAdvisoryScenario`, where `aat vibe preview` of the plan's
  example request is `waiting_for_input` with an `offline_and_sync`
  question; live case I2.
- Criterion 9: `test_the_skill_widens_no_permission`; live case I2, where
  every unapproved Bash call was denied and not retried.
- Criterion 10: `test_advisory_work_is_never_reported_as_a_run`; live cases
  I1 to I3 each labelled the result advisory and started no run.
- Criterion 11: live cases I1 to I3 used
  `/agent-toolkit-for-android:orchestrate` with the plugin installed.
- Criterion 12: `test_no_agent_plugin_command_or_cli_command_is_added` pins
  the 11 plugin commands, the 56 `aat` subcommands, the 16 manifest agents,
  17 agents and 47 skills.

### Review fix B140-01: the agreed plan survives the hand-off

- A plan may carry an `agreement` object: `questions` (answered business
  questions), `acceptanceCriteria` and `capabilities`. `load_plan` refuses
  an empty answer, an empty criteria list, an unknown key and a capability
  that no task is assigned. The run stores the agreement with the plan and
  adds it as a decision record to every session packet.
- `aat orchestrate --plan-sha256 <hex>` refuses a plan file whose SHA-256
  differs from the digest the user agreed to, before any run starts.
- The skill writes the agreement into the plan, shows the plan digest and
  hands the agreed plan only to `aat orchestrate` with that digest. It no
  longer offers `aat vibe start` for a plan agreed in the session, because
  Vibe Mode derives its own plan.
- Tests: `scripts.test_orchestrator.HandoffAgreementCase` and
  `test_the_handoff_preserves_the_agreed_plan` in
  `scripts.test_specialist_workflows`.

## Out of scope and known limits

- The coordination is a skill's instructions. Triage, specialist selection,
  the stop at open business questions and the report labels depend on the
  model following them. The unit tests check the instructions, the commands
  they name and the data they produce, not a model's behaviour; the live
  cases are three sessions, not a benchmark.
- No command converts a planner's output into an orchestrator plan; the
  session writes the plan file and `aat orchestrate` validates it when it
  loads.
- `aat fast-path` rates the plan's own example request ("... with Room
  persistence, Compose UI, synchronization and automated tests") as eligible
  for one skill, because the comma list names objects of one verb. The skill
  overrides that by its multi-layer rule; `scripts/fast_path.py` is
  unchanged.
- The one-layer limit relies on every toolkit agent having only `Read`,
  `Glob` and `Grep`. Claude Code itself allows nested subagents. A built-in
  or user agent outside the toolkit is not covered.
- The clarification for `aat orchestrate` plans is the session asking the
  user. Only `aat vibe` carries the clarification ledger into a run.
- When `aat vibe preview` cannot run, the skill gives no fallback; in live
  case I2 the session wrote its own questions and said so.

## Tests and evidence

Run on the working tree of `feat/orch-05-interactive-coordination` before
the commit, with Python 3.13.5. The results, with their exit codes, are in
the commit report; the full unittest list from
[CLAUDE.md](../../.claude/CLAUDE.md) was run in batches of at most four
modules per process.

- `python3 scripts/validate_toolkit.py` and `--format json`.
- `python3 scripts/aat.py security-audit --root . --format text`.
- `python3 scripts/check_feature_docs.py --base feat/orch-04-specialist-routing
  --head HEAD --branch feat/orch-05-interactive-coordination`, after the
  commit.

### Live installed-plugin cases

Run on 29 December 2026 on Claude Code 2.1.332 on Linux, model
`claude-opus-5-5`, before the commit, on a working tree whose
`.claude/skills/orchestrate/SKILL.md` has SHA-256
`d262e515a2b5c6ac1d04f359323bc1e451033bccb4863544e95c23e8fcdc6135` and
`.claude/agents/feature-planner.md` has SHA-256
`fe28153d08c87802f495a52cf9db9497bc16c16754beef89b9e115cb85f9b4d8`, the
same bytes as in the commit. The toolkit was installed from the local
marketplace, scope `local`, as plugin
`agent-toolkit-for-android@agent-toolkit-for-android`, version
`0.2.0-rc.1`, into a scratch consumer project with one `:app` module and one
commit, and uninstalled afterwards. Each case was one headless session,
`claude -p "/agent-toolkit-for-android:orchestrate <request>"` with
`--output-format stream-json --verbose`, the default permission mode and a
`--max-budget-usd` ceiling. Each exited 0. The session listed
`agent-toolkit-for-android:orchestrate` among its skills and slash commands.

| Case | Request | Observed | Cost (USD) |
|---|---|---|---|
| I1 | "Explain what the app module build file declares." | Triaged as read-only and answered directly from two file reads and `git ls-files`. No agent consulted, no plan, no `aat` run. The answer opened with "Mode: advisory" and said no AAT run was started | 0.25 |
| I2 | The plan's example request, with no other permission | Triaged as complex. Three Bash calls, including `aat inspect`, were denied by the permission check of the non-interactive session and not retried or worked around. The session stopped at clarification with business questions it did not answer, consulted no agent and started no run. Deviation: with `aat vibe preview` denied, it wrote its own questions and said they did not come from the preview | 0.29 |
| I3 | The same request with the product owner's answers in the prompt, and `aat inspect`, `find`, `fast-path`, `vibe preview`, `refine` and `show` allowed with `--allowedTools` | Ran `aat inspect`, `aat vibe preview` (three blocking questions, all covered by the answers) and five `aat find` calls, then started one subagent, `agent-toolkit-for-android:feature-planner`, with a packet saying it has no write paths and must not delegate. The subagent used only `Glob` and `Read` and started no agent. The session named the selected specialists and skills with reasons (`data-impl` with `room` and `offline-first`, `ui-impl`, `wiring-impl`, `unit-test-writer`, `ui-test-writer`, no security review because nothing touched a security boundary) and stopped on two business questions the planner raised. No plan file, no run, "Mode: advisory". Six Bash calls outside the allowed list were denied. It listed the skill `android-background-work` in its specialist table | 0.65 |

After every case the consumer project had no change (`git status
--porcelain` empty) and the default run store directory did not exist. The
raw session outputs are kept outside the repository.

Not observed live: a consultation of an advisory specialist other than the
planner, the plan file, `aat refine`, and the hand-off to `aat orchestrate`
or `aat vibe start`, because each session stopped earlier at an open
business question, as the skill requires.

Not run: `ruff check --no-cache .` (the pinned Ruff of [ci.md](../ci.md) is
not installed here), Python 3.11, the CI workflow, an interactive terminal
session with a person answering permission prompts, a durable hand-off with
`--runtime claude --live`, other Claude Code versions, the `user` and
`project` install scopes, a project-local `/orchestrate` install, and any
Android build or device.

Live attempts for B140-01, 29 December 2026, Claude Code 2.1.332, model
`claude-opus-5-5`, the plugin installed from the local marketplace with
scope `local` into a scratch project with one `:app` module and a stub
`gradlew`; the cached `SKILL.md`, `aat.py` and `orchestrator.py` had the
same SHA-256 as the fix commit. Two headless sessions of
`/agent-toolkit-for-android:orchestrate`, each with the answers, the
acceptance criterion and the user's approval in the prompt, exited 0
(cost 0.43 and 0.46 USD). Both ran `aat inspect`, `aat vibe preview` and
`aat find`, selected a specialist and skill, described a plan with an
`agreement` and showed the `aat orchestrate --plan-sha256 ...
--require-approval` command. Neither wrote the plan file: the write and
several Bash calls were denied by the non-interactive permission check, so
no durable run started and the scratch project was unchanged. The complete
live session with durable execution and result reporting was therefore not
achieved, and B140-01 stays incomplete on that point. The raw outputs are
kept outside the repository.

## Follow-ups

- ORCH-06: measure, over comparable runs, how often live sessions triage,
  select specialists and label results as the skill says, and run one
  durable hand-off with `--runtime claude --live`.
- Decide whether `aat fast-path` should escalate a comma list of layers
  ("Room persistence, Compose UI, synchronization and automated tests") as
  `multiple_tasks`.
- Give the skill an explicit fallback when `aat vibe preview` cannot run.
- Consider a read-only plan check command so that a plan can be validated
  without starting a run.
