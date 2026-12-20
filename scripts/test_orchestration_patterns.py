#!/usr/bin/env python3
"""Tests for the P1 and P2 orchestration patterns:
scripts/orchestration_patterns.py, their wiring in scripts/orchestrator.py
(run_pattern, adaptive model routing of plans) and `aat pattern`.

Usage:
    python -m unittest scripts.test_orchestration_patterns

Standard library only. Specialists are plain functions or scripted answers;
no model and no network.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import orchestration_patterns as op  # noqa: E402
import orchestrator  # noqa: E402


class EvaluatorOptimizerCase(unittest.TestCase):
    def test_stops_at_the_threshold(self):
        scores = {"v1": 0.4, "v2": 0.6, "v3": 0.9}
        result = op.evaluator_optimizer(
            "v1", lambda c: {"score": scores[c], "feedback": "improve %s" % c},
            lambda c, feedback, i: "v%d" % (int(c[1:]) + 1), 0.8, 5)
        self.assertEqual((result["stopReason"], result["iterations"], result["accepted"]),
                         ("threshold", 3, True))
        self.assertEqual(result["best"]["candidate"], "v3")
        self.assertEqual(result["history"][0]["feedback"], "improve v1")

    def test_stops_at_max_iterations_and_keeps_the_best(self):
        scores = iter([0.5, 0.7, 0.6])
        result = op.evaluator_optimizer("a", lambda c: {"score": next(scores)},
                                        lambda c, f, i: c + "+", 0.9, 3)
        self.assertEqual((result["stopReason"], result["accepted"]), ("max_iterations", False))
        self.assertEqual(result["best"]["iteration"], 2)

    def test_stops_when_refinement_changes_nothing(self):
        result = op.evaluator_optimizer("a", lambda c: {"score": 0.1},
                                        lambda c, f, i: c, 0.9, 5)
        self.assertEqual((result["stopReason"], result["iterations"]), ("no_change", 1))

    def test_refusals(self):
        with self.assertRaises(op.PatternError):
            op.evaluator_optimizer("a", lambda c: {"score": 2}, lambda c, f, i: c, 0.5, 2)
        with self.assertRaises(op.PatternError):
            op.evaluator_optimizer("a", lambda c: {"score": 1}, lambda c, f, i: c, 0.5, 0)
        with self.assertRaises(op.PatternError):
            op.evaluator_optimizer("a", lambda c: "good", lambda c, f, i: c, 0.5, 2)


class GeneratorCriticCase(unittest.TestCase):
    def test_gate_opens_when_no_blocking_defect_remains(self):
        critiques = iter([
            [{"severity": "major", "message": "no error state", "location": "Screen.kt:10"},
             {"severity": "minor", "message": "naming"}],
            [{"severity": "minor", "message": "naming"}]])
        result = op.generator_critic(lambda: "draft-1", lambda d, r: next(critiques),
                                     lambda d, defects, r: "draft-2", 3)
        self.assertEqual((result["approved"], result["gate"], result["final"]),
                         (True, "open", "draft-2"))
        self.assertEqual(len(result["rounds"]), 2)
        self.assertEqual(result["rounds"][0]["defects"][0]["severity"], "major")
        self.assertEqual(result["rounds"][0]["blocking"], 1)

    def test_gate_stays_closed_after_max_rounds(self):
        result = op.generator_critic(
            lambda: "d", lambda d, r: [{"severity": "critical", "message": "data loss"}],
            lambda d, defects, r: d + "'", 2)
        self.assertEqual((result["approved"], result["gate"], result["stopReason"]),
                         (False, "closed", "max_rounds"))
        self.assertEqual(result["openDefects"][0]["message"], "data loss")

    def test_defects_are_ordered_and_checked(self):
        defects = op._defects([{"severity": "minor", "message": "b", "id": "2"},
                               {"severity": "critical", "message": "a", "id": "1"}])
        self.assertEqual([d["id"] for d in defects], ["1", "2"])
        for bad in ([{"severity": "fatal", "message": "x"}], [{"severity": "major"}], "x"):
            with self.subTest(bad=bad), self.assertRaises(op.PatternError):
                op._defects(bad)


class MapReduceCase(unittest.TestCase):
    def test_outputs_are_reduced_in_shard_order(self):
        shards = [{"id": "feature-b", "paths": ["feature/b"]},
                  {"id": "feature-a", "paths": ["feature/a"]}]
        seen = []
        result = op.mapreduce(shards, lambda s: seen.append(s["id"]) or s["id"].upper(),
                              lambda outs, fails: [o["output"] for o in outs])
        self.assertEqual(seen, ["feature-a", "feature-b"])
        self.assertEqual(result["result"], ["FEATURE-A", "FEATURE-B"])
        self.assertTrue(result["complete"])

    def test_shared_paths_are_refused(self):
        shards = [{"id": "a", "paths": ["core/data"]}, {"id": "b", "paths": ["core/data/x"]}]
        with self.assertRaises(op.PatternError):
            op.mapreduce(shards, lambda s: 1, lambda o, f: 0)

    def test_a_failed_shard_is_recorded(self):
        def mapper(shard):
            if shard["id"] == "b":
                raise RuntimeError("boom")
            return 1
        result = op.mapreduce([{"id": "a"}, {"id": "b"}], mapper,
                              lambda outs, fails: (len(outs), len(fails)))
        self.assertEqual((result["result"], result["complete"]), ((1, 1), False))
        self.assertEqual(result["failures"], [{"id": "b", "error": "RuntimeError"}])

    def test_refusals(self):
        for shards in ([], [{"id": "a"}, {"id": "a"}], [{"paths": []}], "x"):
            with self.subTest(shards=shards), self.assertRaises(op.PatternError):
                op.mapreduce(shards, lambda s: 1, lambda o, f: 0)


class BlackboardCase(unittest.TestCase):
    def test_converges_when_a_round_changes_nothing(self):
        def architect(board, number):
            return [{"key": "modules", "value": [":app", ":core:data"]}]

        def security(board, number):
            if "modules" in board["entries"]:
                return [{"key": "risks", "value": ["exported receiver"]}]
            return []
        result = op.blackboard({"security": security, "architect": architect}, 5)
        self.assertEqual((result["stopReason"], result["converged"]), ("converged", True))
        self.assertEqual([r["changes"] for r in result["rounds"]], [2, 0])
        entries = result["board"]["entries"]
        self.assertEqual(entries["modules"]["author"], "architect")
        self.assertEqual(entries["risks"]["version"], 2)
        self.assertEqual(result["board"]["version"], 2)

    def test_round_limit(self):
        result = op.blackboard({"counter": lambda board, n: [{"key": "n", "value": n}]}, 3)
        self.assertEqual((result["stopReason"], result["board"]["version"]), ("round_limit", 3))

    def test_stale_write_is_a_conflict(self):
        board = op.Board({"plan": "v1"})
        self.assertEqual(board.write("plan", "v2", "a", expected_version=1), "applied")
        self.assertEqual(board.write("plan", "v3", "b", expected_version=1), "conflict")
        self.assertEqual(board.write("plan", "v2", "c"), "unchanged")
        self.assertEqual(board.snapshot()["entries"]["plan"]["value"], "v2")

    def test_refusals(self):
        with self.assertRaises(op.PatternError):
            op.blackboard({}, 2)
        with self.assertRaises(op.PatternError):
            op.blackboard({"a": lambda b, n: [{"value": 1}]}, 2)


class HierarchicalTeamCase(unittest.TestCase):
    def teams(self):
        return {"data": lambda p: "repo for %s" % p["goal"],
                "ui": lambda p: "screen for %s" % p["goal"]}

    def test_lead_delegates_bounded_packets_and_synthesizes(self):
        packets = [{"id": "p2", "team": "ui", "goal": "list", "allowedPaths": ["feature/list"]},
                   {"id": "p1", "team": "data", "goal": "cache", "allowedPaths": ["core/data"]}]
        result = op.hierarchical_team("offline list", lambda t: packets, self.teams(),
                                      lambda task, results: [r["result"] for r in results])
        self.assertEqual([p["id"] for p in result["packets"]], ["p1", "p2"])
        self.assertEqual(result["final"], ["repo for cache", "screen for list"])

    def test_bounds_are_enforced(self):
        too_many = [{"id": "p%d" % i, "team": "ui", "goal": "x"} for i in range(3)]
        cases = [
            (too_many, {"max_packets": 2}),
            ([{"id": "p1", "team": "qa", "goal": "x"}], {}),
            ([{"id": "p1", "team": "ui", "goal": "x" * 50}], {"max_packet_chars": 10}),
            ([{"id": "p1", "team": "ui", "goal": "a", "allowedPaths": ["app"]},
              {"id": "p2", "team": "data", "goal": "b", "allowedPaths": ["app/src"]}], {}),
            ([{"id": "p1", "team": "ui", "goal": "a"}, {"id": "p1", "team": "ui", "goal": "b"}],
             {}),
            ([], {}),
        ]
        for packets, kwargs in cases:
            with self.subTest(packets=packets), self.assertRaises(op.PatternError):
                op.hierarchical_team("t", lambda t: packets, self.teams(),
                                     lambda t, r: None, **kwargs)


class AdaptiveRoutingCase(unittest.TestCase):
    def test_small_safe_task_is_fast(self):
        decision = op.route_model({"files": 1, "linesChanged": 20, "goal": "rename a label",
                                   "estimatedTokens": 5000})
        self.assertEqual((decision["tier"], decision["model"]), ("fast", "haiku"))
        self.assertTrue(decision["rationale"])

    def test_large_task_is_deep(self):
        decision = op.route_model({"files": 30, "linesChanged": 2000, "dependencies": 4,
                                   "estimatedTokens": 200000})
        self.assertEqual(decision["tier"], "deep")

    def test_risk_raises_the_tier(self):
        one = op.route_model({"files": 1, "goal": "change the payment button"})
        self.assertEqual((one["riskFloor"], one["tier"]), ("fast", "balanced"))
        self.assertIn("risk keywords: payment", one["rationale"])
        two = op.route_model({"files": 1, "goal": "fix the release signing config",
                              "paths": ["app/proguard-rules.pro"]})
        self.assertEqual((two["riskFloor"], two["tier"]), ("balanced", "deep"))
        self.assertIn("sensitive paths: proguard", two["rationale"])
        declared = op.route_model({"files": 1, "risk": "medium"})
        self.assertEqual((declared["riskFloor"], declared["tier"]), ("balanced", "balanced"))

    def test_budget_steps_down_and_refuses_below_the_risk_floor(self):
        task = {"files": 40, "linesChanged": 3000, "estimatedTokens": 100000}
        self.assertEqual(op.route_model(task, budget_units=1000)["tier"], "deep")
        cheaper = op.route_model(task, budget_units=350)
        self.assertEqual((cheaper["tier"], cheaper["downgraded"]), ("balanced", True))
        self.assertEqual(op.route_model(task, budget_units=150)["tier"], "fast")
        risky = dict(task, risk="high")
        refused = op.route_model(risky, budget_units=150)
        self.assertEqual((refused["refused"], refused["tier"], refused["model"]),
                         (True, None, None))

    def test_deterministic_and_checked(self):
        task = {"files": 5, "linesChanged": 300, "goal": "room migration"}
        self.assertEqual(op.route_model(task, 100), op.route_model(task, 100))
        for bad in ({"files": -1}, {"risk": "extreme"}, "task"):
            with self.subTest(bad=bad), self.assertRaises(op.PatternError):
                op.route_model(bad)


class SelectionAndScriptCase(unittest.TestCase):
    def test_select_pattern(self):
        cases = [({"shards": [1, 2]}, "mapreduce"), ({"teams": ["ui", "data"]},
                                                     "hierarchical_team"),
                 ({"specialists": ["a", "b"]}, "blackboard"),
                 ({"approvalGate": True}, "generator_critic"),
                 ({"scoreThreshold": 0.8}, "evaluator_optimizer"),
                 ({"goal": "x"}, "adaptive_model_routing")]
        for task, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(op.select_pattern(task)[0], expected)

    def test_every_pattern_runs_from_a_scripted_spec(self):
        specs = {
            "evaluator_optimizer": {"initial": "v1", "threshold": 0.8, "maxIterations": 3,
                                    "evaluations": [{"score": 0.5}, {"score": 0.9}],
                                    "refinements": ["v2"]},
            "generator_critic": {"draft": "d1", "maxRounds": 2, "revisions": ["d2"],
                                 "critiques": [[{"severity": "major", "message": "x"}], []]},
            "mapreduce": {"reduce": "sum", "shards": [{"id": "a", "output": 2},
                                                      {"id": "b", "output": 3}]},
            "blackboard": {"maxRounds": 4, "specialists": {
                "a": [[{"key": "k", "value": 1}]], "b": [[], [{"key": "j", "value": 2}]]}},
            "hierarchical_team": {"task": "t", "packets": [
                {"id": "p1", "team": "ui", "goal": "g"}], "answers": {"p1": "ok"}},
            "adaptive_model_routing": {"task": {"files": 1}, "budgetUnits": 100},
        }
        self.assertEqual(set(specs), set(op.PATTERNS))
        results = {name: op.run_spec(name, spec) for name, spec in specs.items()}
        self.assertTrue(results["evaluator_optimizer"]["accepted"])
        self.assertTrue(results["generator_critic"]["approved"])
        self.assertEqual(results["mapreduce"]["result"], 5.0)
        self.assertTrue(results["blackboard"]["converged"])
        self.assertEqual(results["blackboard"]["board"]["version"], 2)
        self.assertEqual(results["hierarchical_team"]["results"][0]["result"], "ok")
        self.assertEqual(results["adaptive_model_routing"]["tier"], "fast")
        for name, result in results.items():
            with self.subTest(name):
                self.assertEqual(result["pattern"], name)
                self.assertTrue(op.render(result))

    def test_patterns_are_p1_or_p2(self):
        self.assertEqual({m["priority"] for m in op.PATTERNS.values()}, {"P1", "P2"})
        self.assertEqual(len(op.PATTERNS), 6)

    def test_unknown_pattern_and_bad_spec(self):
        with self.assertRaises(op.PatternError):
            op.run_spec("swarm", {})
        with self.assertRaises(op.PatternError):
            op.run_spec("mapreduce", {"shards": [{"id": "a"}], "reduce": "median"})


class OrchestratorWiringCase(unittest.TestCase):
    """The patterns reached through orchestrator.py."""

    def plan(self, **extra):
        data = {"version": 1, "workflow": "feature", "tasks": [
            {"id": "T1", "goal": "add a field", "allowedPaths": ["app/src"],
             "checks": [{"criterionId": "AC1", "task": ":app:testDebugUnitTest"}]}]}
        data.update(extra)
        return orchestrator.load_plan(data)

    def test_model_routing_is_off_unless_asked(self):
        plan, problems = self.plan()
        self.assertEqual(problems, [])
        self.assertNotIn("modelRouting", plan)
        plan, problems = self.plan(modelRouting="adaptive")
        self.assertEqual((problems, plan["modelRouting"]), ([], "adaptive"))
        _, problems = self.plan(modelRouting="random")
        self.assertTrue(any("modelRouting" in p for p in problems))

    def test_route_task(self):
        task = {"id": "T1", "title": "x", "goal": "update the release signing",
                "allowedPaths": ["app/src"], "dependencies": []}
        decision = orchestrator.route_task(task, "implementer", 4000000)
        self.assertEqual(decision["model"], "opus")
        small = orchestrator.route_task(dict(task, goal="rename a label"), "implementer",
                                        4000000)
        self.assertEqual(small["model"], "haiku")
        reviewer = orchestrator.route_task(dict(task, goal="rename"), "security-reviewer",
                                           4000000)
        self.assertIn(reviewer["tier"], ("balanced", "deep"))
        starved = orchestrator.route_task(task, "security-reviewer", 0)
        self.assertTrue(starved["refused"])
        self.assertEqual((starved["tier"], starved["model"]), ("balanced", "sonnet"))

    def test_route_task_on_a_tight_budget_uses_the_cheapest_allowed_tier(self):
        # A low-risk task the budget cannot pay for even at the fast tier
        # must not fall back to the runtime default (sonnet), which costs more.
        task = {"id": "T1", "title": "x", "goal": "rename a label",
                "allowedPaths": ["app/src"], "dependencies": []}
        starved = orchestrator.route_task(task, "implementer", 1000)
        self.assertTrue(starved["refused"])
        self.assertEqual(starved["riskFloor"], "fast")
        self.assertEqual((starved["tier"], starved["model"]), ("fast", "haiku"))
        self.assertNotEqual(starved["model"], orchestrator.runtime.DEFAULT_MODEL)
        self.assertIn("risk floor fast", starved["rationale"][-1])

    def test_run_pattern(self):
        result = orchestrator.run_pattern("mapreduce", {"shards": [{"id": "a", "output": 1}]})
        self.assertEqual(result["result"], [1])
        with self.assertRaises(orchestrator.OrchestratorError):
            orchestrator.run_pattern("mapreduce", {"shards": []})


class CommandLineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.dir = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(["pattern"] + [str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def spec(self, data):
        path = self.dir / "spec.json"
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_list(self):
        code, out, _ = self.run_aat("list", "--root", self.dir, "--format", "json")
        body = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual(sorted(p["name"] for p in body["patterns"]), sorted(op.PATTERNS))

    def test_route(self):
        path = self.spec({"task": {"files": 2, "goal": "room migration"}, "budgetUnits": 100})
        code, out, _ = self.run_aat("route", "--input", path, "--root", self.dir)
        self.assertEqual(code, 0)
        self.assertIn("pattern adaptive_model_routing", out)
        self.assertIn("tier balanced model sonnet", out)

    def test_run_gate_closed_exits_1(self):
        path = self.spec({"draft": "d", "maxRounds": 1,
                          "critiques": [[{"severity": "critical", "message": "x"}]]})
        code, out, _ = self.run_aat("run", "generator_critic", "--input", path,
                                    "--root", self.dir)
        self.assertEqual(code, 1)
        self.assertIn("gate closed", out)

    def test_usage_errors(self):
        path = self.spec({})
        for args, text in ((("run", "--input", path), "needs NAME"),
                           (("route",), "needs --input"),
                           (("run", "mapreduce", "--input", path), "shards")):
            with self.subTest(args=args):
                code, out, err = self.run_aat(*args, "--root", self.dir)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(text, err)


class BoundaryCase(unittest.TestCase):
    def test_orchestration_patterns_is_a_workflow_module(self):
        self.assertEqual(boundaries.classify("orchestration_patterns"), "workflow")
        source = (SCRIPTS / "orchestration_patterns.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("orchestration_patterns", source), [])


if __name__ == "__main__":
    unittest.main()
