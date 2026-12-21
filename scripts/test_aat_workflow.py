"""Tests of the workflow commands of aat.py: verify, gate, work, review, refine,
schedule, bindings, evaluate, device-matrix and boundaries.

The project is a temporary git repository shaped like an Android project. Its
`gradlew` is a stub shell script that writes one JUnit result file, so no
Gradle, JDK or emulator is needed. No network.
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
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import evidencecheck  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")
TASK = ":app:testDebugUnitTest"
RESULTS = "app/build/test-results/testDebugUnitTest"
# Fails when the feature file says FAIL, otherwise passes two tests.
GRADLEW = """#!/bin/sh
mkdir -p %(dir)s
if grep -q FAIL app/src/main/Feature.kt; then
  printf '<testsuite name="s" tests="1"><testcase name="a"><failure message="x"/></testcase></testsuite>' > %(dir)s/TEST-s.xml
  exit 1
fi
printf '<testsuite name="s" tests="2"><testcase name="a"/><testcase name="b"/></testsuite>' > %(dir)s/TEST-s.xml
""" % {"dir": RESULTS}
STORY = """# Show the garden
ID: GARDEN-1

## Acceptance criteria
- Given a saved plant, when the garden opens, then the plant is listed

## Tasks
- T1 [C1] paths: app/src/main/
"""


def git(cwd, *args, data=None):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, input=data,
                          capture_output=True, text=True, check=True).stdout


@unittest.skipUnless(os.name == "posix", "the stub gradlew is a shell script")
class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "project"
        files = {"settings.gradle.kts": "include(\":app\")\n",
                 "app/src/main/Feature.kt": "val x = 1\n", ".gitignore": "build/\n",
                 "gradlew": GRADLEW}
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (self.repo / "gradlew").chmod(0o755)
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD").strip()

    def file(self, name, value):
        path = self.tmp / name
        path.write_text(value if isinstance(value, str) else json.dumps(value),
                        encoding="utf-8")
        return str(path)

    def cli(self, *args):
        """(code, stdout, stderr) of aat.main in this process."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = aat.main([str(a) for a in args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def json_cli(self, *args):
        code, out, err = self.cli(*args, "--format", "json")
        document = json.loads(out) if out else None
        return code, document, err

    def assert_refused(self, result, text=None):
        code, out, err = result
        self.assertEqual((code, out), (2, ""), err)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("aat: "), err)
        self.assertNotIn(str(self.tmp), err)
        self.assertNotIn("internal error", err)
        if text:
            self.assertIn(text, err)

    def patch(self, text):
        scratch = self.tmp / "scratch"
        git(self.tmp, "clone", "-q", str(self.repo), str(scratch))
        (scratch / "app/src/main/Feature.kt").write_text(text, encoding="utf-8")
        diff = git(scratch, "diff")
        subprocess.run(["rm", "-rf", str(scratch)], check=True)
        return self.file("change.diff", diff)

    def taskspec(self, **changes):
        task = {"schemaVersion": 1, "id": "T1", "workItemId": "GARDEN-1",
                "workItemRevision": 1, "scopeHash": "0" * 64, "criteria": ["C1"],
                "dependencies": [], "allowedPaths": ["app/src/main/"], "tools": [],
                "budget": {"maxSeconds": 60, "maxCostUnits": 1, "maxAttempts": 1},
                "checks": [{"id": "K1", "criterionId": "C1", "command": TASK,
                            "kind": "automatic"}]}
        task.update(changes)
        return self.file("task.json", task)

    def verified_evidence(self):
        code, document, err = self.json_cli("verify", "--root", self.repo, "--gradle-task", TASK,
                                            "--criterion", "C1", "--revision", self.base)
        self.assertEqual(code, 0, err)
        return document["evidence"]


class VerifyCase(Base):
    def test_a_relative_root_runs_the_project_wrapper(self):
        # Issue 92: `--root .` used to run `gradlew` from PATH and fail.
        import verifier
        previous = os.getcwd()
        os.chdir(self.repo)
        self.addCleanup(os.chdir, previous)
        result = verifier.verify(".", TASK, "C1", self.base)
        self.assertEqual((result["verdict"], result["evidence"]["exitCode"],
                          result["evidence"]["executedTests"]), ("passed", 0, 2), result)
        code, document, err = self.json_cli("verify", "--root", ".", "--gradle-task", TASK,
                                            "--criterion", "C1", "--revision", self.base)
        self.assertEqual((code, err, document["verdict"]), (0, "", "passed"), document)
        self.assertNotIn(str(self.tmp), json.dumps(document))

    def test_pass_prints_sealed_evidence_and_writes_out(self):
        out = self.tmp / "evidence.json"
        code, document, err = self.json_cli("verify", "--root", self.repo, "--gradle-task",
                                            TASK, "--criterion", "C1", "--revision", self.base,
                                            "--out", out)
        self.assertEqual((code, err), (0, ""))
        self.assertEqual((document["tool"], document["ok"], document["verdict"]),
                         ("aat verify", True, "passed"))
        saved = json.loads(out.read_text(encoding="utf-8"))
        self.assertEqual(saved, document["evidence"])
        self.assertEqual(evidencecheck.verify_signature(saved), [])
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_text_output_and_failure_exit_1(self):
        code, out, _ = self.cli("verify", "--root", self.repo, "--gradle-task", TASK,
                                "--criterion", "C1", "--revision", self.base)
        self.assertEqual(code, 0)
        self.assertTrue(out.startswith("verdict passed\n"), out)
        (self.repo / "app/src/main/Feature.kt").write_text("FAIL\n", encoding="utf-8")
        code, out, _ = self.cli("verify", "--root", self.repo, "--gradle-task", TASK,
                                "--criterion", "C1", "--revision", self.base, "--allow-dirty")
        self.assertEqual(code, 1)
        self.assertIn("class test-failure", out)

    def test_blocked_task_and_stale_revision_exit_1(self):
        for task, revision in (("clean", self.base), (TASK, "f" * 40)):
            with self.subTest(task):
                code, document, _ = self.json_cli("verify", "--root", self.repo, "--gradle-task",
                                                  task, "--criterion", "C1",
                                                  "--revision", revision)
                self.assertEqual((code, document["verdict"]), (1, "blocked"))

    def test_input_errors_exit_2(self):
        base = ["verify", "--root", self.repo, "--gradle-task", TASK]
        self.assert_refused(self.cli(*base, "--criterion", "C1", "--revision", "HEAD"),
                            "--revision must be a full commit id")
        self.assert_refused(self.cli(*base, "--criterion", "C 1", "--revision", self.base))
        self.assert_refused(self.cli(*base, "--criterion", "C1", "--revision", self.base,
                                     "--timeout", "0"))
        self.assert_refused(self.cli(*base, "--criterion", "C1"))

    def ignored_local_files(self):
        """An ignored local.properties and stale results; the paths a glob must not delete."""
        (self.repo / ".git" / "info").mkdir(exist_ok=True)
        (self.repo / ".git" / "info" / "exclude").write_text("local.properties\n",
                                                             encoding="utf-8")
        (self.repo / "local.properties").write_text("sdk.dir=/sdk\n", encoding="utf-8")
        stale = self.repo / RESULTS / "TEST-old.xml"
        stale.parent.mkdir(parents=True)
        stale.write_text("old", encoding="utf-8")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        return [self.repo / "local.properties", self.repo / ".git" / "HEAD",
                self.repo / ".git" / "config", self.repo / ".git" / "info" / "exclude",
                self.repo / "gradlew", self.repo / "app/src/main/Feature.kt", stale]

    def test_broad_result_glob_is_refused_and_deletes_nothing(self):
        kept = self.ignored_local_files()
        base = ["verify", "--root", self.repo, "--gradle-task", TASK, "--criterion", "C1",
                "--revision", self.base, "--result-glob"]
        for pattern in ("**/*", "**", "*", "**/*.properties", "local.properties",
                        "**/.git/**", "**/build/**", "../build/TEST-*.xml", ""):
            with self.subTest(pattern):
                self.assert_refused(self.cli(*base, pattern), "--result-glob")
                for path in kept:
                    self.assertTrue(path.is_file(), path)
                self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.base)
                self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(git(self.repo, "fsck", "--no-progress"), "")

    def test_result_glob_inside_build_is_used(self):
        kept = self.ignored_local_files()
        code, document, err = self.json_cli(
            "verify", "--root", self.repo, "--gradle-task", TASK, "--criterion", "C1",
            "--revision", self.base, "--result-glob", "app/build/test-results/**/TEST-*.xml")
        self.assertEqual((code, document["verdict"]), (0, "passed"), err)
        self.assertFalse(kept.pop().exists())
        for path in kept:
            self.assertTrue(path.is_file(), path)


class PureJvmModuleCase(Base):
    """A pure JVM module, `:core:domain`, runs its `test` task, not a variant task."""

    def setUp(self):
        super().setUp()
        results = "core/domain/build/test-results/test"
        script = ("#!/bin/sh\n"
                  "[ \"$1\" = \":core:domain:test\" ] || exit 3\n"
                  "mkdir -p %s\n"
                  "printf '<testsuite name=\"s\" tests=\"3\"><testcase name=\"a\"/>"
                  "<testcase name=\"b\"/><testcase name=\"c\"/></testsuite>' "
                  "> %s/TEST-d.xml\n" % (results, results))
        (self.repo / "gradlew").write_text(script, encoding="utf-8")
        (self.repo / "settings.gradle.kts").write_text(
            "include(\":app\", \":core:domain\")\n", encoding="utf-8")
        domain = self.repo / "core" / "domain"
        domain.mkdir(parents=True)
        (domain / "build.gradle.kts").write_text("plugins { kotlin(\"jvm\") }\n",
                                                 encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "jvm module")
        self.base = git(self.repo, "rev-parse", "HEAD").strip()

    def test_verify_runs_the_jvm_test_task_and_gate_accepts_it(self):
        code, document, err = self.json_cli("verify", "--root", self.repo, "--gradle-task",
                                            ":core:domain:test", "--criterion", "C1",
                                            "--revision", self.base)
        self.assertEqual(code, 0, (document, err))
        evidence = document["evidence"]
        self.assertEqual((document["verdict"], evidence["executedTests"], evidence["exitCode"]),
                         ("passed", 3, 0))
        self.assertEqual(evidence["command"], "./gradlew :core:domain:test")
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        code, document, _ = self.json_cli("gate", "--root", self.repo, "--evidence",
                                          self.file("jvm.json", evidence),
                                          "--revision", self.base)
        self.assertEqual((code, document["accepted"]), (0, True))

    def test_lookalike_tasks_are_blocked_before_gradle_runs(self):
        for task in (":core:domain:testFixturesJar", ":core:domain:testClasses",
                     ":core:domain:publishToMavenLocal", ":core:domain:test --offline"):
            with self.subTest(task=task):
                code, document, _ = self.json_cli("verify", "--root", self.repo,
                                                  "--gradle-task", task, "--criterion", "C1",
                                                  "--revision", self.base)
                self.assertEqual((code, document["verdict"], document["failureClass"]),
                                 (1, "blocked", "task-not-allowed"))
                self.assertEqual(document["evidence"]["exitCode"], -1)
        self.assertFalse((self.repo / "core/domain/build").exists())


class BuildTaskCase(Base):
    """Assemble and lint tasks write an APK or a lint report and no test results."""

    def setUp(self):
        super().setUp()
        script = ("#!/bin/sh\n"
                  "[ -f fail-build ] && exit 1\n"
                  "case \"$1\" in\n"
                  "  :app:assembleDebug) mkdir -p app/build/outputs/apk/debug && "
                  "printf apk > app/build/outputs/apk/debug/app-debug.apk ;;\n"
                  "  :app:lintDebug) mkdir -p app/build/reports && "
                  "printf '<issues/>' > app/build/reports/lint-results-debug.xml ;;\n"
                  "  *) exit 3 ;;\n"
                  "esac\n")
        (self.repo / "gradlew").write_text(script, encoding="utf-8")
        (self.repo / ".gitignore").write_text("build/\nfail-build\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "build stub")
        self.base = git(self.repo, "rev-parse", "HEAD").strip()

    def verify(self, task):
        return self.json_cli("verify", "--root", self.repo, "--gradle-task", task,
                             "--criterion", "C1", "--revision", self.base)

    def gate(self, evidence, name="build.json"):
        return self.json_cli("gate", "--root", self.repo, "--evidence",
                             self.file(name, evidence), "--revision", self.base)

    def test_assemble_and_lint_pass_and_the_gate_accepts_them(self):
        for task in (":app:assembleDebug", ":app:lintDebug"):
            with self.subTest(task):
                code, document, err = self.verify(task)
                self.assertEqual(code, 0, (document, err))
                evidence = document["evidence"]
                self.assertEqual((document["verdict"], evidence["exitCode"],
                                  evidence["executedTests"], evidence["taskKind"]),
                                 ("passed", 0, 0, "build"))
                code, document, _ = self.gate(evidence)
                self.assertEqual((code, document["accepted"]), (0, True), document)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_a_failing_build_is_refused(self):
        (self.repo / "fail-build").write_text("", encoding="utf-8")
        code, document, _ = self.verify(":app:assembleDebug")
        self.assertEqual((code, document["verdict"], document["failureClass"]),
                         (1, "failed", "build-failure"))
        code, document, _ = self.gate(document["evidence"])
        self.assertEqual((code, document["accepted"]), (1, False))

    def test_a_forged_test_record_with_a_build_kind_is_refused(self):
        code, document, _ = self.verify(":app:assembleDebug")
        self.assertEqual(code, 0)
        forged = evidencecheck.seal(dict(document["evidence"], command="./gradlew " + TASK))
        code, document, _ = self.gate(forged)
        self.assertEqual((code, document["accepted"]), (1, False))
        reasons = document["records"][0]["reasons"]
        self.assertIn("task kind does not match the command", reasons)
        self.assertIn("no test was executed", reasons)


class GateCase(Base):
    def test_accepts_and_rejects(self):
        evidence = self.verified_evidence()
        good = self.file("good.json", evidence)
        code, document, _ = self.json_cli("gate", "--root", self.repo, "--evidence", good,
                                          "--revision", self.base)
        self.assertEqual((code, document["accepted"]), (0, True))
        code, document, _ = self.json_cli("gate", "--root", self.repo, "--evidence", good,
                                          "--revision", "f" * 40)
        self.assertEqual(code, 1)
        tampered = self.file("bad.json", [dict(evidence, executedTests=99)])
        code, out, _ = self.cli("gate", "--root", self.repo, "--evidence", tampered,
                                "--revision", self.base)
        self.assertEqual(code, 1)
        self.assertIn("evidence digest does not match its content", out)
        empty = self.file("empty.json", [])
        self.assertEqual(self.cli("gate", "--root", self.repo, "--evidence", empty,
                                  "--revision", self.base)[0], 1)

    def test_claim_is_compared(self):
        evidence = dict(self.verified_evidence(), verdict="failed")
        claim = self.file("claim.json", {"status": "passed"})
        code, document, _ = self.json_cli("gate", "--root", self.repo, "--evidence",
                                          self.file("e.json", evidence), "--revision", self.base,
                                          "--claim", claim)
        self.assertEqual(code, 1)
        self.assertIn("claim of success contradicts the evidence",
                      document["records"][0]["reasons"])

    def test_input_errors_exit_2(self):
        args = ["gate", "--root", self.repo, "--revision", self.base, "--evidence"]
        self.assert_refused(self.cli(*args, self.tmp / "missing.json"), "evidence cannot be read")
        self.assert_refused(self.cli(*args, self.file("x.json", "{")), "not valid JSON")
        self.assert_refused(self.cli(*args, self.file("y.json", "[1]")), "list of objects")
        self.assert_refused(self.cli(*args, self.file("z.json", "NaN")), "not valid JSON")


class WorkCase(Base):
    def test_taskspec_patch_is_verified_and_gated(self):
        out = self.tmp / "work-out"
        code, document, err = self.json_cli("work", "--root", self.repo, "--task",
                                            self.taskspec(), "--patch",
                                            self.patch("val x = 2\n"), "--out", out)
        self.assertEqual(code, 0, (document, err))
        self.assertEqual(document["status"], "accepted")
        self.assertEqual(document["allowedPaths"], ["app/src/main/"])
        self.assertEqual(sorted(p.name for p in out.iterdir()),
                         ["evidence.json", "patch.diff", "report.json"])
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.base)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_failing_patch_and_scope_violation_exit_1(self):
        code, document, _ = self.json_cli("work", "--root", self.repo, "--task", self.taskspec(),
                                          "--patch", self.patch("FAIL\n"))
        self.assertEqual((code, document["status"]), (1, "rejected"))
        narrow = self.taskspec(allowedPaths=["app/src/test/"])
        code, document, _ = self.json_cli("work", "--root", self.repo, "--task", narrow,
                                          "--patch", self.patch("val x = 3\n"))
        self.assertEqual(code, 1)
        self.assertIn("outside the allowed paths", document["worker"]["reason"])

    def test_input_errors_exit_2(self):
        patch = self.patch("val x = 2\n")
        for task in (self.taskspec(allowedPaths=[]), self.taskspec(checks=[]),
                     self.taskspec(allowedPaths=["../x"]), self.file("t.json", [])):
            with self.subTest(task):
                self.assert_refused(self.cli("work", "--root", self.repo, "--task", task,
                                             "--patch", patch))
        self.assert_refused(self.cli("work", "--root", self.repo, "--task", self.taskspec(),
                                     "--patch", patch, "--base", "main"))
        self.assert_refused(self.cli("work", "--root", self.repo, "--task", self.taskspec(),
                                     "--patch", patch, "--max-repairs", "-1"))
        self.assert_refused(self.cli("work", "--root", self.repo, "--task", self.taskspec(),
                                     "--patch", patch, "--result-glob", "**/*"),
                            "--result-glob")


class ReviewCase(Base):
    def head_commit(self):
        (self.repo / "app/src/main/Feature.kt").write_text("val x = 5\n", encoding="utf-8")
        git(self.repo, "commit", "-q", "-am", "change")
        return git(self.repo, "rev-parse", "HEAD").strip()

    def test_bundle_ready_and_not_ready(self):
        head = self.head_commit()
        record = self.verified_evidence_at(head)
        evidence = self.file("e.json", [record])
        out = self.tmp / "bundle"
        code, document, err = self.json_cli("review", "--root", self.repo, "--base", self.base,
                                            "--head", head, "--evidence", evidence, "--out", out)
        self.assertEqual((code, document["ready"]), (0, True), (document, err))
        self.assertTrue((out / "summary.md").is_file())
        stale = self.file("s.json", [evidencecheck.seal(dict(record, revision=self.base))])
        code, document, _ = self.json_cli("review", "--root", self.repo, "--base", self.base,
                                          "--head", head, "--evidence", stale)
        self.assertEqual((code, document["ready"]), (1, False))

    def verified_evidence_at(self, sha):
        code, document, err = self.json_cli("verify", "--root", self.repo, "--gradle-task", TASK,
                                            "--criterion", "C1", "--revision", sha)
        self.assertEqual(code, 0, err)
        return document["evidence"]

    def test_unknown_commit_exits_2(self):
        evidence = self.file("e.json", [])
        self.assert_refused(self.cli("review", "--root", self.repo, "--base", self.base,
                                     "--head", "0" * 40, "--evidence", evidence))


class RefineCase(Base):
    def test_ready_story(self):
        code, document, _ = self.json_cli("refine", "--root", self.repo, "--story",
                                          self.file("story.md", STORY))
        self.assertEqual((code, document["order"]), (0, ["T1"]))
        self.assertEqual(document["tasks"][0]["allowedPaths"], ["app/src/main/"])

    def test_story_that_needs_input_exits_1(self):
        code, out, _ = self.cli("refine", "--root", self.repo, "--story",
                                self.file("story.md", STORY.replace("is listed", "loads fast")))
        self.assertEqual(code, 1)
        self.assertIn("status needs_input", out)
        self.assertIn("question ", out)

    def test_unreadable_story_exits_2(self):
        self.assert_refused(self.cli("refine", "--root", self.repo, "--story",
                                     self.tmp / "none.md"), "story cannot be read")


class ScheduleCase(Base):
    def test_overlapping_allowed_paths_wait(self):
        tasks = self.file("tasks.json", [{"id": "A", "allowedPaths": ["app/src/"]},
                                         {"id": "B", "allowedPaths": ["app/src/main/"]},
                                         {"id": "C", "allowedPaths": ["core/"]}])
        code, document, _ = self.json_cli("schedule", "--root", self.repo, "--tasks", tasks)
        self.assertEqual((code, document["ready"]), (0, ["A", "C"]))
        code, out, _ = self.cli("schedule", "--root", self.repo, "--tasks", tasks, "--lanes", "1")
        self.assertEqual(out, "ready A\n")

    def test_bad_tasks_exit_2(self):
        for value in ([{"id": "A"}, {"id": "A"}], [{"x": 1}],
                      [{"id": "A", "dependencies": ["Z"]}]):
            with self.subTest(value):
                self.assert_refused(self.cli("schedule", "--root", self.repo, "--tasks",
                                             self.file("t.json", value)))
        tasks = self.file("t.json", [{"id": "A"}])
        self.assert_refused(self.cli("schedule", "--root", self.repo, "--tasks", tasks,
                                     "--lanes", "0"))

    def test_allowed_paths_that_are_not_a_list_of_strings_exit_2(self):
        for value in (None, "app/", 3, ["app/", 3], [None], {"app/": True}):
            for key in ("allowedPaths", "paths"):
                with self.subTest((key, value)):
                    tasks = self.file("t.json", [{"id": "T1", key: value}])
                    self.assert_refused(self.cli("schedule", "--root", self.repo,
                                                 "--tasks", tasks),
                                        "%s must be a list of strings" % key)


class BindingsCase(Base):
    CONFIG = {"version": 1, "project": "p", "bindings": {"work.read": {
        "connection": "tracker", "tool": "get_issue", "inputs": {"key": "id"},
        "outputs": {"title": "/summary"}, "mode": "read"}}}

    def test_config_and_advertised_tools(self):
        config = self.file("b.json", self.CONFIG)
        self.assertEqual(self.cli("bindings", "--root", self.repo, "--config", config)[0], 0)
        advertised = self.file("a.json", {"tracker": [{"name": "get_issue", "inputSchema": {
            "properties": {"key": {}}, "required": ["key"]}}]})
        self.assertEqual(self.cli("bindings", "--root", self.repo, "--config", config,
                                  "--advertised", advertised)[0], 0)
        missing = self.file("m.json", {"tracker": []})
        code, document, _ = self.json_cli("bindings", "--root", self.repo, "--config", config,
                                          "--advertised", missing)
        self.assertEqual(code, 1)
        self.assertIn("work.read: tool get_issue is not advertised", document["problems"])
        bad = self.file("bad.json", {"version": 2})
        self.assertEqual(self.cli("bindings", "--root", self.repo, "--config", bad)[0], 1)
        self.assert_refused(self.cli("bindings", "--root", self.repo, "--config",
                                     self.file("l.json", [])), "must be an object")


class EvaluateCase(Base):
    def test_scorecard(self):
        results = self.file("r.json", [
            {"id": "1", "class": "ui", "app": "a", "arm": "aat", "eligible": True,
             "outcome": "accepted", "elapsedMin": 5, "cost": 2},
            {"id": "2", "class": "ui", "app": "a", "arm": "aat", "eligible": True,
             "outcome": "failed", "elapsedMin": 7, "cost": 1}])
        code, document, _ = self.json_cli("evaluate", "--root", self.repo, "--results", results,
                                          "--incoming", "4")
        self.assertEqual(code, 0)
        card = document["scorecard"]
        self.assertEqual((card["tasks"], card["developerFreeCompletion"], card["coverage"]),
                         (2, 0.5, 0.5))
        self.assert_refused(self.cli("evaluate", "--root", self.repo, "--results", results,
                                     "--incoming", "-1"))


class DeviceMatrixCase(Base):
    def test_matrix(self):
        matrix = self.file("m.json", [{"id": "R1", "requirement": "mandatory",
                                       "apiLevels": [34]}])
        passed = self.file("e.json", [{"rowId": "R1", "revision": self.base, "kind": "emulator",
                                       "api": 34, "verdict": "passed"}])
        args = ["device-matrix", "--root", self.repo, "--matrix", matrix,
                "--revision", self.base, "--evidence"]
        code, document, _ = self.json_cli(*args, passed)
        self.assertEqual((code, document["overall"]), (0, "passed"))
        code, out, _ = self.cli(*args, self.file("none.json", []))
        self.assertEqual(code, 1)
        self.assertIn("overall blocked", out)
        bad = self.file("bad.json", [{"id": "R1", "requirement": "sometimes"}])
        self.assert_refused(self.cli("device-matrix", "--root", self.repo, "--matrix", bad,
                                     "--revision", self.base, "--evidence", passed))


class BoundariesCase(Base):
    def test_tree(self):
        code, document, _ = self.json_cli("boundaries", "--root", HERE.parent)
        self.assertEqual((code, document["problems"]), (0, []))
        scripts = self.tmp / "tree" / "scripts"
        scripts.mkdir(parents=True)
        (scripts / "refine.py").write_text("import verifier\n", encoding="utf-8")
        code, out, _ = self.cli("boundaries", "--root", scripts.parent)
        self.assertEqual(code, 1)
        self.assertIn("workflow module refine imports android module verifier", out)
        self.assert_refused(self.cli("boundaries", "--root", self.repo),
                            "ROOT/scripts is not a directory")


class EndToEndCase(Base):
    """worker, verifier and gate (and review) through the command line, as separate processes."""

    def aat(self, *args):
        return subprocess.run([sys.executable, str(HERE / "aat.py")] + [str(a) for a in args],
                              capture_output=True, text=True, cwd=self.tmp)

    def test_work_then_gate_then_review(self):
        out = self.tmp / "run"
        done = self.aat("work", "--root", self.repo, "--task", self.taskspec(),
                        "--patch", self.patch("val x = 2\n"), "--out", out, "--format", "json")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        report = json.loads(done.stdout)
        head = report["head"]
        self.assertNotEqual(head, self.base)
        evidence = out / "evidence.json"
        done = self.aat("gate", "--root", self.repo, "--evidence", evidence, "--revision", head)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertIn("C1 accepted", done.stdout)
        done = self.aat("gate", "--root", self.repo, "--evidence", evidence,
                        "--revision", self.base)
        self.assertEqual(done.returncode, 1, done.stdout)
        done = self.aat("review", "--root", self.repo, "--base", self.base, "--head", head,
                        "--evidence", evidence, "--format", "json")
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
        self.assertTrue(json.loads(done.stdout)["ready"])
        records = json.loads(evidence.read_text(encoding="utf-8"))
        records[0]["verdict"] = "passed"
        records[0]["executedTests"] = 7
        evidence.write_text(json.dumps(records), encoding="utf-8")
        done = self.aat("gate", "--root", self.repo, "--evidence", evidence, "--revision", head)
        self.assertEqual(done.returncode, 1)
        self.assertIn("digest does not match", done.stdout)
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.base)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")

    def test_failing_work_is_rejected_by_the_gate(self):
        out = self.tmp / "run"
        done = self.aat("work", "--root", self.repo, "--task", self.taskspec(),
                        "--patch", self.patch("FAIL\n"), "--out", out, "--format", "json")
        self.assertEqual(done.returncode, 1, done.stderr)
        head = json.loads(done.stdout)["head"]
        done = self.aat("gate", "--root", self.repo, "--evidence", out / "evidence.json",
                        "--revision", head, "--claim", self.file("c.json", {"status": "green"}))
        self.assertEqual(done.returncode, 1)
        self.assertIn("claim of success contradicts the evidence", done.stdout)


if __name__ == "__main__":
    unittest.main()
