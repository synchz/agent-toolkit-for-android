# Run recording and public-safe export

Every orchestrated run keeps a structured, append-only recording of what
happened, and `aat export-run` turns that private recording into a bundle that
can be shared. The recorder is `scripts/recorder.py` and the exporter is
`scripts/exporter.py`; both are workflow modules (see
[architecture.md](architecture.md)). The event record is
`schemas/records/run-event.v1.schema.json`; see [contracts.md](contracts.md).

## The private recording

The recording lives in `recording/` inside the run directory of the run store,
next to the checkpoint and outside the project. It is private: it keeps paths,
names and email addresses so that the person who ran the work can audit it.
Secret-like text is removed before anything is written (see
[Secrets](#secrets)).

| File | Holds |
|---|---|
| `events.jsonl` | The master log: one `run-event` record per line, in order |
| `clarifications.jsonl` | Questions asked, answers with the respondent and their role, refused answers, requirement revisions and engineering decisions |
| `agent-runs.jsonl` | Specialist dispatches (role, attempt, model, catalog capability, tools, task packet digest), completions (outcome, exit code, usage when reported, verdict, redacted summary) and observed tool calls |
| `verification-runs.jsonl` | Worker, independent and final verification runs (kind, Gradle command, verdict, exit code, executed tests, evidence digest) and reviews (security reviews are marked as such) |
| `issues-raised.jsonl` | Failures with their category and reason, repair attempts, budget stops, stale approvals, invalidated requirements and recording integrity problems, with any linked issue or pull request URLs |
| `run-summary.json` | Counts by event type, timeline bounds, requirement revisions, clarification, specialist and verification totals, failures and repair attempts per task, the final status and the SHA-256 of every log file |

The four stream files hold byte-for-byte copies of the master events of their
kind, with the same `seq`, so a stream can always be checked against the
master log.

### Events

Each line of `events.jsonl` has these fields:

| Field | Meaning |
|---|---|
| `schema_version` | `1` |
| `event_id` | `EV-` and 24 hex digits. Derived from the run and a key when the event has one, so a transition recorded again after a resume is recognized and skipped; otherwise derived from the run and `seq` |
| `seq` | 1, 2, 3 and so on with no gap |
| `timestamp` | ISO-8601 UTC time the event was recorded |
| `run_id` | The run |
| `event_type` | One of the types listed in `contracts.RUN_EVENT_STREAMS`. A Vibe Mode run also records `intake_recorded`, `plan_created`, `plan_invalidated`, `orchestration_progress` and `export_written` (see [vibe-mode.md](vibe-mode.md#recording-and-export)) |
| `actor` | `<kind>:<id>`: `orchestrator:main`, `specialist:<role>`, `verifier:<scope>`, `recorder:main`, `vibe:main` or `vibe:clarification` for a Vibe Mode run, or the respondent who answered a question, such as `owner:<id>` |
| `correlation_id` | Ties the events of one task attempt or one question together |
| `requirement_revision` | The requirement revision in force, or null for a run without a business scope |
| `task_id` | The task, or null |
| `status` | The outcome word, such as `completed`, `failed`, `passed`, `retry`, or null |
| `payload` | The structured detail of the event |
| `artifact_refs` | `{name, sha256}` of the run store artifacts the event produced, such as an accepted patch |
| `availability_notes` | `{field, reason}` for every value the source did not report |
| `prev_event_sha256` | SHA-256 of the canonical previous event, or null for the first |

Every `agent_dispatched` event, for the task role, the architect and each
reviewer, carries `capabilityBinding`: the execution role, the suggested,
selected and supplied specialist and skills, the SHA-256 of each supplied
asset, what was not supplied and why, the expected output kind and
`nativeSubagentInvoked` (always `false` for a headless session). A review's
`agent_dispatched` and `verification_run` events carry `mandatoryReview` and
the patch digest and revision it reviews. The guidance text itself is never
recorded. `run-summary.json` counts these claims apart under `capabilities`
(`suggested`, `selectedSpecialists`, `selectedSkills`,
`suppliedSpecialists`, `suppliedSkills`, `suppliedVia`, `notSupplied` and
`nativeSubagentInvoked`) and the mandatory review verdicts under
`mandatory_reviews`. A supplied specialist is a claim about the prompt, not
about how a model used it, and a guidance supplied through the headless
runtime is never counted as a native subagent invocation.

### What is never invented

A field that a runtime does not report is not filled with a guess or a zero.
The stub runtime reports no tokens, cost, latency or turns, so its completions
carry no such values and list `usage.tokens`, `usage.costUsd`,
`usage.seconds` and `usage.turns` in `availability_notes`. The `claude`
runtime reports them. Tool calls are observable only when the `claude`
runtime reads the verbose `stream-json` output, which `--stream-events` turns
on (see [cli.md](cli.md#orchestration)); otherwise every completion lists
`tool_calls` as not available.

Failed attempts are recorded like any other event: every failure, every
retry, every rejected verification and every refused answer is in the log and
counted in the summary. Nothing is dropped to make a run look better.

### Resume and crashes

The checkpoint saves a watermark of the recording, the last event `seq` and
the chain head, every time it is saved. When a run is resumed:

- the log may be ahead of the checkpoint (events written after the last
  save); they are kept, and an event with a key that is recorded again is
  skipped, so nothing is duplicated;
- a log that is behind the watermark, or whose event at the watermark is not
  the one the checkpoint saw, is reported as a `recording-integrity` issue;
- a checkpoint that was saved when the process stopped before its transition
  event was written is reported as a `recording_gap` event whose
  availability note says what is not known;
- a last line cut short by a crash is moved to `recording/quarantine/` and a
  `recording_gap` event says so.

A recording problem never stops a run. If the recording cannot be written the
run continues and the run state lists the problem under `recordingProblems`.
`Orchestrator(..., recording=False)` turns recording off.

### Integrity

`recorder.verify_recording` checks that every line has the `run-event` shape,
that `seq` has no gap, that event ids are unique, that the hash chain is
unbroken, that each stream holds exactly the master events of its kind in
order, and that the SHA-256 checksums in `run-summary.json` match the log
files. An edited, removed or reordered line is reported. The checks detect
accidental damage and casual editing; they are not a signature, and someone
who rewrites the whole log and summary consistently is not detected.

### Secrets

Payloads pass through `redaction.redact_structure` before they are written,
as the checkpoint does. If secret-like text still remains, the payload is
replaced by `{"withheld": true}` and an availability note says why.
Specialist summaries are also passed through the runtime redactor, which
replaces the project path.

## The public-safe export

```
aat export-run --out DIR [--store DIR] [--root PATH] [--username NAME]
    [--redact-value TEXT] [--redact-pattern REGEX] [--refresh-summary] RUN_ID
```

The command is local: it reads the run store and writes `DIR`, and it never
uploads anything or opens a network connection. `DIR` must be a new or empty
local directory outside the run store; `exporter.export_run` refuses one inside
the recording or inside any `private_roots` its caller names. A destination
that names a remote location, a URI such as `https://...`, `s3://...` or
`file://...`, an `scp`-style `host:path` or a network share such as
`//server/share`, is refused before anything is written
(`exporter.remote_target`). Publishing a bundle is a person's decision; see
[repository-boundaries.md](repository-boundaries.md#run-evidence). The options are described in
[cli.md](cli.md#run-export).

### Two layers

1. When the events were recorded, `redaction.redact_structure` removed
   secret-like text (see [Secrets](#secrets)).
2. The export runs `redaction.PublicRedactor` over every event, stream and
   the summary. It replaces, with `[REDACTED:<category>]`:

| Category | What |
|---|---|
| `secret` | Private keys, GitHub, Anthropic, OpenAI, AWS, Google API and Google OAuth, Slack and Figma tokens, Slack webhooks, JSON Web Tokens, bearer, basic, cookie and API key headers, credentials in URLs and assignments, sensitive environment variable values, any field whose name says it holds a credential, and the markers the first layer left |
| `path` | Local absolute paths (`/home/...`, `/Users/...`, `/workspace/...`, `/tmp/...`, Windows drive paths such as a user profile folder, `~/...`, `file://...`) and literal values that look like paths |
| `email` | Email addresses |
| `username` | The current OS user name, the names given with `--username`, and the id of a person's `<kind>:<id>` identity (`owner:<id>` becomes `owner:[REDACTED:username]`; toolkit actors such as `orchestrator:main` are kept). Every external respondent, any identity in a respondent field (`answered_by`, `authorized_respondent`) or in a `respondents` allowlist other than `owner:<id>`, and any other identity whose kind is not `owner`, `vibe` or a toolkit actor, is replaced as a whole, namespace included, by a `<REDACTED_RESPONDENT_<n>>` token. A respondent field value that is not a `<kind>:<id>` identity, such as one a refused answer recorded as typed, becomes `[REDACTED:username]`. The token is the same for the same identity in every file of one export, numbered in the order the identities first appear, and replaces the identity, and its id alone when the id is at least six characters with a separator or digit, in plain text as well |
| `private_id` | UUIDs, the host name, literal values given with `--redact-value`, and any field whose name says it identifies a session, cookie, user, account, device, installation, machine, host, serial number, IP address or email |
| `custom` | Text matching a `--redact-pattern` regular expression |

Relative project paths such as `app/src/main/` and public URLs are kept.

### The bundle

| File | Holds |
|---|---|
| `events.jsonl` and the four stream files | Redacted copies in the same order and with the same `seq`. Each event gains `redactions`: the number of values replaced and the JSON Pointers of fields emptied as a whole. Because of that key and the redaction, exported lines are not hash-chained and do not validate against the private `run-event.v1` schema |
| `run-summary.json` | The redacted summary. Its `integrity` section, the digests of the private files, is omitted, with the reason in the report |
| `case-study-summary.md` | A Markdown account built only from the redacted data: timeline, scope and clarifications, tasks and verification outcomes, failures and repairs, and metrics, with the fields the runtime did not report. A metric no session reported reads `not reported`, never `0`; one some sessions reported reads `<value> (from <N> of <M> sessions)` |
| `redaction-report.json` | Every rule applied with its count, totals per category, every omitted field with its JSON Pointer and reason, the number of pseudonymized respondents (`respondent_pseudonyms`), and the verification result |
| `export-manifest.json` | Schema version, source run id, export time, `"network": "none"`, the verification result and the SHA-256 and size of every other file |

### Fail closed

Before the bundle is put in place, every file, the report and the case study
included, is scanned again with `PublicRedactor.residual_findings`, both as
text and, for JSON files, string by string after decoding, and each JSON
document with `redaction.identity_findings`, which reports a respondent
field or `respondents` entry that is not a token or
`owner:[REDACTED:username]`, an identity field whose kind may name an outside
respondent, and any `<namespace>:[REDACTED:username]` value whose namespace is
not `owner`, `vibe` or a toolkit actor. `verify_export` runs the same checks
on a written bundle. If anything is
found, `ExportRedactionError` is raised, no data file and no manifest are
written, and only a failing `redaction-report.json` is left in `DIR`; it names
the file, category, rule, line and a fingerprint of each finding, never the
value. Each fingerprint is a SHA-256 prefix salted with a random salt made for
that export and never written, so a short value such as a user name cannot be
recovered by hashing guesses. `aat export-run` then exits 1.

`exporter.verify_export(DIR)` checks a finished bundle again: the manifest
lists exactly the bundle files, every checksum matches, no other file is
present and no residual private text is found.

### Limits

The patterns are heuristics. They miss secret formats and personal data they
do not know, such as a person's name in free text that is not a user name
given to the exporter, and they can replace text that only looks private.
Review a bundle before publishing it, and add `--username`,
`--redact-value` and `--redact-pattern` for anything specific to your
project.

## Tests

`scripts/test_recorder.py` covers the event schema, the append-only sequence
and chain, deduplication across reopening and resume, crash and gap
handling, tamper detection, the summary, the orchestrator wiring with the
stub runtime and the stream-json parsing of the `claude` runtime.
`scripts/test_exporter.py` covers each redaction category, the fail-closed
scan, the report, the manifest, the case study, `aat export-run` and an
export of a real stub-runtime run. `scripts/test_vibe_acceptance.py` runs
both with Vibe Mode and the orchestrator end to end, including refused remote
and traversal export targets. None was exercised in a live session;
see [status.md](status.md).
