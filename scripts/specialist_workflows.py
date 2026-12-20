"""Deterministic workflow planners for the Android specialists.

    W08  build recovery: classify a Gradle, AGP, Kotlin, KSP or kapt,
         dependency, daemon or cache failure log and order the recovery
         steps from least to most invasive, each with the command that proves
         it worked
    W09  migration: staged plan with a checkpoint and a rollback per stage
         for AGP and Gradle, Kotlin, Compose, Hilt, Room, targetSdk or a
         library, one major step at a time; Room plans check the migration
         chain from every supported schema version
    W10  performance optimization: the T09 comparison (perfcompare) of a
         baseline and a post-change run, and the remediation for each metric
         that regressed
    W14  cross-platform isolation: credentials, environment variables and
         build directories of the enabled optional packs (packs)

Every plan names the toolkit agents and skills that own the work, and the
verification commands the invoking session runs. A plan is advice: nothing is
built, run or changed here.

Standard library only. This is an Android module: it may use the workflow
and toolkit layers, never the command line wiring.
"""

from __future__ import annotations

import re
import sys
from pathlib import Path

_SCRIPTS = str(Path(__file__).resolve().parent)
if _SCRIPTS not in sys.path:
    sys.path.insert(0, _SCRIPTS)

import background  # noqa: E402
import packs  # noqa: E402
import perfcompare  # noqa: E402

WORKFLOWS = {
    "W08": "build recovery",
    "W09": "migration with staged checkpoints and rollback",
    "W10": "performance optimization with the T09 comparison",
    "W14": "cross-platform isolation of optional packs",
}
MAX_LOG_LINES = 20000


class WorkflowError(Exception):
    """An input that cannot be used. The message names no path."""


# W08: build recovery

# (class, title, patterns, steps). Each step is (action, command, proves,
# invasiveness 1..4). The first matching line of each class is the evidence.
FAILURE_CLASSES = (
    ("dependency-resolution", "Dependency resolution",
     (r"Could not resolve (all files|all dependencies|all artifacts)",
      r"Could not find [\w.-]+:[\w.-]+", r"Could not resolve [\w.-]+:[\w.-]+:"),
     (("Read the unresolved coordinate and the repository list in settings.gradle.kts "
       "(dependencyResolutionManagement)", "./gradlew :<module>:dependencies "
       "--configuration <variant>RuntimeClasspath", "which coordinate and repository fail", 1),
      ("Fix the coordinate or version in gradle/libs.versions.toml, or add the missing "
       "repository", "./gradlew :<module>:dependencyInsight --dependency <group:name> "
       "--configuration <variant>RuntimeClasspath", "the dependency now resolves", 2),
      ("Refresh dependencies only if a cached failure persists",
       "./gradlew --refresh-dependencies help", "no cached resolution failure remains", 3))),
    ("version-conflict", "Dependency version conflict",
     (r"Conflict with dependency", r"Duplicate class [\w.$]+ found in modules",
      r"Cannot find a version of '[\w.-]+:[\w.-]+' that satisfies"),
     (("Find which paths bring each version", "./gradlew :<module>:dependencyInsight "
       "--dependency <group:name>", "the conflicting paths", 1),
      ("Align versions with a BOM or a catalog constraint; exclude the duplicate artifact "
       "only when it is truly redundant", "./gradlew :<module>:assemble<Variant>",
       "the build links one version", 2))),
    ("agp-gradle-mismatch", "Android Gradle Plugin and Gradle version mismatch",
     (r"Minimum supported Gradle version is", r"requires Gradle [0-9.]+ or",
      r"The Android Gradle plugin supports only", r"Android Gradle plugin requires Java"),
     (("Compare AGP, Gradle wrapper and JDK versions with the compatibility table",
       "./gradlew --version", "the versions in use", 1),
      ("Update gradle/wrapper/gradle-wrapper.properties or the AGP version, one step at a "
       "time", "./gradlew help", "the build configures", 2))),
    ("jdk-mismatch", "JDK version mismatch",
     (r"Unsupported class file major version", r"invalid source release",
      r"requires Java [0-9]+", r"Inconsistent JVM-target compatibility"),
     (("Check the JDK Gradle runs on and the toolchain the build declares",
       "./gradlew --version", "the JVM in use", 1),
      ("Set kotlin { jvmToolchain(<n>) } and matching compileOptions, or point "
       "org.gradle.java.home at a supported JDK", "./gradlew :<module>:compile<Variant>Kotlin",
       "Java and Kotlin targets agree", 2))),
    ("kotlin-metadata", "Kotlin compiler or metadata incompatibility",
     (r"was compiled with an incompatible version of Kotlin",
      r"Module was compiled with an incompatible version",
      r"binary version of its metadata is [0-9.]+, expected version is"),
     (("Find the library built with a newer Kotlin", "./gradlew :<module>:dependencies",
       "which artifact carries the newer metadata", 1),
      ("Upgrade the Kotlin Gradle plugin, or pin the library to a version built for the "
       "project's Kotlin", "./gradlew :<module>:compile<Variant>Kotlin",
       "Kotlin compiles", 2))),
    ("ksp-kapt", "Annotation processing (KSP or kapt)",
     (r"\[ksp\]", r"e: \[kapt\]", r"kaptGenerateStubs", r"KSP version [0-9.-]+ is too old",
      r"error: \[Dagger/", r"Execution failed for task ':[\w:-]*:ksp", r"Hilt"),
     (("Read the first processor error, not the cascade after it",
       "./gradlew :<module>:ksp<Variant>Kotlin --stacktrace", "the processor and symbol "
       "that fail", 1),
      ("Match the KSP version to the Kotlin version, or fix the annotated code (missing "
       "binding, wrong scope)", "./gradlew :<module>:assemble<Variant>",
       "code generation succeeds", 2))),
    ("manifest-merger", "Manifest merger",
     (r"Manifest merger failed", r"android:exported needs to be explicitly specified"),
     (("Read the merged manifest report", "./gradlew :<module>:process<Variant>Manifest",
       "which manifests conflict", 1),
      ("Declare android:exported or a tools:replace / tools:node rule for the conflict",
       "./gradlew :<module>:process<Variant>Manifest", "the manifest merges", 2))),
    ("r8-missing-class", "R8 or ProGuard missing class",
     (r"Missing class [\w.$]+", r"R8: ", r"ERROR: Missing classes detected while running R8"),
     (("Read missing_rules.txt from the build outputs", "./gradlew "
       ":<module>:minify<Variant>WithR8", "the generated keep or dontwarn rules", 1),
      ("Add only the rules the library documents, in proguard-rules.pro",
       "./gradlew :<module>:assembleRelease", "the release build shrinks", 2))),
    ("configuration-cache", "Configuration cache problem",
     (r"Configuration cache problems found", r"configuration cache state could not be"),
     (("Open the configuration cache report named in the output",
       "./gradlew help --configuration-cache", "which build logic reads state at "
       "execution time", 1),
      ("Fix the build logic; disable the cache for one task only as a recorded exception",
       "./gradlew <task> --configuration-cache", "the cache is stored and reused", 2))),
    ("daemon-memory", "Gradle or Kotlin daemon out of memory",
     (r"OutOfMemoryError", r"GC overhead limit exceeded", r"Metaspace",
      r"Gradle build daemon disappeared unexpectedly", r"The Kotlin daemon .* (died|crashed)"),
     (("Stop the daemons", "./gradlew --stop", "no stale daemon holds memory", 2),
      ("Raise org.gradle.jvmargs (and kotlin.daemon.jvmargs) in gradle.properties within "
       "the machine's memory", "./gradlew <task>", "the task completes", 3))),
    ("cache-corruption", "Corrupt Gradle or build cache",
     (r"Could not read workspace metadata", r"Corrupted (DataBlock|cache)",
      r"zip END header not found", r"Could not open [\w-]+ generic class cache",
      r"Timeout waiting to lock"),
     (("Stop the daemons", "./gradlew --stop", "no process holds the cache lock", 2),
      ("Clean the project outputs", "./gradlew clean", "no stale outputs remain", 3),
      ("Only after diagnosis, delete the named corrupt cache directory under the Gradle "
       "user home and build again", "./gradlew <task>", "the cache is rebuilt", 4))),
    ("offline", "Network or offline mode",
     (r"No cached version of .* available for offline mode", r"Could not GET",
      r"Connection (refused|timed out)", r"UnknownHostException"),
     (("Check whether offline mode, a proxy or a repository outage is the cause",
       "./gradlew help --offline", "whether the cache alone is enough", 1),
      ("Restore network access or a mirror, then resolve once online",
       "./gradlew <task>", "the dependency downloads", 2))),
    ("compilation", "Kotlin or Java compilation error",
     (r"^e: ", r"error: cannot find symbol", r"Unresolved reference",
      r"Compilation error\. See log"),
     (("Read the first compiler error with its file and line",
       "./gradlew :<module>:compile<Variant>Kotlin", "the failing source location", 1),
      ("Fix the source; do not change build settings for a code error",
       "./gradlew :<module>:compile<Variant>Kotlin", "the module compiles", 2))),
)
# Minimum Gradle for an AGP minor, from the AGP release notes. Check the
# current table before relying on a newer row.
AGP_MIN_GRADLE = {
    "8.0": "8.0", "8.1": "8.0", "8.2": "8.2", "8.3": "8.4", "8.4": "8.6", "8.5": "8.7",
    "8.6": "8.7", "8.7": "8.9", "8.8": "8.10.2", "8.9": "8.11.1", "8.10": "8.11.1",
    "8.11": "8.13", "8.12": "8.13", "8.13": "8.13", "9.0": "9.1.0",
}
AGP_MIN_JDK = {"8": 17, "9": 17}
W08_ROUTING = {"agents": ["android-build-resolver"],
               "skills": ["gradle-troubleshooting", "gradle-build"]}


def _version(text):
    parts = re.findall(r"[0-9]+", str(text or ""))
    return tuple(int(p) for p in parts[:3]) if parts else None


def check_versions(facts):
    """Findings for AGP, Gradle and JDK versions in facts."""
    found = []
    agp, gradle, jdk = facts.get("agp"), facts.get("gradle"), facts.get("jdk")
    agp_v = _version(agp)
    if agp_v and gradle:
        minimum = AGP_MIN_GRADLE.get("%d.%d" % agp_v[:2])
        if minimum and _version(gradle) < _version(minimum):
            found.append("AGP %s needs Gradle %s or newer; the wrapper is %s"
                         % (agp, minimum, gradle))
        elif minimum is None:
            found.append("AGP %s is not in the compatibility table; check the current AGP "
                         "release notes" % agp)
    if agp_v and jdk is not None:
        minimum = AGP_MIN_JDK.get(str(agp_v[0]))
        jdk_v = _version(jdk)
        if minimum and jdk_v and jdk_v[0] < minimum:
            found.append("AGP %s needs JDK %d or newer; the build runs on JDK %s"
                         % (agp, minimum, jdk))
    return found


def plan_w08(log_text, facts=None):
    """The W08 recovery plan for a build log (and optional version facts)."""
    if not isinstance(log_text, str):
        raise WorkflowError("the build log must be text")
    facts = facts or {}
    if not isinstance(facts, dict):
        raise WorkflowError("facts must be an object")
    lines = log_text.splitlines()[:MAX_LOG_LINES]
    matched = []
    # On one line, a specific class wins over a generic one: FAILURE_CLASSES
    # lists the generic compilation class last, and ties keep that order.
    for rank, (key, title, patterns, steps) in enumerate(FAILURE_CLASSES):
        compiled = [re.compile(p) for p in patterns]
        evidence = None
        for number, line in enumerate(lines, start=1):
            if any(c.search(line) for c in compiled):
                evidence = {"line": number, "text": line.strip()[:240]}
                break
        if evidence:
            matched.append((evidence["line"], rank, key, title, steps, evidence))
    matched.sort(key=lambda m: (m[0], m[1]))
    matched = [m[:1] + m[2:] for m in matched]
    classes = [{"class": key, "title": title, "evidence": evidence}
               for _, key, title, _, evidence in matched]
    steps = []
    for _, key, _, recipe, _ in matched:
        for action, command, proves, level in recipe:
            steps.append({"class": key, "action": action, "command": command,
                          "proves": proves, "invasiveness": level})
    # Least invasive first; within a level, the earliest error first.
    order = {key: index for index, (_, key, _, _, _) in enumerate(matched)}
    steps.sort(key=lambda s: (s["invasiveness"], order[s["class"]]))
    for index, step in enumerate(steps, start=1):
        step["step"] = index
    version_findings = check_versions(facts)
    if not classes:
        steps = [{"step": 1, "class": "unclassified", "action": "Rerun the failing task with "
                  "--stacktrace and read the first error", "command": "./gradlew <task> "
                  "--stacktrace", "proves": "the root error", "invasiveness": 1}]
    primary = classes[0]["class"] if classes else "unclassified"
    return {"workflow": "W08", "title": WORKFLOWS["W08"], "primaryClass": primary,
            "classes": classes, "versionFindings": version_findings, "steps": steps,
            "routing": W08_ROUTING,
            "verification": ["./gradlew <failing task> (exit code 0 recorded)",
                             "aat verify --root . --gradle-task <task> --criterion <id> "
                             "--revision <sha>"],
            "rules": ["Fix the first error; later errors are often its cascade.",
                      "Never delete caches before the cause is known.",
                      "Never add --offline, disable a check or skip tests to get green."],
            "ok": True}


# W09: migration

MIGRATION_KINDS = ("agp", "gradle", "kotlin", "compose", "hilt", "room", "targetSdk", "library")
# Behavior changes to check per targetSdk level (summaries; read the
# platform behavior change pages for the full list).
TARGET_SDK_CHANGES = {
    33: ["POST_NOTIFICATIONS runtime permission", "granular media permissions"],
    34: ["foreground service types required", "implicit intents to internal components "
         "restricted", "exact alarms denied by default for new installs"],
    35: ["edge-to-edge enforced", "foreground service timeouts for dataSync"],
    36: ["orientation and resizability restrictions ignored on large screens",
         "predictive back on by default"],
}
W09_ROUTING = {
    "agp": (["android-build-resolver"], ["deprecation-and-migration", "gradle-build"]),
    "gradle": (["android-build-resolver"], ["deprecation-and-migration", "gradle-build"]),
    "kotlin": (["android-build-resolver", "android-reviewer"],
               ["deprecation-and-migration", "coroutines-patterns"]),
    "compose": (["ui-impl", "android-reviewer"], ["deprecation-and-migration",
                                                  "jetpack-compose"]),
    "hilt": (["wiring-impl"], ["deprecation-and-migration", "hilt-di"]),
    "room": (["room-migration-planner", "data-impl"], ["deprecation-and-migration", "room"]),
    "targetSdk": (["android-developer", "android-security-reviewer"],
                  ["deprecation-and-migration", "fundamentals"]),
    "library": (["android-build-resolver"], ["deprecation-and-migration"]),
}


def _major_steps(kind, start, end):
    """Intermediate versions to stop at, one major (or AGP minor line) at a
    time."""
    a, b = _version(start), _version(end)
    if not a or not b:
        raise WorkflowError("from and to must be versions")
    if b <= a:
        raise WorkflowError("to must be newer than from")
    if kind == "targetSdk":
        return [str(v) for v in range(a[0] + 1, b[0] + 1)]
    if kind == "agp":
        out = []
        if a[0] < 8 <= b[0] and (8, 0) > a[:2]:
            out.append("8.0.0")
        if b[0] >= 9 and a[0] < 9:
            out.append("8.13.0")
        return [v for v in out if _version(v) > a and _version(v) < b] + [end]
    majors = [m for m in range(a[0] + 1, b[0] + 1)]
    return ["%d.0.0" % m for m in majors[:-1]] + [end] if majors else [end]


def plan_w09(spec):
    """The W09 plan: one stage per step, each with a checkpoint and a
    rollback, and the gate commands that must pass before the next stage."""
    if not isinstance(spec, dict):
        raise WorkflowError("the migration input must be an object")
    kind = spec.get("kind")
    if kind not in MIGRATION_KINDS:
        raise WorkflowError("kind must be one of %s" % ", ".join(MIGRATION_KINDS))
    modules = spec.get("modules", [":app"])
    if not (isinstance(modules, list) and modules and all(isinstance(m, str) for m in modules)):
        raise WorkflowError("modules must be a nonempty list of Gradle paths")
    findings, problems = [], []
    if kind == "room":
        supported = spec.get("supportedVersions")
        migrations = spec.get("migrations")
        latest = spec.get("to")
        if not (isinstance(supported, list) and supported
                and all(isinstance(v, int) for v in supported)):
            raise WorkflowError("room needs supportedVersions, a list of schema versions")
        if not isinstance(latest, int) or not isinstance(migrations, list):
            raise WorkflowError("room needs an integer to and a migrations list")
        problems = background.check_migrations(supported, migrations, latest)
        if spec.get("exportSchema") is False:
            problems.append("exportSchema is false; schema JSON files are required to test "
                            "migrations")
        targets = [str(step.get("to")) for step in sorted(
            (m for m in migrations if isinstance(m, dict) and isinstance(m.get("to"), int)),
            key=lambda m: m["to"])]
        start = str(min(supported))
    else:
        start, end = spec.get("from"), spec.get("to")
        if not isinstance(start, str) or not isinstance(end, str):
            raise WorkflowError("from and to must be version strings")
        targets = _major_steps(kind, start, end)
        if kind == "targetSdk":
            for level in targets:
                for change in TARGET_SDK_CHANGES.get(int(level), ["read the behavior "
                                                                  "changes for API %s" % level]):
                    findings.append("API %s: %s" % (level, change))
        if kind == "agp":
            for target in targets:
                minimum = AGP_MIN_GRADLE.get("%d.%d" % _version(target)[:2])
                if minimum:
                    findings.append("AGP %s needs Gradle %s or newer" % (target, minimum))
    gates = ["./gradlew %s:assembleDebug" % m for m in modules]
    gates += ["./gradlew %s:testDebugUnitTest" % m for m in modules]
    if kind == "room":
        gates.append("./gradlew %s:connectedDebugAndroidTest (MigrationTestHelper tests for "
                     "every step)" % modules[0])
    if kind == "targetSdk":
        gates.append("./gradlew lint")
    stages = [{"stage": 0, "title": "Baseline checkpoint",
               "changes": ["record the current versions and a green build"],
               "checkpoint": "commit or tag the current head as the rollback point",
               "rollback": "nothing to roll back", "gates": list(gates)}]
    previous = start
    for index, target in enumerate(targets, start=1):
        stages.append({"stage": index, "title": "%s %s -> %s" % (kind, previous, target),
                       "changes": _stage_changes(kind, previous, target),
                       "checkpoint": "one commit for this stage only, after every gate passes",
                       "rollback": "revert the stage %d commit; earlier stages stay" % index,
                       "gates": list(gates)})
        previous = target
    agents, skills = W09_ROUTING[kind]
    return {"workflow": "W09", "title": WORKFLOWS["W09"], "kind": kind, "from": start,
            "to": spec.get("to"), "modules": modules, "stages": stages, "findings": findings,
            "problems": problems, "ok": not problems,
            "routing": {"agents": agents, "skills": skills},
            "rules": ["One stage per commit; never combine two major steps.",
                      "A stage starts only when the previous stage's gates passed.",
                      "Never ship a destructive migration without an approval."]}


def _stage_changes(kind, start, target):
    if kind == "room":
        return ["add Migration(%s, %s) or an AutoMigration with a spec" % (start, target),
                "bump the @Database version to %s and export the schema JSON" % target,
                "add a MigrationTestHelper test from %s to %s" % (start, target)]
    if kind == "targetSdk":
        return ["set targetSdk to %s" % target,
                "handle the behavior changes listed for API %s" % target]
    if kind == "compose":
        return ["update the Compose BOM to %s" % target,
                "fix deprecations reported by the compiler and lint"]
    if kind == "hilt":
        return ["update Hilt and its KSP processor to %s together" % target,
                "regenerate components and fix binding errors"]
    if kind == "kotlin":
        return ["update the Kotlin Gradle plugin to %s" % target,
                "update KSP and the Compose compiler plugin to the matching versions"]
    if kind in ("agp", "gradle"):
        return ["update %s to %s" % ("the Android Gradle Plugin" if kind == "agp"
                                     else "the Gradle wrapper", target),
                "run the AGP Upgrade Assistant or apply the documented DSL changes"]
    return ["update the library to %s and follow its migration guide" % target]


# W10: performance optimization

REMEDIATION = (
    (("startup", "timetoinitialdisplay", "timetofulldisplay", "coldstart"),
     ["Generate and ship a Baseline Profile and a Startup Profile",
      "Move work off Application.onCreate; defer with App Startup or lazy init"]),
    (("frame", "jank", "overrun", "frameduration"),
     ["Check Compose stability and skippability; add keys to lazy lists",
      "Move work off the main thread; profile with a system trace"]),
    (("memory", "heap", "rss", "pss", "alloc"),
     ["Capture a heap dump and check for leaks with LeakCanary",
      "Size bitmaps to their view and bound caches"]),
    (("anr", "main"),
     ["Read the ANR trace; remove disk and network work from the main thread"]),
)


def remediation_for(name):
    lowered = name.casefold()
    for keys, steps in REMEDIATION:
        if any(k in lowered for k in keys):
            return steps
    return ["Profile the scenario and measure again before changing code"]


def plan_w10(spec):
    """The W10 plan: without a candidate, the measurement plan; with both
    sets, the T09 comparison and the remediation for regressions."""
    if not isinstance(spec, dict):
        raise WorkflowError("the performance input must be an object")
    measure = ["./gradlew :<benchmark-module>:connectedBenchmarkAndroidTest (Macrobenchmark "
               "on a physical device or a stable emulator, release-like build)",
               "aat perf-record --root . --macrobenchmark <benchmarkData.json> --label "
               "<label> --device <device> --abi <abi> --variant <variant> --out <file>",
               "aat perf-compare --root . --baseline baseline.json --candidate after.json"]
    routing = {"agents": ["mobile-performance-reviewer"],
               "skills": ["performance-optimization"]}
    if "baseline" not in spec:
        raise WorkflowError("the performance input needs a baseline measurement set")
    try:
        baseline = perfcompare.load_set(spec["baseline"], "baseline")
        candidate = (perfcompare.load_set(spec["candidate"], "candidate")
                     if spec.get("candidate") is not None else None)
        thresholds = perfcompare.thresholds_from(spec.get("thresholds"))
    except perfcompare.PerfError as exc:
        raise WorkflowError(str(exc)) from None
    if candidate is None:
        return {"workflow": "W10", "title": WORKFLOWS["W10"], "phase": "measure",
                "ok": True, "verdict": None, "comparison": None,
                "steps": ["Keep the baseline set; change one thing; record the post-change "
                          "set on the same device, ABI and build variant"] + measure,
                "routing": routing}
    comparison = perfcompare.compare(baseline, candidate, thresholds)
    actions = []
    for row in comparison["metrics"]:
        if row["status"] in (perfcompare.FAILED, perfcompare.REGRESSED):
            actions.append({"metric": row["name"], "status": row["status"],
                            "steps": remediation_for(row["name"])})
        elif row["status"] == perfcompare.INSUFFICIENT:
            actions.append({"metric": row["name"], "status": row["status"],
                            "steps": ["Record more iterations; the comparison is not "
                                      "trustworthy yet"]})
    if comparison["environmentMismatch"]:
        actions.append({"metric": "(environment)", "status": "mismatch",
                        "steps": ["Record both runs on the same device, ABI and build "
                                  "variant before trusting the deltas"]})
    return {"workflow": "W10", "title": WORKFLOWS["W10"], "phase": "compare",
            "ok": comparison["verdict"] != perfcompare.FAIL, "verdict": comparison["verdict"],
            "comparison": comparison, "actions": actions, "steps": measure,
            "routing": routing}


# W14: cross-platform isolation

def plan_w14(toolkit_root, enabled, environ, project_root=None):
    """The W14 report for the packs enabled in a project."""
    manifests, problems = packs.load_all(toolkit_root)
    report = packs.isolation_report(manifests, enabled, environ, project_root)
    report["problems"] = [p._asdict() for p in problems] + report["problems"]
    report["ok"] = not report["problems"]
    report["title"] = WORKFLOWS["W14"]
    report["enabled"] = sorted(enabled)
    report["routing"] = {"agents": ["android-security-reviewer"],
                         "skills": ["security-and-hardening"]}
    return report


# Rendering

def render(plan):
    lines = ["workflow %s %s" % (plan["workflow"], plan["title"]),
             "ok %s" % ("yes" if plan.get("ok") else "no")]
    if plan["workflow"] == "W08":
        lines.append("primary class %s" % plan["primaryClass"])
        lines += ["class %s line %d: %s" % (c["class"], c["evidence"]["line"],
                                            c["evidence"]["text"]) for c in plan["classes"]]
        lines += ["version %s" % f for f in plan["versionFindings"]]
        lines += ["step %d [%s] %s; run %s; proves %s" % (s["step"], s["class"], s["action"],
                                                          s["command"], s["proves"])
                  for s in plan["steps"]]
    elif plan["workflow"] == "W09":
        lines += ["problem %s" % p for p in plan["problems"]]
        lines += ["finding %s" % f for f in plan["findings"]]
        for stage in plan["stages"]:
            lines.append("stage %d %s; checkpoint: %s; rollback: %s"
                         % (stage["stage"], stage["title"], stage["checkpoint"],
                            stage["rollback"]))
    elif plan["workflow"] == "W10":
        lines.append("phase %s verdict %s" % (plan["phase"], plan["verdict"] or "none"))
        if plan.get("comparison"):
            lines += perfcompare.render(plan["comparison"])[1:]
        for action in plan.get("actions", []):
            lines.append("action %s (%s): %s" % (action["metric"], action["status"],
                                                 "; ".join(action["steps"])))
        lines += ["run %s" % s for s in plan["steps"]]
    elif plan["workflow"] == "W14":
        lines.append("enabled %s" % (", ".join(plan["enabled"]) or "none"))
        for row in plan["packs"]:
            lines.append("pack %s passes %d variable(s), withholds %s"
                         % (row["pack"], len(row["passed"]),
                            ", ".join(row["withheld"]) or "none"))
        lines += ["stray credential %s of %s (pack not enabled)" % (s["variable"], s["pack"])
                  for s in plan["strayCredentials"]]
        lines += ["problem %s: %s" % (p["where"], p["message"]) for p in plan["problems"]]
        lines.append(plan["note"])
    routing = plan.get("routing") or {}
    if routing:
        lines.append("route agents %s; skills %s" % (", ".join(routing.get("agents", [])),
                                                    ", ".join(routing.get("skills", []))))
    return lines
