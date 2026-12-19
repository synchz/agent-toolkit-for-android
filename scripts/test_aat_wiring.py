"""Tests of the `aat refine` and `aat verify` commands.

The verify tests use a real git repository whose `gradlew` is a small shell
script, so the command line reaches the verifier, starts a real process and
reads real result files. No Gradle, JDK or Android SDK is involved, so this is
evidence about the wiring, not about an Android build."""

import contextlib
import io
import json
import os
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")

WRAPPER = """#!/bin/sh
dir=app/build/test-results/testDebugUnitTest
mkdir -p "$dir"
cat > "$dir/TEST-a.xml" <<'XML'
<testsuite name="a" tests="2"><testcase name="one"/><testcase name="two">%s</testcase></testsuite>
XML
exit %d
"""
READY = "# Add a thing\n\n## Acceptance criteria\n- Given a, when b, then c\n"
VAGUE = "# Make it better\n\n## Acceptance criteria\n- It should be fast, etc\n"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, capture_output=True,
                          text=True, check=True).stdout.strip()


def run_aat(*argv):
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        code = aat.main(list(argv))
    return code, out.getvalue(), err.getvalue()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)


class RefineCase(Base):
    def story(self, text):
        path = self.tmp / "story.md"
        path.write_text(text, encoding="utf-8")
        return str(path)

    def test_ready_story(self):
        code, out, err = run_aat("refine", "--root", str(self.tmp), "--story", self.story(READY))
        self.assertEqual((code, out.strip(), err), (0, "status ready", ""))

    def test_story_that_needs_input(self):
        code, out, _ = run_aat("refine", "--root", str(self.tmp), "--story", self.story(VAGUE))
        self.assertEqual(code, 1)
        self.assertIn("status needs_input", out)
        self.assertIn("question Please decide", out)

    def test_json_output(self):
        code, out, _ = run_aat("refine", "--root", str(self.tmp), "--story", self.story(READY),
                               "--format", "json")
        document = json.loads(out)
        self.assertEqual((code, document["tool"], document["status"]), (0, "aat refine", "ready"))

    def test_unreadable_or_oversized_story(self):
        for story in (str(self.tmp / "missing.md"), self.story("x" * (aat.MAX_STORY_BYTES + 1))):
            with self.subTest(story[-10:]):
                code, out, err = run_aat("refine", "--root", str(self.tmp), "--story", story)
                self.assertEqual((code, out, err), (2, "", "aat: story cannot be read\n"))


class VerifyCase(Base):
    def make_repo(self, failure="", exit_code=0):
        repo = self.tmp / "app"
        repo.mkdir()
        git(repo, "init", "-q")
        wrapper = repo / "gradlew"
        wrapper.write_text(WRAPPER % (failure, exit_code), encoding="utf-8")
        wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
        (repo / ".gitignore").write_text("app/build/\n", encoding="utf-8")
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "base")
        return repo, git(repo, "rev-parse", "HEAD")

    def verify(self, repo, sha, *extra):
        return run_aat("verify", "--root", str(repo), "--task", ":app:testDebugUnitTest",
                       "--criterion", "C1", "--expect-sha", sha, "--format", "json", *extra)

    def test_a_passing_run_reaches_the_verifier_and_a_real_process(self):
        repo, sha = self.make_repo()
        code, out, err = self.verify(repo, sha)
        document = json.loads(out)
        self.assertEqual((code, err, document["verdict"], document["tool"]), (0, "", "passed", "aat verify"))
        self.assertEqual(document["evidence"]["executedTests"], 2)
        self.assertEqual(document["evidence"]["revision"], sha)
        self.assertEqual(document["evidence"]["exitCode"], 0)
        self.assertTrue((repo / "app/build/test-results/testDebugUnitTest/TEST-a.xml").is_file())

    def test_a_failing_test_exits_one(self):
        repo, sha = self.make_repo(failure="<failure/>", exit_code=1)
        code, out, _ = self.verify(repo, sha)
        document = json.loads(out)
        self.assertEqual((code, document["verdict"], document["failureClass"]), (1, "failed", "test-failure"))

    def test_zero_exit_with_a_failing_test_is_still_a_failure(self):
        repo, sha = self.make_repo(failure="<failure/>", exit_code=0)
        self.assertEqual(json.loads(self.verify(repo, sha)[1])["verdict"], "failed")

    def test_stale_revision_runs_nothing(self):
        repo, sha = self.make_repo()
        code, out, _ = self.verify(repo, "f" * 40)
        document = json.loads(out)
        self.assertEqual((code, document["verdict"], document["failureClass"]), (1, "blocked", "stale-revision"))
        self.assertFalse((repo / "app/build").exists())

    def test_task_outside_the_allow_list_runs_nothing(self):
        repo, sha = self.make_repo()
        code, out, _ = run_aat("verify", "--root", str(repo), "--task", "clean", "--criterion", "C1",
                               "--expect-sha", sha, "--format", "json")
        self.assertEqual((code, json.loads(out)["failureClass"]), (1, "task-not-allowed"))
        self.assertFalse((repo / "app/build").exists())

    def test_dirty_tree_is_blocked_unless_allowed(self):
        repo, sha = self.make_repo()
        (repo / "notes.txt").write_text("x", encoding="utf-8")
        self.assertEqual(json.loads(self.verify(repo, sha)[1])["failureClass"], "dirty-tree")
        self.assertEqual(json.loads(self.verify(repo, sha, "--allow-dirty")[1])["verdict"], "passed")

    def test_missing_wrapper_is_unavailable(self):
        repo, sha = self.make_repo()
        (repo / "gradlew").unlink()
        git(repo, "add", "-A")
        git(repo, "commit", "-q", "-m", "drop wrapper")
        document = json.loads(self.verify(repo, git(repo, "rev-parse", "HEAD"))[1])
        self.assertEqual((document["verdict"], document["failureClass"]), ("unavailable", "no-wrapper"))

    def test_prefix_is_put_before_the_wrapper(self):
        repo, sha = self.make_repo()
        guard = self.tmp / "guard.sh"
        guard.write_text('#!/bin/sh\necho "$@" > "%s"\n"$@"\n' % (self.tmp / "guard.log"), encoding="utf-8")
        guard.chmod(guard.stat().st_mode | stat.S_IXUSR)
        code, out, _ = self.verify(repo, sha, "--prefix", str(guard))
        self.assertEqual((code, json.loads(out)["verdict"]), (0, "passed"))
        self.assertIn(str(repo / "gradlew"), (self.tmp / "guard.log").read_text())

    def test_text_output_and_usage_errors(self):
        repo, sha = self.make_repo()
        code, out, _ = run_aat("verify", "--root", str(repo), "--task", ":app:testDebugUnitTest",
                               "--criterion", "C1", "--expect-sha", sha)
        self.assertEqual((code, out.splitlines()[0]), (0, "verdict passed"))
        code, out, err = run_aat("verify", "--root", str(repo), "--task", "x", "--criterion", "C1",
                                 "--expect-sha", sha, "--timeout", "0")
        self.assertEqual((code, out), (2, ""))
        self.assertTrue(err.startswith("aat: "))
        with self.assertRaises(SystemExit) as caught:
            run_aat("verify", "--root", str(repo))
        self.assertEqual(caught.exception.code, 2)


class BoundaryCase(unittest.TestCase):
    def test_the_commands_load_the_expected_modules_by_name(self):
        text = (HERE / "aat.py").read_text(encoding="utf-8")
        for name in ("verifier", "refine"):
            self.assertIn('_sibling("%s")' % name, text)


if __name__ == "__main__":
    unittest.main()
