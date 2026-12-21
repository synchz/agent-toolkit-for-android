# Business clarification

A run that is started with a business scope asks its open business questions
before any implementation starts, waits for the answers, and binds every
later artifact to the requirements those answers produced. It is implemented
in `scripts/clarification.py`, a workflow module that reads and writes no file,
and wired into `scripts/orchestrator.py` and `scripts/checkpoint.py`. The
record is `schemas/records/clarification.v1.schema.json`; see
[contracts.md](contracts.md).

## Scope

The scope is a plain dictionary:

| Key | Holds |
|---|---|
| `requirements` | `{id, text, acceptance_criteria, tasks}` |
| `epics` | `{id, title, text, stories}`; each story has `id`, `text`, `acceptance_criteria`, `requirement_ids` and `tasks` |
| `acceptance_criteria` | criteria for the whole scope |
| `out_of_scope` | exclusions of this release |
| `decisions` | authoritative decisions already made, `{category, text, question_ids}` |

`tasks` names the plan tasks that implement a requirement or story. A unit
with no `tasks` is treated as touching every task.

## Detection

`detect_questions` looks for material decisions the scope leaves open, in 13
categories: roles and permissions, business rules and invariants, state
transitions and failure states, validation and duplicate actions, offline and
sync, data ownership and retention, privacy and consent, authentication and
authorization, payments, notifications and background work, accessibility,
MVP boundaries, and acceptance criteria and edge cases.

- A capability that is mentioned without the rule that governs it raises a
  question, with no vague word needed: accounts without a sign-in or session
  rule, offline use without a conflict rule, reminders without a delivery
  rule, purchases without failure and refund rules, shared or exported data
  without ownership and retention, collected data without consent, submitted
  forms without validation and duplicate rules, stateful flows without
  failure and cancellation states.
- Words of a local app are read with their context. Sharing with other
  people, other devices or a remote copy anywhere in the sentence (with or to
  people, family, users or devices, from a friend's device, the share sheet,
  via an intent or email, send, upload, export, sync, back up or a backup) is
  always data sharing and raises the data
  ownership question. Otherwise "shared" followed by app state, a ViewModel,
  preferences, a flow, a repository or a database, or shared between screens
  (for example "shared Room-backed state"), is state inside the app. In a
  scope that keeps everything local ("stays local and offline",
  "offline-only", "stored only on the device", "no cloud", "no server
  storage"; a bare "no network" or "no backend" describes an app state, not
  where data is kept, and does not count) the bare adjective "shared" is
  not data sharing either, but sharing as a verb ("Users share photos") still
  raises the question. A timer is treated as in-app only when nothing in its
  sentence or the next one suggests it runs, alerts, sounds or persists
  outside the foreground app (for example notifies, rings, beeps, plays a
  sound, continues or keeps running, runs in the background, when the app
  closes, the phone locks or sleeps, or survives a reboot); otherwise it
  raises the background question. Reminders, alarms, notifications and background or scheduled work
  always raise it.
  "Order" used as a sequence (focus, navigation, traversal, sort, display or
  reading order, "in alphabetical order", "the order of the tabs") is not a
  purchase and raises neither the flow nor the duplicate question; "place an
  order", "order status", "change the order", "set the order quantity",
  "sort orders by date" and "orders" still do. Offline use raises no
  conflict question when the scope explicitly rules out a network, server,
  sync or INTERNET permission for the whole app ("no network or INTERNET
  permission", "no server, no sync") or keeps data on a single device, and
  names no sync, server, cloud, backend, API, network, upload, mirror,
  replica, Bluetooth, phone, tablet, watch, Wear OS, desktop, laptop, web
  app, browser, TV, companion app, nearby device, NFC, Wi-Fi or other device
  once those negations ("no companion app" included) are removed. "No sync"
  is not itself a sync mention, but "works without a network", "no network
  calls while editing", "no network, except for nightly backups", "no
  accounts" or "stays local and offline" alone does not rule out a later
  sync, and the question is still asked.
- Contradictory rules raise a `conflicting_requirement` question: use without
  an account against an account required for everything, device-only storage
  against mandatory server sync, different numbers for the same retention,
  timeout or limit, and the same action both allowed and refused.
- A scope with no exclusions, a unit with no acceptance criteria and a
  criterion with untestable wording raise structural questions. Missing edge
  cases and the accessibility target raise non-blocking questions.
- A stated rule anywhere in the scope, or a decision of the same category,
  closes the question. A complete scope yields no question.

Detection is rule based and deterministic. An optional `analyzer` callback
may add findings; they are normalized, rejected with a reason when malformed,
merged with a related question of the same category and source, and dropped
when a decision or a standing answer already covers them.

A `recommended_option` is a recommendation only. It never answers a question.

## Answers and attribution

The ledger names an allowlist of respondents. `owner:<id>` identities hold the
role `owner`; every other identity, for example `delegate:architect-review`,
holds the role `delegated_architect`, optionally limited to some categories.
An answer records `answered_by` and `respondent_role`, and the role must be
the respondent's true role, so a delegated answer is never shown as the
owner's. Identities that name the toolkit or an automated actor (`toolkit`,
`aat`, `worker`, `agent`, `orchestrator`, `system`, `auto`, `runtime`, `bot`,
`self`, `tool`, `vibe` and similar) are refused, in the allowlist and in an
answer, so no part of the toolkit can answer its own question. An identity is
refused when its kind is one of these words (`agent:x`), when its name is or
starts with the toolkit's full name (`tool:android-agent-toolkit`), or when
any part of its name, split on `.`, `_` or `-`, is one of them
(`delegate:auto-answer`, `architect:review-agent`, `owner:release-bot`). A
name that contains the toolkit's full name, or `agenttoolkit`, once `.`, `_`
and `-` are removed (`architect:AndroidAgentToolkit`,
`architect:agenttoolkit`) is refused too. Two exceptions describe an outside
person or team and are accepted: a descriptive word, `toolkit` or `tool`,
that is not the first part of a longer name (`architect:android-toolkit`,
`reviewer:mobile-toolkit`), and `self`, `tool` or `vibe` as only the first
part of a longer name (`owner:self-employed`, `architect:vibe-studio`,
`architect:tool-team`). As a kind or a whole name they are still refused.

`apply_answers` records a batch of answers, all or none. Each answer must name
the current requirement revision and digest; a stale one is refused. An empty
answer, or a value outside the options of a closed question, is refused.
Answering an answered question revises it; the earlier answer stays in the
history as superseded.

## Revision binding

The ledger carries `requirementRevision` and `requirementDigest`, the digest of
the scope and of every standing answer. Every answer and every requirement
change moves the revision on.

- Questions carry `requirement_revision` and `requirement_digest`.
- Task packets built by `packets.build(..., requirement=...)` carry
  `requirementRevision` and `requirementDigest`.
- Evidence is bound with `evidencecheck.bind`, which seals it again, and
  `evidencecheck.acceptance_problems(evidence, sha, requirement)` refuses a
  record of an older revision or another digest.

Each change returns an invalidation set with the tasks and criteria it
touches (`*` for all). Work for other tasks is carried forward to the new
revision with `carry_forward`; anything else is stale and satisfies no gate.

`revise_requirements` compares the new scope with the old one by requirement.
Questions about a changed requirement lose their standing (`invalidated` when
answered, `superseded` when open), the scope is checked again and new
questions are asked. Engineering defaults recorded with
`record_engineering_decision` must have `alters_product_behavior: false` and
may not name a category that has an open or answered question or a decision
in the scope, because the owner decides those; they are kept apart, never
answer a question and never change the digest.

## The gate in a run

`Orchestrator.start(..., clarification={"scope", "respondents", "policy",
"analyzer"})` opens the ledger and keeps it in the checkpoint.

- While a blocking question is open, no task that depends on it is dispatched
  and the run stops in `waiting_for_input`. A question with no affected task
  is scope-wide and blocks every task. Other tasks proceed only when the
  policy sets `allowPartialProgress` to true; by default nothing proceeds.
- The gate is checked when the ready tasks are chosen and again in the
  dispatch itself, together with the binding of the task packet.
- The wait survives a restart: the ledger is in the sealed checkpoint and
  `checkpoint.waiting_for_input` lists the open blocking questions. On load
  the ledger is refused when an answered question names a respondent outside
  the allowlist or in another role, when the requirement digest does not
  match the scope digest and the standing answers, or when the history is not
  numbered 1, 2, 3 in order.
- A blocked dispatch is refused before the task is started, so it leaves no
  running task, attempt or worktree behind.
- `Orchestrator.answer` records answers while no process drives the run;
  `resume` then continues. `revise_requirements` and
  `record_engineering_decision` work the same way.
- A change that invalidates accepted work, or the final result, moves the run
  to `replan_required`: approvals move to `invalidatedApproval`, and the work
  must be planned and verified again in a new run. `approve` refuses a final
  result that is not bound to the current requirements, and one whose bundle
  lacks the evidence of any check of the plan: every check is mandatory, and
  `verification_problems(ledger, evidence, criteria)` reports a criterion
  with no record as missing.

There is no command line entry yet; the functions are called from Python.

## Status

Structurally valid: unit and stub-runtime integration tests in
`scripts/test_clarification.py`, with record tests in
`scripts/test_contracts.py` and `scripts/test_checkpoint.py`. Not exercised in
a live session and not verified on an Android project.
