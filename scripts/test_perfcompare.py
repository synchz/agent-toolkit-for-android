#!/usr/bin/env python3
"""Tests for the repeatable baseline versus post-change performance
comparison (T09): scripts/perfcompare.py, `aat perf-record` and
`aat perf-compare`.

Usage:
    python -m unittest scripts.test_perfcompare

Standard library only. The numbers are made up; nothing is measured.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import perfcompare as perf  # noqa: E402

ENV = {"os": "Linux 6.1", "python": "3.11.9", "device": "Pixel 8", "abi": "arm64-v8a",
       "buildVariant": "benchmark", "gitSha": "a" * 40, "timestamp": "2026-12-20T10:00:00Z"}
AFTER_ENV = dict(ENV, gitSha="b" * 40, timestamp="2026-12-20T11:00:00Z")


def measurement(label, env, **metrics):
    return perf.record(label, [{"name": name, "samples": samples}
                               for name, samples in metrics.items()], env)


class StatisticsCase(unittest.TestCase):
    def test_summary(self):
        stats = perf.summarize([5, 1, 4, 2, 3])
        self.assertEqual((stats["n"], stats["mean"], stats["median"], stats["min"],
                          stats["max"], stats["p95"]), (5, 3.0, 3.0, 1.0, 5.0, 5.0))
        self.assertAlmostEqual(stats["stdev"], 1.5811, places=4)
        self.assertEqual(perf.summarize([1, 2, 3, 4])["median"], 2.5)
        self.assertEqual(perf.summarize([7])["stdev"], 0.0)

    def test_nearest_rank_percentile(self):
        values = list(range(1, 21))
        self.assertEqual(perf.percentile(values, 0.95), 19)
        self.assertEqual(perf.percentile(values, 0.5), 10)

    def test_bad_samples(self):
        for samples in ([], [1, "2"], [True], [float("nan")], [float("inf")], None):
            with self.subTest(samples=samples), self.assertRaises(perf.PerfError):
                perf.summarize(samples)

    def test_inferred_units_and_directions(self):
        self.assertEqual(perf.infer_unit("timeToInitialDisplayMs"), "ms")
        self.assertEqual(perf.infer_unit("frameOverrunMs"), "ms")
        self.assertEqual(perf.infer_unit("heapSizeKb"), "KiB")
        self.assertEqual(perf.infer_direction("timeToInitialDisplayMs"), perf.LOWER)
        self.assertEqual(perf.infer_direction("scrollFps"), perf.HIGHER)
        self.assertEqual(perf.infer_direction("x", "fps"), perf.HIGHER)


class RecordCase(unittest.TestCase):
    def test_record_keeps_the_environment_and_sorts_metrics(self):
        record = measurement("baseline", ENV, zeta=[1, 2, 3], alpha=[4, 5, 6])
        self.assertEqual([m["name"] for m in record["metrics"]], ["alpha", "zeta"])
        self.assertEqual(record["environment"], ENV)
        self.assertEqual(perf.load_set(json.loads(json.dumps(record)), "x"), record)

    def test_refusals(self):
        for metrics, env in (([], ENV), ([{"name": "a", "samples": [1]}] * 2, ENV),
                             ([{"name": "", "samples": [1]}], ENV),
                             ([{"name": "a", "samples": [1], "direction": "up"}], ENV),
                             ([{"name": "a", "samples": [1]}], "not an object")):
            with self.subTest(metrics=metrics), self.assertRaises(perf.PerfError):
                perf.record("baseline", metrics, env)
        with self.assertRaises(perf.PerfError):
            perf.load_set({"kind": "other"}, "x")

    def test_capture_environment(self):
        env = perf.capture_environment("Pixel 8", "arm64-v8a", "benchmark", "c" * 40,
                                       clock=lambda: "2026-12-20T00:00:00Z")
        self.assertEqual((env["device"], env["abi"], env["buildVariant"], env["gitSha"],
                          env["timestamp"]),
                         ("Pixel 8", "arm64-v8a", "benchmark", "c" * 40,
                          "2026-12-20T00:00:00Z"))
        self.assertRegex(env["python"], r"^3\.\d+\.\d+$")
        self.assertTrue(env["os"])
        with tempfile.TemporaryDirectory() as tmp:
            self.assertIsNone(perf.capture_environment(root=tmp)["gitSha"])

    def test_macrobenchmark_result(self):
        data = {"benchmarks": [
            {"name": "startupCold", "metrics": {
                "timeToInitialDisplayMs": {"minimum": 300, "runs": [310.5, 305.0, 300.0]}}},
            {"name": "scroll list", "sampledMetrics": {
                "frameDurationCpuMs": {"runs": [[4.0, 5.0], [6.0]]}}}]}
        metrics = perf.from_macrobenchmark(data)
        self.assertEqual([m["name"] for m in metrics],
                         ["startupCold.timeToInitialDisplayMs", "scroll_list.frameDurationCpuMs"])
        self.assertEqual(metrics[1]["samples"], [4.0, 5.0, 6.0])
        self.assertEqual(metrics[0]["direction"], perf.LOWER)
        for bad in ({}, {"benchmarks": []}, {"benchmarks": [{"name": "x", "metrics": {}}]}):
            with self.subTest(bad=bad), self.assertRaises(perf.PerfError):
                perf.from_macrobenchmark(bad)


class CompareCase(unittest.TestCase):
    def test_improvement_passes(self):
        base = measurement("baseline", ENV, timeToInitialDisplayMs=[410, 402, 415, 408, 420])
        after = measurement("after", AFTER_ENV, timeToInitialDisplayMs=[350, 352, 349, 360, 355])
        result = perf.compare(base, after)
        self.assertEqual(result["verdict"], perf.PASS)
        row = result["metrics"][0]
        self.assertEqual(row["status"], perf.IMPROVED)
        self.assertEqual((row["baseline"]["median"], row["candidate"]["median"]), (410.0, 352.0))
        self.assertEqual(row["delta"], -58.0)
        self.assertAlmostEqual(row["deltaPct"], -14.1463, places=4)
        self.assertFalse(result["environmentMismatch"])

    def test_regression_beyond_the_failure_threshold_fails(self):
        base = measurement("baseline", ENV, frameDurationCpuMs=[6.1, 6.3, 6.0, 6.2, 6.4])
        after = measurement("after", AFTER_ENV, frameDurationCpuMs=[7.1, 7.0, 7.3, 7.2, 6.9])
        result = perf.compare(base, after)
        self.assertEqual(result["verdict"], perf.FAIL)
        self.assertEqual(result["metrics"][0]["status"], perf.FAILED)
        self.assertEqual(result["counts"][perf.FAILED], 1)

    def test_regression_between_thresholds_warns(self):
        base = measurement("baseline", ENV, startMs=[100, 100, 100])
        after = measurement("after", AFTER_ENV, startMs=[107, 107, 107])
        result = perf.compare(base, after)
        self.assertEqual((result["verdict"], result["metrics"][0]["status"]),
                         (perf.WARN, perf.REGRESSED))

    def test_higher_is_better_direction(self):
        base = perf.record("baseline", [{"name": "scrollFps", "samples": [60, 60, 60]}], ENV)
        after = perf.record("after", [{"name": "scrollFps", "samples": [50, 50, 50]}],
                            AFTER_ENV)
        row = perf.compare(base, after)["metrics"][0]
        self.assertEqual(row["status"], perf.FAILED)
        self.assertGreater(row["regressionPct"], 0)
        self.assertLess(row["deltaPct"], 0)

    def test_environment_mismatch_warns_and_strict_fails(self):
        base = measurement("baseline", ENV, startMs=[100, 101, 99])
        other = dict(AFTER_ENV, device="Pixel 7", buildVariant="release")
        after = measurement("after", other, startMs=[100, 100, 100])
        result = perf.compare(base, after)
        self.assertEqual(result["verdict"], perf.WARN)
        self.assertTrue(result["environmentMismatch"])
        self.assertEqual([m["field"] for m in result["mismatches"]], ["device", "buildVariant"])
        strict = perf.compare(base, after, {"strictEnvironment": True})
        self.assertEqual(strict["verdict"], perf.FAIL)

    def test_insufficient_samples_and_missing_metrics_warn(self):
        base = measurement("baseline", ENV, a=[1, 2], b=[1, 1, 1])
        after = measurement("after", AFTER_ENV, a=[1, 2], c=[3, 3, 3])
        result = perf.compare(base, after)
        statuses = {r["name"]: r["status"] for r in result["metrics"]}
        self.assertEqual(statuses, {"a": perf.INSUFFICIENT, "b": perf.MISSING, "c": perf.ADDED})
        self.assertEqual(result["verdict"], perf.WARN)

    def test_absolute_floor_and_per_metric_thresholds(self):
        base = measurement("baseline", ENV, tinyMs=[1.0, 1.0, 1.0])
        after = measurement("after", AFTER_ENV, tinyMs=[1.2, 1.2, 1.2])
        self.assertEqual(perf.compare(base, after)["verdict"], perf.FAIL)
        relaxed = {"metrics": {"tinyMs": {"absolute": 0.5}}}
        self.assertEqual(perf.compare(base, after, relaxed)["metrics"][0]["status"],
                         perf.UNCHANGED)
        p95 = {"default": {"statistic": "p95", "warnPct": 50, "failPct": 60}}
        self.assertEqual(perf.compare(base, after, p95)["verdict"], perf.PASS)

    def test_same_revision_and_unknown_revision_notes(self):
        base = measurement("baseline", ENV, a=[1, 1, 1])
        same = measurement("after", ENV, a=[1, 1, 1])
        self.assertIn("same revision", " ".join(perf.compare(base, same)["notes"]))
        unknown = measurement("after", dict(ENV, gitSha=None), a=[1, 1, 1])
        self.assertIn("revision is unknown", " ".join(perf.compare(base, unknown)["notes"]))

    def test_noise_is_reported(self):
        base = measurement("baseline", ENV, a=[10, 100, 10, 100])
        after = measurement("after", AFTER_ENV, a=[10, 100, 10, 100])
        result = perf.compare(base, after)
        row = result["metrics"][0]
        self.assertTrue(any("coefficient of variation" in r for r in row["reasons"]))
        # Identical noisy runs would otherwise be "unchanged" and pass.
        self.assertEqual(row["status"], perf.INSUFFICIENT)
        self.assertEqual(result["verdict"], perf.WARN)

    def test_noise_does_not_hide_a_failure(self):
        base = measurement("baseline", ENV, a=[10, 100, 10, 100])
        after = measurement("after", AFTER_ENV, a=[20, 200, 20, 200])
        result = perf.compare(base, after)
        self.assertEqual(result["metrics"][0]["status"], perf.FAILED)
        self.assertEqual(result["verdict"], perf.FAIL)

    def test_quiet_unchanged_metric_passes(self):
        base = measurement("baseline", ENV, a=[100, 101, 100])
        after = measurement("after", AFTER_ENV, a=[100, 101, 100])
        result = perf.compare(base, after)
        self.assertEqual(result["metrics"][0]["status"], perf.UNCHANGED)
        self.assertEqual(result["verdict"], perf.PASS)

    def test_repeatable(self):
        base = measurement("baseline", ENV, a=[3, 1, 2], b=[9, 8, 7])
        after = measurement("after", AFTER_ENV, a=[2, 2, 2], b=[9, 9, 9])
        first = json.dumps(perf.compare(base, after), sort_keys=True)
        for _ in range(3):
            self.assertEqual(json.dumps(perf.compare(base, after), sort_keys=True), first)

    def test_partial_thresholds_with_compare_fields(self):
        base = measurement("baseline", ENV, a=[100, 100, 100])
        after = measurement("after", AFTER_ENV, a=[107, 107, 107])
        partial = {"default": {"failPct": 6}, "compareFields": ["device"]}
        self.assertEqual(perf.compare(base, after, partial)["verdict"], perf.FAIL)

    def test_threshold_refusals(self):
        for bad in ({"default": {"warnPct": -1}}, {"default": {"failPct": 1, "warnPct": 2}},
                    {"default": {"statistic": "max"}}, {"default": {"minSamples": 0}},
                    {"other": 1}, {"compareFields": ["serial"]}, {"strictEnvironment": "yes"},
                    {"metrics": {"a": {"unknown": 1}}}):
            with self.subTest(bad=bad), self.assertRaises(perf.PerfError):
                perf.thresholds_from(bad)

    def test_render(self):
        base = measurement("baseline", ENV, a=[100, 100, 100])
        after = measurement("after", dict(AFTER_ENV, abi="x86_64"), a=[120, 120, 120])
        lines = perf.render(perf.compare(base, after))
        self.assertEqual(lines[0], "verdict fail")
        self.assertIn("environment mismatch abi: arm64-v8a vs x86_64", lines)
        self.assertTrue(any(line.startswith("failed a median 100.0 -> 120.0") for line in lines))


class CommandLineCase(unittest.TestCase):
    """aat perf-record and aat perf-compare."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def write(self, name, data):
        path = self.dir / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def record(self, label, samples, **options):
        source = self.write(label + "-samples.json", {"metrics": [
            {"name": "timeToInitialDisplayMs", "samples": samples}]})
        out = self.dir / (label + ".json")
        args = ["perf-record", "--root", self.dir, "--input", source, "--label", label,
                "--out", out, "--git-sha", options.get("sha", "a" * 40),
                "--device", options.get("device", "Pixel 8"), "--abi", "arm64-v8a",
                "--variant", "benchmark"]
        code, _, err = self.run_aat(*args)
        self.assertEqual((code, err), (0, ""))
        return out

    def test_record_and_compare(self):
        base = self.record("baseline", [410, 402, 415, 408, 420])
        after = self.record("after", [350, 352, 349, 360, 355], sha="b" * 40)
        stored = json.loads(base.read_text(encoding="utf-8"))
        self.assertEqual((stored["kind"], stored["environment"]["device"],
                          stored["environment"]["gitSha"]),
                         ("perf-measurements", "Pixel 8", "a" * 40))
        code, out, _ = self.run_aat("perf-compare", "--root", self.dir, "--baseline", base,
                                    "--candidate", after, "--format", "json")
        body = json.loads(out)
        self.assertEqual((code, body["tool"], body["comparison"]["verdict"]),
                         (0, "aat perf-compare", "pass"))

    def test_regression_exits_1_and_warn_is_configurable(self):
        base = self.record("baseline", [100, 100, 100])
        after = self.record("after", [130, 130, 130], sha="b" * 40)
        code, out, _ = self.run_aat("perf-compare", "--root", self.dir, "--baseline", base,
                                    "--candidate", after)
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("verdict fail"))
        other = self.record("other", [100, 100, 100], sha="b" * 40, device="Pixel 7")
        code, _, _ = self.run_aat("perf-compare", "--root", self.dir, "--baseline", base,
                                  "--candidate", other)
        self.assertEqual(code, 0)  # an environment mismatch warns
        code, _, _ = self.run_aat("perf-compare", "--root", self.dir, "--baseline", base,
                                  "--candidate", other, "--fail-on-warn")
        self.assertEqual(code, 1)
        code, _, _ = self.run_aat("perf-compare", "--root", self.dir, "--baseline", base,
                                  "--candidate", other, "--strict-environment")
        self.assertEqual(code, 1)

    def test_macrobenchmark_input(self):
        result = self.write("benchmarkData.json", {"benchmarks": [
            {"name": "startup", "metrics": {"timeToInitialDisplayMs": {"runs": [1, 2, 3]}}}]})
        out = self.dir / "m.json"
        code, text, _ = self.run_aat("perf-record", "--root", self.dir, "--macrobenchmark",
                                     result, "--label", "baseline", "--out", out)
        self.assertEqual(code, 0)
        self.assertIn("startup.timeToInitialDisplayMs ms median 2.0", text)

    def test_refusals(self):
        bad = self.write("bad.json", {"metrics": []})
        code, _, err = self.run_aat("perf-record", "--root", self.dir, "--input", bad,
                                    "--label", "x", "--out", self.dir / "o.json")
        self.assertEqual(code, 2)
        self.assertIn("at least one metric", err)
        code, _, err = self.run_aat("perf-compare", "--root", self.dir, "--baseline", bad,
                                    "--candidate", bad)
        self.assertEqual(code, 2)
        self.assertIn("not a measurement set", err)


class BoundaryCase(unittest.TestCase):
    def test_perfcompare_is_a_workflow_module(self):
        self.assertEqual(boundaries.classify("perfcompare"), "workflow")
        source = (SCRIPTS / "perfcompare.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("perfcompare", source), [])


if __name__ == "__main__":
    unittest.main()
