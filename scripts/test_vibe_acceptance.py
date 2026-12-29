"""Integrated acceptance suite of Vibe Mode, business clarification, run recording and export.

Usage:
    python -m unittest scripts.test_vibe_acceptance

Fifteen scenarios exercise `scripts/vibe.py`, `scripts/clarification.py`,
`scripts/orchestrator.py`, `scripts/recorder.py` and `scripts/exporter.py`
together, end to end, on the same fixtures as `test_vibe`,
`test_clarification` and `test_orchestrator`: temporary projects, a temporary
git repository whose `gradlew` is a shell stub, the stub runtime and a fake
capability registry. Two further cases check the repository boundaries page
and the `references/` links of skills and packs, and two check the interactive
coordination path of the `orchestrate` skill (ORCH-05): its advisory steps
start no run, and its durable hand-off is one orchestrated run.

Everything is deterministic: no network, no live runtime session, no
Gradle, no device and no sleeping. Synthetic credentials are assembled at run
time so that the repository secret scan does not see them.
"""

import contextlib
import copy
import hashlib
import io
import json
import os
import re
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import checkpoint  # noqa: E402
import clarification as cl  # noqa: E402
import evidencecheck  # noqa: E402
import exporter  # noqa: E402
import inspect_project  # noqa: E402
import orchestrator as orch  # noqa: E402
import packets  # noqa: E402
import recorder  # noqa: E402
import redaction  # noqa: E402
import runtime as rt  # noqa: E402
import test_clarification as tc  # noqa: E402
import test_orchestrator as to  # noqa: E402
import test_specialist_workflows as tsw  # noqa: E402
import test_vibe as tv  # noqa: E402
import vibe  # noqa: E402

# The toolkit's own capability binder, as aat vibe builds it.
BINDER = to.BINDER

NOW = tv.NOW
OWNER = tv.OWNER
DELEGATE = tv.DELEGATE
GOOD_SHA = "c" * 40

# A brief with one gap a reader can see only from its meaning: accounts and
# offline sync are named, the rules that govern them are not, and no vague
# word such as "etc", "maybe" or "fast" appears.
SEMANTIC_GAP_PROMPT = """Build a grocery app where households share a shopping list.
- People sign in to their account and see their lists
  - When the list is empty an empty state is shown
- The list works offline and syncs across devices
  - When an item is added it appears at the top of the list
Out of scope: payments."""
VAGUE_WORDS = re.compile(r"\b(?:etc|maybe|probably|fast|easy|simple|nice|some|various|tbd|"
                         r"somehow|appropriate|user-friendly)\b", re.I)
CONFLICTING_BRIEF = {
    "title": "Recipes",
    "requirements": [
        {"text": "Visitors browse recipes anonymously without an account",
         "acceptance_criteria": ["If the network fails, the last copy is shown"]},
        {"text": "An authenticated account is required for all actions",
         "acceptance_criteria": ["Signing in with a passkey opens the recipe list"]}],
    "out_of_scope": ["Meal planning"],
    "decisions": [{"category": "accessibility_and_ui", "text": "Screens meet WCAG 2.2 AA."}],
}
# Synthetic private values, assembled so that no literal credential is in the file.
PRIVATE_USER = "casedev" + "-private"
PRIVATE_EMAIL = PRIVATE_USER + "@example.com"
TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"
AWS_KEY = "AK" + "IA" + "QRSTUVWXYZABCDEF"
REMOTE_TARGETS = ("https://example.invalid/upload", "http://example.invalid/x",
                  "s3://bucket/vibe-run", "ftp://example.invalid/drop",
                  "file:///srv/public", "publisher@example.invalid:exports",
                  "//fileserver/share/run", "backup-host:exports",
                  " https://example.invalid/out", "s3:bucket")
REFERENCE_LINK = re.compile(r"\]\(((?:\.\./)*(?:[\w.-]+/)*references/[^)\s#]+\.md)(?:#[^)]*)?\)")
BARE_REFERENCE = re.compile(r"(?<![\w/.(-])(references/[\w./-]+\.md)")


def cli(*args, cwd=None):
    """`aat` in a child process, as a user runs it, with no live runtime and no network."""
    env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
    env.pop("CI", None)
    return subprocess.run([sys.executable, str(HERE / "aat.py")] + [str(a) for a in args],
                          capture_output=True, cwd=str(cwd or ROOT), timeout=300, env=env)


def in_process(*args):
    """`aat.main` in this process: `(exit code, stdout, stderr)`."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = aat.main([str(a) for a in args])
    return code, out.getvalue(), err.getvalue()


def answer_all(case, state, text="When the list is empty an empty state is shown",
               respondent=OWNER, role="owner"):
    """Answer every open blocking question, one by one, as an authorized respondent."""
    while cl.waiting_for_input(state["clarification"]):
        question = [q for q in vibe.pending_questions(state["clarification"])
                    if q["blocking"]][0]
        state = case.answer(question["question_id"], text, respondent, role)
    return state


def orchestrator_recording(run_dir, run_id):
    store = checkpoint.RunStore(Path(run_dir) / vibe.ORCHESTRATOR_DIR)
    return store.run_dir(run_id) / recorder.DIRECTORY


class ScopedRunBase(to.Base):
    """Two orchestrated tasks on a temporary git repository, with a business scope.

    The same fixture as `test_clarification.OrchestratedCase`, without its tests.
    """

    SCRIPT = {"T1:implementer": to.edit("app/src/main/A.kt", "a2\n"),
              "T2:implementer": to.edit("app/src/main/B.kt", "b2\n")}

    def tasks(self):
        return to.task("T1", ["app/src/main/A.kt"]), to.task("T2", ["app/src/main/B.kt"])

    def start(self, scope, stub=None, **kwargs):
        stub = stub or rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub)
        state = engine.start(self.repo, self.plan(*self.tasks()), "quick", {"concurrency": 1},
                             clarification={"scope": scope, "respondents": tc.RESPONDENTS},
                             **kwargs)
        return state, stub, engine

    def answers(self, state, role=("owner", tc.OWNER)):
        book = state["clarification"]
        return [tc.answer_for(book, q, role[1], role[0]) for q in cl.open_questions(book, True)]


class VibeBase(tv.Base):
    """A greenfield project directory and a run directory outside it."""

    def status(self):
        return vibe.status(self.run_dir)

    def refused(self, event_type="clarification_answer_refused"):
        return [e for e in self.events() if e["event_type"] == event_type]


class ProjectVibeBase(tv.ProjectBase):
    """A git repository shaped like an Android project, with the stub gradlew."""

    def refused(self, event_type="clarification_answer_refused"):
        return [e for e in self.events() if e["event_type"] == event_type]


# 1. Complete scope: no unnecessary questions

class CompleteScopeScenario(VibeBase):
    def test_an_unambiguous_brief_is_planned_without_waiting_for_input(self):
        state = self.start()
        self.assertEqual(state["state"], vibe.PLANNED, state["stopReason"])
        self.assertEqual(state["stopReason"], "")
        self.assertEqual(state["clarification"]["questions"], [])
        self.assertFalse(cl.waiting_for_input(state["clarification"]))
        self.assertTrue(vibe.plan_is_current(state))
        self.assertEqual(state["traceability"]["problems"], [])
        types = self.event_types()
        self.assertNotIn("clarification_asked", types)
        transitions = [e["payload"]["label"] for e in self.events()
                       if e["event_type"] == "run_transition"]
        self.assertNotIn(vibe.WAITING_FOR_INPUT, transitions)
        self.assertIn("planned", transitions)
        self.assertEqual(self.status()["pendingQuestions"], [])

    def test_preview_of_the_same_brief_asks_nothing_and_writes_nothing(self):
        brief = self.brief()
        before = sorted(str(p) for p in self.tmp.rglob("*"))
        state = vibe.preview(root=self.project, mode="new", brief=brief,
                             selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        self.assertEqual(vibe.pending_questions(state["clarification"]), [])
        self.assertEqual(sorted(str(p) for p in self.tmp.rglob("*")), before)


# 2. Incomplete scope: a durable, blocking wait

class IncompleteScopeScenario(VibeBase):
    def test_a_semantic_gap_with_no_vague_word_blocks_planning(self):
        self.assertIsNone(VAGUE_WORDS.search(SEMANTIC_GAP_PROMPT))
        state = self.start(prompt=SEMANTIC_GAP_PROMPT)
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        blocking = cl.open_questions(state["clarification"], blocking_only=True)
        self.assertTrue(blocking)
        categories = {q["category"] for q in blocking}
        self.assertLessEqual({"authentication_and_authorization", "offline_and_sync"},
                             categories)
        self.assertTrue(all(q["source_of_ambiguity"] == "missing_requirement" for q in blocking))
        self.assertIsNone(state["plan"])
        self.assertFalse((self.run_dir / vibe.PLAN_FILE).exists())
        self.assertFalse((self.run_dir / vibe.ORCHESTRATOR_DIR).exists())

    def test_planning_and_execution_stay_blocked(self):
        self.start(prompt=SEMANTIC_GAP_PROMPT)
        runner = tv.FakeRunner([{"state": orch.COMPLETED, "stopReason": ""}])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, selector=self.selector,
                            now=NOW)
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        self.assertIsNone(state["plan"])
        self.assertEqual(runner.calls, [])
        with self.assertRaises(vibe.VibeError) as caught:
            vibe._execute(self.run_dir, state, vibe._Recording(self.run_dir, state, False),
                          root=self.project, runtime_impl=None,
                          runner_factory=lambda store: runner)
        self.assertIn("blocking clarification questions are open", str(caught.exception))
        self.assertEqual(runner.calls, [])


# 3. Conflicting rules: implementation is blocked

class ConflictingRulesScenario(VibeBase):
    def test_contradictory_rules_raise_a_blocking_conflict(self):
        state = self.start(brief=self.brief(CONFLICTING_BRIEF))
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        conflicts = [q for q in state["clarification"]["questions"]
                     if q["source_of_ambiguity"] == "conflicting_requirement"]
        self.assertEqual(len(conflicts), 1)
        self.assertTrue(conflicts[0]["blocking"])
        self.assertEqual(conflicts[0]["status"], cl.OPEN)
        self.assertEqual(len(conflicts[0]["requirement_ids"]), 2)

    def test_no_implementation_is_dispatched_until_the_owner_decides(self):
        self.start(brief=self.brief(CONFLICTING_BRIEF))
        runner = tv.FakeRunner([{"state": orch.COMPLETED, "stopReason": ""}])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, now=NOW)
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        self.assertEqual(runner.calls, [])
        state = answer_all(self, state, "Browsing is anonymous; saving a recipe needs an "
                                        "account")
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, selector=self.selector,
                            now=NOW)
        self.assertEqual(len(runner.calls), 1)
        self.assertEqual(state["state"], vibe.COMPLETED)

    def test_the_orchestrator_blocks_dispatch_of_conflicting_scope(self):
        ledger = cl.open_ledger("ORC-0123456789ab", tc.conflicting_scope(), tc.RESPONDENTS,
                                now=NOW)
        self.assertTrue(cl.waiting_for_input(ledger))
        with self.assertRaises(cl.ClarificationBlocked):
            cl.assert_dispatchable(ledger, "T1")


# 4. Mid-coding ambiguity halts the affected tasks

class MidCodingAmbiguityScenario(ScopedRunBase):
    def test_a_question_raised_mid_run_halts_its_task_and_waits_for_input(self):
        def before(request):
            if request["taskId"] == "T1" and request["role"] == "implementer":
                self.store.request(request["runId"], "pause")
        inner = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(to.Recording(inner, before=before))
        state = engine.start(self.repo, self.plan(*self.tasks()), "quick", {"concurrency": 1},
                             clarification={"scope": tc.complete_scope(),
                                            "respondents": tc.RESPONDENTS})
        self.assertEqual(state["state"], orch.PAUSED)
        self.assertEqual(state["tasks"]["T1"]["status"], orch.T_ACCEPTED)
        self.assertEqual(state["tasks"]["T2"]["status"], orch.T_QUEUED)
        run_id = state["runId"]
        # Coding of T1 showed that the offline rule of T2's story is not stated.
        revised = engine.revise_requirements(self.repo, run_id, tc.offline_gap_scope())
        blocking = cl.open_questions(revised["clarification"], blocking_only=True)
        self.assertEqual([q["affected_tasks"] for q in blocking], [["T2"]])
        self.assertEqual(revised["tasks"]["T1"]["status"], orch.T_ACCEPTED)
        self.assertFalse(revised["tasks"]["T1"].get("requirementStale"))
        halted = self.orchestrator(inner).resume(self.repo, run_id)
        self.assertEqual(halted["state"], orch.WAITING_FOR_INPUT)
        self.assertEqual(halted["tasks"]["T2"]["status"], orch.T_QUEUED)
        self.assertIn("waiting for input", halted["stopReason"])
        self.assertEqual(self.implementer_calls(inner, "T2"), [])
        answered = engine.answer(self.repo, run_id, [
            tc.answer_for(halted["clarification"], q, tc.DELEGATE, "delegated_architect")
            for q in cl.open_questions(halted["clarification"], True)])
        done = self.orchestrator(inner).resume(self.repo, answered["runId"])
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        self.assertEqual(len(self.implementer_calls(inner, "T1")), 1)
        self.assertEqual(len(self.implementer_calls(inner, "T2")), 1)


class MidRunVibeAmendmentScenario(VibeBase):
    def test_an_ambiguous_change_during_execution_supersedes_it_and_waits(self):
        self.start()
        runner = tv.FakeRunner([{"state": orch.PAUSED, "stopReason": "paused"}])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, now=NOW)
        self.assertEqual(state["state"], vibe.RUNNING)
        run_id = state["execution"]["orchestratorRunId"]
        state, changed = vibe.amend(self.run_dir, add=["People sign in to their account"],
                                    now=NOW)
        self.assertTrue(changed)
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        self.assertTrue(state["execution"]["superseded"])
        self.assertEqual(state["planHistory"][-1]["supersededOrchestratorRun"], run_id)
        self.assertIsNone(state["plan"])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, now=NOW)
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        self.assertEqual(len(runner.calls), 1)


# 5. Unanswered questions survive a restart

class RestartScenario(VibeBase):
    def test_open_questions_revision_and_wait_are_reloaded_from_disk(self):
        state = self.start(prompt=SEMANTIC_GAP_PROMPT)
        expected = sorted(q["question_id"] for q in
                          cl.open_questions(state["clarification"], blocking_only=True))
        revision = state["clarification"]["requirementRevision"]
        digest = state["clarification"]["requirementDigest"]
        # A new process reads only the run directory.
        raw = json.loads((self.run_dir / vibe.STATE_FILE).read_text(encoding="utf-8"))
        self.assertEqual(checkpoint.check_seal(raw), [])
        loaded = vibe.load(self.run_dir)
        self.assertEqual(loaded["state"], vibe.WAITING_FOR_INPUT)
        self.assertEqual(sorted(q["question_id"] for q in
                                cl.open_questions(loaded["clarification"], True)), expected)
        self.assertEqual(loaded["clarification"]["requirementRevision"], revision)
        self.assertEqual(loaded["clarification"]["requirementDigest"], digest)
        self.assertEqual(json.loads((self.run_dir / vibe.REQUIREMENTS_FILE)
                                    .read_text(encoding="utf-8"))["requirementRevision"],
                         revision)
        status = self.status()
        self.assertEqual(status["pendingBlocking"], len(expected))
        resumed = vibe.resume(self.run_dir, root=self.project, now=NOW)
        self.assertEqual(resumed["state"], vibe.WAITING_FOR_INPUT)
        self.assertEqual(sorted(q["question_id"] for q in
                                cl.open_questions(resumed["clarification"], True)), expected)
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])


class OrchestratorRestartScenario(ScopedRunBase):
    def test_the_checkpoint_keeps_the_wait_across_processes(self):
        state, stub, _ = self.start(tc.incomplete_scope())
        self.assertEqual(state["state"], orch.WAITING_FOR_INPUT)
        store = checkpoint.RunStore(self.tmp / "store")
        saved = store.load(state["runId"])
        self.assertEqual(saved["state"], orch.WAITING_FOR_INPUT)
        self.assertEqual(saved["clarification"]["requirementRevision"],
                         state["clarification"]["requirementRevision"])
        self.assertEqual(checkpoint.waiting_for_input(saved),
                         sorted(q["question_id"] for q in
                                cl.open_questions(state["clarification"], True)))
        again = rt.StubRuntime(self.SCRIPT)
        resumed = orch.Orchestrator(store, again).resume(self.repo, state["runId"])
        self.assertEqual(resumed["state"], orch.WAITING_FOR_INPUT)
        self.assertEqual(again.calls, [])
        self.assertEqual(stub.calls, [])


# 6. A confirmed answer resumes the work

class ConfirmedAnswerScenario(VibeBase):
    def test_owner_and_delegate_answers_are_attributed_and_resume_planning(self):
        state = self.start(prompt=SEMANTIC_GAP_PROMPT, delegates=[DELEGATE])
        blocking = [q for q in vibe.pending_questions(state["clarification"]) if q["blocking"]]
        self.assertGreaterEqual(len(blocking), 2)
        first = blocking[0]
        state = self.answer(first["question_id"], "When no habit exists an empty state is "
                                                  "shown", DELEGATE, "delegated_architect")
        state = answer_all(self, state, "Owner decision: the rule stated by the owner")
        self.assertEqual(state["state"], vibe.WAITING_FOR_INPUT)
        self.assertFalse(cl.waiting_for_input(state["clarification"]))
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        answered = self.status()["answered"]
        self.assertEqual(answered[first["question_id"]],
                         {"by": DELEGATE, "role": "delegated_architect"})
        for ident in (q["question_id"] for q in blocking[1:]):
            self.assertEqual(answered[ident], {"by": OWNER, "role": "owner"})
        events = [e for e in self.events() if e["event_type"] == "clarification_answered"]
        self.assertEqual({(e["actor"], e["payload"]["respondent_role"]) for e in events},
                         {(DELEGATE, "delegated_architect"), (OWNER, "owner")})
        runner = tv.FakeRunner([{"state": orch.COMPLETED, "stopReason": ""}])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED)
        _, plan, _, config = runner.calls[0]
        decisions = [d["text"] for d in config["scope"]["decisions"]]
        self.assertIn("When no habit exists an empty state is shown", decisions)


# 7. A changed answer or amendment invalidates stale evidence

class AmendmentScenario(VibeBase):
    def test_an_amendment_bumps_the_revision_keeps_ids_and_archives_the_plan(self):
        state = self.start()
        old_plan = state["plan"]
        old = cl.binding(state["clarification"])
        old_ids = [r["id"] for r in state["requirements"]["requirements"]]
        state, changed = vibe.amend(self.run_dir, add=["A person pins a note to the top of "
                                                       "the list"], now=NOW)
        self.assertTrue(changed)
        new = cl.binding(state["clarification"])
        self.assertEqual(new["requirementRevision"], old["requirementRevision"] + 1)
        self.assertNotEqual(new["requirementDigest"], old["requirementDigest"])
        self.assertEqual(state["requirements"]["requirementDigest"], new["requirementDigest"])
        ids = [r["id"] for r in state["requirements"]["requirements"]]
        self.assertEqual(ids[:len(old_ids)], old_ids)
        self.assertEqual(len(ids), len(old_ids) + 1)
        self.assertTrue(all(re.match(r"^REQ-\d{3}$", i) for i in ids))
        self.assertIn(state["state"], (vibe.REPLAN_REQUIRED, vibe.WAITING_FOR_INPUT))
        self.assertIsNone(state["plan"])
        archived = self.run_dir / vibe.STALE_DIR / ("r%d.%s" % (old_plan["planRevision"],
                                                                vibe.PLAN_FILE))
        self.assertEqual(json.loads(archived.read_text(encoding="utf-8")), old_plan)
        self.assertIn("plan_invalidated", self.event_types())
        if state["state"] == vibe.REPLAN_REQUIRED:
            self.assertIn("aat vibe resume", state["stopReason"])

    def test_packets_and_evidence_of_the_old_revision_are_rejected(self):
        state = self.start()
        book = state["clarification"]
        old = cl.binding(book)
        task_id = state["plan"]["tasks"][0]["id"]
        packet = packets.build({"id": task_id, "allowedPaths": ["app/"]}, "P", [],
                               requirement=old)
        record = cl.bind_evidence(tc.evidence("REQ-001-AC1"), book)
        self.assertEqual(evidencecheck.acceptance_problems(record, tc.GOOD_SHA, old), [])
        state, _ = vibe.amend(self.run_dir, add=["A person pins a note"], now=NOW)
        book = state["clarification"]
        current = cl.binding(book)
        self.assertTrue(cl.packet_problems(packet, book))
        self.assertTrue(cl.dispatch_problems(book, task_id, packet))
        problems = evidencecheck.acceptance_problems(record, tc.GOOD_SHA, current)
        self.assertTrue(any("stale" in p for p in problems), problems)
        self.assertTrue(cl.verification_problems(book, [record]))

    def test_a_changed_answer_supersedes_the_earlier_one_and_replans(self):
        state = self.start(prompt=tv.AMBIGUOUS_PROMPT)
        state = answer_all(self, state)
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["state"], vibe.PLANNED)
        before = cl.binding(state["clarification"])
        answered = [q for q in state["clarification"]["questions"]
                    if q["status"] == cl.ANSWERED]
        state = self.answer(answered[0]["question_id"], "A different owner decision")
        self.assertEqual(state["state"], vibe.REPLAN_REQUIRED)
        self.assertEqual(state["clarification"]["requirementRevision"],
                         before["requirementRevision"] + 1)
        self.assertIsNone(state["plan"])
        history = [h["event"] for h in state["clarification"]["history"]
                   if h.get("questionId") == answered[0]["question_id"]]
        self.assertGreaterEqual(history.count("answered"), 2)
        state = vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)
        self.assertEqual(state["plan"]["requirementRevision"],
                         state["clarification"]["requirementRevision"])


class OrchestratedAmendmentScenario(ScopedRunBase):
    def test_accepted_work_and_approval_of_a_changed_requirement_are_invalidated(self):
        state, _, engine = self.start(tc.complete_scope(), require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL)
        digest = state["final"]["patchSha256"]
        scope = tc.complete_scope()
        scope["epics"][0]["stories"][0]["acceptance_criteria"][0]["text"] = (
            "When a member adds an item, every member sees it at the bottom of the list.")
        revised = engine.revise_requirements(self.repo, state["runId"], scope)
        self.assertEqual(revised["state"], orch.REPLAN_REQUIRED)
        self.assertTrue(revised["tasks"]["T1"]["requirementStale"])
        self.assertTrue(revised["final"]["requirementStale"])
        with self.assertRaises(orch.OrchestratorError):
            engine.approve(self.repo, state["runId"], digest)


# 8. Workers cannot bypass an unresolved clarification

class NoBypassScenario(VibeBase):
    def test_automated_and_unauthorized_answers_are_refused_and_recorded(self):
        state = self.start(prompt=SEMANTIC_GAP_PROMPT, delegates=[DELEGATE])
        ident = cl.open_questions(state["clarification"], True)[0]["question_id"]
        before = cl.binding(state["clarification"])
        attempts = (("worker:implementer", "owner"), ("agent:android-developer", "owner"),
                    ("orchestrator:main", "delegated_architect"), ("toolkit:vibe", "owner"),
                    ("vibe:main", "owner"), ("owner:automation", "owner"),
                    ("architect:unlisted", "delegated_architect"), (DELEGATE, "owner"),
                    (OWNER, "delegated_architect"))
        for respondent, role in attempts:
            with self.subTest(respondent=respondent, role=role):
                with self.assertRaises(vibe.VibeError) as caught:
                    self.answer(ident, "A rule chosen without the owner", respondent, role)
                self.assertIn("answer refused", str(caught.exception))
        after = vibe.load(self.run_dir)
        self.assertEqual(cl.binding(after["clarification"]), before)
        self.assertEqual(after["state"], vibe.WAITING_FOR_INPUT)
        self.assertEqual(cl.question(after["clarification"], ident)["status"], cl.OPEN)
        refused = self.refused()
        self.assertEqual(len(refused), len(attempts))
        self.assertTrue(all(e["status"] == "refused" for e in refused))

    def test_a_recommended_option_never_answers(self):
        state = self.start(prompt=SEMANTIC_GAP_PROMPT)
        for question in cl.open_questions(state["clarification"]):
            self.assertIsNone(question.get("answer"))
            self.assertIsNone(question.get("answered_by"))


class NoBypassOrchestratorScenario(ScopedRunBase):
    def test_dispatch_is_refused_while_a_blocking_question_is_open(self):
        state, stub, engine = self.start(tc.incomplete_scope())
        self.assertEqual(stub.calls, [])
        plan_task = state["plan"]["tasks"][0]
        with self.assertRaises(orch.OrchestratorError) as raised:
            engine._dispatch(state, None, None, plan_task, rt.WORKFLOWS["feature"])
        self.assertIn("waits for the answer", str(raised.exception))
        with self.assertRaises(cl.ClarificationBlocked):
            cl.assert_dispatchable(state["clarification"], plan_task["id"])
        with self.assertRaises(orch.OrchestratorError):
            engine.answer(self.repo, state["runId"],
                          self.answers(state, ("owner", "worker:implementer")))
        kinds = [e["kind"] for e in self.store.events(state["runId"])]
        self.assertIn("answer-refused", kinds)
        events = recorder.load_recording(self.store.run_dir(state["runId"])
                                         / recorder.DIRECTORY)["events"]
        self.assertIn("clarification_answer_refused", [e["event_type"] for e in events])


# 9. Multi-epic dependency execution, greenfield and brownfield

class GreenfieldMultiEpicScenario(VibeBase):
    def test_epics_are_planned_and_handed_over_in_topological_order(self):
        state = self.start(preset="standard")
        plan = state["plan"]
        order = plan["epicOrder"]
        self.assertEqual(order[0], "EPIC-001")
        self.assertLess(order.index("EPIC-010"), order.index("EPIC-020"))
        self.assertEqual(vibe.order_epics([{"id": e["id"], "dependsOn": e["dependsOn"]}
                                           for e in plan["epics"]]), order)
        runner = tv.FakeRunner([{"state": orch.COMPLETED, "stopReason": ""}])
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: runner, now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED)
        _, handed, mode, _ = runner.calls[0]
        self.assertEqual((handed["workflow"], mode), ("start-app", "standard"))
        epic_of = {t["id"]: t["epicId"] for t in plan["tasks"]}
        position = {e: i for i, e in enumerate(order)}
        for task in handed["tasks"]:
            for dep in task["dependencies"]:
                self.assertLessEqual(position[epic_of[dep]], position[epic_of[task["id"]]])
        self.assertTrue(all(e["status"] == "done" for e in vibe.epic_progress(state)))

    def test_cyclic_epic_graphs_are_refused(self):
        brief = copy.deepcopy(tv.CLEAN_BRIEF)
        brief["epics"][0]["depends_on"] = ["EPIC-020"]
        with self.assertRaises(vibe.VibeError) as caught:
            self.start(brief=self.brief(brief))
        self.assertIn("cycle", str(caught.exception))
        self.assertFalse((self.run_dir / vibe.STATE_FILE).exists())

    def test_capabilities_come_from_the_registry(self):
        state = self.start()
        self.assertTrue(self.registry.queries)
        for task in state["plan"]["tasks"]:
            self.assertEqual([c["kind"] for c in task["capabilities"]], ["skill", "agent"])
        real = vibe.CapabilitySelector()
        self.assertIsNone(real.problem)
        chosen = real.select("A person creates a note on a compose screen")
        skills = {p.name for p in (ROOT / ".claude" / "skills").iterdir()}
        agents = {p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")}
        self.assertIn(chosen[0]["name"], skills)
        self.assertIn(chosen[1]["name"], agents)

    def test_uncovered_requirements_and_orphan_tasks_block_execution(self):
        state = self.start()
        self.assertEqual(vibe.traceability_problems(state["traceability"], state["plan"]), [])
        plan = copy.deepcopy(state["plan"])
        plan["tasks"].append(dict(plan["tasks"][-1], id="TASK-999", storyId="STORY-999"))
        self.assertIn("task TASK-999 is an orphan: no story links it to a requirement",
                      vibe.traceability_problems(state["traceability"], plan))
        uncovered = copy.deepcopy(state)
        for task in uncovered["plan"]["tasks"]:
            task["checks"] = []
        uncovered["traceability"] = vibe.build_traceability(uncovered["plan"],
                                                            uncovered["requirements"])
        self.assertTrue(any(p.startswith("requirement REQ-")
                            for p in uncovered["traceability"]["problems"]))
        problems = vibe._execution_problems(uncovered, self.project)
        self.assertTrue(problems)


class BrownfieldMultiEpicScenario(ProjectVibeBase):
    def test_a_multi_epic_brief_runs_through_the_real_orchestrator_in_order(self):
        state = self.start(mode="existing", preset="quick")
        self.assertEqual(state["profile"]["module"]["path"], ":app")
        plan = state["plan"]
        stub = rt.StubRuntime(self.script(plan))
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=lambda store: orch.Orchestrator(
                                store, stub, inspector=inspect_project.inspect,
                                verify_timeout=60, binder=BINDER), now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED, state["stopReason"])
        epic_of = {t["id"]: t["epicId"] for t in plan["tasks"]}
        position = {e: i for i, e in enumerate(plan["epicOrder"])}
        started = [position[epic_of[c[0]]] for c in stub.calls if c[1] == "implementer"]
        self.assertEqual(len(set(started)), len(plan["epicOrder"]))
        self.assertEqual(started, sorted(started))
        self.assertEqual(to.git(self.project, "status", "--porcelain"), "")


# 10. Failures are visible in the record

class VisibleFailureScenario(ProjectVibeBase):
    def test_a_failed_task_and_its_verification_are_recorded(self):
        self.start(mode="existing", preset="quick")
        plan = vibe.load(self.run_dir)["plan"]
        script = self.script(plan)
        script[plan["tasks"][0]["id"] + ":implementer"] = {
            "edits": [{"path": "app/src/main/A.kt", "content": "FAIL\n"}]}
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory(script), now=NOW)
        self.assertEqual(state["state"], vibe.FAILED)
        events = self.events()
        finished = [e for e in events if e["event_type"] == "run_finished"]
        self.assertEqual([e["status"] for e in finished], [vibe.FAILED])
        progress = [e for e in events if e["event_type"] == "orchestration_progress"]
        self.assertEqual(progress[-1]["status"], orch.FAILED)
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])
        inner = orchestrator_recording(self.run_dir, state["execution"]["orchestratorRunId"])
        self.assertEqual(recorder.verify_recording(inner), [])
        data = recorder.load_recording(inner)
        failed = [e for e in data["events"] if e["status"] == "failed"]
        self.assertTrue(any(e["event_type"] == "verification_run" for e in failed), failed)
        self.assertTrue(data["streams"]["issues-raised.jsonl"])
        summary = json.loads((inner / recorder.SUMMARY).read_text(encoding="utf-8"))
        self.assertEqual(summary["final_status"], orch.FAILED)

    def test_refusals_are_recorded_and_never_dropped(self):
        state = self.start(prompt=SEMANTIC_GAP_PROMPT)
        ident = cl.open_questions(state["clarification"], True)[0]["question_id"]
        for respondent in ("worker:implementer", "system:auto"):
            with self.assertRaises(vibe.VibeError):
                self.answer(ident, "x", respondent, "owner")
        self.assertEqual(len(self.refused()), 2)
        with self.assertRaises(exporter.ExportError):
            vibe.export(self.run_dir, REMOTE_TARGETS[0])
        refused = [e for e in self.refused("export_written") if e["status"] == "refused"]
        self.assertEqual(len(refused), 1)
        self.assertIn("remote", refused[0]["payload"]["reason"])
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])


# 11. Resume without duplicating accepted work

class ResumeScenario(ProjectVibeBase):
    def test_an_interrupted_execution_resumes_the_same_orchestrated_run(self):
        self.start(mode="existing", preset="quick")
        plan = vibe.load(self.run_dir)["plan"]
        first = plan["tasks"][0]["id"]

        def crash(name):
            if name == "accepted:%s" % first:
                raise to.Crash()
        stub = rt.StubRuntime(self.script(plan))
        with self.assertRaises(to.Crash):
            vibe.resume(self.run_dir, root=self.project, execute=True,
                        runner_factory=lambda store: orch.Orchestrator(
                            store, stub, inspector=inspect_project.inspect,
                            verify_timeout=60, hook=crash,
                            binder=BINDER), now=NOW)
        self.assertEqual(vibe.load(self.run_dir)["state"], vibe.PLANNED)
        again = rt.StubRuntime(self.script(plan))
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory_for(again), now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED, state["stopReason"])
        store = checkpoint.RunStore(self.run_dir / vibe.ORCHESTRATOR_DIR)
        self.assertEqual(store.list_runs(), [state["execution"]["orchestratorRunId"]])
        self.assertEqual(state["execution"]["orchestratorRunId"],
                         vibe.orchestrator_run_id(state))
        self.assertEqual([c for c in again.calls if c[0] == first and c[1] == "implementer"],
                         [])
        total = [c for c in stub.calls + again.calls if c[1] == "implementer"]
        self.assertEqual(len(total), len({c[0] for c in total}))
        resumed = [e for e in self.events() if e["event_type"] == "orchestration_progress"
                   and e["status"] == "resumed"]
        self.assertEqual(len(resumed), 1)
        self.assertEqual(recorder.verify_recording(self.run_dir / recorder.DIRECTORY), [])

    def test_a_paused_execution_continues_without_repeating_accepted_tasks(self):
        self.start(mode="existing", preset="quick")
        plan = vibe.load(self.run_dir)["plan"]
        first = plan["tasks"][0]["id"]
        inner = rt.StubRuntime(self.script(plan))
        holder = {}

        def before(request):
            if request["taskId"] == first and request["role"] == "implementer":
                holder["store"].request(request["runId"], "pause")

        def make(store):
            holder["store"] = store
            return orch.Orchestrator(store, to.Recording(inner, before=before),
                                     inspector=inspect_project.inspect, verify_timeout=60,
                                     binder=BINDER)
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=make, now=NOW)
        self.assertEqual(state["state"], vibe.RUNNING)
        self.assertEqual(state["execution"]["orchestratorState"], orch.PAUSED)
        self.assertEqual(state["execution"]["tasks"][first], orch.T_ACCEPTED)
        state = vibe.resume(self.run_dir, root=self.project, execute=True,
                            runner_factory=self.factory_for(inner), now=NOW)
        self.assertEqual(state["state"], vibe.COMPLETED, state["stopReason"])
        calls = [c for c in inner.calls if c[1] == "implementer"]
        self.assertEqual(len(calls), len(plan["tasks"]))
        self.assertEqual(len(calls), len({c[0] for c in calls}))
        ids = [e["event_id"] for e in self.events()]
        self.assertEqual(len(ids), len(set(ids)))

    def factory_for(self, stub):
        return lambda store: orch.Orchestrator(store, stub, inspector=inspect_project.inspect,
                                               verify_timeout=60, binder=BINDER)


# 12. Secrets are excluded; the export fails closed

class SecretExclusionScenario(VibeBase):
    PRIVATE = (PRIVATE_USER, PRIVATE_EMAIL, TOKEN, AWS_KEY)

    def flow(self):
        state = self.start(prompt=tv.AMBIGUOUS_PROMPT)
        state = answer_all(self, state, "When the list is empty an empty state is shown; "
                                        "questions go to %s, build key %s %s"
                           % (PRIVATE_EMAIL, TOKEN, AWS_KEY))
        vibe.resume(self.run_dir, root=self.project, selector=self.selector, now=NOW)

    def test_the_private_recording_never_holds_a_credential(self):
        self.flow()
        text = "".join(p.read_text(encoding="utf-8")
                       for p in (self.run_dir / recorder.DIRECTORY).glob("*.jsonl"))
        self.assertNotIn(TOKEN, text)
        self.assertNotIn(AWS_KEY, text)

    def test_the_bundle_is_redacted_checksummed_and_verified(self):
        self.flow()
        out = self.tmp / "public-export"
        manifest = vibe.export(self.run_dir, out, usernames=[PRIVATE_USER],
                               private_values=[str(self.project.resolve())])
        self.assertEqual(manifest["verification"], "passed")
        self.assertEqual(manifest["network"], "none")
        names = sorted(p.name for p in out.iterdir())
        self.assertEqual(names, sorted(exporter.BUNDLE_FILES + (exporter.MANIFEST,)))
        for required in ("case-study-summary.md", "redaction-report.json",
                         "export-manifest.json", "events.jsonl"):
            self.assertIn(required, names)
        for entry in manifest["files"]:
            data = (out / entry["name"]).read_bytes()
            self.assertEqual(hashlib.sha256(data).hexdigest(), entry["sha256"])
            self.assertEqual(len(data), entry["bytes"])
        bundle = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
        for value in self.PRIVATE + (str(self.tmp), str(self.run_dir.resolve())):
            self.assertNotIn(value, bundle)
        self.assertIn("[REDACTED:", bundle)
        report = json.loads((out / exporter.REPORT).read_text(encoding="utf-8"))
        self.assertEqual(report["verification"]["status"], "passed")
        self.assertGreater(sum(report["counts_by_category"].values()), 0)
        self.assertEqual(exporter.verify_export(out), [])
        self.assertEqual(self.event_types()[-1], "export_written")

    def test_a_residual_secret_fails_closed(self):
        self.flow()
        out = self.tmp / "public-export"
        identity = mock.patch.object(redaction.PublicRedactor, "text", lambda self, v: v)
        with identity, self.assertRaises(exporter.ExportRedactionError) as caught:
            vibe.export(self.run_dir, out, usernames=[PRIVATE_USER])
        self.assertIn("nothing was exported", str(caught.exception))
        self.assertEqual(sorted(p.name for p in out.iterdir()), [exporter.REPORT])
        report_text = (out / exporter.REPORT).read_text(encoding="utf-8")
        self.assertEqual(json.loads(report_text)["verification"]["status"], "failed")
        for value in self.PRIVATE:
            self.assertNotIn(value, report_text)
        self.assertFalse((out / exporter.MANIFEST).exists())
        self.assertTrue(exporter.verify_export(out))
        failed = [e for e in self.refused("export_written") if e["status"] == "failed"]
        self.assertEqual(len(failed), 1)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".export-")],
                         [])

    def test_a_tampered_bundle_no_longer_verifies(self):
        self.flow()
        out = self.tmp / "public-export"
        vibe.export(self.run_dir, out, usernames=[PRIVATE_USER])
        path = out / exporter.CASE_STUDY
        path.write_text(path.read_text(encoding="utf-8") + "\nedited\n", encoding="utf-8")
        problems = exporter.verify_export(out)
        self.assertIn("%s does not match its checksum in the manifest" % exporter.CASE_STUDY,
                      problems)


# 13. Missing mandatory evidence blocks a verified-complete claim

class MissingEvidenceScenario(ScopedRunBase):
    def waiting_approval(self):
        state, _, engine = self.start(tc.complete_scope(), require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL, state["stopReason"])
        return state, engine

    def test_approval_is_refused_when_a_mandatory_record_is_missing(self):
        state, engine = self.waiting_approval()
        saved = self.store.load(state["runId"])
        evidence = saved["final"]["bundle"]["evidence"]
        self.assertEqual(sorted(e["criterionId"] for e in evidence), ["C-T1", "C-T2"])
        saved["final"]["bundle"]["evidence"] = [e for e in evidence
                                                if e["criterionId"] != "C-T2"]
        self.store.save(saved)
        with self.assertRaises(orch.OrchestratorError) as caught:
            engine.approve(self.repo, state["runId"], state["final"]["patchSha256"])
        self.assertIn("C-T2: mandatory verification evidence is missing", str(caught.exception))
        self.assertEqual(self.store.load(state["runId"])["state"], orch.WAITING_APPROVAL)

    def test_complete_current_evidence_is_approved(self):
        state, engine = self.waiting_approval()
        done = engine.approve(self.repo, state["runId"], state["final"]["patchSha256"])
        self.assertEqual(done["state"], orch.COMPLETED)

    def test_missing_or_stale_records_never_satisfy_a_gate(self):
        book = cl.open_ledger("ORC-0123456789ab", tc.complete_scope(), tc.RESPONDENTS, now=NOW)
        self.assertEqual(evidencecheck.acceptance_problems(None, GOOD_SHA),
                         ["evidence is missing"])
        self.assertEqual(cl.verification_problems(book, [], criteria=["AC1"]),
                         ["AC1: mandatory verification evidence is missing"])
        record = cl.bind_evidence(tc.evidence("AC1"), book)
        self.assertEqual(cl.verification_problems(book, [record], criteria=["AC1"]), [])
        self.assertEqual(cl.verification_problems(book, [record]), [])
        stale = dict(record, requirementRevision=0)
        self.assertTrue(cl.verification_problems(book, [stale], criteria=["AC1"]))
        zero = evidencecheck.seal(dict(tc.evidence("AC1"), executedTests=0,
                                       revision=GOOD_SHA))
        self.assertIn("no test was executed", evidencecheck.acceptance_problems(zero, GOOD_SHA))


class UncoveredPlanScenario(VibeBase):
    def test_a_plan_without_checks_is_never_executed(self):
        state = self.start()
        for task in state["plan"]["tasks"]:
            task["checks"] = []
        problems = vibe._execution_problems(state, self.project)
        self.assertTrue(any("no verification check" in p for p in problems), problems)


# 14. Unauthorized publishing is refused

class PublishingScenario(VibeBase):
    def setUp(self):
        super().setUp()
        self.start()
        self.sandbox = self.tmp / "cwd"
        self.sandbox.mkdir()

    def listing(self):
        return sorted(str(p.relative_to(self.tmp)) for p in self.tmp.rglob("*")
                      if recorder.DIRECTORY not in p.parts
                      and p.name not in (vibe.STATE_FILE, vibe.REQUIREMENTS_FILE,
                                         vibe.PLAN_FILE, vibe.TRACE_FILE))

    def test_remote_and_uri_destinations_are_refused_without_writing(self):
        before = self.listing()
        with contextlib.chdir(self.sandbox):
            for target in REMOTE_TARGETS:
                with self.subTest(target=target):
                    self.assertTrue(exporter.remote_target(target))
                    with self.assertRaises(exporter.ExportError) as caught:
                        vibe.export(self.run_dir, target)
                    self.assertIn("remote", str(caught.exception))
                    with self.assertRaises(exporter.ExportError):
                        exporter.export_run(self.run_dir / recorder.DIRECTORY, target)
        self.assertEqual(list(self.sandbox.iterdir()), [])
        self.assertEqual(self.listing(), before)

    def test_local_paths_are_not_mistaken_for_remote_ones(self):
        for target in (self.tmp / "out", "out", "../out", "C:\\Users\\someone\\out", "C:/out",
                       "c:out", "exports/run-1", str(self.tmp / "a@b:c")):
            with self.subTest(target=target):
                self.assertFalse(exporter.remote_target(target))

    def test_traversal_into_the_private_records_is_refused(self):
        recording = self.run_dir / recorder.DIRECTORY
        before = self.listing()
        traversals = (recording / ".." / recorder.DIRECTORY / "public",
                      recording / "x" / "..",
                      self.run_dir / "public-export",
                      self.run_dir / "nested" / ".." / "public-export",
                      self.run_dir / ".." / self.run_dir.name / "export",
                      self.run_dir.parent)
        for target in traversals:
            with self.subTest(target=target):
                with self.assertRaises(exporter.ExportError) as caught:
                    vibe.export(self.run_dir, target)
                self.assertIn("outside", str(caught.exception))
        self.assertEqual(self.listing(), before)
        refused = [e for e in self.refused("export_written") if e["status"] == "refused"]
        self.assertEqual(len(refused), len(traversals))

    def test_the_command_line_refuses_remote_destinations(self):
        for target in ("https://example.invalid/upload", "s3://bucket/run"):
            with self.subTest(target=target):
                done = cli("vibe", "export", "--run-dir", self.run_dir, "--out", target,
                           cwd=self.sandbox)
                self.assertEqual(done.returncode, 2, done.stderr)
                err = done.stderr.decode()
                self.assertIn("remote", err)
                self.assertNotIn(str(self.tmp), err)
        self.assertEqual(list(self.sandbox.iterdir()), [])

    def test_export_run_refuses_a_bundle_inside_the_store(self):
        project = self.tmp / "store-project"
        store = self.tmp / "store"
        run_id = "ORC-00112233aabb"
        rec = recorder.RunRecorder(store / "runs" / run_id / recorder.DIRECTORY, run_id)
        rec.record("run_started", status="running", key="start", payload={"mode": "quick"})
        rec.write_summary()
        project.mkdir()
        for target in (store / "exports", "https://example.invalid/x"):
            with self.subTest(target=target):
                code, _, err = in_process("export-run", "--root", project, "--store", store,
                                          "--out", target, run_id)
                self.assertEqual(code, 2, err)
        self.assertFalse((store / "exports").exists())
        code, _, err = in_process("export-run", "--root", project, "--store", store,
                                  "--out", self.tmp / "bundle", run_id)
        self.assertEqual(code, 0, err)
        self.assertEqual(exporter.verify_export(self.tmp / "bundle"), [])

    def test_the_export_code_opens_no_network_connection(self):
        for name in ("exporter.py", "recorder.py", "redaction.py", "vibe.py"):
            source = (HERE / name).read_text(encoding="utf-8")
            for module in ("socket", "urllib", "http.client", "ftplib", "smtplib",
                           "requests"):
                with self.subTest(name=name, module=module):
                    self.assertNotRegex(source, r"(?m)^\s*(?:import|from)\s+%s\b"
                                        % re.escape(module))


# 15. Backward compatibility

class BackwardCompatibilityScenario(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)

    def test_inspect_reads_a_fixture_project(self):
        project = self.tmp / "single-kts"
        shutil.copytree(HERE / "fixtures" / "discovery" / "single-kts", project)
        done = cli("inspect", "--root", project, "--format", "json", cwd=self.tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("modules", json.loads(done.stdout))

    def test_refine_checks_a_single_story(self):
        story = self.tmp / "story.md"
        story.write_text("# Show the garden\nID: GARDEN-1\n\n## Acceptance criteria\n"
                         "- Given a saved plant, when the garden opens, then the plant is "
                         "listed\n\n## Tasks\n- T1 [C1] paths: app/src/main/\n",
                         encoding="utf-8")
        done = cli("refine", "--root", self.tmp, "--story", story, "--format", "json",
                   cwd=self.tmp)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertEqual(json.loads(done.stdout)["order"], ["T1"])

    def test_boundaries_security_audit_and_reliability_drills_pass(self):
        for args in (("boundaries", "--root", ROOT),
                     ("security-audit", "--root", ROOT, "--format", "text"),
                     ("reliability-drills",)):
            with self.subTest(command=args[0]):
                done = cli(*args)
                self.assertEqual(done.returncode, 0,
                                 (done.stdout.decode()[-2000:], done.stderr.decode()))


class LegacyOrchestrationScenario(ScopedRunBase):
    def test_a_run_without_a_business_scope_is_unchanged(self):
        script = ScopedRunBase.SCRIPT
        state, stub, engine = self.run_plan(script, to.task("T1", ["app/src/main/A.kt"]),
                                            to.task("T2", ["app/src/main/B.kt"]),
                                            mode="quick")
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        self.assertNotIn("clarification", state)
        self.assertNotIn("requirement", state["final"])
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 1)
        with self.assertRaises(orch.OrchestratorError):
            engine.answer(self.repo, state["runId"], [])
        out = self.tmp / "legacy-export"
        manifest = exporter.export_run(self.store.run_dir(state["runId"]) / recorder.DIRECTORY,
                                       out, private_values=[str(self.tmp)],
                                       private_roots=[self.store.root])
        self.assertEqual(manifest["verification"], "passed")
        self.assertEqual(exporter.verify_export(out), [])

    def test_approval_of_a_legacy_run_needs_no_requirement_binding(self):
        script = ScopedRunBase.SCRIPT
        state, _, engine = self.run_plan(script, to.task("T1", ["app/src/main/A.kt"]),
                                         mode="quick", require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL)
        done = engine.approve(self.repo, state["runId"], state["final"]["patchSha256"])
        self.assertEqual(done["state"], orch.COMPLETED)


# The repository boundaries and the reference links

class BoundariesPolicyCase(unittest.TestCase):
    def setUp(self):
        text = (ROOT / "docs" / "repository-boundaries.md").read_text(encoding="utf-8")
        self.text = " ".join(text.split())

    def section(self, heading):
        text = (ROOT / "docs" / "repository-boundaries.md").read_text(encoding="utf-8")
        match = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(heading), text, re.M | re.S)
        self.assertIsNotNone(match, heading)
        return " ".join(match.group(1).split())

    def test_the_two_layer_run_evidence_model(self):
        evidence = self.section("Run evidence")
        for phrase in ("Private master records", "Public-safe evidence exports",
                       "`stream-json` transcripts", "clarification trail",
                       "private validation campaign", "never committed",
                       "`aat export-run`", "`aat vibe export`"):
            self.assertIn(phrase, evidence)

    def test_the_export_is_local_by_default_and_fails_closed(self):
        evidence = self.section("Run evidence")
        for phrase in ("local by default", "refuses a remote or URI destination",
                       "uploads nothing", "fails closed", "SHA-256",
                       "`%s`" % exporter.MANIFEST, "`%s`" % exporter.REPORT,
                       "`%s`" % exporter.CASE_STUDY, "No tool publishes a bundle",
                       "approves in review"):
            self.assertIn(phrase, evidence)

    def test_no_self_answering_of_business_clarifications(self):
        authority = self.section("Business clarification authority")
        for phrase in ("never answers them", "does not choose an answer",
                       "Only the owner", "delegated architect", "requirement revision",
                       "stale"):
            self.assertIn(phrase, authority)

    def test_consumer_and_defect_boundaries(self):
        consumer = self.section("Consumer projects and Vibe Mode")
        for phrase in ("`--mode new`", "`--mode existing`", "outside that project",
                       "`.aat/`", "never coupled to one consumer app"):
            self.assertIn(phrase, consumer)
        defects = self.section("Toolkit defects found in consumer runs")
        for phrase in ("issue", "reviewed pull request", "Do not patch around it"):
            self.assertIn(phrase, defects)

    def test_private_run_records_are_a_private_only_category(self):
        private = self.section("Private-only categories")
        self.assertIn("private run records", private)
        self.assertIn("(#run-evidence)", private)


class ReferenceLinksCase(unittest.TestCase):
    def references(self):
        """`(file, target, candidates)` for every `references/*.md` mention in skills and packs."""
        found = []
        for base in (ROOT / ".claude" / "skills", ROOT / "packs"):
            for path in sorted(base.rglob("*.md")):
                text = path.read_text(encoding="utf-8")
                skill = next((p for p in [path.parent] + list(path.parent.parents)
                              if (p / "SKILL.md").is_file()), path.parent)
                for target in REFERENCE_LINK.findall(text):
                    found.append((path, target, [path.parent / target]))
                for target in BARE_REFERENCE.findall(text):
                    found.append((path, target, [path.parent / target, skill / target]))
        return found

    def test_every_reference_link_resolves(self):
        found = self.references()
        self.assertTrue(found)
        broken = ["%s -> %s" % (path.relative_to(ROOT), target)
                  for path, target, candidates in found
                  if not any(c.is_file() for c in candidates)]
        self.assertEqual(broken, [])

    def test_every_reference_file_stays_inside_its_skill(self):
        # A consumer copies one skill directory alone, so its references live in it.
        for path, target, candidates in self.references():
            skill = next(p for p in [path.parent] + list(path.parent.parents)
                         if (p / "SKILL.md").is_file() or p == ROOT)
            for candidate in candidates:
                if candidate.is_file():
                    with self.subTest(path=str(path.relative_to(ROOT)), target=target):
                        self.assertTrue(candidate.resolve().is_relative_to(skill.resolve()))


# Interactive coordination (ORCH-05): advisory steps, then one durable run

PLANNER_STORY = """# Offline task list

## Acceptance criteria

- Tasks saved while offline are listed after the app restarts
- A task edited offline is uploaded once the device is online
- The task list screen shows an empty state when there are no tasks

## Tasks

- T1 [C1] paths: app/src/main/java/tasks/data/
- T2 [C2] paths: app/src/main/java/tasks/sync/ after: T1
- T3 [C3] paths: app/src/main/java/tasks/ui/ after: T1
"""


class InteractiveAdvisoryScenario(unittest.TestCase):
    """The read-only commands the skill runs before a hand-off start no run,
    write nothing in the project and leave the business questions open."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.project = self.tmp / "project"
        for name, text in {"settings.gradle.kts": 'include(":app")\n',
                           "app/build.gradle.kts": "plugins {}\n"}.items():
            path = self.project / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.state = self.tmp / "state"
        self.story = self.tmp / "plan" / "story.md"
        self.story.parent.mkdir()
        self.story.write_text(PLANNER_STORY, encoding="utf-8")

    def project_files(self):
        return sorted((str(p.relative_to(self.project)), p.read_bytes())
                      for p in self.project.rglob("*") if p.is_file())

    def test_advisory_steps_start_no_run_and_keep_the_clarification_gate(self):
        before = self.project_files()
        root = str(self.project)
        with mock.patch.dict(os.environ, {"XDG_STATE_HOME": str(self.state)}):
            steps = {
                "fast-path": in_process("fast-path", "--root", root,
                                        "--request", tsw.SIMPLE_REQUEST),
                "inspect": in_process("inspect", "--root", root, "--format", "json"),
                "find": in_process("find", "Room", "persistence", "--kind", "agent"),
                "preview": in_process("vibe", "preview", "--mode", "new",
                                      "--project-root", root,
                                      "--prompt", tsw.COMPLEX_REQUEST, "--format", "json"),
                "refine": in_process("refine", "--root", root, "--story", self.story),
            }
        for name, (code, _, err) in steps.items():
            with self.subTest(name):
                self.assertEqual(code, 0, err)
        self.assertFalse(self.state.exists())
        self.assertEqual(self.project_files(), before)
        preview = json.loads(steps["preview"][1])
        body = json.dumps(preview)
        self.assertIn(vibe.WAITING_FOR_INPUT, body)
        self.assertIn("offline_and_sync", body)
        self.assertIn("status ready", steps["refine"][1])
        self.assertIn("order T1 T2 T3", steps["refine"][1])


class InteractiveHandoffScenario(to.RoutingBase):
    """The validated plan is one durable run of the existing orchestrator; its
    specialist guidance is headless and never a native subagent invocation."""

    def test_the_hand_off_is_one_orchestrated_run_with_headless_guidance(self):
        self.assertEqual(self.store.list_runs(), [])
        planned = tsw.planner_plan()["tasks"][0]
        task = to.task("T1", ["app/src/main/"], specialist=planned["specialist"],
                       skills=planned["skills"])
        runtime_impl = to.Recording(rt.StubRuntime(
            {"T1:implementer": to.edit("app/src/main/A.kt", "tasks\n")}))
        state, _, _ = self.run_plan({}, task, runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED)
        runs = self.store.list_runs()
        self.assertEqual(len(runs), 1)
        request = next(r for r in runtime_impl.requests if r["role"] == "implementer")
        binding = request["capabilityBinding"]
        self.assertEqual(binding["selected"]["specialist"], "data-impl")
        self.assertEqual(binding["supplied"]["via"], "headless-prompt")
        self.assertIs(binding["nativeSubagentInvoked"], False)
        self.assertIn("Agent", rt.DENIED_TOOLS)
        self.assert_project_untouched()



class SpecialistBenchmarkScenario(to.RoutingBase):
    """ORCH-06: the benchmark plan of the live campaign runs end to end in
    both arms with the stub runtime: the same base, plan digest and checks,
    the mandatory security review in both, routed specialists only in the
    multi-agent arm, and a comparison that the existing command accepts."""

    PLAN = HERE / "fixtures" / "contracts" / "plan-specialist-benchmark.json"
    MAIN = "core/domain/src/main/kotlin/pkg/FocusStreakRules.kt"
    TEST = "core/domain/src/test/kotlin/pkg/FocusStreakRulesTest.kt"

    def test_both_arms_run_the_same_plan_and_are_comparable(self):
        data = json.loads(self.PLAN.read_text(encoding="utf-8"))
        plan, problems = orch.load_plan(data)
        self.assertEqual(problems, [])
        script = {"T1:implementer": to.edit(self.MAIN, "object FocusStreakRules\n"),
                  "T2:implementer": to.edit(self.TEST, "class FocusStreakRulesTest\n"),
                  "BASELINE:implementer": {"edits": [
                      {"path": self.MAIN, "content": "object FocusStreakRules\n"},
                      {"path": self.TEST, "content": "class FocusStreakRulesTest\n"}]}}
        multi_runtime = to.Recording(rt.StubRuntime(script))
        engine = self.orchestrator(multi_runtime)
        multi = engine.start(self.repo, plan, "standard")
        single_runtime = to.Recording(rt.StubRuntime(script))
        single = self.orchestrator(single_runtime).start(self.repo, plan, "standard",
                                                          pattern="single-agent")
        for state in (multi, single):
            with self.subTest(pattern=state["pattern"]):
                self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
                self.assertEqual(orch.gate_problems(state), [])
                self.assertTrue(state["final"]["verified"])
        multi_calls = [(r["taskId"], r["role"]) for r in multi_runtime.requests]
        self.assertEqual(sorted(multi_calls), [("T1", "implementer"), ("T1", "reviewer"),
                                               ("T1", "security-reviewer"),
                                               ("T2", "implementer"), ("T2", "reviewer")])
        self.assertEqual([(r["taskId"], r["role"]) for r in single_runtime.requests],
                         [("BASELINE", "implementer"), ("BASELINE", "security-reviewer")])
        selected = {(r["taskId"], r["role"]): r["capabilityBinding"]["selected"]
                    for r in multi_runtime.requests + single_runtime.requests}
        self.assertEqual(selected[("T1", "implementer")]["specialist"], "android-developer")
        self.assertEqual(selected[("T1", "implementer")]["skills"], ["kotlin-api-design"])
        self.assertEqual(selected[("T2", "implementer")]["specialist"], "unit-test-writer")
        self.assertEqual(selected[("BASELINE", "implementer")]["source"], "role-default")
        self.assertEqual(selected[("BASELINE", "security-reviewer")]["source"],
                         "mandatory-review")
        result = orch.compare(self.store.record(single["runId"]),
                              self.store.record(multi["runId"]))
        self.assertTrue(result["comparable"], result["problems"])
        self.assertTrue(result["samePatch"])
        self.assertEqual((result["baseline"]["calls"], result["candidate"]["calls"]), (2, 5))
        self.assert_project_untouched()


if __name__ == "__main__":
    unittest.main()
