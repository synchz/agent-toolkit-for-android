"""A durable local run store: one SQLite file, transactional state changes.

Every change of state is one transaction, so a process that dies between two
changes leaves the store consistent and `execute` can be called again. A task
is done at most once, an event is recorded at most once, and a lease carries a
fencing token so a stale worker cannot write.

Dry runs record state only. This module starts no process and opens no network
connection. Besides the standard library it imports only `contracts`, for the
identifier pattern and the one scope hash implementation, and `redaction`, so
a known-format secret in a title or criterion is stored redacted.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from contextlib import contextmanager

import redaction
from contracts import IDENT, SHA256, scope_hash

SCHEMA = """
CREATE TABLE IF NOT EXISTS runs (
  id TEXT PRIMARY KEY, item_id TEXT NOT NULL, title TEXT NOT NULL,
  scope_hash TEXT NOT NULL, state TEXT NOT NULL, dry_run INTEGER NOT NULL,
  cost_used INTEGER NOT NULL DEFAULT 0, cost_ceiling INTEGER NOT NULL,
  reason TEXT NOT NULL DEFAULT '', lease_owner TEXT, lease_pid INTEGER,
  lease_token INTEGER NOT NULL DEFAULT 0, created REAL NOT NULL,
  updated REAL NOT NULL);
CREATE TABLE IF NOT EXISTS tasks (
  run_id TEXT NOT NULL, task_id TEXT NOT NULL, position INTEGER NOT NULL,
  criterion TEXT NOT NULL, status TEXT NOT NULL DEFAULT 'pending',
  PRIMARY KEY (run_id, task_id));
CREATE TABLE IF NOT EXISTS events (
  seq INTEGER PRIMARY KEY AUTOINCREMENT, run_id TEXT NOT NULL,
  kind TEXT NOT NULL, task_id TEXT NOT NULL DEFAULT '', at REAL NOT NULL,
  UNIQUE (run_id, kind, task_id));
"""

PLANNED, RUNNING, PAUSED = "planned", "running", "paused"
COMPLETED, CANCELLED, FAILED = "completed", "cancelled", "failed"
STATES = (PLANNED, RUNNING, PAUSED, COMPLETED, CANCELLED, FAILED)
TERMINAL = (COMPLETED, CANCELLED, FAILED)
TASK_COST = 1
SCHEMA_VERSION = 1


class StoreError(Exception):
    """A request the store refuses. The message names no path or story text."""


def run_id_for(item_id, scope_hash):
    digest = hashlib.sha256(("%s\0%s" % (item_id, scope_hash)).encode("utf-8"))
    return "RUN-" + digest.hexdigest()[:12]


def _normal(text):
    """A criterion with its whitespace collapsed, to find repeats that differ only in spacing."""
    return " ".join(text.split())


def check_item(item):
    """Refuse a work item the store cannot record faithfully.

    The item must have an identifier, a non-blank title, at least one
    criterion, no criterion repeated (ignoring differences in whitespace), and
    a `scopeHash` equal to `contracts.scope_hash(title, criteria)`. A stale
    `scopeHash`, one computed before the title or criteria changed, fails the
    last check. Messages never quote the item text.
    """
    if not isinstance(item, dict):
        raise StoreError("work item is not an object")
    for key in ("id", "title", "criteria", "scopeHash"):
        if key not in item:
            raise StoreError("work item has no %s" % key)
    if not isinstance(item["id"], str) or not IDENT.match(item["id"]):
        raise StoreError("work item id is not a usable identifier")
    if not isinstance(item["title"], str) or not item["title"].strip():
        raise StoreError("work item title is empty")
    criteria = item["criteria"]
    if not isinstance(criteria, list):
        raise StoreError("work item criteria are not a list")
    if not criteria:
        raise StoreError("work item has no criteria")
    seen = set()
    for index, text in enumerate(criteria, 1):
        if not isinstance(text, str):
            raise StoreError("criterion %d is not text" % index)
        if not text.strip():
            raise StoreError("criterion %d is empty" % index)
        key = _normal(text)
        if key in seen:
            raise StoreError("criterion %d repeats an earlier criterion" % index)
        seen.add(key)
    if not isinstance(item["scopeHash"], str) or not SHA256.match(item["scopeHash"]):
        raise StoreError("work item scopeHash is not a sha256 hex digest")
    if item["scopeHash"] != scope_hash(item["title"], criteria):
        raise StoreError("work item scopeHash does not match its title and criteria")


def _check_expected(expected_scope_hash):
    if not isinstance(expected_scope_hash, str) or not SHA256.match(expected_scope_hash):
        raise StoreError("expected scope hash is not a sha256 hex digest")


def _alive(pid):
    if not pid:
        return False
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except PermissionError:
        return True
    return True


class Store:
    def __init__(self, path, clock=time.time, hook=None, pid=None):
        """`hook(name)` is called at each checkpoint; tests use it to inject a crash."""
        self.clock = clock
        self.hook = hook or (lambda name: None)
        self.pid = pid if pid is not None else os.getpid()
        self.db = sqlite3.connect(str(path), isolation_level=None, timeout=10)
        self.db.row_factory = sqlite3.Row
        self.db.executescript(SCHEMA)

    def close(self):
        self.db.close()

    @contextmanager
    def _txn(self):
        self.db.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            self.db.execute("ROLLBACK")
            raise
        self.db.execute("COMMIT")

    def _event(self, run_id, kind, task_id=""):
        self.db.execute("INSERT OR IGNORE INTO events (run_id, kind, task_id, at) "
                        "VALUES (?, ?, ?, ?)", (run_id, kind, task_id, self.clock()))

    def _row(self, run_id):
        row = self.db.execute("SELECT * FROM runs WHERE id = ?", (run_id,)).fetchone()
        if row is None:
            raise StoreError("no such run")
        return row

    def _set(self, run_id, **fields):
        fields["updated"] = self.clock()
        # Column names come from this module's keyword arguments, never from
        # input; every value is a bound parameter.
        names = ", ".join("%s = ?" % name for name in fields)
        self.db.execute("UPDATE runs SET %s WHERE id = ?" % names,  # nosec B608
                        list(fields.values()) + [run_id])

    def _scope(self, row, expected_scope_hash):
        if expected_scope_hash is not None and row["scope_hash"] != expected_scope_hash:
            raise StoreError("run scope does not match the expected scope hash")

    def verify_scope(self, run_id, expected_scope_hash):
        """Refuse when the stored run was recorded for a different scope."""
        _check_expected(expected_scope_hash)
        self._scope(self._row(run_id), expected_scope_hash)

    # Creation

    @staticmethod
    def check_item(item):
        check_item(item)

    def create(self, item, dry_run, cost_ceiling):
        """Record a run for the item. The same item and scope give the same run.

        The item is checked first; a refused item writes nothing. A
        known-format secret in the title or a criterion is replaced by
        `[redacted:<kind>]` before it is written; the scope hash is the one
        computed from the original text.
        """
        self.check_item(item)
        run_id = run_id_for(item["id"], item["scopeHash"])
        with self._txn():
            if self.db.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone():
                return run_id, False
            now = self.clock()
            self.db.execute(
                "INSERT INTO runs (id, item_id, title, scope_hash, state, dry_run, "
                "cost_ceiling, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, item["id"], redaction.redact_secrets(item["title"]),
                 item["scopeHash"], PLANNED,
                 1 if dry_run else 0, cost_ceiling, now, now))
            for index, text in enumerate(item["criteria"], 1):
                self.db.execute("INSERT INTO tasks (run_id, task_id, position, criterion) "
                                "VALUES (?, ?, ?, ?)",
                                (run_id, "T%d" % index, index,
                                 redaction.redact_secrets(text)))
            self._event(run_id, "created")
        self.hook("created")
        return run_id, True

    # Reading

    def status(self, run_id, expected_scope_hash=None):
        """The run's state. With `expected_scope_hash`, refuse a run of another scope."""
        if expected_scope_hash is not None:
            _check_expected(expected_scope_hash)
        row = self._row(run_id)
        self._scope(row, expected_scope_hash)
        tasks = self.db.execute("SELECT task_id, status FROM tasks WHERE run_id = ? "
                                "ORDER BY position", (run_id,)).fetchall()
        events = self.db.execute("SELECT kind, task_id FROM events WHERE run_id = ? "
                                 "ORDER BY seq", (run_id,)).fetchall()
        return {"schemaVersion": SCHEMA_VERSION, "runId": row["id"],
                "itemId": row["item_id"], "state": row["state"],
                "dryRun": bool(row["dry_run"]), "reason": row["reason"],
                "cost": {"used": row["cost_used"], "ceiling": row["cost_ceiling"]},
                "leaseToken": row["lease_token"],
                "tasks": [{"id": t["task_id"], "status": t["status"]} for t in tasks],
                "events": ["%s:%s" % (e["kind"], e["task_id"]) if e["task_id"]
                           else e["kind"] for e in events]}

    # Control

    def pause(self, run_id):
        with self._txn():
            row = self._row(run_id)
            if row["state"] in TERMINAL:
                raise StoreError("run is %s" % row["state"])
            if row["state"] != PAUSED:
                self._set(run_id, state=PAUSED)
                self._event(run_id, "paused")
        return self.status(run_id)

    def cancel(self, run_id):
        with self._txn():
            row = self._row(run_id)
            if row["state"] in TERMINAL:
                if row["state"] == CANCELLED:
                    return self.status(run_id)
                raise StoreError("run is %s" % row["state"])
            self._set(run_id, state=CANCELLED, lease_owner=None, lease_pid=None)
            self._event(run_id, "cancelled")
        return self.status(run_id)

    def _acquire(self, run_id, owner, expected_scope_hash=None):
        """Take the lease, or return None when the run should not move."""
        with self._txn():
            row = self._row(run_id)
            self._scope(row, expected_scope_hash)
            if row["state"] in TERMINAL:
                return None
            holder = row["lease_pid"]
            if row["lease_owner"] and holder != self.pid and _alive(holder):
                raise StoreError("run is leased by a live worker")
            token = row["lease_token"] + 1
            self._set(run_id, state=RUNNING, lease_owner=owner,
                      lease_pid=self.pid, lease_token=token, reason="")
            if row["state"] == PAUSED:
                self._event(run_id, "resumed:%d" % token)
            return token

    # Execution

    def execute(self, run_id, owner="local", expected_scope_hash=None):
        """Work through the pending tasks. Safe to call again after any crash.

        With `expected_scope_hash`, a run recorded for another scope is
        refused before the lease is taken, so nothing changes.
        """
        if expected_scope_hash is not None:
            _check_expected(expected_scope_hash)
        token = self._acquire(run_id, owner, expected_scope_hash)
        if token is None:
            return self.status(run_id)
        while True:
            self.hook("before-task")
            with self._txn():
                row = self._row(run_id)
                if row["state"] != RUNNING or row["lease_token"] != token:
                    break  # paused, cancelled or taken over: stop writing
                task = self.db.execute(
                    "SELECT task_id FROM tasks WHERE run_id = ? AND status = 'pending' "
                    "ORDER BY position LIMIT 1", (run_id,)).fetchone()
                if task is None:
                    self._set(run_id, state=COMPLETED, lease_owner=None, lease_pid=None)
                    self._event(run_id, "completed")
                    done = True
                elif row["cost_used"] + TASK_COST > row["cost_ceiling"]:
                    self._set(run_id, state=FAILED, reason="cost ceiling reached",
                              lease_owner=None, lease_pid=None)
                    self._event(run_id, "failed")
                    done = True
                else:
                    self.db.execute("UPDATE tasks SET status = 'done' "
                                    "WHERE run_id = ? AND task_id = ?",
                                    (run_id, task["task_id"]))
                    self._set(run_id, cost_used=row["cost_used"] + TASK_COST)
                    self._event(run_id, "task-done", task["task_id"])
                    done = False
            self.hook("after-task")
            if done:
                break
        return self.status(run_id)


def render(status, fmt):
    if fmt == "json":
        return json.dumps(dict(status, tool="aat run"), indent=2, sort_keys=True,
                          ensure_ascii=True)
    done = sum(t["status"] == "done" for t in status["tasks"])
    lines = ["run %s" % status["runId"],
             "state %s%s" % (status["state"],
                             " (%s)" % status["reason"] if status["reason"] else ""),
             "tasks %d of %d done" % (done, len(status["tasks"])),
             "cost %d of %d" % (status["cost"]["used"], status["cost"]["ceiling"]),
             "dry-run %s" % ("yes" if status["dryRun"] else "no")]
    return "\n".join(lines)
