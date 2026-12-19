#!/usr/bin/env python3
"""Tests for environment reporting and the support summary.

Usage:
    python -m unittest scripts.test_discovery_environment

Fixture trees are copied with materialize() from test_discovery_workspace;
discovery never runs on the stored trees. Plugin declarations, which the build
script inventory supplies in a full run, are built by hand in this module, as
are the findings of that inventory. Wrapper files for edge cases are written
to temporary directories at run time. No process is started, no build script
is evaluated and nothing is fetched. Standard library only.
"""

import shutil
import tempfile
import sys
import unittest
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent))

import discovery_core as core  # noqa: E402
import discovery_environment as environment  # noqa: E402
import discovery_modules  # noqa: E402
import discovery_workspace  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, WRAPPER, TempRootCase, discovery_sources, materialize)
from test_schemas import profile_fragment_failures  # noqa: E402

AGP = "com.android.application"
LIB = "com.android.library"
KOTLIN_ANDROID = "org.jetbrains.kotlin.android"
COMPOSE = "org.jetbrains.kotlin.plugin.compose"
TOML = "gradle/libs.versions.toml"
WRAPPER_URL = "distributionUrl=https\\://services.gradle.org/distributions/gradle-%s-bin.zip\n"


def ev(path, line, rule):
    return core.evidence(path, line, rule)


def decl(plugin_id, version, *proof):
    """One plugin declaration as the build script inventory passes it."""
    return (plugin_id, version, [ev(*item) for item in proof])


def alias(path, line):
    return (path, line, "plugin-catalog-alias")


def plugin_id(path, line):
    return (path, line, "plugin-id")


def catalog(line):
    return (TOML, line, "catalog-plugin")


def entry(status, value="", reason="", proof=(), support="unknown"):
    item = core.observation(status, value, reason, [ev(*p) for p in proof])
    item["support"] = support
    return item


def det(value, support, *proof):
    return entry("detected", value, proof=proof, support=support)


def unk(reason, *proof):
    return entry("unknown", reason=reason, proof=proof)


def env(gradle, agp, kotlin):
    return {"gradle": gradle, "androidGradlePlugin": agp, "kotlin": kotlin}


def url(path=WRAPPER):
    return (path, 3, "wrapper-distribution-url")


def finding(code, severity, path, line):
    return core.finding(code, severity, path, line, "Added by the build script inventory.")


NO_ROOT = env(unk("no-gradle-root"), unk("no-gradle-root"), unk("no-gradle-root"))
NONE = unk("no-declaration-found")

# Per fixture: (declarations, findings of the build script inventory,
# expected environment, expected support).
EXPECTED = {
    "single-kts": (
        [decl(AGP, "8.7.3", catalog(11)), decl(KOTLIN_ANDROID, "2.1.0", catalog(12)),
         decl(COMPOSE, "2.1.0", catalog(13)),
         decl(AGP, "8.7.3", alias("build.gradle.kts", 2)),
         decl(KOTLIN_ANDROID, "2.1.0", alias("build.gradle.kts", 3)),
         decl(COMPOSE, "2.1.0", alias("build.gradle.kts", 4)),
         decl(AGP, "8.7.3", alias("app/build.gradle.kts", 2)),
         decl(KOTLIN_ANDROID, "2.1.0", alias("app/build.gradle.kts", 3)),
         decl(COMPOSE, "2.1.0", alias("app/build.gradle.kts", 4))],
        [],
        env(det("8.11.1", "supported", url()),
            det("8.7.3", "supported", alias("app/build.gradle.kts", 2),
                alias("build.gradle.kts", 2), catalog(11)),
            det("2.1.0", "supported", alias("app/build.gradle.kts", 3),
                alias("app/build.gradle.kts", 4), alias("build.gradle.kts", 3),
                alias("build.gradle.kts", 4), catalog(12))),
        ("supported", [])),
    "multi-groovy": (
        [decl(AGP, "8.5.2", plugin_id("build.gradle", 2)),
         decl(LIB, "8.5.2", plugin_id("build.gradle", 3)),
         decl(KOTLIN_ANDROID, "1.9.24", plugin_id("build.gradle", 4)),
         decl(AGP, "", ("app/build.gradle", 1, "plugin-legacy-apply")),
         decl(KOTLIN_ANDROID, "", ("app/build.gradle", 2, "plugin-legacy-apply")),
         decl("kotlin-kapt", "", ("app/build.gradle", 3, "plugin-legacy-apply")),
         decl(LIB, "", plugin_id("core/data/build.gradle", 2)),
         decl(KOTLIN_ANDROID, "", plugin_id("core/data/build.gradle", 3)),
         decl("kotlin-kapt", "", plugin_id("core/data/build.gradle", 4)),
         decl(LIB, "", plugin_id("feature/home/build.gradle", 2))],
        [],
        env(det("8.7", "supported", url()),
            det("8.5.2", "supported", plugin_id("build.gradle", 2),
                plugin_id("build.gradle", 3)),
            det("1.9.24", "supported", plugin_id("build.gradle", 4))),
        ("supported", [])),
    "multi-kts": (
        [decl(AGP, "8.6.1", catalog(16)), decl(LIB, "8.6.1", catalog(17)),
         decl(KOTLIN_ANDROID, "2.0.21", catalog(18)),
         decl("com.google.dagger.hilt.android", "2.52", catalog(19)),
         decl("com.google.devtools.ksp", "2.0.21-1.0.27", catalog(20)),
         decl(AGP, "8.6.1", alias("build.gradle.kts", 2)),
         decl(LIB, "8.6.1", alias("build.gradle.kts", 3)),
         decl(KOTLIN_ANDROID, "2.0.21", alias("build.gradle.kts", 4)),
         decl("com.google.dagger.hilt.android", "2.52", alias("build.gradle.kts", 5)),
         decl(AGP, "8.6.1", alias("app/build.gradle.kts", 2)),
         decl(KOTLIN_ANDROID, "2.0.21", alias("app/build.gradle.kts", 3)),
         decl("com.google.dagger.hilt.android", "2.52", alias("app/build.gradle.kts", 4)),
         decl("com.google.devtools.ksp", "2.0.21-1.0.27", alias("app/build.gradle.kts", 5)),
         decl("kts.android.library", "", plugin_id("core/network/build.gradle.kts", 2)),
         decl(LIB, "8.6.1", alias("core/storage/build.gradle.kts", 2)),
         decl(KOTLIN_ANDROID, "2.0.21", alias("core/storage/build.gradle.kts", 3)),
         decl("java-library", "", ("modules/legacy/build.gradle", 1, "plugin-legacy-apply"))],
        [finding("convention-plugin", "info", "core/network/build.gradle.kts", 2)],
        env(det("9.1.0", "unverified", url()),
            det("8.6.1", "supported", alias("app/build.gradle.kts", 2),
                alias("build.gradle.kts", 2), alias("build.gradle.kts", 3),
                alias("core/storage/build.gradle.kts", 2), catalog(16)),
            det("2.0.21", "supported", alias("app/build.gradle.kts", 3),
                alias("build.gradle.kts", 4), alias("core/storage/build.gradle.kts", 3),
                catalog(18))),
        ("partial", ["environment-unverified"])),
    "no-settings": (
        [decl("org.jetbrains.kotlin.jvm", "2.1.0",
              ("build.gradle.kts", 2, "plugin-kotlin-shorthand"))],
        [],
        env(unk("file-missing"), NONE,
            det("2.1.0", "supported", ("build.gradle.kts", 2, "plugin-kotlin-shorthand"))),
        ("partial", ["environment-unknown", "module-inventory-unknown"])),
    "missing-files": (
        [],
        [finding("unresolved-catalog-alias", "warning", "app/build.gradle.kts", 2)],
        env(unk("file-missing"), NONE, NONE),
        ("partial", ["environment-unknown"])),
    "not-gradle": ([], [], NO_ROOT, ("unsupported", ["unsupported-build-system"])),
    "multiple-roots": ([], [], NO_ROOT, ("unsupported", ["multiple-gradle-roots"])),
    "nested-root": (
        [decl(AGP, "8.7.3", plugin_id("android/build.gradle.kts", 2)),
         decl(AGP, "", plugin_id("android/app/build.gradle.kts", 2))],
        [],
        env(det("8.10.2", "supported", url("android/" + WRAPPER)),
            det("8.7.3", "supported", plugin_id("android/build.gradle.kts", 2)),
            NONE),
        ("partial", ["environment-unknown"])),
    "unsupported-structure": (
        [decl("org.jetbrains.kotlin.multiplatform", "2.1.0",
              ("shared/build.gradle.kts", 2, "plugin-kotlin-shorthand"))],
        [finding("kotlin-multiplatform", "unsupported", "shared/build.gradle.kts", 2)],
        env(unk("file-missing"), NONE,
            det("2.1.0", "supported", ("shared/build.gradle.kts", 2, "plugin-kotlin-shorthand"))),
        ("partial", ["composite-build", "custom-project-directory", "dynamic-module-inclusion",
                     "environment-unknown", "kotlin-multiplatform",
                     "module-inventory-unknown"])),
    "conflicting-settings": (
        [], [], env(unk("file-missing"), NONE, NONE),
        ("unsupported", ["conflicting-settings-files"])),
}


def discover(root, declarations=(), extra_findings=()):
    """(environment, support, files read by environment reporting, ctx)."""
    ctx = core.Context(root)
    workspace = discovery_workspace.discover_workspace(ctx)
    settings, _ = discovery_modules.discover_settings(ctx, workspace)
    before = ctx.files_read
    found = environment.discover_environment(ctx, workspace, list(declarations))
    read = ctx.files_read - before
    support = environment.summarize_support(ctx.findings + list(extra_findings), settings,
                                            found)
    return found, support, read, ctx


def assert_schema_valid(case, found, support):
    case.assertEqual(profile_fragment_failures("environment", found), set())
    case.assertEqual(profile_fragment_failures("support", support), set())


class EnvironmentFixtureCase(unittest.TestCase):
    """Every row of the expected environment table, on a copy of each fixture."""

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for name in FIXTURE_NAMES:
            path = materialize(name)
            try:
                declarations, findings, _, _ = EXPECTED[name]
                cls.results[name] = discover(path, declarations, findings)
            finally:
                shutil.rmtree(path, True)

    def test_expected_environment_and_support(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, (_, _, expected, (status, reasons)) in EXPECTED.items():
            with self.subTest(name):
                found, support, _, _ = self.results[name]
                self.assertEqual(found, expected)
                self.assertEqual(support, {"status": status, "reasons": reasons})

    def test_fragments_are_schema_valid(self):
        for name, (found, support, _, _) in self.results.items():
            with self.subTest(name):
                assert_schema_valid(self, found, support)
                self.assertEqual(list(found), ["gradle", "androidGradlePlugin", "kotlin"])
                for item in found.values():
                    self.assertEqual(list(item),
                                     ["status", "value", "reason", "evidence", "support"])

    def test_only_the_wrapper_properties_are_read(self):
        for name, (found, _, read, _) in self.results.items():
            with self.subTest(name):
                self.assertEqual(read, 1 if found["gradle"]["status"] == "detected" else 0)

    def test_ksp_version_is_not_a_kotlin_declaration(self):
        kotlin = self.results["multi-kts"][0]["kotlin"]
        self.assertEqual(kotlin["value"], "2.0.21")
        self.assertNotIn(("gradle/libs.versions.toml", 20),
                         [(e["path"], e["line"]) for e in kotlin["evidence"]])

    def test_no_environment_finding_is_added(self):
        for name in ("single-kts", "multi-kts", "nested-root"):
            with self.subTest(name):
                path = materialize(name)
                self.addCleanup(shutil.rmtree, path, True)
                ctx = core.Context(path)
                workspace = discovery_workspace.discover_workspace(ctx)
                before = list(ctx.findings)
                environment.discover_environment(ctx, workspace, EXPECTED[name][0])
                self.assertEqual(ctx.findings, before)

    def test_reporting_is_deterministic(self):
        path = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, path, True)
        declarations, findings, _, _ = EXPECTED["multi-kts"]
        first = discover(path, declarations, findings)
        second = discover(path, list(reversed(declarations)), findings)
        self.assertEqual(first[:2], second[:2])

    def test_the_environment_source_is_audited(self):
        self.assertIn("discovery_environment.py", [p.name for p in discovery_sources()])


class SupportTableCase(unittest.TestCase):
    """The support levels of the table, at and around every boundary."""

    def test_boundaries(self):
        cases = {
            "gradle": {"7.6": "unsupported", "7.6.4": "unsupported", "8.0": "supported",
                       "8.14.3": "supported", "9.0": "unverified", "9.1.0": "unverified",
                       "10.0": "unverified", "abc": "unknown", "9": "unknown",
                       "": "unknown"},
            "androidGradlePlugin": {"7.4.2": "unsupported", "8.0.0": "supported",
                                    "8.5.0-alpha01": "supported", "8.13.0": "supported",
                                    "9.0.0": "unverified", "9.0.0-rc01": "unverified",
                                    "abc": "unknown"},
            "kotlin": {"1.8.22": "unsupported", "1.9.0": "supported", "1.9.24": "supported",
                       "2.0.21": "supported", "2.99.0": "supported", "3.0.0": "unverified",
                       "0.9": "unsupported", "abc": "unknown", "v2.1.0": "unknown"},
        }
        for name, levels in cases.items():
            for value, level in levels.items():
                with self.subTest(name, value=value):
                    self.assertEqual(environment.support_level(name, value), level)

    def test_malformed_selector_and_prerelease_versions(self):
        for entry, value, level in (
                ("gradle", "8.4invalid", "unknown"), ("gradle", "8.4.", "unknown"),
                ("gradle", "8.4.1.2.3", "unknown"), ("gradle", "8..4", "unknown"),
                ("gradle", "8.+", "unknown"), ("gradle", "+", "unknown"),
                ("gradle", "[8.0,9.0)", "unknown"), ("gradle", "latest.release", "unknown"),
                ("gradle", "8.4 ", "unknown"), ("gradle", "8.4\n", "unknown"),
                ("gradle", "8.4-", "unknown"), ("gradle", "8.4-rc-1", "supported"),
                ("gradle", "8.4-20230915000000+0000", "supported"),
                ("gradle", "9.0-milestone-1", "unverified"),
                ("gradle", "7.6-rc-1", "unsupported"),
                ("androidGradlePlugin", "8.5.0-SNAPSHOT", "supported"),
                ("androidGradlePlugin", "8.5.0invalid", "unknown"),
                ("kotlin", "2.0.0-Beta1", "supported"), ("kotlin", "2.0.0-", "unknown"),
                ("kotlin", "2.0.x", "unknown"), ("kotlin", "1.9.+", "unknown"),
                ("kotlin", "2.0.0.Beta1", "unknown")):
            with self.subTest(entry, value=value):
                self.assertEqual(environment.support_level(entry, value), level)

    def test_one_constant_table_covers_every_entry(self):
        self.assertEqual(sorted(environment.SUPPORT_TABLE),
                         sorted(["gradle", "androidGradlePlugin", "kotlin"]))
        for lowest, unverified in environment.SUPPORT_TABLE.values():
            self.assertLess(lowest, unverified)

    def test_declared_boundary_versions_carry_their_level(self):
        proof = ("build.gradle.kts", 2, "plugin-id")
        for agp, kotlin, levels in (("7.6.0", "1.8.22", ("unsupported", "unsupported")),
                                    ("8.0.0", "1.9.0", ("supported", "supported")),
                                    ("9.0.0", "3.0.0", ("unverified", "unverified")),
                                    ("abc", "x.y", ("unknown", "unknown"))):
            with self.subTest(agp=agp, kotlin=kotlin):
                found = environment._declared(
                    "androidGradlePlugin", [decl(AGP, agp, proof)],
                    lambda i: i in environment.ANDROID_GRADLE_PLUGIN_IDS)
                self.assertEqual((found["status"], found["value"], found["support"]),
                                 ("detected", agp, levels[0]))
                found = environment._declared(
                    "kotlin", [decl(KOTLIN_ANDROID, kotlin, proof)],
                    lambda i: i.startswith(environment.KOTLIN_ID_PREFIX))
                self.assertEqual((found["status"], found["value"], found["support"]),
                                 ("detected", kotlin, levels[1]))


class DeclarationCase(TempRootCase):
    """Plugin declarations built by hand, on a root with a settings file only."""

    def run_env(self, declarations):
        self.write("settings.gradle.kts", b'rootProject.name = "x"\n')
        found, support, _, _ = discover(self.root, declarations)
        assert_schema_valid(self, found, support)
        return found

    def test_conflicting_versions_are_ambiguous_with_evidence(self):
        found = self.run_env([
            decl(AGP, "8.5.2", plugin_id("app/build.gradle.kts", 2)),
            decl(LIB, "8.6.1", plugin_id("lib/build.gradle.kts", 2)),
            decl(KOTLIN_ANDROID, "2.0.21", plugin_id("app/build.gradle.kts", 3)),
            decl("org.jetbrains.kotlin.jvm", "1.9.24", plugin_id("lib/build.gradle.kts", 3))])
        self.assertEqual(found["androidGradlePlugin"],
                         unk("ambiguous", plugin_id("app/build.gradle.kts", 2),
                             plugin_id("lib/build.gradle.kts", 2)))
        self.assertEqual(found["kotlin"],
                         unk("ambiguous", plugin_id("app/build.gradle.kts", 3),
                             plugin_id("lib/build.gradle.kts", 3)))

    def test_every_android_gradle_plugin_id_counts(self):
        for plugin in environment.ANDROID_GRADLE_PLUGIN_IDS:
            with self.subTest(plugin):
                found = self.run_env([decl(plugin, "8.7.0", plugin_id("a/build.gradle", 1))])
                self.assertEqual(found["androidGradlePlugin"]["value"], "8.7.0")
        found = self.run_env([decl("com.android.settings", "8.7.0",
                                   plugin_id("a/build.gradle", 1)),
                              decl("kotlin-android", "2.1.0", plugin_id("a/build.gradle", 2)),
                              decl("org.jetbrains.kotlinx.kover", "0.9.0",
                                   plugin_id("a/build.gradle", 3))])
        self.assertEqual(found["androidGradlePlugin"], NONE)
        self.assertEqual(found["kotlin"], NONE)

    def test_empty_versions_are_ignored(self):
        found = self.run_env([decl(AGP, "", plugin_id("app/build.gradle", 1)),
                              decl(LIB, "8.7.3", plugin_id("build.gradle", 2))])
        self.assertEqual(found["androidGradlePlugin"],
                         det("8.7.3", "supported", plugin_id("build.gradle", 2)))
        found = self.run_env([decl(AGP, "", plugin_id("app/build.gradle", 1))])
        self.assertEqual(found["androidGradlePlugin"], NONE)

    def test_evidence_is_sorted_unique_and_cut_to_five(self):
        proof = [plugin_id("m%d/build.gradle" % n, 1) for n in range(7, 0, -1)]
        declarations = [decl(AGP, "8.7.3", p) for p in proof]
        found = self.run_env(declarations + declarations)
        evidence = found["androidGradlePlugin"]["evidence"]
        self.assertEqual([e["path"] for e in evidence],
                         ["m%d/build.gradle" % n for n in range(1, 6)])

    def test_unusable_declared_version_is_not_literal(self):
        found = self.run_env([decl(AGP, "8\x01", plugin_id("build.gradle", 1)),
                              decl(KOTLIN_ANDROID, "2" * 201, plugin_id("build.gradle", 2))])
        self.assertEqual(found["androidGradlePlugin"],
                         unk("not-literal", plugin_id("build.gradle", 1)))
        self.assertEqual(found["kotlin"], unk("not-literal", plugin_id("build.gradle", 2)))

    def test_no_gradle_root_ignores_declarations(self):
        self.write("pom.xml", b"<project/>\n")
        found, support, read, _ = discover(
            self.root, [decl(AGP, "8.7.3", plugin_id("build.gradle", 1))])
        self.assertEqual(found, NO_ROOT)
        self.assertEqual(read, 0)
        self.assertEqual(support, {"status": "unsupported",
                                   "reasons": ["unsupported-build-system"]})


class WrapperCase(TempRootCase):
    """Wrapper properties written at run time."""

    def gradle(self, text=None, data=None):
        self.write("settings.gradle.kts", b'rootProject.name = "x"\n')
        if text is not None or data is not None:
            self.write(WRAPPER, data if data is not None else text.encode("utf-8"))
        found, support, read, ctx = discover(self.root)
        assert_schema_valid(self, found, support)
        return found["gradle"], read, ctx

    def test_url_forms(self):
        cases = {
            WRAPPER_URL % "8.7": ("8.7", 1),
            "# comment\n" + WRAPPER_URL % "8.9": ("8.9", 2),
            "distributionUrl = https://services.gradle.org/distributions/gradle-8.10-all.zip\n":
                ("8.10", 1),
            "  distributionUrl:https\\://example.com/mirror/gradle-8.6-rc-1-bin.zip  \n":
                ("8.6-rc-1", 1),
            "distributionUrl https\\://example.com/gradle-9.0.0-milestone-1-all.zip\n":
                ("9.0.0-milestone-1", 1),
            WRAPPER_URL % "7.6" + WRAPPER_URL % "8.4": ("8.4", 2),
        }
        for text, (value, line) in cases.items():
            with self.subTest(text):
                found, read, _ = self.gradle(text)
                self.assertEqual(found, det(value, environment.support_level("gradle", value),
                                            (WRAPPER, line, "wrapper-distribution-url")))
                self.assertEqual(read, 1)

    def test_other_forms_are_not_literal(self):
        cases = {
            "distributionUrl=https\\://example.com/custom-distribution.zip\n": 1,
            "distributionUrl=https\\://example.com/gradle-8.7-src.zip\n": 1,
            "distributionUrl=https\\://example.com/gradle-8.7-bin.zip\\\n    .sha\n": 1,
            "distributionUrl=https\\u003a//example.com/gradle-8.7-bin.zip\n": 1,
            "distributionUrl=https\\://example.com/gradle--bin.zip\n": 1,
            "x=1\ndistributionUrl=https\\://example.com/gradle-%s-bin.zip\n" % ("8" * 201): 2,
            "distributionUrl=https\\://example.com/gradle-8.7\x01-bin.zip\n": 1,
        }
        for text, line in cases.items():
            with self.subTest(text):
                found, _, _ = self.gradle(text)
                self.assertEqual(found, unk("not-literal",
                                            (WRAPPER, line, "wrapper-distribution-url")))

    def test_absent_url_line_is_not_literal(self):
        for text in ("", "distributionBase=GRADLE_USER_HOME\n",
                     "#distributionUrl=https\\://x/gradle-8.7-bin.zip\n",
                     "!distributionUrl=https\\://x/gradle-8.7-bin.zip\n",
                     "distributionUrlx=https\\://x/gradle-8.7-bin.zip\n"):
            with self.subTest(text):
                found, read, _ = self.gradle(text)
                self.assertEqual(found, unk("not-literal"))
                self.assertEqual(read, 1)

    def test_missing_wrapper_is_file_missing(self):
        found, read, _ = self.gradle()
        self.assertEqual(found, unk("file-missing"))
        self.assertEqual(read, 0)

    def test_unreadable_wrappers_carry_the_read_reason(self):
        found, _, ctx = self.gradle(data=b"distributionUrl=gradle-8.7-bin.zip\xff\n")
        self.assertEqual(found, unk("not-utf8"))
        self.assertIn(("not-utf8", WRAPPER), [(f["code"], f["path"]) for f in ctx.findings])

    def test_wrapper_over_the_size_limit(self):
        found, read, _ = self.gradle(data=b"#" * (core.MAX_SCRIPT_BYTES + 1))
        self.assertEqual(found, unk("file-too-large"))
        self.assertEqual(read, 0)

    def test_linked_wrapper_is_never_read(self):
        target = self.write("wrapper.txt", (WRAPPER_URL % "8.7").encode("utf-8"),
                            base=self.outside)
        (self.root / "gradle" / "wrapper").mkdir(parents=True)
        try:
            (self.root / WRAPPER).symlink_to(target)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available")
        found, read, _ = self.gradle()
        self.assertEqual(found, unk("symbolic-link"))
        self.assertEqual(read, 0)

    def test_local_configuration_files_are_never_read(self):
        self.write("gradle.properties", b"org.gradle.jvmargs=-Xmx2g\n")
        self.write("local.properties", b"sdk.dir=/somewhere\n")
        self.write("settings.gradle.kts", b'rootProject.name = "x"\n')
        self.write(WRAPPER, (WRAPPER_URL % "8.7").encode("utf-8"))
        ctx = core.Context(self.root)
        workspace = discovery_workspace.discover_workspace(ctx)
        opened = []
        original = ctx.read_text

        def spy(rel, max_bytes):
            opened.append(rel)
            return original(rel, max_bytes)

        ctx.read_text = spy
        found = environment.discover_environment(
            ctx, workspace, [decl(AGP, "8.7.3", plugin_id("build.gradle", 1))])
        self.assertEqual(opened, [WRAPPER])
        self.assertEqual(found["gradle"]["value"], "8.7")
        self.assertEqual(set(found), {"gradle", "androidGradlePlugin", "kotlin"})


class SupportSummaryCase(unittest.TestCase):
    """Each rule of the support summary."""

    INVENTORY = {"moduleInventory": core.observation(
        "detected", evidence=[ev("settings.gradle.kts", 1, "settings-include")])}
    UNKNOWN_INVENTORY = {"moduleInventory": core.observation("unknown",
                                                             reason="dynamic-include")}
    SUPPORTED = env(det("8.7", "supported", url()),
                    det("8.5.2", "supported", plugin_id("build.gradle", 2)),
                    det("2.1.0", "supported", plugin_id("build.gradle", 3)))

    def summary(self, findings=(), settings=None, found=None, modules=()):
        result = environment.summarize_support(
            list(findings), settings or self.INVENTORY, found or self.SUPPORTED, modules)
        self.assertEqual(profile_fragment_failures("support", result), set())
        return result

    def test_supported_without_reasons(self):
        self.assertEqual(self.summary([finding("nested-gradle-root", "info", "a", 0),
                                       finding("build-file-missing", "warning", "b", 0)]),
                         {"status": "supported", "reasons": []})

    def test_workspace_codes_make_it_unsupported(self):
        for code in environment.WORKSPACE_CODES:
            with self.subTest(code):
                result = self.summary(
                    [finding(code, "unsupported", ".", 0),
                     finding("composite-build", "unsupported", "settings.gradle", 1)],
                    self.UNKNOWN_INVENTORY, NO_ROOT)
                self.assertEqual(result, {"status": "unsupported", "reasons": [code]})
        result = self.summary([finding("multiple-gradle-roots", "unsupported", "a/s", 0),
                               finding("multiple-gradle-roots", "unsupported", "b/s", 0),
                               finding("no-gradle-project", "unsupported", ".", 0)])
        self.assertEqual(result["reasons"], ["multiple-gradle-roots", "no-gradle-project"])

    def test_other_unsupported_findings_make_it_partial(self):
        result = self.summary([finding("kotlin-multiplatform", "unsupported", "s", 2),
                               finding("composite-build", "unsupported", "t", 5),
                               finding("composite-build", "unsupported", "t", 6),
                               finding("convention-plugin", "info", "u", 1)])
        self.assertEqual(result, {"status": "partial",
                                  "reasons": ["composite-build", "kotlin-multiplatform"]})

    @staticmethod
    def module_of_type(status, reason="", value=""):
        return {"path": ":app", "buildScript": {"type": core.observation(
            status, value, reason, [ev("app/build.gradle.kts", 1, "plugin-id")]
            if status == "detected" else [])}}

    def test_convention_plugin_module_makes_the_profile_partial(self):
        result = self.summary(
            [finding("convention-plugin", "info", "app/build.gradle.kts", 1)],
            modules=[self.module_of_type("unknown", "convention-plugin")])
        self.assertEqual(result, {"status": "partial", "reasons": ["convention-plugin"]})

    def test_other_unresolvable_module_types_make_the_profile_partial(self):
        for reason in ("unresolved-alias", "not-literal", "ambiguous"):
            with self.subTest(reason):
                result = self.summary(modules=[self.module_of_type("unknown", reason)])
                self.assertEqual(result, {"status": "partial",
                                          "reasons": ["module-type-unknown"]})

    def test_ordinary_absences_do_not_make_the_profile_partial(self):
        for module in (self.module_of_type("detected", value="android-library"),
                       self.module_of_type("not-detected", "no-type-plugin"),
                       self.module_of_type("unknown", "file-missing"),
                       self.module_of_type("unknown", "module-directory-missing")):
            with self.subTest(module["buildScript"]["type"]["reason"]):
                self.assertEqual(self.summary(modules=[module]),
                                 {"status": "supported", "reasons": []})

    def test_a_cut_or_incomplete_search_makes_the_profile_partial(self):
        result = self.summary([finding("limit-reached", "warning", "app/src", 0)])
        self.assertEqual(result, {"status": "partial", "reasons": ["discovery-limit-reached"]})
        for code in ("unreadable-directory", "unreadable-path"):
            with self.subTest(code):
                result = self.summary([finding(code, "warning", "app/src", 0)])
                self.assertEqual(result, {"status": "partial",
                                          "reasons": ["discovery-incomplete"]})

    def test_convention_plugin_project_with_supported_versions_is_partial_end_to_end(self):
        import inspect_project
        base = Path(tempfile.mkdtemp(prefix="aat-support-")).resolve()
        self.addCleanup(shutil.rmtree, base, True)
        files = {
            "settings.gradle.kts": 'include(":app")\n',
            "gradle/wrapper/gradle-wrapper.properties": WRAPPER_URL % "8.7",
            "build.gradle.kts": 'plugins {\n    id("com.android.application") version '
                                '"8.5.2" apply false\n    id("org.jetbrains.kotlin.android") '
                                'version "2.0.0" apply false\n}\n',
            "app/build.gradle.kts": 'plugins {\n    id("my.company.android")\n}\n',
        }
        for rel, text in files.items():
            path = base / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        profile = inspect_project.inspect(base)
        self.assertEqual(profile["modules"][1]["buildScript"]["type"]["reason"],
                         "convention-plugin")
        self.assertEqual(profile["environment"]["gradle"]["support"], "supported")
        self.assertEqual(profile["environment"]["androidGradlePlugin"]["support"],
                         "supported")
        self.assertEqual(profile["support"],
                         {"status": "partial", "reasons": ["convention-plugin"]})

    def test_unknown_module_inventory_makes_it_partial(self):
        self.assertEqual(self.summary(settings=self.UNKNOWN_INVENTORY),
                         {"status": "partial", "reasons": ["module-inventory-unknown"]})
        not_detected = {"moduleInventory": core.observation("not-detected",
                                                            reason="not-declared")}
        self.assertEqual(self.summary(settings=not_detected)["status"], "supported")

    def test_environment_levels_make_it_partial(self):
        for level, reason in (("unsupported", "environment-unsupported"),
                              ("unverified", "environment-unverified"),
                              ("unknown", "environment-unknown")):
            for name in ("gradle", "androidGradlePlugin", "kotlin"):
                with self.subTest(level, entry=name):
                    found = dict(self.SUPPORTED)
                    found[name] = dict(found[name], support=level)
                    self.assertEqual(self.summary(found=found),
                                     {"status": "partial", "reasons": [reason]})

    def test_reasons_are_collected_sorted_and_unique(self):
        found = env(det("9.1.0", "unverified", url()), NONE,
                    det("1.8.22", "unsupported", plugin_id("build.gradle", 3)))
        result = self.summary([finding("dynamic-module-inclusion", "unsupported", "s", 7),
                               finding("custom-project-directory", "unsupported", "s", 8)],
                              self.UNKNOWN_INVENTORY, found)
        self.assertEqual(result, {"status": "partial", "reasons": [
            "custom-project-directory", "dynamic-module-inclusion", "environment-unknown",
            "environment-unsupported", "environment-unverified",
            "module-inventory-unknown"]})


if __name__ == "__main__":
    unittest.main()
