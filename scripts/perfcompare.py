"""Repeatable baseline versus post-change performance comparison (T09).

A measurement set records one run of a benchmark suite:

    {"schemaVersion": 1, "kind": "perf-measurements", "label": "baseline",
     "environment": {"os": ..., "python": ..., "device": ..., "abi": ...,
                     "buildVariant": ..., "gitSha": ..., "timestamp": ...},
     "metrics": [{"name": "timeToInitialDisplayMs", "unit": "ms",
                  "direction": "lower_is_better", "samples": [412.0, ...]}]}

record() builds one from samples and captures the environment; samples can
come from plain JSON or from a Jetpack Macrobenchmark result file
(from_macrobenchmark()). compare() takes a baseline and a post-change set and
returns, per metric, the sample count, mean, median, p95, standard deviation,
absolute and percentage delta of the chosen statistic, and a status:

    improved       better than the baseline by at least the improvement margin
    unchanged      within the warning threshold
    regressed      worse by at least the warning threshold (warn)
    failed         worse by at least the failure threshold (fail)
    insufficient   fewer samples than required on either side, or a coefficient
                   of variation above maxCvPct on either side when the metric
                   has not failed (warn)
    missing        in the baseline but not in the post-change set (warn)
    added          only in the post-change set (no verdict)

The overall verdict is "fail" when any metric failed, "warn" when any metric
regressed, was insufficient or missing, or the environments differ, and
"pass" otherwise. With strict_environment an environment mismatch fails.
Thresholds are percentages of the baseline statistic, with an optional
absolute floor below which a change never counts. The same inputs always give
the same result; nothing in the result depends on the clock.

Standard library only. Nothing is run except `git rev-parse HEAD` in
capture_environment() when asked for the revision.
"""

from __future__ import annotations

import math
import platform
import re
import subprocess
import sys
from datetime import datetime, timezone

SCHEMA_VERSION = 1
KIND = "perf-measurements"
RESULT_KIND = "perf-comparison"
LOWER, HIGHER = "lower_is_better", "higher_is_better"
DIRECTIONS = (LOWER, HIGHER)
STATISTICS = ("median", "mean", "p95")
PASS, WARN, FAIL = "pass", "warn", "fail"
IMPROVED, UNCHANGED, REGRESSED, FAILED = "improved", "unchanged", "regressed", "failed"
INSUFFICIENT, MISSING, ADDED = "insufficient", "missing", "added"
# Environment fields that must agree for two runs to be comparable. gitSha
# and timestamp are expected to differ; python is reported but by default
# not compared because it does not run on the device.
ENVIRONMENT_FIELDS = ("os", "python", "device", "abi", "buildVariant", "gitSha", "timestamp")
COMPARED_FIELDS = ("device", "abi", "buildVariant", "os")
DEFAULT_THRESHOLDS = {"warnPct": 5.0, "failPct": 10.0, "improvePct": 2.0, "absolute": 0.0,
                      "minSamples": 3, "statistic": "median", "maxCvPct": 20.0}
THRESHOLD_KEYS = tuple(DEFAULT_THRESHOLDS)
NAME_RE = re.compile(r"[A-Za-z][A-Za-z0-9_.:-]{0,127}", re.ASCII)
SHA_RE = re.compile(r"[0-9a-f]{7,64}", re.ASCII)
# Unit and direction inferred from common Macrobenchmark metric names.
SUFFIX_UNITS = (("Ms", "ms"), ("Ns", "ns"), ("Kb", "KiB"), ("Mb", "MiB"), ("Count", "count"),
                ("Percent", "percent"), ("Fps", "fps"))
HIGHER_HINTS = ("fps", "throughput", "score", "hitrate", "hit_rate")


class PerfError(Exception):
    """An input that cannot be used. The message names no path."""


# Statistics

def _numbers(samples):
    if not isinstance(samples, list) or not samples:
        raise PerfError("samples must be a nonempty list of numbers")
    out = []
    for value in samples:
        if isinstance(value, bool) or not isinstance(value, (int, float)):
            raise PerfError("samples must be numbers")
        value = float(value)
        if not math.isfinite(value):
            raise PerfError("samples must be finite numbers")
        out.append(value)
    return out


def percentile(sorted_values, fraction):
    """Nearest-rank percentile of already sorted values."""
    if not sorted_values:
        raise PerfError("no values")
    rank = max(1, math.ceil(fraction * len(sorted_values)))
    return sorted_values[rank - 1]


def summarize(samples):
    """n, mean, median, p95, min, max, stdev (sample) and cv in percent."""
    values = sorted(_numbers(samples))
    n = len(values)
    mean = sum(values) / n
    middle = n // 2
    median = values[middle] if n % 2 else (values[middle - 1] + values[middle]) / 2.0
    stdev = math.sqrt(sum((v - mean) ** 2 for v in values) / (n - 1)) if n > 1 else 0.0
    cv = (stdev / abs(mean) * 100.0) if mean else 0.0
    return {"n": n, "mean": _round(mean), "median": _round(median),
            "p95": _round(percentile(values, 0.95)), "min": _round(values[0]),
            "max": _round(values[-1]), "stdev": _round(stdev), "cvPct": _round(cv)}


def _round(value):
    return round(float(value), 4)


# Metrics and measurement sets

def infer_unit(name):
    for suffix, unit in SUFFIX_UNITS:
        if name.endswith(suffix):
            return unit
    return "value"


def infer_direction(name, unit=None):
    lowered = name.casefold()
    if any(hint in lowered for hint in HIGHER_HINTS) or (unit or "").casefold() == "fps":
        return HIGHER
    return LOWER


def normalize_metric(metric):
    """A checked copy of one metric; unit and direction are inferred when
    absent."""
    if not isinstance(metric, dict):
        raise PerfError("a metric must be an object")
    name = metric.get("name")
    if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
        raise PerfError("a metric needs a name of letters, digits and _.:-")
    unit = metric.get("unit") or infer_unit(name)
    if not isinstance(unit, str):
        raise PerfError("metric %s unit must be text" % name)
    direction = metric.get("direction") or infer_direction(name, unit)
    if direction not in DIRECTIONS:
        raise PerfError("metric %s direction must be %s" % (name, " or ".join(DIRECTIONS)))
    return {"name": name, "unit": unit, "direction": direction,
            "samples": _numbers(metric.get("samples"))}


def from_macrobenchmark(data):
    """Metrics of a Jetpack Macrobenchmark JSON result (benchmarkData.json):
    each benchmark's metrics and sampled metrics, named
    <benchmark>.<metric>, with the runs as samples. For a sampled metric the
    P50 of each run is not available, so all samples are pooled."""
    if not isinstance(data, dict) or not isinstance(data.get("benchmarks"), list):
        raise PerfError("not a Macrobenchmark result: no benchmarks list")
    metrics = []
    for benchmark in data["benchmarks"]:
        if not isinstance(benchmark, dict):
            continue
        prefix = str(benchmark.get("name") or "benchmark")
        prefix = re.sub(r"[^A-Za-z0-9_.:-]", "_", prefix)
        for group in ("metrics", "sampledMetrics"):
            for metric_name, value in sorted((benchmark.get(group) or {}).items()):
                if not isinstance(value, dict):
                    continue
                runs = value.get("runs")
                if group == "sampledMetrics":
                    runs = [s for run in runs or [] for s in (run if isinstance(run, list)
                                                              else [run])]
                if not runs:
                    continue
                name = "%s.%s" % (prefix, metric_name)
                metrics.append(normalize_metric({"name": name[:128], "samples": runs}))
    if not metrics:
        raise PerfError("the Macrobenchmark result holds no metric runs")
    return metrics


def capture_environment(device=None, abi=None, build_variant=None, git_sha=None,
                        root=None, clock=None):
    """Environment metadata of this run. git_sha is read from `root` with
    git when it is not given; it stays None outside a git checkout."""
    if git_sha is None and root is not None:
        try:
            done = subprocess.run(["git", "-C", str(root), "rev-parse", "HEAD"],
                                  capture_output=True, text=True, timeout=30, check=False)
            if done.returncode == 0 and SHA_RE.fullmatch(done.stdout.strip()):
                git_sha = done.stdout.strip()
        except (OSError, subprocess.SubprocessError):
            git_sha = None
    now = clock() if clock else datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")
    return {"os": "%s %s" % (platform.system(), platform.release()),
            "python": "%d.%d.%d" % sys.version_info[:3],
            "device": device, "abi": abi, "buildVariant": build_variant,
            "gitSha": git_sha, "timestamp": now}


def record(label, metrics, environment):
    """A measurement set. Metric names must be unique."""
    if not (isinstance(label, str) and NAME_RE.fullmatch(label)):
        raise PerfError("the label must be a short name")
    if not isinstance(environment, dict):
        raise PerfError("the environment must be an object")
    normalized = [normalize_metric(m) for m in metrics]
    names = [m["name"] for m in normalized]
    if len(set(names)) != len(names):
        raise PerfError("metric names must be unique")
    if not normalized:
        raise PerfError("a measurement set needs at least one metric")
    env = {key: environment.get(key) for key in ENVIRONMENT_FIELDS}
    return {"schemaVersion": SCHEMA_VERSION, "kind": KIND, "label": label,
            "environment": env, "metrics": sorted(normalized, key=lambda m: m["name"])}


def load_set(data, what):
    """A checked measurement set from parsed JSON."""
    if not (isinstance(data, dict) and data.get("schemaVersion") == SCHEMA_VERSION
            and data.get("kind") == KIND):
        raise PerfError("%s is not a measurement set (schemaVersion 1, kind %s)" % (what, KIND))
    return record(data.get("label", what), data.get("metrics") or [],
                  data.get("environment") or {})


# Thresholds

def thresholds_from(data=None):
    """{"default": {...}, "metrics": {name: {...}}, "strictEnvironment": bool,
    "compareFields": [...]} with defaults filled in."""
    data = data or {}
    if not isinstance(data, dict):
        raise PerfError("thresholds must be an object")
    unknown = set(data) - {"default", "metrics", "strictEnvironment", "compareFields"}
    if unknown:
        raise PerfError("thresholds have unknown key %s" % sorted(unknown)[0])
    default = _threshold(dict(DEFAULT_THRESHOLDS, **(data.get("default") or {})), "default")
    metrics = {}
    for name, value in sorted((data.get("metrics") or {}).items()):
        metrics[name] = _threshold(dict(default, **(value or {})), name)
    fields = data.get("compareFields", list(COMPARED_FIELDS))
    if not (isinstance(fields, list) and all(f in ENVIRONMENT_FIELDS for f in fields)):
        raise PerfError("compareFields must name environment fields")
    strict = data.get("strictEnvironment", False)
    if not isinstance(strict, bool):
        raise PerfError("strictEnvironment must be true or false")
    return {"default": default, "metrics": metrics, "strictEnvironment": strict,
            "compareFields": list(fields)}


def _threshold(value, where):
    unknown = set(value) - set(THRESHOLD_KEYS)
    if unknown:
        raise PerfError("threshold %s has unknown key %s" % (where, sorted(unknown)[0]))
    for key in ("warnPct", "failPct", "improvePct", "absolute", "maxCvPct"):
        number = value[key]
        if isinstance(number, bool) or not isinstance(number, (int, float)) or number < 0:
            raise PerfError("threshold %s %s must be a number of at least 0" % (where, key))
    if value["failPct"] < value["warnPct"]:
        raise PerfError("threshold %s failPct must be at least warnPct" % where)
    if isinstance(value["minSamples"], bool) or not isinstance(value["minSamples"], int) \
            or value["minSamples"] < 1:
        raise PerfError("threshold %s minSamples must be a positive integer" % where)
    if value["statistic"] not in STATISTICS:
        raise PerfError("threshold %s statistic must be one of %s" % (where,
                                                                      ", ".join(STATISTICS)))
    return {k: value[k] for k in THRESHOLD_KEYS}


# Comparison

def environment_mismatches(baseline, candidate, fields=COMPARED_FIELDS):
    """[{field, baseline, candidate}] for compared fields that differ. A field
    unknown on both sides is not a mismatch; unknown on one side is."""
    out = []
    for field in fields:
        a, b = baseline.get(field), candidate.get(field)
        if a != b:
            out.append({"field": field, "baseline": a, "candidate": b})
    return out


def _metric_row(name, base, post, threshold):
    statistic = threshold["statistic"]
    row = {"name": name, "statistic": statistic, "thresholds": threshold}
    if base is not None:
        row.update(unit=base["unit"], direction=base["direction"],
                   baseline=summarize(base["samples"]))
    if post is not None:
        row.setdefault("unit", post["unit"])
        row.setdefault("direction", post["direction"])
        row["candidate"] = summarize(post["samples"])
    if base is None:
        row.update(status=ADDED, reasons=["only in the post-change set"])
        return row
    if post is None:
        row.update(status=MISSING, reasons=["not in the post-change set"])
        return row
    if base["direction"] != post["direction"] or base["unit"] != post["unit"]:
        row.update(status=INSUFFICIENT, reasons=["unit or direction differs between runs"])
        return row
    a, b = row["baseline"][statistic], row["candidate"][statistic]
    delta = b - a
    pct = (delta / abs(a) * 100.0) if a else (0.0 if not delta else math.copysign(math.inf,
                                                                                    delta))
    worse = delta if base["direction"] == LOWER else -delta
    worse_pct = pct if base["direction"] == LOWER else -pct
    row.update(delta=_round(delta), deltaPct=_round(pct) if math.isfinite(pct) else None,
               regressionPct=_round(worse_pct) if math.isfinite(worse_pct) else None)
    reasons = []
    noisy = [side for side in ("baseline", "candidate")
             if row[side]["cvPct"] > threshold["maxCvPct"]]
    if noisy:
        reasons.append("coefficient of variation above %.1f%% in %s"
                       % (threshold["maxCvPct"], " and ".join(noisy)))
    short = min(row["baseline"]["n"], row["candidate"]["n"])
    if short < threshold["minSamples"]:
        reasons.append("%d sample(s), at least %d required" % (short, threshold["minSamples"]))
        row.update(status=INSUFFICIENT, reasons=reasons)
        return row
    if abs(delta) <= threshold["absolute"]:
        status = UNCHANGED
        reasons.append("change of %s is within the absolute floor %s"
                       % (_round(abs(delta)), threshold["absolute"]))
    elif worse_pct >= threshold["failPct"]:
        status = FAILED
        reasons.append("%.2f%% worse, failure threshold %.2f%%" % (worse_pct,
                                                                    threshold["failPct"]))
    elif worse_pct >= threshold["warnPct"]:
        status = REGRESSED
        reasons.append("%.2f%% worse, warning threshold %.2f%%" % (worse_pct,
                                                                    threshold["warnPct"]))
    elif -worse_pct >= threshold["improvePct"] and worse < 0:
        status = IMPROVED
        reasons.append("%.2f%% better" % -worse_pct)
    else:
        status = UNCHANGED
        reasons.append("within %.2f%%" % threshold["warnPct"])
    if noisy and status != FAILED:
        # Too noisy to support a pass, an improvement or a plain warning; a
        # failure still stands so noise never hides a large regression.
        status = INSUFFICIENT
    row.update(status=status, reasons=reasons)
    return row


def compare(baseline, candidate, thresholds=None):
    """The T09 comparison of two measurement sets (see the module text)."""
    # thresholds_from is idempotent, so normalized settings pass through.
    settings = thresholds_from(thresholds)
    base = {m["name"]: m for m in baseline["metrics"]}
    post = {m["name"]: m for m in candidate["metrics"]}
    rows = []
    for name in sorted(set(base) | set(post)):
        threshold = settings["metrics"].get(name, settings["default"])
        rows.append(_metric_row(name, base.get(name), post.get(name), threshold))
    mismatches = environment_mismatches(baseline["environment"], candidate["environment"],
                                        settings["compareFields"])
    notes = []
    sha_a, sha_b = baseline["environment"].get("gitSha"), candidate["environment"].get("gitSha")
    if sha_a and sha_a == sha_b:
        notes.append("baseline and post-change were recorded at the same revision")
    if not sha_a or not sha_b:
        notes.append("a revision is unknown; the comparison cannot be tied to commits")
    statuses = [r["status"] for r in rows]
    if FAILED in statuses or (mismatches and settings["strictEnvironment"]):
        verdict = FAIL
    elif any(s in (REGRESSED, INSUFFICIENT, MISSING) for s in statuses) or mismatches:
        verdict = WARN
    else:
        verdict = PASS
    counts = {s: statuses.count(s) for s in (IMPROVED, UNCHANGED, REGRESSED, FAILED,
                                             INSUFFICIENT, MISSING, ADDED)}
    return {"schemaVersion": SCHEMA_VERSION, "kind": RESULT_KIND, "verdict": verdict,
            "baseline": {"label": baseline["label"], "environment": baseline["environment"]},
            "candidate": {"label": candidate["label"], "environment": candidate["environment"]},
            "environmentMismatch": bool(mismatches), "mismatches": mismatches,
            "strictEnvironment": settings["strictEnvironment"], "counts": counts,
            "metrics": rows, "notes": notes}


def render(result):
    """Text lines of a comparison."""
    lines = ["verdict %s" % result["verdict"],
             "baseline %s at %s, candidate %s at %s"
             % (result["baseline"]["label"], result["baseline"]["environment"].get("gitSha")
                or "unknown", result["candidate"]["label"],
                result["candidate"]["environment"].get("gitSha") or "unknown")]
    for mismatch in result["mismatches"]:
        lines.append("environment mismatch %s: %s vs %s" % (mismatch["field"],
                                                            mismatch["baseline"],
                                                            mismatch["candidate"]))
    for row in result["metrics"]:
        if "baseline" in row and "candidate" in row and "delta" in row:
            stat = row["statistic"]
            lines.append("%s %s %s %s -> %s %s (%+.4g, %s) %s"
                         % (row["status"], row["name"], stat, row["baseline"][stat],
                            row["candidate"][stat], row["unit"], row["delta"],
                            "n/a" if row["deltaPct"] is None else "%+.2f%%" % row["deltaPct"],
                            "; ".join(row["reasons"])))
        else:
            lines.append("%s %s %s" % (row["status"], row["name"], "; ".join(row["reasons"])))
    lines += ["note %s" % note for note in result["notes"]]
    return lines
