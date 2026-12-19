"""Tests of the device runner on a fake Android checkout.

The checkout is a temporary git repository with the files of a small Gradle
project; nothing in it is built. Gradle is replaced by a function that writes
result files, or by a stub `gradlew` shell script. No emulator, network or
model is used.
"""

import contextlib
import io
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import devicerunner  # noqa: E402
import evidencecheck  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")
CI_CONFIG = ROOT / ".github" / "device-runner" / "focus-garden.json"
CI_STORY = ROOT / ".github" / "device-runner" / "probe-story.md"
CONNECTED = "app/build/outputs/androidTest-results/connected/debug"
GLOB = "**/build/outputs/androidTest-results/connected/**/TEST-*.xml"
STORY = """# Show the garden
ID: GARDEN-1

## Acceptance criteria
- Given a saved plant, when the garden opens, then the plant is listed

## Tasks
- T1 [C1] paths: app/src/main/
"""
SUITE = ('<testsuite name="s" tests="%d">%s</testsuite>')
STUB_GRADLEW = """#!/bin/sh
mkdir -p %s
printf '<testsuite name="s" tests="2"><testcase name="a"/><testcase name="b"/></testsuite>' \\
  > %s/TEST-emulator-app-.xml
""" % (CONNECTED, CONNECTED)


def git(cwd, *args, data=None):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, input=data,
                          capture_output=True, text=True, check=True).stdout


def suite(tests=2, failed=0):
    cases = "".join('<testcase name="t%d">%s</testcase>'
                    % (i, '<failure message="x"/>' if i < failed else "")
                    for i in range(tests))
    return SUITE % (tests, cases)


def config(**changes):
    base = {"version": 1, "checks": [{"criterionId": "C1",
                                      "task": ":app:connectedDebugAndroidTest"}],
            "edits": [{"path": "app/src/main/Garden.kt", "content": "val plants = 2\n"}],
            "resultGlob": GLOB, "timeoutSeconds": 60, "maxRepairs": 0}
    base.update(changes)
    return base


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.checkout = self.tmp / "focus-garden"
        files = {"settings.gradle.kts": "include(\":app\")\n",
                 "app/build.gradle.kts": "plugins {}\n",
                 "gradle/libs.versions.toml": "[versions]\n",
                 "app/src/main/Garden.kt": "val plants = 1\n",
                 ".gitignore": "build/\n.gradle/\n",
                 "gradlew": STUB_GRADLEW}
        for name, text in files.items():
            path = self.checkout / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (self.checkout / "gradlew").chmod(0o755)
        git(self.checkout, "init", "-q")
        git(self.checkout, "add", "-A")
        git(self.checkout, "commit", "-q", "-m", "base")
        self.base = git(self.checkout, "rev-parse", "HEAD").strip()
        self.out = self.tmp / "evidence"
        self.calls = []

    def runner(self, text=None, code=0, touch=None):
        """A fake Gradle: writes one connected result file in the worktree."""
        def run(argv, cwd, timeout):
            self.calls.append((argv[-1], Path(cwd)))
            results = Path(cwd) / CONNECTED
            results.mkdir(parents=True, exist_ok=True)
            (results / "TEST-emulator.xml").write_text(text or suite(), encoding="utf-8")
            if touch:
                (Path(cwd) / touch).write_text("changed by the build\n", encoding="utf-8")
            return code
        return run

    def run_runner(self, cfg=None, story=STORY, patch=None, runner=None):
        return devicerunner.run(self.checkout, cfg or config(), story, self.out, patch,
                                runner=runner or self.runner(), workroot=self.tmp)

    def assert_checkout_untouched(self):
        self.assertEqual(git(self.checkout, "rev-parse", "HEAD").strip(), self.base)
        self.assertEqual(git(self.checkout, "status", "--porcelain"), "")
        self.assertEqual(len(git(self.checkout, "worktree", "list").splitlines()), 1)


class ConfigCase(unittest.TestCase):
    def test_good_config(self):
        self.assertEqual(devicerunner.check_config(config()), [])

    def test_bad_configs(self):
        cases = {"version": config(version=2), "no checks": config(checks=[]),
                 "bad check": config(checks=[{"criterionId": "C 1", "task": "x"}]),
                 "unknown key": config(extra=1),
                 "edit path": config(edits=[{"path": "../x", "content": ""}]),
                 "absolute edit": config(edits=[{"path": "/x", "content": ""}]),
                 "timeout": config(timeoutSeconds=0), "repairs": config(maxRepairs=True),
                 "pattern": config(allowedTasks=["("]), "task id": config(taskId="a b"),
                 "glob": config(resultGlob="")}
        for name, cfg in cases.items():
            with self.subTest(name):
                self.assertTrue(devicerunner.check_config(cfg))
        self.assertEqual(devicerunner.check_config([]), ["version must be 1"])

    def test_result_glob_must_stay_inside_build(self):
        for glob in ("**/*", "**", "*", "local.properties", "**/.git/**", "**/build/**",
                     "../build/TEST-*.xml", "", None, 1):
            with self.subTest(glob):
                found = devicerunner.check_config(config(resultGlob=glob))
                self.assertEqual(len(found), 1, found)
                self.assertTrue(found[0].startswith("resultGlob: "), found)

    def test_the_shipped_ci_config_and_story_are_usable(self):
        cfg = json.loads(CI_CONFIG.read_text(encoding="utf-8"))
        self.assertEqual(devicerunner.check_config(cfg), [])
        refined, task = devicerunner.plan_task(CI_STORY.read_text(encoding="utf-8"),
                                               cfg["taskId"])
        self.assertEqual(refined["status"], "ready")
        self.assertEqual(task["allowedPaths"], ["device-runner/"])
        self.assertEqual({c["criterionId"] for c in cfg["checks"]}, set(task["criteria"]))
        self.assertEqual([c["task"] for c in cfg["checks"]], [":app:connectedDebugAndroidTest"])


class PlanCase(unittest.TestCase):
    def test_story_gives_a_task_with_allowed_paths(self):
        refined, task = devicerunner.plan_task(STORY)
        self.assertEqual((task["id"], task["allowedPaths"], task["criteria"]),
                         ("T1", ["app/src/main/"], ["C1"]))

    def test_unclear_story_needs_input(self):
        refined, task = devicerunner.plan_task(STORY.replace("is listed", "loads fast"))
        self.assertIsNone(task)
        self.assertEqual(refined["status"], "needs_input")

    def test_task_choice(self):
        two = STORY + "- T2 [C1] paths: app/src/test/ after: T1\n"
        with self.assertRaises(devicerunner.RunnerError):
            devicerunner.plan_task(two)
        self.assertEqual(devicerunner.plan_task(two, "T2")[1]["id"], "T2")
        with self.assertRaises(devicerunner.RunnerError):
            devicerunner.plan_task(two, "T9")
        with self.assertRaises(devicerunner.RunnerError):
            devicerunner.plan_task(STORY.replace("paths: app/src/main/", "paths: ../x"))


class EditsCase(Base):
    def test_edit_and_new_file_patch_applies(self):
        edits = [{"path": "app/src/main/Garden.kt", "content": "val plants = 3\n"},
                 {"path": "app/src/main/New.kt", "content": "val n = 1"}]
        patch = devicerunner.edits_patch(self.checkout, self.base, edits)
        git(self.checkout, "apply", "--check", "-", data=patch)
        self.assertIn("new file mode 100644", patch)

    def test_no_change_is_refused(self):
        same = [{"path": "app/src/main/Garden.kt", "content": "val plants = 1\n"}]
        with self.assertRaises(devicerunner.RunnerError):
            devicerunner.edits_patch(self.checkout, self.base, same)


class RunCase(Base):
    def test_accepted_run_writes_sealed_evidence(self):
        code, report = self.run_runner()
        self.assertEqual(code, 0, report)
        self.assertEqual(report["status"], "accepted")
        self.assertEqual(report["base"], self.base)
        self.assertEqual(report["allowedPaths"], ["app/src/main/"])
        self.assertEqual([g["accepted"] for g in report["gate"]], [True])
        self.assertEqual(self.calls[0][0], ":app:connectedDebugAndroidTest")
        evidence = json.loads((self.out / "evidence.json").read_text(encoding="utf-8"))
        self.assertEqual(len(evidence), 1)
        self.assertEqual(evidencecheck.verify_signature(evidence[0]), [])
        self.assertEqual(evidence[0]["revision"], report["head"])
        self.assertEqual(evidence[0]["executedTests"], 2)
        saved = json.loads((self.out / "report.json").read_text(encoding="utf-8"))
        self.assertEqual(saved["status"], "accepted")
        patch = (self.out / "patch.diff").read_text(encoding="utf-8")
        self.assertIn("+val plants = 2", patch)
        git(self.checkout, "apply", "--check", "-", data=patch)
        self.assert_checkout_untouched()

    def test_patch_file_replaces_the_edits(self):
        patch = devicerunner.edits_patch(
            self.checkout, self.base, [{"path": "app/src/main/Garden.kt", "content": "x\n"}])
        code, report = self.run_runner(config(edits=[]), patch=patch)
        self.assertEqual(code, 0, report)

    def test_failing_tests_are_rejected(self):
        code, report = self.run_runner(runner=self.runner(suite(3, failed=1), code=1))
        self.assertEqual((code, report["status"]), (1, "rejected"))
        self.assertEqual(report["worker"]["status"], "failed")
        self.assertFalse(report["gate"][0]["accepted"])
        self.assertIn("verdict is failed", report["gate"][0]["reasons"])
        self.assert_checkout_untouched()

    def test_no_results_are_rejected(self):
        def silent(argv, cwd, timeout):
            return 0
        code, report = self.run_runner(runner=silent)
        self.assertEqual((code, report["status"]), (1, "rejected"))

    def test_a_build_that_edits_tracked_files_is_rejected(self):
        code, report = self.run_runner(runner=self.runner(touch="app/src/main/Garden.kt"))
        self.assertEqual(code, 1)
        self.assertIn("tracked files changed during the run", report["gate"][0]["reasons"])

    def test_patch_outside_the_story_paths_is_rejected(self):
        cfg = config(edits=[{"path": "app/build.gradle.kts", "content": "x\n"}])
        code, report = self.run_runner(cfg)
        self.assertEqual(code, 1)
        self.assertIn("outside the allowed paths", report["worker"]["reason"])
        self.assertEqual(self.calls, [])

    def test_protected_files_stay_protected_inside_the_story_paths(self):
        story = STORY.replace("paths: app/src/main/", "paths: gradle/")
        cfg = config(edits=[{"path": "gradle/libs.versions.toml", "content": "x\n"}])
        code, report = self.run_runner(cfg, story=story)
        self.assertEqual(code, 1)
        self.assertIn("protected path", report["worker"]["reason"])

    def test_unclear_story_exits_1_with_the_question(self):
        code, report = self.run_runner(story=STORY.replace("is listed", "loads fast"))
        self.assertEqual((code, report["status"]), (1, "needs_input"))
        self.assertIn("fast", report["question"])
        self.assertEqual(self.calls, [])

    def test_input_errors(self):
        cases = [(config(checks=[{"criterionId": "C2", "task": ":app:x"}]), None),
                 (config(edits=[]), None), (config(version=3), None)]
        for cfg, patch in cases:
            with self.subTest(cfg):
                with self.assertRaises(devicerunner.RunnerError):
                    self.run_runner(cfg, patch=patch)
        with self.assertRaises(devicerunner.RunnerError):
            devicerunner.run(self.checkout, config(), STORY, self.out, base="HEAD")

    def test_the_shipped_ci_config_runs_on_the_fake_checkout(self):
        cfg = json.loads(CI_CONFIG.read_text(encoding="utf-8"))
        code, report = self.run_runner(cfg, story=CI_STORY.read_text(encoding="utf-8"))
        self.assertEqual(code, 0, report)
        self.assertIn("device-runner/PROBE.md",
                      (self.out / "patch.diff").read_text(encoding="utf-8"))
        self.assert_checkout_untouched()


@unittest.skipUnless(os.name == "posix", "the stub gradlew is a shell script")
class CommandLineCase(Base):
    def cli(self, *args):
        return subprocess.run([sys.executable, str(HERE / "devicerunner.py")] + list(args),
                              capture_output=True, text=True, cwd=self.tmp)

    def files(self, cfg=None, story=STORY):
        (self.tmp / "config.json").write_text(json.dumps(cfg or config()), encoding="utf-8")
        (self.tmp / "story.md").write_text(story, encoding="utf-8")
        return ["--checkout", str(self.checkout), "--config", str(self.tmp / "config.json"),
                "--story", str(self.tmp / "story.md"), "--out", str(self.out)]

    def test_end_to_end_with_a_stub_gradle_wrapper(self):
        done = self.cli(*self.files(), "--format", "json")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = json.loads(done.stdout)
        self.assertEqual(report["status"], "accepted")
        self.assertEqual(report["evidence"][0]["executedTests"], 2)
        self.assert_checkout_untouched()

    def test_text_output(self):
        done = self.cli(*self.files())
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertTrue(done.stdout.startswith("status accepted\n"), done.stdout)
        self.assertIn("gate C1 accepted", done.stdout)

    def test_usage_and_input_errors_exit_2_without_paths(self):
        args = self.files()
        cases = [[], args[:2],
                 args[:3] + [str(self.tmp / "missing.json")] + args[4:],
                 ["--checkout", str(self.tmp / "nowhere")] + args[2:]]
        (self.tmp / "bad.json").write_text("{", encoding="utf-8")
        cases.append(args[:3] + [str(self.tmp / "bad.json")] + args[4:])
        for argv in cases:
            with self.subTest(argv):
                done = self.cli(*argv)
                self.assertEqual(done.returncode, 2, done.stderr)
                self.assertEqual(done.stdout, "")
                self.assertTrue(done.stderr.startswith("devicerunner: "), done.stderr)
                self.assertNotIn(str(self.tmp), done.stderr)

    def test_internal_error_exits_3(self):
        out, err = io.StringIO(), io.StringIO()
        args = self.files()

        def boom(*a, **k):
            raise RuntimeError("secret detail")
        original = devicerunner.run
        devicerunner.run = boom
        try:
            with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
                code = devicerunner.main(args)
        finally:
            devicerunner.run = original
        self.assertEqual(code, 3)
        self.assertEqual(err.getvalue(), "devicerunner: internal error (RuntimeError)\n")


if __name__ == "__main__":
    unittest.main()
