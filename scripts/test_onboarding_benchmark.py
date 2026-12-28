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
import os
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


class SymlinkTests(Base):
    """The clean copy refuses symbolic links instead of following them."""

    def make_tree(self, link):
        source = self.parent / "source"
        (source / "scripts").mkdir(parents=True)
        (source / "scripts" / "keep.py").write_text("x = 1\n", encoding="utf-8")
        outside = self.parent / "outside"
        (outside / "secret dir").mkdir(parents=True)
        (outside / "secret dir" / "inner.txt").write_text("outside\n", encoding="utf-8")
        (outside / "secret.txt").write_text("outside\n", encoding="utf-8")
        if link == "file":
            (source / "scripts" / "linked.txt").symlink_to(outside / "secret.txt")
        elif link == "dir":
            (source / "linked dir").symlink_to(outside / "secret dir",
                                               target_is_directory=True)
        return source

    def test_no_symlink_in_this_repository(self):
        self.assertEqual(ob.find_symlinks(ROOT), [])

    def test_a_link_to_an_outside_file_is_refused_and_nothing_is_copied(self):
        source = self.make_tree("file")
        self.assertEqual(ob.find_symlinks(source), ["scripts/linked.txt"])
        toolkit, project = self.parent / "copy", self.parent / "project"
        with self.assertRaises(ob.SymlinkError) as raised:
            ob.install_toolkit(source, toolkit, project)
        self.assertIn("scripts/linked.txt", str(raised.exception))
        self.assertFalse(toolkit.exists())

    def test_a_link_to_an_outside_directory_is_refused_and_not_entered(self):
        source = self.make_tree("dir")
        self.assertEqual(ob.find_symlinks(source), ["linked dir"])
        toolkit, project = self.parent / "copy", self.parent / "project"
        with self.assertRaises(ob.SymlinkError):
            ob.install_toolkit(source, toolkit, project)
        self.assertFalse(toolkit.exists())

    def test_links_inside_ignored_directories_are_not_reported(self):
        source = self.make_tree(None)
        (source / ".git").mkdir()
        (source / ".git" / "link").symlink_to(self.parent / "outside" / "secret.txt")
        self.assertEqual(ob.find_symlinks(source), [])

    def test_a_benchmark_of_a_linked_tree_fails_and_cleans_up(self):
        source = self.make_tree("dir")
        temps = self.parent / "temps"
        temps.mkdir()
        report = ob.run_benchmark(source, temp_parent=temps)
        self.assertEqual(report["verdict"], "fail")
        self.assertFalse(report["steps"][0]["ok"])
        self.assertIn("symbolic link(s) in the toolkit tree: linked dir",
                      report["steps"][0]["detail"])
        self.assertEqual(len(report["steps"]), 1)
        self.assertEqual(list(temps.iterdir()), [])

    def test_the_copy_keeps_links_as_links_if_one_appears_after_the_check(self):
        source = self.make_tree("file")
        toolkit = self.parent / "copy"
        with mock.patch.object(ob, "find_symlinks", return_value=[]), \
                mock.patch.object(ob.maintenance, "install",
                                  return_value={"status": "installed", "files": 0}), \
                mock.patch.object(ob.maintenance, "verify_installation", return_value=[]):
            ob.install_toolkit(source, toolkit, self.parent / "project")
        copied = toolkit / "scripts" / "linked.txt"
        self.assertTrue(copied.is_symlink())


def fake_run(ok, install, first):
    """A run_benchmark report with the given verdict and timings."""
    return {"ok": ok, "install_seconds": install, "first_result_seconds": first,
            "thresholds": ob.evaluate_thresholds(install, first), "steps": [],
            "stepsOk": ok, "cleanedUp": True, "python": "3", "platform": "test"}


class StatisticsTests(unittest.TestCase):
    def test_nearest_rank_percentile(self):
        self.assertIsNone(ob.percentile([], 0.95))
        self.assertEqual(ob.percentile([3.0], 0.95), 3.0)
        self.assertEqual(ob.percentile([5.0, 1.0, 4.0, 2.0, 3.0], 0.95), 5.0)
        self.assertEqual(ob.percentile([5.0, 1.0, 4.0, 2.0, 3.0], 0.5), 3.0)
        values = [float(v) for v in range(1, 21)]
        self.assertEqual(ob.percentile(values, 0.95), 19.0)
        self.assertEqual(ob.percentile(list(range(1, 101)), 0.95), 95)
        self.assertEqual(ob.percentile([1.0, 2.0], 0.0), 1.0)

    def test_summarize_odd_even_and_missing(self):
        self.assertEqual(ob.summarize([0.3, 0.1, 0.2, 0.5, 0.4]),
                         {"count": 5, "median": 0.3, "p95": 0.5, "min": 0.1, "max": 0.5})
        self.assertEqual(ob.summarize([1.0, 2.0, 3.0, 10.0])["median"], 2.5)
        self.assertEqual(ob.summarize([None, 1.0])["count"], 1)
        self.assertEqual(ob.summarize([None]),
                         {"count": 0, "median": None, "p95": None, "min": None, "max": None})

    def test_series_statistics_separates_cold_and_warm(self):
        reports = [{"install_seconds": 0.9, "first_result_seconds": 3.0}] + [
            {"install_seconds": v, "first_result_seconds": v * 10}
            for v in (0.1, 0.4, 0.2, 0.3)]
        stats = ob.series_statistics(reports)
        self.assertEqual(stats["install"]["cold"], {"count": 1, "median": 0.9, "p95": 0.9,
                                                    "min": 0.9, "max": 0.9})
        self.assertEqual(stats["install"]["warm"]["median"], 0.25)
        self.assertEqual(stats["install"]["warm"]["p95"], 0.4)
        self.assertEqual(stats["install"]["all"]["median"], 0.3)
        self.assertEqual(stats["install"]["all"]["p95"], 0.9)
        self.assertEqual(stats["firstResult"]["warm"]["count"], 4)
        single = ob.series_statistics(reports[:1])
        self.assertEqual(single["install"]["warm"]["count"], 0)

    def test_run_series_uses_each_run_and_checks_budgets_on_p95(self):
        timings = iter([(0.5, 1.0), (0.1, 0.2), (0.3, 0.6), (0.2, 0.4), (0.4, 0.8)])

        def fake(root, *args, **kwargs):
            return fake_run(True, *next(timings))
        with mock.patch.object(ob, "run_benchmark", fake):
            report = ob.run_series(ROOT, runs=5, first_result_budget=0.9)
        self.assertEqual(report["install_seconds"], 0.3)
        self.assertEqual(report["first_result_seconds"], 0.6)
        self.assertEqual(report["statistics"]["firstResult"]["all"]["p95"], 1.0)
        self.assertFalse(report["thresholds"]["firstResult"]["withinBudget"])
        self.assertEqual(report["verdict"], "fail")
        self.assertEqual([r["kind"] for r in report["runReports"]],
                         ["cold", "warm", "warm", "warm", "warm"])

    def test_run_series_stops_at_the_first_failed_run(self):
        calls = []

        def fake(root, *args, **kwargs):
            calls.append(root)
            ok = len(calls) < 2
            return fake_run(ok, 0.1, 0.2 if ok else None)
        with mock.patch.object(ob, "run_benchmark", fake):
            report = ob.run_series(ROOT, runs=5)
        self.assertEqual(len(calls), 2)
        self.assertEqual((report["runs"], report["runsCompleted"]), (5, 2))
        self.assertEqual(report["verdict"], "fail")
        self.assertEqual(report["statistics"]["firstResult"]["all"]["count"], 1)
        text = "\n".join(ob.render_series_text(report))
        for number in (3, 4, 5):
            self.assertIn("NOT RUN run %d" % number, text)

    def test_run_series_refuses_a_bad_run_count(self):
        for runs in (0, ob.MAX_RUNS + 1, True, 2.0):
            with self.assertRaises(ValueError):
                ob.run_series(ROOT, runs=runs)

    def test_a_real_series_cleans_every_temporary_directory(self):
        with tempfile.TemporaryDirectory() as parent:
            report = ob.run_series(ROOT, runs=2, temp_parent=parent)
            self.assertEqual(os.listdir(parent), [])
        self.assertEqual(report["verdict"], "pass", report["runReports"])
        self.assertTrue(report["cleanedUp"])
        self.assertEqual(report["runsCompleted"], 2)


class CliTests(Base):
    def run_cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_text_output(self):
        code, out, err = self.run_cli("onboarding-benchmark", "--root", ROOT, "--runs", 2)
        self.assertEqual((code, err), (0, ""), out)
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("onboarding benchmark passed: 2 of 2 run(s); "
                                            "install median "), lines[0])
        self.assertIn("(budget 120 s)", lines[0])
        self.assertIn("(budget 300 s)", lines[0])
        self.assertTrue(any(line.startswith("run 1 (cold) pass: install ") for line in lines))
        self.assertTrue(any(line.startswith("run 2 (warm) pass: install ") for line in lines))
        for name in ob.STEPS:
            self.assertEqual(sum(line.startswith("PASS %s " % name) for line in lines), 2, name)
        for label in ("install", "first result"):
            for group, count in (("all", 2), ("cold", 1), ("warm", 1)):
                line = next(x for x in lines if x.startswith("%s %s: " % (label, group)))
                self.assertIn("p95", line)
                self.assertIn("(%d run(s))" % count, line)
        self.assertIn("temporary directories removed", lines[-1])

    def test_default_is_five_runs_with_statistics_in_json(self):
        code, out, err = self.run_cli("onboarding-benchmark", "--root", ROOT, "--format", "json")
        self.assertEqual((code, err), (0, ""))
        body = json.loads(out)
        self.assertEqual(body["tool"], "aat onboarding-benchmark")
        self.assertEqual(body["schemaVersion"], 1)
        self.assertEqual(body["verdict"], "pass")
        self.assertIs(body["ok"], True)
        self.assertEqual((body["runs"], body["runsCompleted"]), (ob.DEFAULT_RUNS, 5))
        self.assertEqual([r["kind"] for r in body["runReports"]], ["cold"] + ["warm"] * 4)
        self.assertIsInstance(body["install_seconds"], float)
        self.assertIsInstance(body["first_result_seconds"], float)
        install = [r["install_seconds"] for r in body["runReports"]]
        self.assertEqual(body["statistics"]["install"]["all"]["median"], sorted(install)[2])
        self.assertEqual(body["statistics"]["install"]["all"]["p95"], max(install))
        self.assertEqual(body["statistics"]["install"]["cold"]["median"], install[0])
        self.assertEqual(body["statistics"]["firstResult"]["warm"]["count"], 4)
        self.assertEqual(body["percentileMethod"], "nearest-rank")
        self.assertEqual([s["id"] for s in body["steps"]], list(ob.STEPS))
        self.assertTrue(all(r["cleanedUp"] for r in body["runReports"]))
        self.assertEqual(body["toolkitVersion"], aat.toolkit_version())

    def test_a_budget_breach_exits_one(self):
        ticks = itertools.count(0.0, 200.0)
        real = ob.run_benchmark
        with mock.patch.object(ob, "run_benchmark",
                               lambda root, *a, **k: real(root, clock=lambda: next(ticks))):
            code, out, _ = self.run_cli("onboarding-benchmark", "--root", ROOT,
                                        "--format", "json")
        self.assertEqual(code, 1)
        body = json.loads(out)
        self.assertEqual(body["verdict"], "fail")
        self.assertEqual(body["runsCompleted"], 1)

    def test_runs_out_of_range_exits_two(self):
        for value in ("0", "51", "-1"):
            code, out, err = self.run_cli("onboarding-benchmark", "--root", ROOT,
                                          "--runs", value)
            self.assertEqual((code, out), (2, ""), value)
            self.assertIn("--runs must be from 1 to 50", err)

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
