#!/usr/bin/env python3
"""Tests for the W08, W09, W10 and W14 workflow planners
(scripts/specialist_workflows.py), their routing to agents and skills of the
core install and of the packs, and `aat workflow-plan`.

Usage:
    python -m unittest scripts.test_specialist_workflows

Standard library only. Build logs, versions and measurements are fixtures;
nothing is built or run.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import packs  # noqa: E402
import perfcompare as perf  # noqa: E402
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

    def test_enabled_packs_and_stray_credentials(self):
        environ = {"PATH": "x", "APP_STORE_CONNECT_ISSUER_ID": "zq7",
                   "BACKEND_DATABASE_PASSWORD": "zq8", "KMP_FLAG": "1"}
        report = flows.plan_w14(ROOT, ["pack-kmp", "pack-apple"], environ)
        rows = {r["pack"]: r for r in report["packs"]}
        self.assertEqual(rows["pack-kmp"]["passed"], ["KMP_FLAG", "PATH"])
        self.assertIn("APP_STORE_CONNECT_ISSUER_ID", rows["pack-kmp"]["withheld"])
        self.assertIn("APP_STORE_CONNECT_ISSUER_ID", rows["pack-apple"]["passed"])
        self.assertEqual(report["strayCredentials"],
                         [{"pack": "pack-backend", "variable": "BACKEND_DATABASE_PASSWORD"}])
        self.assertNotIn("zq7", json.dumps(report))
        self.assertNotIn("zq8", json.dumps(report))
        self.assertIn("pack-apple", " ".join(flows.render(report)))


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
        packs.enable(ROOT, self.dir, "pack-backend", packs.state_path(self.dir, state_dir))
        code, out, _ = self.run_aat("W14", "--root", self.dir, "--state-dir", state_dir)
        self.assertEqual(code, 0)
        self.assertIn("enabled pack-backend", out)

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


if __name__ == "__main__":
    unittest.main()
