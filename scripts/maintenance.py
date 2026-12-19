"""Maintenance helpers: review provider mappings, version compatibility,
deprecation scans and regression isolation.

Everything works on plain data. Nothing contacts a provider, runs a build or
reads a file. Version compatibility is data supplied by the caller, taken from
the official release notes of the project's own toolchain, because those facts
change; this module only applies a table it is given. Only the standard
library is used.
"""

from __future__ import annotations

import re

CANONICAL_THREAD = ("id", "state", "file", "line", "body", "author")
THREAD_STATES = ("open", "resolved")


# Review provider mappings

def _pointer(document, path):
    current = document
    for raw in path.lstrip("/").split("/") if path else []:
        part = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current


def check_mapping(mapping):
    """Problems of a review mapping: every canonical field mapped, states mapped."""
    found = []
    fields = mapping.get("fields", {})
    for name in CANONICAL_THREAD:
        if name not in fields:
            found.append("field %s is not mapped" % name)
        elif not isinstance(fields[name], str) or not fields[name].startswith("/"):
            found.append("field %s needs a JSON Pointer" % name)
    states = mapping.get("states", {})
    if not states or not set(states.values()) <= set(THREAD_STATES):
        found.append("states must map provider values to open or resolved")
    return found


def normalize_thread(mapping, payload):
    """A canonical review thread from a provider payload, or raise ValueError.

    A state the mapping does not know is an error, never a guess.
    """
    problems = check_mapping(mapping)
    if problems:
        raise ValueError("mapping is not usable")
    out = {}
    for name in CANONICAL_THREAD:
        try:
            out[name] = _pointer(payload, mapping["fields"][name])
        except KeyError:
            raise ValueError("payload has no value for %s" % name) from None
    if out["state"] not in mapping["states"]:
        raise ValueError("payload state is not mapped")
    out["state"] = mapping["states"][out["state"]]
    if not isinstance(out["line"], int) or isinstance(out["line"], bool) or out["line"] < 1:
        raise ValueError("payload line is not a positive integer")
    return out


# Version compatibility

def _version(text):
    parts = re.findall(r"\d+", str(text))
    return tuple(int(p) for p in parts[:3]) + (0,) * (3 - len(parts[:3]))


def check_versions(versions, table):
    """Apply a compatibility table to a project's versions.

    `versions` has `agp`, `gradle`, `kotlin` and `jdk`. `table` is a list of
    rows with `agp` (a version prefix, such as "8.5"), `minGradle`, `minJdk` and
    optional `kotlinMin` and `kotlinMax`. Returns problems; an unknown AGP is a
    problem, not a pass.
    """
    rows = [r for r in table if str(versions.get("agp", "")).startswith(r["agp"])]
    if not rows:
        return ["the AGP version is not in the compatibility table"]
    row = max(rows, key=lambda r: len(r["agp"]))
    found = []
    if _version(versions.get("gradle")) < _version(row["minGradle"]):
        found.append("Gradle %s is older than the required %s" % (versions.get("gradle"), row["minGradle"]))
    if _version(versions.get("jdk")) < _version(row["minJdk"]):
        found.append("JDK %s is older than the required %s" % (versions.get("jdk"), row["minJdk"]))
    if "kotlinMin" in row and _version(versions.get("kotlin")) < _version(row["kotlinMin"]):
        found.append("Kotlin %s is older than the supported %s" % (versions.get("kotlin"), row["kotlinMin"]))
    if "kotlinMax" in row and _version(versions.get("kotlin")) > _version(row["kotlinMax"]):
        found.append("Kotlin %s is newer than the tested %s" % (versions.get("kotlin"), row["kotlinMax"]))
    return found


# Deprecation scan

DEFAULT_RULES = (
    {"id": "legacy-configuration", "pattern": r"^\s*(compile|testCompile|androidTestCompile)\s*[\(\"']",
     "message": "removed dependency configuration", "replacement": "implementation or testImplementation"},
    {"id": "jcenter", "pattern": r"\bjcenter\s*\(\s*\)", "message": "jcenter is no longer served",
     "replacement": "mavenCentral()"},
    {"id": "extensions-plugin", "pattern": r"kotlin-android-extensions|kotlin\(\"android\.extensions\"\)",
     "message": "synthetic view binding plugin was removed", "replacement": "view binding"},
)


def scan_deprecations(files, rules=DEFAULT_RULES):
    """Findings in build files: `files` maps a path to its text.

    Returns `[{path, line, rule, message, replacement}]` sorted by path and
    line. Text in a comment line is ignored.
    """
    found = []
    for path in sorted(files):
        for number, line in enumerate(files[path].splitlines(), 1):
            if line.lstrip().startswith(("//", "#", "*", "/*")):
                continue
            for rule in rules:
                if re.search(rule["pattern"], line):
                    found.append({"path": path, "line": number, "rule": rule["id"],
                                  "message": rule["message"], "replacement": rule["replacement"]})
    return found


# Regression isolation

def bisect(commits, passes):
    """Find the first commit at which `passes(commit)` is false.

    `commits` runs from oldest to newest. The oldest must pass and the newest
    must fail, or there is no regression to isolate. Assumes the history changes
    from passing to failing once. Returns a dict with `status` (`found`,
    `not-a-regression`, `no-good-baseline` or `empty`), the `culprit`, and how
    many checks were run.
    """
    if not commits:
        return {"status": "empty", "culprit": None, "checks": 0}
    checks = 0

    def check(commit):
        nonlocal checks
        checks += 1
        return bool(passes(commit))

    if not check(commits[0]):
        return {"status": "no-good-baseline", "culprit": None, "checks": checks}
    if check(commits[-1]):
        return {"status": "not-a-regression", "culprit": None, "checks": checks}
    low, high = 0, len(commits) - 1  # commits[low] passes, commits[high] fails
    while high - low > 1:
        middle = (low + high) // 2
        if check(commits[middle]):
            low = middle
        else:
            high = middle
    return {"status": "found", "culprit": commits[high], "checks": checks}


def route_repair(culprit_files, owners, default="lead"):
    """Owners of the files a culprit commit changed, most specific path first."""
    found = []
    for path in culprit_files:
        best = max((p for p in owners if path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/")),
                   key=len, default=None)
        found.append(owners[best] if best else default)
    return sorted(set(found)) or [default]
