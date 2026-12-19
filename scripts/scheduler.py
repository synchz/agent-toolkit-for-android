"""Decide which tasks may run at the same time, and who owns a failure.

The scheduler keeps its state in one dictionary that can be saved and loaded,
reads and writes no file, and imports only the standard library and `contracts`.

Rules:

- Implementation tasks take one of `lanes` slots. Heavy tasks (a build or a
  device job) take one of `heavy_slots`, separate from the lanes.
- A task owns its `allowedPaths`, the TaskSpec field (`paths` is read only
  when `allowedPaths` is absent).
- A task is ready when every dependency is integrated. A ready task whose
  paths overlap those leased to a running task waits, so competing edits run
  one after the other. Among ready tasks the order is by task id.
- Each lease has a fencing token that only grows. `finish` with an old token is
  refused, so a worker whose lease was reclaimed cannot write a result.
- A combined failure is routed to the task that owns the implicated path. A
  path no task owns goes to the lead.
- A change to a shared contract sends the tasks that own it, and everything
  that depends on them, back to the queue.
"""

from __future__ import annotations

from contracts import task_paths

QUEUED, RUNNING, DONE, INTEGRATED, FAILED = (
    "queued", "running", "done", "integrated", "failed")
LEAD = "lead"


class SchedulerError(Exception):
    """A request that is not allowed in the current state."""


def _overlap(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _paths_overlap(first, second):
    return any(_overlap(a, b) for a in first for b in second)


class Scheduler:
    def __init__(self, tasks, lanes=2, heavy_slots=1):
        if lanes < 1 or heavy_slots < 0:
            raise SchedulerError("invalid slot counts")
        self.lanes, self.heavy_slots = lanes, heavy_slots
        self.tasks = {}
        for task in tasks:
            if task["id"] in self.tasks:
                raise SchedulerError("duplicate task")
            try:
                paths = task_paths(task)
            except ValueError as exc:
                raise SchedulerError(str(exc)) from None
            self.tasks[task["id"]] = {
                "id": task["id"], "dependencies": list(task.get("dependencies", [])),
                "allowedPaths": paths, "heavy": bool(task.get("heavy")),
                "state": QUEUED, "token": 0, "stale": False}
        for task in self.tasks.values():
            for dep in task["dependencies"]:
                if dep not in self.tasks:
                    raise SchedulerError("unknown dependency")
        self.counter = 0

    # State

    def to_dict(self):
        return {"lanes": self.lanes, "heavySlots": self.heavy_slots,
                "counter": self.counter,
                "tasks": [dict(self.tasks[k]) for k in sorted(self.tasks)]}

    @classmethod
    def from_dict(cls, data):
        scheduler = cls([], data["lanes"], data["heavySlots"])
        scheduler.counter = data["counter"]
        scheduler.tasks = {}
        for saved in data["tasks"]:
            task = dict(saved)
            # A state saved before the field was renamed holds `paths`.
            task["allowedPaths"] = list(task.pop("paths", task.get("allowedPaths", [])))
            scheduler.tasks[task["id"]] = task
        return scheduler

    def _running(self):
        return [t for t in self.tasks.values() if t["state"] == RUNNING]

    def _get(self, task_id):
        if task_id not in self.tasks:
            raise SchedulerError("unknown task")
        return self.tasks[task_id]

    # Scheduling

    def ready(self):
        """Ids that could start now, in start order, without exceeding any limit."""
        running = self._running()
        lanes = self.lanes - sum(not t["heavy"] for t in running)
        heavy = self.heavy_slots - sum(t["heavy"] for t in running)
        leased = [p for t in running for p in t["allowedPaths"]]
        chosen = []
        for task_id in sorted(self.tasks):
            task = self.tasks[task_id]
            if task["state"] != QUEUED:
                continue
            if any(self.tasks[d]["state"] != INTEGRATED for d in task["dependencies"]):
                continue
            if task["heavy"] and heavy <= 0 or not task["heavy"] and lanes <= 0:
                continue
            if _paths_overlap(task["allowedPaths"], leased):
                continue
            chosen.append(task_id)
            leased += task["allowedPaths"]
            if task["heavy"]:
                heavy -= 1
            else:
                lanes -= 1
        return chosen

    def start(self, task_id):
        """Lease the task and return its fencing token."""
        if task_id not in self.ready():
            raise SchedulerError("task is not ready")
        task = self.tasks[task_id]
        self.counter += 1
        task.update(state=RUNNING, token=self.counter, stale=False)
        return task["token"]

    def finish(self, task_id, token, ok=True):
        """Record a result. A stale token or an invalidated task is refused."""
        task = self._get(task_id)
        if task["state"] != RUNNING or task["token"] != token:
            raise SchedulerError("lease is no longer held")
        if task["stale"]:
            task["state"] = QUEUED
            raise SchedulerError("task was invalidated while running")
        task["state"] = DONE if ok else FAILED

    def reclaim(self, task_id):
        """Take back the lease of a worker that is gone. Its old token stops working."""
        task = self._get(task_id)
        if task["state"] != RUNNING:
            raise SchedulerError("task is not running")
        self.counter += 1
        task.update(state=QUEUED, token=self.counter)

    def retry(self, task_id):
        task = self._get(task_id)
        if task["state"] != FAILED:
            raise SchedulerError("task did not fail")
        task["state"] = QUEUED

    # Integration

    def integration_order(self):
        """Done tasks whose dependencies are integrated or done, in dependency order."""
        order, placed = [], {t for t, v in self.tasks.items() if v["state"] == INTEGRATED}
        pending = sorted(t for t, v in self.tasks.items() if v["state"] == DONE)
        while True:
            step = [t for t in pending if all(d in placed for d in self.tasks[t]["dependencies"])]
            if not step:
                return order
            for t in step:
                order.append(t)
                placed.add(t)
                pending.remove(t)

    def integrate(self, task_id):
        task = self._get(task_id)
        if task["state"] != DONE or any(
                self.tasks[d]["state"] != INTEGRATED for d in task["dependencies"]):
            raise SchedulerError("task cannot be integrated yet")
        self.tasks[task_id]["state"] = INTEGRATED

    # Ownership and change

    def owner_of(self, path):
        """The task owning `path`, the most specific owner first, or the lead."""
        owners = [(len(p.rstrip("/")), t["id"]) for t in self.tasks.values()
                  for p in t["allowedPaths"] if _overlap(path, p)]
        return max(owners)[1] if owners else LEAD

    def route_regression(self, failing_paths):
        """Map each implicated path to its owner; the result lists owners once."""
        owners = sorted({self.owner_of(p) for p in failing_paths})
        return owners or [LEAD]

    def invalidate_paths(self, changed_paths):
        """Re-queue tasks owning a changed path and everything that depends on them."""
        hit = {t["id"] for t in self.tasks.values() if _paths_overlap(t["allowedPaths"], changed_paths)}
        grew = True
        while grew:
            grew = False
            for t in self.tasks.values():
                if t["id"] not in hit and any(d in hit for d in t["dependencies"]):
                    hit.add(t["id"])
                    grew = True
        for task_id in sorted(hit):
            task = self.tasks[task_id]
            if task["state"] == RUNNING:
                task["stale"] = True
            else:
                task["state"] = QUEUED
        return sorted(hit)
