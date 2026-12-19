"""Versioned records of the delivery loop and the rules that bind them.

The records are WorkItem, TaskSpec, Run, Evidence and Policy. They are plain
dictionaries. This module reads and writes nothing and imports only the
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
KINDS = ("workitem", "taskspec", "run", "evidence", "policy")

VERDICTS = ("passed", "failed", "blocked", "skipped", "unavailable")
VERIFICATIONS = ("test", "manual")
CHECK_KINDS = ("automatic", "manual")

STATES = ("received", "refined", "ready", "designed", "planned", "running",
          "integrated", "verified", "in_review", "merged", "released",
          "observed", "closed", "needs_input", "blocked", "waiting_approval",
          "cancelled", "superseded", "failed")
TERMINAL_STATES = ("closed", "cancelled", "superseded", "failed")
# Every non terminal state may also move to these.
ANYTIME = ("cancelled", "superseded", "failed", "needs_input", "blocked",
           "waiting_approval")
FORWARD = {
    "received": ("refined",), "refined": ("ready",), "ready": ("designed",),
    "designed": ("planned",), "planned": ("running",),
    "running": ("integrated",), "integrated": ("verified", "running"),
    "verified": ("in_review",), "in_review": ("merged", "running"),
    "merged": ("released", "closed"), "released": ("observed",),
    "observed": ("closed",),
}
# A paused state returns to the work that was waiting.
RESUME_FROM = ("needs_input", "blocked", "waiting_approval")

SHA256 = re.compile(r"^[0-9a-f]{64}$")
GIT_SHA = re.compile(r"^[0-9a-f]{40}$")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")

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
FIELDS["policy"]["version"]["required"] = True


def _type_ok(spec, value):
    kind = spec["type"]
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
    if not _type_ok(spec, value):
        return ["%s: expected %s" % (at, spec["type"])]
    found = []
    if spec["type"] == _INT and "min" in spec and value < spec["min"]:
        found.append("%s: below %d" % (at, spec["min"]))
    if "enum" in spec and value not in spec["enum"]:
        found.append("%s: not one of %s" % (at, ", ".join(spec["enum"])))
    if "pattern" in spec and isinstance(value, str) \
            and not re.match(spec["pattern"], value):
        found.append("%s: does not match the required form" % at)
    if spec["type"] == "list":
        for index, item in enumerate(value):
            found += _value_problems(spec["item"], item, "%s[%d]" % (at, index))
    if spec["type"] == "object":
        found += _object_problems(spec["fields"], value, at)
    return found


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
    body = {k: v for k, v in record.items() if k != "schemaVersion"}
    found = []
    if record.get("schemaVersion") != SCHEMA_VERSION:
        found.append("schemaVersion: expected %d" % SCHEMA_VERSION)
    return found + _object_problems(FIELDS[kind], body, kind)


def json_schema(kind):
    """The JSON Schema (draft 2020-12) generated from the field table."""
    def node(spec):
        kind_name = {_STR: "string", _INT: "integer", _BOOL: "boolean",
                     "list": "array", "object": "object"}[spec["type"]]
        out = {"type": kind_name}
        if spec["type"] == _STR:
            out["minLength"] = 1
        if "min" in spec:
            out["minimum"] = spec["min"]
        if "enum" in spec:
            out["enum"] = list(spec["enum"])
        if "pattern" in spec:
            out["pattern"] = spec["pattern"]
        if spec["type"] == "list":
            out["items"] = node(spec["item"])
        if spec["type"] == "object":
            out.update(body(spec["fields"]))
        return out

    def body(fields):
        return {"properties": {n: node(s) for n, s in fields.items()},
                "required": sorted(fields), "additionalProperties": False}

    schema = {"$schema": "https://json-schema.org/draft/2020-12/schema",
              "title": "Agent Toolkit for Android %s record, version %d"
                       % (kind, SCHEMA_VERSION),
              "type": "object"}
    schema.update(body(dict(FIELDS[kind], schemaVersion={
        "type": _INT, "min": SCHEMA_VERSION})))
    schema["properties"]["schemaVersion"]["const"] = SCHEMA_VERSION
    return schema


def scope_hash(title, criteria):
    """Hash of what the work item asks for: its title and criteria."""
    text = json.dumps({"title": title, "criteria": criteria}, sort_keys=True,
                      separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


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


def check_evidence(task, evidence, tested_sha):
    """Is every criterion of the task proven at the tested revision?

    Only a passed verdict counts, and the record must agree with itself: an
    automatic check needs exit code 0 and at least one executed test.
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
                    record["exitCode"] != 0 or record["executedTests"] < 1):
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
