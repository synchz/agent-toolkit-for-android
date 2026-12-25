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
        ("fix the NullPointerException crash in ProfileViewModel", "android-code-fixer",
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
        route = decide("fix the NullPointerException crash in ProfileViewModel")["route"]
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

    def test_action_clauses_joined_by_and(self):
        for request, phrase in (
                ("Fix the crash in the cart screen and add a unit test", "and add"),
                ("update the cart badge and remove the old banner", "and remove"),
                ("fix the checkout crash and improve the loading spinner", "and improve"),
                ("fix the cart crash and also add a unit test", "and also add")):
            with self.subTest(request=request):
                result = self.assert_escalates(request, "multiple_tasks", fast_path.ORCHESTRATE)
                matched = [m for e in result["escalations"] if e["code"] == "multiple_tasks"
                           for m in e["matched"]]
                self.assertIn(phrase, matched)

    def test_action_clauses_joined_by_ampersand_plus_comma_or_gerund(self):
        for request, phrase in (
                ("fix crash in cart & add a unit test", "& add"),
                ("fix the crash plus add a unit test", "plus add"),
                ("fix the crash, add a unit test", ", add"),
                ("fix the crash and adding tests", "and adding"),
                ("fixing the crash and removing the banner", "and removing"),
                ("fix the crash, then add a unit test", ", then add")):
            with self.subTest(request=request):
                result = self.assert_escalates(request, "multiple_tasks", fast_path.ORCHESTRATE)
                matched = [m for e in result["escalations"] if e["code"] == "multiple_tasks"
                           for m in e["matched"]]
                self.assertIn(phrase, matched)

    def test_harmless_ampersand_plus_and_comma(self):
        for request in ("fix the crash in HomeScreen.kt, HomeViewModel.kt",
                        "fix the padding of the Tom & Jerry card",
                        "fix the crash in the Disney Plus banner",
                        "add drag & drop to the cart list",
                        "add drag and drop to the cart list",
                        "fix the crash, making sure the list scrolls",
                        "add a header, a footer and a title to the cart screen",
                        "in HomeScreen.kt, fix the crash"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.action_conjunctions(request), [])
                self.assertNotIn("multiple_tasks", fast_path.escalation_hits(request))

    def multiple_tasks_matched(self, request):
        result = self.assert_escalates(request, "multiple_tasks", fast_path.ORCHESTRATE)
        return [m for e in result["escalations"] if e["code"] == "multiple_tasks"
                for m in e["matched"]]

    def test_drag_find_and_search_before_another_action(self):
        for request, phrase in (
                ("Fix the crash in search and add a unit test", "and add"),
                ("Fix the crash in drag and add a unit test", "and add"),
                ("Fix the crash in find and add a unit test", "and add"),
                ("fix the crash in search & add a unit test", "& add"),
                ("fix the crash in search and remove the old banner", "and remove"),
                ("add drag and drop and add a unit test", "and add"),
                ("fix search and replace and add a unit test", "and add")):
            with self.subTest(request=request):
                self.assertIn(phrase, self.multiple_tasks_matched(request))

    def test_drag_and_drop_find_and_search_and_replace_are_one_feature(self):
        for request in ("add drag and drop to the cart list", "add drag & drop to the cart list",
                        "add find and replace to the notes editor",
                        "add find & replace to the notes editor",
                        "fix search and replace in the notes editor",
                        "fix search & replace in the notes editor"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.action_conjunctions(request), [])
                self.assertNotIn("multiple_tasks", fast_path.escalation_hits(request))

    def test_semicolon_joins_two_actions(self):
        self.assertIn("; add", self.multiple_tasks_matched(
            "fix the crash in cart; add a unit test"))

    def test_semicolon_then_joins_two_actions(self):
        self.assertIn("; then add", self.multiple_tasks_matched(
            "fix the crash in cart; then add a unit test"))

    def test_then_joins_two_actions(self):
        self.assertIn("then add", self.multiple_tasks_matched(
            "fix the crash in cart then add a unit test"))

    def test_spaced_slash_joins_two_actions(self):
        self.assertIn("/ add", self.multiple_tasks_matched(
            "fix the crash in cart / add a unit test"))

    def test_spaced_plus_sign_joins_two_actions(self):
        self.assertIn("+ add", self.multiple_tasks_matched(
            "fix the crash in cart + add a unit test"))

    def test_or_joins_two_actions(self):
        self.assertIn("or add", self.multiple_tasks_matched(
            "fix the crash in cart or add a unit test"))

    def test_full_stop_joins_two_actions(self):
        self.assertIn(". add", self.multiple_tasks_matched(
            "fix the crash in cart. Add a unit test"))

    def test_gerund_after_comma_joins_two_actions(self):
        self.assertIn(", adding", self.multiple_tasks_matched(
            "fix the crash in cart, adding a unit test"))

    def test_harmless_slash_full_stop_and_or_and_comma_list(self):
        for request in ("fix the crash in app/src/main/Foo.kt",
                        "fix the null check in app/src/main/java/cart/CartScreen.kt",
                        "set the line height to 1.5 in CartScreen.kt",
                        "fix the crash in the cart screen on version 2.0.1",
                        "fix the crash when the user taps and/or swipes the card",
                        "fix the padding of the title, subtitle, icon and badge",
                        "fix the crash, e.g. a null check in CartScreen.kt",
                        "fix the C++ crash in native_cart.cpp"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.action_conjunctions(request), [])
                self.assertNotIn("multiple_tasks", fast_path.escalation_hits(request))
        result = decide("fix the crash in app/src/main/Foo.kt")
        self.assertTrue(result["eligible"], result["escalations"])

    def test_gerund(self):
        self.assertEqual([fast_path.gerund(v) for v in ("add", "remove", "fix", "write", "debug",
                                                        "drop", "clean up", "redo")],
                         ["adding", "removing", "fixing", "writing", "debugging", "dropping",
                          "cleaning up", "redoing"])

    def test_one_action_with_and_is_not_several_tasks(self):
        for request in ("fix the crash in HomeScreen.kt and HomeViewModel.kt",
                        "add a header and a footer to the cart screen",
                        "make the save and cancel buttons 48dp",
                        "align the title and subtitle on the profile card",
                        "the cart total and tax are wrong; fix the rounding"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.action_conjunctions(request), [])
                self.assertNotIn("multiple_tasks", fast_path.escalation_hits(request))
        result = decide("fix the crash in HomeScreen.kt and HomeViewModel.kt")
        self.assertTrue(result["eligible"], result["escalations"])

    def test_security_identifiers_and_file_names(self):
        for request, identifier in (
                ("update LoginViewModel.kt to show a spinner", "LoginViewModel"),
                ("fix crash in AuthRepository.kt", "AuthRepository"),
                ("fix the crash in LoginViewModel", "LoginViewModel"),
                ("fix the NullPointerException crash in TokenStore", "TokenStore"),
                ("fix the leak in SessionManager", "SessionManager"),
                ("clear the field in PasswordField.kt", "PasswordField"),
                ("fix the CredentialCache crash", "CredentialCache"),
                ("fix the CryptoHelper null check", "CryptoHelper"),
                ("move ApiKeyProvider into the data package", "ApiKeyProvider"),
                ("fix the PermissionsBanner padding", "PermissionsBanner"),
                ("fix the PaymentSheet layout", "PaymentSheet"),
                ("fix the BillingClientWrapper crash", "BillingClientWrapper"),
                ("fix the crash in user_session_store.kt", "user_session_store"),
                ("fix UserAuthenticator retry", "UserAuthenticator"),
                ("fix the padding of SignInButton", "SignInButton"),
                ("fix the crash in LogOutDialog.kt", "LogOutDialog")):
            with self.subTest(request=request):
                result = self.assert_escalates(request, "security_sensitive",
                                               fast_path.ORCHESTRATE,
                                               "android-security-reviewer")
                matched = [m for e in result["escalations"] if e["code"] == "security_sensitive"
                           for m in e["matched"]]
                self.assertIn(identifier, matched)

    def security_matched(self, request):
        result = self.assert_escalates(request, "security_sensitive", fast_path.ORCHESTRATE,
                                       "android-security-reviewer")
        return [m for e in result["escalations"] if e["code"] == "security_sensitive"
                for m in e["matched"]]

    def test_single_part_security_file_and_class_names(self):
        for request, identifier in (
                ("fix the crash in Session.kt", "Session"),
                ("fix the crash in Pin.kt", "Pin"),
                ("fix the crash in Otp.kt", "Otp"),
                ("fix the null check in Session", "Session"),
                ("fix the padding of the Pin class", "Pin"),
                ("fix the crash in Otp", "Otp")):
            with self.subTest(request=request):
                self.assertIn(identifier, self.security_matched(request))

    def test_every_security_name_word_alone_and_as_a_part(self):
        words = ("Session", "Pin", "Otp", "Auth", "Token", "Key", "Crypto", "Keystore",
                 "Biometric", "Password")
        self.assertEqual({w.casefold() for w in words}, set(fast_path.SECURITY_NAME_WORDS))
        for word in words:
            for request, identifier in (
                    ("fix the crash in %s" % word, word),
                    ("fix the crash in %s.kt" % word, word),
                    ("fix the crash in %sManager" % word, word + "Manager"),
                    ("fix the crash in %sManager.kt" % word, word + "Manager"),
                    ("fix the crash in Cached%sStore.kt" % word, "Cached%sStore" % word),
                    ("fix the crash in user_%s_store.kt" % word.casefold(),
                     "user_%s_store" % word.casefold())):
                with self.subTest(request=request):
                    self.assertIn(identifier, self.security_matched(request))

    def test_security_name_word_exceptions(self):
        for request in ("apply DesignTokens to the card", "apply Design Tokens to the card",
                        "handle the KeyEvent in SearchView", "fix the onKeyDown handler",
                        "Key events are dropped in SearchView", "fix the KeyboardHelper close",
                        "pin the header to the top of the list",
                        "the key point is the padding of the card"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.security_identifiers(request), [])
                self.assertNotIn("security_sensitive", fast_path.escalation_hits(request))
        for request in ("apply DesignTokens to the card", "handle the KeyEvent in SearchView"):
            with self.subTest(decide=request):
                self.assertNotIn("security_sensitive", codes(decide(request)))

    def test_backticked_security_words_are_code_whatever_their_case(self):
        for request, identifier in (
                ("Fix the crash in `pin`", "pin"),
                ("Fix the crash when `key` is null", "key"),
                ("fix the crash when `keys` is empty", "keys"),
                ("fix the crash in `pins`", "pins"),
                ("fix the crash when `session` is null", "session")):
            with self.subTest(request=request):
                self.assertIn(identifier, self.security_matched(request))

    def test_prose_pin_and_key_stay_prose_outside_backticks(self):
        for request in ("pin the header to the top of the list",
                        "the key point is the padding of the card",
                        "fix the padding of `CartHeader` and pin the header",
                        "fix the `Key events` handler in SearchView"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.security_identifiers(request), [])
                self.assertNotIn("security_sensitive", fast_path.escalation_hits(request))

    def test_identifier_parts(self):
        self.assertEqual(fast_path.identifier_parts("LoginViewModel"),
                         ["login", "view", "model"])
        self.assertEqual(fast_path.identifier_parts("OAuthClient"), ["o", "auth", "client"])
        self.assertEqual(fast_path.identifier_parts("user_session_store"),
                         ["user", "session", "store"])
        self.assertEqual(fast_path.identifier_parts("Base64Key"), ["base", "64", "key"])

    def test_too_many_files(self):
        result = self.assert_escalates(
            "fix the crash in HomeScreen.kt, HomeViewModel.kt, HomeRepository.kt and "
            "HomeDao.kt", "too_many_files", fast_path.ORCHESTRATE)
        self.assertEqual(result["estimatedFiles"], 4)

    def test_stated_and_open_file_counts(self):
        self.assertIn("too_many_files", codes(decide("fix the crash touching 5 files")))
        self.assertIn("too_many_files", codes(decide("fix the crash in six source files")))
        self.assertIn("too_many_files", codes(decide("fix the crash in several files")))

    def test_number_words_above_twenty(self):
        for request, count in (("update twenty one files to the new logger", 21),
                               ("update 21 files to the new logger", 21),
                               ("update thirty files to the new logger", 30),
                               ("update 30 files to the new logger", 30),
                               ("update forty files to the new logger", 40),
                               ("update fifty files to the new logger", 50),
                               ("update 50 files to the new logger", 50),
                               ("update one hundred files to the new logger", 100),
                               ("update a hundred files to the new logger", 100),
                               ("update 100 files to the new logger", 100),
                               ("update twenty-one files to the new logger", 21),
                               ("update thirty five files to the new logger", 35),
                               ("update ninety-nine source files", 99),
                               ("update one hundred and five files", 105),
                               ("update two thousand files", 2000),
                               ("update 2,000 files", 2000),
                               ("update a dozen files", 12)):
            with self.subTest(request=request):
                estimate, reasons, _ = fast_path.file_estimate(request, 3)
                self.assertEqual(estimate, count)
                self.assertIn("states a count of %d file(s)" % count, reasons)
                self.assertIn("too_many_files", codes(decide(request)))

    def test_number_value(self):
        for phrase, value in (("twenty one", 21), ("thirty five", 35), ("one hundred", 100),
                              ("a hundred", 100), ("one hundred and five", 105),
                              ("three hundred twenty", 320), ("two thousand", 2000),
                              ("a dozen", 12), ("40", 40), ("eleven", 11)):
            with self.subTest(phrase=phrase):
                self.assertEqual(fast_path.number_value(phrase), value)
        self.assertIsNone(fast_path.number_value("cart"))

    def test_unrecognised_counts_are_conservative(self):
        for request in ("update fourty files", "update 50k files", "update a few files",
                        "update hundreds of files", "update a bunch of files"):
            with self.subTest(request=request):
                estimate, _, open_ended = fast_path.file_estimate(request, 3)
                self.assertEqual(estimate, 4)
                self.assertTrue(open_ended)
                self.assertIn("too_many_files", codes(decide(request)))
        estimate, reasons, _ = fast_path.file_estimate("update the files in the cart screen", 3)
        self.assertEqual(estimate, 2)
        self.assertIn("mentions files without a count; assumed to touch at least two", reasons)
        self.assertEqual(fast_path.file_estimate("update the cart screen", 3)[0], 1)

    def test_custom_max_files_with_number_words(self):
        candidates = [row("debugging", 9.0)]
        request = "replace the deprecated call in thirty files"
        self.assertTrue(fast_path.evaluate(request, candidates, 30)["eligible"])
        self.assertEqual(codes(fast_path.evaluate(request, candidates, 29)), {"too_many_files"})
        request = "replace the deprecated call in one hundred files"
        result = fast_path.evaluate(request, candidates, fast_path.MAX_FILES_LIMIT)
        self.assertEqual(codes(result), {"too_many_files"})
        self.assertEqual(result["estimatedFiles"], 100)
        request = "replace the deprecated call in twenty-one files"
        self.assertTrue(fast_path.evaluate(request, candidates, 21)["eligible"])
        self.assertEqual(codes(fast_path.evaluate(request, candidates, 20)), {"too_many_files"})
        result = fast_path.evaluate("replace the call in fourty files", candidates, 50)
        self.assertEqual((result["estimatedFiles"], codes(result)), (51, {"too_many_files"}))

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
                        "make the app icon round", "fix the crash in ProfileViewModel",
                        "the release build is missing a string",
                        "apply DesignTokens to the card", "handle the KeyEvent in SearchView",
                        "show the author in BookAuthorView", "fix the SpinnerView padding",
                        "make the KeyboardHelper close on scroll"):
            with self.subTest(request=request):
                self.assertEqual(fast_path.escalation_hits(request), {})

    def test_security_identifier_is_not_a_near_miss(self):
        result = decide("fix the crash in LoginViewModel")
        self.assertFalse(result["eligible"])
        self.assertIn("LoginViewModel",
                      fast_path.escalation_hits("fix the crash in LoginViewModel")
                      ["security_sensitive"])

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
                                      "fix the NullPointerException crash in ProfileViewModel")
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

    def test_max_files_option_with_number_words(self):
        request = "replace the deprecated call in thirty files"
        code, out, _ = self.run_aat("--root", self.root, "--format", "json", "--max-files", 3,
                                    "--request", request)
        body = json.loads(out)
        self.assertEqual((code, body["estimatedFiles"]), (1, 30))
        self.assertIn("too_many_files", codes(body))
        code, out, _ = self.run_aat("--root", self.root, "--format", "json", "--max-files", 30,
                                    "--request", request)
        body = json.loads(out)
        self.assertEqual(body["estimatedFiles"], 30)
        self.assertNotIn("too_many_files", codes(body))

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
