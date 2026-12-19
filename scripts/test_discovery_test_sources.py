#!/usr/bin/env python3
"""Tests for the test source-set inventory of static project discovery.

Usage:
    python -m unittest scripts.test_discovery_test_sources

Fixture trees are copied with materialize() from test_discovery_workspace;
discovery never runs on the stored trees. Edge cases are written to
temporary directories at run time. No process is started, no build script is
evaluated and nothing is fetched. Standard library only.
"""

import errno
import os
import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import discovery_core as core  # noqa: E402
import discovery_modules  # noqa: E402
import discovery_test_sources  # noqa: E402
import discovery_workspace  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, FILESYSTEM_ERRORS, TempRootCase, failing, discovery_sources as audited_sources, file_open_calls,
    materialize)
from test_schemas import profile_fragment_failures  # noqa: E402


def item(directory, kind, kotlin, java):
    return {"name": directory.rsplit("/", 1)[-1], "kind": kind, "directory": directory,
            "kotlinFiles": kotlin, "javaFiles": java,
            "evidence": [core.evidence(directory, 0, "test-source-directory")]}


def detected(*items):
    return {"status": "detected", "reason": "", "items": list(items)}


def absent(reason, status="not-detected"):
    return {"status": status, "reason": reason, "items": []}


NO_SRC = absent("no-source-directory")
NO_TESTS = absent("no-test-source-set")

EXPECTED = {
    "single-kts": {
        ":": NO_SRC,
        ":app": detected(item("app/src/androidTest", "instrumented", 1, 0),
                         item("app/src/test", "unit", 1, 0)),
    },
    "multi-groovy": {
        ":": NO_SRC, ":core": NO_SRC, ":feature": NO_SRC,
        ":app": detected(item("app/src/test", "unit", 0, 1)),
        ":core:data": NO_TESTS,
        ":feature:home": detected(item("feature/home/src/androidTest", "instrumented", 0, 1)),
    },
    "multi-kts": {
        ":": NO_SRC, ":core": NO_SRC,
        ":app": detected(item("app/src/test", "unit", 1, 0),
                         item("app/src/testDebug", "unit", 1, 0)),
        ":core:network": detected(item("core/network/src/testFixtures", "fixtures", 1, 0)),
        ":core:storage": absent("custom-source-sets", "unknown"),
        ":legacy": NO_TESTS,
    },
    "no-settings": {":": NO_TESTS},
    "missing-files": {
        ":": NO_SRC, ":app": NO_SRC,
        ":ghost": absent("module-directory-missing", "unknown"),
        ":nobuild": NO_TESTS,
    },
    "not-gradle": {},
    "multiple-roots": {},
    "nested-root": {":": NO_SRC, ":app": NO_SRC},
    "unsupported-structure": {
        ":": NO_SRC, ":shared": NO_SRC, ":both": NO_SRC,
        ":app": absent("not-literal", "unknown"),
    },
    "conflicting-settings": {":": NO_SRC},
}

EXPECTED_FINDINGS = {
    "multi-kts": [("custom-source-sets", "warning", "core/storage/build.gradle.kts", 9)],
}


def discover(root):
    """({module path: testSourceSets}, findings added by this feature)."""
    ctx = core.Context(root)
    workspace = discovery_workspace.discover_workspace(ctx)
    _, modules = discovery_modules.discover_settings(ctx, workspace)
    before = len(ctx.findings)
    found = {module["path"]: discovery_test_sources.discover_test_source_sets(ctx, module)
             for module in modules}
    return found, ctx.findings[before:]


def codes(findings):
    return [(f["code"], f["severity"], f["path"], f["line"])
            for f in core.sorted_findings(findings)]


class TestSourcesFixtureCase(unittest.TestCase):
    """Every row of the expected table."""

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for name in FIXTURE_NAMES:
            path = materialize(name)
            try:
                cls.results[name] = discover(path)
            finally:
                shutil.rmtree(path, True)

    def test_expected_test_source_sets(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, modules in EXPECTED.items():
            actual = self.results[name][0]
            self.assertEqual(sorted(actual), sorted(modules), name)
            for path, expected in modules.items():
                with self.subTest(name, module=path):
                    self.assertEqual(actual[path], expected)

    def test_findings(self):
        for name, (_, findings) in self.results.items():
            with self.subTest(name):
                self.assertEqual(codes(findings), EXPECTED_FINDINGS.get(name, []))

    def test_fragments_are_schema_valid(self):
        for name, (found, _) in self.results.items():
            for path, value in found.items():
                with self.subTest(name, module=path):
                    self.assertEqual(profile_fragment_failures("testSourceSets", value), set())

    def test_the_test_sources_discovery_source_is_audited(self):
        self.assertIn("discovery_test_sources.py", [p.name for p in audited_sources()])

    def test_no_build_script_is_executed(self):
        path = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, path, True)
        before = sorted(p.relative_to(path).as_posix() for p in path.rglob("*"))
        with mock.patch.object(core.os, "open", wraps=core.os.open) as opened:
            discover(path)
        flags = [c.args[1] for c in file_open_calls(opened)]
        self.assertTrue(all(f & 3 == core.os.O_RDONLY for f in flags))
        names = [Path(c.args[0]).name for c in file_open_calls(opened)]
        self.assertNotIn("gradlew", names)
        self.assertNotIn("FakeApi.kt", names)
        self.assertEqual(sorted(p.relative_to(path).as_posix() for p in path.rglob("*")),
                         before)


class KindCase(unittest.TestCase):

    def test_directory_names(self):
        cases = {
            "test": "unit", "testDebug": "unit", "testRelease": "unit",
            "testFixtures": "fixtures",
            "androidTest": "instrumented", "androidTestDebug": "instrumented",
            "main": None, "debug": None, "sharedTest": None, "tests": None,
            "testdebug": None, "androidTests": None, "androidtest": None, "Test": None,
            "test-debug": None, "fixtures": None,
        }
        for name, kind in cases.items():
            with self.subTest(name):
                self.assertEqual(discovery_test_sources.kind_of(name), kind)

    def test_test_fixtures_is_not_a_unit_test_set(self):
        self.assertEqual(discovery_test_sources.kind_of("testFixtures"), "fixtures")
        self.assertNotEqual(discovery_test_sources.kind_of("testFixtures"), "unit")

    def test_android_test_debug_is_instrumented(self):
        self.assertEqual(discovery_test_sources.kind_of("androidTestDebug"), "instrumented")


class TestSourcesRuntimeCase(TempRootCase):
    """Edge cases on modules built by hand in a temporary root."""

    def module(self, directory="app", build_file=None):
        if build_file is None:
            build = core.observation("not-detected", reason="not-present")
        else:
            build = core.observation("detected", build_file,
                                     evidence=[core.evidence(build_file, 0, "build-file")])
        return {"path": ":app", "directory": directory, "declaredIn": [], "buildFile": build}

    def inventory(self, module=None):
        ctx = core.Context(self.root)
        found = discovery_test_sources.discover_test_source_sets(ctx, module or self.module())
        self.assertEqual(profile_fragment_failures("testSourceSets", found), set())
        return found, ctx

    def test_unlistable_source_directory_gives_unknown_test_source_sets(self):
        self.write("app/src/test/kotlin/A.kt")
        for error in FILESYSTEM_ERRORS:
            with self.subTest(error=error):
                ctx = core.Context(self.root)
                with mock.patch.object(core.os, "scandir", failing(error)):
                    found = discovery_test_sources.discover_test_source_sets(
                        ctx, self.module())
                self.assertEqual(profile_fragment_failures("testSourceSets", found), set())
                self.assertEqual((found["status"], found["reason"], found["items"]),
                                 ("unknown", "unreadable", []))
                self.assertIn(("unreadable-directory", "warning", "app/src", 0),
                              [(f["code"], f["severity"], f["path"], f["line"])
                               for f in ctx.findings])

    def test_unlistable_test_directory_gives_unknown_test_source_sets(self):
        self.write("app/src/test/kotlin/A.kt")
        real = os.scandir
        calls = []

        def scandir(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise PermissionError(errno.EACCES, "denied")
            return real(*args, **kwargs)

        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "scandir", scandir):
            found = discovery_test_sources.discover_test_source_sets(ctx, self.module())
        self.assertEqual((found["status"], found["reason"]), ("unknown", "unreadable"))

    def test_nested_module_directories_are_not_counted_in_the_outer_module(self):
        self.write("app/src/test/kotlin/A.kt")
        self.write("app/src/test/nested/src/test/kotlin/B.kt")
        self.write("app/src/test/nested/src/test/java/C.java")
        ctx = core.Context(self.root)
        outer = discovery_test_sources.discover_test_source_sets(
            ctx, self.module(), ["app/src/test/nested", "", "."])
        self.assertEqual([(i["kotlinFiles"], i["javaFiles"]) for i in outer["items"]], [(1, 0)])
        inner = discovery_test_sources.discover_test_source_sets(
            ctx, self.module("app/src/test/nested"), ["app"])
        self.assertEqual([(i["kotlinFiles"], i["javaFiles"]) for i in inner["items"]], [(1, 1)])

    def test_variants_and_fixtures_are_classified_and_sorted(self):
        for rel in ("testFixtures/kotlin/F.kt", "androidTestDebug/java/D.java",
                    "androidTest/kotlin/A.kt", "androidTest/kotlin/B.kt", "testRelease/R.kt",
                    "test/java/T.java", "test/kotlin/T.kt", "test/resources/x.json",
                    "main/kotlin/M.kt", "debug/kotlin/D.kt", "sharedTest/kotlin/S.kt"):
            self.write("app/src/" + rel)
        self.write("app/src/testNotes", b"a file, not a directory\n")
        found, ctx = self.inventory()
        self.assertEqual(found, detected(
            item("app/src/androidTest", "instrumented", 2, 0),
            item("app/src/androidTestDebug", "instrumented", 0, 1),
            item("app/src/test", "unit", 1, 1),
            item("app/src/testFixtures", "fixtures", 1, 0),
            item("app/src/testRelease", "unit", 1, 0)))
        self.assertEqual(self.codes(ctx), [])

    def test_counts_skip_hidden_and_build_directories(self):
        self.write("app/src/test/kotlin/A.kt")
        self.write("app/src/test/build/B.kt")
        self.write("app/src/test/.hidden/C.kt")
        found, _ = self.inventory()
        self.assertEqual(found, detected(item("app/src/test", "unit", 1, 0)))

    def test_empty_test_directory_is_listed_with_zero_counts(self):
        (self.root / "app/src/test").mkdir(parents=True)
        found, _ = self.inventory()
        self.assertEqual(found, detected(item("app/src/test", "unit", 0, 0)))

    def test_custom_source_sets_without_standard_directory(self):
        self.write("app/build.gradle.kts", b"android {\n    sourceSets {\n"
                   b"        getByName(\"test\").java.srcDir(\"src/shared\")\n    }\n}\n")
        self.write("app/src/shared/S.kt")
        found, ctx = self.inventory(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found, absent("custom-source-sets", "unknown"))
        self.assertEqual(self.codes(ctx), [
            ("custom-source-sets", "warning", "app/build.gradle.kts", 2)])

    def test_custom_source_sets_with_standard_directory(self):
        self.write("app/build.gradle", b"android {\n}\nandroid.sourceSets.test.java.srcDirs"
                   b" += 'src/extra'\n")
        self.write("app/src/test/java/T.java")
        found, ctx = self.inventory(self.module(build_file="app/build.gradle"))
        self.assertEqual(found, detected(item("app/src/test", "unit", 0, 1)))
        self.assertEqual(self.codes(ctx), [
            ("custom-source-sets", "warning", "app/build.gradle", 3)])

    def test_custom_source_sets_without_src_directory(self):
        self.write("app/build.gradle.kts", b"sourceSets { }\n")
        found, ctx = self.inventory(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found, absent("custom-source-sets", "unknown"))
        self.assertEqual(self.codes(ctx), [
            ("custom-source-sets", "warning", "app/build.gradle.kts", 1)])

    def test_commented_or_quoted_source_sets_are_ignored(self):
        self.write("app/build.gradle.kts", b"// sourceSets {\n/* sourceSets */\n"
                   b"val s = \"sourceSets\"\nval mySourceSets = 1\nsourceSetsX()\n")
        (self.root / "app/src/main").mkdir(parents=True)
        found, ctx = self.inventory(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found, NO_TESTS)
        self.assertEqual(self.codes(ctx), [])

    def test_missing_or_unknown_module_directory(self):
        found, _ = self.inventory()
        self.assertEqual(found, absent("module-directory-missing", "unknown"))
        unknown = self.module()
        unknown["buildFile"] = core.observation("unknown", reason="module-directory-missing")
        found, _ = self.inventory(unknown)
        self.assertEqual(found, absent("module-directory-missing", "unknown"))
        unknown = self.module(directory="")
        unknown["buildFile"] = core.observation("unknown", reason="not-literal")
        found, _ = self.inventory(unknown)
        self.assertEqual(found, absent("not-literal", "unknown"))

    def test_missing_source_directory(self):
        (self.root / "app").mkdir()
        found, _ = self.inventory()
        self.assertEqual(found, NO_SRC)
        self.write("app/src", b"not a directory\n")
        found, _ = self.inventory()
        self.assertEqual(found, NO_SRC)

    def test_source_directory_without_test_sets(self):
        self.write("app/src/main/kotlin/M.kt")
        found, _ = self.inventory()
        self.assertEqual(found, NO_TESTS)
        (self.root / "app/src/main").rename(self.root / "app/src/sharedTest")
        found, _ = self.inventory()
        self.assertEqual(found, NO_TESTS)

    def test_unreadable_build_file_gives_the_read_reason(self):
        self.write("app/build.gradle.kts", b"sourceSets { \xff }\n")
        self.write("app/src/main/kotlin/M.kt")
        found, ctx = self.inventory(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found, absent("not-utf8", "unknown"))
        self.assertEqual(self.codes(ctx), [("not-utf8", "warning", "app/build.gradle.kts", 0)])
        self.write("app/src/test/T.kt")
        found, _ = self.inventory(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found, detected(item("app/src/test", "unit", 1, 0)))

    def test_linked_directories_are_not_followed(self):
        self.write("real/test/T.kt", base=self.outside)
        (self.root / "app").mkdir()
        self.link("app/src", self.outside / "real")
        found, ctx = self.inventory()
        self.assertEqual(found, absent("symbolic-link", "unknown"))
        self.assertEqual(self.codes(ctx), [("symbolic-link-skipped", "info", "app/src", 0)])
        (self.root / "app/src").unlink()
        (self.root / "app/src/main").mkdir(parents=True)
        self.link("app/src/test", self.outside / "real" / "test")
        found, ctx = self.inventory()
        self.assertEqual(found, absent("symbolic-link", "unknown"))
        self.assertEqual(self.codes(ctx), [
            ("symbolic-link-skipped", "info", "app/src/test", 0)])

    def test_walk_limit_gives_unknown(self):
        for number in range(5):
            self.write("app/src/test/kotlin/F%d.kt" % number)
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 3):
            found, ctx = self.inventory()
        self.assertEqual(found, absent("limit-reached", "unknown"))
        self.assertTrue(ctx.limit_reached)


if __name__ == "__main__":
    unittest.main()
