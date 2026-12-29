"""Durable orchestration state outside the consumer repository.

A run directory holds:

- `checkpoint.json`: the whole run state, replaced atomically after every
  task transition (write a temporary file in the same directory, flush,
  fsync, `os.replace`, fsync the directory). A reader sees the old or the new
  state, never a torn one; `seq` grows by one with every save. The file is
  sealed with `integritySha256`, the digest of the state without the seal, so
  a tampered or partly rewritten checkpoint is refused on load. The state
  passes through `redaction.redact_structure` before it is sealed, so the
  file holds no secret-like text.
- `checkpoint.prev.json`: the previous sealed checkpoint. `load_recovering`
  falls back to it when `checkpoint.json` is damaged, after moving the
  damaged file to `quarantine/`. A checkpoint written before seals existed
  (valid schema, no seal, no previous checkpoint) is left in place and
  refused with an upgrade message; it is never quarantined as damaged.
- `record.json`: the redacted summary of the same state, for people and
  reports. It holds digests and artifact names, never raw model output, and
  passes through `redaction.redact_structure` before it is written.
- `control.json`: a pause or cancel request from another process.
- `events.jsonl`: one appended line per transition, redacted before it is
  written.
- `lock`: the process that drives the run, with its pid. A lock whose process
  is gone is taken over. Temporary files a cut-short write left behind are
  removed when the lock is taken and when a run is loaded with recovery while
  no other live process drives it.
- `artifacts/`: patches and redacted summaries, each named by its digest.

The profile cache keys an `inspect_project` profile by a fingerprint of the
project: the git HEAD, the `git status` digest and the content digest of every
Gradle build file. Any change to one of them gives another key, so a stale
profile is never returned; the result says which part changed.

`audit_clean` scans every file of a run directory with `redaction` and lists
secret-like findings by kind and fingerprint, never by value.

A run started with a business scope keeps its clarification ledger (questions,
answers, history and the requirement revision and digest) in the checkpoint,
so a run that waits for input still waits after a restart. A loaded ledger
whose records do not have the clarification shape is refused.
`waiting_for_input` lists the open blocking questions of a saved state.
`review_obligation_problems` says why a saved run no longer carries the
mandatory reviews its plan declares; the orchestrator refuses to resume or
approve such a run, so a mandatory security review survives every restart.

Only the standard library, `gitenv`, `redaction` and `clarification` are used.
Nothing is written inside the project.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import tempfile
import time
from pathlib import Path

import clarification
import gitenv
import redaction

SCHEMA_VERSION = 1
RUN_ID = re.compile(r"^ORC-[0-9a-f]{12}$")
BUILD_FILE = re.compile(r"^(settings|build)\.gradle(\.kts)?$")
BUILD_EXTRA = ("gradle/libs.versions.toml", "gradle.properties",
               "gradle/wrapper/gradle-wrapper.properties")
SKIPPED_DIRS = {".git", ".gradle", "build", ".idea", "node_modules", ".aat"}
MAX_WALK_FILES = 20000
CONTROL_ACTIONS = ("pause", "cancel")
SEAL = "integritySha256"
TEMPORARY_GLOB = ".tmp-*.part"
LEGACY_MESSAGE = ("checkpoint predates integrity seals and cannot be resumed by this "
                  "version; it was left in place; start a new run")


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


def seal_digest(state):
    """The digest of a state without its seal, over canonical JSON."""
    body = {k: v for k, v in state.items() if k != SEAL}
    text = json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def check_seal(state):
    """Problems of a loaded checkpoint state. A state without a seal is refused."""
    if not isinstance(state, dict):
        return ["checkpoint is not an object"]
    if state.get("schemaVersion") != SCHEMA_VERSION:
        return ["checkpoint schema version is not supported"]
    if not isinstance(state.get(SEAL), str):
        return ["checkpoint has no integrity seal"]
    if state[SEAL] != seal_digest(state):
        return ["checkpoint integrity seal does not match its content"]
    return []


def clarification_problems(state):
    """Problems of the clarification ledger saved in a state. Empty when absent or sound."""
    ledger = state.get("clarification") if isinstance(state, dict) else None
    if ledger is None:
        return []
    if not (isinstance(ledger, dict) and isinstance(ledger.get("questions"), list)
            and isinstance(ledger.get("history"), list)
            and isinstance(ledger.get("requirementRevision"), int)):
        return ["checkpoint clarification state is malformed"]
    if clarification.ledger_problems(ledger):
        return ["checkpoint clarification state is malformed"]
    return []


def review_obligation_problems(state):
    """Why a saved run no longer carries the mandatory reviews its plan declares.

    Every task of the plan that lists `requiredReviews` must keep the same
    list in its task record, allocate each of those roles and keep a review
    gate that requires them (docs/decisions/002, DEC-13). Empty when sound,
    and for a run whose plan declares no mandatory review.
    """
    if not isinstance(state, dict):
        return ["checkpoint state is not an object"]
    plan = state.get("plan") if isinstance(state.get("plan"), dict) else {}
    records = state.get("tasks") if isinstance(state.get("tasks"), dict) else {}
    found = []
    for task in plan.get("tasks") or []:
        if not isinstance(task, dict):
            continue
        required = task.get("requiredReviews") or []
        if not required:
            continue
        task_id = task.get("id")
        record = records.get(task_id)
        if not isinstance(record, dict):
            found.append("task %s has no record" % task_id)
            continue
        if list(record.get("requiredReviews") or []) != list(required):
            found.append("task %s does not keep its mandatory reviews" % task_id)
        missing = [r for r in required if r not in (record.get("roles") or [])]
        if missing:
            found.append("task %s does not allocate its mandatory %s review"
                         % (task_id, ", ".join(missing)))
        gate = record.get("reviewGate") if isinstance(record.get("reviewGate"), dict) else {}
        if list(gate.get("required") or []) != list(required) \
                or not isinstance(gate.get("verdicts"), dict):
            found.append("task %s has no review gate for its mandatory reviews" % task_id)
    return found


def waiting_for_input(state):
    """Ids of the open blocking clarification questions of a saved state, sorted."""
    if clarification_problems(state) or not isinstance(state.get("clarification"), dict):
        return []
    return sorted(q["question_id"] for q in
                  clarification.open_questions(state["clarification"], blocking_only=True))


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
        """Persist the next checkpoint atomically and return its sequence number.

        The state on disk is redacted and carries an integrity seal; the
        caller's dictionary is neither. The checkpoint it replaces is kept as
        `checkpoint.prev.json`.
        """
        directory = self.run_dir(state["runId"])
        state.pop(SEAL, None)
        state["seq"] = int(state.get("seq", 0)) + 1
        state["savedAt"] = self.clock()
        sealed = redaction.redact_structure(state)
        sealed[SEAL] = seal_digest(sealed)
        current = directory / "checkpoint.json"
        try:
            previous = current.read_bytes()
        except OSError:
            previous = None
        if previous is not None:
            atomic_write_bytes(directory / "checkpoint.prev.json", previous)
        atomic_write_json(current, sealed)
        if record is not None:
            atomic_write_json(directory / "record.json", redaction.redact_structure(record))
        return state["seq"]

    def _load_file(self, path):
        state = read_json(path)
        if not isinstance(state, dict) or state.get("schemaVersion") != SCHEMA_VERSION:
            raise CheckpointError("no such run")
        problems = check_seal(state) or clarification_problems(state)
        if problems:
            raise CheckpointError(problems[0])
        state.pop(SEAL, None)
        return state

    def load(self, run_id):
        return self._load_file(self.run_dir(run_id) / "checkpoint.json")

    def quarantine(self, run_id, name="checkpoint.json"):
        """Move a damaged run file to `quarantine/` and return its new name."""
        directory = self.run_dir(run_id)
        source = directory / name
        if not source.is_file():
            return None
        target_dir = directory / "quarantine"
        target_dir.mkdir(parents=True, exist_ok=True)
        try:
            digest = _file_sha(source)[:16]
        except OSError:
            digest = "unreadable"
        target = target_dir / ("%s.%s" % (name, digest))
        os.replace(str(source), str(target))
        _fsync_dir(directory)
        return "quarantine/" + target.name

    def load_recovering(self, run_id):
        """`(state, info)`: the checkpoint, or the previous one if it is damaged.

        A damaged `checkpoint.json` (unreadable, not JSON, wrong schema or a
        broken seal) is moved to `quarantine/` and the previous sealed
        checkpoint is used and written back as the current one. When both are
        damaged CheckpointError is raised; nothing is guessed. A legacy
        checkpoint (valid schema, no seal, no previous checkpoint) is refused
        with an upgrade message and left where it is.
        Temporary files left by a write that was cut short are removed first,
        unless another live process drives the run.
        `info` has `recovered`, `source`, `quarantined`, `reasons` and
        `removedTemporaries`.
        """
        directory = self.run_dir(run_id)
        removed = [] if self.holder(run_id) is not None else self.remove_stray_temporaries(run_id)
        try:
            return self.load(run_id), {"recovered": False, "source": "checkpoint.json",
                                       "quarantined": [], "reasons": [],
                                       "removedTemporaries": removed}
        except CheckpointError as exc:
            reasons = [str(exc)]
        if self._legacy(directory):
            raise CheckpointError(LEGACY_MESSAGE)
        quarantined = []
        moved = self.quarantine(run_id)
        if moved:
            quarantined.append(moved)
        try:
            state = self._load_file(directory / "checkpoint.prev.json")
        except CheckpointError as exc:
            reasons.append("previous checkpoint: %s" % exc)
            raise CheckpointError("no valid checkpoint to recover from") from None
        sealed = dict(state)
        sealed[SEAL] = seal_digest(sealed)
        atomic_write_json(directory / "checkpoint.json", sealed)
        return state, {"recovered": True, "source": "checkpoint.prev.json",
                       "quarantined": quarantined, "reasons": reasons,
                       "removedTemporaries": removed}

    @staticmethod
    def _legacy(directory):
        """Whether `checkpoint.json` was written before seals: valid, unsealed, alone.

        A store that seals always keeps `checkpoint.prev.json` after its second
        save, so an unsealed checkpoint next to one is tampering, not age.
        """
        if (directory / "checkpoint.prev.json").exists():
            return False
        try:
            state = read_json(directory / "checkpoint.json")
        except CheckpointError:
            return False
        return (isinstance(state, dict) and state.get("schemaVersion") == SCHEMA_VERSION
                and SEAL not in state)

    def stray_temporaries(self, run_id):
        """Temporary files left by a write that was cut short, by name."""
        directory = self.run_dir(run_id)
        if not directory.is_dir():
            return []
        return sorted(p.name for p in directory.rglob(TEMPORARY_GLOB))

    def remove_stray_temporaries(self, run_id):
        """Delete the temporary files of cut-short writes and return their names.

        Call it only while no other live process writes to the run.
        """
        directory = self.run_dir(run_id)
        if not directory.is_dir():
            return []
        removed = []
        for path in sorted(directory.rglob(TEMPORARY_GLOB)):
            try:
                path.unlink()
            except OSError:
                continue
            removed.append(path.name)
        return sorted(removed)

    def audit_clean(self, run_id, env=None):
        """Secret-like findings in every file of a run, `[{file, kind, line, fingerprint}]`."""
        directory = self.run_dir(run_id)
        found = []
        if not directory.is_dir():
            return found
        for path in sorted(p for p in directory.rglob("*") if p.is_file()):
            try:
                data = path.read_bytes()
            except OSError:
                continue
            rel = path.relative_to(directory).as_posix()
            text = data.decode("utf-8", "replace")
            findings = (redaction.scan_json_text(text, env) if rel.endswith(".json")
                        else redaction.scan_for_secrets(text, env))
            found += [dict(f, file=rel) for f in findings]
        return found

    def record(self, run_id):
        return read_json(self.run_dir(run_id) / "record.json")

    def event(self, run_id, kind, task_id="", **details):
        """Append one redacted line to `events.jsonl`."""
        line = dict(redaction.redact_structure(details), at=round(self.clock(), 3),
                    kind=redaction.redact_secrets(kind), taskId=redaction.redact_secrets(task_id))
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
            self.remove_stray_temporaries(run_id)
            return

    def release(self, run_id):
        data = read_json(self.run_dir(run_id) / "lock")
        if isinstance(data, dict) and data.get("pid") == self.pid:
            try:
                os.unlink(self.run_dir(run_id) / "lock")
            except FileNotFoundError:
                pass

    # Artifacts

    def write_artifact(self, run_id, kind, data, require_clean=False):
        """Store bytes under their digest and return a reference to them.

        With `require_clean` the bytes are scanned first and
        `redaction.SecretLeakError` is raised, writing nothing, when they hold
        secret-like text.
        """
        if isinstance(data, str):
            data = data.encode("utf-8")
        if require_clean:
            redaction.assert_artifact_clean(data, "artifact %s" % kind)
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
