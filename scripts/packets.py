"""Build a short task packet from the records of one project.

A packet holds only the records that matter to one task, in priority order,
within a size budget. Records of another project are never included, whatever
they say about relevance. The packet reports its size and what was left out, so
context use can be measured. `guidance` applies the same rule to the canonical
specialist and skill text supplied beside the packet: it is taken in order
within a byte budget, and what does not fit is named, never cut short. Only the standard library and `contracts` are used and nothing is
read from disk.
"""

from __future__ import annotations

from contracts import BINDING_KEYS, requirement_binding_problems, task_paths

PRIORITY = {"decision": 0, "interface": 1, "criterion": 2, "code": 3, "note": 4}


def _overlap(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def _relevant(record, task):
    if task["id"] in record.get("tasks", []):
        return True
    return any(_overlap(a, b) for a in record.get("paths", []) for b in task_paths(task))


def build(task, project, records, budget_chars=4000, requirement=None):
    """Select records for `task` of `project`.

    Records need `id`, `project`, `kind` and `text`; `paths` and `tasks` say
    what they are relevant to. Returns a dictionary with the chosen records,
    `chars`, `omitted` (relevant but over budget) and `foreign` (records of
    another project that were refused). With a `requirement` binding (see
    `contracts.requirement_binding`) the packet carries the requirement
    revision and digest it was built for, so a packet built before a
    requirement or an answer changed is detected as stale.
    """
    own = [r for r in records if r.get("project") == project]
    foreign = len(records) - len(own)
    relevant = sorted((r for r in own if _relevant(r, task)),
                      key=lambda r: (PRIORITY.get(r.get("kind"), 9), str(r.get("id"))))
    chosen, used, omitted = [], 0, []
    for record in relevant:
        size = len(str(record.get("text", "")))
        if used + size > budget_chars:
            omitted.append(record["id"])
            continue
        chosen.append({"id": record["id"], "kind": record.get("kind"),
                       "text": record["text"]})
        used += size
    packet = {"task": task["id"], "project": project, "records": chosen,
              "chars": used, "budget": budget_chars, "omitted": omitted,
              "foreign": foreign, "totalRelevant": len(relevant)}
    if requirement is not None:
        packet.update({k: requirement[k] for k in BINDING_KEYS})
    return packet


def requirement_problems(packet, requirement):
    """Why a packet is not bound to the current `requirement` binding. Empty means it is."""
    return requirement_binding_problems(packet, requirement)


def guidance(items, budget_bytes):
    """Choose guidance items, in the order given, within `budget_bytes`.

    Each item has `kind`, `name`, `bytes` and `text`. An item is supplied
    whole or not at all. Returns `{"chosen", "omitted", "bytes", "budget"}`:
    the chosen items, the `{kind, name, bytes}` of each item left out, the
    bytes used and the budget.
    """
    chosen, omitted, used = [], [], 0
    for item in items:
        size = int(item.get("bytes", 0))
        if used + size > budget_bytes:
            omitted.append({"kind": item.get("kind"), "name": item.get("name"), "bytes": size})
            continue
        chosen.append(item)
        used += size
    return {"chosen": chosen, "omitted": omitted, "bytes": used, "budget": budget_bytes}
