"""Run one task in an isolated checkout and return a patch with evidence.

The model sits behind `proposer`, a function that returns a unified diff for a
task packet. Checking is a second function, `verify`, that decides a verdict
from the checkout it is given. Neither is imported here, so a different model
runtime or verifier can be used and tests can pass fakes.

For each attempt the worker:

1. adds a detached git worktree at the base revision, so the caller's checkout
   is never touched;
2. applies the proposed patch there and refuses it when it changes a path
   outside the task's allowed paths, a protected path (the defaults in
   `DEFAULT_PROTECTED_PATHS` plus the task's own), a symbolic link, a
   submodule or too many files;
3. commits the result and asks `verify` about that commit; evidence for any
   other revision is refused;
4. on a failure resets the worktree and tries again with the failure class as
   feedback, up to `max_repairs` more times, and stops early when two attempts
   fail with the same fingerprint.

Only local git commands run, each through `gitenv`: no system or global git
configuration, no hook of the repository and no inherited `GIT_*` variable.
The commit uses the fixed `DEFAULT_IDENTITY`. Nothing is pushed.
"""

from __future__ import annotations

import fnmatch
import hashlib
import os
import posixpath
import re
import shutil
import subprocess
import tempfile

import gitenv

GIT_TIMEOUT = 120
MAX_FILES = 200
MAX_PATCH_BYTES = 1024 * 1024
DEFAULT_IDENTITY = {"GIT_AUTHOR_NAME": "worker", "GIT_AUTHOR_EMAIL": "worker@localhost.invalid",
                    "GIT_COMMITTER_NAME": "worker", "GIT_COMMITTER_EMAIL": "worker@localhost.invalid"}

VERIFIED, FAILED = "verified", "failed"

# Build and CI files a task may never change, whatever its own protectedPaths
# say. A pattern ending in "/" is a directory at the repository root; a pattern
# without "/" and with a wildcard matches a file name in any directory; "**/"
# matches any number of directories. Anything else is a path from the root.
DEFAULT_PROTECTED_PATHS = ("gradlew", "gradlew.bat", "*.gradle*", "gradle/",
                           "**/gradle.properties", "**/libs.versions.toml",
                           "buildSrc/", "build-logic/", ".github/")


class GitError(Exception):
    """A git command failed. The message holds no path."""


def _git(cwd, *args, data=None, check=True):
    # Only a commit needs an identity, and then always the fixed one.
    identity = DEFAULT_IDENTITY if args[:1] == ("commit",) else None
    extra = {} if data is None else {"input": data}
    done = gitenv.run(cwd, *args, identity=identity, capture_output=True, text=True,
                      timeout=GIT_TIMEOUT, **extra)
    if check and done.returncode != 0:
        raise GitError("git %s failed" % (args[0] if args else ""))
    return done


def _inside(path, prefixes):
    return any(path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/") for p in prefixes)


def _glob(pattern):
    """Regex for a path pattern: `**/` spans directories, `*` and `?` stay in one name.

    A match also covers everything below the matched path.
    """
    out, i = [], 0
    while i < len(pattern):
        if pattern.startswith("**/", i):
            out.append("(?:.*/)?")
            i += 3
        elif pattern[i] == "*":
            out.append("[^/]*")
            i += 1
        elif pattern[i] == "?":
            out.append("[^/]")
            i += 1
        else:
            out.append(re.escape(pattern[i]))
            i += 1
    return re.compile("".join(out) + r"(?:/.*)?\Z")


def is_protected(path, patterns):
    """Whether `path` (relative, with "/") matches one of `patterns`."""
    for pattern in patterns:
        bare = pattern.rstrip("/")
        if not any(c in bare for c in "*?["):
            if _inside(path, [bare]):
                return True
        elif "/" not in bare:
            if any(fnmatch.fnmatchcase(part, bare) for part in path.split("/")):
                return True
        elif _glob(bare).match(path):
            return True
    return False


def protected_paths(task):
    """The defaults followed by the task's own protected paths.

    A task can add to the defaults but never remove one.
    """
    own = [p for p in task.get("protectedPaths") or [] if p not in DEFAULT_PROTECTED_PATHS]
    return list(DEFAULT_PROTECTED_PATHS) + own


def _bad_path(path):
    return (not path or path.startswith("/") or "\\" in path
            or ".." in path.split("/") or posixpath.normpath(path).startswith(".."))


def scope_problems(worktree, base_sha, allowed, protected):
    """Problems with what the worktree changed since `base_sha`. Empty means fine."""
    _git(worktree, "add", "-A")
    raw = _git(worktree, "diff", "--cached", "--raw", "-z", "--no-renames", "--no-ext-diff",
               base_sha).stdout
    parts = raw.split("\0")
    found = []
    changed = 0
    index = 0
    while index + 1 < len(parts):
        meta, path = parts[index], parts[index + 1]
        index += 2
        if not meta.startswith(":"):
            continue
        changed += 1
        modes = meta[1:].split()[:2]
        if _bad_path(path):
            found.append("unusable path")
        elif not _inside(path, allowed):
            found.append("outside the allowed paths: %s" % path)
        elif is_protected(path, protected):
            found.append("protected path: %s" % path)
        if any(m in ("120000", "160000") for m in modes):
            found.append("link or submodule: %s" % path)
    if changed == 0:
        found.append("the patch changes nothing")
    if changed > MAX_FILES:
        found.append("the patch changes too many files")
    return sorted(set(found))


def fingerprint(result):
    evidence = result.get("evidence") or {}
    text = "|".join(str(x) for x in (result.get("verdict"), result.get("failureClass"),
                                     evidence.get("exitCode"), evidence.get("artifactSha256")))
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def _attempt(worktree, base_sha, task, proposer, verify, feedback):
    """One attempt. Returns (record, patch, evidence)."""
    record = {"status": "rejected", "reason": "", "fingerprint": ""}
    try:
        patch = proposer(task, feedback)
    except Exception as exc:  # noqa: BLE001 - the model runtime is outside this module
        record["reason"] = "worker error (%s)" % exc.__class__.__name__
        return record, None, None
    if not isinstance(patch, str) or not patch.strip():
        record["reason"] = "no patch proposed"
        return record, None, None
    if len(patch.encode("utf-8")) > MAX_PATCH_BYTES:
        record["reason"] = "patch is too large"
        return record, None, None
    if not patch.endswith("\n"):
        patch += "\n"
    if _git(worktree, "apply", "--index", "--whitespace=nowarn", "-", data=patch,
            check=False).returncode != 0:
        record["reason"] = "patch does not apply"
        return record, None, None
    problems = scope_problems(worktree, base_sha, task["allowedPaths"],
                              protected_paths(task))
    if problems:
        record["reason"] = "; ".join(problems)
        return record, None, None
    _git(worktree, "commit", "-q", "-m", "Task %s" % task["id"])
    head = _git(worktree, "rev-parse", "HEAD").stdout.strip()
    result = verify(worktree, head)
    evidence = result.get("evidence") or {}
    record.update(head=head, verdict=result.get("verdict"),
                  failureClass=result.get("failureClass", ""),
                  fingerprint=fingerprint(result))
    if evidence.get("revision") != head:
        record.update(status="failed", reason="evidence is for another revision")
        return record, patch, None
    if result.get("verdict") != "passed":
        record.update(status="failed", reason="verdict %s (%s)" % (
            result.get("verdict"), result.get("failureClass") or "no class"))
        return record, patch, evidence
    record["status"] = "passed"
    return record, patch, evidence


def run_task(repo, base_sha, task, proposer, verify, max_repairs=2, workroot=None):
    """Work on one task and return an outcome.

    `task` has `id` and `allowedPaths`, and may have `protectedPaths`, which
    add to `DEFAULT_PROTECTED_PATHS`.
    The outcome has `status` (`verified` or `failed`), the `attempts` made, and
    for a verified outcome the `patch`, `head` and `evidence`.
    """
    outcome = {"status": FAILED, "taskId": task["id"], "attempts": [],
               "reason": "", "patch": "", "head": "", "evidence": None}
    holder = tempfile.mkdtemp(prefix="aat-worker-", dir=workroot)
    worktree = os.path.join(holder, "checkout")
    try:
        _git(repo, "worktree", "add", "--detach", "-q", worktree, base_sha)
        feedback = None
        previous = None
        for number in range(1, max_repairs + 2):
            record, patch, evidence = _attempt(worktree, base_sha, task, proposer,
                                               verify, feedback)
            record["attempt"] = number
            outcome["attempts"].append(record)
            if record["status"] == "passed":
                outcome.update(status=VERIFIED, patch=_patch_of(worktree, base_sha),
                               head=record["head"], evidence=evidence, reason="")
                break
            outcome["reason"] = record["reason"]
            if record["fingerprint"] and record["fingerprint"] == previous:
                outcome["reason"] = "no progress: the same failure twice"
                break
            previous = record["fingerprint"] or previous
            feedback = {"attempt": number, "reason": record["reason"],
                        "failureClass": record.get("failureClass", "")}
            _git(worktree, "reset", "-q", "--hard", base_sha)
            _git(worktree, "clean", "-q", "-fd")
    except (GitError, subprocess.SubprocessError, OSError) as exc:
        outcome.update(status=FAILED, reason="environment error (%s)" % exc.__class__.__name__)
    finally:
        _git(repo, "worktree", "remove", "--force", worktree, check=False)
        shutil.rmtree(holder, ignore_errors=True)
        _git(repo, "worktree", "prune", check=False)
    return outcome


def _patch_of(worktree, base_sha):
    return _git(worktree, "diff", "--binary", "--no-ext-diff", "--no-textconv",
                base_sha, "HEAD").stdout
