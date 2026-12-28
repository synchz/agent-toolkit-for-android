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
import shutil
import subprocess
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


# A consumer Android app: an :app module and a :macrobenchmark module whose
# Macrobenchmark run writes benchmarkData.json. Only the files a consumer
# would hold are written; nothing is built or measured.
CONSUMER_FILES = {
    "settings.gradle.kts": 'rootProject.name = "consumer"\ninclude(":app", ":macrobenchmark")\n',
    "app/build.gradle.kts": 'plugins { id("com.android.application") }\n',
    "macrobenchmark/build.gradle.kts": 'plugins { id("com.android.test") }\n',
}
BENCHMARK_OUTPUT = ("macrobenchmark/build/outputs/connected_android_test_additional_output/"
                    "benchmark/connected")
STARTUP = "timeToInitialDisplayMs"
FRAMES = "frameDurationCpuMs"
HAS_GIT = shutil.which("git") is not None


def macrobenchmark_result(startup_runs, frame_runs):
    """A benchmarkData.json shaped like a Jetpack Macrobenchmark output: a
    cold startup benchmark with StartupTimingMetric and a scroll benchmark
    with FrameTimingMetric sampled per run."""
    return {"context": {"build": {"model": "Pixel 8", "device": "shiba"},
                        "cpuCoreCount": 9, "cpuLocked": False},
            "benchmarks": [
                {"name": "startupCold", "className": "<package>.StartupBenchmark",
                 "totalRunTimeNs": 1, "metrics": {
                     STARTUP: {"minimum": min(startup_runs), "maximum": max(startup_runs),
                               "median": sorted(startup_runs)[len(startup_runs) // 2],
                               "runs": list(startup_runs)}},
                 "sampledMetrics": {}, "warmupIterations": 0, "repeatIterations": 5},
                {"name": "scrollFeed", "className": "<package>.ScrollBenchmark",
                 "totalRunTimeNs": 1, "metrics": {},
                 "sampledMetrics": {FRAMES: {"P50": 0, "P90": 0, "P95": 0, "P99": 0,
                                             "runs": [list(run) for run in frame_runs]}},
                 "warmupIterations": 0, "repeatIterations": len(frame_runs)}]}


BASE_STARTUP = [412.0, 405.5, 418.2, 409.9, 415.1]
BASE_FRAMES = [[6.1, 6.4, 6.0], [6.2, 6.3, 6.1], [6.0, 6.5, 6.2]]
FAST_STARTUP = [352.4, 348.0, 356.1, 350.2, 354.9]
FAST_FRAMES = [[5.1, 5.3, 5.0], [5.2, 5.2, 5.1], [5.0, 5.4, 5.1]]
SLOW_STARTUP = [471.3, 468.0, 480.6, 475.2, 469.9]
SLOW_FRAMES = [[7.2, 7.5, 7.1], [7.3, 7.4, 7.2], [7.1, 7.6, 7.3]]


class ConsumerAppEndToEndCase(unittest.TestCase):
    """Baseline and post-change startup and frame timing of a consumer app,
    recorded with aat perf-record and judged with aat perf-compare and the
    Python API. The samples are fixtures; no device runs."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "consumer"
        for relative, text in CONSUMER_FILES.items():
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.out = Path(self._tmp.name) / "perf"
        self.out.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def write(self, name, data):
        path = self.out / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def record_macrobenchmark(self, label, startup, frames, sha, device="Pixel 8",
                              abi="arm64-v8a", variant="benchmark"):
        result = self.project / BENCHMARK_OUTPUT / label / "benchmarkData.json"
        result.parent.mkdir(parents=True, exist_ok=True)
        result.write_text(json.dumps(macrobenchmark_result(startup, frames)), encoding="utf-8")
        out = self.out / ("%s.json" % label)
        args = ["perf-record", "--root", self.project, "--macrobenchmark", result,
                "--label", label, "--out", out, "--device", device, "--abi", abi,
                "--variant", variant, "--format", "json"]
        if sha is not None:
            args += ["--git-sha", sha]
        code, text, err = self.run_aat(*args)
        self.assertEqual((code, err), (0, ""))
        body = json.loads(text)
        self.assertEqual(body["tool"], "aat perf-record")
        self.assertEqual(json.loads(out.read_text(encoding="utf-8")), body["measurement"])
        return out

    def record_json(self, label, startup, frames, sha, device="Pixel 8"):
        source = self.write(label + "-samples.json", {"metrics": [
            {"name": "startupCold." + STARTUP, "unit": "ms", "direction": "lower_is_better",
             "samples": startup},
            {"name": "scrollFeed." + FRAMES, "samples": [s for run in frames for s in run]}]})
        out = self.out / ("%s.json" % label)
        code, text, err = self.run_aat("perf-record", "--root", self.project, "--input", source,
                                       "--label", label, "--out", out, "--git-sha", sha,
                                       "--device", device, "--abi", "arm64-v8a",
                                       "--variant", "benchmark")
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(text.startswith("recorded %s: 2 metric(s) at %s" % (label, sha)))
        return out

    def compare(self, baseline, candidate, *options):
        code, text, err = self.run_aat("perf-compare", "--root", self.project,
                                       "--baseline", baseline, "--candidate", candidate,
                                       "--format", "json", *options)
        self.assertEqual(err, "")
        body = json.loads(text)
        self.assertEqual(body["tool"], "aat perf-compare")
        return code, body["comparison"]

    def load(self, path):
        return perf.load_set(json.loads(path.read_text(encoding="utf-8")), path.stem)

    def test_macrobenchmark_baseline_keeps_metrics_and_environment(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        stored = json.loads(base.read_text(encoding="utf-8"))
        self.assertEqual((stored["schemaVersion"], stored["kind"], stored["label"]),
                         (1, "perf-measurements", "baseline"))
        env = stored["environment"]
        self.assertEqual(sorted(env), sorted(perf.ENVIRONMENT_FIELDS))
        self.assertEqual((env["device"], env["abi"], env["buildVariant"], env["gitSha"]),
                         ("Pixel 8", "arm64-v8a", "benchmark", "a" * 40))
        self.assertRegex(env["timestamp"], r"^\d{4}-\d\d-\d\dT\d\d:\d\d:\d\dZ$")
        self.assertRegex(env["python"], r"^3\.\d+\.\d+$")
        metrics = {m["name"]: m for m in stored["metrics"]}
        self.assertEqual(sorted(metrics), ["scrollFeed." + FRAMES, "startupCold." + STARTUP])
        startup = metrics["startupCold." + STARTUP]
        self.assertEqual((startup["unit"], startup["direction"], startup["samples"]),
                         ("ms", perf.LOWER, BASE_STARTUP))
        frames = metrics["scrollFeed." + FRAMES]
        self.assertEqual(frames["samples"], [s for run in BASE_FRAMES for s in run])
        self.assertEqual(frames["unit"], "ms")

    def test_json_and_macrobenchmark_inputs_record_the_same_set(self):
        a = self.load(self.record_json("viajson", BASE_STARTUP, BASE_FRAMES, "a" * 40))
        b = self.load(self.record_macrobenchmark("viamacro", BASE_STARTUP, BASE_FRAMES,
                                                 "a" * 40))
        self.assertEqual(a["metrics"], b["metrics"])
        result = perf.compare(a, b)
        self.assertEqual(result["verdict"], perf.PASS)
        self.assertEqual(result["counts"][perf.UNCHANGED], 2)

    @unittest.skipUnless(HAS_GIT, "git is not installed")
    def test_revision_is_read_from_the_consumer_checkout(self):
        git = ["git", "-C", str(self.project), "-c", "user.name=fixture",
               "-c", "user.email=fixture@example.invalid", "-c", "commit.gpgsign=false"]
        for command in (["init", "-q"], ["add", "."], ["commit", "-q", "-m", "baseline"]):
            subprocess.run(git + command, check=True, capture_output=True)
        head = subprocess.run(git + ["rev-parse", "HEAD"], check=True, capture_output=True,
                              text=True).stdout.strip()
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, None)
        self.assertEqual(json.loads(base.read_text(encoding="utf-8"))["environment"]["gitSha"],
                         head)

    def test_improved_candidate_passes_from_the_cli_and_the_api(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        after = self.record_macrobenchmark("after", FAST_STARTUP, FAST_FRAMES, "b" * 40)
        code, result = self.compare(base, after)
        self.assertEqual((code, result["verdict"]), (0, perf.PASS))
        self.assertFalse(result["environmentMismatch"])
        self.assertEqual(result["counts"][perf.IMPROVED], 2)
        rows = {r["name"]: r for r in result["metrics"]}
        startup = rows["startupCold." + STARTUP]
        self.assertEqual((startup["status"], startup["baseline"]["median"],
                          startup["candidate"]["median"]), (perf.IMPROVED, 412.0, 352.4))
        self.assertLess(startup["deltaPct"], -10)
        self.assertEqual(rows["scrollFeed." + FRAMES]["status"], perf.IMPROVED)
        self.assertEqual(result["notes"], [])
        api = perf.compare(self.load(base), self.load(after))
        self.assertEqual(api["metrics"], result["metrics"])
        self.assertEqual(api["verdict"], perf.PASS)
        code, text, _ = self.run_aat("perf-compare", "--root", self.project, "--baseline", base,
                                     "--candidate", after)
        self.assertEqual(code, 0)
        self.assertTrue(text.startswith("verdict pass"))
        self.assertIn("improved startupCold.%s median 412.0 -> 352.4 ms" % STARTUP, text)

    def test_regressed_candidate_fails_with_the_breached_threshold(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        after = self.record_json("after", SLOW_STARTUP, SLOW_FRAMES, "b" * 40)
        code, result = self.compare(base, after)
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))
        self.assertEqual(result["counts"][perf.FAILED], 2)
        for row in result["metrics"]:
            with self.subTest(row["name"]):
                self.assertEqual(row["status"], perf.FAILED)
                self.assertGreaterEqual(row["regressionPct"], row["thresholds"]["failPct"])
                self.assertTrue(any("failure threshold 10.00%" in r for r in row["reasons"]),
                                row["reasons"])
        self.assertEqual(perf.compare(self.load(base), self.load(after))["verdict"], perf.FAIL)
        # A looser startup threshold leaves only frame timing failing.
        loose = self.write("thresholds.json", {"metrics": {
            "startupCold." + STARTUP: {"warnPct": 20, "failPct": 30}}})
        code, result = self.compare(base, after, "--thresholds", loose)
        statuses = {r["name"]: r["status"] for r in result["metrics"]}
        self.assertEqual(statuses, {"startupCold." + STARTUP: perf.UNCHANGED,
                                    "scrollFeed." + FRAMES: perf.FAILED})
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))

    def test_moderate_regression_warns_and_fail_on_warn_exits_1(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        startup = [round(v * 1.07, 1) for v in BASE_STARTUP]
        after = self.record_macrobenchmark("after", startup, BASE_FRAMES, "b" * 40)
        code, result = self.compare(base, after)
        statuses = {r["name"]: r["status"] for r in result["metrics"]}
        self.assertEqual(statuses["startupCold." + STARTUP], perf.REGRESSED)
        self.assertEqual((code, result["verdict"]), (0, perf.WARN))
        code, result = self.compare(base, after, "--fail-on-warn")
        self.assertEqual((code, result["verdict"]), (1, perf.WARN))
        # A pass is unaffected by --fail-on-warn.
        fast = self.record_macrobenchmark("fast", FAST_STARTUP, FAST_FRAMES, "c" * 40)
        code, result = self.compare(base, fast, "--fail-on-warn")
        self.assertEqual((code, result["verdict"]), (0, perf.PASS))

    def test_noisy_samples_are_insufficient_and_fail_on_warn_exits_1(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        # A median 14% faster than the baseline, with a coefficient of
        # variation far above the 20% default.
        noisy = [352.4, 210.0, 600.0, 250.0, 520.0]
        after = self.record_macrobenchmark("noisy", noisy, FAST_FRAMES, "b" * 40)
        code, result = self.compare(base, after)
        rows = {r["name"]: r for r in result["metrics"]}
        startup = rows["startupCold." + STARTUP]
        self.assertGreater(startup["candidate"]["cvPct"], 20.0)
        self.assertLess(startup["deltaPct"], -10)
        self.assertEqual(startup["status"], perf.INSUFFICIENT)
        self.assertIn("coefficient of variation above 20.0% in candidate", startup["reasons"])
        self.assertEqual(rows["scrollFeed." + FRAMES]["status"], perf.IMPROVED)
        self.assertEqual((code, result["verdict"]), (0, perf.WARN))
        self.assertEqual(result["counts"][perf.INSUFFICIENT], 1)
        code, result = self.compare(base, after, "--fail-on-warn")
        self.assertEqual((code, result["verdict"]), (1, perf.WARN))
        code, text, err = self.run_aat("perf-compare", "--root", self.project, "--baseline",
                                       base, "--candidate", after, "--fail-on-warn")
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(text.startswith("verdict warn"), text)
        self.assertIn("insufficient startupCold.%s" % STARTUP, text)
        # Noise never hides a failure: a noisy regression past the failure
        # threshold still fails.
        slow = [480.0, 700.0, 450.0, 470.0, 690.0]
        worse = self.record_macrobenchmark("noisy-slow", slow, BASE_FRAMES, "c" * 40)
        code, result = self.compare(base, worse)
        startup = {r["name"]: r for r in result["metrics"]}["startupCold." + STARTUP]
        self.assertGreater(startup["candidate"]["cvPct"], 20.0)
        self.assertEqual(startup["status"], perf.FAILED)
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))

    def test_too_few_samples_are_insufficient_and_fail_on_warn_exits_1(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        # Two cold starts against the default minimum of 3, even though the
        # two that ran are much slower.
        after = self.record_macrobenchmark("short", SLOW_STARTUP[:2], BASE_FRAMES, "b" * 40)
        code, result = self.compare(base, after)
        startup = {r["name"]: r for r in result["metrics"]}["startupCold." + STARTUP]
        self.assertEqual((startup["candidate"]["n"], startup["status"]),
                         (2, perf.INSUFFICIENT))
        self.assertIn("2 sample(s), at least 3 required", startup["reasons"])
        self.assertEqual((code, result["verdict"]), (0, perf.WARN))
        code, result = self.compare(base, after, "--fail-on-warn")
        self.assertEqual((code, result["verdict"]), (1, perf.WARN))
        code, text, err = self.run_aat("perf-compare", "--root", self.project, "--baseline",
                                       base, "--candidate", after, "--fail-on-warn")
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(text.startswith("verdict warn"), text)
        self.assertIn("insufficient startupCold.%s" % STARTUP, text)
        # A thresholds file that accepts two samples turns it into a failure.
        two = self.write("two-samples.json", {"default": {"minSamples": 2}})
        code, result = self.compare(base, after, "--thresholds", two)
        startup = {r["name"]: r for r in result["metrics"]}["startupCold." + STARTUP]
        self.assertEqual(startup["status"], perf.FAILED)
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))

    def test_environment_mismatch_warns_and_strict_environment_fails(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        emulator = self.record_macrobenchmark("emulator", FAST_STARTUP, FAST_FRAMES, "b" * 40,
                                              device="sdk_gphone64_x86_64", abi="x86_64")
        code, result = self.compare(base, emulator)
        self.assertEqual((code, result["verdict"]), (0, perf.WARN))
        self.assertTrue(result["environmentMismatch"])
        self.assertEqual([m["field"] for m in result["mismatches"]], ["device", "abi"])
        self.assertEqual(result["mismatches"][1],
                         {"field": "abi", "baseline": "arm64-v8a", "candidate": "x86_64"})
        self.assertFalse(result["strictEnvironment"])
        code, result = self.compare(base, emulator, "--fail-on-warn")
        self.assertEqual((code, result["verdict"]), (1, perf.WARN))
        code, result = self.compare(base, emulator, "--strict-environment")
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))
        self.assertTrue(result["strictEnvironment"])
        api = perf.compare(self.load(base), self.load(emulator), {"strictEnvironment": True})
        self.assertEqual(api["verdict"], perf.FAIL)
        # Strict settings from a thresholds file behave the same way.
        strict = self.write("strict.json", {"strictEnvironment": True})
        code, result = self.compare(base, emulator, "--thresholds", strict)
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))
        # Comparing only the build variant ignores the device change.
        variant_only = self.write("variant.json", {"strictEnvironment": True,
                                                   "compareFields": ["buildVariant"]})
        code, result = self.compare(base, emulator, "--thresholds", variant_only)
        self.assertEqual((code, result["verdict"]), (0, perf.PASS))
        release = self.record_macrobenchmark("release", FAST_STARTUP, FAST_FRAMES, "b" * 40,
                                             variant="release")
        code, result = self.compare(base, release, "--thresholds", variant_only)
        self.assertEqual((code, result["verdict"]), (1, perf.FAIL))

    def test_same_revision_and_missing_metric_are_reported(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        source = self.write("startup-only.json", {"metrics": [
            {"name": "startupCold." + STARTUP, "samples": FAST_STARTUP}]})
        after = self.out / "startup-only-set.json"
        code, _, _ = self.run_aat("perf-record", "--root", self.project, "--input", source,
                                  "--label", "after", "--out", after, "--git-sha", "a" * 40,
                                  "--device", "Pixel 8", "--abi", "arm64-v8a",
                                  "--variant", "benchmark")
        self.assertEqual(code, 0)
        code, result = self.compare(base, after)
        statuses = {r["name"]: r["status"] for r in result["metrics"]}
        self.assertEqual(statuses, {"startupCold." + STARTUP: perf.IMPROVED,
                                    "scrollFeed." + FRAMES: perf.MISSING})
        self.assertEqual((code, result["verdict"]), (0, perf.WARN))
        self.assertIn("baseline and post-change were recorded at the same revision",
                      result["notes"])

    def test_the_comparison_is_repeatable(self):
        base = self.record_macrobenchmark("baseline", BASE_STARTUP, BASE_FRAMES, "a" * 40)
        after = self.record_macrobenchmark("after", SLOW_STARTUP, FAST_FRAMES, "b" * 40)
        first = self.compare(base, after)
        for _ in range(2):
            self.assertEqual(self.compare(base, after), first)
        self.assertEqual(first[1]["verdict"], perf.FAIL)


class BoundaryCase(unittest.TestCase):
    def test_perfcompare_is_a_workflow_module(self):
        self.assertEqual(boundaries.classify("perfcompare"), "workflow")
        source = (SCRIPTS / "perfcompare.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("perfcompare", source), [])


if __name__ == "__main__":
    unittest.main()
