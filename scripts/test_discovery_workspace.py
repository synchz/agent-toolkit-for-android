#!/usr/bin/env python3
"""Tests for the discovery core and workspace detection.

Usage:
    python -m unittest scripts.test_discovery_workspace

Fixture trees live in scripts/fixtures/discovery/. Discovery never runs on
the stored trees: materialize() copies one into a temporary directory and
removes the `.fixture` suffix there. Links, oversized, non-UTF-8 and
unreadable files are created in temporary directories at run time.

Two helpers are shared with the later discovery test modules:
materialize(name) and StaticOnlyCase, the source audit of every
scripts/discovery_*.py. No process is started and nothing is fetched.
Standard library only.
"""

import ast
import errno
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
FIXTURES = SCRIPTS / "fixtures" / "discovery"
SUFFIX = ".fixture"
sys.path.insert(0, str(SCRIPTS))

import discovery_core as core  # noqa: E402
import discovery_workspace  # noqa: E402
from test_schemas import profile_fragment_failures, schema_for  # noqa: E402
from test_validate_toolkit import environment_or_network_uses  # noqa: E402

FIXTURE_NAMES = ("conflicting-settings", "missing-files", "multi-groovy", "multi-kts",
                 "multiple-roots", "nested-root", "no-settings", "not-gradle",
                 "single-kts", "unsupported-structure")
WRAPPER = "gradle/wrapper/gradle-wrapper.properties"


def materialize(name):
    """Copy fixture `name` into a new temporary directory and return its path.

    A trailing `.fixture` is removed from every file name in the copy. The
    caller removes the directory.
    """
    source = FIXTURES / name
    if not source.is_dir():
        raise ValueError("no such fixture: %s" % name)
    target = Path(tempfile.mkdtemp(prefix="aat-discovery-")).resolve()
    for directory, _, files in os.walk(source):
        relative = Path(directory).relative_to(source)
        (target / relative).mkdir(parents=True, exist_ok=True)
        for filename in files:
            real = filename[:-len(SUFFIX)] if filename.endswith(SUFFIX) else filename
            shutil.copyfile(Path(directory) / filename, target / relative / real)
    return target


# Source audit, E02 section 9: imports, process and evaluation calls, writes.
ALLOWED_IMPORTS = {"__future__", "argparse", "collections", "dataclasses", "errno",
                   "functools", "io", "itertools", "json", "os", "pathlib", "re",
                   "stat", "sys", "tomllib", "typing"}
SIBLING_MODULES = ("stdio_guard",)
FORBIDDEN_BUILTINS = {"eval", "exec", "compile", "__import__", "breakpoint"}
FORBIDDEN_OS = {"system", "popen", "kill", "killpg", "remove", "unlink", "rmdir",
                "removedirs", "rename", "renames", "replace", "mkdir", "makedirs",
                "chmod", "chown", "symlink", "link", "truncate", "write", "putenv",
                "unsetenv", "startfile"}
FORBIDDEN_OS_PREFIXES = ("exec", "spawn", "posix_spawn", "fork")
WRITE_METHODS = {"write_text", "write_bytes", "mkdir", "touch", "unlink", "rmdir",
                 "rename", "symlink_to", "hardlink_to", "chmod"}
WRITE_FLAGS = {"O_WRONLY", "O_RDWR", "O_CREAT", "O_TRUNC", "O_APPEND", "O_EXCL"}


def _forbidden_os(name):
    return name in FORBIDDEN_OS or name.startswith(FORBIDDEN_OS_PREFIXES)


def _mode_violation(node, mode):
    if mode is None:
        return None
    if not (isinstance(mode, ast.Constant) and isinstance(mode.value, str)):
        return "line %d: open mode is not a literal" % node.lineno
    if set(mode.value) & set("wax+"):
        return "line %d: open for writing (%r)" % (node.lineno, mode.value)
    return None


def _open_mode(node, mode_position):
    keyword = [k.value for k in node.keywords if k.arg == "mode"]
    if keyword:
        return keyword[0]
    if len(node.args) > mode_position:
        return node.args[mode_position]
    return None


def static_only_violations(source):
    """Descriptions of constructs that could start a process, evaluate text,
    read the environment, open the network or write a file."""
    tree = ast.parse(source)
    found = list(environment_or_network_uses(source))
    os_names = {"os"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                top = alias.name.split(".")[0]
                if (top not in ALLOWED_IMPORTS and top not in SIBLING_MODULES
                        and not top.startswith("discovery_")):
                    found.append("line %d: import %s" % (node.lineno, alias.name))
                if alias.name == "os" and alias.asname:
                    os_names.add(alias.asname)
        elif isinstance(node, ast.ImportFrom):
            top = (node.module or "").split(".")[0]
            if node.level or (top not in ALLOWED_IMPORTS and top not in SIBLING_MODULES
                              and not top.startswith("discovery_")):
                found.append("line %d: from %s import" % (node.lineno, node.module))
            if node.module == "os":
                found += ["line %d: from os import %s" % (node.lineno, a.name)
                          for a in node.names if _forbidden_os(a.name)]
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute):
            if (isinstance(node.value, ast.Name) and node.value.id in os_names
                    and _forbidden_os(node.attr)):
                found.append("line %d: os.%s" % (node.lineno, node.attr))
            if node.attr in WRITE_FLAGS:
                found.append("line %d: %s" % (node.lineno, node.attr))
        if isinstance(node, ast.Name) and node.id in WRITE_FLAGS:
            found.append("line %d: %s" % (node.lineno, node.id))
        if not isinstance(node, ast.Call):
            continue
        func = node.func
        if isinstance(func, ast.Name) and func.id in FORBIDDEN_BUILTINS:
            found.append("line %d: %s()" % (node.lineno, func.id))
        elif isinstance(func, ast.Name) and func.id == "open":
            found.append(_mode_violation(node, _open_mode(node, 1)))
        elif isinstance(func, ast.Attribute):
            on_os = isinstance(func.value, ast.Name) and func.value.id in os_names
            if func.attr in WRITE_METHODS and not on_os:
                found.append("line %d: .%s()" % (node.lineno, func.attr))
            elif func.attr == "fdopen" and on_os:
                found.append(_mode_violation(node, _open_mode(node, 1)))
            elif func.attr == "open" and not on_os:
                found.append(_mode_violation(node, _open_mode(node, 0)))
    return [item for item in found if item]


def file_open_calls(opened):
    """The calls of a mock wrapped around os.open that open something other
    than a directory: directories are opened to reach a file, never read."""
    return [call for call in opened.call_args_list
            if not call.args[1] & getattr(os, "O_DIRECTORY", 0)]


FILESYSTEM_ERRORS = (PermissionError(errno.EACCES, "denied"), OSError(errno.EIO, "failed"))


def failing(error):
    """A function that raises error whatever it is given."""
    def fail(*args, **kwargs):
        raise error
    return fail


def discovery_sources():
    return sorted(SCRIPTS.glob("discovery_*.py"))


class StaticOnlyCase(unittest.TestCase):
    """Every scripts/discovery_*.py passes the static-only source audit."""

    def test_discovery_sources_are_static_only(self):
        names = [path.name for path in discovery_sources()]
        self.assertIn("discovery_core.py", names)
        self.assertIn("discovery_workspace.py", names)
        for path in discovery_sources():
            with self.subTest(path.name):
                self.assertEqual(static_only_violations(path.read_text(encoding="utf-8")),
                                 [])

    def test_audit_finds_each_forbidden_construct(self):
        cases = {
            "import subprocess": "import subprocess",
            "import shutil": "import shutil",
            "from importlib import import_module": "from importlib import",
            "import socket": "import socket",
            "from . import x": "from None import",
            "import os\nos.system('x')": "os.system",
            "import os as o\no.execv('x', [])": "os.execv",
            "import os\nos.posix_spawn('x', [], {})": "os.posix_spawn",
            "import os\nos.fork()": "os.fork",
            "from os import spawnl": "from os import spawnl",
            "import os\nos.environ.get('HOME')": "os.environ",
            "import os\nos.getenv('HOME')": "os.getenv",
            "eval('1')": "eval()",
            "exec('1')": "exec()",
            "compile('1', 'x', 'exec')": "compile()",
            "__import__('os')": "__import__()",
            "open('x', 'w')": "open for writing",
            "open('x', mode='a')": "open for writing",
            "open('x', m)": "not a literal",
            "p.open('r+')": "open for writing",
            "import os\nos.fdopen(1, 'wb')": "open for writing",
            "import os\nos.open('x', os.O_WRONLY)": "O_WRONLY",
            "p.write_text('x')": ".write_text()",
            "import os\nos.remove('x')": "os.remove",
        }
        for source, expected in cases.items():
            with self.subTest(source):
                found = " ".join(static_only_violations(source))
                self.assertIn(expected, found)

    def test_audit_accepts_reads(self):
        source = ("import os\nimport re\nimport discovery_core\n"
                  "open('x')\nopen('x', 'rb')\np.open()\nos.fdopen(1, 'rb')\n"
                  "os.open('x', os.O_RDONLY)\nre.compile('x')\n'a'.replace('a', 'b')\n")
        self.assertEqual(static_only_violations(source), [])


class FixtureCase(unittest.TestCase):
    """The stored fixture trees and the copy helper."""

    def copy(self, name):
        path = materialize(name)
        self.addCleanup(shutil.rmtree, path, True)
        return path

    def stored(self, name):
        source = FIXTURES / name
        return sorted(p.relative_to(source).as_posix() for p in source.rglob("*")
                      if p.is_file())

    def test_the_ten_fixtures_exist(self):
        self.assertEqual(sorted(p.name for p in FIXTURES.iterdir() if p.is_dir()),
                         sorted(FIXTURE_NAMES))

    def test_copy_strips_the_suffix_and_keeps_content(self):
        for name in FIXTURE_NAMES:
            with self.subTest(name):
                path = self.copy(name)
                copied = sorted(p.relative_to(path).as_posix() for p in path.rglob("*")
                                if p.is_file())
                expected = sorted(n[:-len(SUFFIX)] if n.endswith(SUFFIX) else n
                                  for n in self.stored(name))
                self.assertEqual(copied, expected)
                self.assertFalse([n for n in copied if n.endswith(SUFFIX)])
                for stored in self.stored(name):
                    real = stored[:-len(SUFFIX)] if stored.endswith(SUFFIX) else stored
                    self.assertEqual((path / real).read_bytes(),
                                     (FIXTURES / name / stored).read_bytes())

    def test_single_kts_copy_holds_the_wrapper_files(self):
        path = self.copy("single-kts")
        self.assertTrue((path / "gradlew").is_file())
        self.assertTrue((path / WRAPPER).is_file())
        stored = FIXTURES / "single-kts"
        self.assertTrue((stored / "gradlew.fixture").is_file())
        self.assertTrue((stored / (WRAPPER + SUFFIX)).is_file())
        self.assertFalse((stored / "gradlew").exists())
        self.assertFalse((stored / WRAPPER).exists())

    def test_stored_trees_hold_no_restricted_names(self):
        restricted = (".properties", ".env", ".pem", ".key", ".jks", ".keystore")
        android = {"settings.gradle", "settings.gradle.kts", "build.gradle",
                   "build.gradle.kts", "gradlew", "gradlew.bat", "AndroidManifest.xml"}
        for path in FIXTURES.rglob("*"):
            self.assertFalse(path.is_symlink(), path.name)
            if path.is_file():
                self.assertFalse(path.name.endswith(restricted), path.name)
                self.assertNotIn(path.name, android)

    def test_unknown_fixture_is_refused(self):
        with self.assertRaises(ValueError):
            materialize("no-such-fixture")


class TempRootCase(unittest.TestCase):
    """A temporary inspected root and a sibling directory outside it."""

    def setUp(self):
        base = Path(tempfile.mkdtemp(prefix="aat-discovery-")).resolve()
        self.addCleanup(shutil.rmtree, base, True)
        self.root = base / "root"
        self.outside = base / "outside"
        self.root.mkdir()
        self.outside.mkdir()

    def write(self, rel, data=b"x\n", base=None):
        path = (base or self.root) / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_bytes(data)
        return path

    def link(self, rel, target):
        path = self.root / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            path.symlink_to(target)
        except (OSError, NotImplementedError) as error:
            self.skipTest("cannot create a symbolic link: %s" % error)

    def codes(self, ctx):
        return [(f["code"], f["severity"], f["path"], f["line"])
                for f in core.sorted_findings(ctx.findings)]


class ContextCase(TempRootCase):

    def test_kind_never_follows_a_link(self):
        self.write("dir/file.txt")
        self.write("target/settings.gradle", base=self.outside)
        self.link("linked", self.outside / "target")
        self.link("dir/to-file", self.root / "dir" / "file.txt")
        ctx = core.Context(self.root)
        self.assertEqual(ctx.kind("."), "dir")
        self.assertEqual(ctx.kind("dir"), "dir")
        self.assertEqual(ctx.kind("dir/file.txt"), "file")
        self.assertEqual(ctx.kind("dir/to-file"), "link")
        self.assertEqual(ctx.kind("linked"), "link")
        self.assertEqual(ctx.kind("linked/settings.gradle"), "link")
        self.assertIsNone(ctx.kind("missing"))
        if hasattr(os, "mkfifo"):
            os.mkfifo(self.root / "pipe")
            self.assertEqual(ctx.kind("pipe"), "other")

    def test_paths_outside_the_root_are_refused(self):
        ctx = core.Context(self.root)
        for rel in ("../outside", "dir/../../x", "/etc/hosts", "a\\b"):
            with self.assertRaises(ValueError):
                ctx.kind(rel)
            with self.assertRaises(ValueError):
                ctx.read_text(rel, core.MAX_SCRIPT_BYTES)

    def test_read_text_decodes_and_normalises(self):
        self.write("a.txt", b"\xef\xbb\xbfone\r\ntwo\rthree\n")
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("a.txt", 100), ("one\ntwo\nthree\n", ""))
        self.assertEqual(ctx.read_text("./a.txt", 100), ("one\ntwo\nthree\n", ""))
        self.assertEqual(ctx.files_read, 1)
        self.assertEqual(ctx.findings, [])

    def test_missing_file_gives_a_reason_and_no_finding(self):
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("nothing", 100), (None, "file-missing"))
        self.assertEqual((ctx.files_read, ctx.findings), (0, []))

    def test_a_link_is_never_opened(self):
        self.write("secret.txt", base=self.outside)
        self.link("build.gradle.kts", self.outside / "secret.txt")
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "open", wraps=os.open) as opened:
            self.assertEqual(ctx.read_text("build.gradle.kts", 100), (None, "symbolic-link"))
            self.assertEqual(ctx.read_text("build.gradle.kts", 100), (None, "symbolic-link"))
        self.assertEqual(file_open_calls(opened), [])
        self.assertEqual(ctx.files_read, 0)
        self.assertEqual(self.codes(ctx),
                         [("symbolic-link-skipped", "info", "build.gradle.kts", 0)])

    def test_a_file_below_a_linked_directory_is_never_opened(self):
        self.write("proj/settings.gradle", base=self.outside)
        self.link("proj", self.outside / "proj")
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "open", wraps=os.open) as opened:
            self.assertEqual(ctx.read_text("proj/settings.gradle", 100),
                             (None, "symbolic-link"))
        self.assertEqual(file_open_calls(opened), [])

    def test_oversized_file_gives_a_reason(self):
        self.write("big.gradle", b"a" * 11)
        self.write("fits.gradle", b"a" * 10)
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("big.gradle", 10), (None, "file-too-large"))
        self.assertEqual(ctx.read_text("fits.gradle", 10), ("a" * 10, ""))
        self.assertEqual(self.codes(ctx), [("file-too-large", "warning", "big.gradle", 0)])

    def test_cached_text_is_not_returned_for_a_smaller_limit(self):
        self.write("build.gradle.kts", b"x" * 50)
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("build.gradle.kts", 100), ("x" * 50, ""))
        self.assertEqual(ctx.read_text("build.gradle.kts", 10), (None, "file-too-large"))
        self.assertEqual(ctx.read_text("build.gradle.kts", 100), ("x" * 50, ""))

    def test_rejection_under_a_small_limit_does_not_block_a_larger_read(self):
        self.write("build.gradle.kts", b"x" * 50)
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("build.gradle.kts", 10), (None, "file-too-large"))
        self.assertEqual(ctx.read_text("build.gradle.kts", 100), ("x" * 50, ""))
        self.assertEqual(ctx.read_text("build.gradle.kts", 10), (None, "file-too-large"))

    def test_size_limits(self):
        self.assertEqual((core.MAX_SCRIPT_BYTES, core.MAX_SOURCE_BYTES), (1048576, 262144))
        self.write("big.kt", b"a" * (core.MAX_SOURCE_BYTES + 1))
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("big.kt", core.MAX_SOURCE_BYTES),
                         (None, "file-too-large"))

    def test_non_utf8_file_gives_a_reason(self):
        self.write("latin.gradle", b"caf\xe9\n")
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("latin.gradle", 100), (None, "not-utf8"))
        self.assertEqual(ctx.read_text("latin.gradle", 100), (None, "not-utf8"))
        self.assertEqual(self.codes(ctx), [("not-utf8", "warning", "latin.gradle", 0)])
        self.assertEqual(ctx.files_read, 1)

    def test_directory_is_not_read(self):
        (self.root / "settings.gradle").mkdir()
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("settings.gradle", 100), (None, "not-regular-file"))
        self.assertEqual(ctx.findings, [])

    @unittest.skipIf(hasattr(os, "geteuid") and os.geteuid() == 0,
                     "the root user can read any file")
    def test_unreadable_file_gives_a_reason(self):
        path = self.write("locked.gradle")
        path.chmod(0)
        self.addCleanup(path.chmod, 0o600)
        if os.access(path, os.R_OK):
            self.skipTest("permissions are not enforced here")
        ctx = core.Context(self.root)
        self.assertEqual(ctx.read_text("locked.gradle", 100), (None, "unreadable"))
        self.assertEqual(self.codes(ctx), [("unreadable-file", "warning", "locked.gradle", 0)])

    def test_unusual_names_are_skipped_once_per_directory(self):
        self.write("dir/ok.kt")
        self.write("dir/back\\slash.kt")
        self.write("dir/new\nline.kt")
        try:
            fd = os.open(os.fsencode(self.root / "dir") + b"/bad\xff.kt",
                         os.O_CREAT | os.O_WRONLY, 0o600)
            os.close(fd)
        except OSError:
            pass
        ctx = core.Context(self.root)
        self.assertEqual(ctx.entries("dir"), [("ok.kt", "file")])
        self.assertEqual(ctx.walk("."), ["dir/ok.kt"])
        self.assertEqual(self.codes(ctx), [("unusual-file-name", "info", "dir", 0)])


class WalkCase(TempRootCase):

    def test_walk_skips_hidden_build_output_links_and_excluded_directories(self):
        for rel in ("src/main/A.kt", "src/main/b/B.kt", "src/.hidden/H.kt", "src/.H.kt",
                    "src/build/Gen.kt", "src/node_modules/x.js", "other/O.kt",
                    "keep/K.kt"):
            self.write(rel)
        self.write("far/F.kt", base=self.outside)
        self.link("src/far", self.outside / "far")
        ctx = core.Context(self.root)
        self.assertEqual(ctx.walk(".", exclude=("other",)),
                         ["keep/K.kt", "src/main/A.kt", "src/main/b/B.kt"])
        self.assertEqual(ctx.walk("src"), ["src/main/A.kt", "src/main/b/B.kt"])
        self.assertFalse(ctx.walk("src").limited)
        self.assertFalse(ctx.limit_reached)
        self.assertEqual(self.codes(ctx), [("symbolic-link-skipped", "info", "src/far", 0)])

    def test_walk_of_a_missing_directory_or_a_link_is_empty(self):
        self.write("real/A.kt")
        self.link("alias", self.root / "real")
        ctx = core.Context(self.root)
        self.assertEqual(ctx.walk("missing"), [])
        self.assertEqual(ctx.walk("alias"), [])

    def test_entry_limit(self):
        for index in range(6):
            self.write("src/F%d.kt" % index)
        ctx = core.Context(self.root)
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 3):
            found = ctx.walk("src")
        self.assertEqual(found, [])
        self.assertTrue(found.limited)
        self.assertTrue(ctx.limit_reached)
        self.assertEqual(self.codes(ctx), [("limit-reached", "warning", "src", 0)])
        self.assertEqual(core.MAX_WALK_ENTRIES, 20000)

    def test_depth_limit(self):
        self.write("a/1.kt")
        self.write("a/b/2.kt")
        self.write("a/b/c/3.kt")
        ctx = core.Context(self.root)
        with mock.patch.object(core, "MAX_DEPTH", 2):
            found = ctx.walk("a")
        self.assertEqual(found, ["a/1.kt", "a/b/2.kt"])
        self.assertTrue(found.limited)
        self.assertEqual(core.MAX_DEPTH, 12)


class UnreadableCase(TempRootCase):
    """A directory or path that cannot be examined is not an absent one."""

    def test_kind_reports_an_unexaminable_path_as_unreadable_with_a_finding(self):
        self.write("app/A.kt")
        for error in FILESYSTEM_ERRORS:
            with self.subTest(error=error):
                ctx = core.Context(self.root)
                with mock.patch.object(core.os, "stat", failing(error)):
                    self.assertEqual(ctx.kind("app"), "unreadable")
                self.assertEqual(self.codes(ctx), [("unreadable-path", "warning", "app", 0)])

    def test_kind_of_an_absent_path_is_still_none_without_a_finding(self):
        ctx = core.Context(self.root)
        self.assertIsNone(ctx.kind("nothing"))
        self.assertEqual(ctx.findings, [])

    def test_entries_of_a_directory_that_cannot_be_listed_are_incomplete(self):
        self.write("app/A.kt")
        for error in FILESYSTEM_ERRORS:
            with self.subTest(error=error):
                ctx = core.Context(self.root)
                with mock.patch.object(core.os, "scandir", failing(error)):
                    found = ctx.entries("app")
                self.assertEqual(list(found), [])
                self.assertTrue(found.incomplete)
                self.assertEqual(self.codes(ctx),
                                 [("unreadable-directory", "warning", "app", 0)])

    def test_entries_distinguishes_empty_and_absent_directories_from_unreadable_ones(self):
        (self.root / "empty").mkdir()
        ctx = core.Context(self.root)
        for name in ("empty", "absent"):
            found = ctx.entries(name)
            self.assertEqual((list(found), found.incomplete, found.truncated), ([], False, False))
        self.assertEqual(ctx.findings, [])

    def test_walk_is_incomplete_when_a_nested_directory_cannot_be_listed(self):
        self.write("src/a/A.kt")
        self.write("src/b/B.kt")
        real = os.scandir
        calls = []

        def scandir(*args, **kwargs):
            calls.append(1)
            if len(calls) == 2:
                raise PermissionError(errno.EACCES, "denied")
            return real(*args, **kwargs)

        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "scandir", scandir):
            found = ctx.walk("src")
        self.assertTrue(found.incomplete)
        self.assertFalse(found.limited)
        self.assertEqual(found.problem, "unreadable")
        self.assertEqual(len(self.codes(ctx)), 1)
        self.assertEqual(self.codes(ctx)[0][:2], ("unreadable-directory", "warning"))

    def test_gradle_root_is_unknown_when_the_nested_search_cannot_list_the_root(self):
        for error in FILESYSTEM_ERRORS:
            with self.subTest(error=error):
                ctx = core.Context(self.root)
                with mock.patch.object(core.os, "scandir", failing(error)):
                    found = discovery_workspace.discover_workspace(ctx)
                self.assertEqual(found["gradleRoot"]["status"], "unknown")
                self.assertEqual(found["gradleRoot"]["reason"], "unreadable")
                self.assertNotIn("no-gradle-project", [f["code"] for f in ctx.findings])
                self.assertIn("unreadable-directory", [f["code"] for f in ctx.findings])

    def test_wrapper_and_build_src_are_unknown_when_they_cannot_be_examined(self):
        self.write("settings.gradle.kts")
        ctx = core.Context(self.root)
        real_stat, real_open = os.stat, os.open

        def stat(name, *args, **kwargs):
            if name == "buildSrc":
                raise PermissionError(errno.EACCES, "denied")
            return real_stat(name, *args, **kwargs)

        def opener(name, *args, **kwargs):
            if name == "gradle":
                raise PermissionError(errno.EACCES, "denied")
            return real_open(name, *args, **kwargs)

        with mock.patch.object(core.os, "stat", stat), mock.patch.object(core.os, "open", opener):
            found = discovery_workspace.discover_workspace(ctx)
        self.assertEqual(found["wrapper"]["status"], "unknown")
        self.assertEqual(found["wrapper"]["reason"], "unreadable")
        self.assertEqual(found["buildSrc"]["status"], "unknown")
        self.assertEqual(found["buildSrc"]["reason"], "unreadable")


class SwapHook:
    """Replaces a directory below the root with a link to another directory
    exactly once, just before the first call of a wrapped os function whose
    trigger returns True: the moment between a check and the use it guards."""

    def __init__(self, case, name):
        self.case = case
        self.name = name
        self.done = False

    def swap(self):
        if self.done:
            return
        self.done = True
        real = self.case.root / self.name
        real.rename(self.case.root / (self.name + "-moved"))
        real.symlink_to(self.case.outside / self.name)


class RaceCase(TempRootCase):
    """A directory replaced by a link between a check and its use."""

    def setUp(self):
        super().setUp()
        self.write("app/build.gradle", b"INSIDE\n")
        self.write("app/Inside.kt", b"x\n")
        self.write("app/build.gradle", b"OUTSIDE\n", base=self.outside)
        self.write("app/Outside.kt", b"x\n", base=self.outside)
        try:
            (self.outside / "probe").symlink_to(self.outside)
        except (OSError, NotImplementedError) as error:
            self.skipTest("cannot create a symbolic link: %s" % error)

    def swapping_open(self, trigger):
        """A replacement for os.open that swaps app first when trigger(path,
        flags) is true."""
        hook = SwapHook(self, "app")
        real = os.open

        def patched(path, flags, *args, **kwargs):
            if trigger(str(path), flags):
                hook.swap()
            return real(path, flags, *args, **kwargs)

        return patched, hook

    def test_read_text_rejects_parent_symlink_swapped_after_check(self):
        patched, hook = self.swapping_open(
            lambda path, flags: path.endswith("build.gradle")
            and not flags & os.O_DIRECTORY)
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "open", patched):
            text, reason = ctx.read_text("app/build.gradle", 1024)
        self.assertTrue(hook.done)
        self.assertNotIn("OUTSIDE", text or "")
        self.assertEqual((text, reason), ("INSIDE\n", ""))

    def test_read_text_refuses_directory_swapped_before_it_is_opened(self):
        patched, hook = self.swapping_open(
            lambda path, flags: (path == "app" and bool(flags & os.O_DIRECTORY))
            or path.endswith("app/build.gradle"))
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "open", patched):
            result = ctx.read_text("app/build.gradle", 1024)
        self.assertTrue(hook.done)
        self.assertEqual(result, (None, "symbolic-link"))
        self.assertEqual(ctx.files_read, 0)

    def test_deeper_component_swapped_for_a_link_is_never_followed(self):
        self.write("app/src/main/A.kt", b"INSIDE\n")
        self.write("app/src/main/A.kt", b"OUTSIDE\n", base=self.outside)
        patched, hook = self.swapping_open(
            lambda path, flags: path == "src" and bool(flags & os.O_DIRECTORY))
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "open", patched):
            text, _ = ctx.read_text("app/src/main/A.kt", 1024)
        self.assertTrue(hook.done)
        self.assertEqual(text, "INSIDE\n")

    def swapping_listing(self):
        hook = SwapHook(self, "app")
        real_listdir, real_scandir = os.listdir, os.scandir

        def listdir(path=".", *args, **kwargs):
            hook.swap()
            return real_listdir(path, *args, **kwargs)

        def scandir(path=".", *args, **kwargs):
            hook.swap()
            return real_scandir(path, *args, **kwargs)

        return listdir, scandir, hook

    def test_entries_lists_the_opened_directory_when_it_is_swapped_for_a_link(self):
        listdir, scandir, hook = self.swapping_listing()
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "listdir", listdir, create=True), \
                mock.patch.object(core.os, "scandir", scandir):
            found = ctx.entries("app")
        self.assertTrue(hook.done)
        self.assertEqual([name for name, _ in found], ["Inside.kt", "build.gradle"])

    def test_walk_never_lists_files_of_a_directory_swapped_for_a_link(self):
        listdir, scandir, hook = self.swapping_listing()
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "listdir", listdir, create=True), \
                mock.patch.object(core.os, "scandir", scandir):
            found = ctx.walk("app")
        self.assertTrue(hook.done)
        self.assertEqual(list(found), ["app/Inside.kt", "app/build.gradle"])

    def test_every_open_and_stat_is_relative_to_a_descriptor(self):
        self.write("app/src/main/B.kt", b"x\n")
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "open", wraps=os.open) as opened, \
                mock.patch.object(core.os, "stat", wraps=os.stat) as stated, \
                mock.patch.object(core.os, "lstat", wraps=os.lstat) as lstated:
            ctx.read_text("app/src/main/B.kt", 100)
            ctx.walk("app")
            ctx.kind("app/src")
        self.assertTrue(opened.call_args_list)
        self.assertTrue(all("dir_fd" in call.kwargs for call in opened.call_args_list))
        self.assertTrue(stated.call_args_list)
        self.assertTrue(all("dir_fd" in call.kwargs and call.kwargs["follow_symlinks"] is False
                            for call in stated.call_args_list))
        lstated.assert_not_called()

    def test_context_refuses_to_run_without_descriptor_relative_access(self):
        for name in ("supports_dir_fd", "supports_fd"):
            with self.subTest(missing=name):
                with mock.patch.object(core.os, name, frozenset()):
                    with self.assertRaises(core.UnsafePlatformError):
                        core.Context(self.root)

    def test_context_refuses_to_run_without_no_follow_open_flags(self):
        for flag in ("O_NOFOLLOW", "O_DIRECTORY"):
            with self.subTest(missing=flag):
                with mock.patch.object(core.os, flag, create=True):
                    delattr(core.os, flag)
                    with self.assertRaises(core.UnsafePlatformError):
                        core.Context(self.root)

    def test_closed_context_releases_its_root_descriptor(self):
        ctx = core.Context(self.root)
        ctx.close()
        ctx.close()
        with self.assertRaises(Exception):
            ctx.read_text("app/build.gradle", 100)


class CountingScan:
    """A scandir result that counts the entries taken from it."""

    def __init__(self, inner, counter):
        self.inner = inner
        self.counter = counter

    def __enter__(self):
        self.inner.__enter__()
        return self

    def __exit__(self, *exc_info):
        return self.inner.__exit__(*exc_info)

    def __iter__(self):
        return self

    def __next__(self):
        entry = next(iter(self.inner))
        self.counter.append(entry.name)
        return entry


def examined_names(*mocks, prefix):
    """The names starting with prefix that were given to a wrapped stat or
    lstat, whether as a bare name or as the last part of a path."""
    return [os.path.basename(str(call.args[0])) for mocked in mocks
            for call in mocked.call_args_list
            if os.path.basename(str(call.args[0])).startswith(prefix)]


class BoundedEnumerationCase(TempRootCase):
    """The entry limit bounds the work done on a directory."""

    def counting(self):
        taken = []
        real = os.scandir
        return taken, lambda *a, **k: CountingScan(real(*a, **k), taken)

    def test_entries_reads_no_more_names_than_the_limit_allows(self):
        for index in range(300):
            self.write("big/F%03d.kt" % index)
        taken, scandir = self.counting()
        ctx = core.Context(self.root)
        with mock.patch.object(core.os, "scandir", scandir), \
                mock.patch.object(core.os, "stat", wraps=os.stat) as stated, \
                mock.patch.object(core.os, "lstat", wraps=os.lstat) as lstated:
            found = ctx.entries("big", 5)
        self.assertEqual(len(taken), 6)
        self.assertEqual(list(found), [])
        self.assertTrue(found.truncated)
        self.assertEqual(examined_names(stated, lstated, prefix="F"), [])
        self.assertEqual(self.codes(ctx), [("limit-reached", "warning", "big", 0)])

    def test_walk_makes_no_metadata_call_for_a_directory_over_the_limit(self):
        for index in range(100):
            self.write("src/F%03d.kt" % index)
        ctx = core.Context(self.root)
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 10), \
                mock.patch.object(core.os, "stat", wraps=os.stat) as stated, \
                mock.patch.object(core.os, "lstat", wraps=os.lstat) as lstated:
            found = ctx.walk("src")
        self.assertTrue(found.limited)
        self.assertEqual(examined_names(stated, lstated, prefix="F"), [])

    def test_walk_enters_nothing_after_the_budget_is_spent(self):
        for name in ("a", "b", "c"):
            self.write("src/%s/F.kt" % name)
        ctx = core.Context(self.root)
        listed = []
        real = ctx.entries

        def spy(rel, *args, **kwargs):
            listed.append(rel)
            return real(rel, *args, **kwargs)

        ctx.entries = spy
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 2):
            found = ctx.walk("src")
        self.assertEqual(listed, ["src"])
        self.assertTrue(found.limited)
        self.assertEqual(list(found), [])

    def test_walk_stops_descending_when_a_later_directory_exceeds_the_budget(self):
        self.write("src/a/1.kt")
        self.write("src/a/2.kt")
        for index in range(20):
            self.write("src/b/G%02d.kt" % index)
        self.write("src/c/3.kt")
        ctx = core.Context(self.root)
        listed = []
        real = ctx.entries

        def spy(rel, *args, **kwargs):
            listed.append(rel)
            return real(rel, *args, **kwargs)

        ctx.entries = spy
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 8):
            found = ctx.walk("src")
        self.assertEqual(listed, ["src", "src/a", "src/b"])
        self.assertEqual(list(found), ["src/a/1.kt", "src/a/2.kt"])
        self.assertTrue(found.limited)

    def test_nested_gradle_root_search_is_bounded(self):
        for index in range(50):
            (self.root / ("d%02d" % index)).mkdir()
        taken, scandir = self.counting()
        ctx = core.Context(self.root)
        with mock.patch.object(core, "MAX_WALK_ENTRIES", 5), \
                mock.patch.object(core.os, "scandir", scandir), \
                mock.patch.object(core.os, "stat", wraps=os.stat) as stated, \
                mock.patch.object(core.os, "lstat", wraps=os.lstat) as lstated:
            found = discovery_workspace.discover_workspace(ctx)
        self.assertLessEqual(len(taken), 6)
        self.assertEqual(examined_names(stated, lstated, prefix="d"), [])
        self.assertEqual(found["gradleRoot"]["status"], "unknown")
        self.assertEqual(found["gradleRoot"]["reason"], "limit-reached")
        self.assertNotIn("no-gradle-project", [f["code"] for f in ctx.findings])
        self.assertTrue(ctx.limit_reached)


class ObservationCase(unittest.TestCase):

    def test_detected_needs_evidence_and_no_reason(self):
        with self.assertRaises(ValueError):
            core.observation("detected", "x")
        with self.assertRaises(ValueError):
            core.observation("detected", "x", "why", [core.evidence("a", 0, "build-file")])

    def test_other_statuses_need_a_reason_and_no_value(self):
        for status in ("not-detected", "unknown"):
            with self.assertRaises(ValueError):
                core.observation(status)
            with self.assertRaises(ValueError):
                core.observation(status, "x", "file-missing")
            self.assertEqual(core.observation(status, reason="file-missing"),
                             {"status": status, "value": "", "reason": "file-missing",
                              "evidence": []})

    def test_bad_status_reason_and_evidence_are_refused(self):
        with self.assertRaises(ValueError):
            core.observation("maybe", reason="x")
        with self.assertRaises(ValueError):
            core.observation("unknown", reason="Not Valid")
        for args in (("/abs", 0, "build-file"), ("", 0, "build-file"),
                     ("a", -1, "build-file"), ("a", 0, "Bad Rule")):
            with self.assertRaises(ValueError):
                core.evidence(*args)

    def test_evidence_is_sorted_unique_and_cut_to_five(self):
        items = [core.evidence("f%d" % (9 - i), i, "build-file") for i in range(8)]
        items.append(core.evidence("f9", 0, "build-file"))
        result = core.observation("detected", "v", evidence=items)
        self.assertEqual([(e["path"], e["line"]) for e in result["evidence"]],
                         [("f2", 7), ("f3", 6), ("f4", 5), ("f5", 4), ("f6", 3)])
        self.assertEqual(core.MAX_EVIDENCE, 5)

    def test_count_observation_refuses_negative_and_boolean_counts(self):
        for status, reason in (("unknown", "unreadable"), ("not-detected", "no-source")):
            for bad in (-1, True, False, 1.0, "1", None, 2):
                with self.subTest(status=status, count=bad):
                    with self.assertRaises(ValueError):
                        core.count_observation(status, bad, reason=reason)
        with self.assertRaises(ValueError):
            core.count_observation("detected", -3, evidence=[core.evidence("a", 0, "r")])
        with self.assertRaises(ValueError):
            core.count_observation("detected", True, evidence=[core.evidence("a", 0, "r")])
        self.assertEqual(core.count_observation("unknown", 0, reason="unreadable")["fileCount"], 0)

    def test_count_observation(self):
        proof = [core.evidence("a.kt", 0, "kotlin-source")]
        self.assertEqual(core.count_observation("detected", 2, evidence=proof),
                         {"status": "detected", "fileCount": 2, "reason": "",
                          "evidence": proof})
        with self.assertRaises(ValueError):
            core.count_observation("detected", 0, evidence=proof)
        with self.assertRaises(ValueError):
            core.count_observation("not-detected", 1, "no-kotlin-source")
        with self.assertRaises(ValueError):
            core.count_observation("unknown")

    def test_findings(self):
        with self.assertRaises(ValueError):
            core.finding("x", "fatal", ".", 0, "m")
        with self.assertRaises(ValueError):
            core.finding("x", "info", "/abs", 0, "m")
        with self.assertRaises(ValueError):
            core.finding("x", "info", ".", 0, "")
        items = [core.finding("b", "info", "z", 0, "m"), core.finding("a", "info", "z", 0, "m"),
                 core.finding("c", "info", ".", 3, "m")]
        self.assertEqual([f["code"] for f in core.sorted_findings(items)], ["c", "a", "b"])
        for item in items:
            self.assertFalse(profile_fragment_failures("finding", item))

    def test_constants_equal_the_schema(self):
        schema = schema_for("profile")
        defs = schema["$defs"]
        self.assertEqual(core.SCHEMA_VERSION, schema["properties"]["schemaVersion"]["const"])
        self.assertEqual(core.TOOL, schema["properties"]["tool"]["const"])
        self.assertEqual(core.STATUSES, tuple(defs["status"]["enum"]))
        self.assertEqual(core.SEVERITIES, tuple(defs["finding"]["properties"]["severity"]["enum"]))
        self.assertEqual(core.ENVIRONMENT_SUPPORT,
                         tuple(defs["environmentEntry"]["properties"]["support"]["enum"]))
        self.assertEqual(core.PROFILE_SUPPORT,
                         tuple(defs["support"]["properties"]["status"]["enum"]))
        self.assertEqual(core.TEST_SOURCE_KINDS,
                         tuple(defs["testSourceSet"]["properties"]["kind"]["enum"]))
        self.assertEqual(core.MAX_ITEMS, 500)


def det(value, *proof):
    return core.observation("detected", value,
                            evidence=[core.evidence(p, 0, r) for p, r in proof])


def nd(reason):
    return core.observation("not-detected", reason=reason)


def unk(reason, *proof):
    return core.observation("unknown", reason=reason,
                            evidence=[core.evidence(p, 0, r) for p, r in proof])


NO_ROOT = unk("no-gradle-root")
KTS_SETTINGS = ("settings.gradle.kts", "settings-file")
KTS_BUILD = ("build.gradle.kts", "build-file")


def kotlin_dsl(*paths):
    return det("kotlin", *[(p, "kotlin-dsl-file") for p in paths])


EXPECTED = {
    "single-kts": ({
        "gradleRoot": det(".", KTS_SETTINGS),
        "settingsFile": det("settings.gradle.kts", KTS_SETTINGS),
        "rootBuildFile": det("build.gradle.kts", KTS_BUILD),
        "dsl": kotlin_dsl("build.gradle.kts", "settings.gradle.kts"),
        "wrapper": det(WRAPPER, (WRAPPER, "wrapper-properties"), ("gradlew", "wrapper-script")),
        "buildSrc": nd("not-present"),
    }, []),
    "multi-groovy": ({
        "gradleRoot": det(".", ("settings.gradle", "settings-file")),
        "settingsFile": det("settings.gradle", ("settings.gradle", "settings-file")),
        "rootBuildFile": det("build.gradle", ("build.gradle", "build-file")),
        "dsl": det("groovy", ("build.gradle", "groovy-dsl-file"),
                   ("settings.gradle", "groovy-dsl-file")),
        "wrapper": det(WRAPPER, (WRAPPER, "wrapper-properties")),
        "buildSrc": det("buildSrc", ("buildSrc", "buildsrc-directory")),
    }, []),
    "multi-kts": ({
        "gradleRoot": det(".", KTS_SETTINGS),
        "settingsFile": det("settings.gradle.kts", KTS_SETTINGS),
        "rootBuildFile": det("build.gradle.kts", KTS_BUILD),
        "dsl": kotlin_dsl("build.gradle.kts", "settings.gradle.kts"),
        "wrapper": det(WRAPPER, (WRAPPER, "wrapper-properties"), ("gradlew", "wrapper-script")),
        "buildSrc": nd("not-present"),
    }, []),
    "no-settings": ({
        "gradleRoot": det(".", KTS_BUILD),
        "settingsFile": unk("file-missing"),
        "rootBuildFile": det("build.gradle.kts", KTS_BUILD),
        "dsl": kotlin_dsl("build.gradle.kts"),
        "wrapper": nd("not-present"),
        "buildSrc": nd("not-present"),
    }, [("settings-file-missing", "warning", ".", 0)]),
    "missing-files": ({
        "gradleRoot": det(".", KTS_SETTINGS),
        "settingsFile": det("settings.gradle.kts", KTS_SETTINGS),
        "rootBuildFile": nd("not-present"),
        "dsl": kotlin_dsl("settings.gradle.kts"),
        "wrapper": nd("not-present"),
        "buildSrc": nd("not-present"),
    }, []),
    "not-gradle": ({
        "gradleRoot": NO_ROOT, "settingsFile": NO_ROOT, "rootBuildFile": NO_ROOT,
        "dsl": NO_ROOT, "wrapper": NO_ROOT, "buildSrc": NO_ROOT,
    }, [("unsupported-build-system", "unsupported", "pom.xml", 0)]),
    "multiple-roots": ({
        "gradleRoot": unk("ambiguous", ("client/settings.gradle.kts", "settings-file"),
                          ("server/settings.gradle", "settings-file")),
        "settingsFile": NO_ROOT, "rootBuildFile": NO_ROOT,
        "dsl": NO_ROOT, "wrapper": NO_ROOT, "buildSrc": NO_ROOT,
    }, [("multiple-gradle-roots", "unsupported", "client/settings.gradle.kts", 0),
        ("multiple-gradle-roots", "unsupported", "server/settings.gradle", 0)]),
    "nested-root": ({
        "gradleRoot": det("android", ("android/settings.gradle.kts", "settings-file")),
        "settingsFile": det("android/settings.gradle.kts",
                            ("android/settings.gradle.kts", "settings-file")),
        "rootBuildFile": det("android/build.gradle.kts",
                             ("android/build.gradle.kts", "build-file")),
        "dsl": kotlin_dsl("android/build.gradle.kts", "android/settings.gradle.kts"),
        "wrapper": det("android/" + WRAPPER, ("android/" + WRAPPER, "wrapper-properties")),
        "buildSrc": nd("not-present"),
    }, [("nested-gradle-root", "info", "android", 0)]),
    "unsupported-structure": ({
        "gradleRoot": det(".", KTS_SETTINGS),
        "settingsFile": det("settings.gradle.kts", KTS_SETTINGS),
        "rootBuildFile": nd("not-present"),
        "dsl": kotlin_dsl("settings.gradle.kts"),
        "wrapper": nd("not-present"),
        "buildSrc": nd("not-present"),
    }, []),
    "conflicting-settings": ({
        "gradleRoot": det(".", ("settings.gradle", "settings-file"), KTS_SETTINGS),
        "settingsFile": unk("ambiguous", ("settings.gradle", "settings-file"), KTS_SETTINGS),
        "rootBuildFile": nd("not-present"),
        "dsl": det("mixed", ("settings.gradle", "groovy-dsl-file"),
                   ("settings.gradle.kts", "kotlin-dsl-file")),
        "wrapper": nd("not-present"),
        "buildSrc": nd("not-present"),
    }, [("conflicting-settings-files", "unsupported", ".", 0)]),
}


def findings_of(ctx):
    return [(f["code"], f["severity"], f["path"], f["line"])
            for f in core.sorted_findings(ctx.findings)]


class WorkspaceFixtureCase(unittest.TestCase):
    """Every row of the expected workspace table, on a copy of each fixture."""

    @classmethod
    def setUpClass(cls):
        cls.results = {}
        for name in FIXTURE_NAMES:
            path = materialize(name)
            try:
                ctx = core.Context(path)
                workspace = discovery_workspace.discover_workspace(ctx)
                files = {p.relative_to(path).as_posix() for p in path.rglob("*")}
                cls.results[name] = (workspace, ctx, files)
            finally:
                shutil.rmtree(path, True)

    def test_expected_values_and_findings(self):
        self.assertEqual(sorted(EXPECTED), sorted(FIXTURE_NAMES))
        for name, (workspace, findings) in EXPECTED.items():
            with self.subTest(name):
                actual, ctx, _ = self.results[name]
                self.assertEqual(actual, workspace)
                self.assertEqual(list(actual), list(discovery_workspace.FIELDS))
                self.assertEqual(findings_of(ctx), findings)

    def test_every_field_is_present_and_unknowns_have_a_reason(self):
        for name, (workspace, _, _) in self.results.items():
            for field in discovery_workspace.FIELDS:
                with self.subTest(name, field=field):
                    item = workspace[field]
                    self.assertIn(item["status"], core.STATUSES)
                    if item["status"] != "detected":
                        self.assertEqual(item["value"], "")
                        self.assertTrue(item["reason"])

    def test_detected_values_have_evidence_with_existing_relative_paths(self):
        for name, (workspace, _, files) in self.results.items():
            for field, item in workspace.items():
                for proof in item["evidence"]:
                    with self.subTest(name, field=field, path=proof["path"]):
                        self.assertFalse(proof["path"].startswith("/"))
                        self.assertNotIn("..", proof["path"].split("/"))
                        self.assertIn(proof["path"], files)
                        self.assertEqual(proof["line"], 0)
                if item["status"] == "detected":
                    self.assertTrue(item["evidence"], (name, field))

    def test_workspace_fragments_and_findings_are_schema_valid(self):
        for name, (workspace, ctx, _) in self.results.items():
            with self.subTest(name):
                self.assertEqual(profile_fragment_failures("workspace", workspace), set())
                for item in ctx.findings:
                    self.assertEqual(profile_fragment_failures("finding", item), set())

    def test_no_file_content_is_read(self):
        for name, (_, ctx, _) in self.results.items():
            self.assertEqual(ctx.files_read, 0, name)

    def test_discovery_is_deterministic(self):
        path = materialize("multiple-roots")
        self.addCleanup(shutil.rmtree, path, True)
        first, second = core.Context(path), core.Context(path)
        self.assertEqual(discovery_workspace.discover_workspace(first),
                         discovery_workspace.discover_workspace(second))
        self.assertEqual(first.findings, second.findings)


class WorkspaceRuntimeCase(TempRootCase):
    """Layouts created at run time: links, other build systems, search depth."""

    def discover(self):
        ctx = core.Context(self.root)
        workspace = discovery_workspace.discover_workspace(ctx)
        self.assertEqual(profile_fragment_failures("workspace", workspace), set())
        return workspace, ctx

    def test_link_to_a_directory_holding_a_settings_file_is_not_followed(self):
        self.write("proj/settings.gradle.kts", base=self.outside)
        self.link("app", self.outside / "proj")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["gradleRoot"], NO_ROOT)
        self.assertEqual(self.codes(ctx), [("no-gradle-project", "unsupported", ".", 0),
                                           ("symbolic-link-skipped", "info", "app", 0)])

    def test_link_as_root_build_file(self):
        self.write("settings.gradle.kts")
        self.write("build.gradle.kts", base=self.outside)
        self.link("build.gradle.kts", self.outside / "build.gradle.kts")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["rootBuildFile"], unk("symbolic-link"))
        self.assertEqual(workspace["dsl"], kotlin_dsl("settings.gradle.kts"))
        self.assertEqual(self.codes(ctx),
                         [("symbolic-link-skipped", "info", "build.gradle.kts", 0)])

    def test_linked_wrapper_and_build_src(self):
        self.write("settings.gradle")
        self.write("gradle-wrapper.properties", base=self.outside)
        (self.outside / "src").mkdir()
        self.link(WRAPPER, self.outside / "gradle-wrapper.properties")
        self.link("buildSrc", self.outside / "src")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["wrapper"], unk("symbolic-link"))
        self.assertEqual(workspace["buildSrc"], unk("symbolic-link"))
        self.assertEqual(self.codes(ctx),
                         [("symbolic-link-skipped", "info", "buildSrc", 0),
                          ("symbolic-link-skipped", "info", WRAPPER, 0)])

    def test_two_root_build_files_and_both_wrapper_scripts(self):
        self.write("build.gradle")
        self.write("build.gradle.kts")
        self.write(WRAPPER)
        self.write("gradlew")
        self.write("gradlew.bat")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["gradleRoot"],
                         det(".", ("build.gradle", "build-file"), KTS_BUILD))
        self.assertEqual(workspace["rootBuildFile"],
                         unk("ambiguous", ("build.gradle", "build-file"), KTS_BUILD))
        self.assertEqual(workspace["dsl"]["value"], "mixed")
        self.assertEqual(workspace["wrapper"],
                         det(WRAPPER, (WRAPPER, "wrapper-properties"),
                             ("gradlew", "wrapper-script"), ("gradlew.bat", "wrapper-script")))
        self.assertEqual(self.codes(ctx), [("settings-file-missing", "warning", ".", 0)])

    def test_other_build_systems_in_order(self):
        cases = (({"BUCK"}, "BUCK"), ({"MODULE.bazel", "BUILD.bazel"}, "MODULE.bazel"),
                 ({"WORKSPACE.bazel", "pom.xml"}, "pom.xml"), ({"WORKSPACE"}, "WORKSPACE"))
        for names, first in cases:
            with self.subTest(first):
                for path in list(self.root.iterdir()):
                    path.unlink()
                for name in names:
                    self.write(name)
                workspace, ctx = self.discover()
                self.assertEqual(workspace, {f: NO_ROOT for f in discovery_workspace.FIELDS})
                self.assertEqual(self.codes(ctx),
                                 [("unsupported-build-system", "unsupported", first, 0)])

    def test_empty_directory_is_not_a_gradle_project(self):
        self.write("README.md")
        workspace, ctx = self.discover()
        self.assertEqual(workspace, {f: NO_ROOT for f in discovery_workspace.FIELDS})
        self.assertEqual(self.codes(ctx), [("no-gradle-project", "unsupported", ".", 0)])

    def test_root_two_levels_below(self):
        self.write("apps/mobile/settings.gradle")
        self.write("apps/mobile/build.gradle.kts")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["gradleRoot"],
                         det("apps/mobile", ("apps/mobile/settings.gradle", "settings-file")))
        self.assertEqual(workspace["dsl"]["value"], "mixed")
        self.assertEqual(self.codes(ctx), [("nested-gradle-root", "info", "apps/mobile", 0)])

    def test_the_shallowest_level_decides(self):
        self.write("one/settings.gradle.kts")
        self.write("deep/two/settings.gradle.kts")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["gradleRoot"]["value"], "one")
        self.assertEqual(self.codes(ctx), [("nested-gradle-root", "info", "one", 0)])

    def test_nothing_deeper_than_two_levels_or_in_skipped_directories(self):
        for rel in ("a/b/c/settings.gradle", ".git/settings.gradle", "build/settings.gradle",
                    "node_modules/settings.gradle", "x/.cache/settings.gradle",
                    "x/build/settings.gradle"):
            self.write(rel)
        workspace, ctx = self.discover()
        self.assertEqual(workspace["gradleRoot"], NO_ROOT)
        self.assertEqual(self.codes(ctx), [("no-gradle-project", "unsupported", ".", 0)])

    def test_conflicting_settings_in_a_nested_root(self):
        self.write("android/settings.gradle")
        self.write("android/settings.gradle.kts")
        workspace, ctx = self.discover()
        self.assertEqual(workspace["settingsFile"]["reason"], "ambiguous")
        self.assertEqual(self.codes(ctx),
                         [("conflicting-settings-files", "unsupported", "android", 0),
                          ("nested-gradle-root", "info", "android", 0)])


if __name__ == "__main__":
    unittest.main()
