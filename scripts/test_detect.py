#!/usr/bin/env python3
"""Tests for automatic project detection (detect_project.py, aat detect).

Usage:
    python -m unittest scripts.test_detect

Every project tree is written by the tests into a temporary directory, or
copied from scripts/fixtures/discovery/ by materialize(). No build script
runs, no process is started by detection and nothing is fetched. Standard
library only.
"""

import contextlib
import io
import json
import os
import shlex
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import detect_project  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, materialize, static_only_violations)

MARKER = "EXECUTED_MARKER"
GRADLEW = ("#!/bin/sh\n# Test tree. Detection must never run this file.\n"
           'echo executed > "$(dirname "$0")/%s"\n' % MARKER)
WRAPPER_PROPERTIES = ("distributionUrl=https\\://services.gradle.org/distributions/"
                      "gradle-8.11.1-bin.zip\n")
CATALOG = """[versions]
agp = "8.7.3"
kotlin = "2.1.0"

[plugins]
android-application = { id = "com.android.application", version.ref = "agp" }
android-library = { id = "com.android.library", version.ref = "agp" }
kotlin-android = { id = "org.jetbrains.kotlin.android", version.ref = "kotlin" }
kotlin-compose = { id = "org.jetbrains.kotlin.plugin.compose", version.ref = "kotlin" }
"""
ROOT_BUILD = """plugins {
    alias(libs.plugins.android.application) apply false
    alias(libs.plugins.android.library) apply false
    alias(libs.plugins.kotlin.android) apply false
    alias(libs.plugins.kotlin.compose) apply false
}
"""
COMPOSE_APP = """plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
    alias(libs.plugins.kotlin.compose)
}
android {
    namespace = "com.example.app"
    buildFeatures {
        compose = true
    }
}
"""
VIEWS_APP = """plugins {
    alias(libs.plugins.android.application)
    alias(libs.plugins.kotlin.android)
}
android {
    namespace = "com.example.app"
}
"""
LIBRARY = """plugins {
    alias(libs.plugins.android.library)
    alias(libs.plugins.kotlin.android)
}
android {
    namespace = "com.example.lib"
}
"""
LAYOUT = '<?xml version="1.0" encoding="utf-8"?>\n<FrameLayout />\n'
COMPOSE_SOURCE = ("package com.example.app\n\nimport androidx.compose.runtime.Composable\n\n"
                  "@Composable\nfun Screen() {}\n")
VIEWS_SOURCE = "package com.example.app\n\nclass MainActivity\n"


def settings(*modules):
    return ('rootProject.name = "sample"\n'
            + "".join('include("%s")\n' % m for m in modules))


def healthy_base(*modules):
    """Files of a Gradle root with a complete wrapper, catalog and SDK hint."""
    return {
        "settings.gradle.kts": settings(*modules),
        "build.gradle.kts": ROOT_BUILD,
        "gradle/libs.versions.toml": CATALOG,
        "gradle/wrapper/gradle-wrapper.properties": WRAPPER_PROPERTIES,
        "gradle/wrapper/gradle-wrapper.jar": "not a real jar\n",
        "gradlew": GRADLEW,
        "gradlew.bat": "@rem test tree\n",
        "local.properties": "sdk.dir=/opt/android-sdk\n",
    }


def compose_single():
    files = healthy_base(":app")
    files["app/build.gradle.kts"] = COMPOSE_APP
    files["app/src/main/kotlin/com/example/app/Screen.kt"] = COMPOSE_SOURCE
    return files


def views_single():
    files = healthy_base(":app")
    files["app/build.gradle.kts"] = VIEWS_APP
    files["app/src/main/kotlin/com/example/app/MainActivity.kt"] = VIEWS_SOURCE
    files["app/src/main/res/layout/activity_main.xml"] = LAYOUT
    return files


def hybrid_multi():
    files = healthy_base(":app", ":feature:legacy")
    files["app/build.gradle.kts"] = COMPOSE_APP
    files["app/src/main/kotlin/com/example/app/Screen.kt"] = COMPOSE_SOURCE
    files["feature/legacy/build.gradle.kts"] = LIBRARY
    files["feature/legacy/src/main/res/layout/fragment_legacy.xml"] = LAYOUT
    return files


def run_main(*args):
    """(code, stdout, stderr) of detect_project.main(args) in this process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = detect_project.main([str(a) for a in args])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def run_aat(*args):
    """(code, stdout, stderr) of aat.main(args) in this process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = aat.main([str(a) for a in args])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def tree_state(top):
    found = {}
    for current, dirs, files in os.walk(str(top)):
        for name in dirs + files:
            path = Path(current, name)
            info = path.lstat()
            found[str(path.relative_to(top))] = (info.st_mode, info.st_size, info.st_mtime_ns)
    return found


class TreeCase(unittest.TestCase):
    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp(prefix="aat-detect-")).resolve()
        self.addCleanup(shutil.rmtree, self.tmp, True)

    def tree(self, files, name="project", executable=True):
        root = self.tmp / name
        root.mkdir()
        for rel, text in files.items():
            path = root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        if executable and (root / "gradlew").is_file():
            (root / "gradlew").chmod(0o755)
        return root

    def detect(self, files, **kwargs):
        return detect_project.detect(str(self.tree(files, **kwargs)))

    def codes(self, result, severity=None):
        return {i["code"] for i in result["health"]["indicators"]
                if severity is None or i["severity"] == severity}


class ArchetypeCase(TreeCase):
    def test_empty_directory_is_greenfield(self):
        result = self.detect({})
        self.assertEqual(result["archetype"]["value"], "greenfield")
        self.assertEqual(result["archetype"]["reasons"], ["no-gradle-build"])
        self.assertEqual(result["health"], {"status": "not-applicable", "indicators": []})
        self.assertEqual(result["recommendation"]["goldenPath"], "greenfield-vibe")
        self.assertEqual(result["uiStack"]["value"], "unknown")

    def test_sources_without_gradle_are_greenfield(self):
        result = self.detect({"README.md": "# idea\n", "notes/Idea.kt": "class Idea\n"})
        self.assertEqual(result["archetype"]["value"], "greenfield")

    def test_single_module(self):
        result = self.detect(compose_single())
        self.assertEqual(result["archetype"]["value"], "brownfield_single_module")
        self.assertEqual(result["archetype"]["modules"], [":app"])
        self.assertEqual(result["archetype"]["gradleRoot"], ".")
        self.assertIn("one-subproject", result["archetype"]["reasons"])

    def test_root_project_only_is_single_module(self):
        files = healthy_base()
        files["build.gradle.kts"] = VIEWS_APP
        result = self.detect(files)
        self.assertEqual(result["archetype"]["value"], "brownfield_single_module")
        self.assertEqual(result["archetype"]["modules"], [])
        self.assertIn("no-subprojects", result["archetype"]["reasons"])

    def test_multi_module(self):
        result = self.detect(hybrid_multi())
        self.assertEqual(result["archetype"]["value"], "brownfield_multi_module")
        # The intermediate :feature directory has no build file and is not counted.
        self.assertEqual(result["archetype"]["modules"], [":app", ":feature:legacy"])
        self.assertIn("several-subprojects", result["archetype"]["reasons"])

    def test_nested_gradle_root(self):
        files = {"android/" + rel: text for rel, text in compose_single().items()}
        files["README.md"] = "# monorepo\n"
        root = self.tree(files, executable=False)
        (root / "android" / "gradlew").chmod(0o755)
        result = detect_project.detect(str(root))
        self.assertEqual(result["archetype"]["value"], "brownfield_single_module")
        self.assertEqual(result["archetype"]["gradleRoot"], "android")
        self.assertNotIn("missing-gradlew", self.codes(result))
        self.assertEqual(result["health"]["status"], "healthy")

    def test_non_gradle_build_is_unsupported(self):
        result = self.detect({"pom.xml": "<project/>\n"})
        self.assertEqual(result["archetype"]["value"], "unsupported")
        self.assertEqual(result["archetype"]["reasons"], ["unsupported-build-system"])
        self.assertEqual(result["recommendation"]["goldenPath"], "project-triage")
        self.assertEqual(result["health"]["status"], "not-applicable")

    def test_several_gradle_roots_are_unsupported(self):
        files = {"one/settings.gradle.kts": settings(), "two/settings.gradle.kts": settings()}
        result = self.detect(files)
        self.assertEqual(result["archetype"]["value"], "unsupported")
        self.assertEqual(result["archetype"]["reasons"], ["multiple-gradle-roots"])
        self.assertEqual(result["recommendation"]["goldenPath"], "project-triage")

    def test_every_discovery_fixture_has_a_known_classification(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                root = materialize(name)
                try:
                    result = detect_project.detect(str(root))
                finally:
                    shutil.rmtree(root)
                self.assertIn(result["archetype"]["value"], detect_project.ARCHETYPES)
                self.assertIn(result["uiStack"]["value"], detect_project.UI_STACKS)
                self.assertIn(result["health"]["status"], detect_project.HEALTH_STATUSES)
                self.assertIn(result["recommendation"]["goldenPath"],
                              detect_project.GOLDEN_PATHS)

    def test_fixture_archetypes(self):
        expected = {"multi-groovy": "brownfield_multi_module",
                    "multi-kts": "brownfield_multi_module",
                    "single-kts": "brownfield_single_module",
                    "nested-root": "brownfield_single_module",
                    "not-gradle": "unsupported",
                    "multiple-roots": "unsupported"}
        for name, value in expected.items():
            with self.subTest(fixture=name):
                root = materialize(name)
                try:
                    self.assertEqual(detect_project.detect(str(root))["archetype"]["value"],
                                     value)
                finally:
                    shutil.rmtree(root)


class UiStackCase(TreeCase):
    def test_compose(self):
        ui = self.detect(compose_single())["uiStack"]
        self.assertEqual(ui["value"], "compose")
        self.assertEqual((ui["composeModules"], ui["xmlModules"]), ([":app"], []))

    def test_compose_from_imports_only(self):
        files = views_single()
        del files["app/src/main/res/layout/activity_main.xml"]
        files["app/src/main/kotlin/com/example/app/Screen.kt"] = COMPOSE_SOURCE
        self.assertEqual(self.detect(files)["uiStack"]["value"], "compose")

    def test_xml_views(self):
        ui = self.detect(views_single())["uiStack"]
        self.assertEqual(ui["value"], "xml_views")
        self.assertEqual((ui["composeModules"], ui["xmlModules"]), ([], [":app"]))

    def test_hybrid_across_modules(self):
        ui = self.detect(hybrid_multi())["uiStack"]
        self.assertEqual(ui["value"], "hybrid")
        self.assertEqual(ui["composeModules"], [":app"])
        self.assertEqual(ui["xmlModules"], [":feature:legacy"])

    def test_hybrid_in_one_module(self):
        files = compose_single()
        files["app/src/main/res/layout/legacy.xml"] = LAYOUT
        self.assertEqual(self.detect(files)["uiStack"]["value"], "hybrid")

    def test_no_ui_indicator_is_unknown(self):
        files = views_single()
        del files["app/src/main/res/layout/activity_main.xml"]
        self.assertEqual(self.detect(files)["uiStack"]["value"], "unknown")

    def test_ui_skill_follows_the_stack(self):
        compose = self.detect(compose_single(), name="c")["recommendation"]["commands"]
        views = self.detect(views_single(), name="v")["recommendation"]["commands"]
        self.assertIn("aat show jetpack-compose", compose)
        self.assertNotIn("aat show android-ui-engineering", compose)
        self.assertIn("aat show android-ui-engineering", views)
        self.assertNotIn("aat show jetpack-compose", views)


class HealthCase(TreeCase):
    def test_healthy_project(self):
        result = self.detect(compose_single())
        self.assertEqual(result["health"], {"status": "healthy", "indicators": []})
        self.assertEqual(result["recommendation"]["goldenPath"], "brownfield-feature")
        self.assertEqual(result["recommendation"]["followUp"], "")

    def test_healthy_multi_module_goes_to_architecture(self):
        result = self.detect(hybrid_multi())
        self.assertEqual(result["health"]["status"], "healthy")
        self.assertEqual(result["recommendation"]["goldenPath"], "multi-module-architecture")

    def assert_broken(self, files, code, follow_up="brownfield-feature"):
        result = self.detect(files)
        self.assertIn(code, self.codes(result, "error"))
        self.assertEqual(result["health"]["status"], "broken")
        advice = result["recommendation"]
        self.assertEqual(advice["goldenPath"], "build-recovery")
        self.assertEqual(advice["followUp"], follow_up)
        self.assertIn("aat workflow-plan W08 --root . --log <failing-build-log>",
                      advice["commands"])
        return result

    def test_missing_gradlew(self):
        files = compose_single()
        del files["gradlew"]
        result = self.assert_broken(files, "missing-gradlew")
        paths = {i["code"]: i["path"] for i in result["health"]["indicators"]}
        self.assertEqual(paths["missing-gradlew"], "gradlew")

    def test_missing_wrapper_properties(self):
        files = compose_single()
        del files["gradle/wrapper/gradle-wrapper.properties"]
        self.assert_broken(files, "missing-wrapper-properties")

    def test_missing_wrapper_jar(self):
        files = compose_single()
        del files["gradle/wrapper/gradle-wrapper.jar"]
        self.assert_broken(files, "missing-wrapper-jar")

    def test_wrapper_without_a_version(self):
        files = compose_single()
        files["gradle/wrapper/gradle-wrapper.properties"] = "zipStoreBase=GRADLE_USER_HOME\n"
        result = self.detect(files)
        self.assertIn("wrapper-distribution-unknown", self.codes(result, "warning"))
        self.assertEqual(result["health"]["status"], "degraded")
        self.assertEqual(result["recommendation"]["goldenPath"], "brownfield-feature")

    @unittest.skipUnless(os.name == "posix", "executable bits are POSIX only")
    def test_gradlew_not_executable(self):
        result = self.detect(compose_single(), executable=False)
        self.assertIn("gradlew-not-executable", self.codes(result, "warning"))
        self.assertEqual(result["health"]["status"], "degraded")

    def test_missing_settings_file(self):
        files = compose_single()
        del files["settings.gradle.kts"]
        self.assert_broken(files, "missing-settings")

    def test_conflicting_settings_files(self):
        files = compose_single()
        files["settings.gradle"] = "rootProject.name = 'sample'\ninclude ':app'\n"
        self.assert_broken(files, "broken-settings")

    def test_settings_naming_a_missing_module(self):
        files = compose_single()
        files["settings.gradle.kts"] = settings(":app", ":ghost")
        self.assert_broken(files, "module-directory-missing",
                           follow_up="multi-module-architecture")

    def test_module_without_build_file(self):
        files = compose_single()
        files["settings.gradle.kts"] = settings(":app", ":empty")
        files["empty/src/main/kotlin/Orphan.kt"] = "class Orphan\n"
        self.assert_broken(files, "build-file-missing")

    def test_unresolved_catalog_alias(self):
        files = compose_single()
        files["app/build.gradle.kts"] = COMPOSE_APP.replace(
            "libs.plugins.kotlin.compose", "libs.plugins.missing")
        self.assert_broken(files, "unresolved-catalog-alias")

    def test_broken_version_catalog(self):
        files = compose_single()
        files["gradle/libs.versions.toml"] = "[versions\nbroken = \n"
        self.assert_broken(files, "broken-version-catalog")

    def test_unsupported_gradle_version(self):
        files = compose_single()
        files["gradle/wrapper/gradle-wrapper.properties"] = WRAPPER_PROPERTIES.replace(
            "8.11.1", "6.0")
        result = self.detect(files)
        self.assertIn("unsupported-gradle-version", self.codes(result, "warning"))

    def test_sdk_location_hints(self):
        files = compose_single()
        del files["local.properties"]
        result = self.detect(files, name="none")
        self.assertIn("sdk-location-not-recorded", self.codes(result, "info"))
        self.assertEqual(result["health"]["status"], "healthy")
        files["local.properties"] = "# nothing\n"
        result = self.detect(files, name="empty")
        self.assertIn("sdk-dir-not-set", self.codes(result, "info"))

    def test_sdk_dir_value_is_never_reported(self):
        files = compose_single()
        files["local.properties"] = "sdk.dir=/private/secret-sdk-place\n"
        text = json.dumps(self.detect(files))
        self.assertNotIn("secret-sdk-place", text)

    def test_linked_local_properties_is_not_followed(self):
        outside = self.tmp / "outside.properties"
        outside.write_text("sdk.dir=/x\n", encoding="utf-8")
        files = compose_single()
        del files["local.properties"]
        root = self.tree(files)
        try:
            (root / "local.properties").symlink_to(outside)
        except (OSError, NotImplementedError):
            self.skipTest("symbolic links are not available")
        result = detect_project.detect(str(root))
        self.assertIn("sdk-location-not-recorded", self.codes(result, "info"))

    def test_indicators_are_sorted_by_severity(self):
        files = compose_single()
        for rel in ("gradlew", "gradlew.bat", "local.properties"):
            del files[rel]
        indicators = self.detect(files)["health"]["indicators"]
        ranks = [detect_project.SEVERITIES.index(i["severity"]) for i in indicators]
        self.assertEqual(ranks, sorted(ranks))
        self.assertEqual(len({(i["code"], i["path"]) for i in indicators}), len(indicators))


class SafetyCase(TreeCase):
    def test_nothing_is_run_or_written(self):
        files = compose_single()
        files["app/build.gradle.kts"] += ('\nRuntime.getRuntime().exec("touch %s")\n' % MARKER)
        root = self.tree(files)
        before = tree_state(root)
        with mock.patch("subprocess.Popen", side_effect=AssertionError("process started")), \
                mock.patch("os.system", side_effect=AssertionError("process started")), \
                mock.patch("socket.socket", side_effect=AssertionError("network opened")):
            for fmt in detect_project.FORMATS:
                code, _, err = run_main("--root", root, "--format", fmt)
                self.assertEqual((code, err), (0, ""))
        self.assertEqual(tree_state(root), before)
        self.assertFalse((root / MARKER).exists())
        self.assertFalse((root / "app" / MARKER).exists())

    def test_source_is_static_only(self):
        source = (SCRIPTS / "detect_project.py").read_text(encoding="utf-8")
        self.assertEqual(static_only_violations(source.replace(
            "import inspect_project", "import discovery_inspect_project")), [])

    def test_module_respects_its_boundary(self):
        source = (SCRIPTS / "detect_project.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.classify("detect_project"), "android")
        self.assertEqual(boundaries.check_module("detect_project", source), [])

    def test_output_has_no_absolute_path(self):
        root = self.tree(compose_single())
        for fmt in detect_project.FORMATS:
            _, out, _ = run_main("--root", root, "--format", fmt)
            self.assertNotIn(str(self.tmp), out)
            self.assertNotIn(str(Path.home()), out)

    def test_output_is_deterministic(self):
        root = self.tree(hybrid_multi())
        first = run_main("--root", root, "--format", "json")
        second = run_main("--root", root, "--format", "json")
        self.assertEqual(first, second)


class RecommendationCase(TreeCase):
    def test_every_suggested_command_parses(self):
        parser = aat.build_parser()
        trees = {"greenfield": {}, "single": compose_single(), "views": views_single(),
                 "multi": hybrid_multi(), "unsupported": {"pom.xml": "<project/>\n"}}
        broken = compose_single()
        del broken["gradlew"]
        trees["broken"] = broken
        seen = set()
        for name, files in trees.items():
            advice = self.detect(files, name=name)["recommendation"]
            seen.add(advice["goldenPath"])
            self.assertTrue(advice["summary"])
            self.assertTrue(advice["commands"])
            for command in advice["commands"]:
                with self.subTest(command=command):
                    words = shlex.split(command)
                    self.assertEqual(words[0], "aat")
                    with contextlib.redirect_stderr(io.StringIO()):
                        parsed = parser.parse_args(words[1:])
                    self.assertTrue(callable(parsed.handler))
        self.assertEqual(seen, set(detect_project.GOLDEN_PATHS))

    def test_shown_capabilities_exist(self):
        names = set()
        for path in detect_project.GOLDEN_PATHS:
            for ui in detect_project.UI_STACKS:
                names |= {c.split()[-1] for c in detect_project._commands(path, ui)
                          if c.startswith("aat show ")}
        for name in sorted(names):
            with self.subTest(name=name):
                code, out, _ = run_aat("show", name)
                self.assertEqual(code, 0)
                self.assertTrue(out)

    def test_greenfield_commands(self):
        commands = self.detect({})["recommendation"]["commands"]
        self.assertIn('aat vibe preview --project-root . --prompt "<product prompt>"', commands)
        self.assertTrue(any(c.startswith("aat vibe start ") for c in commands))

    def test_existing_projects_preview_in_existing_mode(self):
        for name, files in (("single", compose_single()), ("multi", hybrid_multi())):
            commands = self.detect(files, name=name)["recommendation"]["commands"]
            previews = [c for c in commands if c.startswith("aat vibe preview")]
            self.assertEqual(len(previews), 1)
            self.assertIn("--mode existing", previews[0])


class CliCase(TreeCase):
    def test_json_output(self):
        root = self.tree(hybrid_multi())
        code, out, err = run_main("--root", root, "--format", "json")
        self.assertEqual((code, err), (0, ""))
        document = json.loads(out)
        self.assertEqual(document["schemaVersion"], 1)
        self.assertEqual(document["tool"], "aat detect")
        self.assertEqual(document["detection"], {"mode": "static",
                                                 "buildScriptsExecuted": False,
                                                 "networkCalls": 0})
        self.assertEqual(set(document), {"schemaVersion", "tool", "detection", "support",
                                         "archetype", "uiStack", "health", "recommendation"})
        self.assertEqual(document["archetype"]["value"], "brownfield_multi_module")
        self.assertEqual(document["uiStack"]["value"], "hybrid")
        self.assertTrue(out.isascii())
        self.assertEqual(out, json.dumps(document, indent=2, sort_keys=True) + "\n")

    def test_text_output(self):
        files = views_single()
        del files["gradlew"]
        root = self.tree(files)
        code, out, err = run_main("--root", root)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("archetype: brownfield_single_module", out)
        self.assertIn("ui stack: xml_views", out)
        self.assertIn("build health: broken", out)
        self.assertIn("error missing-gradlew at gradlew", out)
        self.assertIn("golden path: build-recovery", out)
        self.assertIn("then: brownfield-feature", out)
        self.assertIn("  aat workflow-plan W08 --root . --log <failing-build-log>", out)
        self.assertNotIn("\x1b", out)

    def test_greenfield_text_output(self):
        code, out, _ = run_main("--root", self.tree({}))
        self.assertEqual(code, 0)
        self.assertIn("archetype: greenfield (no-gradle-build)", out)
        self.assertIn("build health: not-applicable", out)
        self.assertIn("golden path: greenfield-vibe", out)

    def test_aat_detect_prints_the_same_bytes(self):
        root = self.tree(compose_single())
        for fmt in detect_project.FORMATS:
            with self.subTest(format=fmt):
                self.assertEqual(run_aat("detect", "--root", root, "--format", fmt),
                                 run_main("--root", root, "--format", fmt))

    def test_aat_detect_subprocess(self):
        root = self.tree(compose_single())
        done = subprocess.run(
            [sys.executable, str(SCRIPTS / "aat.py"), "detect", "--root", str(root),
             "--format", "json"], capture_output=True, check=False, timeout=120)
        self.assertEqual((done.returncode, done.stderr), (0, b""))
        self.assertEqual(json.loads(done.stdout)["recommendation"]["goldenPath"],
                         "brownfield-feature")

    def test_bad_roots(self):
        regular = self.tmp / "file"
        regular.write_text("x", encoding="utf-8")
        for root, text in ((self.tmp / "absent", "does not exist"),
                           (regular, "not a directory")):
            with self.subTest(root=str(root)):
                code, out, err = run_main("--root", root)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(text, err)
                self.assertNotIn(str(self.tmp), err)
                code, out, err = run_aat("detect", "--root", root)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(text, err)

    def test_usage_errors(self):
        root = self.tree({})
        for args, text in (([], "required: --root"),
                           (["--root", root, "--format", "xml"], "invalid --format value"),
                           (["--root", root, "--bogus"], "unknown option")):
            with self.subTest(args=args):
                code, out, err = run_main(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertIn("detect_project: usage error", err)
                self.assertIn(text, err)

    def test_internal_error_names_the_class_only(self):
        root = self.tree({})
        with mock.patch.object(detect_project, "detect",
                               side_effect=RuntimeError(str(self.tmp))):
            code, out, err = run_main("--root", root)
        self.assertEqual((code, out), (3, ""))
        self.assertIn("internal error (RuntimeError)", err)
        self.assertNotIn(str(self.tmp), err)

    def test_help_mentions_detect(self):
        code, out, _ = run_aat("--help")
        self.assertEqual(code, 0)
        self.assertIn("aat detect --root PATH [--format text|json]", out)


class DocumentationCase(unittest.TestCase):
    def test_cli_doc_lists_detect(self):
        text = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        self.assertIn("`aat detect --root PATH [--format text\\|json]`", text)
        self.assertIn("## detect", text)
        for value in (detect_project.ARCHETYPES + detect_project.UI_STACKS
                      + detect_project.GOLDEN_PATHS):
            self.assertIn("`%s`" % value, text)


if __name__ == "__main__":
    unittest.main()
