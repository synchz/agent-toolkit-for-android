"""Short intent commands over the existing aat commands (DX-04).

    build    plan, or with execute run, one allowed Gradle task through the
             verifier; a failure is routed to the W08 build recovery plan
    feature  plan a scoped feature workflow from the request, the static
             project profile and the capability registry
    fix      route a defect or a failing build: W08 for a build failure (with
             the failing log when one is given), the defect specialists
             otherwise
    check    static inspection, readiness checks and, on a toolkit root, the
             script import boundaries; changes nothing, and runs no Gradle
             task, test or validator

Every intent is a plan by default. The only step that runs anything is
`build` with `execute`, which calls `verifier.verify` for one task the
verifier allows, from the detected Gradle root; it refuses a project without
a Gradle wrapper or a clean git revision before anything starts. The task
may write what Gradle writes; the verifier removes stale test results before
a test task and compares the tracked files before and after the run, so a
changed tracked file fails it as `tree-changed`. Untracked writes are not
checked. The stale results it removed are reported even when Gradle then
fails to start, since they are gone although nothing ran. Nothing here writes a file itself, and the project is read with the
static inspector, which never runs Gradle or a project script. The git
revision is read with read-only git commands.

Standard library only. This is an Android module: it may use the workflow and
toolkit layers, never the command line wiring.
"""

from __future__ import annotations

import re
import shlex
import sys
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parent)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import boundaries  # noqa: E402
import inspect_project  # noqa: E402
import specialist_workflows  # noqa: E402
import verifier  # noqa: E402

INTENTS = ("build", "feature", "fix", "check")
MAX_REQUEST_CHARS = 2000
ROUTE_LIMIT = 5
PROJECT = "<project>"

# Check statuses. A required check that is MISSING, UNSUPPORTED or FAILED
# makes `check` fail.
OK = "OK"
MISSING = "MISSING"
UNSUPPORTED = "UNSUPPORTED"
FAILED = "FAILED"
UNVERIFIED = "UNVERIFIED"
SKIPPED = "SKIPPED"
CHECK_STATUSES = (OK, MISSING, UNSUPPORTED, FAILED, UNVERIFIED, SKIPPED)
CHECK_FAILING = (MISSING, UNSUPPORTED, FAILED)

# Lines that show a log comes from a running app, not a Gradle build.
RUNTIME_CRASH_LINE = re.compile(
    r"(FATAL EXCEPTION|AndroidRuntime|\bANR in\b|Application Not Responding|"
    r"\bProcess: [\w.]+, PID)")
# Lines that show a Gradle build ran and failed.
GRADLE_FAILURE_LINE = re.compile(
    r"(FAILURE: Build failed|BUILD FAILED|Execution failed for task|What went wrong|"
    r"^> Task :|Gradle build daemon|org\.gradle\.)", re.MULTILINE)

# Lines that only a failed Gradle build prints. They make a log a build failure
# on their own, even when W08 cannot classify the cause.
GRADLE_BUILD_FAILED_LINE = re.compile(
    r"(FAILURE: Build failed|BUILD FAILED|Execution failed for task|"
    r"^> Task :\S+ FAILED\s*$)", re.MULTILINE)

# Words that make a fix request a build failure rather than a runtime defect.
BUILD_WORDS = re.compile(
    r"\b(build|builds|gradle|gradlew|sync|compile|compiles|compilation|kapt|ksp|agp|"
    r"dependency|dependencies|classpath|toolchain|jdk|daemon|r8|proguard|"
    r"manifest merger|could not resolve|duplicate class|unresolved reference)\b",
    re.IGNORECASE)
# The first line of a runtime failure in a log.
DEFECT_LINE = re.compile(r"(FATAL EXCEPTION|\bANR\b|Exception\b|Error\b|Caused by:)")

FEATURE_ROUTES = ("feature-planner", "feature-vertical-slice", "unit-test-writer",
                  "android-reviewer")
GREENFIELD_ROUTES = ("android-select-architecture", "android-architect")
BUILD_ROUTES = ("android-build-resolver", "gradle-troubleshooting")
DEFECT_ROUTES = ("android-code-fixer", "debugging-and-error-recovery", "unit-test-writer")
CHECK_ROUTES = {True: ("android-inspect-project", "android-architect"),
                False: ("android-select-architecture", "android-architect")}

# What an executed build may change: whatever the Gradle task writes, and the
# stale test results the verifier removes before a test task. The verifier
# compares tracked files only; untracked writes are not checked.
EXECUTE_WRITES = ("files the Gradle task writes; the verifier fails the run as "
                  "tree-changed when a tracked file changes and does not check "
                  "untracked files",
                  "stale test result files under build/ (test tasks only)")

UNIT_TEST_TASK = "testDebugUnitTest"
JVM_TEST_TASK = "test"
ASSEMBLE_TASK = "assembleDebug"
# The unit test task of each module type the inspector detects. A type not
# listed (an unknown type, `android-test`, `kotlin-multiplatform`, plain
# `java`) has no task the planner can be sure of, so it is left unresolved.
TEST_TASKS = {"android-application": UNIT_TEST_TASK, "android-library": UNIT_TEST_TASK,
              "android-dynamic-feature": UNIT_TEST_TASK,
              "kotlin-jvm": JVM_TEST_TASK, "java-library": JVM_TEST_TASK}
UNRESOLVED_TASK = "<test task>"


class ShortcutError(Exception):
    """An input that cannot be used. The message names no path."""


def _plain(text):
    """text as printable ASCII on one line; anything else is escaped."""
    text = str(text).encode("ascii", "backslashreplace").decode("ascii")
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: "\\x%02x" % ord(m.group()), text)


def clean_request(text):
    """The request with its whitespace collapsed; refuses empty or oversized text."""
    if not isinstance(text, str):
        raise ShortcutError("--request must be text")
    cleaned = " ".join(text.split())
    if not cleaned:
        raise ShortcutError("--request must not be empty")
    if len(cleaned) > MAX_REQUEST_CHARS:
        raise ShortcutError("--request is longer than %d characters" % MAX_REQUEST_CHARS)
    return cleaned


# Project facts

def is_toolkit_root(root):
    root = Path(root)
    return ((root / ".claude-plugin" / "plugin.json").is_file()
            and (root / "scripts" / "boundaries.py").is_file())


def project_facts(profile):
    """The facts a shortcut needs from a static project profile."""
    workspace = profile.get("workspace") or {}
    gradle_root = workspace.get("gradleRoot") or {}
    gradle = gradle_root.get("status") == "detected"
    directory = str(gradle_root.get("value") or ".") if gradle else "."
    # The verifier runs ROOT/<gradle root>/gradlew, so the properties file alone
    # is not a usable wrapper: the script must be found at the same root.
    wrapper_info = workspace.get("wrapper") or {}
    script = "gradlew" if directory == "." else "%s/gradlew" % directory
    wrapper = (wrapper_info.get("status") == "detected"
               and any(e.get("path") == script and e.get("rule") == "wrapper-script"
                       for e in wrapper_info.get("evidence") or []))
    modules = []
    for module in profile.get("modules") or []:
        kind = (module.get("buildScript") or {}).get("type") or {}
        modules.append({"path": module.get("path", ""),
                        "type": kind.get("value", "") if kind.get("status") == "detected"
                        else ""})
    support = profile.get("support") or {}
    return {"gradleProject": gradle, "gradleRoot": directory, "wrapper": wrapper,
            "supportStatus": support.get("status", "unknown"),
            "supportReasons": list(support.get("reasons") or []),
            "modules": modules, "findings": len(profile.get("findings") or [])}


def execution_root(root, facts):
    """The directory Gradle runs in: the detected Gradle root below `root`."""
    return Path(root) if facts["gradleRoot"] == "." else Path(root) / facts["gradleRoot"]


def _project_arg(facts):
    return PROJECT if facts["gradleRoot"] == "." else "%s/%s" % (PROJECT, facts["gradleRoot"])


def _android_modules(facts, kind):
    # The root module ":" counts when it applies an Android plugin itself.
    return [m["path"] for m in facts["modules"] if m["type"] == kind]


def _counted_modules(facts):
    """Modules to report: every subproject, and the root when it is an Android module."""
    return [m for m in facts["modules"]
            if m["path"] != ":" or m["type"].startswith("android-")]


def module_task(module, task):
    """The task path of `task` in `module`; the root module gives `:task`."""
    return ":%s" % task if module in (":", "") else "%s:%s" % (module, task)


def primary_module(facts):
    """The path of the first application module, else the first library, or None."""
    for kind in ("android-application", "android-library"):
        found = _android_modules(facts, kind)
        if found:
            return found[0]
    return None


def module_type(facts, module):
    """The detected type of `module`, or "" when it is not known."""
    for entry in facts["modules"]:
        if entry["path"] == module:
            return entry["type"]
    return ""


def module_test_task(facts, module):
    """The unit test task of `module` for its detected type, or None when the
    type gives no task the planner can be sure of."""
    task = TEST_TASKS.get(module_type(facts, module))
    return module_task(module, task) if task else None


def default_build_task(facts):
    module = primary_module(facts)
    return module_task(module, ASSEMBLE_TASK) if module else None


def _words(text):
    return {w for w in re.split(r"[^a-z0-9]+", text.lower()) if w}


def candidate_modules(facts, request):
    """Modules whose name, or a part of it, the request mentions."""
    words = _words(request)
    found = []
    for module in facts["modules"]:
        if module["path"] in (":", ""):
            continue
        parts = [p for p in re.split(r"[:\-_.]+", module["path"].lower()) if p]
        if parts and (parts[-1] in words or "-".join(parts[-2:]) in words):
            found.append(module["path"])
    return found


def _profile_summary(facts):
    return ("project gradle %s, wrapper %s, support %s, %d module(s), %d finding(s)"
            % ("found" if facts["gradleProject"] else "not found",
               "found" if facts["wrapper"] else "missing", facts["supportStatus"],
               len(_counted_modules(facts)), facts["findings"]))


# Routing

def _route(registry, name, reason):
    if registry is None:
        return None
    resolution = registry.resolve(name)
    if resolution is None:
        return None
    entry = resolution.entry
    return {"id": entry["id"], "name": entry["canonical_name"], "kind": entry["kind"],
            "installed": registry.summary(entry)["installed"],
            "invocation": registry.invocation(entry), "reason": reason}


def _routes(registry, names, reason, request=None):
    """Fixed routes for an intent, then the best registry matches of the request."""
    rows, seen = [], set()
    for name in names:
        row = _route(registry, name, reason)
        if row and row["id"] not in seen:
            rows.append(row)
            seen.add(row["id"])
    if registry is not None and request:
        for hit in registry.search(request, limit=ROUTE_LIMIT)["results"]:
            if hit["id"] in seen:
                continue
            rows.append({"id": hit["id"], "name": hit["canonical_name"], "kind": hit["kind"],
                         "installed": hit["installed"], "invocation": hit["invocation"],
                         "reason": "matches the request (score %s)" % hit.get("score")})
            seen.add(hit["id"])
    return rows


def _step(number, action, command=None):
    return {"step": number, "action": action, "command": command}


def _numbered(steps):
    return [_step(i, action, command) for i, (action, command) in enumerate(steps, start=1)]


def _report(intent, mode, ok, facts, ran=False, removed=(), **fields):
    """A shortcut report. mode is plan, execute or read-only; ran says whether
    anything was run, which only build --execute without a blocker does.
    `removed` are the stale test result files the verifier deleted; they are
    changes even when Gradle then failed to start, so dryRun is false."""
    writes = list(EXECUTE_WRITES) if ran else []
    if removed and not ran:
        writes += ["removed stale test result file %s" % path for path in removed]
    report = {"intent": intent, "mode": mode, "dryRun": not ran and not removed, "ran": ran,
              "writes": writes, "project": facts}
    report.update(fields)
    report["ok"] = ok
    return report


# build

def plan_build(root, task=None, execute=False, profile=None, revision=None, verify=None):
    """Plan one build verification; with execute, run it through the verifier.

    The plan lists blockers instead of running when the project has no
    Gradle project or wrapper, no usable task, or (for execute) no clean git
    revision. Only `verify` runs anything, and only when there is no blocker.
    `revision` and `verify` default to the verifier's, looked up at call time.
    """
    revision = revision or verifier.git_revision
    verify = verify or verifier.verify
    facts = project_facts(profile if profile is not None else inspect_project.inspect(root))
    chosen = task if task is not None else default_build_task(facts)
    blockers = []
    if not facts["gradleProject"]:
        blockers.append("no Gradle project was found at the root")
    if not facts["wrapper"]:
        blockers.append("no Gradle wrapper (gradlew) was found; the verifier runs only "
                        "./gradlew")
    if chosen is None:
        blockers.append("no Android module was found; give --task")
        allowed = False
    else:
        allowed = verifier.task_allowed(chosen)
        if not allowed:
            raise ShortcutError("--task is not a task the verifier allows (a unit test, "
                                "test, lint, assemble or connected test task)")
    directory = execution_root(root, facts)
    sha, dirty = revision(directory) if facts["gradleProject"] else (None, False)
    if execute and sha is None:
        blockers.append("the root is not a git checkout with a commit; the verifier needs a "
                        "revision")
    if execute and dirty:
        blockers.append("the git tree has uncommitted changes; commit or stash them first")
    shown = chosen or "<task>"
    rev = sha or "<sha>"
    gradle_arg = _project_arg(facts)
    steps = _numbered((
        ("Read the project structure statically", "aat inspect --root %s" % PROJECT),
        ("Run the task once through the verifier and keep its sealed evidence",
         "aat verify --root %s --gradle-task %s --criterion build --revision %s"
         % (gradle_arg, shown, rev)),
        ("If it fails, route the failing output to W08 build recovery",
         "aat fix --root %s --request \"build failed\" --log FILE" % PROJECT)))
    equivalent = ["aat inspect --root %s" % PROJECT,
                  "aat verify --root %s --gradle-task %s --criterion build --revision %s"
                  % (gradle_arg, shown, rev)]
    result = None
    ran = False
    removed = []
    if execute and not blockers:
        outcome = verify(directory, chosen, "build", sha)
        evidence = outcome["evidence"]
        # Only a run that reached Gradle counts; a refusal before it ran nothing.
        ran = outcome.get("executed") is True
        # Tracked apart from `ran`: the verifier may delete stale results and
        # then fail to start Gradle.
        removed = list(outcome.get("removedStaleResults") or [])
        result = {"verdict": outcome["verdict"], "failureClass": outcome.get("failureClass"),
                  "executed": ran,
                  "removedStaleResults": removed,
                  "exitCode": evidence.get("exitCode"),
                  "executedTests": evidence.get("executedTests", 0),
                  "revision": evidence.get("revision"),
                  # The whole sealed record, unchanged, for a review or gate.
                  "evidence": evidence}
        ok = outcome["verdict"] == verifier.PASSED
    else:
        ok = not blockers
    return _report("build", "execute" if execute else "plan", ok, facts, ran=ran,
                   removed=removed, task=chosen, taskAllowed=allowed, taskDefaulted=task is None,
                   revision=sha, dirty=bool(dirty), blockers=blockers, steps=steps,
                   equivalent=equivalent, result=result,
                   routes={"onFailure": "W08", "agents": list(BUILD_ROUTES[:1]),
                           "skills": list(BUILD_ROUTES[1:])})


# feature

def plan_feature(root, request, registry=None, profile=None):
    """A scoped feature workflow: inspect, plan, build in slices, verify, review."""
    request = clean_request(request)
    facts = project_facts(profile if profile is not None else inspect_project.inspect(root))
    scope = candidate_modules(facts, request)
    module = scope[0] if scope else primary_module(facts)
    notes = []
    if module is None:
        test_task = "<module>:%s" % UNIT_TEST_TASK
        shown_task = test_task
    else:
        test_task = module_test_task(facts, module)
        shown_task = test_task or UNRESOLVED_TASK
        if test_task is None:
            notes.append("the type of module %s gives no known unit test task; choose "
                         "it before verifying" % module)
    if facts["gradleProject"]:
        names = FEATURE_ROUTES
        steps = [("Read the project structure statically", "aat inspect --root %s" % PROJECT)]
    else:
        notes.append("no Gradle project was found; choose and record an architecture "
                     "before the first feature")
        names = GREENFIELD_ROUTES + FEATURE_ROUTES
        steps = [("Choose and record an architecture before scaffolding",
                  "/agent-toolkit-for-android:android-select-architecture")]
    if not scope:
        notes.append("the request names no module; the planner sets allowedPaths")
    steps += [
        ("Write the spec, acceptance criteria and ordered tasks, each with allowedPaths "
         "and a check", "Ask for the agent-toolkit-for-android:feature-planner agent"),
        ("Build one vertical slice at a time with a test and a green build after each",
         "/agent-toolkit-for-android:feature-vertical-slice"),
        ("Verify each slice through the verifier",
         "aat build --root %s --task %s --execute" % (PROJECT, shown_task)),
        ("Review the diff before merging",
         "Ask for the agent-toolkit-for-android:android-reviewer agent")]
    routes = _routes(registry, names, "owns a step of the feature workflow", request)
    return _report("feature", "plan", True, facts, request=request, scope=scope,
                   checkTask=test_task, notes=notes, steps=_numbered(steps), routes=routes,
                   equivalent=["aat inspect --root %s" % PROJECT,
                               "aat find -- %s" % shlex.quote(request)])


# fix

def _defect_evidence(log_text):
    for number, line in enumerate(log_text.splitlines()[:specialist_workflows.MAX_LOG_LINES],
                                  start=1):
        if DEFECT_LINE.search(line):
            return {"line": number, "text": line.strip()[:240]}
    return None


def runtime_crash_only(log_text):
    """True when a log shows an app crash or ANR and no failed Gradle build.

    W08 patterns such as `OutOfMemoryError` also appear in app crashes, so a
    W08 class found in such a log is not evidence of a build failure."""
    head = "\n".join(log_text.splitlines()[:specialist_workflows.MAX_LOG_LINES])
    return (RUNTIME_CRASH_LINE.search(head) is not None
            and GRADLE_FAILURE_LINE.search(head) is None)


def gradle_build_failed(log_text):
    """True when a log holds a line only a failed Gradle build prints."""
    head = "\n".join(log_text.splitlines()[:specialist_workflows.MAX_LOG_LINES])
    return GRADLE_BUILD_FAILED_LINE.search(head) is not None


def plan_fix(root, request, log_text=None, registry=None, profile=None):
    """Route a failing build to W08 and anything else to the defect specialists."""
    request = clean_request(request)
    facts = project_facts(profile if profile is not None else inspect_project.inspect(root))
    w08 = None
    if log_text is not None:
        try:
            w08 = specialist_workflows.plan_w08(log_text, {})
        except specialist_workflows.WorkflowError as exc:
            raise ShortcutError(str(exc)) from None
    # A log that shows an app crash and no failed Gradle build outweighs the
    # request's words: "the release build crashes" is still a runtime defect.
    runtime_only = log_text is not None and runtime_crash_only(log_text)
    classified = (w08 is not None and w08["primaryClass"] != "unclassified"
                  and not runtime_only)
    build_words = BUILD_WORDS.search(request) is not None and not runtime_only
    # A failed Gradle build is a build failure even when W08 cannot classify it;
    # the plan then keeps W08's unclassified recovery steps.
    build_failed = log_text is not None and gradle_build_failed(log_text)
    kind = "build" if classified or build_words or build_failed else "defect"
    # W08 classes in a log routed as a defect are not build failures to act on.
    ignored = []
    if kind == "defect" and w08 is not None:
        ignored = [c["class"] for c in w08["classes"]]
        w08 = None
    module = primary_module(facts)
    test_task = module_task(module, UNIT_TEST_TASK) if module else "<module>:%s" % UNIT_TEST_TASK
    evidence = None
    if kind == "build":
        names = BUILD_ROUTES
        if w08 is None:
            steps = [("Capture the failing build output and plan again with it",
                      "aat fix --root %s --request \"...\" --log FILE" % PROJECT)]
        else:
            steps = [(s["action"], s["command"]) for s in w08["steps"]]
        steps.append(("Prove the fix through the verifier",
                      "aat build --root %s --task <failing task> --execute" % PROJECT))
        equivalent = ["aat workflow-plan W08 --root %s --log FILE" % PROJECT]
    else:
        names = DEFECT_ROUTES
        if log_text is not None:
            evidence = _defect_evidence(log_text)
        steps = [
            ("Reproduce the failure and read the stack trace from the root cause",
             "/agent-toolkit-for-android:debugging-and-error-recovery"),
            ("Isolate the faulty component and propose a minimal fix",
             "Ask for the agent-toolkit-for-android:android-code-fixer agent"),
            ("Write a failing regression test before the fix",
             "Ask for the agent-toolkit-for-android:unit-test-writer agent"),
            ("Prove the fix through the verifier",
             "aat build --root %s --task %s --execute" % (PROJECT, test_task))]
        equivalent = ["aat find -- %s" % shlex.quote(request)]
    routes = _routes(registry, names, "owns %s recovery" % kind, request)
    return _report("fix", "plan", True, facts, request=request, kind=kind,
                   logGiven=log_text is not None, w08=w08, ignoredW08Classes=ignored,
                   evidence=evidence,
                   steps=_numbered(steps), routes=routes, equivalent=equivalent)


# check

def _check(ident, status, detail, required):
    return {"id": ident, "status": status, "detail": detail, "required": required}


def run_check(root, registry=None, profile=None, revision=None):
    """Static readiness of a project, or the import boundaries of a toolkit root."""
    revision = revision or verifier.git_revision
    toolkit = is_toolkit_root(root)
    facts = project_facts(profile if profile is not None else inspect_project.inspect(root))
    gradle = facts["gradleProject"]
    kind = "android-project" if gradle else ("toolkit" if toolkit else "unknown")
    checks = [_check("gradle-project", OK if gradle else MISSING,
                     "Gradle settings found" if gradle else "no Gradle settings at the root",
                     not toolkit)]
    if gradle:
        checks.append(_check("gradle-wrapper", OK if facts["wrapper"] else MISSING,
                             "gradlew and its properties found" if facts["wrapper"]
                             else "no Gradle wrapper; aat build cannot run", True))
        support = {"supported": OK, "partial": UNVERIFIED}.get(facts["supportStatus"],
                                                               UNSUPPORTED)
        detail = facts["supportStatus"]
        if facts["supportReasons"]:
            detail += ": " + ", ".join(facts["supportReasons"])
        checks.append(_check("support", support, detail, True))
        modules = _counted_modules(facts)
        checks.append(_check("modules", OK if modules else UNVERIFIED,
                             "%d module(s)" % len(modules), False))
        sha, dirty = revision(execution_root(root, facts))
        if sha is None:
            checks.append(_check("git", UNVERIFIED, "not a git checkout with a commit; "
                                 "aat build --execute needs one", False))
        else:
            checks.append(_check("git", UNVERIFIED if dirty else OK,
                                 "uncommitted changes" if dirty else "clean", False))
        guidance = (Path(root) / "CLAUDE.md").is_file() or (Path(root) / ".claude").is_dir()
        checks.append(_check("project-guidance", OK if guidance else UNVERIFIED,
                             "CLAUDE.md or .claude/ found" if guidance
                             else "no CLAUDE.md or .claude/; see "
                                  "templates/consumer-claude-guidance.md", False))
    if toolkit:
        problems, checked, _ = boundaries.check_tree(Path(root) / "scripts")
        checks.append(_check("boundaries", FAILED if problems else OK,
                             "%d problem(s) in %d script(s)" % (len(problems), len(checked))
                             if problems else "respected in %d script(s)" % len(checked),
                             True))
        boundary_problems = problems
    else:
        checks.append(_check("boundaries", SKIPPED,
                             "not a toolkit root; script import boundaries do not apply",
                             False))
        boundary_problems = []
    failed = [c for c in checks if c["required"] and c["status"] in CHECK_FAILING]
    # check is readiness only: say what it did not run.
    not_run = ["the toolkit validator", "the unit tests"] if toolkit else \
        ["Gradle", "the project's tests", "the toolkit validator"]
    verify_with = ("python scripts/validate_toolkit.py" if toolkit
                   else "aat build --root %s --task <task> --execute" % PROJECT)
    routes = [] if kind == "toolkit" else _routes(registry, CHECK_ROUTES[gradle],
                                                   "a next step for this project")
    return _report("check", "read-only", not failed, facts, kind=kind, checks=checks,
                   failed=[c["id"] for c in failed], boundaryProblems=boundary_problems,
                   readinessOnly=True, notRun=not_run, verifyWith=verify_with,
                   routes=routes,
                   equivalent=["aat inspect --root %s" % PROJECT,
                               "aat boundaries --root %s" % PROJECT if toolkit
                               else "aat start --root %s" % PROJECT])


# Rendering

def render(report):
    """Text lines of a shortcut report."""
    intent = report["intent"]
    lines = ["%s %s%s" % (intent, report["mode"],
                          " (dry run)" if report["mode"] == "plan" else ""),
             _profile_summary(report["project"])]
    if intent == "build":
        if report["task"]:
            lines.append("task %s%s" % (report["task"],
                                        " (default)" if report["taskDefaulted"] else ""))
        lines.append("revision %s%s" % (report["revision"] or "unknown",
                                        ", dirty" if report["dirty"] else ""))
        lines += ["blocker %s" % b for b in report["blockers"]]
        if report["result"]:
            result = report["result"]
            lines.append("verdict %s" % result["verdict"])
            if result["failureClass"]:
                lines.append("class %s" % result["failureClass"])
            lines.append("exit code %s" % result["exitCode"])
    elif intent == "feature":
        lines.append("request %s" % _plain(report["request"]))
        lines.append("scope %s" % (", ".join(report["scope"]) or "not named"))
        lines += ["note %s" % n for n in report["notes"]]
    elif intent == "fix":
        lines.append("request %s" % _plain(report["request"]))
        lines.append("kind %s" % report["kind"])
        if report["w08"]:
            lines.append("primary class %s" % report["w08"]["primaryClass"])
            lines += ["class %s line %d: %s" % (c["class"], c["evidence"]["line"],
                                                _plain(c["evidence"]["text"]))
                      for c in report["w08"]["classes"]]
        if report["ignoredW08Classes"]:
            lines.append("not a build failure: the log shows an app crash and no failed "
                         "Gradle build, so W08 class(es) %s are not applied"
                         % ", ".join(report["ignoredW08Classes"]))
        if report["evidence"]:
            lines.append("evidence line %d: %s" % (report["evidence"]["line"],
                                                   _plain(report["evidence"]["text"])))
    elif intent == "check":
        lines.append("kind %s" % report["kind"])
        lines += ["%s %s %s (%s)" % (c["id"], c["status"], c["detail"],
                                     "required" if c["required"] else "not required")
                  for c in report["checks"]]
        lines += ["problem %s" % p for p in report["boundaryProblems"]]
        lines.append("readiness only: %s were not run; to verify, run %s"
                     % (", ".join(report["notRun"]), report["verifyWith"]))
    for step in report.get("steps", []):
        line = "step %d %s" % (step["step"], step["action"])
        if step["command"]:
            line += ": %s" % _plain(step["command"])
        lines.append(line)
    routes = report.get("routes")
    if isinstance(routes, list):
        lines += ["route %s %s: %s" % (r["kind"], r["name"], r["invocation"] or "not installed")
                  for r in routes]
    elif routes:
        lines.append("route on failure %s: agents %s; skills %s"
                     % (routes["onFailure"], ", ".join(routes["agents"]),
                        ", ".join(routes["skills"])))
    lines += ["same as %s" % _plain(e) for e in report.get("equivalent", [])]
    if report["ran"]:
        lines.append("ran one Gradle task through the verifier; the verifier compares "
                     "tracked files before and after and does not check untracked files")
    elif report["mode"] == "execute" and not report["dryRun"]:
        lines.append("blocked: Gradle did not run, but the verifier removed stale test "
                     "result files first")
        lines += [_plain(w) for w in report["writes"]]
    elif report["mode"] == "execute":
        lines.append("blocked: nothing was run and nothing was changed")
    else:
        lines.append("nothing was changed and no build was run")
    lines.append("ok %s" % ("yes" if report["ok"] else "no"))
    return lines
