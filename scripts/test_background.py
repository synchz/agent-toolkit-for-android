"""Tests of the background decision, backoff and migration checks, and of the
offline sync scenarios with their negative controls."""

import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import background as bg  # noqa: E402
import syncscenarios as sc  # noqa: E402


def work(**changes):
    base = dict(lifetime="screen", deadline="none", durable=False, user_visible=False)
    base.update(changes)
    return bg.classify_work(**base)


class DecisionCase(unittest.TestCase):
    def test_screen_bound_work_is_a_scoped_coroutine(self):
        got = work()
        self.assertEqual(got["choice"], "scoped-coroutine")
        self.assertIn("persistent-work", got["rejected"])
        self.assertNotIn("scoped-coroutine", got["rejected"])

    def test_work_that_must_survive_exit_is_persistent(self):
        got = work(lifetime="survives-exit", durable=True, network="unmetered",
                   battery_sensitive=True)
        self.assertEqual(got["choice"], "persistent-work")
        self.assertEqual(got["constraints"], ["network:unmetered", "battery-not-low",
                                              "retry-with-backoff"])
        self.assertIn("scoped-coroutine", got["rejected"])

    def test_durable_work_is_persistent_even_for_a_session(self):
        self.assertEqual(work(lifetime="app-session", durable=True)["choice"], "persistent-work")

    def test_visible_long_work_is_a_foreground_service(self):
        got = work(lifetime="app-session", user_visible=True, expected_seconds=1800)
        self.assertEqual(got["choice"], "foreground-service")
        self.assertIn("a visible notification", got["requires"])

    def test_visible_durable_short_work_stays_persistent(self):
        self.assertEqual(work(lifetime="survives-exit", durable=True, user_visible=True,
                              expected_seconds=30)["choice"], "persistent-work")

    def test_exact_alarm_only_when_the_user_asked_for_the_time(self):
        asked = work(deadline="exact", user_requested_time=True, lifetime="survives-exit")
        self.assertEqual(asked["choice"], "exact-alarm")
        self.assertTrue(asked["requires"])
        unasked = work(deadline="exact", lifetime="survives-exit", durable=True)
        self.assertEqual(unasked["choice"], "persistent-work")
        self.assertIn("exact-alarm", unasked["rejected"])

    def test_every_decision_records_a_reason(self):
        for kwargs in ({}, {"durable": True}, {"deadline": "exact", "user_requested_time": True},
                       {"lifetime": "app-session", "user_visible": True}):
            got = work(**kwargs)
            self.assertIn(got["choice"], bg.CHOICES)
            self.assertTrue(got["reason"])
            self.assertNotIn(got["choice"], got["rejected"])
            self.assertTrue(got["rejected"])
            self.assertTrue(set(got["rejected"]) <= set(bg.CHOICES))

    def test_bad_values(self):
        for kwargs in ({"lifetime": "forever"}, {"deadline": "soon"}, {"network": "5g"},
                       {"expected_seconds": -1}, {"expected_seconds": "x"}):
            with self.subTest(kwargs), self.assertRaises(ValueError):
                work(**kwargs)


class BackoffCase(unittest.TestCase):
    def test_schedule_grows_and_is_capped(self):
        self.assertEqual(bg.backoff_schedule(5, 30, 100), [30, 60, 100, 100, 100])
        self.assertEqual(bg.backoff_schedule(0), [])
        with self.assertRaises(ValueError):
            bg.backoff_schedule(1, 0)

    def test_observed_delays(self):
        self.assertEqual(bg.check_backoff(bg.backoff_schedule(6)), [])
        for delays, part in (([], "no retry"), ([30, 0, 60], "not positive"),
                             ([30, 60, 30], "decrease"), ([30, 9000], "cap"),
                             ([30, 30, 30], "do not grow"), ([1, 2, 4], "sooner")):
            with self.subTest(delays):
                self.assertTrue(any(part in p for p in bg.check_backoff(delays)))


class MigrationCase(unittest.TestCase):
    def steps(self):
        return [{"from": 1, "to": 2}, {"from": 2, "to": 3}, {"from": 3, "to": 4}]

    def test_complete_chain(self):
        self.assertEqual(bg.check_migrations([1, 2, 3, 4], self.steps(), 4), [])

    def test_gap_duplicate_backward_and_loop(self):
        gap = [{"from": 1, "to": 2}, {"from": 3, "to": 4}]
        self.assertTrue(any("version 1 cannot reach" in p for p in bg.check_migrations([1, 3], gap, 4)))
        dup = self.steps() + [{"from": 2, "to": 4}]
        self.assertTrue(any("two migrations" in p for p in bg.check_migrations([1], dup, 4)))
        back = self.steps() + [{"from": 5, "to": 4}]
        self.assertTrue(any("does not move forward" in p for p in bg.check_migrations([1], back, 4)))
        loop = [{"from": 1, "to": 2}, {"from": 2, "to": 1}]
        self.assertTrue(bg.check_migrations([1], loop, 4))

    def test_destructive_step_needs_approval(self):
        steps = self.steps()
        steps[1]["destructive"] = True
        self.assertTrue(any("no approval" in p for p in bg.check_migrations([1], steps, 4)))
        steps[1]["approved"] = True
        self.assertEqual(bg.check_migrations([1], steps, 4), [])

    def test_migration_out_of_the_latest_version(self):
        steps = self.steps() + [{"from": 4, "to": 5}]
        self.assertTrue(any("out of it" in p for p in bg.check_migrations([1], steps, 4)))

    def test_unsupported_old_version_without_a_path(self):
        self.assertTrue(bg.check_migrations([0, 1], self.steps(), 4))


class SyncScenarioCase(unittest.TestCase):
    def test_reference_client_passes_every_scenario(self):
        self.assertEqual(sc.run_scenarios(sc.ReferenceClient), {})

    def test_five_scenarios(self):
        self.assertEqual(len(sc.SCENARIOS), 5)

    def test_queue_lost_on_restart_is_caught(self):
        failures = sc.run_scenarios(sc.MemoryOnlyClient)
        self.assertEqual(list(failures), ["s_offline_survives_recreation"])

    def test_new_id_on_retry_is_caught(self):
        failures = sc.run_scenarios(sc.NewIdOnRetryClient)
        self.assertIn("s_lost_ack_creates_one_record", failures)
        self.assertTrue(any("2 remote records" in p
                            for p in failures["s_lost_ack_creates_one_record"]))

    def test_missing_backoff_is_caught(self):
        failures = sc.run_scenarios(sc.NoBackoffClient)
        self.assertEqual(list(failures), ["s_retry_backoff"])

    def test_non_idempotent_service_is_caught(self):
        failures = sc.run_scenarios(sc.ReferenceClient,
                                    lambda **kw: sc.Server(idempotent=False, **kw))
        self.assertIn("s_lost_ack_creates_one_record", failures)

    def test_duplicate_record_on_the_client_is_sent_once(self):
        server = sc.Server()
        client = sc.ReferenceClient(server)
        client.record("x", {})
        client.record("x", {})
        self.assertEqual(client.pending(), ["x"])

    def test_nothing_is_sent_offline_and_nothing_is_lost(self):
        server = sc.Server()
        client = sc.ReferenceClient(server)
        client.record("x", {})
        self.assertEqual((client.tick(), server.ids(), client.pending()), (0, [], ["x"]))


if __name__ == "__main__":
    unittest.main()
