#!/usr/bin/env python3
"""Tests for fast-path routing (DX-05): scripts/fast_path.py and
`aat fast-path`.

Usage:
    python -m unittest scripts.test_fast_path

Standard library only. The decision tests use the real capability registry of
this toolkit and fixed candidate lists; nothing is run and nothing is fetched.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import fast_path  # noqa: E402
import registry  # noqa: E402

REGISTRY = registry.Registry.from_root(ROOT)


def decide(request, max_files=fast_path.DEFAULT_MAX_FILES):
    """The decision for a request, ranked by the real registry."""
    candidates = REGISTRY.search(request, limit=aat.FAST_PATH_CANDIDATES)["results"]
    return fast_path.evaluate(request, candidates, max_files, plugin=REGISTRY.plugin)


def codes(result):
    return {e["code"] for e in result["escalations"]}


def row(name, score, kind="skill", installed=True, pack="core-android"):
    return {"id": "SK-999", "canonical_name": name, "kind": kind, "pack": pack,
            "installed": installed, "score": score, "reasons": ["'x' in name"],
            "invocation": "/%s:%s" % (fast_path.PLUGIN, name), "summary": "s"}


class EligibleCase(unittest.TestCase):
    """Small single-scope requests route to one installed skill or agent."""

    CASES = (
        ("add a content description to the profile avatar image", "android-accessibility",
         "skill"),
        ("fix the NullPointerException crash in LoginViewModel", "android-code-fixer",
         "agent"),
        ("add a unit test for the CartViewModel total calculation", "unit-test-writer",
         "agent"),
        ("the gradle build fails with a duplicate class error", "gradle-troubleshooting",
         "skill"),
        ("increase the WorkManager backoff for the sync worker", "android-background-work",
         "skill"),
        ("make the save button a 48dp touch target", "android-accessibility", "skill"),
    )

    def test_small_tasks_are_routed(self):
        for request, name, kind in self.CASES:
            with self.subTest(request=request):
                result = decide(request)
                self.assertTrue(result["eligible"], result["escalations"])
                self.assertEqual(result["mode"], fast_path.FAST_PATH)
                self.assertEqual((result["route"]["canonical_name"], result["route"]["kind"]),
                                 (name, kind))
                self.assertEqual(result["escalations"], [])
                self.assertIsNone(result["recommendation"])

    def test_route_carries_the_invocation_and_rationale(self):
        result = decide("add a content description to the profile avatar image")
        route = result["route"]
        self.assertEqual(route["invocation"],
                         "/agent-toolkit-for-android:android-accessibility")
        self.assertGreaterEqual(route["score"], fast_path.MIN_SCORE)
        self.assertTrue(route["reasons"])
        text = " ".join(result["rationale"])
        self.assertIn("single scope", text)
        self.assertIn("within the limit of 3", text)
        self.assertIn("best match skill android-accessibility", text)
        self.assertIn("next best", text)
        self.assertTrue(result["alternatives"])
        self.assertEqual(result["modelRoute"]["tier"], "fast")

    def test_agent_route_says_how_to_ask_for_it(self):
        route = decide("fix the NullPointerException crash in LoginViewModel")["route"]
        self.assertEqual(route["invocation"],
                         "Ask for the agent-toolkit-for-android:android-code-fixer agent")

    def test_named_files_within_the_limit(self):
        result = decide("fix the crash in app/src/main/java/HomeViewModel.kt and "
                        "HomeScreen.kt")
        self.assertEqual(result["files"], ["HomeScreen.kt", "app/src/main/java/HomeViewModel.kt"])
        self.assertEqual(result["estimatedFiles"], 2)
        self.assertTrue(result["eligible"], result["escalations"])

    def test_the_decision_is_deterministic(self):
        request = "add a unit test for the CartViewModel total calculation"
        first = json.dumps(decide(request), sort_keys=True)
        for _ in range(3):
            self.assertEqual(json.dumps(decide(request), sort_keys=True), first)


class EscalationCase(unittest.TestCase):
    """Requests that need full orchestration or Vibe Mode."""

    def assert_escalates(self, request, code, mode, specialist=None):
        result = decide(request)
        self.assertFalse(result["eligible"])
        self.assertIsNone(result["route"])
        self.assertEqual(result["alternatives"], [])
        self.assertIn(code, codes(result))
        self.assertEqual(result["mode"], mode)
        self.assertEqual(result["recommendation"]["mode"], mode)
        if specialist:
            self.assertIn(specialist, result["recommendation"]["specialists"])
        for item in result["escalations"]:
            self.assertTrue(item["message"].strip())
        return result

    def test_room_migration(self):
        result = self.assert_escalates("add a Room migration from version 3 to 4",
                                       "schema_migration", fast_path.ORCHESTRATE,
                                       "room-migration-planner")
        self.assertIn("multi_step_capability", codes(result))
        self.assertIn("aat orchestrate", result["recommendation"]["command"])
        self.assertIn("planning-and-task-breakdown", result["recommendation"]["next"])

    def test_schema_change(self):
        for request in ("add a column to the notes table", "bump the database version",
                        "change the Room entity for notes", "update the schema of the cache"):
            with self.subTest(request=request):
                self.assert_escalates(request, "schema_migration", fast_path.ORCHESTRATE)

    def test_multi_module_architecture_change(self):
        for request in ("split the app into feature modules",
                        "refactor the multi-module architecture of the data layer",
                        "move the repository across modules",
                        "add a new feature module for settings"):
            with self.subTest(request=request):
                self.assert_escalates(request, "multi_module", fast_path.ORCHESTRATE,
                                      "android-architect")

    def test_security_and_auth_change(self):
        for request in ("add OAuth login with token refresh",
                        "store the password in the keystore",
                        "request the camera permission on the profile screen",
                        "change the sign-in flow", "add certificate pinning",
                        "fix the authentication bug"):
            with self.subTest(request=request):
                self.assert_escalates(request, "security_sensitive", fast_path.ORCHESTRATE,
                                      "android-security-reviewer")

    def test_greenfield_brief_goes_to_vibe_mode(self):
        for request in ("build an app like a habit tracker",
                        "create a new Android app for recipes",
                        "I have an app idea for runners, start from scratch"):
            with self.subTest(request=request):
                result = self.assert_escalates(request, "greenfield_brief", fast_path.VIBE)
                self.assertIn("aat vibe preview", result["recommendation"]["command"])
                self.assertIn("aat vibe start", result["recommendation"]["next"])

    def test_greenfield_wins_over_orchestration(self):
        result = decide("build an app with login and a Room database migration")
        self.assertTrue({"greenfield_brief", "security_sensitive",
                         "schema_migration"} <= codes(result))
        self.assertEqual(result["mode"], fast_path.VIBE)

    def test_release_and_upgrade(self):
        for request in ("upgrade AGP to the latest version", "raise targetSdk to 35",
                        "prepare the release notes", "publish to the Play Store"):
            with self.subTest(request=request):
                self.assert_escalates(request, "release_or_upgrade", fast_path.ORCHESTRATE)

    def test_broad_scope(self):
        for request in ("rename the color tokens on every screen",
                        "replace Log calls across the app",
                        "update the padding in the entire codebase"):
            with self.subTest(request=request):
                self.assert_escalates(request, "broad_scope", fast_path.ORCHESTRATE)

    def test_several_tasks(self):
        self.assert_escalates("fix the crash in the cart screen and then add a unit test",
                              "multiple_tasks", fast_path.ORCHESTRATE)
        result = self.assert_escalates("- fix the cart crash\n- add a unit test\n",
                                       "multiple_tasks", fast_path.ORCHESTRATE)
        self.assertIn("2 list items",
                      [m for e in result["escalations"] for m in e["matched"]])

    def test_too_many_files(self):
        result = self.assert_escalates(
            "fix the crash in HomeScreen.kt, HomeViewModel.kt, HomeRepository.kt and "
            "HomeDao.kt", "too_many_files", fast_path.ORCHESTRATE)
        self.assertEqual(result["estimatedFiles"], 4)

    def test_stated_and_open_file_counts(self):
        self.assertIn("too_many_files", codes(decide("fix the crash touching 5 files")))
        self.assertIn("too_many_files", codes(decide("fix the crash in six source files")))
        self.assertIn("too_many_files", codes(decide("fix the crash in several files")))

    def test_sensitive_files(self):
        for request, code in (("fix the typo in AndroidManifest.xml", "security_sensitive"),
                              ("include a module in settings.gradle.kts", "multi_module"),
                              ("bump coil in gradle/libs.versions.toml", "release_or_upgrade"),
                              ("edit app/schemas/3.json", "schema_migration")):
            with self.subTest(request=request):
                result = decide(request)
                self.assertFalse(result["eligible"])
                self.assertIn(code, codes(result))

    def test_no_clear_match_goes_to_vibe_mode(self):
        result = decide("hello there")
        self.assertEqual(codes(result), {"no_clear_match"})
        self.assertEqual(result["mode"], fast_path.VIBE)

    def test_long_open_ended_request(self):
        request = " ".join(["improve the cart screen layout"] * 13)
        result = decide(request)
        self.assertIn("open_ended", codes(result))
        self.assertEqual(result["mode"], fast_path.VIBE)

    def test_escalations_are_sorted(self):
        result = decide("add OAuth login and a Room migration across modules")
        keys = [(e["code"], e["message"]) for e in result["escalations"]]
        self.assertEqual(keys, sorted(keys))


class BoundaryCase(unittest.TestCase):
    """Limits, thresholds and near misses."""

    def test_file_limit_is_inclusive(self):
        request = "fix the crash in A.kt, B.kt and C.kt"
        self.assertTrue(fast_path.evaluate(request, [row("debugging", 9.0)], 3)["eligible"])
        result = fast_path.evaluate(request, [row("debugging", 9.0)], 2)
        self.assertEqual(codes(result), {"too_many_files"})

    def test_max_files_one(self):
        self.assertTrue(fast_path.evaluate("fix the crash", [row("debugging", 9.0)],
                                           1)["eligible"])

    def test_word_limit_is_inclusive(self):
        words = ["crash"] * fast_path.MAX_WORDS
        self.assertTrue(fast_path.evaluate(" ".join(words), [row("x", 9.0)])["eligible"])
        result = fast_path.evaluate(" ".join(words + ["crash"]), [row("x", 9.0)])
        self.assertEqual(codes(result), {"open_ended"})

    def test_score_threshold_is_inclusive(self):
        at = fast_path.evaluate("fix the crash", [row("x", fast_path.MIN_SCORE)])
        below = fast_path.evaluate("fix the crash", [row("x", fast_path.MIN_SCORE - 0.01)])
        self.assertTrue(at["eligible"])
        self.assertEqual(codes(below), {"no_clear_match"})

    def test_only_installed_skills_and_agents_are_routed(self):
        candidates = [row("planned", 50.0, installed=False), row("ref", 40.0, kind="reference"),
                      row("debugging", 9.0)]
        result = fast_path.evaluate("fix the crash", candidates)
        self.assertEqual(result["route"]["canonical_name"], "debugging")
        self.assertEqual(codes(fast_path.evaluate("fix the crash", candidates[:2])),
                         {"no_clear_match"})

    def test_empty_candidates(self):
        self.assertEqual(codes(fast_path.evaluate("fix the crash", [])), {"no_clear_match"})

    def test_multi_step_top_match(self):
        for name in sorted(fast_path.MULTI_STEP):
            with self.subTest(name=name):
                result = fast_path.evaluate("fix the crash", [row(name, 9.0), row("y", 8.0)])
                self.assertEqual(codes(result), {"multi_step_capability"})
                self.assertIn(name, result["recommendation"]["specialists"])

    def test_near_misses_stay_eligible(self):
        for request in ("add a log in the sync worker", "apply the design tokens to the card",
                        "make the app icon round", "fix the crash in LoginViewModel",
                        "the release build is missing a string"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.escalation_hits(request), {})

    def test_hyphens_and_case_are_normalized(self):
        self.assertIn("multi_module", fast_path.escalation_hits("Multi-Module setup"))
        self.assertIn("security_sensitive", fast_path.escalation_hits("SIGN-IN screen"))

    def test_refused_inputs(self):
        for request in ("", "   ", "!!! ???", "x" * (fast_path.MAX_REQUEST_CHARS + 1), None):
            with self.subTest(request=request):
                with self.assertRaises(fast_path.FastPathError):
                    fast_path.evaluate(request, [])
        for limit in (0, -1, fast_path.MAX_FILES_LIMIT + 1, True, 2.5):
            with self.subTest(limit=limit):
                with self.assertRaises(fast_path.FastPathError):
                    fast_path.evaluate("fix the crash", [], limit)
        with self.assertRaises(fast_path.FastPathError):
            fast_path.evaluate("fix the crash", None)

    def test_request_is_stripped(self):
        self.assertEqual(fast_path.evaluate("  fix the crash \n", [])["request"],
                         "fix the crash")

    def test_render_lines(self):
        eligible = fast_path.render(fast_path.evaluate("fix the crash", [row("debugging", 9.0)]))
        self.assertEqual(eligible[0], "fast-path eligible")
        self.assertIn("invoke /agent-toolkit-for-android:debugging", eligible)
        self.assertEqual(eligible[-1], "nothing was changed and no build was run")
        refused = fast_path.render(fast_path.evaluate("add a Room migration", []))
        self.assertEqual(refused[0], "fast-path not eligible")
        self.assertTrue(any(line.startswith("escalate schema_migration: ") for line in refused))
        self.assertTrue(any(line.startswith("recommend ") for line in refused))

    def test_is_a_workflow_module(self):
        self.assertEqual(boundaries.classify("fast_path"), "workflow")
        source = (SCRIPTS / "fast_path.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("fast_path", source), [])


class CommandLineCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name) / "project"
        self.root.mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(["fast-path"] + [str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_text_eligible(self):
        code, out, err = self.run_aat("--root", self.root, "--request",
                                      "add a content description to the profile avatar image")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], "fast-path eligible")
        self.assertIn("files about 1 of at most 3", lines)
        self.assertIn("invoke /agent-toolkit-for-android:android-accessibility", lines)
        self.assertTrue(any(line.startswith("route skill android-accessibility (SK-")
                            for line in lines))
        self.assertTrue(any(line.startswith("why ") for line in lines))

    def test_text_escalation(self):
        code, out, err = self.run_aat("--root", self.root, "--request",
                                      "add a Room migration from version 3 to 4")
        self.assertEqual((code, err), (1, ""))
        self.assertTrue(out.startswith("fast-path not eligible\n"))
        self.assertIn("escalate schema_migration: ", out)
        self.assertIn("recommend orchestrate: aat orchestrate", out)
        self.assertIn("involve room-migration-planner", out)

    def test_json_eligible(self):
        code, out, err = self.run_aat("--root", self.root, "--format", "json", "--request",
                                      "fix the NullPointerException crash in LoginViewModel")
        self.assertEqual((code, err), (0, ""))
        body = json.loads(out)
        self.assertEqual((body["tool"], body["schemaVersion"], body["ok"], body["eligible"]),
                         ("aat fast-path", 1, True, True))
        self.assertEqual(body["route"]["canonical_name"], "android-code-fixer")
        self.assertEqual(body["escalations"], [])
        self.assertIsNone(body["recommendation"])

    def test_json_escalation(self):
        code, out, _ = self.run_aat("--root", self.root, "--format", "json", "--request",
                                    "build an app like a habit tracker")
        body = json.loads(out)
        self.assertEqual((code, body["ok"], body["eligible"], body["mode"]),
                         (1, False, False, "vibe"))
        self.assertIsNone(body["route"])
        self.assertEqual([e["code"] for e in body["escalations"]], ["greenfield_brief"])

    def test_max_files_option(self):
        request = "fix the crash in HomeScreen.kt and HomeViewModel.kt"
        code, out, _ = self.run_aat("--root", self.root, "--format", "json", "--max-files", 1,
                                    "--request", request)
        body = json.loads(out)
        self.assertEqual((code, body["maxFiles"], body["estimatedFiles"]), (1, 1, 2))
        self.assertIn("too_many_files", codes(body))
        code, out, _ = self.run_aat("--root", self.root, "--format", "json", "--max-files", 2,
                                    "--request", request)
        self.assertEqual((code, json.loads(out)["eligible"]), (0, True))

    def test_refusals_exit_2(self):
        missing = self.root / "missing"
        for args in (("--root", missing, "--request", "fix the crash"),
                     ("--root", self.root, "--request", "  "),
                     ("--root", self.root, "--request", "fix", "--max-files", 0),
                     ("--root", self.root, "--request", "fix", "--max-files", 999)):
            with self.subTest(args=args):
                code, out, err = self.run_aat(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertTrue(err.startswith("aat: "))
                self.assertNotIn(str(self.root), err)

    def test_usage_errors_exit_2(self):
        for args in ((), ("--root", self.root), ("--request", "fix"),
                     ("--root", self.root, "--request", "fix", "--max-files", "many")):
            with self.subTest(args=args):
                with contextlib.redirect_stderr(io.StringIO()), self.assertRaises(SystemExit) \
                        as caught:
                    self.run_aat(*args)
                self.assertEqual(caught.exception.code, 2)

    def test_writes_nothing(self):
        (self.root / "app").mkdir()
        (self.root / "app" / "build.gradle.kts").write_text("plugins {}\n", encoding="utf-8")
        before = sorted((p.relative_to(self.root).as_posix(), p.stat().st_mtime_ns)
                        for p in self.root.rglob("*"))
        self.run_aat("--root", self.root, "--request", "fix the crash in the cart screen")
        self.run_aat("--root", self.root, "--format", "json", "--request",
                     "add a Room migration")
        after = sorted((p.relative_to(self.root).as_posix(), p.stat().st_mtime_ns)
                       for p in self.root.rglob("*"))
        self.assertEqual(after, before)

    def test_help_lists_the_options(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit):
            aat.main(["fast-path", "--help"])
        for option in ("--root", "--request", "--max-files", "--format"):
            self.assertIn(option, out.getvalue())

    def test_no_network_module_is_imported(self):
        source = (SCRIPTS / "fast_path.py").read_text(encoding="utf-8")
        roots, dynamic = boundaries.imports_of(source)
        self.assertFalse(dynamic)
        self.assertEqual(roots - {"__future__"}, {"re", "orchestration_patterns"})
        self.assertNotIn("open(", source)


if __name__ == "__main__":
    unittest.main()
