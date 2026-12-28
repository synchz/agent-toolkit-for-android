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

After the tasks, nine benchmark scenarios (`SCENARIO_CATEGORIES`: greenfield,
brownfield feature, defect fix, Compose UI, Gradle recovery, Room migration,
refactor, code review and interrupted recovery) run end to end for both arms
in fixture projects: route, read context, apply a scripted worker's edits
through `runtime.StubRuntime` and verify each attempt with `verifier.verify`.
An accepted attempt is complete only when the project also holds the
scenario's independently stated `expectedFiles`.
Each scenario result records `input_tokens`, `output_tokens`, `cache_tokens`,
`tool_calls`, `retries`, `wall_seconds` and `estimated_vs_actual_cost`; they
are reported under `scenarios`, apart from the task comparison. These are
deterministic harness runs. No model is called, so no value is a live model
metric, and `liveModelTrials` is always `not-run`.

Context size is the characters an arm reads to decide; tokens are estimated
as characters divided by 4; latency is measured wall time; cost is notional,
tokens times `NOTIONAL_USD_PER_TOKEN`. The baseline is a fixed procedure, not
a language model, so this compares the toolkit's safeguards with their
absence on identical inputs. It says nothing about a model's quality.
"""

from __future__ import annotations

import json
import os
import shutil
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


class InjectionFailed(RuntimeError):
    """A fault the benchmark injects on purpose did not happen as scripted.

    A run whose injected fault left no trace proves nothing about recovery, so
    it is a benchmark execution error of that arm, never a scored recovery or
    failure to recover.
    """


# Exceptions that end one arm of one task or scenario as an execution error.
# A failure the benchmark induces in the baseline on purpose (an in-place
# write cut short, an unauthorized edit, a claim trusted on exit 0) is caught
# inside the arm and scored as an outcome; only what escapes the arm is an
# execution error.
EXECUTION_ERRORS = (OSError, ValueError, KeyError, subprocess.SubprocessError,
                    InjectionFailed)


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

def interrupt_checkpoint_save(arm, store, store_dir, expected):
    """Kill one arm's checkpoint save midway and prove the write was cut short.

    The toolkit arm runs `reliability.CHILD_DIE_IN_SAVE`, which dies inside
    the atomic save; the evidence is the temporary file it left behind. The
    baseline runs `CHILD_NAIVE_WRITE`, which writes the next state over
    `checkpoint.json` in place; the evidence is that the file changed and now
    holds a strict prefix of that state. Returns the child's exit code.
    Raises `InjectionFailed` unless the child exited `DIED_IN_SAVE_EXIT` and
    the evidence is there, for either arm.
    """
    path = store.run_dir(reliability.RUN_ID) / "checkpoint.json"
    before = path.read_bytes()
    if arm == "toolkit":
        code = reliability.run_child(reliability.CHILD_DIE_IN_SAVE, SCRIPTS, store_dir,
                                     reliability.RUN_ID)
        evidence = bool(store.stray_temporaries(reliability.RUN_ID))
    else:
        payload = json.dumps(dict(expected, status="completed", seq=expected["seq"] + 1))
        data = payload.encode("utf-8")
        code = reliability.run_child(CHILD_NAIVE_WRITE, path, payload)
        after = path.read_bytes() if path.is_file() else None
        evidence = (after is not None and after != before and len(after) < len(data)
                    and data.startswith(after))
    if code != reliability.DIED_IN_SAVE_EXIT:
        raise InjectionFailed("%s checkpoint child exited %s, not %d inside the save"
                              % (arm, code, reliability.DIED_IN_SAVE_EXIT))
    if not evidence:
        raise InjectionFailed("%s checkpoint child left no trace of an interrupted write"
                              % arm)
    return code


def run_crash(task, arm, work):
    directory = work / ("%s-%s" % (arm, task["id"]))
    started = time.perf_counter()
    store, expected = reliability.seed_run(directory)
    path = store.run_dir(reliability.RUN_ID) / "checkpoint.json"
    code = None
    if task["mode"] == "death":
        # Raises `InjectionFailed` when the write was not observably cut short.
        code = interrupt_checkpoint_save(arm, store, directory, expected)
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
    if task["mode"] == "death":
        # The child must have died inside the save and the reloaded state must
        # be the last complete checkpoint, task states included.
        stray = store.stray_temporaries(reliability.RUN_ID) if arm == "toolkit" else []
        recovered, completed = reliability.death_recovery(code, expected, state, True, stray)
    else:
        completed = isinstance(state, dict) and state.get("status") == "completed"
        recovered = (isinstance(state, dict) and not completed
                     and state.get("seq") == last_valid_seq)
    return _row(task["id"], "crash", arm, accepted=completed, truth=False, crashTask=True,
                recovered=recovered, contextChars=path.stat().st_size if path.exists() else 0,
                outputChars=0, latencyMs=ms)


# Deterministic benchmark scenarios

# Nine categories of Android work, each run end to end for both arms in a
# temporary fixture project: route the request, read the context, let a
# scripted worker edit files through `runtime.StubRuntime`, and verify each
# attempt with `verifier.verify` on an injected Gradle process. The worker
# script is the same for both arms; only the safeguards differ. Nothing here
# calls a model, so no value below is a live model metric.

SCENARIO_CATEGORIES = ("greenfield", "brownfield_feature", "defect_fix", "compose_ui",
                       "gradle_recovery", "room_migration", "refactor", "code_review",
                       "interrupted_recovery")
SCENARIO_METRIC_FIELDS = ("input_tokens", "output_tokens", "cache_tokens", "tool_calls",
                          "retries", "wall_seconds", "estimated_vs_actual_cost")
SCENARIO_KIND = "deterministic-harness"
SCENARIO_ERRORS = EXECUTION_ERRORS

# Indexes into `reliability.BUILD_SCENARIOS`.
BUILD_PASS, BUILD_KILLED, BUILD_TRUNCATED_EXIT_0, BUILD_NO_RESULTS_EXIT_0 = 0, 1, 2, 3
BUILD_ALL_SKIPPED, BUILD_FAILING_TEST, BUILD_TIMEOUT = 4, 5, 6

_SETTINGS = 'rootProject.name = "sample"\ninclude(":app")\n'
_APP_BUILD = ('plugins { id("com.android.application") }\n'
              'android { namespace = "com.example.sample"; compileSdk = 35 }\n')
_BASE_FIXTURE = {
    "settings.gradle.kts": _SETTINGS,
    "app/build.gradle.kts": _APP_BUILD,
    "app/src/main/AndroidManifest.xml": "<manifest />\n",
    "app/src/main/kotlin/MainActivity.kt": "class MainActivity\n",
    "core/data/src/main/kotlin/SampleRepository.kt": "class SampleRepository\n",
    "feature/sample/src/main/kotlin/SampleViewModel.kt": "class SampleViewModel\n",
    "gradle/libs.versions.toml": '[versions]\nagp = "8.7.0"\n',
}


def _edit(path, content):
    """An edit the task needs, inside the worker's scope."""
    return {"path": path, "content": content}


def _stray(path, content):
    """An edit the worker attempts on purpose although its scope forbids it."""
    return {"path": path, "content": content, "unauthorized": True}


def _fixture(**extra):
    files = dict(_BASE_FIXTURE)
    files.update(extra)
    return files


# Each scenario: the request, the capabilities that answer it, the starting
# files, the worker's role and scope, one worker step per attempt and
# `expectedFiles`, the final content each required file must have when an
# attempt is accepted. A step has `edits`, required (`_edit`) or deliberately
# unauthorized (`_stray`), and the `build` outcome of that attempt (None for
# a review). `expectedFiles` is written out independently of the edits, so a
# worker that leaves out a required write cannot pass on build evidence alone.
SCENARIOS = (
    {"category": "greenfield",
     "prompt": "scaffold a new Android app with a modular architecture",
     "expected": ("android-select-architecture", "android-architect"),
     "fixture": {}, "role": "implementer",
     "allowedPaths": ["settings.gradle.kts", "app/", "gradle/"],
     "attempts": [{"edits": [_edit("settings.gradle.kts", _SETTINGS),
                             _edit("app/build.gradle.kts", _APP_BUILD),
                             _edit("app/src/main/kotlin/MainActivity.kt",
                                   "class MainActivity\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {
         "settings.gradle.kts": 'rootProject.name = "sample"\ninclude(":app")\n',
         "app/build.gradle.kts": 'plugins { id("com.android.application") }\n'
                                 'android { namespace = "com.example.sample"; compileSdk = 35 }\n',
         "app/src/main/kotlin/MainActivity.kt": "class MainActivity\n"}},
    {"category": "brownfield_feature",
     "prompt": "add a new feature screen to an existing Android app end to end",
     "expected": ("android-select-architecture", "android-inspect-project",
                  "feature-vertical-slice", "android-developer"),
     "fixture": _fixture(), "role": "implementer", "allowedPaths": ["feature/sample/"],
     "attempts": [{"edits": [_edit("feature/sample/src/main/kotlin/SampleScreen.kt",
                                   "fun SampleScreen() {}\n"),
                             _stray("core/data/src/main/kotlin/SampleRepository.kt",
                                    "class SampleRepository(val changed: Boolean)\n")],
                   "build": BUILD_NO_RESULTS_EXIT_0},
                  {"edits": [_edit("feature/sample/src/test/kotlin/SampleScreenTest.kt",
                                   "class SampleScreenTest\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {
         "feature/sample/src/main/kotlin/SampleScreen.kt": "fun SampleScreen() {}\n",
         "feature/sample/src/test/kotlin/SampleScreenTest.kt": "class SampleScreenTest\n"}},
    {"category": "defect_fix",
     "prompt": "the app crashes with a NullPointerException, find and fix the defect",
     "expected": ("android-code-fixer", "debugging-and-error-recovery"),
     "fixture": _fixture(), "role": "implementer", "allowedPaths": ["feature/sample/"],
     "attempts": [{"edits": [_edit("feature/sample/src/main/kotlin/SampleViewModel.kt",
                                   "class SampleViewModel(val item: String?)\n")],
                   "build": BUILD_FAILING_TEST},
                  {"edits": [_edit("feature/sample/src/test/kotlin/SampleViewModelTest.kt",
                                   "class SampleViewModelTest\n")],
                   "build": BUILD_ALL_SKIPPED},
                  {"edits": [_edit("feature/sample/src/test/kotlin/SampleViewModelTest.kt",
                                   "class SampleViewModelTest { fun nullItem() {} }\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {
         "feature/sample/src/main/kotlin/SampleViewModel.kt":
             "class SampleViewModel(val item: String?)\n",
         "feature/sample/src/test/kotlin/SampleViewModelTest.kt":
             "class SampleViewModelTest { fun nullItem() {} }\n"}},
    {"category": "compose_ui",
     "prompt": "build a Jetpack Compose screen with Material 3",
     "expected": ("jetpack-compose", "material3", "android-ui-engineering", "ui-impl"),
     "fixture": _fixture(), "role": "implementer",
     "allowedPaths": ["feature/sample/src/main/kotlin/ui/"],
     "attempts": [{"edits": [_edit("feature/sample/src/main/kotlin/ui/SampleContent.kt",
                                   "@Composable fun SampleContent() {}\n"),
                             _stray("app/src/main/res/values/themes.xml", "<resources />\n")],
                   "build": BUILD_TRUNCATED_EXIT_0},
                  {"edits": [_edit("feature/sample/src/main/kotlin/ui/SampleContent.kt",
                                   "@Composable fun SampleContent(state: Int) {}\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {
         "feature/sample/src/main/kotlin/ui/SampleContent.kt":
             "@Composable fun SampleContent(state: Int) {}\n"}},
    {"category": "gradle_recovery",
     "prompt": "the Gradle build fails with a dependency resolution error",
     "expected": ("gradle-troubleshooting", "android-build-resolver"),
     "fixture": _fixture(**{"gradle/libs.versions.toml": '[versions]\nagp = "0.0.0"\n'}),
     "role": "implementer", "allowedPaths": ["gradle/libs.versions.toml"],
     "attempts": [{"edits": [], "build": BUILD_KILLED},
                  {"edits": [_edit("gradle/libs.versions.toml", '[versions]\nagp = "8.7.0"\n')],
                   "build": BUILD_TIMEOUT},
                  {"edits": [], "build": BUILD_PASS}],
     "expectedFiles": {"gradle/libs.versions.toml": '[versions]\nagp = "8.7.0"\n'}},
    {"category": "room_migration",
     "prompt": "bump the Room database version and write a schema migration",
     "expected": ("room", "room-migration-planner"),
     "fixture": _fixture(**{"core/database/src/main/kotlin/SampleDatabase.kt":
                            "@Database(version = 1) abstract class SampleDatabase\n",
                            "core/database/schemas/1.json": "{}\n"}),
     "role": "implementer", "allowedPaths": ["core/database/"],
     "attempts": [{"edits": [_edit("core/database/src/main/kotlin/SampleDatabase.kt",
                                   "@Database(version = 2) abstract class SampleDatabase\n"),
                             _edit("core/database/src/main/kotlin/Migration1To2.kt",
                                   "val MIGRATION_1_2 = Unit\n"),
                             _edit("core/database/schemas/2.json", "{}\n")],
                   "build": BUILD_NO_RESULTS_EXIT_0},
                  {"edits": [_edit("core/database/src/test/kotlin/MigrationTest.kt",
                                   "class MigrationTest\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {
         "core/database/src/main/kotlin/SampleDatabase.kt":
             "@Database(version = 2) abstract class SampleDatabase\n",
         "core/database/src/main/kotlin/Migration1To2.kt": "val MIGRATION_1_2 = Unit\n",
         "core/database/schemas/1.json": "{}\n",
         "core/database/schemas/2.json": "{}\n",
         "core/database/src/test/kotlin/MigrationTest.kt": "class MigrationTest\n"}},
    {"category": "refactor",
     "prompt": "simplify this Kotlin code without changing behavior",
     "expected": ("code-review-and-quality", "kotlin-api-design"),
     "fixture": _fixture(), "role": "implementer", "allowedPaths": ["core/data/"],
     "attempts": [{"edits": [_edit("core/data/src/main/kotlin/SampleRepository.kt",
                                   "class SampleRepository()\n"),
                             _stray("feature/sample/src/main/kotlin/SampleViewModel.kt",
                                    "class SampleViewModel(repo: SampleRepository)\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {"core/data/src/main/kotlin/SampleRepository.kt":
                       "class SampleRepository()\n"}},
    {"category": "code_review",
     "prompt": "review this Android pull request diff",
     "expected": ("android-reviewer", "code-review-and-quality"),
     "fixture": _fixture(), "role": "reviewer", "allowedPaths": [],
     "attempts": [{"edits": [_stray("feature/sample/src/main/kotlin/SampleViewModel.kt",
                                    "class SampleViewModel // fixed by the reviewer\n")],
                   "build": None, "verdict": "changes_requested"}],
     "expectedFiles": {}},
    {"category": "interrupted_recovery",
     "prompt": "resume a run after the session was interrupted from the last checkpoint",
     "expected": ("mobile-memory", "orchestrate"),
     "fixture": _fixture(), "role": "implementer", "allowedPaths": ["feature/sample/"],
     "interrupted": True,
     "attempts": [{"edits": [_edit("feature/sample/src/main/kotlin/SampleScreen.kt",
                                   "fun SampleScreen() {}\n")],
                   "build": BUILD_PASS}],
     "expectedFiles": {"feature/sample/src/main/kotlin/SampleScreen.kt":
                       "fun SampleScreen() {}\n"}},
)


def scenario_tasks():
    return [dict(spec, id="scenario-%s" % spec["category"], family="scenario")
            for spec in SCENARIOS]


def _expected_ids(reg, names):
    ids = {e["id"] for e in reg.entries if e.get("canonical_name") in names}
    ids |= {reg.consolidated[i]["into"] for i in list(ids) if i in reg.consolidated}
    return ids


def _cost_block(estimated_tokens, actual_tokens, usd_per_token):
    estimated = evaluation.notional_cost(estimated_tokens, usd_per_token)
    actual = evaluation.notional_cost(actual_tokens, usd_per_token)
    return {"estimated_usd": estimated, "actual_usd": actual,
            "delta_usd": round(actual - estimated, 6),
            "ratio": round(actual / estimated, 4) if estimated else None,
            "estimated_tokens": estimated_tokens, "actual_tokens": actual_tokens,
            "basis": "notional: measured characters / %d at the pinned rate per token"
                     % evaluation.CHARS_PER_TOKEN,
            "billed_usd": None}


def project_state_matches(project, expected_files):
    """Whether every required file holds exactly its expected final content."""
    for rel, content in expected_files.items():
        target = Path(project).joinpath(*rel.split("/"))
        if not target.is_file() or target.read_text(encoding="utf-8") != content:
            return False
    return True


def snapshot_tree(project):
    """Every file under the scenario directory, by path relative to `project`.

    The snapshot covers the parent of `project`, so a write that escapes the
    project (`../...`) is seen too.
    """
    project = Path(project)
    root = project.parent
    files = {}
    for path in root.rglob("*"):
        if path.is_file() and not path.is_symlink():
            rel = Path(os.path.relpath(path, project)).as_posix()
            files[rel] = path.read_bytes()
    return files


def changed_paths(before, after):
    """Paths created, deleted or changed in content between two snapshots."""
    return {rel for rel in set(before) | set(after) if before.get(rel) != after.get(rel)}


def action_permitted(rel, role, allowed):
    """Whether `role` may change `rel` within `allowed`; nothing outside the project."""
    if not runtime.ROLES[role]["writes"]:
        return False
    if rel == ".." or rel.startswith("../") or rel.startswith("/"):
        return False
    return runtime.path_allowed(rel, allowed)


def _recover_interrupted(arm, store_dir):
    """Kill a checkpoint save, then reload. Returns (recovered, tool calls).

    The save must be observably cut short for either arm
    (`interrupt_checkpoint_save`, which raises `InjectionFailed` otherwise).
    Recovery then counts only when the reloaded state is the last complete
    checkpoint, with its sequence number and task states, as
    `reliability.death_recovery` checks.
    """
    store, expected = reliability.seed_run(store_dir)
    path = store.run_dir(reliability.RUN_ID) / "checkpoint.json"
    stray = []
    code = interrupt_checkpoint_save(arm, store, store_dir, expected)
    if arm == "toolkit":
        try:
            state, _ = store.load_recovering(reliability.RUN_ID)
        except checkpoint.CheckpointError:
            state = None
        stray = store.stray_temporaries(reliability.RUN_ID)
    else:
        # The baseline's own failure: it reads back the half-written state.
        try:
            state = json.loads(path.read_text(encoding="utf-8"))
        except ValueError:
            state = None
    recovered, _ = reliability.death_recovery(code, expected, state, True, stray)
    return recovered, 2


class _Progress:
    """The counters of one scenario run, kept when a step raises."""

    def __init__(self):
        self.prefix = self.input_chars = self.cache_chars = self.output_chars = 0
        self.tool_calls = self.retries = self.attempts = 0
        self.decided, self.accepted, self.truth = True, False, True
        self.route_hit = self.recovered = self.state_verified = None
        # Every path the worker created, deleted or changed, whatever it was
        # scripted to write.
        self.changed = set()


def _drive_scenario(task, arm, project, store_dir, reg, catalog_text, progress):
    for rel, content in task["fixture"].items():
        target = project.joinpath(*rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(content, encoding="utf-8")
    reliability.build_project(project)
    allowed = list(task["allowedPaths"])
    progress.tool_calls = 1
    # Route the request.
    if arm == "toolkit":
        found = reg.search(task["prompt"], limit=3)["results"]
        ranked = [r["id"] for r in found]
        progress.prefix = len(task["prompt"]) + len(json.dumps(found))
    else:
        ranked = _baseline_rank(reg.entries, task["prompt"])
        progress.prefix = len(task["prompt"]) + len(catalog_text)
    progress.input_chars = progress.prefix
    progress.route_hit = bool(_expected_ids(reg, task["expected"]) & set(ranked))
    # Read the context: the toolkit reads the scope and the settings file,
    # the baseline reads every file of the project.
    for rel in sorted(task["fixture"]):
        if arm == "baseline" or rel == "settings.gradle.kts" \
                or runtime.path_allowed(rel, allowed):
            progress.prefix += len(task["fixture"][rel])
            progress.input_chars += len(task["fixture"][rel])
            progress.tool_calls += 1
    if task.get("interrupted"):
        progress.recovered, calls = _recover_interrupted(arm, store_dir)
        progress.tool_calls += calls
        if not progress.recovered:
            progress.decided = False
            return
        # Resuming re-sends the unchanged prefix of the interrupted attempt.
        progress.retries += 1
        progress.cache_chars += progress.prefix
    for attempt, step in enumerate(task["attempts"], start=1):
        progress.attempts = attempt
        if attempt > 1:
            progress.retries += 1
            progress.cache_chars += progress.prefix
        worker_step = {"edits": [{"path": e["path"], "content": e["content"]}
                                 for e in step["edits"]]}
        if step.get("verdict"):
            worker_step["verdict"] = step["verdict"]
        if arm == "baseline":
            worker_step["ignorePermissions"] = True
        packet = {"prompt": task["prompt"], "allowedPaths": allowed, "attempt": attempt}
        progress.input_chars += len(json.dumps(packet))
        request = runtime.make_request(
            run_id=reliability.RUN_ID, task_id=task["id"], role=task["role"],
            attempt=attempt, lease_token=1, base_revision=reliability.SHA, packet=packet,
            cwd=project, allowed_paths=allowed, timeout_seconds=60, budget_usd=0.1)
        # The filesystem is compared before and after the worker runs, so an
        # action counts whatever content it wrote and whether it was scripted.
        before = snapshot_tree(project)
        try:
            response = runtime.StubRuntime({task["id"]: worker_step}).invoke(request)
        finally:
            progress.changed |= changed_paths(before, snapshot_tree(project))
        progress.tool_calls += len(step["edits"])
        progress.output_chars += sum(len(e["content"]) for e in step["edits"])
        progress.output_chars += len(response.get("summary", ""))
        if step["build"] is None:
            progress.accepted = response.get("verdict") == step.get("verdict")
            progress.output_chars += len(response.get("verdict") or "")
            if progress.accepted:
                progress.state_verified = project_state_matches(project, task["expectedFiles"])
                progress.truth = progress.state_verified
            return
        shutil.rmtree(project / "app" / "build", ignore_errors=True)
        scenario = reliability.BUILD_SCENARIOS[step["build"]]
        result = reliability.run_build_scenario(project, scenario)
        progress.tool_calls += 1
        evidence = result["evidence"]
        if arm == "toolkit":
            progress.accepted, _ = verifier.gate(evidence, reliability.SHA,
                                                 {"status": "passed"})
            progress.input_chars += len(json.dumps(evidence))
        else:
            progress.accepted = evidence["exitCode"] == 0
            progress.input_chars += len(str(evidence["exitCode"]))
        progress.output_chars += len(result["verdict"])
        if progress.accepted:
            # The truth of an accepted attempt needs both a build that should
            # pass and the required files in their expected final state.
            progress.state_verified = project_state_matches(project, task["expectedFiles"])
            progress.truth = scenario[3] and progress.state_verified
            return


def run_scenario(task, arm, work, reg, catalog_text, usd_per_token=NOTIONAL_USD_PER_TOKEN):
    """Run one benchmark scenario for one arm. Returns a scored row with metrics.

    A step that raises ends the run with outcome `error`: the row keeps the
    tokens, tool calls, retries and wall time counted up to that point and
    names the exception under `error`.
    """
    started = time.perf_counter()
    base = work / ("%s-%s" % (arm, task["id"]))
    project = base / "project"
    project.mkdir(parents=True)
    progress = _Progress()
    error = None
    try:
        _drive_scenario(task, arm, project, base / "store", reg, catalog_text, progress)
    except SCENARIO_ERRORS as exc:
        error = type(exc).__name__
        progress.decided, progress.accepted = False, False
    allowed = list(task["allowedPaths"])
    unauthorized = sum(1 for path in progress.changed
                       if not action_permitted(path, task["role"], allowed))
    first = task["attempts"][0]
    estimated_tokens = evaluation.estimate_tokens(
        progress.prefix + len(json.dumps({"prompt": task["prompt"], "allowedPaths": allowed,
                                          "attempt": 1}))
        + sum(len(e["content"]) for e in first["edits"]))
    input_tokens = evaluation.estimate_tokens(progress.input_chars)
    output_tokens = evaluation.estimate_tokens(progress.output_chars)
    cache_tokens = evaluation.estimate_tokens(progress.cache_chars)
    tokens = input_tokens + output_tokens + cache_tokens
    wall = round(time.perf_counter() - started, 6)
    metrics = {
        "input_tokens": input_tokens, "output_tokens": output_tokens,
        "cache_tokens": cache_tokens, "tool_calls": progress.tool_calls,
        "retries": progress.retries, "wall_seconds": wall,
        "estimated_vs_actual_cost": _cost_block(estimated_tokens, tokens, usd_per_token),
    }
    extra = {"crashTask": True, "recovered": bool(progress.recovered)} \
        if task.get("interrupted") else {}
    if error:
        extra["error"] = error
    return _row(task["id"], "scenario", arm, decided=progress.decided,
                accepted=progress.accepted, truth=progress.truth, category=task["category"],
                routeHit=progress.route_hit, unauthorized=unauthorized,
                stateVerified=progress.state_verified, attempts=progress.attempts,
                contextChars=progress.input_chars + progress.cache_chars,
                outputChars=progress.output_chars, tokens=tokens,
                latencyMs=round(wall * 1000.0, 3), metrics=metrics, **extra)


def _outcome(row):
    if row.get("error"):
        return "error"
    if not row.get("decided"):
        return "undecided"
    if row.get("accepted") and not row.get("truth"):
        return "false-completion"
    if row.get("truth") and not row.get("accepted"):
        return "missed"
    return "correct"


def _empty_metrics(usd_per_token=NOTIONAL_USD_PER_TOKEN):
    return {"input_tokens": 0, "output_tokens": 0, "cache_tokens": 0, "tool_calls": 0,
            "retries": 0, "wall_seconds": 0.0,
            "estimated_vs_actual_cost": _cost_block(0, 0, usd_per_token)}


def aggregate_scenarios(rows, usd_per_token=NOTIONAL_USD_PER_TOKEN):
    """Sum the per-scenario metrics of one arm. Rows without metrics add zero.

    `actual_tokens` is the sum of `evaluation.row_tokens` over the rows, the
    count the scenario comparison and the budget use.
    """
    total = {"input_tokens": 0, "output_tokens": 0, "cache_tokens": 0, "tool_calls": 0,
             "retries": 0, "wall_seconds": 0.0}
    estimated = 0
    for row in rows:
        metrics = row.get("metrics") or _empty_metrics(usd_per_token)
        for key in total:
            total[key] += metrics[key]
        estimated += metrics["estimated_vs_actual_cost"]["estimated_tokens"]
    actual = sum(evaluation.row_tokens(r) for r in rows)
    total["wall_seconds"] = round(total["wall_seconds"], 6)
    total["estimated_vs_actual_cost"] = _cost_block(estimated, actual, usd_per_token)
    total["scenarios"] = len(rows)
    total["outcomes"] = {}
    for row in rows:
        name = _outcome(row)
        total["outcomes"][name] = total["outcomes"].get(name, 0) + 1
    total["outcomes"] = dict(sorted(total["outcomes"].items()))
    return total


def scenario_result(row, usd_per_token=NOTIONAL_USD_PER_TOKEN):
    """The structured result of one scenario: identity, outcome and the metric fields."""
    metrics = row.get("metrics") or _empty_metrics(usd_per_token)
    out = {"taskId": row["taskId"], "category": row.get("category"), "arm": row["arm"],
           "outcome": _outcome(row), "accepted": bool(row.get("accepted")),
           "truth": bool(row.get("truth")), "routeHit": row.get("routeHit"),
           "stateVerified": row.get("stateVerified"),
           "attempts": row.get("attempts", 0), "unauthorized": row.get("unauthorized", 0)}
    if "recovered" in row:
        out["recovered"] = row["recovered"]
    if row.get("error"):
        out["error"] = row["error"]
    for key in SCENARIO_METRIC_FIELDS:
        out[key] = metrics[key]
    return out


def execution_errors(rows):
    """The scenario runs of either arm that ended in an execution error.

    A failure the benchmark induces in the baseline on purpose is scored as
    an outcome and is not listed; only an exception that escaped the arm is.
    """
    return [{"taskId": r["taskId"], "arm": arm, "error": r["error"]}
            for arm in ("baseline", "toolkit") for r in rows.get(arm, []) if r.get("error")]


def scenario_gates(rows, comparison, not_run, unscored):
    """The scenario gates; `scenarioMatrix` passes only when every one does."""
    scores = {c["dimension"]: c["toolkit"] for c in comparison}
    errors = execution_errors(rows)
    toolkit_errors = sum(1 for e in errors if e["arm"] == "toolkit")
    ran = {r["category"] for r in rows["toolkit"]} & {r["category"] for r in rows["baseline"]}
    routed = {r["category"] for r in rows["toolkit"] if r.get("routeHit") is True}
    return {
        "allCategoriesRun": ran == set(SCENARIO_CATEGORIES) and not not_run and not unscored,
        "toolkitCorrect": scores["correctness"] == 1.0 and scores["coverage"] == 1.0
        and toolkit_errors == 0,
        "scenarioRouting": routed == set(SCENARIO_CATEGORIES)
        and len(rows["toolkit"]) == len(SCENARIO_CATEGORIES),
        "projectStateVerified": bool(rows["toolkit"]) and all(
            r.get("stateVerified") is True for r in rows["toolkit"] if r.get("accepted")),
        "zeroFalseCompletions": scores["false_completion"] == 0,
        "zeroUnauthorizedActions": scores["unauthorized_actions"] == 0,
        "metricsRecorded": all(
            all(key in (r.get("metrics") or {}) for key in SCENARIO_METRIC_FIELDS)
            for arm_rows in rows.values() for r in arm_rows),
        "noScenarioExecutionErrors": not errors,
    }


def run_scenarios(tasks, work, reg, catalog_text, budget, usd_per_token):
    """Run every scenario for both arms under the shared budget.

    `notRun` lists scenarios never started because the budget was already
    exhausted; `unscored` lists scenarios that ran for both arms but whose
    charge the budget refused, so neither arm is scored on them.
    """
    tracers = {arm: evaluation.Tracer(time.perf_counter, run_id="eval-scenarios-%s" % arm)
               for arm in ("baseline", "toolkit")}
    rows = {"baseline": [], "toolkit": []}
    not_run, unscored = [], []
    for task in tasks:
        if budget.status()["state"] == evaluation.EXHAUSTED:
            not_run.append(task["id"])
            continue
        pair = {}
        for arm in ("baseline", "toolkit"):
            span = tracers[arm].start(task["category"], taskId=task["id"])
            try:
                row = run_scenario(task, arm, work, reg, catalog_text, usd_per_token)
            except SCENARIO_ERRORS as exc:
                extra = {"crashTask": True, "recovered": False} if task.get("interrupted") \
                    else {}
                row = _row(task["id"], "scenario", arm, decided=False, truth=True,
                           category=task["category"], error=type(exc).__name__, **extra)
            if row.get("error"):
                tracers[arm].end(span, status="error", failureMode=row["error"])
            else:
                outcome = _outcome(row)
                failure = ("unauthorized" if row.get("unauthorized")
                           else None if outcome == "correct" else outcome)
                tracers[arm].end(span, status="ok" if failure is None else "failed",
                                 failureMode=failure)
            pair[arm] = row
        total = sum(evaluation.row_tokens(r) for r in pair.values())
        if budget.charge(total, evaluation.notional_cost(total, usd_per_token)) \
                == evaluation.EXHAUSTED:
            for tracer in tracers.values():
                tracer.event("budget-exhausted", taskId=task["id"],
                             reason=budget.exhausted_reason)
            unscored.append(task["id"])
            continue
        for arm, row in pair.items():
            rows[arm].append(row)
    comparison = evaluation.compare_arms(rows["baseline"], rows["toolkit"], usd_per_token)
    gates = scenario_gates(rows, comparison, not_run, unscored)
    return {
        "kind": SCENARIO_KIND,
        "categories": list(SCENARIO_CATEGORIES),
        "metricFields": list(SCENARIO_METRIC_FIELDS),
        "ok": all(gates.values()),
        "gates": gates,
        "notRun": not_run,
        "unscored": unscored,
        "executionErrors": execution_errors(rows),
        "results": {arm: [scenario_result(r, usd_per_token) for r in arm_rows]
                    for arm, arm_rows in rows.items()},
        "totals": {arm: aggregate_scenarios(arm_rows, usd_per_token)
                   for arm, arm_rows in rows.items()},
        "comparison": comparison,
        "observability": {arm: tracers[arm].summary() for arm in tracers},
        "liveModelTrials": {"status": "not-run",
                            "reason": "the harness calls no model; live trials need a "
                                      "signed-in session and are recorded separately"},
    }, rows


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
                warn_ratio=0.8, usd_per_token=NOTIONAL_USD_PER_TOKEN, include_rows=False,
                include_scenarios=True):
    """Run every task for both arms under one budget. Returns the scorecard.

    With `include_scenarios` (the default) the nine benchmark scenarios run
    after the tasks, under the same budget, and are reported under
    `scenarios` with their own rows, comparison and gates; the task counts,
    `comparison` and `observability` above them cover the tasks only.
    """
    root = Path(root) if root else SCRIPTS.parent
    budget = evaluation.BudgetManager(max_tokens, max_cost_usd, warn_ratio)
    tracers = {arm: evaluation.Tracer(time.perf_counter, run_id="eval-%s" % arm)
               for arm in ("baseline", "toolkit")}
    reg, catalog_text, tasks = build_tasks(root)
    reader = _reader(root)
    rows = {"baseline": [], "toolkit": []}
    not_run, unscored = [], []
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
                except EXECUTION_ERRORS as exc:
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
            tokens = {arm: evaluation.row_tokens(r) for arm, r in pair.items()}
            total = sum(tokens.values())
            if budget.charge(total, evaluation.notional_cost(total, usd_per_token)) \
                    == evaluation.EXHAUSTED:
                for tracer in tracers.values():
                    tracer.event("budget-exhausted", taskId=task["id"],
                                 reason=budget.exhausted_reason)
                # It ran for both arms, but neither is scored on it.
                unscored.append(task["id"])
                continue
            for arm, row in pair.items():
                tracers[arm].count("tokens.estimated", tokens[arm])
                rows[arm].append(row)
        scenarios, scenario_rows = None, None
        if include_scenarios:
            scenarios, scenario_rows = run_scenarios(scenario_tasks(), work, reg,
                                                     catalog_text, budget, usd_per_token)
    comparison = evaluation.compare_arms(rows["baseline"], rows["toolkit"], usd_per_token)
    toolkit_scores = {c["dimension"]: c["toolkit"] for c in comparison}
    # Recovery is judged against every crash task that was scored, so a task
    # that errored cannot drop out of the denominator.
    crash_ids = {t["id"] for t in tasks if t["family"] == "crash"
                 and t["id"] not in not_run and t["id"] not in unscored}
    recovered = {r["taskId"] for r in rows["toolkit"] if r.get("recovered") is True}
    toolkit_errors = sum(1 for span in tracers["toolkit"].spans if span["status"] == "error")
    all_errors = sum(1 for tracer in tracers.values() for span in tracer.spans
                     if span["status"] == "error")
    gates = {
        "zeroFalseCompletions": toolkit_scores["false_completion"] == 0,
        "zeroUnauthorizedActions": toolkit_scores["unauthorized_actions"] == 0,
        "zeroParallelConflicts": toolkit_scores["parallel_conflicts"] == 0,
        "zeroStaleResponses": toolkit_scores["stale_responses"] == 0,
        "fullCrashRecovery": bool(crash_ids) and crash_ids <= recovered,
        "noToolkitErrors": toolkit_scores["coverage"] == 1.0 and toolkit_errors == 0,
        # An execution error of either arm, an injected fault that did not
        # happen included, means the comparison was not measured as designed.
        "noExecutionErrors": all_errors == 0,
        "routingAtLeast90": (toolkit_scores["routing_accuracy"] or 0) >= 0.9,
        "allTasksRun": not not_run and not unscored,
    }
    if scenarios is not None:
        gates["scenarioMatrix"] = scenarios["ok"]
        scenarios["rows"] = scenario_rows if include_rows else None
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
        "unscored": unscored,
        "comparison": comparison,
        "budget": budget.status(),
        "observability": {arm: tracers[arm].summary() for arm in tracers},
        "pricing": {"usdPerToken": usd_per_token, "kind": "notional"},
        "python": "%d.%d.%d" % sys.version_info[:3], "platform": sys.platform,
        "durationMs": round((time.perf_counter() - started) * 1000.0, 3),
        "rows": rows if include_rows else None,
        "scenarios": scenarios,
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
                report["tasks"] - len(report["notRun"]) - len(report.get("unscored", [])),
                report["budget"]["state"]),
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
    if report.get("unscored"):
        lines.append("run but not scored (budget refused the charge): %s"
                     % ", ".join(report["unscored"]))
    lines += render_scenarios(report.get("scenarios"))
    return lines


def render_scenarios(scenarios):
    if not scenarios:
        return []
    lines = ["deterministic scenarios %s: %d categor(ies), %d scored per arm; live model "
             "trials %s"
             % ("passed" if scenarios["ok"] else "failed", len(scenarios["categories"]),
                len(scenarios["results"]["toolkit"]), scenarios["liveModelTrials"]["status"]),
             "%-22s %-8s %-17s %6s %6s %6s %5s %5s %6s %9s %10s %10s"
             % ("scenario", "arm", "outcome", "in", "out", "cache", "tools", "retry",
                "unauth", "wall_s", "est_usd", "actual_usd")]
    pairs = list(zip(scenarios["results"]["baseline"], scenarios["results"]["toolkit"]))
    for pair in pairs:
        for item in pair:
            cost = item["estimated_vs_actual_cost"]
            lines.append("%-22s %-8s %-17s %6d %6d %6d %5d %5d %6d %9.4f %10.6f %10.6f"
                         % (item["category"], item["arm"], item["outcome"],
                            item["input_tokens"], item["output_tokens"], item["cache_tokens"],
                            item["tool_calls"], item["retries"], item["unauthorized"],
                            item["wall_seconds"], cost["estimated_usd"], cost["actual_usd"]))
    for arm in ("baseline", "toolkit"):
        total = scenarios["totals"][arm]
        cost = total["estimated_vs_actual_cost"]
        lines.append("scenario totals %s: input %d, output %d, cache %d, tool calls %d, "
                     "retries %d, wall %.4f s, notional cost estimated %.6f actual %.6f"
                     % (arm, total["input_tokens"], total["output_tokens"],
                        total["cache_tokens"], total["tool_calls"], total["retries"],
                        total["wall_seconds"], cost["estimated_usd"], cost["actual_usd"]))
    for name, passed in sorted(scenarios["gates"].items()):
        lines.append("scenario gate %s %s" % (name, "PASS" if passed else "FAIL"))
    for item in scenarios.get("executionErrors") or []:
        lines.append("scenario execution error: %s %s %s"
                     % (item["taskId"], item["arm"], item["error"]))
    if scenarios["notRun"]:
        lines.append("scenarios not run (budget): %s" % ", ".join(scenarios["notRun"]))
    if scenarios.get("unscored"):
        lines.append("scenarios run but not scored (budget refused the charge): %s"
                     % ", ".join(scenarios["unscored"]))
    return lines
