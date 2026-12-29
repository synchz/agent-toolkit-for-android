"""Integration tests of the orchestrator with the stub runtime.

The project is a temporary git repository shaped like an Android project. Its
`gradlew` is a stub shell script that writes JUnit result files, so the
worker, the independent verifier and the review bundle run for real without
Gradle, a JDK or a model. It fails when a source file holds FAIL, reports zero
tests when one holds ZERO, and fails from the Nth run on when
AAT_TEST_FAIL_FROM is set. No network.
"""

import contextlib
import hashlib
import io
import json
import os
import subprocess
import sys
import tempfile
import threading
import time
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import checkpoint  # noqa: E402
import inspect_project  # noqa: E402
import orchestrator as orch  # noqa: E402
import registry  # noqa: E402
import runtime as rt  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")
TEST_TASK = ":app:testDebugUnitTest"
RESULTS = "app/build/test-results/testDebugUnitTest"
GRADLEW = """#!/bin/sh
mkdir -p %(dir)s
fail() {
  printf '<testsuite name="s" tests="1"><testcase name="a"><failure message="x"/></testcase></testsuite>' > %(dir)s/TEST-s.xml
  exit 1
}
if [ -n "$AAT_TEST_COUNTER" ]; then
  n=$(cat "$AAT_TEST_COUNTER" 2>/dev/null || echo 0)
  n=$((n + 1))
  echo "$n" > "$AAT_TEST_COUNTER"
  if [ "$n" -ge "${AAT_TEST_FAIL_FROM:-999999}" ]; then fail; fi
fi
if grep -rq FAIL app/src/main; then fail; fi
if grep -rq ZERO app/src/main; then
  printf '<testsuite name="s" tests="0"></testsuite>' > %(dir)s/TEST-s.xml
  exit 0
fi
printf '<testsuite name="s" tests="2"><testcase name="a"/><testcase name="b"/></testsuite>' > %(dir)s/TEST-s.xml
""" % {"dir": RESULTS}


class Crash(Exception):
    """Raised by a hook to stop the process between two checkpoints."""


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, check=True,
                          capture_output=True, text=True).stdout


def task(task_id, paths, deps=(), checks=True, **extra):
    out = {"id": task_id, "title": "Task %s" % task_id, "goal": "Change %s" % task_id,
           "allowedPaths": list(paths), "dependencies": list(deps),
           "checks": [{"criterionId": "C-" + task_id, "task": TEST_TASK}] if checks else []}
    out.update(extra)
    return out


def edit(path, content):
    return {"edits": [{"path": path, "content": content}]}


class Recording:
    """Wraps a runtime: records requests, the peak of concurrent calls, and can
    run a callback before answering."""

    name = "stub"
    parallel = True

    def __init__(self, inner, before=None, delay=0.0):
        self.inner, self.before, self.delay = inner, before, delay
        self.requests, self.active, self.peak = [], 0, 0
        self.lock = threading.Lock()

    def invoke(self, request):
        with self.lock:
            self.requests.append(request)
            self.active += 1
            self.peak = max(self.peak, self.active)
        try:
            if self.before:
                self.before(request)
            time.sleep(self.delay)
            return self.inner.invoke(request)
        finally:
            with self.lock:
                self.active -= 1


@unittest.skipUnless(os.name == "posix", "the stub gradlew is a shell script")
class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "project"
        files = {"settings.gradle.kts": 'include(":app")\n',
                 "app/build.gradle.kts": "plugins {}\n", "app/src/main/A.kt": "a\n",
                 "app/src/main/B.kt": "b\n", "app/src/main/Shared.kt": "s\n",
                 ".gitignore": "build/\n", "gradlew": GRADLEW}
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (self.repo / "gradlew").chmod(0o755)
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD").strip()
        self.store = checkpoint.RunStore(self.tmp / "store")
        self.hooks = []

    def plan(self, *tasks, workflow="feature", **extra):
        plan, problems = orch.load_plan(dict({"version": 1, "workflow": workflow,
                                              "title": "Plan", "tasks": list(tasks)}, **extra))
        self.assertEqual(problems, [])
        return plan

    def orchestrator(self, runtime_impl, hook=None):
        redactor = rt.Redactor([(str(self.repo), "<project>"), (str(self.tmp), "<tmp>")])
        return orch.Orchestrator(self.store, runtime_impl, inspector=inspect_project.inspect,
                                 hook=hook, redactor=redactor, verify_timeout=60)

    def run_plan(self, script, *tasks, mode="standard", overrides=None, runtime_impl=None,
                 hook=None, **kwargs):
        runtime_impl = runtime_impl or rt.StubRuntime(script)
        engine = self.orchestrator(runtime_impl, hook)
        state = engine.start(self.repo, self.plan(*tasks), mode, overrides, **kwargs)
        return state, runtime_impl, engine

    def implementer_calls(self, stub, task_id):
        return [c for c in stub.calls if c[0] == task_id and c[1] == "implementer"]

    def assert_project_untouched(self):
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.base)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)


class PlanCase(Base):
    def problems(self, **plan):
        return orch.load_plan(dict({"version": 1, "workflow": "feature"}, **plan))[1]

    def test_zero_test_tasks_are_refused(self):
        found = self.problems(tasks=[task("T1", ["app/src/main/"], checks=False)])
        self.assertEqual(len(found), 1)
        self.assertIn("cannot pass with zero executed tests", found[0])
        self.assertEqual(self.problems(tasks=[task("T1", ["app/"], checks=False,
                                                   requiresTests=False)]), [])
        self.assertEqual(self.problems(workflow="explain",
                                       tasks=[task("T1", ["app/"], checks=False)]), [])

    def test_other_refusals(self):
        self.assertEqual(orch.load_plan({"version": 2})[1], ["plan version must be 1"])
        self.assertIn("plan workflow", self.problems(workflow="x", tasks=[])[0])
        cases = {
            "leaves the repository": [task("T1", ["../x"])],
            "not relative": [task("T1", ["/etc"])],
            "cycle": [task("T1", ["a/"], ["T2"]), task("T2", ["b/"], ["T1"])],
            "unknown task": [task("T1", ["a/"], ["T9"])],
            "not allowed": [dict(task("T1", ["a/"]), checks=[{"criterionId": "C1",
                                                             "task": "clean"}])],
            "listed twice": [task("T1", ["a/"]), task("T1", ["b/"])],
            "unknown key": [dict(task("T1", ["a/"]), shell="rm")],
        }
        for text, tasks in cases.items():
            with self.subTest(text):
                self.assertTrue(any(text in p for p in self.problems(tasks=tasks)),
                                self.problems(tasks=tasks))

    def test_shared_paths_and_single_agent_plan(self):
        plan = self.plan(task("T1", ["app/src/main/Shared.kt", "app/src/main/A.kt"]),
                         task("T2", ["app/src/main/"]), task("T3", ["docs/"], ["T1"]),
                         task("T4", ["docs/x.md"], ["T3"]))
        self.assertEqual(orch.shared_paths(plan["tasks"]), [
            {"tasks": ["T1", "T2"], "paths": ["app/src/main/A.kt", "app/src/main/Shared.kt"]},
            {"tasks": ["T2", "T3"], "paths": []}][:1])
        single = orch.single_agent_plan(plan)
        self.assertEqual([t["id"] for t in single["tasks"]], ["BASELINE"])
        self.assertEqual(single["tasks"][0]["allowedPaths"],
                         ["app/src/main/Shared.kt", "app/src/main/A.kt", "app/src/main/",
                          "docs/", "docs/x.md"])
        self.assertEqual(len(single["tasks"][0]["checks"]), 4)


class HappyPathCase(Base):
    def test_parallel_feature_run_with_independent_verification_and_review(self):
        runtime_impl = Recording(rt.StubRuntime({
            "T1:implementer": edit("app/src/main/A.kt", "a2\n"),
            "T2:implementer": edit("app/src/main/B.kt", "b2\n")}), delay=0.2)
        state, _, engine = self.run_plan(None, task("T1", ["app/src/main/A.kt"]),
                                         task("T2", ["app/src/main/B.kt"]),
                                         runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        self.assertTrue(state["execution"]["parallel"])
        self.assertEqual(state["execution"]["fallbacks"], [])
        self.assertEqual(runtime_impl.peak, 2)  # both implementers at once
        self.assertEqual(state["budget"]["used"]["calls"], 4)  # 2 implementers, 2 reviewers
        for task_id in ("T1", "T2"):
            record = state["tasks"][task_id]
            self.assertEqual(record["status"], "accepted")
            self.assertEqual(record["approval"]["by"], ["reviewer"])
            self.assertEqual(record["approval"]["patchSha256"], record["patchSha256"])
            self.assertTrue(all(v["accepted"] and v["executedTests"] == 2
                                for v in record["independentVerification"]))
        final = state["final"]
        self.assertTrue(final["verified"])
        self.assertEqual(final["files"], ["app/src/main/A.kt", "app/src/main/B.kt"])
        patch = self.store.read_artifact(state["runId"], final["patch"]["name"])
        self.assertIn(b"+a2", patch)
        self.assertIn(b"+b2", patch)
        self.assert_project_untouched()
        # The record holds no project path; the profile came from the cache.
        record_text = (self.store.run_dir(state["runId"]) / "record.json").read_text()
        self.assertNotIn(str(self.repo), record_text)
        self.assertNotIn(str(self.tmp), record_text)
        self.assertEqual(state["profile"]["cache"]["result"], "miss")
        self.assertEqual(state["profile"]["summary"]["dsl"], "kotlin")
        again = engine.start(self.repo, self.plan(task("T1", ["app/src/main/A.kt"])), "quick")
        self.assertEqual(again["profile"]["cache"]["result"], "hit")
        # Reviewers and implementers got their own tool sets.
        roles = {(r["role"], tuple(r["tools"]), tuple(r["permissionRules"]))
                 for r in runtime_impl.requests if r["taskId"] == "T1"}
        self.assertEqual(roles, {
            ("implementer", ("Read", "Grep", "Glob", "Edit", "Write"),
             ("Edit(app/src/main/A.kt)", "Edit(app/src/main/A.kt/**)",
              "Write(app/src/main/A.kt)", "Write(app/src/main/A.kt/**)")),
            ("reviewer", ("Read", "Grep", "Glob"), ())})
        for request in runtime_impl.requests:
            self.assertNotEqual(Path(request["cwd"]).resolve(), self.repo.resolve())

    def test_human_approval_is_bound_to_the_final_digest(self):
        state, _, engine = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "x\n")},
                                         task("T1", ["app/src/main/"]), mode="quick",
                                         require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL)
        digest = state["final"]["patchSha256"]
        with self.assertRaises(orch.OrchestratorError) as raised:
            engine.approve(self.repo, state["runId"], "0" * 64)
        self.assertIn("stale approval", str(raised.exception))
        self.assertEqual(self.store.load(state["runId"])["metrics"]["invalidatedApprovals"], 1)
        done = engine.approve(self.repo, state["runId"], digest)
        self.assertEqual(done["state"], orch.COMPLETED)
        status = engine.status(state["runId"], self.repo)
        self.assertTrue(status["final"]["approvalValid"])
        with self.assertRaises(orch.OrchestratorError):
            engine.approve(self.repo, state["runId"], digest)

    def test_an_approval_does_not_survive_a_changed_patch(self):
        state, _, engine = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "x\n")},
                                         task("T1", ["app/src/main/"]), mode="quick",
                                         require_approval=True)
        saved = self.store.load(state["runId"])
        # Someone edits the approved result: the bundle no longer matches.
        saved["final"]["bundle"]["patchSha256"] = "f" * 64
        self.store.save(saved)
        with self.assertRaises(orch.OrchestratorError) as raised:
            engine.approve(self.repo, state["runId"], state["final"]["patchSha256"])
        self.assertIn("no longer current", str(raised.exception))


class SerializationCase(Base):
    def test_shared_files_run_one_after_the_other_and_are_disclosed(self):
        runtime_impl = Recording(rt.StubRuntime({
            "T1:implementer": edit("app/src/main/Shared.kt", "s1\n"),
            "T2:implementer": edit("app/src/main/Shared.kt", "s1\ns2\n")}), delay=0.1)
        state, _, _ = self.run_plan(None, task("T1", ["app/src/main/Shared.kt"]),
                                    task("T2", ["app/src/main/Shared.kt"]),
                                    runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        self.assertEqual(runtime_impl.peak, 1)
        shared = [f for f in state["execution"]["fallbacks"] if f["reason"] == "shared-files"]
        self.assertEqual(shared[0]["tasks"], ["T1", "T2"])
        self.assertEqual(state["metrics"]["serializations"], 1)
        self.assertEqual(state["tasks"]["T2"]["base"], state["tasks"]["T1"]["integratedHead"])
        self.assertIn("shared-files", orch.render(state, "text"))

    def test_shared_gradle_files_serialize_and_stay_protected(self):
        script = {"T1:implementer": edit("app/build.gradle.kts", "plugins { a }\n"),
                  "T2:implementer": edit("app/build.gradle.kts", "plugins { b }\n")}
        state, stub, _ = self.run_plan(script, task("T1", ["app/build.gradle.kts"]),
                                       task("T2", ["app/build.gradle.kts"]), mode="quick")
        self.assertEqual(state["state"], orch.FAILED)
        for task_id in ("T1", "T2"):
            self.assertIn("protected path: app/build.gradle.kts",
                          state["tasks"][task_id]["reason"])
        self.assertEqual(state["metrics"]["scopeRejected"], 2)
        self.assert_project_untouched()

    def test_concurrency_one_is_a_disclosed_sequential_fallback(self):
        state, _, _ = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "x\n"),
                                     "T2:implementer": edit("app/src/main/B.kt", "y\n")},
                                    task("T1", ["app/src/main/A.kt"]),
                                    task("T2", ["app/src/main/B.kt"]),
                                    overrides={"concurrency": 1})
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertFalse(state["execution"]["parallel"])
        self.assertEqual([f["reason"] for f in state["execution"]["fallbacks"]], ["concurrency"])
        text = orch.render(state, "text")
        self.assertIn("execution sequential", text)
        self.assertIn("fallback concurrency", text)

    def test_a_serial_runtime_is_a_disclosed_fallback(self):
        class Serial(rt.StubRuntime):
            parallel = False
        state, _, _ = self.run_plan(None, task("T1", ["app/src/main/A.kt"]),
                                    task("T2", ["app/src/main/B.kt"]),
                                    runtime_impl=Serial({
                                        "T1": edit("app/src/main/A.kt", "x\n"),
                                        "T2": edit("app/src/main/B.kt", "y\n")}))
        self.assertIn("runtime", [f["reason"] for f in state["execution"]["fallbacks"]])
        self.assertFalse(state["execution"]["parallel"])

    def test_dependencies_build_on_integrated_work(self):
        state, _, _ = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "x\n"),
                                     "T2:implementer": edit("app/src/main/B.kt", "y\n")},
                                    task("T1", ["app/src/main/A.kt"]),
                                    task("T2", ["app/src/main/B.kt"], ["T1"]))
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["tasks"]["T2"]["base"], state["tasks"]["T1"]["integratedHead"])


class RetryCase(Base):
    def test_retries_are_bounded(self):
        state, stub, _ = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "FAIL\n")},
                                       task("T1", ["app/src/main/"]))
        self.assertEqual(state["state"], orch.FAILED)
        record = state["tasks"]["T1"]
        self.assertEqual(record["status"], "failed")
        self.assertIn("attempts exhausted: 2 of 2", record["reason"])
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 2)
        self.assertEqual(state["metrics"]["retries"], 1)
        self.assertIn("tasks failed: T1", state["stopReason"])
        self.assertIsNone(state["final"])

    def test_a_retry_gets_feedback_and_can_succeed(self):
        runtime_impl = Recording(rt.StubRuntime({"T1:implementer": [
            edit("app/src/main/A.kt", "FAIL\n"), edit("app/src/main/A.kt", "fixed\n")]}))
        state, _, _ = self.run_plan(None, task("T1", ["app/src/main/"]),
                                    runtime_impl=runtime_impl, mode="thorough")
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["tasks"]["T1"]["attempt"], 2)
        second = [r for r in runtime_impl.requests if r["role"] == "implementer"][1]
        notes = [r for r in second["packet"]["context"]["records"] if r["id"] == "feedback"]
        self.assertIn("Attempt 1 was rejected", notes[0]["text"])
        architect = [r for r in runtime_impl.requests if r["role"] == "architect"]
        self.assertEqual(len(architect), 1)
        self.assertEqual(architect[0]["tools"], ["Read", "Grep", "Glob"])

    def test_reviewer_changes_invalidate_and_rerun(self):
        state, stub, _ = self.run_plan({
            "T1:implementer": [edit("app/src/main/A.kt", "v1\n"),
                               edit("app/src/main/A.kt", "v2\n")],
            "T1:reviewer": [{"verdict": "changes_requested", "summary": "rename it"}, {}]},
            task("T1", ["app/src/main/"]))
        self.assertEqual(state["state"], orch.COMPLETED)
        record = state["tasks"]["T1"]
        first_review = record["attempts"][0]["reviews"][0]
        self.assertEqual(first_review["verdict"], "changes_requested")
        self.assertNotEqual(first_review["patchSha256"], record["patchSha256"])
        self.assertEqual(record["approval"]["patchSha256"], record["patchSha256"])
        self.assertFalse(rt.approval_valid({"verdict": "approved",
                                            "patchSha256": first_review["patchSha256"]},
                                           record["patchSha256"]))


class SafetyCase(Base):
    def test_permission_denial_is_reported_not_claimed_as_success(self):
        state, stub, _ = self.run_plan(
            {"T1:implementer": edit("app/build.gradle.kts", "plugins { x }\n")},
            task("T1", ["app/src/main/"]))
        self.assertEqual(state["state"], orch.FAILED)
        record = state["tasks"]["T1"]
        self.assertIn("permission denied: Write app/build.gradle.kts", record["reason"])
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 1)  # no blind retry
        self.assertEqual(state["permissionFallbacks"][0]["taskId"], "T1")
        self.assertIn("not as done", state["permissionFallbacks"][0]["fallback"])
        self.assertEqual(state["metrics"]["permissionDenied"], 1)
        self.assert_project_untouched()

    def test_writes_outside_the_scope_are_refused_by_the_worker(self):
        step = dict(edit("docs/notes.md", "x\n"), ignorePermissions=True)
        state, _, _ = self.run_plan({"T1:implementer": step}, task("T1", ["app/src/main/"]),
                                    mode="quick")
        self.assertIn("outside the allowed paths: docs/notes.md", state["tasks"]["T1"]["reason"])
        self.assertEqual(state["metrics"]["scopeRejected"], 1)

    def test_zero_executed_tests_are_rejected(self):
        state, _, _ = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "ZERO\n")},
                                    task("T1", ["app/src/main/"]), mode="quick")
        self.assertEqual(state["state"], orch.FAILED)
        self.assertIn("no-tests", state["tasks"]["T1"]["reason"])
        self.assertEqual(state["metrics"]["zeroTestRejected"], 1)

    def test_stale_worker_responses_are_rejected(self):
        state, stub, _ = self.run_plan({"T1:implementer": [
            dict(edit("app/src/main/A.kt", "x\n"), override={"leaseToken": 999}),
            dict(edit("app/src/main/A.kt", "x\n"), override={"baseRevision": "0" * 40}),
            edit("app/src/main/A.kt", "x\n")]}, task("T1", ["app/src/main/"]),
            mode="thorough")
        self.assertEqual(state["state"], orch.COMPLETED)
        reasons = [a["reason"] for a in state["tasks"]["T1"]["attempts"]]
        self.assertEqual(reasons[:2], ["stale response rejected: stale lease token",
                                       "stale response rejected: stale base revision"])
        self.assertEqual(state["metrics"]["staleRejected"], 2)

    def test_independent_verification_does_not_trust_the_worker_run(self):
        counter = self.tmp / "counter"
        with mock.patch.dict(os.environ, {"AAT_TEST_COUNTER": str(counter),
                                          "AAT_TEST_FAIL_FROM": "2"}):
            state, _, _ = self.run_plan({"T1:implementer": dict(
                edit("app/src/main/A.kt", "x\n"), claims={"testsClaimed": 5})},
                task("T1", ["app/src/main/"]), mode="quick")
        self.assertEqual(state["state"], orch.FAILED)
        reason = state["tasks"]["T1"]["reason"]
        self.assertIn("independent verification rejected C-T1", reason)
        self.assertIn("claim of success contradicts the evidence", reason)

    def test_a_read_only_specialist_that_writes_is_rejected(self):
        plan = self.plan(task("T1", ["app/"], checks=False), workflow="explain")
        step = dict(edit("app/src/main/A.kt", "x"), ignorePermissions=True)
        state = self.orchestrator(rt.StubRuntime({"T1": step})).start(self.repo, plan, "quick")
        self.assertEqual(state["state"], orch.FAILED)
        self.assertIn("read-only specialist changed files", state["tasks"]["T1"]["reason"])

    def test_explain_workflow_is_read_only_and_stores_a_redacted_summary(self):
        plan = self.plan(task("T1", ["app/"], checks=False), workflow="explain")
        secret = "see %s/app with %s" % (self.repo, "sk-" + "ant-" + "api03-abcdefghijk")
        runtime_impl = Recording(rt.StubRuntime({"T1": {"summary": secret}}))
        state = self.orchestrator(runtime_impl).start(self.repo, plan, "enterprise")
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual([r["role"] for r in runtime_impl.requests], ["explainer"])
        self.assertEqual(runtime_impl.requests[0]["tools"], ["Read", "Grep", "Glob"])
        summary = state["tasks"]["T1"]["summary"]
        self.assertEqual(summary, "see <project>/app with [redacted]")
        run_dir = self.store.run_dir(state["runId"])
        for path in run_dir.rglob("*"):
            if path.is_file():
                self.assertNotIn(b"sk-ant", path.read_bytes(), path.name)
        self.assert_project_untouched()

    def test_a_summary_artifact_is_redacted_and_written_only_when_clean(self):
        plan = self.plan(task("T1", ["app/"], checks=False), workflow="explain")
        slack = "xox" + "b-" + "1234567890-abcdefghij"
        runtime_impl = rt.StubRuntime({"T1": {"summary": "posted with " + slack}})
        state = self.orchestrator(runtime_impl).start(self.repo, plan, "enterprise")
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["tasks"]["T1"]["summary"], "posted with [redacted:slack-token]")
        run_dir = self.store.run_dir(state["runId"])
        for path in run_dir.rglob("*"):
            if path.is_file():
                self.assertNotIn(slack.encode(), path.read_bytes(), path.name)
        self.assertEqual(self.store.audit_clean(state["runId"]), [])
        with mock.patch.object(orch.redaction, "redact_secrets", lambda text, env=None: text):
            with self.assertRaises(orch.redaction.SecretLeakError):
                self.orchestrator(rt.StubRuntime({"T1": {"summary": "again " + slack}})).start(
                    self.repo, plan, "enterprise")
        for run_id in self.store.list_runs():
            artifacts = self.store.run_dir(run_id) / "artifacts"
            for path in (artifacts.iterdir() if artifacts.is_dir() else ()):
                self.assertNotIn(slack.encode(), path.read_bytes(), path.name)

    def test_pr_review_reads_the_range(self):
        (self.repo / "app/src/main/A.kt").write_text("reviewed\n", encoding="utf-8")
        git(self.repo, "commit", "-q", "-am", "change")
        head = git(self.repo, "rev-parse", "HEAD").strip()
        plan = self.plan(task("T1", ["app/"], checks=False), workflow="pr-review",
                         review={"base": self.base, "head": head})
        runtime_impl = Recording(rt.StubRuntime({"T1": {"verdict": "changes_requested"}}))
        state = self.orchestrator(runtime_impl).start(self.repo, plan, "standard")
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["tasks"]["T1"]["verdict"], "changes_requested")
        diff = [r for r in runtime_impl.requests[0]["packet"]["context"]["records"]
                if r["id"] == "diff"]
        self.assertIn("+reviewed", diff[0]["text"])


class DurableCase(Base):
    SCRIPT = {"T1:implementer": edit("app/src/main/A.kt", "x\n"),
              "T2:implementer": edit("app/src/main/B.kt", "y\n")}

    def tasks(self):
        return task("T1", ["app/src/main/A.kt"]), task("T2", ["app/src/main/B.kt"])

    def crash_at(self, label):
        def hook(name):
            self.hooks.append(name)
            if name == label:
                raise Crash()
        return hook

    def test_resume_after_a_crash_does_not_repeat_accepted_work(self):
        stub = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub, self.crash_at("accepted:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "standard",
                         {"concurrency": 1})
        run_id = self.store.list_runs()[0]
        saved = self.store.load(run_id)
        self.assertEqual(saved["tasks"]["T1"]["status"], "accepted")
        self.assertEqual(saved["state"], orch.RUNNING)
        resumed = self.orchestrator(stub).resume(self.repo, run_id)
        self.assertEqual(resumed["state"], orch.COMPLETED)
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 1)
        self.assertEqual(len(self.implementer_calls(stub, "T2")), 1)
        self.assertEqual(resumed["resumedFromSeq"], saved["seq"])
        self.assert_project_untouched()

    def test_resume_recovers_a_damaged_checkpoint_from_the_previous_one(self):
        stub = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub, self.crash_at("accepted:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "standard",
                         {"concurrency": 1})
        run_id = self.store.list_runs()[0]
        (self.store.run_dir(run_id) / "checkpoint.json").write_bytes(b"{")
        resumed = self.orchestrator(stub).resume(self.repo, run_id)
        self.assertEqual(resumed["state"], orch.COMPLETED)
        recovered = [e for e in self.store.events(run_id) if e["kind"] == "checkpoint-recovered"]
        self.assertEqual(len(recovered), 1)
        self.assertEqual(recovered[0]["source"], "checkpoint.prev.json")
        self.assertEqual(len(list((self.store.run_dir(run_id) / "quarantine").iterdir())), 1)
        self.assert_project_untouched()

    def test_an_interrupted_lease_is_reclaimed_and_its_late_answer_is_stale(self):
        stub = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub, self.crash_at("dispatched:T2"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "standard",
                         {"concurrency": 1})
        run_id = self.store.list_runs()[0]
        saved = self.store.load(run_id)
        old_token = saved["tasks"]["T2"]["leaseToken"]
        late = {"runId": run_id, "taskId": "T2", "role": "implementer", "attempt": 1,
                "leaseToken": old_token, "baseRevision": saved["tasks"]["T2"]["base"],
                "status": "completed", "usage": {}}
        resumed = self.orchestrator(stub).resume(self.repo, run_id)
        self.assertEqual(resumed["state"], orch.COMPLETED)
        record = resumed["tasks"]["T2"]
        self.assertEqual(record["attempts"][0]["status"], "interrupted")
        self.assertEqual(record["attempt"], 2)
        self.assertGreater(record["leaseToken"], old_token)
        current = {"runId": run_id, "taskId": "T2", "role": "implementer",
                   "attempt": record["attempt"], "leaseToken": record["leaseToken"],
                   "baseRevision": record["base"]}
        self.assertIn("stale lease token", rt.stale_reasons(late, current))
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 1)

    def test_pause_request_while_running_then_resume(self):
        def before(request):
            if request["taskId"] == "T1" and request["role"] == "implementer":
                self.store.request(request["runId"], "pause")
        runtime_impl = Recording(rt.StubRuntime(self.SCRIPT), before=before)
        state, _, _ = self.run_plan(None, *self.tasks(), runtime_impl=runtime_impl,
                                    overrides={"concurrency": 1})
        self.assertEqual(state["state"], orch.PAUSED)
        self.assertEqual(state["tasks"]["T1"]["status"], "accepted")  # in flight, finished
        self.assertEqual(state["tasks"]["T2"]["status"], "queued")
        self.assertIsNone(self.store.pending(state["runId"]))
        events = [e["kind"] for e in self.store.events(state["runId"])]
        self.assertIn("pause-requested", events)
        resumed = self.orchestrator(runtime_impl.inner).resume(self.repo, state["runId"])
        self.assertEqual(resumed["state"], orch.COMPLETED)
        calls = [c for c in runtime_impl.inner.calls if c[1] == "implementer"]
        self.assertEqual(calls, [("T1", "implementer", 1), ("T2", "implementer", 1)])

    def test_pause_and_cancel_without_a_driver(self):
        stub = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub, self.crash_at("dispatched:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "quick")
        run_id = self.store.list_runs()[0]
        paused = engine.control(run_id, "pause")
        self.assertEqual(paused["state"], orch.PAUSED)
        cancelled = engine.control(run_id, "cancel")
        self.assertEqual(cancelled["state"], orch.CANCELLED)
        self.assertEqual({t["status"] for t in cancelled["tasks"].values()}, {"cancelled"})
        self.assertEqual(engine.control(run_id, "cancel")["state"], orch.CANCELLED)
        with self.assertRaises(orch.OrchestratorError):
            engine.resume(self.repo, run_id)
        with self.assertRaises(orch.OrchestratorError):
            engine.control(run_id, "pause")

    def test_cancel_request_while_running_discards_the_answer(self):
        def before(request):
            self.store.request(request["runId"], "cancel")
        runtime_impl = Recording(rt.StubRuntime(self.SCRIPT), before=before)
        state, _, _ = self.run_plan(None, *self.tasks(), runtime_impl=runtime_impl,
                                    overrides={"concurrency": 1})
        self.assertEqual(state["state"], orch.CANCELLED)
        self.assertEqual(state["tasks"]["T1"]["attempts"][0]["status"], "discarded")
        self.assertEqual(state["tasks"]["T2"]["status"], "cancelled")
        self.assertIsNone(state["final"])
        self.assert_project_untouched()

    def test_a_live_driver_gets_a_request_instead_of_a_state_change(self):
        stub = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub, self.crash_at("dispatched:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "quick")
        run_id = self.store.list_runs()[0]
        checkpoint.atomic_write_json(self.store.run_dir(run_id) / "lock",
                                     {"pid": os.getppid()})
        answer = engine.control(run_id, "pause")
        self.assertEqual(answer["controlRequested"], "pause")
        self.assertEqual(self.store.load(run_id)["state"], orch.RUNNING)
        with self.assertRaises(checkpoint.CheckpointError):
            engine.resume(self.repo, run_id)

    def test_resume_refuses_another_root(self):
        stub = rt.StubRuntime(self.SCRIPT)
        engine = self.orchestrator(stub, self.crash_at("dispatched:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "quick")
        with self.assertRaises(orch.OrchestratorError):
            engine.resume(self.tmp, self.store.list_runs()[0])

    def test_every_transition_is_checkpointed(self):
        state, _, _ = self.run_plan(self.SCRIPT, *self.tasks(), hook=self.hooks.append,
                                    overrides={"concurrency": 1})
        self.assertEqual(self.hooks, ["driving", "dispatched:T1", "accepted:T1",
                                      "dispatched:T2", "accepted:T2", "completed"])
        self.assertEqual(state["seq"], 7)


class BudgetCase(Base):
    SCRIPT = {"T1:implementer": edit("app/src/main/A.kt", "x\n"),
              "T2:implementer": edit("app/src/main/B.kt", "y\n")}
    TASKS = (task("T1", ["app/src/main/A.kt"]), task("T2", ["app/src/main/B.kt"]))

    def test_a_call_ceiling_halts_cleanly_and_resume_can_raise_it(self):
        state, stub, engine = self.run_plan(self.SCRIPT, *self.TASKS, mode="quick",
                                            overrides={"maxCalls": 1})
        self.assertEqual(state["state"], orch.HALTED)
        self.assertEqual(state["stopReason"], "budget exceeded: calls")
        self.assertEqual(stub.calls, [("T1", "implementer", 1)])
        saved = self.store.load(state["runId"])
        self.assertEqual(saved["state"], orch.HALTED)
        self.assertEqual(saved["tasks"]["T1"]["status"], "accepted")
        resumed = engine.resume(self.repo, state["runId"], {"maxCalls": 5})
        self.assertEqual(resumed["state"], orch.COMPLETED)
        self.assertEqual(resumed["budget"]["limits"]["maxCalls"], 5)
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 1)

    def test_budget_routing_drops_optional_roles_before_halting(self):
        state, stub, _ = self.run_plan(self.SCRIPT, self.TASKS[0], mode="standard",
                                       overrides={"maxCalls": 1})
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["allocation"]["dropped"],
                         [{"role": "reviewer", "reason": "estimated calls exceed maxCalls"}])
        self.assertEqual(state["tasks"]["T1"]["approval"]["by"], ["independent-verifier"])
        self.assertEqual(stub.calls, [("T1", "implementer", 1)])

    def test_cost_ceiling_stops_new_dispatches(self):
        script = {"T1:implementer": dict(edit("app/src/main/A.kt", "x\n"),
                                         usage={"costUsd": 0.8}),
                  "T2:implementer": edit("app/src/main/B.kt", "y\n")}
        state, stub, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"]),
                                       task("T2", ["app/src/main/B.kt"]), mode="quick",
                                       overrides={"maxCostUsd": 0.5})
        self.assertEqual(state["state"], orch.HALTED)
        self.assertEqual(state["stopReason"], "budget exceeded: cost")
        self.assertEqual(state["tasks"]["T1"]["status"], "accepted")
        self.assertEqual(state["tasks"]["T2"]["status"], "queued")
        self.assertEqual(len(stub.calls), 1)

    def test_blocked_architect_is_retried_on_resume(self):
        script = {"PLAN:architect": {"status": "blocked", "summary": "not logged in"},
                  "T1:implementer": edit("app/src/main/A.kt", "x\n")}
        state, stub, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"]),
                                       mode="thorough")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertIsNone(state["architect"])
        self.assertIsNone(self.store.load(state["runId"])["architect"])
        self.assertEqual(stub.calls, [("PLAN", "architect", 1)])
        retry = rt.StubRuntime({"T1:implementer": edit("app/src/main/A.kt", "x\n")})
        resumed = self.orchestrator(retry).resume(self.repo, state["runId"])
        self.assertEqual(retry.calls[0], ("PLAN", "architect", 1))
        self.assertEqual(resumed["architect"]["status"], rt.COMPLETED)

    def test_only_a_completed_architect_reaches_task_packets(self):
        engine = self.orchestrator(rt.StubRuntime({}))
        state = {"runId": "ORC-0123456789ab", "workflow": "feature", "tasks": {},
                 "profile": {"summary": {}}}
        item = orch.load_plan({"version": 1, "workflow": "feature", "title": "P", "tasks": [
            task("T1", ["app/src/main/"])]})[0]["tasks"][0]
        for status, present in ((rt.FAILED, False), ("skipped", False),
                                (rt.BLOCKED, False), (rt.COMPLETED, True)):
            with self.subTest(status=status):
                state["architect"] = {"status": status, "summary": "ARCHITECT-NOTE"}
                packet = json.dumps(engine._packet(state, item, "implementer"))
                self.assertEqual("ARCHITECT-NOTE" in packet, present)

    def test_claims_are_bounded_and_redacted_in_the_record(self):
        engine = self.orchestrator(rt.StubRuntime({}))
        secret = str(self.repo / "app" / "A.kt")
        record = engine._response_record({"status": rt.COMPLETED, "claims": {
            "status": "<script>", "verdict": "ship it", "extra": "x" * 5000,
            "filesChanged": [secret] * 150 + ["y" * 1000], "testsClaimed": "many"}})
        claims = record["claims"]
        self.assertEqual(set(claims), {"filesChanged", "testsClaimed"})
        self.assertEqual(len(claims["filesChanged"]), 100)
        self.assertNotIn(str(self.repo), json.dumps(claims))
        self.assertEqual(claims["testsClaimed"], 0)
        good = engine._response_record({"claims": {
            "status": rt.FAILED, "verdict": rt.APPROVE, "testsClaimed": 3.0,
            "filesChanged": ["y" * 1000]}})["claims"]
        self.assertEqual((good["status"], good["verdict"], good["testsClaimed"]),
                         (rt.FAILED, rt.APPROVE, 3))
        self.assertLess(len(good["filesChanged"][0]), 400)
        self.assertEqual(engine._response_record(
            {"claims": {"testsClaimed": float("inf")}})["claims"]["testsClaimed"], 0)
        self.assertEqual(engine._response_record({"claims": "text"})["claims"], {})

    def test_bundle_failure_message_keeps_its_prefix(self):
        engine = self.orchestrator(rt.StubRuntime({}))
        messages = []
        state = {"tasks": {"T1": {"base": self.base}},
                 "metrics": {"scopeRejected": 0, "zeroTestRejected": 0}}
        ctx = mock.Mock(root=self.repo, workdir=self.tmp)
        passed = [{"accepted": True, "reasons": [], "criterionId": "AC1", "evidence": {}}]
        with mock.patch.object(engine, "_fail", lambda s, c, t, reason: messages.append(
                reason)), \
                mock.patch.object(engine, "_checks_verify"), \
                mock.patch.object(engine, "independent_verification", return_value=passed), \
                mock.patch.object(orch.worker, "run_task", return_value={
                    "status": orch.worker.VERIFIED, "head": self.base}), \
                mock.patch.object(orch.review, "build_bundle", return_value={
                    "ready": False, "evidenceProblems": [], "patchSha256": ""}):
            engine._accept_writing(state, ctx, {"id": "T1", "checks": [{}]}, {}, "diff\n")
        self.assertEqual(messages, ["the review bundle is not ready: no evidence"])

    def test_blocked_runtime_halts_as_blocked(self):
        state, _, _ = self.run_plan({"T1": {"status": "blocked", "summary": "not logged in"}},
                                    task("T1", ["app/src/main/"]), mode="quick")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertEqual(state["tasks"]["T1"]["status"], "queued")


class BaselineCase(Base):
    def test_single_agent_baseline_against_multi_agent(self):
        script = {"T1:implementer": edit("app/src/main/A.kt", "x\n"),
                  "T2:implementer": edit("app/src/main/B.kt", "y\n"),
                  "BASELINE:implementer": {"edits": [
                      {"path": "app/src/main/A.kt", "content": "x\n"},
                      {"path": "app/src/main/B.kt", "content": "y\n"}]}}
        tasks = (task("T1", ["app/src/main/A.kt"]), task("T2", ["app/src/main/B.kt"]))
        baseline, stub, engine = self.run_plan(script, *tasks, pattern="single-agent")
        self.assertEqual(baseline["state"], orch.COMPLETED)
        self.assertEqual(list(baseline["tasks"]), ["BASELINE"])
        self.assertEqual(baseline["tasks"]["BASELINE"]["roles"], ["implementer"])
        candidate = engine.start(self.repo, self.plan(*tasks), "standard")
        result = orch.compare(self.store.record(baseline["runId"]),
                              self.store.record(candidate["runId"]))
        self.assertTrue(result["comparable"], result["problems"])
        self.assertTrue(result["samePatch"])
        self.assertEqual(result["baseline"]["calls"], 1)
        self.assertEqual(result["candidate"]["calls"], 4)
        self.assertEqual(result["delta"]["calls"], 3)
        self.assertTrue(result["baseline"]["verificationPassed"])
        swapped = orch.compare(self.store.record(candidate["runId"]),
                               self.store.record(baseline["runId"]))
        self.assertFalse(swapped["comparable"])
        self.assertIn("comparable no", orch.render_comparison(swapped, "text"))


class CliCase(Base):
    def cli(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def file(self, name, value):
        path = self.tmp / name
        path.write_text(json.dumps(value), encoding="utf-8")
        return path

    def test_orchestrate_status_approve_and_compare(self):
        plan = self.file("plan.json", {"version": 1, "workflow": "feature", "tasks": [
            task("T1", ["app/src/main/"])]})
        stub = self.file("stub.json", {"T1:implementer": edit("app/src/main/A.kt", "x\n"),
                                       "BASELINE:implementer": edit("app/src/main/A.kt",
                                                                    "x\n")})
        store = self.tmp / "store"
        code, out, err = self.cli("orchestrate", "--root", self.repo, "--plan", plan,
                                  "--store", store, "--stub-script", stub, "--mode", "quick",
                                  "--require-approval", "--format", "json")
        self.assertEqual(code, 0, err)
        document = json.loads(out)
        self.assertEqual(document["tool"], "aat orchestrate")
        self.assertEqual(document["state"], "waiting_approval")
        run_id = document["runId"]
        code, out, _ = self.cli("orchestrate-status", "--root", self.repo, "--store", store,
                                run_id)
        self.assertEqual(code, 0)
        self.assertIn("state waiting_approval", out)
        code, _, err = self.cli("orchestrate-approve", "--root", self.repo, "--store", store,
                                "--digest", "1" * 64, run_id)
        self.assertEqual(code, 2)
        self.assertIn("stale approval", err)
        code, out, _ = self.cli("orchestrate-approve", "--root", self.repo, "--store", store,
                                "--digest", document["final"]["patchSha256"], run_id)
        self.assertEqual(code, 0)
        self.assertIn("state completed", out)
        code, out, _ = self.cli("orchestrate", "--root", self.repo, "--plan", plan,
                                "--store", store, "--stub-script", stub, "--mode", "quick",
                                "--pattern", "single-agent", "--format", "json")
        baseline = json.loads(out)["runId"]
        code, out, _ = self.cli("baseline-compare", "--root", self.repo, "--store", store,
                                "--baseline", baseline, "--candidate", run_id)
        self.assertEqual(code, 0, out)
        self.assertIn("comparable yes", out)
        code, out, _ = self.cli("baseline-compare", "--root", self.repo, "--store", store,
                                "--baseline", run_id, "--candidate", baseline)
        self.assertEqual(code, 1)
        self.assert_project_untouched()

    def test_refusals(self):
        plan = self.file("plan.json", {"version": 1, "tasks": [task("T1", ["app/src/main/"])]})
        bad = self.file("bad.json", {"version": 1, "tasks": [
            task("T1", ["app/src/main/"], checks=False)]})
        store = ["--store", self.tmp / "store"]
        cases = [
            (["orchestrate", "--root", self.repo, "--plan", plan, "--store",
              self.repo / ".aat"], "outside the project root"),
            (["orchestrate", "--root", self.repo, "--plan", bad] + store, "1 problem"),
            (["orchestrate", "--root", self.repo, "--plan", plan, "--runtime", "claude"]
             + store, "add --live"),
            (["orchestrate-status", "--root", self.repo, "ORC-000000000000"] + store,
             "no such run"),
            (["orchestrate-status", "--root", self.repo, "../x"] + store, "not a run id"),
            (["orchestrate-approve", "--root", self.repo, "--digest", "x",
              "ORC-000000000000"] + store, "--digest"),
        ]
        for args, text in cases:
            with self.subTest(args[0], text=text):
                code, out, err = self.cli(*args)
                self.assertEqual(code, 2, err)
                self.assertIn(text, err)
                self.assertEqual(out, "")
        with mock.patch.dict(os.environ, {"CI": "true"}):
            code, _, err = self.cli("orchestrate", "--root", self.repo, "--plan", plan,
                                    "--runtime", "claude", "--live", *store)
        self.assertEqual(code, 2)
        self.assertIn("CI is set", err)
        with mock.patch.dict(os.environ, {"CI": ""}), \
                mock.patch.object(aat.shutil, "which", return_value=None):
            code, _, err = self.cli("orchestrate", "--root", self.repo, "--plan", plan,
                                    "--runtime", "claude", "--live", *store)
        self.assertEqual(code, 3)
        self.assertIn("claude is not installed", err)
        self.assertFalse((self.repo / ".aat").exists())

    def test_failed_and_halted_runs_exit_1_and_pause_cancel_commands(self):
        plan = self.file("plan.json", {"version": 1, "tasks": [task("T1", ["app/src/main/"])]})
        two = self.file("two.json", {"version": 1, "tasks": [
            task("T1", ["app/src/main/A.kt"]), task("T2", ["app/src/main/B.kt"])]})
        stub = self.file("stub.json", {"T1": edit("app/src/main/A.kt", "FAIL\n")})
        store = ["--store", self.tmp / "store"]
        code, out, _ = self.cli("orchestrate", "--root", self.repo, "--plan", plan,
                                "--stub-script", stub, "--mode", "quick", *store)
        self.assertEqual(code, 1)
        self.assertIn("state failed", out)
        code, out, _ = self.cli("orchestrate", "--root", self.repo, "--plan", two,
                                "--mode", "quick", "--stub-script", stub, "--max-calls", "1",
                                *store, "--format", "json")
        self.assertEqual(code, 1)
        halted = json.loads(out)
        self.assertEqual(halted["stopReason"], "budget exceeded: calls")
        code, out, _ = self.cli("orchestrate-pause", "--root", self.repo, halted["runId"],
                                *store)
        self.assertEqual((code, "state paused" in out), (0, True))
        code, out, _ = self.cli("orchestrate-resume", "--root", self.repo, halted["runId"],
                                "--stub-script", stub, "--max-calls", "1", *store)
        self.assertEqual(code, 1)
        code, _, err = self.cli("orchestrate-resume", "--root", self.repo, halted["runId"],
                                "--runtime", "claude", *store)
        self.assertEqual(code, 2)
        self.assertIn("started with the stub runtime", err)
        code, out, _ = self.cli("orchestrate-cancel", "--root", self.repo, halted["runId"],
                                *store)
        self.assertEqual((code, "state cancelled" in out), (0, True))
        code, _, err = self.cli("orchestrate-resume", "--root", self.repo, halted["runId"],
                                *store)
        self.assertEqual(code, 2)
        self.assertIn("cannot be resumed", err)


# Specialist routing and mandatory security review (ORCH-04)

TOOLKIT = HERE.parent
BINDER = registry.CapabilityBinder.from_root(TOOLKIT)
SECURITY = ["security-reviewer"]


def asset_sha(relative):
    return hashlib.sha256((TOOLKIT / relative).read_bytes()).hexdigest()


class UnavailableBinder(registry.CapabilityBinder):
    """A binder whose security reviewer cannot be supplied: at the preflight
    check when `at_check` is set, otherwise only when it is bound after the
    first `good_binds` successful binds (the preflight binds it once)."""

    def __init__(self, at_check=True, good_binds=1):
        super().__init__(BINDER.registry, BINDER.wiring)
        self.at_check = at_check
        self.good_binds = good_binds

    def _missing(self, specialist):
        return [{"kind": "agent", "name": specialist, "code": "absent",
                 "reason": "agent %s is not in the capability inventory" % specialist}]

    def check(self, specialist, skills=(), output_kinds=None):
        if self.at_check and specialist == "android-security-reviewer":
            return self._missing(specialist)
        return super().check(specialist, skills, output_kinds)

    def bind(self, specialist, skills=(), output_kinds=None):
        if specialist == "android-security-reviewer" and self.good_binds > 0:
            self.good_binds -= 1
        elif specialist == "android-security-reviewer":
            return {"specialist": None, "skills": [], "outputKind": None,
                    "blockers": self._missing(specialist)}
        return super().bind(specialist, skills, output_kinds)


class RoutingBase(Base):
    binder = BINDER

    def orchestrator(self, runtime_impl, hook=None):
        redactor = rt.Redactor([(str(self.repo), "<project>"), (str(self.tmp), "<tmp>")])
        return orch.Orchestrator(self.store, runtime_impl, inspector=inspect_project.inspect,
                                 hook=hook, redactor=redactor, verify_timeout=60,
                                 binder=self.binder)

    def events(self, state, event_type):
        path = self.store.run_dir(state["runId"]) / "recording" / "events.jsonl"
        rows = [json.loads(line) for line in path.read_text(encoding="utf-8").splitlines()]
        return [r for r in rows if r["event_type"] == event_type]


class CapabilityPlanCase(PlanCase):
    def test_capability_declarations_are_validated(self):
        cases = {
            "specialist must be a canonical agent name": {"specialist": "Data Impl"},
            "skills must be a list": {"skills": "room"},
            "lists a skill twice": {"skills": ["room", "room"]},
            "at most 2 are selected": {"skills": ["room", "networking", "offline-first"]},
            "the supported mandatory review is security-reviewer":
                {"requiredReviews": ["reviewer"]},
            "lists a review twice": {"requiredReviews": SECURITY * 2},
            "suggestedCapabilities must be": {"suggestedCapabilities": [{"kind": "x"}]},
        }
        for text, extra in cases.items():
            with self.subTest(text):
                found = self.problems(tasks=[task("T1", ["app/"], **extra)])
                self.assertTrue(any(text in p for p in found), found)
        found = self.problems(workflow="explain",
                              tasks=[task("T1", ["app/"], requiredReviews=SECURITY)])
        self.assertTrue(any("needs a writing workflow" in p for p in found), found)

    def test_an_undeclared_task_keeps_its_shape_and_digest(self):
        plan = self.plan(task("T1", ["app/"]))
        self.assertFalse({"specialist", "skills", "requiredReviews",
                          "suggestedCapabilities"} & set(plan["tasks"][0]))
        declared = self.plan(task("T1", ["app/"], specialist="data-impl", skills=["room"],
                                  requiredReviews=SECURITY,
                                  suggestedCapabilities=[{"kind": "skill", "name": "room"}]))
        self.assertEqual(declared["tasks"][0]["specialist"], "data-impl")
        self.assertEqual(declared["tasks"][0]["requiredReviews"], SECURITY)
        self.assertNotEqual(orch.plan_digest(plan), orch.plan_digest(declared))

    def test_the_single_agent_baseline_keeps_mandatory_reviews(self):
        plan = self.plan(task("T1", ["a/"], requiredReviews=SECURITY, specialist="data-impl"),
                         task("T2", ["b/"]))
        baseline = orch.single_agent_plan(plan)["tasks"][0]
        self.assertEqual(baseline["requiredReviews"], SECURITY)
        self.assertNotIn("specialist", baseline)

    def test_constants_agree_with_the_registry(self):
        self.assertEqual(orch.MAX_TASK_SKILLS, registry.MAX_SELECTED_SKILLS)
        self.assertEqual(orch.GUIDANCE_BUDGET_BYTES, registry.GUIDANCE_BUDGET_BYTES)


class SpecialistRoutingCase(RoutingBase):
    def test_a_declared_specialist_and_skills_reach_the_session(self):
        runtime_impl = Recording(rt.StubRuntime({"T1:implementer":
                                                 edit("app/src/main/A.kt", "x\n")}))
        state, _, _ = self.run_plan({}, task("T1", ["app/src/main/"], specialist="data-impl",
                                             skills=["room", "offline-first"]),
                                    runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED)
        request = next(r for r in runtime_impl.requests if r["role"] == "implementer")
        binding = request["capabilityBinding"]
        self.assertEqual(binding["executionRole"], "implementer")
        self.assertEqual(binding["selected"], {"specialist": "data-impl",
                                               "skills": ["room", "offline-first"],
                                               "source": "plan"})
        supplied = binding["supplied"]
        self.assertEqual(supplied["via"], "headless-prompt")
        self.assertEqual(supplied["specialist"]["name"], "data-impl")
        self.assertEqual(supplied["specialist"]["sha256"],
                         asset_sha(".claude/agents/data-impl.md"))
        self.assertEqual([s["name"] for s in supplied["skills"]], ["room", "offline-first"])
        self.assertEqual(supplied["skills"][0]["sha256"],
                         asset_sha(".claude/skills/room/SKILL.md"))
        self.assertLessEqual(supplied["bytes"], supplied["budgetBytes"])
        self.assertEqual(binding["expectedOutput"], "implementation-result")
        self.assertIs(binding["nativeSubagentInvoked"], False)
        self.assertEqual(binding["notSupplied"], [])
        # The guidance is in the prompt, after the role's own authority.
        prompt = rt.build_prompt(request)
        self.assertIn("Specialist guidance: data-impl (sha256 %s)"
                      % supplied["specialist"]["sha256"], prompt)
        self.assertIn("Skill context: room", prompt)
        self.assertLess(prompt.index("You may create or edit files only under"),
                        prompt.index(rt.GUIDANCE_PREAMBLE))
        # The execution role's authority is unchanged by the selection.
        self.assertEqual(request["tools"], rt.tools_for("implementer"))
        self.assertEqual(request["permissionRules"], rt.write_rules(["app/src/main/"]))
        argv = rt.claude_argv("claude", request)
        flags = argv[:argv.index("--")]
        denied = flags[flags.index("--disallowedTools") + 1:flags.index("--strict-mcp-config")]
        self.assertIn("Agent", denied)
        self.assertIn("Task", denied)
        # The checkpoint and the recording keep names and digests, never the text.
        saved = self.store.load(state["runId"])
        attempt = saved["tasks"]["T1"]["attempts"][0]
        self.assertEqual(attempt["capabilityBinding"], binding)
        self.assertNotIn(request["guidance"][0]["text"][:200], json.dumps(saved))
        dispatched = [e for e in self.events(state, "agent_dispatched")
                      if e["payload"]["role"] == "implementer"]
        self.assertEqual(dispatched[0]["payload"]["capabilityBinding"], binding)
        summary = json.loads((self.store.run_dir(state["runId"]) / "recording" /
                              "run-summary.json").read_text(encoding="utf-8"))
        self.assertEqual(summary["capabilities"]["suppliedSpecialists"]["data-impl"], 1)
        self.assertEqual(summary["capabilities"]["nativeSubagentInvoked"], 0)

    def test_suggested_selected_and_supplied_are_recorded_apart(self):
        runtime_impl = Recording(rt.StubRuntime({"T1:implementer":
                                                 edit("app/src/main/A.kt", "x\n")}))
        suggested = [{"kind": "skill", "name": "material3"},
                     {"kind": "agent", "name": "ui-impl"}]
        self.run_plan({}, task("T1", ["app/src/main/"], specialist="data-impl",
                               suggestedCapabilities=suggested),
                      runtime_impl=runtime_impl, mode="quick")
        binding = runtime_impl.requests[0]["capabilityBinding"]
        self.assertEqual(binding["suggested"], suggested)
        self.assertEqual(binding["selected"]["specialist"], "data-impl")
        self.assertEqual(binding["supplied"]["specialist"]["name"], "data-impl")
        self.assertEqual(binding["supplied"]["skills"], [])

    def test_without_a_declaration_each_role_gets_its_own_specialist(self):
        runtime_impl = Recording(rt.StubRuntime({"T1:implementer":
                                                 edit("app/src/main/A.kt", "x\n")}))
        state, _, _ = self.run_plan({}, task("T1", ["app/src/main/"]),
                                    runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED)
        by_role = {r["role"]: r["capabilityBinding"] for r in runtime_impl.requests}
        self.assertEqual(by_role["implementer"]["selected"]["source"], "role-default")
        self.assertEqual(by_role["implementer"]["supplied"]["specialist"]["name"],
                         "android-developer")
        self.assertEqual(by_role["reviewer"]["supplied"]["specialist"]["name"],
                         "android-reviewer")
        self.assertEqual(by_role["reviewer"]["expectedOutput"], "review-findings")
        self.assertFalse(by_role["reviewer"]["required"])

    def test_required_capabilities_that_cannot_be_supplied_block_the_run(self):
        cases = {
            "absent": {"specialist": "no-such-agent"},
            "incompatible": {"specialist": "android-security-reviewer"},
            "disabled": {"skills": ["wear-compose-m3"]},
            "unresolved": {"specialist": "data-impl", "skills": ["material3"]},
        }
        for code, extra in cases.items():
            with self.subTest(code):
                state, stub, _ = self.run_plan({}, task("T1", ["app/src/main/"], **extra),
                                               mode="quick")
                self.assertEqual(state["state"], orch.BLOCKED)
                self.assertEqual(stub.calls, [])
                self.assertEqual([b["code"] for b in state["capabilityBlockers"]], [code])
                self.assertIn("required capabilities are not available", state["stopReason"])
                self.assertEqual(state["tasks"]["T1"]["status"], "queued")
                issues = self.events(state, "issue_raised")
                self.assertEqual(issues[-1]["payload"]["category"], "capability")
                self.assert_project_untouched()

    def test_without_a_binder_declared_capabilities_block(self):
        self.binder = None
        state, stub, _ = self.run_plan({}, task("T1", ["app/src/main/"],
                                               specialist="data-impl"), mode="quick")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertEqual(stub.calls, [])
        self.assertEqual(state["capabilityBlockers"][0]["kind"], "binder")

    def test_without_a_binder_an_undeclared_plan_runs_as_before(self):
        self.binder = None
        runtime_impl = Recording(rt.StubRuntime({"T1:implementer":
                                                 edit("app/src/main/A.kt", "x\n")}))
        state, _, _ = self.run_plan({}, task("T1", ["app/src/main/"]), mode="quick",
                                    runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED)
        binding = runtime_impl.requests[0]["capabilityBinding"]
        self.assertEqual(binding["supplied"]["via"], "none")
        self.assertEqual(binding["notSupplied"][0]["reason"],
                         "no capability binder is configured")
        self.assertNotIn("guidance", runtime_impl.requests[0])
        self.assertNotIn(rt.GUIDANCE_PREAMBLE, rt.build_prompt(runtime_impl.requests[0]))


class MandatoryReviewCase(RoutingBase):
    EDIT = {"T1:implementer": edit("app/src/main/A.kt", "x\n"),
            "T2:implementer": edit("app/src/main/B.kt", "y\n")}

    def security_calls(self, stub, task_id="T1"):
        return [c for c in stub.calls if c[0] == task_id and c[1] == "security-reviewer"]

    def test_sufficient_budget_requires_and_binds_the_security_review(self):
        state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                       requiredReviews=SECURITY))
        self.assertEqual(state["state"], orch.COMPLETED)
        record = state["tasks"]["T1"]
        self.assertEqual(record["roles"], ["implementer", "reviewer", "security-reviewer"])
        self.assertEqual(state["allocation"]["mandatory"], {"T1": SECURITY})
        self.assertIsNone(state["allocation"]["insufficient"])
        self.assertEqual(len(self.security_calls(stub)), 1)
        verdict = record["reviewGate"]["verdicts"]["security-reviewer"]
        self.assertEqual(verdict["verdict"], "approve")
        self.assertEqual(verdict["patchSha256"], record["patchSha256"])
        self.assertEqual(verdict["revision"], record["head"])
        self.assertEqual(verdict["specialist"], "android-security-reviewer")
        self.assertEqual(verdict["specialistSha256"],
                         asset_sha(".claude/agents/android-security-reviewer.md"))
        self.assertTrue(verdict["independent"])
        self.assertEqual(record["approval"]["requiredReviews"], SECURITY)
        self.assertEqual(orch.gate_problems(state), [])
        reviews = [e for e in self.events(state, "verification_run")
                   if e["payload"].get("mandatoryReview")]
        self.assertEqual([e["status"] for e in reviews], ["approve"])

    def test_every_mode_keeps_the_mandatory_review(self):
        for mode in rt.MODES:
            with self.subTest(mode):
                self.setUp()
                state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                               requiredReviews=SECURITY),
                                               mode=mode)
                self.assertEqual(state["state"], orch.COMPLETED)
                self.assertIn("security-reviewer", state["tasks"]["T1"]["roles"])
                self.assertEqual(len(self.security_calls(stub)), 1)

    def test_quick_mode_retains_the_requirement(self):
        state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                       requiredReviews=SECURITY), mode="quick")
        self.assertEqual(state["tasks"]["T1"]["roles"], ["implementer", "security-reviewer"])
        self.assertEqual(stub.calls, [("T1", "implementer", 1), ("T1", "security-reviewer", 1)])
        self.assertEqual(state["state"], orch.COMPLETED)

    def test_insufficient_call_budget_halts_before_any_dispatch(self):
        state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                       requiredReviews=SECURITY),
                                       mode="quick", overrides={"maxCalls": 1})
        self.assertEqual(state["state"], orch.HALTED)
        self.assertIn("budget insufficient for the mandatory reviews", state["stopReason"])
        self.assertIn("mandatory reviews need 2 calls", state["allocation"]["insufficient"])
        self.assertEqual(state["tasks"]["T1"]["roles"], ["implementer", "security-reviewer"])
        self.assertEqual(stub.calls, [])
        self.assert_project_untouched()

    def test_optional_roles_are_dropped_but_the_mandatory_review_is_kept(self):
        state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                       requiredReviews=SECURITY),
                                       mode="standard", overrides={"maxCalls": 2})
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["allocation"]["dropped"],
                         [{"role": "reviewer", "reason": "estimated calls exceed maxCalls"}])
        self.assertEqual(state["tasks"]["T1"]["roles"], ["implementer", "security-reviewer"])
        self.assertEqual(len(self.security_calls(stub)), 1)

    def test_an_unavailable_security_reviewer_blocks_before_dispatch(self):
        self.binder = UnavailableBinder(at_check=True)
        state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                       requiredReviews=SECURITY), mode="quick")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertEqual(stub.calls, [])
        self.assertEqual(state["capabilityBlockers"][0]["role"], "security-reviewer")
        self.assertEqual(state["integrationHead"], self.base)

    def test_a_security_reviewer_lost_mid_run_leaves_the_gate_closed(self):
        self.binder = UnavailableBinder(at_check=False)
        state, stub, engine = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                            requiredReviews=SECURITY),
                                            mode="quick")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertIn("the mandatory security-reviewer review is unavailable",
                      state["stopReason"])
        self.assertEqual(stub.calls, [("T1", "implementer", 1)])
        record = state["tasks"]["T1"]
        self.assertEqual(record["status"], "queued")
        self.assertIsNone(record["approval"])
        self.assertEqual(record["reviewGate"]["verdicts"]["security-reviewer"]["verdict"],
                         "unavailable")
        self.assertEqual(state["integrationHead"], self.base)
        self.assertIsNone(state["final"])
        # Once the reviewer is available again, resume reruns the task with it.
        self.binder = BINDER
        resumed = self.orchestrator(stub).resume(self.repo, state["runId"])
        self.assertEqual(resumed["state"], orch.COMPLETED)
        self.assertEqual(len(self.security_calls(stub)), 1)

    def test_unreadable_required_guidance_blocks_at_the_preflight(self):
        # The metadata check passes; reading the asset fails (B139-04).
        self.binder = UnavailableBinder(at_check=False, good_binds=0)
        state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                       requiredReviews=SECURITY), mode="quick")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertEqual(stub.calls, [])
        self.assertEqual(state["capabilityBlockers"][0]["role"], "security-reviewer")
        self.assert_project_untouched()

    def test_required_guidance_over_the_budget_blocks_at_the_preflight(self):
        with mock.patch.object(orch, "GUIDANCE_BUDGET_BYTES", 64):
            state, stub, _ = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                           requiredReviews=SECURITY),
                                           mode="quick")
        self.assertEqual(state["state"], orch.BLOCKED)
        self.assertEqual(stub.calls, [])
        self.assertEqual({b["code"] for b in state["capabilityBlockers"]}, {"budget"})

    def test_exhausted_cost_halts_before_the_mandatory_review(self):
        script = dict(self.EDIT)
        script["T1:implementer"] = dict(script["T1:implementer"], usage={"costUsd": 5.0})
        state, stub, engine = self.run_plan(script, task("T1", ["app/src/main/A.kt"],
                                                         requiredReviews=SECURITY),
                                            mode="quick", overrides={"maxCostUsd": 1.0})
        self.assertEqual(state["state"], orch.HALTED)
        self.assertIn("before the mandatory security-reviewer review", state["stopReason"])
        self.assertIn("cost", state["stopReason"])
        self.assertEqual(stub.calls, [("T1", "implementer", 1)])
        record = state["tasks"]["T1"]
        self.assertEqual(record["status"], "queued")
        self.assertIsNone(record["approval"])
        self.assertEqual(record["reviewGate"]["verdicts"], {})
        self.assertEqual(state["integrationHead"], self.base)
        saved = self.store.load(state["runId"])
        self.assertEqual(saved["tasks"]["T1"]["requiredReviews"], SECURITY)
        # Resume with more budget runs the task again with its mandatory review.
        script["T1:implementer"] = self.EDIT["T1:implementer"]
        resumed = engine.resume(self.repo, state["runId"], {"maxCostUsd": 20.0})
        self.assertEqual(resumed["state"], orch.COMPLETED)
        self.assertEqual(len(self.security_calls(stub)), 1)

    def test_a_rebased_patch_needs_a_review_of_the_integrated_revision(self):
        # T1 integrates while T2 is still running; T2's mandatory approval is
        # bound to its own head, so integration on the new base is refused and
        # T2 runs again there (B139-02).
        def slow_t2(request):
            if request["taskId"] == "T2" and request["role"] == "implementer" \
                    and request["attempt"] == 1:
                time.sleep(0.5)
        runtime_impl = Recording(rt.StubRuntime(self.EDIT), before=slow_t2)
        state, _, _ = self.run_plan(None, task("T1", ["app/src/main/A.kt"]),
                                    task("T2", ["app/src/main/B.kt"], requiredReviews=SECURITY),
                                    runtime_impl=runtime_impl)
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        self.assertEqual(runtime_impl.peak, 2)
        record = state["tasks"]["T2"]
        self.assertIn("integration would produce a new revision",
                      record["attempts"][0]["reason"])
        self.assertEqual(record["base"], state["tasks"]["T1"]["integratedHead"])
        self.assertEqual(record["integratedHead"], record["head"])
        verdict = record["reviewGate"]["verdicts"]["security-reviewer"]
        self.assertEqual(verdict["revision"], record["integratedHead"])
        self.assertEqual(verdict["attempt"], 2)
        self.assertEqual(state["metrics"]["invalidatedApprovals"], 1)

    def test_plan_policy_makes_every_task_carry_the_mandatory_review(self):
        plan = self.plan(task("T1", ["app/src/main/A.kt"]), task("T2", ["app/src/main/B.kt"]),
                         requiredReviews=SECURITY)
        self.assertEqual([t["requiredReviews"] for t in plan["tasks"]], [SECURITY, SECURITY])
        _, problems = orch.load_plan({"version": 1, "workflow": "feature",
                                      "requiredReviews": ["reviewer"],
                                      "tasks": [task("T1", ["app/"])]})
        self.assertTrue(any(p.startswith("plan requiredReviews names") for p in problems))
        engine = self.orchestrator(rt.StubRuntime(self.EDIT))
        state = engine.start(self.repo, plan, "quick")
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        self.assertEqual(state["allocation"]["mandatory"], {"T1": SECURITY, "T2": SECURITY})

    def test_a_failed_security_review_does_not_satisfy_the_gate(self):
        script = dict(self.EDIT, **{"T1:security-reviewer": {"status": "failed"}})
        state, _, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"],
                                                 requiredReviews=SECURITY), mode="quick")
        self.assertEqual(state["state"], orch.FAILED)
        record = state["tasks"]["T1"]
        self.assertEqual(record["reviewGate"]["verdicts"]["security-reviewer"]["verdict"],
                         "failed")
        self.assertIsNone(record["approval"])
        self.assertEqual(state["integrationHead"], self.base)

    def test_a_rejected_patch_is_not_integrated(self):
        script = dict(self.EDIT, **{"T1:security-reviewer": {"verdict": "changes_requested",
                                                             "summary": "exported"}})
        state, stub, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"],
                                                    requiredReviews=SECURITY))
        self.assertEqual(state["state"], orch.FAILED)
        self.assertEqual(len(self.implementer_calls(stub, "T1")), 2)
        self.assertEqual(len(self.security_calls(stub)), 2)
        record = state["tasks"]["T1"]
        self.assertIn("security-reviewer requested changes", record["reason"])
        self.assertIsNone(record["approval"])
        self.assertEqual([v["verdict"] for v in record["reviewGate"]["stale"]],
                         ["changes_requested"])
        self.assertEqual(state["integrationHead"], self.base)
        self.assertIsNone(state["final"])

    def test_a_stale_security_approval_needs_a_fresh_review(self):
        script = dict(self.EDIT, **{"T1:security-reviewer": [
            {"override": {"leaseToken": 99}}, {}]})
        state, stub, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"],
                                                    requiredReviews=SECURITY))
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(len(self.security_calls(stub)), 2)
        gate = state["tasks"]["T1"]["reviewGate"]
        self.assertEqual([v["verdict"] for v in gate["stale"]], ["stale"])
        self.assertEqual(gate["verdicts"]["security-reviewer"]["attempt"], 2)

    def test_an_approval_with_a_stale_security_verdict_is_refused(self):
        state, _, engine = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                         requiredReviews=SECURITY),
                                         mode="quick", require_approval=True)
        self.assertEqual(state["state"], orch.WAITING_APPROVAL)
        saved = self.store.load(state["runId"])
        saved["tasks"]["T1"]["reviewGate"]["verdicts"]["security-reviewer"][
            "patchSha256"] = "0" * 64
        self.store.save(saved)
        with self.assertRaises(orch.OrchestratorError) as raised:
            engine.approve(self.repo, state["runId"], state["final"]["patchSha256"])
        self.assertIn("mandatory security-reviewer review is stale", str(raised.exception))

    def test_resume_after_budget_exhaustion_keeps_the_obligation(self):
        script = dict(self.EDIT, **{"T1:security-reviewer": [
            {"verdict": "changes_requested"}, {}]})
        tasks = (task("T1", ["app/src/main/A.kt"], requiredReviews=SECURITY),
                 task("T2", ["app/src/main/B.kt"], ["T1"], requiredReviews=SECURITY))
        state, stub, engine = self.run_plan(script, *tasks, overrides={"maxCalls": 5})
        self.assertEqual(state["state"], orch.HALTED)
        self.assertEqual(state["tasks"]["T1"]["status"], "accepted")
        self.assertEqual(state["tasks"]["T2"]["status"], "queued")
        saved = self.store.load(state["runId"])
        self.assertEqual(saved["tasks"]["T2"]["requiredReviews"], SECURITY)
        self.assertIn("security-reviewer", saved["tasks"]["T2"]["roles"])
        # Raising the ceiling a little is still not enough for T2 and its review.
        again = engine.resume(self.repo, state["runId"], {"maxCalls": 5})
        self.assertEqual(again["state"], orch.HALTED)
        self.assertIn("mandatory reviews", again["stopReason"])
        resumed = engine.resume(self.repo, state["runId"], {"maxCalls": 10})
        self.assertEqual(resumed["state"], orch.COMPLETED)
        self.assertEqual(len(self.security_calls(stub, "T2")), 1)
        self.assertEqual(
            resumed["tasks"]["T2"]["reviewGate"]["verdicts"]["security-reviewer"]["verdict"],
            "approve")

    def test_resume_refuses_a_checkpoint_that_lost_the_obligation(self):
        state, _, engine = self.run_plan(self.EDIT, task("T1", ["app/src/main/A.kt"],
                                                         requiredReviews=SECURITY),
                                         mode="quick", overrides={"maxCalls": 1})
        saved = self.store.load(state["runId"])
        saved["tasks"]["T1"]["requiredReviews"] = []
        saved["tasks"]["T1"]["roles"] = ["implementer"]
        self.store.save(saved)
        with self.assertRaises(orch.OrchestratorError) as raised:
            engine.resume(self.repo, state["runId"], {"maxCalls": 10})
        self.assertIn("mandatory reviews", str(raised.exception))

    def test_optional_review_with_a_limited_budget_keeps_the_disclosed_fallback(self):
        script = {"T1:implementer": edit("app/src/main/security/K.kt", "k\n")}
        state, stub, _ = self.run_plan(script, task("T1", ["app/src/main/security/"]),
                                       mode="enterprise", overrides={"maxCalls": 1})
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual([d["role"] for d in state["allocation"]["dropped"]],
                         ["security-reviewer", "architect", "reviewer"])
        self.assertNotIn("mandatory", state["allocation"])
        self.assertEqual(state["tasks"]["T1"]["requiredReviews"], [])
        self.assertNotIn("reviewGate", state["tasks"]["T1"])
        self.assertEqual(stub.calls, [("T1", "implementer", 1)])



# Specialist orchestration validation campaign (ORCH-06)

class SecurityRegressionMatrixCase(RoutingBase):
    """Every mandatory security review regression scenario in every execution
    mode, for the multi-agent plan and its single-agent baseline (DEC-13)."""

    EDIT = MandatoryReviewCase.EDIT
    BASELINE_EDIT = {"BASELINE:implementer": edit("app/src/main/A.kt", "x\n")}
    OUTCOMES = ("approve", "changes_requested", "failed", "unavailable", "budget")

    def scenario(self, mode, pattern, outcome):
        task_id = "BASELINE" if pattern == "single-agent" else "T1"
        script = dict(self.EDIT, **self.BASELINE_EDIT)
        overrides = None
        self.binder = BINDER
        if outcome == "changes_requested":
            script["%s:security-reviewer" % task_id] = {"verdict": "changes_requested"}
        elif outcome == "failed":
            script["%s:security-reviewer" % task_id] = {"status": "failed"}
        elif outcome == "unavailable":
            self.binder = UnavailableBinder(at_check=False)
        elif outcome == "budget":
            overrides = {"maxCalls": 1}
        state, stub, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"],
                                                    requiredReviews=SECURITY),
                                       mode=mode, overrides=overrides, pattern=pattern)
        return state, stub, task_id

    def test_no_mode_or_pattern_integrates_without_an_approving_security_verdict(self):
        expected = {"approve": orch.COMPLETED, "changes_requested": orch.FAILED,
                    "failed": orch.FAILED, "unavailable": orch.BLOCKED,
                    "budget": orch.HALTED}
        for mode in rt.MODES:
            for pattern in orch.PATTERNS:
                for outcome in self.OUTCOMES:
                    with self.subTest(mode=mode, pattern=pattern, outcome=outcome):
                        self.setUp()
                        state, stub, task_id = self.scenario(mode, pattern, outcome)
                        self.assertEqual(state["state"], expected[outcome])
                        record = state["tasks"][task_id]
                        self.assertEqual(record["requiredReviews"], SECURITY)
                        self.assertIn("security-reviewer", record["roles"])
                        reviews = [c for c in stub.calls if c[1] == "security-reviewer"]
                        if outcome == "approve":
                            self.assertGreaterEqual(len(reviews), 1)
                            self.assertEqual(orch.gate_problems(state), [])
                            self.assertNotEqual(state["integrationHead"], self.base)
                            verdict = record["reviewGate"]["verdicts"]["security-reviewer"]
                            self.assertEqual(verdict["patchSha256"], record["patchSha256"])
                            continue
                        # Every other outcome leaves the project and the gate closed.
                        self.assertEqual(state["integrationHead"], self.base)
                        self.assertIsNone(record.get("approval"))
                        self.assertIsNone(state["final"])
                        if outcome == "budget":
                            self.assertEqual(stub.calls, [])
                            self.assertIn("budget insufficient for the mandatory reviews",
                                          state["stopReason"])
                        self.assert_project_untouched()

    def test_resume_of_every_stopped_outcome_keeps_the_obligation(self):
        for outcome in ("unavailable", "budget"):
            with self.subTest(outcome=outcome):
                self.setUp()
                state, stub, _ = self.scenario("quick", "multi-agent", outcome)
                self.binder = BINDER
                resumed = self.orchestrator(stub).resume(self.repo, state["runId"],
                                                         {"maxCalls": 6})
                self.assertEqual(resumed["state"], orch.COMPLETED)
                record = resumed["tasks"]["T1"]
                self.assertEqual(record["requiredReviews"], SECURITY)
                self.assertEqual(
                    record["reviewGate"]["verdicts"]["security-reviewer"]["verdict"], "approve")
                self.assertEqual(len([c for c in stub.calls if c[1] == "implementer"]),
                                 1 if outcome == "budget" else 2)


class CampaignReliabilityCase(RoutingBase):
    """Resume, interruption, stale results and invalidation of a routed run
    with a mandatory review."""

    SCRIPT = {"T1:implementer": edit("app/src/main/A.kt", "x\n"),
              "T2:implementer": edit("app/src/main/B.kt", "y\n")}

    def tasks(self):
        return (task("T1", ["app/src/main/A.kt"], specialist="data-impl", skills=["room"],
                     requiredReviews=SECURITY),
                task("T2", ["app/src/main/B.kt"], ["T1"], specialist="ui-impl",
                     skills=["material3"]))

    def crash_at(self, label):
        def hook(name):
            if name == label:
                raise Crash()
        return hook

    def test_an_interrupted_routed_run_resumes_without_repeating_accepted_work(self):
        stub = Recording(rt.StubRuntime(self.SCRIPT))
        engine = self.orchestrator(stub, self.crash_at("accepted:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "quick")
        run_id = self.store.list_runs()[0]
        saved = self.store.load(run_id)
        self.assertEqual(saved["tasks"]["T1"]["status"], "accepted")
        first = [r["capabilityBinding"] for r in stub.requests]
        resumed = self.orchestrator(stub).resume(self.repo, run_id)
        self.assertEqual(resumed["state"], orch.COMPLETED)
        calls = [(r["taskId"], r["role"]) for r in stub.requests]
        self.assertEqual(calls.count(("T1", "implementer")), 1)
        self.assertEqual(calls.count(("T1", "security-reviewer")), 1)
        self.assertEqual(calls.count(("T2", "implementer")), 1)
        # The routed specialists and their digests are the same after resume.
        t2 = next(r["capabilityBinding"] for r in stub.requests if r["taskId"] == "T2")
        self.assertEqual(t2["supplied"]["specialist"]["name"], "ui-impl")
        self.assertEqual(t2["supplied"]["skills"][0]["sha256"],
                         asset_sha(".claude/skills/material3/SKILL.md"))
        self.assertEqual(first[0]["supplied"]["specialist"]["sha256"],
                         asset_sha(".claude/agents/data-impl.md"))
        self.assertEqual(resumed["tasks"]["T1"]["reviewGate"]["verdicts"][
            "security-reviewer"]["verdict"], "approve")
        self.assertEqual(orch.gate_problems(resumed), [])

    def test_a_lease_interrupted_in_flight_is_reclaimed_and_its_late_answer_is_stale(self):
        stub = Recording(rt.StubRuntime(self.SCRIPT))
        engine = self.orchestrator(stub, self.crash_at("dispatched:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(*self.tasks()), "quick")
        run_id = self.store.list_runs()[0]
        saved = self.store.load(run_id)
        self.assertEqual(saved["tasks"]["T1"]["status"], "running")
        old_token = saved["tasks"]["T1"]["leaseToken"]
        resumed = self.orchestrator(stub).resume(self.repo, run_id)
        self.assertEqual(resumed["state"], orch.COMPLETED)
        record = resumed["tasks"]["T1"]
        self.assertEqual(record["attempts"][0]["status"], "interrupted")
        self.assertGreater(record["leaseToken"], old_token)
        verdict = record["reviewGate"]["verdicts"]["security-reviewer"]
        self.assertEqual(verdict["leaseToken"], record["leaseToken"])
        self.assertEqual(verdict["patchSha256"], record["patchSha256"])

    def test_a_new_attempt_invalidates_the_earlier_security_verdict(self):
        script = dict(self.SCRIPT, **{"T1:security-reviewer": [
            {"verdict": "changes_requested"}, {}]})
        state, stub, _ = self.run_plan(script, *self.tasks(), mode="standard")
        self.assertEqual(state["state"], orch.COMPLETED)
        gate = state["tasks"]["T1"]["reviewGate"]
        self.assertEqual([(v["verdict"], v["attempt"]) for v in gate["stale"]],
                         [("changes_requested", 1)])
        self.assertEqual(gate["verdicts"]["security-reviewer"]["attempt"], 2)
        self.assertEqual(gate["verdicts"]["security-reviewer"]["patchSha256"],
                         state["tasks"]["T1"]["patchSha256"])


AGREEMENT = {"questions": [{"question": "Who may export?", "answer": "Signed-in owners only"}],
             "acceptanceCriteria": ["Export writes one CSV file"],
             "capabilities": ["android-security-reviewer"]}


class HandoffAgreementCase(CliCase):
    """B140-01: the accepted plan survives the interactive-to-durable handoff."""

    def agreed_plan(self, **extra):
        return dict({"version": 1, "workflow": "feature", "title": "Export",
                     "agreement": AGREEMENT, "tasks": [dict(
                         task("T1", ["app/src/main/"]), specialist="android-security-reviewer",
                         requiredReviews=["security-reviewer"])]}, **extra)

    def test_agreement_is_validated_and_preserved(self):
        plan, problems = orch.load_plan(self.agreed_plan())
        self.assertEqual(problems, [])
        self.assertEqual(plan["agreement"], AGREEMENT)
        self.assertEqual(plan["tasks"][0]["requiredReviews"], ["security-reviewer"])
        bad = {"questions": [{"question": "Scope?", "answer": " "}],
               "acceptanceCriteria": [], "capabilities": ["room-migration-planner"],
               "extra": 1}
        found = orch.load_plan(self.agreed_plan(agreement=bad))[1]
        self.assertEqual(len(found), 4, found)
        self.assertTrue(any("not assigned to any task" in p for p in found))
        self.assertIn("plan agreement must be an object",
                      orch.load_plan(self.agreed_plan(agreement=[]))[1])

    def test_agreement_reaches_every_session_packet(self):
        engine = self.orchestrator(rt.StubRuntime({}))
        plan = orch.load_plan(self.agreed_plan())[0]
        state = {"runId": "ORC-0123456789ab", "workflow": "feature", "tasks": {},
                 "profile": {"summary": {}}, "plan": plan}
        packet = json.dumps(engine._packet(state, plan["tasks"][0], "implementer"))
        self.assertIn("Signed-in owners only", packet)
        self.assertIn("Export writes one CSV file", packet)

    def test_plan_digest_binds_the_run_to_the_agreed_plan(self):
        path = self.file("plan.json", self.agreed_plan())
        agreed = hashlib.sha256(path.read_bytes()).hexdigest()
        stub = self.file("stub.json", {"T1:implementer": edit("app/src/main/A.kt", "x\n")})
        store = self.tmp / "store"
        path.write_text(json.dumps(self.agreed_plan(title="Changed")), encoding="utf-8")
        code, _, err = self.cli("orchestrate", "--root", self.repo, "--plan", path,
                                "--store", store, "--stub-script", stub,
                                "--plan-sha256", agreed, "--format", "json")
        self.assertEqual(code, 2)
        self.assertIn("not the agreed", err)
        self.assertFalse(store.exists() and any(store.rglob("*.json")))
        self.assert_project_untouched()
        path.write_text(json.dumps(self.agreed_plan()), encoding="utf-8")
        code, out, err = self.cli("orchestrate", "--root", self.repo, "--plan", path,
                                  "--store", store, "--stub-script", stub, "--mode", "quick",
                                  "--plan-sha256", agreed, "--require-approval",
                                  "--format", "json")
        self.assertNotEqual(code, 2, err)
        document = json.loads(out)
        self.assertEqual(document["tool"], "aat orchestrate")


if __name__ == "__main__":
    unittest.main()
