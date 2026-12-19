# Parallel scheduling and task packets

`scripts/scheduler.py` decides which tasks may run at the same time.
`scripts/packets.py` builds the short context a worker gets. Both use only the
standard library, read and write no file, and keep their state in plain
dictionaries.

## Scheduler

- Implementation tasks use one of `lanes` slots (default 2). Heavy tasks, a
  build or a device job, use one of `heavy_slots` (default 1), separate from
  the lanes.
- A task owns its `allowedPaths`, the TaskSpec field of
  [contracts.md](contracts.md), so a task built from a contract keeps its paths.
  A task dictionary that only has the older `paths` key is still read; one that
  gives both keys with different values is refused, and so is a key whose
  value is not a list of strings (for example `null` or a bare `"app/"`);
  `aat schedule` exits 2 for either. `contracts.task_paths` is
  the one place that reads the field, for the scheduler, the packets and the
  refinement checks.
- A task is ready when every dependency is integrated. A ready task whose
  paths overlap those of a running task waits, so competing edits are
  serialized. Among ready tasks the order is by task id.
- `start` returns a fencing token that only grows. `finish` with an old token
  is refused, so a worker whose lease was reclaimed cannot write a result.
- A task is integrated only after all its dependencies are, so the combined
  result is built in dependency order.
- A combined failure is routed with `route_regression` to the task that owns
  each implicated path, the most specific owner first. A path no task owns goes
  to the lead.
- `invalidate_paths` sends the tasks owning a changed shared path, and
  everything that depends on them, back to the queue. A task that is running
  is marked stale and cannot finish.
- `to_dict` and `from_dict` save and load the state, tokens included.

## Task packets

`packets.build(task, project, records, budget_chars)` selects the records that
mention the task or overlap its paths, in the order decision, interface,
criterion, code, note, within a size budget. Records of another project are
never included. The packet reports its size, what was left out for the budget,
and how many records of other projects were refused, so context use can be
measured.

## Status

Fixture tests only (`scripts/test_scheduler.py`). Nothing starts a worker from
the scheduler yet. `aat schedule` ([cli.md](cli.md)) prints the tasks that may
start now.
