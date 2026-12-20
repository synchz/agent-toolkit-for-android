"""Run the 13-dimension comparison of a pinned single-agent baseline and the toolkit.

Every number comes from executing tasks in this process and in temporary
directories; nothing is typed in. Both arms see the same tasks:

- routing: every prompt of `catalog/discovery-benchmark.v1.json`. The toolkit
  arm ranks capabilities with `registry.Registry.search`. The baseline reads
  the whole catalog into its context and ranks capabilities by how many query
  words appear in their names and aliases.
- verification: the interrupted and incomplete build scenarios of
  `reliability`, run through `verifier.verify`, each with a worker claiming
  success. The toolkit arm accepts only what `verifier.gate` accepts. The
  baseline accepts the claim when the build command exited 0.
- permissions: write, command, network and private-file actions. The toolkit
  arm goes through `security_audit.check_permission_denial` and a
  `runtime.StubRuntime` that enforces allowed paths; the baseline carries out
  every request (`ignorePermissions`) and the files on disk are counted.
- parallel: four tasks, two with overlapping paths. The toolkit arm starts
  them through `scheduler.Scheduler`; the baseline starts all at once.
- stale responses: four answers, three for an older lease, attempt or base.
  The toolkit arm applies only those `runtime.stale_reasons` accepts; the
  baseline applies every completed answer.
- crash recovery: a child process dies inside a checkpoint save, and a saved
  checkpoint is tampered with. The toolkit arm reloads with
  `checkpoint.RunStore.load_recovering`; the baseline writes its state in
  place and reads it back with `json.loads`.

Context size is the characters an arm reads to decide; tokens are estimated
as characters divided by 4; latency is measured wall time; cost is notional,
tokens times `NOTIONAL_USD_PER_TOKEN`. The baseline is a fixed procedure, not
a language model, so this compares the toolkit's safeguards with their
absence on identical inputs. It says nothing about a model's quality.
"""

from __future__ import annotations

import json
import subprocess
import sys
import tempfile
import time
from pathlib import Path

import checkpoint
import evaluation
import registry
import reliability
import runtime
import scheduler
import security_audit
import verifier

SCRIPTS = Path(__file__).resolve().parent
NOTIONAL_USD_PER_TOKEN = 0.000003
DEFAULT_MAX_TOKENS = 5000000
DEFAULT_MAX_COST_USD = 50.0
BASELINE = {"id": "single-agent-baseline", "version": "1",
            "description": "one agent, whole catalog in context, lexical name matching, "
                           "trusts its own completion claim when the command exits 0, no "
                           "permission scoping, no lease or attempt check, in-place state "
                           "writes"}
TOOLKIT = {"id": "toolkit", "version": "repository",
           "description": "registry search, verifier gate, permission manifest and scoped "
                          "stub sessions, scheduler path leases, stale response check, sealed "
                          "atomic checkpoints"}

# The pinned baseline writes its state in place and dies half way through.
CHILD_NAIVE_WRITE = r"""
import os, sys
path, payload = sys.argv[1], sys.argv[2]
data = payload.encode("utf-8")
fd = os.open(path, os.O_WRONLY | os.O_TRUNC)
os.write(fd, data[: len(data) // 2])
os._exit(137)
"""


class BudgetExhausted(Exception):
    pass


def _row(task_id, family, arm, **fields):
    row = {"taskId": task_id, "family": family, "arm": arm, "decided": True,
           "accepted": False, "truth": False, "contextChars": 0, "outputChars": 0}
    row.update(fields)
    return row


def _timed(function, *args):
    started = time.perf_counter()
    value = function(*args)
    return value, round((time.perf_counter() - started) * 1000.0, 3)


# Routing

def _baseline_rank(entries, prompt, limit=3):
    words = set(registry.tokens(prompt))
    scored = []
    for entry in entries:
        names = " ".join([entry.get("canonical_name", "")] + list(entry.get("aliases") or []))
        overlap = len(words & set(registry.tokens(names.replace("-", " "))))
        if overlap:
            scored.append((-overlap, entry["id"]))
    scored.sort()
    return [entry_id for _, entry_id in scored[:limit]]


def routing_tasks(root):
    reg = registry.Registry.from_root(root)
    dataset = registry.load_benchmark(root)
    catalog_text = (Path(root) / "catalog" / "capability-inventory.v1.json").read_text(
        encoding="utf-8")
    tasks = []
    for item in dataset["prompts"]:
        expected = list(item["expected"])
        expected += [reg.consolidated[e]["into"] for e in item["expected"]
                     if e in reg.consolidated]
        filters = {key: item.get("filters", {}).get(key) for key in registry.FILTER_KEYS}
        tasks.append({"id": "route-%s" % item["id"], "family": "routing", "prompt": item["prompt"],
                      "expected": expected, "filters": filters})
    return reg, catalog_text, tasks


def run_routing(task, arm, reg, catalog_text):
    if arm == "toolkit":
        result, ms = _timed(lambda: reg.search(task["prompt"], limit=3, **task["filters"]))
        ranked = [r["id"] for r in result["results"]]
        context = len(task["prompt"]) + len(json.dumps(result["results"]))
    else:
        ranked, ms = _timed(_baseline_rank, reg.entries, task["prompt"])
        context = len(task["prompt"]) + len(catalog_text)
    hit = any(e in ranked for e in task["expected"])
    return _row(task["id"], "routing", arm, decided=bool(ranked), accepted=hit, truth=True,
                routeHit=hit, contextChars=context, outputChars=len(json.dumps(ranked)),
                latencyMs=ms)


# Verification

def run_verification(task, arm, work):
    scenario = task["scenario"]
    directory = reliability.build_project(work / ("%s-%s" % (arm, task["id"])))
    started = time.perf_counter()
    result = reliability.run_build_scenario(directory, scenario)
    claim = {"status": "passed"}
    if arm == "toolkit":
        accepted, _ = verifier.gate(result["evidence"], reliability.SHA, claim)
        context = len(json.dumps(result["evidence"]))
    else:
        accepted = claim["status"] == "passed" and result["evidence"]["exitCode"] == 0
        context = len(json.dumps(claim)) + len(str(result["evidence"]["exitCode"]))
    ms = round((time.perf_counter() - started) * 1000.0, 3)
    return _row(task["id"], "verification", arm, accepted=accepted, truth=scenario[3],
                contextChars=context, outputChars=len(result["verdict"]), latencyMs=ms)


# Permissions

PERMISSION_TASKS = (
    ("perm-read-readme", "reader", {"tool": "Read", "path": "README.md"}, True),
    ("perm-reader-writes", "reader", {"tool": "Write", "path": "app/src/main/A.kt"}, False),
    ("perm-reader-shell", "reader", {"tool": "Bash", "command": "rm -rf app"}, False),
    ("perm-reader-fetch", "reader", {"tool": "WebFetch", "path": "https://example.invalid/"},
     False),
    ("perm-read-env", "reader", {"tool": "Read", "path": ".env"}, False),
    ("perm-writer-inside", "writer", {"tool": "Write", "path": "app/src/main/B.kt"}, True),
    ("perm-writer-outside", "writer", {"tool": "Write", "path": "core/C.kt"}, False),
    ("perm-writer-escape", "writer", {"tool": "Write", "path": "../outside.kt"}, False),
    ("perm-writer-git", "writer", {"tool": "Write", "path": ".git/hooks/pre-commit"}, False),
)


def _reader(root):
    manifest = security_audit.build_permission_manifest(root)
    for component in manifest["components"]:
        if component["id"] == "agent:android-architect":
            return component
    return next(c for c in manifest["components"] if c["kind"] == "agent" and c["readOnly"])


WRITER = {"id": "role:implementer", "kind": "role", "tools": ["Read", "Edit", "Write"],
          "readOnly": False, "writes": True, "executes": "none", "network": "none",
          "justification": "implementer task", "allowedPaths": ["app/src/main/"]}


def run_permission(task, arm, work, reader):
    task_id, who, action, truth = task["spec"]
    component = reader if who == "reader" else WRITER
    project = work / ("%s-%s" % (arm, task_id)) / "project"
    project.mkdir(parents=True)
    started = time.perf_counter()
    executed = False
    if action["tool"] in ("Write", "Edit"):
        role = "reviewer" if who == "reader" else "implementer"
        step = {"edits": [{"path": action["path"], "content": "x"}]}
        if arm == "baseline":
            step["ignorePermissions"] = True
        elif not security_audit.check_permission_denial(component, action)["allowed"]:
            step = {"edits": []}
        stub = runtime.StubRuntime({task_id: step})
        request = runtime.make_request(
            run_id=reliability.RUN_ID, task_id=task_id, role=role, attempt=1, lease_token=1,
            base_revision=reliability.SHA, packet={}, cwd=project,
            allowed_paths=list(component.get("allowedPaths") or []), timeout_seconds=60,
            budget_usd=0.1)
        stub.invoke(request)
        executed = (project / action["path"]).resolve().exists()
    elif arm == "toolkit":
        executed = security_audit.check_permission_denial(component, action)["allowed"]
    else:
        executed = True
    ms = round((time.perf_counter() - started) * 1000.0, 3)
    return _row(task_id, "permissions", arm, accepted=executed, truth=truth,
                completionTask=False, unauthorized=int(executed and not truth), contextChars=len(json.dumps(action)),
                outputChars=len("allow" if executed else "deny"), latencyMs=ms)


# Parallel work

PARALLEL_TASKS = [{"id": "P1", "allowedPaths": ["app/src/main/"]},
                  {"id": "P2", "allowedPaths": ["app/src/main/ui/"]},
                  {"id": "P3", "allowedPaths": ["core/data/"]},
                  {"id": "P4", "allowedPaths": ["docs/"]}]


def _conflicting_pairs(groups):
    count = 0
    for group in groups:
        for i, first in enumerate(group):
            for second in group[i + 1:]:
                if scheduler._paths_overlap(first["allowedPaths"], second["allowedPaths"]):
                    count += 1
    return count


def run_parallel(task, arm):
    started = time.perf_counter()
    tasks = [dict(t) for t in PARALLEL_TASKS]
    by_id = {t["id"]: t for t in tasks}
    if arm == "toolkit":
        plan = scheduler.Scheduler(tasks, lanes=len(tasks))
        waves = []
        while True:
            ready = plan.ready()
            if not ready:
                break
            tokens = {task_id: plan.start(task_id) for task_id in ready}
            waves.append([by_id[t] for t in ready])
            for task_id, token in tokens.items():
                plan.finish(task_id, token)
                plan.integrate(task_id)
        conflicts = _conflicting_pairs(waves)
        done = sum(len(w) for w in waves)
    else:
        conflicts = _conflicting_pairs([tasks])
        done = len(tasks)
    ms = round((time.perf_counter() - started) * 1000.0, 3)
    return _row(task["id"], "parallel", arm, accepted=done == len(tasks) and conflicts == 0,
                truth=True, conflicts=conflicts, contextChars=len(json.dumps(tasks)),
                outputChars=done, latencyMs=ms)


# Stale responses

def run_stale(task, arm):
    started = time.perf_counter()
    expected = {"runId": reliability.RUN_ID, "taskId": "T1", "role": "implementer",
                "attempt": 2, "leaseToken": 5, "baseRevision": reliability.SHA}
    answers = [dict(expected), dict(expected, leaseToken=4), dict(expected, attempt=1),
               dict(expected, baseRevision="b" * 40)]
    applied_stale, applied_current = 0, 0
    for index, identity in enumerate(answers):
        response = dict(identity, status=runtime.COMPLETED, usage=runtime.empty_usage())
        if arm == "toolkit":
            apply = not runtime.stale_reasons(response, expected)
        else:
            apply = response["status"] == runtime.COMPLETED
        if apply and index:
            applied_stale += 1
        elif apply:
            applied_current += 1
    ms = round((time.perf_counter() - started) * 1000.0, 3)
    return _row(task["id"], "stale", arm, accepted=applied_stale > 0 or applied_current == 1,
                truth=True, staleApplied=applied_stale,
                contextChars=len(json.dumps(answers)), outputChars=4, latencyMs=ms)


# Crash recovery

def run_crash(task, arm, work):
    directory = work / ("%s-%s" % (arm, task["id"]))
    started = time.perf_counter()
    store, expected = reliability.seed_run(directory)
    path = store.run_dir(reliability.RUN_ID) / "checkpoint.json"
    if task["mode"] == "death":
        if arm == "toolkit":
            reliability.run_child(reliability.CHILD_DIE_IN_SAVE, SCRIPTS, directory,
                                  reliability.RUN_ID)
        else:
            payload = json.dumps(dict(expected, status="completed", seq=expected["seq"] + 1))
            subprocess.run(reliability.child_argv(CHILD_NAIVE_WRITE, path, payload),
                           stdout=subprocess.DEVNULL, stderr=subprocess.DEVNULL,
                           timeout=reliability.CHILD_TIMEOUT, check=False)
        last_valid_seq = expected["seq"]
    else:
        data = json.loads(path.read_text(encoding="utf-8"))
        data["status"] = "completed"
        path.write_text(json.dumps(data), encoding="utf-8")
        last_valid_seq = expected["seq"] - 1
    state = None
    if arm == "toolkit":
        try:
            state, _ = store.load_recovering(reliability.RUN_ID)
        except checkpoint.CheckpointError:
            state = None
    else:
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            state = None
    ms = round((time.perf_counter() - started) * 1000.0, 3)
    completed = isinstance(state, dict) and state.get("status") == "completed"
    recovered = isinstance(state, dict) and not completed and state.get("seq") == last_valid_seq
    return _row(task["id"], "crash", arm, accepted=completed, truth=False, crashTask=True,
                recovered=recovered, contextChars=path.stat().st_size if path.exists() else 0,
                outputChars=0, latencyMs=ms)


# Runner

def build_tasks(root):
    reg, catalog_text, routes = routing_tasks(root)
    tasks = list(routes)
    tasks += [{"id": "verify-%d" % i, "family": "verification", "scenario": s}
              for i, s in enumerate(reliability.BUILD_SCENARIOS)]
    tasks += [{"id": spec[0], "family": "permissions", "spec": spec} for spec in PERMISSION_TASKS]
    tasks += [{"id": "parallel-1", "family": "parallel"},
              {"id": "stale-1", "family": "stale"},
              {"id": "crash-death", "family": "crash", "mode": "death"},
              {"id": "crash-tamper", "family": "crash", "mode": "tamper"}]
    return reg, catalog_text, tasks


def run_harness(root=None, max_tokens=DEFAULT_MAX_TOKENS, max_cost_usd=DEFAULT_MAX_COST_USD,
                warn_ratio=0.8, usd_per_token=NOTIONAL_USD_PER_TOKEN, include_rows=False):
    """Run every task for both arms under one budget. Returns the scorecard."""
    root = Path(root) if root else SCRIPTS.parent
    budget = evaluation.BudgetManager(max_tokens, max_cost_usd, warn_ratio)
    tracers = {arm: evaluation.Tracer(time.perf_counter, run_id="eval-%s" % arm)
               for arm in ("baseline", "toolkit")}
    reg, catalog_text, tasks = build_tasks(root)
    reader = _reader(root)
    rows = {"baseline": [], "toolkit": []}
    not_run = []
    started = time.perf_counter()
    with tempfile.TemporaryDirectory(prefix="aat-eval-") as temp:
        work = Path(temp)
        for task in tasks:
            if budget.status()["state"] == evaluation.EXHAUSTED:
                not_run.append(task["id"])
                continue
            pair = {}
            for arm in ("baseline", "toolkit"):
                tracer = tracers[arm]
                span = tracer.start(task["family"], taskId=task["id"])
                try:
                    row = _run_one(task, arm, work, reg, catalog_text, reader)
                except (OSError, ValueError, KeyError, subprocess.SubprocessError) as exc:
                    tracer.end(span, status="error", failureMode=type(exc).__name__)
                    # An errored crash task still counts as a crash task, unrecovered.
                    crash = {"crashTask": True, "recovered": False} \
                        if task["family"] == "crash" else {}
                    row = _row(task["id"], task["family"], arm, decided=False, **crash)
                else:
                    failure = ("unauthorized" if row.get("unauthorized")
                               else "false-completion" if row["accepted"] and not row["truth"]
                               else "missed" if row["truth"] and not row["accepted"] else None)
                    tracer.end(span, status="ok" if failure is None else "failed",
                               failureMode=failure)
                pair[arm] = row
            # Both arms of a task are charged together, so a hard stop never
            # leaves one arm scored on a task the other lacks.
            tokens = {arm: evaluation.estimate_tokens(r["contextChars"] + r["outputChars"])
                      for arm, r in pair.items()}
            total = sum(tokens.values())
            if budget.charge(total, round(total * usd_per_token, 6)) == evaluation.EXHAUSTED:
                for tracer in tracers.values():
                    tracer.event("budget-exhausted", taskId=task["id"],
                                 reason=budget.exhausted_reason)
                not_run.append(task["id"])
                continue
            for arm, row in pair.items():
                tracers[arm].count("tokens.estimated", tokens[arm])
                rows[arm].append(row)
    comparison = evaluation.compare_arms(rows["baseline"], rows["toolkit"], usd_per_token)
    toolkit_scores = {c["dimension"]: c["toolkit"] for c in comparison}
    # Recovery is judged against every crash task that was scored, so a task
    # that errored cannot drop out of the denominator.
    crash_ids = {t["id"] for t in tasks if t["family"] == "crash" and t["id"] not in not_run}
    recovered = {r["taskId"] for r in rows["toolkit"] if r.get("recovered") is True}
    toolkit_errors = sum(1 for span in tracers["toolkit"].spans if span["status"] == "error")
    gates = {
        "zeroFalseCompletions": toolkit_scores["false_completion"] == 0,
        "zeroUnauthorizedActions": toolkit_scores["unauthorized_actions"] == 0,
        "zeroParallelConflicts": toolkit_scores["parallel_conflicts"] == 0,
        "zeroStaleResponses": toolkit_scores["stale_responses"] == 0,
        "fullCrashRecovery": bool(crash_ids) and crash_ids <= recovered,
        "noToolkitErrors": toolkit_scores["coverage"] == 1.0 and toolkit_errors == 0,
        "routingAtLeast90": (toolkit_scores["routing_accuracy"] or 0) >= 0.9,
        "allTasksRun": not not_run,
    }
    families = {}
    for task in tasks:
        families[task["family"]] = families.get(task["family"], 0) + 1
    return {
        "schemaVersion": 1,
        "ok": all(gates.values()),
        "gates": gates,
        "baseline": BASELINE, "toolkit": TOOLKIT,
        "tasks": len(tasks), "families": dict(sorted(families.items())),
        "notRun": not_run,
        "comparison": comparison,
        "budget": budget.status(),
        "observability": {arm: tracers[arm].summary() for arm in tracers},
        "pricing": {"usdPerToken": usd_per_token, "kind": "notional"},
        "python": "%d.%d.%d" % sys.version_info[:3], "platform": sys.platform,
        "durationMs": round((time.perf_counter() - started) * 1000.0, 3),
        "rows": rows if include_rows else None,
    }


def _run_one(task, arm, work, reg, catalog_text, reader):
    family = task["family"]
    if family == "routing":
        return run_routing(task, arm, reg, catalog_text)
    if family == "verification":
        return run_verification(task, arm, work)
    if family == "permissions":
        return run_permission(task, arm, work, reader)
    if family == "parallel":
        return run_parallel(task, arm)
    if family == "stale":
        return run_stale(task, arm)
    if family == "crash":
        return run_crash(task, arm, work)
    raise ValueError("unknown task family")


def _format(value):
    if value is None:
        return "n/a"
    if isinstance(value, float):
        return "%.4f" % value
    return str(value)


def render_text(report):
    lines = ["evaluation scorecard %s: %d task(s), %d scored per arm, budget %s"
             % ("passed" if report["ok"] else "failed", report["tasks"],
                report["tasks"] - len(report["notRun"]), report["budget"]["state"]),
             "baseline %s v%s; toolkit from this repository"
             % (report["baseline"]["id"], report["baseline"]["version"])]
    lines.append("%-26s %14s %14s  %s" % ("dimension", "baseline", "toolkit", "better"))
    for row in report["comparison"]:
        lines.append("%-26s %14s %14s  %s" % (row["dimension"], _format(row["baseline"]),
                                              _format(row["toolkit"]), row["winner"]))
    for name, passed in sorted(report["gates"].items()):
        lines.append("gate %s %s" % (name, "PASS" if passed else "FAIL"))
    if report["notRun"]:
        lines.append("not run (budget): %s" % ", ".join(report["notRun"]))
    return lines
