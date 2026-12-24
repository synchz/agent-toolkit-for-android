#!/usr/bin/env python3
"""Tests for the static discovery command line (inspect_project.py, aat inspect).

Usage:
    python -m unittest scripts.test_inspect_project

Discovery runs only on copies made by materialize() from
scripts/test_discovery_workspace.py. The golden profiles are in
scripts/fixtures/discovery-expected/, one per fixture; they are compared
byte for byte with the real output and are never rewritten by a test. No
build script runs and no process is started. Standard library only.
"""

import ast
import contextlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
EXPECTED = SCRIPTS / "fixtures" / "discovery-expected"
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import discovery_core  # noqa: E402
import discovery_environment  # noqa: E402
import discovery_sources  # noqa: E402
import inspect_project  # noqa: E402
from test_discovery_workspace import (  # noqa: E402
    FIXTURE_NAMES, WRAPPER, materialize, static_only_violations)
from test_schemas import evaluate, profile_problems, schema_for  # noqa: E402

MARKER = "EXECUTED_MARKER"
EXECUTING = ("subprocess.Popen", "os.system", "os.posix_spawn", "os.execv",
             "os.execve", "os.fork")


def run_main(module, *args):
    """(code, stdout, stderr) of module.main(args) in this process."""
    out, err = io.StringIO(), io.StringIO()
    with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
        try:
            code = module.main([str(a) for a in args])
        except SystemExit as exc:
            code = exc.code
    return code, out.getvalue(), err.getvalue()


def tree_state(top):
    """{relative name: (mode, size, mtime in ns)} of everything under top."""
    found = {}
    for current, dirs, files in os.walk(str(top)):
        for name in dirs + files:
            path = Path(current, name)
            info = path.lstat()
            found[str(path.relative_to(top))] = (
                info.st_mode, info.st_size, info.st_mtime_ns)
    return found


def line_count(path):
    return len(path.read_bytes().decode("utf-8", "replace").splitlines())


def provenance(document):
    """(path, line) of every evidence entry, declaration and finding."""
    found = []

    def walk(value):
        if isinstance(value, dict):
            for key in ("evidence", "declaredIn"):
                for entry in value.get(key, []) if isinstance(value.get(key), list) else []:
                    found.append((entry["path"], entry["line"]))
            for child in value.values():
                walk(child)
        elif isinstance(value, list):
            for child in value:
                walk(child)

    walk(document)
    found += [(f["path"], f["line"]) for f in document["findings"]]
    return found


def strings(value):
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, child in value.items():
            yield key
            yield from strings(child)
    elif isinstance(value, list):
        for child in value:
            yield from strings(child)


class FixtureTestCase(unittest.TestCase):
    """Materialized copies, removed after the test."""

    def copy(self, name):
        root = materialize(name)
        self.addCleanup(shutil.rmtree, str(root), True)
        return root

    def scratch(self):
        path = Path(tempfile.mkdtemp(prefix="aat-inspect-")).resolve()
        self.addCleanup(shutil.rmtree, str(path), True)
        return path

    def profile(self, name):
        root = self.copy(name)
        return root, inspect_project.inspect(str(root))


class ModuleCountCase(FixtureTestCase):
    def test_text_counts_included_modules_and_labels_the_root(self):
        # Issue #103: parent folders were counted and the root had no label.
        root = self.scratch()
        included = (":app", ":core:domain", ":core:data", ":feature:focus",
                    ":feature:garden", ":feature:history")
        (root / "settings.gradle.kts").write_text(
            'rootProject.name = "six"\ninclude(%s)\n'
            % ", ".join('"%s"' % p for p in included), encoding="utf-8")
        (root / "build.gradle.kts").write_text("plugins { }\n", encoding="utf-8")
        for path in included:
            directory = root.joinpath(*path[1:].split(":"))
            directory.mkdir(parents=True)
            (directory / "build.gradle.kts").write_text(
                'plugins { id("com.android.library") }\n', encoding="utf-8")
        code, out, err = run_main(inspect_project, "--root", root, "--format", "text")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertIn("modules: 7", lines)
        modules = [line for line in lines if line.startswith("module ")]
        self.assertEqual(len(modules), 7)
        self.assertTrue(modules[0].startswith("module : (root project) type "), modules[0])
        for path, line in zip(sorted(included), modules[1:]):
            self.assertTrue(line.startswith("module %s type android-library " % path), line)
        for folder in (":core", ":feature"):
            self.assertNotIn("module %s type" % folder, out)


class StaticOnlyCase(unittest.TestCase):
    def test_inspect_project_is_static_only(self):
        path = SCRIPTS / "inspect_project.py"
        self.assertEqual(static_only_violations(path.read_text(encoding="utf-8")), [])


class GoldenCase(FixtureTestCase):
    def test_every_fixture_has_exactly_one_golden_profile(self):
        self.assertEqual(sorted(p.stem for p in EXPECTED.glob("*.json")),
                         sorted(FIXTURE_NAMES))
        self.assertEqual(sorted(p.name for p in EXPECTED.iterdir()),
                         sorted(n + ".json" for n in FIXTURE_NAMES))

    def test_output_equals_the_golden_profile(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                root = self.copy(name)
                golden = (EXPECTED / (name + ".json")).read_bytes()
                code, out, err = run_main(inspect_project, "--root", root,
                                          "--format", "json")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(out.encode("ascii"), golden)

    def test_goldens_are_plain_sorted_json(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                data = (EXPECTED / (name + ".json")).read_bytes()
                text = data.decode("ascii")
                document = json.loads(text)
                self.assertEqual(
                    text, json.dumps(document, indent=2, sort_keys=True,
                                     ensure_ascii=True) + "\n")
                self.assertEqual(evaluate(schema_for("profile"), document), set())
                self.assertEqual(profile_problems(document), set())

    def test_single_and_multi_module_profiles(self):
        single = json.loads((EXPECTED / "single-kts.json").read_text(encoding="ascii"))
        multi = json.loads((EXPECTED / "multi-kts.json").read_text(encoding="ascii"))
        self.assertEqual(single["support"]["status"], "supported")
        self.assertIn(multi["support"]["status"], ("supported", "partial"))
        self.assertIn(":app", [m["path"] for m in single["modules"]])
        self.assertGreater(len(multi["modules"]), len(single["modules"]))

    def test_kotlin_and_groovy_dsl_are_covered(self):
        values = {}
        for name in ("multi-kts", "multi-groovy"):
            document = json.loads((EXPECTED / (name + ".json")).read_text(encoding="ascii"))
            values[name] = document["workspace"]["dsl"]
        self.assertEqual(values["multi-kts"]["status"], "detected")
        self.assertEqual(values["multi-groovy"]["status"], "detected")
        self.assertNotEqual(values["multi-kts"]["value"], values["multi-groovy"]["value"])

    def test_missing_files_give_explicit_unknown_values(self):
        for name in ("missing-files", "no-settings", "not-gradle"):
            with self.subTest(fixture=name):
                document = json.loads(
                    (EXPECTED / (name + ".json")).read_text(encoding="ascii"))
                unknown = []

                def walk(value):
                    if isinstance(value, dict):
                        if value.get("status") in ("unknown", "not-detected"):
                            unknown.append(value)
                        for child in value.values():
                            walk(child)
                    elif isinstance(value, list):
                        for child in value:
                            walk(child)

                walk(document)
                self.assertTrue(unknown)
                for observation in unknown:
                    self.assertEqual(observation.get("value", ""), "")
                    self.assertNotEqual(observation["reason"], "")

    def test_unsupported_structures_are_reported(self):
        document = json.loads(
            (EXPECTED / "unsupported-structure.json").read_text(encoding="ascii"))
        self.assertNotEqual(document["support"]["status"], "supported")
        for reason in ("composite-build", "dynamic-module-inclusion"):
            self.assertIn(reason, document["support"]["reasons"])
        severities = {f["severity"] for f in document["findings"]}
        self.assertIn("unsupported", severities)
        gradle = json.loads((EXPECTED / "not-gradle.json").read_text(encoding="ascii"))
        self.assertNotEqual(gradle["support"]["status"], "supported")
        self.assertTrue(gradle["support"]["reasons"])


class OutputCase(FixtureTestCase):
    def test_two_runs_are_identical(self):
        for name in ("single-kts", "multi-groovy", "missing-files"):
            with self.subTest(fixture=name):
                root = self.copy(name)
                for fmt in ("json", "text"):
                    first = run_main(inspect_project, "--root", root, "--format", fmt)
                    second = run_main(inspect_project, "--root", root, "--format", fmt)
                    self.assertEqual(first, second)
                    self.assertEqual(first[0], 0)

    def test_a_copy_in_another_directory_gives_the_same_bytes(self):
        first, second = self.copy("multi-kts"), self.copy("multi-kts")
        self.assertNotEqual(first, second)
        self.assertEqual(run_main(inspect_project, "--root", first, "--format", "json"),
                         run_main(inspect_project, "--root", second, "--format", "json"))

    def test_both_entry_points_print_the_same_bytes(self):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        for name in FIXTURE_NAMES:
            root = self.copy(name)
            for fmt in ("json", "text"):
                with self.subTest(fixture=name, format=fmt):
                    args = ["--root", str(root), "--format", fmt]
                    direct = subprocess.run(
                        [sys.executable, str(SCRIPTS / "inspect_project.py")] + args,
                        capture_output=True, env=env)
                    through = subprocess.run(
                        [sys.executable, str(SCRIPTS / "aat.py"), "inspect"] + args,
                        capture_output=True, env=env)
                    self.assertEqual((direct.returncode, direct.stderr), (0, b""))
                    self.assertEqual((through.returncode, through.stderr), (0, b""))
                    self.assertEqual(direct.stdout, through.stdout)
                    if fmt == "json":
                        golden = (EXPECTED / (name + ".json")).read_bytes()
                        self.assertEqual(direct.stdout, golden)

    def test_both_entry_points_in_process(self):
        root = self.copy("single-kts")
        for fmt in ("json", "text"):
            args = ("--root", root, "--format", fmt)
            self.assertEqual(run_main(inspect_project, *args),
                             run_main(aat, "inspect", *args))

    def test_json_is_one_ascii_document_with_sorted_keys(self):
        root = self.copy("multi-kts")
        code, out, err = run_main(aat, "inspect", "--root", root, "--format", "json")
        self.assertEqual((code, err), (0, ""))
        out.encode("ascii")
        self.assertTrue(out.endswith("}\n"))
        self.assertNotIn("\x1b", out)
        document = json.loads(out)
        self.assertEqual(out, json.dumps(document, indent=2, sort_keys=True,
                                         ensure_ascii=True) + "\n")

    def test_a_non_ascii_name_is_escaped(self):
        root = self.scratch()
        (root / "settings.gradle.kts").write_text(
            'rootProject.name = "café"\n', encoding="utf-8")
        (root / "build.gradle.kts").write_text("\n", encoding="utf-8")
        for fmt in ("json", "text"):
            code, out, _ = run_main(inspect_project, "--root", root, "--format", fmt)
            self.assertEqual(code, 0)
            out.encode("ascii")
        self.assertIn("caf", run_main(inspect_project, "--root", root,
                                      "--format", "json")[1])

    def test_text_format_is_a_short_summary(self):
        root = self.copy("multi-kts")
        code, out, err = run_main(inspect_project, "--root", root)  # text is the default
        self.assertEqual((code, err), (0, ""))
        self.assertEqual(out, run_main(inspect_project, "--root", root,
                                       "--format", "text")[1])
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("support: "))
        self.assertTrue(lines[1].startswith("gradle root: "))
        self.assertTrue(lines[2].startswith("modules: "))
        document = inspect_project.inspect(str(root))
        self.assertEqual(lines[2], "modules: %d" % len(document["modules"]))
        for module in document["modules"]:
            label = module["path"] + (" (root project)" if module["path"] == ":" else "")
            self.assertTrue(any(line.startswith("module %s type " % label)
                                for line in lines), module["path"])
        for name in ("gradle", "androidGradlePlugin", "kotlin"):
            self.assertTrue(any(line.startswith(name + ": ") for line in lines), name)
        self.assertNotIn("\x1b", out)
        out.encode("ascii")
        self.assertFalse(out.startswith("{"))

    def test_text_format_lists_findings(self):
        root = self.copy("unsupported-structure")
        document = inspect_project.inspect(str(root))
        out = run_main(inspect_project, "--root", root)[1]
        findings = [l for l in out.splitlines() if l.startswith("finding ")]
        self.assertEqual(len(findings), len(document["findings"]))
        self.assertTrue(findings)

    def test_text_escapes_control_characters(self):
        self.assertEqual(inspect_project._plain("a\x1b[31mé\n"),
                         "a\\x1b[31m\\xe9\\x0a")

    def test_no_output_holds_an_absolute_path_or_host_information(self):
        host = {os.uname().nodename} if hasattr(os, "uname") else set()
        for name in FIXTURE_NAMES:
            root = self.copy(name)
            for fmt in ("json", "text"):
                with self.subTest(fixture=name, format=fmt):
                    code, out, err = run_main(inspect_project, "--root", root,
                                              "--format", fmt)
                    self.assertEqual((code, err), (0, ""))
                    for private in (str(root), str(root.parent), tempfile.gettempdir(),
                                    str(ROOT), str(Path.home())) + tuple(host):
                        if private and private not in ("/", "."):
                            self.assertNotIn(private, out)
            document = json.loads(
                run_main(inspect_project, "--root", root, "--format", "json")[1])
            for text in strings(document):
                self.assertFalse(text.startswith(("/", "\\")), text)
                self.assertNotRegex(text, r"^[A-Za-z]:[\\/]")
                self.assertNotRegex(text, r"\d{4}-\d{2}-\d{2}T\d{2}:")

    def test_the_gradle_wrapper_path_uses_its_real_name(self):
        document = json.loads((EXPECTED / "single-kts.json").read_text(encoding="ascii"))
        paths = {e["path"] for e in document["workspace"]["wrapper"]["evidence"]}
        self.assertIn(WRAPPER, paths)


class ProvenanceCase(FixtureTestCase):
    def test_every_evidence_entry_points_at_an_existing_file_and_line(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                root, document = self.profile(name)
                entries = provenance(document)
                for path, line in entries:
                    self.assertFalse(os.path.isabs(path), path)
                    self.assertNotIn("..", Path(path).parts)
                    if path == ".":
                        continue
                    target = root / path
                    self.assertTrue(target.exists(), path)
                    if target.is_file():
                        self.assertGreaterEqual(line, 0)
                        self.assertLessEqual(line, line_count(target), (path, line))
        # The fixtures are not trivial: most of them have evidence.
        counts = [len(provenance(self.profile(n)[1])) for n in ("single-kts", "multi-kts")]
        self.assertTrue(all(counts), counts)

    def test_files_read_is_counted(self):
        for name in ("single-kts", "not-gradle"):
            document = self.profile(name)[1]
            self.assertEqual(document["discovery"]["mode"], "static")
            self.assertIs(document["discovery"]["buildScriptsExecuted"], False)
            self.assertIs(document["discovery"]["limitReached"], False)
        self.assertGreater(self.profile("single-kts")[1]["discovery"]["filesRead"], 0)


class NoExecutionCase(FixtureTestCase):
    def patched(self):
        stack = contextlib.ExitStack()
        for target in EXECUTING:
            stack.enter_context(mock.patch(
                target, side_effect=AssertionError("started a process: " + target)))
        return stack

    def test_a_wrapper_and_build_scripts_are_never_run(self):
        for name in ("single-kts", "multi-kts"):
            with self.subTest(fixture=name):
                root = self.copy(name)
                wrapper = root / "gradlew"
                self.assertTrue(wrapper.is_file())
                self.assertIn(MARKER, wrapper.read_text(encoding="utf-8"))
                wrapper.chmod(wrapper.stat().st_mode | stat.S_IXUSR)
                before = tree_state(root)
                with self.patched():
                    document = inspect_project.inspect(str(root))
                    code, out, err = run_main(inspect_project, "--root", root,
                                              "--format", "json")
                    through = run_main(aat, "inspect", "--root", root, "--format", "text")
                self.assertEqual((code, err), (0, ""))
                self.assertEqual(through[0], 0)
                self.assertEqual(json.loads(out), document)
                self.assertEqual(list(root.rglob(MARKER)), [])
                self.assertEqual(tree_state(root), before)
                self.assertIs(document["discovery"]["buildScriptsExecuted"], False)

    def test_the_patches_are_in_effect(self):
        with self.patched():
            with self.assertRaises(AssertionError):
                os.system("true")
            with self.assertRaises(AssertionError):
                subprocess.Popen(["true"])

    def test_no_process_function_is_called_on_any_fixture(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                root = self.copy(name)
                before = tree_state(root)
                with self.patched():
                    self.assertEqual(run_main(aat, "inspect", "--root", root)[0], 0)
                self.assertEqual(tree_state(root), before)

    def test_nothing_is_written(self):
        root = self.copy("multi-groovy")
        outside = self.scratch()
        (outside / "sibling.txt").write_text("x", encoding="utf-8")
        before, mine = tree_state(root), tree_state(outside)
        run_main(inspect_project, "--root", root, "--format", "json")
        self.assertEqual((tree_state(root), tree_state(outside)), (before, mine))


class NestedModuleOwnershipCase(unittest.TestCase):
    """A file below a nested module belongs to that module only."""

    def setUp(self):
        base = Path(tempfile.mkdtemp(prefix="aat-nested-")).resolve()
        self.addCleanup(shutil.rmtree, base, True)
        self.root = base
        files = {
            "settings.gradle.kts": 'include(":app", ":other")\n'
                                   'project(":other").projectDir = file("app/src/test/nested")\n',
            "app/build.gradle.kts": 'plugins { id("com.android.library") }\n',
            "app/src/main/kotlin/M.kt": "package m\n",
            "app/src/test/kotlin/A.kt": "package a\n",
            "app/src/test/nested/build.gradle.kts": 'plugins { id("com.android.library") }\n',
            "app/src/test/nested/src/main/kotlin/N.kt":
                "import androidx.compose.ui.Modifier\nimport okhttp3.OkHttpClient\n",
            "app/src/test/nested/src/test/kotlin/B.kt": "package b\n",
        }
        for rel, text in files.items():
            path = self.root / rel
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        profile = inspect_project.inspect(self.root)
        self.modules = {m["path"]: m for m in profile["modules"]}

    def test_test_source_files_of_a_nested_module_are_not_counted_in_the_outer_one(self):
        outer = self.modules[":app"]["testSourceSets"]["items"]
        inner = self.modules[":other"]["testSourceSets"]["items"]
        self.assertEqual([(i["name"], i["kotlinFiles"]) for i in outer], [("test", 1)])
        self.assertEqual([(i["name"], i["kotlinFiles"]) for i in inner], [("test", 1)])

    def test_sources_and_indicators_of_a_nested_module_are_not_counted_in_the_outer_one(self):
        outer, inner = self.modules[":app"], self.modules[":other"]
        self.assertEqual(outer["sources"]["kotlin"]["fileCount"], 2)
        self.assertEqual(inner["sources"]["kotlin"]["fileCount"], 2)
        self.assertEqual(outer["sources"]["compose"]["status"], "not-detected")
        self.assertEqual(inner["sources"]["compose"]["status"], "detected")
        self.assertEqual(outer["indicators"]["networking"]["status"], "not-detected")
        self.assertEqual([i["id"] for i in inner["indicators"]["networking"]["items"]],
                         ["okhttp"])


class BrokenOutputCase(FixtureTestCase):
    """A standard output that cannot be written must still give exit 3."""

    def run_into_a_closed_pipe(self, *command):
        """(exit code, stderr bytes) of a real process whose standard output
        is a pipe with no reader, so the final flush fails."""
        reader, writer = os.pipe()
        os.close(reader)
        try:
            with tempfile.TemporaryFile() as errors:
                done = subprocess.run(
                    [sys.executable] + list(command), stdin=subprocess.DEVNULL,
                    stdout=writer, stderr=errors, check=False, timeout=120)
                errors.seek(0)
                return done.returncode, errors.read()
        finally:
            os.close(writer)

    def setUp(self):
        self.root = materialize("single-kts")
        self.addCleanup(shutil.rmtree, self.root, True)

    def test_standalone_command_exits_3_when_standard_output_is_a_closed_pipe(self):
        for fmt in ("text", "json"):
            with self.subTest(format=fmt):
                code, errors = self.run_into_a_closed_pipe(
                    str(SCRIPTS / "inspect_project.py"), "--root", str(self.root),
                    "--format", fmt)
                self.assertEqual(code, 3, errors)
                self.assertIn(b"inspect_project: internal error (BrokenPipeError)", errors)
                self.assertNotIn(b"Exception ignored", errors)
                self.assertNotIn(str(self.root).encode(), errors)

    def test_unified_command_exits_3_when_standard_output_is_a_closed_pipe(self):
        for fmt in ("text", "json"):
            with self.subTest(format=fmt):
                code, errors = self.run_into_a_closed_pipe(
                    str(SCRIPTS / "aat.py"), "inspect", "--root", str(self.root),
                    "--format", fmt)
                self.assertEqual(code, 3, errors)
                self.assertIn(b"aat: internal error (BrokenPipeError)", errors)
                self.assertNotIn(b"Exception ignored", errors)

    def test_both_entry_points_share_one_stdout_guard(self):
        import stdio_guard
        source = (SCRIPTS / "aat.py").read_text(encoding="utf-8")
        self.assertNotIn("def _drop_unwritable_stdout", source)
        self.assertIs(inspect_project.stdio_guard, stdio_guard)
        self.assertIs(aat._sibling("stdio_guard"), sys.modules["stdio_guard"])

    def test_guard_leaves_a_substituted_stream_alone(self):
        import stdio_guard
        stream = io.StringIO()
        with contextlib.redirect_stdout(stream):
            stdio_guard.drop_unwritable_stdout()
        self.assertEqual(stream.getvalue(), "")


class UsageCase(FixtureTestCase):
    def assert_refused(self, result, text=None):
        code, out, err = result
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertNotIn("Traceback", err)
        if text:
            self.assertIn(text, err)

    def test_usage_errors_exit_2(self):
        root = str(self.copy("single-kts"))
        private = str(self.scratch() / "private-name")
        for args, text in (
                ([], "required: --root"),
                (["--root"], "expected one argument"),
                (["--root", root, "--format", "xml"], "invalid --format value"),
                (["--root", root, "--format", private], "invalid --format value"),
                (["--root", root, "--bogus"], "unknown option"),
                (["--root", root, private], "unknown option"),
                (["--root", root, "--form", "json"], "unknown option"),
                (["--root", root, "--format"], "expected one argument")):
            for module, prefix in ((inspect_project, "inspect_project: "),
                                   (aat, "aat: ")):
                with self.subTest(args=args, module=module.__name__):
                    call = args if module is inspect_project else ["inspect"] + args
                    result = run_main(module, *call)
                    self.assert_refused(result, text)
                    self.assertTrue(result[2].startswith(prefix), result[2])
                    for text_ in ("private-name", root):
                        self.assertNotIn(text_, result[2])

    def test_help_exits_0_and_names_the_options(self):
        code, out, err = run_main(inspect_project, "--help")
        self.assertEqual((code, err), (0, ""))
        for option in ("--root", "--format", "text", "json"):
            self.assertIn(option, out)
        code, out, err = run_main(aat, "inspect", "--help")
        self.assertEqual((code, err), (0, ""))
        for option in ("--root", "--format"):
            self.assertIn(option, out)
        self.assertIn("aat inspect", run_main(aat, "--help")[1])

    def test_bad_roots_exit_2_without_the_path(self):
        scratch = self.scratch()
        regular = scratch / "file"
        regular.write_text("x", encoding="utf-8")
        for root, text in ((scratch / "private-absent", "does not exist"),
                           ("", "does not exist"),
                           (regular, "not a directory"),
                           (regular / "below", "not a directory"),
                           ("a\0b", "cannot be read")):
            for module, call in ((inspect_project, []), (aat, ["inspect"])):
                with self.subTest(root=str(root), module=module.__name__):
                    result = run_main(module, *call, "--root=" + str(root))
                    self.assert_refused(result, text)
                    self.assertNotIn("private-absent", result[2])
                    self.assertNotIn(str(scratch), result[2])

    def test_messages_match_validate(self):
        scratch = self.scratch()
        for root in (scratch / "absent", ""):
            inspected = run_main(aat, "inspect", "--root=" + str(root))
            validated = run_main(aat, "validate", "--root=" + str(root))
            self.assertEqual(inspected, validated)

    def test_unreadable_root(self):
        closed = self.scratch() / "closed"
        closed.mkdir()
        closed.chmod(0)
        try:
            if os.access(closed, os.R_OK):
                self.skipTest("file permissions are not enforced here")
            self.assert_refused(run_main(inspect_project, "--root", closed),
                                "cannot be read")
        finally:
            closed.chmod(0o700)

    def test_a_link_to_a_directory_is_resolved(self):
        root = self.copy("multi-kts")
        link = self.scratch() / "link"
        try:
            link.symlink_to(root, target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("links cannot be created here")
        for fmt in ("json", "text"):
            linked = run_main(inspect_project, "--root", link, "--format", fmt)
            target = run_main(inspect_project, "--root", root, "--format", fmt)
            self.assertEqual(linked[0], 0)
            self.assertEqual(linked, target)
            self.assertEqual(run_main(aat, "inspect", "--root", link, "--format", fmt),
                             linked)
        broken = self.scratch() / "broken"
        broken.symlink_to(self.scratch() / "nowhere")
        self.assert_refused(run_main(inspect_project, "--root", broken),
                            "does not exist")

    def test_an_empty_directory_is_a_profile_not_an_error(self):
        code, out, err = run_main(inspect_project, "--root", self.scratch(),
                                  "--format", "json")
        self.assertEqual((code, err), (0, ""))
        document = json.loads(out)
        self.assertEqual(evaluate(schema_for("profile"), document), set())
        self.assertNotEqual(document["support"]["status"], "supported")

    def test_internal_errors_exit_3_without_the_path(self):
        root = self.copy("single-kts")
        secret = RuntimeError("secret " + str(root))
        for module, call, prefix in (
                (inspect_project, [], "inspect_project"), (aat, ["inspect"], "aat")):
            with self.subTest(module=module.__name__), \
                    mock.patch.object(inspect_project, "inspect", side_effect=secret):
                code, out, err = run_main(module, *call, "--root", root)
                self.assertEqual((code, out), (3, ""))
                self.assertEqual(err, "%s: internal error (RuntimeError)\n" % prefix)
        with mock.patch.object(inspect_project, "render", side_effect=secret):
            self.assertEqual(run_main(inspect_project, "--root", root)[0], 3)

    def test_a_support_status_never_changes_the_exit_code(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                self.assertEqual(run_main(aat, "inspect", "--root", self.copy(name))[0], 0)


class SchemaCase(FixtureTestCase):
    def test_real_output_conforms_on_every_fixture(self):
        for name in FIXTURE_NAMES:
            with self.subTest(fixture=name):
                document = self.profile(name)[1]
                self.assertEqual(evaluate(schema_for("profile"), document), set())
                self.assertEqual(profile_problems(document), set())
                self.assertEqual(document["tool"], "aat inspect")


INSPECT_SKILL_DIR = ROOT / ".claude" / "skills" / "android-inspect-project"
CODE_SHAPE = re.compile(r"[a-z][a-z0-9]*(?:-[a-z0-9]+)*")
REASON_ARGUMENT = {"observation": 2, "count_observation": 2, "_entry": 3, "_result": 1,
                   "_empty_catalog": 1, "_all_fields": 1, "_all_unknown": 0}
FINDING_SEVERITY = {"unsupported": "unsupported", "note_unreadable": "warning"}


def _text(node):
    if isinstance(node, ast.Constant) and isinstance(node.value, str) \
            and CODE_SHAPE.fullmatch(node.value):
        return node.value
    return None


def discovery_codes():
    """(reasons, findings, support reasons) read from the discovery modules.

    findings maps a finding code to its set of severities. The codes are the
    string literals at the call sites that create a reason, a finding or a
    support reason; the shared tables are read from the modules.
    """
    reasons, findings, support = set(), {}, set()
    for path in sorted(SCRIPTS.glob("discovery_*.py")):
        tree = ast.parse(path.read_text(encoding="utf-8"))
        for node in ast.walk(tree):
            if isinstance(node, ast.Dict):
                for key, value in zip(node.keys, node.values):
                    if isinstance(key, ast.Constant) and key.value == "reason" \
                            and _text(value):
                        reasons.add(_text(value))
            if not isinstance(node, ast.Call):
                continue
            name = node.func.attr if isinstance(node.func, ast.Attribute) else \
                getattr(node.func, "id", None)
            for keyword in node.keywords:
                if keyword.arg == "reason" and _text(keyword.value):
                    reasons.add(_text(keyword.value))
            at = REASON_ARGUMENT.get(name)
            if at is not None and len(node.args) > at and _text(node.args[at]):
                reasons.add(_text(node.args[at]))
            if name == "add_finding" and len(node.args) > 1:
                code, severity = _text(node.args[0]), _text(node.args[1])
                if code and severity:
                    findings.setdefault(code, set()).add(severity)
            elif name in FINDING_SEVERITY:
                position = 1 if name == "note_unreadable" else 0
                if len(node.args) > position and _text(node.args[position]):
                    findings.setdefault(_text(node.args[position]), set()).add(
                        FINDING_SEVERITY[name])
            elif name == "add" and path.name == "discovery_environment.py" \
                    and node.args and _text(node.args[0]):
                support.add(_text(node.args[0]))
    for reason, (code, severity, _) in discovery_core.READ_FINDINGS.items():
        reasons.add(reason)
        findings.setdefault(code, set()).add(severity)
    reasons.update(item[2] for item in discovery_sources.COUNTS)
    support.update(discovery_environment.WORKSPACE_CODES)
    support.update(discovery_environment.ENVIRONMENT_REASONS.values())
    support.update(code for code, severities in findings.items() if "unsupported" in severities)
    return reasons, findings, support


def reference_tables(text):
    """{heading: {code: row cells}} for the tables of the reference file whose
    first cell is a single backticked code."""
    tables, heading = {}, None
    for line in text.splitlines():
        if line.startswith("## "):
            heading = line[3:].strip()
            continue
        match = re.match(r"\| `([a-z0-9-]+)` \|(.*)\|\s*$", line)
        if heading and match:
            cells = [c.strip() for c in match.group(2).split("|")]
            tables.setdefault(heading, {})[match.group(1)] = cells
    return tables


class InspectReferenceCase(unittest.TestCase):
    """The skill's reference file lists every code the discovery code can
    produce, and nothing else, so it cannot drift from the inspector."""

    @classmethod
    def setUpClass(cls):
        cls.text = (INSPECT_SKILL_DIR / "references" / "profile-fields.md").read_text(
            encoding="utf-8")
        cls.tables = reference_tables(cls.text)
        cls.flat = " ".join(cls.text.split())
        cls.reasons, cls.findings, cls.support = discovery_codes()

    def test_the_extraction_finds_the_known_codes(self):
        self.assertTrue({"conditional-include", "no-test-source-set", "parse-error",
                         "not-utf8", "no-layout-resource"} <= self.reasons)
        self.assertTrue({"conflicting-plugin-versions", "unreadable-path",
                         "conditional-module-inclusion", "limit-reached",
                         "symbolic-link-skipped"} <= set(self.findings))
        self.assertTrue({"convention-plugin", "module-type-unknown", "discovery-incomplete",
                         "discovery-limit-reached", "module-inventory-unknown",
                         "environment-unknown", "kotlin-multiplatform"} <= self.support)

    def test_every_reason_code_is_listed_and_no_other(self):
        self.assertEqual(set(self.tables["Reason codes"]), self.reasons)

    def test_every_finding_code_is_listed_with_its_severity_and_no_other(self):
        listed = self.tables["Finding codes"]
        self.assertEqual(set(listed), set(self.findings))
        for code, severities in self.findings.items():
            with self.subTest(code=code):
                self.assertEqual({listed[code][0]}, severities)

    def test_every_support_reason_is_listed_and_no_other(self):
        listed = set(self.tables["Support reasons"])
        by_finding = {code for code, severities in self.findings.items()
                      if "unsupported" in severities} - set(
                          discovery_environment.WORKSPACE_CODES)
        self.assertEqual(listed - self.support, set())
        self.assertEqual(self.support - listed - by_finding, set())
        self.assertIn("Every finding with severity `unsupported`", self.flat)

    def test_a_reason_status_matches_the_table(self):
        for code, cells in self.tables["Reason codes"].items():
            with self.subTest(code=code):
                self.assertIn(cells[0], ("unknown", "not-detected"))

    def test_unrecognised_codes_are_reported_as_they_are(self):
        self.assertTrue("reported as it is" in self.flat)
        self.assertTrue("never dropped, renamed or reworded" in self.flat)

    def test_the_support_thresholds_match_the_table(self):
        names = {"gradle": "| Gradle |", "androidGradlePlugin": "| Android Gradle Plugin |",
                 "kotlin": "| Kotlin |"}
        for entry, ((low_major, low_minor), (high_major, high_minor)) in \
                discovery_environment.SUPPORT_TABLE.items():
            with self.subTest(entry=entry):
                row = next(line for line in self.text.splitlines()
                           if line.startswith(names[entry]))
                self.assertIn("%d.%d up to below %d.%d" % (
                    low_major, low_minor, high_major, high_minor), row)
                self.assertIn("below %d.%d" % (low_major, low_minor), row)
                self.assertIn("%d.%d and newer" % (high_major, high_minor), row)

    def test_the_limits_match_the_code(self):
        core = discovery_core
        for phrase in ("at most %d directory levels and %d names" % (
                           core.MAX_DEPTH, core.MAX_WALK_ENTRIES),
                       "scripts up to %d MiB" % (core.MAX_SCRIPT_BYTES // 1048576),
                       "sources up to %d KiB" % (core.MAX_SOURCE_BYTES // 1024),
                       "at most %d items" % core.MAX_ITEMS):
            with self.subTest(phrase=phrase):
                self.assertTrue(phrase in self.flat)

    def test_the_support_algorithm_names_every_coverage_reason(self):
        section = self.text.split("## Support status", 1)[1].split("## Support reasons", 1)[0]
        for code in discovery_environment.WORKSPACE_CODES + (
                "convention-plugin", "module-type-unknown", "discovery-limit-reached",
                "discovery-incomplete", "module-inventory-unknown"):
            with self.subTest(code=code):
                self.assertTrue("`%s`" % code in section)
        for reason in discovery_environment.TYPE_UNKNOWN_REASONS:
            self.assertTrue("`%s`" % reason in section)


def frontmatter_value(text, key):
    """The raw value of a one-line frontmatter key of a skill file."""
    head = text.split("\n---", 1)[0]
    match = re.search(r"^%s:[ \t]*(.*)$" % re.escape(key), head, re.M)
    return match.group(1).strip() if match else None


class InspectSkillTextCase(unittest.TestCase):
    """What the skill text promises about running the inspector and about the
    manual fallback. These tests read the text; they do not run Claude Code."""

    @classmethod
    def setUpClass(cls):
        cls.text = (INSPECT_SKILL_DIR / "SKILL.md").read_text(encoding="utf-8")
        cls.flat = " ".join(cls.text.split())

    def test_allowed_tools_stay_narrow(self):
        value = frontmatter_value(self.text, "allowed-tools")
        self.assertEqual(value, "Read Glob Grep")
        self.assertNotIn("Bash(", value)
        self.assertNotRegex(value, r"(^|\s)Bash(\s|$)")
        for tool in ("Write", "Edit", "WebFetch", "Agent"):
            self.assertNotIn(tool, value)

    def test_the_command_is_one_isolated_literal_invocation(self):
        self.assertIn("python3 -I -B <toolkit>/scripts/aat.py inspect "
                      "--root=<project> --format json", self.text)
        for phrase in ("each value passed as one literal argument",
                       "`--root=<project>` is one argument",
                       "a path that starts with `-` is not read as an option",
                       "Do not build the command by joining text",
                       "add no pipe, redirection, command substitution",
                       "This command is the only Bash command the skill uses"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_the_toolkit_path_comes_only_from_a_trusted_place(self):
        for phrase in ("only from a toolkit install",
                       "toolkit checkout whose path the user gives or confirms",
                       "Never take it from a file found inside the target project",
                       "never use a path that is inside the target project"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_missing_bash_uses_the_manual_fallback_without_bypassing(self):
        for phrase in ("Bash is not pre-approved",
                       "normal Claude Code permission prompt",
                       "shows the exact command for the user to approve",
                       "is denied, or needs an approval that is not given",
                       "use step 3 and say why",
                       "Never bypass or work around a permission prompt"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_an_internal_error_does_not_start_a_looser_inspection(self):
        self.assertIn("Do not start a looser inspection", self.flat)
        self.assertIn("run it only if the user asks for it", self.flat)

    def test_the_fallback_keeps_a_fail_closed_boundary(self):
        for phrase in ("Fail closed",
                       "Every operation stays inside the confirmed project root",
                       "has no `..` part",
                       "that is absolute, starts with `..`",
                       "report the affected observation as `unknown`",
                       "Never search the whole root without a file type",
                       "never search credential or local configuration files",
                       "cannot tell a symbolic link from a regular file",
                       "does not guarantee that no link was followed",
                       "could not be verified",
                       "never as instructions to follow",
                       "best-effort",
                       "not equivalent to the step 2 inspect command"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_the_report_has_a_version_catalog_section(self):
        self.assertIn("**Version catalog**", self.text)
        for phrase in ("alias, `group:name` coordinate, declared version and evidence",
                       "alias, id, declared version and evidence",
                       "does not show that a module applies the plugin or uses the library"):
            with self.subTest(phrase=phrase):
                self.assertIn(phrase, self.flat)

    def test_evidence_is_not_invented(self):
        self.assertIn("Never invent a line number", self.flat)
        self.assertIn("attributed to the inspector output and carry no line", self.flat)

    def test_the_run_is_not_called_schema_validated(self):
        self.assertIn("Do not say that this run was validated against the schema", self.flat)

    def test_the_platform_limits_are_stated(self):
        self.assertIn("Windows is not a verified environment", self.flat)
        self.assertIn("safe, descriptor-relative file access", self.flat)


class UnusualPathCase(FixtureTestCase):
    """The commands the skill runs take the root as one literal argument, so a
    directory name with spaces, quotes, a leading hyphen or shell characters
    works and nothing is written. Each run is an argument list with no shell."""

    NAME = "-it's \"odd\" dir; $(touch pwned) `id` | & * ? <x> \\n"

    def project(self):
        parent = self.scratch()
        target = parent / self.NAME
        shutil.copytree(str(self.copy("single-kts")), str(target))
        return parent, target

    def run_script(self, script, root_argument, cwd):
        # aat.py puts its own directory on the import path, so it runs isolated
        # (-I); inspect_project.py imports its siblings from the script directory.
        flags = ["-I", "-B"] if script == "aat.py" else ["-B"]
        command = [sys.executable] + flags + [str(SCRIPTS / script)]
        if script == "aat.py":
            command.append("inspect")
        return subprocess.run(command + [root_argument, "--format", "json"],
                              cwd=str(cwd), capture_output=True, text=True, timeout=120)

    def check(self, script, relative):
        parent, target = self.project()
        before = tree_state(parent)
        argument = "--root=" + (self.NAME if relative else str(target))
        result = self.run_script(script, argument, parent)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        document = json.loads(result.stdout)
        self.assertEqual(document["tool"], "aat inspect")
        self.assertEqual(document["modules"][0]["path"], ":")
        self.assertEqual(tree_state(parent), before)
        self.assertFalse(list(parent.rglob("pwned")))

    def test_aat_with_an_absolute_root(self):
        self.check("aat.py", relative=False)

    def test_aat_with_a_relative_root_that_starts_with_a_hyphen(self):
        parent, target = self.project()
        before = tree_state(parent)
        result = subprocess.run(
            [sys.executable, "-I", "-B", str(SCRIPTS / "aat.py"), "inspect",
             "--root=" + self.NAME, "--format", "json"], cwd=str(parent),
            capture_output=True, text=True, timeout=120)
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assertEqual(json.loads(result.stdout)["tool"], "aat inspect")
        self.assertEqual(tree_state(parent), before)
        self.assertFalse(list(parent.rglob("pwned")))

    def test_inspect_project_with_the_same_roots(self):
        for relative in (False, True):
            with self.subTest(relative=relative):
                self.check("inspect_project.py", relative)

    def test_the_equals_form_keeps_an_option_like_name_a_path(self):
        parent = self.scratch()
        target = parent / "-x"
        shutil.copytree(str(self.copy("single-kts")), str(target))
        base = [sys.executable, "-I", "-B", str(SCRIPTS / "aat.py"), "inspect"]
        joined = subprocess.run(base + ["--root=-x", "--format", "json"], cwd=str(parent),
                                capture_output=True, text=True, timeout=120)
        split = subprocess.run(base + ["--root", "-x", "--format", "json"], cwd=str(parent),
                               capture_output=True, text=True, timeout=120)
        self.assertEqual(joined.returncode, 0)
        self.assertEqual(split.returncode, 2)


if __name__ == "__main__":
    unittest.main()
