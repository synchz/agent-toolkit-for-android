"""Tests of review mappings, version tables, deprecation scans, bisection, and
clean install, upgrade and rollback of the toolkit's skills and agents."""

import hashlib
import os
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import maintenance as mt  # noqa: E402

MAP_A = {"fields": {"id": "/id", "state": "/status", "file": "/path", "line": "/line",
                    "body": "/text", "author": "/user"},
         "states": {"OPEN": "open", "DONE": "resolved"}}
MAP_B = {"fields": {"id": "/thread/key", "state": "/thread/resolved", "file": "/anchor/file",
                    "line": "/anchor/lines/0", "body": "/comments/0/body",
                    "author": "/comments/0/by/name"},
         "states": {"false": "open", "true": "resolved"}}
PAYLOAD_A = {"id": "t1", "status": "OPEN", "path": "app/A.kt", "line": 12, "text": "rename this",
             "user": "sam"}
PAYLOAD_B = {"thread": {"key": "t1", "resolved": "false"}, "anchor": {"file": "app/A.kt", "lines": [12]},
             "comments": [{"body": "rename this", "by": {"name": "sam"}}]}


class MappingCase(unittest.TestCase):
    def test_two_providers_give_the_same_thread(self):
        a = mt.normalize_thread(MAP_A, PAYLOAD_A)
        b = mt.normalize_thread(MAP_B, PAYLOAD_B)
        self.assertEqual(a, b)
        self.assertEqual(a["state"], "open")

    def test_resolved_state(self):
        self.assertEqual(mt.normalize_thread(MAP_A, dict(PAYLOAD_A, status="DONE"))["state"], "resolved")

    def test_unknown_state_is_an_error_not_a_guess(self):
        with self.assertRaises(ValueError):
            mt.normalize_thread(MAP_A, dict(PAYLOAD_A, status="WAITING"))

    def test_missing_field_and_bad_line(self):
        gone = dict(PAYLOAD_A)
        del gone["user"]
        for payload in (gone, dict(PAYLOAD_A, line=0), dict(PAYLOAD_A, line=True), dict(PAYLOAD_A, line="3")):
            with self.subTest(payload), self.assertRaises(ValueError):
                mt.normalize_thread(MAP_A, payload)

    def test_mapping_problems(self):
        self.assertEqual(mt.check_mapping(MAP_A), [])
        self.assertTrue(mt.check_mapping({"fields": {}, "states": {}}))
        bad = dict(MAP_A, fields=dict(MAP_A["fields"], line="line"), states={"X": "maybe"})
        found = " | ".join(mt.check_mapping(bad))
        self.assertIn("line needs a JSON Pointer", found)
        self.assertIn("states must map", found)
        with self.assertRaises(ValueError):
            mt.normalize_thread({"fields": {}, "states": {}}, PAYLOAD_A)


TABLE = [{"agp": "8.0", "minGradle": "8.0", "minJdk": "17"},
         {"agp": "8.5", "minGradle": "8.7", "minJdk": "17", "kotlinMin": "1.9.0", "kotlinMax": "2.0.99"}]


class VersionCase(unittest.TestCase):
    def versions(self, **changes):
        base = {"agp": "8.5.1", "gradle": "8.7", "jdk": "17.0.2", "kotlin": "1.9.24"}
        base.update(changes)
        return base

    def test_compatible(self):
        self.assertEqual(mt.check_versions(self.versions(), TABLE), [])

    def test_old_gradle_jdk_and_kotlin(self):
        found = " | ".join(mt.check_versions(self.versions(gradle="8.5", jdk="11", kotlin="1.8.0"), TABLE))
        self.assertIn("Gradle 8.5", found)
        self.assertIn("JDK 11", found)
        self.assertIn("Kotlin 1.8.0", found)

    def test_too_new_kotlin_is_flagged_as_untested(self):
        self.assertTrue(any("newer than the tested" in p
                            for p in mt.check_versions(self.versions(kotlin="2.1.0"), TABLE)))

    def test_most_specific_row_wins(self):
        self.assertEqual(mt.check_versions(self.versions(agp="8.0.2", gradle="8.0", kotlin="1.5"), TABLE), [])

    def test_unknown_agp_is_a_problem(self):
        self.assertEqual(mt.check_versions(self.versions(agp="9.9"), TABLE),
                         ["the AGP version is not in the compatibility table"])
        self.assertTrue(mt.check_versions({}, TABLE))

    def test_numeric_comparison_not_text(self):
        self.assertEqual(mt.check_versions(self.versions(gradle="8.10"), TABLE), [])


class DeprecationCase(unittest.TestCase):
    FILES = {"app/build.gradle": "dependencies {\n  compile 'a:b:1'\n  implementation 'c:d:2'\n"
                                  "  // compile 'old:old:1'\n}\n",
             "build.gradle": "repositories { jcenter() }\napply plugin: 'kotlin-android-extensions'\n"}

    def test_findings_are_located_and_sorted(self):
        found = mt.scan_deprecations(self.FILES)
        self.assertEqual([(f["path"], f["line"], f["rule"]) for f in found],
                         [("app/build.gradle", 2, "legacy-configuration"), ("build.gradle", 1, "jcenter"),
                          ("build.gradle", 2, "extensions-plugin")])
        self.assertTrue(all(f["replacement"] for f in found))

    def test_clean_file_and_custom_rules(self):
        self.assertEqual(mt.scan_deprecations({"a": "implementation 'x:y:1'\n"}), [])
        rule = {"id": "r", "pattern": "oldApi", "message": "m", "replacement": "newApi"}
        self.assertEqual(len(mt.scan_deprecations({"a": "use oldApi()\n"}, [rule])), 1)


class BisectCase(unittest.TestCase):
    COMMITS = ["c%d" % i for i in range(10)]

    def run_bisect(self, first_bad, commits=None):
        commits = commits or self.COMMITS
        bad = set(commits[first_bad:]) if first_bad is not None else set()
        return mt.bisect(commits, lambda c: c not in bad)

    def test_finds_the_first_bad_commit_with_few_checks(self):
        for first_bad in range(1, 10):
            with self.subTest(first_bad):
                got = self.run_bisect(first_bad)
                self.assertEqual((got["status"], got["culprit"]), ("found", "c%d" % first_bad))
                self.assertLessEqual(got["checks"], 6)

    def test_not_a_regression_and_no_baseline(self):
        self.assertEqual(self.run_bisect(None)["status"], "not-a-regression")
        self.assertEqual(self.run_bisect(0)["status"], "no-good-baseline")
        self.assertEqual(mt.bisect([], lambda c: True)["status"], "empty")

    def test_two_commits(self):
        got = mt.bisect(["a", "b"], lambda c: c == "a")
        self.assertEqual((got["status"], got["culprit"], got["checks"]), ("found", "b", 2))


class RepairRoutingCase(unittest.TestCase):
    OWNERS = {"app/ui/": "UI", "app/data/": "DATA", "app/data/sync/": "SYNC"}

    def test_owners_of_the_changed_files(self):
        self.assertEqual(mt.route_repair(["app/data/sync/Q.kt", "app/ui/H.kt"], self.OWNERS), ["SYNC", "UI"])
        self.assertEqual(mt.route_repair(["app/data/Dao.kt"], self.OWNERS), ["DATA"])

    def test_unowned_and_empty_go_to_the_lead(self):
        self.assertEqual(mt.route_repair(["build.gradle"], self.OWNERS), ["lead"])
        self.assertEqual(mt.route_repair([], self.OWNERS), ["lead"])
        self.assertEqual(mt.route_repair(["x"], self.OWNERS, default="triage"), ["triage"])


def write(root, rel, text):
    path = Path(root) / rel
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")
    return path


def snapshot(root, skip=".aat/backups/"):
    found = {}
    for path in sorted(Path(root).rglob("*")):
        rel = path.relative_to(root).as_posix()
        if path.is_file() and not rel.startswith(skip):
            found[rel] = hashlib.sha256(path.read_bytes()).hexdigest()
    return found


class InstallCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        tmp = Path(self._tmp.name)
        self.v1 = tmp / "toolkit v1"
        write(self.v1, ".claude/skills/alpha/SKILL.md", "alpha v1\n")
        write(self.v1, ".claude/skills/alpha/references/notes.md", "notes v1\n")
        write(self.v1, ".claude/skills/beta/SKILL.md", "beta v1\n")
        write(self.v1, ".claude/agents/reader.md", "reader v1\n")
        write(self.v1, "scripts/not-installed.py", "x\n")
        self.v2 = tmp / "toolkit v2"
        write(self.v2, ".claude/skills/alpha/SKILL.md", "alpha v2\n")
        write(self.v2, ".claude/skills/gamma/SKILL.md", "gamma v2\n")
        write(self.v2, ".claude/agents/reader.md", "reader v2\n")
        self.app = tmp / "My App (ünïcode)"
        write(self.app, ".claude/settings.json", '{"own": true}\n')
        write(self.app, ".claude/skills/own-skill/SKILL.md", "mine\n")
        write(self.app, "CLAUDE.md", "# Own\n")
        self.user = {k: v for k, v in snapshot(self.app).items()}

    def assert_user_files_kept(self):
        now = snapshot(self.app)
        for rel, digest in self.user.items():
            self.assertEqual(now.get(rel), digest, rel)

    def test_clean_install_records_and_verifies(self):
        result = mt.install(self.v1, self.app, "1.0.0")
        self.assertEqual((result["status"], result["files"]), ("installed", 4))
        self.assertEqual(mt.verify_installation(self.app), [])
        self.assertFalse((self.app / "scripts").exists())
        self.assert_user_files_kept()
        with self.assertRaises(mt.InstallError):
            mt.install(self.v1, self.app, "1.0.0")

    def test_install_refuses_to_overwrite_a_project_file(self):
        write(self.app, ".claude/agents/reader.md", "the user's own agent\n")
        before = snapshot(self.app)
        with self.assertRaises(mt.InstallError):
            mt.install(self.v1, self.app, "1.0.0")
        self.assertEqual(snapshot(self.app), before)

    def test_failed_install_is_undone(self):
        with self.assertRaises(mt.InstallError):
            mt.install(self.v1, self.app, "1.0.0", fail_after=2)
        self.assertEqual(snapshot(self.app), self.user)

    def test_verify_reports_missing_and_changed_files(self):
        mt.install(self.v1, self.app, "1.0.0")
        (self.app / ".claude/skills/beta/SKILL.md").unlink()
        write(self.app, ".claude/agents/reader.md", "edited\n")
        self.assertEqual(mt.verify_installation(self.app),
                         [".claude/agents/reader.md differs from the installed version",
                          ".claude/skills/beta/SKILL.md is missing"])
        self.assertEqual(mt.verify_installation(self.app / "nowhere"),
                         ["no installation is recorded"])

    def test_upgrade_replaces_toolkit_files_and_keeps_user_files(self):
        mt.install(self.v1, self.app, "1.0.0")
        result = mt.upgrade(self.v2, self.app, "2.0.0")
        self.assertEqual((result["status"], result["from"], result["version"]),
                         ("upgraded", "1.0.0", "2.0.0"))
        self.assertEqual(mt.verify_installation(self.app), [])
        self.assertFalse((self.app / ".claude/skills/beta").exists())
        self.assertFalse((self.app / ".claude/skills/alpha/references").exists())
        self.assertEqual((self.app / ".claude/skills/gamma/SKILL.md").read_text(), "gamma v2\n")
        self.assert_user_files_kept()

    def test_failed_upgrade_restores_the_exact_previous_state(self):
        mt.install(self.v1, self.app, "1.0.0")
        before = snapshot(self.app, skip="\0")
        result = mt.upgrade(self.v2, self.app, "2.0.0", fail_after=1)
        self.assertEqual((result["status"], result["problems"]), ("rolled-back", []))
        self.assertEqual(snapshot(self.app, skip="\0"), before)

    def test_explicit_rollback_restores_the_previous_version(self):
        mt.install(self.v1, self.app, "1.0.0")
        before = snapshot(self.app)
        mt.upgrade(self.v2, self.app, "2.0.0")
        result = mt.rollback(self.app)
        self.assertEqual((result["status"], result["version"]), ("rolled-back", "1.0.0"))
        self.assertEqual(snapshot(self.app), before)
        self.assertEqual(list((self.app / ".aat/backups").iterdir()), [])
        with self.assertRaises(mt.InstallError):
            mt.rollback(self.app)

    def test_upgrade_stops_on_a_user_edit_or_an_unowned_file(self):
        mt.install(self.v1, self.app, "1.0.0")
        write(self.app, ".claude/skills/alpha/SKILL.md", "user change\n")
        before = snapshot(self.app)
        result = mt.upgrade(self.v2, self.app, "2.0.0")
        self.assertEqual(result["status"], "conflict")
        self.assertEqual(snapshot(self.app), before)
        write(self.app, ".claude/skills/alpha/SKILL.md", "alpha v1\n")
        write(self.app, ".claude/skills/gamma/SKILL.md", "the user's own gamma\n")
        result = mt.upgrade(self.v2, self.app, "2.0.0")
        self.assertEqual(result["status"], "conflict")
        self.assertIn("not a toolkit file", result["problems"][0])

    def test_upgrade_and_rollback_need_an_installation(self):
        with self.assertRaises(mt.InstallError):
            mt.upgrade(self.v2, self.app, "2.0.0")
        with self.assertRaises(mt.InstallError):
            mt.install(self.app / "empty-source", self.app, "1.0.0")

    @unittest.skipIf(os.name != "posix", "symbolic links need privileges on Windows")
    def test_linked_directories_are_refused(self):
        outside = Path(self._tmp.name) / "outside"
        outside.mkdir()
        os.symlink(str(outside), str(self.app / ".aat"))
        with self.assertRaises(mt.InstallError):
            mt.install(self.v1, self.app, "1.0.0")
        self.assertEqual(list(outside.iterdir()), [])

    def test_relative_paths_in_posix_and_windows_forms(self):
        self.assertEqual(mt.safe_relpath(".claude\\skills\\a\\SKILL.md"),
                         ".claude/skills/a/SKILL.md")
        self.assertEqual(mt.safe_relpath("./a//b/./c"), "a/b/c")
        for bad in ("", "/etc/x", "C:\\x", "c:/x", "~/x", "a/../../b", "..", "a\\..\\..\\b",
                    "a\0b"):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    mt.safe_relpath(bad)


if __name__ == "__main__":
    unittest.main()
