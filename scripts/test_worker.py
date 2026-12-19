"""Tests of the isolated worker, with a real temporary git repository and fake
proposer and verifier functions. No model and no Gradle are involved."""

import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import gitenv  # noqa: E402
import worker  # noqa: E402

ENV = dict(os.environ, **worker.DEFAULT_IDENTITY)
TASK = {"id": "TASK-1", "allowedPaths": ["app/src/main/", "app/src/test/"],
        "protectedPaths": ["app/src/test/acceptance/"]}


def git(cwd, *args, data=None):
    done = subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, input=data,
                          capture_output=True, text=True, check=True)
    return done.stdout


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        self.write(self.repo, {"app/src/main/Feature.kt": "val x = 1\n",
                               "app/src/test/acceptance/A.kt": "keep\n",
                               "build.gradle": "plugins {}\n"})
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.base = git(self.repo, "rev-parse", "HEAD").strip()
        self.calls = []

    @staticmethod
    def write(root, files):
        for name, text in files.items():
            path = Path(root) / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def patch(self, files, delete=(), symlink=None):
        """A unified diff of the given file contents against the base commit."""
        scratch = self.tmp / ("scratch%d" % len(list(self.tmp.iterdir())))
        git(self.tmp, "clone", "-q", str(self.repo), str(scratch))
        self.write(scratch, files)
        for name in delete:
            (scratch / name).unlink()
        if symlink:
            os.symlink(symlink[1], scratch / symlink[0])
        git(scratch, "add", "-A")
        text = git(scratch, "diff", "--cached", "--binary", self.base)
        shutil.rmtree(scratch)
        return text

    def good(self):
        return self.patch({"app/src/main/Feature.kt": "val x = 2\n"})

    def proposer(self, *patches):
        queue = list(patches)

        def propose(task, feedback):
            self.calls.append(feedback)
            item = queue.pop(0) if len(queue) > 1 else queue[0]
            if isinstance(item, Exception):
                raise item
            return item
        return propose

    @staticmethod
    def verifier(passing_text="val x = 2", revision=None):
        def verify(worktree, head):
            text = (Path(worktree) / "app/src/main/Feature.kt").read_text(encoding="utf-8")
            ok = passing_text in text
            evidence = {"revision": revision or head, "exitCode": 0 if ok else 1,
                        "executedTests": 3 if ok else 0,
                        "artifactSha256": "a" * 64 if ok else "b" * 64}
            return {"verdict": "passed" if ok else "failed",
                    "failureClass": "" if ok else "test-failure", "evidence": evidence}
        return verify

    def run_task(self, proposer, verify=None, **kwargs):
        return worker.run_task(self.repo, self.base, TASK, proposer,
                               verify or self.verifier(), workroot=self.tmp, **kwargs)

    def assert_clean(self):
        self.assertEqual(git(self.repo, "rev-parse", "HEAD").strip(), self.base)
        self.assertEqual(git(self.repo, "status", "--porcelain"), "")
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)
        self.assertEqual((self.repo / "app/src/main/Feature.kt").read_text(), "val x = 1\n")
        self.assertEqual([p.name for p in self.tmp.glob("aat-worker-*")], [])


class SuccessCase(Base):
    def test_one_attempt_gives_a_patch_and_evidence(self):
        outcome = self.run_task(self.proposer(self.good()))
        self.assertEqual(outcome["status"], "verified")
        self.assertEqual([a["status"] for a in outcome["attempts"]], ["passed"])
        self.assertIn("+val x = 2", outcome["patch"])
        self.assertEqual(outcome["evidence"]["revision"], outcome["head"])
        self.assertEqual(self.calls, [None])
        self.assert_clean()

    def test_patch_reapplies_to_the_base(self):
        patch = self.run_task(self.proposer(self.good()))["patch"]
        git(self.repo, "apply", "--check", "-", data=patch)

    def test_new_file_inside_the_allowed_paths(self):
        patch = self.patch({"app/src/main/Feature.kt": "val x = 2\n",
                            "app/src/test/FeatureTest.kt": "test\n"})
        self.assertEqual(self.run_task(self.proposer(patch))["status"], "verified")


class RejectionCase(Base):
    def assert_rejected(self, patch, reason):
        outcome = self.run_task(self.proposer(patch), max_repairs=0)
        self.assertEqual(outcome["status"], "failed")
        self.assertEqual(outcome["attempts"][0]["status"], "rejected")
        self.assertIn(reason, outcome["reason"])
        self.assert_clean()

    def test_outside_allowed_paths(self):
        self.assert_rejected(self.patch({"build.gradle": "plugins { x }\n"}),
                             "outside the allowed paths")

    def test_protected_acceptance_tests_cannot_be_weakened(self):
        self.assert_rejected(self.patch({"app/src/test/acceptance/A.kt": "weak\n"}),
                             "protected path")
        self.assert_rejected(self.patch({}, delete=["app/src/test/acceptance/A.kt"]),
                             "protected path")

    def test_one_bad_file_rejects_the_whole_patch(self):
        patch = self.patch({"app/src/main/Feature.kt": "val x = 2\n", "build.gradle": "x\n"})
        self.assert_rejected(patch, "build.gradle")

    def test_symbolic_link(self):
        self.assert_rejected(self.patch({}, symlink=("app/src/main/link", "/etc/passwd")),
                             "link or submodule")

    def test_patch_that_does_not_apply(self):
        bad = self.good().replace("-val x = 1", "-val x = 9")
        self.assert_rejected(bad, "does not apply")

    def test_empty_missing_and_oversized_patches(self):
        self.assert_rejected("", "no patch proposed")
        self.assert_rejected(None, "no patch proposed")
        self.assert_rejected("x" * (worker.MAX_PATCH_BYTES + 1), "too large")

    def test_proposer_error_is_reported_without_its_text(self):
        outcome = self.run_task(self.proposer(RuntimeError("secret token")), max_repairs=0)
        self.assertEqual(outcome["reason"], "worker error (RuntimeError)")
        self.assertNotIn("secret", str(outcome))


class DefaultProtectedPathsCase(Base):
    """Build and CI files stay protected even when a task allows them."""

    WIDE = {"id": "TASK-W", "allowedPaths": [
        "app/", "gradle/", "build-logic/", "buildSrc/", ".github/", "gradlew", "gradlew.bat",
        "build.gradle", "settings.gradle.kts", "gradle.properties"]}
    FILES = ("gradlew", "gradlew.bat", "build.gradle", "settings.gradle.kts",
             "app/build.gradle.kts", "gradle/wrapper/gradle-wrapper.properties",
             "gradle/libs.versions.toml", "build-logic/libs.versions.toml",
             ".github/workflows/ci.yml", "gradle.properties", "app/gradle.properties",
             "app/feature/gradle.properties", "buildSrc/src/main/kotlin/Deps.kt",
             "build-logic/convention/src/main/kotlin/AndroidPlugin.kt",
             "build-logic/settings.gradle.kts")

    def outcome(self, task, files):
        return worker.run_task(self.repo, self.base, task, self.proposer(self.patch(files)),
                               self.verifier(), workroot=self.tmp, max_repairs=0)

    def test_defaults_apply_without_protected_paths(self):
        for name in self.FILES:
            with self.subTest(name):
                outcome = self.outcome(self.WIDE, {name: "changed\n"})
                self.assertEqual(outcome["status"], "failed")
                self.assertIn("protected path: %s" % name, outcome["reason"])
                self.assert_clean()

    def test_matching(self):
        defaults = worker.DEFAULT_PROTECTED_PATHS
        for name in self.FILES:
            self.assertTrue(worker.is_protected(name, defaults), name)
        for name in ("app/src/main/Gradle.kt", "gradlew2", "docs/gradle.md.txt",
                     "app/gradle-notes/x", "github/x", "app/.github/x", "libs.versions.toml.bak",
                     "gradle.properties.bak", "app/my-gradle.properties", "buildSrcX/a.kt",
                     "build-logic2/a.kt", "app/buildSrc.kt", "docs/build-logic.md"):
            self.assertFalse(worker.is_protected(name, defaults), name)

    def test_task_paths_add_to_the_defaults(self):
        task = dict(self.WIDE, protectedPaths=["app/src/test/acceptance/"])
        self.assertEqual(worker.protected_paths(task)[:len(worker.DEFAULT_PROTECTED_PATHS)],
                         list(worker.DEFAULT_PROTECTED_PATHS))
        self.assertIn("app/src/test/acceptance/", worker.protected_paths(task))
        for name in ("build.gradle", "app/src/test/acceptance/A.kt"):
            with self.subTest(name):
                outcome = self.outcome(task, {name: "changed\n"})
                self.assertIn("protected path: %s" % name, outcome["reason"])

    def test_new_defaults_are_listed(self):
        for pattern in ("**/gradle.properties", "buildSrc/", "build-logic/"):
            self.assertIn(pattern, worker.DEFAULT_PROTECTED_PATHS)

    def test_task_paths_cannot_remove_gradle_properties_or_build_logic(self):
        names = ("gradle.properties", "app/gradle.properties", "buildSrc/build.kts",
                 "build-logic/convention/Plugin.kt")
        for value in ([], None, ["app/src/test/"], list(names)):
            task = dict(self.WIDE, protectedPaths=value)
            self.assertEqual(worker.protected_paths(task)[:len(worker.DEFAULT_PROTECTED_PATHS)],
                             list(worker.DEFAULT_PROTECTED_PATHS))
            for name in names:
                with self.subTest((value, name)):
                    outcome = self.outcome(task, {name: "changed\n"})
                    self.assertEqual(outcome["status"], "failed")
                    self.assertIn("protected path: %s" % name, outcome["reason"])
                    self.assert_clean()

    def test_an_empty_or_null_list_cannot_remove_a_default(self):
        for value in ([], None):
            with self.subTest(value):
                outcome = self.outcome(dict(self.WIDE, protectedPaths=value),
                                       {"gradlew": "changed\n"})
                self.assertIn("protected path: gradlew", outcome["reason"])

    def test_ordinary_files_are_still_allowed(self):
        outcome = self.outcome(self.WIDE, {"app/src/main/Feature.kt": "val x = 2\n"})
        self.assertEqual(outcome["status"], "verified")


class RecoveryCase(Base):
    def test_repair_after_a_scope_violation(self):
        bad = self.patch({"build.gradle": "x\n"})
        outcome = self.run_task(self.proposer(bad, self.good()))
        self.assertEqual(outcome["status"], "verified")
        self.assertEqual([a["status"] for a in outcome["attempts"]], ["rejected", "passed"])
        self.assertIn("outside the allowed paths", self.calls[1]["reason"])
        self.assert_clean()

    def test_repair_after_a_failed_check_gets_the_failure_class(self):
        wrong = self.patch({"app/src/main/Feature.kt": "val x = 3\n"})
        outcome = self.run_task(self.proposer(wrong, self.good()))
        self.assertEqual(outcome["status"], "verified")
        self.assertEqual(self.calls[1]["failureClass"], "test-failure")
        self.assertEqual(outcome["attempts"][0]["status"], "failed")

    def test_repair_limit(self):
        wrongs = [self.patch({"app/src/main/Feature.kt": "val x = %d\n" % n}) for n in (3, 4, 5)]
        calls = []

        def verify(worktree, head):
            calls.append(head)
            return {"verdict": "failed", "failureClass": "test-failure", "evidence": {
                "revision": head, "exitCode": 1, "executedTests": 1,
                "artifactSha256": str(len(calls)) * 64}}
        outcome = self.run_task(self.proposer(*wrongs), verify, max_repairs=2)
        self.assertEqual((outcome["status"], len(outcome["attempts"])), ("failed", 3))
        self.assert_clean()

    def test_same_failure_twice_stops_early(self):
        wrongs = [self.patch({"app/src/main/Feature.kt": "val x = %d\n" % n}) for n in (3, 4, 5)]
        outcome = self.run_task(self.proposer(*wrongs), max_repairs=5)
        self.assertEqual(len(outcome["attempts"]), 2)
        self.assertIn("no progress", outcome["reason"])
        self.assert_clean()

    def test_evidence_for_another_revision_is_refused(self):
        outcome = self.run_task(self.proposer(self.good()),
                                self.verifier(revision="f" * 40), max_repairs=0)
        self.assertEqual(outcome["status"], "failed")
        self.assertIn("another revision", outcome["reason"])
        self.assertEqual(outcome["patch"], "")

    def test_outcome_is_reproducible(self):
        first = self.run_task(self.proposer(self.good()))
        second = self.run_task(self.proposer(self.good()))
        self.assertEqual(first["patch"], second["patch"])
        self.assertEqual(first["evidence"]["artifactSha256"], second["evidence"]["artifactSha256"])


@unittest.skipUnless(os.name == "posix", "the hooks are shell scripts")
class GitIsolationCase(Base):
    """Hooks of the target repository and the caller's git configuration are ignored."""

    def marker_hook(self, directory, name):
        directory.mkdir(parents=True, exist_ok=True)
        hook = directory / name
        hook.write_text("#!/bin/sh\necho %s >> '%s'\n" % (name, self.marker), encoding="utf-8")
        hook.chmod(0o755)

    def setUp(self):
        super().setUp()
        self.marker = self.tmp / "hook-ran"
        hooks = self.repo / ".git" / "hooks"
        for name in ("post-checkout", "pre-commit", "commit-msg", "post-commit",
                     "reference-transaction", "pre-auto-gc"):
            self.marker_hook(hooks, name)

    def test_the_fixture_hooks_do_run_without_isolation(self):
        (self.repo / "app/src/main/Other.kt").write_text("x\n", encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "control")
        self.assertTrue(self.marker.exists())

    def test_hooks_of_the_target_repository_do_not_run(self):
        outcome = self.run_task(self.proposer(self.good()))
        self.assertEqual(outcome["status"], "verified", outcome["reason"])
        self.assertFalse(self.marker.exists(), "a repository hook ran")

    def test_a_hostile_global_config_and_git_variables_are_ignored(self):
        patch = self.good()
        home = self.tmp / "home"
        hostile_hooks = self.tmp / "hostile-hooks"
        for name in ("post-checkout", "pre-commit", "post-commit"):
            self.marker_hook(hostile_hooks, name)
        config = ("[core]\n\thooksPath = %s\n[commit]\n\tgpgsign = true\n"
                  "[gpg]\n\tprogram = false\n[user]\n\tname = hostile\n\temail = h@x.invalid\n"
                  % hostile_hooks)
        home.mkdir()
        (home / ".gitconfig").write_text(config, encoding="utf-8")
        (self.tmp / "hostile.gitconfig").write_text(config, encoding="utf-8")
        hostile = {"HOME": str(home), "XDG_CONFIG_HOME": str(home),
                   "GIT_CONFIG_GLOBAL": str(self.tmp / "hostile.gitconfig"),
                   "GIT_CONFIG_SYSTEM": str(self.tmp / "hostile.gitconfig"),
                   "GIT_DIR": str(self.tmp / "nowhere"), "GIT_WORK_TREE": str(self.tmp),
                   "GIT_INDEX_FILE": str(self.tmp / "index"),
                   "GIT_AUTHOR_NAME": "hostile", "GIT_COMMITTER_NAME": "hostile",
                   "GIT_CONFIG_COUNT": "1", "GIT_CONFIG_KEY_0": "core.hooksPath",
                   "GIT_CONFIG_VALUE_0": str(hostile_hooks)}
        with mock.patch.dict(os.environ, hostile):
            outcome = self.run_task(self.proposer(patch))
        self.assertEqual(outcome["status"], "verified", outcome["reason"])
        self.assertFalse(self.marker.exists(), "a hook ran")
        names = git(self.repo, "log", "-1", "--format=%an %ae %cn %ce", outcome["head"]).strip()
        self.assertEqual(names, "worker worker@localhost.invalid worker worker@localhost.invalid")
        self.assert_clean()

    def test_the_environment_drops_git_variables(self):
        env = gitenv.environment(base={"GIT_DIR": "x", "git_index_file": "y", "PATH": "p"})
        self.assertEqual(env["PATH"], "p")
        self.assertNotIn("GIT_DIR", env)
        self.assertNotIn("git_index_file", env)
        self.assertEqual((env["GIT_CONFIG_NOSYSTEM"], env["GIT_CONFIG_GLOBAL"]),
                         ("1", os.devnull))
        self.assertNotIn("GIT_AUTHOR_NAME", env)
        self.assertIn("core.hooksPath=" + os.devnull, gitenv.argv(".", "status"))


class EnvironmentCase(Base):
    def test_unknown_base_revision(self):
        outcome = worker.run_task(self.repo, "0" * 40, TASK, self.proposer(self.good()),
                                  self.verifier(), workroot=self.tmp)
        self.assertEqual(outcome["status"], "failed")
        self.assertTrue(outcome["reason"].startswith("environment error"))
        self.assertEqual(len(git(self.repo, "worktree", "list").splitlines()), 1)

    def test_not_a_repository(self):
        outcome = worker.run_task(self.tmp, self.base, TASK, self.proposer(self.good()),
                                  self.verifier(), workroot=self.tmp)
        self.assertEqual(outcome["status"], "failed")

    def test_the_callers_checkout_is_not_touched_even_with_local_changes(self):
        (self.repo / "app/src/main/Feature.kt").write_text("local edit\n", encoding="utf-8")
        self.run_task(self.proposer(self.good()))
        self.assertEqual((self.repo / "app/src/main/Feature.kt").read_text(), "local edit\n")


if __name__ == "__main__":
    unittest.main()
