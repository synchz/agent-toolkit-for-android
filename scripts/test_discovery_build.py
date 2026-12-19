#!/usr/bin/env python3
"""Tests for the build script and version catalog inventory.

Usage:
    python -m unittest scripts.test_discovery_build

Fixture trees are copied with materialize() from test_discovery_workspace;
discovery never runs on the stored trees. Catalogs and build scripts for
edge cases are written to temporary directories at run time. No process is
started, no build script is evaluated and nothing is fetched. Standard
library only.
"""

import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import discovery_build  # noqa: E402
import discovery_core as core  # noqa: E402
import discovery_modules  # noqa: E402
import discovery_workspace  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, TempRootCase, discovery_sources, file_open_calls, materialize)
from test_schemas import profile_fragment_failures  # noqa: E402

TOML = "gradle/libs.versions.toml"
KTS = "build.gradle.kts"
GROOVY = "build.gradle"
AGP = "com.android.application"
LIB = "com.android.library"
KOTLIN_ANDROID = "org.jetbrains.kotlin.android"
COMPOSE = "org.jetbrains.kotlin.plugin.compose"
HILT = "com.google.dagger.hilt.android"
KSP = "com.google.devtools.ksp"
KAPT = "kotlin-kapt"


def ev(path, line, rule):
    return core.evidence(path, line, rule)


def det(value, *proof):
    return core.observation("detected", value, evidence=list(proof))


def nd(reason):
    return core.observation("not-detected", reason=reason)


def unk(reason, *proof):
    return core.observation("unknown", reason=reason, evidence=list(proof))


def plugin(plugin_id, version, applied, *proof):
    return {"id": plugin_id, "version": version, "applied": applied, "evidence": list(proof)}


def alias(path, line):
    return ev(path, line, "plugin-catalog-alias")


def by_id(path, line):
    return ev(path, line, "plugin-id")


def legacy(path, line):
    return ev(path, line, "plugin-legacy-apply")


def dsl(path):
    if path.endswith(".kts"):
        return det("kotlin", ev(path, 0, "kotlin-dsl-file"))
    return det("groovy", ev(path, 0, "groovy-dsl-file"))


def script(path, type_, plugins, android=None):
    """A buildScript; android is (namespace, compileSdk, minSdk, targetSdk)
    or None for a script without an android block."""
    if android is None:
        android = (nd("no-android-block"),) * 4
    return dict(zip(("dsl", "type", "plugins", "namespace", "compileSdk", "minSdk",
                     "targetSdk"), (dsl(path), type_, plugins) + tuple(android)))


def same(status, reason):
    value = core.observation(status, reason=reason)
    return {"dsl": value, "type": value, "plugins": [], "namespace": value,
            "compileSdk": value, "minSdk": value, "targetSdk": value}


def field(path, line, rule, value):
    return det(value, ev(path, line, rule))


def ns(path, line, value):
    return field(path, line, "android-namespace", value)


def compile_sdk(path, line, value):
    return field(path, line, "android-compile-sdk", value)


def min_sdk(path, line, value):
    return field(path, line, "android-min-sdk", value)


def target_sdk(path, line, value):
    return field(path, line, "android-target-sdk", value)


NOT_DECLARED = nd("not-declared")
NOT_PRESENT = same("not-detected", "not-present")


def library(alias_name, module, version, line):
    return {"alias": alias_name, "module": module, "version": version,
            "evidence": [ev(TOML, line, "catalog-library")]}


def catalog_plugin(alias_name, plugin_id, version, line):
    return {"alias": alias_name, "id": plugin_id, "version": version,
            "evidence": [ev(TOML, line, "catalog-plugin")]}


def catalog(file, libraries=(), plugins=()):
    return {"file": file, "libraries": list(libraries), "plugins": list(plugins)}


CATALOG_FILE = det(TOML, ev(TOML, 0, "default-version-catalog"))
NO_CATALOG = catalog(nd("not-present"))
NO_ROOT_CATALOG = catalog(unk("no-gradle-root"))

APP = "app/" + KTS
SINGLE = (
    catalog(CATALOG_FILE,
            [library("androidx-compose-bom", "androidx.compose:compose-bom", "2024.12.01", 8),
             library("androidx-compose-ui", "androidx.compose.ui:ui", "", 7)],
            [catalog_plugin("android-application", AGP, "8.7.3", 11),
             catalog_plugin("kotlin-android", KOTLIN_ANDROID, "2.1.0", 12),
             catalog_plugin("kotlin-compose", COMPOSE, "2.1.0", 13)]),
    {":": script(KTS, nd("no-type-plugin"), [
        plugin(AGP, "8.7.3", False, alias(KTS, 2)),
        plugin(KOTLIN_ANDROID, "2.1.0", False, alias(KTS, 3)),
        plugin(COMPOSE, "2.1.0", False, alias(KTS, 4))]),
     ":app": script(APP, det("android-application", alias(APP, 2)), [
         plugin(AGP, "8.7.3", True, alias(APP, 2)),
         plugin(KOTLIN_ANDROID, "2.1.0", True, alias(APP, 3)),
         plugin(COMPOSE, "2.1.0", True, alias(APP, 4))],
        (ns(APP, 7, "com.example.sample"), compile_sdk(APP, 8, "35"),
         min_sdk(APP, 10, "24"), target_sdk(APP, 11, "35")))},
    [])

G_APP = "app/" + GROOVY
G_DATA = "core/data/" + GROOVY
G_HOME = "feature/home/" + GROOVY
MULTI_GROOVY = (
    NO_CATALOG,
    {":": script(GROOVY, nd("no-type-plugin"), [
        plugin(AGP, "8.5.2", False, by_id(GROOVY, 2)),
        plugin(LIB, "8.5.2", False, by_id(GROOVY, 3)),
        plugin(KOTLIN_ANDROID, "1.9.24", False, by_id(GROOVY, 4))]),
     ":app": script(G_APP, det("android-application", legacy(G_APP, 1)), [
         plugin(AGP, "", True, legacy(G_APP, 1)),
         plugin(KAPT, "", True, legacy(G_APP, 3)),
         plugin(KOTLIN_ANDROID, "", True, legacy(G_APP, 2))],
        (ns(G_APP, 6, "com.example.groovy"), compile_sdk(G_APP, 7, "34"),
         min_sdk(G_APP, 9, "21"), target_sdk(G_APP, 10, "34"))),
     ":core": NOT_PRESENT,
     ":core:data": script(G_DATA, det("android-library", by_id(G_DATA, 2)), [
         plugin(LIB, "", True, by_id(G_DATA, 2)),
         plugin(KAPT, "", True, by_id(G_DATA, 4)),
         plugin(KOTLIN_ANDROID, "", True, by_id(G_DATA, 3))],
        (ns(G_DATA, 7, "com.example.groovy.data"), compile_sdk(G_DATA, 8, "34"),
         NOT_DECLARED, NOT_DECLARED)),
     ":feature": NOT_PRESENT,
     ":feature:home": script(G_HOME, det("android-library", by_id(G_HOME, 2)), [
         plugin(LIB, "", True, by_id(G_HOME, 2))],
        (ns(G_HOME, 5, "com.example.groovy.home"), compile_sdk(G_HOME, 6, "34"),
         NOT_DECLARED, NOT_DECLARED))},
    [])

NET = "core/network/" + KTS
STORE = "core/storage/" + KTS
LEGACY = "modules/legacy/" + GROOVY
MULTI_KTS = (
    catalog(CATALOG_FILE,
            [library("androidx-datastore-preferences",
                     "androidx.datastore:datastore-preferences", "1.1.1", 12),
             library("hilt-android", "com.google.dagger:hilt-android", "2.52", 8),
             library("hilt-compiler", "com.google.dagger:hilt-compiler", "2.52", 9),
             library("junit", "junit:junit", "4.13.2", 13),
             library("ktor-client-core", "io.ktor:ktor-client-core", "2.3.12", 10),
             library("ktor-client-okhttp", "io.ktor:ktor-client-okhttp", "2.3.12", 11)],
            [catalog_plugin("android-application", AGP, "8.6.1", 16),
             catalog_plugin("android-library", LIB, "8.6.1", 17),
             catalog_plugin("hilt", HILT, "2.52", 19),
             catalog_plugin("kotlin-android", KOTLIN_ANDROID, "2.0.21", 18),
             catalog_plugin("ksp", KSP, "2.0.21-1.0.27", 20)]),
    {":": script(KTS, nd("no-type-plugin"), [
        plugin(AGP, "8.6.1", False, alias(KTS, 2)),
        plugin(LIB, "8.6.1", False, alias(KTS, 3)),
        plugin(HILT, "2.52", False, alias(KTS, 5)),
        plugin(KOTLIN_ANDROID, "2.0.21", False, alias(KTS, 4))]),
     ":app": script(APP, det("android-application", alias(APP, 2)), [
         plugin(AGP, "8.6.1", True, alias(APP, 2)),
         plugin(HILT, "2.52", True, alias(APP, 4)),
         plugin(KSP, "2.0.21-1.0.27", True, alias(APP, 5)),
         plugin(KOTLIN_ANDROID, "2.0.21", True, alias(APP, 3))],
        (ns(APP, 9, "com.example.kts"), unk("not-literal", ev(APP, 10, "android-compile-sdk")),
         min_sdk(APP, 12, "26"), NOT_DECLARED)),
     ":core": NOT_PRESENT,
     ":core:network": script(NET, unk("convention-plugin", by_id(NET, 2)), [
         plugin("kts.android.library", "", True, by_id(NET, 2))]),
     ":core:storage": script(STORE, det("android-library", alias(STORE, 2)), [
         plugin(LIB, "8.6.1", True, alias(STORE, 2)),
         plugin(KOTLIN_ANDROID, "2.0.21", True, alias(STORE, 3))],
        (ns(STORE, 7, "com.example.kts.storage"), compile_sdk(STORE, 8, "35"),
         NOT_DECLARED, NOT_DECLARED)),
     ":legacy": script(LEGACY, det("java-library", legacy(LEGACY, 1)), [
         plugin("java-library", "", True, legacy(LEGACY, 1))])},
    [("convention-plugin", "info", NET, 2)])

NO_SETTINGS = (
    NO_CATALOG,
    {":": script(KTS, det("kotlin-jvm", ev(KTS, 2, "plugin-kotlin-shorthand")), [
        plugin("org.jetbrains.kotlin.jvm", "2.1.0", True,
               ev(KTS, 2, "plugin-kotlin-shorthand"))])},
    [])

MISSING_FILES = (
    NO_CATALOG,
    {":": NOT_PRESENT,
     ":app": script(APP, unk("unresolved-alias"), []),
     ":ghost": same("unknown", "module-directory-missing"),
     ":nobuild": same("unknown", "file-missing")},
    [("unresolved-catalog-alias", "warning", APP, 2)])

N_ROOT = "android/" + KTS
N_APP = "android/app/" + KTS
NESTED = (
    NO_CATALOG,
    {":": script(N_ROOT, nd("no-type-plugin"), [plugin(AGP, "8.7.3", False, by_id(N_ROOT, 2))]),
     ":app": script(N_APP, det("android-application", by_id(N_APP, 2)), [
         plugin(AGP, "", True, by_id(N_APP, 2))],
        (ns(N_APP, 5, "com.example.nested"), NOT_DECLARED, NOT_DECLARED, NOT_DECLARED))},
    [])

SHARED = "shared/" + KTS
KMP = "org.jetbrains.kotlin.multiplatform"
UNSUPPORTED = (
    NO_CATALOG,
    {":": NOT_PRESENT,
     ":app": same("unknown", "not-literal"),
     ":both": same("unknown", "ambiguous"),
     ":shared": script(SHARED, det("kotlin-multiplatform",
                                   ev(SHARED, 2, "plugin-kotlin-shorthand")), [
         plugin(KMP, "2.1.0", True, ev(SHARED, 2, "plugin-kotlin-shorthand"))])},
    [("kotlin-multiplatform", "unsupported", SHARED, 2)])

EXPECTED = {
    "single-kts": SINGLE,
    "multi-groovy": MULTI_GROOVY,
    "multi-kts": MULTI_KTS,
    "no-settings": NO_SETTINGS,
    "missing-files": MISSING_FILES,
    "not-gradle": (NO_ROOT_CATALOG, {}, []),
    "multiple-roots": (NO_ROOT_CATALOG, {}, []),
    "nested-root": NESTED,
    "unsupported-structure": UNSUPPORTED,
    "conflicting-settings": (NO_CATALOG, {":": NOT_PRESENT}, []),
}


def codes(findings):
    return [(f["code"], f["severity"], f["path"], f["line"])
            for f in core.sorted_findings(findings)]


def discover(root):
    """(versionCatalog, index, {module path: buildScript}, findings added by
    this feature, ctx)."""
    ctx = core.Context(root)
    workspace = discovery_workspace.discover_workspace(ctx)
    _, modules = discovery_modules.discover_settings(ctx, workspace)
    before = len(ctx.findings)
    found, index = discovery_build.discover_version_catalog(ctx, workspace)
    scripts = {m["path"]: discovery_build.discover_build_script(ctx, m, index)
               for m in modules}
    return found, index, scripts, ctx.findings[before:], ctx


class BuildFixtureCase(unittest.TestCase):
    """Every module row and catalog value of the expected tables."""

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for name in FIXTURE_NAMES:
            path = materialize(name)
            try:
                cls.results[name] = discover(path)
            finally:
                shutil.rmtree(path, True)

    def test_expected_catalogs(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, (expected, _, _) in EXPECTED.items():
            with self.subTest(name):
                self.assertEqual(self.results[name][0], expected)

    def test_expected_build_scripts(self):
        for name, (_, scripts, _) in EXPECTED.items():
            actual = self.results[name][2]
            self.assertEqual(sorted(actual), sorted(scripts), name)
            for path, expected in scripts.items():
                with self.subTest(name, module=path):
                    self.assertEqual(actual[path], expected)

    def test_expected_findings(self):
        for name, (_, _, findings) in EXPECTED.items():
            with self.subTest(name):
                self.assertEqual(codes(self.results[name][3]), codes([
                    core.finding(code, severity, path, line, "m")
                    for code, severity, path, line in findings]))

    def test_catalog_index_uses_accessor_names(self):
        index = self.results["multi-kts"][1]
        self.assertEqual(sorted(index["plugins"]), [
            "android.application", "android.library", "hilt", "kotlin.android", "ksp"])
        self.assertEqual(index["libraries"]["ktor.client.okhttp"]["module"],
                         "io.ktor:ktor-client-okhttp")
        self.assertEqual(index["plugins"]["kotlin.android"]["id"], KOTLIN_ANDROID)
        self.assertEqual(self.results["missing-files"][1], {"libraries": {}, "plugins": {}})

    def test_every_detected_value_has_evidence_and_unknowns_a_reason(self):
        for name, (_, _, scripts, _, _) in self.results.items():
            for path, found in scripts.items():
                for key, value in found.items():
                    if key == "plugins":
                        self.assertTrue(all(p["evidence"] for p in value))
                        continue
                    with self.subTest(name, module=path, field=key):
                        if value["status"] == "detected":
                            self.assertTrue(value["evidence"])
                        else:
                            self.assertTrue(value["reason"])

    def test_fragments_and_findings_are_schema_valid(self):
        for name, (found, _, scripts, findings, _) in self.results.items():
            with self.subTest(name):
                self.assertEqual(profile_fragment_failures("versionCatalog", found), set())
                for value in scripts.values():
                    self.assertEqual(profile_fragment_failures("buildScript", value), set())
                for item in findings:
                    self.assertEqual(profile_fragment_failures("finding", item), set())

    def test_only_settings_catalog_and_build_files_are_read(self):
        for name, (found, _, scripts, _, ctx) in self.results.items():
            with self.subTest(name):
                read = sum(1 for s in scripts.values() if s["dsl"]["status"] == "detected")
                read += found["file"]["status"] == "detected"
                read += name in ("single-kts", "multi-groovy", "multi-kts", "missing-files",
                                 "nested-root", "unsupported-structure")
                self.assertEqual(ctx.files_read, read)

    def test_commented_and_quoted_declarations_are_ignored(self):
        path = materialize("single-kts")
        self.addCleanup(shutil.rmtree, path, True)
        (path / "app" / KTS).write_text(
            "plugins {\n"
            '    // id("commented.line")\n'
            '    /* id("commented.block")\n'
            '       alias(libs.plugins.kotlin.android) */\n'
            '    val s = "id(\\"in.a.string\\")"\n'
            "    alias(libs.plugins.android.application)\n"
            "}\n"
            "// apply plugin: 'commented.legacy'\n"
            "android {\n"
            '    // namespace = "commented"\n'
            '    namespace = "real"\n'
            "}\n", encoding="utf-8")
        _, _, scripts, findings, _ = discover(path)
        app = scripts[":app"]
        self.assertEqual(app["plugins"], [plugin(AGP, "8.7.3", True, alias(APP, 6))])
        self.assertEqual(app["namespace"], ns(APP, 11, "real"))
        self.assertEqual(findings, [])

    def test_no_build_script_is_executed(self):
        path = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, path, True)
        before = sorted(p.relative_to(path).as_posix() for p in path.rglob("*"))
        with mock.patch.object(core.os, "open", wraps=core.os.open) as opened:
            discover(path)
        flags = [c.args[1] for c in file_open_calls(opened)]
        self.assertTrue(flags)
        self.assertTrue(all(f & 3 == core.os.O_RDONLY for f in flags))
        names = sorted(Path(c.args[0]).name for c in file_open_calls(opened))
        self.assertNotIn("gradlew", names)
        self.assertIn("libs.versions.toml", names)
        self.assertEqual(sorted(p.relative_to(path).as_posix() for p in path.rglob("*")),
                         before)
        self.assertFalse((path / "EXECUTED_MARKER").exists())

    def test_the_build_discovery_source_is_audited(self):
        self.assertIn("discovery_build.py", [p.name for p in discovery_sources()])

    def test_discovery_is_deterministic(self):
        path = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, path, True)
        first, second = discover(path), discover(path)
        self.assertEqual(first[:4], second[:4])


class RuntimeBase(TempRootCase):

    def setUp(self):
        super().setUp()
        self.write("settings.gradle.kts", b'include(":app")\n')

    def catalog(self, text):
        self.write(TOML, text.encode("utf-8"))
        found, index, scripts, findings, ctx = discover(self.root)
        self.assertEqual(profile_fragment_failures("versionCatalog", found), set())
        return found, index, codes(findings)

    def build(self, text, name=KTS, toml=None):
        if toml is not None:
            self.write(TOML, toml.encode("utf-8"))
        self.write("app/" + name, text.encode("utf-8"))
        _, _, scripts, findings, _ = discover(self.root)
        self.assertEqual(profile_fragment_failures("buildScript", scripts[":app"]), set())
        return scripts[":app"], codes(findings)


class CatalogRuntimeCase(RuntimeBase):
    """Catalogs written at run time."""

    def test_invalid_toml_is_reported(self):
        found, index, findings = self.catalog("[libraries]\nbroken = {\n")
        self.assertEqual(found, catalog(unk("parse-error")))
        self.assertEqual(index, {"libraries": {}, "plugins": {}})
        self.assertEqual(findings, [("version-catalog-parse-error", "warning", TOML, 0)])

    def test_version_tables_refs_and_notations(self):
        found, _, findings = self.catalog(
            "[versions]\n"
            'pinned = { strictly = "1.0" }\n'
            'wanted = { require = "2.0", prefer = "2.1" }\n'
            'plain = "3.0"\n'
            "\n"
            "[libraries]\n"
            'strict = { module = "g:strict", version = { strictly = "[1.0, 2.0[" } }\n'
            'preferred = { module = "g:preferred", version = { prefer = "4.0" } }\n'
            'ref-table = { module = "g:ref-table", version.ref = "pinned" }\n'
            'ref-require = { module = "g:ref-require", version.ref = "wanted" }\n'
            'ref-missing = { module = "g:ref-missing", version.ref = "nothing" }\n'
            'two-parts = "g:two"\n'
            'bad-string = "g"\n'
            'bad-module = { module = "g:a:b" }\n'
            'bad-version = { module = "g:n", version = 3 }\n'
            "bad-type = 4\n"
            "\n"
            "[plugins]\n"
            'short = "p.short:1.2"\n'
            'no-version = { id = "p.none" }\n'
            'rich = { id = "p.rich", version = { require = "5.0" } }\n'
            'no-colon = "p.bare"\n'
            'no-id = { version = "1" }\n')
        self.assertEqual(found["libraries"], [
            library("preferred", "g:preferred", "4.0", 8),
            library("ref-missing", "g:ref-missing", "", 11),
            library("ref-require", "g:ref-require", "2.0", 10),
            library("ref-table", "g:ref-table", "1.0", 9),
            library("strict", "g:strict", "[1.0, 2.0[", 7),
            library("two-parts", "g:two", "", 12)])
        self.assertEqual(found["plugins"], [
            catalog_plugin("no-version", "p.none", "", 20),
            catalog_plugin("rich", "p.rich", "5.0", 21),
            catalog_plugin("short", "p.short", "1.2", 19)])
        self.assertEqual(findings, [])

    def test_quoted_aliases_and_line_numbers(self):
        found, index, _ = self.catalog(
            "[libraries]\n"
            '"quoted-lib" = "g:quoted:1"\n'
            "'single_quoted' = \"g:single:2\"\n"
            "[libraries.dotted]\n"
            'module = "g:dotted"\n'
            "[plugins]\n"
            '"my_plugin" = { id = "p.mine", version = "1" }\n')
        self.assertEqual(found["libraries"], [
            library("dotted", "g:dotted", "", 0),
            library("quoted-lib", "g:quoted", "1", 2),
            library("single_quoted", "g:single", "2", 3)])
        self.assertEqual(found["plugins"], [catalog_plugin("my_plugin", "p.mine", "1", 7)])
        self.assertEqual(sorted(index["libraries"]), ["dotted", "quoted.lib", "single.quoted"])
        self.assertEqual(sorted(index["plugins"]), ["my.plugin"])

    def test_a_key_of_another_section_is_not_its_line(self):
        found, _, _ = self.catalog(
            '[versions]\nx = "1"\n[plugins]\nx = { id = "p.x", version.ref = "x" }\n')
        self.assertEqual(found["plugins"], [catalog_plugin("x", "p.x", "1", 4)])

    def test_custom_catalog_is_reported(self):
        self.write("settings.gradle.kts",
                   b'include(":app")\n'
                   b"dependencyResolutionManagement {\n"
                   b"    // versionCatalogs { }\n"
                   b"    versionCatalogs {\n"
                   b'        create("tools") { from(files("tools.toml")) }\n'
                   b"    }\n"
                   b"}\n")
        found, _, findings = self.catalog('[libraries]\na = "g:a:1"\n')
        self.assertEqual(found["file"], CATALOG_FILE)
        self.assertEqual(findings, [("custom-version-catalog", "warning",
                                     "settings.gradle.kts", 4)])

    def test_unreadable_catalog_gives_the_read_reason(self):
        self.write(TOML, b"[libraries]\na = \"\xff\"\n")
        found, _, _, findings, _ = discover(self.root)
        self.assertEqual(found, catalog(unk("not-utf8")))
        self.assertIn(("not-utf8", "warning", TOML, 0), codes(findings))

    def test_linked_catalog_is_not_read(self):
        self.write("libs.versions.toml", b'[libraries]\na = "g:a:1"\n', base=self.outside)
        self.link(TOML, self.outside / "libs.versions.toml")
        found, _, _, findings, ctx = discover(self.root)
        self.assertEqual(found, catalog(unk("symbolic-link")))
        self.assertIn(("symbolic-link-skipped", "info", TOML, 0), codes(findings))
        self.assertEqual(ctx.files_read, 1)

    def test_list_limit(self):
        text = "[libraries]\n" + "".join('l%03d = "g:n%03d:1"\n' % (i, i) for i in range(501))
        found, index, findings = self.catalog(text)
        self.assertEqual(len(found["libraries"]), core.MAX_ITEMS)
        self.assertEqual(found["libraries"][-1]["alias"], "l499")
        self.assertEqual(len(index["libraries"]), 501)
        self.assertIn(("limit-reached", "warning", TOML, 0), findings)

    def test_no_gradle_root(self):
        ctx = core.Context(self.outside)
        workspace = discovery_workspace.discover_workspace(ctx)
        found, index = discovery_build.discover_version_catalog(ctx, workspace)
        self.assertEqual(found, NO_ROOT_CATALOG)
        self.assertEqual(index, {"libraries": {}, "plugins": {}})


class ScriptRuntimeCase(RuntimeBase):
    """Build scripts written at run time."""

    def test_conflicting_plugin_versions_are_not_resolved_to_the_first(self):
        found, findings = self.build(
            "plugins {\n"
            '    id("com.android.application") version "8.1.0"\n'
            '    id("com.android.application") version "8.5.0" apply false\n'
            '    id("a.same") version "1.0"\n'
            '    id("a.same") version "1.0"\n'
            '    id("a.later")\n'
            '    id("a.later") version "2.0"\n'
            "}\n")
        versions = {p["id"]: p["version"] for p in found["plugins"]}
        self.assertEqual(versions, {"com.android.application": "", "a.same": "1.0",
                                    "a.later": "2.0"})
        self.assertIn(("conflicting-plugin-versions", "warning", APP, 2), findings)
        self.assertEqual([f for f in findings if f[0] == "conflicting-plugin-versions"],
                         [("conflicting-plugin-versions", "warning", APP, 2)])

    def test_conflicting_plugin_versions_reach_the_environment_as_ambiguous(self):
        import inspect_project
        self.write("settings.gradle.kts", b'include(":app")\n')
        self.write("app/" + KTS, b'plugins {\n    id("com.android.application") version '
                   b'"8.1.0"\n    id("com.android.application") version "8.5.0"\n}\n')
        profile = inspect_project.inspect(self.root)
        entry = profile["environment"]["androidGradlePlugin"]
        self.assertEqual((entry["status"], entry["reason"], entry["value"]),
                         ("unknown", "ambiguous", ""))
        self.assertEqual(sorted({e["line"] for e in entry["evidence"]}), [2, 3])

    def test_plugin_forms(self):
        found, findings = self.build(
            "plugins {\n"
            '    id("a.one") version "1.0" apply false\n'
            '    id("a.two").version("2.0").apply(false)\n'
            "    `maven-publish`\n"
            '    kotlin("plugin.serialization") version("2.1.0")\n'
            '    id("a.one")\n'
            '    id("a.three") version libs.versions.three\n'
            "}\n"
            'apply(plugin = "a.four")\n')
        self.assertEqual(found["plugins"], [
            plugin("a.four", "", True, legacy(APP, 9)),
            plugin("a.one", "1.0", True, by_id(APP, 2), by_id(APP, 6)),
            plugin("a.three", "", True, by_id(APP, 7)),
            plugin("a.two", "2.0", False, by_id(APP, 3)),
            plugin("maven-publish", "", True, by_id(APP, 4)),
            plugin("org.jetbrains.kotlin.plugin.serialization", "2.1.0", True,
                   ev(APP, 5, "plugin-kotlin-shorthand"))])
        self.assertEqual(found["type"], unk("convention-plugin", by_id(APP, 2), by_id(APP, 6),
                                            by_id(APP, 7), legacy(APP, 9)))
        self.assertEqual(findings, [("convention-plugin", "info", APP, 2),
                                    ("convention-plugin", "info", APP, 7),
                                    ("convention-plugin", "info", APP, 9)])

    def test_groovy_plugin_forms(self):
        found, _ = self.build(
            "plugins {\n"
            "    id 'com.android.dynamic-feature'\n"
            '    id "org.jetbrains.kotlin.android" version "2.0.0"\n'
            "}\n"
            'apply plugin: "kotlin-parcelize"\n', name=GROOVY)
        path = "app/" + GROOVY
        self.assertEqual(found["dsl"], dsl(path))
        self.assertEqual(found["type"], det("android-dynamic-feature", by_id(path, 2)))
        self.assertEqual([(p["id"], p["version"]) for p in found["plugins"]], [
            ("com.android.dynamic-feature", ""), ("kotlin-parcelize", ""),
            (KOTLIN_ANDROID, "2.0.0")])

    def test_module_types(self):
        cases = {
            'id("com.android.test")': det("android-test", by_id(APP, 2)),
            'id("java")': det("java", by_id(APP, 2)),
            '`java-library`\n    id("java")': det("java-library", by_id(APP, 2)),
            'id("com.android.kotlin.multiplatform.library")':
                det("kotlin-multiplatform", by_id(APP, 2)),
            'id("org.jetbrains.kotlin.jvm")\n    id("my.convention")':
                det("kotlin-jvm", by_id(APP, 2)),
            'id("com.android.application")\n    id("com.android.library")':
                unk("ambiguous", by_id(APP, 2), by_id(APP, 3)),
            'id("kotlin-android")': nd("no-type-plugin"),
            'id("com.android.application") apply false': nd("no-type-plugin"),
            "id(Plugins.android)": unk("not-literal"),
            'id("x.$name")': unk("not-literal"),
        }
        for declarations, expected in cases.items():
            with self.subTest(declarations):
                found, findings = self.build("plugins {\n    %s\n}\n" % declarations)
                self.assertEqual(found["type"], expected)
                self.assertNotIn("convention-plugin", [f[0] for f in findings])

    def test_legacy_apply_that_is_not_literal(self):
        found, _ = self.build("apply plugin: SomePlugin\n", name=GROOVY)
        self.assertEqual(found["type"], unk("not-literal"))
        self.assertEqual(found["plugins"], [])

    def test_kotlin_multiplatform_is_reported_when_applied(self):
        found, findings = self.build(
            'plugins {\n    id("com.android.library")\n'
            '    id("org.jetbrains.kotlin.multiplatform")\n}\n')
        self.assertEqual(found["type"], det("android-library", by_id(APP, 2)))
        self.assertEqual(findings, [("kotlin-multiplatform", "unsupported", APP, 3)])
        _, findings = self.build('plugins {\n    kotlin("multiplatform") apply false\n}\n')
        self.assertEqual(findings, [])

    def test_aliases(self):
        found, findings = self.build(
            "plugins {\n"
            "    alias(libs.plugins.my.plugin)\n"
            "    alias(libs.plugins.gone) apply false\n"
            "    alias(other.plugins.x)\n"
            "}\n",
            toml='[plugins]\nmy_plugin = { id = "com.android.library", version = "8.0.0" }\n')
        self.assertEqual(found["plugins"], [plugin(LIB, "8.0.0", True, alias(APP, 2))])
        self.assertEqual(found["type"], det("android-library", alias(APP, 2)))
        self.assertEqual(findings, [("unresolved-catalog-alias", "warning", APP, 3)])

    def test_unresolved_alias_without_type_plugin(self):
        found, findings = self.build("plugins {\n    alias(libs.plugins.gone)\n}\n")
        self.assertEqual(found["type"], unk("unresolved-alias"))
        self.assertEqual(found["plugins"], [])
        self.assertEqual(findings, [("unresolved-catalog-alias", "warning", APP, 2)])

    def test_android_values_that_are_not_literals(self):
        found, _ = self.build(
            "android {\n"
            "    namespace = computeNamespace()\n"
            "    compileSdk = 34 + 1\n"
            '    targetSdk = "35"\n'
            "    defaultConfig {\n"
            "        minSdk = 21\n"
            "    }\n"
            "    productFlavors {\n"
            '        create("old") { minSdk = 19 }\n'
            "    }\n"
            "}\n"
            "val other = minSdk\n")
        self.assertEqual(found["namespace"], unk("not-literal", ev(APP, 2, "android-namespace")))
        self.assertEqual(found["compileSdk"],
                         unk("not-literal", ev(APP, 3, "android-compile-sdk")))
        self.assertEqual(found["targetSdk"],
                         unk("not-literal", ev(APP, 4, "android-target-sdk")))
        self.assertEqual(found["minSdk"], unk("ambiguous", ev(APP, 6, "android-min-sdk"),
                                              ev(APP, 9, "android-min-sdk")))

    def test_android_literal_forms(self):
        found, _ = self.build(
            "android {\n"
            "    namespace 'com.example.g'\n"
            "    compileSdkVersion(34)\n"
            "    defaultConfig { minSdkVersion 21; targetSdkVersion 33 }\n"
            "    compileSdk 34\n"
            "}\n", name=GROOVY)
        path = "app/" + GROOVY
        self.assertEqual(found["namespace"], ns(path, 2, "com.example.g"))
        self.assertEqual(found["compileSdk"], det("34", ev(path, 3, "android-compile-sdk"),
                                                  ev(path, 5, "android-compile-sdk")))
        self.assertEqual(found["minSdk"], min_sdk(path, 4, "21"))
        self.assertEqual(found["targetSdk"], target_sdk(path, 4, "33"))

    def test_values_outside_the_android_block_are_not_read(self):
        found, _ = self.build('namespace = "outside"\nandroid {\n}\nminSdk = 21\n')
        for key in ("namespace", "compileSdk", "minSdk", "targetSdk"):
            self.assertEqual(found[key], NOT_DECLARED)

    def test_long_and_dollar_values_are_not_copied(self):
        found, _ = self.build('android {\n    namespace = "%s"\n}\n' % ("x" * 201))
        self.assertEqual(found["namespace"]["reason"], "not-literal")
        found, _ = self.build('android {\n    namespace = "a.$b"\n}\n')
        self.assertEqual(found["namespace"]["reason"], "not-literal")

    def test_unreadable_build_file_gives_the_read_reason(self):
        self.write("app/" + KTS, b"plugins { \xff }\n")
        _, _, scripts, _, _ = discover(self.root)
        self.assertEqual(scripts[":app"], same("unknown", "not-utf8"))


if __name__ == "__main__":
    unittest.main()
