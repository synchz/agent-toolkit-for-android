"""Tests of the independent verifier. No Gradle is run: a fake runner writes
result files, so these are fixture tests only."""

import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import evidencecheck  # noqa: E402
import verifier  # noqa: E402

SHA = "a" * 40
OTHER = "b" * 40
TASK = ":app:testDebugUnitTest"


def suite(tests=3, failed=0, skipped=0, name="TEST-a.b.C.xml"):
    cases = []
    for index in range(tests):
        body = ""
        if index < failed:
            body = '<failure message="boom"/>'
        elif index < failed + skipped:
            body = "<skipped/>"
        cases.append('<testcase name="t%d" classname="a.b.C">%s</testcase>' % (index, body))
    return name, '<testsuite name="a.b.C" tests="%d">%s</testsuite>' % (tests, "".join(cases))


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.root = Path(self._tmp.name)
        (self.root / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
        self.results = self.root / "app" / "build" / "test-results" / "testDebugUnitTest"
        self.results.mkdir(parents=True)
        self.calls = []
        self.head = (SHA, False)
        self.tree = {"head": SHA, "status": "", "files": {}}

    def write(self, name, text):
        (self.results / name).write_text(text, encoding="utf-8")

    def runner(self, code=0, files=(), raises=None, move_head=None, change_tree=None):
        def run(argv, cwd, timeout):
            self.calls.append((argv, timeout))
            for name, text in files:
                self.write(name, text)
            if move_head:
                self.head = (move_head, False)
            if change_tree:
                self.tree = dict(self.tree, **change_tree)
            if raises:
                raise raises
            return code
        return run

    def verify(self, runner=None, expected=SHA, **kwargs):
        return verifier.verify(
            self.root, kwargs.pop("task", TASK), "C1", expected,
            runner=runner or self.runner(files=[suite()]),
            revision=lambda root: self.head, tree=kwargs.pop("tree", lambda root: self.tree),
            clock=lambda: "2026-01-01T00:00:00Z", **kwargs)

    def assert_verdict(self, result, verdict, failure_class):
        self.assertEqual((result["verdict"], result["failureClass"]), (verdict, failure_class))
        self.assertEqual(result["evidence"]["verdict"], verdict)
        self.assertNotEqual(verdict == verifier.PASSED, bool(failure_class))


@unittest.skipUnless(hasattr(os, "symlink"), "symlinks are not available")
class SymlinkCase(Base):
    def setUp(self):
        super().setUp()
        self._outside = tempfile.TemporaryDirectory()
        self.addCleanup(self._outside.cleanup)
        self.outside = Path(self._outside.name)

    def link(self, target, link):
        try:
            os.symlink(target, link, target_is_directory=Path(target).is_dir())
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symlinks here")

    def test_symlinked_build_directory_is_not_entered(self):
        name, text = suite()
        results = self.outside / "test-results"
        results.mkdir()
        (results / name).write_text(text, encoding="utf-8")
        other = self.root / "lib"
        other.mkdir()
        self.link(self.outside, other / "build")
        result = self.verify(self.runner(0))
        self.assert_verdict(result, "failed", "no-results")
        self.assertTrue((results / name).is_file())
        self.assertEqual(verifier.read_results(self.root, verifier.RESULT_GLOB, {})["files"], 0)

    def test_symlinked_result_directory_is_not_followed_or_cleaned(self):
        name, text = suite()
        target = self.outside / "x"
        target.mkdir()
        (target / name).write_text(text, encoding="utf-8")
        self.link(target, self.results / "linked")
        self.assertEqual(verifier.read_results(self.root, verifier.RESULT_GLOB, {})["files"], 0)
        self.verify(self.runner(0))
        self.assertTrue((target / name).is_file())

    def test_symlinked_result_file_is_removed_and_target_kept(self):
        name, text = suite()
        target = self.outside / "TEST-target.xml"
        target.write_text(text, encoding="utf-8")
        link = self.results / "TEST-link.xml"
        self.link(target, link)
        self.assertEqual(verifier.read_results(self.root, verifier.RESULT_GLOB, {})["files"], 0)
        self.assert_verdict(self.verify(self.runner(0)), "failed", "no-results")
        self.assertFalse(link.is_symlink() or link.exists())
        self.assertEqual(target.read_text(encoding="utf-8"), text)

    def test_normal_results_are_still_counted(self):
        self.link(self.outside, self.root / "elsewhere")
        self.assert_verdict(self.verify(), "passed", "")


class VerdictCase(Base):
    def test_pass(self):
        result = self.verify()
        self.assert_verdict(result, "passed", "")
        evidence = result["evidence"]
        self.assertEqual((evidence["exitCode"], evidence["executedTests"], evidence["revision"]),
                         (0, 3, SHA))
        self.assertEqual(len(evidence["artifactSha256"]), 64)
        self.assertEqual(self.calls[0][0][-1], TASK)
        self.assertEqual(self.calls[0][0][0], str(self.root / "gradlew"))

    def test_failing_test(self):
        for code in (0, 1):
            with self.subTest(code):
                self.assert_verdict(self.verify(self.runner(code, [suite(failed=1)])),
                                    "failed", "test-failure")

    def test_build_failure_without_results(self):
        self.assert_verdict(self.verify(self.runner(1)), "failed", "build-failure")

    def test_zero_tests_never_pass(self):
        empty = ("TEST-e.xml", '<testsuite name="e" tests="0"></testsuite>')
        self.assert_verdict(self.verify(self.runner(0, [empty])), "failed", "no-tests")

    def test_no_result_files_never_pass(self):
        self.assert_verdict(self.verify(self.runner(0)), "failed", "no-results")

    def test_all_skipped_is_skipped_not_passed(self):
        self.assert_verdict(self.verify(self.runner(0, [suite(tests=2, skipped=2)])),
                            "skipped", "all-skipped")

    def test_some_skipped_counts_only_executed_tests(self):
        result = self.verify(self.runner(0, [suite(tests=3, skipped=1)]))
        self.assert_verdict(result, "passed", "")
        self.assertEqual(result["evidence"]["executedTests"], 2)

    def test_stale_result_files_are_not_counted(self):
        self.write(*suite())  # left by an earlier run
        self.assert_verdict(self.verify(self.runner(0)), "failed", "no-results")

    def test_rewritten_result_file_is_counted(self):
        self.write(*suite(tests=1))
        result = self.verify(self.runner(0, [suite(tests=4)]))
        self.assert_verdict(result, "passed", "")
        self.assertEqual(result["evidence"]["executedTests"], 4)

    def test_timeout(self):
        runner = self.runner(raises=subprocess.TimeoutExpired(["x"], 1))
        self.assert_verdict(self.verify(runner), "failed", "timeout")

    def test_cannot_start(self):
        self.assert_verdict(self.verify(self.runner(raises=PermissionError())),
                            "unavailable", "infrastructure")

    def test_malformed_and_hostile_results(self):
        for text in ("<testsuite", "<html/>",
                     '<!DOCTYPE x [<!ENTITY a "b">]><testsuite><testcase name="t"/></testsuite>'):
            with self.subTest(text):
                self.assert_verdict(self.verify(self.runner(0, [("TEST-m.xml", text)])),
                                    "failed", "malformed-results")

    def test_one_good_and_one_bad_file_do_not_pass(self):
        files = [suite(), ("TEST-bad.xml", "<testsuite")]
        self.assert_verdict(self.verify(self.runner(0, files)), "failed", "malformed-results")


class BindingCase(Base):
    def test_stale_revision_is_blocked_and_nothing_runs(self):
        self.assert_verdict(self.verify(expected=OTHER), "blocked", "stale-revision")
        self.assertEqual(self.calls, [])

    def test_revision_moving_during_the_run_is_blocked(self):
        runner = self.runner(0, [suite()], move_head=OTHER)
        self.assert_verdict(self.verify(runner), "blocked", "revision-moved")

    def test_dirty_tree_is_blocked_unless_allowed(self):
        self.head = (SHA, True)
        self.assert_verdict(self.verify(), "blocked", "dirty-tree")
        self.assertEqual(self.calls, [])
        self.assert_verdict(self.verify(allow_dirty=True), "passed", "")

    def test_unknown_revision(self):
        self.head = (None, False)
        self.assert_verdict(self.verify(), "unavailable", "revision-unknown")

    def test_missing_wrapper(self):
        (self.root / "gradlew").unlink()
        self.assert_verdict(self.verify(), "unavailable", "no-wrapper")

    def test_evidence_records_the_tested_revision(self):
        self.assertEqual(self.verify()["evidence"]["revision"], SHA)

    def test_executed_is_true_only_when_gradle_ran(self):
        # A refusal before the run is not an execution, although its exitCode
        # (-1) is the same as a timeout's.
        self.assertTrue(self.verify()["executed"])
        timeout = self.verify(self.runner(raises=subprocess.TimeoutExpired("gradlew", 1)))
        self.assert_verdict(timeout, "failed", "timeout")
        self.assertTrue(timeout["executed"])
        self.assertEqual(timeout["evidence"]["exitCode"], -1)
        refused = [self.verify(expected=OTHER)]
        self.head = (SHA, True)
        refused.append(self.verify())
        self.head = (SHA, False)
        refused.append(self.verify(runner=self.runner(raises=OSError("cannot start"))))
        (self.root / "gradlew").unlink()
        refused.append(self.verify())
        self.assertEqual([r["failureClass"] for r in refused],
                         ["stale-revision", "dirty-tree", "infrastructure", "no-wrapper"])
        for result in refused:
            with self.subTest(result["failureClass"]):
                self.assertFalse(result["executed"])
                self.assertEqual(result["evidence"]["exitCode"], -1)


    def test_stale_results_removed_before_a_failed_launch_are_reported(self):
        # Nothing ran, but the cleanup before the launch did change files.
        self.write("TEST-old.xml", "x")
        rel = (self.results / "TEST-old.xml").relative_to(self.root).as_posix()
        result = self.verify(runner=self.runner(raises=OSError("cannot start")))
        self.assert_verdict(result, "unavailable", "infrastructure")
        self.assertFalse(result["executed"])
        self.assertFalse((self.results / "TEST-old.xml").exists())
        self.assertEqual(result["removedStaleResults"], [rel])
        self.assertEqual(self.verify(expected=OTHER)["removedStaleResults"], [])

    def test_remove_stale_records_each_deletion(self):
        self.write("TEST-a.xml", "x")
        self.write("TEST-b.xml", "y")
        removed = []
        verifier._remove_stale(self.root, verifier.RESULT_GLOB, (), removed)
        self.assertEqual(sorted(Path(r).name for r in removed), ["TEST-a.xml", "TEST-b.xml"])


class TrackedStateCase(Base):
    def test_state_is_recorded_on_a_pass(self):
        result = self.verify()
        self.assert_verdict(result, "passed", "")
        state = result["evidence"]["trackedState"]
        self.assertEqual(state["before"], state["after"])
        self.assertEqual(state["before"], verifier.state_digest(self.tree))
        self.assertEqual(result["evidence"]["skippedTrackedResults"], [])

    def test_a_tracked_file_changing_during_the_run_is_blocked(self):
        runner = self.runner(0, [suite()], change_tree={"files": {"app/Main.kt": "f" * 64}})
        result = self.verify(runner)
        self.assert_verdict(result, "blocked", "tree-changed")
        state = result["evidence"]["trackedState"]
        self.assertNotEqual(state["before"], state["after"])
        self.assertFalse(verifier.gate(result["evidence"], SHA)[0])

    def test_status_change_alone_is_blocked(self):
        runner = self.runner(0, [suite()], change_tree={"status": " M app/Main.kt"})
        self.assert_verdict(self.verify(runner), "blocked", "tree-changed")

    def test_unreadable_state(self):
        self.assert_verdict(self.verify(tree=lambda root: None), "unavailable", "infrastructure")
        self.assertEqual(self.calls, [])
        states = [dict(self.tree), None]
        result = self.verify(tree=lambda root: states.pop(0))
        self.assert_verdict(result, "blocked", "tree-changed")
        self.assertEqual(result["evidence"]["trackedState"]["after"], "")

    def test_tracked_result_files_are_kept_and_not_counted(self):
        name, text = suite(tests=5)
        self.write(name, text)
        tracked = (self.results / name).relative_to(self.root).as_posix()
        self.tree["files"] = {tracked: "0" * 64}
        result = self.verify(self.runner(0, [suite(tests=2, name="TEST-new.xml")]))
        self.assert_verdict(result, "passed", "")
        self.assertEqual(result["evidence"]["executedTests"], 2)
        self.assertEqual(result["evidence"]["skippedTrackedResults"], [tracked])
        self.assertEqual((self.results / name).read_text(encoding="utf-8"), text)

    def test_remove_stale_skips_tracked_paths(self):
        self.write("TEST-tracked.xml", "x")
        self.write("TEST-untracked.xml", "y")
        rel = (self.results / "TEST-tracked.xml").relative_to(self.root).as_posix()
        self.assertEqual(verifier._remove_stale(self.root, verifier.RESULT_GLOB, {rel}), [rel])
        self.assertTrue((self.results / "TEST-tracked.xml").is_file())
        self.assertFalse((self.results / "TEST-untracked.xml").exists())


class RealGitCase(Base):
    """The default revision and tree readers on a real repository."""

    ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
               GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")

    def git(self, *args):
        return subprocess.run(["git", "-C", str(self.root)] + list(args), env=self.ENV,
                              check=True, capture_output=True, text=True).stdout

    def setUp(self):
        super().setUp()
        (self.root / ".gitignore").write_text("build/\n", encoding="utf-8")
        (self.root / "Main.kt").write_text("val a = 1\n", encoding="utf-8")
        self.name, self.text = suite(tests=5, name="TEST-tracked.xml")
        self.write(self.name, self.text)
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("add", "-f", str(self.results / self.name))
        self.git("commit", "-q", "-m", "base")
        self.sha = self.git("rev-parse", "HEAD").strip()

    def real_verify(self, runner):
        return verifier.verify(self.root, TASK, "C1", self.sha, runner=runner,
                               clock=lambda: "2026-01-01T00:00:00Z")

    def test_cleanup_never_touches_a_tracked_result_file(self):
        result = self.real_verify(self.runner(0, [suite(tests=2, name="TEST-new.xml")]))
        self.assert_verdict(result, "passed", "")
        tracked = (self.results / self.name).relative_to(self.root).as_posix()
        self.assertEqual(result["evidence"]["skippedTrackedResults"], [tracked])
        self.assertEqual(result["evidence"]["executedTests"], 2)
        self.assertEqual((self.results / self.name).read_text(encoding="utf-8"), self.text)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_a_tracked_file_edited_by_the_check_is_rejected(self):
        def run(argv, cwd, timeout):
            self.write(*suite(name="TEST-new.xml"))
            (self.root / "Main.kt").write_text("val a = 2\n", encoding="utf-8")
            return 0
        result = self.real_verify(run)
        self.assert_verdict(result, "blocked", "tree-changed")
        self.assertFalse(verifier.gate(result["evidence"], self.sha)[0])

    def test_a_dirty_file_edited_again_is_rejected(self):
        (self.root / "Main.kt").write_text("val a = 3\n", encoding="utf-8")

        def run(argv, cwd, timeout):
            self.write(*suite(name="TEST-new.xml"))
            (self.root / "Main.kt").write_text("val a = 4\n", encoding="utf-8")
            return 0
        result = verifier.verify(self.root, TASK, "C1", self.sha, runner=run, allow_dirty=True)
        self.assert_verdict(result, "blocked", "tree-changed")

    def test_state_of_a_clean_checkout(self):
        state = verifier.tracked_state(self.root)
        self.assertEqual(state["head"], self.sha)
        self.assertEqual(state["status"], "")
        self.assertIn("Main.kt", state["files"])
        below = verifier.tracked_state(self.root / "app")
        self.assertEqual(list(below["files"]), ["build/test-results/testDebugUnitTest/" + self.name])
        with tempfile.TemporaryDirectory() as plain:
            self.assertIsNone(verifier.tracked_state(plain))


class PureJvmTestCase(Base):
    """`:core:domain:test` of a pure JVM module writes build/test-results/test/."""

    def setUp(self):
        super().setUp()
        self.results = self.root / "core" / "domain" / "build" / "test-results" / "test"
        self.results.mkdir(parents=True)

    def test_a_nested_jvm_test_task_passes_and_counts_its_results(self):
        result = self.verify(self.runner(0, files=[suite(tests=4, skipped=1)]),
                             task=":core:domain:test")
        self.assert_verdict(result, "passed", "")
        self.assertEqual(result["evidence"]["executedTests"], 3)
        self.assertEqual(self.calls[0][0], [str(self.root / "gradlew"), ":core:domain:test"])
        self.assertEqual(result["evidence"]["command"], "./gradlew :core:domain:test")
        self.assertEqual(verifier.gate(result["evidence"], SHA), (True, []))

    def test_the_root_test_task_reads_the_root_build_directory(self):
        self.results = self.root / "build" / "test-results" / "test"
        self.results.mkdir(parents=True)
        for task in ("test", ":test"):
            with self.subTest(task=task):
                result = self.verify(self.runner(0, files=[suite(tests=2)]), task=task)
                self.assert_verdict(result, "passed", "")
                self.assertEqual(result["evidence"]["executedTests"], 2)

    def test_stale_jvm_results_are_removed_and_never_count(self):
        self.write(*suite(tests=5, name="TEST-old.xml"))
        result = self.verify(self.runner(0), task=":core:domain:test")
        self.assert_verdict(result, "failed", "no-results")
        self.assertFalse((self.results / "TEST-old.xml").exists())

    def test_a_failing_jvm_test_fails(self):
        result = self.verify(self.runner(1, files=[suite(tests=3, failed=1)]),
                             task=":core:domain:test")
        self.assert_verdict(result, "failed", "test-failure")
        self.assertFalse(verifier.gate(result["evidence"], SHA)[0])

    def test_a_jvm_test_task_with_no_tests_does_not_pass(self):
        result = self.verify(self.runner(0, files=[suite(tests=0)]), task=":core:domain:test")
        self.assert_verdict(result, "failed", "no-tests")


class AllowListCase(Base):
    def test_only_allowed_tasks_run(self):
        for task in ("clean", ":app:testDebugUnitTest; rm -rf /",
                     "--init-script=x.gradle", ":app:publish", "", None):
            with self.subTest(task):
                self.assert_verdict(self.verify(task=task), "blocked", "task-not-allowed")
        self.assertEqual(self.calls, [])

    def test_default_patterns(self):
        for task in (":app:testDebugUnitTest", ":feature:x:testReleaseUnitTest",
                     ":app:lintDebug", ":app:assembleDebug",
                     ":app:connectedDebugAndroidTest"):
            self.assertTrue(verifier.task_allowed(task), task)

    def test_pure_jvm_test_tasks_are_allowed(self):
        for task in ("test", ":test", ":app:test", ":core:domain:test",
                     ":core:domain:model:test", ":feature_x:test", ":core-data:test"):
            with self.subTest(task):
                self.assertTrue(verifier.task_allowed(task), task)

    def test_tasks_that_only_resemble_test_stay_blocked(self):
        for task in ("testClasses", ":core:domain:testClasses", ":core:domain:testFixturesJar",
                     "testFixturesJar", ":app:tests", ":app:testing", ":app:test2",
                     ":app:Test", "test:", ":core:domain:test:", "::test", ":core::test",
                     "core:domain:test", ":core:domain:test --tests x",
                     ":core:domain:test --init-script=x.gradle", "test --offline",
                     ":core:domain:test\n", "\n:core:domain:test", " :core:domain:test",
                     ":core:domain:test;clean", ":core:domain:test&&clean",
                     ":core:domain:test|cat", "$(test)", "`test`", ":core:$x:test",
                     ":core:domain:test>out", "-test", "--test", "-Ptest", "-Dx=test",
                     "--init-script", "publishToMavenLocal", ":lib:publishToMavenLocal",
                     ":lib:publish", ":lib:uploadArchives", "clean", ":app:clean",
                     "cleanTest", ":core:domain:cleanTest", "check", "build",
                     ":core:domain:jar", ":core:domain:compileTestKotlin",
                     ":core:domain:testDebug", "test test", "tasks", "wrapper"):
            with self.subTest(task=task):
                self.assertFalse(verifier.task_allowed(task), task)
                self.assert_verdict(self.verify(task=task), "blocked", "task-not-allowed")
        self.assertEqual(self.calls, [])

    def test_a_task_path_guard_applies_to_project_patterns(self):
        loose = (r".*",)
        self.assertTrue(verifier.task_allowed(":app:check", loose))
        for task in (":app:check --offline", "--init-script=x", ":app:check\n", "a;b", ""):
            with self.subTest(task=task):
                self.assertFalse(verifier.task_allowed(task, loose))

    def test_project_patterns_replace_the_defaults(self):
        self.assertFalse(verifier.task_allowed(":app:lintDebug", (r"^:app:check$",)))
        self.assertTrue(verifier.task_allowed(":app:check", (r"^:app:check$",)))

    def test_prefix_is_recorded_and_applied(self):
        result = self.verify(prefix=["wrapper-tool", "--"])
        self.assertEqual(self.calls[0][0][:2], ["wrapper-tool", "--"])
        self.assertTrue(result["evidence"]["command"].startswith("wrapper-tool -- "))
        self.assertIn("+prefix", result["evidence"]["environment"]["toolchain"])


class GateCase(Base):
    def evidence(self, **changes):
        return dict(self.verify()["evidence"], **changes)

    def test_accepts_real_pass(self):
        self.assertEqual(verifier.gate(self.evidence(), SHA), (True, []))

    def test_false_success_report_is_rejected(self):
        claim = {"status": "passed", "message": "all tests passed"}
        failing = self.verify(self.runner(1, [suite(failed=2)]))["evidence"]
        accepted, reasons = verifier.gate(failing, SHA, claim)
        self.assertFalse(accepted)
        self.assertIn("claim of success contradicts the evidence", reasons)

    def test_claim_cannot_rescue_bad_evidence(self):
        claim = {"status": "success"}
        cases = (self.evidence(verdict="failed"), self.evidence(verdict="skipped"),
                 self.evidence(revision=OTHER), self.evidence(exitCode=1),
                 self.evidence(executedTests=0), self.evidence(exitCode=True),
                 None, {})
        for evidence in cases:
            with self.subTest(evidence):
                self.assertFalse(verifier.gate(evidence, SHA, claim)[0])

    def test_claim_is_not_needed_for_a_real_pass(self):
        self.assertTrue(verifier.gate(self.evidence(), SHA, {"status": "failed"})[0])

    def test_every_record_is_sealed(self):
        results = [self.verify(), self.verify(self.runner(1)), self.verify(task="clean"),
                   self.verify(expected=OTHER)]
        for result in results:
            with self.subTest(result["failureClass"]):
                self.assertEqual(verifier.verify_signature(result["evidence"]), [])
                self.assertEqual(len(result["evidence"]["evidenceSha256"]), 64)

    def test_tampered_or_unsealed_evidence_is_rejected(self):
        failing = self.verify(self.runner(1, [suite(failed=1)]))["evidence"]
        forged = dict(failing, verdict="passed", exitCode=0, executedTests=3)
        accepted, reasons = verifier.gate(forged, SHA)
        self.assertFalse(accepted)
        self.assertEqual(reasons, ["evidence digest does not match its content"])
        unsealed = {k: v for k, v in self.evidence().items() if k != "evidenceSha256"}
        self.assertEqual(verifier.gate(unsealed, SHA), (False, ["evidence has no digest"]))

    def test_every_non_pass_verdict_is_rejected(self):
        for verdict in verifier.VERDICTS:
            if verdict != verifier.PASSED:
                self.assertFalse(verifier.gate(self.evidence(verdict=verdict), SHA)[0])

    def test_a_claim_that_is_not_an_object_is_rejected_cleanly(self):
        for claim in ("passed", ["passed"], 1, True):
            with self.subTest(claim):
                accepted, reasons = verifier.gate(self.evidence(), SHA, claim)
                self.assertFalse(accepted)
                self.assertIn("claim is not an object", reasons)
        failing = self.verify(self.runner(1, [suite(failed=1)]))["evidence"]
        accepted, reasons = verifier.gate(failing, SHA, "passed")
        self.assertFalse(accepted)
        self.assertIn("verdict is failed", reasons)
        self.assertIn("claim is not an object", reasons)

    def test_tracked_state_must_be_two_hex_digests(self):
        good = self.evidence()["trackedState"]["before"]
        cases = {"int": {"before": 1, "after": 1}, "list": {"before": [good], "after": [good]},
                 "empty": {"before": "", "after": ""}, "none": {"before": None, "after": None},
                 "one missing": {"before": good}, "upper": {"before": good.upper(),
                                                            "after": good.upper()},
                 "not hex": {"before": "x" * 64, "after": "x" * 64},
                 "dict": {"before": {"a": 1}, "after": {"a": 1}}, "not a dict": [good, good]}
        for name, state in cases.items():
            with self.subTest(name):
                sealed = evidencecheck.seal(self.evidence(trackedState=state))
                accepted, reasons = verifier.gate(sealed, SHA)
                self.assertFalse(accepted)
                self.assertEqual(reasons, ["tracked-file state was not recorded"])
        sealed = evidencecheck.seal(self.evidence(trackedState={"before": good, "after": good}))
        self.assertEqual(verifier.gate(sealed, SHA), (True, []))


class ResultGlobCase(Base):
    """A result glob can never remove anything outside a build directory."""

    ENV = RealGitCase.ENV
    git = RealGitCase.git

    def setUp(self):
        super().setUp()
        (self.root / ".gitignore").write_text("build/\nlocal.properties\n.gradle/\nnotes/\n",
                                             encoding="utf-8")
        (self.root / "Main.kt").write_text("val a = 1\n", encoding="utf-8")
        self.git("init", "-q")
        self.git("add", "-A")
        self.git("commit", "-q", "-m", "base")
        self.sha = self.git("rev-parse", "HEAD").strip()
        self.local = self.root / "local.properties"
        self.local.write_text("sdk.dir=/sdk\n", encoding="utf-8")
        self.cache = self.root / ".gradle" / "build" / "TEST-cache.xml"
        self.cache.parent.mkdir(parents=True)
        self.cache.write_text("cache", encoding="utf-8")
        self.git_build = self.root / ".git" / "build" / "TEST-git.xml"
        self.git_build.parent.mkdir(parents=True)
        self.git_build.write_text("git", encoding="utf-8")
        self.write("TEST-old.xml", "old")
        self.untouched = [self.local, self.cache, self.git_build, self.root / ".git" / "HEAD",
                          self.root / ".git" / "config", self.root / "Main.kt",
                          self.root / "gradlew"]

    def assert_untouched(self):
        for path in self.untouched:
            self.assertTrue(path.is_file(), path)
        self.assertEqual(self.git("rev-parse", "HEAD").strip(), self.sha)
        self.assertEqual(self.git("status", "--porcelain"), "")

    def test_unsafe_globs_are_refused(self):
        for pattern in ("**/*", "**", "*", "**/*.properties", "local.properties", "**/.git/**",
                        ".git/build/*", "**/build/**", "**/build/*", "**/build/**/*",
                        "build/../*", "/build/TEST-*.xml", "C:/build/x.xml",
                        "build\\TEST-*.xml", "build//TEST-*.xml", "./build/TEST-*.xml",
                        "**/.gradle/build/*.xml", "**/build", "", None, 3):
            with self.subTest(pattern):
                self.assertIsNotNone(verifier.result_glob_problem(pattern))

    def test_result_globs_in_use_are_accepted(self):
        for pattern in (verifier.RESULT_GLOB,
                        "**/build/outputs/androidTest-results/connected/**/TEST-*.xml",
                        "app/build/test-results/**/*.xml", "build/TEST-*.xml"):
            with self.subTest(pattern):
                self.assertIsNone(verifier.result_glob_problem(pattern))

    def test_verify_with_a_broad_glob_is_blocked_and_removes_nothing(self):
        for pattern in ("**/*", "**", "**/*.properties"):
            with self.subTest(pattern):
                result = verifier.verify(self.root, TASK, "C1", self.sha, runner=self.runner(0),
                                         pattern=pattern)
                self.assert_verdict(result, "blocked", "result-glob-not-allowed")
                self.assertEqual(verifier.verify_signature(result["evidence"]), [])
                self.assertEqual(self.calls, [])
                self.assert_untouched()
                self.assertTrue((self.results / "TEST-old.xml").is_file())

    def test_remove_stale_only_deletes_under_build_outside_git_and_gradle(self):
        # Called directly, past the glob check: the deletion rule holds by itself.
        (self.root / "notes").mkdir()
        (self.root / "notes" / "keep.txt").write_text("x", encoding="utf-8")
        self.untouched.append(self.root / "notes" / "keep.txt")
        self.assertEqual(verifier._remove_stale(self.root, "**/*", {}), [])
        self.assert_untouched()
        self.assertFalse((self.results / "TEST-old.xml").exists())

    def test_scan_never_enters_git_or_gradle(self):
        files, links = verifier._scan(self.root, "**")
        rels = {p.relative_to(self.root).as_posix() for p in files + links}
        self.assertIn("app/build/test-results/testDebugUnitTest/TEST-old.xml", rels)
        self.assertFalse([r for r in rels if r.split("/")[0] in (".git", ".gradle")], rels)
        nested = self.root / "lib" / ".git"
        nested.parent.mkdir()
        nested.write_text("gitdir: elsewhere\n", encoding="utf-8")
        files, _ = verifier._scan(self.root, "**/.git")
        self.assertEqual(files, [])

    def test_default_glob_ignores_result_files_inside_git_and_gradle(self):
        name, text = suite(tests=4)
        for directory in (self.root / ".git" / "app" / "build" / "test-results",
                          self.root / ".gradle" / "build" / "test-results"):
            directory.mkdir(parents=True)
            (directory / name).write_text(text, encoding="utf-8")
            self.untouched.append(directory / name)
        result = verifier.verify(self.root, TASK, "C1", self.sha,
                                 runner=self.runner(0, [suite(tests=2, name="TEST-new.xml")]))
        self.assert_verdict(result, "passed", "")
        self.assertEqual(result["evidence"]["executedTests"], 2)
        self.assert_untouched()


class BuildTaskCase(Base):
    """Assemble and lint tasks write no test results and are judged on their exit code."""

    BUILD_TASKS = (":app:assembleDebug", ":app:lintDebug", ":feature:notes:lintRelease")

    def outputs(self):
        apk = self.root / "app" / "build" / "outputs" / "apk" / "debug" / "app-debug.apk"
        lint = self.root / "app" / "build" / "reports" / "lint-results-debug.xml"
        for path, data in ((apk, b"apk"), (lint, b"<issues/>")):
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_bytes(data)
        return apk, lint

    def test_a_successful_build_or_lint_task_passes_and_is_accepted(self):
        for task in self.BUILD_TASKS:
            with self.subTest(task):
                result = self.verify(self.runner(0), task=task)
                self.assert_verdict(result, "passed", "")
                evidence = result["evidence"]
                self.assertEqual(evidence["taskKind"], "build")
                self.assertEqual(evidence["executedTests"], 0)
                self.assertEqual(verifier.verify_signature(evidence), [])
                self.assertEqual(verifier.gate(evidence, SHA), (True, []))

    def test_a_failing_build_is_a_build_failure_and_refused(self):
        for task in self.BUILD_TASKS:
            with self.subTest(task):
                result = self.verify(self.runner(1), task=task)
                self.assert_verdict(result, "failed", "build-failure")
                self.assertFalse(verifier.gate(result["evidence"], SHA)[0])

    def test_up_to_date_build_passes_and_digests_present_outputs(self):
        empty = self.verify(self.runner(0), task=":app:assembleDebug")
        self.assertEqual(empty["evidence"]["artifactSha256"],
                         verifier.build_outputs_digest(self.root))
        self.outputs()
        # Gradle reports the task up to date and writes nothing in this run.
        result = self.verify(self.runner(0), task=":app:assembleDebug")
        self.assert_verdict(result, "passed", "")
        digest = result["evidence"]["artifactSha256"]
        self.assertNotEqual(digest, empty["evidence"]["artifactSha256"])
        self.assertEqual(digest, verifier.build_outputs_digest(self.root))

    def test_stale_or_broken_result_files_are_irrelevant_and_kept(self):
        name, text = suite(failed=1)
        self.write(name, text)
        self.write("TEST-bad.xml", "<not junit")
        apk, lint = self.outputs()
        result = self.verify(self.runner(0), task=":app:lintDebug")
        self.assert_verdict(result, "passed", "")
        self.assertTrue((self.results / name).is_file())
        self.assertTrue(apk.is_file() and lint.is_file())
        self.assertEqual(result["evidence"]["skippedTrackedResults"], [])

    def test_other_checks_still_apply_to_build_tasks(self):
        task = ":app:assembleDebug"
        self.assert_verdict(self.verify(self.runner(0, move_head=OTHER), task=task),
                            "blocked", "revision-moved")
        self.head = (SHA, False)
        self.assert_verdict(self.verify(self.runner(0, change_tree={"status": "M x"}),
                                        task=task), "blocked", "tree-changed")
        self.tree = {"head": SHA, "status": "", "files": {}}
        self.assert_verdict(self.verify(self.runner(raises=subprocess.TimeoutExpired("g", 1)),
                                        task=task), "failed", "timeout")
        self.assert_verdict(self.verify(self.runner(raises=OSError()), task=task),
                            "unavailable", "infrastructure")
        self.assert_verdict(self.verify(expected=OTHER, task=task), "blocked", "stale-revision")
        (self.root / "gradlew").unlink()
        self.assert_verdict(self.verify(task=task), "unavailable", "no-wrapper")

    def test_test_tasks_keep_strict_results_and_no_task_kind(self):
        for task in (TASK, ":test", ":core:domain:test", ":app:connectedDebugAndroidTest"):
            with self.subTest(task):
                result = self.verify(self.runner(0), task=task)
                self.assert_verdict(result, "failed", "no-results")
                self.assertNotIn("taskKind", result["evidence"])
                self.assertFalse(verifier.gate(result["evidence"], SHA)[0])
        self.assertNotIn("taskKind", self.verify()["evidence"])

    def test_a_forged_task_kind_on_a_test_record_is_refused(self):
        for task in (TASK, ":core:domain:test"):
            with self.subTest(task):
                passed = self.verify(task=task)["evidence"]
                forged = evidencecheck.seal(dict(passed, taskKind="build", executedTests=0))
                accepted, reasons = verifier.gate(forged, SHA)
                self.assertFalse(accepted)
                self.assertIn("task kind does not match the command", reasons)
                self.assertIn("no test was executed", reasons)

    def test_a_build_record_without_its_task_kind_still_needs_a_test(self):
        evidence = self.verify(self.runner(0), task=":app:assembleDebug")["evidence"]
        stripped = evidencecheck.seal({k: v for k, v in evidence.items() if k != "taskKind"})
        self.assertEqual(verifier.gate(stripped, SHA), (False, ["no test was executed"]))
        unsealed = dict(evidence, command="./gradlew " + TASK)
        self.assertFalse(verifier.gate(unsealed, SHA)[0])
        other_kind = evidencecheck.seal(dict(evidence, taskKind="test"))
        self.assertIn("task kind does not match the command", verifier.gate(other_kind, SHA)[1])

    def test_build_task_names(self):
        for task in (":app:assembleDebug", ":app:lintDebug", ":lint", ":a:b:assembleRelease"):
            self.assertTrue(evidencecheck.is_build_task(task), task)
        for task in (TASK, ":test", "test", ":app:connectedDebugAndroidTest",
                     ":app:linter-x", ":app:bundleDebug", None):
            self.assertFalse(evidencecheck.is_build_task(task), task)
        self.assertEqual(evidencecheck.command_task("guard -- ./gradlew :app:lintDebug"),
                         ":app:lintDebug")
        self.assertIsNone(evidencecheck.command_task(":app:lintDebug"))


class RealProcessCase(Base):
    def test_run_process_returns_the_exit_code_without_a_shell(self):
        script = self.root / "exit3.py"
        script.write_text("import sys\nsys.exit(3)\n", encoding="utf-8")
        self.assertEqual(verifier.run_process([sys.executable, "-I", str(script)],
                                              self.root, 30), 3)
        with self.assertRaises(subprocess.TimeoutExpired):
            sleeper = self.root / "sleep.py"
            sleeper.write_text("import time\ntime.sleep(30)\n", encoding="utf-8")
            verifier.run_process([sys.executable, "-I", str(sleeper)], self.root, 0.2)

    def test_git_revision_outside_a_repository(self):
        self.assertEqual(verifier.git_revision(self.root), (None, False))

    def test_git_revision_ignores_inherited_git_variables(self):
        env = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")
        for args in (["init", "-q"], ["add", "-A"], ["commit", "-q", "-m", "base"]):
            subprocess.run(["git", "-C", str(self.root)] + args, env=env, check=True,
                           capture_output=True)
        sha = subprocess.run(["git", "-C", str(self.root), "rev-parse", "HEAD"], env=env,
                             check=True, capture_output=True, text=True).stdout.strip()
        hostile = {"GIT_DIR": str(self.root / "nowhere"), "GIT_WORK_TREE": "/",
                   "GIT_INDEX_FILE": str(self.root / "no-index"),
                   "GIT_CONFIG_GLOBAL": str(self.root / "gradlew")}
        with mock.patch.dict(os.environ, hostile):
            self.assertEqual(verifier.git_revision(self.root), (sha, False))


if __name__ == "__main__":
    unittest.main()
