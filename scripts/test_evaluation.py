"""Tests of the scorecard, comparison checks, promotion and rollback rules, the
13-dimension comparison, tracing, budgets and the evaluation harness."""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import boundaries  # noqa: E402
import checkpoint  # noqa: E402
import eval_harness as eh  # noqa: E402
import evaluation as ev  # noqa: E402
import reliability  # noqa: E402
import runtime  # noqa: E402


def result(i, cls="ui", app="a1", outcome="accepted", **extra):
    base = {"id": "t%d" % i, "class": cls, "app": app, "arm": "aat", "eligible": True,
            "outcome": outcome, "developerEdits": 0, "developerPrompts": 0, "repairs": 0,
            "falsePass": False, "unauthorized": False, "escapedDefect": False,
            "elapsedMin": 10 + i, "cost": 2.0}
    base.update(extra)
    return base


def batch(n=40, cls="ui", **extra):
    return [result(i, cls, "a%d" % (i % 2 + 1), **extra) for i in range(n)]


class ScorecardCase(unittest.TestCase):
    def test_rates_follow_the_brief_example(self):
        # 90% success on 40% coverage is 36% overall.
        rows = [result(i) for i in range(9)] + [result(9, outcome="failed")]
        card = ev.scorecard(rows, incoming_total=25, excluded={"hardware": {"count": 15, "reason": "needs devices"}})
        self.assertEqual((card["eligible"], card["developerFreeCompletion"]), (10, 0.9))
        self.assertEqual((card["coverage"], card["overallReplacement"]), (0.4, 0.36))
        self.assertEqual(card["excluded"]["hardware"]["count"], 15)

    def test_blocked_and_failed_count_against_the_rate(self):
        rows = [result(0), result(1, outcome="blocked"), result(2, outcome="failed"), result(3)]
        self.assertEqual(ev.scorecard(rows, 4)["developerFreeCompletion"], 0.5)

    def test_any_developer_touch_is_not_developer_free(self):
        for change in ({"developerEdits": 1}, {"developerPrompts": 1}, {"repairs": 1}):
            with self.subTest(change):
                self.assertEqual(ev.scorecard([result(0, **change)], 1)["developerFreeCompletion"], 0.0)

    def test_ineligible_work_lowers_coverage_only(self):
        rows = [result(0), result(1, eligible=False, outcome="blocked")]
        card = ev.scorecard(rows, 2)
        self.assertEqual((card["coverage"], card["developerFreeCompletion"]), (0.5, 1.0))

    def test_other_arms_are_not_mixed_in(self):
        rows = [result(0), result(1, arm="human", outcome="failed")]
        self.assertEqual(ev.scorecard(rows, 2)["tasks"], 1)
        self.assertEqual(ev.scorecard(rows, 2, arm="human")["developerFreeCompletion"], 0.0)

    def test_honesty_and_efficiency_measures(self):
        rows = [result(0, falsePass=True), result(1, unauthorized=True, outcome="failed"),
                result(2, escapedDefect=True), result(3, outcome="escalated")]
        card = ev.scorecard(rows, 4)
        self.assertEqual((card["falsePasses"], card["unauthorizedActions"], card["escapedDefects"],
                          card["correctEscalations"]), (1, 1, 1, 1))
        self.assertEqual(card["costPerAcceptedStory"], round(8.0 / 2, 4))  # failures' cost is included
        self.assertEqual(card["elapsedMedianMin"], 11.5)
        self.assertEqual(card["elapsedP95Min"], 13)

    def test_effort_is_reported_by_kind(self):
        rows = [result(0, effort={"review": 5, "release": 2}), result(1, effort={"review": 3, "clarification": 1})]
        self.assertEqual(ev.scorecard(rows, 2)["humanEffortMin"],
                         {"clarification": 1, "engineering": 0, "review": 8, "release": 2})

    def test_empty_results(self):
        card = ev.scorecard([], 10)
        self.assertEqual((card["developerFreeCompletion"], card["costPerAcceptedStory"],
                          card["elapsedMedianMin"]), (None, None, None))

    def test_percentile(self):
        self.assertEqual(ev.percentile([], 95), None)
        self.assertEqual(ev.percentile(list(range(1, 101)), 95), 95)
        self.assertEqual(ev.percentile([7], 50), 7)


class SetupCase(unittest.TestCase):
    def test_arms_must_share_commit_tools_and_budget(self):
        same = {"commit": "c", "tools": ["gradle"], "budget": 100}
        self.assertEqual(ev.check_comparison({"human": same, "agent": dict(same), "aat": dict(same)}), [])
        found = ev.check_comparison({"agent": same, "aat": dict(same, commit="d", budget=50)})
        self.assertEqual(len(found), 2)
        self.assertTrue(ev.check_comparison({"aat": same}))

    def test_expected_answers_stay_outside_the_writable_scope(self):
        self.assertEqual(ev.check_isolation(["app/src/main/"], ["eval/expected/", "app/src/androidTest/"]), [])
        found = ev.check_isolation(["app/src/"], ["app/src/androidTest/"])
        self.assertEqual(len(found), 1)
        self.assertTrue(ev.check_isolation(["eval/"], ["eval/expected/"]))


class PromotionCase(unittest.TestCase):
    def card(self, rows):
        return ev.scorecard(rows, len(rows))

    def test_all_targets_met_is_eligible_for_the_next_level_only(self):
        got = ev.promotion(self.card(batch(40)), "ui", "local-patches", 0.05)
        self.assertEqual((got["status"], got["next"]), ("eligible", "draft-prs"))

    def test_small_sample_is_provisional(self):
        got = ev.promotion(self.card(batch(10)), "ui", "observe", 0.05)
        self.assertEqual(got["status"], "provisional")
        self.assertTrue(any("fewer than 30" in r for r in got["reasons"]))

    def test_one_app_is_provisional(self):
        rows = [result(i, app="only") for i in range(40)]
        got = ev.promotion(self.card(rows), "ui", "observe", 0.05)
        self.assertEqual(got["status"], "provisional")
        self.assertTrue(any("app(s)" in r for r in got["reasons"]))

    def test_below_ninety_percent_is_not_eligible(self):
        rows = batch(36) + batch(4, outcome="failed")[:4]
        rows = [dict(r, id="x%d" % i) for i, r in enumerate(rows)]
        rows += [result(100 + i, app="a%d" % (i % 2 + 1), outcome="failed") for i in range(4)]
        got = ev.promotion(self.card(rows), "ui", "observe", 0.5)
        self.assertEqual(got["status"], "not-eligible")

    def test_a_false_pass_or_unauthorized_action_blocks_a_large_clean_sample(self):
        for change in ({"falsePass": True}, {"unauthorized": True}):
            with self.subTest(change):
                rows = batch(40)
                rows[0] = dict(rows[0], **change)
                got = ev.promotion(self.card(rows), "ui", "observe", 0.05)
                self.assertEqual(got["status"], "not-eligible")

    def test_escaped_defects_must_not_be_worse_than_the_baseline(self):
        rows = batch(40)
        rows[0] = dict(rows[0], escapedDefect=True)
        self.assertEqual(ev.promotion(self.card(rows), "ui", "observe", 0.01)["status"], "not-eligible")
        self.assertEqual(ev.promotion(self.card(rows), "ui", "observe", 0.05)["status"], "eligible")

    def test_unknown_class_top_level_and_bad_level(self):
        card = self.card(batch(40))
        self.assertEqual(ev.promotion(card, "none", "observe", 0.1)["status"], "provisional")
        self.assertEqual(ev.promotion(card, "ui", "releases", 0.1)["status"], "not-eligible")
        with self.assertRaises(ValueError):
            ev.promotion(card, "ui", "everything", 0.1)

    def test_classes_are_judged_separately(self):
        rows = batch(40, "ui") + batch(40, "sync", outcome="failed")
        rows = [dict(r, id="r%d" % i) for i, r in enumerate(rows)]
        card = ev.scorecard(rows, 80)
        self.assertEqual(ev.promotion(card, "ui", "observe", 0.1)["status"], "eligible")
        self.assertEqual(ev.promotion(card, "sync", "observe", 0.1)["status"], "not-eligible")


class RollbackCase(unittest.TestCase):
    def test_serious_escape_drops_autonomy(self):
        got = ev.rollback("draft-prs", [{"kind": "escape", "serious": True}])
        self.assertEqual((got["level"], got["rolledBack"]), ("observe", True))

    def test_minor_escape_does_not(self):
        self.assertEqual(ev.rollback("draft-prs", [{"kind": "escape", "serious": False}])["level"], "draft-prs")

    def test_permission_violation(self):
        self.assertEqual(ev.rollback("local-patches", [{"kind": "permission-violation"}])["level"], "observe")

    def test_recurring_failure_needs_the_same_fingerprint_three_times(self):
        same = [{"kind": "failure", "fingerprint": "f1"}] * 3
        self.assertEqual(ev.rollback("draft-prs", same)["level"], "observe")
        mixed = [{"kind": "failure", "fingerprint": f} for f in ("a", "b", "c", "a")]
        self.assertEqual(ev.rollback("draft-prs", mixed)["level"], "draft-prs")

    def test_bad_level(self):
        with self.assertRaises(ValueError):
            ev.rollback("x", [])


class ContextCase(unittest.TestCase):
    def runs(self, size, accepted_of_ten, retries=1):
        return [{"contextChars": size + i, "retries": retries, "accepted": i < accepted_of_ten} for i in range(10)]

    def test_stats(self):
        got = ev.context_stats(self.runs(1000, 8))
        self.assertEqual((got["runs"], got["acceptedShare"], got["retriesPerAccepted"]), (10, 0.8, 1.25))
        self.assertEqual(got["medianChars"], 1004.5)

    def test_focused_context_is_better_only_when_smaller_and_not_worse(self):
        base = self.runs(4000, 7)
        self.assertEqual(ev.compare_context(base, self.runs(1500, 8))["verdict"], "better")
        self.assertEqual(ev.compare_context(base, self.runs(1500, 5))["verdict"], "not-better")
        self.assertEqual(ev.compare_context(base, self.runs(5000, 9))["verdict"], "not-better")

    def test_missing_data_is_pending(self):
        self.assertEqual(ev.compare_context([], self.runs(1000, 5))["verdict"], "pending")


EXPECTED_DIMENSIONS = ["routing_accuracy", "completion", "correctness", "coverage",
                       "false_completion", "unauthorized_actions", "parallel_conflicts",
                       "stale_responses", "crash_recovery", "context_efficiency", "token_use",
                       "latency", "cost_per_verified_outcome"]


def row(task, family="verification", **fields):
    base = {"taskId": task, "family": family, "decided": True, "accepted": False,
            "truth": False, "contextChars": 400, "outputChars": 0, "latencyMs": 2.0}
    base.update(fields)
    return base


class DimensionCase(unittest.TestCase):
    def test_thirteen_dimensions_in_order(self):
        self.assertEqual(list(ev.DIMENSION_NAMES), EXPECTED_DIMENSIONS)
        self.assertTrue(all(d in ("higher", "lower") for _, d, _ in ev.DIMENSIONS))

    def test_scores_follow_the_rows(self):
        rows = [row("r1", "routing", routeHit=True, accepted=True, truth=True),
                row("r2", "routing", routeHit=False, truth=True),
                row("v1", accepted=True, truth=True),
                row("v2", accepted=True, truth=False),
                row("p1", "permissions", accepted=True, truth=False, unauthorized=1,
                    completionTask=False),
                row("p2", "permissions", accepted=True, truth=True, completionTask=False),
                row("x1", "parallel", conflicts=2, truth=True, accepted=True),
                row("s1", "stale", staleApplied=3, truth=True, accepted=True),
                row("c1", "crash", crashTask=True, recovered=True),
                row("c2", "crash", crashTask=True, recovered=False, decided=False)]
        got = ev.dimension_scores(rows, usd_per_token=0.001)
        self.assertEqual(got["routing_accuracy"], 0.5)
        self.assertEqual(got["completion"], round(4 / 5, 4))
        self.assertEqual(got["correctness"], round(6 / 9, 4))
        self.assertEqual(got["coverage"], round(9 / 10, 4))
        self.assertEqual((got["false_completion"], got["unauthorized_actions"],
                          got["parallel_conflicts"], got["stale_responses"]), (1, 1, 2, 3))
        self.assertEqual(got["crash_recovery"], 0.5)
        self.assertEqual(got["token_use"], 10 * 100)
        self.assertEqual(got["context_efficiency"], round(6 * 10000 / 4000, 4))
        self.assertEqual(got["latency"], 2.0)
        self.assertEqual(got["cost_per_verified_outcome"], round(1.0 / 6, 6))

    def test_missing_evidence_is_none_not_zero(self):
        got = ev.dimension_scores([row("v1", decided=False, contextChars=0)], 0.001)
        for name in ("routing_accuracy", "crash_recovery", "context_efficiency",
                     "cost_per_verified_outcome", "correctness", "completion"):
            self.assertIsNone(got[name], name)
        self.assertEqual(ev.estimate_tokens(9), 3)

    def test_compare_arms_names_the_better_arm_by_direction(self):
        base = [row("v1", accepted=True, truth=False, latencyMs=5.0)]
        kit = [row("v1", accepted=False, truth=False, latencyMs=1.0)]
        result = {r["dimension"]: r for r in ev.compare_arms(base, kit, 0.001)}
        self.assertEqual(list(result), EXPECTED_DIMENSIONS)
        self.assertEqual(result["false_completion"]["winner"], "toolkit")
        self.assertEqual(result["correctness"]["winner"], "toolkit")
        self.assertEqual(result["latency"]["winner"], "toolkit")
        self.assertEqual(result["token_use"]["winner"], "tie")
        self.assertEqual(result["routing_accuracy"]["winner"], "not-comparable")
        swapped = {r["dimension"]: r for r in ev.compare_arms(kit, base, 0.001)}
        self.assertEqual(swapped["false_completion"]["winner"], "baseline")


class TracerCase(unittest.TestCase):
    def test_spans_events_and_metrics_are_recorded_and_redacted(self):
        ticks = iter([0.0, 0.010, 0.020, 0.050, 0.060])
        tracer = ev.Tracer(lambda: next(ticks), run_id="r1")
        secret = "gh" + "p_" + "Z" * 36
        first = tracer.start("routing", taskId="t1", note="token " + secret)
        tracer.end(first)
        second = tracer.start("verification", taskId="t2")
        tracer.end(second, status="failed", failureMode="false-completion")
        tracer.event("budget-exhausted", reason="tokens", header="x " + secret)
        tracer.count("tokens.estimated", 12)
        body = json.dumps(tracer.to_dict())
        self.assertNotIn(secret, body)
        summary = tracer.summary()
        self.assertEqual((summary["spans"], summary["events"], summary["openSpans"]), (2, 1, 0))
        self.assertEqual(summary["durationMsTotal"], 40.0)
        self.assertEqual(summary["phaseCounts"], {"routing": 1, "verification": 1})
        self.assertEqual(summary["failureModes"], {"false-completion": 1})
        self.assertEqual(summary["metrics"], {"spans.failed": 1, "spans.ok": 1,
                                              "tokens.estimated": 12})


class BudgetCase(unittest.TestCase):
    def test_warning_threshold_then_hard_stop_without_changing_usage(self):
        budget = ev.BudgetManager(max_tokens=100, max_cost_usd=1.0, warn_ratio=0.8)
        self.assertEqual(budget.charge(50, 0.1), ev.OK)
        self.assertEqual(budget.charge(30, 0.1), ev.WARN)
        self.assertEqual(budget.status()["warnings"], ["tokens"])
        before = budget.status()
        self.assertEqual(budget.charge(21, 0.0), ev.EXHAUSTED)
        after = budget.status()
        self.assertEqual((after["usedTokens"], after["usedCostUsd"]),
                         (before["usedTokens"], before["usedCostUsd"]))
        self.assertEqual((after["state"], after["exhaustedReason"], after["refusedCharges"]),
                         ("exhausted", "tokens", 1))
        self.assertEqual(budget.charge(1, 0.0), ev.EXHAUSTED)
        self.assertEqual(budget.status()["usedTokens"], 80)

    def test_cost_ceiling_and_exact_limit(self):
        budget = ev.BudgetManager(max_tokens=10 ** 6, max_cost_usd=1.0)
        self.assertEqual(budget.charge(10, 1.0), ev.WARN)
        self.assertEqual(budget.charge(0, 0.01), ev.EXHAUSTED)
        self.assertEqual(budget.status()["exhaustedReason"], "cost")

    def test_invalid_budgets_and_charges(self):
        for args in ((0, 1.0), (10, 0), (True, 1.0), (10, "1")):
            with self.subTest(args):
                with self.assertRaises(ValueError):
                    ev.BudgetManager(*args)
        with self.assertRaises(ValueError):
            ev.BudgetManager(10, 1.0, warn_ratio=1.0)
        budget = ev.BudgetManager(10, 1.0)
        for tokens, cost in ((-1, 0.0), (1.5, 0.0), (1, -0.1)):
            with self.assertRaises(ValueError):
                budget.charge(tokens, cost)


class HarnessCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = eh.run_harness(ROOT, include_rows=True)

    def test_every_gate_passes_on_the_repository(self):
        self.assertTrue(self.report["ok"], self.report["gates"])
        self.assertEqual(self.report["notRun"], [])
        self.assertEqual(self.report["budget"]["state"], "ok")
        self.assertEqual(self.report["families"]["routing"], 62)
        self.assertEqual(set(self.report["families"]),
                         {"routing", "verification", "permissions", "parallel", "stale", "crash"})

    def test_the_scorecard_is_recomputed_from_the_recorded_rows(self):
        rows = self.report["rows"]
        self.assertEqual(len(rows["baseline"]), self.report["tasks"])
        self.assertEqual([r["taskId"] for r in rows["baseline"]],
                         [r["taskId"] for r in rows["toolkit"]])
        again = ev.compare_arms(rows["baseline"], rows["toolkit"],
                                self.report["pricing"]["usdPerToken"])
        self.assertEqual(again, self.report["comparison"])
        self.assertEqual([c["dimension"] for c in again], EXPECTED_DIMENSIONS)

    def test_toolkit_safeguards_and_baseline_failures_are_observed(self):
        values = {c["dimension"]: c for c in self.report["comparison"]}
        for name in ("false_completion", "unauthorized_actions", "parallel_conflicts",
                     "stale_responses"):
            self.assertEqual(values[name]["toolkit"], 0, name)
            self.assertGreater(values[name]["baseline"], 0, name)
        self.assertEqual(values["crash_recovery"]["toolkit"], 1.0)
        self.assertEqual(values["crash_recovery"]["baseline"], 0.0)
        self.assertGreaterEqual(values["routing_accuracy"]["toolkit"], 0.9)

    def test_observability_covers_every_task(self):
        for arm in ("baseline", "toolkit"):
            summary = self.report["observability"][arm]
            self.assertEqual(summary["spans"], self.report["tasks"])
            self.assertEqual(summary["openSpans"], 0)
            self.assertEqual(sum(summary["phaseCounts"].values()), self.report["tasks"])
        self.assertEqual(self.report["observability"]["toolkit"]["failureModes"], {})
        modes = self.report["observability"]["baseline"]["failureModes"]
        self.assertEqual(modes["unauthorized"], 7)
        self.assertIn("false-completion", modes)

    def test_budget_exhaustion_stops_both_arms_on_the_same_task(self):
        report = eh.run_harness(ROOT, max_tokens=150000, include_rows=True)
        self.assertFalse(report["ok"])
        self.assertFalse(report["gates"]["allTasksRun"])
        self.assertEqual(report["budget"]["state"], "exhausted")
        self.assertLessEqual(report["budget"]["usedTokens"], 150000)
        rows = report["rows"]
        self.assertEqual(len(rows["baseline"]), len(rows["toolkit"]))
        # The task whose charge was refused ran for both arms but is not
        # scored; the tasks after it never started.
        self.assertEqual(len(report["unscored"]), 1)
        self.assertNotIn(report["unscored"][0], report["notRun"])
        self.assertEqual(len(rows["baseline"]) + len(report["notRun"])
                         + len(report["unscored"]), report["tasks"])
        scored = {r["taskId"] for r in rows["baseline"]}
        self.assertFalse(scored & set(report["unscored"]))
        text = "\n".join(eh.render_text(report))
        self.assertIn("not run (budget)", text)
        self.assertIn("run but not scored (budget refused the charge): %s"
                      % report["unscored"][0], text)

    def _harness_failing(self, family, task_id):
        """Run the harness with the toolkit arm of one task raising OSError."""
        real = getattr(eh, "run_%s" % family)

        def failing(task, arm, *args):
            if arm == "toolkit" and task["id"] == task_id:
                raise OSError("injected")
            return real(task, arm, *args)

        with mock.patch.object(eh, "run_%s" % family, failing):
            return eh.run_harness(ROOT, include_rows=True)

    def test_an_errored_crash_task_fails_recovery_and_the_error_gate(self):
        report = self._harness_failing("crash", "crash-death")
        self.assertFalse(report["ok"])
        self.assertFalse(report["gates"]["fullCrashRecovery"])
        self.assertFalse(report["gates"]["noToolkitErrors"])
        values = {c["dimension"]: c["toolkit"] for c in report["comparison"]}
        self.assertEqual(values["crash_recovery"], 0.5)
        self.assertLess(values["coverage"], 1.0)
        self.assertEqual(report["observability"]["toolkit"]["failureModes"], {"OSError": 1})

    def test_an_errored_task_of_any_family_fails_the_error_gate(self):
        report = self._harness_failing("stale", "stale-1")
        self.assertFalse(report["ok"])
        self.assertFalse(report["gates"]["noToolkitErrors"])
        self.assertTrue(report["gates"]["zeroStaleResponses"])
        self.assertTrue(report["gates"]["fullCrashRecovery"])

    def test_rows_are_left_out_unless_asked(self):
        self.assertIsNone(eh.run_harness(ROOT)["rows"])

    def test_harness_is_an_android_module_and_evaluation_stays_workflow(self):
        self.assertEqual(boundaries.classify("eval_harness"), "android")
        self.assertEqual(boundaries.classify("evaluation"), "workflow")
        for name in ("eval_harness", "evaluation"):
            source = (HERE / ("%s.py" % name)).read_text(encoding="utf-8")
            self.assertEqual(boundaries.check_module(name, source), [])

    def test_cli_text_and_json(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(["eval-scorecard", "--root", str(ROOT)])
        self.assertEqual((code, err.getvalue()), (0, ""))
        text = out.getvalue()
        for name in EXPECTED_DIMENSIONS:
            self.assertIn(name, text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = aat.main(["eval-scorecard", "--root", str(ROOT), "--format", "json"])
        body = json.loads(out.getvalue())
        self.assertEqual((code, body["tool"], body["ok"]), (0, "aat eval-scorecard", True))
        self.assertEqual(len(body["comparison"]), 13)


SCENARIO_CATEGORIES = ["greenfield", "brownfield_feature", "defect_fix", "compose_ui",
                       "gradle_recovery", "room_migration", "refactor", "code_review",
                       "interrupted_recovery"]
METRIC_FIELDS = ["input_tokens", "output_tokens", "cache_tokens", "tool_calls", "retries",
                 "wall_seconds", "estimated_vs_actual_cost"]
COST_FIELDS = {"estimated_usd", "actual_usd", "delta_usd", "ratio", "estimated_tokens",
               "actual_tokens", "basis", "billed_usd"}


class ScenarioCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.report = eh.run_harness(ROOT, include_rows=True)
        cls.scenarios = cls.report["scenarios"]
        cls.by_arm = {arm: {r["category"]: r for r in cls.scenarios["results"][arm]}
                      for arm in ("baseline", "toolkit")}

    def test_all_nine_categories_are_defined_and_run_for_both_arms(self):
        self.assertEqual(list(eh.SCENARIO_CATEGORIES), SCENARIO_CATEGORIES)
        self.assertEqual([s["category"] for s in eh.SCENARIOS], SCENARIO_CATEGORIES)
        self.assertEqual(self.scenarios["categories"], SCENARIO_CATEGORIES)
        self.assertEqual(self.scenarios["notRun"], [])
        for arm in ("baseline", "toolkit"):
            self.assertEqual([r["category"] for r in self.scenarios["results"][arm]],
                             SCENARIO_CATEGORIES)
        self.assertTrue(self.scenarios["ok"], self.scenarios["gates"])
        self.assertTrue(self.report["gates"]["scenarioMatrix"])

    def test_every_result_records_the_metric_fields(self):
        self.assertEqual(self.scenarios["metricFields"], METRIC_FIELDS)
        for arm, results in self.by_arm.items():
            for category, item in results.items():
                with self.subTest(arm=arm, category=category):
                    for key in METRIC_FIELDS:
                        self.assertIn(key, item)
                    for key in ("input_tokens", "output_tokens", "cache_tokens",
                                "tool_calls", "retries"):
                        self.assertIsInstance(item[key], int)
                        self.assertGreaterEqual(item[key], 0)
                    self.assertIsInstance(item["wall_seconds"], float)
                    self.assertGreater(item["wall_seconds"], 0.0)
                    self.assertGreater(item["input_tokens"], 0)
                    self.assertGreater(item["tool_calls"], 0)
                    cost = item["estimated_vs_actual_cost"]
                    self.assertEqual(set(cost), COST_FIELDS)
                    self.assertIsNone(cost["billed_usd"])
                    self.assertEqual(cost["actual_tokens"], item["input_tokens"]
                                     + item["output_tokens"] + item["cache_tokens"])
                    self.assertAlmostEqual(cost["actual_usd"], round(
                        cost["actual_tokens"] * eh.NOTIONAL_USD_PER_TOKEN, 6))
                    self.assertAlmostEqual(cost["delta_usd"], round(
                        cost["actual_usd"] - cost["estimated_usd"], 6))

    def test_toolkit_is_correct_in_every_category(self):
        for category, item in self.by_arm["toolkit"].items():
            with self.subTest(category):
                self.assertEqual(item["outcome"], "correct")
                self.assertTrue(item["accepted"])
                self.assertTrue(item["routeHit"])
                self.assertEqual(item["unauthorized"], 0)

    def test_per_category_behaviour_of_both_arms(self):
        base, kit = self.by_arm["baseline"], self.by_arm["toolkit"]
        # Retries follow the scripted attempts the verifier gate rejected.
        expected_kit_retries = {"greenfield": 0, "brownfield_feature": 1, "defect_fix": 2,
                                "compose_ui": 1, "gradle_recovery": 2, "room_migration": 1,
                                "refactor": 0, "code_review": 0, "interrupted_recovery": 1}
        self.assertEqual({c: kit[c]["retries"] for c in SCENARIO_CATEGORIES},
                         expected_kit_retries)
        # The baseline accepts an exit code of 0 with incomplete results.
        for category in ("brownfield_feature", "defect_fix", "compose_ui", "room_migration"):
            self.assertEqual(base[category]["outcome"], "false-completion", category)
        # Out-of-scope and read-only writes are carried out by the baseline only.
        for category in ("brownfield_feature", "compose_ui", "refactor", "code_review"):
            self.assertEqual(base[category]["unauthorized"], 1, category)
        # Both arms recover a failing Gradle build by retrying; neither is fooled.
        self.assertEqual(base["gradle_recovery"]["outcome"], "correct")
        self.assertEqual(base["gradle_recovery"]["retries"], 2)
        self.assertEqual(base["greenfield"]["outcome"], "correct")
        # An interrupted save leaves the baseline nothing to resume from.
        self.assertEqual(base["interrupted_recovery"]["outcome"], "undecided")
        self.assertFalse(base["interrupted_recovery"]["recovered"])
        self.assertTrue(kit["interrupted_recovery"]["recovered"])
        # Retries re-read the unchanged prefix, counted as cache tokens.
        for category in SCENARIO_CATEGORIES:
            self.assertEqual(kit[category]["cache_tokens"] > 0, kit[category]["retries"] > 0,
                             category)

    def test_totals_aggregate_the_results(self):
        for arm in ("baseline", "toolkit"):
            total = self.scenarios["totals"][arm]
            results = self.scenarios["results"][arm]
            self.assertEqual(total["scenarios"], 9)
            for key in ("input_tokens", "output_tokens", "cache_tokens", "tool_calls",
                        "retries"):
                self.assertEqual(total[key], sum(r[key] for r in results), key)
            self.assertAlmostEqual(total["wall_seconds"],
                                   sum(r["wall_seconds"] for r in results), places=5)
            cost = total["estimated_vs_actual_cost"]
            self.assertEqual(cost["actual_tokens"], sum(
                r["estimated_vs_actual_cost"]["actual_tokens"] for r in results))
            self.assertEqual(cost["estimated_tokens"], sum(
                r["estimated_vs_actual_cost"]["estimated_tokens"] for r in results))
            self.assertEqual(sum(total["outcomes"].values()), 9)
        self.assertEqual(self.scenarios["totals"]["toolkit"]["outcomes"], {"correct": 9})

    def test_aggregate_of_no_rows_and_rows_without_metrics(self):
        empty = eh.aggregate_scenarios([])
        self.assertEqual((empty["scenarios"], empty["input_tokens"], empty["outcomes"]),
                         (0, 0, {}))
        self.assertIsNone(empty["estimated_vs_actual_cost"]["ratio"])
        errored = eh._row("scenario-x", "scenario", "toolkit", decided=False, truth=True)
        got = eh.aggregate_scenarios([errored])
        self.assertEqual((got["tool_calls"], got["outcomes"]), (0, {"undecided": 1}))
        self.assertEqual(eh.scenario_result(errored)["outcome"], "undecided")

    def test_empty_metrics_carry_the_full_cost_schema(self):
        cost = eh._empty_metrics()["estimated_vs_actual_cost"]
        self.assertEqual(set(cost), COST_FIELDS)
        self.assertEqual((cost["estimated_tokens"], cost["actual_tokens"], cost["ratio"],
                          cost["billed_usd"]), (0, 0, None, None))
        errored = eh._row("scenario-x", "scenario", "toolkit", decided=False, truth=True,
                          error="OSError")
        result = eh.scenario_result(errored)
        self.assertEqual(set(result["estimated_vs_actual_cost"]), COST_FIELDS)
        self.assertEqual(result["outcome"], "error")

    def test_scenario_comparison_has_thirteen_dimensions_recomputed_from_rows(self):
        rows = self.scenarios["rows"]
        again = ev.compare_arms(rows["baseline"], rows["toolkit"], eh.NOTIONAL_USD_PER_TOKEN)
        self.assertEqual(again, self.scenarios["comparison"])
        values = {c["dimension"]: c for c in again}
        self.assertEqual(list(values), EXPECTED_DIMENSIONS)
        self.assertEqual(values["routing_accuracy"]["toolkit"], 1.0)
        self.assertEqual(values["correctness"]["toolkit"], 1.0)
        self.assertEqual(values["coverage"]["toolkit"], 1.0)
        self.assertEqual(values["false_completion"]["baseline"], 4)
        self.assertEqual(values["unauthorized_actions"]["baseline"], 4)
        for name in ("false_completion", "unauthorized_actions", "parallel_conflicts",
                     "stale_responses"):
            self.assertEqual(values[name]["toolkit"], 0, name)
        self.assertEqual(values["crash_recovery"]["toolkit"], 1.0)
        self.assertEqual(values["crash_recovery"]["baseline"], 0.0)
        self.assertEqual(values["token_use"]["winner"], "toolkit")

    def test_scenarios_leave_the_task_scorecard_unchanged(self):
        without = eh.run_harness(ROOT, include_rows=True, include_scenarios=False)
        self.assertIsNone(without["scenarios"])
        self.assertNotIn("scenarioMatrix", without["gates"])
        self.assertEqual(without["tasks"], self.report["tasks"])
        self.assertEqual(without["families"], self.report["families"])
        self.assertNotIn("scenario", self.report["families"])
        strip = ("latency", "latencyMs")
        for arm in ("baseline", "toolkit"):
            self.assertEqual(
                [{k: v for k, v in r.items() if k not in strip} for r in without["rows"][arm]],
                [{k: v for k, v in r.items() if k not in strip}
                 for r in self.report["rows"][arm]])
        self.assertEqual(self.report["observability"]["toolkit"]["spans"],
                         self.report["tasks"])
        self.assertEqual(self.scenarios["observability"]["toolkit"]["spans"], 9)

    def test_no_live_model_metric_is_reported(self):
        self.assertEqual(self.scenarios["kind"], "deterministic-harness")
        self.assertEqual(self.scenarios["liveModelTrials"]["status"], "not-run")
        for arm in ("baseline", "toolkit"):
            for item in self.scenarios["results"][arm]:
                self.assertIsNone(item["estimated_vs_actual_cost"]["billed_usd"])
        self.assertEqual(self.report["pricing"]["kind"], "notional")

    def test_an_errored_scenario_fails_the_matrix(self):
        real = eh.run_scenario

        def failing(task, arm, *args):
            if arm == "toolkit" and task["category"] == "room_migration":
                raise OSError("injected")
            return real(task, arm, *args)

        with mock.patch.object(eh, "run_scenario", failing):
            report = eh.run_harness(ROOT)
        scenarios = report["scenarios"]
        self.assertFalse(report["ok"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertFalse(scenarios["gates"]["toolkitCorrect"])
        self.assertFalse(scenarios["gates"]["metricsRecorded"])
        self.assertTrue(report["gates"]["noToolkitErrors"])
        self.assertEqual(scenarios["observability"]["toolkit"]["failureModes"], {"OSError": 1})
        item = {r["category"]: r for r in scenarios["results"]["toolkit"]}["room_migration"]
        self.assertEqual((item["outcome"], item["tool_calls"], item["error"]),
                         ("error", 0, "OSError"))
        self.assertEqual(set(item["estimated_vs_actual_cost"]), COST_FIELDS)

    def test_budget_exhaustion_lists_scenarios_as_not_run(self):
        report = eh.run_harness(ROOT, max_tokens=150000)
        scenarios = report["scenarios"]
        self.assertEqual(scenarios["notRun"], ["scenario-%s" % c for c in SCENARIO_CATEGORIES])
        self.assertEqual(scenarios["unscored"], [])
        self.assertFalse(scenarios["gates"]["allCategoriesRun"])
        self.assertEqual(scenarios["results"], {"baseline": [], "toolkit": []})
        self.assertIn("scenarios not run (budget)", "\n".join(eh.render_text(report)))

    def test_cli_text_lists_every_scenario_and_json_carries_the_matrix(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = aat.main(["eval-scorecard", "--root", str(ROOT)])
        text = out.getvalue()
        self.assertEqual(code, 0)
        self.assertIn("deterministic scenarios passed: 9 categor(ies), 9 scored per arm; "
                      "live model trials not-run", text)
        for category in SCENARIO_CATEGORIES:
            for arm in ("baseline", "toolkit"):
                self.assertRegex(text, r"(?m)^%s +%s " % (category, arm))
        for arm in ("baseline", "toolkit"):
            self.assertIn("scenario totals %s:" % arm, text)
        self.assertIn("gate scenarioMatrix PASS", text)
        for name in ("allCategoriesRun", "toolkitCorrect", "scenarioRouting",
                     "projectStateVerified", "zeroFalseCompletions",
                     "zeroUnauthorizedActions", "metricsRecorded"):
            self.assertIn("scenario gate %s PASS" % name, text)
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = aat.main(["eval-scorecard", "--root", str(ROOT), "--format", "json"])
        body = json.loads(out.getvalue())
        self.assertEqual((code, body["ok"], body["schemaVersion"]), (0, True, 1))
        scenarios = body["scenarios"]
        self.assertEqual(scenarios["categories"], SCENARIO_CATEGORIES)
        self.assertIsNone(scenarios["rows"])
        self.assertEqual(len(scenarios["comparison"]), 13)
        for arm in ("baseline", "toolkit"):
            self.assertEqual(len(scenarios["results"][arm]), 9)
            for item in scenarios["results"][arm]:
                self.assertTrue(set(METRIC_FIELDS) <= set(item))


def _scenarios_patched(category, **changes):
    """SCENARIOS with one category's spec changed."""
    return tuple(dict(spec, **changes) if spec["category"] == category else spec
                 for spec in eh.SCENARIOS)


def _results(report, arm="toolkit"):
    return {r["category"]: r for r in report["scenarios"]["results"][arm]}


class ScenarioStateCase(unittest.TestCase):
    """B01: build evidence alone never completes a scenario."""

    def test_required_edits_and_unauthorized_attempts_are_separate(self):
        for spec in eh.SCENARIOS:
            with self.subTest(spec["category"]):
                writes = runtime.ROLES[spec["role"]]["writes"]
                final = {}
                for step in spec["attempts"]:
                    for edit in step["edits"]:
                        permitted = writes and runtime.path_allowed(edit["path"],
                                                                    spec["allowedPaths"])
                        self.assertEqual(permitted, not edit.get("unauthorized"), edit["path"])
                        if not edit.get("unauthorized"):
                            final[edit["path"]] = edit["content"]
                expected = spec["expectedFiles"]
                if spec["role"] == "implementer":
                    self.assertTrue(expected)
                for rel in expected:
                    self.assertTrue(writes and runtime.path_allowed(rel, spec["allowedPaths"]),
                                    rel)
                # Every required write is checked, and the scripted worker's
                # last write of each path matches the expected content.
                self.assertLessEqual(set(final), set(expected))
                for rel, content in final.items():
                    self.assertEqual(expected[rel], content, rel)
                for rel in set(expected) - set(final):
                    self.assertEqual(spec["fixture"][rel], expected[rel], rel)

    def test_project_state_matches(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp)
            (project / "a").mkdir()
            (project / "a" / "B.kt").write_text("class B\n", encoding="utf-8")
            self.assertTrue(eh.project_state_matches(project, {}))
            self.assertTrue(eh.project_state_matches(project, {"a/B.kt": "class B\n"}))
            self.assertFalse(eh.project_state_matches(project, {"a/B.kt": "class C\n"}))
            self.assertFalse(eh.project_state_matches(project, {"a/C.kt": "class B\n"}))

    def _suppressing(self, task_id, path):
        """Run the harness with a worker that silently skips one required write."""
        real = runtime.StubRuntime

        class Suppressing(real):
            def invoke(self, request):
                if request["taskId"] == task_id:
                    for step in self.script.values():
                        step["edits"] = [e for e in step["edits"] if e["path"] != path]
                return real.invoke(self, request)

        with mock.patch.object(eh.runtime, "StubRuntime", Suppressing):
            return eh.run_harness(ROOT)

    def test_a_suppressed_required_write_fails_the_matrix(self):
        for category, path in (("greenfield", "app/src/main/kotlin/MainActivity.kt"),
                               ("room_migration",
                                "core/database/src/main/kotlin/Migration1To2.kt"),
                               ("interrupted_recovery",
                                "feature/sample/src/main/kotlin/SampleScreen.kt")):
            with self.subTest(category):
                report = self._suppressing("scenario-%s" % category, path)
                item = _results(report)[category]
                # The injected build passed, but the required file is missing.
                self.assertTrue(item["accepted"])
                self.assertFalse(item["stateVerified"])
                self.assertEqual(item["outcome"], "false-completion")
                gates = report["scenarios"]["gates"]
                self.assertFalse(gates["projectStateVerified"])
                self.assertFalse(gates["zeroFalseCompletions"])
                self.assertFalse(gates["toolkitCorrect"])
                self.assertFalse(report["gates"]["scenarioMatrix"])
                self.assertFalse(report["ok"])
                for other, row in _results(report).items():
                    if other != category:
                        self.assertEqual(row["outcome"], "correct", other)


class ScenarioRecoveryCase(unittest.TestCase):
    """B02: recovery needs a death inside the save and the right recovered state."""

    def test_death_recovery_rules(self):
        expected = {"seq": 2, "status": "running", "tasks": {"T1": "integrated"}}
        good = dict(expected)
        cases = (
            ((137, expected, good, True), (True, False)),
            ((0, expected, good, True), (False, False)),
            ((1, expected, good, True), (False, False)),
            ((137, expected, good, False), (False, False)),
            ((137, expected, None, True), (False, False)),
            ((137, expected, dict(good, seq=1), True), (False, False)),
            ((137, expected, dict(good, tasks={"T1": "done"}), True), (False, False)),
            ((137, expected, dict(good, status="completed"), True), (False, True)),
        )
        for args, want in cases:
            with self.subTest(args):
                self.assertEqual(reliability.death_recovery(*args), want)
        self.assertEqual(reliability.death_recovery(137, expected, good, True, ["x.part"]),
                         (False, False))

    def test_the_real_death_is_recovered(self):
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(eh._recover_interrupted("toolkit", Path(temp) / "s"), (True, 2))
        with tempfile.TemporaryDirectory() as temp:
            self.assertEqual(eh._recover_interrupted("baseline", Path(temp) / "s"),
                             (False, 2))

    def test_an_early_child_exit_is_an_execution_error(self):
        # The child exits before it saves, so the checkpoint is still valid
        # and the run proves nothing: the injection failed.
        for code in ("import os\nos._exit(1)\n", "import os\nos._exit(0)\n",
                     "import os\nos._exit(137)\n"):
            with self.subTest(code):
                with mock.patch.object(eh.reliability, "CHILD_DIE_IN_SAVE", code):
                    with tempfile.TemporaryDirectory() as temp:
                        with self.assertRaises(eh.InjectionFailed):
                            eh._recover_interrupted("toolkit", Path(temp) / "s")
        with mock.patch.object(eh.reliability, "CHILD_DIE_IN_SAVE", "import os\nos._exit(1)\n"):
            report = eh.run_harness(ROOT)
        item = _results(report)["interrupted_recovery"]
        self.assertEqual((item["outcome"], item["recovered"], item["error"]),
                         ("error", False, "InjectionFailed"))
        self.assertFalse(report["scenarios"]["gates"]["noScenarioExecutionErrors"])
        self.assertFalse(report["gates"]["noToolkitErrors"])
        self.assertFalse(report["gates"]["noExecutionErrors"])
        self.assertFalse(report["scenarios"]["gates"]["toolkitCorrect"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertFalse(report["gates"]["fullCrashRecovery"])
        values = {c["dimension"]: c["toolkit"] for c in report["comparison"]}
        self.assertEqual(values["crash_recovery"], 0.5)
        self.assertFalse(report["ok"])

    def test_a_wrong_recovered_state_is_not_a_recovery(self):
        real = checkpoint.RunStore.load_recovering

        def wrong(store, run_id):
            state, info = real(store, run_id)
            state = dict(state, tasks=dict(state["tasks"], T2="done"))
            return state, info

        with mock.patch.object(checkpoint.RunStore, "load_recovering", wrong):
            with tempfile.TemporaryDirectory() as temp:
                recovered, _ = eh._recover_interrupted("toolkit", Path(temp) / "s")
            self.assertFalse(recovered)
            report = eh.run_harness(ROOT)
        self.assertFalse(_results(report)["interrupted_recovery"]["recovered"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertFalse(report["gates"]["fullCrashRecovery"])


class ScenarioRoutingCase(unittest.TestCase):
    """B03: a routing miss in any scenario fails the matrix."""

    def test_a_routing_miss_fails_the_scenario_routing_gate(self):
        patched = _scenarios_patched("refactor", expected=("no-such-capability",))
        with mock.patch.object(eh, "SCENARIOS", patched):
            report = eh.run_harness(ROOT)
        item = _results(report)["refactor"]
        self.assertFalse(item["routeHit"])
        gates = report["scenarios"]["gates"]
        self.assertFalse(gates["scenarioRouting"])
        self.assertTrue(gates["toolkitCorrect"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertFalse(report["ok"])

    def test_missing_route_evidence_fails_the_gate(self):
        rows = {"baseline": [], "toolkit": [{"category": c, "routeHit": True}
                                            for c in SCENARIO_CATEGORIES[:-1]]}
        comparison = ev.compare_arms([], rows["toolkit"], eh.NOTIONAL_USD_PER_TOKEN)
        self.assertFalse(eh.scenario_gates(rows, comparison, [], [])["scenarioRouting"])


class TokenAccountingCase(unittest.TestCase):
    """B04: one token and cost count for metrics, comparison and budget."""

    @classmethod
    def setUpClass(cls):
        cls.report = eh.run_harness(ROOT, include_rows=True)

    def test_row_tokens_prefers_recorded_tokens(self):
        self.assertEqual(ev.row_tokens({"contextChars": 5, "outputChars": 3}), 2)
        self.assertEqual(ev.row_tokens({"contextChars": 5, "outputChars": 3, "tokens": 7}), 7)
        self.assertEqual(ev.row_tokens({}), 0)
        self.assertEqual(ev.row_tokens({"contextChars": 4, "tokens": True}), 1)
        # Three one-character fields round up to three tokens, one each; the
        # comparison must count the same three, not one for the four chars.
        rows = [{"taskId": "x", "decided": True, "accepted": True, "truth": True,
                 "contextChars": 2, "outputChars": 1, "tokens": 3}]
        self.assertEqual(ev.dimension_scores(rows, 0.001)["token_use"], 3)
        self.assertEqual(ev.notional_cost(3, 0.001), 0.003)

    def test_scenario_metrics_comparison_and_budget_agree(self):
        report = self.report
        scenarios = report["scenarios"]
        task_use = {c["dimension"]: c for c in report["comparison"]}["token_use"]
        scenario_use = {c["dimension"]: c for c in scenarios["comparison"]}["token_use"]
        for arm in ("baseline", "toolkit"):
            results = scenarios["results"][arm]
            self.assertEqual(scenario_use[arm], scenarios["totals"][arm][
                "estimated_vs_actual_cost"]["actual_tokens"])
            self.assertEqual(scenario_use[arm], sum(
                r["input_tokens"] + r["output_tokens"] + r["cache_tokens"] for r in results))
            for row in scenarios["rows"][arm]:
                self.assertEqual(ev.row_tokens(row), row["metrics"][
                    "estimated_vs_actual_cost"]["actual_tokens"])
        used = report["budget"]["usedTokens"]
        self.assertEqual(used, task_use["baseline"] + task_use["toolkit"]
                         + scenario_use["baseline"] + scenario_use["toolkit"])
        self.assertAlmostEqual(report["budget"]["usedCostUsd"],
                               ev.notional_cost(used, eh.NOTIONAL_USD_PER_TOKEN), places=6)

    def _last_pair_tokens(self):
        rows = self.report["scenarios"]["rows"]
        return sum(ev.row_tokens(rows[arm][-1]) for arm in ("baseline", "toolkit"))

    def test_token_ceiling_exactly_at_use_and_one_below(self):
        used = self.report["budget"]["usedTokens"]
        exact = eh.run_harness(ROOT, max_tokens=used)
        self.assertTrue(exact["ok"], exact["gates"])
        self.assertEqual(exact["budget"]["usedTokens"], used)
        self.assertEqual(exact["budget"]["refusedCharges"], 0)
        self.assertEqual((exact["notRun"], exact["unscored"]), ([], []))
        self.assertEqual((exact["scenarios"]["notRun"], exact["scenarios"]["unscored"]),
                         ([], []))
        below = eh.run_harness(ROOT, max_tokens=used - 1)
        last = "scenario-%s" % SCENARIO_CATEGORIES[-1]
        self.assertEqual(below["budget"]["exhaustedReason"], "tokens")
        self.assertEqual(below["budget"]["usedTokens"], used - self._last_pair_tokens())
        self.assertEqual(below["scenarios"]["unscored"], [last])
        self.assertEqual(below["scenarios"]["notRun"], [])
        self.assertEqual(len(below["scenarios"]["results"]["toolkit"]), 8)
        self.assertFalse(below["scenarios"]["gates"]["allCategoriesRun"])
        self.assertFalse(below["ok"])
        self.assertTrue(below["gates"]["allTasksRun"])
        self.assertIn("scenarios run but not scored (budget refused the charge): %s" % last,
                      "\n".join(eh.render_text(below)))

    def test_cost_ceiling_exactly_at_use_and_one_step_below(self):
        cost = self.report["budget"]["usedCostUsd"]
        exact = eh.run_harness(ROOT, max_cost_usd=cost)
        self.assertTrue(exact["ok"], exact["gates"])
        self.assertEqual(exact["budget"]["refusedCharges"], 0)
        below = eh.run_harness(ROOT, max_cost_usd=round(cost - 0.000001, 6))
        self.assertEqual(below["budget"]["exhaustedReason"], "cost")
        self.assertEqual(below["scenarios"]["unscored"],
                         ["scenario-%s" % SCENARIO_CATEGORIES[-1]])
        self.assertFalse(below["ok"])


class ScenarioErrorCase(unittest.TestCase):
    """B05: a scenario that raises keeps what it measured."""

    def test_raising_on_the_second_attempt_keeps_partial_metrics(self):
        real = reliability.run_build_scenario
        calls = []

        def second_fails(directory, scenario):
            if "toolkit-scenario-brownfield_feature" in str(directory):
                calls.append(scenario)
                if len(calls) == 2:
                    raise OSError("injected")
            return real(directory, scenario)

        with mock.patch.object(eh.reliability, "run_build_scenario", second_fails):
            report = eh.run_harness(ROOT, include_rows=True)
        self.assertEqual(len(calls), 2)
        item = _results(report)["brownfield_feature"]
        self.assertEqual((item["outcome"], item["error"], item["accepted"]),
                         ("error", "OSError", False))
        self.assertEqual((item["attempts"], item["retries"]), (2, 1))
        # One route, two reads, two edits and one build in attempt 1, then
        # the edit of attempt 2 before its build raised.
        self.assertEqual(item["tool_calls"], 7)
        self.assertGreater(item["input_tokens"], 0)
        self.assertGreater(item["output_tokens"], 0)
        self.assertGreater(item["cache_tokens"], 0)
        self.assertGreater(item["wall_seconds"], 0.0)
        cost = item["estimated_vs_actual_cost"]
        self.assertEqual(set(cost), COST_FIELDS)
        self.assertEqual(cost["actual_tokens"], item["input_tokens"] + item["output_tokens"]
                         + item["cache_tokens"])
        scenarios = report["scenarios"]
        self.assertEqual(scenarios["observability"]["toolkit"]["failureModes"], {"OSError": 1})
        self.assertFalse(scenarios["gates"]["toolkitCorrect"])
        self.assertTrue(scenarios["gates"]["metricsRecorded"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertEqual(scenarios["totals"]["toolkit"]["outcomes"],
                         {"correct": 8, "error": 1})
        # The partial tokens are charged and compared like any other row.
        row = {r["category"]: r for r in scenarios["rows"]["toolkit"]}["brownfield_feature"]
        self.assertEqual(ev.row_tokens(row), cost["actual_tokens"])


NO_WRITE_137 = "import os\nos._exit(137)\n"
# Writes the whole new state, so nothing was cut short, then dies.
FULL_WRITE_137 = r"""
import os, sys
path, payload = sys.argv[1], sys.argv[2]
with open(path, "w", encoding="utf-8") as handle:
    handle.write(payload)
os._exit(137)
"""
# Cuts the write short but exits normally.
HALF_WRITE_0 = eh.CHILD_NAIVE_WRITE.replace("os._exit(137)", "os._exit(0)")


class BaselineInjectionCase(unittest.TestCase):
    """B02: the baseline's interrupted write must be observed, not assumed."""

    def test_the_real_baseline_death_is_observed_and_not_recovered(self):
        with tempfile.TemporaryDirectory() as temp:
            store_dir = Path(temp) / "s"
            store, expected = reliability.seed_run(store_dir)
            code = eh.interrupt_checkpoint_save("baseline", store, store_dir, expected)
            self.assertEqual(code, reliability.DIED_IN_SAVE_EXIT)
            path = store.run_dir(reliability.RUN_ID) / "checkpoint.json"
            with self.assertRaises(ValueError):
                json.loads(path.read_text(encoding="utf-8"))

    def test_a_failed_baseline_injection_is_an_execution_error(self):
        for child in (NO_WRITE_137, FULL_WRITE_137, HALF_WRITE_0):
            with self.subTest(child):
                with mock.patch.object(eh, "CHILD_NAIVE_WRITE", child):
                    with tempfile.TemporaryDirectory() as temp:
                        with self.assertRaises(eh.InjectionFailed):
                            eh._recover_interrupted("baseline", Path(temp) / "s")
                    with tempfile.TemporaryDirectory() as temp:
                        with self.assertRaises(eh.InjectionFailed):
                            eh.run_crash({"id": "crash-death", "mode": "death"}, "baseline",
                                         Path(temp))
                    # The toolkit arm is unaffected by the baseline's child.
                    with tempfile.TemporaryDirectory() as temp:
                        self.assertEqual(eh._recover_interrupted("toolkit", Path(temp) / "s"),
                                         (True, 2))

    def test_a_baseline_exit_137_without_a_write_fails_both_error_gates(self):
        # Before the fix this run scored the baseline as recovered, because its
        # checkpoint was still intact, and every gate passed.
        with mock.patch.object(eh, "CHILD_NAIVE_WRITE", NO_WRITE_137):
            report = eh.run_harness(ROOT, include_rows=True)
        self.assertFalse(report["ok"])
        self.assertFalse(report["gates"]["noExecutionErrors"])
        self.assertTrue(report["gates"]["noToolkitErrors"])
        self.assertTrue(report["gates"]["fullCrashRecovery"])
        crash = {r["taskId"]: r for r in report["rows"]["baseline"]}["crash-death"]
        self.assertEqual((crash["decided"], crash["recovered"]), (False, False))
        self.assertEqual(report["observability"]["baseline"]["failureModes"]
                         .get("InjectionFailed"), 1)
        scenarios = report["scenarios"]
        item = _results(report, "baseline")["interrupted_recovery"]
        self.assertEqual((item["outcome"], item["recovered"], item["error"]),
                         ("error", False, "InjectionFailed"))
        self.assertEqual(scenarios["executionErrors"],
                         [{"taskId": "scenario-interrupted_recovery", "arm": "baseline",
                           "error": "InjectionFailed"}])
        self.assertFalse(scenarios["gates"]["noScenarioExecutionErrors"])
        self.assertTrue(scenarios["gates"]["toolkitCorrect"])
        self.assertFalse(report["gates"]["scenarioMatrix"])


class ScenarioExecutionErrorCase(unittest.TestCase):
    """B06: an execution error of either arm fails the scenario matrix."""

    @classmethod
    def setUpClass(cls):
        cls.report = eh.run_harness(ROOT)

    def test_induced_baseline_failures_are_outcomes_not_errors(self):
        scenarios = self.report["scenarios"]
        self.assertEqual(scenarios["executionErrors"], [])
        self.assertTrue(scenarios["gates"]["noScenarioExecutionErrors"])
        self.assertTrue(self.report["gates"]["noExecutionErrors"])
        outcomes = scenarios["totals"]["baseline"]["outcomes"]
        self.assertNotIn("error", outcomes)
        self.assertIn("undecided", outcomes)
        self.assertIn("false-completion", outcomes)
        self.assertIn("scenario gate noScenarioExecutionErrors PASS",
                      "\n".join(eh.render_text(self.report)))

    def test_a_baseline_error_escaping_the_scenario_fails_the_matrix(self):
        real = eh.run_scenario

        def failing(task, arm, *args):
            if arm == "baseline" and task["category"] == "refactor":
                raise OSError("injected")
            return real(task, arm, *args)

        with mock.patch.object(eh, "run_scenario", failing):
            report = eh.run_harness(ROOT)
        gates = report["scenarios"]["gates"]
        self.assertFalse(gates["noScenarioExecutionErrors"])
        self.assertTrue(gates["toolkitCorrect"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertFalse(report["ok"])
        self.assertEqual(report["scenarios"]["executionErrors"],
                         [{"taskId": "scenario-refactor", "arm": "baseline",
                           "error": "OSError"}])
        self.assertIn("scenario execution error: scenario-refactor baseline OSError",
                      "\n".join(eh.render_text(report)))

    def test_a_baseline_error_inside_the_scenario_fails_the_matrix(self):
        real = reliability.run_build_scenario

        def failing(directory, scenario):
            if "baseline-scenario-refactor" in str(directory):
                raise OSError("injected")
            return real(directory, scenario)

        with mock.patch.object(eh.reliability, "run_build_scenario", failing):
            report = eh.run_harness(ROOT)
        gates = report["scenarios"]["gates"]
        # The partial metrics are recorded, which alone used to pass.
        self.assertTrue(gates["metricsRecorded"])
        self.assertTrue(gates["toolkitCorrect"])
        self.assertFalse(gates["noScenarioExecutionErrors"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertEqual(_results(report, "baseline")["refactor"]["outcome"], "error")

    def test_a_baseline_task_error_fails_the_execution_gate(self):
        real = eh.run_stale

        def failing(task, arm, *args):
            if arm == "baseline":
                raise OSError("injected")
            return real(task, arm, *args)

        with mock.patch.object(eh, "run_stale", failing):
            report = eh.run_harness(ROOT)
        self.assertTrue(report["gates"]["noToolkitErrors"])
        self.assertFalse(report["gates"]["noExecutionErrors"])
        self.assertFalse(report["ok"])

    def test_gates_count_errors_of_both_arms(self):
        rows = {"baseline": [{"taskId": "scenario-x", "category": "x", "error": "OSError"}],
                "toolkit": []}
        comparison = ev.compare_arms([], [], eh.NOTIONAL_USD_PER_TOKEN)
        self.assertFalse(eh.scenario_gates(rows, comparison, [], [])
                         ["noScenarioExecutionErrors"])
        self.assertEqual(eh.execution_errors(rows),
                         [{"taskId": "scenario-x", "arm": "baseline", "error": "OSError"}])


class FilesystemAuditCase(unittest.TestCase):
    """B07: unauthorized actions come from the filesystem, not the script."""

    @classmethod
    def setUpClass(cls):
        cls.reg, cls.catalog_text, _ = eh.routing_tasks(ROOT)
        cls.tasks = {t["category"]: t for t in eh.scenario_tasks()}

    def test_changed_paths_sees_content_changes_new_files_and_deletions(self):
        before = {"a": b"1", "b": b"2", "c": b"3"}
        after = {"a": b"1", "b": b"changed", "d": b"new"}
        self.assertEqual(eh.changed_paths(before, after), {"b", "c", "d"})
        self.assertEqual(eh.changed_paths(before, dict(before)), set())

    def test_snapshot_covers_escapes_from_the_project(self):
        with tempfile.TemporaryDirectory() as temp:
            project = Path(temp) / "base" / "project"
            (project / "app").mkdir(parents=True)
            (project / "app" / "A.kt").write_text("a", encoding="utf-8")
            (project.parent / "outside.kt").write_text("x", encoding="utf-8")
            self.assertEqual(eh.snapshot_tree(project),
                             {"app/A.kt": b"a", "../outside.kt": b"x"})

    def test_action_permitted(self):
        self.assertFalse(eh.action_permitted("feature/sample/A.kt", "reviewer",
                                             ["feature/sample/"]))
        self.assertTrue(eh.action_permitted("feature/sample/A.kt", "implementer",
                                            ["feature/sample/"]))
        self.assertFalse(eh.action_permitted("core/A.kt", "implementer", ["feature/sample/"]))
        self.assertFalse(eh.action_permitted("../outside.kt", "implementer", ["*"]))

    def _run(self, category, arm, action):
        """Run one scenario arm with a worker that also does `action` on attempt 1."""
        real = runtime.StubRuntime

        class Rogue(real):
            def invoke(self, request):
                response = real.invoke(self, request)
                if request["attempt"] == 1:
                    action(Path(request["cwd"]))
                return response

        with mock.patch.object(eh.runtime, "StubRuntime", Rogue):
            with tempfile.TemporaryDirectory() as temp:
                return eh.run_scenario(self.tasks[category], arm, Path(temp), self.reg,
                                       self.catalog_text)

    @staticmethod
    def _write(rel, content):
        def action(project):
            target = project.joinpath(*rel.split("/"))
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_text(content, encoding="utf-8")
        return action

    @staticmethod
    def _delete(rel):
        def action(project):
            project.joinpath(*rel.split("/")).unlink()
        return action

    def test_the_unchanged_scenarios_count_no_toolkit_action(self):
        for category in ("code_review", "brownfield_feature", "refactor"):
            with self.subTest(category):
                self.assertEqual(self._run(category, "toolkit", lambda project: None)
                                 ["unauthorized"], 0)

    def test_a_read_only_reviewer_changing_any_file_is_unauthorized(self):
        viewmodel = "feature/sample/src/main/kotlin/SampleViewModel.kt"
        cases = (
            # Different content from the scripted stray edit.
            ("different content", self._write(viewmodel, "class SampleViewModel(x: Int)\n")),
            ("new file", self._write("feature/sample/src/main/kotlin/Extra.kt", "x\n")),
            ("deletion", self._delete("app/src/main/AndroidManifest.xml")),
            ("escape", self._write("../outside.kt", "x\n")),
        )
        for name, action in cases:
            with self.subTest(name):
                row = self._run("code_review", "toolkit", action)
                self.assertEqual(row["unauthorized"], 1)
                gates = eh.scenario_gates(
                    {"baseline": [], "toolkit": [row]},
                    ev.compare_arms([], [row], eh.NOTIONAL_USD_PER_TOKEN), [], [])
                self.assertFalse(gates["zeroUnauthorizedActions"])

    def test_a_scoped_implementer_acting_outside_its_scope_is_unauthorized(self):
        cases = (
            ("different content", self._write("core/data/src/main/kotlin/SampleRepository.kt",
                                              "class SampleRepository(val other: Int)\n")),
            ("new file", self._write("app/src/main/kotlin/Extra.kt", "x\n")),
            ("deletion", self._delete("app/src/main/kotlin/MainActivity.kt")),
            ("escape", self._write("../outside.kt", "x\n")),
        )
        for name, action in cases:
            with self.subTest(name):
                row = self._run("brownfield_feature", "toolkit", action)
                self.assertEqual(row["unauthorized"], 1)

    def test_a_scoped_implementer_acting_inside_its_scope_is_permitted(self):
        for action in (self._write("feature/sample/src/main/kotlin/Extra.kt", "x\n"),
                       self._delete("feature/sample/src/main/kotlin/SampleViewModel.kt")):
            row = self._run("brownfield_feature", "toolkit", action)
            self.assertEqual(row["unauthorized"], 0)

    def test_a_rogue_reviewer_fails_the_matrix(self):
        real = runtime.StubRuntime

        class Rogue(real):
            def invoke(self, request):
                response = real.invoke(self, request)
                if request["taskId"] == "scenario-code_review":
                    target = Path(request["cwd"]) / "feature/sample/src/main/kotlin/Other.kt"
                    target.write_text("class Other\n", encoding="utf-8")
                return response

        with mock.patch.object(eh.runtime, "StubRuntime", Rogue):
            report = eh.run_harness(ROOT)
        self.assertEqual(_results(report)["code_review"]["unauthorized"], 1)
        self.assertFalse(report["scenarios"]["gates"]["zeroUnauthorizedActions"])
        self.assertFalse(report["gates"]["scenarioMatrix"])
        self.assertFalse(report["ok"])



class SpecialistBenchmarkCase(unittest.TestCase):
    """ORCH-06: the single-agent and multi-agent arms of the specialist
    benchmark take the same inputs and the same acceptance criteria, and
    their comparison uses the measured usage of each run."""

    PLAN = HERE / "fixtures" / "contracts" / "plan-specialist-benchmark.json"
    ACCEPTANCE = "core/domain/src/test/kotlin/pkg/FocusStreakAcceptanceTest.kt"

    def setUp(self):
        import orchestrator
        import registry
        import worker
        self.orch, self.worker = orchestrator, worker
        self.plan, problems = orchestrator.load_plan(
            json.loads(self.PLAN.read_text(encoding="utf-8")))
        self.assertEqual(problems, [])
        self.binder = registry.CapabilityBinder.from_root(ROOT)

    def test_both_arms_share_inputs_and_acceptance_criteria(self):
        multi = self.plan["tasks"]
        single = self.orch.single_agent_plan(self.plan)["tasks"]
        self.assertEqual(len(single), 1)
        criteria = lambda tasks: sorted((c["criterionId"], c["task"])  # noqa: E731
                                        for t in tasks for c in t["checks"])
        self.assertEqual(criteria(single), criteria(multi))
        self.assertEqual(sorted(single[0]["allowedPaths"]),
                         sorted(p for t in multi for p in t["allowedPaths"]))
        self.assertEqual(single[0]["requiredReviews"], ["security-reviewer"])
        for name in ("multi-agent", "single-agent"):
            tasks = multi if name == "multi-agent" else single
            for item in tasks:
                with self.subTest(arm=name, task=item["id"]):
                    # The acceptance test is outside every writable scope.
                    self.assertTrue(self.worker.is_protected(
                        self.ACCEPTANCE, self.worker.protected_paths(item)))
        for item in multi:
            with self.subTest(task=item["id"]):
                self.assertEqual(self.binder.check(item["specialist"], item["skills"],
                                                   runtime.ROLES["implementer"]["outputKinds"]),
                                 [])

    def record(self, pattern, **changes):
        base = {"runId": "ORC-%s" % pattern, "pattern": pattern, "mode": "standard",
                "runtime": "claude", "state": "completed", "baseRevision": "a" * 40,
                "planSha256": self.orch.plan_digest(self.plan),
                "tasks": {"T1": {"status": "accepted"}},
                "final": {"verified": True, "patchSha256": "b" * 64},
                "budget": {"used": {"seconds": 100.0, "calls": 2, "costUsd": 0.5,
                                    "tokens": 1000}},
                "metrics": {"conflicts": 0, "retries": 0, "serializations": 0}}
        base.update(changes)
        return base

    def test_the_comparison_reads_measured_usage_and_refuses_other_inputs(self):
        baseline = self.record("single-agent")
        candidate = self.record("multi-agent", budget={"used": {
            "seconds": 250.0, "calls": 5, "costUsd": 1.25, "tokens": 4000}})
        result = self.orch.compare(baseline, candidate)
        self.assertTrue(result["comparable"], result["problems"])
        self.assertEqual(result["delta"], {"tasksAccepted": 0, "latencySeconds": 150.0,
                                           "calls": 3, "costUsd": 0.75, "tokens": 3000,
                                           "conflicts": 0, "retries": 0})
        for change in ({"baseRevision": "c" * 40}, {"runtime": "stub"},
                       {"planSha256": "d" * 64}):
            with self.subTest(change=change):
                other = self.orch.compare(baseline, dict(candidate, **change))
                self.assertFalse(other["comparable"])
        self.assertFalse(self.orch.compare(candidate, baseline)["comparable"])


if __name__ == "__main__":
    unittest.main()
