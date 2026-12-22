"""A device, privacy and performance gate that never passes on missing proof.

`evaluate` judges a capability matrix against the evidence collected for one
revision. A mandatory row with no acceptable evidence is `blocked`, never
`passed`, and a mandatory hardware row needs real-device evidence: an emulator
cannot stand in for it. `scan_manifest` and `scan_text` find common privacy
problems in a manifest and in logs, and `compare_perf` compares measurements
with a baseline and says `pending` when there are too few samples. Only the
standard library is used and nothing is read from disk.
"""

from __future__ import annotations

import re
import statistics
import xml.etree.ElementTree as ET

PASSED, FAILED, BLOCKED, PENDING = "passed", "failed", "blocked", "pending"
MANDATORY_HARDWARE, MANDATORY, OPTIONAL = "mandatory-hardware", "mandatory", "optional"
REQUIREMENTS = (MANDATORY_HARDWARE, MANDATORY, OPTIONAL)
KINDS = ("unit", "emulator", "real-device")
ANDROID_NS = "{http://schemas.android.com/apk/res/android}"


# Matrix

def check_matrix(matrix):
    """Shape problems of a matrix: rows with an id, a requirement and API levels."""
    found, seen = [], set()
    for row in matrix:
        id_ = row.get("id")
        if not id_ or id_ in seen:
            found.append("row needs a unique id: %r" % (id_,))
        seen.add(id_)
        if row.get("requirement") not in REQUIREMENTS:
            found.append("row %s has an unknown requirement" % id_)
        if not all(isinstance(a, int) and not isinstance(a, bool) for a in row.get("apiLevels", [])):
            found.append("row %s has a non integer API level" % id_)
    return found


def _acceptable(row, record):
    allowed = ("real-device",) if row["requirement"] == MANDATORY_HARDWARE else KINDS
    return record.get("kind") in allowed


def evaluate(matrix, evidence, revision):
    """Judge every row for one revision.

    A row is `passed` when every required API level (or, with none listed, the
    row as a whole) has passed evidence of an acceptable kind at `revision`. It
    is `failed` when acceptable evidence at the revision failed. Otherwise a
    mandatory row is `blocked` and an optional row `pending`. Skipped, blocked
    and unavailable evidence never counts as a pass. The matrix passes only when
    every mandatory row passed; a matrix with no mandatory row is `blocked`,
    with the cause in `overallReason`.
    """
    rows, reasons = {}, {}
    for row in matrix:
        records = [e for e in evidence if e.get("rowId") == row["id"]
                   and e.get("revision") == revision and _acceptable(row, e)]
        stale = [e for e in evidence if e.get("rowId") == row["id"]
                 and e.get("revision") != revision]
        levels = row.get("apiLevels") or [None]
        verdict, why = PASSED, ""
        for level in levels:
            subset = [e for e in records if level is None or e.get("api") == level]
            if any(e.get("verdict") == "failed" for e in subset):
                verdict, why = FAILED, "failed evidence%s" % ("" if level is None else " on API %d" % level)
                break
            if not any(e.get("verdict") == "passed" for e in subset):
                verdict = BLOCKED if row["requirement"] != OPTIONAL else PENDING
                why = "no passing evidence%s" % ("" if level is None else " for API %d" % level)
                if row["requirement"] == MANDATORY_HARDWARE:
                    why += " from a real device"
                if stale:
                    why += " (evidence exists for another revision)"
                break
        rows[row["id"]] = verdict
        reasons[row["id"]] = why
    mandatory = [r["id"] for r in matrix if r["requirement"] != OPTIONAL]
    states = [rows[i] for i in mandatory]
    overall = FAILED if FAILED in states else BLOCKED if BLOCKED in states else PASSED
    overall_reason = ""
    if not mandatory:
        overall, overall_reason = BLOCKED, "the matrix has no mandatory rows"
    return {"overall": overall, "overallReason": overall_reason, "rows": rows,
            "reasons": reasons}


# Privacy

DANGEROUS = ("CAMERA", "RECORD_AUDIO", "ACCESS_FINE_LOCATION", "ACCESS_BACKGROUND_LOCATION",
             "READ_CONTACTS", "READ_SMS", "READ_CALL_LOG", "READ_MEDIA_IMAGES", "BLUETOOTH_SCAN")
COMPONENTS = ("activity", "service", "receiver", "provider")


def scan_manifest(text, justified_permissions=()):
    """Findings in a manifest: `[{severity, kind, name}]`, sorted. Never raises on bad XML."""
    # A manifest never needs a DTD; refusing one keeps entity expansion out.
    if any(token in text for token in ("<!DOCTYPE", "<!ENTITY")):
        return [{"severity": "error", "kind": "unreadable-manifest", "name": ""}]
    try:
        root = ET.fromstring(text)  # nosec B314
    except ET.ParseError:
        return [{"severity": "error", "kind": "unreadable-manifest", "name": ""}]
    found = []
    for perm in root.iter("uses-permission"):
        name = perm.get(ANDROID_NS + "name", "")
        short = name.rsplit(".", 1)[-1]
        if short in DANGEROUS and short not in set(justified_permissions):
            found.append({"severity": "warning", "kind": "unjustified-permission", "name": short})
    app = root.find("application")
    if app is not None:
        for attr, kind in (("usesCleartextTraffic", "cleartext-traffic"),
                           ("debuggable", "debuggable"), ("allowBackup", "backup-enabled")):
            if app.get(ANDROID_NS + attr) == "true":
                found.append({"severity": "error" if attr == "debuggable" else "warning",
                              "kind": kind, "name": "application"})
        for tag in COMPONENTS:
            for node in app.iter(tag):
                name = node.get(ANDROID_NS + "name", "?")
                exported = node.get(ANDROID_NS + "exported")
                has_filter = node.find("intent-filter") is not None
                launcher = any(c.get(ANDROID_NS + "name") == "android.intent.category.LAUNCHER"
                               for c in node.iter("category"))
                if exported is None and has_filter:
                    found.append({"severity": "error", "kind": "exported-not-declared", "name": name})
                elif exported == "true" and not launcher and not node.get(ANDROID_NS + "permission"):
                    found.append({"severity": "warning", "kind": "exported-without-permission",
                                  "name": name})
    return sorted(found, key=lambda f: (f["kind"], f["name"]))


PATTERNS = (
    ("email", re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9.-]+\.[A-Za-z]{2,}")),
    ("bearer-token", re.compile(r"(?i)bearer\s+[A-Za-z0-9._~+/=-]{12,}")),
    ("api-key", re.compile(r"(?i)(?:api[_-]?key|secret|token|password)\s*[=:]\s*\S{6,}")),
    ("long-secret", re.compile(r"\b[A-Za-z0-9+/_-]{32,}={0,2}\b")),
    ("phone", re.compile(r"\+?\d[\d ()-]{8,}\d")),
)


def scan_text(text):
    """Leaks in a log or report: `[{kind, line}]`. The matched text is never returned."""
    found = []
    for number, line in enumerate(text.splitlines(), 1):
        for kind, pattern in PATTERNS:
            if pattern.search(line):
                found.append({"kind": kind, "line": number})
    return found


def check_redactor(redact, samples):
    """Run a consumer's redaction function over sample secrets.

    Returns the kinds of leak that remain. Empty means every sample was cleaned.
    """
    left = []
    for sample in samples:
        left += [f["kind"] for f in scan_text(redact(sample))]
    return sorted(set(left))


# Performance

def compare_perf(baseline, candidate, max_regression_pct=10.0, min_samples=10,
                 lower_is_better=True):
    """Compare two sample lists by median.

    Fewer than `min_samples` in either list is `pending`: too little data to
    decide. A worse median by more than `max_regression_pct` percent is `failed`.
    """
    if len(baseline) < min_samples or len(candidate) < min_samples:
        return {"verdict": PENDING, "reason": "fewer than %d samples" % min_samples}
    if not all(isinstance(v, (int, float)) and not isinstance(v, bool) for v in baseline + candidate):
        return {"verdict": FAILED, "reason": "samples are not numbers"}
    before, after = statistics.median(baseline), statistics.median(candidate)
    if before == 0:
        return {"verdict": PENDING, "reason": "baseline median is zero"}
    change = (after - before) / abs(before) * 100.0
    worse = change if lower_is_better else -change
    return {"verdict": FAILED if worse > max_regression_pct else PASSED,
            "baselineMedian": before, "candidateMedian": after,
            "changePct": round(change, 2),
            "reason": "" if worse <= max_regression_pct else "median is %.1f%% worse" % worse}


MANUAL_CHECKS = {
    "talkback": "screen reader walkthrough of the main flows",
    "large-text": "visual check at the largest font scale",
    "rtl": "visual check in a right to left locale",
    "contrast": "contrast check of custom colors",
}


def manual_checks_required(covered):
    """Manual accessibility checks that no automatic evidence covers."""
    return {k: v for k, v in MANUAL_CHECKS.items() if k not in set(covered)}
