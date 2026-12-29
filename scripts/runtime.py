"""Execution runtimes, operating modes and budgets for the orchestrator.

The control plane talks to a model runtime through one call,
`runtime.invoke(request) -> response`. A request is a plain dictionary built by
`make_request`: who is asked (`role`), about which task, at which attempt,
lease token and base revision, with which task packet, tools and allowed
paths, in which working directory, under which time and cost limits. A
response is a plain dictionary checked by `response_problems` and
`stale_reasons`; it echoes the identity of its request so the caller can
refuse an answer that arrives for a lease, attempt or base it no longer holds.

Two runtimes are provided:

- `StubRuntime` answers from a script. It needs no network and no model and
  is what the tests and `--runtime stub` use. It mimics the permission rules
  of a real session: a write outside the granted paths is denied, not made.
- `ClaudeCodeRuntime` runs `claude -p` once per request with a fixed argument
  array: the built-in tools of the role, write rules scoped to the task's
  allowed paths, a permission mode that denies anything not pre-approved, no
  MCP server, no session persistence and a dollar ceiling. No permission
  bypass argument can be built. Its output is parsed as untrusted JSON and
  kept only as a bounded, redacted summary and a digest of the raw text.
  With `stream_events=True` (off by default) it asks for the verbose
  `stream-json` output instead and also reports the tool calls the session
  made, with their outcome, under `observed`, for the run recording. Without
  it tool calls are not observable, and the recording says so.

Each runtime names the usage fields it really reports in `observes`; the
stub reports none, so a recording never presents a stub's zero tokens, cost or
latency as a measurement.

Modes (`MODES`) set the specialist roster, concurrency, retry limit and hard
budget ceilings. `allocate` decides which specialists a plan gets, and drops
optional ones, cheapest loss first, when the estimate would not fit the call
ceiling. A review a task declares in `requiredReviews` (`REQUIRED_REVIEWS`,
docs/decisions/002, DEC-13) is mandatory: no mode removes it, it is counted in
the estimate, it is never dropped, and `allocate` reports when the call
ceiling cannot hold it. `review_gate_problems` says why the recorded verdicts
of a task do not satisfy its mandatory reviews for the current patch digest
and revision. `Budget` charges usage and refuses a dispatch that would cross a
ceiling.

The execution role of a request (`ROLES`) is its authority: tools, write
rules and verification obligations. The canonical specialist and skill
context a request carries under `capabilityBinding`, with the guidance text
under `guidance`, only add Android context to the prompt; they never change
the tools, the permission rules or the denied tools of the session. A
session given guidance this way is a headless session, not a native subagent
invocation, and its binding says so.

Only the standard library is used. Processes are started only by
`ClaudeCodeRuntime`, through a runner that tests replace.
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
import signal
import subprocess
import time
from pathlib import Path

SCHEMA_VERSION = 1

READ_ONLY_TOOLS = ("Read", "Grep", "Glob")
WRITE_TOOLS = ("Edit", "Write")
# Tools a specialist never gets: they run commands, reach the network or
# start other agents. Verification is run by the orchestrator, not the model.
DENIED_TOOLS = ("Bash", "WebFetch", "WebSearch", "Agent", "Task", "NotebookEdit")
FORBIDDEN_ARGUMENTS = ("--dangerously-skip-permissions",
                       "--allow-dangerously-skip-permissions", "bypassPermissions")
# A mode in which anything not pre-approved by --allowedTools is denied
# without a prompt.
PERMISSION_MODE = "dontAsk"
# --restricted ignores user, project and local settings files (so no broader
# allow rule from them applies), confines the file tools to the working
# directory and refuses bypassPermissions. Probed with Claude Code 2.1.332; see
# docs/verification/live-orchestration.md.
ISOLATION_FLAGS = ("--strict-mcp-config", "--restricted", "--no-session-persistence")
# Variables that tie a process to a running Claude Code session. A specialist
# is a session of its own, so they are not passed on.
PARENT_SESSION_PREFIXES = ("CLAUDECODE", "CLAUDE_CODE_SESSION", "CLAUDE_CODE_MESSAGING",
                           "CLAUDE_CODE_CHILD", "CLAUDE_PID")
DEFAULT_MODEL = "sonnet"

COMPLETED, FAILED, TIMEOUT = "completed", "failed", "timeout"
PERMISSION_DENIED, BLOCKED, ERROR = "permission_denied", "blocked", "error"
RESPONSE_STATUSES = (COMPLETED, FAILED, TIMEOUT, PERMISSION_DENIED, BLOCKED, ERROR)
APPROVE, CHANGES_REQUESTED = "approve", "changes_requested"

MAX_SUMMARY_CHARS = 2000
MAX_OUTPUT_BYTES = 4 * 1024 * 1024

# Roles. `writes` decides the tool set; `capability` names the canonical
# specialist whose guidance the role receives when no other one is selected;
# `outputKinds` are the specialist output kinds (catalog/agent-wiring.v1.json)
# the role can produce, so a specialist is selected only for a role that can
# return its kind of result. The first output kind is the role's own.
ROLES = {
    "explainer": {"writes": False, "capability": "android-architect",
                  "outputKinds": ("architecture-decision", "build-diagnosis",
                                  "migration-plan", "release-readiness", "review-findings",
                                  "task-plan", "test-strategy"),
                  "instructions": "Explain the requested part of the project. Read files "
                                  "only. Cite the files you read."},
    "architect": {"writes": False, "capability": "android-architect",
                  "outputKinds": ("architecture-decision", "migration-plan", "task-plan"),
                  "instructions": "Review the plan against the project structure. Read "
                                  "files only. List constraints the implementers must keep: "
                                  "module boundaries, dependency direction, shared files."},
    "implementer": {"writes": True, "capability": "android-developer",
                    "outputKinds": ("implementation-result", "fix-proposal", "test-proposal"),
                    "instructions": "Make the change the task asks for. Edit only files "
                                    "under the allowed paths. Do not run commands; the "
                                    "orchestrator builds and tests your change."},
    "reviewer": {"writes": False, "capability": "android-reviewer",
                 "outputKinds": ("review-findings",),
                 "instructions": "Review the change in this checkout against the task. "
                                 "Read files only. Answer approve or changes_requested."},
    "security-reviewer": {"writes": False, "capability": "android-security-reviewer",
                          "outputKinds": ("security-verdict",),
                          "instructions": "Review the change for security problems: "
                                          "exported components, permissions, secrets, "
                                          "network security. Read files only. Answer "
                                          "approve or changes_requested."},
}

# Paths that make a task security sensitive.
SECURITY_PATTERNS = ("AndroidManifest.xml", "network_security_config", "proguard",
                     "/security/", "keystore", ".jks")

MODES = {
    "quick": {
        "roster": ("implementer",), "concurrency": 1, "maxAttempts": 1,
        "independentReview": False,
        "budget": {"maxCalls": 6, "maxSeconds": 900, "maxCostUsd": 1.0,
                   "maxTokens": 400000},
        "session": {"timeoutSeconds": 300, "budgetUsd": 0.5}},
    "standard": {
        "roster": ("implementer", "reviewer"), "concurrency": 2, "maxAttempts": 2,
        "independentReview": True,
        "budget": {"maxCalls": 20, "maxSeconds": 1800, "maxCostUsd": 3.0,
                   "maxTokens": 1500000},
        "session": {"timeoutSeconds": 420, "budgetUsd": 0.75}},
    "thorough": {
        "roster": ("architect", "implementer", "reviewer"), "concurrency": 3,
        "maxAttempts": 3, "independentReview": True,
        "budget": {"maxCalls": 40, "maxSeconds": 3600, "maxCostUsd": 8.0,
                   "maxTokens": 4000000},
        "session": {"timeoutSeconds": 600, "budgetUsd": 1.0}},
    "enterprise": {
        "roster": ("architect", "implementer", "reviewer", "security-reviewer"),
        "concurrency": 4, "maxAttempts": 3, "independentReview": True,
        "budget": {"maxCalls": 80, "maxSeconds": 7200, "maxCostUsd": 20.0,
                   "maxTokens": 10000000},
        "session": {"timeoutSeconds": 900, "budgetUsd": 1.5}},
}
BUDGET_KEYS = ("maxCalls", "maxSeconds", "maxCostUsd", "maxTokens")

# Workflows. A writing workflow runs implementers in isolated worktrees and
# verifies their patches; a reading one runs a read-only role per task.
WORKFLOWS = {
    "feature": {"writes": True, "taskRole": "implementer"},
    "defect-fix": {"writes": True, "taskRole": "implementer"},
    "start-app": {"writes": True, "taskRole": "implementer"},
    "explain": {"writes": False, "taskRole": "explainer"},
    "pr-review": {"writes": False, "taskRole": "reviewer"},
}
# Optional roles are dropped in this order when the estimate does not fit.
DROP_ORDER = ("security-reviewer", "architect", "reviewer")
# Reviews a task may declare mandatory in `requiredReviews`, with the
# canonical specialist whose verdict satisfies each (DEC-13).
REQUIRED_REVIEWS = {"security-reviewer": "android-security-reviewer"}
# How guidance reaches a headless session. It is never a native subagent.
SUPPLIED_VIA = "headless-prompt"


# Modes and budgets

def mode_settings(mode, overrides=None):
    """A copy of the settings of `mode` with budget `overrides` applied.

    `overrides` may set any of `BUDGET_KEYS` and `concurrency`; a value of None
    keeps the mode's own. Raises ValueError for an unknown mode or a value
    below its minimum.
    """
    if mode not in MODES:
        raise ValueError("unknown mode")
    settings = json.loads(json.dumps(MODES[mode]))
    settings["roster"] = list(settings["roster"])
    for key, value in (overrides or {}).items():
        if value is None:
            continue
        if key == "concurrency":
            if not isinstance(value, int) or value < 1:
                raise ValueError("concurrency must be at least 1")
            settings["concurrency"] = value
        elif key == "maxAttempts":
            if not isinstance(value, int) or value < 1:
                raise ValueError("maxAttempts must be at least 1")
            settings["maxAttempts"] = value
        elif key in BUDGET_KEYS:
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise ValueError("%s must be positive" % key)
            settings["budget"][key] = value
        else:
            raise ValueError("unknown budget key")
    return settings


class Budget:
    """Ceilings and usage. A dispatch that would cross a ceiling is refused."""

    def __init__(self, limits, used=None):
        self.limits = {k: limits[k] for k in BUDGET_KEYS}
        used = used or {}
        self.used = {"calls": int(used.get("calls", 0)),
                     "seconds": float(used.get("seconds", 0.0)),
                     "costUsd": float(used.get("costUsd", 0.0)),
                     "tokens": int(used.get("tokens", 0))}

    def to_dict(self):
        return {"limits": dict(self.limits),
                "used": dict(self.used, seconds=round(self.used["seconds"], 3),
                             costUsd=round(self.used["costUsd"], 6))}

    @classmethod
    def from_dict(cls, data):
        return cls(data["limits"], data.get("used"))

    def charge(self, usage):
        usage = usage or {}
        self.used["calls"] += int(usage.get("calls", 0) or 0)
        self.used["costUsd"] += float(usage.get("costUsd", 0.0) or 0.0)
        self.used["tokens"] += int(usage.get("tokens", 0) or 0)

    def add_seconds(self, seconds):
        self.used["seconds"] += max(0.0, float(seconds))

    def dispatch_refusal(self, calls=1):
        """The ceiling a dispatch of `calls` more calls would cross, or None."""
        if self.used["calls"] + calls > self.limits["maxCalls"]:
            return "calls"
        if self.used["seconds"] >= self.limits["maxSeconds"]:
            return "seconds"
        if self.used["costUsd"] >= self.limits["maxCostUsd"]:
            return "cost"
        if self.used["tokens"] >= self.limits["maxTokens"]:
            return "tokens"
        return None

    def remaining_usd(self):
        return max(0.0, self.limits["maxCostUsd"] - self.used["costUsd"])


def _security_sensitive(paths):
    return any(p in path for path in paths for p in SECURITY_PATTERNS)


def required_reviews(task):
    """The mandatory review roles a task declares, in `REQUIRED_REVIEWS` order."""
    declared = task.get("requiredReviews") or []
    return [role for role in REQUIRED_REVIEWS if role in declared]


def allocate(mode_config, workflow, tasks):
    """Which specialists run, and why, within the mode's call ceiling.

    Returns `{"runRoles", "taskRoles", "estimatedCalls", "dropped"}`, and, when
    a task declares mandatory reviews, `"mandatory"` (task id to its mandatory
    roles), `"mandatoryCalls"` (the task role and the mandatory reviews of every
    task) and `"insufficient"` (null, or why the call ceiling cannot hold the
    mandatory calls). The task role of the workflow and every mandatory review
    are never dropped, whatever the mode's roster holds. Every other role is
    optional and is dropped in `DROP_ORDER` while the estimate exceeds
    `maxCalls`, each drop named in `dropped` so the downgrade is disclosed.
    """
    if workflow not in WORKFLOWS:
        raise ValueError("unknown workflow")
    roster = list(mode_config["roster"])
    flow = WORKFLOWS[workflow]
    task_role = flow["taskRole"]
    dropped = []
    mandatory = {task["id"]: required_reviews(task) for task in tasks
                 if flow["writes"] and required_reviews(task)}

    def plan():
        run_roles = ["architect"] if "architect" in roster and flow["writes"] else []
        per_task = {}
        for task in tasks:
            roles = [task_role]
            required = mandatory.get(task["id"], [])
            if flow["writes"] and "reviewer" in roster:
                roles.append("reviewer")
            if flow["writes"] and ("security-reviewer" in required or (
                    "security-reviewer" in roster
                    and _security_sensitive(task.get("allowedPaths", [])))):
                roles.append("security-reviewer")
            per_task[task["id"]] = roles
        calls = len(run_roles) + sum(len(r) for r in per_task.values())
        return run_roles, per_task, calls

    run_roles, per_task, calls = plan()
    for role in DROP_ORDER:
        if calls <= mode_config["budget"]["maxCalls"]:
            break
        if role in roster and role != task_role:
            roster.remove(role)
            entry = {"role": role, "reason": "estimated calls exceed maxCalls"}
            kept = sorted(t for t, roles in mandatory.items() if role in roles)
            if kept:
                entry["retainedFor"] = kept
            dropped.append(entry)
            run_roles, per_task, calls = plan()
    result = {"runRoles": run_roles, "taskRoles": per_task, "estimatedCalls": calls,
              "dropped": dropped}
    if mandatory:
        needed = len(tasks) + sum(len(r) for r in mandatory.values())
        limit = mode_config["budget"]["maxCalls"]
        result.update(mandatory=mandatory, mandatoryCalls=needed, insufficient=None)
        if needed > limit:
            result["insufficient"] = (
                "the mandatory reviews need %d calls with their tasks and maxCalls is %d"
                % (needed, limit))
    return result


def review_gate_problems(required, verdicts, patch_sha256, revision):
    """Why the verdicts do not satisfy the mandatory reviews. Empty means satisfied.

    `verdicts` maps a review role to the verdict recorded for it. A verdict
    counts only when it approves, names the exact `patch_sha256` and
    `revision`, came from an independent read-only session in that role and
    was given the canonical specialist of the review. A failed, blocked,
    unavailable, stale or missing review leaves the gate closed.
    """
    found = []
    for role in required:
        verdict = (verdicts or {}).get(role)
        label = "the mandatory %s review" % role
        if not isinstance(verdict, dict):
            found.append("%s has no verdict" % label)
            continue
        if verdict.get("verdict") != APPROVE:
            found.append("%s did not approve (%s)" % (label, verdict.get("verdict")))
            continue
        if verdict.get("patchSha256") != patch_sha256:
            found.append("%s is stale: it names another patch digest" % label)
        if verdict.get("revision") != revision:
            found.append("%s is stale: it names another revision" % label)
        if verdict.get("independent") is not True:
            found.append("%s was not an independent read-only session" % label)
        if verdict.get("specialist") != REQUIRED_REVIEWS.get(role) \
                or not isinstance(verdict.get("specialistSha256"), str):
            found.append("%s was not given the canonical %s guidance"
                         % (label, REQUIRED_REVIEWS.get(role)))
    return found


# Requests and responses

def tools_for(role):
    """The built-in tools a role may use: read-only unless the role writes."""
    if role not in ROLES:
        raise ValueError("unknown role")
    return list(READ_ONLY_TOOLS) + (list(WRITE_TOOLS) if ROLES[role]["writes"] else [])


def write_rules(allowed_paths):
    """Permission rules that allow Edit and Write under the allowed paths only.

    A path ending in "/" is a directory; a path with a wildcard is kept; any
    other path is allowed as a file and as a directory.
    """
    rules = []
    for path in allowed_paths:
        if any(c in path for c in "*?["):
            patterns = [path]
        elif path.endswith("/"):
            patterns = [path + "**"]
        else:
            patterns = [path, path + "/**"]
        for tool in WRITE_TOOLS:
            rules += ["%s(%s)" % (tool, p) for p in patterns]
    return rules


def path_allowed(path, allowed_paths):
    """Whether a relative path is under one of the allowed paths."""
    while path.startswith("./"):
        path = path[2:]
    for allowed in allowed_paths:
        bare = allowed.rstrip("/")
        if path == bare or path.startswith(bare + "/"):
            return True
        if any(c in bare for c in "*?[") and fnmatch.fnmatchcase(path, bare):
            return True
    return False


def make_request(*, run_id, task_id, role, attempt, lease_token, base_revision, packet,
                 cwd, allowed_paths, timeout_seconds, budget_usd, model=None, binding=None,
                 guidance=None):
    """One request. `binding` records the specialist and skill context and
    `guidance` holds their text ({kind, name, sha256, text}); neither changes
    the tools or permission rules, which come from the role alone."""
    if role not in ROLES:
        raise ValueError("unknown role")
    writes = ROLES[role]["writes"]
    request = {"schemaVersion": SCHEMA_VERSION, "runId": run_id, "taskId": task_id,
               "role": role, "attempt": attempt, "leaseToken": lease_token,
               "baseRevision": base_revision, "packet": packet, "cwd": str(cwd),
               "allowedPaths": list(allowed_paths), "writes": writes,
               "tools": tools_for(role),
               "permissionRules": write_rules(allowed_paths) if writes else [],
               "timeoutSeconds": timeout_seconds, "budgetUsd": round(float(budget_usd), 2),
               "model": model or DEFAULT_MODEL}
    if binding is not None:
        request["capabilityBinding"] = binding
    if guidance:
        request["guidance"] = [{k: item[k] for k in ("kind", "name", "sha256", "text")}
                               for item in guidance]
    return request


def _identity(request):
    return {k: request[k] for k in ("runId", "taskId", "role", "attempt", "leaseToken",
                                    "baseRevision")}


def empty_usage():
    return {"calls": 1, "costUsd": 0.0, "tokens": 0, "seconds": 0.0, "turns": 0}


def response_problems(response):
    """Shape problems of a response. Empty means it can be read."""
    if not isinstance(response, dict):
        return ["response is not an object"]
    found = []
    if response.get("status") not in RESPONSE_STATUSES:
        found.append("status is not a known value")
    for key in ("runId", "taskId", "role", "baseRevision"):
        if not isinstance(response.get(key), str):
            found.append("%s is missing" % key)
    for key in ("attempt", "leaseToken"):
        if not isinstance(response.get(key), int) or isinstance(response.get(key), bool):
            found.append("%s is missing" % key)
    if not isinstance(response.get("usage"), dict):
        found.append("usage is missing")
    return found


def stale_reasons(response, expected):
    """Why a response is not for the lease the caller holds now. Empty means current.

    `expected` has the `runId`, `taskId`, `role`, `attempt`, `leaseToken` and
    `baseRevision` the caller holds. A response for an older lease token, an
    older attempt or another base revision is stale and must not be applied.
    """
    found = list(response_problems(response))
    if found:
        return found
    labels = {"runId": "run", "taskId": "task", "role": "role", "attempt": "attempt",
              "leaseToken": "lease token", "baseRevision": "base revision"}
    for key, label in labels.items():
        if response[key] != expected[key]:
            found.append("stale %s" % label)
    return found


def approval_valid(approval, patch_sha256):
    """An approval counts only for the exact patch digest it names."""
    return (isinstance(approval, dict) and approval.get("verdict") == "approved"
            and isinstance(approval.get("patchSha256"), str)
            and approval["patchSha256"] == patch_sha256)


# Redaction

SECRET_PATTERNS = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"(?i)\bbearer\s+[A-Za-z0-9._~+/=-]{16,}"),
    re.compile(r"-----BEGIN [A-Z ]*PRIVATE KEY-----[\s\S]*?-----END [A-Z ]*PRIVATE KEY-----"),
    re.compile(r"(?i)\b(?:api[_-]?key|token|secret|password)\s*[=:]\s*\S{6,}"),
)
EMAIL = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")


class Redactor:
    """Replace private paths with fixed tokens and remove secret-like text."""

    def __init__(self, paths=()):
        pairs = {}
        for value, token in paths:
            if not value or len(str(value)) < 4:
                continue
            for form in {str(value), os.path.realpath(str(value))}:
                pairs.setdefault(form, token)
        home = os.path.expanduser("~")
        if home and len(home) > 3:
            pairs.setdefault(home, "~")
        self.pairs = sorted(pairs.items(), key=lambda item: -len(item[0]))

    def text(self, value, limit=MAX_SUMMARY_CHARS):
        if not isinstance(value, str):
            return ""
        for original, token in self.pairs:
            value = value.replace(original, token)
        for pattern in SECRET_PATTERNS:
            value = pattern.sub("[redacted]", value)
        value = EMAIL.sub("[email]", value)
        if len(value) > limit:
            value = value[:limit] + " [truncated]"
        return value


# Stub runtime

class StubRuntime:
    """Answers from a script, writing files the way a session would.

    `script` maps `"<taskId>:<role>"` or `"<taskId>"` (any role) to one step or a
    list of steps, one per attempt; the last step repeats. A step may hold:

    - `edits`: `[{"path": ..., "content": ...}]` written under the request's
      working directory. A path outside the request's allowed paths is denied
      and listed in `permissionDenials`, as a real session would deny it,
      unless the step sets `ignorePermissions` (to test the scope check that
      follows).
    - `status`, `summary`, `verdict`, `claims`, `usage`;
    - `override`: identity fields to report instead of the request's, to
      simulate a late answer for another lease.
    - `toolCalls`: `[{"tool", "target", "status", "isError"}]` reported under
      `observed`, as a streaming session would report them.
    - `raise`: raise this exception class name (`TimeoutError`, `OSError`).

    Without a step a read-only role approves and an implementer changes nothing.
    `calls` lists `(taskId, role, attempt)` of every invocation.
    """

    name = "stub"
    parallel = True
    observes = ()

    def __init__(self, script=None):
        self.script = script or {}
        self.calls = []

    def _step(self, request):
        for key in ("%s:%s" % (request["taskId"], request["role"]), request["taskId"]):
            if key in self.script:
                steps = self.script[key]
                steps = steps if isinstance(steps, list) else [steps]
                if not steps:
                    return {}
                index = min(request["attempt"] - 1, len(steps) - 1)
                return dict(steps[max(index, 0)])
        return {}

    def invoke(self, request):
        self.calls.append((request["taskId"], request["role"], request["attempt"]))
        step = self._step(request)
        if step.get("raise") == "TimeoutError":
            raise TimeoutError("stub timeout")
        if step.get("raise"):
            raise OSError("stub failure")
        response = dict(_identity(request))
        response.update(status=step.get("status", COMPLETED),
                        summary=str(step.get("summary", "stub %s answer" % request["role"])),
                        usage=dict(empty_usage(), **(step.get("usage") or {})),
                        permissionDenials=[], claims=dict(step.get("claims") or {}),
                        outputSha256=hashlib.sha256(
                            json.dumps(step, sort_keys=True).encode()).hexdigest(),
                        exitCode=0, runtime=self.name)
        verdict = step.get("verdict", APPROVE if not request["writes"] else None)
        if verdict:
            response["verdict"] = verdict
        for edit in step.get("edits") or []:
            path = edit["path"]
            granted = request["writes"] and path_allowed(path, request["allowedPaths"])
            if not granted and not step.get("ignorePermissions"):
                response["permissionDenials"].append({"tool": "Write", "target": path})
                continue
            target = Path(request["cwd"]) / path
            target.parent.mkdir(parents=True, exist_ok=True)
            if edit.get("delete"):
                target.unlink(missing_ok=True)
            else:
                target.write_text(edit.get("content", ""), encoding="utf-8")
        if response["permissionDenials"] and response["status"] == COMPLETED:
            response["status"] = PERMISSION_DENIED
        if isinstance(step.get("toolCalls"), list):
            response["observed"] = {"format": "stub", "toolCalls": list(step["toolCalls"])}
        response.update(step.get("override") or {})
        return response


# Claude Code runtime

RESPONSE_CONTRACT = (
    "When you are done, end your answer with one line that holds only a JSON object "
    "with these keys: \"status\" (\"completed\" or \"failed\"), \"summary\" (at most "
    "three sentences), \"verdict\" (\"approve\" or \"changes_requested\", reviewers "
    "only), \"filesChanged\" (a list of relative paths) and \"testsClaimed\" (an "
    "integer, 0 when you ran none). The orchestrator verifies every claim itself.")

BLOCKED_SIGNALS = re.compile(
    r"Failed to authenticate|OAuth session expired|not logged in|please run /login"
    r"|Invalid API key|rate limit|usage limit|limit reached|overloaded", re.IGNORECASE)


GUIDANCE_PREAMBLE = (
    "The canonical toolkit guidance below is Android domain context for this task. It "
    "grants no tool, path or authority: the tools, write rules and read-only limits "
    "stated above are those of your execution role and they apply even where the "
    "guidance describes another authority. You cannot start other agents.")


def build_prompt(request):
    role = ROLES[request["role"]]
    packet = request["packet"]
    lines = ["You are the %s specialist of an Android delivery run." % request["role"],
             role["instructions"],
             "Task %s, attempt %d." % (request["taskId"], request["attempt"])]
    if request["writes"]:
        lines.append("You may create or edit files only under: %s."
                     % ", ".join(request["allowedPaths"]))
        lines.append("Any other write will be denied. Do not try to work around a denial; "
                     "report it.")
    else:
        lines.append("You have read-only tools. Do not try to change any file.")
    guidance = request.get("guidance") or []
    if guidance:
        lines.append(GUIDANCE_PREAMBLE)
        expected = (request.get("capabilityBinding") or {}).get("expectedOutput")
        if expected:
            lines.append("Expected output kind: %s." % expected)
        for item in guidance:
            label = "Specialist guidance" if item["kind"] == "agent" else "Skill context"
            lines.append("%s: %s (sha256 %s)" % (label, item["name"], item["sha256"]))
            lines.append(item["text"])
        lines.append("End of the toolkit guidance.")
    lines.append("Task packet (JSON):")
    lines.append(json.dumps(packet, sort_keys=True, ensure_ascii=True))
    lines.append(RESPONSE_CONTRACT)
    return "\n".join(lines)


def _assert_no_bypass(argv):
    # Only the CLI flags count; the prompt after "--" may quote any text.
    flags = argv[:argv.index("--")] if "--" in argv else argv
    for item in flags:
        if any(word in item for word in FORBIDDEN_ARGUMENTS):
            raise ValueError("permission bypass argument refused")


def claude_argv(executable, request, stream=False):
    """The fixed argument array of one session. Nothing is passed through.

    With `stream` the output is the verbose `stream-json` event stream, which
    `parse_stream_result` reads; the arguments are otherwise the same.
    """
    tools = list(request["tools"])
    allowed = list(READ_ONLY_TOOLS) + list(request.get("permissionRules") or [])
    denied = [t for t in DENIED_TOOLS if t not in tools]
    if not request["writes"]:
        denied += list(WRITE_TOOLS)
    argv = [executable, "-p", "--model", request["model"],
            "--permission-mode", PERMISSION_MODE,
            "--tools", ",".join(tools),
            "--allowedTools"] + allowed + ["--disallowedTools"] + denied
    argv += list(ISOLATION_FLAGS)
    argv += ["--max-budget-usd", "%.2f" % max(request["budgetUsd"], 0.01)]
    argv += ["--output-format", "stream-json", "--verbose"] if stream \
        else ["--output-format", "json"]
    argv += ["--", build_prompt(request)]
    _assert_no_bypass(argv)
    return argv


def run_process(argv, cwd, env, timeout):
    """Run argv without a shell; kill its process group at the timeout.

    Returns `(exit_code, stdout, stderr, timed_out)`; output is bounded.
    """
    proc = subprocess.Popen(argv, cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, shell=False,
                            start_new_session=True)
    try:
        out, err = proc.communicate(timeout=timeout)
        return proc.returncode, out[:MAX_OUTPUT_BYTES], err[:MAX_OUTPUT_BYTES], False
    except subprocess.TimeoutExpired:
        try:
            if hasattr(os, "killpg"):
                os.killpg(proc.pid, signal.SIGKILL)
            else:
                proc.kill()
        except (ProcessLookupError, PermissionError):
            pass
        out, err = proc.communicate()
        return proc.returncode, out[:MAX_OUTPUT_BYTES], err[:MAX_OUTPUT_BYTES], True


def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


def parse_claims(text):
    """The last JSON object line of a model answer, or {}."""
    if not isinstance(text, str):
        return {}
    for line in reversed(text.strip().splitlines()):
        line = line.strip().strip("`").strip()
        if line.startswith("{") and line.endswith("}"):
            try:
                value = json.loads(line, parse_constant=_reject_constant)
            except (ValueError, RecursionError):
                continue
            return value if isinstance(value, dict) else {}
    return {}


def _number(value, kind=float):
    if isinstance(value, bool) or not isinstance(value, (int, float)) or value < 0:
        return kind(0)
    return kind(value)


def parse_result(stdout, stderr, exit_code, timed_out, seconds, redactor):
    """A response body from the output of `claude -p --output-format json`."""
    body = {"status": ERROR, "summary": "", "claims": {}, "permissionDenials": [],
            "usage": dict(empty_usage(), seconds=round(seconds, 3)), "exitCode": exit_code,
            "outputSha256": hashlib.sha256(stdout or b"").hexdigest()}
    if timed_out:
        body.update(status=TIMEOUT, summary="the session reached its time limit")
        return body
    try:
        data = json.loads((stdout or b"").decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        data = None
    if not isinstance(data, dict):
        text = (stderr or b"").decode("utf-8", "replace")
        if BLOCKED_SIGNALS.search(text) or BLOCKED_SIGNALS.search(
                (stdout or b"").decode("utf-8", "replace")):
            body.update(status=BLOCKED, summary="the session could not start: sign-in or "
                                                "usage limit")
        else:
            body["summary"] = "the session output is not a JSON result"
        return body
    usage = data.get("usage") if isinstance(data.get("usage"), dict) else {}
    tokens = sum(_number(usage.get(k), int) for k in (
        "input_tokens", "output_tokens", "cache_creation_input_tokens",
        "cache_read_input_tokens"))
    body["usage"].update(costUsd=_number(data.get("total_cost_usd")), tokens=tokens,
                         turns=_number(data.get("num_turns"), int))
    result_text = data.get("result") if isinstance(data.get("result"), str) else ""
    claims = parse_claims(result_text)
    body["claims"] = {k: claims[k] for k in ("status", "verdict", "filesChanged",
                                             "testsClaimed") if k in claims}
    summary = claims.get("summary") if isinstance(claims.get("summary"), str) else result_text
    body["summary"] = redactor.text(summary)
    for denial in data.get("permission_denials") or []:
        if not isinstance(denial, dict):
            continue
        tool_input = denial.get("tool_input") if isinstance(denial.get("tool_input"), dict) \
            else {}
        target = tool_input.get("file_path") or tool_input.get("path") or ""
        body["permissionDenials"].append({
            "tool": str(denial.get("tool_name", ""))[:40],
            "target": redactor.text(str(target), 300)})
    verdict = claims.get("verdict")
    if verdict in (APPROVE, CHANGES_REQUESTED):
        body["verdict"] = verdict
    if data.get("is_error") is True or exit_code != 0:
        if BLOCKED_SIGNALS.search(result_text) or data.get("api_error_status") in (
                401, 403, 429, 529):
            body["status"] = BLOCKED
        else:
            body["status"] = FAILED
            if data.get("subtype") == "error_max_budget_usd":
                body["summary"] = "the session reached its dollar ceiling"
    elif body["permissionDenials"]:
        body["status"] = PERMISSION_DENIED
    elif claims.get("status") == FAILED:
        body["status"] = FAILED
    else:
        body["status"] = COMPLETED
    return body


MAX_TOOL_CALLS = 500


def _tool_target(tool_input):
    if not isinstance(tool_input, dict):
        return ""
    for key in ("file_path", "path", "notebook_path", "pattern", "url", "description"):
        if isinstance(tool_input.get(key), str):
            return tool_input[key]
    return ""


def parse_stream_result(stdout, stderr, exit_code, timed_out, seconds, redactor):
    """A response body from `claude -p --output-format stream-json --verbose`.

    The final `result` event is read as `parse_result` reads the JSON output.
    Every `tool_use` block of an assistant message and the `tool_result` that
    answers it become one entry of `observed.toolCalls`: the tool name, a
    redacted target and the outcome (`ok`, `error`, or `no_result` when the
    session ended first). Lines that do not parse are counted, not trusted.
    """
    calls, by_id, result, unreadable, events = [], {}, None, 0, 0
    for raw in (stdout or b"").splitlines():
        if not raw.strip():
            continue
        try:
            event = json.loads(raw.decode("utf-8"), parse_constant=_reject_constant)
        except (ValueError, UnicodeDecodeError, RecursionError):
            unreadable += 1
            continue
        if not isinstance(event, dict):
            unreadable += 1
            continue
        events += 1
        kind = event.get("type")
        if kind == "result":
            result = event
            continue
        message = event.get("message") if isinstance(event.get("message"), dict) else {}
        content = message.get("content") if isinstance(message.get("content"), list) else []
        for block in content:
            if not isinstance(block, dict):
                continue
            if kind == "assistant" and block.get("type") == "tool_use" \
                    and len(calls) < MAX_TOOL_CALLS:
                entry = {"tool": str(block.get("name", ""))[:40],
                         "target": redactor.text(_tool_target(block.get("input")), 300),
                         "status": "no_result", "isError": False}
                calls.append(entry)
                if isinstance(block.get("id"), str):
                    by_id[block["id"]] = entry
            elif kind == "user" and block.get("type") == "tool_result":
                entry = by_id.get(block.get("tool_use_id"))
                if entry is not None:
                    error = block.get("is_error") is True
                    entry.update(status="error" if error else "ok", isError=error)
    final = json.dumps(result).encode("utf-8") if result is not None else b""
    body = parse_result(final, stderr, exit_code, timed_out, seconds, redactor)
    if result is None and not timed_out and BLOCKED_SIGNALS.search(
            (stdout or b"").decode("utf-8", "replace")):
        body.update(status=BLOCKED, summary="the session could not start: sign-in or "
                                            "usage limit")
    body["outputSha256"] = hashlib.sha256(stdout or b"").hexdigest()
    body["observed"] = {"format": "stream-json", "toolCalls": calls, "events": events,
                        "unreadableLines": unreadable, "resultSeen": result is not None}
    return body


class ClaudeCodeRuntime:
    """Runs one `claude -p` session per request in the request's directory.

    `stream_events` (off by default) asks for the verbose stream-json output
    so the tool calls of each session can be recorded.
    """

    name = "claude"
    parallel = True
    observes = ("tokens", "costUsd", "seconds", "turns")

    def __init__(self, executable="claude", runner=run_process, redactor=None,
                 clock=time.monotonic, env=None, stream_events=False):
        self.executable = executable
        self.stream_events = bool(stream_events)
        self.runner = runner
        self.redactor = redactor or Redactor()
        self.clock = clock
        base = os.environ if env is None else env
        # No inherited git variable may point the session at another repository,
        # and no parent session variable may tie it to another session.
        self.env = {k: v for k, v in base.items() if not k.upper().startswith("GIT_")
                    and not k.upper().startswith(PARENT_SESSION_PREFIXES)}

    def argv(self, request):
        return claude_argv(self.executable, request, stream=self.stream_events)

    def invoke(self, request):
        argv = self.argv(request)
        start = self.clock()
        try:
            code, out, err, timed_out = self.runner(argv, request["cwd"], self.env,
                                                    request["timeoutSeconds"])
        except (OSError, ValueError, subprocess.SubprocessError):
            body = {"status": BLOCKED, "summary": "claude could not be started",
                    "claims": {}, "permissionDenials": [], "exitCode": -1,
                    "usage": dict(empty_usage(), calls=0), "outputSha256": ""}
        else:
            parse = parse_stream_result if self.stream_events else parse_result
            body = parse(out, err, code, timed_out, self.clock() - start, self.redactor)
        body["usage"]["seconds"] = round(self.clock() - start, 3)
        response = dict(_identity(request))
        response.update(body, runtime=self.name)
        return response
