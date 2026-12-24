"""Tests of the onboarding benchmark and `aat onboarding-benchmark`.

Run from the repository root:
    python -m unittest scripts.test_onboarding_benchmark

The benchmark runs for real against this repository in a temporary
directory. Budget breaches are simulated with a lower budget or a clock that
jumps; nothing is fetched and no build is run.
"""

import contextlib
import io
import itertools
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import boundaries  # noqa: E402
import onboarding_benchmark as ob  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.parent = Path(self._tmp.name)

    def leftovers(self):
        return sorted(p.name for p in self.parent.iterdir())


class TimingStructureTests(Base):
    @classmethod
    def setUpClass(cls):
        cls.report = ob.run_benchmark(ROOT)

    def test_report_records_both_timings_and_a_verdict(self):
        report = self.report
        for key in ("install_seconds", "first_result_seconds"):
            self.assertIsInstance(report[key], float, key)
            self.assertGreaterEqual(report[key], 0.0, key)
        self.assertGreaterEqual(report["first_result_seconds"], report["install_seconds"])
        self.assertEqual(report["verdict"], "pass", report["steps"])
        self.assertTrue(report["ok"])
        self.assertTrue(report["offline"])
        self.assertTrue(report["cleanedUp"])

    def test_every_step_runs_in_order_with_its_own_timing(self):
        steps = self.report["steps"]
        self.assertEqual([s["id"] for s in steps], list(ob.STEPS))
        for step in steps:
            self.assertTrue(step["ok"], step)
            self.assertGreaterEqual(step["seconds"], 0.0)
        self.assertEqual(steps[0]["seconds"], self.report["install_seconds"])
        total = sum(s["seconds"] for s in steps)
        self.assertLessEqual(total, self.report["first_result_seconds"] + 0.01)

    def test_thresholds_carry_the_documented_budgets(self):
        limits = self.report["thresholds"]
        self.assertEqual(limits["install"]["budgetSeconds"], 120.0)
        self.assertEqual(limits["firstResult"]["budgetSeconds"], 300.0)
        self.assertTrue(limits["install"]["withinBudget"])
        self.assertTrue(limits["firstResult"]["withinBudget"])

    def test_the_sample_project_is_an_android_gradle_skeleton(self):
        self.assertIn("settings.gradle.kts", ob.SAMPLE_PROJECT)
        self.assertIn("app/src/main/AndroidManifest.xml", ob.SAMPLE_PROJECT)
        inspect = dict((s["id"], s) for s in self.report["steps"])["inspect"]
        self.assertIn("gradle root detected", inspect["detail"])


class ThresholdTests(Base):
    def test_within_both_budgets_passes(self):
        result = ob.evaluate_thresholds(1.0, 2.0)
        self.assertTrue(result["ok"])
        self.assertTrue(result["install"]["withinBudget"])
        self.assertTrue(result["firstResult"]["withinBudget"])

    def test_each_budget_breach_fails(self):
        install = ob.evaluate_thresholds(120.0, 130.0)
        self.assertFalse(install["ok"])
        self.assertFalse(install["install"]["withinBudget"])
        self.assertTrue(install["firstResult"]["withinBudget"])
        first = ob.evaluate_thresholds(10.0, 300.5)
        self.assertFalse(first["ok"])
        self.assertTrue(first["install"]["withinBudget"])
        self.assertFalse(first["firstResult"]["withinBudget"])

    def test_a_missing_timing_is_never_within_budget(self):
        result = ob.evaluate_thresholds(None, None)
        self.assertFalse(result["ok"])

    def test_simulated_slow_clock_breaches_both_budgets(self):
        ticks = itertools.count(0.0, 200.0)
        report = ob.run_benchmark(ROOT, temp_parent=self.parent, clock=lambda: next(ticks))
        self.assertEqual(report["verdict"], "fail")
        self.assertFalse(report["ok"])
        self.assertTrue(report["stepsOk"], report["steps"])
        self.assertEqual(report["install_seconds"], 200.0)
        self.assertGreater(report["first_result_seconds"], 300.0)
        self.assertFalse(report["thresholds"]["install"]["withinBudget"])
        self.assertFalse(report["thresholds"]["firstResult"]["withinBudget"])
        text = "\n".join(ob.render_text(report))
        self.assertIn("onboarding benchmark failed", text)
        self.assertIn("budget exceeded or not measured: install", text)
        self.assertIn("budget exceeded or not measured: first result", text)

    def test_lower_first_result_budget_fails_a_real_run(self):
        report = ob.run_benchmark(ROOT, first_result_budget=0.0, temp_parent=self.parent)
        self.assertTrue(report["stepsOk"])
        self.assertTrue(report["thresholds"]["install"]["withinBudget"])
        self.assertFalse(report["thresholds"]["firstResult"]["withinBudget"])
        self.assertEqual(report["verdict"], "fail")


class StepFailureTests(Base):
    def test_a_failing_command_stops_the_run_and_fails(self):
        with mock.patch.object(ob, "_run_aat", return_value=(1, None)):
            report = ob.run_benchmark(ROOT, temp_parent=self.parent)
        self.assertEqual(report["verdict"], "fail")
        self.assertFalse(report["stepsOk"])
        self.assertIsNone(report["first_result_seconds"])
        self.assertEqual([s["id"] for s in report["steps"]], ["install", "doctor"])
        text = "\n".join(ob.render_text(report))
        for name in ("validate", "inspect", "start"):
            self.assertIn("NOT RUN %s" % name, text)
        self.assertEqual(self.leftovers(), [])

    def test_doctor_reporting_a_missing_prerequisite_is_still_a_result(self):
        body = {"checks": [{"id": "claude", "required": True, "status": "MISSING"}]}
        ok, detail = ob._judge("doctor", 3, body)
        self.assertTrue(ok)
        self.assertIn("claude", detail)
        self.assertFalse(ob._judge("doctor", 2, body)[0])
        self.assertFalse(ob._judge("validate", None, None)[0])

    def test_start_without_a_gradle_project_fails(self):
        body = {"ok": True, "project": {"gradleProject": False}, "nextSteps": [{}]}
        self.assertFalse(ob._judge("start", 0, body)[0])


class CleanupTests(Base):
    def test_the_temporary_directory_is_removed_after_a_pass(self):
        report = ob.run_benchmark(ROOT, temp_parent=self.parent)
        self.assertTrue(report["ok"], report["steps"])
        self.assertTrue(report["cleanedUp"])
        self.assertEqual(self.leftovers(), [])

    def test_the_temporary_directory_is_removed_after_a_failed_install(self):
        report = ob.run_benchmark(self.parent / "no such toolkit", temp_parent=self.parent)
        self.assertEqual(report["verdict"], "fail")
        self.assertFalse(report["steps"][0]["ok"])
        self.assertEqual(self.leftovers(), [])

    def test_the_temporary_directory_is_removed_when_a_step_raises(self):
        with mock.patch.object(ob, "_run_aat", side_effect=RuntimeError("boom")):
            with self.assertRaises(RuntimeError):
                ob.run_benchmark(ROOT, temp_parent=self.parent)
        self.assertEqual(self.leftovers(), [])

    def test_the_toolkit_source_is_not_changed(self):
        before = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / ".claude").rglob("*"))
        ob.run_benchmark(ROOT, temp_parent=self.parent)
        after = sorted(p.relative_to(ROOT).as_posix() for p in (ROOT / ".claude").rglob("*"))
        self.assertEqual(before, after)
        self.assertFalse((ROOT / "sample project").exists())


class CliTests(Base):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_text_output(self):
        code, out, err = self.run_cli("onboarding-benchmark", "--root", ROOT)
        self.assertEqual((code, err), (0, ""), out)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("onboarding benchmark passed: install "), lines[0])
        self.assertIn("(budget 120 s)", lines[0])
        self.assertIn("(budget 300 s)", lines[0])
        for name in ob.STEPS:
            self.assertTrue(any(line.startswith("PASS %s " % name) for line in lines), name)
        self.assertIn("temporary directory removed", lines[-1])

    def test_json_output(self):
        code, out, err = self.run_cli("onboarding-benchmark", "--root", ROOT, "--format", "json")
        self.assertEqual((code, err), (0, ""))
        body = json.loads(out)
        self.assertEqual(body["tool"], "aat onboarding-benchmark")
        self.assertEqual(body["schemaVersion"], 1)
        self.assertEqual(body["verdict"], "pass")
        self.assertIs(body["ok"], True)
        self.assertIsInstance(body["install_seconds"], float)
        self.assertIsInstance(body["first_result_seconds"], float)
        self.assertEqual([s["id"] for s in body["steps"]], list(ob.STEPS))
        self.assertEqual(body["toolkitVersion"], aat.toolkit_version())

    def test_a_budget_breach_exits_one(self):
        ticks = itertools.count(0.0, 200.0)
        real = ob.run_benchmark
        with mock.patch.object(ob, "run_benchmark",
                               lambda root: real(root, clock=lambda: next(ticks))):
            code, out, _ = self.run_cli("onboarding-benchmark", "--root", ROOT,
                                        "--format", "json")
        self.assertEqual(code, 1)
        self.assertEqual(json.loads(out)["verdict"], "fail")

    def test_a_root_that_is_not_a_toolkit_exits_two(self):
        code, out, err = self.run_cli("onboarding-benchmark", "--root", self.parent)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("not a toolkit root", err)


class BoundaryTests(unittest.TestCase):
    def test_module_is_classified_and_uses_only_the_standard_library(self):
        self.assertEqual(boundaries.classify("onboarding_benchmark"), "android")
        source = (HERE / "onboarding_benchmark.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("onboarding_benchmark", source), [])
        roots, dynamic = boundaries.imports_of(source)
        self.assertFalse(dynamic)
        self.assertEqual(roots - set(sys.stdlib_module_names), {"maintenance"})
        for word in ("socket", "urllib", "http"):
            self.assertNotIn(word, roots)


if __name__ == "__main__":
    unittest.main()
