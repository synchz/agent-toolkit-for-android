"""Versioned records of the delivery loop and the rules that bind them.

The records are WorkItem, TaskSpec, Run, Evidence, Policy, Clarification,
RunEvent (one line of a run recording; see docs/recording-and-export.md),
VibePlan and RequirementsTraceability (the plan and the trace of a Vibe Mode
run; see docs/vibe-mode.md).
They are plain dictionaries. This module reads and writes nothing and imports only the
standard library, so any caller can use it: a command line, a CI job or a
service.

`shape_problems` checks one record on its own. The `check_*` functions check
records against each other and return a list of problem strings; an empty list
means no problem was found. Nothing here raises for bad data except
`transition`, which refuses an unlisted state change.
"""

from __future__ import annotations

import copy
import fnmatch
import hashlib
import json
import posixpath
import re

SCHEMA_VERSION = 1
KINDS = ("workitem", "taskspec", "run", "evidence", "policy", "clarification", "run-event",
         "vibe-plan", "requirements-traceability")
# Record kinds a coordinator may hand to a specialist agent as its input
# (docs/decisions/002, DEC-05). They are existing kinds, not new contracts; a
# run event is a recording line, never an input. catalog/agent-wiring.v1.json
# names them in each agent's `acceptedInputs`, and scripts/registry.py keeps a
# copy, HANDOFF_CONTRACT_TYPES, because toolkit scripts do not import this
# module; scripts/test_contracts.py asserts that the two agree.
HANDOFF_KINDS = ("workitem", "taskspec", "evidence", "policy", "clarification",
                 "vibe-plan", "requirements-traceability")

# Reviews a task may declare mandatory in its `requiredReviews` list
# (docs/decisions/002, DEC-13). A mandatory review cannot be removed by an
# execution mode, a budget or an unavailable reviewer. runtime.REQUIRED_REVIEWS
# maps each to the canonical specialist whose verdict satisfies it.
REQUIRED_REVIEW_ROLES = ("security-reviewer",)
VERDICTS = ("passed", "failed", "blocked", "skipped", "unavailable")
VERIFICATIONS = ("test", "manual")
CHECK_KINDS = ("automatic", "manual")

STATES = ("received", "refined", "ready", "designed", "planned", "running",
          "integrated", "verified", "in_review", "merged", "released",
          "observed", "closed", "needs_input", "blocked", "waiting_approval",
          "cancelled", "superseded", "failed", "waiting_for_input")
TERMINAL_STATES = ("closed", "cancelled", "superseded", "failed")
# Every non terminal state may also move to these.
ANYTIME = ("cancelled", "superseded", "failed", "needs_input", "blocked",
           "waiting_approval", "waiting_for_input")
FORWARD = {
    "received": ("refined",), "refined": ("ready",), "ready": ("designed",),
    "designed": ("planned",), "planned": ("running",),
    "running": ("integrated",), "integrated": ("verified", "running"),
    "verified": ("in_review",), "in_review": ("merged", "running"),
    "merged": ("released", "closed"), "released": ("observed",),
    "observed": ("closed",),
}
# A paused state returns to the work that was waiting.
RESUME_FROM = ("needs_input", "blocked", "waiting_approval", "waiting_for_input")

SHA256 = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA = re.compile(r"^[0-9a-f]{40}$")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
# `<kind>:<id>`, for example `owner:example` or `delegate:architect-review`.
RESPONDENT = re.compile(r"^[a-z][a-z0-9-]{0,31}:[A-Za-z0-9][A-Za-z0-9._-]{0,127}$")
UTC_TIMESTAMP = re.compile(r"^[0-9]{4}-[0-9]{2}-[0-9]{2}T[0-9]{2}:[0-9]{2}:[0-9]{2}"
                           r"(?:\.[0-9]{1,6})?Z$")

# Business clarification questions. See docs/clarification.md.
CLARIFICATION_CATEGORIES = (
    "user_roles_and_permissions", "business_rules_and_invariants",
    "state_transitions_and_failure_states", "validation_and_duplicate_actions",
    "offline_and_sync", "data_ownership_and_retention", "privacy_and_consent",
    "authentication_and_authorization", "payments_and_financial",
    "notifications_and_background", "accessibility_and_ui",
    "mvp_boundaries_and_out_of_scope", "acceptance_criteria_and_edge_cases")
AMBIGUITY_SOURCES = ("missing_requirement", "conflicting_requirement",
                     "underspecified_invariant", "semantic_gap", "edge_case_gap",
                     "scope_boundary_gap")
QUESTION_STATUSES = ("open", "answered", "invalidated", "superseded")
RESPONDENT_ROLES = ("owner", "delegated_architect")
# Fields that must hold a value once a question is answered, so an answer is
# always attributed to the person who gave it, in the role they hold.
ANSWERED_REQUIRED = ("answer", "answered_by", "respondent_role", "answer_timestamp",
                     "answer_revision")
# Run recording events. See docs/recording-and-export.md. Each event type
# names the stream file it is copied to besides the master log, or None.
RUN_EVENT_STREAMS = {
    "run_started": None, "run_resumed": None, "run_transition": None,
    "run_finished": None, "checkpoint_recovered": None, "recording_gap": None,
    "clarification_opened": "clarifications", "clarification_asked": "clarifications",
    "clarification_answered": "clarifications",
    "clarification_answer_superseded": "clarifications",
    "clarification_question_invalidated": "clarifications",
    "clarification_question_superseded": "clarifications",
    "clarification_answer_refused": "clarifications",
    "requirements_revised": "clarifications", "engineering_decision": "clarifications",
    "agent_dispatched": "agent_runs", "agent_completed": "agent_runs",
    "tool_call": "agent_runs",
    "verification_run": "verification_runs",
    "issue_raised": "issues_raised", "repair_attempt": "issues_raised",
    # Vibe Mode app runs (see docs/vibe-mode.md).
    "intake_recorded": None, "plan_created": None, "plan_invalidated": None,
    "orchestration_progress": None, "export_written": None,
}
RUN_EVENT_TYPES = tuple(RUN_EVENT_STREAMS)
EVENT_ID = re.compile(r"^EV-[0-9a-f]{24}$")
# A short lowercase outcome word such as `completed`, `failed` or `passed`.
OUTCOME = re.compile(r"^[a-z][a-z0-9_-]{0,63}$")
# Field names of a requirement binding on packets, tasks and evidence.
BINDING_KEYS = ("requirementRevision", "requirementDigest")

_STR, _INT, _BOOL = "str", "int", "bool"


def _ident(required=True):
    return {"type": _STR, "pattern": IDENT.pattern, "required": required}


# Field tables. They are the single source for shape checks and for the
# generated JSON schemas under schemas/.
FIELDS = {
    "workitem": {
        "id": _ident(), "source": {"type": _STR}, "sourceId": {"type": _STR},
        "revision": {"type": _INT, "min": 1},
        "scopeHash": {"type": _STR, "pattern": SHA256.pattern},
        "title": {"type": _STR},
        "criteria": {"type": "list", "item": {"type": "object", "fields": {
            "id": _ident(), "text": {"type": _STR},
            "verification": {"type": _STR, "enum": VERIFICATIONS}}}},
        "references": {"type": "list", "item": {"type": _STR}},
    },
    "taskspec": {
        "id": _ident(), "workItemId": _ident(),
        "workItemRevision": {"type": _INT, "min": 1},
        "scopeHash": {"type": _STR, "pattern": SHA256.pattern},
        "criteria": {"type": "list", "item": _ident()},
        "dependencies": {"type": "list", "item": _ident()},
        "allowedPaths": {"type": "list", "item": {"type": _STR}},
        "tools": {"type": "list", "item": {"type": _STR}},
        "budget": {"type": "object", "fields": {
            "maxSeconds": {"type": _INT, "min": 1},
            "maxCostUnits": {"type": _INT, "min": 0},
            "maxAttempts": {"type": _INT, "min": 1}}},
        "checks": {"type": "list", "item": {"type": "object", "fields": {
            "id": _ident(), "criterionId": _ident(),
            "command": {"type": _STR},
            "kind": {"type": _STR, "enum": CHECK_KINDS}}}},
    },
    "run": {
        "id": _ident(), "workItemId": _ident(),
        "state": {"type": _STR, "enum": STATES},
        "baseSha": {"type": _STR, "pattern": GIT_SHA.pattern},
        "headSha": {"type": _STR, "pattern": GIT_SHA.pattern},
        "model": {"type": _STR}, "policyVersion": {"type": _INT, "min": 1},
        "lease": {"type": "object", "fields": {
            "owner": {"type": _STR}, "token": {"type": _INT, "min": 0},
            "expiresAt": {"type": _STR}}},
        "attempts": {"type": _INT, "min": 0},
    },
    "evidence": {
        "id": _ident(), "runId": _ident(), "criterionId": _ident(),
        "command": {"type": _STR},
        "environment": {"type": "object", "fields": {
            "platform": {"type": _STR}, "toolchain": {"type": _STR}}},
        "startedAt": {"type": _STR}, "finishedAt": {"type": _STR},
        "exitCode": {"type": _INT},
        "executedTests": {"type": _INT, "min": 0},
        "artifactSha256": {"type": _STR, "pattern": SHA256.pattern},
        "revision": {"type": _STR, "pattern": GIT_SHA.pattern},
        "verdict": {"type": _STR, "enum": VERDICTS},
    },
    "policy": {
        "version": {"type": _INT, "min": 1},
        "forbiddenPaths": {"type": "list", "item": {"type": _STR}},
        "allowedTools": {"type": "list", "item": {"type": _STR}},
        "maxAttempts": {"type": _INT, "min": 1},
        "approvalRequiredFor": {"type": "list", "item": {"type": _STR}},
    },
}
FIELDS["clarification"] = {
    "question_id": _ident(), "run_id": _ident(),
    "requirement_ids": {"type": "list", "item": _ident()},
    "epic_id": dict(_ident(), nullable=True), "story_id": dict(_ident(), nullable=True),
    "requirement_revision": {"type": _INT, "min": 1},
    "requirement_digest": {"type": _STR, "pattern": SHA256.pattern},
    "category": {"type": _STR, "enum": CLARIFICATION_CATEGORIES},
    "source_of_ambiguity": {"type": _STR, "enum": AMBIGUITY_SOURCES},
    "question_text": {"type": _STR}, "reason": {"type": _STR}, "impact": {"type": _STR},
    "options": {"type": "list", "item": {"type": "union", "options": [
        {"type": _STR},
        {"type": "object", "fields": {"option_id": _ident(), "label": {"type": _STR}}}]}},
    "allow_custom_answer": {"type": _BOOL},
    "recommended_option": {
        "type": _STR, "nullable": True,
        "description": "A recommendation only. It is never an approved business answer "
                       "and never counts as one."},
    "blocking": {"type": _BOOL},
    "status": {"type": _STR, "enum": QUESTION_STATUSES},
    "authorized_respondent": {"type": _STR, "pattern": RESPONDENT.pattern},
    "respondent_role": {"type": _STR, "enum": RESPONDENT_ROLES, "nullable": True},
    "answered_by": {"type": _STR, "pattern": RESPONDENT.pattern, "nullable": True},
    "answer": {"type": "union", "nullable": True, "options": [
        {"type": _STR},
        {"type": "object", "fields": {"option_id": dict(_ident(), nullable=True),
                                      "text": {"type": _STR, "nullable": True}}}]},
    "answer_timestamp": {"type": _STR, "pattern": UTC_TIMESTAMP.pattern, "nullable": True},
    "answer_revision": {"type": _INT, "min": 1, "nullable": True},
    "affected_tasks": {"type": "list", "item": _ident()},
    "affected_verification_criteria": {"type": "list", "item": {"type": _STR}},
}
FIELDS["run-event"] = {
    "event_id": {"type": _STR, "pattern": EVENT_ID.pattern},
    "seq": {"type": _INT, "min": 1},
    "timestamp": {"type": _STR, "pattern": UTC_TIMESTAMP.pattern},
    "run_id": _ident(), "event_type": {"type": _STR, "enum": RUN_EVENT_TYPES},
    "actor": {"type": _STR, "pattern": RESPONDENT.pattern},
    "correlation_id": _ident(),
    "requirement_revision": {"type": _INT, "min": 1, "nullable": True},
    "task_id": dict(_ident(), nullable=True),
    "status": {"type": _STR, "pattern": OUTCOME.pattern, "nullable": True},
    "payload": {"type": "object",
                "description": "Structured detail of the event; open by design."},
    "artifact_refs": {"type": "list", "item": {"type": "object", "fields": {
        "name": {"type": _STR}, "sha256": {"type": _STR, "pattern": SHA256.pattern}}}},
    "availability_notes": {"type": "list", "item": {"type": "object", "fields": {
        "field": {"type": _STR}, "reason": {"type": _STR}}}},
    "prev_event_sha256": {"type": _STR, "pattern": SHA256.pattern, "nullable": True},
}
# Vibe Mode records. See docs/vibe-mode.md.
VIBE_PROJECT_MODES = ("new", "existing")
VIBE_PRESETS = ("quick", "standard", "thorough", "enterprise")
VIBE_TASK_KINDS = ("foundation", "logic", "ui")
VIBE_CRITERION_SOURCES = ("brief", "clarification", "engineering")
_IDENTS = {"type": "list", "item": _ident()}
_BINDING = {"requirementRevision": {"type": _INT, "min": 1},
            "requirementDigest": {"type": _STR, "pattern": SHA256.pattern}}
FIELDS["vibe-plan"] = dict({
    "kind": {"type": _STR, "enum": ("vibe-plan",)},
    "runId": _ident(), "planRevision": {"type": _INT, "min": 1},
    "projectMode": {"type": _STR, "enum": VIBE_PROJECT_MODES},
    "preset": {"type": _STR, "enum": VIBE_PRESETS},
    "title": {"type": _STR, "nullable": True},
    "createdAt": {"type": _STR, "pattern": UTC_TIMESTAMP.pattern},
    "epicOrder": _IDENTS,
    "epics": {"type": "list", "item": {"type": "object", "fields": {
        "id": _ident(), "title": {"type": _STR}, "theme": {"type": _STR},
        "requirementIds": _IDENTS, "dependsOn": _IDENTS, "storyIds": _IDENTS}}},
    "stories": {"type": "list", "item": {"type": "object", "fields": {
        "id": _ident(), "epicId": _ident(), "title": {"type": _STR},
        "requirementIds": _IDENTS, "taskIds": _IDENTS,
        "criteria": {"type": "list", "item": {"type": "object", "fields": {
            "id": _ident(), "text": {"type": _STR},
            "source": {"type": _STR, "enum": VIBE_CRITERION_SOURCES}}}}}}},
    "tasks": {"type": "list", "item": {"type": "object", "fields": {
        "id": _ident(), "epicId": _ident(), "storyId": _ident(), "title": {"type": _STR},
        "kind": {"type": _STR, "enum": VIBE_TASK_KINDS}, "dependencies": _IDENTS,
        "allowedPaths": {"type": "list", "item": {"type": _STR}},
        "checks": {"type": "list", "item": {"type": "object", "fields": {
            "criterionId": _ident(), "task": {"type": _STR}}}},
        "capabilities": {"type": "list", "item": {"type": "object", "fields": {
            "kind": {"type": _STR, "enum": ("skill", "agent")}, "id": _ident(),
            "name": {"type": _STR}, "invocation": {"type": _STR, "nullable": True}}}}}}},
}, **_BINDING)
FIELDS["requirements-traceability"] = dict({
    "kind": {"type": _STR, "enum": ("requirements-traceability",)},
    "runId": _ident(), "planRevision": {"type": _INT, "min": 1},
    "requirements": {"type": "list", "item": {"type": "object", "fields": {
        "id": _ident(), "text": {"type": _STR}, "mvp": {"type": _STR, "enum": ("in", "out")},
        "epicIds": _IDENTS, "storyIds": _IDENTS, "taskIds": _IDENTS,
        "checkIds": _IDENTS, "covered": {"type": _BOOL}}}},
    "links": {"type": "list", "item": {"type": "object", "fields": {
        "requirementId": _ident(), "epicId": _ident(), "storyId": _ident(),
        "taskId": _ident(), "checkId": dict(_ident(), nullable=True)}}},
    "checks": {"type": "list", "item": {"type": "object", "fields": {
        "id": _ident(), "taskId": _ident(), "criterionId": _ident(),
        "gradleTask": {"type": _STR}}}},
    "coverage": {"type": "object", "fields": {
        "requirements": {"type": _INT, "min": 0}, "covered": {"type": _INT, "min": 0},
        "uncovered": _IDENTS, "orphanTasks": _IDENTS, "tasksWithoutChecks": _IDENTS,
        "storiesWithoutTasks": _IDENTS}},
    "problems": {"type": "list", "item": {"type": _STR}},
}, **_BINDING)
# The name of the version field of each kind. Run events use snake case
# throughout, like the clarification fields, including their version.
VERSION_KEYS = {"run-event": "schema_version"}
FIELDS["policy"]["version"]["required"] = True
# Rules between fields of one record: when `field` has `value`, each of
# `require` must hold a value (not null). Shape checks and schemas use them.
CONDITIONS = {
    "clarification": [{"field": "status", "value": "answered", "require": ANSWERED_REQUIRED}],
}


def _type_ok(spec, value):
    kind = spec["type"]
    if kind == "union":
        return any(_type_ok(option, value) for option in spec["options"])
    if kind == _STR:
        return isinstance(value, str) and value != ""
    if kind == _INT:
        return isinstance(value, int) and not isinstance(value, bool)
    if kind == _BOOL:
        return isinstance(value, bool)
    if kind == "list":
        return isinstance(value, list)
    return isinstance(value, dict)


def _value_problems(spec, value, at):
    if value is None and spec.get("nullable"):
        return []
    if spec["type"] == "union":
        best = None
        for option in spec["options"]:
            if _type_ok(option, value):
                found = _value_problems(option, value, at)
                if not found:
                    return []
                best = best if best is not None else found
        return best if best is not None else [
            "%s: expected one of %s" % (at, ", ".join(o["type"] for o in spec["options"]))]
    if not _type_ok(spec, value):
        return ["%s: expected %s" % (at, spec["type"])]
    found = []
    if spec["type"] == _INT and "min" in spec and value < spec["min"]:
        found.append("%s: below %d" % (at, spec["min"]))
    if "enum" in spec and value not in spec["enum"]:
        found.append("%s: not one of %s" % (at, ", ".join(spec["enum"])))
    if "pattern" in spec and isinstance(value, str) \
            and not re.fullmatch(spec["pattern"], value):
        found.append("%s: does not match the required form" % at)
    if spec["type"] == "list":
        for index, item in enumerate(value):
            found += _value_problems(spec["item"], item, "%s[%d]" % (at, index))
    if spec["type"] == "object" and "fields" in spec:
        found += _object_problems(spec["fields"], value, at)
    return found


def field_problems(kind, name, value):
    """Problems of one field value of a record kind, checked on its own."""
    return _value_problems(FIELDS[kind][name], value, name)


def _object_problems(fields, record, at):
    found = []
    for name in sorted(set(record) - set(fields)):
        found.append("%s.%s: unknown field" % (at, name))
    for name, spec in fields.items():
        if name not in record:
            found.append("%s.%s: missing" % (at, name))
        else:
            found += _value_problems(spec, record[name], "%s.%s" % (at, name))
    return found


def shape_problems(kind, record):
    """Problems of one record, without looking at any other record."""
    if kind not in KINDS:
        return ["unknown record kind"]
    if not isinstance(record, dict):
        return ["record is not an object"]
    version_key = VERSION_KEYS.get(kind, "schemaVersion")
    body = {k: v for k, v in record.items() if k != version_key}
    found = []
    version = record.get(version_key)
    if version != SCHEMA_VERSION:
        found.append("%s: expected %d" % (version_key, SCHEMA_VERSION))
    found += _object_problems(FIELDS[kind], body, kind)
    for rule in CONDITIONS.get(kind, ()):
        if body.get(rule["field"]) == rule["value"]:
            found += ["%s.%s: required when %s is %s" % (kind, name, rule["field"], rule["value"])
                      for name in rule["require"] if body.get(name) is None]
    return found


def json_schema(kind):
    """The JSON Schema (draft 2020-12) generated from the field table."""
    def node(spec):
        if spec["type"] == "union":
            options = [node(o) for o in spec["options"]]
            if spec.get("nullable"):
                options.append({"type": "null"})
            return {"anyOf": options}
        kind_name = {_STR: "string", _INT: "integer", _BOOL: "boolean",
                     "list": "array", "object": "object"}[spec["type"]]
        out = {"type": [kind_name, "null"] if spec.get("nullable") else kind_name}
        if spec.get("description"):
            out["description"] = spec["description"]
        if spec["type"] == _STR:
            out["minLength"] = 1
        if "min" in spec:
            out["minimum"] = spec["min"]
        if "enum" in spec:
            out["enum"] = list(spec["enum"]) + ([None] if spec.get("nullable") else [])
        if "pattern" in spec:
            out["pattern"] = spec["pattern"]
        if spec["type"] == "list":
            out["items"] = node(spec["item"])
        if spec["type"] == "object" and "fields" in spec:
            out.update(body(spec["fields"]))
        return out

    def body(fields):
        return {"properties": {n: node(s) for n, s in fields.items()},
                "required": sorted(fields), "additionalProperties": False}

    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema",
              "title": "Agent Toolkit for Android %s record, version %d"
                       % (kind, SCHEMA_VERSION),
              "type": "object"}
    version_key = VERSION_KEYS.get(kind, "schemaVersion")
    schema.update(body(dict(FIELDS[kind], **{version_key: {
        "type": _INT, "min": SCHEMA_VERSION}})))
    schema["properties"][version_key]["const"] = SCHEMA_VERSION
    rules = CONDITIONS.get(kind)
    if rules:
        schema["allOf"] = [
            {"if": {"properties": {r["field"]: {"const": r["value"]}}, "required": [r["field"]]},
             "then": {"properties": {n: {"not": {"type": "null"}} for n in r["require"]}}}
            for r in rules]
    return schema


def requirement_binding(revision, digest):
    """The requirement binding a packet, task or evidence record carries."""
    return {BINDING_KEYS[0]: revision, BINDING_KEYS[1]: digest}


def requirement_binding_problems(record, expected, keys=BINDING_KEYS):
    """Why `record` is not bound to the `expected` requirement revision and digest.

    `expected` is a binding from `requirement_binding`. `keys` names the
    revision and digest fields of `record`; clarification records use
    `requirement_revision` and `requirement_digest`. A record with no binding,
    an older revision or another digest is stale and satisfies no gate. An
    empty list means the record is bound to the current requirements.
    """
    if not isinstance(record, dict):
        return ["record is missing"]
    revision_key, digest_key = keys
    revision, digest = record.get(revision_key), record.get(digest_key)
    want_revision, want_digest = expected[BINDING_KEYS[0]], expected[BINDING_KEYS[1]]
    if revision is None and digest is None:
        return ["record is not bound to a requirement revision"]
    found = []
    if not isinstance(revision, int) or isinstance(revision, bool) or revision < 1:
        found.append("requirement revision is not a positive integer")
    elif revision < want_revision:
        found.append("requirement revision %d is stale, current is %d"
                     % (revision, want_revision))
    elif revision != want_revision:
        found.append("requirement revision %d is unknown, current is %d"
                     % (revision, want_revision))
    if not (isinstance(digest, str) and SHA256.match(digest)):
        found.append("requirement digest is not a SHA-256 digest")
    elif digest != want_digest:
        found.append("requirement digest does not match the current requirements")
    return found


def scope_hash(title, criteria):
    """Hash of what the work item asks for: its title and criteria."""
    text = json.dumps({"title": title, "criteria": criteria}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def required_review_problems(value, writes=True):
    """Problems of a task's `requiredReviews` declaration. Empty means valid.

    The value is a list of distinct roles from `REQUIRED_REVIEW_ROLES`. A
    mandatory review reviews a patch, so a workflow that writes nothing
    (`writes` false) cannot declare one.
    """
    if not (isinstance(value, list) and all(isinstance(v, str) for v in value)):
        return ["requiredReviews must be a list of review roles"]
    unknown = sorted(set(value) - set(REQUIRED_REVIEW_ROLES))
    if unknown:
        return ["requiredReviews names %s; the supported mandatory review is %s"
                % (", ".join(unknown), ", ".join(REQUIRED_REVIEW_ROLES))]
    if len(set(value)) != len(value):
        return ["requiredReviews lists a review twice"]
    if value and not writes:
        return ["requiredReviews needs a writing workflow, which produces a patch to review"]
    return []


def task_paths(task):
    """The paths a task owns, as a new list.

    The contract field is `allowedPaths`. Older task dictionaries, such as
    those written by `refine.parse_task` before version 1 of the contract,
    used `paths`; it is read only when `allowedPaths` is absent. A task that
    gives both with different values is refused, so no path is silently lost.
    Each field, when given, must be a list of strings; anything else, such as
    null or a bare string, raises ValueError.
    """
    for key in ("allowedPaths", "paths"):
        if key in task and not (isinstance(task[key], list)
                                and all(isinstance(p, str) for p in task[key])):
            raise ValueError("task %s must be a list of strings" % key)
    if "allowedPaths" in task:
        paths = task["allowedPaths"]
        if "paths" in task and task["paths"] != paths:
            raise ValueError("task gives allowedPaths and paths with different values")
    else:
        paths = task.get("paths", [])
    return list(paths)


def path_problems(path):
    """Why an allowed path is unusable, or an empty list."""
    if not isinstance(path, str) or not path:
        return ["path is empty"]
    if path.startswith("/") or re.match(r"^[A-Za-z]:", path) or "\\" in path:
        return ["path is not relative and portable: %s" % path]
    if ".." in path.split("/") or posixpath.normpath(path).startswith(".."):
        return ["path leaves the repository: %s" % path]
    return []


def _matches(path, pattern):
    pattern = pattern.rstrip("/")
    return path == pattern or path.startswith(pattern + "/") \
        or fnmatch.fnmatchcase(path, pattern)


def check_workitem(item):
    """The scope hash must be the hash of the title and criteria."""
    found = shape_problems("workitem", item)
    if found:
        return found
    ids = [c["id"] for c in item["criteria"]]
    if not ids:
        found.append("criteria: at least one is required")
    if len(set(ids)) != len(ids):
        found.append("criteria: duplicate id")
    if item["scopeHash"] != scope_hash(item["title"], item["criteria"]):
        found.append("scopeHash: does not match the title and criteria")
    return found


def check_taskspec(task, item, policy=None):
    """Check a task against its work item, which must be the current revision."""
    found = shape_problems("taskspec", task)
    if found:
        return found
    if task["workItemId"] != item.get("id"):
        return ["workItemId: names a different work item"]
    if task["workItemRevision"] != item.get("revision"):
        found.append("workItemRevision: stale, current is %s" % item.get("revision"))
    if task["scopeHash"] != item.get("scopeHash"):
        found.append("scopeHash: does not match the work item")
    known = {c["id"]: c for c in item.get("criteria", [])}
    for criterion in task["criteria"]:
        if criterion not in known:
            found.append("criteria: unknown criterion %s" % criterion)
    checked = {c["criterionId"] for c in task["checks"]}
    for check in task["checks"]:
        if check["criterionId"] not in task["criteria"]:
            found.append("checks: %s covers a criterion outside this task" % check["id"])
        if check["kind"] == "automatic" and not check["command"].strip():
            found.append("checks: %s has no command" % check["id"])
    for criterion in task["criteria"]:
        if criterion in known and criterion not in checked:
            found.append("criteria: %s has no test or manual check" % criterion)
    if not task["allowedPaths"]:
        found.append("allowedPaths: at least one is required")
    for path in task["allowedPaths"]:
        found += ["allowedPaths: " + p for p in path_problems(path)]
        for forbidden in (policy or {}).get("forbiddenPaths", []):
            if not path_problems(path) and _matches(path.rstrip("/"), forbidden):
                found.append("allowedPaths: %s is forbidden by policy" % path)
    if task["id"] in task["dependencies"]:
        found.append("dependencies: a task cannot depend on itself")
    if policy:
        extra = set(task["tools"]) - set(policy.get("allowedTools", []))
        for tool in sorted(extra):
            found.append("tools: %s is not allowed by policy" % tool)
        if task["budget"]["maxAttempts"] > policy.get("maxAttempts", 10 ** 9):
            found.append("budget: maxAttempts exceeds policy")
    return found


def check_graph(tasks):
    """Unknown dependencies, cycles and overlapping owned paths of a task set."""
    found = []
    by_id = {t["id"]: t for t in tasks}
    if len(by_id) != len(tasks):
        found.append("graph: duplicate task id")
    for task in tasks:
        for dep in task["dependencies"]:
            if dep not in by_id:
                found.append("graph: %s depends on unknown task %s" % (task["id"], dep))
    state = {}

    def visit(node):
        state[node] = 1
        for dep in by_id[node]["dependencies"]:
            if dep not in by_id:
                continue
            if state.get(dep) == 1:
                found.append("graph: cycle through %s" % dep)
            elif dep not in state:
                visit(dep)
        state[node] = 2

    for node in sorted(by_id):
        if node not in state:
            visit(node)
    ordered = sorted(tasks, key=lambda t: t["id"])
    for index, first in enumerate(ordered):
        for second in ordered[index + 1:]:
            if _depends(first, second, by_id) or _depends(second, first, by_id):
                continue
            for a in first["allowedPaths"]:
                for b in second["allowedPaths"]:
                    if _matches(a, b) or _matches(b, a):
                        found.append("graph: %s and %s both own %s"
                                     % (first["id"], second["id"], a))
    return sorted(set(found))


def _depends(task, other, by_id, seen=None):
    seen = seen or set()
    for dep in task["dependencies"]:
        if dep == other["id"]:
            return True
        if dep in by_id and dep not in seen:
            seen.add(dep)
            if _depends(by_id[dep], other, by_id, seen):
                return True
    return False


# The last name of a build or lint task path (`:app:assembleDebug`,
# `:app:lintDebug`). Such a task writes no test results.
BUILD_TASK = re.compile(r"^(?:(?::[A-Za-z0-9_-]+)*:)?(?:assemble|lint)[A-Za-z0-9]*$")


def is_build_task(task):
    """Whether a Gradle task path names an assemble or lint task."""
    return isinstance(task, str) and BUILD_TASK.fullmatch(task) is not None


def command_task(command):
    """The task of a recorded `[prefix ...] ./gradlew <task>` command, or None."""
    if not isinstance(command, str):
        return None
    parts = command.split()
    if len(parts) < 2 or not parts[-2].endswith("gradlew"):
        return None
    return parts[-1]


def is_build_record(record):
    """Whether an evidence record is a build or lint record: its sealed
    `taskKind` is `build` and its own command runs an assemble or lint task.
    The command alone is never trusted."""
    return isinstance(record, dict) and record.get("taskKind") == "build" \
        and is_build_task(command_task(record.get("command")))


def check_evidence(task, evidence, tested_sha):
    """Is every criterion of the task proven at the tested revision?

    Only a passed verdict counts, and the record must agree with itself: an
    automatic check needs exit code 0 and at least one executed test, except
    that a build or lint record (`is_build_record`: sealed `taskKind` `build`
    and an assemble or lint command) needs none. A version 1 contract record
    has no `taskKind` field, so it always needs an executed test.
    Evidence from another revision never counts.
    """
    found = []
    kinds = {c["criterionId"]: c["kind"] for c in task["checks"]}
    for criterion in task["criteria"]:
        records = [e for e in evidence if e.get("criterionId") == criterion]
        good = False
        for record in records:
            if shape_problems("evidence", record):
                continue
            if record["revision"] != tested_sha or record["verdict"] != "passed":
                continue
            if kinds.get(criterion) == "automatic" and (
                    record["exitCode"] != 0 or record["executedTests"]
                    < (0 if is_build_record(record) else 1)):
                continue
            good = True
        if not good:
            found.append("evidence: %s is not proven at the tested revision" % criterion)
    return found


def transition(state, new_state):
    """Return `new_state` when the change is allowed, otherwise raise ValueError."""
    if state not in STATES or new_state not in STATES:
        raise ValueError("unknown state")
    if state in TERMINAL_STATES:
        raise ValueError("%s is final" % state)
    if new_state in ANYTIME or new_state in FORWARD.get(state, ()):
        return new_state
    if state in RESUME_FROM and new_state not in TERMINAL_STATES:
        return new_state
    raise ValueError("cannot go from %s to %s" % (state, new_state))


def migrate(kind, record):
    """Bring a record of an older version to the current one.

    Version 0 work items listed criteria as plain strings and carried no
    scope hash. The result is a new dictionary; the input is not changed.
    """
    if not isinstance(record, dict):
        raise ValueError("record is not an object")
    version = record.get("schemaVersion", 0)
    if version == SCHEMA_VERSION:
        return copy.deepcopy(record)
    if version != 0:
        raise ValueError("unsupported schemaVersion %r" % (version,))
    out = copy.deepcopy(record)
    out["schemaVersion"] = SCHEMA_VERSION
    if kind == "workitem":
        out["criteria"] = [
            {"id": "C%d" % (i + 1), "text": c, "verification": "test"}
            if isinstance(c, str) else c
            for i, c in enumerate(out.get("criteria", []))]
        out.setdefault("references", [])
        if isinstance(out.get("title"), str):
            out["scopeHash"] = scope_hash(out["title"], out["criteria"])
    return out
