#!/usr/bin/env python3
"""Tests for module discovery and the text helpers of the discovery core.

Usage:
    python -m unittest scripts.test_discovery_modules

Fixture trees are copied with materialize() from test_discovery_workspace;
discovery never runs on the stored trees. Settings files for edge cases are
written to temporary directories at run time. No process is started, no
build script is evaluated and nothing is fetched. Standard library only.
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
import discovery_workspace  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, TempRootCase, discovery_sources, file_open_calls, materialize)
from test_schemas import profile_fragment_failures  # noqa: E402

MODULE_KEYS = ["path", "directory", "declaredIn", "buildFile"]
KTS = "settings.gradle.kts"
GROOVY = "settings.gradle"


def ev(path, line, rule):
    return core.evidence(path, line, rule)


def inc(path, *lines):
    return [ev(path, line, "settings-include") for line in lines]


def det(value, *proof):
    return core.observation("detected", value, evidence=list(proof))


def nd(reason):
    return core.observation("not-detected", reason=reason)


def unk(reason, *proof):
    return core.observation("unknown", reason=reason, evidence=list(proof))


def build(path):
    return det(path, ev(path, 0, "build-file"))


def module(path, directory, declared, build_file):
    return {"path": path, "directory": directory, "declaredIn": declared,
            "buildFile": build_file}


def settings(name, inventory):
    return {"projectName": name, "moduleInventory": inventory}


def named(path, line, value):
    return det(value, ev(path, line, "root-project-name"))


def inventory(path, *lines):
    return det("", *inc(path, *lines))


NOT_PRESENT = nd("not-present")
NO_ROOT = unk("no-gradle-root")

EXPECTED = {
    "single-kts": (
        settings(named(KTS, 15, "sample"), inventory(KTS, 16)),
        [module(":", ".", [], build("build.gradle.kts")),
         module(":app", "app", inc(KTS, 16), build("app/build.gradle.kts"))],
        []),
    "multi-groovy": (
        settings(named(GROOVY, 8, "groovy-sample"), inventory(GROOVY, 9, 10)),
        [module(":", ".", [], build("build.gradle")),
         module(":app", "app", inc(GROOVY, 9), build("app/build.gradle")),
         module(":core:data", "core/data", inc(GROOVY, 10), build("core/data/build.gradle")),
         module(":feature:home", "feature/home", inc(GROOVY, 10),
                build("feature/home/build.gradle"))],
        []),
    "multi-kts": (
        settings(named(KTS, 9, "kts-sample"), inventory(KTS, 11, 12, 13, 15)),
        [module(":", ".", [], build("build.gradle.kts")),
         module(":app", "app", inc(KTS, 11), build("app/build.gradle.kts")),
         module(":core:network", "core/network", inc(KTS, 12),
                build("core/network/build.gradle.kts")),
         module(":core:storage", "core/storage", inc(KTS, 13),
                build("core/storage/build.gradle.kts")),
         module(":legacy", "modules/legacy",
                inc(KTS, 15) + [ev(KTS, 16, "project-dir-override")],
                build("modules/legacy/build.gradle"))],
        [("included-plugin-build", "info", KTS, 2)]),
    "no-settings": (
        settings(unk("file-missing"), unk("file-missing")),
        [module(":", ".", [], build("build.gradle.kts"))],
        []),
    "missing-files": (
        settings(named(KTS, 1, "missing"), inventory(KTS, 2, 3, 4)),
        [module(":", ".", [], NOT_PRESENT),
         module(":app", "app", inc(KTS, 2), build("app/build.gradle.kts")),
         module(":ghost", "ghost", inc(KTS, 3), unk("module-directory-missing")),
         module(":nobuild", "nobuild", inc(KTS, 4), NOT_PRESENT)],
        [("build-file-missing", "warning", "nobuild", 0),
         ("module-directory-missing", "warning", KTS, 3)]),
    "not-gradle": (settings(NO_ROOT, NO_ROOT), [], []),
    "multiple-roots": (settings(NO_ROOT, NO_ROOT), [], []),
    "nested-root": (
        settings(named("android/" + KTS, 1, "nested"), inventory("android/" + KTS, 2)),
        [module(":", "android", [], build("android/build.gradle.kts")),
         module(":app", "android/app", inc("android/" + KTS, 2),
                build("android/app/build.gradle.kts"))],
        []),
    "unsupported-structure": (
        settings(named(KTS, 1, "odd"), unk("dynamic-include")),
        [module(":", ".", [], NOT_PRESENT),
         module(":app", "", inc(KTS, 2), unk("not-literal")),
         module(":both", "both", inc(KTS, 4),
                unk("ambiguous", ev("both/build.gradle", 0, "build-file"),
                    ev("both/build.gradle.kts", 0, "build-file"))),
         module(":shared", "shared", inc(KTS, 3), build("shared/build.gradle.kts"))],
        [("conflicting-build-files", "warning", "both", 0),
         ("composite-build", "unsupported", KTS, 5),
         ("dynamic-module-inclusion", "unsupported", KTS, 7),
         ("custom-project-directory", "unsupported", KTS, 8)]),
    "conflicting-settings": (
        settings(unk("ambiguous"), unk("ambiguous")),
        [module(":", ".", [], NOT_PRESENT)],
        []),
}


def codes(findings):
    return [(f["code"], f["severity"], f["path"], f["line"])
            for f in core.sorted_findings(findings)]


def discover(root):
    """(settings, modules, findings added by module discovery, ctx)."""
    ctx = core.Context(root)
    workspace = discovery_workspace.discover_workspace(ctx)
    before = len(ctx.findings)
    found_settings, modules = discovery_modules.discover_settings(ctx, workspace)
    return found_settings, modules, ctx.findings[before:], ctx


class TextHelperCase(unittest.TestCase):
    """strip_comments, string_literal, find_blocks and line_of."""

    def test_strip_comments_keeps_offsets_lines_and_strings(self):
        text = ('a = "http://x" // tail\n'
                "/* one\ntwo */ b = '/* kept */'\n"
                'c = """raw // kept\n/* kept */"""\n'
                "d // \"quote in a comment\n"
                "e = '\"' // after a char\n")
        result = core.strip_comments(text)
        self.assertEqual(len(result), len(text))
        self.assertEqual(result.count("\n"), text.count("\n"))
        self.assertEqual(result.splitlines(), [
            'a = "http://x"        ',
            "      ",
            "       b = '/* kept */'",
            'c = """raw // kept',
            '/* kept */"""',
            "d                       ",
            "e = '\"'" + " " * 16,
        ])

    def test_strip_comments_blanks_nested_block_comments_whole(self):
        text = "a /* x /* y */ include(\":g\") */ b\n/* /* */ */ c\n"
        result = core.strip_comments(text)
        self.assertEqual(len(result), len(text))
        self.assertEqual(result.split(), ["a", "b", "c"])
        self.assertEqual(core.strip_comments("a /* x /* y */ b"), "a " + " " * 14)

    def test_strip_comments_unterminated_forms(self):
        self.assertEqual(core.strip_comments("a /* open\nb"), "a        \n ")
        self.assertEqual(core.strip_comments('a = "open // x\nb // c'), 'a = "open // x\nb     ')
        self.assertEqual(core.strip_comments("x = '''open // y\nz"), "x = '''open // y\nz")
        self.assertEqual(core.strip_comments(""), "")

    def test_string_spans_and_mask(self):
        text = 'f("a", \'b\') // "c"\ng("""d\ne""")'
        self.assertEqual(core.string_spans(text), [(2, 5), (7, 10), (21, 30)])
        masked = core.mask_strings(text)
        self.assertEqual(len(masked), len(text))
        self.assertEqual(masked, 'f(   ,    ) // "c"\ng(' + " " * 9 + ")")

    def test_string_literal(self):
        cases = {
            '"a"': "a", "'b'": "b", '"""c"""': "c", "'''d'''": "d", '  ":app"  ': ":app",
            '""': "", '"a\\"b"': 'a"b', "'a\\'b'": "a'b", '"a\\\\b"': "a\\b",
            '"""x\ny"""': "x\ny", '"""a\\q"""': "a\\q",
        }
        for token, expected in cases.items():
            with self.subTest(token):
                self.assertEqual(core.string_literal(token), expected)
        for token in ('":$it"', '"${x}"', "'a$b'", '"a" + "b"', "x", '"open', '"a\\qb"',
                      "listOf(\"a\")", "", '"a\nb"', '"""a$b"""'):
            with self.subTest(token):
                self.assertIsNone(core.string_literal(token))

    def test_find_blocks(self):
        text = ("a {\n  b { c }\n}\n"
                "xa { }\n"
                "a(1) { }\n"
                'a { s = "}" ; t = \'{\' }\n'
                "a { never closed")
        blocks = core.find_blocks(text, "a")
        self.assertEqual(len(blocks), 3)
        self.assertEqual(text[blocks[0][0]:blocks[0][1] + 1], "{\n  b { c }\n}")
        self.assertEqual(text[blocks[1][0]:blocks[1][1] + 1], "{ s = \"}\" ; t = '{' }")
        self.assertEqual(blocks[2], (text.rindex("{"), len(text)))
        self.assertEqual(core.find_blocks(text, "b"), [(text.index("{", 4), text.index("}"))])
        self.assertEqual(core.find_blocks('s = "a { }"', "a"), [])
        self.assertEqual(core.find_blocks("", "a"), [])

    def test_line_of(self):
        text = "one\ntwo\nthree"
        self.assertEqual([core.line_of(text, o) for o in (0, 3, 4, 8, len(text))],
                         [1, 1, 2, 3, 3])


class ModuleFixtureCase(unittest.TestCase):
    """Every row of the expected module table, on a copy of each fixture."""

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for name in FIXTURE_NAMES:
            path = materialize(name)
            try:
                cls.results[name] = discover(path)
            finally:
                shutil.rmtree(path, True)

    def test_expected_settings_modules_and_findings(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, (expected_settings, modules, findings) in EXPECTED.items():
            with self.subTest(name):
                actual_settings, actual_modules, actual_findings, _ = self.results[name]
                self.assertEqual(actual_settings, expected_settings)
                self.assertEqual(actual_modules, modules)
                self.assertEqual(codes(actual_findings), codes([
                    core.finding(code, severity, path, line, "m")
                    for code, severity, path, line in findings]))

    def test_every_module_carries_its_declaring_lines(self):
        for name, (_, modules, _, _) in self.results.items():
            for item in modules:
                with self.subTest(name, module=item["path"]):
                    if item["path"] == ":":
                        self.assertEqual(item["declaredIn"], [])
                    else:
                        self.assertTrue(item["declaredIn"])
                        self.assertTrue(all(e["line"] > 0 for e in item["declaredIn"]))

    def test_commented_include_is_ignored(self):
        paths = [m["path"] for m in self.results["single-kts"][1]]
        self.assertNotIn(":ignored", paths)

    def test_only_the_settings_file_is_read(self):
        for name, (found_settings, _, _, ctx) in self.results.items():
            with self.subTest(name):
                read = 1 if found_settings["projectName"]["status"] == "detected" else 0
                self.assertEqual(ctx.files_read, read)

    def test_fragments_and_findings_are_schema_valid(self):
        for name, (found_settings, modules, findings, _) in self.results.items():
            with self.subTest(name):
                self.assertEqual(profile_fragment_failures("settings", found_settings), set())
                for item in modules:
                    self.assertEqual(list(item), MODULE_KEYS)
                    self.assertEqual(
                        profile_fragment_failures("module", item, keys=MODULE_KEYS), set())
                for item in findings:
                    self.assertEqual(profile_fragment_failures("finding", item), set())

    def test_modules_sorted_unique_with_relative_directories(self):
        for name, (_, modules, _, _) in self.results.items():
            paths = [m["path"] for m in modules]
            self.assertEqual(paths, sorted(set(paths)), name)
            for item in modules:
                self.assertFalse(item["directory"].startswith("/"))
                self.assertNotIn("..", item["directory"].split("/"))

    def test_discovery_is_deterministic(self):
        path = materialize("unsupported-structure")
        self.addCleanup(shutil.rmtree, path, True)
        first, second = discover(path), discover(path)
        self.assertEqual(first[:3], second[:3])

    def test_the_module_discovery_source_is_audited(self):
        self.assertIn("discovery_modules.py", [p.name for p in discovery_sources()])


class ModuleDirectoryResolutionCase(TempRootCase):
    """Module directories are resolved from the Gradle root, level by level."""

    def directories(self, settings, name=KTS, base=""):
        self.write(base + name, settings.encode("utf-8"))
        found_settings, modules, findings, _ = discover(self.root)
        return {m["path"]: m for m in modules}, found_settings, codes(findings)

    def test_explicit_directory_in_a_nested_gradle_root_is_below_that_root(self):
        self.write("custom/build.gradle.kts", b'plugins { id("java") }\n')
        self.write("nested/custom/build.gradle.kts",
                   b'plugins { id("com.android.library") }\n')
        modules, _, _ = self.directories(
            'include(":app")\nproject(":app").projectDir = file("custom")\n',
            base="nested/")
        self.assertEqual(modules[":app"]["directory"], "nested/custom")
        self.assertEqual(modules[":app"]["buildFile"]["value"],
                         "nested/custom/build.gradle.kts")

    def test_child_of_an_overridden_parent_is_below_the_parent_directory(self):
        self.write("custom/child/build.gradle.kts")
        self.write("parent/child/build.gradle.kts")
        modules, _, _ = self.directories(
            'include(":parent:child")\nproject(":parent").projectDir = file("custom")\n')
        self.assertEqual(modules[":parent"]["directory"], "custom")
        self.assertEqual(modules[":parent:child"]["directory"], "custom/child")
        self.assertEqual(modules[":parent:child"]["buildFile"]["value"],
                         "custom/child/build.gradle.kts")

    def test_explicit_child_directory_wins_over_the_parent_override(self):
        self.write("elsewhere/build.gradle.kts")
        modules, _, _ = self.directories(
            'include(":parent:child")\nproject(":parent").projectDir = file("custom")\n'
            'project(":parent:child").projectDir = file("elsewhere")\n')
        self.assertEqual(modules[":parent"]["directory"], "custom")
        self.assertEqual(modules[":parent:child"]["directory"], "elsewhere")

    def test_overridden_parent_below_a_nested_root_gives_a_nested_child_directory(self):
        modules, _, _ = self.directories(
            'include(":a:b:c")\nproject(":a:b").projectDir = file("x/y")\n', base="n/")
        self.assertNotIn(":a", modules)  # a folder with no build file
        self.assertEqual(modules[":a:b"]["directory"], "n/x/y")
        self.assertEqual(modules[":a:b:c"]["directory"], "n/x/y/c")

    def test_unsupported_parent_mapping_makes_the_child_directory_unknown(self):
        self.write("parent/child/build.gradle.kts")
        for mapping in ('project(":parent").projectDir = File(rootDir, "custom")',
                        'project(":parent").projectDir = file("/abs")',
                        'project(":parent").projectDir = file("../outside")'):
            with self.subTest(mapping=mapping):
                modules, _, found = self.directories(
                    'include(":parent:child")\n%s\n' % mapping)
                self.assertEqual(modules[":parent"]["directory"], "")
                self.assertEqual(modules[":parent:child"]["directory"], "")
                self.assertEqual(modules[":parent:child"]["buildFile"],
                                 core.observation("unknown", reason="not-literal"))
                self.assertIn(("custom-project-directory", "unsupported", KTS, 2), found)

    def test_unrelated_modules_keep_their_default_directories(self):
        self.write("other/build.gradle.kts")
        modules, _, _ = self.directories(
            'include(":parent:child", ":other")\n'
            'project(":parent").projectDir = file("custom")\n')
        self.assertEqual(modules[":other"]["directory"], "other")


class ConditionalInclusionCase(TempRootCase):
    """An include that may not run is not a detected module."""

    def settings(self, text):
        self.write(KTS, text.encode("utf-8"))
        found_settings, modules, findings, _ = discover(self.root)
        return found_settings, [m["path"] for m in modules], [
            f for f in codes(findings)
            if f[0] not in ("module-directory-missing", "build-file-missing")]

    def test_include_inside_an_if_block_is_not_reported_as_a_module(self):
        found, paths, findings = self.settings(
            'include(":app")\nif (false) {\n    include(":ghost")\n}\n')
        self.assertEqual(paths, [":", ":app"])
        self.assertEqual(found["moduleInventory"], unk("conditional-include"))
        self.assertEqual(findings, [("conditional-module-inclusion", "unsupported", KTS, 3)])

    def test_include_after_a_condition_without_braces_is_not_reported(self):
        for text in ('if (flag) include(":ghost")\n',
                     'if (flag)\n    include(":ghost")\n',
                     'if (a) include(":a") else include(":ghost")\n',
                     'while (flag) include(":ghost")\n',
                     'for (x in list) include(":ghost")\n',
                     'flag && include(":ghost")\n'):
            with self.subTest(text=text):
                found, paths, findings = self.settings(text)
                self.assertNotIn(":ghost", paths)
                self.assertEqual(found["moduleInventory"], unk("conditional-include"))
                self.assertIn("conditional-module-inclusion", [f[0] for f in findings])

    def test_include_in_a_function_or_callback_block_is_not_reported(self):
        for text in ('fun add() {\n    include(":ghost")\n}\nadd()\n',
                     'gradle.settingsEvaluated {\n    include(":ghost")\n}\n',
                     'try {\n    include(":ghost")\n} catch (e: Exception) {}\n'):
            with self.subTest(text=text):
                found, paths, _ = self.settings(text)
                self.assertNotIn(":ghost", paths)
                self.assertEqual(found["moduleInventory"]["status"], "unknown")

    def test_include_inside_a_nested_block_comment_is_not_reported(self):
        found, paths, findings = self.settings(
            'include(":app")\n/*\n    /* Nested comment */\n    include(":ghost")\n*/\n')
        self.assertEqual(paths, [":", ":app"])
        self.assertEqual(found["moduleInventory"]["status"], "detected")
        self.assertEqual(findings, [])

    def test_text_after_a_nested_comment_is_still_read(self):
        _, paths, _ = self.settings('/* a /* b */ c */ include(":app")\n')
        self.assertEqual(paths, [":", ":app"])

    def test_top_level_statements_after_a_closed_block_are_still_read(self):
        found, paths, findings = self.settings(
            'pluginManagement {\n    repositories { google() }\n}\n'
            'include(":a")\nif (x) {\n}\ninclude(":b")\n')
        self.assertEqual(paths, [":", ":a", ":b"])
        self.assertEqual(found["moduleInventory"]["status"], "detected")
        self.assertEqual(findings, [])

    def test_conditional_project_directory_is_not_used(self):
        self.write("custom/build.gradle.kts")
        self.write("app/build.gradle.kts")
        found, paths, findings = self.settings(
            'include(":app")\nif (flag) {\n    project(":app").projectDir = file("custom")\n}\n')
        self.assertEqual(paths, [":", ":app"])
        self.assertIn(("conditional-project-directory", "unsupported", KTS, 3), findings)
        self.write("x", b"")
        _, modules, _, _ = discover(self.root)
        by_path = {m["path"]: m for m in modules}
        self.assertEqual(by_path[":app"]["directory"], "")
        self.assertEqual(by_path[":app"]["buildFile"]["status"], "unknown")


class SettingsRuntimeCase(TempRootCase):
    """Settings files written at run time."""

    def run_settings(self, text, name=KTS, dirs=()):
        self.write(name, text.encode("utf-8"))
        for directory in dirs:
            (self.root / directory).mkdir(parents=True, exist_ok=True)
        found_settings, modules, findings, ctx = discover(self.root)
        self.assertEqual(profile_fragment_failures("settings", found_settings), set())
        for item in modules:
            self.assertEqual(profile_fragment_failures("module", item, keys=MODULE_KEYS),
                             set())
        return found_settings, {m["path"]: m for m in modules}, codes(findings), ctx

    def test_groovy_include_continued_after_a_trailing_comma(self):
        found, modules, findings, _ = self.run_settings(
            "include ':a',\n        ':b'\ninclude ':c' ; include ':d'\ninclude ':e'\n"
            "    ':not-continued'\n", GROOVY, dirs=("a", "b", "c", "d", "e"))
        self.assertEqual(sorted(modules), [":", ":a", ":b", ":c", ":d", ":e"])
        self.assertEqual(modules[":b"]["declaredIn"], inc(GROOVY, 2))
        self.assertEqual(modules[":d"]["declaredIn"], inc(GROOVY, 3))
        self.assertEqual(found["moduleInventory"], inventory(GROOVY, 1, 2, 3, 4))
        self.assertEqual(found["projectName"], nd("not-declared"))
        self.assertEqual(findings, [("build-file-missing", "warning", d, 0)
                                    for d in ("a", "b", "c", "d", "e")])

    def test_groovy_call_with_parentheses_and_nested_paths(self):
        found, modules, _, _ = self.run_settings(
            "rootProject.name = 'g'\ninclude(':x:y:z', 'w')\n", GROOVY)
        self.assertEqual(sorted(modules), [":", ":w", ":x:y:z"])
        self.assertEqual(modules[":x:y:z"]["directory"], "x/y/z")
        self.assertEqual(found["projectName"], named(GROOVY, 1, "g"))

    def test_parent_folders_without_a_build_file_are_not_modules(self):
        # Issue #103: a six-module build was reported with nine modules,
        # counting :core and :feature, which are only folders.
        included = (":app", ":core:domain", ":core:data", ":feature:focus",
                    ":feature:garden", ":feature:history")
        for path in included:
            self.write(path[1:].replace(":", "/") + "/build.gradle.kts")
        found, modules, findings, _ = self.run_settings(
            "include(%s)\n" % ", ".join('"%s"' % p for p in included))
        self.assertEqual(sorted(modules), sorted((":",) + included))
        self.assertEqual(found["moduleInventory"]["status"], "detected")
        self.assertEqual(findings, [])

    def test_parent_folder_with_a_build_file_is_kept(self):
        self.write("core/build.gradle.kts")
        self.write("core/data/build.gradle.kts")
        self.write("feature/home/build.gradle.kts")
        _, modules, _, _ = self.run_settings('include(":core:data", ":feature:home")\n')
        self.assertEqual(sorted(modules), [":", ":core", ":core:data", ":feature:home"])
        self.assertEqual(modules[":core"]["buildFile"]["value"], "core/build.gradle.kts")

    def test_comments_and_strings_never_include(self):
        found, modules, findings, _ = self.run_settings(
            '/* include(":block")\ninclude(":block2") */\n'
            '// include(":line")\n'
            'println("include(\\":text\\")")\n'
            'val s = """\ninclude(":raw")\n"""\n'
            'include(":real") // include(":tail")\n', dirs=("real",))
        self.assertEqual(sorted(modules), [":", ":real"])
        self.assertEqual(modules[":real"]["declaredIn"], inc(KTS, 8))
        self.assertEqual(found["moduleInventory"], inventory(KTS, 8))

    def test_project_name_rules(self):
        cases = {
            'rootProject.name = "a$b"\n': unk("not-literal"),
            "rootProject.name = computeName()\n": unk("not-literal"),
            'rootProject.name = "%s"\n' % ("x" * 201): unk("not-literal"),
            'rootProject.name = "ok";\n': named(KTS, 1, "ok"),
            'println("rootProject.name = \\"no\\"")\n': nd("not-declared"),
            "": nd("not-declared"),
        }
        for text, expected in cases.items():
            with self.subTest(text[:40]):
                self.assertEqual(self.run_settings(text)[0]["projectName"], expected)

    def test_settings_without_include_proves_an_empty_inventory(self):
        found, modules, _, _ = self.run_settings('rootProject.name = "solo"\n')
        self.assertEqual(found["moduleInventory"], det("", ev(KTS, 0, "settings-file")))
        self.assertEqual(sorted(modules), [":"])

    def test_dynamic_and_unusable_include_arguments(self):
        found, modules, findings, _ = self.run_settings(
            'include(":ok", name, ":$v", "a/b", ":", "..", listOf(":x"))\n', dirs=("ok",))
        self.assertEqual(sorted(modules), [":", ":ok"])
        self.assertEqual(found["moduleInventory"], unk("dynamic-include"))
        self.assertEqual(findings, [("build-file-missing", "warning", "ok", 0),
                                    ("dynamic-module-inclusion", "unsupported", KTS, 1)])

    def test_dynamic_argument_lines(self):
        _, _, findings, _ = self.run_settings('include(\n    ":a",\n    other,\n)\n',
                                              dirs=("a",))
        self.assertEqual(findings, [("build-file-missing", "warning", "a", 0),
                                    ("dynamic-module-inclusion", "unsupported", KTS, 3)])

    def test_included_builds(self):
        _, modules, findings, _ = self.run_settings(
            'pluginManagement {\n    includeBuild("conventions")\n}\n'
            'includeBuild("../other")\n'
            "includeFlat(\"sibling\")\n")
        self.assertEqual(sorted(modules), [":"])
        self.assertEqual(findings, [("included-plugin-build", "info", KTS, 2),
                                    ("composite-build", "unsupported", KTS, 4),
                                    ("composite-build", "unsupported", KTS, 5)])

    def test_project_directory_overrides(self):
        self.write("mods/a/build.gradle.kts")
        found, modules, findings, _ = self.run_settings(
            'include(":a", ":b", ":c", ":d")\n'
            'project(":a").projectDir = file("./mods/../mods/a")\n'
            'project(":b").projectDir = file("/abs/b")\n'
            'project(":c").projectDir = file("../outside")\n'
            "project(':d').projectDir = new File(settingsDir, 'd')\n"
            "rootProject.projectDir = file(\"x\")\n")
        self.assertEqual(modules[":a"]["directory"], "mods/a")
        self.assertEqual(modules[":a"]["declaredIn"],
                         inc(KTS, 1) + [ev(KTS, 2, "project-dir-override")])
        self.assertEqual(modules[":a"]["buildFile"], build("mods/a/build.gradle.kts"))
        for path in (":b", ":c", ":d"):
            self.assertEqual(modules[path]["directory"], "")
            self.assertEqual(modules[path]["buildFile"], unk("not-literal"))
        self.assertEqual(findings, [
            ("custom-project-directory", "unsupported", KTS, line) for line in (3, 4, 5, 6)])
        self.assertEqual(found["moduleInventory"], inventory(KTS, 1))

    def test_module_list_limit(self):
        text = "".join('include(":m%03d")\n' % index for index in range(501))
        found, modules, findings, ctx = self.run_settings(text)
        self.assertEqual(len(modules), core.MAX_ITEMS)
        self.assertEqual(sorted(modules)[-1], ":m498")
        self.assertEqual(found["moduleInventory"], unk("limit-reached"))
        self.assertTrue(ctx.limit_reached)
        self.assertIn(("limit-reached", "warning", KTS, 0), findings)

    def test_excluded_parent_folders_do_not_use_the_module_limit(self):
        # 499 included modules below :a, a parent folder with no build file,
        # sorts before them; with the root that is exactly the limit.
        text = "".join('include(":a:m%03d")\n' % index for index in range(499))
        found, modules, findings, ctx = self.run_settings(text, dirs=("a",))
        self.assertNotIn(":a", modules)
        self.assertEqual(len(modules), core.MAX_ITEMS)
        self.assertIn(":a:m498", modules)
        self.assertEqual(found["moduleInventory"]["status"], "detected")
        self.assertFalse(ctx.limit_reached)
        text += 'include(":a:m499")\n'
        found, modules, findings, ctx = self.run_settings(text, dirs=("a",))
        self.assertEqual(len(modules), core.MAX_ITEMS)
        self.assertNotIn(":a:m499", modules)
        self.assertEqual(found["moduleInventory"], unk("limit-reached"))
        self.assertTrue(ctx.limit_reached)

    def test_exactly_the_limit_is_not_cut(self):
        text = "".join('include(":m%03d")\n' % index for index in range(499))
        found, modules, findings, ctx = self.run_settings(text)
        self.assertEqual(len(modules), core.MAX_ITEMS)
        self.assertEqual(found["moduleInventory"]["status"], "detected")
        self.assertFalse(ctx.limit_reached)

    def test_unreadable_settings_file_gives_the_read_reason(self):
        self.write(KTS, b"include(\xff)\n")
        found, modules, findings, _ = discover(self.root)
        self.assertEqual(found, settings(unk("not-utf8"), unk("not-utf8")))
        self.assertEqual([m["path"] for m in modules], [":"])
        self.assertEqual(codes(findings), [("not-utf8", "warning", KTS, 0)])

    def test_linked_settings_file(self):
        self.write(KTS, b'include(":a")\n', base=self.outside)
        self.link(KTS, self.outside / KTS)
        self.write("build.gradle")
        found, modules, _, ctx = discover(self.root)
        self.assertEqual(found, settings(unk("symbolic-link"), unk("symbolic-link")))
        self.assertEqual(modules, [module(":", ".", [], build("build.gradle"))])
        self.assertEqual(ctx.files_read, 0)

    def test_linked_module_directory_and_two_root_build_files(self):
        self.write("build.gradle")
        self.write("build.gradle.kts")
        (self.outside / "lib").mkdir()
        self.link("lib", self.outside / "lib")
        _, modules, findings, _ = self.run_settings('include(":lib")\n')
        self.assertEqual(modules[":lib"]["buildFile"], unk("symbolic-link"))
        self.assertEqual(modules[":"]["buildFile"]["reason"], "ambiguous")
        self.assertIn(("conflicting-build-files", "warning", ".", 0), findings)
        self.assertIn(("symbolic-link-skipped", "info", "lib", 0), findings)

    def test_module_directory_that_cannot_be_examined_is_unknown_not_missing(self):
        self.write("app/build.gradle.kts")
        real = os.stat

        def stat(name, *args, **kwargs):
            if name == "app":
                raise PermissionError(errno.EACCES, "denied")
            return real(name, *args, **kwargs)

        with mock.patch.object(core.os, "stat", stat):
            _, modules, found, _ = self.run_settings('include(":app")\n')
        self.assertEqual(modules[":app"]["buildFile"],
                         core.observation("unknown", reason="unreadable"))
        self.assertIn(("unreadable-path", "warning", "app", 0), found)
        self.assertNotIn("module-directory-missing", [item[0] for item in found])

    def test_build_scripts_are_never_opened(self):
        self.write("app/build.gradle.kts", b"error(\"must not be read\")\n")
        with mock.patch.object(core.os, "open", wraps=core.os.open) as opened:
            _, modules, _, ctx = self.run_settings('include(":app")\n')
        self.assertEqual([Path(c.args[0]).name for c in file_open_calls(opened)], [KTS])
        self.assertEqual(modules[":app"]["buildFile"], build("app/build.gradle.kts"))
        self.assertEqual(ctx.files_read, 1)


if __name__ == "__main__":
    unittest.main()
