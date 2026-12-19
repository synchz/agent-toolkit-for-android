"""Tests of the scheduler and the task packets."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import contracts  # noqa: E402
import packets  # noqa: E402
import scheduler  # noqa: E402

T = scheduler.SchedulerError


def make(*tasks, **kwargs):
    return scheduler.Scheduler(list(tasks), **kwargs)


def task(id_, paths, deps=(), heavy=False):
    return {"id": id_, "paths": list(paths), "dependencies": list(deps), "heavy": heavy}


def run_all(s):
    """Run every task to integration; returns the order tasks started in."""
    started = []
    while True:
        ready = s.ready()
        if not ready:
            for t in s.integration_order():
                s.integrate(t)
            if not s.ready():
                return started
            continue
        for t in ready:
            s.finish(t, s.start(t))
            started.append(t)


def spec(id_, paths, deps=()):
    """A TaskSpec as contracts.py defines it: the paths are `allowedPaths`."""
    return {"schemaVersion": 1, "id": id_, "workItemId": "ITEM-1", "workItemRevision": 1,
            "scopeHash": "0" * 64, "criteria": ["C1"], "dependencies": list(deps),
            "allowedPaths": list(paths), "tools": [],
            "budget": {"maxSeconds": 60, "maxCostUnits": 1, "maxAttempts": 1},
            "checks": [{"id": "K1", "criterionId": "C1", "command": ":app:testDebugUnitTest",
                        "kind": "automatic"}]}


class ContractFieldCase(unittest.TestCase):
    def test_taskspec_is_valid(self):
        self.assertEqual(contracts.shape_problems("taskspec", spec("A", ["app/"])), [])

    def test_contract_tasks_with_overlapping_allowed_paths_never_run_together(self):
        s = make(spec("A", ["app/src/"]), spec("B", ["app/src/main/"]))
        self.assertEqual(s.ready(), ["A"])

    def test_allowed_paths_are_carried_unchanged(self):
        s = make(spec("A", ["app/src/", "core/data/"]))
        self.assertEqual(s.to_dict()["tasks"][0]["allowedPaths"], ["app/src/", "core/data/"])
        restored = scheduler.Scheduler.from_dict(s.to_dict())
        self.assertEqual(restored.to_dict(), s.to_dict())

    def test_owner_and_invalidation_use_allowed_paths(self):
        s = make(spec("A", ["app/src/"]), spec("B", ["core/"]))
        self.assertEqual(s.owner_of("app/src/Main.kt"), "A")
        self.assertEqual(s.invalidate_paths(["core/x.kt"]), ["B"])

    def test_legacy_paths_are_still_read(self):
        s = make(task("A", ["x/"]))
        self.assertEqual(s.to_dict()["tasks"][0]["allowedPaths"], ["x/"])
        saved = s.to_dict()
        saved["tasks"][0]["paths"] = saved["tasks"][0].pop("allowedPaths")
        self.assertEqual(scheduler.Scheduler.from_dict(saved).to_dict(), s.to_dict())

    def test_conflicting_fields_are_refused(self):
        bad = dict(spec("A", ["a/"]), paths=["b/"])
        with self.assertRaises(T):
            make(bad)
        with self.assertRaises(ValueError):
            contracts.task_paths(bad)
        self.assertEqual(contracts.task_paths(dict(spec("A", ["a/"]), paths=["a/"])), ["a/"])

    def test_paths_that_are_not_a_list_of_strings_are_refused(self):
        for value in (None, "app/", 3, ["app/", None]):
            for key in ("allowedPaths", "paths"):
                with self.subTest((key, value)):
                    with self.assertRaisesRegex(T, "%s must be a list of strings" % key):
                        make({"id": "A", key: value})

    def test_packets_read_allowed_paths(self):
        records = [{"id": "r1", "project": "p", "kind": "code", "text": "x",
                    "paths": ["app/src/main/"]}]
        packet = packets.build(spec("T1", ["app/src/"]), "p", records)
        self.assertEqual([r["id"] for r in packet["records"]], ["r1"])


class LaneCase(unittest.TestCase):
    def test_two_lanes_and_one_heavy_slot(self):
        s = make(task("A", ["a/"]), task("B", ["b/"]), task("C", ["c/"]),
                 task("H1", ["h1/"], heavy=True), task("H2", ["h2/"], heavy=True))
        self.assertEqual(s.ready(), ["A", "B", "H1"])
        s.start("A")
        s.start("H1")
        self.assertEqual(s.ready(), ["B"])
        s.start("B")
        self.assertEqual(s.ready(), [])

    def test_a_freed_lane_is_reused(self):
        s = make(task("A", ["a/"]), task("B", ["b/"]), task("C", ["c/"]))
        s.start("A")
        s.start("B")
        s.finish("A", s.tasks["A"]["token"])
        self.assertEqual(s.ready(), ["C"])

    def test_dependencies_wait_for_integration(self):
        s = make(task("A", ["a/"]), task("B", ["b/"], ["A"]))
        self.assertEqual(s.ready(), ["A"])
        s.finish("A", s.start("A"))
        self.assertEqual(s.ready(), [])  # done, not yet integrated
        s.integrate("A")
        self.assertEqual(s.ready(), ["B"])

    def test_invalid_setups(self):
        for args in ((lambda: make(task("A", []), task("A", []))),
                     (lambda: make(task("A", [], ["Z"]))),
                     (lambda: make(lanes=0))):
            with self.assertRaises(T):
                args()


class CompetingEditsCase(unittest.TestCase):
    def test_overlapping_paths_never_run_together(self):
        s = make(task("A", ["app/src/"]), task("B", ["app/src/ui/"]), task("C", ["docs/"]))
        self.assertEqual(s.ready(), ["A", "C"])
        s.start("A")
        self.assertEqual(s.ready(), ["C"])
        s.finish("A", s.tasks["A"]["token"])
        self.assertEqual(s.ready(), ["B", "C"])

    def test_ready_set_itself_has_no_overlap(self):
        s = make(task("A", ["x/"]), task("B", ["x/y/"]), task("C", ["x/y/z"]))
        self.assertEqual(s.ready(), ["A"])

    def test_all_tasks_complete_with_serialized_edits(self):
        s = make(task("A", ["x/"]), task("B", ["x/"]), task("C", ["x/"]), task("D", ["y/"]))
        started = run_all(s)
        self.assertEqual(sorted(started), ["A", "B", "C", "D"])
        self.assertEqual(started.index("A") < started.index("B") < started.index("C"), True)
        self.assertTrue(all(t["state"] == "integrated" for t in s.tasks.values()))

    def test_start_requires_ready(self):
        s = make(task("A", ["x/"]), task("B", ["x/"]))
        s.start("A")
        with self.assertRaises(T):
            s.start("B")
        with self.assertRaises(T):
            s.start("A")


class LeaseCase(unittest.TestCase):
    def test_tokens_only_grow(self):
        s = make(task("A", ["a/"]), task("B", ["b/"]))
        first, second = s.start("A"), s.start("B")
        self.assertLess(first, second)

    def test_reclaimed_worker_cannot_finish(self):
        s = make(task("A", ["a/"]))
        old = s.start("A")
        s.reclaim("A")
        new = s.start("A")
        self.assertGreater(new, old)
        with self.assertRaises(T):
            s.finish("A", old)
        s.finish("A", new)
        self.assertEqual(s.tasks["A"]["state"], "done")

    def test_finish_twice_and_unknown(self):
        s = make(task("A", ["a/"]))
        token = s.start("A")
        s.finish("A", token)
        with self.assertRaises(T):
            s.finish("A", token)
        with self.assertRaises(T):
            s.finish("Z", 1)
        with self.assertRaises(T):
            s.reclaim("A")

    def test_failed_task_can_be_retried_but_blocks_dependents(self):
        s = make(task("A", ["a/"]), task("B", ["b/"], ["A"]))
        s.finish("A", s.start("A"), ok=False)
        self.assertEqual(s.ready(), [])
        with self.assertRaises(T):
            s.integrate("A")
        s.retry("A")
        self.assertEqual(s.ready(), ["A"])
        with self.assertRaises(T):
            s.retry("B")

    def test_state_round_trip_keeps_fencing(self):
        s = make(task("A", ["a/"]), task("B", ["b/"]))
        old = s.start("A")
        copy = scheduler.Scheduler.from_dict(s.to_dict())
        self.assertEqual(copy.to_dict(), s.to_dict())
        copy.finish("A", old)
        self.assertEqual(copy.start("B") > old, True)


class IntegrationCase(unittest.TestCase):
    def test_integration_is_in_dependency_order(self):
        s = make(task("A", ["a/"]), task("B", ["b/"], ["A"]), task("C", ["c/"]))
        s.finish("C", s.start("C"))
        s.finish("A", s.start("A"))
        self.assertEqual(s.integration_order(), ["A", "C"])
        s.integrate("A")
        s.finish("B", s.start("B"))
        self.assertEqual(s.integration_order(), ["B", "C"])

    def test_cannot_integrate_before_dependencies(self):
        s = make(task("A", ["a/"]), task("B", ["b/"], ["A"]))
        s.finish("A", s.start("A"))
        s.tasks["B"]["state"] = "done"  # forced out of order
        with self.assertRaises(T):
            s.integrate("B")
        s.integrate("A")
        s.integrate("B")
        with self.assertRaises(T):
            s.integrate("B")


class RoutingCase(unittest.TestCase):
    def setUp(self):
        self.s = make(task("UI", ["app/src/main/ui/"]), task("DATA", ["app/src/main/data/"]),
                      task("SYNC", ["app/src/main/data/sync/"]))

    def test_regression_goes_to_the_owner(self):
        self.assertEqual(self.s.route_regression(["app/src/main/ui/History.kt"]), ["UI"])

    def test_most_specific_owner_wins(self):
        self.assertEqual(self.s.owner_of("app/src/main/data/sync/Queue.kt"), "SYNC")
        self.assertEqual(self.s.owner_of("app/src/main/data/Dao.kt"), "DATA")

    def test_two_paths_two_owners_and_unowned(self):
        self.assertEqual(self.s.route_regression(["app/src/main/ui/A.kt",
                                                  "app/src/main/data/B.kt"]), ["DATA", "UI"])
        self.assertEqual(self.s.route_regression(["build.gradle"]), ["lead"])
        self.assertEqual(self.s.route_regression([]), ["lead"])


class InvalidationCase(unittest.TestCase):
    def test_contract_change_requeues_owners_and_dependents(self):
        s = make(task("A", ["contract/"]), task("B", ["b/"], ["A"]), task("C", ["c/"], ["B"]),
                 task("D", ["d/"]))
        for t in ("A", "D"):
            s.finish(t, s.start(t))
            s.integrate(t)
        self.assertEqual(s.invalidate_paths(["contract/Api.kt"]), ["A", "B", "C"])
        self.assertEqual([s.tasks[t]["state"] for t in "ABCD"],
                         ["queued", "queued", "queued", "integrated"])

    def test_running_task_is_marked_stale_and_cannot_finish(self):
        s = make(task("A", ["contract/"]))
        token = s.start("A")
        s.invalidate_paths(["contract/"])
        with self.assertRaises(T):
            s.finish("A", token)
        self.assertEqual(s.tasks["A"]["state"], "queued")
        self.assertEqual(s.ready(), ["A"])


class PacketCase(unittest.TestCase):
    def records(self):
        return [
            {"id": "r1", "project": "p1", "kind": "decision", "text": "d" * 100,
             "paths": ["app/src/"]},
            {"id": "r2", "project": "p1", "kind": "code", "text": "c" * 100,
             "paths": ["app/src/main/"]},
            {"id": "r3", "project": "p1", "kind": "note", "text": "n" * 100, "tasks": ["T1"]},
            {"id": "r4", "project": "p1", "kind": "code", "text": "x" * 100, "paths": ["other/"]},
            {"id": "r5", "project": "p2", "kind": "decision", "text": "SECRET",
             "paths": ["app/src/"], "tasks": ["T1"]},
        ]

    def test_only_relevant_records_of_the_project(self):
        packet = packets.build({"id": "T1", "paths": ["app/src/main/"]}, "p1", self.records())
        self.assertEqual([r["id"] for r in packet["records"]], ["r1", "r2", "r3"])
        self.assertEqual((packet["foreign"], packet["omitted"], packet["chars"]), (1, [], 300))
        self.assertNotIn("SECRET", str(packet))

    def test_other_project_is_never_included(self):
        packet = packets.build({"id": "T1", "paths": ["app/src/"]}, "p2", self.records())
        self.assertEqual([r["id"] for r in packet["records"]], ["r5"])
        self.assertEqual(packet["foreign"], 4)

    def test_budget_keeps_the_highest_priority(self):
        packet = packets.build({"id": "T1", "paths": ["app/src/main/"]}, "p1",
                               self.records(), budget_chars=150)
        self.assertEqual([r["id"] for r in packet["records"]], ["r1"])
        self.assertEqual(packet["omitted"], ["r2", "r3"])
        self.assertLessEqual(packet["chars"], 150)
        self.assertEqual(packet["totalRelevant"], 3)

    def test_empty_packet(self):
        packet = packets.build({"id": "T9", "paths": ["nowhere/"]}, "p1", self.records())
        self.assertEqual((packet["records"], packet["chars"]), ([], 0))


if __name__ == "__main__":
    unittest.main()
