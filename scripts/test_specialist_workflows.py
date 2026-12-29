#!/usr/bin/env python3
"""Tests for the W08, W09, W10 and W14 workflow planners
(scripts/specialist_workflows.py), their routing to agents and skills of the
core install and of the packs, `aat workflow-plan`, and the interactive
coordination contract of the `orchestrate` skill and `feature-planner`
(ORCH-05).

Usage:
    python -m unittest scripts.test_specialist_workflows

Standard library only. Build logs, versions and measurements are fixtures;
nothing is built or run.
"""

import contextlib
import io
import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import argparse  # noqa: E402

import aat  # noqa: E402
import boundaries  # noqa: E402
import fast_path  # noqa: E402
import orchestrator as orch  # noqa: E402
import packs  # noqa: E402
import perfcompare as perf  # noqa: E402
import registry  # noqa: E402
import runtime as rt  # noqa: E402
import security_audit  # noqa: E402
import specialist_workflows as flows  # noqa: E402

LOG = """\
> Task :app:compileDebugKotlin
e: file:///src/Main.kt:12:5 Unresolved reference: foo
FAILURE: Build failed with an exception.
Could not resolve all files for configuration ':app:debugRuntimeClasspath'.
   > Could not find com.example:lib:1.2.3.
java.lang.OutOfMemoryError: Java heap space
"""
ENV = {"os": "Linux", "python": "3.11.9", "device": "Pixel 8", "abi": "arm64-v8a",
       "buildVariant": "benchmark", "gitSha": "a" * 40, "timestamp": "t"}


def core_asset_names():
    return ({p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")},
            {p.name for p in (ROOT / ".claude" / "skills").iterdir() if p.is_dir()})


class W08Case(unittest.TestCase):
    def test_classes_in_log_order_and_steps_least_invasive_first(self):
        plan = flows.plan_w08(LOG)
        self.assertEqual([c["class"] for c in plan["classes"]],
                         ["compilation", "dependency-resolution", "daemon-memory"])
        self.assertEqual(plan["primaryClass"], "compilation")
        self.assertEqual(plan["classes"][1]["evidence"]["line"], 4)
        levels = [s["invasiveness"] for s in plan["steps"]]
        self.assertEqual(levels, sorted(levels))
        self.assertEqual([s["step"] for s in plan["steps"]], list(range(1, len(levels) + 1)))
        self.assertTrue(all(s["command"] and s["proves"] for s in plan["steps"]))

    def test_cache_deletion_is_the_last_resort(self):
        plan = flows.plan_w08("Could not read workspace metadata from /x\n")
        self.assertEqual(plan["primaryClass"], "cache-corruption")
        self.assertEqual(plan["steps"][0]["command"], "./gradlew --stop")
        self.assertIn("delete the named corrupt cache", plan["steps"][-1]["action"])
        self.assertEqual(plan["steps"][-1]["invasiveness"], 4)

    def test_each_failure_class_is_recognized(self):
        samples = {
            "ksp-kapt": "e: [ksp] Room cannot verify the data integrity",
            "agp-gradle-mismatch": "Minimum supported Gradle version is 8.9. Current is 8.6.",
            "jdk-mismatch": "Unsupported class file major version 65",
            "kotlin-metadata": "Module was compiled with an incompatible version of Kotlin.",
            "manifest-merger": "Manifest merger failed with multiple errors",
            "r8-missing-class": "ERROR: Missing classes detected while running R8.",
            "configuration-cache": "Configuration cache problems found in this build.",
            "version-conflict": "Duplicate class a.B found in modules x and y",
            "offline": "No cached version of a:b:1 available for offline mode.",
        }
        for expected, line in samples.items():
            with self.subTest(expected):
                self.assertEqual(flows.plan_w08(line + "\n")["primaryClass"], expected)

    def test_version_findings(self):
        plan = flows.plan_w08("", {"agp": "8.7.0", "gradle": "8.6", "jdk": "11"})
        self.assertEqual(plan["versionFindings"],
                         ["AGP 8.7.0 needs Gradle 8.9 or newer; the wrapper is 8.6",
                          "AGP 8.7.0 needs JDK 17 or newer; the build runs on JDK 11"])
        self.assertEqual(flows.check_versions({"agp": "8.7.2", "gradle": "8.9", "jdk": 17}), [])
        self.assertIn("not in the compatibility table",
                      flows.check_versions({"agp": "7.0.0", "gradle": "7.0"})[0])

    def test_unclassified_log(self):
        plan = flows.plan_w08("BUILD FAILED in 3s\n")
        self.assertEqual((plan["primaryClass"], len(plan["steps"])), ("unclassified", 1))
        with self.assertRaises(flows.WorkflowError):
            flows.plan_w08(None)

    def test_routing(self):
        self.assertEqual(flows.plan_w08(LOG)["routing"],
                         {"agents": ["android-build-resolver"],
                          "skills": ["gradle-troubleshooting", "gradle-build"]})


class W09Case(unittest.TestCase):
    def test_agp_major_jump_is_staged(self):
        plan = flows.plan_w09({"kind": "agp", "from": "7.4.2", "to": "9.0.0",
                               "modules": [":app", ":core:data"]})
        self.assertTrue(plan["ok"])
        self.assertEqual([s["title"] for s in plan["stages"][1:]],
                         ["agp 7.4.2 -> 8.0.0", "agp 8.0.0 -> 8.13.0", "agp 8.13.0 -> 9.0.0"])
        for stage in plan["stages"]:
            self.assertIn("checkpoint", stage)
            self.assertIn("rollback", stage)
            self.assertIn("./gradlew :core:data:testDebugUnitTest", stage["gates"])
        self.assertIn("AGP 9.0.0 needs Gradle 9.1.0 or newer", plan["findings"])

    def test_kotlin_and_library_steps_one_major_at_a_time(self):
        plan = flows.plan_w09({"kind": "kotlin", "from": "1.9.24", "to": "2.1.0"})
        self.assertEqual([s["title"] for s in plan["stages"][1:]], ["kotlin 1.9.24 -> 2.1.0"])
        plan = flows.plan_w09({"kind": "library", "from": "4.0.0", "to": "7.1.0"})
        self.assertEqual(len(plan["stages"]), 4)

    def test_target_sdk_lists_behavior_changes_per_level(self):
        plan = flows.plan_w09({"kind": "targetSdk", "from": "33", "to": "35"})
        self.assertEqual([s["title"] for s in plan["stages"][1:]],
                         ["targetSdk 33 -> 34", "targetSdk 34 -> 35"])
        self.assertIn("API 34: foreground service types required", plan["findings"])
        self.assertIn("API 35: edge-to-edge enforced", plan["findings"])
        self.assertIn("./gradlew lint", plan["stages"][1]["gates"])

    def test_room_chain_is_checked(self):
        good = {"kind": "room", "supportedVersions": [3, 4], "to": 5, "modules": [":core:db"],
                "migrations": [{"from": 3, "to": 4}, {"from": 4, "to": 5}]}
        plan = flows.plan_w09(good)
        self.assertTrue(plan["ok"])
        self.assertEqual(plan["routing"]["agents"], ["room-migration-planner", "data-impl"])
        self.assertTrue(any("MigrationTestHelper" in g for g in plan["stages"][1]["gates"]))
        gap = dict(good, migrations=[{"from": 3, "to": 4}])
        self.assertIn("version 3 cannot reach version 5", flows.plan_w09(gap)["problems"])
        destructive = dict(good, migrations=[{"from": 3, "to": 4},
                                             {"from": 4, "to": 5, "destructive": True}])
        self.assertFalse(flows.plan_w09(destructive)["ok"])
        unexported = dict(good, exportSchema=False)
        self.assertFalse(flows.plan_w09(unexported)["ok"])

    def test_refusals(self):
        for spec in ({"kind": "maven"}, {"kind": "agp", "from": "9.0.0", "to": "8.0.0"},
                     {"kind": "agp", "from": "x", "to": "y"}, {"kind": "room", "to": 2},
                     {"kind": "agp", "from": "1.0.0", "to": "2.0.0", "modules": []}, []):
            with self.subTest(spec=spec), self.assertRaises(flows.WorkflowError):
                flows.plan_w09(spec)


class W10Case(unittest.TestCase):
    def sets(self, after_samples, env=None):
        base = perf.record("baseline", [{"name": "timeToInitialDisplayMs",
                                         "samples": [400, 402, 398]}], ENV)
        after = perf.record("after", [{"name": "timeToInitialDisplayMs",
                                       "samples": after_samples}],
                            env or dict(ENV, gitSha="b" * 40))
        return base, after

    def test_measure_phase_without_a_candidate(self):
        base, _ = self.sets([1, 1, 1])
        plan = flows.plan_w10({"baseline": base})
        self.assertEqual((plan["phase"], plan["verdict"]), ("measure", None))
        self.assertTrue(any("aat perf-compare" in s for s in plan["steps"]))

    def test_regression_gets_a_remediation(self):
        base, after = self.sets([480, 482, 478])
        plan = flows.plan_w10({"baseline": base, "candidate": after})
        self.assertEqual((plan["verdict"], plan["ok"]), ("fail", False))
        self.assertEqual(plan["actions"][0]["metric"], "timeToInitialDisplayMs")
        self.assertIn("Baseline Profile", plan["actions"][0]["steps"][0])
        self.assertEqual(plan["routing"]["agents"], ["mobile-performance-reviewer"])

    def test_improvement_passes_and_mismatch_is_an_action(self):
        base, after = self.sets([300, 301, 299])
        self.assertEqual(flows.plan_w10({"baseline": base, "candidate": after})["verdict"],
                         "pass")
        base, after = self.sets([300, 301, 299], dict(ENV, device="Pixel 6"))
        plan = flows.plan_w10({"baseline": base, "candidate": after})
        self.assertEqual(plan["verdict"], "warn")
        self.assertEqual(plan["actions"][-1]["status"], "mismatch")

    def test_refusals(self):
        with self.assertRaises(flows.WorkflowError):
            flows.plan_w10({})
        with self.assertRaises(flows.WorkflowError):
            flows.plan_w10({"baseline": {"kind": "x"}})


class W14Case(unittest.TestCase):
    def test_no_pack_enabled(self):
        report = flows.plan_w14(ROOT, [], {"PATH": "x"})
        self.assertTrue(report["ok"])
        self.assertEqual(report["packs"], [])

    def test_enabled_pack_withholds_core_credentials(self):
        environ = {"PATH": "x", "ANDROID_KEY_PASSWORD": "zq7", "AAT_DEVICES_FLAG": "1",
                   "UNRELATED": "zq8"}
        report = flows.plan_w14(ROOT, ["pack-specialist-devices"], environ)
        self.assertTrue(report["ok"])
        rows = {r["pack"]: r for r in report["packs"]}
        self.assertEqual(rows["pack-specialist-devices"]["passed"], ["AAT_DEVICES_FLAG", "PATH"])
        self.assertEqual(rows["pack-specialist-devices"]["withheld"], ["ANDROID_KEY_PASSWORD"])
        self.assertEqual(report["strayCredentials"], [])
        self.assertNotIn("zq7", json.dumps(report))
        self.assertNotIn("zq8", json.dumps(report))
        self.assertIn("pack-specialist-devices", " ".join(flows.render(report)))


class RoutingCase(unittest.TestCase):
    """Every agent and skill a plan routes to exists in the core install."""

    def test_routes_name_installed_core_assets(self):
        agents, skills = core_asset_names()
        plans = [flows.plan_w08(LOG),
                 flows.plan_w10({"baseline": perf.record(
                     "b", [{"name": "a", "samples": [1, 1, 1]}], ENV)}),
                 flows.plan_w14(ROOT, [], {})]
        plans += [flows.plan_w09(spec) for spec in (
            {"kind": kind, "from": "1.0.0", "to": "2.0.0"}
            for kind in ("agp", "gradle", "kotlin", "compose", "hilt", "library"))]
        plans.append(flows.plan_w09({"kind": "targetSdk", "from": "34", "to": "35"}))
        plans.append(flows.plan_w09({"kind": "room", "supportedVersions": [1], "to": 2,
                                     "migrations": [{"from": 1, "to": 2}]}))
        for plan in plans:
            with self.subTest(plan["workflow"]):
                self.assertLessEqual(set(plan["routing"]["agents"]), agents)
                self.assertLessEqual(set(plan["routing"]["skills"]), skills)

    def test_pack_workflows_are_known(self):
        manifests, _ = packs.load_all(ROOT)
        known = set(flows.WORKFLOWS) | {"W08", "W09", "W10", "W14"}
        for pack_id, manifest in manifests.items():
            with self.subTest(pack_id):
                self.assertLessEqual(set(manifest["workflows"]), known)
                self.assertIn("W14", manifest["workflows"])


class CommandLineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(["workflow-plan"] + [str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def write(self, name, text):
        path = self.dir / name
        path.write_text(text, encoding="utf-8")
        return path

    def test_w08(self):
        log = self.write("build.log", LOG)
        code, out, _ = self.run_aat("W08", "--root", self.dir, "--log", log, "--format", "json")
        body = json.loads(out)
        self.assertEqual((code, body["tool"], body["plan"]["workflow"]),
                         (0, "aat workflow-plan", "W08"))

    def test_w09_problem_exits_1(self):
        spec = self.write("m.json", json.dumps({
            "kind": "room", "supportedVersions": [1], "to": 3,
            "migrations": [{"from": 1, "to": 2}]}))
        code, out, _ = self.run_aat("W09", "--root", self.dir, "--input", spec)
        self.assertEqual(code, 1)
        self.assertIn("problem version 1 cannot reach version 3", out)

    def test_w10(self):
        base = perf.record("b", [{"name": "a", "samples": [1, 1, 1]}], ENV)
        spec = self.write("p.json", json.dumps({"baseline": base, "candidate": base}))
        code, out, _ = self.run_aat("W10", "--root", self.dir, "--input", spec)
        self.assertEqual(code, 0)
        self.assertIn("phase compare verdict pass", out)

    def test_w14_reads_the_enabled_packs_of_the_project(self):
        state_dir = self.dir / "state"
        packs.enable(ROOT, self.dir, "pack-specialist-devices", packs.state_path(self.dir, state_dir))
        code, out, _ = self.run_aat("W14", "--root", self.dir, "--state-dir", state_dir)
        self.assertEqual(code, 0)
        self.assertIn("enabled pack-specialist-devices", out)

    def test_usage_errors(self):
        for args, text in ((("W08",), "needs --log"), (("W09",), "needs --input"),
                           (("W10",), "needs --input")):
            with self.subTest(args=args):
                code, out, err = self.run_aat(*args, "--root", self.dir)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(text, err)
        with self.assertRaises(SystemExit) as caught, \
                contextlib.redirect_stderr(io.StringIO()):
            aat.main(["workflow-plan", "W11", "--root", str(self.dir)])
        self.assertEqual(caught.exception.code, 2)


class BoundaryCase(unittest.TestCase):
    def test_specialist_workflows_is_an_android_module(self):
        self.assertEqual(boundaries.classify("specialist_workflows"), "android")
        source = (SCRIPTS / "specialist_workflows.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("specialist_workflows", source), [])


# Interactive coordination (ORCH-05)

ORCHESTRATE_SKILL = ROOT / ".claude" / "skills" / "orchestrate" / "SKILL.md"
FEATURE_PLANNER = ROOT / ".claude" / "agents" / "feature-planner.md"
NAMESPACED_INVOCATION = "/agent-toolkit-for-android:orchestrate"
LOCAL_INVOCATION = "/orchestrate"
# The example request of the ORCH-05 plan, and a simple read-only request.
COMPLEX_REQUEST = ("Add an offline-first task management feature with Room persistence, "
                   "Compose UI, synchronization and automated tests.")
SIMPLE_REQUEST = "Check the accessibility of the settings screen in SettingsScreen.kt"
# The plugin commands and aat subcommands before ORCH-05; it adds none.
PLUGIN_COMMANDS = {"agents", "doctor", "find", "help", "inspect", "skills", "start", "ui",
                   "ui-test", "vibe", "visual-diff"}
AAT_SUBCOMMANDS = {
    "agents", "baseline-compare", "bindings", "boundaries", "build", "cancel", "check",
    "detect", "device-matrix", "discovery-benchmark", "doctor", "eval-scorecard", "evaluate",
    "export-run", "fast-path", "feature", "find", "fix", "gate", "help", "init", "inspect",
    "inventory", "onboarding-benchmark", "orchestrate", "orchestrate-approve",
    "orchestrate-cancel", "orchestrate-pause", "orchestrate-resume", "orchestrate-status",
    "packs", "pattern", "pause", "perf-compare", "perf-record", "refine", "release-readiness",
    "reliability-drills", "resume", "review", "run", "schedule", "security-audit", "show",
    "skills", "start", "status", "studio-config", "ui", "ui-test", "validate", "verify",
    "vibe", "visual-diff", "work", "workflow-plan"}
# The coordination steps of the skill, in the order the session follows them.
COORDINATION_STEPS = ("**Inspect.**", "**Clarify.**", "**Decompose.**",
                      "**Select specialists.**", "**Consult, advisory only.**",
                      "**Prepare the plan.**", "**Hand off durable work.**", "**Report.**")
TEST_TASK = ":app:testDebugUnitTest"


def planner_task(task_id, paths, criterion, specialist, skills, deps=(), **extra):
    """One task in the shape the feature-planner output contract describes."""
    out = {"id": task_id, "title": "Task %s" % task_id, "goal": "Deliver %s" % criterion,
           "allowedPaths": list(paths), "dependencies": list(deps),
           "checks": [{"criterionId": criterion, "task": TEST_TASK}],
           "specialist": specialist, "skills": list(skills)}
    out.update(extra)
    return out


def planner_plan():
    """The plan the session prepares from the planner's tasks for COMPLEX_REQUEST."""
    return {"version": 1, "workflow": "feature", "title": "Offline task list", "tasks": [
        planner_task("T1", ["app/src/main/java/tasks/data/"], "AC-1", "data-impl",
                     ["room", "offline-first"]),
        planner_task("T2", ["app/src/main/java/tasks/sync/"], "AC-2", "data-impl",
                     ["android-background-work", "offline-first"], deps=["T1"]),
        planner_task("T3", ["app/src/main/java/tasks/ui/"], "AC-3", "ui-impl",
                     ["jetpack-compose", "material3"], deps=["T1"]),
        planner_task("T4", ["app/src/test/java/tasks/"], "AC-4", "unit-test-writer",
                     ["testing", "coroutines-patterns"], deps=["T2", "T3"])]}


def agent_files():
    """Every canonical agent file: the core install and the optional packs."""
    return (sorted((ROOT / ".claude" / "agents").glob("*.md"))
            + sorted(ROOT.glob("packs/*/agents/*.md")))


def subcommands():
    for action in aat.build_parser()._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


class InteractiveEntryPointCase(unittest.TestCase):
    """One interactive entry point, in both install forms, with nothing new added."""

    def setUp(self):
        self.skill = ORCHESTRATE_SKILL.read_text(encoding="utf-8")
        self.manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json")
                                   .read_text(encoding="utf-8"))

    def test_the_installed_plugin_invocation_is_the_namespaced_skill(self):
        meta = security_audit.frontmatter(self.skill)
        self.assertEqual(meta["name"], "orchestrate")
        self.assertEqual(ORCHESTRATE_SKILL.parent.parent.resolve(),
                         (ROOT / self.manifest["skills"]).resolve())
        self.assertEqual("/%s:%s" % (self.manifest["name"], meta["name"]),
                         NAMESPACED_INVOCATION)
        self.assertEqual(registry.PLUGIN_NAME, self.manifest["name"])
        market = json.loads((ROOT / ".claude-plugin" / "marketplace.json")
                            .read_text(encoding="utf-8"))
        self.assertEqual([(p["name"], p["source"]) for p in market["plugins"]],
                         [(self.manifest["name"], "./")])
        self.assertIn("`%s <request>`" % NAMESPACED_INVOCATION, self.skill)
        self.assertIn("`%s <request>`" % LOCAL_INVOCATION, self.skill)
        self.assertIn("Both are this one skill", self.skill)

    def test_no_agent_plugin_command_or_cli_command_is_added(self):
        self.assertFalse((ROOT / "commands" / "orchestrate.md").exists())
        self.assertEqual({p.stem for p in (ROOT / "commands").glob("*.md")}, PLUGIN_COMMANDS)
        self.assertEqual(subcommands(), AAT_SUBCOMMANDS)
        core = {"./.claude/agents/%s" % p.name for p in (ROOT / ".claude" / "agents").glob("*.md")}
        self.assertEqual(set(self.manifest["agents"]), core)
        self.assertEqual(len(agent_files()), 17)
        self.assertEqual(len([p for p in (ROOT / ".claude" / "skills").iterdir() if p.is_dir()])
                         + len(list(ROOT.glob("packs/*/skills/*/SKILL.md"))), 47)

    def test_the_skill_widens_no_permission(self):
        meta = security_audit.frontmatter(self.skill)
        self.assertEqual(meta["allowed-tools"], "Read Glob Grep")
        self.assertIn("Bash is not pre-approved by this skill", self.skill)
        self.assertIn("through the normal permission prompt", self.skill)
        for word in ("bypassPermissions", "dangerously", "--permission-mode", "dontAsk"):
            self.assertNotIn(word, self.skill)


class InteractiveCoordinationCase(unittest.TestCase):
    """The coordination contract of the skill and the feature-planner agent."""

    def setUp(self):
        self.skill = ORCHESTRATE_SKILL.read_text(encoding="utf-8")
        self.planner = FEATURE_PLANNER.read_text(encoding="utf-8")

    def test_the_steps_run_in_order_and_decomposition_is_the_feature_planner(self):
        positions = [self.skill.index(step) for step in COORDINATION_STEPS]
        self.assertEqual(positions, sorted(positions))
        decompose = self.skill[positions[2]:positions[3]]
        self.assertIn("`feature-planner`", decompose)
        self.assertIn("`agent-toolkit-for-android:feature-planner`", decompose)
        self.assertIn("acceptance criteria", decompose)

    def test_the_feature_planner_supplies_tasks_criteria_and_specialists(self):
        meta = security_audit.frontmatter(self.planner)
        self.assertEqual(meta["tools"], "Read, Glob, Grep")
        self.assertIn("planning-and-task-breakdown", meta["skills"])
        for text in ("`AC-1`", "`allowedPaths`", "`specialist`", "`skills`",
                     '`requiredReviews: ["security-reviewer"]`',
                     "Never\n   answer a business question yourself",
                     "Blocking business questions are listed, not answered."):
            self.assertIn(text, self.planner)

    def test_a_planner_shaped_plan_loads_and_binds_to_canonical_specialists(self):
        plan, problems = orch.load_plan(planner_plan())
        self.assertEqual(problems, [])
        binder = registry.CapabilityBinder.from_root(ROOT)
        kinds = rt.ROLES["implementer"]["outputKinds"]
        for task in plan["tasks"]:
            with self.subTest(task["id"]):
                self.assertEqual(binder.check(task["specialist"], task["skills"], kinds), [])

    def test_specialists_are_selected_from_the_registry_not_from_the_user(self):
        found = registry.Registry.from_root(ROOT)
        wired = {record["agent"] for record in json.loads(
            (ROOT / registry.WIRING_PATH).read_text(encoding="utf-8"))["agents"]}
        for problem in ("Room persistence", "Compose UI screen", "unit tests"):
            with self.subTest(problem):
                results = found.search(problem, kind="agent")["results"]
                self.assertTrue(results)
                self.assertIn(results[0]["canonical_name"], wired)
                self.assertTrue(results[0]["invocation"].startswith(
                    "Ask for the agent-toolkit-for-android:"), results[0]["invocation"])
        select = self.skill[self.skill.index(COORDINATION_STEPS[3]):
                            self.skill.index(COORDINATION_STEPS[4])]
        self.assertIn("Tell the user who was selected", select)
        self.assertIn('`"requiredReviews": ["security-reviewer"]`', select)
        self.assertIn("does not need to name a specialist", self.skill)

    def test_native_specialists_are_read_only_and_cannot_delegate(self):
        for path in agent_files():
            with self.subTest(path.name):
                meta = security_audit.frontmatter(path.read_text(encoding="utf-8"))
                tools = {t.strip() for t in meta["tools"].split(",")}
                self.assertLessEqual(tools, {"Read", "Glob", "Grep"})
                self.assertFalse({"Agent", "Task"} & tools)
                self.assertNotIn("disallowedTools", meta)
                self.assertNotIn("permissionMode", meta)
        consult = self.skill[self.skill.index(COORDINATION_STEPS[4]):
                             self.skill.index(COORDINATION_STEPS[5])]
        self.assertIn("One layer only", consult)
        self.assertIn("never asked to delegate", consult)
        self.assertIn("no write paths", consult)
        self.assertLessEqual({"Agent", "Task"}, set(rt.DENIED_TOOLS))

    def test_a_simple_read_only_request_takes_one_route_without_a_run(self):
        found = registry.Registry.from_root(ROOT)
        candidates = found.search(SIMPLE_REQUEST, limit=aat.FAST_PATH_CANDIDATES)["results"]
        result = fast_path.evaluate(SIMPLE_REQUEST, candidates, fast_path.DEFAULT_MAX_FILES,
                                    plugin=found.plugin)
        self.assertTrue(result["eligible"], result)
        self.assertEqual((result["route"]["canonical_name"], result["route"]["invocation"]),
                         ("android-accessibility",
                          "/agent-toolkit-for-android:android-accessibility"))
        triage = self.skill[self.skill.index("## Triage"):
                            self.skill.index("## Interactive coordination")]
        self.assertIn("Do not consult `feature-planner`, do not write a plan", triage)
        self.assertIn("even when the fast path reports it eligible", triage)

    def test_durable_work_goes_to_the_existing_control_plane(self):
        hand_off = self.skill[self.skill.index(COORDINATION_STEPS[6]):
                              self.skill.index(COORDINATION_STEPS[7])]
        self.assertIn("scripts/aat.py orchestrate --root . --plan <plan.json> "
                      "--plan-sha256 <agreed-digest> --require-approval", hand_off)
        self.assertIn("only after the user agrees", hand_off)
        self.assertIn("Do not schedule, retry or verify tasks\n   in the conversation",
                      hand_off)

    def test_the_handoff_preserves_the_agreed_plan(self):
        """B140-01: the accepted decisions travel in the plan that is run."""
        prepare = self.skill[self.skill.index(COORDINATION_STEPS[5]):
                             self.skill.index(COORDINATION_STEPS[6])]
        for text in ("`agreement`", "`questions`", "`acceptanceCriteria`",
                     "`capabilities`", "`requiredReviews`", "SHA-256"):
            self.assertIn(text, prepare)
        hand_off = self.skill[self.skill.index(COORDINATION_STEPS[6]):
                              self.skill.index(COORDINATION_STEPS[7])]
        self.assertIn("Do not hand a plan\n   agreed here to Vibe Mode", hand_off)
        self.assertNotIn("vibe start --mode existing", hand_off)

    def test_business_questions_stay_with_the_user(self):
        clarify = self.skill[self.skill.index(COORDINATION_STEPS[1]):
                             self.skill.index(COORDINATION_STEPS[2])]
        self.assertIn("scripts/aat.py vibe preview", clarify)
        self.assertIn("Never answer a business question yourself", clarify)
        self.assertIn("Stop and ask while a business question", self.skill)

    def test_advisory_work_is_never_reported_as_a_run(self):
        report = self.skill[self.skill.index("## Report"):]
        for text in ("`advisory`", "No AAT run was started.", "`interactive edit`",
                     "`durable run`", "Never report a native consultation as a durable run"):
            self.assertIn(text, report)
        self.assertIn("It is not an AAT run and\nis never reported as one.", self.skill)



# Specialist orchestration validation campaign (ORCH-06): static integration
# of every canonical asset and registry routing.

PACK = "pack-specialist-devices"
# The invocation path of each workflow route: the skill the main session
# loads and the aat subcommands the path runs, if any.
WORKFLOW_PATHS = {"project-inspection": ("android-inspect-project", {"inspect"}),
                  "main-session-checkpoint": ("mobile-memory", set()),
                  "main-session-orchestration": ("orchestrate", {"orchestrate", "vibe"})}


def skill_files():
    """Every canonical skill file: the core install and the optional packs."""
    return (sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md"))
            + sorted(ROOT.glob("packs/*/skills/*/SKILL.md")))


class StaticIntegrationCampaignCase(unittest.TestCase):
    """47 of 47 skills have a validated consumption path and 17 of 17 agents
    a validated handoff contract (DEC-01, DEC-02, DEC-04, DEC-06)."""

    def setUp(self):
        self.binder = registry.CapabilityBinder.from_root(ROOT, (PACK,))
        self.wiring = self.binder.wiring

    def test_the_campaign_covers_47_skills_and_17_agents(self):
        self.assertEqual({p.parent.name for p in skill_files()}, set(self.wiring.skills))
        self.assertEqual({p.stem for p in agent_files()}, set(self.wiring.agents))
        self.assertEqual((len(self.wiring.skills), len(self.wiring.agents)), (47, 17))

    def test_every_skill_route_binds_or_names_a_supported_invocation_path(self):
        commands = subcommands()
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json")
                              .read_text(encoding="utf-8"))
        validated = set()
        for skill in self.wiring.skills:
            for route in self.wiring.routes(skill):
                with self.subTest(skill=skill, route=route):
                    if "workflow" in route:
                        owner, needed = WORKFLOW_PATHS[route["workflow"]]
                        self.assertEqual(owner, skill)
                        self.assertTrue(needed <= commands, needed - commands)
                        # The main session loads it from the plugin's skills
                        # directory, so it must be a core skill.
                        self.assertTrue((ROOT / manifest["skills"] / skill / "SKILL.md")
                                        .is_file())
                    else:
                        bound = self.binder.bind(route["agent"], [skill])
                        self.assertEqual(bound["blockers"], [])
                        size = bound["specialist"]["bytes"] + bound["skills"][0]["bytes"]
                        self.assertLessEqual(size, registry.GUIDANCE_BUDGET_BYTES)
                        if route["mode"] == "preloaded":
                            self.assertIn(skill, self.wiring.preloads(route["agent"]))
                    if route == self.wiring.primary(skill):
                        validated.add(skill)
        self.assertEqual(len(validated), 47)

    def test_every_agent_handoff_contract_is_projected_and_resolves(self):
        files = {p.stem: p for p in agent_files()}
        wiring = json.loads((ROOT / registry.WIRING_PATH).read_text(encoding="utf-8"))
        exceptions = {(e["agent"], e["rule"]) for e in wiring["exceptions"]}
        for agent in self.wiring.agents:
            with self.subTest(agent=agent):
                text = files[agent].read_text(encoding="utf-8")
                meta = security_audit.frontmatter(text)
                parsed = registry.parse_handoffs(registry._body(text))
                self.assertEqual(parsed.problems, [])
                record = {"agent": agent, "acceptedInputs": self.wiring.accepted_inputs(agent),
                          "outputKind": self.wiring.output_kind(agent),
                          "recommendedDownstream": self.wiring.downstream(agent)}
                self.assertEqual(registry.check_handoffs(agent, parsed.declarations, record,
                                                         set(self.wiring.agents)), [])
                self.assertEqual(parsed.declarations["Authority"], ["read-only"])
                # Each downstream recommendation names a specialist the
                # coordinator can resolve; none is an executable call.
                for name in self.wiring.downstream(agent):
                    self.assertEqual(self.binder.check(name), [])
                # Every preload of the agent binds. Its preloaded skill content
                # stays within the DEC-03 preload limit unless an approved
                # exception lifts it, and each dispatch selection, the
                # specialist and at most MAX_SELECTED_SKILLS of its preloads,
                # fits the guidance budget. Its tools stay read-only, so it
                # cannot delegate.
                preloads = self.wiring.preloads(agent)
                bound = self.binder.bind(agent, preloads)
                self.assertEqual(bound["blockers"], [])
                self.assertEqual([s["name"] for s in bound["skills"]], list(preloads))
                sizes = [s["bytes"] for s in bound["skills"]]
                if (agent, "AAT-STRUCT-132") not in exceptions:
                    self.assertLessEqual(sum(sizes), registry.PRELOAD_ERROR_BYTES)
                for count in range(min(len(sizes), registry.MAX_SELECTED_SKILLS) + 1):
                    for chosen in itertools.combinations(sizes, count):
                        self.assertLessEqual(bound["specialist"]["bytes"] + sum(chosen),
                                             registry.GUIDANCE_BUDGET_BYTES)
                self.assertEqual(meta.get("tools"), "Read, Glob, Grep")

    def test_every_output_kind_has_an_execution_role_or_an_advisory_path(self):
        produced = {kind for role in rt.ROLES.values() for kind in role["outputKinds"]}
        for agent in self.wiring.agents:
            with self.subTest(agent=agent):
                self.assertIn(self.wiring.output_kind(agent), produced)


class RegistryRoutingCampaignCase(unittest.TestCase):
    """Valid, ambiguous, unavailable and explicit selections (ORCH-04 routing)."""

    def setUp(self):
        self.core = registry.CapabilityBinder.from_root(ROOT)
        self.with_pack = registry.CapabilityBinder.from_root(ROOT, (PACK,))

    def suggestions(self, query):
        found = self.core.registry.search(query)["results"]
        return [{"kind": r["kind"], "name": r["canonical_name"]} for r in found]

    def test_a_valid_query_selects_the_routed_specialist_and_skills(self):
        rows = self.suggestions("room migration")
        selected = self.core.select(rows, "android-developer",
                                    rt.ROLES["implementer"]["outputKinds"])
        self.assertEqual(selected["specialist"], "data-impl")
        self.assertEqual(selected["skills"], ["room", "offline-first"])
        bound = self.core.bind("data-impl", selected["skills"])
        self.assertEqual(bound["blockers"], [])
        # The migration planner ranks first but returns a migration plan,
        # which an implementer does not produce, so it is rejected with a reason.
        rejected = {r["name"]: r["reason"] for r in selected["rejected"]}
        self.assertIn("does not produce", rejected["room-migration-planner"])

    def test_an_ambiguous_query_selects_one_specialist_and_discloses_the_rest(self):
        rows = self.suggestions("review")
        agents = [r["name"] for r in rows if r["kind"] == "agent"]
        self.assertGreaterEqual(len(agents), 4)
        selected = self.core.select(rows, "android-reviewer",
                                    rt.ROLES["reviewer"]["outputKinds"])
        self.assertEqual(selected["specialist"], "android-reviewer")
        rejected = {r["name"]: r["reason"] for r in selected["rejected"] if r["kind"] == "agent"}
        self.assertEqual(set(rejected), set(agents) - {"android-reviewer"})
        self.assertIn("does not produce", rejected["android-security-reviewer"])
        self.assertIn("another specialist was selected",
                      rejected["mobile-performance-reviewer"])
        self.assertIn("not enabled", rejected["device-form-factor-reviewer"])
        # The same query for the security reviewer role resolves differently.
        security = self.core.select(rows, "android-security-reviewer",
                                    rt.ROLES["security-reviewer"]["outputKinds"])
        self.assertEqual(security["specialist"], "android-security-reviewer")

    def test_an_unavailable_pack_specialist_is_blocked_until_the_pack_is_enabled(self):
        for name, kind in (("device-form-factor-reviewer", "agent"), ("wear-compose-m3", "skill")):
            with self.subTest(name):
                if kind == "agent":
                    blocked, allowed = self.core.check(name), self.with_pack.check(name)
                else:
                    blocked = self.core.check("android-developer", [name])
                    allowed = self.with_pack.check("device-form-factor-reviewer", [name])
                self.assertEqual([b["code"] for b in blocked], ["disabled"])
                self.assertEqual(allowed, [])
        rows = self.suggestions("wear os tile")
        selected = self.core.select(rows, "android-reviewer",
                                    rt.ROLES["reviewer"]["outputKinds"])
        self.assertIsNone(selected["specialist"])
        self.assertIn("wear-compose-m3", {r["name"] for r in selected["rejected"]})
        enabled = self.with_pack.select(rows, "android-reviewer",
                                        rt.ROLES["reviewer"]["outputKinds"])
        self.assertEqual(enabled["specialist"], "device-form-factor-reviewer")
        self.assertIn("wear-compose-m3", enabled["skills"])

    def test_an_explicit_selection_wins_over_suggestions_and_is_validated(self):
        plan, problems = orch.load_plan({"version": 1, "workflow": "feature", "tasks": [
            planner_task("T1", ["app/src/main/"], "AC-1", "ui-impl", ["material3"],
                         suggestedCapabilities=[{"kind": "agent", "name": "data-impl"},
                                                {"kind": "skill", "name": "room"}])]})
        self.assertEqual(problems, [])
        declared = plan["tasks"][0]
        self.assertEqual(self.core.check(declared["specialist"], declared["skills"],
                                         rt.ROLES["implementer"]["outputKinds"]), [])
        # An explicit skill that is not routed to the explicit specialist is a
        # blocker, never silently swapped for a suggestion.
        blocked = self.core.check("ui-impl", ["room"])
        self.assertEqual([(b["name"], b["code"]) for b in blocked], [("room", "unresolved")])
        # Aliases are refused: the canonical name is required.
        alias = self.core.check("and-code-fixer")
        self.assertEqual([b["code"] for b in alias], ["unresolved"])


if __name__ == "__main__":
    unittest.main()
