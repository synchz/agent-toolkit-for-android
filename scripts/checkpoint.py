"""Durable orchestration state outside the consumer repository.

A run directory holds:

- `checkpoint.json`: the whole run state, replaced atomically after every
  task transition (write a temporary file in the same directory, flush,
  fsync, `os.replace`, fsync the directory). A reader sees the old or the new
  state, never a torn one; `seq` grows by one with every save.
- `record.json`: the redacted summary of the same state, for people and
  reports. It holds digests and artifact names, never raw model output.
- `control.json`: a pause or cancel request from another process.
- `events.jsonl`: one appended line per transition.
- `lock`: the process that drives the run, with its pid. A lock whose process
  is gone is taken over.
- `artifacts/`: patches and redacted summaries, each named by its digest.

The profile cache keys an `inspect_project` profile by a fingerprint of the
project: the git HEAD, the `git status` digest and the content digest of every
Gradle build file. Any change to one of them gives another key, so a stale
profile is never returned; the result says which part changed.

Only the standard library and `gitenv` are used. Nothing is written inside the
project.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

import gitenv

SCHEMA_VERSION = 1
RUN_ID = re.compile(r"^ORC-[0-9a-f]{12}$")
BUILD_FILE = re.compile(r"^(settings|build)\.gradle(\.kts)?$")
BUILD_EXTRA = ("gradle/libs.versions.toml", "gradle.properties",
               "gradle/wrapper/gradle-wrapper.properties")
SKIPPED_DIRS = {".git", ".gradle", "build", ".idea", "node_modules", ".aat"}
MAX_WALK_FILES = 20000
CONTROL_ACTIONS = ("pause", "cancel")


class CheckpointError(Exception):
    """A request the store refuses. The message names no path."""


def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


def _dumps(data):
    return json.dumps(data, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _fsync_dir(directory):
    if os.name != "posix":
        return
    try:
        fd = os.open(str(directory), os.O_RDONLY)
    except OSError:
        return
    try:
        os.fsync(fd)
    except OSError:
        pass
    finally:
        os.close(fd)


def atomic_write_bytes(path, data):
    """Replace `path` with `data` so a reader sees the old or the new content."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    fd, temp = tempfile.mkstemp(dir=str(path.parent), prefix=".tmp-", suffix=".part")
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        os.replace(temp, str(path))
    except BaseException:
        try:
            os.unlink(temp)
        except OSError:
            pass
        raise
    _fsync_dir(path.parent)


def atomic_write_json(path, data):
    atomic_write_bytes(path, _dumps(data).encode("ascii"))


def read_json(path):
    try:
        text = Path(path).read_text(encoding="utf-8")
    except FileNotFoundError:
        return None
    except (OSError, UnicodeDecodeError):
        raise CheckpointError("a stored file cannot be read") from None
    try:
        return json.loads(text, parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise CheckpointError("a stored file is not valid JSON") from None


def _alive(pid):
    if not isinstance(pid, int) or pid <= 0:
        return False
    if os.name != "posix":
        # os.kill(pid, 0) terminates the process on Windows; never probe there.
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    except OSError:
        return False
    return True


def new_run_id(seed):
    digest = hashlib.sha256(("%s\0%d" % (seed, time.time_ns())).encode("utf-8"))
    return "ORC-" + digest.hexdigest()[:12]


class RunStore:
    """Run directories under one root, which must lie outside the project."""

    def __init__(self, root, clock=time.time, pid=None):
        self.root = Path(root)
        self.clock = clock
        self.pid = pid if pid is not None else os.getpid()
        (self.root / "runs").mkdir(parents=True, exist_ok=True)

    def run_dir(self, run_id):
        if not isinstance(run_id, str) or not RUN_ID.match(run_id):
            raise CheckpointError("not a run id")
        return self.root / "runs" / run_id

    def exists(self, run_id):
        return (self.run_dir(run_id) / "checkpoint.json").is_file()

    def list_runs(self):
        return sorted(p.name for p in (self.root / "runs").iterdir()
                      if RUN_ID.match(p.name) and (p / "checkpoint.json").is_file())

    # State

    def save(self, state, record=None):
        """Persist the next checkpoint atomically and return its sequence number."""
        directory = self.run_dir(state["runId"])
        state["seq"] = int(state.get("seq", 0)) + 1
        state["savedAt"] = self.clock()
        atomic_write_json(directory / "checkpoint.json", state)
        if record is not None:
            atomic_write_json(directory / "record.json", record)
        return state["seq"]

    def load(self, run_id):
        state = read_json(self.run_dir(run_id) / "checkpoint.json")
        if not isinstance(state, dict) or state.get("schemaVersion") != SCHEMA_VERSION:
            raise CheckpointError("no such run")
        return state

    def record(self, run_id):
        return read_json(self.run_dir(run_id) / "record.json")

    def event(self, run_id, kind, task_id="", **details):
        line = dict(details, at=round(self.clock(), 3), kind=kind, taskId=task_id)
        path = self.run_dir(run_id) / "events.jsonl"
        with open(path, "a", encoding="ascii") as handle:
            handle.write(json.dumps(line, sort_keys=True, ensure_ascii=True) + "\n")
            handle.flush()
            os.fsync(handle.fileno())

    def events(self, run_id):
        path = self.run_dir(run_id) / "events.jsonl"
        if not path.is_file():
            return []
        out = []
        for raw in path.read_text(encoding="ascii").splitlines():
            try:
                out.append(json.loads(raw))
            except ValueError:
                continue  # a line cut by a crash is ignored
        return out

    # Control requests from another process

    def request(self, run_id, action):
        if action not in CONTROL_ACTIONS:
            raise CheckpointError("unknown control action")
        if not self.exists(run_id):
            raise CheckpointError("no such run")
        atomic_write_json(self.run_dir(run_id) / "control.json",
                          {"action": action, "at": self.clock()})

    def pending(self, run_id):
        data = read_json(self.run_dir(run_id) / "control.json")
        if isinstance(data, dict) and data.get("action") in CONTROL_ACTIONS:
            return data["action"]
        return None

    def clear_request(self, run_id):
        try:
            os.unlink(self.run_dir(run_id) / "control.json")
        except FileNotFoundError:
            pass

    # The driving process

    def holder(self, run_id):
        data = read_json(self.run_dir(run_id) / "lock")
        if isinstance(data, dict) and _alive(data.get("pid")) and data.get("pid") != self.pid:
            return data["pid"]
        return None

    def acquire(self, run_id):
        """Become the driver of the run. A live other driver is refused."""
        directory = self.run_dir(run_id)
        directory.mkdir(parents=True, exist_ok=True)
        path = directory / "lock"
        body = json.dumps({"pid": self.pid, "at": self.clock()}, sort_keys=True).encode("utf-8")
        for retry in (True, False):
            try:
                fd = os.open(path, os.O_CREAT | os.O_EXCL | os.O_WRONLY, 0o600)
            except FileExistsError:
                try:
                    data = read_json(path)
                except CheckpointError:
                    data = None
                if isinstance(data, dict) and data.get("pid") == self.pid:
                    return
                if isinstance(data, dict) and _alive(data.get("pid")):
                    raise CheckpointError("the run is driven by a live process") from None
                if not retry:
                    raise CheckpointError("the run lock cannot be taken") from None
                try:
                    os.unlink(path)
                except FileNotFoundError:
                    pass
                continue
            try:
                os.write(fd, body)
                os.fsync(fd)
            finally:
                os.close(fd)
            return

    def release(self, run_id):
        data = read_json(self.run_dir(run_id) / "lock")
        if isinstance(data, dict) and data.get("pid") == self.pid:
            try:
                os.unlink(self.run_dir(run_id) / "lock")
            except FileNotFoundError:
                pass

    # Artifacts

    def write_artifact(self, run_id, kind, data):
        """Store bytes under their digest and return a reference to them."""
        if isinstance(data, str):
            data = data.encode("utf-8")
        digest = hashlib.sha256(data).hexdigest()
        name = "%s-%s" % (kind, digest[:16])
        path = self.run_dir(run_id) / "artifacts" / name
        if not path.is_file():
            atomic_write_bytes(path, data)
        return {"name": name, "sha256": digest, "bytes": len(data)}

    def read_artifact(self, run_id, name):
        if not re.match(r"^[a-z-]+-[0-9a-f]{16}$", name or ""):
            raise CheckpointError("not an artifact name")
        try:
            return (self.run_dir(run_id) / "artifacts" / name).read_bytes()
        except OSError:
            raise CheckpointError("the artifact cannot be read") from None


# Profile cache

def _file_sha(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def build_files(root):
    """Relative paths of the Gradle build files under `root`, sorted."""
    root = Path(root)
    found, seen = [], 0
    for directory, dirs, files in os.walk(root):
        dirs[:] = sorted(d for d in dirs if d not in SKIPPED_DIRS)
        for name in files:
            seen += 1
            if seen > MAX_WALK_FILES:
                return sorted(found)
            rel = Path(directory, name).relative_to(root).as_posix()
            if BUILD_FILE.match(name) or rel in BUILD_EXTRA:
                found.append(rel)
    return sorted(found)


def fingerprint(root):
    """The parts that decide whether a cached profile is still true."""
    head = ""
    status = b""
    done = gitenv.run(root, "rev-parse", "HEAD", capture_output=True, timeout=60)
    if done.returncode == 0:
        head = done.stdout.decode("ascii", "replace").strip()
        state = gitenv.run(root, "status", "--porcelain", "-z", capture_output=True,
                           timeout=120)
        status = state.stdout if state.returncode == 0 else b"unknown"
    files = {}
    for rel in build_files(root):
        try:
            files[rel] = _file_sha(Path(root) / rel)
        except OSError:
            files[rel] = "unreadable"
    parts = {"head": head, "statusSha256": hashlib.sha256(status).hexdigest(),
             "buildFiles": files}
    key = hashlib.sha256(json.dumps(parts, sort_keys=True).encode("ascii")).hexdigest()
    return dict(parts, key=key)


def _changes(old, new):
    if not isinstance(old, dict):
        return ["no cached profile"]
    found = []
    if old.get("head") != new["head"]:
        found.append("git HEAD changed")
    if old.get("statusSha256") != new["statusSha256"]:
        found.append("working tree status changed")
    before, after = old.get("buildFiles") or {}, new["buildFiles"]
    for rel in sorted(set(before) | set(after)):
        if before.get(rel) != after.get(rel):
            found.append("build file changed: %s" % rel)
    return found


class ProfileCache:
    """Profiles keyed by `fingerprint(root)["key"]`, one directory per project."""

    def __init__(self, directory):
        self.directory = Path(directory)

    def _project_dir(self, root):
        ident = hashlib.sha256(os.path.realpath(str(root)).encode("utf-8")).hexdigest()[:16]
        return self.directory / ident

    def get(self, root, build):
        """`(profile, info)`; `build(root)` runs only when the key changed.

        `info["result"]` is `hit`, `miss` (nothing cached) or `refreshed`
        (a cached profile was invalidated), with the `reasons`.
        """
        current = fingerprint(root)
        folder = self._project_dir(root)
        latest = read_json(folder / "latest.json")
        cached = read_json(folder / ("%s.json" % current["key"]))
        if isinstance(cached, dict) and isinstance(cached.get("profile"), dict):
            return cached["profile"], {"result": "hit", "key": current["key"],
                                       "reasons": []}
        reasons = _changes(latest.get("fingerprint") if isinstance(latest, dict) else None,
                           current)
        profile = build(root)
        atomic_write_json(folder / ("%s.json" % current["key"]),
                          {"fingerprint": current, "profile": profile})
        atomic_write_json(folder / "latest.json", {"fingerprint": current})
        result = "miss" if latest is None else "refreshed"
        return profile, {"result": result, "key": current["key"], "reasons": reasons}
