#!/usr/bin/env python3
"""Tests for the dependency injection, persistence and networking indicators.

Usage:
    python -m unittest scripts.test_discovery_indicators

Fixture trees are copied with materialize() from test_discovery_workspace;
discovery never runs on the stored trees. Edge cases are written to
temporary directories at run time. No process is started, no build script is
evaluated and nothing is fetched. Standard library only.
"""

import shutil
import sys
import unittest
from pathlib import Path
from unittest import mock

sys.path.insert(0, str(Path(__file__).resolve().parent))

import discovery_build  # noqa: E402
import discovery_core as core  # noqa: E402
import discovery_indicators  # noqa: E402
import discovery_modules  # noqa: E402
import discovery_workspace  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, FILESYSTEM_ERRORS, TempRootCase, failing, discovery_sources as audited_sources, file_open_calls,
    materialize)
from test_schemas import profile_fragment_failures  # noqa: E402

CATEGORIES = ("dependencyInjection", "persistence", "networking")


def ev(path, line, rule):
    return core.evidence(path, line, rule)


def detected(**items):
    """A detected indicator set; keyword names use "_" for "-"."""
    return {"status": "detected", "reason": "",
            "items": [{"id": key.replace("_", "-"), "evidence": sorted(
                items[key], key=lambda e: (e["path"], e["line"], e["rule"]))}
                for key in sorted(items, key=lambda k: k.replace("_", "-"))]}


def absent(reason="no-known-indicator", status="not-detected"):
    return {"status": status, "reason": reason, "items": []}


def unknown(reason):
    return absent(reason, "unknown")


def row(dependencyInjection=None, persistence=None, networking=None):
    return {"dependencyInjection": dependencyInjection or absent(),
            "persistence": persistence or absent(),
            "networking": networking or absent()}


def all_unknown(reason):
    return row(unknown(reason), unknown(reason), unknown(reason))


NONE = row()
GROOVY_APP = "app/build.gradle"
GROOVY_DATA = "core/data/build.gradle"
KTS_APP = "app/build.gradle.kts"
KTS_NETWORK = "core/network/build.gradle.kts"

EXPECTED = {
    "single-kts": {":": NONE, ":app": NONE},
    "multi-groovy": {
        ":": NONE, ":core": all_unknown("file-missing"),
        ":feature": all_unknown("file-missing"),
        ":app": row(dependencyInjection=detected(dagger=[
            ev(GROOVY_APP, 16, "dependency-coordinate"),
            ev(GROOVY_APP, 17, "dependency-coordinate")])),
        ":core:data": row(
            persistence=detected(room=[
                ev(GROOVY_DATA, 11, "dependency-coordinate"),
                ev(GROOVY_DATA, 12, "dependency-coordinate"),
                ev("core/data/src/main/kotlin/com/example/groovy/data/NoteDao.kt", 3,
                   "source-import")]),
            networking=detected(
                okhttp=[ev(GROOVY_DATA, 14, "dependency-coordinate")],
                retrofit=[ev(GROOVY_DATA, 13, "dependency-coordinate")])),
        ":feature:home": NONE,
    },
    "multi-kts": {
        ":": NONE, ":core": all_unknown("file-missing"),
        ":app": row(dependencyInjection=detected(hilt=[
            ev(KTS_APP, 4, "plugin-indicator"),
            ev(KTS_APP, 18, "dependency-catalog-alias"),
            ev(KTS_APP, 19, "dependency-catalog-alias"),
            ev("app/src/main/kotlin/com/example/kts/App.kt", 4, "source-import"),
            ev("app/src/main/kotlin/com/example/kts/App.kt", 6, "source-annotation")])),
        ":core:network": row(
            dependencyInjection=unknown("convention-plugin"),
            persistence=unknown("convention-plugin"),
            networking=detected(ktor_client=[
                ev(KTS_NETWORK, 6, "dependency-catalog-alias"),
                ev(KTS_NETWORK, 7, "dependency-catalog-alias"),
                ev("core/network/src/main/kotlin/com/example/kts/network/Api.kt", 3,
                   "source-import")])),
        ":core:storage": row(persistence=detected(datastore=[
            ev("core/storage/build.gradle.kts", 15, "dependency-catalog-alias")])),
        ":legacy": row(networking=detected(okhttp=[
            ev("modules/legacy/build.gradle", 4, "dependency-coordinate")])),
    },
    "no-settings": {":": NONE},
    "missing-files": {
        ":": all_unknown("file-missing"),
        ":app": all_unknown("unresolved-alias"),
        ":ghost": all_unknown("module-directory-missing"),
        ":nobuild": all_unknown("file-missing"),
    },
    "not-gradle": {},
    "multiple-roots": {},
    "nested-root": {":": NONE, ":app": NONE},
    "unsupported-structure": {
        ":": all_unknown("file-missing"), ":shared": NONE,
        ":app": all_unknown("not-literal"), ":both": all_unknown("ambiguous"),
    },
    "conflicting-settings": {":": all_unknown("file-missing")},
}

EXPECTED_FINDINGS = {
    "multi-kts": [("unresolved-catalog-alias", "warning", "core/storage/build.gradle.kts", 16)],
}


def discover(root):
    """({module path: indicators}, findings added by this feature, ctx)."""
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
        found[module["path"]] = discovery_indicators.discover_indicators(
            ctx, module, others, index, scripts[module["path"]])
    return found, ctx.findings[before:], ctx


def codes(findings):
    return [(f["code"], f["severity"], f["path"], f["line"])
            for f in core.sorted_findings(findings)]


def status_problems(indicators):
    """Section 4.1 rules for indicator sets: items exactly when detected, a
    reason exactly when not detected."""
    problems = []
    for category in CATEGORIES:
        value = indicators[category]
        if bool(value["items"]) != (value["status"] == "detected"):
            problems.append(category + ": items")
        if bool(value["reason"]) == (value["status"] == "detected"):
            problems.append(category + ": reason")
        for item in value["items"]:
            if not item["evidence"]:
                problems.append(category + ": evidence")
    return problems


class IndicatorsFixtureCase(unittest.TestCase):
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

    def test_expected_indicators(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, modules in EXPECTED.items():
            actual = self.results[name][0]
            self.assertEqual(sorted(actual), sorted(modules), name)
            for path, expected in modules.items():
                with self.subTest(name, module=path):
                    self.assertEqual(actual[path], expected)

    def test_findings_on_the_fixtures(self):
        for name, (_, findings, _) in self.results.items():
            with self.subTest(name):
                self.assertEqual(codes(findings), EXPECTED_FINDINGS.get(name, []))

    def test_fragments_are_schema_valid_and_consistent(self):
        for name, (found, _, _) in self.results.items():
            for path, value in found.items():
                with self.subTest(name, module=path):
                    self.assertEqual(profile_fragment_failures("indicators", value), set())
                    self.assertEqual(status_problems(value), [])

    def test_the_indicators_discovery_source_is_audited(self):
        self.assertIn("discovery_indicators.py", [p.name for p in audited_sources()])

    def test_no_build_script_is_executed(self):
        path = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, path, True)
        before = sorted(p.relative_to(path).as_posix() for p in path.rglob("*"))
        with mock.patch.object(core.os, "open", wraps=core.os.open) as opened:
            discover(path)
        flags = [c.args[1] for c in file_open_calls(opened)]
        self.assertTrue(all(f & 3 == core.os.O_RDONLY for f in flags))
        names = [Path(c.args[0]).name for c in file_open_calls(opened)]
        self.assertIn("App.kt", names)
        self.assertNotIn("gradlew", names)
        self.assertEqual(sorted(p.relative_to(path).as_posix() for p in path.rglob("*")),
                         before)


class CatalogOfIndicatorsCase(unittest.TestCase):
    """Each catalog entry matches its coordinates and imports."""

    COORDINATES = (
        ("com.google.dagger:hilt-android", "hilt"), ("com.google.dagger:hilt-compiler", "hilt"),
        ("androidx.hilt:hilt-navigation-compose", "hilt"),
        ("com.google.dagger:dagger", "dagger"), ("com.google.dagger:dagger-compiler", "dagger"),
        ("io.insert-koin:koin-android", "koin"), ("org.kodein.di:kodein-di", "kodein"),
        ("me.tatarka.inject:kotlin-inject-runtime", "kotlin-inject"),
        ("androidx.room:room-runtime", "room"),
        ("app.cash.sqldelight:android-driver", "sqldelight"),
        ("androidx.datastore:datastore-preferences", "datastore"),
        ("io.realm.kotlin:library-base", "realm"), ("io.objectbox:objectbox-kotlin", "objectbox"),
        ("com.squareup.retrofit2:retrofit", "retrofit"),
        ("com.squareup.okhttp3:okhttp", "okhttp"), ("io.ktor:ktor-client-core", "ktor-client"),
        ("com.apollographql.apollo:apollo-runtime", "apollo"),
        ("com.apollographql.apollo3:apollo-runtime", "apollo"),
        ("com.android.volley:volley", "volley"), ("io.grpc:grpc-okhttp", "grpc"),
        ("com.google.dagger:daggerx", None), ("io.ktor:ktor-server-core", None),
        ("com.android.volley:other", None), ("androidx.compose.ui:ui", None),
    )
    IMPORTS = (
        ("dagger.hilt.android.HiltAndroidApp", "hilt"), ("dagger.Module", "dagger"),
        ("org.koin.core.Koin", "koin"), ("org.kodein.di.DI", "kodein"),
        ("me.tatarka.inject.annotations.Inject", "kotlin-inject"),
        ("androidx.room.Dao", "room"), ("app.cash.sqldelight.db.SqlDriver", "sqldelight"),
        ("androidx.datastore.core.DataStore", "datastore"), ("io.realm.kotlin.Realm", "realm"),
        ("io.objectbox.Box", "objectbox"), ("retrofit2.Retrofit", "retrofit"),
        ("okhttp3.OkHttpClient", "okhttp"), ("io.ktor.client.HttpClient", "ktor-client"),
        ("com.apollographql.apollo3.ApolloClient", "apollo"),
        ("com.android.volley.RequestQueue", "volley"), ("io.grpc.Channel", "grpc"),
        ("android.app.Activity", None), ("io.ktor.server.Application", None),
    )

    def test_every_indicator_is_listed_once(self):
        ids = [entry[1] for entry in discovery_indicators.INDICATORS]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(len(ids), 16)
        self.assertEqual(set(entry[1] for entry in discovery_indicators.INDICATORS),
                         {i for _, i in self.COORDINATES if i})
        self.assertEqual(set(entry[1] for entry in discovery_indicators.INDICATORS),
                         {i for _, i in self.IMPORTS if i})

    def test_coordinates(self):
        for coordinate, expected in self.COORDINATES:
            with self.subTest(coordinate):
                self.assertEqual(discovery_indicators.indicator_for_coordinate(coordinate),
                                 expected)

    def test_imports(self):
        for name, expected in self.IMPORTS:
            with self.subTest(name):
                self.assertEqual(discovery_indicators.indicator_for_import(name), expected)


class IndicatorsRuntimeCase(TempRootCase):
    """Edge cases on modules built by hand in a temporary root."""

    def module(self, build_file="app/build.gradle.kts", directory="app"):
        if build_file is None:
            build = core.observation("not-detected", reason="not-present")
        else:
            build = core.observation("detected", build_file,
                                     evidence=[ev(build_file, 0, "build-file")])
        return {"path": ":app", "directory": directory, "declaredIn": [], "buildFile": build}

    def indicators(self, script, libraries=None, others=(), module=None):
        """(indicators, ctx) of :app with build script text `script`."""
        if script is not None:
            self.write("app/build.gradle.kts", script)
        module = module or self.module()
        index = {"libraries": {key: {"alias": key, "module": value, "version": "",
                                     "evidence": []}
                               for key, value in (libraries or {}).items()},
                 "plugins": {"android.library": {"alias": "android-library",
                                                  "id": "com.android.library", "version": "",
                                                  "evidence": []}}}
        ctx = core.Context(self.root)
        build_script = discovery_build.discover_build_script(ctx, module, index)
        before = len(ctx.findings)
        found = discovery_indicators.discover_indicators(ctx, module, list(others), index,
                                                         build_script)
        self.assertEqual(profile_fragment_failures("indicators", found), set())
        self.assertEqual(status_problems(found), [])
        return found, ctx.findings[before:], ctx

    PLUGINS = b'plugins {\n    id("com.android.library")\n}\n'

    def test_hilt_is_not_also_dagger(self):
        self.write("app/src/main/kotlin/A.kt",
                   b"import dagger.hilt.android.AndroidEntryPoint\n\n@AndroidEntryPoint\n"
                   b"class A\n")
        found, _, _ = self.indicators(
            self.PLUGINS + b'dependencies {\n'
            b'    implementation("com.google.dagger:hilt-android:2.52")\n'
            b'    kapt("com.google.dagger:hilt-compiler:2.52")\n}\n')
        self.assertEqual(found["dependencyInjection"], detected(hilt=[
            ev("app/build.gradle.kts", 5, "dependency-coordinate"),
            ev("app/build.gradle.kts", 6, "dependency-coordinate"),
            ev("app/src/main/kotlin/A.kt", 1, "source-import"),
            ev("app/src/main/kotlin/A.kt", 3, "source-annotation")]))

    def test_hilt_and_dagger_together_are_two_items(self):
        self.write("app/src/main/kotlin/A.kt", b"import dagger.Module\n")
        found, _, _ = self.indicators(
            self.PLUGINS + b'dependencies {\n'
            b'    implementation("com.google.dagger:hilt-android:2.52")\n}\n')
        self.assertEqual(found["dependencyInjection"], detected(
            dagger=[ev("app/src/main/kotlin/A.kt", 1, "source-import")],
            hilt=[ev("app/build.gradle.kts", 5, "dependency-coordinate")]))

    def test_commented_dependencies_and_imports_are_ignored(self):
        self.write("app/src/main/kotlin/A.kt",
                   b"// import retrofit2.Retrofit\n/*\nimport okhttp3.OkHttpClient\n*/\n"
                   b'val s = """\nimport io.grpc.Channel\n"""\nimport android.app.Activity\n')
        found, findings, _ = self.indicators(
            self.PLUGINS + b'dependencies {\n'
            b'    // implementation("com.squareup.retrofit2:retrofit:2.11.0")\n'
            b'    /* implementation("com.squareup.okhttp3:okhttp:4.12.0")\n'
            b'       implementation(libs.missing.one) */\n'
            b'    implementation(project(":core:data"))\n'
            b'    implementation("https://example.invalid/x")\n}\n')
        self.assertEqual(found, NONE)
        self.assertEqual(codes(findings), [])

    def test_imports_in_test_source_sets_count(self):
        self.write("app/src/test/kotlin/T.kt", b"package t\n\nimport io.grpc.Channel\n")
        self.write("app/src/androidTest/java/U.java",
                   b"package u;\n\nimport static androidx.room.Room.inMemoryDatabaseBuilder;\n")
        self.write("app/src/testFixtures/kotlin/F.kt", b"import org.koin.core.Koin\n")
        found, _, _ = self.indicators(self.PLUGINS)
        self.assertEqual(found, row(
            dependencyInjection=detected(koin=[
                ev("app/src/testFixtures/kotlin/F.kt", 1, "source-import")]),
            persistence=detected(room=[
                ev("app/src/androidTest/java/U.java", 3, "source-import")]),
            networking=detected(grpc=[ev("app/src/test/kotlin/T.kt", 3, "source-import")])))

    def test_catalog_accessors(self):
        found, findings, _ = self.indicators(
            self.PLUGINS + b'dependencies {\n'
            b'    implementation(libs.retrofit.core)\n'
            b'    implementation(libs.okhttp.get())\n'
            b'    implementation(libs.missing.alias)\n'
            b'    implementation(libs.bundles.network)\n'
            b'    implementation(libs.versions.room.get())\n'
            b'    val x = "libs.ignored.text"\n'
            b'    implementation(deps.libs.other)\n'
            b'    implementation(libs.missing.alias)\n}\n',
            libraries={"retrofit.core": "com.squareup.retrofit2:retrofit",
                       "retrofit": "androidx.room:room-runtime",
                       "okhttp": "com.squareup.okhttp3:okhttp"})
        self.assertEqual(found["networking"], detected(
            okhttp=[ev("app/build.gradle.kts", 6, "dependency-catalog-alias")],
            retrofit=[ev("app/build.gradle.kts", 5, "dependency-catalog-alias")]))
        self.assertEqual(found["persistence"], absent())
        self.assertEqual(codes(findings), [
            ("unresolved-catalog-alias", "warning", "app/build.gradle.kts", 7),
            ("unresolved-catalog-alias", "warning", "app/build.gradle.kts", 12)])

    def test_plugin_indicator_needs_an_applied_plugin(self):
        found, _, _ = self.indicators(
            b'plugins {\n    id("com.android.library")\n    id("androidx.room")\n'
            b'    id("app.cash.sqldelight") apply false\n}\n')
        self.assertEqual(found["persistence"], detected(room=[
            ev("app/build.gradle.kts", 3, "plugin-indicator")]))

    def test_evidence_is_cut_to_five(self):
        lines = b"".join(b'    implementation("io.grpc:grpc-%d:1")\n' % n for n in range(7))
        found, _, _ = self.indicators(self.PLUGINS + b"dependencies {\n" + lines + b"}\n")
        self.assertEqual([e["line"] for e in found["networking"]["items"][0]["evidence"]],
                         [5, 6, 7, 8, 9])

    def test_unknown_reasons_instead_of_absence(self):
        found, _, _ = self.indicators(b'plugins {\n    id("my.convention")\n}\n')
        self.assertEqual(found, all_unknown("convention-plugin"))
        found, _, _ = self.indicators(b'plugins {\n    alias(libs.plugins.nothing)\n}\n')
        self.assertEqual(found, all_unknown("unresolved-alias"))
        found, _, _ = self.indicators(b"android { \xff }\n")
        self.assertEqual(found, all_unknown("not-utf8"))

    def test_matches_stay_detected_when_the_rest_is_unknown(self):
        self.write("app/src/main/kotlin/A.kt", b"import retrofit2.Retrofit\n")
        found, _, _ = self.indicators(b'plugins {\n    id("my.convention")\n}\n')
        self.assertEqual(found, row(
            unknown("convention-plugin"), unknown("convention-plugin"),
            detected(retrofit=[ev("app/src/main/kotlin/A.kt", 1, "source-import")])))

    def test_module_without_build_file_or_directory(self):
        self.write("app/src/main/kotlin/A.kt", b"import okhttp3.OkHttpClient\n")
        found, _, _ = self.indicators(None, module=self.module(build_file=None))
        self.assertEqual(found, row(
            unknown("file-missing"), unknown("file-missing"),
            detected(okhttp=[ev("app/src/main/kotlin/A.kt", 1, "source-import")])))
        missing = self.module(build_file=None, directory="ghost")
        missing["buildFile"] = core.observation("unknown", reason="module-directory-missing")
        found, _, _ = self.indicators(None, module=missing)
        self.assertEqual(found, all_unknown("module-directory-missing"))

    def test_nested_module_directories_are_excluded(self):
        self.write("app/src/inner/src/main/kotlin/B.kt", b"import okhttp3.OkHttpClient\n")
        found, _, _ = self.indicators(self.PLUGINS, others=["app/src/inner", "", "."])
        self.assertEqual(found, NONE)

    def test_oversized_source_is_not_scanned(self):
        self.write("app/src/main/kotlin/Big.kt",
                   b"import okhttp3.OkHttpClient\n" + b"x" * core.MAX_SOURCE_BYTES)
        found, _, ctx = self.indicators(self.PLUGINS)
        self.assertEqual(found, all_unknown("file-too-large"))
        self.assertIn(("file-too-large", "warning", "app/src/main/kotlin/Big.kt", 0),
                      self.codes(ctx))

    def test_unreadable_source_keeps_a_match_from_another_file(self):
        self.write("app/src/main/kotlin/Bad.kt", b"\xff\n")
        self.write("app/src/main/kotlin/A.kt", b"import okhttp3.OkHttpClient\n")
        found, _, _ = self.indicators(self.PLUGINS)
        self.assertEqual(found, row(
            unknown("not-utf8"), unknown("not-utf8"),
            detected(okhttp=[ev("app/src/main/kotlin/A.kt", 1, "source-import")])))

    def test_dependency_shaped_text_outside_a_declaration_is_not_evidence(self):
        for script in (
                b'println("androidx.room:room-runtime:2.6.1")\n',
                b'dependencies {\n    println("androidx.room:room-runtime")\n}\n',
                b'val room = "androidx.room:room-runtime"\n',
                b'dependencies {\n    val room = "androidx.room:room-runtime"\n}\n',
                b'dependencies {\n    /* implementation("androidx.room:room-runtime") */\n}\n',
                b'dependencies {\n    println("""\nimplementation("androidx.room:room-runtime")\n"""'
                b')\n}\n',
                b'buildscript {\n    dependencies {\n'
                b'        classpath("androidx.room:room-runtime")\n    }\n}\n',
                b'dependencies {\n    description = "androidx.room:room-runtime"\n}\n',
                b'implementation("androidx.room:room-runtime")\n'):
            with self.subTest(script=script):
                found, _, _ = self.indicators(script)
                self.assertEqual(found["persistence"]["status"], "not-detected")

    def test_declared_coordinates_are_evidence_in_every_declaration_form(self):
        for script in (
                b'dependencies {\n    implementation("androidx.room:room-runtime:2.6.1")\n}\n',
                b"dependencies {\n    implementation 'androidx.room:room-runtime'\n}\n",
                b'dependencies {\n    kapt("androidx.room:room-compiler")\n}\n',
                b'dependencies {\n    debugImplementation(\n        "androidx.room:room-ktx")\n}\n'):
            with self.subTest(script=script):
                found, _, _ = self.indicators(script)
                self.assertEqual(found["persistence"]["status"], "detected")

    def test_catalog_accessor_outside_a_dependency_declaration_is_not_evidence(self):
        found, _, _ = self.indicators(
            b"println(libs.room.runtime)\ndependencies {\n    println(libs.room.runtime)\n}\n",
            libraries={"room.runtime": "androidx.room:room-runtime"})
        self.assertEqual(found["persistence"]["status"], "not-detected")
        found, _, _ = self.indicators(
            b"dependencies {\n    implementation(libs.room.runtime)\n}\n",
            libraries={"room.runtime": "androidx.room:room-runtime"})
        self.assertEqual(found["persistence"]["status"], "detected")

    def test_unlistable_source_directory_gives_unknown_for_unmatched_categories(self):
        self.write("app/src/main/kotlin/A.kt", b"import okhttp3.OkHttpClient\n")
        for error in FILESYSTEM_ERRORS:
            with self.subTest(error=error):
                with mock.patch.object(core.os, "scandir", failing(error)):
                    found, _, ctx = self.indicators(self.PLUGINS)
                self.assertEqual(found, row(unknown("unreadable"), unknown("unreadable"),
                                            unknown("unreadable")))
                self.assertIn("unreadable-directory", [f["code"] for f in ctx.findings])

    def test_walk_limit_gives_unknown_for_unmatched_categories(self):
        self.write("app/src/main/kotlin/A.kt", b"import okhttp3.OkHttpClient\n")
        for number in range(5):
            self.write("app/src/main/kotlin/F%d.kt" % number)
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 4):
            found, _, ctx = self.indicators(self.PLUGINS)
        self.assertEqual(found, row(
            unknown("limit-reached"), unknown("limit-reached"), unknown("limit-reached")))
        self.assertTrue(ctx.limit_reached)

    def test_linked_source_directory_is_not_followed(self):
        self.write("real/main/kotlin/A.kt", b"import okhttp3.OkHttpClient\n", base=self.outside)
        self.write("app/build.gradle.kts", self.PLUGINS)
        self.link("app/src", self.outside / "real")
        found, _, ctx = self.indicators(None)
        self.assertEqual(found, all_unknown("symbolic-link"))
        self.assertIn(("symbolic-link-skipped", "info", "app/src", 0), self.codes(ctx))


if __name__ == "__main__":
    unittest.main()
