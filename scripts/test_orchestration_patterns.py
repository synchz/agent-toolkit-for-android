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


def ballots(**choices):
    """Voters that answer a fixed ballot; a str value is the choice."""
    return {name: (lambda value: lambda proposal: (
        {"choice": value} if isinstance(value, str) else value))(value)
        for name, value in choices.items()}


class ConsensusAndVotingCase(unittest.TestCase):
    def test_majority_reaches_consensus(self):
        asked = []

        def voter(name, choice):
            return lambda proposal: asked.append((name, proposal)) or {
                "choice": choice, "rationale": "because", "confidence": 0.8}
        voters = {"c": voter("c", "room"), "a": voter("a", "room"),
                  "b": voter("b", "datastore")}
        result = op.consensus_and_voting(voters, "local storage")
        self.assertEqual(asked, [("a", "local storage"), ("b", "local storage"),
                                 ("c", "local storage")])
        self.assertEqual((result["schemaVersion"], result["pattern"]),
                         (op.SCHEMA_VERSION, "consensus_and_voting"))
        self.assertEqual((result["winner"], result["consensus"], result["stopReason"]),
                         ("room", True, "consensus"))
        self.assertEqual((result["quorum"], result["activeVoters"], result["quorumMet"]),
                         (2, 3, True))
        self.assertEqual(result["rule"], "share > 0.5")
        self.assertEqual(result["tally"]["room"], {"votes": 2, "weight": 2.0,
                                                   "share": 0.666667})
        self.assertEqual(result["dissenters"], ["b"])
        self.assertEqual(result["abstentions"], [])
        self.assertEqual([b["voter"] for b in result["ballots"]], ["a", "b", "c"])
        self.assertEqual(result["ballots"][0]["confidence"], 0.8)
        self.assertIsNone(result["tieBrokenBy"])
        self.assertEqual(result, op.consensus_and_voting(voters, "local storage"))

    def test_weights_change_the_winner(self):
        voters = ballots(a="koin", b="koin", lead="hilt")
        self.assertEqual(op.consensus_and_voting(voters, "di")["winner"], "koin")
        result = op.consensus_and_voting(voters, "di", weights={"lead": 3})
        self.assertEqual((result["winner"], result["tally"]["hilt"]["share"]), ("hilt", 0.6))
        self.assertEqual(result["dissenters"], ["a", "b"])
        float_tie = op.consensus_and_voting(ballots(a="x", b="x", c="y"), "p",
                                            weights={"a": 0.1, "b": 0.2, "c": 0.3})
        self.assertEqual(float_tie["stopReason"], "tie")

    def test_tie_with_reject(self):
        result = op.consensus_and_voting(ballots(a="x", b="y"), "p")
        self.assertEqual((result["stopReason"], result["winner"], result["consensus"]),
                         ("tie", None, False))
        self.assertEqual(result["dissenters"], [])

    def test_tie_with_lexicographical(self):
        voters = ballots(a="beta", b="alpha", c="beta", d="alpha")
        result = op.consensus_and_voting(voters, "p", tie_breaker="lexicographical",
                                         strict_majority=False)
        self.assertEqual((result["winner"], result["tieBrokenBy"], result["rule"]),
                         ("alpha", "lexicographical", "share >= 0.5"))
        self.assertEqual(result["dissenters"], ["a", "c"])
        # A broken tie still has to pass the rule: 0.5 is not > 0.5.
        strict = op.consensus_and_voting(voters, "p", tie_breaker="lexicographical")
        self.assertEqual((strict["stopReason"], strict["winner"], strict["tieBrokenBy"]),
                         ("no_majority", None, None))

    def test_tie_with_chair(self):
        voters = ballots(a="x", b="y", chair="y", d="x")
        result = op.consensus_and_voting(voters, "p", tie_breaker="chair", chair="chair",
                                         strict_majority=False)
        self.assertEqual((result["winner"], result["tieBrokenBy"]), ("y", "chair"))
        self.assertEqual(result["chair"], "chair")
        abstaining = ballots(a="x", b="y", chair={"abstain": True})
        result = op.consensus_and_voting(abstaining, "p", quorum=2, tie_breaker="chair",
                                         chair="chair", strict_majority=False)
        self.assertEqual((result["stopReason"], result["winner"]), ("tie", None))
        outside = ballots(a="x", b="y", c="x", d="y", chair="z")
        result = op.consensus_and_voting(outside, "p", tie_breaker="chair", chair="chair",
                                         threshold=0.4, strict_majority=False)
        self.assertEqual(result["stopReason"], "tie")

    def test_abstentions_and_no_quorum(self):
        voters = ballots(a="x", b={"abstain": True}, c={"abstain": True, "choice": "y"})
        result = op.consensus_and_voting(voters, "p")
        self.assertEqual((result["stopReason"], result["quorumMet"], result["winner"]),
                         ("no_quorum", False, None))
        self.assertEqual(result["abstentions"], ["b", "c"])
        self.assertEqual(result["activeVoters"], 1)
        self.assertEqual(result["ballots"][2]["choice"], None)
        low = op.consensus_and_voting(voters, "p", quorum=1)
        self.assertEqual((low["winner"], low["tally"]["x"]["share"]), ("x", 1.0))
        everyone = op.consensus_and_voting(ballots(a={"abstain": True}), "p")
        self.assertEqual((everyone["stopReason"], everyone["tally"]), ("no_quorum", {}))

    def test_supermajority_threshold(self):
        voters = ballots(a="ship", b="ship", c="hold")
        self.assertEqual(op.consensus_and_voting(voters, "p", threshold=2 / 3)["stopReason"],
                         "no_majority")
        result = op.consensus_and_voting(voters, "p", threshold=2 / 3, strict_majority=False)
        self.assertEqual(result["winner"], "ship")
        unanimous = op.consensus_and_voting(voters, "p", threshold=1.0)
        self.assertEqual((unanimous["stopReason"], unanimous["rule"]),
                         ("no_majority", "share >= 1"))
        self.assertTrue(op.consensus_and_voting(ballots(a="x", b="x"), "p",
                                                threshold=1.0)["consensus"])

    def test_weight_overflow_is_a_pattern_error(self):
        huge = {"a": 1e308, "b": 1e308}
        for voters in (ballots(a="x", b="y"), ballots(a="x", b="x")):
            with self.subTest(voters=voters), self.assertRaises(op.PatternError):
                op.consensus_and_voting(voters, "p", weights=huge)
        with tempfile.TemporaryDirectory() as tmp:
            path = Path(tmp) / "spec.json"
            path.write_text(json.dumps({"voters": {"a": "x", "b": "y"}, "weights": huge}),
                            encoding="utf-8")
            err = io.StringIO()
            with contextlib.redirect_stdout(io.StringIO()), contextlib.redirect_stderr(err):
                code = aat.main(["pattern", "run", "consensus_and_voting", "--input",
                                 str(path), "--root", tmp])
        self.assertEqual(code, 2)
        self.assertIn("finite", err.getvalue())

    def test_tiny_weights_are_not_a_tie(self):
        result = op.consensus_and_voting(ballots(a="x", b="y"), "p",
                                         weights={"a": 1e-10, "b": 2e-10})
        self.assertEqual((result["stopReason"], result["winner"]), ("consensus", "y"))
        equal = op.consensus_and_voting(ballots(a="x", b="y"), "p",
                                        weights={"a": 1e-10, "b": 1e-10})
        self.assertEqual(equal["stopReason"], "tie")

    def test_unanimity_counts_every_dissenter(self):
        voters = ballots(a="x", b="y")
        result = op.consensus_and_voting(voters, "p", threshold=1,
                                         weights={"a": 1e16, "b": 1})
        self.assertEqual((result["stopReason"], result["winner"]), ("no_majority", None))
        result = op.consensus_and_voting(voters, "p", threshold=1, strict_majority=False,
                                         weights={"a": 1e16, "b": 1})
        self.assertEqual(result["stopReason"], "no_majority")
        abstaining = ballots(a="x", b="x", c={"abstain": True})
        self.assertEqual(op.consensus_and_voting(abstaining, "p", threshold=1)["winner"], "x")

    def test_voters_see_a_stable_proposal(self):
        seen = []

        def mutating(proposal):
            seen.append(json.dumps(proposal, sort_keys=True))
            proposal["title"] = "changed"
            proposal["items"].append("extra")
            return {"choice": "yes"}
        proposal = {"title": "adopt KSP", "items": ["a"]}
        result = op.consensus_and_voting({"a": mutating, "b": mutating, "c": mutating},
                                         proposal)
        original = {"title": "adopt KSP", "items": ["a"]}
        self.assertEqual(seen, [json.dumps(original, sort_keys=True)] * 3)
        self.assertEqual(result["proposal"], original)
        self.assertIsNot(result["proposal"], proposal)
        proposal["title"] = "later"
        self.assertEqual(result["proposal"]["title"], "adopt KSP")

    def test_refusals(self):
        good = ballots(a="x", b="y")
        cases = [
            ({}, {}), ("voters", {}), ({"a": "not callable"}, {}),
            (good, {"weights": {"z": 1}}), (good, {"weights": {"a": 0}}),
            (good, {"weights": {"a": -1}}), (good, {"weights": {"a": True}}),
            (good, {"weights": ["a"]}), (good, {"weights": {"a": 10 ** 400}}),
            (good, {"threshold": 0}), (good, {"threshold": 1.5}), (good, {"threshold": "x"}),
            (good, {"quorum": 0}), (good, {"quorum": 3}), (good, {"quorum": 1.5}),
            (good, {"tie_breaker": "coin"}), (good, {"tie_breaker": "chair"}),
            (good, {"tie_breaker": "chair", "chair": "z"}),
            (good, {"tie_breaker": "chair", "chair": ["a"]}),
            (good, {"strict_majority": "yes"}),
            (ballots(a="  "), {}), (ballots(a={"rationale": "x"}), {}),
            (ballots(a={"choice": "x", "confidence": 2}), {}),
            (ballots(a={"choice": "x", "abstain": "no"}), {}),
            (ballots(a={"choice": "x", "rationale": 3}), {}),
            ({"a": lambda proposal: "x"}, {}),
        ]
        for voters, kwargs in cases:
            with self.subTest(voters=voters, kwargs=kwargs), self.assertRaises(op.PatternError):
                op.consensus_and_voting(voters, "p", **kwargs)

    def test_run_spec(self):
        result = op.run_spec("consensus_and_voting", {
            "proposal": "adopt KSP", "voters": {"a": "yes", "b": {"choice": "yes"},
                                                "c": {"choice": "no", "rationale": "kapt"}},
            "weights": {"c": 1.5}, "threshold": 0.5, "tieBreaker": "chair", "chair": "c"})
        self.assertEqual((result["winner"], result["proposal"]), ("yes", "adopt KSP"))
        self.assertTrue(any("dissenters c" == line for line in op.render(result)))
        for spec in ({}, {"voters": ["a"]}, {"voters": {"a": 3}},
                     {"voters": {"a": "x"}, "strictMajority": "no"}):
            with self.subTest(spec=spec), self.assertRaises(op.PatternError):
                op.run_spec("consensus_and_voting", spec)


class PeerToPeerCase(unittest.TestCase):
    def test_messages_artifacts_and_convergence_quorum(self):
        seen = {}

        def data(inbox, artifacts, number):
            seen[("data", number)] = (inbox, artifacts)
            if number == 1:
                return {"messages": [{"to": "ui", "body": "repository returns Flow",
                                      "kind": "proposal"}],
                        "artifacts": {"contract": "Flow<List<Item>>"}}
            return {"converged": True}

        def ui(inbox, artifacts, number):
            seen[("ui", number)] = (inbox, artifacts)
            if number == 1:
                return {"messages": [{"to": "*", "body": "screen needs paging"}],
                        "artifacts": {"screen": "list"}}
            if number == 2:
                return {"artifacts": {"contract": "Flow<PagingData<Item>>"},
                        "messages": [{"to": "data", "body": "switched to paging"}]}
            return {"converged": True}

        def qa(inbox, artifacts, number):
            seen[("qa", number)] = (inbox, artifacts)
            return {"converged": number >= 2}
        peers = {"ui": ui, "qa": qa, "data": data}
        result = op.peer_to_peer_collaboration(peers, "offline list", max_rounds=5,
                                               convergence_quorum=2)
        self.assertEqual((result["schemaVersion"], result["pattern"], result["topic"]),
                         (op.SCHEMA_VERSION, "peer_to_peer_collaboration", "offline list"))
        self.assertEqual(result["peers"], ["data", "qa", "ui"])
        self.assertEqual((result["stopReason"], result["converged"]), ("converged", True))
        self.assertEqual(len(result["rounds"]), 2)
        self.assertEqual(result["convergedPeers"], ["data", "qa"])
        self.assertEqual(result["messageCount"], 3)
        self.assertEqual([m["id"] for m in result["messages"]], ["M1", "M2", "M3"])
        self.assertEqual(result["artifacts"], {"contract": "Flow<PagingData<Item>>",
                                               "screen": "list"})
        self.assertEqual(result["artifactVersion"], 3)
        self.assertEqual([(e["key"], e["author"]) for e in result["artifactLog"]],
                         [("contract", "data"), ("screen", "ui"), ("contract", "ui")])
        # Round 1 inboxes are empty; round 2 gets round 1 messages only.
        self.assertEqual(seen[("ui", 1)], ([], {}))
        self.assertEqual([m["body"] for m in seen[("ui", 2)][0]], ["repository returns Flow"])
        self.assertEqual([m["body"] for m in seen[("qa", 2)][0]], ["screen needs paging"])
        self.assertEqual([m["body"] for m in seen[("data", 2)][0]], ["screen needs paging"])
        # Every peer in a round sees the artifacts as they were at its start.
        self.assertEqual(seen[("qa", 1)][1], {})
        self.assertEqual(seen[("data", 2)][1]["contract"], "Flow<List<Item>>")
        self.assertEqual(result, op.peer_to_peer_collaboration(
            peers, "offline list", max_rounds=5, convergence_quorum=2))

    def test_broadcast_skips_the_sender_and_targets_reach_one_peer(self):
        inboxes = {}

        def peer(name, outgoing):
            def answer(inbox, artifacts, number):
                inboxes[(name, number)] = [m["body"] for m in inbox]
                return {"messages": outgoing} if number == 1 else {}
            return answer
        peers = {"a": peer("a", [{"to": "*", "body": "all"}]),
                 "b": peer("b", [{"to": "c", "body": "only c"}]),
                 "c": peer("c", [])}
        result = op.peer_to_peer_collaboration(peers, "t")
        self.assertEqual(inboxes[("a", 2)], [])
        self.assertEqual(inboxes[("b", 2)], ["all"])
        self.assertEqual(inboxes[("c", 2)], ["all", "only c"])
        self.assertEqual((result["stopReason"], result["converged"]), ("quiescent", True))

    def test_quiescent_round(self):
        result = op.peer_to_peer_collaboration(
            {"a": lambda inbox, artifacts, n: {"artifacts": {"k": 1}},
             "b": lambda inbox, artifacts, n: None}, "t", max_rounds=4)
        self.assertEqual((result["stopReason"], result["converged"]), ("quiescent", True))
        self.assertEqual([r["artifactChanges"] for r in result["rounds"]], [1, 0])

    def test_message_budget_stops_without_exceeding_it(self):
        chatty = lambda inbox, artifacts, n: {"messages": [{"to": "*", "body": "x"},
                                                           {"to": "*", "body": "y"}]}
        late = []
        peers = {"a": chatty, "b": chatty,
                 "c": lambda inbox, artifacts, n: late.append(n) or {"converged": True}}
        result = op.peer_to_peer_collaboration(peers, "t", max_messages=5)
        self.assertEqual((result["stopReason"], result["converged"]),
                         ("message_budget", False))
        self.assertEqual((result["messageCount"], result["droppedMessages"]), (5, 1))
        self.assertEqual(len(result["messages"]), 5)
        self.assertEqual(result["rounds"][-1]["peers"], ["a"])
        self.assertEqual(late, [1])
        lines = op.render(result)
        self.assertIn("dropped 1 message(s) over the budget", lines)

    def test_max_rounds_without_convergence(self):
        result = op.peer_to_peer_collaboration(
            {"a": lambda inbox, artifacts, n: {"artifacts": {"n": n}},
             "b": lambda inbox, artifacts, n: {"converged": True}}, "t", max_rounds=3)
        self.assertEqual((result["stopReason"], result["converged"]), ("max_rounds", False))
        self.assertEqual((len(result["rounds"]), result["artifacts"]), (3, {"n": 3}))

    def test_initial_messages_and_artifacts(self):
        got = {}

        def a(inbox, artifacts, n):
            got[n] = (inbox, artifacts)
            return {"converged": True}
        result = op.peer_to_peer_collaboration(
            {"a": a, "b": lambda inbox, artifacts, n: {"converged": True}}, "t",
            initial_artifacts={"spec": "v1"},
            initial_messages=[{"to": "a", "body": "start here"}])
        self.assertEqual(got[1][1], {"spec": "v1"})
        self.assertEqual([(m["from"], m["body"], m["round"]) for m in got[1][0]],
                         [("initial", "start here", 0)])
        self.assertEqual((result["messageCount"], result["stopReason"]), (0, "converged"))

    def test_refusals(self):
        ok = lambda inbox, artifacts, n: {}

        def says(**answer):
            return {"a": lambda inbox, artifacts, n: answer, "b": ok}
        cases = [
            ({}, {}), ("peers", {}), ({"*": ok}, {}), ({"a": 1}, {}),
            (says(messages=[{"to": "z", "body": "x"}]), {}),
            (says(messages=[{"to": ["b"], "body": "x"}]), {}),
            (says(messages=[{"to": "a", "body": "x"}]), {}),
            (says(messages=[{"to": "b", "body": " "}]), {}),
            (says(messages=[{"to": "b", "body": "x" * (op.MAX_PACKET_CHARS + 1)}]), {}),
            (says(messages=[{"to": "b", "body": "x", "kind": ""}]), {}),
            (says(messages="hi"), {}), (says(messages=["hi"]), {}),
            (says(messages=""), {}), (says(messages={}), {}),
            (says(artifacts=["k"]), {}), (says(artifacts={"": 1}), {}),
            (says(artifacts=[]), {}), (says(artifacts=0), {}),
            (says(converged="yes"), {}),
            ({"a": lambda inbox, artifacts, n: "done"}, {}),
            (says(), {"max_rounds": 0}), (says(), {"max_rounds": True}),
            (says(), {"max_messages": 0}), (says(), {"max_messages": "8"}),
            (says(), {"convergence_quorum": 0}), (says(), {"convergence_quorum": 3}),
            (says(), {"initial_artifacts": []}), (says(), {"initial_messages": {}}),
            (says(), {"initial_messages": [{"to": "q", "body": "x"}]}),
        ]
        for peers, kwargs in cases:
            with self.subTest(kwargs=kwargs), self.assertRaises(op.PatternError):
                op.peer_to_peer_collaboration(peers, "t", **kwargs)

    def test_run_spec(self):
        result = op.run_spec("peer_to_peer_collaboration", {
            "topic": "sync", "maxRounds": 3, "maxMessages": 4, "convergenceQuorum": 1,
            "initialArtifacts": {"plan": "draft"},
            "initialMessages": [{"from": "lead-less", "to": "*", "body": "go"}],
            "peers": {"a": [{"messages": [{"to": "b", "body": "ack"}],
                             "artifacts": {"plan": "final"}}, {"converged": True}],
                      "b": [{}]}})
        self.assertEqual((result["stopReason"], result["artifacts"]["plan"]),
                         ("converged", "final"))
        self.assertEqual(len(result["rounds"]), 2)
        for spec in ({}, {"peers": ["a"]}, {"peers": {"a": {}}},
                     {"peers": {"a": [{}]}, "maxMessages": 0}):
            with self.subTest(spec=spec), self.assertRaises(op.PatternError):
                op.run_spec("peer_to_peer_collaboration", spec)


class SelectionAndScriptCase(unittest.TestCase):
    def test_select_pattern(self):
        cases = [({"shards": [1, 2]}, "mapreduce"), ({"teams": ["ui", "data"]},
                                                     "hierarchical_team"),
                 ({"specialists": ["a", "b"]}, "blackboard"),
                 ({"approvalGate": True}, "generator_critic"),
                 ({"scoreThreshold": 0.8}, "evaluator_optimizer"),
                 ({"voters": ["a", "b"]}, "consensus_and_voting"),
                 ({"voting": True}, "consensus_and_voting"),
                 ({"peers": ["a", "b"]}, "peer_to_peer_collaboration"),
                 ({"peerCollaboration": True}, "peer_to_peer_collaboration"),
                 ({"voters": ["a"], "peers": ["b"]}, "adaptive_model_routing"),
                 ({"specialists": ["a", "b"], "voters": ["a", "b"]}, "blackboard"),
                 ({"scoreThreshold": 0.5, "peers": ["a", "b"]}, "evaluator_optimizer"),
                 ({"goal": "x"}, "adaptive_model_routing")]
        for task, expected in cases:
            with self.subTest(expected=expected):
                self.assertEqual(op.select_pattern(task)[0], expected)

    SPECS = {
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
        "consensus_and_voting": {"proposal": "p", "voters": {"a": "x", "b": "x",
                                                             "c": "y"}},
        "peer_to_peer_collaboration": {"topic": "t", "peers": {
            "a": [{"messages": [{"to": "b", "body": "hi"}]}, {"converged": True}],
            "b": [{}, {"converged": True}]}},
    }

    def test_every_pattern_runs_from_a_scripted_spec(self):
        specs = self.SPECS
        self.assertEqual(set(specs), set(op.PATTERNS))
        results = {name: op.run_spec(name, spec) for name, spec in specs.items()}
        self.assertTrue(results["evaluator_optimizer"]["accepted"])
        self.assertTrue(results["generator_critic"]["approved"])
        self.assertEqual(results["mapreduce"]["result"], 5.0)
        self.assertTrue(results["blackboard"]["converged"])
        self.assertEqual(results["blackboard"]["board"]["version"], 2)
        self.assertEqual(results["hierarchical_team"]["results"][0]["result"], "ok")
        self.assertEqual(results["adaptive_model_routing"]["tier"], "fast")
        self.assertEqual(results["consensus_and_voting"]["winner"], "x")
        self.assertTrue(results["peer_to_peer_collaboration"]["converged"])
        for name, result in results.items():
            with self.subTest(name):
                self.assertEqual(result["pattern"], name)
                self.assertTrue(op.render(result))

    def test_patterns_are_p1_or_p2(self):
        self.assertEqual({m["priority"] for m in op.PATTERNS.values()}, {"P1", "P2"})
        self.assertEqual(len(op.PATTERNS), 8)
        self.assertEqual(sorted(n for n, m in op.PATTERNS.items() if m["priority"] == "P1"),
                         ["evaluator_optimizer", "generator_critic", "mapreduce"])

    def test_registry_dispatch_render_and_exit_codes_stay_in_step(self):
        # Every registered pattern has a scripted spec, a run_spec branch that
        # returns its own record (not the adaptive routing fallback), a
        # pattern-specific render line and an exit-code rule in aat.
        self.assertEqual(set(self.SPECS), set(op.PATTERNS))
        self.assertEqual(set(aat.PATTERN_OK), set(op.PATTERNS))
        for name in op.PATTERNS:
            with self.subTest(name):
                self.assertIn(name + ":", op.run_spec.__doc__)
                meta = op.PATTERNS[name]
                self.assertTrue(meta["summary"] and meta["stop"] and meta["roles"])
                result = op.run_spec(name, json.loads(json.dumps(self.SPECS[name])))
                self.assertEqual(result["pattern"], name)
                lines = op.render(result)
                self.assertEqual(lines[0], "pattern %s" % name)
                self.assertGreater(len(lines), 1)
                self.assertIsInstance(aat.PATTERN_OK[name](result), bool)

    def test_select_pattern_rejects_counts_that_are_not_lists(self):
        for key in ("shards", "teams", "specialists", "voters", "peers"):
            with self.subTest(key=key), self.assertRaises(op.PatternError):
                op.select_pattern({key: 3})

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

    def test_list_has_all_eight_patterns(self):
        code, out, _ = self.run_aat("list", "--root", self.dir)
        self.assertEqual(code, 0)
        self.assertEqual(len(out.splitlines()), 8)
        self.assertIn("P2 consensus_and_voting:", out)
        self.assertIn("P2 peer_to_peer_collaboration:", out)

    def test_route_to_the_new_patterns(self):
        for task, expected in (({"voters": ["a", "b", "c"]}, "consensus_and_voting"),
                               ({"peerCollaboration": True}, "peer_to_peer_collaboration")):
            with self.subTest(expected=expected):
                code, out, _ = self.run_aat("route", "--input", self.spec(task),
                                            "--root", self.dir, "--format", "json")
                self.assertEqual(code, 0)
                self.assertEqual(json.loads(out)["pattern"], expected)

    def test_run_consensus_exit_codes(self):
        cases = (({"voters": {"a": "x", "b": "x", "c": "y"}}, 0, "winner x"),
                 ({"voters": {"a": "x", "b": "y"}}, 1, "stop tie"),
                 ({"voters": {"a": "x"}, "threshold": 2}, 2, "threshold"),
                 ({"voters": {"a": "x"}, "tieBreaker": "chair"}, 2, "chair"))
        for spec, expected, text in cases:
            with self.subTest(spec=spec):
                code, out, err = self.run_aat("run", "consensus_and_voting", "--input",
                                              self.spec(spec), "--root", self.dir)
                self.assertEqual(code, expected)
                self.assertIn(text, out if expected < 2 else err)

    def test_run_peer_to_peer_exit_codes(self):
        chatty = [{"messages": [{"to": "*", "body": "x"}]}] * 3
        cases = (({"peers": {"a": [{"converged": True}], "b": [{"converged": True}]}}, 0,
                  "stop converged"),
                 ({"peers": {"a": chatty, "b": []}, "maxMessages": 2}, 1,
                  "stop message_budget"),
                 ({"peers": {"a": chatty, "b": []}, "maxRounds": 2}, 1, "stop max_rounds"),
                 ({"peers": {"a": [{"messages": [{"to": "z", "body": "x"}]}]}}, 2,
                  "known peer"))
        for spec, expected, text in cases:
            with self.subTest(spec=spec):
                code, out, err = self.run_aat("run", "peer_to_peer_collaboration", "--input",
                                              self.spec(spec), "--root", self.dir)
                self.assertEqual(code, expected)
                self.assertIn(text, out if expected < 2 else err)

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
