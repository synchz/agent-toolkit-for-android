#!/usr/bin/env python3
"""Tests for the language and UI indicators of static project discovery.

Usage:
    python -m unittest scripts.test_discovery_sources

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

import discovery_build  # noqa: E402
import discovery_core as core  # noqa: E402
import discovery_modules  # noqa: E402
import discovery_sources  # noqa: E402
import discovery_workspace  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, FILESYSTEM_ERRORS, TempRootCase, failing, discovery_sources as audited_sources, file_open_calls,
    materialize)
from test_schemas import profile_fragment_failures  # noqa: E402

COMPOSE = "org.jetbrains.kotlin.plugin.compose"


def ev(path, line, rule):
    return core.evidence(path, line, rule)


def count(value, rule):
    """A count observation: a list of paths gives detected, a string the
    not-detected reason."""
    if isinstance(value, str):
        return core.count_observation("not-detected", reason=value)
    return core.count_observation("detected", len(value),
                                  evidence=[ev(p, 0, rule) for p in value])


def compose(*proof, reason="no-compose-indicator", status="not-detected"):
    if proof:
        return core.observation("detected", evidence=list(proof))
    return core.observation(status, reason=reason)


def row(kotlin=(), java=(), layouts=(), compose_value=None, base=""):
    """A sources object; empty lists become the not-detected reasons."""
    def paths(items):
        return [base + p for p in items]
    return {
        "kotlin": count(paths(kotlin) or "no-kotlin-source", "kotlin-source"),
        "java": count(paths(java) or "no-java-source", "java-source"),
        "compose": compose_value or compose(),
        "xmlLayouts": count(paths(layouts) or "no-layout-resource", "layout-resource"),
    }


def no_src(compose_value=None):
    value = count("no-source-directory", "kotlin-source")
    return {"kotlin": value, "java": value, "compose": compose_value or compose(),
            "xmlLayouts": value}


def all_unknown(reason):
    value = core.count_observation("unknown", reason=reason)
    return {"kotlin": value, "java": value,
            "compose": core.observation("unknown", reason=reason), "xmlLayouts": value}


SINGLE_MAIN = "app/src/main/kotlin/com/example/sample/MainActivity.kt"
GROOVY_APP = "app/src/"
GROOVY_HOME = "feature/home/src/"
KTS_APP = "app/src/"

EXPECTED = {
    "single-kts": {
        ":": no_src(),
        ":app": row(kotlin=[
            "app/src/androidTest/kotlin/com/example/sample/GreetingScreenTest.kt",
            SINGLE_MAIN,
            "app/src/test/kotlin/com/example/sample/GreetingTest.kt"],
            compose_value=compose(ev("app/build.gradle.kts", 4, "compose-compiler-plugin"),
                                  ev("app/build.gradle.kts", 14, "compose-build-feature"),
                                  ev(SINGLE_MAIN, 3, "compose-import"))),
    },
    "multi-groovy": {
        ":": no_src(), ":core": no_src(), ":feature": no_src(),
        ":app": row(java=["main/java/com/example/groovy/MainActivity.java",
                          "test/java/com/example/groovy/MainActivityTest.java"],
                    layouts=["main/res/layout/activity_main.xml"], base=GROOVY_APP),
        ":core:data": row(kotlin=[
            "core/data/src/main/kotlin/com/example/groovy/data/NoteDao.kt"]),
        ":feature:home": row(java=[
            "androidTest/java/com/example/groovy/home/HomeFragmentTest.java",
            "main/java/com/example/groovy/home/HomeFragment.java"],
            layouts=["main/res/layout/fragment_home.xml"], base=GROOVY_HOME),
    },
    "multi-kts": {
        ":": no_src(), ":core": no_src(),
        ":app": row(kotlin=["main/kotlin/com/example/kts/App.kt",
                            "test/kotlin/com/example/kts/AppTest.kt",
                            "testDebug/kotlin/com/example/kts/DebugOnlyTest.kt"], base=KTS_APP),
        ":core:network": row(kotlin=[
            "main/kotlin/com/example/kts/network/Api.kt",
            "testFixtures/kotlin/com/example/kts/network/FakeApi.kt"],
            base="core/network/src/"),
        ":core:storage": row(kotlin=[
            "core/storage/src/sharedTest/kotlin/com/example/kts/storage/SharedTest.kt"]),
        ":legacy": row(java=["modules/legacy/src/main/java/com/example/legacy/Legacy.java"]),
    },
    "no-settings": {":": row(kotlin=["src/main/kotlin/Main.kt"])},
    "missing-files": {
        ":": no_src(), ":app": no_src(),
        ":ghost": all_unknown("module-directory-missing"),
        ":nobuild": row(kotlin=["nobuild/src/main/kotlin/Orphan.kt"]),
    },
    "not-gradle": {},
    "multiple-roots": {},
    "nested-root": {":": no_src(), ":app": no_src()},
    "unsupported-structure": {
        ":": no_src(), ":shared": no_src(),
        ":app": all_unknown("not-literal"),
        ":both": no_src(compose(reason="ambiguous", status="unknown")),
    },
    "conflicting-settings": {":": no_src()},
}


def discover(root):
    """({module path: sources}, findings added by this feature, ctx)."""
    ctx = core.Context(root)
    workspace = discovery_workspace.discover_workspace(ctx)
    _, modules = discovery_modules.discover_settings(ctx, workspace)
    _, index = discovery_build.discover_version_catalog(ctx, workspace)
    scripts = {m["path"]: discovery_build.discover_build_script(ctx, m, index)
               for m in modules}
    before = len(ctx.findings)
    found = {}
    for module in modules:
        others = [m["directory"] for m in modules if m is not module]
        found[module["path"]] = discovery_sources.discover_sources(
            ctx, module, others, scripts[module["path"]]["plugins"])
    return found, ctx.findings[before:], ctx


def codes(findings):
    return [(f["code"], f["severity"], f["path"], f["line"])
            for f in core.sorted_findings(findings)]


class SourcesFixtureCase(unittest.TestCase):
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

    def test_expected_sources(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, modules in EXPECTED.items():
            actual = self.results[name][0]
            self.assertEqual(sorted(actual), sorted(modules), name)
            for path, expected in modules.items():
                with self.subTest(name, module=path):
                    self.assertEqual(actual[path], expected)

    def test_no_findings_on_the_fixtures(self):
        for name, (_, findings, _) in self.results.items():
            with self.subTest(name):
                self.assertEqual(codes(findings), [])

    def test_fragments_are_schema_valid(self):
        for name, (found, _, _) in self.results.items():
            for path, value in found.items():
                with self.subTest(name, module=path):
                    self.assertEqual(profile_fragment_failures("sources", value), set())

    def test_the_sources_discovery_source_is_audited(self):
        self.assertIn("discovery_sources.py", [p.name for p in audited_sources()])

    def test_no_build_script_is_executed(self):
        path = materialize("single-kts")
        self.addCleanup(shutil.rmtree, path, True)
        before = sorted(p.relative_to(path).as_posix() for p in path.rglob("*"))
        with mock.patch.object(core.os, "open", wraps=core.os.open) as opened:
            discover(path)
        flags = [c.args[1] for c in file_open_calls(opened)]
        self.assertTrue(all(f & 3 == core.os.O_RDONLY for f in flags))
        names = [Path(c.args[0]).name for c in file_open_calls(opened)]
        self.assertIn("MainActivity.kt", names)
        self.assertNotIn("gradlew", names)
        self.assertEqual(sorted(p.relative_to(path).as_posix() for p in path.rglob("*")),
                         before)
        self.assertFalse((path / "EXECUTED_MARKER").exists())


class SourcesRuntimeCase(TempRootCase):
    """Edge cases on modules built by hand in a temporary root."""

    def module(self, directory="app", build_file=None):
        if build_file is None:
            build = core.observation("not-detected", reason="not-present")
        else:
            build = core.observation("detected", build_file,
                                     evidence=[ev(build_file, 0, "build-file")])
        return {"path": ":app", "directory": directory, "declaredIn": [], "buildFile": build}

    def sources(self, module=None, others=(), plugins=()):
        ctx = core.Context(self.root)
        found = discovery_sources.discover_sources(ctx, module or self.module(),
                                                   list(others), list(plugins))
        self.assertEqual(profile_fragment_failures("sources", found), set())
        return found, ctx

    def test_nested_module_directories_are_not_counted_twice(self):
        self.write("app/src/main/kotlin/A.kt")
        self.write("app/src/inner/src/main/kotlin/B.kt")
        self.write("app/src/inner/src/main/java/C.java")
        found, _ = self.sources(others=[".", "app/src/inner", ""])
        self.assertEqual(found["kotlin"], count(["app/src/main/kotlin/A.kt"], "kotlin-source"))
        self.assertEqual(found["java"], count("no-java-source", "java-source"))
        inner = {"path": ":inner", "directory": "app/src/inner", "declaredIn": [],
                 "buildFile": core.observation("not-detected", reason="not-present")}
        found, _ = self.sources(inner, others=["app"])
        self.assertEqual(found["kotlin"],
                         count(["app/src/inner/src/main/kotlin/B.kt"], "kotlin-source"))
        self.assertEqual(found["java"],
                         count(["app/src/inner/src/main/java/C.java"], "java-source"))

    def test_unlistable_source_directory_gives_unknown_counts_and_compose(self):
        self.write("app/src/main/kotlin/A.kt", b"import androidx.compose.ui.Modifier\n")
        self.write("app/src/main/res/layout/a.xml")
        for error in FILESYSTEM_ERRORS:
            with self.subTest(error=error):
                ctx = core.Context(self.root)
                with mock.patch.object(core.os, "scandir", failing(error)):
                    found = discovery_sources.discover_sources(ctx, self.module(), [], [])
                self.assertEqual(profile_fragment_failures("sources", found), set())
                for name in ("kotlin", "java", "xmlLayouts"):
                    self.assertEqual(found[name]["status"], "unknown")
                    self.assertEqual(found[name]["reason"], "unreadable")
                self.assertEqual(found["compose"]["status"], "unknown")
                self.assertEqual(found["compose"]["reason"], "unreadable")
                self.assertIn(("unreadable-directory", "warning", "app/src", 0),
                              self.codes(ctx))

    def test_unlistable_source_directory_keeps_compose_found_in_the_build_script(self):
        self.write("app/build.gradle.kts", b"android { buildFeatures { compose = true } }\n")
        self.write("app/src/main/kotlin/A.kt")
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "scandir", failing(PermissionError(errno.EACCES, "x"))):
            found = discovery_sources.discover_sources(
                ctx, self.module(build_file="app/build.gradle.kts"), [], [])
        self.assertEqual(found["compose"]["status"], "detected")
        self.assertEqual(found["kotlin"]["reason"], "unreadable")

    def test_module_directory_that_cannot_be_examined_gives_unknown_sources(self):
        self.write("app/src/main/kotlin/A.kt")
        real = os.stat

        def stat(name, *args, **kwargs):
            if name == "app":
                raise PermissionError(errno.EACCES, "denied")
            return real(name, *args, **kwargs)

        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "stat", stat):
            found = discovery_sources.discover_sources(ctx, self.module(), [], [])
        self.assertEqual(found["kotlin"]["reason"], "unreadable")
        self.assertEqual(found["compose"]["reason"], "unreadable")

    def test_layout_directories(self):
        for rel in ("main/res/layout/a.xml", "main/res/layout-land/b.xml",
                    "debug/res/layout-sw600dp-v13/c.xml", "main/res/layout-/d.xml",
                    "main/res/values/e.xml", "main/res/layout/sub/f.xml",
                    "main/res/layout/g.txt", "main/AndroidManifest.xml",
                    "main/layout/h.xml"):
            self.write("app/src/" + rel)
        found, _ = self.sources()
        self.assertEqual(found["xmlLayouts"], count([
            "app/src/debug/res/layout-sw600dp-v13/c.xml", "app/src/main/res/layout-land/b.xml",
            "app/src/main/res/layout/a.xml"], "layout-resource"))

    def test_evidence_is_cut_to_five_and_the_count_is_complete(self):
        for number in range(7):
            self.write("app/src/main/java/F%d.java" % number)
        found, _ = self.sources()
        self.assertEqual(found["java"]["fileCount"], 7)
        self.assertEqual(len(found["java"]["evidence"]), 5)

    def test_compose_from_the_build_file(self):
        self.write("app/build.gradle", b"android {\n    buildFeatures {\n        compose true\n"
                   b"    }\n}\n// compose = true\nval s = \"compose = true\"\n"
                   b"android.buildFeatures.compose = true\nxcompose = true\n"
                   b"compose = false\n")
        found, _ = self.sources(self.module(build_file="app/build.gradle"))
        self.assertEqual(found["compose"], compose(
            ev("app/build.gradle", 3, "compose-build-feature"),
            ev("app/build.gradle", 8, "compose-build-feature")))
        self.assertEqual(found["kotlin"], count("no-source-directory", "kotlin-source"))

    def test_compose_from_the_compiler_plugin(self):
        (self.root / "app").mkdir()
        proof = [ev("app/build.gradle.kts", 3, "plugin-id"), ev("build.gradle.kts", 9, "x")]
        applied = {"id": COMPOSE, "version": "", "applied": True, "evidence": proof}
        found, _ = self.sources(plugins=[applied])
        self.assertEqual(found["compose"],
                         compose(ev("app/build.gradle.kts", 3, "compose-compiler-plugin")))
        found, _ = self.sources(plugins=[dict(applied, applied=False)])
        self.assertEqual(found["compose"], compose())
        found, _ = self.sources(plugins=[dict(applied, id="org.jetbrains.kotlin.android")])
        self.assertEqual(found["compose"], compose())

    def test_compose_from_an_import(self):
        self.write("app/src/main/kotlin/A.kt",
                   b"package a\n\n  import androidx.compose.ui.Modifier\n")
        self.write("app/src/main/kotlin/B.kt", b"// import androidx.compose.ui.Modifier\n"
                   b"import androidx.composex.Y\nval s = \"import androidx.compose.Z\"\n")
        self.write("app/src/main/java/C.java", b"import androidx.compose.ui.Modifier;\n")
        found, _ = self.sources()
        self.assertEqual(found["compose"],
                         compose(ev("app/src/main/kotlin/A.kt", 3, "compose-import")))

    def test_oversized_source_is_counted_and_not_scanned(self):
        big = b"import androidx.compose.ui.Modifier\n" + b"x" * core.MAX_SOURCE_BYTES
        self.write("app/src/main/kotlin/Big.kt", big)
        with mock.patch.object(core.os, "open", wraps=core.os.open) as opened:
            found, ctx = self.sources()
        self.assertEqual(found["kotlin"], count(["app/src/main/kotlin/Big.kt"], "kotlin-source"))
        self.assertEqual(found["compose"], compose(reason="file-too-large", status="unknown"))
        self.assertEqual(file_open_calls(opened), [])
        self.assertEqual(self.codes(ctx), [
            ("file-too-large", "warning", "app/src/main/kotlin/Big.kt", 0)])

    def test_non_utf8_source_is_counted_and_not_scanned(self):
        self.write("app/src/main/kotlin/Bad.kt", b"import androidx.compose.ui.X\n\xff\n")
        found, ctx = self.sources()
        self.assertEqual(found["kotlin"]["fileCount"], 1)
        self.assertEqual(found["compose"], compose(reason="not-utf8", status="unknown"))
        self.assertEqual(self.codes(ctx), [
            ("not-utf8", "warning", "app/src/main/kotlin/Bad.kt", 0)])

    def test_unreadable_source_does_not_hide_compose_found_in_another_file(self):
        self.write("app/src/main/kotlin/Big.kt", b"x" * (core.MAX_SOURCE_BYTES + 1))
        self.write("app/src/main/kotlin/A.kt", b"import androidx.compose.ui.Modifier\n")
        found, _ = self.sources()
        self.assertEqual(found["compose"],
                         compose(ev("app/src/main/kotlin/A.kt", 1, "compose-import")))

    def test_unreadable_source_with_other_evidence_still_reports_the_evidence(self):
        self.write("app/build.gradle.kts", b"android { buildFeatures { compose = true } }\n")
        self.write("app/src/main/kotlin/Bad.kt", b"\xff\n")
        found, _ = self.sources(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found["compose"]["status"], "detected")

    def test_compose_import_inside_a_block_comment_is_not_evidence(self):
        self.write("app/src/main/kotlin/A.kt",
                   b"/*\nimport androidx.compose.runtime.Composable\n*/\nval x = 1\n")
        self.write("app/src/main/kotlin/B.kt",
                   b'val text = """\nimport androidx.compose.ui.Modifier\n"""\n')
        found, _ = self.sources()
        self.assertEqual(found["compose"], compose())

    def test_unrelated_compose_variables_are_not_the_build_feature(self):
        self.write("app/build.gradle.kts", b"val compose = true\n"
                   b"android {\n    val compose = true\n    compose = true\n"
                   b"    buildFeatures {\n        val compose = true\n"
                   b"        viewBinding = true\n    }\n}\n"
                   b"buildFeatures {\n    compose = true\n}\n"
                   b"println(\"\"\"\nandroid { buildFeatures { compose = true } }\n\"\"\")\n")
        found, _ = self.sources(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found["compose"], compose())

    def test_compose_build_feature_is_found_only_inside_android_build_features(self):
        self.write("app/build.gradle.kts", b"android {\n    buildFeatures {\n"
                   b"        compose = true\n    }\n}\n")
        found, _ = self.sources(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found["compose"],
                         compose(ev("app/build.gradle.kts", 3, "compose-build-feature")))

    def test_missing_or_unknown_module_directory(self):
        found, _ = self.sources()
        self.assertEqual(found, all_unknown("module-directory-missing"))
        unknown = self.module()
        unknown["buildFile"] = core.observation("unknown", reason="module-directory-missing")
        found, _ = self.sources(unknown)
        self.assertEqual(found, all_unknown("module-directory-missing"))
        unknown = self.module(directory="")
        unknown["buildFile"] = core.observation("unknown", reason="not-literal")
        found, _ = self.sources(unknown)
        self.assertEqual(found, all_unknown("not-literal"))

    def test_missing_source_directory(self):
        (self.root / "app").mkdir()
        found, _ = self.sources()
        self.assertEqual(found, no_src())
        self.write("app/src", b"not a directory\n")
        found, _ = self.sources()
        self.assertEqual(found, no_src())

    def test_unreadable_build_file_gives_the_read_reason(self):
        self.write("app/build.gradle.kts", b"android { \xff }\n")
        found, _ = self.sources(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found["compose"], compose(reason="not-utf8", status="unknown"))
        self.write("app/src/main/kotlin/A.kt", b"import androidx.compose.ui.X\n")
        found, _ = self.sources(self.module(build_file="app/build.gradle.kts"))
        self.assertEqual(found["compose"],
                         compose(ev("app/src/main/kotlin/A.kt", 1, "compose-import")))

    def test_linked_source_directory_is_not_followed(self):
        self.write("real/main/kotlin/A.kt", base=self.outside)
        (self.root / "app").mkdir()
        self.link("app/src", self.outside / "real")
        found, ctx = self.sources()
        linked = core.count_observation("unknown", reason="symbolic-link")
        self.assertEqual(found["kotlin"], linked)
        self.assertEqual(found["xmlLayouts"], linked)
        self.assertEqual(self.codes(ctx), [("symbolic-link-skipped", "info", "app/src", 0)])

    def test_walk_limit_gives_unknown_counts(self):
        for number in range(5):
            self.write("app/src/main/kotlin/F%d.kt" % number)
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 3):
            found, ctx = self.sources()
        limited = core.count_observation("unknown", reason="limit-reached")
        self.assertEqual(found["kotlin"], limited)
        self.assertEqual(found["java"], limited)
        self.assertEqual(found["compose"], compose(reason="limit-reached", status="unknown"))
        self.assertTrue(ctx.limit_reached)


if __name__ == "__main__":
    unittest.main()
