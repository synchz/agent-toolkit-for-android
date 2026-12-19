"""A durable local run store: one SQLite file, transactional state changes.

Every change of state is one transaction, so a process that dies between two
changes leaves the store consistent and `execute` can be called again. A task
is done at most once, an event is recorded at most once, and a lease carries a
fencing token so a stale worker cannot write.

Dry runs record state only. This module starts no process and opens no network
connection. It imports only the standard library.
"""

from __future__ import annotations

import hashlib
import json
import os
import sqlite3
import time
from contextlib import contextmanager

from contracts import IDENT, scope_hash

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
        names = ", ".join("%s = ?" % name for name in fields)
        self.db.execute("UPDATE runs SET %s WHERE id = ?" % names,
                        list(fields.values()) + [run_id])

    # Creation

    @staticmethod
    def check_item(item):
        """Why an item cannot start a run, or None.

        The id must be a usable identifier, the title and criteria must be text
        and the scope hash must be the hash of the title and criteria, so a caller
        cannot start a run under a hash that does not describe its scope.
        """
        if not isinstance(item, dict):
            return "the item is not an object"
        if not isinstance(item.get("id"), str) or not IDENT.match(item["id"]):
            return "the item id is not a usable identifier"
        if not isinstance(item.get("title"), str) or not item["title"].strip():
            return "the item has no title"
        criteria = item.get("criteria")
        if not isinstance(criteria, list) or not criteria \
                or not all(isinstance(c, str) and c.strip() for c in criteria):
            return "the item needs a non empty list of text criteria"
        if len(set(criteria)) != len(criteria):
            return "the item repeats a criterion"
        if item.get("scopeHash") != scope_hash(item["title"], criteria):
            return "the scope hash does not match the title and criteria"
        return None

    def create(self, item, dry_run, cost_ceiling):
        """Record a run for the item. The same item and scope give the same run."""
        problem = self.check_item(item)
        if problem:
            raise StoreError(problem)
        run_id = run_id_for(item["id"], item["scopeHash"])
        with self._txn():
            if self.db.execute("SELECT 1 FROM runs WHERE id = ?", (run_id,)).fetchone():
                return run_id, False
            now = self.clock()
            self.db.execute(
                "INSERT INTO runs (id, item_id, title, scope_hash, state, dry_run, "
                "cost_ceiling, created, updated) VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?)",
                (run_id, item["id"], item["title"], item["scopeHash"], PLANNED,
                 1 if dry_run else 0, cost_ceiling, now, now))
            for index, text in enumerate(item["criteria"], 1):
                self.db.execute("INSERT INTO tasks (run_id, task_id, position, criterion) "
                                "VALUES (?, ?, ?, ?)",
                                (run_id, "T%d" % index, index, text))
            self._event(run_id, "created")
        self.hook("created")
        return run_id, True

    # Reading

    def status(self, run_id):
        row = self._row(run_id)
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

    def _acquire(self, run_id, owner):
        """Take the lease, or return None when the run should not move."""
        with self._txn():
            row = self._row(run_id)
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

    def execute(self, run_id, owner="local"):
        """Work through the pending tasks. Safe to call again after any crash."""
        token = self._acquire(run_id, owner)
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
