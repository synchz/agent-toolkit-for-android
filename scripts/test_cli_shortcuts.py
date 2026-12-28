#!/usr/bin/env python3
"""Tests for the intent shortcuts build, feature, fix and check (DX-04).

Usage:
    python -m unittest scripts.test_cli_shortcuts

Each test builds a small Android project in a temporary directory. Gradle is
never run: the verifier is replaced with a recording fake wherever a build
would execute. No network. Standard library only.
"""

import contextlib
import hashlib
import io
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import cli_shortcuts as cs  # noqa: E402
import registry as registry_module  # noqa: E402
import verifier  # noqa: E402
from test_validate_toolkit import HAS_GIT, git_env  # noqa: E402

SHA = "a" * 40
GRADLE_LOG = (
    "> Task :app:compileDebugKotlin\n"
    "FAILURE: Build failed with an exception.\n"
    "Could not resolve all files for configuration ':app:debugRuntimeClasspath'.\n"
    "   > Could not find com.example:missing:1.0.\n")
CRASH_LOG = (
    "I/ActivityManager: Start proc\n"
    "E/AndroidRuntime: FATAL EXCEPTION: main\n"
    "java.lang.NullPointerException: Attempt to invoke virtual method\n")
OOM_CRASH_LOG = (
    "E/AndroidRuntime: FATAL EXCEPTION: main\n"
    "E/AndroidRuntime: Process: com.example.app, PID: 1234\n"
    "E/AndroidRuntime: java.lang.OutOfMemoryError: Failed to allocate a 1048576 byte "
    "allocation\n")
GRADLE_OOM_LOG = (
    "> Task :app:compileDebugKotlin\n"
    "FAILURE: Build failed with an exception.\n"
    "* What went wrong:\n"
    "java.lang.OutOfMemoryError: Java heap space\n")


def snapshot(top):
    """{relative path: sha256} of every file under top."""
    found = {}
    for path in sorted(Path(top).rglob("*")):
        if path.is_file():
            found[str(path.relative_to(top))] = hashlib.sha256(path.read_bytes()).hexdigest()
        elif path.is_dir():
            found[str(path.relative_to(top)) + "/"] = ""
    return found


def write_project(root, modules=(("app", "com.android.application"),), wrapper=True,
                  settings=True):
    root = Path(root)
    root.mkdir(parents=True, exist_ok=True)
    if settings:
        includes = "".join('include(":%s")\n' % name for name, _ in modules)
        (root / "settings.gradle.kts").write_text('rootProject.name = "sample"\n' + includes,
                                                  encoding="utf-8")
    for name, plugin in modules:
        directory = root / name
        (directory / "src" / "main" / "java").mkdir(parents=True, exist_ok=True)
        kotlin = ('    id("org.jetbrains.kotlin.android") version "2.0.0"\n'
                  if plugin.startswith("com.android.") else "")
        (directory / "build.gradle.kts").write_text(
            'plugins {\n    id("%s") version "8.5.0"\n%s}\n' % (plugin, kotlin),
            encoding="utf-8")
    if wrapper:
        (root / "gradle" / "wrapper").mkdir(parents=True, exist_ok=True)
        (root / "gradle" / "wrapper" / "gradle-wrapper.properties").write_text(
            "distributionUrl=https\\://services.gradle.org/distributions/"
            "gradle-8.7-bin.zip\n", encoding="utf-8")
        (root / "gradlew").write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
    return root


def no_git(_root):
    return None, False


def clean_git(_root):
    return SHA, False


def dirty_git(_root):
    return SHA, True


class FakeVerify:
    """Records verifier calls and returns a fixed verdict."""

    def __init__(self, verdict=verifier.PASSED, failure=None, executed=True):
        self.calls = []
        self.verdict = verdict
        self.failure = failure
        self.executed = executed

    def __call__(self, root, task, criterion, sha):
        self.calls.append((Path(root), task, criterion, sha))
        return {"verdict": self.verdict, "failureClass": self.failure,
                "executed": self.executed,
                "evidence": {"exitCode": 0 if self.verdict == verifier.PASSED else 1,
                             "executedTests": 0, "revision": sha}}


def refuse_verify(*_args, **_kwargs):
    raise AssertionError("the verifier must not run")


class Base(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = registry_module.Registry.from_root(ROOT)

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.tmp = Path(self._tmp.name)
        self.addCleanup(self._tmp.cleanup)

    def project(self, **kwargs):
        return write_project(self.tmp / "project", **kwargs)

    def aat(self, *argv):
        """(exit code, stdout, stderr) of aat.main in this process."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = aat.main(list(argv))
            except SystemExit as exc:  # a usage error exits from argparse
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def aat_json(self, *argv):
        code, out, err = self.aat(*argv, "--format", "json")
        return code, json.loads(out), err


class RequestCase(unittest.TestCase):
    def test_whitespace_is_collapsed(self):
        self.assertEqual(cs.clean_request("  add\n a   screen\t"), "add a screen")

    def test_empty_request_is_refused(self):
        for text in ("", "   ", "\n\t"):
            with self.subTest(repr(text)), self.assertRaises(cs.ShortcutError):
                cs.clean_request(text)

    def test_oversized_request_is_refused(self):
        cs.clean_request("x" * cs.MAX_REQUEST_CHARS)
        with self.assertRaises(cs.ShortcutError):
            cs.clean_request("x" * (cs.MAX_REQUEST_CHARS + 1))

    def test_non_text_is_refused(self):
        with self.assertRaises(cs.ShortcutError):
            cs.clean_request(None)


class FactsCase(Base):
    def test_application_module_is_the_default_build_target(self):
        root = self.project(modules=(("core", "com.android.library"),
                                     ("app", "com.android.application")))
        facts = cs.project_facts(cs.inspect_project.inspect(root))
        self.assertTrue(facts["gradleProject"])
        self.assertTrue(facts["wrapper"])
        self.assertEqual(cs.primary_module(facts), ":app")
        self.assertEqual(cs.default_build_task(facts), ":app:assembleDebug")

    def test_library_module_is_used_when_there_is_no_application(self):
        root = self.project(modules=(("core", "com.android.library"),))
        facts = cs.project_facts(cs.inspect_project.inspect(root))
        self.assertEqual(cs.default_build_task(facts), ":core:assembleDebug")

    def test_no_android_module_has_no_default_task(self):
        root = self.project(modules=(("lib", "java-library"),))
        facts = cs.project_facts(cs.inspect_project.inspect(root))
        self.assertIsNone(cs.default_build_task(facts))

    def test_candidate_modules_are_the_ones_the_request_names(self):
        root = self.project(modules=(("app", "com.android.application"),
                                     ("feature-settings", "com.android.library"),
                                     ("core", "com.android.library")))
        facts = cs.project_facts(cs.inspect_project.inspect(root))
        self.assertEqual(cs.candidate_modules(facts, "add a toggle to feature-settings"),
                         [":feature-settings"])
        self.assertEqual(cs.candidate_modules(facts, "add a toggle to the settings"),
                         [":feature-settings"])
        self.assertEqual(cs.candidate_modules(facts, "something unrelated"), [])

    def test_wrapper_properties_without_gradlew_is_not_a_wrapper(self):
        root = self.project()
        (root / "gradlew").unlink()
        profile = cs.inspect_project.inspect(root)
        self.assertEqual(profile["workspace"]["wrapper"]["status"], "detected")
        facts = cs.project_facts(profile)
        self.assertFalse(facts["wrapper"])
        report = cs.plan_build(root, execute=True, revision=clean_git, verify=refuse_verify)
        self.assertFalse(report["ok"])
        self.assertTrue(any("wrapper" in b for b in report["blockers"]))
        check = cs.run_check(root, revision=clean_git)
        self.assertEqual(check["failed"], ["gradle-wrapper"])

    def test_android_module_at_the_gradle_root_is_kept(self):
        root = self.tmp / "single"
        (root / "src" / "main" / "java").mkdir(parents=True)
        (root / "settings.gradle.kts").write_text('rootProject.name = "single"\n',
                                                  encoding="utf-8")
        (root / "build.gradle.kts").write_text(
            'plugins {\n    id("com.android.application") version "8.5.0"\n}\n',
            encoding="utf-8")
        (root / "gradle" / "wrapper").mkdir(parents=True)
        (root / "gradle" / "wrapper" / "gradle-wrapper.properties").write_text(
            "distributionUrl=x\n", encoding="utf-8")
        (root / "gradlew").write_text("#!/bin/sh\n", encoding="utf-8")
        facts = cs.project_facts(cs.inspect_project.inspect(root))
        self.assertEqual(cs.primary_module(facts), ":")
        self.assertEqual(cs.default_build_task(facts), ":assembleDebug")
        self.assertEqual(cs.module_task(":", "testDebugUnitTest"), ":testDebugUnitTest")
        build = cs.plan_build(root, revision=clean_git, verify=refuse_verify)
        self.assertEqual((build["task"], build["blockers"]), (":assembleDebug", []))
        feature = cs.plan_feature(root, "show a list of orders")
        self.assertEqual(feature["checkTask"], ":testDebugUnitTest")
        fix = cs.plan_fix(root, "the list shows stale items")
        self.assertIn("aat build --root <project> --task :testDebugUnitTest --execute",
                      [s["command"] for s in fix["steps"]])
        check = cs.run_check(root, revision=clean_git)
        modules = next(c for c in check["checks"] if c["id"] == "modules")
        self.assertEqual((modules["status"], modules["detail"]), (cs.OK, "1 module(s)"))

    def test_toolkit_root_is_recognized(self):
        self.assertTrue(cs.is_toolkit_root(ROOT))
        self.assertFalse(cs.is_toolkit_root(self.project()))


class BuildCase(Base):
    def test_plan_is_the_default_and_runs_nothing(self):
        root = self.project()
        report = cs.plan_build(root, revision=clean_git, verify=refuse_verify)
        self.assertEqual(report["mode"], "plan")
        self.assertTrue(report["dryRun"])
        self.assertFalse(report["ran"])
        self.assertEqual(report["writes"], [])
        self.assertTrue(report["ok"])
        self.assertEqual(report["task"], ":app:assembleDebug")
        self.assertTrue(report["taskDefaulted"])
        self.assertTrue(report["taskAllowed"])
        self.assertEqual(report["revision"], SHA)
        self.assertIsNone(report["result"])
        self.assertIn("aat verify --root <project> --gradle-task :app:assembleDebug "
                      "--criterion build --revision %s" % SHA, report["equivalent"])
        self.assertEqual(report["routes"]["onFailure"], "W08")

    def test_explicit_task_is_used(self):
        report = cs.plan_build(self.project(), task=":app:testDebugUnitTest",
                               revision=clean_git, verify=refuse_verify)
        self.assertEqual(report["task"], ":app:testDebugUnitTest")
        self.assertFalse(report["taskDefaulted"])

    def test_task_the_verifier_refuses_is_a_usage_error(self):
        for task in ("clean", ":app:publish", "assembleDebug; rm -rf /", ":app:installDebug"):
            with self.subTest(task), self.assertRaises(cs.ShortcutError):
                cs.plan_build(self.project(), task=task, revision=clean_git,
                              verify=refuse_verify)

    def test_execute_runs_the_verifier_once(self):
        root = self.project()
        fake = FakeVerify()
        report = cs.plan_build(root, execute=True, revision=clean_git, verify=fake)
        self.assertEqual(fake.calls, [(root, ":app:assembleDebug", "build", SHA)])
        self.assertEqual(report["mode"], "execute")
        self.assertTrue(report["ran"])
        self.assertFalse(report["dryRun"])
        self.assertTrue(report["writes"])
        self.assertTrue(report["ok"])
        self.assertEqual(report["result"]["verdict"], verifier.PASSED)

    def test_nested_gradle_root_is_the_execution_root(self):
        checkout = self.tmp / "checkout"
        write_project(checkout / "android")
        facts = cs.project_facts(cs.inspect_project.inspect(checkout))
        self.assertEqual((facts["gradleRoot"], facts["wrapper"]), ("android", True))
        seen = []

        def revision(directory):
            seen.append(Path(directory))
            return SHA, False
        fake = FakeVerify()
        report = cs.plan_build(checkout, execute=True, revision=revision, verify=fake)
        self.assertEqual(report["blockers"], [])
        self.assertEqual(fake.calls, [(checkout / "android", ":app:assembleDebug", "build", SHA)])
        self.assertEqual(seen, [checkout / "android"])
        self.assertIn("aat verify --root <project>/android --gradle-task :app:assembleDebug "
                      "--criterion build --revision %s" % SHA, report["equivalent"])
        check = cs.run_check(checkout, revision=clean_git)
        self.assertEqual(check["failed"], [])

    def test_direct_root_keeps_the_supplied_directory(self):
        root = self.project()
        self.assertEqual(cs.execution_root(root, cs.project_facts(
            cs.inspect_project.inspect(root))), root)

    def test_refusal_before_the_run_is_not_reported_as_ran(self):
        for failure in (verifier.STALE_REVISION, verifier.DIRTY_TREE, verifier.NO_WRAPPER):
            with self.subTest(failure):
                fake = FakeVerify(verifier.BLOCKED, failure, executed=False)
                report = cs.plan_build(self.project(), execute=True, revision=clean_git,
                                       verify=fake)
                self.assertEqual(len(fake.calls), 1)
                self.assertFalse(report["ran"])
                self.assertTrue(report["dryRun"])
                self.assertEqual(report["writes"], [])
                self.assertFalse(report["result"]["executed"])
                lines = cs.render(report)
                self.assertIn("blocked: nothing was run and nothing was changed", lines)
                self.assertFalse(any(line.startswith("ran ") for line in lines))

    def test_stale_results_removed_before_a_failed_launch_are_reported(self):
        root = self.project()
        stale = root / "app" / "build" / "test-results" / "testDebugUnitTest"
        stale.mkdir(parents=True)
        (stale / "TEST-Old.xml").write_text("<testsuite tests='1'/>", encoding="utf-8")

        def refuse_launch(*_args):
            raise OSError("cannot start the wrapper")

        def verify(directory, task, criterion, sha):
            return verifier.verify(directory, task, criterion, sha, runner=refuse_launch,
                                   revision=clean_git,
                                   tree=lambda _root: {"head": SHA, "status": "",
                                                       "files": []})
        report = cs.plan_build(root, task=":app:testDebugUnitTest", execute=True,
                               revision=clean_git, verify=verify)
        self.assertFalse((stale / "TEST-Old.xml").exists())
        self.assertFalse(report["ran"])
        self.assertFalse(report["result"]["executed"])
        self.assertEqual(report["result"]["failureClass"], verifier.INFRASTRUCTURE)
        rel = "app/build/test-results/testDebugUnitTest/TEST-Old.xml"
        self.assertEqual(report["result"]["removedStaleResults"], [rel])
        self.assertFalse(report["dryRun"])
        self.assertEqual(report["writes"], ["removed stale test result file %s" % rel])
        lines = cs.render(report)
        self.assertNotIn("blocked: nothing was run and nothing was changed", lines)
        self.assertIn("removed stale test result file %s" % rel, lines)
        self.assertFalse(any(line.startswith("ran ") for line in lines))

    def test_result_keeps_the_complete_sealed_evidence(self):
        root = self.project()

        def verify(directory, task, criterion, sha):
            return verifier.verify(directory, task, criterion, sha,
                                   runner=lambda *_a: 0, revision=clean_git,
                                   tree=lambda _root: {"head": SHA, "status": "",
                                                       "files": []})
        report = cs.plan_build(root, execute=True, revision=clean_git, verify=verify)
        evidence = report["result"]["evidence"]
        self.assertEqual(report["result"]["verdict"], verifier.PASSED)
        self.assertEqual(verifier.verify_signature(evidence), [])
        accepted, reasons = verifier.gate(evidence, SHA)
        self.assertTrue(accepted, reasons)
        self.assertEqual(verifier.verify_signature(json.loads(json.dumps(report))["result"]
                                                   ["evidence"]), [])

    def test_tree_changed_run_does_not_claim_build_outputs_only(self):
        fake = FakeVerify(verifier.BLOCKED, verifier.TREE_CHANGED)
        report = cs.plan_build(self.project(), execute=True, revision=clean_git, verify=fake)
        self.assertTrue(report["ran"])
        self.assertFalse(report["ok"])
        lines = cs.render(report)
        self.assertIn("class tree-changed", lines)
        text = "\n".join(lines)
        self.assertNotIn("only Gradle build outputs", text)
        self.assertIn("compares tracked files before and after and does not check "
                      "untracked files", text)
        self.assertFalse(any("under build/" in w and "Gradle task" in w
                             for w in report["writes"]))

    def test_failed_verdict_is_not_ok(self):
        fake = FakeVerify(verifier.FAILED, verifier.BUILD_FAILURE)
        report = cs.plan_build(self.project(), execute=True, revision=clean_git, verify=fake)
        self.assertFalse(report["ok"])
        self.assertEqual(report["result"]["failureClass"], verifier.BUILD_FAILURE)
        self.assertIn("class build-failure", cs.render(report))

    def test_execute_without_git_is_blocked(self):
        report = cs.plan_build(self.project(), execute=True, revision=no_git,
                               verify=refuse_verify)
        self.assertFalse(report["ok"])
        self.assertFalse(report["ran"])
        self.assertEqual(report["writes"], [])
        self.assertTrue(any("git" in b for b in report["blockers"]))
        self.assertIn("blocked: nothing was run and nothing was changed", cs.render(report))

    def test_execute_with_a_dirty_tree_is_blocked(self):
        report = cs.plan_build(self.project(), execute=True, revision=dirty_git,
                               verify=refuse_verify)
        self.assertFalse(report["ok"])
        self.assertTrue(any("uncommitted" in b for b in report["blockers"]))

    def test_missing_wrapper_blocks(self):
        report = cs.plan_build(self.project(wrapper=False), execute=True, revision=clean_git,
                               verify=refuse_verify)
        self.assertFalse(report["ok"])
        self.assertTrue(any("wrapper" in b for b in report["blockers"]))

    def test_no_gradle_project_blocks_and_reads_no_git(self):
        def revision(_root):
            raise AssertionError("git must not be read without a Gradle project")
        report = cs.plan_build(self.tmp, revision=revision, verify=refuse_verify)
        self.assertFalse(report["ok"])
        self.assertTrue(any("Gradle project" in b for b in report["blockers"]))
        self.assertTrue(any("--task" in b for b in report["blockers"]))

    def test_render_names_the_mode_and_the_outcome(self):
        lines = cs.render(cs.plan_build(self.project(), revision=no_git, verify=refuse_verify))
        self.assertEqual(lines[0], "build plan (dry run)")
        self.assertIn("task :app:assembleDebug (default)", lines)
        self.assertIn("nothing was changed and no build was run", lines)
        self.assertEqual(lines[-1], "ok yes")


class FeatureCase(Base):
    def test_plan_routes_the_feature_workflow(self):
        root = self.project(modules=(("app", "com.android.application"),
                                     ("settings", "com.android.library")))
        report = cs.plan_feature(root, "Add a dark mode toggle to settings",
                                 registry=self.registry)
        self.assertTrue(report["ok"])
        self.assertEqual(report["mode"], "plan")
        self.assertTrue(report["dryRun"])
        self.assertEqual(report["writes"], [])
        self.assertEqual(report["scope"], [":settings"])
        self.assertEqual(report["checkTask"], ":settings:testDebugUnitTest")
        names = [r["name"] for r in report["routes"]]
        self.assertEqual(names[:len(cs.FEATURE_ROUTES)], list(cs.FEATURE_ROUTES))
        self.assertEqual(len(names), len(set(names)))
        commands = [s["command"] for s in report["steps"]]
        self.assertEqual(commands[0], "aat inspect --root <project>")
        self.assertIn("aat build --root <project> --task :settings:testDebugUnitTest --execute",
                      commands)
        self.assertEqual([s["step"] for s in report["steps"]],
                         list(range(1, len(report["steps"]) + 1)))

    def test_request_without_a_module_falls_back_to_the_application(self):
        report = cs.plan_feature(self.project(), "show a list of orders", registry=self.registry)
        self.assertEqual(report["scope"], [])
        self.assertEqual(report["checkTask"], ":app:testDebugUnitTest")
        self.assertTrue(any("allowedPaths" in n for n in report["notes"]))

    def test_greenfield_starts_with_an_architecture(self):
        report = cs.plan_feature(self.tmp, "a notes app", registry=self.registry)
        self.assertEqual(report["routes"][0]["name"], "android-select-architecture")
        self.assertIn("architecture", report["steps"][0]["action"])
        self.assertEqual(report["checkTask"], "<module>:testDebugUnitTest")

    def test_without_a_registry_there_are_no_routes(self):
        report = cs.plan_feature(self.project(), "add login", registry=None)
        self.assertEqual(report["routes"], [])
        self.assertTrue(report["steps"])

    def test_quotes_in_the_request_do_not_break_the_equivalent_command(self):
        for request in ('add a "Pay" button', "add a $5 price label", "run `id` now",
                        "path a\\b and it's $(x)"):
            with self.subTest(request):
                feature = cs.plan_feature(self.project(), request, registry=None)
                fix = cs.plan_fix(self.project(), request)
                for command in (feature["equivalent"][-1], fix["equivalent"][-1]):
                    self.assertEqual(shlex.split(command), ["aat", "find", "--", request])

    def test_request_starting_with_a_hyphen_is_not_an_option(self):
        request = "--kind agent add a login screen"
        for report in (cs.plan_feature(self.project(), request, registry=None),
                       cs.plan_fix(self.project(), request)):
            with self.subTest(report["intent"]):
                argv = shlex.split(report["equivalent"][-1])[1:]
                self.assertEqual(argv, ["find", "--", request])
                parsed = aat.build_parser().parse_args(argv)
                self.assertEqual(parsed.query, [request])
                self.assertIsNone(parsed.kind)

    def test_check_task_follows_the_module_type(self):
        root = self.project(modules=(("app", "com.android.application"),
                                     ("ui", "com.android.library"),
                                     ("domain", "org.jetbrains.kotlin.jvm"),
                                     ("model", "java-library")))
        for request, task in (("add a use case to domain", ":domain:test"),
                              ("add a field to model", ":model:test"),
                              ("add a card to ui", ":ui:testDebugUnitTest"),
                              ("add a screen to app", ":app:testDebugUnitTest")):
            with self.subTest(request):
                report = cs.plan_feature(root, request, registry=None)
                self.assertEqual(report["checkTask"], task)
                self.assertTrue(verifier.task_allowed(task))
                self.assertIn("aat build --root <project> --task %s --execute" % task,
                              [s["command"] for s in report["steps"]])

    def test_check_task_is_unresolved_for_an_unknown_module_type(self):
        root = self.project(modules=(("app", "com.android.application"),
                                     ("shared", "org.jetbrains.kotlin.multiplatform"),
                                     ("tools", "com.example.custom")))
        for request, module in (("add a model to shared", ":shared"),
                                ("add a task to tools", ":tools")):
            with self.subTest(request):
                report = cs.plan_feature(root, request, registry=None)
                self.assertEqual(report["scope"], [module])
                self.assertIsNone(report["checkTask"])
                commands = [s["command"] for s in report["steps"]]
                self.assertIn("aat build --root <project> --task <test task> --execute",
                              commands)
                self.assertFalse(any("testDebugUnitTest" in (c or "") for c in commands))
                self.assertTrue(any(module in n and "unit test task" in n
                                    for n in report["notes"]))

    def test_render_escapes_control_characters(self):
        report = cs.plan_feature(self.project(), "add café screen", registry=None)
        self.assertIn("request add caf\\xe9 screen", cs.render(report))


class FixCase(Base):
    def test_build_log_is_routed_to_w08(self):
        report = cs.plan_fix(self.project(), "it broke", log_text=GRADLE_LOG,
                             registry=self.registry)
        self.assertEqual(report["kind"], "build")
        self.assertTrue(report["logGiven"])
        self.assertEqual(report["w08"]["primaryClass"], "dependency-resolution")
        names = [r["name"] for r in report["routes"]]
        self.assertEqual(names[:2], list(cs.BUILD_ROUTES))
        self.assertIn("aat workflow-plan W08 --root <project> --log FILE", report["equivalent"])
        self.assertIn("Prove the fix", report["steps"][-1]["action"])
        self.assertTrue(any(line.startswith("class dependency-resolution line 3")
                            for line in cs.render(report)))

    def test_w08_steps_keep_their_order(self):
        report = cs.plan_fix(self.project(), "fix the build", log_text=GRADLE_LOG)
        w08 = cs.specialist_workflows.plan_w08(GRADLE_LOG, {})
        self.assertEqual([s["action"] for s in report["steps"][:-1]],
                         [s["action"] for s in w08["steps"]])

    def test_build_words_without_a_log_ask_for_the_log(self):
        report = cs.plan_fix(self.project(), "Gradle sync fails after upgrading AGP")
        self.assertEqual(report["kind"], "build")
        self.assertIsNone(report["w08"])
        self.assertIn("--log FILE", report["steps"][0]["command"])

    def test_crash_is_a_defect(self):
        report = cs.plan_fix(self.project(), "the app crashes on rotation", log_text=CRASH_LOG,
                             registry=self.registry)
        self.assertEqual(report["kind"], "defect")
        self.assertEqual(report["evidence"], {"line": 2, "text":
                                              "E/AndroidRuntime: FATAL EXCEPTION: main"})
        names = [r["name"] for r in report["routes"]]
        self.assertEqual(names[:3], list(cs.DEFECT_ROUTES))
        self.assertIn("aat build --root <project> --task :app:testDebugUnitTest --execute",
                      [s["command"] for s in report["steps"]])
        self.assertIn("evidence line 2: E/AndroidRuntime: FATAL EXCEPTION: main",
                      cs.render(report))

    def test_app_out_of_memory_crash_is_a_defect(self):
        report = cs.plan_fix(self.project(), "the app crashes on launch",
                             log_text=OOM_CRASH_LOG, registry=self.registry)
        self.assertEqual(report["kind"], "defect")
        # The W08 match is kept out of the actionable findings (N03).
        self.assertIsNone(report["w08"])
        self.assertEqual(report["ignoredW08Classes"], ["daemon-memory"])
        lines = cs.render(report)
        self.assertFalse(any(line.startswith(("primary class", "class ")) for line in lines))
        self.assertTrue(any(line.startswith("not a build failure") and "daemon-memory" in line
                            for line in lines))
        self.assertEqual(report["evidence"]["line"], 1)
        self.assertEqual([r["name"] for r in report["routes"]][:3], list(cs.DEFECT_ROUTES))

    def test_runtime_crash_outweighs_build_words_in_the_request(self):
        for request in ("The release build crashes on launch",
                        "the app crashes after enabling R8",
                        "crash after a dependency upgrade"):
            with self.subTest(request):
                self.assertIsNotNone(cs.BUILD_WORDS.search(request))
                report = cs.plan_fix(self.project(), request, log_text=OOM_CRASH_LOG,
                                     registry=self.registry)
                self.assertEqual(report["kind"], "defect")
                self.assertEqual([r["name"] for r in report["routes"]][:3],
                                 list(cs.DEFECT_ROUTES))
                self.assertIsNone(report["w08"])

    def test_build_words_with_a_gradle_failure_log_stay_w08(self):
        for log in (GRADLE_OOM_LOG, GRADLE_OOM_LOG + OOM_CRASH_LOG, GRADLE_LOG):
            with self.subTest(log[:40]):
                report = cs.plan_fix(self.project(), "The release build crashes",
                                     log_text=log)
                self.assertEqual(report["kind"], "build")
                self.assertIsNotNone(report["w08"])
                self.assertEqual(report["ignoredW08Classes"], [])

    def test_gradle_out_of_memory_is_still_a_build_failure(self):
        report = cs.plan_fix(self.project(), "it broke", log_text=GRADLE_OOM_LOG)
        self.assertEqual(report["kind"], "build")
        self.assertEqual(report["w08"]["primaryClass"], "daemon-memory")
        both = GRADLE_OOM_LOG + OOM_CRASH_LOG
        self.assertEqual(cs.plan_fix(self.project(), "x", log_text=both)["kind"], "build")

    def test_unclassified_gradle_failure_with_a_neutral_request_is_a_build(self):
        log = ("FAILURE: Build failed with an exception.\n"
               "Execution failed for task ':app:processDebugResources'.\n"
               "Android resource linking failed.\n")
        task_failed = "> Task :app:processDebugResources FAILED\n"
        for text in (log, task_failed, "BUILD FAILED in 3s\n"):
            with self.subTest(text[:30]):
                report = cs.plan_fix(self.project(), "It broke", log_text=text,
                                     registry=self.registry)
                self.assertEqual(report["kind"], "build")
                self.assertEqual(report["w08"]["primaryClass"], "unclassified")
                self.assertEqual(report["ignoredW08Classes"], [])
                self.assertEqual([r["name"] for r in report["routes"]][:2],
                                 list(cs.BUILD_ROUTES))
                self.assertIn("--stacktrace", report["steps"][0]["command"])

    def test_a_task_line_that_did_not_fail_is_not_a_build_failure(self):
        report = cs.plan_fix(self.project(), "It broke",
                             log_text="> Task :app:preBuild UP-TO-DATE\n")
        self.assertEqual(report["kind"], "defect")

    def test_defect_without_a_log_has_no_evidence(self):
        report = cs.plan_fix(self.project(), "the list shows stale items")
        self.assertEqual(report["kind"], "defect")
        self.assertIsNone(report["evidence"])
        self.assertFalse(report["logGiven"])

    def test_fix_never_writes(self):
        report = cs.plan_fix(self.project(), "crash", log_text=CRASH_LOG)
        self.assertEqual((report["mode"], report["dryRun"], report["ran"], report["writes"]),
                         ("plan", True, False, []))


class CheckCase(Base):
    def test_ready_android_project(self):
        report = cs.run_check(self.project(), registry=self.registry, revision=clean_git)
        self.assertTrue(report["ok"])
        self.assertEqual(report["kind"], "android-project")
        self.assertEqual(report["mode"], "read-only")
        status = {c["id"]: c["status"] for c in report["checks"]}
        self.assertEqual(status["gradle-project"], cs.OK)
        self.assertEqual(status["gradle-wrapper"], cs.OK)
        self.assertEqual(status["support"], cs.OK)
        self.assertEqual(status["git"], cs.OK)
        self.assertEqual(status["project-guidance"], cs.UNVERIFIED)
        self.assertEqual(status["boundaries"], cs.SKIPPED)
        self.assertEqual(report["failed"], [])
        self.assertEqual([r["name"] for r in report["routes"]], list(cs.CHECK_ROUTES[True]))
        for check in report["checks"]:
            self.assertIn(check["status"], cs.CHECK_STATUSES)

    def test_check_says_it_is_readiness_only(self):
        report = cs.run_check(self.project(), revision=clean_git)
        self.assertTrue(report["readinessOnly"])
        self.assertIn("the project's tests", report["notRun"])
        self.assertIn("the toolkit validator", report["notRun"])
        self.assertEqual(report["verifyWith"], "aat build --root <project> --task <task> --execute")
        line = next(x for x in cs.render(report) if x.startswith("readiness only"))
        self.assertIn("were not run", line)
        self.assertIn("aat build", line)
        toolkit = cs.run_check(ROOT, revision=clean_git)
        self.assertEqual(toolkit["verifyWith"], "python scripts/validate_toolkit.py")

    def test_check_report_has_no_steps(self):
        # docs/cli.md lists `steps` for build, feature and fix only.
        report = cs.run_check(self.project(), revision=clean_git)
        self.assertNotIn("steps", report)
        docs = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        self.assertIn("`steps` (not in `check`)", docs)

    def test_missing_wrapper_fails(self):
        report = cs.run_check(self.project(wrapper=False), revision=clean_git)
        self.assertFalse(report["ok"])
        self.assertEqual(report["failed"], ["gradle-wrapper"])

    def test_dirty_or_missing_git_is_not_required(self):
        for revision, detail in ((dirty_git, "uncommitted changes"),
                                 (no_git, "not a git checkout")):
            with self.subTest(detail):
                report = cs.run_check(self.project(), revision=revision)
                git = next(c for c in report["checks"] if c["id"] == "git")
                self.assertEqual((git["status"], git["required"]), (cs.UNVERIFIED, False))
                self.assertIn(detail, git["detail"])
                self.assertTrue(report["ok"])

    def test_project_guidance_is_found(self):
        root = self.project()
        (root / ".claude").mkdir()
        report = cs.run_check(root, revision=clean_git)
        guidance = next(c for c in report["checks"] if c["id"] == "project-guidance")
        self.assertEqual(guidance["status"], cs.OK)

    def test_empty_directory_fails(self):
        report = cs.run_check(self.tmp, registry=self.registry, revision=refuse_verify)
        # refuse_verify would raise: no Gradle project means git is never read.
        self.assertFalse(report["ok"])
        self.assertEqual(report["kind"], "unknown")
        self.assertEqual(report["failed"], ["gradle-project"])
        self.assertEqual(report["routes"][0]["name"], "android-select-architecture")

    def test_toolkit_root_checks_the_boundaries(self):
        report = cs.run_check(ROOT, registry=self.registry, revision=refuse_verify)
        self.assertEqual(report["kind"], "toolkit")
        self.assertTrue(report["ok"], report["boundaryProblems"])
        status = {c["id"]: (c["status"], c["required"]) for c in report["checks"]}
        self.assertEqual(status["gradle-project"], (cs.MISSING, False))
        self.assertEqual(status["boundaries"], (cs.OK, True))
        self.assertEqual(report["routes"], [])

    def test_broken_boundaries_fail_on_a_toolkit_root(self):
        root = self.tmp / "toolkit"
        (root / ".claude-plugin").mkdir(parents=True)
        (root / ".claude-plugin" / "plugin.json").write_text("{}", encoding="utf-8")
        (root / "scripts").mkdir()
        (root / "scripts" / "boundaries.py").write_text("", encoding="utf-8")
        (root / "scripts" / "runtime.py").write_text("import aat\n", encoding="utf-8")
        report = cs.run_check(root, revision=refuse_verify)
        self.assertFalse(report["ok"])
        self.assertEqual(report["failed"], ["boundaries"])
        self.assertIn("workflow module runtime imports wiring module aat",
                      report["boundaryProblems"])
        self.assertTrue(any(line.startswith("problem ") for line in cs.render(report)))


class CliCase(Base):
    def test_every_shortcut_supports_both_formats(self):
        root = str(self.project())
        commands = (("build", "--root", root), ("feature", "--root", root, "--request", "x"),
                    ("fix", "--root", root, "--request", "x"), ("check", "--root", root))
        with mock.patch.object(verifier, "verify", refuse_verify):
            for argv in commands:
                with self.subTest(argv[0]):
                    code, out, err = self.aat(*argv)
                    self.assertEqual((code, err), (0, ""))
                    self.assertTrue(out.startswith(argv[0] + " "))
                    code, document, err = self.aat_json(*argv)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(document["tool"], "aat " + argv[0])
                    self.assertEqual(document["schemaVersion"], 1)
                    self.assertTrue(document["ok"])
                    self.assertEqual(document["shortcut"]["intent"], argv[0])
                    self.assertFalse(document["shortcut"]["ran"])

    def test_dry_run_is_accepted_by_build_feature_and_fix(self):
        root = str(self.project())
        for argv in (("build", "--dry-run"), ("feature", "--request", "x", "--dry-run"),
                     ("fix", "--request", "x", "--dry-run")):
            with self.subTest(argv[0]):
                code, document, _ = self.aat_json(*argv, "--root", root)
                self.assertEqual(code, 0)
                self.assertTrue(document["shortcut"]["dryRun"])

    def test_dry_run_and_execute_are_exclusive(self):
        code, out, err = self.aat("build", "--root", str(self.project()), "--dry-run",
                                  "--execute")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("usage error", err)

    def test_check_takes_no_dry_run(self):
        code, _, err = self.aat("check", "--root", str(self.project()), "--dry-run")
        self.assertEqual(code, 2)
        self.assertIn("unknown option", err)

    def test_request_is_required(self):
        for command in ("feature", "fix"):
            with self.subTest(command):
                code, _, err = self.aat(command, "--root", str(self.project()))
                self.assertEqual(code, 2)
                self.assertIn("--request", err)

    def test_empty_request_exits_2(self):
        code, out, err = self.aat("feature", "--root", str(self.project()), "--request", " ")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "aat: --request must not be empty\n")

    def test_refused_task_exits_2_without_echoing_it(self):
        code, out, err = self.aat("build", "--root", str(self.project()), "--task",
                                  "private-task-name")
        self.assertEqual((code, out), (2, ""))
        self.assertNotIn("private-task-name", err)

    def test_bad_root_exits_2(self):
        code, _, err = self.aat("check", "--root", str(self.tmp / "missing"))
        self.assertEqual(code, 2)
        self.assertIn("root does not exist", err)

    def test_fix_reads_the_log(self):
        root = self.project()
        log = self.tmp / "build.log"
        log.write_text(GRADLE_LOG, encoding="utf-8")
        code, document, _ = self.aat_json("fix", "--root", str(root), "--request", "help",
                                          "--log", str(log))
        self.assertEqual(code, 0)
        self.assertEqual(document["shortcut"]["kind"], "build")
        self.assertEqual(document["shortcut"]["w08"]["primaryClass"], "dependency-resolution")

    def test_unreadable_log_exits_2_without_its_path(self):
        missing = self.tmp / "private-log-name.txt"
        code, out, err = self.aat("fix", "--root", str(self.project()), "--request", "x",
                                  "--log", str(missing))
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "aat: log cannot be read\n")

    def test_failing_check_exits_1(self):
        code, document, _ = self.aat_json("check", "--root", str(self.tmp))
        self.assertEqual(code, 1)
        self.assertFalse(document["ok"])

    def test_blocked_build_exits_1(self):
        root = self.project(wrapper=False)
        code, document, _ = self.aat_json("build", "--root", str(root))
        self.assertEqual(code, 1)
        self.assertTrue(document["shortcut"]["blockers"])

    def test_executed_build_reports_the_verdict(self):
        root = self.project()
        fake = FakeVerify(verifier.FAILED, verifier.BUILD_FAILURE)
        with mock.patch.object(verifier, "git_revision", clean_git), \
                mock.patch.object(verifier, "verify", fake):
            code, out, _ = self.aat("build", "--root", str(root), "--execute")
        self.assertEqual(code, 1)
        self.assertEqual(len(fake.calls), 1)
        self.assertIn("verdict failed", out)

    def test_check_on_the_toolkit(self):
        code, out, err = self.aat("check", "--root", str(ROOT))
        self.assertEqual((code, err), (0, ""), out)
        self.assertIn("kind toolkit", out)
        self.assertIn("boundaries OK", out)

    def test_shortcuts_change_nothing_in_the_project(self):
        root = self.project()
        log = self.tmp / "build.log"
        log.write_text(GRADLE_LOG, encoding="utf-8")
        before = snapshot(root)
        with mock.patch.object(verifier, "verify", refuse_verify), \
                mock.patch.object(verifier, "git_revision", no_git), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("no process")):
            for argv in (("build",), ("build", "--dry-run"),
                         ("build", "--task", ":app:testDebugUnitTest"),
                         ("feature", "--request", "add a screen"),
                         ("fix", "--request", "x", "--log", str(log)),
                         ("check",)):
                for fmt in ("text", "json"):
                    with self.subTest(argv=argv, fmt=fmt):
                        code, _, err = self.aat(*argv, "--root", str(root), "--format", fmt)
                        self.assertIn(code, (0, 1))
                        self.assertNotIn("internal error", err)
        self.assertEqual(snapshot(root), before)

    def test_help_lists_the_options(self):
        for command, expected in (("build", ("--task", "--dry-run", "--execute", "--format")),
                                  ("feature", ("--request", "--dry-run", "--format")),
                                  ("fix", ("--request", "--log", "--dry-run", "--format")),
                                  ("check", ("--root", "--format"))):
            with self.subTest(command):
                out = io.StringIO()
                with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as done:
                    aat.build_parser().parse_args([command, "--help"])
                self.assertEqual(done.exception.code, 0)
                for option in expected:
                    self.assertIn(option, out.getvalue())


@unittest.skipUnless(HAS_GIT, "git with the audit options is not available")
class GitCase(Base):
    def git(self, root, *args):
        env = dict(git_env(), GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@example.invalid",
                   GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@example.invalid",
                   GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
        return subprocess.run(["git", *args], cwd=root, env=env, check=True,
                              capture_output=True, text=True).stdout.strip()

    def test_plan_reads_the_real_revision(self):
        root = self.project()
        self.git(root, "init", "-q")
        self.git(root, "add", ".")
        self.git(root, "commit", "-q", "-m", "start")
        head = self.git(root, "rev-parse", "HEAD")
        report = cs.plan_build(root, verify=refuse_verify)
        self.assertEqual((report["revision"], report["dirty"]), (head, False))
        (root / "app" / "new.txt").write_text("x", encoding="utf-8")
        report = cs.plan_build(root, execute=True, verify=refuse_verify)
        self.assertTrue(report["dirty"])
        self.assertFalse(report["ok"])


class LayerCase(unittest.TestCase):
    def test_module_sits_in_the_android_layer(self):
        self.assertEqual(boundaries.classify("cli_shortcuts"), "android")
        source = (SCRIPTS / "cli_shortcuts.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("cli_shortcuts", source), [])

    def test_module_opens_no_network_and_starts_no_process(self):
        source = (SCRIPTS / "cli_shortcuts.py").read_text(encoding="utf-8")
        roots, dynamic = boundaries.imports_of(source)
        self.assertFalse(dynamic)
        for forbidden in ("socket", "urllib", "http", "subprocess", "shutil"):
            self.assertNotIn(forbidden, roots)


if __name__ == "__main__":
    unittest.main()
