#!/usr/bin/env python3
"""Drive a plan of tasks through live or stub specialists, durably.

The orchestrator wires the control plane together:

- `inspect_project` gives the project profile, cached by `checkpoint.ProfileCache`
  under a fingerprint of the git revision and the Gradle build files;
- `registry` names the catalog entry behind each specialist role, and an
  injected `registry.CapabilityBinder` resolves the canonical specialist and
  skill context of every dispatch. Execution role, specialist and skills stay
  separate (docs/decisions/002, DEC-11): the role keeps its tools and write
  rules; the binder only supplies guidance text within a byte budget and the
  digests of the files it came from. A declared specialist or skill, or the
  specialist of a mandatory review, that is absent, disabled or unresolved
  stops the run as `blocked` before anything is dispatched;
- a task's `requiredReviews` (DEC-13) makes the security review mandatory:
  every mode runs it, the budget counts it, a run that cannot afford it halts
  before dispatching, and a task is integrated only with an approving,
  independent verdict bound to its patch digest and revision. A failed,
  blocked, unavailable or stale review leaves the gate closed, and resume,
  approval and the final result check the gate again;
- `runtime` runs each specialist (the Claude Code adapter or the stub) and
  sets the mode, the roster and the budget;
- `scheduler` decides what may run at once: lanes, dependencies, and leases
  over `allowedPaths`, so tasks that share a file run one after the other;
- `packets` builds the context of each request;
- `worker` applies a patch in its own worktree and refuses anything outside
  the allowed paths or on a protected path;
- `verifier` runs the checks again in a fresh worktree (independent
  verification), and `verifier.gate` with `evidencecheck` refuses evidence
  with no executed test;
- `review` binds the verified patch and its evidence to one digest, and an
  approval counts only for that digest;
- `checkpoint` saves the whole state atomically after every transition, in
  a run store outside the project. `resume`, `approve` and `aat orchestrate
  resume` load it with `load_recovering`, so a damaged checkpoint is
  quarantined and the previous sealed one is used;
- `redaction` fails closed on a summary artifact that still holds
  secret-like text. Patch artifacts are the project's own diff and are kept
  as they are; the audit of the run store reports what they hold;
- `recorder` keeps an append-only structured recording of the run in the
  run directory (`recording/`): run transitions, clarifications, specialist
  invocations, verification runs, failures and repair attempts, and a run
  summary. The checkpoint saves the recording's watermark, so a resumed run
  continues the same log without duplicating events and says so when events
  were lost. A recording failure is noted in the run state; it never stops
  the run. See docs/recording-and-export.md;
- `clarification` keeps the business questions of a run that was started
  with a scope. While a blocking question is open no dependent task is
  dispatched and the run waits durably in `waiting_for_input`; packets,
  task acceptances and evidence are bound to the requirement revision and
  digest, and an answer or a requirement change that invalidates accepted
  work moves the run to `replan_required`. Only `answer`, called by a person's
  tooling, records answers; no specialist can answer.

A specialist works in an isolated worktree of the project, never in the
project checkout. Read-only roles get read-only tools; the implementer may
write only under the task's allowed paths. A resumed run starts from the last
checkpoint: accepted tasks are never run again, and a lease that was in
flight is reclaimed, so a late answer for it is refused as stale.

This module is wiring: it is imported by `aat.py` and by its tests.
"""

from __future__ import annotations

import concurrent.futures
import hashlib
import json
import os
import re
import shutil
import subprocess
import sys
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import checkpoint  # noqa: E402
import clarification  # noqa: E402
import contracts  # noqa: E402
import evaluation  # noqa: E402
import evidencecheck  # noqa: E402
import gitenv  # noqa: E402
import orchestration_patterns  # noqa: E402
import packets  # noqa: E402
import recorder  # noqa: E402
import redaction  # noqa: E402
import review  # noqa: E402
import runtime  # noqa: E402
import scheduler as sched  # noqa: E402
import verifier  # noqa: E402
import worker  # noqa: E402

SCHEMA_VERSION = 1
PATTERNS = ("multi-agent", "single-agent")
# Run states. `paused`, `halted` (a budget ceiling) and `blocked` (the
# runtime could not run) can be resumed.
RUNNING, PAUSED, HALTED, BLOCKED = "running", "paused", "halted", "blocked"
COMPLETED, FAILED, CANCELLED = "completed", "failed", "cancelled"
WAITING_APPROVAL = "waiting_approval"
# A blocking business question is open; answers are recorded with `answer`.
WAITING_FOR_INPUT = "waiting_for_input"
# An answer or a requirement change invalidated accepted work of this run.
REPLAN_REQUIRED = "replan_required"
RESUMABLE = (RUNNING, PAUSED, HALTED, BLOCKED, WAITING_FOR_INPUT)
TERMINAL = (COMPLETED, FAILED, CANCELLED, REPLAN_REQUIRED)
# Task states in the run record.
T_QUEUED, T_RUNNING, T_ACCEPTED = "queued", "running", "accepted"
T_FAILED, T_CANCELLED = "failed", "cancelled"
PLAN_KEYS = {"version", "workflow", "title", "tasks", "resultGlob", "allowedTasks", "review",
             "modelRouting", "requiredReviews", "agreement"}
# The decisions accepted with the user before an interactive handoff: the
# answered business questions, the acceptance criteria and the selected
# capabilities. They travel in the plan file so the durable run keeps them.
AGREEMENT_KEYS = {"questions", "acceptanceCriteria", "capabilities"}
# "fixed" sends every session to runtime.DEFAULT_MODEL; "adaptive" lets
# orchestration_patterns.route_model pick a tier per task and role.
MODEL_ROUTING = ("fixed", "adaptive")
TASK_KEYS = {"id", "title", "goal", "allowedPaths", "dependencies", "checks",
             "requiresTests", "protectedPaths", "heavy", "specialist", "skills",
             "requiredReviews", "suggestedCapabilities"}
# A canonical agent or skill name (catalog/agent-wiring.v1.json).
CAPABILITY_NAME = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.ASCII)
# At most this many skills are selected for one dispatch (DEC-03 context
# limits); registry.MAX_SELECTED_SKILLS holds the same value.
MAX_TASK_SKILLS = 2
# The byte budget of the guidance supplied to one session; equal to
# registry.GUIDANCE_BUDGET_BYTES.
GUIDANCE_BUDGET_BYTES = 32 * 1024
GIT_TIMEOUT = 120
PACKET_CHARS = 6000
# How a failure reason is classified in the recorded issues, first match wins.
ISSUE_CATEGORIES = (
    ("mandatory ", "review-gate"),
    ("stale response", "stale-response"), ("permission denied", "permission-denied"),
    ("stale requirement", "stale-requirement"), ("allowed paths", "scope"),
    ("protected path", "scope"), ("read-only specialist", "scope"),
    ("independent verification", "verification"), ("review bundle", "verification"),
    ("no test", "verification"), ("worker:", "verification"),
    ("conflicts with accepted work", "conflict"), ("approval is stale", "stale-approval"),
    ("environment error", "environment"), ("requested changes", "review"),
    ("did not complete", "review"), ("changed files", "review"),
    ("changed nothing", "no-change"), ("specialist ", "specialist-failure"))
MAX_RECORDED_TOOL_CALLS = 200
METRIC_KEYS = ("retries", "conflicts", "serializations", "staleRejected",
               "permissionDenied", "scopeRejected", "invalidatedApprovals",
               "zeroTestRejected")


def issue_category(reason):
    """The recorded category of a task failure reason."""
    text = str(reason or "")
    for needle, category in ISSUE_CATEGORIES:
        if needle in text:
            return category
    return "other"


def check_kind(gradle_task):
    """What a verification check runs, from its Gradle task name."""
    name = str(gradle_task or "").lower()
    if "connected" in name or "androidtest" in name or "device" in name:
        return "emulator"
    if "lint" in name or "detekt" in name or "ktlint" in name:
        return "lint"
    if "test" in name or name.endswith("check"):
        return "test"
    if "assemble" in name or "bundle" in name or "build" in name or "compile" in name:
        return "build"
    return "check"


class OrchestratorError(Exception):
    """A request refused. The message names no path."""


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _sha(data):
    if isinstance(data, str):
        data = data.encode("utf-8")
    return hashlib.sha256(data).hexdigest()


def _overlap(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


# Plans

def load_plan(data):
    """`(plan, problems)`. The plan is normalised; problems are refusals.

    A writing workflow needs at least one automatic check per task unless the
    task sets `requiresTests` to false: a task that could pass with no
    executed test is refused here (zero-test rejection).
    """
    if not isinstance(data, dict) or data.get("version") != 1:
        return None, ["plan version must be 1"]
    problems = ["plan has unknown key %s" % k for k in sorted(set(data) - PLAN_KEYS)]
    workflow = data.get("workflow", "feature")
    if workflow not in runtime.WORKFLOWS:
        return None, problems + ["plan workflow is not one of %s"
                                 % ", ".join(sorted(runtime.WORKFLOWS))]
    writes = runtime.WORKFLOWS[workflow]["writes"]
    allowed_tasks = data.get("allowedTasks", list(verifier.DEFAULT_ALLOWED_TASKS))
    if not (isinstance(allowed_tasks, list) and all(isinstance(t, str) for t in allowed_tasks)):
        problems.append("plan allowedTasks must be a list of strings")
        allowed_tasks = list(verifier.DEFAULT_ALLOWED_TASKS)
    result_glob = data.get("resultGlob", verifier.RESULT_GLOB)
    if not isinstance(result_glob, str) or verifier.result_glob_problem(result_glob):
        problems.append("plan resultGlob is not usable")
    # A plan-level `requiredReviews` is the review policy of the whole plan
    # (DEC-13): it is added to every task's own declaration, so each task
    # carries the obligation in the normalised plan and in its checkpoint.
    policy = data.get("requiredReviews", [])
    policy_problems = contracts.required_review_problems(policy, writes)
    problems += ["plan %s" % p for p in policy_problems]
    policy = [] if policy_problems else list(policy)
    tasks = data.get("tasks")
    if not isinstance(tasks, list) or not tasks:
        return None, problems + ["plan needs a non empty list of tasks"]
    out, seen = [], set()
    for index, task in enumerate(tasks):
        where = "task %d" % index
        if not isinstance(task, dict):
            problems.append("%s is not an object" % where)
            continue
        problems += ["%s has unknown key %s" % (where, k) for k in sorted(set(task) - TASK_KEYS)]
        task_id = task.get("id")
        if not (isinstance(task_id, str) and contracts.IDENT.match(task_id)):
            problems.append("%s needs an id" % where)
            continue
        where = "task %s" % task_id
        if task_id in seen:
            problems.append("%s is listed twice" % where)
        seen.add(task_id)
        paths = task.get("allowedPaths")
        if not (isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths)):
            problems.append("%s needs allowedPaths" % where)
            paths = []
        for path in paths:
            problems += ["%s: %s" % (where, p) for p in contracts.path_problems(path)]
        deps = task.get("dependencies", [])
        if not (isinstance(deps, list) and all(isinstance(d, str) for d in deps)):
            problems.append("%s dependencies must be a list of ids" % where)
            deps = []
        checks = []
        for check in task.get("checks") or []:
            if not (isinstance(check, dict) and isinstance(check.get("criterionId"), str)
                    and contracts.IDENT.match(check["criterionId"])
                    and isinstance(check.get("task"), str) and check["task"]):
                problems.append("%s has a check without criterionId or task" % where)
                continue
            if not verifier.task_allowed(check["task"], allowed_tasks):
                problems.append("%s check %s runs a Gradle task that is not allowed"
                                % (where, check["criterionId"]))
            checks.append({"criterionId": check["criterionId"], "task": check["task"]})
        requires = task.get("requiresTests", writes)
        if not isinstance(requires, bool):
            problems.append("%s requiresTests must be true or false" % where)
            requires = True
        if writes and requires and not checks:
            problems.append("%s requires tests but has no automatic check; a task cannot "
                            "pass with zero executed tests" % where)
        protected = task.get("protectedPaths", [])
        if not (isinstance(protected, list) and all(isinstance(p, str) for p in protected)):
            problems.append("%s protectedPaths must be a list of strings" % where)
            protected = []
        for key in ("title", "goal"):
            if key in task and not isinstance(task[key], str):
                problems.append("%s %s must be text" % (where, key))
        normalized = {"id": task_id, "title": str(task.get("title", task_id)),
                      "goal": str(task.get("goal", task.get("title", ""))),
                      "allowedPaths": list(paths), "dependencies": list(deps),
                      "checks": checks, "requiresTests": requires,
                      "protectedPaths": list(protected), "heavy": bool(task.get("heavy"))}
        own = task.get("requiredReviews", [])
        if policy and isinstance(own, list):
            task = dict(task, requiredReviews=list(own) + [r for r in policy if r not in own])
        capability_problems, capability_fields = _task_capabilities(task, where, writes)
        problems += capability_problems
        normalized.update(capability_fields)
        out.append(normalized)
    graph = contracts.check_graph([{"id": t["id"], "dependencies": t["dependencies"],
                                    "allowedPaths": t["allowedPaths"]} for t in out])
    problems += [p for p in graph if " both own " not in p]
    routing = data.get("modelRouting", "fixed")
    if routing not in MODEL_ROUTING:
        problems.append("plan modelRouting must be one of %s" % ", ".join(MODEL_ROUTING))
        routing = "fixed"
    review_range = data.get("review")
    if review_range is not None and not (
            isinstance(review_range, dict)
            and all(isinstance(review_range.get(k), str) and contracts.GIT_SHA.match(
                review_range[k]) for k in ("base", "head"))):
        problems.append("plan review needs full base and head commit ids")
    plan = {"version": 1, "workflow": workflow, "title": str(data.get("title", "")),
            "tasks": out, "resultGlob": result_glob if isinstance(result_glob, str)
            else verifier.RESULT_GLOB, "allowedTasks": allowed_tasks}
    if review_range is not None:
        plan["review"] = review_range
    if routing != "fixed":
        plan["modelRouting"] = routing
    if "agreement" in data:
        agreement, agreement_problems = _load_agreement(data["agreement"], out)
        problems += agreement_problems
        if agreement is not None:
            plan["agreement"] = agreement
    return plan, problems


def _load_agreement(data, tasks):
    """`(agreement, problems)` for the plan's accepted decisions.

    Every answered question needs a non-empty answer, every acceptance
    criterion is a non-empty string, and every selected capability must be a
    task's specialist or skill, so the plan run is the plan agreed.
    """
    if not isinstance(data, dict):
        return None, ["plan agreement must be an object"]
    problems = ["plan agreement has unknown key %s" % k
                for k in sorted(set(data) - AGREEMENT_KEYS)]
    questions = data.get("questions", [])
    if not (isinstance(questions, list) and all(
            isinstance(q, dict) and set(q) == {"question", "answer"}
            and all(isinstance(q[k], str) and q[k].strip() for k in q) for q in questions)):
        problems.append("plan agreement questions must each have a non-empty question and answer")
        questions = []
    criteria = data.get("acceptanceCriteria", [])
    if not (isinstance(criteria, list) and criteria
            and all(isinstance(c, str) and c.strip() for c in criteria)):
        problems.append("plan agreement needs a non-empty list of acceptance criteria")
        criteria = []
    capabilities = data.get("capabilities", [])
    if not (isinstance(capabilities, list) and all(isinstance(c, str) for c in capabilities)):
        problems.append("plan agreement capabilities must be a list of names")
        capabilities = []
    used = set()
    for task in tasks:
        if task.get("specialist"):
            used.add(task["specialist"])
        used.update(task.get("skills", []))
    for name in capabilities:
        if name not in used:
            problems.append("plan agreement capability %s is not assigned to any task" % name)
    return ({"questions": [dict(q) for q in questions], "acceptanceCriteria": list(criteria),
             "capabilities": list(capabilities)}, problems)


def _names(value):
    return isinstance(value, list) and all(isinstance(v, str) for v in value)


def _task_capabilities(task, where, writes):
    """`(problems, fields)` of the specialist, skills, mandatory reviews and
    suggestions a plan task declares. Only declared fields are returned, so a
    plan that declares none keeps its digest."""
    problems, fields = [], {}
    specialist = task.get("specialist")
    if specialist is not None:
        if isinstance(specialist, str) and CAPABILITY_NAME.fullmatch(specialist):
            fields["specialist"] = specialist
        else:
            problems.append("%s specialist must be a canonical agent name" % where)
    skills = task.get("skills", [])
    if not _names(skills) or not all(CAPABILITY_NAME.fullmatch(v) for v in skills):
        problems.append("%s skills must be a list of canonical skill names" % where)
    elif len(set(skills)) != len(skills):
        problems.append("%s lists a skill twice" % where)
    elif len(skills) > MAX_TASK_SKILLS:
        problems.append("%s selects %d skills; at most %d are selected for one dispatch"
                        % (where, len(skills), MAX_TASK_SKILLS))
    elif skills:
        fields["skills"] = list(skills)
    required = task.get("requiredReviews", [])
    found = contracts.required_review_problems(required, writes)
    problems += ["%s %s" % (where, p) for p in found]
    if required and not found:
        fields["requiredReviews"] = runtime.required_reviews(task)
    suggested = task.get("suggestedCapabilities", [])
    if not (isinstance(suggested, list) and all(
            isinstance(row, dict) and set(row) == {"kind", "name"}
            and row["kind"] in ("agent", "skill") and isinstance(row["name"], str)
            and row["name"] for row in suggested)):
        problems.append("%s suggestedCapabilities must be a list of {kind, name}" % where)
    elif suggested:
        fields["suggestedCapabilities"] = [dict(row) for row in suggested]
    return problems, fields


def plan_digest(plan):
    return _sha(json.dumps(plan, sort_keys=True, separators=(",", ":")))


def shared_paths(tasks):
    """Pairs of independent tasks that own a common path."""
    by_id = {t["id"]: t for t in tasks}

    def depends(a, b, seen=None):
        seen = seen or set()
        for dep in by_id[a]["dependencies"]:
            if dep == b or (dep in by_id and dep not in seen
                            and (seen.add(dep) or depends(dep, b, seen))):
                return True
        return False

    pairs = []
    ordered = sorted(by_id)
    for i, first in enumerate(ordered):
        for second in ordered[i + 1:]:
            if depends(first, second) or depends(second, first):
                continue
            common = sorted({a for a in by_id[first]["allowedPaths"]
                             for b in by_id[second]["allowedPaths"] if _overlap(a, b)})
            if common:
                pairs.append({"tasks": [first, second], "paths": common})
    return pairs


def single_agent_plan(plan):
    """The whole plan as one task for one agent: the single-agent baseline."""
    paths, checks, seen = [], [], set()
    for task in plan["tasks"]:
        paths += [p for p in task["allowedPaths"] if p not in paths]
        for check in task["checks"]:
            key = (check["criterionId"], check["task"])
            if key not in seen:
                seen.add(key)
                checks.append(dict(check))
    goal = "\n".join("- %s: %s" % (t["title"], t["goal"]) for t in plan["tasks"])
    task = {"id": "BASELINE", "title": plan["title"] or "Single-agent baseline",
            "goal": goal, "allowedPaths": paths, "dependencies": [], "checks": checks,
            "requiresTests": any(t["requiresTests"] for t in plan["tasks"]),
            "protectedPaths": sorted({p for t in plan["tasks"] for p in t["protectedPaths"]}),
            "heavy": False}
    # A mandatory review of any task is a mandatory review of the baseline. A
    # specialist or skill of one task does not apply to the whole plan, so the
    # baseline uses the role's own specialist.
    required = runtime.required_reviews(
        {"requiredReviews": [r for t in plan["tasks"] for r in t.get("requiredReviews", [])]})
    if required:
        task["requiredReviews"] = required
    return dict(plan, tasks=[task])


# Git helpers

def _git(cwd, *args, check=True, data=None, identity=None):
    extra = {} if data is None else {"input": data}
    done = gitenv.run(cwd, *args, identity=identity, capture_output=True,
                      timeout=GIT_TIMEOUT, **extra)
    if check and done.returncode != 0:
        raise worker.GitError("git %s failed" % (args[0] if args else ""))
    return done


def git_head(root):
    done = _git(root, "rev-parse", "HEAD", check=False)
    sha = done.stdout.decode("ascii", "replace").strip()
    return sha if done.returncode == 0 and contracts.GIT_SHA.match(sha) else None


def git_dirty(root):
    done = _git(root, "status", "--porcelain", "--untracked-files=no", check=False)
    return done.returncode != 0 or bool(done.stdout.strip())


def diff_bytes(root, base, head):
    return _git(root, "diff", "--binary", "--no-ext-diff", "--no-textconv", base, head).stdout


def root_digest(root):
    return _sha(os.path.realpath(str(root)))


# Profile summary for the packets

def profile_summary(profile):
    if not isinstance(profile, dict):
        return {}
    workspace = profile.get("workspace") or {}

    def value(entry):
        return entry.get("value") if isinstance(entry, dict) else None
    modules = profile.get("modules")
    names = []
    if isinstance(modules, list):
        for module in modules[:40]:
            if isinstance(module, dict):
                names.append(str(module.get("path") or module.get("name") or "?"))
    return {"support": (profile.get("support") or {}).get("status"),
            "gradleRoot": value(workspace.get("gradleRoot")),
            "dsl": value(workspace.get("dsl")), "modules": names}


# Task records and the mandatory review gate

def _task_record(allocation, task):
    required = (allocation.get("mandatory") or {}).get(task["id"], [])
    record = {"status": T_QUEUED, "attempt": 0, "failures": 0, "leaseToken": 0, "base": "",
              "head": "", "roles": allocation["taskRoles"][task["id"]], "attempts": [],
              "patch": None, "patchSha256": "", "approval": None,
              "independentVerification": [], "summary": None, "reason": "",
              "requiredReviews": list(required)}
    if required:
        record["reviewGate"] = {"required": list(required), "verdicts": {}, "stale": []}
    return record


MAX_STALE_VERDICTS = 10


def gate_problems(state):
    """Why an accepted task's mandatory review gate is not satisfied for the
    patch digest and head it was accepted with. Empty means every gate holds."""
    found = []
    for task_id, record in sorted(state["tasks"].items()):
        required = record.get("requiredReviews") or []
        if not required or record["status"] != T_ACCEPTED:
            continue
        gate = record.get("reviewGate") or {}
        found += ["task %s: %s" % (task_id, p) for p in runtime.review_gate_problems(
            required, gate.get("verdicts"), record.get("patchSha256"), record.get("head"))]
    return found


# The orchestrator

class _Context:
    """Per-process state of one drive; never saved."""

    def __init__(self, root, state, store, workdir, clock):
        self.root = Path(root)
        self.sched = sched.Scheduler.from_dict(state["scheduler"])
        self.budget = runtime.Budget.from_dict(state["budget"])
        self.workdir = Path(workdir)
        self.inflight = {}
        self.stop = None
        self.last = clock()
        self.counter = 0


class Orchestrator:
    def __init__(self, store, runtime_impl, *, inspector=None, capabilities=None,
                 workroot=None, clock=time.monotonic, hook=None, redactor=None,
                 verify_timeout=1800, recording=True, binder=None):
        self.store = store
        self.runtime = runtime_impl
        self.inspector = inspector
        self.capabilities = capabilities or (lambda role: None)
        # A registry.CapabilityBinder, or None: then no guidance is supplied
        # and any declared or mandatory capability is a blocker.
        self.binder = binder
        self.workroot = workroot
        self.clock = clock
        self.hook = hook or (lambda name: None)
        self.redactor = redactor or runtime.Redactor()
        self.verify_timeout = verify_timeout
        self.cache = checkpoint.ProfileCache(Path(store.root) / "cache" / "profiles")
        self.recording = recording
        self._recorders = {}

    # Creation

    def start(self, root, plan, mode="standard", overrides=None, pattern="multi-agent",
              require_approval=False, run_id=None, clarification=None):
        """Create a run for `plan` on the project at `root` and drive it.

        `clarification`, when given, holds the business `scope`, the
        `respondents` allowlist, an optional `policy` and an optional
        `analyzer` callback (see `clarification.open_ledger`). The run then
        asks its business questions first and waits for blocking ones.
        """
        if pattern not in PATTERNS:
            raise OrchestratorError("unknown pattern")
        try:
            settings = runtime.mode_settings(mode, overrides)
        except ValueError as exc:
            raise OrchestratorError(str(exc)) from None
        original_digest = plan_digest(plan)
        workflow = plan["workflow"]
        flow = runtime.WORKFLOWS[workflow]
        fallbacks = []
        if pattern == "single-agent":
            plan = single_agent_plan(plan)
            settings["concurrency"] = 1
            settings["roster"] = [flow["taskRole"]]
            fallbacks.append({"reason": "single-agent-baseline",
                              "detail": "the baseline runs the whole plan as one task "
                                        "for one agent"})
        base = git_head(root)
        if base is None:
            raise OrchestratorError("the project root is not a git checkout with a commit")
        if workflow == "pr-review" and "review" in plan:
            base = plan["review"]["base"]
        allocation = runtime.allocate(settings, workflow, plan["tasks"])
        profile, cache_info = self._profile(root)
        if settings["concurrency"] == 1 and pattern == "multi-agent":
            fallbacks.append({"reason": "concurrency",
                              "detail": "the mode or --concurrency allows one task at a time"})
        if not getattr(self.runtime, "parallel", False):
            settings["concurrency"] = 1
            fallbacks.append({"reason": "runtime",
                              "detail": "the runtime cannot run sessions in parallel"})
        for pair in shared_paths(plan["tasks"]):
            fallbacks.append({"reason": "shared-files", "tasks": pair["tasks"],
                              "paths": pair["paths"],
                              "detail": "%s and %s own a common path and run one after "
                                        "the other" % tuple(pair["tasks"])})
        roles = sorted(set(allocation["runRoles"])
                       | {r for rs in allocation["taskRoles"].values() for r in rs})
        run_id = run_id or checkpoint.new_run_id(original_digest + base + mode + pattern)
        if self.store.exists(run_id):
            raise OrchestratorError("the run already exists")
        scheduler_tasks = [{"id": t["id"], "dependencies": t["dependencies"],
                            "allowedPaths": t["allowedPaths"], "heavy": t["heavy"]}
                           for t in plan["tasks"]]
        state = {
            "schemaVersion": SCHEMA_VERSION, "kind": "orchestration-run", "runId": run_id,
            "state": RUNNING, "stopReason": "", "workflow": workflow, "mode": mode,
            "pattern": pattern, "runtime": self.runtime.name,
            "rootDigest": root_digest(root), "uncommittedChangesIgnored": git_dirty(root),
            "planSha256": original_digest, "plan": plan, "baseRevision": base,
            "integrationHead": base, "requireApproval": bool(require_approval),
            "settings": settings, "allocation": allocation,
            "capabilities": {role: self.capabilities(role) for role in roles},
            "profile": {"cache": cache_info, "summary": profile_summary(profile)},
            "execution": {"parallel": False, "maxConcurrency": settings["concurrency"],
                          "fallbacks": fallbacks},
            "scheduler": sched.Scheduler(scheduler_tasks, settings["concurrency"], 1).to_dict(),
            "budget": runtime.Budget(settings["budget"]).to_dict(),
            "metrics": {k: 0 for k in METRIC_KEYS},
            "architect": None, "permissionFallbacks": [],
            "tasks": {t["id"]: _task_record(allocation, t) for t in plan["tasks"]},
            "final": None, "startedAt": _now(), "finishedAt": "", "seq": 0,
        }
        state["execution"]["parallel"] = self._parallel_possible(state)
        if clarification is not None:
            state["clarification"] = self._open_ledger(run_id, clarification)
        self.store.run_dir(run_id).mkdir(parents=True, exist_ok=True)
        self._recorder(state)
        self._store_save(state)
        self.store.event(run_id, "created")
        self._rec(state, "run_started", status=RUNNING, key="run-started", payload={
            "workflow": workflow, "mode": mode, "pattern": pattern,
            "runtime": self.runtime.name, "planSha256": original_digest,
            "baseRevision": base, "taskIds": [t["id"] for t in plan["tasks"]],
            "roles": roles, "concurrency": settings["concurrency"],
            "maxAttempts": settings["maxAttempts"], "requireApproval": bool(require_approval),
            "fallbacks": [f["reason"] for f in fallbacks],
            "uncommittedChangesIgnored": state["uncommittedChangesIgnored"],
            "profileCache": cache_info.get("result")})
        self._rec_transition(state, "created")
        self._sync_clarifications(state)
        return self._drive(root, state)

    @staticmethod
    def _open_ledger(run_id, config):
        if not isinstance(config, dict) or set(config) - {"scope", "respondents", "policy",
                                                          "analyzer"}:
            raise OrchestratorError("clarification needs scope, respondents and optionally "
                                    "policy and analyzer")
        try:
            return clarification.open_ledger(run_id, config.get("scope"),
                                             config.get("respondents"), now=_now(),
                                             policy=config.get("policy"),
                                             analyzer=config.get("analyzer"))
        except clarification.ClarificationError as exc:
            raise OrchestratorError("clarification refused: %s" % exc) from None

    def _profile(self, root):
        if self.inspector is None:
            return {}, {"result": "skipped", "key": "", "reasons": ["no inspector"]}
        try:
            return self.cache.get(root, self.inspector)
        except (OSError, subprocess.SubprocessError, checkpoint.CheckpointError):
            return {}, {"result": "unavailable", "key": "", "reasons": ["profile failed"]}

    def _parallel_possible(self, state):
        tasks = state["plan"]["tasks"]
        return (state["settings"]["concurrency"] > 1 and len(tasks) > 1
                and state["pattern"] == "multi-agent")

    # Control

    def _load_recovering(self, run_id):
        """The run state; a damaged checkpoint is quarantined and the previous one used."""
        state, info = self.store.load_recovering(run_id)
        if info["recovered"]:
            self.store.event(run_id, "checkpoint-recovered", source=info["source"],
                             quarantined=info["quarantined"], reasons=info["reasons"])
            self._rec(state, "checkpoint_recovered", actor="recorder:main", status="recovered",
                      payload={"source": info["source"], "quarantined": info["quarantined"],
                               "reasons": info["reasons"], "checkpointSeq": state["seq"]})
        return state

    def resume(self, root, run_id, overrides=None):
        state = self._load_recovering(run_id)
        if state["rootDigest"] != root_digest(root):
            raise OrchestratorError("the run belongs to another project root")
        if state["state"] not in RESUMABLE:
            raise OrchestratorError("the run is %s and cannot be resumed" % state["state"])
        obligations = checkpoint.review_obligation_problems(state)
        if obligations:
            raise OrchestratorError("the checkpoint does not keep the mandatory reviews of "
                                    "its plan: %s" % "; ".join(obligations))
        for key, value in (overrides or {}).items():
            if value is None:
                continue
            if key not in runtime.BUDGET_KEYS:
                raise OrchestratorError("unknown budget key")
            if isinstance(value, bool) or not isinstance(value, (int, float)) or value <= 0:
                raise OrchestratorError("%s must be positive" % key)
            state["budget"]["limits"][key] = value
        self.store.clear_request(run_id)
        state["state"], state["stopReason"] = RUNNING, ""
        self.store.event(run_id, "resumed", seq=state["seq"])
        self._reconcile_recording(state)
        self._rec(state, "run_resumed", status=RUNNING, key="resumed:%d" % state["seq"],
                  payload={"checkpointSeq": state["seq"], "budgetOverrides": sorted(
                      k for k, v in (overrides or {}).items() if v is not None)})
        return self._drive(root, state, resuming=True)

    def control(self, run_id, action):
        """Pause or cancel. A live driver is asked; otherwise the state changes now."""
        state = self.store.load(run_id)
        if state["state"] in TERMINAL:
            if action == "cancel" and state["state"] == CANCELLED:
                return state
            raise OrchestratorError("the run is %s" % state["state"])
        if self.store.holder(run_id) is not None:
            self.store.request(run_id, action)
            state["controlRequested"] = action
            return state
        if action == "pause":
            if state["state"] in (WAITING_APPROVAL,):
                raise OrchestratorError("the run is waiting for approval")
            state["state"], state["stopReason"] = PAUSED, "paused on request"
        else:
            state["state"], state["stopReason"] = CANCELLED, "cancelled on request"
            for task in state["tasks"].values():
                if task["status"] in (T_QUEUED, T_RUNNING):
                    task["status"] = T_CANCELLED
            state["finishedAt"] = _now()
        self._store_save(state)
        self.store.event(run_id, state["state"])
        self._rec_transition(state, state["state"])
        self._rec_summary(state)
        return state

    def approve(self, root, run_id, digest):
        """Approve the final patch. The digest must be the verified patch digest."""
        state = self._load_recovering(run_id)
        if state["rootDigest"] != root_digest(root):
            raise OrchestratorError("the run belongs to another project root")
        if state["state"] != WAITING_APPROVAL:
            raise OrchestratorError("the run is not waiting for approval")
        final = state["final"] or {}
        problems = review.check_bundle(str(root), final.get("bundle") or {})
        problems += self._requirement_problems(state, final)
        problems += checkpoint.review_obligation_problems(state)
        problems += gate_problems(state)
        if problems:
            raise OrchestratorError("the verified patch is no longer current: %s"
                                    % "; ".join(problems))
        if digest != final.get("patchSha256"):
            state["metrics"]["invalidatedApprovals"] += 1
            self._store_save(state)
            self.store.event(run_id, "approval-refused")
            self._rec_transition(state, "approval-refused")
            self._rec(state, "issue_raised", status="refused", payload={
                "category": "stale-approval", "reason": "the approved digest is not the digest "
                                                        "of the verified patch"})
            self._rec_summary(state)
            raise OrchestratorError("stale approval: the digest is not the digest of the "
                                    "verified patch")
        final["approval"] = {"verdict": "approved", "patchSha256": digest, "by": "person",
                             "head": final["head"], "base": state["baseRevision"],
                             "at": _now()}
        state["state"], state["finishedAt"], state["stopReason"] = COMPLETED, _now(), ""
        self._store_save(state)
        self.store.event(run_id, "approved")
        self._rec_transition(state, "approved")
        self._rec(state, "run_finished", status=COMPLETED, key="finished:%d" % state["seq"],
                  payload={"stopReason": "", "approvedPatchSha256": digest,
                           "approvedBy": "person"})
        self._rec_summary(state)
        return state

    # Business clarification

    def _clarifiable(self, root, run_id):
        state = self._load_recovering(run_id)
        if state["rootDigest"] != root_digest(root):
            raise OrchestratorError("the run belongs to another project root")
        if "clarification" not in state:
            raise OrchestratorError("the run was started without a business scope")
        if state["state"] in TERMINAL:
            raise OrchestratorError("the run is %s" % state["state"])
        if self.store.holder(run_id) is not None:
            raise OrchestratorError("the run is driven by a live process; pause it first")
        return state

    def answer(self, root, run_id, answers):
        """Record answers to business questions, all or none, and save the run.

        Each answer names the question, the respondent and their role, and the
        requirement revision and digest it was given for (see
        `clarification.apply_answers`). The run is not driven; call `resume`
        once no blocking question is open.
        """
        state = self._clarifiable(root, run_id)
        try:
            ledger, invalidation = clarification.apply_answers(state["clarification"], answers,
                                                               now=_now())
        except clarification.ClarificationError as exc:
            self.store.event(run_id, "answer-refused", reasons=exc.problems)
            self._rec(state, "clarification_answer_refused", actor="orchestrator:clarification",
                      status="refused", payload={"reasons": list(exc.problems)})
            self._rec_summary(state)
            raise OrchestratorError("answer refused: %s" % exc) from None
        return self._after_change(state, ledger, invalidation, "answered")

    def revise_requirements(self, root, run_id, scope, analyzer=None):
        """Replace the business scope; stale work is invalidated, new questions asked."""
        state = self._clarifiable(root, run_id)
        try:
            ledger, invalidation = clarification.revise_requirements(
                state["clarification"], scope, now=_now(), analyzer=analyzer)
        except clarification.ClarificationError as exc:
            raise OrchestratorError("requirement revision refused: %s" % exc) from None
        if invalidation is None:
            return state
        return self._after_change(state, ledger, invalidation, "requirements-revised")

    def record_engineering_decision(self, root, run_id, decision):
        """Record a technical default that does not alter product behaviour."""
        state = self._clarifiable(root, run_id)
        try:
            state["clarification"] = clarification.record_engineering_decision(
                state["clarification"], decision, now=_now())
        except clarification.ClarificationError as exc:
            raise OrchestratorError("engineering decision refused: %s" % exc) from None
        self._store_save(state)
        self.store.event(run_id, "engineering-decision")
        self._rec_transition(state, "engineering-decision")
        self._sync_clarifications(state)
        self._rec_summary(state)
        return state

    def _after_change(self, state, ledger, invalidation, label):
        state["clarification"] = ledger
        stale = apply_invalidation(state, invalidation)
        if stale:
            state["state"], state["finishedAt"] = REPLAN_REQUIRED, _now()
            state["stopReason"] = ("requirements changed at revision %d: plans, task packets, "
                                   "approvals and evidence of %s are invalidated; plan and "
                                   "verify again in a new run"
                                   % (ledger["requirementRevision"], ", ".join(stale)))
        elif state["state"] == WAITING_FOR_INPUT:
            state["stopReason"] = waiting_reason(ledger) or (
                "the blocking questions are answered; resume the run")
        self._store_save(state)
        self.store.event(state["runId"], label, revision=ledger["requirementRevision"],
                         invalidated=stale)
        self._rec_transition(state, label)
        self._sync_clarifications(state)
        if stale:
            self._rec(state, "issue_raised", status="replan_required", payload={
                "category": "requirements-changed", "reason": state["stopReason"],
                "invalidatedTasks": stale})
            self._rec(state, "run_finished", status=REPLAN_REQUIRED,
                      key="finished:%d" % state["seq"],
                      payload={"stopReason": state["stopReason"]})
        self._rec_summary(state)
        return state

    @staticmethod
    def _requirement_problems(state, final):
        """Why the final result does not stand for the current business requirements."""
        ledger = state.get("clarification")
        if ledger is None:
            return []
        found = ["clarification question %s is open" % q["question_id"]
                 for q in clarification.open_questions(ledger, blocking_only=True)]
        found += ["final result: %s" % p for p in contracts.requirement_binding_problems(
            final.get("requirement"), clarification.binding(ledger))]
        evidence = (final.get("bundle") or {}).get("evidence") or []
        found += clarification.verification_problems(ledger, evidence)
        # Every check of the plan is mandatory: missing evidence blocks the claim.
        found += clarification.missing_evidence(evidence, {
            c["criterionId"] for t in state["plan"]["tasks"] for c in t["checks"]})
        return found

    def status(self, run_id, root=None):
        state = self.store.load(run_id)
        final = state.get("final") or {}
        if root is not None and final.get("bundle"):
            problems = review.check_bundle(str(root), final["bundle"])
            approval = final.get("approval")
            final["current"] = not problems
            final["approvalValid"] = bool(approval) and not problems and \
                runtime.approval_valid(approval, final.get("patchSha256"))
        return state

    # Recording

    def _recorder(self, state):
        """The recorder of the run, or None when recording is off or broken."""
        if not self.recording:
            return None
        run_id = state["runId"]
        if run_id not in self._recorders:
            try:
                self._recorders[run_id] = recorder.RunRecorder(
                    self.store.run_dir(run_id) / recorder.DIRECTORY, run_id)
            except (OSError, recorder.RecorderError) as exc:
                self._recorders[run_id] = None
                self._recording_problem(state, exc)
        return self._recorders[run_id]

    @staticmethod
    def _recording_problem(state, exc):
        problems = state.setdefault("recordingProblems", [])
        text = "%s: %s" % (exc.__class__.__name__, redaction.redact_secrets(str(exc))[:200])
        if len(problems) < 20 and text not in problems:
            problems.append(text)

    def _rec(self, state, event_type, **fields):
        """Record one event. A failure is noted in the run state and never raised."""
        rec = self._recorder(state)
        if rec is None:
            return None
        ledger = state.get("clarification")
        if ledger is not None and "requirement_revision" not in fields:
            fields["requirement_revision"] = ledger["requirementRevision"]
        try:
            return rec.record(event_type, **fields)
        except (OSError, recorder.RecorderError) as exc:
            self._recording_problem(state, exc)
            return None

    def _store_save(self, state):
        """Save the checkpoint with the recording watermark it was taken at."""
        rec = self._recorders.get(state["runId"]) if self.recording else None
        if rec is not None:
            state["recording"] = rec.watermark()
        self.store.save(state, record_of(state))

    def _rec_transition(self, state, label, task_id=""):
        task = state["tasks"].get(task_id) if task_id else None
        status = label if contracts.OUTCOME.match(label or "") else None
        payload = {"label": label, "checkpointSeq": state["seq"], "runState": state["state"]}
        if task is not None:
            payload.update(taskStatus=task["status"], attempt=task["attempt"],
                           failures=task["failures"], reason=task["reason"])
        if state.get("stopReason"):
            payload["stopReason"] = state["stopReason"]
        refs = [task[k] for k in ("artifact", "patch") if task is not None
                and label == "accepted" and isinstance(task.get(k), dict)]
        self._rec(state, "run_transition", task_id=task_id or None, status=status,
                  correlation_id=recorder.correlation(task_id, "a%d" % task["attempt"])
                  if task is not None else None, payload=payload, artifact_refs=refs,
                  key="transition:%s:%s:%d" % (label, task_id, state["seq"]))

    def _rec_summary(self, state):
        rec = self._recorder(state)
        if rec is None:
            return
        try:
            rec.write_summary()
        except (OSError, recorder.RecorderError) as exc:
            self._recording_problem(state, exc)

    def _sync_clarifications(self, state):
        """Record every clarification ledger history entry not recorded yet."""
        ledger = state.get("clarification")
        if ledger is None:
            return
        for entry in ledger.get("history") or []:
            name = entry.get("event", "")
            kind = name if name in ("requirements_revised", "engineering_decision") \
                else "clarification_%s" % name
            if kind not in contracts.RUN_EVENT_STREAMS:
                continue
            snapshot = entry.get("snapshot") or {}
            payload = {k: v for k, v in entry.items() if k not in ("snapshot", "seq")}
            payload["ledgerSeq"] = entry.get("seq")
            payload.update({k: snapshot[k] for k in (
                "category", "source_of_ambiguity", "question_text", "reason", "impact",
                "blocking", "status", "authorized_respondent", "answered_by",
                "respondent_role", "answer", "answer_timestamp", "answer_revision",
                "affected_tasks", "affected_verification_criteria", "requirement_ids")
                if k in snapshot})
            actor = snapshot.get("answered_by") if name == "answered" else None
            status = snapshot.get("status") if snapshot else None
            self._rec(state, kind, actor=actor or "orchestrator:clarification",
                      status=status if contracts.OUTCOME.match(status or "") else "recorded",
                      requirement_revision=entry.get("requirementRevision"),
                      correlation_id=recorder.correlation(entry.get("questionId") or "ledger"),
                      payload=payload, key="clarification:%s" % entry.get("seq"))

    def _reconcile_recording(self, state):
        """Compare the recording with the checkpoint being resumed and record the gaps."""
        rec = self._recorder(state)
        if rec is None:
            return
        for problem in rec.reconcile(state.get("recording")):
            self._rec(state, "issue_raised", actor="recorder:main", status="failed",
                      payload={"category": "recording-integrity", "reason": problem})
        recorded = [e["payload"].get("checkpointSeq") for e in rec.events
                    if e["event_type"] == "run_transition"]
        recorded = [n for n in recorded if isinstance(n, int)]
        last = max(recorded) if recorded else 0
        if last < state["seq"]:
            self._rec(state, "recording_gap", actor="recorder:main", status="gap",
                      payload={"checkpointSeq": state["seq"], "lastRecordedCheckpointSeq": last},
                      unavailable=[("transition", "checkpoint %d was saved but the process "
                                    "stopped before its event was recorded; what changed "
                                    "is not known" % state["seq"])])

    def _rec_response(self, state, task_id, role, attempt, response):
        """Record what a specialist session reported: outcome, usage and tool calls."""
        response = response if isinstance(response, dict) else {}
        observes = tuple(getattr(self.runtime, "observes", ()))
        name = response.get("runtime") or getattr(self.runtime, "name", "unknown")
        raw = response.get("usage") if isinstance(response.get("usage"), dict) else {}
        usage, notes = {"calls": raw.get("calls")}, []
        for field in ("tokens", "costUsd", "seconds", "turns"):
            if field in observes and field in raw:
                usage[field] = raw[field]
            else:
                notes.append(("usage.%s" % field, "the %s runtime does not report it" % name))
        if not isinstance(response.get("exitCode"), int):
            notes.append(("exitCode", "the runtime gave no exit code"))
        observed = response.get("observed") if isinstance(response.get("observed"), dict) \
            else {}
        calls = observed.get("toolCalls")
        if not isinstance(calls, list):
            notes.append(("tool_calls", "the %s runtime output does not expose tool calls"
                          % name))
            calls = []
        record = self._response_record(response)
        correlation_id = recorder.correlation(task_id, role, "a%d" % attempt)
        self._rec(state, "agent_completed", actor="specialist:%s" % role, task_id=task_id,
                  status=response.get("status") if contracts.OUTCOME.match(
                      str(response.get("status") or "")) else "error",
                  correlation_id=correlation_id, unavailable=notes,
                  key="complete:%s:%s:%d" % (task_id, role, attempt),
                  payload={"role": role, "attempt": attempt, "runtime": name,
                           "exitCode": response.get("exitCode"), "usage": usage,
                           "verdict": record["verdict"], "summary": record["summary"],
                           "claims": record["claims"],
                           "permissionDenials": record["permissionDenials"],
                           "outputSha256": record["outputSha256"],
                           "toolCallsObserved": len(calls)})
        for index, call in enumerate(calls[:MAX_RECORDED_TOOL_CALLS]):
            if not isinstance(call, dict):
                continue
            outcome = str(call.get("status") or "")
            self._rec(state, "tool_call", actor="specialist:%s" % role, task_id=task_id,
                      status=outcome if contracts.OUTCOME.match(outcome) else None,
                      correlation_id=correlation_id,
                      key="tool:%s:%s:%d:%d" % (task_id, role, attempt, index),
                      payload={"index": index, "tool": str(call.get("tool", ""))[:40],
                               "target": self.redactor.text(str(call.get("target", "")), 300),
                               "isError": bool(call.get("isError"))})

    def _rec_verification(self, state, results, head, scope, task_id=None, attempt=None):
        for result in results:
            evidence = result.get("evidence") or {}
            accepted = result.get("accepted", result.get("verdict") == verifier.PASSED)
            verdict = result.get("verdict") or evidence.get("verdict")
            status = "passed" if accepted and verdict == verifier.PASSED else (
                verdict if verdict and verdict != verifier.PASSED else "rejected")
            command = evidence.get("command") or ""
            self._rec(state, "verification_run", actor="verifier:%s" % scope, task_id=task_id,
                      status=status if contracts.OUTCOME.match(str(status)) else "unknown",
                      correlation_id=recorder.correlation(task_id or "final", "a%s" % attempt
                                                          if attempt else ""),
                      payload={"scope": scope, "kind": check_kind(command),
                               "criterionId": result.get("criterionId")
                               or evidence.get("criterionId"),
                               "command": command, "verdict": verdict,
                               "accepted": bool(accepted),
                               "reasons": list(result.get("reasons") or []),
                               "failureClass": result.get("failureClass", ""),
                               "executedTests": evidence.get("executedTests"),
                               "exitCode": evidence.get("exitCode"), "revision": head,
                               "evidenceSha256": evidence.get(evidencecheck.DIGEST_FIELD, "")})

    def _rec_issue(self, state, task_id, reason, status, retrying, attempt):
        record = state["tasks"][task_id]
        correlation_id = recorder.correlation(task_id, "a%d" % attempt)
        self._rec(state, "issue_raised", task_id=task_id, status=status,
                  correlation_id=correlation_id,
                  payload={"category": issue_category(reason), "reason": reason,
                           "attempt": attempt, "failures": record["failures"],
                           "maxAttempts": state["settings"]["maxAttempts"],
                           "willRetry": retrying})
        if retrying:
            self._rec(state, "repair_attempt", task_id=task_id, status="retry",
                      correlation_id=correlation_id,
                      payload={"afterAttempt": attempt, "nextAttempt": attempt + 1,
                               "feedback": record.get("feedback", "")})

    # Driving

    def _save(self, state, ctx, label, task_id=""):
        now = self.clock()
        ctx.budget.add_seconds(now - ctx.last)
        ctx.last = now
        state["scheduler"] = ctx.sched.to_dict()
        state["budget"] = ctx.budget.to_dict()
        state["metrics"]["calls"] = ctx.budget.used["calls"]
        self._store_save(state)
        self.store.event(state["runId"], label, task_id, seq=state["seq"])
        self._rec_transition(state, label, task_id)
        self.hook("%s:%s" % (label, task_id) if task_id else label)

    def _workdir(self, state):
        if self.workroot:
            path = Path(self.workroot) / state["runId"]
        else:
            path = self.store.run_dir(state["runId"]) / "worktrees"
        path.mkdir(parents=True, exist_ok=True)
        return path

    def _add_worktree(self, ctx, revision, label):
        ctx.counter += 1
        path = ctx.workdir / ("%s-%d-%d" % (label, os.getpid(), ctx.counter))
        _git(ctx.root, "worktree", "add", "--detach", "-q", str(path), revision)
        return path

    def _remove_worktree(self, ctx, path):
        _git(ctx.root, "worktree", "remove", "--force", str(path), check=False)
        shutil.rmtree(path, ignore_errors=True)

    def _cleanup_worktrees(self, ctx):
        for child in ctx.workdir.iterdir() if ctx.workdir.is_dir() else []:
            if child.is_dir():
                self._remove_worktree(ctx, child)
        _git(ctx.root, "worktree", "prune", check=False)

    def _drive(self, root, state, resuming=False):
        run_id = state["runId"]
        self.store.acquire(run_id)
        ctx = _Context(root, state, self.store, self._workdir(state), self.clock)
        if resuming:
            self._reconcile(state, ctx)
        self._save(state, ctx, "driving")
        pool = concurrent.futures.ThreadPoolExecutor(
            max_workers=max(1, state["settings"]["concurrency"]))
        try:
            self._loop(state, ctx, pool)
        finally:
            pool.shutdown(wait=True, cancel_futures=True)
        self._finish(state, ctx)
        self._cleanup_worktrees(ctx)
        self._rec_summary(state)
        self.store.release(run_id)
        return state

    def _reconcile(self, state, ctx):
        """Bring a checkpoint of an interrupted run back to a consistent state."""
        self._cleanup_worktrees(ctx)
        for task_id, task in sorted(state["tasks"].items()):
            entry = ctx.sched.tasks[task_id]
            if entry["state"] == sched.RUNNING:
                ctx.sched.reclaim(task_id)  # the old lease token stops working
                task["status"] = T_QUEUED
                if task["attempts"] and task["attempts"][-1]["status"] == "dispatched":
                    task["attempts"][-1].update(status="interrupted",
                                                reason="the run stopped while this "
                                                       "attempt was in flight")
            elif entry["state"] == sched.QUEUED and task["status"] == T_CANCELLED:
                task["status"] = T_QUEUED
        state["resumedFromSeq"] = state["seq"]

    def _control(self, state, ctx):
        action = self.store.pending(state["runId"])
        if action and ctx.stop is None:
            ctx.stop = action
            state["stopReason"] = "%s requested" % ("pause" if action == "pause" else "cancel")
            self.store.event(state["runId"], "%s-requested" % action)

    def _loop(self, state, ctx, pool):
        flow = runtime.WORKFLOWS[state["workflow"]]
        tasks = {t["id"]: t for t in state["plan"]["tasks"]}
        ledger = state.get("clarification")
        if ledger is not None and clarification.scope_blocked(ledger):
            ctx.stop = "input"
            state["stopReason"] = waiting_reason(ledger)
            return
        self._preflight(state, ctx, tasks)
        if ctx.stop is not None:
            return
        if state["allocation"]["runRoles"] and state["architect"] is None:
            self._control(state, ctx)
            if ctx.stop is None:
                self._run_architect(state, ctx, tasks)
        noted = set(state.get("serializedPairs", []))
        while True:
            self._control(state, ctx)
            if ctx.stop is None:
                ready = [t for t in ctx.sched.ready() if not self._held(state, t)]
                room = state["settings"]["concurrency"] - len(ctx.inflight)
                for task_id in ready[:max(room, 0)]:
                    # Calls of in-flight tasks are charged when they return, so
                    # they are reserved here with every role still to run.
                    reserved = sum(len(state["tasks"][r["taskId"]]["roles"])
                                   for r, _ in ctx.inflight.values())
                    needed = len(state["tasks"][task_id]["roles"])
                    refusal = ctx.budget.dispatch_refusal(needed + reserved)
                    if refusal:
                        ctx.stop = "budget"
                        state["stopReason"] = "budget exceeded: %s" % refusal
                        self.store.event(state["runId"], "budget-exceeded", task_id,
                                         ceiling=refusal)
                        self._rec(state, "issue_raised", task_id=task_id, status="halted",
                                  payload={"category": "budget", "reason": state["stopReason"],
                                           "ceiling": refusal})
                        break
                    self._dispatch(state, ctx, pool, tasks[task_id], flow)
                    if ctx.stop is not None:
                        break
                self._note_serialization(state, ctx, noted)
            if not ctx.inflight:
                break
            done, _ = concurrent.futures.wait(
                list(ctx.inflight), return_when=concurrent.futures.FIRST_COMPLETED)
            self._control(state, ctx)  # a cancel that arrived meanwhile discards the answers
            for future in sorted(done, key=lambda f: ctx.inflight[f][0]["taskId"]):
                request, cwd = ctx.inflight.pop(future)
                self._complete(state, ctx, tasks[request["taskId"]], request, cwd,
                               future.result(), flow)

    # Capability binding and the mandatory review gate

    def _preflight(self, state, ctx, tasks):
        """Stop before any dispatch when a required capability is missing or the
        budget cannot hold the mandatory reviews. Run on start and on resume."""
        blockers = self._capability_blockers(state, tasks)
        state["capabilityBlockers"] = blockers
        if blockers:
            ctx.stop = "blocked"
            state["stopReason"] = "required capabilities are not available: %s" % "; ".join(
                "task %s: %s" % (b["taskId"], b["reason"]) for b in blockers[:5])
            self.store.event(state["runId"], "capability-blocked",
                             blockers=len(blockers))
            self._rec(state, "issue_raised", status="blocked", payload={
                "category": "capability", "reason": state["stopReason"],
                "blockers": blockers[:50]})
            return
        shortfall = self._mandatory_shortfall(state, ctx)
        if shortfall:
            ctx.stop = "budget"
            state["stopReason"] = "budget insufficient for the mandatory reviews: %s" % shortfall
            self.store.event(state["runId"], "budget-exceeded", ceiling="calls",
                             mandatory=True)
            self._rec(state, "issue_raised", status="halted", payload={
                "category": "budget", "reason": state["stopReason"], "ceiling": "calls",
                "mandatoryReview": True})

    def _capability_blockers(self, state, tasks):
        flow = runtime.WORKFLOWS[state["workflow"]]
        found = []
        for task_id in sorted(state["tasks"]):
            record = state["tasks"][task_id]
            if record["status"] == T_ACCEPTED or task_id not in tasks:
                continue
            task = tasks[task_id]
            checks = [(flow["taskRole"], True)]
            checks += [(role, False) for role in record.get("requiredReviews") or []]
            for role, task_role in checks:
                specialist, skills, required = self._selection(state, task, role, task_role)
                if not required:
                    continue
                if self.binder is None:
                    problems = [{"kind": "binder", "name": "capability-binder",
                                 "code": "absent",
                                 "reason": "no capability binder is configured, so %s for "
                                           "the %s role cannot be resolved"
                                           % (specialist, role)}]
                else:
                    # The same binding as a dispatch: the assets are read and
                    # must fit the guidance budget, not only exist in metadata.
                    problems = self._bind(state, task, role, task_role)[2]
                found += [dict(b, taskId=task_id, role=role) for b in problems]
        return found

    def _mandatory_shortfall(self, state, ctx):
        """Why the calls left cannot hold every remaining task with its mandatory
        reviews, or None (also when no task declares a mandatory review)."""
        pending = [r for r in state["tasks"].values() if r["status"] != T_ACCEPTED]
        if not any(r.get("requiredReviews") for r in pending):
            return None
        needed = sum(1 + len(r.get("requiredReviews") or []) for r in pending)
        left = ctx.budget.limits["maxCalls"] - ctx.budget.used["calls"]
        if needed <= left:
            return None
        return ("%d calls are needed for the remaining tasks and their mandatory reviews and "
                "%d of maxCalls %d are left" % (needed, max(left, 0),
                                                ctx.budget.limits["maxCalls"]))

    @staticmethod
    def _selection(state, task, role, task_role):
        """`(specialist, skills, required)` of one dispatch. The task role gets the
        plan's specialist and skills; any other role gets its own specialist.
        Declared capabilities and the specialist of a mandatory review are
        required; a role's own specialist is not."""
        if task_role and (task.get("specialist") or task.get("skills")):
            return (task.get("specialist") or runtime.ROLES[role]["capability"],
                    list(task.get("skills") or []), True)
        record = state["tasks"].get(task["id"]) or {}
        if not task_role and role in (record.get("requiredReviews") or []):
            return runtime.REQUIRED_REVIEWS[role], [], True
        return runtime.ROLES[role]["capability"], [], False

    def _bind(self, state, task, role, task_role):
        """`(binding, guidance, blockers)` of one dispatch.

        The binding records the execution role, the suggested, selected and
        supplied capabilities separately, what was not supplied and why, the
        expected output kind, and that no native subagent was invoked. The
        guidance is the text to send; it is kept in the request only. Blockers
        are returned only for a required capability.
        """
        specialist, skills, required = self._selection(state, task, role, task_role)
        declared = task_role and bool(task.get("specialist"))
        binding = {
            "executionRole": role, "authority": "execution-role",
            "suggested": [dict(r) for r in task.get("suggestedCapabilities") or []]
            if task_role else [],
            "selected": {"specialist": specialist, "skills": list(skills),
                         "source": "plan" if declared or skills else (
                             "mandatory-review" if required else "role-default")},
            "supplied": {"via": "none", "specialist": None, "skills": [], "bytes": 0,
                         "budgetBytes": GUIDANCE_BUDGET_BYTES},
            "notSupplied": [], "required": required,
            "expectedOutput": runtime.ROLES[role]["outputKinds"][0],
            "nativeSubagentInvoked": False}
        if self.binder is None:
            blockers = [{"kind": "binder", "name": "capability-binder", "code": "absent",
                         "reason": "no capability binder is configured"}]
            binding["notSupplied"] = [{"kind": "agent", "name": specialist, "code": "absent",
                                       "reason": blockers[0]["reason"]}]
            return binding, [], blockers if required else []
        try:
            bound = self.binder.bind(specialist, skills, runtime.ROLES[role]["outputKinds"])
        except Exception as exc:  # noqa: BLE001 - any binder failure leaves nothing supplied
            bound = {"specialist": None, "skills": [], "outputKind": None, "blockers": [
                {"kind": "agent", "name": specialist, "code": "unreadable",
                 "reason": "the capability binder failed (%s)" % exc.__class__.__name__}]}
        blockers = list(bound["blockers"])
        items = ([bound["specialist"]] if bound["specialist"] else []) + list(bound["skills"])
        chosen = packets.guidance(items, GUIDANCE_BUDGET_BYTES)
        blockers += [{"kind": o["kind"], "name": o["name"], "code": "budget",
                      "reason": "%s %s (%d bytes) does not fit the guidance budget of %d "
                                "bytes" % (o["kind"], o["name"], o["bytes"],
                                           GUIDANCE_BUDGET_BYTES)}
                     for o in chosen["omitted"]]
        binding["notSupplied"] = [{k: b[k] for k in ("kind", "name", "code", "reason")}
                                  for b in blockers]
        if bound.get("outputKind"):
            binding["expectedOutput"] = bound["outputKind"]
        meta = [{k: item[k] for k in ("kind", "name", "id", "assetPath", "sha256", "bytes")}
                for item in chosen["chosen"]]
        binding["supplied"].update(
            via=runtime.SUPPLIED_VIA if meta else "none", bytes=chosen["bytes"],
            specialist=next((m for m in meta if m["kind"] == "agent"), None),
            skills=[m for m in meta if m["kind"] == "skill"])
        if required and binding["supplied"]["specialist"] is None and not blockers:
            blockers.append({"kind": "agent", "name": specialist, "code": "unreadable",
                             "reason": "the guidance of %s was not supplied" % specialist})
        return binding, chosen["chosen"], blockers if required else []

    def _held(self, state, task_id):
        """Whether an open blocking question holds the task back; the reason is noted."""
        ledger = state.get("clarification")
        if ledger is None:
            return False
        blockers = clarification.task_blockers(ledger, task_id)
        record = state["tasks"][task_id]
        if blockers:
            reason = "waiting for clarification %s" % ", ".join(blockers)
            if record["reason"] != reason:
                record["reason"] = reason
                self.store.event(state["runId"], "held-for-input", task_id, questions=blockers)
            return True
        if record["reason"].startswith("waiting for clarification"):
            record["reason"] = ""
        return False

    def _note_serialization(self, state, ctx, noted):
        running = [t for t in ctx.sched.tasks.values() if t["state"] == sched.RUNNING]
        for task in ctx.sched.tasks.values():
            if task["state"] != sched.QUEUED or any(
                    ctx.sched.tasks[d]["state"] != sched.INTEGRATED
                    for d in task["dependencies"]):
                continue
            for other in running:
                common = sorted({a for a in task["allowedPaths"] for b in other["allowedPaths"]
                                 if _overlap(a, b)})
                key = "%s>%s" % (other["id"], task["id"])
                if common and key not in noted:
                    noted.add(key)
                    state.setdefault("serializedPairs", []).append(key)
                    state["metrics"]["serializations"] += 1
                    self.store.event(state["runId"], "serialized", task["id"],
                                     waitsFor=other["id"], paths=common)

    def _call(self, request):
        try:
            return self.runtime.invoke(request)
        except TimeoutError:
            status, summary = runtime.TIMEOUT, "the runtime timed out"
        except Exception as exc:  # noqa: BLE001 - any runtime failure is one failed attempt
            status, summary = runtime.ERROR, "runtime error (%s)" % exc.__class__.__name__
        response = {k: request[k] for k in ("runId", "taskId", "role", "attempt",
                                            "leaseToken", "baseRevision")}
        response.update(status=status, summary=summary, claims={}, permissionDenials=[],
                        usage=runtime.empty_usage(), outputSha256="", exitCode=-1,
                        runtime=getattr(self.runtime, "name", "unknown"))
        return response

    def _session_limits(self, state, ctx):
        session = state["settings"]["session"]
        left = ctx.budget.limits["maxSeconds"] - ctx.budget.used["seconds"]
        timeout = max(1, int(min(session["timeoutSeconds"], left)))
        budget_usd = max(0.01, min(session["budgetUsd"], ctx.budget.remaining_usd()))
        return timeout, budget_usd

    def _packet(self, state, task, role, extra=()):
        records = [{"id": "profile", "project": state["runId"], "kind": "interface",
                    "text": json.dumps(state["profile"]["summary"], sort_keys=True),
                    "tasks": [task["id"]]},
                   {"id": "goal", "project": state["runId"], "kind": "criterion",
                    "text": task["goal"], "tasks": [task["id"]]}]
        agreement = state["plan"].get("agreement")
        if agreement:
            records.append({"id": "agreement", "project": state["runId"], "kind": "decision",
                            "text": json.dumps(agreement, sort_keys=True),
                            "tasks": [task["id"]]})
        if (state.get("architect") or {}).get("status") == runtime.COMPLETED:
            records.append({"id": "architect", "project": state["runId"], "kind": "decision",
                            "text": state["architect"]["summary"], "tasks": [task["id"]]})
        for dep in task["dependencies"]:
            done = state["tasks"].get(dep) or {}
            records.append({"id": "dependency-%s" % dep, "project": state["runId"],
                            "kind": "interface", "tasks": [task["id"]],
                            "text": "Task %s is accepted. %s" % (dep, done.get("summary") or "")})
        feedback = (state["tasks"].get(task["id"]) or {}).get("feedback")
        if feedback:
            records.append({"id": "feedback", "project": state["runId"], "kind": "note",
                            "text": feedback, "tasks": [task["id"]]})
        records += list(extra)
        ledger = state.get("clarification")
        requirement = clarification.binding(ledger) if ledger is not None else None
        context = packets.build(task, state["runId"], records, budget_chars=PACKET_CHARS,
                                requirement=requirement)
        return {"task": {"id": task["id"], "title": task["title"], "goal": task["goal"],
                         "allowedPaths": task["allowedPaths"],
                         "checks": [c["criterionId"] for c in task["checks"]]},
                "workflow": state["workflow"], "role": role, "context": context}

    def _model_for(self, state, ctx, task, role):
        """The model of one session: the runtime default, or with adaptive
        routing the tier route_model picks from the task's size, risk and the
        tokens left in the budget. Each decision is kept in the run state."""
        if state["plan"].get("modelRouting") != "adaptive":
            return None
        decision = route_task(task, role, ctx.budget.limits["maxTokens"]
                              - ctx.budget.used["tokens"])
        state.setdefault("modelRoutes", {})["%s/%s" % (task["id"], role)] = {
            k: decision[k] for k in ("tier", "model", "requestedTier", "downgraded",
                                     "refused", "rationale")}
        return decision["model"]

    def _request(self, state, ctx, task, role, attempt, token, base, cwd, extra=(),
                 packet=None, binding=None, guidance=None):
        timeout, budget_usd = self._session_limits(state, ctx)
        if packet is None:
            packet = self._packet(state, task, role, extra)
        return runtime.make_request(
            run_id=state["runId"], task_id=task["id"], role=role, attempt=attempt,
            lease_token=token, base_revision=base, packet=packet, cwd=cwd,
            allowed_paths=task["allowedPaths"], timeout_seconds=timeout,
            budget_usd=budget_usd, model=self._model_for(state, ctx, task, role),
            binding=binding, guidance=guidance)

    def _run_architect(self, state, ctx, tasks):
        if ctx.budget.dispatch_refusal(1):
            state["architect"] = {"status": "skipped", "summary": "",
                                  "reason": "budget"}
            return
        cwd = self._add_worktree(ctx, state["baseRevision"], "architect")
        whole = {"id": "PLAN", "title": state["plan"]["title"],
                 "goal": "\n".join("%s: %s" % (t["id"], t["goal"]) for t in tasks.values()),
                 "allowedPaths": sorted({p for t in tasks.values() for p in t["allowedPaths"]}),
                 "dependencies": [], "checks": []}
        binding, guidance, _ = self._bind(state, whole, "architect", False)
        request = self._request(state, ctx, whole, "architect", 1, 0,
                                state["baseRevision"], cwd, binding=binding, guidance=guidance)
        self._rec(state, "agent_dispatched", actor="specialist:architect", status="dispatched",
                  correlation_id="architect", key="dispatch:architect:%d" % state["seq"],
                  payload={"role": "architect", "attempt": 1, "model": request.get("model"),
                           "capability": state["capabilities"].get("architect"),
                           "capabilityBinding": binding,
                           "tools": request.get("tools"), "writes": request.get("writes"),
                           "packetSha256": _sha(json.dumps(request.get("packet"),
                                                           sort_keys=True))})
        response = self._call(request)
        self._rec_response(state, "PLAN", "architect", 1, response)
        ctx.budget.charge(response.get("usage"))
        changed = self._changed(cwd)
        self._remove_worktree(ctx, cwd)
        state["architect"] = {"status": response.get("status"),
                              "summary": self.redactor.text(response.get("summary", "")),
                              "outputSha256": response.get("outputSha256", ""),
                              "readOnlyRespected": not changed, "capabilityBinding": binding}
        if response.get("status") == runtime.BLOCKED:
            ctx.stop = "blocked"
            state["stopReason"] = "the runtime is blocked: %s" % state["architect"]["summary"]
            # Forget the blocked attempt so orchestrate-resume runs the architect again.
            state["architect"] = None
        self._save(state, ctx, "architect-done")

    def _dispatch(self, state, ctx, pool, task, flow):
        record = state["tasks"][task["id"]]
        ledger = state.get("clarification")
        base = state["integrationHead"]
        revision = base
        if state["workflow"] == "pr-review" and "review" in state["plan"]:
            revision = state["plan"]["review"]["head"]
        extra = []
        if state["workflow"] == "pr-review" and "review" in state["plan"]:
            diff = diff_bytes(ctx.root, state["plan"]["review"]["base"], revision)
            extra.append({"id": "diff", "project": state["runId"], "kind": "code",
                          "tasks": [task["id"]],
                          "text": diff.decode("utf-8", "replace")[:PACKET_CHARS // 2]})
        packet = self._packet(state, task, flow["taskRole"], extra)
        if ledger is not None:
            # The gate and the packet binding are checked here as well as in
            # the loop, and before the task is started, so a blocked dispatch
            # leaves no running task, attempt or worktree behind.
            try:
                clarification.assert_dispatchable(ledger, task["id"], packet["context"])
            except clarification.ClarificationBlocked as exc:
                raise OrchestratorError(str(exc)) from None
        # The specialist and skills are bound before the task is started too: a
        # required capability that went missing stops the run as blocked.
        binding, guidance, blockers = self._bind(state, task, flow["taskRole"], True)
        if blockers:
            ctx.stop = "blocked"
            state["capabilityBlockers"] = [dict(b, taskId=task["id"], role=flow["taskRole"])
                                           for b in blockers]
            state["stopReason"] = "required capabilities are not available: task %s: %s" % (
                task["id"], "; ".join(b["reason"] for b in blockers[:5]))
            self._rec(state, "issue_raised", task_id=task["id"], status="blocked", payload={
                "category": "capability", "reason": state["stopReason"],
                "blockers": state["capabilityBlockers"]})
            return
        token = ctx.sched.start(task["id"])
        record["attempt"] += 1
        record.update(status=T_RUNNING, leaseToken=token, base=base)
        gate = record.get("reviewGate")
        if gate is not None and gate.get("verdicts"):
            # Verdicts of an earlier attempt never count for a new patch.
            gate["stale"] = (gate.get("stale", []) + list(gate["verdicts"].values())
                             )[-MAX_STALE_VERDICTS:]
            gate["verdicts"] = {}
        if ledger is not None:
            record["requirement"] = clarification.binding(ledger)
        cwd = self._add_worktree(ctx, revision, "task-%s" % task["id"])
        request = self._request(state, ctx, task, flow["taskRole"], record["attempt"], token,
                                base, cwd, extra, packet=packet, binding=binding,
                                guidance=guidance)
        record["attempts"].append({"attempt": record["attempt"], "leaseToken": token,
                                   "base": base, "role": flow["taskRole"],
                                   "status": "dispatched", "reason": "",
                                   "startedAt": _now(), "capabilityBinding": binding})
        self._save(state, ctx, "dispatched", task["id"])
        role = flow["taskRole"]
        self._rec(state, "agent_dispatched", actor="specialist:%s" % role, task_id=task["id"],
                  status="dispatched",
                  correlation_id=recorder.correlation(task["id"], role, "a%d" % record["attempt"]),
                  key="dispatch:%s:%d" % (task["id"], record["attempt"]),
                  payload={"role": role, "attempt": record["attempt"], "leaseToken": token,
                           "baseRevision": base, "model": request.get("model"),
                           "capability": state["capabilities"].get(role),
                           "capabilityBinding": binding,
                           "tools": request.get("tools"), "writes": request.get("writes"),
                           "allowedPaths": task["allowedPaths"],
                           "packetSha256": _sha(json.dumps(packet, sort_keys=True)),
                           "packetChars": len(json.dumps(packet, sort_keys=True))})
        future = pool.submit(self._call, request)
        ctx.inflight[future] = (request, cwd)

    def expected_identity(self, state, ctx, task_id, role):
        record = state["tasks"][task_id]
        entry = ctx.sched.tasks[task_id]
        return {"runId": state["runId"], "taskId": task_id, "role": role,
                "attempt": record["attempt"], "leaseToken": entry["token"],
                "baseRevision": record["base"]}

    @staticmethod
    def _changed(cwd):
        done = _git(cwd, "status", "--porcelain", check=False)
        return done.returncode != 0 or bool(done.stdout.strip())

    def _claims_record(self, claims):
        """Model claims bounded and redacted before they reach record.json."""
        claims = claims if isinstance(claims, dict) else {}
        kept = {}
        if claims.get("status") in runtime.RESPONSE_STATUSES:
            kept["status"] = claims["status"]
        if claims.get("verdict") in (runtime.APPROVE, runtime.CHANGES_REQUESTED):
            kept["verdict"] = claims["verdict"]
        files = claims.get("filesChanged")
        if isinstance(files, list):
            kept["filesChanged"] = [self.redactor.text(str(p), 300) for p in files[:100]]
        if "testsClaimed" in claims:
            try:
                kept["testsClaimed"] = runtime._number(claims["testsClaimed"], int)
            except (OverflowError, ValueError):
                kept["testsClaimed"] = 0
        return kept

    def _response_record(self, response):
        return {"status": response.get("status"),
                "summary": self.redactor.text(response.get("summary", "")),
                "verdict": response.get("verdict"),
                "claims": self._claims_record(response.get("claims")),
                "usage": response.get("usage") or {},
                "permissionDenials": [
                    {"tool": d.get("tool", ""), "target": self.redactor.text(
                        str(d.get("target", "")), 300)}
                    for d in response.get("permissionDenials") or [] if isinstance(d, dict)],
                "outputSha256": response.get("outputSha256", "")}

    def _complete(self, state, ctx, task, request, cwd, response, flow):
        task_id = task["id"]
        record = state["tasks"][task_id]
        attempt = record["attempts"][-1]
        ctx.budget.charge(response.get("usage") if isinstance(response, dict) else None)
        attempt["response"] = self._response_record(response if isinstance(response, dict)
                                                    else {})
        attempt["finishedAt"] = _now()
        self._rec_response(state, task_id, flow["taskRole"], record["attempt"], response)
        stale = runtime.stale_reasons(response, self.expected_identity(
            state, ctx, task_id, flow["taskRole"]))
        try:
            if stale:
                state["metrics"]["staleRejected"] += 1
                self._remove_worktree(ctx, cwd)
                return self._fail(state, ctx, task, "stale response rejected: %s"
                                  % "; ".join(stale))
            if ctx.stop == "cancel":
                self._remove_worktree(ctx, cwd)
                ctx.sched.finish(task_id, record["leaseToken"], ok=False)
                record["status"] = T_CANCELLED
                attempt.update(status="discarded", reason="the run was cancelled")
                return self._save(state, ctx, "discarded", task_id)
            status = response["status"]
            if status == runtime.BLOCKED:
                self._remove_worktree(ctx, cwd)
                ctx.sched.reclaim(task_id)
                record["status"] = T_QUEUED
                attempt.update(status="blocked", reason=attempt["response"]["summary"])
                ctx.stop = "blocked"
                state["stopReason"] = "the runtime is blocked: %s" % attempt["response"]["summary"]
                self._rec_issue(state, task_id, state["stopReason"], "blocked", False,
                                record["attempt"])
                return self._save(state, ctx, "blocked", task_id)
            if status == runtime.PERMISSION_DENIED:
                self._remove_worktree(ctx, cwd)
                state["metrics"]["permissionDenied"] += 1
                denied = attempt["response"]["permissionDenials"]
                fallback = {"taskId": task_id, "attempt": record["attempt"],
                            "denials": denied,
                            "fallback": "no patch was accepted for this attempt; the task "
                                        "is reported as failed, not as done"}
                state["permissionFallbacks"].append(fallback)
                return self._fail(state, ctx, task, "permission denied: %s" % ", ".join(
                    "%s %s" % (d["tool"], d["target"]) for d in denied), retry=False)
            if status != runtime.COMPLETED:
                self._remove_worktree(ctx, cwd)
                return self._fail(state, ctx, task, "specialist %s: %s"
                                  % (status, attempt["response"]["summary"][:200]))
            if not flow["writes"]:
                changed = self._changed(cwd)
                self._remove_worktree(ctx, cwd)
                if changed:
                    return self._fail(state, ctx, task, "a read-only specialist changed "
                                      "files", retry=False)
                return self._accept_reading(state, ctx, task, response)
            patch = self._capture(cwd, record["base"])
            self._remove_worktree(ctx, cwd)
            return self._accept_writing(state, ctx, task, response, patch)
        except (worker.GitError, OSError, subprocess.SubprocessError,
                review.ReviewError) as exc:
            return self._fail(state, ctx, task, "environment error (%s)"
                              % exc.__class__.__name__)

    @staticmethod
    def _capture(cwd, base):
        _git(cwd, "add", "-A")
        return _git(cwd, "diff", "--cached", "--binary", "--no-ext-diff", "--no-textconv",
                    base).stdout.decode("utf-8", "replace")

    def _fail(self, state, ctx, task, reason, retry=True):
        task_id = task["id"]
        record = state["tasks"][task_id]
        attempt = record["attempts"][-1]
        attempt.update(status="failed", reason=reason)
        record["failures"] += 1
        record["feedback"] = "Attempt %d was rejected: %s" % (record["attempt"], reason)
        entry = ctx.sched.tasks[task_id]
        if entry["state"] == sched.RUNNING and entry["token"] == record["leaseToken"]:
            ctx.sched.finish(task_id, record["leaseToken"], ok=False)
        elif entry["state"] == sched.RUNNING:
            ctx.sched.reclaim(task_id)
            entry["state"] = sched.FAILED
        limit = state["settings"]["maxAttempts"]
        retrying = bool(retry and record["failures"] < limit
                        and ctx.sched.tasks[task_id]["state"] == sched.FAILED)
        self._rec_issue(state, task_id, reason, "failed", retrying, record["attempt"])
        if retrying:
            ctx.sched.retry(task_id)
            state["metrics"]["retries"] += 1
            record["status"] = T_QUEUED
            record["reason"] = reason
            return self._save(state, ctx, "retry", task_id)
        record["status"] = T_FAILED
        record["reason"] = reason if not retry else "%s (attempts exhausted: %d of %d)" % (
            reason, record["failures"], limit)
        return self._save(state, ctx, "task-failed", task_id)

    def _stale_requirement(self, state, record):
        ledger = state.get("clarification")
        if ledger is None:
            return []
        return contracts.requirement_binding_problems(record.get("requirement"),
                                                      clarification.binding(ledger))

    def _accept_reading(self, state, ctx, task, response):
        record = state["tasks"][task["id"]]
        stale = self._stale_requirement(state, record)
        if stale:
            return self._fail(state, ctx, task, "stale requirement: %s" % "; ".join(stale),
                              retry=False)
        summary = redaction.redact_secrets(self.redactor.text(response.get("summary", "")))
        record["summary"] = summary
        record["artifact"] = self.store.write_artifact(state["runId"], "summary", summary,
                                                       require_clean=True)
        record["verdict"] = response.get("verdict")
        ctx.sched.finish(task["id"], record["leaseToken"], ok=True)
        ctx.sched.integrate(task["id"])
        record["status"] = T_ACCEPTED
        record["attempts"][-1]["status"] = "accepted"
        return self._save(state, ctx, "accepted", task["id"])

    def _checks_verify(self, state, task, collected):
        options = {"timeout": self.verify_timeout, "pattern": state["plan"]["resultGlob"],
                   "allowed": state["plan"]["allowedTasks"]}

        def verify(worktree, head):
            results = []
            for check in task["checks"]:
                result = verifier.verify(worktree, check["task"], check["criterionId"], head,
                                         **options)
                results.append(result)
                if result["verdict"] != verifier.PASSED:
                    break
            collected[head] = [r["evidence"] for r in results]
            if not results:
                return {"verdict": verifier.PASSED, "failureClass": "",
                        "evidence": {"revision": head}}
            return results[-1]
        return verify

    def independent_verification(self, state, ctx, checks, head, claim=None, task_id=None):
        """Run every check again in a fresh worktree at `head`; gate each record.

        Each result is recorded as a verification run of the task, or of the
        final integrated result when `task_id` is None.
        """
        options = {"timeout": self.verify_timeout, "pattern": state["plan"]["resultGlob"],
                   "allowed": state["plan"]["allowedTasks"]}
        path = self._add_worktree(ctx, head, "verify")
        results = []
        try:
            ledger = state.get("clarification")
            for check in checks:
                result = verifier.verify(path, check["task"], check["criterionId"], head,
                                         **options)
                if ledger is not None:
                    result["evidence"] = clarification.bind_evidence(result["evidence"], ledger)
                accepted, reasons = verifier.gate(result["evidence"], head, claim)
                if ledger is not None:
                    reasons = reasons + clarification.evidence_problems(result["evidence"],
                                                                        ledger)
                    accepted = accepted and not reasons
                results.append({"criterionId": check["criterionId"], "accepted": accepted,
                                "reasons": reasons, "verdict": result["verdict"],
                                "failureClass": result["failureClass"],
                                "executedTests": result["evidence"]["executedTests"],
                                "evidence": result["evidence"]})
        finally:
            self._remove_worktree(ctx, path)
        attempt = (state["tasks"].get(task_id) or {}).get("attempt") if task_id else None
        self._rec_verification(state, results, head, "independent" if task_id else "final",
                               task_id, attempt)
        return results

    def _review(self, state, ctx, task, role, head, digest):
        """One read-only reviewer on the verified head.

        Returns `(approved, note, blocked)`. A mandatory review records its
        verdict in the task's review gate, whatever it is; one whose canonical
        specialist cannot be supplied is not dispatched and blocks the run.
        """
        record = state["tasks"][task["id"]]
        mandatory = role in (record.get("requiredReviews") or [])
        binding, guidance, blockers = self._bind(state, task, role, False)
        correlation_id = recorder.correlation(task["id"], role, "a%d" % record["attempt"])
        if blockers:
            note = "the mandatory %s review is unavailable: %s" % (
                role, "; ".join(b["reason"] for b in blockers[:5]))
            self._gate_verdict(record, role, "unavailable", digest, head, binding, False, {})
            state["capabilityBlockers"] = [dict(b, taskId=task["id"], role=role)
                                           for b in blockers]
            return False, note, True
        path = self._add_worktree(ctx, head, "review-%s" % task["id"])
        try:
            diff = diff_bytes(ctx.root, record["base"], head).decode("utf-8", "replace")
            extra = [{"id": "patch", "project": state["runId"], "kind": "code",
                      "tasks": [task["id"]], "text": diff[:PACKET_CHARS // 2]}]
            request = self._request(state, ctx, task, role, record["attempt"],
                                    record["leaseToken"], record["base"], path, extra,
                                    binding=binding, guidance=guidance)
            self._rec(state, "agent_dispatched", actor="specialist:%s" % role,
                      task_id=task["id"], status="dispatched", correlation_id=correlation_id,
                      key="dispatch:%s:%s:%d" % (task["id"], role, record["attempt"]),
                      payload={"role": role, "attempt": record["attempt"],
                               "leaseToken": record["leaseToken"],
                               "baseRevision": record["base"], "model": request.get("model"),
                               "capability": state["capabilities"].get(role),
                               "capabilityBinding": binding, "mandatoryReview": mandatory,
                               "patchSha256": digest, "revision": head,
                               "tools": request.get("tools"), "writes": request.get("writes")})
            response = self._call(request)
            ctx.budget.charge(response.get("usage"))
            changed = self._changed(path)
        finally:
            self._remove_worktree(ctx, path)
        self._rec_response(state, task["id"], role, record["attempt"], response)
        note = self._response_record(response)
        note.update(role=role, patchSha256=digest)
        verdict = response.get("verdict") if response.get("status") == runtime.COMPLETED \
            else response.get("status")
        self._rec(state, "verification_run", actor="specialist:%s" % role, task_id=task["id"],
                  status=verdict if contracts.OUTCOME.match(str(verdict or "")) else "unknown",
                  correlation_id=recorder.correlation(task["id"], role,
                                                      "a%d" % record["attempt"]),
                  payload={"scope": "review", "kind": "security" if "security" in role
                           else "review", "role": role, "verdict": verdict,
                           "patchSha256": digest, "revision": head,
                           "readOnlyRespected": not changed, "mandatoryReview": mandatory,
                           "exitCode": response.get("exitCode")})
        note["capabilityBinding"] = binding
        record["attempts"][-1].setdefault("reviews", []).append(note)
        stale = runtime.stale_reasons(response, self.expected_identity(
            state, ctx, task["id"], role))
        if mandatory:
            outcome = "stale" if stale else verdict
            self._gate_verdict(record, role, outcome, digest, head, binding,
                               not stale and not changed and not runtime.ROLES[role]["writes"],
                               response)
        if stale:
            state["metrics"]["staleRejected"] += 1
            return False, "stale review rejected: %s" % "; ".join(stale), False
        if changed:
            return False, "the %s changed files" % role, False
        if response["status"] == runtime.BLOCKED:
            return False, "the runtime is blocked", True
        if response["status"] != runtime.COMPLETED:
            return False, "the %s did not complete (%s)" % (role, response["status"]), False
        if response.get("verdict") != runtime.APPROVE:
            return False, "the %s requested changes: %s" % (role, note["summary"][:300]), False
        return True, "", False

    @staticmethod
    def _gate_verdict(record, role, verdict, digest, head, binding, independent, response):
        """Record the verdict of a mandatory review in the task's review gate."""
        gate = record.setdefault("reviewGate", {"required": list(record.get(
            "requiredReviews") or []), "verdicts": {}, "stale": []})
        supplied = (binding.get("supplied") or {}).get("specialist") or {}
        gate["verdicts"][role] = {
            "role": role, "verdict": verdict if isinstance(verdict, str) else "unknown",
            "patchSha256": digest, "revision": head, "base": record["base"],
            "attempt": record["attempt"], "leaseToken": record["leaseToken"],
            "specialist": supplied.get("name"), "specialistSha256": supplied.get("sha256"),
            "independent": bool(independent),
            "outputSha256": (response or {}).get("outputSha256", ""), "at": _now()}

    def _accept_writing(self, state, ctx, task, response, patch):
        task_id = task["id"]
        record = state["tasks"][task_id]
        stale = self._stale_requirement(state, record)
        if stale:
            return self._fail(state, ctx, task, "stale requirement: %s" % "; ".join(stale),
                              retry=False)
        if not patch.strip():
            return self._fail(state, ctx, task, "the specialist changed nothing")
        collected = {}
        outcome = worker.run_task(str(ctx.root), record["base"], task,
                                  lambda _task, _feedback: patch,
                                  self._checks_verify(state, task, collected),
                                  max_repairs=0, workroot=str(ctx.workdir))
        for tested, evidence in collected.items():
            self._rec_verification(state, [{"evidence": e, "verdict": e.get("verdict")}
                                           for e in evidence], tested, "worker", task_id,
                                   record["attempt"])
        if outcome["status"] != worker.VERIFIED:
            reason = outcome["reason"]
            if "allowed paths" in reason or "protected path" in reason:
                state["metrics"]["scopeRejected"] += 1
            if "no test" in reason or "no-tests" in reason:
                state["metrics"]["zeroTestRejected"] += 1
            return self._fail(state, ctx, task, "worker: %s" % reason)
        head = outcome["head"]
        claim = {"status": "passed"} if (response.get("claims") or {}).get(
            "testsClaimed") else None
        independent = self.independent_verification(state, ctx, task["checks"], head, claim,
                                                     task_id=task_id)
        record["independentVerification"] = [
            {k: v for k, v in r.items() if k != "evidence"}
            | {"evidenceSha256": r["evidence"].get(evidencecheck.DIGEST_FIELD, "")}
            for r in independent]
        if any("no test was executed" in r["reasons"] for r in independent):
            state["metrics"]["zeroTestRejected"] += 1
        if task["checks"] and not all(r["accepted"] for r in independent):
            bad = [r for r in independent if not r["accepted"]]
            return self._fail(state, ctx, task, "independent verification rejected %s: %s"
                              % (bad[0]["criterionId"], "; ".join(bad[0]["reasons"])))
        bundle = review.build_bundle(str(ctx.root), record["base"], head,
                                     [r["evidence"] for r in independent], task_ids=[task_id])
        if task["checks"] and not bundle["ready"]:
            return self._fail(state, ctx, task, "the review bundle is not ready: %s"
                              % ("; ".join(bundle["evidenceProblems"]) or "no evidence"))
        digest = bundle["patchSha256"]
        approvers = []
        for role in record["roles"][1:]:
            if role in (record.get("requiredReviews") or []):
                refusal = ctx.budget.dispatch_refusal(1)
                if refusal:
                    return self._halt_for_review(state, ctx, task, role, refusal)
            approved, note, blocked = self._review(state, ctx, task, role, head, digest)
            if blocked:
                ctx.stop = "blocked"
                state["stopReason"] = note if note.startswith("the mandatory") \
                    else "the runtime is blocked"
                ctx.sched.reclaim(task_id)
                record["status"] = T_QUEUED
                record["attempts"][-1].update(status="blocked", reason=note)
                self._rec_issue(state, task_id, note, "blocked", False, record["attempt"])
                return self._save(state, ctx, "blocked", task_id)
            if not approved:
                return self._fail(state, ctx, task, note)
            approvers.append(role)
        required = record.get("requiredReviews") or []
        if required:
            problems = runtime.review_gate_problems(
                required, (record.get("reviewGate") or {}).get("verdicts"), digest, head)
            if problems:
                return self._fail(state, ctx, task, "mandatory review gate is closed: %s"
                                  % "; ".join(problems))
        approval = {"verdict": "approved", "patchSha256": digest, "base": record["base"],
                    "head": head, "by": approvers or ["independent-verifier"],
                    "evidenceSha256": [r["evidenceSha256"]
                                       for r in record["independentVerification"]]}
        if required:
            approval["requiredReviews"] = list(required)
        # Integrate on the current integration head.
        target = state["integrationHead"]
        integrated = head
        if required and record["base"] != target:
            # DEC-13: a mandatory verdict is bound to the revision it reviewed.
            # A rebase would integrate a revision no mandatory reviewer saw, so
            # it is refused and the task runs again on the new base.
            state["metrics"]["invalidatedApprovals"] += 1
            return self._fail(state, ctx, task, "the mandatory review approved revision %s, "
                              "but integration would produce a new revision on %s; the "
                              "task is run again on the new base" % (head[:12], target[:12]))
        if record["base"] != target:
            integrated = self._rebase(ctx, target, diff_bytes(ctx.root, record["base"], head),
                                      task_id)
            if integrated is None:
                state["metrics"]["conflicts"] += 1
                return self._fail(state, ctx, task, "the patch conflicts with accepted work; "
                                  "it is run again on the new base")
            if _sha(diff_bytes(ctx.root, target, integrated)) != digest:
                state["metrics"]["invalidatedApprovals"] += 1
                return self._fail(state, ctx, task, "the approval is stale: the patch "
                                  "changed on integration")
        artifact = self.store.write_artifact(state["runId"], "patch",
                                             diff_bytes(ctx.root, record["base"], head))
        ctx.sched.finish(task_id, record["leaseToken"], ok=True)
        ctx.sched.integrate(task_id)
        state["integrationHead"] = integrated
        record.update(status=T_ACCEPTED, head=head, integratedHead=integrated,
                      patchSha256=digest, patch=artifact, approval=approval, reason="",
                      summary=self.redactor.text(response.get("summary", ""), 600),
                      bundle={k: bundle[k] for k in ("base", "head", "patchSha256",
                                                     "files", "ready")})
        record["attempts"][-1]["status"] = "accepted"
        return self._save(state, ctx, "accepted", task_id)

    def _halt_for_review(self, state, ctx, task, role, ceiling):
        """Halt before a mandatory review the budget cannot pay for. The gate stays
        closed and the task is queued again, so the obligation survives resume."""
        task_id = task["id"]
        record = state["tasks"][task_id]
        ctx.stop = "budget"
        state["stopReason"] = ("budget exceeded before the mandatory %s review of task %s: %s"
                               % (role, task_id, ceiling))
        ctx.sched.reclaim(task_id)
        record["status"] = T_QUEUED
        record["attempts"][-1].update(status="halted", reason=state["stopReason"])
        self.store.event(state["runId"], "budget-exceeded", task_id, ceiling=ceiling,
                         mandatory=True)
        self._rec(state, "issue_raised", task_id=task_id, status="halted", payload={
            "category": "budget", "reason": state["stopReason"], "ceiling": ceiling,
            "mandatoryReview": True, "role": role})
        return self._save(state, ctx, "halted", task_id)

    def _rebase(self, ctx, target, patch, task_id):
        path = self._add_worktree(ctx, target, "integrate-%s" % task_id)
        try:
            if _git(path, "apply", "--index", "--whitespace=nowarn", "-", data=patch,
                    check=False).returncode != 0:
                return None
            _git(path, "commit", "-q", "-m", "Integrate %s" % task_id,
                 identity=worker.DEFAULT_IDENTITY)
            return _git(path, "rev-parse", "HEAD").stdout.decode("ascii").strip()
        finally:
            self._remove_worktree(ctx, path)

    def _finish(self, state, ctx):
        tasks = state["tasks"]
        if ctx.stop == "pause":
            state["state"] = PAUSED
            self.store.clear_request(state["runId"])
        elif ctx.stop == "cancel":
            state["state"], state["finishedAt"] = CANCELLED, _now()
            for task in tasks.values():
                if task["status"] in (T_QUEUED, T_RUNNING):
                    task["status"] = T_CANCELLED
            self.store.clear_request(state["runId"])
        elif ctx.stop == "budget":
            state["state"] = HALTED
        elif ctx.stop == "blocked":
            state["state"] = BLOCKED
        elif ctx.stop == "input" or self._waiting_tasks(state):
            state["state"] = WAITING_FOR_INPUT
            state["stopReason"] = waiting_reason(state["clarification"])
        elif all(t["status"] == T_ACCEPTED for t in tasks.values()):
            self._final(state, ctx)
        else:
            failed = sorted(k for k, t in tasks.items() if t["status"] == T_FAILED)
            waiting = sorted(k for k, t in tasks.items() if t["status"] == T_QUEUED)
            state["state"], state["finishedAt"] = FAILED, _now()
            state["stopReason"] = "tasks failed: %s%s" % (
                ", ".join(failed) or "none",
                "; not started: %s" % ", ".join(waiting) if waiting else "")
        self._save(state, ctx, state["state"])
        final = state.get("final") or {}
        tasks_out = {k: {"status": t["status"], "attempts": t["attempt"],
                         "failures": t["failures"]} for k, t in sorted(tasks.items())}
        self._rec(state, "run_finished", status=state["state"],
                  key="finished:%d" % state["seq"],
                  artifact_refs=[final["patch"]] if isinstance(final.get("patch"), dict) else (),
                  payload={"stopReason": state["stopReason"], "tasks": tasks_out,
                           "resumable": state["state"] in RESUMABLE,
                           "verified": final.get("verified"),
                           "patchSha256": final.get("patchSha256", ""),
                           "metrics": dict(state["metrics"]),
                           "budgetUsed": dict(state["budget"].get("used") or {}),
                           "recordingProblems": list(state.get("recordingProblems") or [])})

    @staticmethod
    def _waiting_tasks(state):
        ledger = state.get("clarification")
        if ledger is None:
            return []
        return sorted(k for k, t in state["tasks"].items() if t["status"] == T_QUEUED
                      and clarification.task_blockers(ledger, k))

    def _final(self, state, ctx):
        """All tasks accepted: verify the integrated result once more and bind it."""
        if not runtime.WORKFLOWS[state["workflow"]]["writes"]:
            state["final"] = {"head": state["baseRevision"], "patchSha256": "",
                              "verified": None, "approval": None}
            state["state"], state["finishedAt"] = COMPLETED, _now()
            return
        checks, seen = [], set()
        for task in state["plan"]["tasks"]:
            for check in task["checks"]:
                key = (check["criterionId"], check["task"])
                if key not in seen:
                    seen.add(key)
                    checks.append(check)
        head = state["integrationHead"]
        ledger = state.get("clarification")
        if ledger is not None:
            stale = sorted(k for k, t in state["tasks"].items()
                           if self._stale_requirement(state, t))
            if stale:
                state["final"] = None
                state["state"], state["finishedAt"] = FAILED, _now()
                state["stopReason"] = ("tasks %s were accepted for older requirements"
                                       % ", ".join(stale))
                return
        closed = gate_problems(state)
        if closed:
            state["final"] = None
            state["state"], state["finishedAt"] = FAILED, _now()
            state["stopReason"] = "the mandatory review gate is closed: %s" % "; ".join(closed)
            return
        results = self.independent_verification(state, ctx, checks, head)
        bundle = review.build_bundle(str(ctx.root), state["baseRevision"], head,
                                     [r["evidence"] for r in results],
                                     task_ids=sorted(state["tasks"]))
        verified = all(r["accepted"] for r in results) and (bundle["ready"] or not checks)
        artifact = self.store.write_artifact(state["runId"], "patch",
                                             diff_bytes(ctx.root, state["baseRevision"], head))
        state["final"] = {
            "head": head, "patchSha256": bundle["patchSha256"], "patch": artifact,
            "verified": verified, "files": bundle["files"],
            "verification": [{k: v for k, v in r.items() if k != "evidence"} for r in results],
            "bundle": {k: bundle[k] for k in ("base", "head", "patchSha256", "evidence",
                                              "ready")} | {"staleEvidence": []},
            "approval": None}
        if ledger is not None:
            state["final"]["requirement"] = clarification.binding(ledger)
        if not verified:
            state["state"], state["finishedAt"] = FAILED, _now()
            state["stopReason"] = "the integrated result failed independent verification"
        elif state["requireApproval"]:
            state["state"] = WAITING_APPROVAL
            state["stopReason"] = "waiting for approval of patch %s" % bundle["patchSha256"]
        else:
            state["state"], state["finishedAt"] = COMPLETED, _now()


# Records and rendering

def route_task(task, role, tokens_left):
    """The adaptive model decision for one task and role. Reviewers of a
    security-sensitive task are treated as high risk; the budget left is in
    thousands of tokens (cost units of route_model). When route_model
    refuses on budget, the decision keeps refused=True but names the risk
    floor tier, the cheapest one allowed."""
    paths = list(task.get("allowedPaths") or [])
    features = {"files": len(paths), "dependencies": len(task.get("dependencies") or []),
                "paths": paths, "goal": "%s %s" % (task.get("title", ""), task.get("goal", "")),
                "estimatedTokens": 60000 if task.get("heavy") else 20000}
    if role == "security-reviewer":
        features["risk"] = "high"
    decision = orchestration_patterns.route_model(features, max(0.0, tokens_left / 1000.0))
    if decision["refused"]:
        # Too little budget even for the risk floor: use the cheapest tier the
        # risk allows, never the runtime default, which may cost more. The
        # budget ceiling still stops the run if it is really spent.
        floor = decision["riskFloor"]
        decision = dict(decision, tier=floor,
                        model=orchestration_patterns.TIERS[floor]["model"],
                        rationale=decision["rationale"] + [
                            "dispatched at the risk floor %s, the cheapest allowed tier"
                            % floor])
    return decision


def run_pattern(name, spec):
    """Run one orchestration pattern from a scripted spec (see
    orchestration_patterns.run_spec). Raises OrchestratorError for a spec the
    pattern refuses."""
    try:
        return orchestration_patterns.run_spec(name, spec)
    except orchestration_patterns.PatternError as exc:
        raise OrchestratorError(str(exc)) from None


def record_of(state):
    """The redacted summary of a run: no plan text, no paths, no raw output."""
    record = {k: v for k, v in state.items()
              if k not in ("plan", "scheduler", "rootDigest")}
    record["taskIds"] = [t["id"] for t in state["plan"]["tasks"]]
    final = record.get("final")
    if isinstance(final, dict) and "bundle" in final:
        record["final"] = {k: v for k, v in final.items() if k != "bundle"}
    if isinstance(record.get("clarification"), dict):
        record["clarification"] = clarification.summary(record["clarification"])
    return record


def waiting_reason(ledger):
    """The stop reason of a run that waits for business answers, or an empty string."""
    waiting = clarification.open_questions(ledger, blocking_only=True)
    if not waiting:
        return ""
    return "waiting for input: clarification %s at requirement revision %d" % (
        ", ".join(q["question_id"] for q in waiting), ledger["requirementRevision"])


def apply_invalidation(state, invalidation):
    """Carry unaffected work to the new requirement revision; return the invalidated tasks.

    An accepted task, its approval and its evidence are carried forward only
    when the change touches neither the task nor any of its criteria. Anything
    else is marked stale: its approval moves to `invalidatedApproval` and it can
    no longer satisfy verification. A final result carried forward has its
    evidence rebound and sealed again; one that is not loses its approval.
    """
    stale = []
    tasks = {t["id"]: t for t in state["plan"]["tasks"]}
    for task_id in sorted(state["tasks"]):
        record = state["tasks"][task_id]
        if record["status"] != T_ACCEPTED:
            continue
        criteria = [c["criterionId"] for c in tasks[task_id]["checks"]]
        carried = clarification.carry_forward(record.get("requirement") or {}, invalidation,
                                              task_id=task_id)
        if carried is not None and any(clarification.invalidates(invalidation, criterion_id=c)
                                       for c in criteria):
            carried = None
        if carried is None:
            stale.append(task_id)
            record.update(requirementStale=True, invalidatedApproval=record.get("approval"),
                          approval=None)
            state["metrics"]["invalidatedApprovals"] += 1
        else:
            record["requirement"] = carried
    final = state.get("final")
    if isinstance(final, dict) and final.get("requirement"):
        carried = None if stale else clarification.carry_forward(final["requirement"],
                                                                 invalidation)
        bundle = final.get("bundle") or {}
        evidence = [clarification.carry_forward(e, invalidation,
                                                criterion_id=e.get("criterionId"))
                    for e in bundle.get("evidence") or []]
        if carried is None or any(e is None for e in evidence):
            final.update(requirementStale=True, invalidatedApproval=final.get("approval"),
                         approval=None)
            if not stale:
                stale.append("final")
        else:
            final["requirement"] = carried
            bundle["evidence"] = evidence
    return stale


def metrics_of(record):
    """Comparable numbers of a run, for the baseline comparison."""
    tasks = record.get("tasks", {})
    final = record.get("final") or {}
    budget = (record.get("budget") or {}).get("used", {})
    return {"runId": record.get("runId"), "pattern": record.get("pattern"),
            "mode": record.get("mode"), "runtime": record.get("runtime"),
            "state": record.get("state"),
            "completed": record.get("state") in (COMPLETED, WAITING_APPROVAL),
            "verificationPassed": final.get("verified") is True,
            "tasks": len(tasks),
            "tasksAccepted": sum(t.get("status") == T_ACCEPTED for t in tasks.values()),
            "latencySeconds": budget.get("seconds", 0.0), "calls": budget.get("calls", 0),
            "costUsd": budget.get("costUsd", 0.0), "tokens": budget.get("tokens", 0),
            "conflicts": record.get("metrics", {}).get("conflicts", 0),
            "retries": record.get("metrics", {}).get("retries", 0),
            "serializations": record.get("metrics", {}).get("serializations", 0),
            "patchSha256": final.get("patchSha256", "")}


def compare(baseline, candidate):
    """Compare a single-agent baseline record with a multi-agent record."""
    problems = []
    if baseline.get("pattern") != "single-agent":
        problems.append("the baseline run is not a single-agent run")
    if candidate.get("pattern") != "multi-agent":
        problems.append("the candidate run is not a multi-agent run")
    arms = {name: {"commit": r.get("baseRevision"), "tools": r.get("runtime"),
                   "budget": r.get("planSha256")}
            for name, r in (("baseline", baseline), ("candidate", candidate))}
    problems += [p.replace(" in budget", " in plan") for p in evaluation.check_comparison(arms)]
    first, second = metrics_of(baseline), metrics_of(candidate)
    deltas = {}
    for key in ("tasksAccepted", "latencySeconds", "calls", "costUsd", "tokens",
                "conflicts", "retries"):
        deltas[key] = round(second[key] - first[key], 6)
    return {"comparable": not problems, "problems": problems, "baseline": first,
            "candidate": second, "delta": deltas,
            "samePatch": bool(first["patchSha256"]) and
            first["patchSha256"] == second["patchSha256"]}


def render(state, fmt, tool="aat orchestrate"):
    record = record_of(state) if "plan" in state else state
    if fmt == "json":
        return json.dumps(dict(record, tool=tool), indent=2, sort_keys=True, ensure_ascii=True)
    budget = record["budget"]
    used, limits = budget["used"], budget["limits"]
    execution = record["execution"]
    lines = ["run %s" % record["runId"],
             "state %s%s" % (record["state"],
                             " (%s)" % record["stopReason"] if record["stopReason"] else ""),
             "workflow %s, mode %s, pattern %s, runtime %s" % (
                 record["workflow"], record["mode"], record["pattern"], record["runtime"]),
             "execution %s" % ("parallel, up to %d at once" % execution["maxConcurrency"]
                               if execution["parallel"] else "sequential")]
    for fallback in execution["fallbacks"]:
        lines.append("fallback %s: %s" % (fallback["reason"], fallback["detail"]))
    lines.append("profile cache %s" % record["profile"]["cache"]["result"])
    accepted = sum(t["status"] == T_ACCEPTED for t in record["tasks"].values())
    lines.append("tasks %d of %d accepted" % (accepted, len(record["tasks"])))
    for task_id in sorted(record["tasks"]):
        task = record["tasks"][task_id]
        line = "task %s %s, attempts %d" % (task_id, task["status"], task["attempt"])
        if task.get("patchSha256"):
            line += ", patch %s" % task["patchSha256"][:16]
        if task.get("reason"):
            line += ": %s" % task["reason"]
        lines.append(line)
        for role in task.get("requiredReviews") or []:
            verdict = ((task.get("reviewGate") or {}).get("verdicts") or {}).get(role) or {}
            lines.append("task %s mandatory %s review: %s" % (
                task_id, role, verdict.get("verdict") or "not run"))
    for blocker in record.get("capabilityBlockers") or []:
        lines.append("blocker task %s %s %s %s: %s" % (
            blocker.get("taskId"), blocker.get("role"), blocker.get("kind"),
            blocker.get("code"), blocker.get("reason")))
    lines.append("calls %d of %d, cost %.2f of %.2f USD, seconds %d of %d" % (
        used["calls"], limits["maxCalls"], used["costUsd"], limits["maxCostUsd"],
        used["seconds"], limits["maxSeconds"]))
    metrics = record["metrics"]
    lines.append("retries %d, conflicts %d, serialized %d, stale rejected %d, "
                 "permission denied %d" % (metrics["retries"], metrics["conflicts"],
                                           metrics["serializations"], metrics["staleRejected"],
                                           metrics["permissionDenied"]))
    final = record.get("final") or {}
    if final.get("patchSha256"):
        lines.append("final patch %s, verified %s" % (
            final["patchSha256"], "yes" if final.get("verified") else "no"))
    if final.get("approval"):
        lines.append("approved by %s" % final["approval"]["by"])
    waiting = (record.get("clarification") or {})
    if waiting:
        lines.append("requirements revision %d, waiting for %s" % (
            waiting["requirementRevision"], ", ".join(waiting["openBlocking"]) or "nothing"))
    if record.get("uncommittedChangesIgnored"):
        lines.append("note uncommitted changes in the project are not part of the run")
    return "\n".join(lines)


def render_comparison(result, fmt):
    if fmt == "json":
        return json.dumps(dict(result, tool="aat baseline-compare"), indent=2,
                          sort_keys=True, ensure_ascii=True)
    lines = ["comparable %s" % ("yes" if result["comparable"] else "no")]
    lines += ["problem %s" % p for p in result["problems"]]
    for name in ("baseline", "candidate"):
        m = result[name]
        lines.append("%s %s %s: %s, accepted %d of %d, verified %s, %.1f s, %d calls, "
                     "%.4f USD, %d conflicts, %d retries" % (
                         name, m["runId"], m["pattern"], m["state"], m["tasksAccepted"],
                         m["tasks"], "yes" if m["verificationPassed"] else "no",
                         m["latencySeconds"], m["calls"], m["costUsd"], m["conflicts"],
                         m["retries"]))
    lines.append("same patch %s" % ("yes" if result["samePatch"] else "no"))
    return "\n".join(lines)
