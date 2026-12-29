"""Tests of Vibe Mode: intake, normalization, clarification, planning, execution and export.

Greenfield runs use an empty temporary project. Brownfield and execution runs
use a temporary git repository shaped like an Android project whose `gradlew`
is the stub of `test_orchestrator`, so the orchestrator, the worker and the
independent verifier run for real with the stub runtime and without Gradle, a
JDK, a device or a model. No network.
"""

import argparse
import contextlib
import copy
import hashlib
import io
import json
import os
import re
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import checkpoint  # noqa: E402
import clarification  # noqa: E402
import contracts  # noqa: E402
import exporter  # noqa: E402
import inspect_project  # noqa: E402
import orchestrator as orch  # noqa: E402
import recorder  # noqa: E402
import runtime as rt  # noqa: E402
import test_orchestrator as fixtures  # noqa: E402
import vibe  # noqa: E402

# The toolkit's own capability binder, as aat vibe builds it.
BINDER = fixtures.BINDER

NOW = "2026-01-02T03:04:05Z"
OWNER = vibe.DEFAULT_OWNER
DELEGATE = "architect:lead-architect"
AMBIGUOUS_PROMPT = """Build a habit tracker app where people track daily habits.
- Create a habit with a name and a daily target
  - The name must be between 1 and 40 characters
- Show a list of today's habits and mark one done
- Remind me every evening at 8pm (later)
Out of scope: social sharing, cloud sync."""
OFFLINE_PROMPT = ("Build a notes app where people keep notes. Users can create a note on the "
                  "notes screen. Notes work offline. Out of scope: sharing.")
CLEAN_BRIEF = {
    "title": "Notes",
    "requirements": [{"text": "A person creates a note with a title of at most 80 characters",
                      "acceptance_criteria": [
                          "When the title is empty the note is rejected with an error"]}],
    "epics": [
        {"id": "EPIC-010", "title": "Note editing",
         "requirements": [{"text": "A person edits the text of a note",
                           "acceptance_criteria": [
                               "When the text is cleared the note keeps its title"]}]},
        {"id": "EPIC-020", "title": "Note search", "depends_on": ["EPIC-010"],
         "stories": [{"title": "Search notes by title",
                      "acceptance_criteria": [
                          "When nothing matches an empty result is shown"]}]}],
    "out_of_scope": ["Sharing notes"],
    "decisions": [{"category": "validation_and_duplicate_actions",
                   "text": "Duplicate titles are allowed; a double tap creates one note"}],
}
MARKDOWN_BRIEF = """# Recipe box

A place to keep family recipes.

## Requirements

- REQ-007: A person saves a recipe with a name and ingredients
  - When the name is empty the recipe is rejected with an error
- Import a recipe from a web page (later)

## Epic: Cooking mode
Depends on: Recipe library
Paths: app/src/main/cooking

### Story: Step through a recipe
- When the last step is done a finished message is shown

## Epic EPIC-005: Recipe library
Requirements: REQ-007

## Out of scope

- Meal planning

## Decisions

- validation and duplicate actions: Duplicate names are allowed
"""


FOCUS_GARDEN_BRIEF = """# Focus Garden

An existing focus timer app gets a garden and a history.

## Requirements

- Garden screen showing plants earned from completed focus sessions.
  - AC: A completed session adds one plant to the Garden screen.
- History screen showing completed sessions and daily focus totals.
  - AC: The History screen lists each completed session with its date.
- Bottom navigation with exactly three primary destinations: Focus, Garden, History.
  - AC: Tapping each destination opens its screen.
- Shared Room-backed state so Garden and History update when a session completes.
  - AC: When a session completes, Garden and History show it without a restart.
- Verification of the new screens and of unchanged Focus timer behavior.
  - AC: Unit and UI tests for Garden, History and the Focus timer pass.
- The app stays local and offline.
  - AC: With no network, every screen works.

## Out of scope

- Accounts and cloud sync.
"""


def plan_requirements(plan):
    """Requirement ids of a plan's stories, in story order."""
    return [r for s in plan["stories"] for r in s["requirementIds"]]


class FakeRegistry:
    """A registry that ranks one skill and one agent for every query."""

    def __init__(self):
        self.queries = []

    def search(self, query, kind=None, status=None, limit=10):
        self.queries.append((query, kind, status))
        name = "feature-vertical-slice" if kind == "skill" else "android-developer"
        return {"results": [{"id": "SK-1" if kind == "skill" else "AG-1", "canonical_name": name,
                             "installed": True, "invocation": "/x:%s" % name}]}


class FakeRunner:
    """An orchestrator stand-in: records its calls and returns scripted states."""

    def __init__(self, states):
        self.states = list(states)
        self.calls = []

    def _state(self, plan):
        state = self.states.pop(0)
        return dict(state, runId="ORC-0123456789ab", seq=len(self.calls),
                    tasks={t["id"]: {"status": state.get("taskStatus", "accepted")}
                           for t in plan["tasks"]})

    def start(self, root, plan, mode, overrides, clarification=None, run_id=None):
        self.calls.append(("start", plan, mode, clarification))
        self.plan = plan
        return self._state(plan)

    def resume(self, root, run_id, overrides):
        self.calls.append(("resume", run_id))
        return self._state(self.plan)


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.project = self.tmp / "project"
        self.project.mkdir()
        self.run_dir = self.tmp / "runs" / "one"
        self.registry = FakeRegistry()
        self.selector = vibe.CapabilitySelector(reg=self.registry)

    def brief(self, data=None, name="brief.json"):
        path = self.tmp / name
        text = data if isinstance(data, str) else json.dumps(data or CLEAN_BRIEF)
        path.write_text(text, encoding="utf-8")
        return path

    def start(self, **kwargs):
        options = dict(root=self.project, run_dir=self.run_dir, mode="new",
                       selector=self.selector, now=NOW)
        options.update(kwargs)
        if "prompt" not in options and "brief" not in options:
            options["brief"] = self.brief()
        return vibe.start(**options)

    def answer(self, question_id, text, respondent=OWNER, role="owner", **kwargs):
        return vibe.answer(self.run_dir, [{"question_id": question_id, "answer": text}],
                           respondent=respondent, role=role, now=NOW, **kwargs)

    def events(self):
        return recorder.load_recording(self.run_dir / recorder.DIRECTORY)["events"]

    def event_types(self):
        return [e["event_type"] for e in self.events()]


@unittest.skipUnless(os.name == "posix", "the stub gradlew is a shell script")
class ProjectBase(Base):
    """A git repository shaped like an Android project with the stub gradlew."""

    def setUp(self):
        super().setUp()
        files = {"settings.gradle.kts": 'include(":app")\n',
                 "app/build.gradle.kts": "plugins {}\n", "app/src/main/A.kt": "a\n",
                 ".gitignore": "build/\n", "gradlew": fixtures.GRADLEW}
        for name, text in files.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (self.project / "gradlew").chmod(0o755)
        fixtures.git(self.project, "init", "-q")
        fixtures.git(self.project, "add", "-A")
        fixtures.git(self.project, "commit", "-q", "-m", "base")

    def factory(self, script=None):
        def make(store):
            stub = rt.StubRuntime(script if script is not None else self.script())
            return orch.Orchestrator(store, stub, inspector=inspect_project.inspect,
                                     verify_timeout=60, binder=BINDER)
        return make

    def script(self, plan=None):
        plan = plan or vibe.load(self.run_dir)["plan"]
        return {t["id"] + ":implementer": {"edits": [
            {"path": "app/src/main/%s.kt" % t["id"].replace("-", ""), "content": "x\n"}]}
            for t in plan["tasks"]}


# VM-01 and VM-02

class IntakeCase(Base):
    def test_prompt_is_normalized_with_ids_criteria_and_mvp_boundaries(self):
        raw, source, digest = vibe.read_prompt(AMBIGUOUS_PROMPT)
        self.assertEqual(source, "prompt")
        self.assertRegex(digest, r"^[0-9a-f]{64}$")
        normalized = vibe.normalize(raw)
        self.assertEqual(normalized["title"], "Build a habit tracker app")
        ids = [r["id"] for r in normalized["requirements"]]
        self.assertEqual(ids, ["REQ-001", "REQ-002", "REQ-003", "REQ-004"])
        first, create, show, remind = normalized["requirements"]
        self.assertEqual(first["text"], "People track daily habits.")
        self.assertEqual(create["acceptanceCriteria"],
                         [{"id": "REQ-002-AC1", "text": "The name must be between 1 and 40 "
                                                        "characters"}])
        self.assertEqual(remind["mvp"], "out")
        self.assertNotIn("(later)", remind["text"])
        self.assertEqual(normalized["mvp"]["inScope"], ["REQ-001", "REQ-002", "REQ-003"])
        self.assertIn("social sharing, cloud sync.", normalized["outOfScope"])
        self.assertIn("REQ-004", normalized["mvp"]["outOfScope"])
        scope = vibe.to_scope(normalized)
        self.assertEqual([r["id"] for r in scope["requirements"]], normalized["mvp"]["inScope"])
        self.assertIn("REQ-004: Remind me every evening at 8pm", scope["out_of_scope"])

    def test_a_title_only_prompt_is_one_requirement(self):
        normalized = vibe.normalize(vibe.read_prompt("Build a notes app")[0])
        self.assertEqual([r["text"] for r in normalized["requirements"]], ["Build a notes app"])

    def test_prompt_epics_and_criteria_lines(self):
        raw = vibe.parse_prompt("Epic: Library\n- Save a recipe\nAC: The recipe shows in the "
                                "list\nEpic: Cooking\n- Step through a recipe")
        normalized = vibe.normalize(raw)
        self.assertEqual([e["title"] for e in normalized["epics"]], ["Library", "Cooking"])
        self.assertEqual(normalized["epics"][0]["requirementIds"], ["REQ-001"])
        self.assertEqual(normalized["epics"][1]["requirementIds"], ["REQ-002"])
        self.assertEqual(normalized["requirements"][0]["acceptanceCriteria"][0]["text"],
                         "The recipe shows in the list")

    def test_markdown_brief_with_epics_stories_and_decisions(self):
        raw, source, _ = vibe.read_brief(self.brief(MARKDOWN_BRIEF, "brief.md"))
        self.assertEqual(source, "brief-markdown")
        normalized = vibe.normalize(raw)
        self.assertEqual(normalized["title"], "Recipe box")
        self.assertEqual(normalized["summary"], "A place to keep family recipes.")
        by_id = {r["id"]: r for r in normalized["requirements"]}
        self.assertIn("REQ-007", by_id)
        self.assertEqual(by_id["REQ-007"]["acceptanceCriteria"][0]["id"], "REQ-007-AC1")
        later = [r for r in normalized["requirements"] if r["mvp"] == "out"]
        self.assertEqual([r["text"] for r in later], ["Import a recipe from a web page"])
        cooking, library = normalized["epics"]
        self.assertEqual((cooking["title"], cooking["dependsOn"], cooking["allowedPaths"]),
                         ("Cooking mode", ["Recipe library"], ["app/src/main/cooking"]))
        story_req = by_id[cooking["stories"][0]["requirementIds"][0]]
        self.assertEqual(story_req["text"], "Step through a recipe")
        self.assertEqual(len(story_req["acceptanceCriteria"]), 1)
        self.assertEqual((library["id"], library["requirementIds"]), ("EPIC-005", ["REQ-007"]))
        self.assertEqual(normalized["outOfScope"], ["Meal planning"])
        self.assertEqual(normalized["decisions"],
                         [{"category": "validation_and_duplicate_actions",
                           "text": "Duplicate names are allowed"}])

    def test_a_standalone_label_line_is_not_a_requirement(self):
        brief = ("Build a field notes app for capturing notes.\n\nRequirements:\n"
                 "- Create and edit a note with a title and body.\n"
                 "- Sorting: newest first.\n"
                 "Notes:\n"
                 "Storage: notes are kept in Room.\n")
        raw = vibe.read_brief(self.brief(brief, "brief.md"))[0]
        texts = [r["text"] for r in vibe.normalize(raw)["requirements"]]
        self.assertEqual(texts, ["Create and edit a note with a title and body.",
                                 "Sorting: newest first.", "Storage: notes are kept in Room."])
        self.assertNotIn("Requirements:", vibe.normalize(raw)["summary"])
        prompt = vibe.normalize(vibe.parse_prompt("Main features:\n- Save a note\n"
                                                  "Out of scope: sharing"))
        self.assertEqual([r["text"] for r in prompt["requirements"]], ["Save a note"])
        self.assertEqual(prompt["outOfScope"], ["sharing"])

    def test_label_lines_in_markdown_sections_are_skipped(self):
        brief = ("# Notes\n\n## Requirements\nMust have:\n- Save a note\n"
                 "- REQ-009: Delete a note\n\n## Out of scope\nLater:\n- Sharing\n")
        normalized = vibe.normalize(vibe.read_brief(self.brief(brief, "brief.md"))[0])
        self.assertEqual([r["text"] for r in normalized["requirements"]],
                         ["Save a note", "Delete a note"])
        self.assertEqual(normalized["outOfScope"], ["Sharing"])
        self.assertTrue(vibe.LABEL_LINE.match("Requirements:"))
        for line in ("Requirements: save a note", "- Requirements:",
                     "The app must keep every note the person writes:", "# Requirements:"):
            self.assertFalse(vibe.LABEL_LINE.match(line), line)

    def test_field_notes_brief_raises_no_sync_or_flow_question(self):
        brief = (
            "Build Field Notes Android, a greenfield offline-first Android app for capturing, "
            "organizing, and reviewing structured field notes.\n\nRequirements:\n"
            "- Pure Kotlin/Compose/Material 3 Android app with clean multi-module architecture "
            "(:app, :core:domain, :core:data, :feature:notes).\n"
            "- Create, edit, view, archive, and delete field notes with title, body, category, "
            "and timestamp.\n"
            "- Local-only offline persistence using Room in :core:data with no network or "
            "INTERNET permission.\n"
            "- Typed Jetpack Compose Navigation between Notes List, Note Detail, and Note "
            "Editor screens, with clean back-navigation handling.\n"
            "- Accessibility support: semantic headings, content descriptions, state "
            "descriptions, minimum 48dp touch targets, and deterministic Compose focus "
            "navigation order.\n"
            "- Unit tests in :core:domain (pure JVM :test) and :feature:notes "
            "(:testDebugUnitTest), plus passing :app:assembleDebug and :app:lintDebug.\n")
        normalized = vibe.normalize(vibe.read_prompt(brief)[0])
        texts = [r["text"] for r in normalized["requirements"]]
        self.assertNotIn("Requirements:", texts)
        self.assertEqual(len(texts), 6)
        found = {q["category"]
                 for q in clarification.detect_questions(vibe.to_scope(normalized))[0]}
        self.assertNotIn("offline_and_sync", found)
        self.assertNotIn("state_transitions_and_failure_states", found)

    def test_short_colon_lines_inside_a_story_are_kept(self):
        brief = ("# Notes\n\n## Story: Save a note\nWhen offline:\n- The note is kept\n")
        normalized = vibe.normalize(vibe.read_brief(self.brief(brief, "brief.md"))[0])
        self.assertIn("When offline:", normalized["requirements"][0]["text"])

    def test_single_story_markdown_brief(self):
        raw = vibe.read_brief(self.brief("## Story: Add a habit\n- When the name is empty "
                                         "an error is shown\n", "story.md"))[0]
        normalized = vibe.normalize(raw)
        self.assertEqual(len(normalized["requirements"]), 1)
        self.assertEqual(normalized["requirements"][0]["text"], "Add a habit")
        self.assertEqual(len(normalized["requirements"][0]["acceptanceCriteria"]), 1)

    def test_json_brief_is_strict(self):
        for data, text in (([], "must be an object"), ({"bogus": 1}, "unknown key bogus"),
                           ({"requirements": [{"text": "x", "id": "R1"}]}, "REQ-001"),
                           ({"requirements": [{"text": "x", "mvp": "maybe"}]}, "in or out"),
                           ({"epics": [{"title": "E", "colour": "red"}]}, "unknown key colour")):
            with self.subTest(data=data), self.assertRaises(vibe.VibeError) as caught:
                vibe.parse_json(data)
            self.assertIn(text, str(caught.exception))

    def test_unusable_inputs_are_refused(self):
        for kwargs, text in (({"prompt": "  "}, "prompt is empty"),
                             ({"prompt": "x", "brief": "y"}, "either a prompt or a brief"),
                             ({}, "either a prompt or a brief")):
            with self.subTest(kwargs=kwargs), self.assertRaises(vibe.VibeError) as caught:
                vibe.intake(root=self.project, mode="new", **kwargs)
            self.assertIn(text, str(caught.exception))
        with self.assertRaises(vibe.VibeError):
            vibe.intake(root=self.project, mode="other", prompt="x")
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.read_brief(self.tmp / "absent.md")
        self.assertNotIn(str(self.tmp), str(caught.exception))
        with self.assertRaises(vibe.VibeError):
            vibe.normalize(vibe.parse_prompt("Later: everything"))
        bad = dict(CLEAN_BRIEF, decisions=[{"category": "colours", "text": "blue"}])
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.normalize(vibe.parse_json(bad))
        self.assertIn("known business category", str(caught.exception))

    def test_greenfield_profile(self):
        state = self.start()
        profile = state["profile"]
        self.assertEqual((profile["projectMode"], profile["platform"], profile["module"]),
                         ("new", "android", {"path": ":app", "directory": "app"}))
        self.assertTrue(profile["rootEmpty"])
        self.assertEqual(state["options"]["checkTask"], ":app:testDebugUnitTest")

    def test_existing_mode_needs_a_gradle_project(self):
        with self.assertRaises(vibe.VibeError) as caught:
            self.start(mode="existing")
        self.assertIn("--mode new", str(caught.exception))
        self.assertFalse(self.run_dir.exists())

    def test_amended_requirements_keep_their_ids(self):
        first = vibe.normalize(vibe.parse_prompt("- Save a note\n- Delete a note\n- Pin a note"))
        second = vibe.normalize(vibe.parse_prompt("- Pin a note\n- Save a note\n- Archive a note"),
                                previous=first)
        ids = {r["text"]: r["id"] for r in second["requirements"]}
        self.assertEqual(ids, {"Pin a note": "REQ-003", "Save a note": "REQ-001",
                               "Archive a note": "REQ-004"})

    def test_a_removed_id_is_never_reused_after_later_amendments(self):
        first = vibe.normalize(vibe.parse_prompt("- Save a note\n- Delete a note\n- Pin a note"))
        self.assertEqual([r["id"] for r in first["requirements"]],
                         ["REQ-001", "REQ-002", "REQ-003"])
        second = vibe.normalize(vibe.parse_prompt("- Save a note\n- Delete a note"),
                                previous=first)
        self.assertEqual([r["id"] for r in second["requirements"]], ["REQ-001", "REQ-002"])
        self.assertIn("REQ-003", second["issuedRequirementIds"])
        third = vibe.normalize(vibe.parse_prompt("- Save a note\n- Delete a note\n"
                                                 "- Archive a note"), previous=second)
        ids = {r["text"]: r["id"] for r in third["requirements"]}
        self.assertEqual(ids["Archive a note"], "REQ-004")

    def test_a_removed_id_is_never_reused_through_amend(self):
        self.start(prompt="- A person saves a note\n  - When the title is empty an error is "
                          "shown\n- A person deletes a note\n  - When a note is deleted it "
                          "leaves the list\n- A person pins a note\n  - When a note is pinned "
                          "it shows first")
        vibe.amend(self.run_dir, remove=["REQ-003"], now=NOW)
        state, _ = vibe.amend(self.run_dir, add=["A person archives a note"], now=NOW)
        ids = [r["id"] for r in state["requirements"]["requirements"]]
        self.assertEqual(ids, ["REQ-001", "REQ-002", "REQ-004"])

    def test_the_brief_may_not_repeat_an_epic_id(self):
        brief = copy.deepcopy(CLEAN_BRIEF)
        brief["epics"][1]["id"] = "EPIC-010"
        brief["epics"][1]["depends_on"] = []
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.normalize(vibe.parse_json(brief))
        self.assertIn("repeats epic id EPIC-010", str(caught.exception))

    def test_the_foundation_check_does_not_cover_requirements(self):
        state = self.start()
        self.assertEqual(state["state"], vibe.PLANNED)
        foundation = state["plan"]["stories"][0]
        self.assertEqual(foundation["criteria"][0]["source"], "engineering")
        target = state["requirements"]["requirements"][0]
        target["acceptanceCriteria"] = []
        plan, trace = vibe.build_plan(state, self.selector, now=NOW)
        self.assertIn(target["id"], trace["coverage"]["uncovered"])
        row = next(r for r in trace["requirements"] if r["id"] == target["id"])
        self.assertFalse(row["covered"])
        self.assertEqual(trace["coverage"]["orphanTasks"], [])
        state["plan"], state["traceability"] = plan, trace
        problems = vibe._execution_problems(state, self.project)
        self.assertTrue(any(p.startswith("requirement %s has no verification check"
                                         % target["id"]) for p in problems))


@unittest.skipUnless(os.name == "posix", "the stub gradlew is a shell script")
class BrownfieldCase(ProjectBase):
    def test_existing_project_profile_is_combined_with_the_scope(self):
        state = self.start(mode="existing")
        profile = state["profile"]
        self.assertEqual(profile["projectMode"], "existing")
        self.assertEqual(profile["module"], {"path": ":app", "directory": "app"})
        self.assertIn(":app", profile["modules"])
        self.assertEqual(state["options"]["checkTask"], fixtures.TEST_TASK)
        self.assertNotIn("EPIC-001", [e["title"] for e in state["plan"]["epics"]])
        self.assertNotIn("foundation", {t["kind"] for t in state["plan"]["tasks"]})
        self.assertEqual({p for t in state["plan"]["tasks"] for p in t["allowedPaths"]},
                         {"app/src"})
        intake = [e for e in self.events() if e["event_type"] == "intake_recorded"][0]
        self.assertEqual(intake["payload"]["profile"]["projectMode"], "existing")


# VM-05 and VM-06

class ClarificationCase(Base):
    def waiting(self, **kwargs):
        state = self.start(prompt=AMBIGUOUS_PROMPT, delegates=[DELEGATE], **kwargs)
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        return state

    def test_blocking_questions_pause_durably_without_a_plan(self):
        state = self.waiting()
        self.assertIsNone(state["plan"])
        self.assertIn("waiting for input", state["stopReason"])
        self.assertFalse((self.run_dir / vibe.PLAN_FILE).exists())
        self.assertFalse((self.run_dir / vibe.ORCHESTRATOR_DIR).exists())
        loaded = vibe.load(self.run_dir)
        self.assertEqual(loaded["state"], vibe.WAITING_FOR_INPUT)
        status = vibe.status(self.run_dir)
        self.assertGreaterEqual(status["pendingBlocking"], 1)
        question = status["pendingQuestions"][0]
        self.assertTrue(question["blocking"])
        self.assertEqual(question["authorized_respondent"], OWNER)
        self.assertIn("clarification_asked", self.event_types())
        resumed = vibe.resume(self.run_dir, root=self.project, now=NOW)
        self.assertEqual(resumed["state"], vibe.WAITING_FOR_INPUT)
        self.assertIsNone(resumed["plan"])

    def test_the_toolkit_and_workers_cannot_answer(self):
        state = self.waiting()
        ident = vibe.pending_questions(state["clarification"])[0]["question_id"]
        before = vibe.load(self.run_dir)["clarification"]["requirementRevision"]
        for respondent, role in (("worker:implementer", "owner"), ("toolkit:vibe", "owner"),
                                 ("orchestrator:main", "delegated_architect"),
                                 ("owner:automation", "owner"), ("vibe:main", "owner"),
                                 ("architect:unlisted", "delegated_architect"),
                                 (DELEGATE, "owner"), (OWNER, "delegated_architect")):
            with self.subTest(respondent=respondent, role=role):
                with self.assertRaises(vibe.VibeError) as caught:
                    self.answer(ident, "Anything", respondent, role)
                self.assertIn("answer refused", str(caught.exception))
        after = vibe.load(self.run_dir)
        self.assertEqual(after["clarification"]["requirementRevision"], before)
        self.assertEqual(after["state"], vibe.WAITING_FOR_INPUT)
        refused = [e for e in self.events() if e["event_type"] == "clarification_answer_refused"]
        self.assertEqual(len(refused), 8)

    def test_answers_are_attributed_and_resume_plans(self):
        state = self.waiting()
        pending = vibe.pending_questions(state["clarification"])
        blocking = [q for q in pending if q["blocking"]]
        first, rest = blocking[0], blocking[1:]
        state = self.answer(first["question_id"],
                            "Habits list shows today's habits\nWhen no habit exists an empty "
                            "state is shown", DELEGATE, "delegated_architect")
        answered = clarification.question(state["clarification"], first["question_id"])
        self.assertEqual((answered["answered_by"], answered["respondent_role"]),
                         (DELEGATE, "delegated_architect"))
        self.assertEqual(state["clarification"]["requirementRevision"], 2)
        for question in rest:
            state = self.answer(question["question_id"], "Owner decision")
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        self.assertIn("aat vibe resume", state["stopReason"])
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        self.assertTrue(vibe.plan_is_current(state))
        status = vibe.status(self.run_dir)
        self.assertEqual(status["answered"][first["question_id"]],
                         {"by": DELEGATE, "role": "delegated_architect"})
        criteria = [c for s in state["plan"]["stories"] for c in s["criteria"]
                    if c["source"] == "clarification"]
        self.assertTrue(criteria)
        answered_events = [e for e in self.events()
                           if e["event_type"] == "clarification_answered"]
        self.assertEqual(answered_events[0]["actor"], DELEGATE)
        self.assertEqual(answered_events[0]["payload"]["respondent_role"], "delegated_architect")

    def test_answers_for_an_old_revision_are_refused(self):
        state = self.waiting()
        ident = vibe.pending_questions(state["clarification"])[0]["question_id"]
        with self.assertRaises(vibe.VibeError) as caught:
            self.answer(ident, "x", revision=7)
        self.assertIn("revision 7", str(caught.exception))
        with self.assertRaises(vibe.VibeError):
            vibe.answer(self.run_dir, [], respondent=OWNER, role="owner", now=NOW)
        with self.assertRaises(vibe.VibeError):
            vibe.answer(self.run_dir, [{"question_id": ident}], respondent=OWNER, role="owner")

    def answer_rest_and_resume(self, state):
        for question in vibe.pending_questions(state["clarification"]):
            if question["blocking"]:
                state = self.answer(question["question_id"], "When the title is empty an "
                                                             "error is shown")
        return vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)

    def option_question(self, state, category):
        return [q for q in vibe.pending_questions(state["clarification"])
                if q["category"] == category][0]

    def test_option_only_answers_are_stored_with_text_and_resume_plans(self):
        forms = ({"option_id": "queue-server-wins"},
                 {"answer": {"option_id": "queue-server-wins"}})
        for index, form in enumerate(forms):
            with self.subTest(form=form):
                self.run_dir = self.tmp / "runs" / ("option-%d" % index)
                state = self.start(prompt=OFFLINE_PROMPT)
                offline = self.option_question(state, "offline_and_sync")
                state = vibe.answer(self.run_dir, [dict(form, question_id=offline[
                    "question_id"])], respondent=OWNER, role="owner", now=NOW)
                stored = clarification.question(state["clarification"],
                                                offline["question_id"])["answer"]
                self.assertEqual(stored, {"option_id": "queue-server-wins", "text":
                                          "Offline changes are queued; the server copy wins "
                                          "on conflict"})
                self.assertEqual(checkpoint.clarification_problems(vibe.load(self.run_dir)), [])
                state = self.answer_rest_and_resume(state)
                self.assertEqual(state["state"], vibe.PLANNED)
                decisions = [d["text"] for d in vibe.answered_decisions(state["clarification"])
                             if d["question_ids"] == [offline["question_id"]]]
                self.assertEqual(decisions, ["Offline changes are queued; the server copy "
                                             "wins on conflict"])

    def test_an_option_only_acceptance_answer_gives_each_criterion_once(self):
        def ledger(answer):
            return {"questions": [{
                "question_id": "Q-1", "status": clarification.ANSWERED,
                "category": "acceptance_criteria_and_edge_cases",
                "requirement_ids": ["REQ-1"],
                "options": [{"option_id": "empty-title-error",
                             "label": "An empty title shows an error"},
                            {"option_id": "no-label"}],
                "answer": answer}]}
        for answer, expected in (
                ({"option_id": "empty-title-error", "text": "An empty title shows an error"},
                 ["An empty title shows an error"]),
                ({"option_id": "empty-title-error", "text": None},
                 ["An empty title shows an error"]),
                ({"option_id": "empty-title-error", "text": ""},
                 ["An empty title shows an error"]),
                ({"option_id": "no-label", "text": "no-label"}, ["no-label"]),
                ({"option_id": "empty-title-error", "text": "Saving is blocked"},
                 ["An empty title shows an error Saving is blocked"])):
            with self.subTest(answer=answer):
                self.assertEqual(vibe.answered_criteria(ledger(answer)), {"REQ-1": expected})

    def test_an_option_answer_with_text_keeps_both(self):
        state = self.start(prompt=OFFLINE_PROMPT)
        offline = self.option_question(state, "offline_and_sync")
        state = vibe.answer(self.run_dir, [{"question_id": offline["question_id"],
                                            "option_id": "read-only-offline",
                                            "text": "Read-only until a connection returns"}],
                            respondent=OWNER, role="owner", now=NOW)
        stored = clarification.question(state["clarification"], offline["question_id"])
        self.assertEqual(stored["answer"], {"option_id": "read-only-offline",
                                            "text": "Read-only until a connection returns"})
        self.assertEqual(self.answer_rest_and_resume(state)["state"], vibe.PLANNED)

    def test_an_unknown_option_is_refused_without_changing_the_run(self):
        state = self.start(prompt=OFFLINE_PROMPT)
        offline = self.option_question(state, "offline_and_sync")
        plain = [q for q in vibe.pending_questions(state["clarification"])
                 if not q["options"]][0]
        before = (self.run_dir / vibe.STATE_FILE).read_bytes()
        for item, expected in (
                ({"question_id": offline["question_id"], "option_id": "wcag-aa"},
                 "option wcag-aa is not one of the question's options"),
                ({"question_id": offline["question_id"], "answer": {"option_id": "nope"}},
                 "option nope is not one of the question's options"),
                ({"question_id": plain["question_id"], "option_id": "wcag-aa"},
                 "has no options")):
            with self.subTest(item=item):
                with self.assertRaises(vibe.VibeError) as caught:
                    vibe.answer(self.run_dir, [item], respondent=OWNER, role="owner", now=NOW)
                self.assertIn("answer refused", str(caught.exception))
                self.assertIn(expected, str(caught.exception))
                self.assertEqual((self.run_dir / vibe.STATE_FILE).read_bytes(), before)
        with self.assertRaises(vibe.VibeError):
            vibe.answer(self.run_dir, [{"question_id": offline["question_id"],
                                        "option_id": "read-only-offline", "answer": "x"}],
                        respondent=OWNER, role="owner", now=NOW)

    def test_answer_after_planning_requires_replanning(self):
        state = self.start(prompt="Build a notes app where people keep notes. Users can create "
                                  "a note on the notes screen. Out of scope: sharing.")
        while state["state"] == vibe.WAITING_FOR_INPUT:
            question = vibe.pending_questions(state["clarification"])[0]
            state = self.answer(question["question_id"], "When the title is empty an error "
                                                         "is shown")
            if state["state"] == vibe.WAITING_FOR_INPUT and not clarification.waiting_for_input(
                    state["clarification"]):
                state = vibe.resume(self.run_dir, root=self.project, selector=self.selector,
                                    now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        optional = vibe.pending_questions(state["clarification"])
        self.assertEqual([q["category"] for q in optional], ["accessibility_and_ui"])
        self.assertFalse(optional[0]["blocking"])
        state = self.answer(optional[0]["question_id"], "Platform baseline")
        self.assertEqual(state["state"], vibe.REPLAN_REQUIRED)
        self.assertIsNone(state["plan"])
        self.assertTrue((self.run_dir / vibe.STALE_DIR).is_dir())

    def test_a_damaged_state_is_refused(self):
        self.waiting()
        path = self.run_dir / vibe.STATE_FILE
        data = json.loads(path.read_text(encoding="utf-8"))
        data["state"] = vibe.PLANNED
        path.write_text(json.dumps(data), encoding="utf-8")
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.load(self.run_dir)
        self.assertIn("damaged", str(caught.exception))
        with self.assertRaises(vibe.VibeError):
            vibe.load(self.tmp / "nothing")


# VM-03 and VM-07

class PlanCase(Base):
    def test_epics_are_ordered_by_dependency(self):
        state = self.start()
        plan = state["plan"]
        self.assertEqual(state["state"], vibe.PLANNED)
        order = plan["epicOrder"]
        self.assertEqual(order[0], "EPIC-001")  # the greenfield foundation
        self.assertLess(order.index("EPIC-010"), order.index("EPIC-020"))
        epics = {e["id"]: e for e in plan["epics"]}
        self.assertEqual(epics["EPIC-001"]["theme"], "foundation")
        self.assertEqual(epics["EPIC-020"]["dependsOn"], ["EPIC-001", "EPIC-010"])
        tasks = {t["id"]: t for t in plan["tasks"]}
        position = {e: i for i, e in enumerate(order)}
        for task in plan["tasks"]:
            for dep in task["dependencies"]:
                self.assertLessEqual(position[tasks[dep]["epicId"]], position[task["epicId"]])
        foundation = [t for t in plan["tasks"] if t["kind"] == "foundation"]
        self.assertEqual(len(foundation), 1)
        search = [t for t in plan["tasks"] if t["epicId"] == "EPIC-020"]
        editing = [t["id"] for t in plan["tasks"] if t["epicId"] == "EPIC-010"]
        self.assertTrue(set(editing[-1:]) <= set(search[0]["dependencies"]))
        self.assertEqual(contracts.shape_problems("vibe-plan", plan), [])
        on_disk = json.loads((self.run_dir / vibe.PLAN_FILE).read_text(encoding="utf-8"))
        self.assertEqual(on_disk, plan)

    def test_order_epics_and_cycle_rejection(self):
        def epic(ident, *deps):
            return {"id": ident, "dependsOn": list(deps)}
        self.assertEqual(vibe.order_epics([epic("C", "B"), epic("A"), epic("B", "A")]),
                         ["A", "B", "C"])
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.order_epics([epic("A", "C"), epic("B", "A"), epic("C", "B")])
        self.assertIn("cycle", str(caught.exception))
        self.assertIn("A -> C -> B -> A", str(caught.exception))
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.order_epics([epic("A", "Z")])
        self.assertIn("unknown epic Z", str(caught.exception))
        with self.assertRaises(vibe.VibeError):
            vibe.order_epics([epic("A", "A")])

    def test_a_brief_with_an_epic_cycle_is_refused(self):
        brief = copy.deepcopy(CLEAN_BRIEF)
        brief["epics"][0]["depends_on"] = ["EPIC-020"]
        with self.assertRaises(vibe.VibeError) as caught:
            self.start(brief=self.brief(brief))
        self.assertIn("cycle", str(caught.exception))
        brief["epics"][0]["depends_on"] = ["Nowhere"]
        with self.assertRaises(vibe.VibeError) as caught:
            self.start(brief=self.brief(brief), run_dir=self.tmp / "other")
        self.assertIn("unknown epic Nowhere", str(caught.exception))

    def test_themed_epics_for_requirements_without_an_epic(self):
        prompt = ("- People sign in with a passkey\n- People see a list of their notes\n"
                  "- Notes are stored locally in a database\nOut of scope: sharing.")
        raw = vibe.parse_prompt(prompt)
        state = {"runId": "VIBE-0123456789ab", "projectMode": "new", "preset": "standard",
                 "profile": vibe.greenfield_profile(self.project, None),
                 "options": {"checkTask": ":app:testDebugUnitTest"},
                 "requirements": vibe.normalize(raw), "plan": None, "planHistory": []}
        state["clarification"] = clarification.open_ledger(
            state["runId"], vibe.to_scope(state["requirements"]), vibe.respondents(), now=NOW)
        for question in clarification.open_questions(state["clarification"]):
            state["clarification"] = clarification.apply_answers(state["clarification"], [{
                "question_id": question["question_id"], "answer": "When it fails an error is "
                                                                  "shown",
                "answered_by": OWNER, "respondent_role": "owner",
                "requirement_revision": state["clarification"]["requirementRevision"],
                "requirement_digest": state["clarification"]["requirementDigest"]}], now=NOW)[0]
        plan, trace = vibe.build_plan(state, self.selector, NOW)
        themes = {e["theme"]: e for e in plan["epics"]}
        self.assertEqual(set(themes), {"foundation", "accounts", "data", "core"})
        core = themes["core"]
        self.assertEqual(set(core["dependsOn"]), {themes["foundation"]["id"],
                                                  themes["accounts"]["id"],
                                                  themes["data"]["id"]})
        self.assertEqual(plan["epicOrder"][-1], core["id"])
        kinds = {t["kind"] for t in plan["tasks"] if t["epicId"] == core["id"]}
        self.assertEqual(kinds, {"logic", "ui"})
        self.assertEqual(trace["problems"], [])

    def planned(self, raw, mode="existing"):
        """A plan of `raw` with every question answered by the owner."""
        state = {"runId": "VIBE-0123456789ab", "projectMode": mode, "preset": "standard",
                 "profile": vibe.greenfield_profile(self.project, None),
                 "options": {"checkTask": ":app:testDebugUnitTest"},
                 "requirements": vibe.normalize(raw), "plan": None, "planHistory": []}
        state["clarification"] = clarification.open_ledger(
            state["runId"], vibe.to_scope(state["requirements"]), vibe.respondents(), now=NOW)
        for question in clarification.open_questions(state["clarification"]):
            book = state["clarification"]
            state["clarification"] = clarification.apply_answers(book, [{
                "question_id": question["question_id"],
                "answer": "When it fails an error is shown", "answered_by": OWNER,
                "respondent_role": "owner", "requirement_revision": book["requirementRevision"],
                "requirement_digest": book["requirementDigest"]}], now=NOW)[0]
        return vibe.build_plan(state, self.selector, NOW)

    def test_a_multi_feature_brief_is_split_into_epics(self):
        # Issue 73: one epic per screen, a state epic, a navigation epic and a
        # verification epic, in dependency order.
        plan, trace = self.planned(vibe.parse_markdown(FOCUS_GARDEN_BRIEF))
        self.assertEqual(trace["problems"], [])
        self.assertEqual(contracts.shape_problems("vibe-plan", plan), [])
        self.assertEqual(contracts.shape_problems("requirements-traceability", trace), [])
        self.assertEqual(vibe.traceability_problems(trace, plan), [])
        epics = {e["title"]: e for e in plan["epics"]}
        self.assertNotIn("Core features", epics)
        self.assertGreater(len(epics), 1)
        self.assertLessEqual({"Garden screen", "History screen", "Data, storage and sync",
                              "Navigation between screens", "Verification and tests"},
                             set(epics))
        garden, history = epics["Garden screen"], epics["History screen"]
        state, navigation = epics["Data, storage and sync"], epics["Navigation between screens"]
        verification = epics["Verification and tests"]
        self.assertEqual((garden["theme"], history["theme"]), ("core", "core"))
        self.assertEqual(verification["theme"], "verification")
        self.assertEqual(len(garden["requirementIds"]), 1)
        self.assertEqual(len(history["requirementIds"]), 1)
        order = plan["epicOrder"]
        self.assertEqual(order[-1], verification["id"])
        for feature in (garden, history):
            self.assertIn(state["id"], feature["dependsOn"])
            self.assertLess(order.index(feature["id"]), order.index(navigation["id"]))
        self.assertEqual(set(verification["dependsOn"]),
                         {e["id"] for e in plan["epics"] if e is not verification})
        tasks = {t["id"]: t for t in plan["tasks"]}
        position = {e: i for i, e in enumerate(order)}
        for task in plan["tasks"]:
            for dep in task["dependencies"]:
                self.assertLessEqual(position[tasks[dep]["epicId"]], position[task["epicId"]])
        for row in trace["requirements"]:
            self.assertTrue(row["covered"], row["id"])

    def test_a_verification_requirement_plans_verification_not_a_screen(self):
        plan, trace = self.planned(vibe.parse_markdown(FOCUS_GARDEN_BRIEF))
        verification = [e for e in plan["epics"] if e["theme"] == "verification"][0]
        tasks = [t for t in plan["tasks"] if t["epicId"] == verification["id"]]
        self.assertEqual(len(tasks), 1)
        self.assertEqual(tasks[0]["kind"], "logic")
        self.assertTrue(tasks[0]["title"].startswith("Verify with unit tests, UI tests, build "
                                                     "and lint: Verification"))
        self.assertTrue(tasks[0]["checks"])
        # Every task of the verification requirement, wherever it is placed,
        # is a verification step: never "ui" and titled with the verify verb.
        verification_req = [r for r in plan_requirements(plan)
                            if r in verification["requirementIds"]]
        self.assertEqual(len(verification_req), 1)
        stories = {s["id"] for s in plan["stories"]
                   if verification_req[0] in s["requirementIds"]}
        req_tasks = [t for t in plan["tasks"]
                     if t["storyId"] in stories or t["epicId"] == verification["id"]]
        self.assertEqual(req_tasks, tasks)
        for task in req_tasks:
            self.assertNotEqual(task["kind"], "ui", task["title"])
            self.assertTrue(task["title"].startswith(vibe.TASK_VERB["verification"] + ": "),
                            task["title"])
        self.assertEqual(trace["problems"], [])

    def test_verification_inside_a_named_epic_is_not_a_screen(self):
        brief = {"requirements": [], "epics": [
            {"id": "EPIC-010", "title": "Notes", "requirements": [
                {"text": "A person sees a list of notes on the notes screen",
                 "acceptance_criteria": ["When there is no note an empty state is shown"]},
                {"text": "Add UI tests for the notes screen and its empty state",
                 "acceptance_criteria": ["The UI tests of the notes screen pass"]}]}]}
        plan, trace = self.planned(vibe.parse_json(brief), mode="new")
        notes = [e for e in plan["epics"] if e["id"] == "EPIC-010"][0]
        stories = [s for s in plan["stories"] if s["epicId"] == notes["id"]]
        tasks = {t["id"]: t for t in plan["tasks"]}
        self.assertEqual([[tasks[t]["kind"] for t in s["taskIds"]] for s in stories],
                         [["logic", "ui"], ["logic"]])
        test_tasks = [t for t in plan["tasks"] if "UI tests" in t["title"]]
        self.assertEqual([t["kind"] for t in test_tasks], ["logic"])
        self.assertTrue(test_tasks[0]["title"].startswith("Verify with"))
        self.assertEqual(trace["problems"], [])

    def test_a_single_feature_keeps_one_core_epic(self):
        prompt = ("- People see a list of their notes on the Notes screen\n"
                  "- People edit a note\nOut of scope: sharing.")
        plan, trace = self.planned(vibe.parse_prompt(prompt), mode="new")
        core = [e for e in plan["epics"] if e["theme"] == "core"]
        self.assertEqual([e["title"] for e in core], ["Core features"])
        self.assertEqual(len(core[0]["requirementIds"]), 2)
        self.assertEqual(trace["problems"], [])

    def test_themes_of_verification_navigation_and_shared_state(self):
        cases = {
            "Verification of the new screens and of unchanged Focus timer behavior.":
                "verification",
            "Add unit tests for the History screen.": "verification",
            "UI tests cover the bottom navigation.": "verification",
            "Verify the user's age before checkout.": "payments",
            "Verify email on sign up.": "accounts",
            "Tests have a time limit of 30 minutes.": "core",
            "Bottom navigation with exactly three primary destinations: Focus, Garden, History.":
                "navigation",
            "People browse travel destinations.": "core",
            "Shared Room-backed state so Garden and History update when a session completes.":
                "data",
        }
        for text, theme in cases.items():
            with self.subTest(text):
                self.assertEqual(vibe._theme(text)[0], theme)
        self.assertEqual(vibe._feature("The Garden screen shows plants."), "Garden screen")
        self.assertIsNone(vibe._feature("The screen shows plants."))

    def test_product_verification_and_test_features_are_not_verification(self):
        for text in ("Verification of email addresses before sign-up",
                     "Verification of phone numbers by SMS code",
                     "Verify in-app purchases with Google Play",
                     "Verify the PIN when the app opens",
                     "Add a test purchase flow for reviewers",
                     "Verify email addresses with a test email",
                     "Verify new users with an SMS code before their first build of a garden",
                     "Add test and debug menus"):
            with self.subTest(text):
                self.assertFalse(vibe._is_verification(text))
                self.assertNotEqual(vibe._theme(text)[0], "verification")
        for text in ("Verification of the new screens and of unchanged Focus timer behavior.",
                     "Verify the build and lint pass.", "Write tests.",
                     "Add a test for the timer.", "Add tests and lint checks.",
                     "Verify the History screen with unit tests."):
            with self.subTest(text):
                self.assertEqual(vibe._theme(text)[0], "verification")

    def test_verbs_and_technology_words_are_not_screen_names(self):
        for text in ("Tap Save on the Edit screen", "Build the Compose screen",
                     "Open the Android screen", "Use the Jetpack Compose screen"):
            with self.subTest(text):
                self.assertIsNone(vibe._feature(text))
        self.assertEqual(vibe._feature("Show Garden screen"), "Garden screen")
        self.assertEqual(vibe._feature("People open the Plant Detail screen"),
                         "Plant Detail screen")
        self.assertEqual(vibe._feature("Edit the note on the Note Edit screen"),
                         "Note Edit screen")
        # Generic and stop words are dropped from the front of every match.
        self.assertEqual(vibe._feature("Users Tap Garden screen"), "Garden screen")
        self.assertEqual(vibe._feature("Then Users Open The History screen to look"),
                         "History screen")

    def test_a_data_requirement_naming_a_screen_stays_with_its_screen(self):
        brief = {"requirements": [
            {"text": "Garden screen showing plants earned from sessions.",
             "acceptance_criteria": ["A completed session adds one plant."]},
            {"text": "History screen showing completed sessions.",
             "acceptance_criteria": ["Each completed session is listed."]},
            {"text": "The Garden screen persists the selected plant.",
             "acceptance_criteria": ["After a restart the same plant is selected."]},
            {"text": "Sessions are kept in a Room database.",
             "acceptance_criteria": ["Sessions survive a restart."]}]}
        plan, trace = self.planned(vibe.parse_json(brief), mode="new")
        epics = {e["title"]: e for e in plan["epics"]}
        texts = {r: s["title"] for s in plan["stories"] for r in s["requirementIds"]}
        garden = [texts[r] for r in epics["Garden screen"]["requirementIds"]]
        self.assertIn("The Garden screen persists the selected plant.", garden)
        data = [texts[r] for r in epics["Data, storage and sync"]["requirementIds"]]
        self.assertEqual(data, ["Sessions are kept in a Room database."])
        self.assertEqual(trace["problems"], [])
        # The screen epic that took the data requirement keeps the data hint in
        # the capability query of its tasks; the other screen epic does not.
        data_hint = vibe._theme_info("data")[2]
        queries = [q for q, _kind, _status in self.registry.queries]
        self.assertTrue(any("persists the selected plant" in q and data_hint in q
                            for q in queries), queries)
        self.assertFalse(any("History screen showing" in q and data_hint in q
                             for q in queries))

    def test_a_data_requirement_naming_a_screen_stays_in_data_without_a_split(self):
        brief = {"requirements": [
            {"text": "The Garden screen persists the selected plant.",
             "acceptance_criteria": ["After a restart the same plant is selected."]},
            {"text": "People see their plants.",
             "acceptance_criteria": ["Each plant is shown."]}]}
        plan, _trace = self.planned(vibe.parse_json(brief), mode="new")
        themes = {e["theme"] for e in plan["epics"]}
        self.assertIn("data", themes)

    def test_capabilities_come_from_the_registry(self):
        state = self.start()
        for task in state["plan"]["tasks"]:
            self.assertEqual([c["kind"] for c in task["capabilities"]], ["skill", "agent"])
        self.assertTrue(all(status == "implemented" for _, _, status in self.registry.queries))
        self.assertTrue(any("compose screen" in q for q, _, _ in self.registry.queries))

    def test_capabilities_from_the_real_catalog(self):
        selector = vibe.CapabilitySelector()
        self.assertIsNone(selector.problem)
        chosen = selector.select("Notes are stored locally offline sync room storage")
        self.assertEqual([c["kind"] for c in chosen], ["skill", "agent"])
        skills = {p.name for p in (ROOT / ".claude" / "skills").iterdir()}
        agents = {p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")}
        self.assertIn(chosen[0]["name"], skills)
        self.assertIn(chosen[1]["name"], agents)
        self.assertTrue(chosen[0]["invocation"].startswith("/agent-toolkit-for-android:"))

    def test_an_unavailable_catalog_is_noted_not_fatal(self):
        selector = vibe.CapabilitySelector(toolkit_root=self.tmp / "no-toolkit")
        self.assertIsNotNone(selector.problem)
        state = self.start(selector=selector)
        self.assertEqual(state["state"], vibe.PLANNED)
        self.assertTrue(all(t["capabilities"] == [] for t in state["plan"]["tasks"]))
        self.assertEqual(len(state["capabilityNotes"]), 1)

    def test_traceability_links_every_requirement_to_checks(self):
        state = self.start()
        trace = state["traceability"]
        self.assertEqual(contracts.shape_problems("requirements-traceability", trace), [])
        self.assertEqual(trace["problems"], [])
        self.assertEqual(vibe.traceability_problems(trace, state["plan"]), [])
        coverage = trace["coverage"]
        self.assertEqual(coverage["requirements"], coverage["covered"])
        self.assertEqual(coverage["requirements"], len(state["requirements"]["mvp"]["inScope"]))
        checks = {c["id"]: c for c in trace["checks"]}
        tasks = {t["id"]: t for t in state["plan"]["tasks"]}
        stories = {s["id"]: s for s in state["plan"]["stories"]}
        for link in trace["links"]:
            self.assertIn(link["requirementId"], stories[link["storyId"]]["requirementIds"])
            self.assertEqual(tasks[link["taskId"]]["storyId"], link["storyId"])
            self.assertEqual(tasks[link["taskId"]]["epicId"], link["epicId"])
            if link["checkId"] is None:
                # Only the foundation task links a requirement without a check
                # of its own: its engineering check covers no requirement.
                self.assertEqual(tasks[link["taskId"]]["kind"], "foundation")
                continue
            self.assertEqual(checks[link["checkId"]]["taskId"], link["taskId"])
            self.assertTrue(checks[link["checkId"]]["criterionId"]
                            .startswith(link["requirementId"] + "-"))
        self.assertEqual((trace["requirementRevision"], trace["requirementDigest"]),
                         (state["plan"]["requirementRevision"],
                          state["plan"]["requirementDigest"]))
        on_disk = json.loads((self.run_dir / vibe.TRACE_FILE).read_text(encoding="utf-8"))
        self.assertEqual(on_disk, trace)

    def test_orphan_tasks_and_uncovered_requirements_are_found(self):
        state = self.start()
        plan = copy.deepcopy(state["plan"])
        plan["tasks"].append(dict(plan["tasks"][-1], id="TASK-999", storyId="STORY-999"))
        problems = vibe.traceability_problems(state["traceability"], plan)
        self.assertIn("task TASK-999 is an orphan: no story links it to a requirement", problems)
        plan = copy.deepcopy(state["plan"])
        for task in plan["tasks"]:
            task["checks"] = []
        trace = vibe.build_traceability(plan, state["requirements"])
        self.assertEqual(trace["coverage"]["covered"], 0)
        self.assertTrue(any(p.startswith("requirement REQ-") for p in trace["problems"]))
        self.assertTrue(any(p.endswith("has no verification check") and p.startswith("task")
                            for p in trace["problems"]))
        self.assertTrue(vibe.traceability_problems({"kind": "x"}))

    def test_a_plan_with_traceability_problems_is_not_executed(self):
        state = self.start()
        state["traceability"]["problems"] = []
        for task in state["plan"]["tasks"]:
            task["checks"] = []
        problems = vibe._execution_problems(state, self.project)
        self.assertTrue(any("no verification check" in p for p in problems))

    def test_preview_writes_nothing(self):
        brief = self.brief()
        before = sorted(str(p) for p in self.tmp.rglob("*"))
        state = vibe.preview(root=self.project, mode="new", brief=brief,
                             selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        self.assertEqual(state["runId"], vibe.PREVIEW_RUN_ID)
        self.assertEqual(sorted(str(p) for p in self.tmp.rglob("*")), before)
        waiting = vibe.preview(root=self.project, mode="new", prompt=AMBIGUOUS_PROMPT, now=NOW)
        self.assertEqual(waiting["state"], vibe.WAITING_FOR_INPUT)
        self.assertIsNone(waiting["plan"])

    def test_run_directory_rules(self):
        for path, text in ((self.project / "inside", "outside the project"),
                           (self.project, "outside the project")):
            with self.subTest(path=path), self.assertRaises(vibe.VibeError) as caught:
                self.start(run_dir=path)
            self.assertIn(text, str(caught.exception))
        busy = self.tmp / "busy"
        busy.mkdir()
        (busy / "x").write_text("x", encoding="utf-8")
        with self.assertRaises(vibe.VibeError) as caught:
            self.start(run_dir=busy)
        self.assertIn("not empty", str(caught.exception))
        with self.assertRaises(vibe.VibeError):
            self.start(preset="reckless")
        with self.assertRaises(vibe.VibeError):
            self.start(run_id="ORC-0123456789ab")


# VM-06: requirement changes

class AmendCase(Base):
    def test_amendment_bumps_the_revision_and_invalidates_the_plan(self):
        state = self.start()
        old_plan = state["plan"]
        old_binding = clarification.binding(state["clarification"])
        state, changed = vibe.amend(self.run_dir, add=["A person pins a note to the top of the "
                                                       "list"], now=NOW)
        self.assertTrue(changed)
        ledger = state["clarification"]
        self.assertEqual(ledger["requirementRevision"], old_binding["requirementRevision"] + 1)
        self.assertNotEqual(ledger["requirementDigest"], old_binding["requirementDigest"])
        self.assertEqual(state["requirements"]["requirementRevision"],
                         ledger["requirementRevision"])
        self.assertIn(state["state"], (vibe.REPLAN_REQUIRED, vibe.WAITING_FOR_INPUT))
        self.assertIsNone(state["plan"])
        self.assertEqual(state["planHistory"][0]["planRevision"], old_plan["planRevision"])
        self.assertFalse((self.run_dir / vibe.PLAN_FILE).exists())
        stale = self.run_dir / vibe.STALE_DIR / ("r1." + vibe.PLAN_FILE)
        self.assertEqual(json.loads(stale.read_text(encoding="utf-8")), old_plan)
        ids = [r["id"] for r in state["requirements"]["requirements"]]
        self.assertEqual(ids[:3], [r["id"] for r in vibe.load(self.run_dir)["requirements"]
                                   ["requirements"]][:3])
        while clarification.waiting_for_input(state["clarification"]):
            question = vibe.pending_questions(state["clarification"])[0]
            state = self.answer(question["question_id"], "When the list is full the oldest pin "
                                                         "is removed")
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        self.assertEqual(state["plan"]["planRevision"], 2)
        self.assertEqual(state["plan"]["requirementRevision"],
                         state["clarification"]["requirementRevision"])
        self.assertTrue(vibe.plan_is_current(state))
        types = self.event_types()
        for kind in ("plan_created", "plan_invalidated", "requirements_revised"):
            self.assertIn(kind, types)

    def test_removal_and_exclusions(self):
        self.start()
        state, changed = vibe.amend(self.run_dir, remove=["REQ-002"],
                                    out_of_scope=["Search by tag"], now=NOW)
        self.assertTrue(changed)
        ids = [r["id"] for r in state["requirements"]["requirements"]]
        self.assertNotIn("REQ-002", ids)
        self.assertIn("Search by tag", state["requirements"]["outOfScope"])
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        traced = {r["id"] for r in state["traceability"]["requirements"]}
        self.assertNotIn("REQ-002", traced)
        with self.assertRaises(vibe.VibeError):
            vibe.amend(self.run_dir, remove=["REQ-404"], now=NOW)
        with self.assertRaises(vibe.VibeError):
            vibe.amend(self.run_dir, now=NOW)

    def test_an_amendment_that_changes_nothing(self):
        state = self.start()
        _, changed = vibe.amend(self.run_dir, brief=self.brief(), now=NOW)
        self.assertFalse(changed)
        self.assertEqual(vibe.load(self.run_dir)["plan"], state["plan"])

    def test_a_replacement_brief(self):
        self.start()
        brief = copy.deepcopy(CLEAN_BRIEF)
        brief["requirements"][0]["text"] = ("A person creates a note with a title of at most "
                                            "120 characters")
        state, changed = vibe.amend(self.run_dir, brief=self.brief(brief, "new.json"), now=NOW)
        self.assertTrue(changed)
        revised = [e for e in self.events() if e["event_type"] == "requirements_revised"]
        self.assertEqual(revised[-1]["payload"]["changedRequirements"], ["REQ-001", "REQ-004"])


# Execution through the orchestrator

class StubbedExecutionCase(Base):
    def test_the_plan_reaches_the_orchestrator_with_its_gates(self):
        self.start(preset="thorough")
        runner = FakeRunner([{"state": orch.WAITING_APPROVAL, "stopReason": "approve",
                              "final": {"patchSha256": "a" * 64}}])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, now=NOW)
        _, plan, mode, config = runner.calls[0]
        self.assertEqual(mode, "thorough")
        self.assertEqual(plan["workflow"], "start-app")
        loaded = vibe.load(self.run_dir)["plan"]
        self.assertEqual([t["id"] for t in plan["tasks"]], [t["id"] for t in loaded["tasks"]])
        for task in plan["tasks"]:
            self.assertTrue(task["checks"])
            # Suggestions travel as data, validated by the binder, never as goal prose.
            self.assertNotIn("Suggested capabilities", task["goal"])
            self.assertEqual(task["suggestedCapabilities"],
                             [{"kind": "skill", "name": "feature-vertical-slice"},
                              {"kind": "agent", "name": "android-developer"}])
            self.assertEqual(task["specialist"], "android-developer")
            self.assertNotIn("skills", task)
        self.assertEqual(config["respondents"], [{"id": OWNER, "role": "owner",
                                                  "categories": None}])
        self.assertIn({"category": "validation_and_duplicate_actions",
                       "text": "Duplicate titles are allowed; a double tap creates one note"},
                      config["scope"]["decisions"])
        self.assertTrue(all(r.get("tasks") for r in config["scope"]["requirements"]))
        self.assertEqual(state["state"], vibe.RUNNING)
        self.assertIn("orchestrate-approve", state["stopReason"])
        self.assertIn("a" * 64, state["stopReason"])
        runner.states.append({"state": orch.COMPLETED, "stopReason": ""})

    def test_execution_needs_a_ready_plan_and_the_same_project(self):
        state = self.start(prompt=AMBIGUOUS_PROMPT)
        with self.assertRaises(vibe.VibeError):
            vibe._execute(self.run_dir, state, vibe._Recording(self.run_dir, state, False),
                          root=self.project, runtime_impl=None, runner_factory=None)
        other = self.tmp / "other-run"
        self.start(run_dir=other)
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.resume(other, root=self.tmp, execute=True,
                        runner_factory=lambda store: FakeRunner([]), now=NOW)
        self.assertIn("another project root", str(caught.exception))

    def test_orchestrator_outcomes_map_to_run_states(self):
        for outcome, expected in ((orch.COMPLETED, vibe.COMPLETED), (orch.FAILED, vibe.FAILED),
                                  (orch.CANCELLED, vibe.FAILED),
                                  (orch.REPLAN_REQUIRED, vibe.REPLAN_REQUIRED),
                                  (orch.WAITING_FOR_INPUT, vibe.FAILED),
                                  (orch.PAUSED, vibe.RUNNING), (orch.HALTED, vibe.RUNNING)):
            with self.subTest(outcome=outcome):
                run_dir = self.tmp / ("run-" + outcome)
                self.start(run_dir=run_dir)
                runner = FakeRunner([{"state": outcome, "stopReason": "why"}])
                state = vibe.resume(run_dir, root=self.project, execute=True,
                                    runner_factory=lambda store, r=runner: r, now=NOW)
                self.assertEqual(state["state"], expected)
                self.assertEqual(vibe.load(run_dir)["execution"]["orchestratorState"], outcome)

    def test_an_unexecutable_orchestrator_plan_is_refused(self):
        self.start(check_task=":app:installDebug")
        with self.assertRaises(vibe.VibeError) as caught:
            vibe.resume(self.run_dir, root=self.project, execute=True,
                        runner_factory=lambda store: FakeRunner([]), now=NOW)
        self.assertIn("not allowed", str(caught.exception))

    def test_without_a_runtime_execution_is_unavailable(self):
        self.start()
        with self.assertRaises(vibe.VibeUnavailable):
            vibe.resume(self.run_dir, root=self.project, execute=True, now=NOW)


@unittest.skipUnless(os.name == "posix", "the stub gradlew is a shell script")
class CapabilitySelectionCase(Base):
    """ORCH-04: validated selection reaches the orchestrator plan."""

    def test_validated_suggestions_become_the_specialist_and_skills(self):
        state = self.start()
        binder = vibe.capability_binder(self.project)
        self.assertIsNotNone(binder)
        for task in state["plan"]["tasks"]:
            task["capabilities"] = [{"kind": "skill", "id": "SK-1", "name": "room",
                                     "invocation": None},
                                    {"kind": "agent", "id": "AG-1", "name": "data-impl",
                                     "invocation": None}]
        plan = vibe.orchestrator_plan(state, binder)
        loaded, problems = orch.load_plan(plan)
        self.assertEqual(problems, [])
        for task in loaded["tasks"]:
            self.assertEqual(task["specialist"], "data-impl")
            self.assertEqual(task["skills"], ["room"])
            self.assertEqual(task["suggestedCapabilities"][0], {"kind": "skill", "name": "room"})

    def test_an_unsuitable_suggestion_is_not_selected(self):
        state = self.start()
        for task in state["plan"]["tasks"]:
            task["capabilities"] = [{"kind": "skill", "id": "SK-1", "name": "material3",
                                     "invocation": None},
                                    {"kind": "agent", "id": "AG-1",
                                     "name": "android-security-reviewer", "invocation": None}]
        plan = vibe.orchestrator_plan(state, vibe.capability_binder(self.project))
        for task in plan["tasks"]:
            self.assertNotIn("specialist", task)
            self.assertNotIn("skills", task)
            self.assertEqual(len(task["suggestedCapabilities"]), 2)

    def test_without_a_binder_nothing_is_selected(self):
        state = self.start()
        plan = vibe.orchestrator_plan(state)
        self.assertTrue(all("specialist" not in t and "skills" not in t
                            for t in plan["tasks"]))
        self.assertIsNone(vibe.capability_binder(self.project, toolkit_root=self.tmp / "none"))


class OrchestratedExecutionCase(ProjectBase):
    def test_a_multi_epic_run_completes_through_the_orchestrator(self):
        state = self.start(mode="existing", preset="quick")
        self.assertEqual(state["state"], vibe.PLANNED)
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory(), now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED, state["stopReason"])
        execution = state["execution"]
        self.assertEqual(execution["orchestratorState"], orch.COMPLETED)
        self.assertEqual(set(execution["tasks"].values()), {orch.T_ACCEPTED})
        self.assertRegex(execution["patchSha256"], r"^[0-9a-f]{64}$")
        self.assertTrue(all(e["status"] == "done" for e in vibe.epic_progress(state)))
        store = self.run_dir / vibe.ORCHESTRATOR_DIR / "runs" / execution["orchestratorRunId"]
        self.assertTrue(store.is_dir())
        self.assertEqual(fixtures.git(self.project, "status", "--porcelain"), "")
        types = self.event_types()
        self.assertEqual(types.count("orchestration_progress"), 2)
        self.assertEqual(types[-2:], ["run_finished", "run_transition"])
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])
        with self.assertRaises(vibe.VibeError):
            vibe.resume(self.run_dir, root=self.project, execute=True,
                        runner_factory=self.factory(), now=NOW)

    def test_a_failing_task_fails_the_run(self):
        self.start(mode="existing", preset="quick")
        plan = vibe.load(self.run_dir)["plan"]
        script = self.script(plan)
        first = plan["tasks"][0]["id"] + ":implementer"
        script[first] = {"edits": [{"path": "app/src/main/A.kt", "content": "FAIL\n"}]}
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory(script), now=NOW)
        self.assertEqual(state["state"], vibe.FAILED)
        progress = {e["id"]: e for e in vibe.epic_progress(state)}
        self.assertEqual(progress[plan["tasks"][0]["epicId"]]["status"], "failed")

    def test_a_required_review_from_the_brief_reaches_the_orchestrated_run(self):
        # B139-01: the accepted requirement carries the mandatory review into
        # the validated orchestrator plan and the orchestrated checkpoint.
        brief = json.loads(json.dumps(CLEAN_BRIEF))
        brief["requirements"][0]["required_reviews"] = ["security-reviewer"]
        state = self.start(brief=self.brief(brief), mode="existing", preset="quick")
        first = next(r for r in state["requirements"]["requirements"]
                     if r["text"].startswith("A person creates a note"))
        self.assertEqual(first["requiredReviews"], ["security-reviewer"])
        plan, problems = orch.load_plan(vibe.orchestrator_plan(state))
        self.assertEqual(problems, [])
        stories = {s["id"]: s for s in state["plan"]["stories"]}
        expected = {t["id"] for t in state["plan"]["tasks"]
                    if first["id"] in stories[t["storyId"]]["requirementIds"]}
        self.assertTrue(expected)
        self.assertEqual({t["id"] for t in plan["tasks"] if t.get("requiredReviews")}, expected)
        stubs = []

        def make(store):
            stubs.append(rt.StubRuntime(self.script()))
            return orch.Orchestrator(store, stubs[-1], inspector=inspect_project.inspect,
                                     verify_timeout=60, binder=BINDER)
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=make, now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED, state["stopReason"])
        reviewed = {c[0] for c in stubs[0].calls if c[1] == "security-reviewer"}
        self.assertEqual(reviewed, expected)
        store = checkpoint.RunStore(self.run_dir / vibe.ORCHESTRATOR_DIR)
        saved = store.load(state["execution"]["orchestratorRunId"])
        self.assertEqual({k for k, t in saved["tasks"].items() if t["requiredReviews"]},
                         expected)

    def test_a_brief_review_policy_applies_to_every_requirement(self):
        brief = dict(CLEAN_BRIEF, required_reviews=["security-reviewer"])
        state = self.start(brief=self.brief(brief), mode="existing", preset="quick")
        self.assertTrue(all(r["requiredReviews"] == ["security-reviewer"]
                            for r in state["requirements"]["requirements"]))
        plan, problems = orch.load_plan(vibe.orchestrator_plan(state))
        self.assertEqual(problems, [])
        self.assertTrue(all(t["requiredReviews"] == ["security-reviewer"]
                            for t in plan["tasks"]))
        with self.assertRaises(vibe.VibeError) as raised:
            self.start(brief=self.brief(dict(CLEAN_BRIEF, required_reviews=["reviewer"]),
                                        "bad.json"), run_dir=self.tmp / "bad")
        self.assertIn("required_reviews", str(raised.exception))

    def test_amending_after_execution_supersedes_it(self):
        self.start(mode="existing", preset="quick")
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory(), now=NOW)
        run_id = state["execution"]["orchestratorRunId"]
        state, _ = vibe.amend(self.run_dir, out_of_scope=["Tags"], now=NOW)
        self.assertEqual(state["state"], vibe.REPLAN_REQUIRED)
        self.assertTrue(state["execution"]["superseded"])
        self.assertEqual(state["planHistory"][-1]["supersededOrchestratorRun"], run_id)
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory(), now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED, state["stopReason"])
        self.assertNotEqual(state["execution"]["orchestratorRunId"], run_id)


# Recording and export

class RecordingExportCase(Base):
    def flow(self):
        state = self.start(prompt=AMBIGUOUS_PROMPT)
        while clarification.waiting_for_input(state["clarification"]):
            question = vibe.pending_questions(state["clarification"])[0]
            state = self.answer(question["question_id"], "When the list is empty an empty "
                                                         "state is shown")
        vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        vibe.amend(self.run_dir, add=["A person archives a habit"], now=NOW)

    def test_every_stage_is_recorded_by_default(self):
        self.flow()
        types = self.event_types()
        for kind in ("run_started", "intake_recorded", "clarification_opened",
                     "clarification_asked", "clarification_answered", "plan_created",
                     "plan_invalidated", "requirements_revised", "run_transition"):
            self.assertIn(kind, types)
        self.assertEqual(types[0], "run_started")
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])
        events = self.events()
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        self.assertTrue(all(recorder.event_problems(e) == [] for e in events))
        watermark = vibe.load(self.run_dir)["recording"]
        self.assertLessEqual(watermark["eventSeq"], len(events))
        self.assertEqual(watermark["chainSha256"],
                         recorder.event_sha256(events[watermark["eventSeq"] - 1]))

    def test_recording_can_be_switched_off_only_explicitly(self):
        self.start(recording=False)
        self.assertFalse((self.run_dir / recorder.DIRECTORY).exists())
        with self.assertRaises(vibe.VibeError):
            vibe.export(self.run_dir, self.tmp / "out")

    def test_export_is_public_safe_and_recorded(self):
        self.flow()
        out = self.tmp / "export"
        manifest = vibe.export(self.run_dir, out, usernames=["someone-private"],
                               private_values=[str(self.project.resolve())])
        self.assertEqual(manifest["verification"], "passed")
        self.assertEqual(exporter.verify_export(out), [])
        names = {f["name"] for f in manifest["files"]}
        self.assertLessEqual({"events.jsonl", "run-summary.json", "redaction-report.json",
                              "case-study-summary.md"}, names)
        for path in out.iterdir():
            text = path.read_text(encoding="utf-8")
            self.assertNotIn(str(self.tmp), text)
            self.assertNotIn(str(self.run_dir.resolve()), text)
        for name in manifest["files"]:
            digest = hashlib.sha256((out / name["name"]).read_bytes()).hexdigest()
            self.assertEqual(digest, name["sha256"])
        self.assertEqual(self.event_types()[-1], "export_written")
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])
        with self.assertRaises(exporter.ExportError):
            vibe.export(self.run_dir, out)


# The command line

class CliCase(Base):
    def aat(self, *args, cwd=None):
        return subprocess.run([sys.executable, str(HERE / "aat.py")] + [str(a) for a in args],
                              capture_output=True, cwd=str(cwd or self.tmp), timeout=300,
                              env=dict(os.environ, PYTHONDONTWRITEBYTECODE="1"))

    def json_of(self, *args):
        done = self.aat(*args, "--json")
        try:
            return done.returncode, json.loads(done.stdout), done.stderr.decode()
        except ValueError:
            self.fail("not JSON: %r %r" % (done.stdout, done.stderr))

    def test_start_answer_resume_amend_status_export(self):
        run = self.tmp / "run"
        code, doc, err = self.json_of("vibe", "start", "--project-root", self.project,
                                      "--run-dir", run, "--prompt", AMBIGUOUS_PROMPT,
                                      "--delegate", DELEGATE, "--plan-only")
        self.assertEqual(code, 0, err)
        self.assertEqual((doc["tool"], doc["state"], doc["ok"]),
                         ("aat vibe start", vibe.WAITING_FOR_INPUT, True))
        self.assertRegex(doc["runId"], vibe.RUN_ID)
        self.assertEqual(doc["runDir"], str(run.resolve()))
        question = doc["pendingQuestions"][0]["question_id"]
        done = self.aat("vibe", "answer", "--run-dir", run, "--question-id", question,
                        "--answer", "x", "--respondent", "worker:auto", "--role", "owner")
        self.assertEqual(done.returncode, 2)
        self.assertIn("answer refused", done.stderr.decode())
        answers = self.tmp / "answers.json"
        while True:
            code, doc, err = self.json_of("vibe", "status", "--run-dir", run)
            self.assertEqual(code, 0, err)
            blocking = [q for q in doc["pendingQuestions"] if q["blocking"]]
            if not blocking:
                break
            answers.write_text(json.dumps({"answers": [
                {"question_id": blocking[0]["question_id"],
                 "answer": "When the list is empty an empty state is shown"}]}),
                encoding="utf-8")
            code, doc, err = self.json_of("vibe", "answer", "--run-dir", run, "--answers-file",
                                          answers, "--respondent", DELEGATE, "--role",
                                          "delegated_architect")
            self.assertEqual(code, 0, err)
        code, doc, err = self.json_of("vibe", "resume", "--run-dir", run, "--project-root",
                                      self.project)
        self.assertEqual((code, doc["state"]), (0, vibe.PLANNED), err)
        self.assertTrue(doc["plan"]["current"])
        self.assertEqual(doc["traceability"]["problems"], [])
        code, doc, err = self.json_of("vibe", "amend", "--run-dir", run, "--add-requirement",
                                      "A person archives a habit")
        self.assertEqual(code, 0, err)
        self.assertTrue(doc["changed"])
        self.assertIn(doc["state"], (vibe.REPLAN_REQUIRED, vibe.WAITING_FOR_INPUT))
        self.assertEqual(doc["requirementRevision"], doc["planHistory"][0][
            "requirementRevision"] + 1)
        done = self.aat("vibe", "status", "--run-dir", run)
        self.assertEqual(done.returncode, 0)
        self.assertIn("Vibe Mode status: run VIBE-", done.stdout.decode())
        code, doc, err = self.json_of("vibe", "export", "--run-dir", run, "--out",
                                      self.tmp / "bundle", "--project-root", self.project)
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["manifest"]["verification"], "passed")

    def test_option_answers_from_the_command_line_resume_cleanly(self):
        run = self.tmp / "run"
        code, doc, err = self.json_of("vibe", "start", "--project-root", self.project,
                                      "--run-dir", run, "--prompt", OFFLINE_PROMPT,
                                      "--plan-only")
        self.assertEqual(code, 0, err)
        pending = {q["category"]: q["question_id"] for q in doc["pendingQuestions"]}
        offline, access = pending["offline_and_sync"], pending["accessibility_and_ui"]
        answers = self.tmp / "answers.json"
        for wrong in ({"question_id": offline, "option_id": "wcag-aa"},
                      {"question_id": offline, "answer": {"option_id": "nope"}}):
            answers.write_text(json.dumps([wrong]), encoding="utf-8")
            done = self.aat("vibe", "answer", "--run-dir", run, "--answers-file", answers,
                            "--respondent", OWNER, "--role", "owner")
            self.assertNotEqual(done.returncode, 0)
            self.assertIn("is not one of the question's options", done.stderr.decode())
        done = self.aat("vibe", "answer", "--run-dir", run, "--question-id", access,
                        "--option", "no-such-option", "--respondent", OWNER, "--role", "owner")
        self.assertNotEqual(done.returncode, 0)
        self.assertIn("option no-such-option", done.stderr.decode())
        answers.write_text(json.dumps([{"question_id": offline, "option_id": "queue-server-wins"}]),
                           encoding="utf-8")
        code, doc, err = self.json_of("vibe", "answer", "--run-dir", run, "--answers-file",
                                      answers, "--respondent", OWNER, "--role", "owner")
        self.assertEqual(code, 0, err)
        code, doc, err = self.json_of("vibe", "answer", "--run-dir", run, "--question-id",
                                      access, "--option", "wcag-aa", "--respondent", OWNER,
                                      "--role", "owner")
        self.assertEqual(code, 0, err)
        rest = [q["question_id"] for q in doc["pendingQuestions"] if q["blocking"]]
        answers.write_text(json.dumps([
            {"question_id": rest[0], "answer": {"option_id": None,
                                                "text": "When the title is empty an error "
                                                        "is shown"}}] + [
            {"question_id": q, "answer": "When the title is empty an error is shown"}
            for q in rest[1:]]), encoding="utf-8")
        code, doc, err = self.json_of("vibe", "answer", "--run-dir", run, "--answers-file",
                                      answers, "--respondent", OWNER, "--role", "owner")
        self.assertEqual(code, 0, err)
        code, doc, err = self.json_of("vibe", "resume", "--run-dir", run, "--project-root",
                                      self.project)
        self.assertEqual(code, 0, err)
        self.assertEqual(doc["state"], vibe.PLANNED, err)
        saved = vibe.load(run)["clarification"]
        self.assertEqual(clarification.question(saved, offline)["answer"],
                         {"option_id": "queue-server-wins",
                          "text": "Offline changes are queued; the server copy wins on conflict"})
        self.assertEqual(clarification.question(saved, access)["answer"],
                         {"option_id": "wcag-aa", "text": "WCAG 2.2 AA for every screen"})

    def test_external_delegates_whose_names_contain_toolkit_may_answer(self):
        # Issue 71: an outside delegate named "...-toolkit" registers and answers;
        # the toolkit itself is still refused with exit code 2.
        run = self.tmp / "run"
        refused = self.aat("vibe", "start", "--project-root", self.project, "--run-dir",
                           self.tmp / "refused", "--prompt", AMBIGUOUS_PROMPT,
                           "--delegate", "agent:toolkit", "--plan-only")
        self.assertEqual(refused.returncode, 2)
        self.assertIn("automated actor", refused.stderr.decode())
        self.assertFalse((self.tmp / "refused").exists())
        code, doc, err = self.json_of("vibe", "start", "--project-root", self.project,
                                      "--run-dir", run, "--prompt", AMBIGUOUS_PROMPT,
                                      "--delegate", "architect:android-toolkit",
                                      "--delegate", "reviewer:mobile-toolkit", "--plan-only")
        self.assertEqual(code, 0, err)
        question = [q for q in doc["pendingQuestions"] if q["blocking"]][0]["question_id"]
        state_file = run / vibe.STATE_FILE
        before = state_file.read_bytes()
        done = self.aat("vibe", "answer", "--run-dir", run, "--question-id", question,
                        "--answer", "x", "--respondent", "system:aat", "--role",
                        "delegated_architect")
        self.assertEqual(done.returncode, 2)
        self.assertIn("answer refused", done.stderr.decode())
        self.assertEqual(json.loads(state_file.read_bytes())["clarification"],
                         json.loads(before)["clarification"])
        for respondent in ("reviewer:mobile-toolkit", "architect:android-toolkit"):
            code, doc, err = self.json_of("vibe", "status", "--run-dir", run)
            blocking = [q for q in doc["pendingQuestions"] if q["blocking"]]
            if not blocking:
                break
            code, doc, err = self.json_of(
                "vibe", "answer", "--run-dir", run, "--question-id",
                blocking[0]["question_id"], "--answer",
                "When the list is empty an empty state is shown", "--respondent", respondent,
                "--role", "delegated_architect")
            self.assertEqual(code, 0, err)
            self.assertEqual(doc["answered"][blocking[0]["question_id"]],
                             {"by": respondent, "role": "delegated_architect"})

    def test_status_and_preview_write_nothing(self):
        run = self.tmp / "run"
        self.assertEqual(self.aat("vibe", "start", "--project-root", self.project, "--run-dir",
                                  run, "--brief", self.brief()).returncode, 0)
        before = {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()}
        for args in (("vibe", "status", "--run-dir", run),
                     ("vibe", "status", "--run-dir", run, "--json"),
                     ("vibe", "preview", "--project-root", self.project, "--brief",
                      self.brief()),
                     ("vibe", "preview", "--project-root", self.project, "--prompt",
                      AMBIGUOUS_PROMPT, "--format", "json")):
            with self.subTest(args=args):
                done = self.aat(*args)
                self.assertEqual(done.returncode, 0, done.stderr)
                self.assertEqual(done.stderr, b"")
        after = {p: p.read_bytes() for p in self.tmp.rglob("*") if p.is_file()}
        self.assertEqual(after, before)

    def test_refusals_exit_2_without_private_paths(self):
        hidden = self.tmp / "private-name"
        for args in (("vibe", "start", "--project-root", self.project, "--run-dir",
                      self.project / "inside", "--prompt", "Build a notes app"),
                     ("vibe", "status", "--run-dir", hidden),
                     ("vibe", "start", "--project-root", self.project, "--brief", hidden),
                     ("vibe", "answer", "--run-dir", hidden, "--respondent", OWNER, "--role",
                      "owner"),
                     ("vibe", "amend", "--run-dir", hidden, "--add-requirement", "x")):
            with self.subTest(args=args[:2]):
                done = self.aat(*args)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertNotIn("private-name", done.stderr.decode())
        self.assertEqual(self.aat("vibe").returncode, 2)
        self.assertEqual(self.aat("vibe", "start").returncode, 2)
        self.assertEqual(self.aat("vibe", "start", "--prompt", "x", "--brief", "y").returncode, 2)
        self.assertEqual(self.aat("vibe", "start", "--prompt", "x", "--execute",
                                  "--plan-only").returncode, 2)

    def test_the_claude_runtime_needs_live(self):
        run = self.tmp / "run"
        done = self.aat("vibe", "start", "--project-root", self.project, "--run-dir", run,
                        "--brief", self.brief(), "--execute", "--runtime", "claude")
        self.assertEqual(done.returncode, 2)
        self.assertIn("--live", done.stderr.decode())

    def test_an_os_error_names_the_run_directory_only_for_writing_actions(self):
        original = aat._vibe

        def fail(args):
            raise OSError("boom")

        aat._vibe = fail
        self.addCleanup(setattr, aat, "_vibe", original)
        for action, text in (("preview", "could not be read"), ("status", "could not be read"),
                             ("start", "could not be written"),
                             ("amend", "could not be written")):
            stderr = io.StringIO()
            with self.subTest(action=action), contextlib.redirect_stderr(stderr):
                code = aat.run_vibe(argparse.Namespace(vibe_action=action))
                self.assertEqual(code, 2)
                self.assertIn(text, stderr.getvalue())
                if action in ("preview", "status"):
                    self.assertNotIn("run directory", stderr.getvalue())

    def test_in_process_answer_file_forms(self):
        args = argparse.Namespace(answers_file=None, question_id="Q1", answer=None,
                                  option="opt", root=".")
        self.assertEqual(aat._vibe_answers(args), [{"question_id": "Q1",
                                                    "answer": {"option_id": "opt"}}])
        path = self.tmp / "a.json"
        path.write_text(json.dumps([{"question_id": "Q1", "option_id": "o", "text": "t"},
                                    {"question_id": "Q2", "answer": "free"}]), encoding="utf-8")
        args = argparse.Namespace(answers_file=str(path), question_id=None, answer=None,
                                  option=None)
        self.assertEqual(aat._vibe_answers(args), [
            {"question_id": "Q1", "answer": {"option_id": "o", "text": "t"}},
            {"question_id": "Q2", "answer": "free"}])
        for data in ([{"question_id": "Q1"}], [{"question_id": "Q1", "answer": "a",
                                                "option_id": "b"}], {"x": 1}):
            path.write_text(json.dumps(data), encoding="utf-8")
            with self.subTest(data=data), self.assertRaises(aat.InputError):
                aat._vibe_answers(args)

    def test_help_lists_every_action_and_option(self):
        parser = aat.build_parser()
        command = parser._subparsers._group_actions[0].choices["vibe"]
        actions = command._subparsers._group_actions[0].choices
        self.assertEqual(tuple(actions), aat.VIBE_ACTIONS)
        cli = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        guide = (ROOT / "docs" / "vibe-mode.md").read_text(encoding="utf-8")
        for name, sub in actions.items():
            with self.subTest(action=name):
                stdout = io.StringIO()
                with contextlib.redirect_stdout(stdout), self.assertRaises(SystemExit):
                    sub.parse_args(["--help"])
                text = stdout.getvalue()
                for action in sub._actions:
                    for option in action.option_strings:
                        self.assertIn(option, text)
                        self.assertRegex(cli, r"(?<![\w-])%s(?![\w-])" % re.escape(option))
                self.assertIn("aat vibe %s" % name, cli)
                self.assertIn("aat vibe %s" % name, guide)


class PluginCommandCase(unittest.TestCase):
    def test_the_plugin_command_pins_only_read_only_actions(self):
        text = (ROOT / "commands" / "vibe.md").read_text(encoding="utf-8")
        pinned = re.findall(r"Bash\(python3 \"\$\{CLAUDE_PLUGIN_ROOT\}/scripts/aat.py\" "
                            r"([a-z -]+) \*\)", text)
        self.assertEqual(pinned, ["vibe preview", "vibe status"])
        import security_audit
        for action in pinned:
            self.assertIn(action, security_audit.READ_ONLY_AAT)
        component = next(c for c in security_audit.build_permission_manifest(ROOT)["components"]
                         if c["id"] == "command:vibe")
        self.assertTrue(component["readOnly"])
        for command, allowed in (
                ('python3 "x/scripts/aat.py" vibe status --run-dir r', True),
                ('python3 "x/scripts/aat.py" vibe preview --prompt p', True),
                ('python3 "x/scripts/aat.py" vibe start --prompt p', False),
                ('python3 "x/scripts/aat.py" vibe answer --run-dir r', False),
                ('python3 "x/scripts/aat.py" vibe status --run-dir r; rm -rf x', False)):
            with self.subTest(command=command):
                decision = security_audit.check_permission_denial(
                    component, {"tool": "Bash", "command": command})
                self.assertEqual(decision["allowed"], allowed)

    def test_the_vibe_module_is_wiring(self):
        import boundaries
        self.assertEqual(boundaries.classify("vibe"), "wiring")
        source = (HERE / "vibe.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("vibe", source), [])
        self.assertNotRegex(source, r"\b(?:subprocess|socket|urllib)\b")


if __name__ == "__main__":
    unittest.main()
