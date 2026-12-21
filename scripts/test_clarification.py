"""Tests of the business clarification protocol and its gates.

Usage:
    python -m unittest scripts.test_clarification

The unit tests use plain dictionaries. The integration tests drive the
orchestrator with the stub runtime on a temporary git repository, as
`test_orchestrator` does. No network.
"""

import copy
import json
import sys
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import checkpoint  # noqa: E402
import clarification as cl  # noqa: E402
import contracts  # noqa: E402
import evidencecheck  # noqa: E402
import orchestrator as orch  # noqa: E402
import packets  # noqa: E402
import refine  # noqa: E402
import runtime as rt  # noqa: E402
from test_orchestrator import Base, edit, task  # noqa: E402

NOW = "2026-01-01T00:00:00Z"
LATER = "2026-01-02T00:00:00Z"
OWNER = "owner:example"
DELEGATE = "delegate:architect-review"
RESPONDENTS = [{"id": OWNER, "role": "owner"},
               {"id": DELEGATE, "role": "delegated_architect",
                "categories": ["offline_and_sync", "notifications_and_background"]}]
GOOD_SHA = "b" * 40


def complete_scope():
    """A scope that states every rule it implies, with no contradiction."""
    return {
        "epics": [{"id": "E1", "title": "Shared grocery list", "stories": [
            {"id": "S1",
             "text": "Members of a household share a grocery list. The list owner can "
                     "delete the list; members can add and check off items.",
             "acceptance_criteria": [
                 {"id": "AC1", "text": "When a member adds an item, every member sees it "
                                       "at the top of the list."},
                 {"id": "AC2", "text": "An item name must not be empty and a duplicate "
                                       "name is rejected with a message."}],
             "tasks": ["T1"]},
            {"id": "S2",
             "text": "The list works offline. Offline edits are queued until the "
                     "connection returns, and the most recent change wins on conflict.",
             "acceptance_criteria": [
                 {"id": "AC3", "text": "When the device is offline, an added item is shown "
                                       "and sent after the connection returns."}],
             "tasks": ["T2"]}]}],
        "out_of_scope": ["Payments, reminders and recipe suggestions"],
        "decisions": [
            {"category": "data_ownership_and_retention",
             "text": "The list belongs to the household owner and is erased 30 days after "
                     "the owner deletes it."},
            {"category": "accessibility_and_ui",
             "text": "Screens meet WCAG 2.2 AA with screen reader labels."}],
    }


def offline_gap_scope():
    """The complete scope without its offline conflict rule: one question, for T2 only."""
    scope = complete_scope()
    scope["epics"][0]["stories"][1]["text"] = "The list works offline and syncs between devices."
    return scope


def incomplete_scope():
    """Capabilities named with no governing rule, and no vague word anywhere."""
    return {"requirements": [
        {"id": "R1", "text": "Members of a household share a grocery list.", "tasks": ["T1"]},
        {"id": "R2", "text": "The list works offline and syncs across devices.",
         "tasks": ["T2"]},
        {"id": "R3", "text": "Each member gets a reminder when an item is added.",
         "tasks": ["T3"]},
        {"id": "R4", "text": "A premium subscription unlocks unlimited lists.",
         "tasks": ["T4"]},
        {"id": "R5", "text": "People sign in to their account and export their lists.",
         "tasks": ["T5"]},
        {"id": "R6", "text": "The app records usage analytics.", "tasks": ["T6"]},
        {"id": "R7", "text": "People place a delivery order at checkout.", "tasks": ["T7"]}]}


def conflicting_scope():
    return {
        "requirements": [
            {"id": "R1", "text": "Visitors browse recipes anonymously without an account.",
             "acceptance_criteria": ["If the network fails, the last copy is shown."]},
            {"id": "R2", "text": "An authenticated account is required for all actions.",
             "acceptance_criteria": ["Signing in with a passkey opens the recipe list."]},
            {"id": "R3", "text": "Recipes are stored only on the device.",
             "acceptance_criteria": ["When storage is full, an error is shown."]},
            {"id": "R4", "text": "Recipes are synced with the server in real time.",
             "acceptance_criteria": ["If the upload fails, it is retried."]},
            {"id": "R5", "text": "Drafts are kept for 30 days.",
             "acceptance_criteria": ["When a draft expires it is removed."]},
            {"id": "R6", "text": "Drafts are kept for 90 days.",
             "acceptance_criteria": ["When a draft expires it is removed."]},
            {"id": "R7", "text": "Editors can delete recipes.",
             "acceptance_criteria": ["If a recipe is missing, an empty state is shown."]},
            {"id": "R8", "text": "Editors cannot delete recipes.",
             "acceptance_criteria": ["If a recipe is missing, an empty state is shown."]}],
        "out_of_scope": ["Meal planning"],
        "decisions": [{"category": "accessibility_and_ui",
                       "text": "Screens meet WCAG 2.2 AA."}]}


def ledger(scope=None, policy=None, analyzer=None):
    return cl.open_ledger("ORC-0123456789ab", scope or incomplete_scope(), RESPONDENTS,
                          now=NOW, policy=policy, analyzer=analyzer)


def answer_for(book, question, by=OWNER, role="owner", text="The decided rule."):
    return {"question_id": question["question_id"], "answer": text, "answered_by": by,
            "respondent_role": role, "requirement_revision": book["requirementRevision"],
            "requirement_digest": book["requirementDigest"]}


def by_category(book, category, status=cl.OPEN):
    return [q for q in book["questions"] if q["category"] == category and q["status"] == status]


def evidence(criterion="AC1"):
    return evidencecheck.seal({
        "id": "EV-1", "runId": "RUN-1", "criterionId": criterion, "command": "./gradlew test",
        "exitCode": 0, "executedTests": 2, "revision": GOOD_SHA, "verdict": "passed",
        "trackedState": {"before": "ab", "after": "ab"}})


class DetectionCase(unittest.TestCase):
    def test_a_complete_scope_raises_no_question(self):
        questions, rejected = cl.detect_questions(complete_scope())
        self.assertEqual(questions, [])
        self.assertEqual(rejected, [])

    def test_an_incomplete_scope_raises_blocking_questions_without_vague_words(self):
        scope = incomplete_scope()
        for item in scope["requirements"]:
            self.assertEqual(refine.ambiguities(item["text"]), [], item["id"])
        questions, _ = cl.detect_questions(scope)
        categories = {q["category"] for q in questions if q["blocking"]}
        self.assertLessEqual({
            "user_roles_and_permissions", "offline_and_sync", "notifications_and_background",
            "payments_and_financial", "authentication_and_authorization",
            "data_ownership_and_retention", "privacy_and_consent",
            "validation_and_duplicate_actions", "state_transitions_and_failure_states",
            "mvp_boundaries_and_out_of_scope", "acceptance_criteria_and_edge_cases"},
            categories)
        offline = [q for q in questions if q["category"] == "offline_and_sync"][0]
        self.assertEqual(offline["requirement_ids"], ["R2"])
        self.assertEqual(offline["affected_tasks"], ["T2"])
        self.assertEqual(offline["source_of_ambiguity"], "missing_requirement")
        for question in questions:
            self.assertEqual(contracts.shape_problems("clarification", question), [])
            self.assertEqual(question["status"], "open")
            self.assertIsNone(question["answer"])

    def test_each_domain_is_detected_on_its_own(self):
        cases = {
            "user_roles_and_permissions": "Administrators manage the team workspace.",
            "authentication_and_authorization": "People create an account with a profile.",
            "offline_and_sync": "Notes are cached locally for use without a connection.",
            "notifications_and_background": "A timer starts a background job every hour.",
            "payments_and_financial": "Customers pay for a premium plan.",
            "data_ownership_and_retention": "People export their photos to cloud storage.",
            "privacy_and_consent": "The map shows the current location of the courier.",
            "validation_and_duplicate_actions": "Guests submit a booking form.",
            "state_transitions_and_failure_states": "Each order moves through its lifecycle.",
            "business_rules_and_invariants": "Each member has a points balance.",
        }
        for category, text in cases.items():
            with self.subTest(category):
                scope = {"requirements": [{"id": "R1", "text": text, "acceptance_criteria": [
                    "The home page shows the result."]}], "out_of_scope": ["Ads"]}
                self.assertEqual(refine.ambiguities(text), [])
                found = {q["category"] for q in cl.detect_questions(scope)[0]}
                self.assertIn(category, found)

    def test_a_decision_or_a_stated_rule_closes_the_question(self):
        scope = {"requirements": [{"id": "R1", "text": "Customers pay for a premium plan.",
                                   "acceptance_criteria": ["If the network is down, an error "
                                                           "is shown."]}],
                 "out_of_scope": ["Ads"]}
        found = {q["category"] for q in cl.detect_questions(scope)[0]}
        self.assertIn("payments_and_financial", found)
        scope["requirements"][0]["text"] += (" If the payment fails, the plan stays inactive; "
                                             "purchases are non-refundable.")
        found = {q["category"] for q in cl.detect_questions(scope)[0]}
        self.assertNotIn("payments_and_financial", found)
        scope["requirements"][0]["text"] = "Customers pay for a premium plan."
        scope["decisions"] = [{"category": "payments_and_financial",
                               "text": "Store refund policy applies; failed renewals get a "
                                       "three day grace period."}]
        found = {q["category"] for q in cl.detect_questions(scope)[0]}
        self.assertNotIn("payments_and_financial", found)

    def test_conflicting_rules_raise_blocking_conflict_questions(self):
        questions, _ = cl.detect_questions(conflicting_scope())
        conflicts = {q["category"]: q for q in questions
                     if q["source_of_ambiguity"] == "conflicting_requirement"}
        self.assertEqual(conflicts["authentication_and_authorization"]["requirement_ids"],
                         ["R1", "R2"])
        self.assertEqual(conflicts["offline_and_sync"]["requirement_ids"], ["R3", "R4"])
        self.assertEqual(conflicts["data_ownership_and_retention"]["requirement_ids"],
                         ["R5", "R6"])
        self.assertEqual(conflicts["user_roles_and_permissions"]["requirement_ids"],
                         ["R7", "R8"])
        self.assertTrue(all(q["blocking"] for q in conflicts.values()))
        self.assertIn("anonymously", conflicts["authentication_and_authorization"]["reason"])

    def test_a_scoped_requirement_is_not_a_conflict(self):
        scope = {"requirements": [
            {"id": "R1", "text": "Visitors browse recipes without an account.",
             "acceptance_criteria": ["If the network fails, the last copy is shown."]},
            {"id": "R2", "text": "Saving a recipe requires a signed-in account.",
             "acceptance_criteria": ["Signing in with a passkey saves the recipe."]}],
            "out_of_scope": ["Meal planning"]}
        questions, _ = cl.detect_questions(scope)
        self.assertFalse([q for q in questions
                          if q["source_of_ambiguity"] == "conflicting_requirement"])

    def test_structural_gaps(self):
        scope = {"epics": [{"id": "E1", "title": "Profile", "stories": [
            {"id": "S1", "text": "Show the reading list.",
             "acceptance_criteria": ["The list loads fast."]},
            {"id": "S2", "text": "Show the reading history."}]}]}
        found = {(q["category"], q["source_of_ambiguity"]): q
                 for q in cl.detect_questions(scope)[0]}
        mvp = found[("mvp_boundaries_and_out_of_scope", "scope_boundary_gap")]
        self.assertEqual(mvp["affected_tasks"], [])
        self.assertTrue(mvp["blocking"])
        missing = found[("acceptance_criteria_and_edge_cases", "missing_requirement")]
        self.assertEqual(missing["requirement_ids"], ["S2"])
        self.assertEqual(missing["story_id"], "S2")
        self.assertEqual(missing["epic_id"], "E1")
        vague = found[("acceptance_criteria_and_edge_cases", "semantic_gap")]
        self.assertIn("fast", vague["reason"])
        self.assertFalse(found[("acceptance_criteria_and_edge_cases", "edge_case_gap")]
                         ["blocking"])

    def test_question_ids_are_deterministic(self):
        first = [q["question_id"] for q in cl.detect_questions(incomplete_scope())[0]]
        second = [q["question_id"] for q in cl.detect_questions(incomplete_scope())[0]]
        self.assertEqual(first, second)
        self.assertEqual(len(set(first)), len(first))

    def test_a_malformed_scope_is_refused(self):
        for scope in (None, {}, {"requirements": [{"text": "x"}]},
                      {"requirements": [{"id": "R1", "text": "x"}], "extra": 1},
                      {"requirements": [{"id": "R1"}, {"id": "R1"}]}):
            with self.subTest(scope=scope), self.assertRaises(cl.ClarificationError):
                cl.normalize_scope(scope)


FOCUS_GARDEN = [
    "Garden screen showing plants earned from completed focus sessions.",
    "History screen showing completed sessions and daily focus totals.",
    "Bottom navigation with exactly three primary destinations: Focus, Garden, History.",
    "Shared Room-backed state so Garden and History update when a session completes.",
    "Verification of the new screens and of unchanged Focus timer behavior.",
    "The app stays local and offline."]

# The requirement lines of a greenfield offline notes brief from a field run.
FIELD_NOTES = [
    "Build Field Notes Android, a greenfield offline-first Android app for capturing, "
    "organizing, and reviewing structured field notes.",
    "Pure Kotlin/Compose/Material 3 Android app with clean multi-module architecture "
    "(:app, :core:domain, :core:data, :feature:notes).",
    "Create, edit, view, archive, and delete field notes with title, body, category, "
    "and timestamp.",
    "Local-only offline persistence using Room in :core:data with no network or "
    "INTERNET permission.",
    "Typed Jetpack Compose Navigation between Notes List, Note Detail, and Note Editor "
    "screens, with clean back-navigation handling.",
    "Accessibility support: semantic headings, content descriptions, state descriptions, "
    "minimum 48dp touch targets, and deterministic Compose focus navigation order.",
    "Unit tests in :core:domain (pure JVM :test) and :feature:notes (:testDebugUnitTest), "
    "plus passing :app:assembleDebug and :app:lintDebug."]


def blocking_categories(texts, criteria=True, out_of_scope=("Accounts",)):
    scope = {"requirements": [
        dict({"id": "R%d" % (n + 1), "text": text},
             **({"acceptance_criteria": ["The home page shows the result."]} if criteria else {}))
        for n, text in enumerate(texts)]}
    if out_of_scope:
        scope["out_of_scope"] = list(out_of_scope)
    return {q["category"] for q in cl.detect_questions(scope)[0] if q["blocking"]}


class OrderAndLocalOnlyCase(unittest.TestCase):
    """Issue 81: "order" as a sequence, and an offline app with no network."""

    def test_order_as_a_sequence_raises_no_flow_question(self):
        for text in ("Accessibility support with deterministic Compose focus navigation order.",
                     "The list keeps the sort order the person chose.",
                     "Tabs follow the screen reader traversal order.",
                     "Notes are shown in alphabetical order.",
                     "Notes are listed in descending order of creation time.",
                     "The display order of cards follows the reading order.",
                     "Items are kept in order.", "The order of the tabs never changes."):
            with self.subTest(text):
                found = blocking_categories([text])
                self.assertNotIn("state_transitions_and_failure_states", found)
                self.assertNotIn("validation_and_duplicate_actions", found)

    def test_real_orders_still_raise_the_flow_question(self):
        for text in ("People place an order for coffee.", "The order status is shown.",
                     "Customers see their orders.", "Each order is packed and shipped."):
            with self.subTest(text):
                self.assertIn("state_transitions_and_failure_states",
                              blocking_categories([text], out_of_scope=("Sharing",)))

    def test_local_only_offline_storage_with_no_network_raises_no_sync_question(self):
        for texts in (["An offline-first notes app.",
                       "Local-only offline persistence using Room in :core:data with no "
                       "network or INTERNET permission."],
                      ["Notes work offline on a single device."],
                      ["Offline notes with no server, no sync and no cloud backup."],
                      ["Offline notes; data never leaves the device."]):
            with self.subTest(texts):
                self.assertNotIn("offline_and_sync", blocking_categories(texts))

    def test_offline_with_sync_server_or_devices_still_asks(self):
        for texts in (["Local-only offline storage with no network permission.",
                       "Notes sync to the server when online."],
                      ["Offline notes with no INTERNET permission.",
                       "Notes are available across devices."],
                      ["Offline editing of notes; no network calls while editing.",
                       "A backend keeps a copy of every note."],
                      ["The app works offline."],
                      ["Notes can be edited without a network connection."],
                      ["The app stays local and offline."],
                      ["Notes sync in the background."]):
            with self.subTest(texts):
                self.assertIn("offline_and_sync", blocking_categories(texts))

    def test_purchase_orders_with_sequence_like_words_still_ask(self):
        for text in ("Customers can change the order until it is shipped.",
                     "Customers browse their orders by date.",
                     "Customers sort orders by date.",
                     "Users can repeat the same order with one tap.",
                     "Set the order quantity.",
                     "Display order details to the customer."):
            with self.subTest(text):
                found = blocking_categories([text], out_of_scope=("Sharing",))
                self.assertIn("state_transitions_and_failure_states", found)
                self.assertIn("validation_and_duplicate_actions", found)

    def test_sequence_orders_named_in_review_stay_ignored(self):
        for text in ("Accessibility support with deterministic Compose focus navigation order.",
                     "The sort order is saved.", "Tabs follow the traversal order.",
                     "Notes are shown in alphabetical order.",
                     "Notes are listed in descending order of creation time.",
                     "The order of the tabs never changes."):
            with self.subTest(text):
                found = blocking_categories([text])
                self.assertNotIn("state_transitions_and_failure_states", found)
                self.assertNotIn("validation_and_duplicate_actions", found)

    def test_a_brief_that_still_uses_a_server_or_device_asks_about_sync(self):
        for texts in (["Works offline; no network calls while editing.",
                       "Edits are pushed to the API later."],
                      ["Offline notes app with no network permission.",
                       "Notes can be shared with other phones over Bluetooth."],
                      ["Offline app, no internet needed.",
                       "Data is mirrored to a family tablet."],
                      ["An offline-first notes app with no accounts."],
                      ["Works offline; no network calls while editing."]):
            with self.subTest(texts):
                self.assertIn("offline_and_sync", blocking_categories(texts))

    def test_another_editing_device_or_surface_still_asks_about_sync(self):
        base = "Offline notes app with no network permission."
        for other in ("A companion Wear OS app edits the same notes.",
                      "Notes are edited on the smartwatch too.",
                      "Notes are also editable on the desktop app.",
                      "Notes are also editable in the web app.",
                      "Notes are copied to a laptop over Wi-Fi.",
                      "Notes are sent over NFC to a nearby device."):
            with self.subTest(other):
                self.assertIn("offline_and_sync", blocking_categories([base, other]))

    def test_a_negated_other_device_does_not_ask_about_sync(self):
        base = "Offline notes app with no network permission."
        for other in ("There is no companion app.",
                      "No web app, no desktop app and no Wi-Fi transfer."):
            with self.subTest(other):
                self.assertNotIn("offline_and_sync", blocking_categories([base, other]))

    def test_a_limit_after_a_comma_still_asks_about_sync(self):
        self.assertIn("offline_and_sync", blocking_categories(
            ["Offline notes; no network, except for nightly backups."]))

    def test_the_field_notes_brief_raises_no_sync_or_flow_question(self):
        found = blocking_categories(FIELD_NOTES)
        self.assertNotIn("offline_and_sync", found)
        self.assertNotIn("state_transitions_and_failure_states", found)

    def test_a_whole_app_negation_still_rules_out_sync(self):
        for texts in (["Offline app, no internet needed."],
                      ["Offline notes; data never leaves the phone."]):
            with self.subTest(texts):
                self.assertNotIn("offline_and_sync", blocking_categories(texts))

    def test_a_negated_sync_word_is_not_a_sync_mention(self):
        self.assertNotIn("offline_and_sync",
                         blocking_categories(["Notes are stored in Room with no sync."]))


class LocalPhrasingCase(unittest.TestCase):
    """Issue 72: words of a local Android app that are not a business rule."""

    def test_the_focus_garden_brief_raises_no_sharing_or_background_question(self):
        found = blocking_categories(FOCUS_GARDEN)
        self.assertNotIn("data_ownership_and_retention", found)
        self.assertNotIn("notifications_and_background", found)
        # The other product questions are unchanged: the offline rule is still
        # asked, and so are a missing boundary and missing criteria.
        self.assertIn("offline_and_sync", found)
        bare = blocking_categories(FOCUS_GARDEN, criteria=False, out_of_scope=())
        self.assertLessEqual({"mvp_boundaries_and_out_of_scope",
                              "acceptance_criteria_and_edge_cases", "offline_and_sync"}, bare)
        self.assertNotIn("data_ownership_and_retention", bare)
        self.assertNotIn("notifications_and_background", bare)

    def test_state_shared_inside_the_app_is_not_data_sharing(self):
        for text in ("Shared Room-backed state so Garden and History update together.",
                     "A shared state holder keeps the timer value.",
                     "A shared ViewModel holds the session list.",
                     "Shared preferences keep the last chosen duration.",
                     "A flow shared between screens carries the session total.",
                     "The repository is shared between the Garden and History screens.",
                     "Shared element transitions animate the plant card."):
            with self.subTest(text):
                self.assertNotIn("data_ownership_and_retention", blocking_categories([text]))

    def test_a_local_only_constraint_counts_against_bare_sharing(self):
        self.assertIn("data_ownership_and_retention",
                      blocking_categories(["Session summaries are shared."]))
        self.assertNotIn("data_ownership_and_retention", blocking_categories(
            ["Session summaries are shared.", "The app stays local and offline."]))
        self.assertNotIn("data_ownership_and_retention", blocking_categories(
            ["Session summaries are shared.", "Data is stored only on the device."]))

    def test_real_sharing_and_export_still_raise_the_question(self):
        for texts in (["People share their garden with friends."],
                      ["People share a session summary with other people.",
                       "The app stays local and offline."],
                      ["People export their session history."],
                      ["Sessions are uploaded to cloud storage."],
                      ["The garden is shared with family members."]):
            with self.subTest(texts):
                self.assertIn("data_ownership_and_retention", blocking_categories(texts))

    def test_sharing_with_others_counts_even_after_app_state_words(self):
        # Sharing with people, other devices or the cloud anywhere in the
        # sentence is real sharing, even when "shared" is followed by state.
        for texts in (["Shared Room-backed state with my family."],
                      ["Shared state across devices for every user."],
                      ["A shared ViewModel sends the garden to friends."],
                      ["Shared Room-backed state with my family.",
                       "The app stays local and offline."],
                      ["Shared state across devices for every user.",
                       "The app stays local and offline."]):
            with self.subTest(texts):
                self.assertIn("data_ownership_and_retention", blocking_categories(texts))

    def test_a_local_only_brief_keeps_sharing_that_leaves_the_device(self):
        local = "The app stays local and offline."
        for text in ("Share the plant list via the Android share sheet.",
                     "Users share photos.",
                     "People share their garden.",
                     "Sharing a session summary sends it by email."):
            with self.subTest(text):
                self.assertIn("data_ownership_and_retention",
                              blocking_categories([text, local]))
        # "shared" state inside a local app is still not a sharing question.
        self.assertNotIn("data_ownership_and_retention", blocking_categories(FOCUS_GARDEN))

    def test_an_in_app_timer_is_not_background_work(self):
        for text in ("The Focus timer counts down 25 minutes on screen.",
                     "Verification of unchanged Focus timer behavior.",
                     "A timer shows the elapsed time of the session."):
            with self.subTest(text):
                self.assertNotIn("notifications_and_background", blocking_categories([text]))

    def test_reminders_alarms_and_background_timers_still_raise_the_question(self):
        for text in ("A reminder tells people to start a session.",
                     "An alarm rings at the end of the session.",
                     "A notification is shown when the session ends.",
                     "The timer keeps running when the app is closed.",
                     "The timer rings when the session ends.",
                     "A background job uploads the history every night.",
                     "A scheduled task cleans old sessions.",
                     "A timer starts a background job every hour.",
                     "A timer that keeps counting when the user leaves the app.",
                     "The timer keeps counting in the background.",
                     "The timer continues while the app is minimized.",
                     "The timer still runs when the user switches to another app.",
                     "The timer continues counting after the app closes.",
                     "The timer keeps going even if the user locks the phone.",
                     "A timer beeps at the end.",
                     "The timer plays a sound at zero.",
                     "The timer must survive a reboot.",
                     # Background wording in the sentence after the timer.
                     "A timer shows elapsed time. It keeps running when the phone sleeps."):
            with self.subTest(text):
                self.assertIn("notifications_and_background", blocking_categories([text]))

    def test_a_banner_without_network_is_not_a_local_only_brief(self):
        # "no network", "no server" or "no backend" alone describe app states,
        # not where data is kept, and do not relax a sharing question.
        for other in ("Show a banner when there is no network.",
                      "An error is shown when there is no server response.",
                      "The settings screen says when there is no backend."):
            with self.subTest(other):
                self.assertIn("data_ownership_and_retention", blocking_categories(
                    [other, "Users can view shared albums."]))
        for local in ("There is no cloud.", "There is no server storage.",
                      "The app has no backend sync."):
            with self.subTest(local):
                self.assertNotIn("data_ownership_and_retention", blocking_categories(
                    [local, "Users can view shared albums."]))

    def test_backups_and_sharing_from_other_devices_are_real_sharing(self):
        local = "The app is offline-only."
        for texts in (["Shared state is backed up to Google Drive."],
                      ["Shared state is backed up to Google Drive.", local],
                      ["Shared state has a nightly backup.", local],
                      ["Users can see shared trips from their friends' devices", local],
                      ["Users can see shared trips from Anna's phone.", local]):
            with self.subTest(texts):
                self.assertIn("data_ownership_and_retention", blocking_categories(texts))


class AnalyzerCase(unittest.TestCase):
    def test_findings_are_normalized_grouped_filtered_and_rejected(self):
        seen = []

        def analyzer(normalized):
            seen.append(normalized)
            return [
                {"category": "offline_and_sync", "source_of_ambiguity": "missing_requirement",
                 "question_text": "May two devices edit the same item at once?",
                 "requirement_ids": ["R2"], "affected_tasks": ["T2"]},
                {"category": "data_ownership_and_retention",
                 "question_text": "Who keeps the list after leaving the household?",
                 "requirement_ids": ["R1"]},
                {"category": "business_rules_and_invariants",
                 "question_text": "Is there a maximum number of items per list?",
                 "requirement_ids": ["R1"], "blocking": False, "affected_tasks": ["T1"]},
                {"category": "nonsense", "question_text": "x"},
                {"category": "privacy_and_consent", "question_text": "y",
                 "requirement_ids": ["R99"]},
                "not an object",
            ]

        scope = incomplete_scope()
        scope["decisions"] = [{"category": "data_ownership_and_retention",
                               "text": "Lists belong to the household owner."}]
        book = ledger(scope, analyzer=analyzer)
        self.assertEqual(len(seen), 1)
        offline = by_category(book, "offline_and_sync")
        self.assertEqual(len(offline), 1)  # grouped with the built-in question
        self.assertIn("two devices", offline[0]["question_text"])
        self.assertEqual(by_category(book, "data_ownership_and_retention"), [])  # decided
        invariant = by_category(book, "business_rules_and_invariants")
        self.assertEqual(len(invariant), 1)
        self.assertEqual(invariant[0]["source_of_ambiguity"], "semantic_gap")
        self.assertFalse(invariant[0]["blocking"])
        self.assertEqual([r["index"] for r in book["rejectedFindings"]], [3, 4, 5])

    def test_an_analyzer_adds_nothing_to_a_complete_scope_once_decided(self):
        def analyzer(normalized):
            return [{"category": "accessibility_and_ui", "question_text": "Contrast level?",
                     "requirement_ids": ["S1"]}]
        questions, _ = cl.detect_questions(complete_scope(), analyzer=analyzer)
        self.assertEqual(questions, [])

    def test_an_analyzer_failure_is_reported(self):
        def analyzer(normalized):
            raise RuntimeError("down")
        with self.assertRaises(cl.ClarificationError) as raised:
            ledger(analyzer=analyzer)
        self.assertIn("analyzer failed", str(raised.exception))


class RespondentCase(unittest.TestCase):
    def setUp(self):
        self.book = ledger()
        self.offline = by_category(self.book, "offline_and_sync")[0]
        self.payments = by_category(self.book, "payments_and_financial")[0]

    def refused(self, submission):
        with self.assertRaises(cl.ClarificationError) as raised:
            cl.apply_answers(self.book, [submission], now=LATER)
        return str(raised.exception)

    def test_owner_and_delegated_answers_are_attributed_truthfully(self):
        book, _ = cl.apply_answers(self.book, [answer_for(self.book, self.payments)], now=LATER)
        answered = cl.question(book, self.payments["question_id"])
        self.assertEqual((answered["answered_by"], answered["respondent_role"]),
                         (OWNER, "owner"))
        book, _ = cl.apply_answers(book, [answer_for(book, self.offline, DELEGATE,
                                                     "delegated_architect",
                                                     "queue-last-write-wins")], now=LATER)
        answered = cl.question(book, self.offline["question_id"])
        self.assertEqual((answered["answered_by"], answered["respondent_role"]),
                         (DELEGATE, "delegated_architect"))
        self.assertEqual(answered["answer_timestamp"], LATER)
        self.assertEqual(contracts.shape_problems("clarification", answered), [])
        summary = cl.summary(book)
        self.assertEqual(summary["answeredBy"][self.offline["question_id"]],
                         {"by": DELEGATE, "role": "delegated_architect"})

    def test_a_delegate_cannot_impersonate_the_owner_or_the_reverse(self):
        text = self.refused(answer_for(self.book, self.offline, DELEGATE, "owner"))
        self.assertIn("cannot answer as owner", text)
        text = self.refused(answer_for(self.book, self.offline, OWNER, "delegated_architect"))
        self.assertIn("cannot answer as delegated_architect", text)
        text = self.refused(answer_for(self.book, self.offline, OWNER, "admin"))
        self.assertIn("respondent role", text)

    def test_a_delegate_decides_only_what_was_delegated(self):
        text = self.refused(answer_for(self.book, self.payments, DELEGATE,
                                       "delegated_architect"))
        self.assertIn("not delegated to decide payments_and_financial", text)

    def test_unauthorized_and_automated_respondents_are_refused(self):
        self.assertIn("not an authorized", self.refused(
            answer_for(self.book, self.payments, "owner:someone-else")))
        for identity in ("toolkit", "worker:implementer", "orchestrator:main", "agent:x",
                         "system:x", "auto:x", "runtime:stub", "toolkit:clarify",
                         "owner:toolkit", "delegate:auto-answer"):
            with self.subTest(identity):
                text = self.refused(answer_for(self.book, self.payments, identity))
                self.assertTrue("automated actor" in text or "<kind>:<id>" in text, text)

    def test_external_identities_that_contain_a_reserved_word_are_accepted(self):
        # Issue 71: a reserved word later in a longer name describes an outside
        # person or team, not the toolkit.
        for identity in ("architect:android-toolkit", "reviewer:mobile-toolkit",
                         "delegate:agentic-toolkit", "delegate:android-architect",
                         "architect:platform.toolkit", "owner:mobile-toolkit",
                         "consultant:agentic-toolkit", "architect:android-tool",
                         # A newer reserved word only starting a longer name.
                         "owner:self-employed", "architect:vibe-studio",
                         "architect:tool-team", "advisor:agentic-toolkit"):
            with self.subTest(identity):
                self.assertEqual(cl.respondent_problems(identity), [])
        respondents = [{"id": OWNER, "role": "owner"},
                       {"id": "architect:android-toolkit", "role": "delegated_architect"},
                       {"id": "reviewer:mobile-toolkit", "role": "delegated_architect"}]
        book = cl.open_ledger("ORC-0123456789ab", incomplete_scope(), respondents, now=NOW)
        payments = by_category(book, "payments_and_financial")[0]
        offline = by_category(book, "offline_and_sync")[0]
        book, _ = cl.apply_answers(book, [answer_for(book, payments, "architect:android-toolkit",
                                                     "delegated_architect")], now=LATER)
        book, _ = cl.apply_answers(book, [answer_for(book, offline, "reviewer:mobile-toolkit",
                                                     "delegated_architect",
                                                     "queue-last-write-wins")], now=LATER)
        answered = {q["question_id"]: (q["answered_by"], q["respondent_role"])
                    for q in book["questions"] if q["status"] == cl.ANSWERED}
        self.assertEqual(answered[payments["question_id"]],
                         ("architect:android-toolkit", "delegated_architect"))
        self.assertEqual(answered[offline["question_id"]],
                         ("reviewer:mobile-toolkit", "delegated_architect"))

    def test_the_toolkit_and_its_automated_actors_are_still_refused(self):
        for identity in ("aat:main", "agent:toolkit", "system:aat",
                         "tool:android-agent-toolkit", "bot:helper", "self:main",
                         "auto:answer", "owner:toolkit", "owner:aat", "delegate:toolkit",
                         "delegate:agent", "delegate:auto-answer", "delegate:toolkit-lead",
                         "delegate:aat.runner", "delegate:android-agent-toolkit",
                         "delegate:android-agent-toolkit-review",
                         "delegate:agent-toolkit-for-android", "vibe:main",
                         "vibe:clarification", "worker:implementer",
                         # An actor word refuses in any position of the name.
                         "architect:review-agent", "owner:my-orchestrator",
                         "owner:release-bot", "delegate:review-automation",
                         "delegate:nightly-ci", "delegate:android-scheduler",
                         "architect:mobile-agent-team", "delegate:my-aat",
                         "delegate:team.vibe", "owner:main-system", "owner:my-self",
                         "delegate:auto", "owner:toolkit-team", "owner:tool",
                         "tool:team", "vibe:studio",
                         # A full toolkit name without separators.
                         "architect:AndroidAgentToolkit", "architect:agenttoolkit",
                         "architect:Agent_Toolkit_For_Android",
                         "owner:my-androidagenttoolkit"):
            with self.subTest(identity):
                found = cl.respondent_problems(identity)
                self.assertEqual(len(found), 1)
                self.assertIn("automated actor", found[0])
        # The role rules are unchanged: an outside name cannot hold the owner role.
        with self.assertRaises(cl.ClarificationError) as raised:
            cl.normalize_respondents([{"id": OWNER, "role": "owner"},
                                      {"id": "architect:android-toolkit", "role": "owner"}])
        self.assertIn("cannot hold the role owner", str(raised.exception))

    def test_the_allowlist_cannot_authorize_the_toolkit_or_misstate_a_role(self):
        for respondents in ([{"id": "worker:x", "role": "owner"}],
                            [{"id": OWNER, "role": "owner"},
                             {"id": "orchestrator:main", "role": "delegated_architect"}],
                            [{"id": "delegate:x", "role": "owner"}],
                            [{"id": OWNER, "role": "delegated_architect"}],
                            [{"id": "delegate:x", "role": "delegated_architect"}],
                            []):
            with self.subTest(respondents), self.assertRaises(cl.ClarificationError):
                cl.open_ledger("ORC-0123456789ab", incomplete_scope(), respondents, now=NOW)

    def test_answers_are_validated(self):
        self.assertIn("empty", self.refused(answer_for(self.book, self.payments, text="  ")))
        bad = dict(answer_for(self.book, self.offline), answer={"option_id": "nope"})
        self.assertIn("not one of the question's options", self.refused(bad))
        bad = dict(answer_for(self.book, self.offline), answer=["x"])
        self.assertIn("must be text", self.refused(bad))
        bad = answer_for(self.book, self.payments)
        del bad["answered_by"]
        self.assertIn("needs answered_by", self.refused(bad))
        self.assertIn("not in the ledger", self.refused(
            dict(answer_for(self.book, self.payments), question_id="CQ-none")))

    def test_a_closed_question_accepts_only_its_options(self):
        book = copy.deepcopy(self.book)
        cl.question(book, self.offline["question_id"])["allow_custom_answer"] = False
        with self.assertRaises(cl.ClarificationError) as raised:
            cl.apply_answers(book, [answer_for(book, self.offline, text="something else")],
                             now=LATER)
        self.assertIn("must be one of the options", str(raised.exception))
        done, _ = cl.apply_answers(book, [dict(answer_for(book, self.offline),
                                               answer={"option_id": "read-only-offline",
                                                       "text": None})], now=LATER)
        self.assertEqual(cl.question(done, self.offline["question_id"])["status"], "answered")

    def test_an_option_answer_without_text_stores_the_option_label(self):
        label = {o["option_id"]: o["label"] for o in self.offline["options"]}
        for chosen in ("queue-server-wins", label["queue-server-wins"], " queue-server-wins "):
            with self.subTest(chosen=chosen):
                book, _ = cl.apply_answers(self.book, [dict(
                    answer_for(self.book, self.offline), answer={"option_id": chosen})],
                    now=LATER)
                answered = cl.question(book, self.offline["question_id"])
                self.assertEqual(answered["answer"], {"option_id": "queue-server-wins",
                                                      "text": label["queue-server-wins"]})
                self.assertEqual(contracts.shape_problems("clarification", answered), [])
                self.assertEqual(cl.ledger_problems(book), [])

    def test_an_option_answer_without_a_label_falls_back_to_the_option_id(self):
        book = copy.deepcopy(self.book)
        cl.question(book, self.offline["question_id"])["options"] = ["keep-local"]
        done, _ = cl.apply_answers(book, [dict(answer_for(book, self.offline),
                                               answer={"option_id": "keep-local"})], now=LATER)
        answered = cl.question(done, self.offline["question_id"])
        self.assertEqual(answered["answer"], {"option_id": "keep-local", "text": "keep-local"})
        self.assertEqual(contracts.shape_problems("clarification", answered), [])

    def test_an_option_answer_with_text_keeps_both(self):
        book, _ = cl.apply_answers(self.book, [dict(
            answer_for(self.book, self.offline),
            answer={"option_id": "read-only-offline", "text": "  Read-only until online.  "})],
            now=LATER)
        answered = cl.question(book, self.offline["question_id"])
        self.assertEqual(answered["answer"], {"option_id": "read-only-offline",
                                              "text": "Read-only until online."})
        self.assertEqual(contracts.shape_problems("clarification", answered), [])

    def test_a_text_only_object_answer_is_stored_with_both_keys(self):
        book, _ = cl.apply_answers(self.book, [dict(
            answer_for(self.book, self.payments), answer={"text": "Prices include tax."})],
            now=LATER)
        answered = cl.question(book, self.payments["question_id"])
        self.assertEqual(answered["answer"], {"option_id": None, "text": "Prices include tax."})
        self.assertEqual(contracts.shape_problems("clarification", answered), [])

    def test_an_unknown_option_is_refused_and_nothing_changes(self):
        before = copy.deepcopy(self.book)
        text = self.refused(dict(answer_for(self.book, self.offline),
                                 answer={"option_id": "wcag-aa"}))
        self.assertIn("option wcag-aa is not one of the question's options", text)
        self.assertIn("queue-last-write-wins", text)
        self.assertEqual(self.book, before)
        self.assertEqual(self.payments["options"], [])
        text = self.refused(dict(answer_for(self.book, self.payments),
                                 answer={"option_id": "anything", "text": "Some rule."}))
        self.assertIn("has no options", text)
        self.assertEqual(self.book, before)

    def test_a_stale_revision_or_digest_is_refused(self):
        book, _ = cl.apply_answers(self.book, [answer_for(self.book, self.payments)], now=LATER)
        text = None
        with self.assertRaises(cl.ClarificationError) as raised:
            cl.apply_answers(book, [answer_for(self.book, self.offline)], now=LATER)
        text = str(raised.exception)
        self.assertIn("stale", text)
        self.assertIn("digest does not match", text)
        wrong = dict(answer_for(book, self.offline), requirement_digest="0" * 64)
        with self.assertRaises(cl.ClarificationError):
            cl.apply_answers(book, [wrong], now=LATER)

    def test_a_batch_is_all_or_nothing(self):
        before = copy.deepcopy(self.book)
        with self.assertRaises(cl.ClarificationError):
            cl.apply_answers(self.book, [answer_for(self.book, self.payments),
                                         answer_for(self.book, self.offline, "worker:x")],
                             now=LATER)
        self.assertEqual(self.book, before)
        with self.assertRaises(cl.ClarificationError) as raised:
            cl.apply_answers(self.book, [answer_for(self.book, self.payments)] * 2, now=LATER)
        self.assertIn("twice", str(raised.exception))

    def test_a_recommendation_is_never_an_answer(self):
        scope = {"requirements": [{"id": "R1", "text": "A settings screen lists options.",
                                   "acceptance_criteria": ["If loading fails, an error is "
                                                           "shown."]}],
                 "out_of_scope": ["Ads"]}
        book = ledger(scope)
        item = by_category(book, "accessibility_and_ui")[0]
        self.assertEqual(item["recommended_option"], "wcag-aa")
        self.assertEqual(item["status"], "open")
        self.assertIsNone(item["answer"])
        self.assertIn("never an approved business answer",
                      contracts.json_schema("clarification")["properties"]
                      ["recommended_option"]["description"])


class RevisionCase(unittest.TestCase):
    def setUp(self):
        self.book = ledger()
        self.offline = by_category(self.book, "offline_and_sync")[0]
        self.payments = by_category(self.book, "payments_and_financial")[0]

    def test_an_answer_moves_the_revision_and_keeps_the_history(self):
        book, invalidation = cl.apply_answers(self.book, [answer_for(self.book, self.offline)],
                                              now=LATER)
        self.assertEqual(book["requirementRevision"], 2)
        self.assertNotEqual(book["requirementDigest"], self.book["requirementDigest"])
        self.assertEqual(cl.history_problems(self.book, book), [])
        self.assertEqual(book["history"][-1]["event"], "answered")
        self.assertEqual(invalidation["tasks"], ["T2"])
        self.assertEqual((invalidation["fromRevision"], invalidation["toRevision"]), (1, 2))
        for item in book["questions"]:
            self.assertEqual(cl.question_binding_problems(item, book), [])
        self.assertEqual(self.book["requirementRevision"], 1)  # the input is unchanged

    def test_a_revised_answer_supersedes_the_earlier_one_in_the_history(self):
        book, _ = cl.apply_answers(self.book, [answer_for(self.book, self.offline,
                                                          text="Server wins.")], now=LATER)
        again, invalidation = cl.apply_answers(book, [answer_for(book, self.offline,
                                                                 text="Client wins.")],
                                               now=LATER)
        item = cl.question(again, self.offline["question_id"])
        self.assertEqual((item["answer"], item["answer_revision"]), ("Client wins.", 2))
        superseded = [h for h in again["history"] if h["event"] == "answer_superseded"]
        self.assertEqual(superseded[0]["snapshot"]["answer"], "Server wins.")
        self.assertEqual(cl.history_problems(book, again), [])
        self.assertEqual(invalidation["tasks"], ["T2"])
        self.assertEqual(again["requirementRevision"], 3)

    def test_a_rewritten_history_is_detected(self):
        book, _ = cl.apply_answers(self.book, [answer_for(self.book, self.offline)], now=LATER)
        tampered = copy.deepcopy(book)
        tampered["history"][0]["event"] = "something else"
        self.assertTrue(cl.history_problems(book, tampered))

    def test_packets_and_evidence_of_an_older_revision_are_stale(self):
        current = cl.binding(self.book)
        packet = packets.build({"id": "T2", "allowedPaths": ["app/"]}, "P", [],
                               requirement=current)
        self.assertEqual(cl.packet_problems(packet, self.book), [])
        self.assertTrue(cl.packet_problems(packets.build({"id": "T2", "allowedPaths": []},
                                                         "P", []), self.book))
        record = cl.bind_evidence(evidence(), self.book)
        self.assertEqual(evidencecheck.acceptance_problems(record, GOOD_SHA, current), [])
        book, _ = cl.apply_answers(self.book, [answer_for(self.book, self.offline)], now=LATER)
        self.assertIn("requirement revision 1 is stale, current is 2",
                      cl.packet_problems(packet, book)[0])
        self.assertTrue(cl.dispatch_problems(book, "T1", packet))
        problems = evidencecheck.acceptance_problems(record, GOOD_SHA, cl.binding(book))
        self.assertTrue(any("stale" in p for p in problems), problems)
        self.assertTrue(cl.verification_problems(book, [record]))
        forged = dict(record, requirementRevision=2,
                      requirementDigest=book["requirementDigest"])
        self.assertIn("evidence digest does not match its content",
                      cl.evidence_problems(forged, book))
        mismatched = cl.bind(packet, book)
        mismatched["requirementDigest"] = "0" * 64
        self.assertIn("requirement digest does not match the current requirements",
                      cl.packet_problems(mismatched, book))

    def test_a_mandatory_criterion_without_evidence_is_reported(self):
        record = cl.bind_evidence(evidence("AC1"), self.book)
        self.assertEqual(cl.verification_problems(self.book, [record], criteria=["AC1"]), [])
        self.assertEqual(cl.verification_problems(self.book, [record], criteria=["AC1", "AC3"]),
                         ["AC3: mandatory verification evidence is missing"])
        self.assertEqual(cl.missing_evidence([record], {"AC1"}), [])
        self.assertEqual(cl.verification_problems(self.book, []), [])

    def test_unaffected_work_is_carried_forward_and_affected_work_is_not(self):
        record = cl.bind_evidence(evidence("AC1"), self.book)
        packet = cl.bind({"task": "T1"}, self.book)
        book, invalidation = cl.apply_answers(self.book, [answer_for(self.book, self.offline)],
                                              now=LATER)
        carried = cl.carry_forward(record, invalidation, task_id="T1", criterion_id="AC1")
        self.assertEqual(cl.evidence_problems(carried, book), [])
        self.assertEqual(cl.packet_problems(cl.carry_forward(packet, invalidation, "T1"),
                                            book), [])
        self.assertIsNone(cl.carry_forward(packet, invalidation, task_id="T2"))
        mvp = by_category(book, "mvp_boundaries_and_out_of_scope")[0]
        _, wide = cl.apply_answers(book, [answer_for(book, mvp, text="No web client.")],
                                   now=LATER)
        self.assertEqual(wide["tasks"], ["*"])
        self.assertIsNone(cl.carry_forward(packet, wide, task_id="T1"))

    def test_a_changed_requirement_invalidates_its_answers_and_work(self):
        book, _ = cl.apply_answers(self.book, [answer_for(self.book, self.offline),
                                               answer_for(self.book, self.payments)], now=LATER)
        same, nothing = cl.revise_requirements(book, incomplete_scope(), now=LATER)
        self.assertIsNone(nothing)
        self.assertEqual(same, book)
        scope = incomplete_scope()
        scope["requirements"][1]["text"] = "The list works offline and syncs to the server."
        revised, invalidation = cl.revise_requirements(book, scope, now=LATER)
        offline = cl.question(revised, self.offline["question_id"])
        self.assertEqual(offline["status"], "invalidated")
        self.assertEqual(offline["answer"], "The decided rule.")  # kept, never deleted
        self.assertEqual(cl.question(revised, self.payments["question_id"])["status"],
                         "answered")
        self.assertEqual(cl.question(revised, by_category(book, "mvp_boundaries_and_out_of_scope")
                                     [0]["question_id"])["status"], "superseded")
        self.assertEqual(invalidation["changedRequirements"], ["R2"])
        self.assertEqual(invalidation["tasks"], ["T2"])  # the open MVP question adds nothing
        self.assertIn(self.offline["question_id"], invalidation["questions"])
        self.assertEqual(cl.history_problems(book, revised), [])
        events = [h["event"] for h in revised["history"][len(book["history"]):]]
        self.assertIn("question_invalidated", events)
        self.assertIn("requirements_revised", events)
        asked_again = by_category(revised, "offline_and_sync")
        self.assertEqual(len(asked_again), 1)
        self.assertNotEqual(asked_again[0]["question_id"], self.offline["question_id"])
        self.assertTrue(cl.waiting_for_input(revised))


class GateCase(unittest.TestCase):
    def test_open_blocking_questions_block_dispatch_unless_policy_allows(self):
        book = ledger(offline_gap_scope())
        self.assertEqual([q["affected_tasks"] for q in cl.open_questions(book)], [["T2"]])
        self.assertTrue(cl.waiting_for_input(book))
        self.assertTrue(cl.scope_blocked(book))
        self.assertTrue(cl.task_blockers(book, "T1"))  # partial progress not allowed
        with self.assertRaises(cl.ClarificationBlocked):
            cl.assert_dispatchable(book, "T1")
        partial = ledger(offline_gap_scope(), policy={"allowPartialProgress": True})
        self.assertFalse(cl.scope_blocked(partial))
        self.assertEqual(cl.task_blockers(partial, "T1"), [])
        self.assertEqual(len(cl.task_blockers(partial, "T2")), 1)
        cl.assert_dispatchable(partial, "T1")

    def test_a_scope_wide_question_blocks_every_task_even_with_partial_progress(self):
        scope = offline_gap_scope()
        del scope["out_of_scope"]
        book = ledger(scope, policy={"allowPartialProgress": True})
        self.assertTrue(cl.scope_blocked(book))
        self.assertTrue(cl.task_blockers(book, "T1"))

    def test_non_blocking_questions_do_not_block(self):
        scope = complete_scope()
        del scope["decisions"][1]
        scope["epics"][0]["stories"][0]["text"] += " A screen lists the items."
        book = ledger(scope)
        self.assertEqual([q["category"] for q in cl.open_questions(book)],
                         ["accessibility_and_ui"])
        self.assertFalse(cl.waiting_for_input(book))
        self.assertEqual(cl.dispatch_problems(book, "T1"), [])

    def test_a_policy_with_unknown_keys_is_refused(self):
        for policy in ({"allowPartialProgress": "yes"}, {"skip": True}):
            with self.subTest(policy), self.assertRaises(cl.ClarificationError):
                ledger(policy=policy)


class EngineeringDecisionCase(unittest.TestCase):
    DECISION = {"decision_id": "ED-1", "topic": "Local database",
                "default_choice": "Room with exported schemas",
                "rationale": "Project convention for structured local data.",
                "alters_product_behavior": False, "category": "accessibility_and_ui"}

    def test_defaults_are_recorded_apart_and_never_become_requirements(self):
        book = ledger()
        after = cl.record_engineering_decision(book, self.DECISION, now=LATER)
        self.assertEqual(after["engineeringDecisions"][0]["decision_id"], "ED-1")
        self.assertIs(after["engineeringDecisions"][0]["alters_product_behavior"], False)
        self.assertEqual(after["requirementDigest"], book["requirementDigest"])
        self.assertEqual(after["requirementRevision"], book["requirementRevision"])
        self.assertEqual(by_category(after, "offline_and_sync"),
                         by_category(book, "offline_and_sync"))  # still open
        self.assertEqual(cl.history_problems(book, after), [])
        revised, _ = cl.revise_requirements(after, offline_gap_scope(), now=LATER)
        self.assertEqual(revised["engineeringDecisions"], after["engineeringDecisions"])

    def test_product_altering_or_malformed_defaults_are_refused(self):
        book = ledger()
        for change in ({"alters_product_behavior": True}, {"alters_product_behavior": None},
                       {"decision_id": "bad id"}, {"rationale": ""}, {"category": "x"},
                       {"extra": 1}):
            with self.subTest(change), self.assertRaises(cl.ClarificationError):
                cl.record_engineering_decision(book, dict(self.DECISION, **change), now=LATER)
        once = cl.record_engineering_decision(book, self.DECISION, now=LATER)
        with self.assertRaises(cl.ClarificationError):
            cl.record_engineering_decision(once, self.DECISION, now=LATER)

    def refused(self, book, category):
        with self.assertRaises(cl.ClarificationError) as raised:
            cl.record_engineering_decision(book, dict(self.DECISION, category=category),
                                           now=LATER)
        self.assertIn("which the owner decides", str(raised.exception))

    def test_a_default_cannot_cover_a_category_with_a_question(self):
        book = ledger()
        payments = by_category(book, "payments_and_financial")[0]
        self.refused(book, "payments_and_financial")  # open question
        answered, _ = cl.apply_answers(book, [answer_for(book, payments)], now=LATER)
        self.refused(answered, "payments_and_financial")  # answered question
        for category in sorted({q["category"] for q in cl.open_questions(book)}):
            with self.subTest(category):
                self.refused(book, category)

    def test_a_default_cannot_cover_a_category_the_scope_decides(self):
        book = ledger(complete_scope())
        self.assertEqual(book["questions"], [])
        for category in ("accessibility_and_ui", "data_ownership_and_retention"):
            with self.subTest(category):
                self.refused(book, category)
        after = cl.record_engineering_decision(
            book, dict(self.DECISION, category="payments_and_financial"), now=LATER)
        self.assertEqual(len(after["engineeringDecisions"]), 1)
        technical = dict(self.DECISION, decision_id="ED-2")
        del technical["category"]
        self.assertEqual(len(cl.record_engineering_decision(
            after, technical, now=LATER)["engineeringDecisions"]), 2)


class IntegrityCase(unittest.TestCase):
    """A ledger edited by hand is refused, as it is when a checkpoint is loaded."""

    def setUp(self):
        book = ledger()
        payments = by_category(book, "payments_and_financial")[0]
        offline = by_category(book, "offline_and_sync")[0]
        self.book, _ = cl.apply_answers(book, [
            answer_for(book, payments),
            answer_for(book, offline, DELEGATE, "delegated_architect")], now=LATER)
        self.payments = payments["question_id"]
        self.offline = offline["question_id"]
        self.assertEqual(cl.ledger_problems(self.book), [])

    def tampered(self, change):
        book = copy.deepcopy(self.book)
        change(book)
        return cl.ledger_problems(book)

    def answered(self, book, ident):
        return cl.question(book, ident)

    def test_a_forged_respondent_is_refused(self):
        def worker(book):
            self.answered(book, self.payments).update(answered_by="worker:impl",
                                                      respondent_role="owner")
        self.assertTrue(any("worker" in p for p in self.tampered(worker)))

        def stranger(book):
            self.answered(book, self.payments)["answered_by"] = "owner:someone-else"
        self.assertTrue(any("not an authorized" in p for p in self.tampered(stranger)))

        def promoted(book):
            self.answered(book, self.offline)["respondent_role"] = "owner"
        self.assertTrue(any("allowlist gives" in p for p in self.tampered(promoted)))

        def widened(book):
            book["respondents"]["worker:impl"] = {"role": "owner", "categories": None}
            self.answered(book, self.payments).update(answered_by="worker:impl")
        self.assertTrue(any("worker" in p for p in self.tampered(widened)))

    def test_a_digest_that_does_not_match_is_refused(self):
        def digest(book):
            book["requirementDigest"] = "0" * 64
        def answer(book):
            self.answered(book, self.payments)["answer"] = "Another rule."
        def scope(book):
            book["scopeDigest"] = "0" * 64
        for change in (digest, answer, scope):
            with self.subTest(change.__name__):
                self.assertIn("the requirement digest does not match the scope and the "
                              "answers", self.tampered(change))

    def test_a_renumbered_history_is_refused(self):
        def gap(book):
            book["history"][1]["seq"] = 7
        def repeat(book):
            book["history"][2]["seq"] = 2
        def swapped(book):
            book["history"][1], book["history"][2] = book["history"][2], book["history"][1]
        def dropped(book):
            del book["history"][0]
        for change in (gap, repeat, swapped, dropped):
            with self.subTest(change.__name__):
                self.assertIn("the clarification history is not numbered 1, 2, 3 in order",
                              self.tampered(change))


class RecordCase(unittest.TestCase):
    def test_an_answered_record_needs_its_attribution(self):
        book = ledger()
        item = dict(cl.open_questions(book)[0], status="answered")
        problems = contracts.shape_problems("clarification", item)
        for field in ("answer", "answered_by", "respondent_role", "answer_timestamp",
                      "answer_revision"):
            self.assertTrue(any(field in p for p in problems), field)
        self.assertTrue(contracts.shape_problems(
            "clarification", dict(cl.open_questions(book)[0], respondent_role="admin")))
        self.assertTrue(contracts.shape_problems(
            "clarification", dict(cl.open_questions(book)[0], category="other")))

    def test_the_ledger_is_plain_json(self):
        book = ledger()
        self.assertEqual(json.loads(json.dumps(book)), book)
        self.assertEqual(cl.ledger_problems(book), [])


class OrchestratedCase(Base):
    SCRIPT = {"T1:implementer": edit("app/src/main/A.kt", "a2\n"),
              "T2:implementer": edit("app/src/main/B.kt", "b2\n")}

    def tasks(self):
        return task("T1", ["app/src/main/A.kt"]), task("T2", ["app/src/main/B.kt"])

    def start(self, scope, stub=None, policy=None, **kwargs):
        stub = stub or rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub)
        config = {"scope": scope, "respondents": RESPONDENTS}
        if policy is not None:
            config["policy"] = policy
        state = engine.start(self.repo, self.plan(*self.tasks()), "quick",
                             {"concurrency": 1}, clarification=config, **kwargs)
        return state, stub, engine

    def answers(self, state, role=("owner", OWNER)):
        book = state["clarification"]
        return [answer_for(book, q, role[1], role[0]) for q in cl.open_questions(book, True)]

    def test_a_complete_scope_runs_without_questions(self):
        state, _, _ = self.start(complete_scope())
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        self.assertEqual(state["clarification"]["questions"], [])
        binding = cl.binding(state["clarification"])
        self.assertEqual(state["final"]["requirement"], binding)
        for record in state["final"]["bundle"]["evidence"]:
            self.assertEqual(cl.evidence_problems(record, state["clarification"]), [])

    def test_blocking_questions_wait_durably_and_survive_a_restart(self):
        state, stub, _ = self.start(incomplete_scope())
        self.assertEqual(state["state"], orch.WAITING_FOR_INPUT)
        self.assertIn("waiting for input", state["stopReason"])
        self.assertEqual(stub.calls, [])  # not even the architect ran
        run_id = state["runId"]
        # A new process: a fresh store and orchestrator over the same directory.
        store = checkpoint.RunStore(self.tmp / "store")
        saved = store.load(run_id)
        self.assertEqual(saved["state"], orch.WAITING_FOR_INPUT)
        self.assertEqual(checkpoint.waiting_for_input(saved),
                         sorted(q["question_id"] for q in
                                cl.open_questions(saved["clarification"], True)))
        record = store.record(run_id)
        self.assertTrue(record["clarification"]["waitingForInput"])
        self.assertNotIn("question_text", json.dumps(record))
        again = rt.StubRuntime(self.SCRIPT)
        resumed = orch.Orchestrator(store, again).resume(self.repo, run_id)
        self.assertEqual(resumed["state"], orch.WAITING_FOR_INPUT)
        self.assertEqual(again.calls, [])  # nothing bypasses the gate
        self.assert_project_untouched()

    def test_answers_resume_the_run_to_completion(self):
        state, _, engine = self.start(offline_gap_scope())
        self.assertEqual(state["state"], orch.WAITING_FOR_INPUT)
        with self.assertRaises(orch.OrchestratorError):
            engine.answer(self.repo, state["runId"], self.answers(state, ("owner", "worker:x")))
        answered = engine.answer(self.repo, state["runId"],
                                 self.answers(state, ("delegated_architect", DELEGATE)))
        self.assertEqual(answered["state"], orch.WAITING_FOR_INPUT)
        self.assertIn("answered", answered["stopReason"])
        stub = rt.StubRuntime(self.SCRIPT)
        done = self.orchestrator(stub).resume(self.repo, state["runId"])
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        self.assertEqual(len(self.implementer_calls(stub, "T2")), 1)
        record = self.store.record(state["runId"])
        self.assertEqual(list(record["clarification"]["answeredBy"].values()),
                         [{"by": DELEGATE, "role": "delegated_architect"}])
        self.assertEqual(done["final"]["requirement"]["requirementRevision"], 2)
        events = [e["kind"] for e in self.store.events(state["runId"])]
        self.assertIn("answer-refused", events)
        self.assertIn("answered", events)

    def test_partial_answers_keep_dependent_tasks_blocked(self):
        state, stub, engine = self.start(offline_gap_scope(),
                                         policy={"allowPartialProgress": True})
        self.assertEqual(state["state"], orch.WAITING_FOR_INPUT)
        self.assertEqual(state["tasks"]["T1"]["status"], "accepted")
        self.assertEqual(state["tasks"]["T2"]["status"], "queued")
        self.assertIn("waiting for clarification", state["tasks"]["T2"]["reason"])
        self.assertEqual(self.implementer_calls(stub, "T2"), [])
        answered = engine.answer(self.repo, state["runId"], self.answers(state))
        self.assertEqual(answered["tasks"]["T1"]["status"], "accepted")  # carried forward
        self.assertEqual(answered["tasks"]["T1"]["requirement"],
                         cl.binding(answered["clarification"]))
        done = self.orchestrator(stub).resume(self.repo, state["runId"])
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 1)

    def test_without_the_policy_no_task_proceeds(self):
        state, stub, _ = self.start(offline_gap_scope())
        self.assertEqual(stub.calls, [])
        self.assertEqual({t["status"] for t in state["tasks"].values()}, {"queued"})

    def test_a_worker_cannot_bypass_the_gate(self):
        state, _, engine = self.start(incomplete_scope())
        plan_task = state["plan"]["tasks"][0]
        with self.assertRaises(orch.OrchestratorError) as raised:
            engine._dispatch(state, None, None, plan_task, rt.WORKFLOWS["feature"])
        self.assertIn("waits for the answer", str(raised.exception))

    def test_a_blocked_dispatch_starts_nothing(self):
        state, _, engine = self.start(incomplete_scope())
        plan_task = state["plan"]["tasks"][0]
        before = copy.deepcopy(state["tasks"][plan_task["id"]])
        ctx = mock.Mock()
        with mock.patch.object(engine, "_add_worktree") as worktree, \
                self.assertRaises(orch.OrchestratorError):
            engine._dispatch(state, ctx, None, plan_task, rt.WORKFLOWS["feature"])
        ctx.sched.start.assert_not_called()
        worktree.assert_not_called()
        self.assertEqual(state["tasks"][plan_task["id"]], before)

    def test_a_changed_requirement_invalidates_accepted_work(self):
        state, _, engine = self.start(complete_scope(), require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL)
        digest = state["final"]["patchSha256"]
        engine.record_engineering_decision(self.repo, state["runId"], {
            "decision_id": "ED-1", "topic": "Item ordering", "default_choice": "Newest first",
            "rationale": "Matches AC1.", "alters_product_behavior": False})
        scope = complete_scope()
        scope["epics"][0]["stories"][0]["acceptance_criteria"][0]["text"] = (
            "When a member adds an item, every member sees it at the bottom of the list.")
        revised = engine.revise_requirements(self.repo, state["runId"], scope)
        self.assertEqual(revised["state"], orch.REPLAN_REQUIRED)
        self.assertIn("T1", revised["stopReason"])
        self.assertTrue(revised["tasks"]["T1"]["requirementStale"])
        self.assertIsNone(revised["tasks"]["T1"]["approval"])
        self.assertIsNotNone(revised["tasks"]["T1"]["invalidatedApproval"])
        self.assertTrue(revised["final"]["requirementStale"])
        with self.assertRaises(orch.OrchestratorError):
            engine.approve(self.repo, state["runId"], digest)
        history = revised["clarification"]["history"]
        self.assertEqual(history[-1]["event"], "requirements_revised")

    def test_an_unrelated_answer_keeps_the_final_result_approvable(self):
        scope = complete_scope()
        del scope["decisions"][1]
        scope["epics"][0]["stories"][0]["text"] += " A screen lists the items."
        state, _, engine = self.start(scope, require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL, state["stopReason"])
        question = cl.open_questions(state["clarification"])[0]
        self.assertEqual(question["affected_tasks"], ["T1"])
        # An answer touching T1 invalidates; T2 alone would have been carried.
        answered = engine.answer(self.repo, state["runId"],
                                 [answer_for(state["clarification"], question)])
        self.assertEqual(answered["state"], orch.REPLAN_REQUIRED)

    def test_runs_without_a_scope_are_unchanged(self):
        stub = rt.StubRuntime(self.SCRIPT)
        state = self.orchestrator(stub).start(self.repo, self.plan(*self.tasks()), "quick")
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertNotIn("clarification", state)
        self.assertNotIn("requirement", state["final"])
        with self.assertRaises(orch.OrchestratorError):
            self.orchestrator(stub).answer(self.repo, state["runId"], [])

    def test_a_malformed_scope_is_refused_before_the_run_exists(self):
        with self.assertRaises(orch.OrchestratorError):
            self.start({"requirements": []})
        self.assertEqual(self.store.list_runs(), [])


if __name__ == "__main__":
    unittest.main()
