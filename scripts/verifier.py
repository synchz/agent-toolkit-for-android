"""An independent runner that decides whether a Gradle check passed.

The verdict comes only from what this module observes: the exit code of a
command it ran itself, the result files that run wrote, and the revision it
tested. An assemble or lint task writes no result files and is judged on
its exit code. A claim made by anyone else, for example a worker saying "all tests
passed", is never an input to `verify`; `gate` compares such a claim with the
evidence and rejects it when they differ.

Verdicts are `passed`, `failed`, `blocked`, `skipped` and `unavailable`. Only
`passed` satisfies a required automatic gate. This module imports only the
standard library, `gitenv` and `evidencecheck`. Every evidence record it returns
is sealed with `evidenceSha256`; `verify_signature` checks that seal and `gate`
applies the shared acceptance rules of `evidencecheck`. It starts one check process, with no shell, and
reads the revision with git commands isolated through `gitenv`.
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

import evidencecheck
import gitenv

PASSED, FAILED, BLOCKED, SKIPPED, UNAVAILABLE = (
    "passed", "failed", "blocked", "skipped", "unavailable")
VERDICTS = (PASSED, FAILED, BLOCKED, SKIPPED, UNAVAILABLE)

# Failure classes. A class says why a verdict is not `passed`.
TASK_NOT_ALLOWED = "task-not-allowed"
RESULT_GLOB_NOT_ALLOWED = "result-glob-not-allowed"
STALE_REVISION = "stale-revision"
REVISION_MOVED = "revision-moved"
REVISION_UNKNOWN = "revision-unknown"
DIRTY_TREE = "dirty-tree"
TREE_CHANGED = "tree-changed"
NO_WRAPPER = "no-wrapper"
INFRASTRUCTURE = "infrastructure"
TIMEOUT = "timeout"
BUILD_FAILURE = "build-failure"
TEST_FAILURE = "test-failure"
NO_RESULTS = "no-results"
NO_TESTS = "no-tests"
ALL_SKIPPED = "all-skipped"
MALFORMED_RESULTS = "malformed-results"

# Tasks the runner will start. A project may pass its own patterns. The
# second pattern is the `test` task of a pure JVM module (`java-library` or
# Kotlin JVM): `test`, `:test`, `:core:domain:test`; a name that only starts
# with `test`, such as `testClasses` or `testFixturesJar`, does not match.
DEFAULT_ALLOWED_TASKS = (
    r"^(:[A-Za-z0-9_-]+)*:test[A-Za-z0-9]*UnitTest$",
    r"^(?:(?::[A-Za-z0-9_-]+)*:)?test$",
    r"^(:[A-Za-z0-9_-]+)*:lint[A-Za-z0-9]*$",
    r"^(:[A-Za-z0-9_-]+)*:assemble[A-Za-z0-9]*$",
    r"^(:[A-Za-z0-9_-]+)*:connected[A-Za-z0-9]*AndroidTest$",
)
MAX_RESULT_BYTES = 20 * 1024 * 1024
RESULT_GLOB = "**/build/test-results/**/TEST-*.xml"
FORBIDDEN_XML = (b"<!DOCTYPE", b"<!ENTITY")
# Directories the result search never enters and nothing is ever removed from.
SKIPPED_DIRS = (".git", ".gradle")
# Result files live under a Gradle build directory; nothing else is removed.
BUILD_DIR = "build"
# Outputs of an assemble or lint task that `artifactSha256` covers when they
# are present: APKs and lint reports. They are read, never removed.
BUILD_OUTPUT_GLOBS = ("**/build/outputs/apk/**/*.apk", "**/build/reports/lint*",
                      "**/build/reports/lint*/**")


# A task path: Gradle project and task names joined by `:`, never an option.
# Whitespace, a line break, shell text or a leading `-` is refused whatever
# the patterns say.
TASK_PATH = re.compile(r"[A-Za-z0-9_:][A-Za-z0-9_:-]*")


def task_allowed(task, patterns=DEFAULT_ALLOWED_TASKS):
    return isinstance(task, str) and TASK_PATH.fullmatch(task) is not None \
        and any(re.match(p, task) for p in patterns)


# Result files

def result_glob_problem(pattern):
    """Why `pattern` cannot be used to find result files, or None.

    Stale result files that match are deleted, so a pattern must stay inside a
    Gradle build directory: it is relative, has no `..` or `\\`, holds a
    literal `build` directory segment, never names `.git` or `.gradle`, and
    its file-name segment is not only wildcards (such as `*` or `**`).
    """
    if not isinstance(pattern, str) or not pattern:
        return "result glob must be a non empty string"
    if pattern.startswith("/") or re.match(r"^[A-Za-z]:", pattern) or "\\" in pattern:
        return "result glob must be a relative path with /"
    parts = pattern.split("/")
    if ".." in parts or "." in parts or "" in parts:
        return "result glob must not hold empty, . or .. segments"
    if any(part in SKIPPED_DIRS for part in parts):
        return "result glob must not name .git or .gradle"
    if BUILD_DIR not in parts[:-1]:
        return "result glob must hold a build/ directory segment"
    if not parts[-1].strip("*?"):
        return "result glob must name result files, not every file"
    return None


def _removable(rel):
    """Whether a matched path (relative, with "/") may be deleted as stale."""
    parts = rel.split("/")
    return BUILD_DIR in parts[:-1] and not any(p in SKIPPED_DIRS for p in parts)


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
    nothing outside `root` is read, counted or removed. A `.git` or `.gradle`
    entry, file or directory, is skipped at any depth with everything below it.
    """
    root = Path(root)
    wanted = _glob_regex(pattern)
    real_root = os.path.realpath(root)
    files, links = [], []
    for here, dirs, names in os.walk(root, followlinks=False):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)
        names = [n for n in names if n not in SKIPPED_DIRS]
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


def _remove_stale(root, pattern, tracked=(), removed=None):
    """Delete earlier result files and result symlinks; a link's target is untouched.

    A path in `tracked` (relative to `root`, with "/") is under version
    control and is never deleted. Returns those skipped paths, sorted. Only a
    path with a `build` directory segment, and none inside `.git` or
    `.gradle`, is ever deleted, whatever `pattern` matches. Each deleted path
    is appended to `removed` when it is a list, as soon as it is deleted, so
    a caller still knows what was deleted when a later deletion fails.
    """
    root = Path(root)
    files, links = _scan(root, pattern)
    keep = set(tracked)
    skipped = []
    for path in files + links:
        rel = path.relative_to(root).as_posix()
        if not _removable(rel):
            continue
        if rel in keep:
            skipped.append(rel)
            continue
        path.unlink()
        if removed is not None:
            removed.append(rel)
    return sorted(skipped)


def parse_junit(data):
    """(tests, failed, skipped) of one result file, or None when it is unusable."""
    if len(data) > MAX_RESULT_BYTES or any(t in data for t in FORBIDDEN_XML):
        return None
    try:
        # DOCTYPE and ENTITY declarations are refused above.
        tree = ET.fromstring(data)  # nosec B314
    except ET.ParseError:
        return None
    if tree.tag not in ("testsuite", "testsuites"):
        return None
    cases = list(tree.iter("testcase"))
    failed = sum(1 for c in cases if c.find("failure") is not None
                 or c.find("error") is not None)
    skipped = sum(1 for c in cases if c.find("skipped") is not None)
    return len(cases), failed, skipped


def build_outputs_digest(root, patterns=BUILD_OUTPUT_GLOBS):
    """The hash of the names and contents of the build outputs present now.

    A task that Gradle reports as up to date rewrites nothing, so every
    matching output is counted, whether this run wrote it or not. With no
    output the hash is that of empty input.
    """
    root = Path(root)
    found = set()
    for pattern in patterns:
        found.update(_scan(root, pattern)[0])
    digest = hashlib.sha256()
    for path in sorted(found, key=lambda p: p.relative_to(root).as_posix()):
        try:
            data = _file_digest(path)
        except OSError:
            continue
        digest.update(path.relative_to(root).as_posix().encode("utf-8") + b"\0")
        digest.update(data.encode("ascii"))
    return digest.hexdigest()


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
        done = gitenv.run(root, *args, capture_output=True, text=True, timeout=30)
        return done.stdout.strip() if done.returncode == 0 else None
    try:
        sha = git("rev-parse", "HEAD")
        status = git("status", "--porcelain")
    except (OSError, subprocess.SubprocessError):
        return None, False
    if not sha or not re.fullmatch(r"[0-9a-f]{40}", sha) or status is None:
        return None, False
    return sha, bool(status)


def _file_digest(path):
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        return "missing"
    if stat.S_ISLNK(info.st_mode):
        return "link:" + hashlib.sha256(os.fsencode(os.readlink(path))).hexdigest()
    if not stat.S_ISREG(info.st_mode):
        return "other"
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def tracked_state(root):
    """The state of the tracked files under `root`, or None when git cannot tell.

    A dict with `head`, `status` (`git status --porcelain` without untracked
    files) and `files`, mapping each tracked path, relative to `root`, to a
    hash of what is on disk. Two equal states mean no tracked file changed.
    """
    def git(*args):
        done = gitenv.run(root, *args, capture_output=True, timeout=120)
        if done.returncode != 0:
            raise OSError("git %s failed" % args[0])
        return done.stdout
    try:
        head = git("rev-parse", "HEAD").decode("ascii").strip()
        status = os.fsdecode(git("status", "--porcelain", "-z", "--untracked-files=no"))
        names = [os.fsdecode(n) for n in git("ls-files", "-z").split(b"\0") if n]
        files = {name: _file_digest(Path(root) / name) for name in sorted(set(names))}
    except (OSError, ValueError, subprocess.SubprocessError):
        return None
    return {"head": head, "status": status, "files": files}


def state_digest(state):
    text = json.dumps(state, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def _now():
    return datetime.datetime.now(datetime.timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _environment(prefix):
    return {"platform": "%s-%s" % (platform.system() or "unknown",
                                   platform.machine() or "unknown"),
            "toolchain": "gradle-wrapper" + ("+prefix" if prefix else "")}


def _result(verdict, failure_class, evidence, executed=False, removed=()):
    return {"verdict": verdict, "failureClass": failure_class, "executed": executed,
            "removedStaleResults": sorted(removed),
            "evidence": evidencecheck.seal(evidence)}


# The adapter a review or gate calls before it trusts a record.
verify_signature = evidencecheck.verify_signature


def verify(root, task, criterion_id, expected_sha, *, timeout=1800, prefix=(),
           allowed=DEFAULT_ALLOWED_TASKS, allow_dirty=False, pattern=RESULT_GLOB,
           runner=run_process, revision=git_revision, tree=tracked_state, clock=_now):
    """Run one allowed Gradle task and return its verdict and evidence.

    `expected_sha` is the revision the caller wants tested. A different head,
    or a head that moves while the task runs, is `blocked`. So is a run during
    which a tracked file changed (`tree-changed`): `tree(root)` is read before
    and after the task, and both digests are kept in the evidence as
    `trackedState`. Stale result files that are tracked are not removed; they
    are listed in `skippedTrackedResults`. A `pattern` refused by
    `result_glob_problem` is `blocked` as `result-glob-not-allowed` and nothing
    is removed or run.

    An assemble or lint task (`evidencecheck.is_build_task`) writes no test
    results. Its record carries `taskKind: "build"` and it is judged on its
    exit code alone: 0 is `passed`, anything else `build-failure`. No result
    file is removed or read for it, and `artifactSha256` covers the APKs and
    lint reports present after the run. Revision, tree, wrapper, timeout and
    infrastructure checks are the same as for a test task.

    The result's `executed` is True only when the Gradle process ran (it
    exited or timed out). A refusal before the run (a task, revision, dirty
    tree, wrapper or infrastructure check) is `executed: False`; `exitCode`
    alone cannot tell, since it stays -1 both then and after a timeout.

    `removedStaleResults` lists the stale result files (relative to `root`)
    deleted before the run. It is tracked apart from `executed`: when the
    launch fails after the cleanup, nothing ran but those files are gone.
    """
    # Resolved, so the wrapper is run by path: `Path(".") / "gradlew"` is the
    # bare name `gradlew`, which a process launcher looks up on PATH instead.
    root = Path(root).resolve()
    command = list(prefix) + ["./gradlew", str(task)]
    started = clock()
    record = {"criterionId": criterion_id, "command": " ".join(command),
              "environment": _environment(prefix), "startedAt": started,
              "finishedAt": started, "exitCode": -1, "executedTests": 0,
              "artifactSha256": hashlib.sha256(b"").hexdigest(),
              "revision": expected_sha, "verdict": BLOCKED,
              "trackedState": {"before": "", "after": ""},
              "skippedTrackedResults": []}

    ran = []
    removed = []

    def done(verdict, failure_class, **changes):
        record.update(changes, verdict=verdict, finishedAt=clock())
        return _result(verdict, failure_class, record, executed=bool(ran), removed=removed)

    if not task_allowed(task, allowed):
        return done(BLOCKED, TASK_NOT_ALLOWED)
    build = evidencecheck.is_build_task(task)
    if build:
        record["taskKind"] = evidencecheck.BUILD_KIND
    if result_glob_problem(pattern):
        return done(BLOCKED, RESULT_GLOB_NOT_ALLOWED)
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
    state_before = tree(root)
    if state_before is None:
        return done(UNAVAILABLE, INFRASTRUCTURE)
    # Result files from an earlier run must not count, so remove them first. A
    # task that is then skipped as up to date writes nothing and fails as
    # `no-results` instead of passing on old files. A tracked file is never
    # removed; the snapshot below keeps it from counting unless it is rewritten.
    # A build or lint task writes no result files, so none are removed or read.
    if not build:
        try:
            skipped = _remove_stale(root, pattern, state_before["files"], removed)
        except OSError:
            return done(UNAVAILABLE, INFRASTRUCTURE)
        record["skippedTrackedResults"] = skipped
        before = _snapshot(root, pattern)
    try:
        code = runner(argv, root, timeout)
    except subprocess.TimeoutExpired:
        ran.append(True)
        return done(FAILED, TIMEOUT)
    except (OSError, ValueError):
        return done(UNAVAILABLE, INFRASTRUCTURE)
    ran.append(True)
    if build:
        results = {"files": 0, "tests": 0, "failed": 0, "skipped": 0, "malformed": 0,
                   "digest": build_outputs_digest(root)}
    else:
        results = read_results(root, pattern, before)
    executed = results["tests"] - results["skipped"]
    state_after = tree(root)
    changes = {"exitCode": code, "executedTests": max(executed, 0),
               "artifactSha256": results["digest"],
               "trackedState": {"before": state_digest(state_before),
                                "after": "" if state_after is None
                                else state_digest(state_after)}}
    after, _ = revision(root)
    if after != head:
        return done(BLOCKED, REVISION_MOVED, **changes)
    if state_after != state_before:
        return done(BLOCKED, TREE_CHANGED, **changes)
    if build:
        if code != 0:
            return done(FAILED, BUILD_FAILURE, **changes)
        return done(PASSED, "", **changes)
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

    The rules are `evidencecheck.acceptance_problems`, the same ones the
    review bundle applies: the record's seal must be intact, and it must be a
    pass at `expected_sha` with an unchanged tracked-file state.

    `claim` is whatever a worker reported. It is compared, never trusted: a
    claim of success against evidence that is not a pass adds a reason.
    """
    if not isinstance(evidence, dict):
        return False, ["evidence is missing"]
    reasons = evidencecheck.acceptance_problems(evidence, expected_sha)
    if claim is not None and not isinstance(claim, dict):
        return False, reasons + ["claim is not an object"]
    if claim is not None and str(claim.get("status", "")).lower() in (
            "passed", "pass", "success", "ok", "green") and reasons:
        reasons.append("claim of success contradicts the evidence")
    return not reasons, reasons


def render(result):
    return json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True)

