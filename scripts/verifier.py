"""An independent runner that decides whether a Gradle check passed.

The verdict comes only from what this module observes: the exit code of a
command it ran itself, the result files that run wrote, and the revision it
tested. A claim made by anyone else, for example a worker saying "all tests
passed", is never an input to `verify`; `gate` compares such a claim with the
evidence and rejects it when they differ.

Verdicts are `passed`, `failed`, `blocked`, `skipped` and `unavailable`. Only
`passed` satisfies a required automatic gate. This module imports only the
standard library and starts at most one process, with no shell.
"""

from __future__ import annotations

import datetime
import hashlib
import json
import os
import platform
import re
import stat
import subprocess
import xml.etree.ElementTree as ET
from pathlib import Path

PASSED, FAILED, BLOCKED, SKIPPED, UNAVAILABLE = (
    "passed", "failed", "blocked", "skipped", "unavailable")
VERDICTS = (PASSED, FAILED, BLOCKED, SKIPPED, UNAVAILABLE)

# Failure classes. A class says why a verdict is not `passed`.
TASK_NOT_ALLOWED = "task-not-allowed"
STALE_REVISION = "stale-revision"
REVISION_MOVED = "revision-moved"
REVISION_UNKNOWN = "revision-unknown"
DIRTY_TREE = "dirty-tree"
NO_WRAPPER = "no-wrapper"
INFRASTRUCTURE = "infrastructure"
TIMEOUT = "timeout"
BUILD_FAILURE = "build-failure"
TEST_FAILURE = "test-failure"
NO_RESULTS = "no-results"
NO_TESTS = "no-tests"
ALL_SKIPPED = "all-skipped"
MALFORMED_RESULTS = "malformed-results"

# Tasks the runner will start. A project may pass its own patterns.
DEFAULT_ALLOWED_TASKS = (
    r"^(:[A-Za-z0-9_-]+)*:test[A-Za-z0-9]*UnitTest$",
    r"^(:[A-Za-z0-9_-]+)*:lint[A-Za-z0-9]*$",
    r"^(:[A-Za-z0-9_-]+)*:assemble[A-Za-z0-9]*$",
    r"^(:[A-Za-z0-9_-]+)*:connected[A-Za-z0-9]*AndroidTest$",
)
MAX_RESULT_BYTES = 20 * 1024 * 1024
RESULT_GLOB = "**/build/test-results/**/TEST-*.xml"
FORBIDDEN_XML = (b"<!DOCTYPE", b"<!ENTITY")


def task_allowed(task, patterns=DEFAULT_ALLOWED_TASKS):
    return isinstance(task, str) and any(re.match(p, task) for p in patterns)


# Result files

def _glob_regex(pattern):
    """Regex for a glob where `**/` spans directories and `*` stays in one name."""
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern.startswith("**", i):
            out.append(".*")
            i += 2
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"\Z")


def _scan(root, pattern):
    """(files, links): regular files and symlinks under `root` that match `pattern`.

    Symlinked directories are never entered, and a symlink is never followed, so
    nothing outside `root` is read, counted or removed.
    """
    root = Path(root)
    wanted = _glob_regex(pattern)
    real_root = os.path.realpath(root)
    files, links = [], []
    for here, dirs, names in os.walk(root, followlinks=False):
        dirs.sort()
        for name in sorted(dirs + names):
            full = os.path.join(here, name)
            rel = os.path.relpath(full, root).replace(os.sep, "/")
            if not wanted.match(rel):
                continue
            try:
                mode = os.lstat(full).st_mode
            except OSError:
                continue
            if stat.S_ISLNK(mode):
                links.append(Path(full))
            elif stat.S_ISREG(mode):
                if os.path.commonpath([real_root, os.path.realpath(full)]) == real_root:
                    files.append(Path(full))
    return files, links


def _snapshot(root, pattern):
    seen = {}
    for path in _scan(root, pattern)[0]:
        try:
            info = os.lstat(path)
        except OSError:
            continue
        seen[path] = (info.st_mtime_ns, info.st_size)
    return seen


def _remove_stale(root, pattern):
    """Delete earlier result files and result symlinks; a link's target is untouched."""
    files, links = _scan(root, pattern)
    for path in files + links:
        path.unlink()


def parse_junit(data):
    """(tests, failed, skipped) of one result file, or None when it is unusable."""
    if len(data) > MAX_RESULT_BYTES or any(t in data for t in FORBIDDEN_XML):
        return None
    try:
        tree = ET.fromstring(data)
    except ET.ParseError:
        return None
    if tree.tag not in ("testsuite", "testsuites"):
        return None
    cases = list(tree.iter("testcase"))
    failed = sum(1 for c in cases if c.find("failure") is not None
                 or c.find("error") is not None)
    skipped = sum(1 for c in cases if c.find("skipped") is not None)
    return len(cases), failed, skipped


def read_results(root, pattern, before):
    """Counts over the files that are new or changed since `before` (a snapshot).

    Returns a dict with `files`, `tests`, `failed`, `skipped`, `malformed` and
    `digest`, the hash of the names and contents of the counted files.
    """
    now = _snapshot(root, pattern)
    fresh = [p for p, key in now.items() if before.get(p) != key]
    out = {"files": len(fresh), "tests": 0, "failed": 0, "skipped": 0,
           "malformed": 0}
    digest = hashlib.sha256()
    for path in fresh:
        try:
            data = path.read_bytes()
        except OSError:
            out["malformed"] += 1
            continue
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(data).digest())
        counts = parse_junit(data)
        if counts is None:
            out["malformed"] += 1
            continue
        out["tests"] += counts[0]
        out["failed"] += counts[1]
        out["skipped"] += counts[2]
    out["digest"] = digest.hexdigest()
    return out


# Process and revision, replaceable in tests

def run_process(argv, cwd, timeout):
    """Run one command without a shell. Returns the exit code."""
    done = subprocess.run(argv, cwd=str(cwd), shell=False, check=False,
                          stdin=subprocess.DEVNULL, stdout=subprocess.DEVNULL,
                          stderr=subprocess.DEVNULL, timeout=timeout)
    return done.returncode


def git_revision(root):
    """(sha, dirty) of the checkout at `root`, or (None, False)."""
    def git(*args):
        done = subprocess.run(["git", "-C", str(root)] + list(args), shell=False,
                              check=False, stdin=subprocess.DEVNULL,
                              capture_output=True, text=True, timeout=30)
        return done.stdout.strip() if done.returncode == 0 else None
    try:
        sha = git("rev-parse", "HEAD")
        status = git("status", "--porcelain")
    except (OSError, subprocess.SubprocessError):
        return None, False
    if not sha or not re.fullmatch(r"[0-9a-f]{40}", sha) or status is None:
        return None, False
    return sha, bool(status)


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _environment(prefix):
    return {"platform": "%s-%s" % (platform.system() or "unknown",
                                   platform.machine() or "unknown"),
            "toolchain": "gradle-wrapper" + ("+prefix" if prefix else "")}


def _result(verdict, failure_class, evidence):
    return {"verdict": verdict, "failureClass": failure_class, "evidence": evidence}


def verify(root, task, criterion_id, expected_sha, *, timeout=1800, prefix=(),
           allowed=DEFAULT_ALLOWED_TASKS, allow_dirty=False, pattern=RESULT_GLOB,
           runner=run_process, revision=git_revision, clock=_now):
    """Run one allowed Gradle task and return its verdict and evidence.

    `expected_sha` is the revision the caller wants tested. A different head,
    or a head that moves while the task runs, is `blocked`.
    """
    root = Path(root)
    command = list(prefix) + ["./gradlew", str(task)]
    started = clock()
    record = {"criterionId": criterion_id, "command": " ".join(command),
              "environment": _environment(prefix), "startedAt": started,
              "finishedAt": started, "exitCode": -1, "executedTests": 0,
              "artifactSha256": hashlib.sha256(b"").hexdigest(),
              "revision": expected_sha, "verdict": BLOCKED}

    def done(verdict, failure_class, **changes):
        record.update(changes, verdict=verdict, finishedAt=clock())
        return _result(verdict, failure_class, record)

    if not task_allowed(task, allowed):
        return done(BLOCKED, TASK_NOT_ALLOWED)
    head, dirty = revision(root)
    if head is None:
        return done(UNAVAILABLE, REVISION_UNKNOWN)
    record["revision"] = head
    if head != expected_sha:
        return done(BLOCKED, STALE_REVISION)
    if dirty and not allow_dirty:
        return done(BLOCKED, DIRTY_TREE)
    wrapper = root / "gradlew"
    if not wrapper.is_file():
        return done(UNAVAILABLE, NO_WRAPPER)
    argv = list(prefix) + [str(wrapper), task]
    # Result files from an earlier run must not count, so remove them first. A
    # task that is then skipped as up to date writes nothing and fails as
    # `no-results` instead of passing on old files.
    try:
        _remove_stale(root, pattern)
    except OSError:
        return done(UNAVAILABLE, INFRASTRUCTURE)
    before = {}
    try:
        code = runner(argv, root, timeout)
    except subprocess.TimeoutExpired:
        return done(FAILED, TIMEOUT)
    except (OSError, ValueError):
        return done(UNAVAILABLE, INFRASTRUCTURE)
    results = read_results(root, pattern, before)
    executed = results["tests"] - results["skipped"]
    changes = {"exitCode": code, "executedTests": max(executed, 0),
               "artifactSha256": results["digest"]}
    after, _ = revision(root)
    if after != head:
        return done(BLOCKED, REVISION_MOVED, **changes)
    if results["malformed"]:
        return done(FAILED, MALFORMED_RESULTS, **changes)
    if code != 0:
        return done(FAILED, TEST_FAILURE if results["failed"] else BUILD_FAILURE,
                    **changes)
    if results["failed"]:
        return done(FAILED, TEST_FAILURE, **changes)
    if results["files"] == 0:
        return done(FAILED, NO_RESULTS, **changes)
    if results["tests"] == 0:
        return done(FAILED, NO_TESTS, **changes)
    if executed <= 0:
        return done(SKIPPED, ALL_SKIPPED, **changes)
    return done(PASSED, "", **changes)


def gate(evidence, expected_sha, claim=None):
    """Decide from evidence alone. Returns (accepted, reasons).

    `claim` is whatever a worker reported. It is compared, never trusted: a
    claim of success against evidence that is not a pass adds a reason.
    """
    reasons = []
    if not isinstance(evidence, dict):
        return False, ["evidence is missing"]
    if evidence.get("verdict") != PASSED:
        reasons.append("verdict is %s" % evidence.get("verdict"))
    if evidence.get("revision") != expected_sha:
        reasons.append("evidence is for another revision")
    exit_code, tests = evidence.get("exitCode"), evidence.get("executedTests")
    if not isinstance(exit_code, int) or isinstance(exit_code, bool) or exit_code != 0:
        reasons.append("exit code is not 0")
    if not isinstance(tests, int) or isinstance(tests, bool) or tests < 1:
        reasons.append("no test was executed")
    if claim is not None and str(claim.get("status", "")).lower() in (
            "passed", "pass", "success", "ok", "green") and reasons:
        reasons.append("claim of success contradicts the evidence")
    return not reasons, reasons


def render(result):
    return json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True)

