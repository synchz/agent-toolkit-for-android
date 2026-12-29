#!/usr/bin/env python3
"""Fixture tests for validate_toolkit.py.

Usage:
    python scripts/test_validate_toolkit.py

Each test copies the real toolkit into a temporary directory, applies one
deliberate defect and asserts that the validator reports it. Nothing in the
working tree is modified. Standard library only.
"""

import ast
import contextlib
import errno
import hashlib
import importlib.util
import io
import json
import os
import re
import shutil
import subprocess
import sys
import sysconfig
import tempfile
import textwrap
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import validate_toolkit  # noqa: E402

SKILL = ".claude/skills/android-select-architecture/SKILL.md"
SKILL_REF = ".claude/skills/android-select-architecture/references/clean-architecture.md"
INSPECT_SKILL = ".claude/skills/android-inspect-project/SKILL.md"
INSPECT_SKILL_REF = ".claude/skills/android-inspect-project/references/profile-fields.md"
AGENT = ".claude/agents/android-architect.md"
# Skills and agents of the UI pipeline (increment 4), as distributed.
UI_PIPELINE_AGENTS = [".claude/agents/%s.md" % name
                      for name in ("test-engineer", "ui-impl", "ui-test-writer")]
UI_PIPELINE_ASSETS = UI_PIPELINE_AGENTS + [
    ".claude/skills/android-accessibility/SKILL.md",
    ".claude/skills/android-ui-engineering/SKILL.md",
    ".claude/skills/compose-ui-testing-patterns/SKILL.md",
    ".claude/skills/compose-ui-testing-patterns/references/ui-test-request.md",
    ".claude/skills/jetpack-compose/SKILL.md",
    ".claude/skills/jetpack-compose/references/motion-tokens.md",
    ".claude/skills/mobile-verification/SKILL.md",
    ".claude/skills/mobile-verification/references/visual-diff-spec.md",
    ".claude/skills/ui-from-image/SKILL.md",
    ".claude/skills/ui-from-image/references/screen-request.md",
]

# The core specialists of increment 5: one file each, no supporting file.
SPECIALIST_AGENTS = [
    ".claude/agents/android-build-resolver.md",
    ".claude/agents/android-code-fixer.md",
    ".claude/agents/android-developer.md",
    ".claude/agents/android-release-engineer.md",
    ".claude/agents/android-reviewer.md",
    ".claude/agents/android-security-reviewer.md",
    ".claude/agents/data-impl.md",
    ".claude/agents/feature-planner.md",
    ".claude/agents/mobile-performance-reviewer.md",
    ".claude/agents/room-migration-planner.md",
    ".claude/agents/unit-test-writer.md",
    ".claude/agents/wiring-impl.md",
]
SPECIALIST_SKILLS = [
    ".claude/skills/adaptive/SKILL.md",
    ".claude/skills/android-background-work/SKILL.md",
    ".claude/skills/ci-cd-and-automation/SKILL.md",
    ".claude/skills/code-review-and-quality/SKILL.md",
    ".claude/skills/coroutines-patterns/SKILL.md",
    ".claude/skills/debugging-and-error-recovery/SKILL.md",
    ".claude/skills/deprecation-and-migration/SKILL.md",
    ".claude/skills/documentation-and-adrs/SKILL.md",
    ".claude/skills/expect-actual/SKILL.md",
    ".claude/skills/feature-vertical-slice/SKILL.md",
    ".claude/skills/fundamentals/SKILL.md",
    ".claude/skills/gradle-build/SKILL.md",
    ".claude/skills/gradle-troubleshooting/SKILL.md",
    ".claude/skills/hilt-di/SKILL.md",
    ".claude/skills/kotlin-api-design/SKILL.md",
    ".claude/skills/localization-patterns/SKILL.md",
    ".claude/skills/material3/SKILL.md",
    ".claude/skills/ml-kit-genai-decision/SKILL.md",
    ".claude/skills/mobile-memory/SKILL.md",
    ".claude/skills/modularization/SKILL.md",
    ".claude/skills/navigation/SKILL.md",
    ".claude/skills/networking/SKILL.md",
    ".claude/skills/observability-and-instrumentation/SKILL.md",
    ".claude/skills/offline-first/SKILL.md",
    ".claude/skills/orchestrate/SKILL.md",
    ".claude/skills/performance-optimization/SKILL.md",
    ".claude/skills/planning-and-task-breakdown/SKILL.md",
    ".claude/skills/platform/SKILL.md",
    ".claude/skills/room/SKILL.md",
    ".claude/skills/security-and-hardening/SKILL.md",
    ".claude/skills/shipping-and-launch/SKILL.md",
    ".claude/skills/testing/SKILL.md",
    ".claude/skills/viewmodel-stateflow/SKILL.md",
]
# The Android CLI and Compose performance skills, each with one reference.
ANDROID_CLI_ASSETS = [
    ".claude/skills/android-cli/SKILL.md",
    ".claude/skills/android-cli/references/android-cli-commands.md",
    ".claude/skills/jetpack-compose-performance/SKILL.md",
    ".claude/skills/jetpack-compose-performance/references/compose-performance-categories.md",
]

def _git_supports_audit_options():
    """True when git is installed and accepts the validator's read options,
    probed rather than inferred from a version number (otherwise the
    validator uses tree mode)."""
    if shutil.which("git") is None:
        return False
    try:
        probe = subprocess.run(
            ["git"] + validate_toolkit.GIT_READ_OPTIONS + ["version"],
            capture_output=True, text=True)
    except OSError:
        return False
    return probe.returncode == 0


HAS_GIT = _git_supports_audit_options()


def fake_secrets():
    """(rule, synthetic value) pairs. Every value is assembled from fragments
    at runtime so that no complete secret-like string exists in this file."""
    return [
        ("secret-private-key",
         "-" * 5 + "BEGIN " + "OPENSSH " + "PRIVATE" + " KEY" + "-" * 5),
        ("secret-private-key",
         "-" * 5 + "BEGIN " + "RSA " + "PRIVATE" + " KEY" + "-" * 5),
        ("secret-github-token", "gh" + "p_" + "A1b2" * 9),
        ("secret-github-token", "github" + "_pat_" + "Z9y8_" * 5),
        ("secret-anthropic-key", "sk-" + "ant-" + "api03-" + "Xy9_" * 6),
        ("secret-aws-key-id", "AK" + "IA" + "Q" * 16),
        ("secret-google-api-key", "AI" + "za" + "Sy" + "B7c-" * 8 + "D"),
        ("secret-assignment", "pass" + "word = " + '"' + "hunter2" + "-x9Q" + '"'),
        ("secret-assignment", "store" + "Password " + "'" + "s3cr" * 3 + "'"),
    ]


def fingerprint(text):
    return hashlib.sha256(text.encode("utf-8")).hexdigest()[:12]


# The AAT-STRUCT-131 warnings of the real repository: two agents whose
# preloaded SKILL.md content is above 24 KiB and below 32 KiB, both unchanged
# by the wiring catalog (docs/features/orch-02-skill-wiring.md). Every fixture
# is a copy of the repository, so tests of other rules that compare all
# findings leave exactly these out; WiringRulesCase asserts that they exist.
BUDGET_WARNING_PATHS = (
    ".claude/agents/mobile-performance-reviewer.md",
    "packs/pack-specialist-devices/agents/device-form-factor-reviewer.md",
)


def is_budget_warning(diagnostic):
    return (diagnostic["ruleId"] == "AAT-STRUCT-131" and diagnostic["severity"] == "warning"
            and diagnostic["path"] in BUDGET_WARNING_PATHS)


def without_budget_warnings(diagnostics):
    return [d for d in diagnostics if not is_budget_warning(d)]


def without_budget_warning_lines(lines):
    """Text output lines or warning strings without the known budget
    warnings."""
    return [line for line in lines
            if not ("[AAT-STRUCT-131]" in line or "preloaded skill content is" in line)
            or not any(path in line for path in BUDGET_WARNING_PATHS)]


NETWORK_MODULES = {"socket", "ssl", "http", "urllib.request", "ftplib", "smtplib",
                   "poplib", "imaplib", "telnetlib", "xmlrpc", "asyncio"}
ENVIRONMENT_NAMES = {"environ", "environb", "getenv", "getenvb", "putenv"}


def environment_or_network_uses(source):
    """Return descriptions of environment reads and network imports. Names
    bound to the os module by 'import os' or 'import os as x' are tracked, and
    for 'from pkg import member' the qualified member (pkg.member) is checked
    as well as the package."""
    def is_network(module):
        return any(module == n or module.startswith(n + ".") for n in NETWORK_MODULES)

    tree = ast.parse(source)
    os_names = {"os"}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            os_names.update(alias.asname for alias in node.names
                            if alias.name == "os" and alias.asname)
    found = []
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            found += ["import %s" % a.name for a in node.names if is_network(a.name)]
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            if node.module == "os":
                found += ["from os import %s" % a.name for a in node.names
                          if a.name in ENVIRONMENT_NAMES]
            if is_network(node.module):
                found.append("import %s" % node.module)
            else:
                found += ["import %s.%s" % (node.module, a.name)
                          for a in node.names
                          if is_network("%s.%s" % (node.module, a.name))]
        if (isinstance(node, ast.Attribute) and node.attr in ENVIRONMENT_NAMES
                and isinstance(node.value, ast.Name) and node.value.id in os_names):
            found.append("os.%s" % node.attr)
    return found


def absolute_imports(source):
    """Top-level names of every absolute import in source."""
    names = set()
    for node in ast.walk(ast.parse(source)):
        if isinstance(node, ast.Import):
            names.update(alias.name.split(".")[0] for alias in node.names)
        elif isinstance(node, ast.ImportFrom) and node.level == 0 and node.module:
            names.add(node.module.split(".")[0])
    return sorted(names)


def module_is_stdlib(name):
    """True when name is built in, frozen or installed with the standard
    library rather than in site-packages. Works on Python 3.11+."""
    if name in sys.builtin_module_names:
        return True
    try:
        spec = importlib.util.find_spec(name)
    except (ImportError, ValueError):
        return False
    if spec is None:
        return False
    if spec.origin in ("built-in", "frozen"):
        return True
    origin = spec.origin
    if not origin and spec.submodule_search_locations:
        origin = list(spec.submodule_search_locations)[0]
    if not origin:
        return False
    real = os.path.realpath(origin)
    if "site-packages" in real or "dist-packages" in real:
        return False
    paths = sysconfig.get_paths()
    homes = {os.path.realpath(paths["stdlib"]), os.path.realpath(paths["platstdlib"]),
             os.path.realpath(os.path.join(sys.base_prefix, "DLLs"))}
    return any(real.startswith(home + os.sep) for home in homes)


# Variables that move git away from the repository it was pointed at with -C.
GIT_LOCATION_VARIABLES = (
    "GIT_DIR", "GIT_INDEX_FILE", "GIT_WORK_TREE", "GIT_OBJECT_DIRECTORY",
    "GIT_ALTERNATE_OBJECT_DIRECTORIES", "GIT_COMMON_DIR", "GIT_NAMESPACE",
    "GIT_PREFIX", "GIT_CEILING_DIRECTORIES", "GIT_DISCOVERY_ACROSS_FILESYSTEM",
    "GIT_REPLACE_REF_BASE", "GIT_SHALLOW_FILE", "GIT_GRAFT_FILE")


def git_env():
    """A copy of the environment without any repository-location variable,
    so a hook or alternate-index workflow cannot redirect fixture git."""
    return {key: value for key, value in os.environ.items()
            if key not in GIT_LOCATION_VARIABLES}


def scrubbed_git_environ():
    """Context manager: os.environ without repository-location variables,
    for in-process validator calls whose git children inherit it."""
    return mock.patch.dict(os.environ, git_env(), clear=True)


def _reject_linked_source(root, relative):
    """Raise when relative, or any directory above it, is a symbolic link."""
    current = Path(root)
    for part in Path(relative).parts:
        current = current / part
        if current.is_symlink():
            raise ValueError("fixture source is linked, not copied: %s" % relative)


# Product files a fixture needs when git cannot list them. This is a fixed
# list, deliberately independent of the validator's own file-set fallback
# (which in tree mode includes ignored local files such as
# .claude/settings.local.json).
MANIFEST_FILES = (".gitattributes", ".gitignore", ".claude/CLAUDE.md",
                  ".claude-plugin/plugin.json",
                  ".claude-plugin/marketplace.json", "CONTRIBUTING.md",
                  "LICENSE", "NOTICE", "README.md")
MANIFEST_DIRECTORIES = (".claude/skills", ".claude/agents", "docs", "scripts",
                        "templates", "packs")


def fixture_manifest(root):
    """Sorted POSIX paths of the product files to copy into a fixture: the
    tracked plus untracked-not-ignored files from plain git when it can list
    them, otherwise MANIFEST_FILES and MANIFEST_DIRECTORIES."""
    root = Path(root)
    if shutil.which("git") is not None:
        try:
            listing = subprocess.run(
                ["git", "-C", str(root), "ls-files", "-z", "--cached", "--others",
                 "--exclude-standard"], capture_output=True, env=git_env())
        except OSError:
            listing = None
        if listing is not None and listing.returncode == 0:
            names = listing.stdout.decode("utf-8", "surrogateescape").split("\0")
            return sorted(n for n in names if n and "__pycache__" not in n.split("/"))
    found = [name for name in MANIFEST_FILES if (root / name).is_file()]
    for directory in MANIFEST_DIRECTORIES:
        for current, dirnames, filenames in os.walk(str(root / directory)):
            dirnames[:] = [d for d in dirnames if d != "__pycache__"]
            for name in filenames:
                found.append(Path(current, name).relative_to(root).as_posix())
    return sorted(found)


def copy_publishable(destination, root=None, manifest=None):
    """Copy the product files listed by fixture_manifest (or manifest), so a
    maintainer's ignored local files never leak into a fixture. Linked
    sources are refused."""
    root = Path(ROOT if root is None else root)
    for relative in (fixture_manifest(root) if manifest is None else manifest):
        source = root / relative
        _reject_linked_source(root, relative)
        if source.is_file():
            target = destination / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy2(str(source), str(target))


class FixtureBase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="toolkit-fixture-")
        self.fixture = Path(self._tmp.name) / "toolkit"
        copy_publishable(self.fixture)

    def tearDown(self):
        self._tmp.cleanup()

    # helpers
    def edit(self, relative, old, new):
        path = self.fixture / relative
        text = path.read_text(encoding="utf-8")
        self.assertIn(old, text, "fixture precondition: %r not in %s" % (old, relative))
        path.write_text(text.replace(old, new, 1), encoding="utf-8")

    def append(self, relative, extra):
        path = self.fixture / relative
        path.write_text(path.read_text(encoding="utf-8") + extra, encoding="utf-8")

    def write(self, relative, text):
        path = self.fixture / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")

    def write_undecodable(self, relative, name):
        """Create an empty file whose name is the bytes name in the directory
        relative, or skip where a 0xff byte has no surrogate or the name
        cannot be created."""
        if os.fsdecode(b"\xff") != "\udcff":
            self.skipTest("0xff does not decode to a surrogate here")
        directory = self.fixture / relative
        directory.mkdir(parents=True, exist_ok=True)
        try:
            with open(os.path.join(os.fsencode(str(directory)), name), "wb"):
                pass
        except (OSError, ValueError):
            self.skipTest("filesystem refuses the file name")

    def symlink(self, relative, target):
        """Create a symbolic link at relative pointing at target, or skip the
        test where the platform or account cannot create one."""
        path = self.fixture / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        try:
            os.symlink(str(target), str(path),
                       target_is_directory=Path(target).is_dir())
        except (OSError, NotImplementedError) as exc:
            self.skipTest("cannot create symbolic links here: %s"
                          % exc.__class__.__name__)

    def outside(self, relative):
        """A path in the temporary directory but outside the fixture."""
        path = Path(self._tmp.name) / "outside" / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        return path

    def validate(self, **kwargs):
        """validate() on the fixture; the one route for direct calls."""
        with scrubbed_git_environ():
            return validate_toolkit.validate(self.fixture, **kwargs)

    def errors(self):
        return self.validate()[0]

    def run_cli(self, *extra, env=None, **kwargs):
        script = str(SCRIPTS / "validate_toolkit.py")
        return subprocess.run(
            [sys.executable, script, "--root", str(self.fixture)] + list(extra),
            capture_output=True, text=True,
            env=git_env() if env is None else env, **kwargs)

    def git(self, *args):
        subprocess.run(["git", "-C", str(self.fixture)] + list(args), check=True,
                       capture_output=True, text=True, env=git_env())

    def git_init(self):
        # Fixtures use 40-digit object ids, so pin the hash algorithm.
        self.git("init", "-q", "--object-format=sha1")
        self.git("add", "-A")

    @contextlib.contextmanager
    def refuse_open(self, name):
        """Opening a file called name, by path or descriptor, is denied."""
        def refusing(real):
            def call(path, *args, **kwargs):
                if os.path.basename(str(path)) == name:
                    raise PermissionError(13, "Permission denied", str(path))
                return real(path, *args, **kwargs)
            return call

        with mock.patch("builtins.open", refusing(open)), \
                mock.patch.object(os, "open", refusing(os.open)):
            yield

    @contextlib.contextmanager
    def no_outside_stat(self):
        """Fail when a call that follows links reaches the outside directory."""
        outside = os.path.realpath(str(Path(self._tmp.name) / "outside"))
        touched = []

        def spy(real):
            def record(path, *args, **kwargs):
                # An int is a descriptor, as os.fdopen passes to io.open.
                if not isinstance(path, int) and \
                        os.path.realpath(str(path)).startswith(outside):
                    touched.append(str(path))
                return real(path, *args, **kwargs)
            return record

        # Path.open, and so Path.read_bytes, looks open up in io.
        with mock.patch.object(Path, "exists", spy(Path.exists)), \
                mock.patch.object(Path, "is_file", spy(Path.is_file)), \
                mock.patch.object(Path, "is_dir", spy(Path.is_dir)), \
                mock.patch.object(Path, "read_text", spy(Path.read_text)), \
                mock.patch("builtins.open", spy(open)), \
                mock.patch.object(io, "open", spy(io.open)), \
                self.no_outside_open():
            yield
        self.assertEqual(touched, [])

    @contextlib.contextmanager
    def no_outside_open(self):
        """Fail when os.open returns a descriptor of anything outside, however
        it was named."""
        real, opened = os.open, []

        def opening(*args, **kwargs):
            fd = real(*args, **kwargs)
            opened.append(os.fstat(fd))
            return fd

        with mock.patch.object(validate_toolkit.os, "open", opening):
            yield
        # os.walk, not rglob: a caller may still be spying on Path methods.
        outside = []
        for current, _, names in os.walk(os.path.join(self._tmp.name, "outside")):
            outside += [current] + [os.path.join(current, n) for n in names]
        for path in outside:
            info = os.lstat(path)
            self.assertFalse([o for o in opened if os.path.samestat(o, info)],
                             "opened %s" % os.path.basename(path))

    @contextlib.contextmanager
    def no_outside_access(self):
        """no_outside_stat, and also fail when os.stat, os.lstat or os.scandir
        reaches anything outside, by path or descriptor, or fails on a name
        that would be outside. Judged by identity, so looking at a link itself
        is allowed."""
        real_stat, real_lstat, real_scandir = os.stat, os.lstat, os.scandir
        outside = []
        for current, _, names in os.walk(os.path.join(self._tmp.name, "outside")):
            outside += [real_lstat(current)] + [
                real_lstat(os.path.join(current, n)) for n in names]
        self.assertTrue(outside, "fixture precondition: nothing outside")
        touched = []

        def is_outside(info):
            return any(os.path.samestat(info, o) for o in outside)

        def missing_outside(path, dir_fd, follow, hops=40):
            """True when the failed lookup of path ended outside: the nearest
            directory that exists, through any dangling link, is outside."""
            if follow and hops:
                try:
                    target = os.readlink(path, dir_fd=dir_fd)
                except OSError:
                    pass  # not a link
                else:
                    return missing_outside(
                        os.path.join(os.path.dirname(path), target), dir_fd,
                        True, hops - 1)
            parent = os.path.dirname(path)
            if parent == path:
                return False
            try:
                info = real_stat(parent or ".", dir_fd=dir_fd)
            except OSError:
                return missing_outside(parent, dir_fd, True, hops)
            return is_outside(info)

        def looked_up(call, path, dir_fd=None, follow_symlinks=True):
            try:
                info = real_stat(path, dir_fd=dir_fd,
                                 follow_symlinks=follow_symlinks)
            except OSError:
                if not isinstance(path, int) and missing_outside(
                        os.fsdecode(path), dir_fd, follow_symlinks):
                    touched.append(call)
                raise
            if is_outside(info):
                touched.append(call)
            return info

        def checked_stat(path, *, dir_fd=None, follow_symlinks=True):
            return looked_up("stat", path, dir_fd, follow_symlinks)

        def checked_lstat(path, *, dir_fd=None):
            return looked_up("lstat", path, dir_fd, False)

        def checked_scandir(target="."):
            looked_up("scandir", target)
            return real_scandir(target)

        with self.no_outside_stat(), \
                mock.patch.object(os, "stat", checked_stat), \
                mock.patch.object(os, "lstat", checked_lstat), \
                mock.patch.object(os, "scandir", checked_scandir):
            yield
        self.assertEqual(touched, [])

    def assert_rejected(self, fragment):
        errors = self.errors()
        self.assertTrue(
            any(fragment in e for e in errors),
            "expected an error containing %r, got: %r" % (fragment, errors))


class FixtureCase(FixtureBase):
    """Structural checks on skills, agents, links and layout."""

    # valid input
    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_inherited_git_index_file_does_not_redirect_fixture(self):
        bogus = Path(self._tmp.name) / "bogus-index"
        with mock.patch.dict(os.environ, {"GIT_INDEX_FILE": str(bogus),
                                          "GIT_DIR": str(bogus) + "-dir"}):
            self.git_init()
            self.assertEqual(self.errors(), [])
            with scrubbed_git_environ():
                mode = validate_toolkit.publishable_files(self.fixture).mode
            self.assertEqual(mode, "git")
            result = self.run_cli()
            self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
            self.assertIn("file set: git", result.stdout)
        self.assertFalse(bogus.exists())
        self.assertTrue((self.fixture / ".git" / "index").exists())

    def test_copy_publishable_rejects_linked_sources(self):
        source = Path(self._tmp.name) / "source"
        (source / "real").mkdir(parents=True)
        (source / "real" / "inner.md").write_text("x\n", encoding="utf-8")
        (source / "plain.md").write_text("x\n", encoding="utf-8")
        outside = self.outside("target.md")
        outside.write_text("secret\n", encoding="utf-8")
        copy_publishable(Path(self._tmp.name) / "ok", root=source,
                         manifest=["plain.md"])
        self.assertTrue((Path(self._tmp.name) / "ok" / "plain.md").is_file())
        try:
            os.symlink(str(outside), str(source / "link.md"))
            os.symlink(str(source / "real"), str(source / "linkdir"),
                       target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symbolic links here")
        for relative in ("link.md", "linkdir/inner.md"):
            with self.subTest(path=relative):
                with self.assertRaises(ValueError):
                    copy_publishable(Path(self._tmp.name) / ("bad-" + relative[:4]),
                                     root=source, manifest=[relative])

    def test_fixture_manifest_excludes_ignored_local_files_without_git(self):
        source = Path(self._tmp.name) / "source"
        for relative in ("README.md", "docs/status.md", ".claude/skills/s/SKILL.md",
                         ".claude/settings.local.json", "docs/__pycache__/x.pyc"):
            (source / relative).parent.mkdir(parents=True, exist_ok=True)
            (source / relative).write_text("x\n", encoding="utf-8")
        with mock.patch.object(shutil, "which", return_value=None):
            manifest = fixture_manifest(source)
        self.assertEqual(manifest, [".claude/skills/s/SKILL.md", "README.md",
                                    "docs/status.md"])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_fixture_manifest_excludes_ignored_local_files_with_git(self):
        source = Path(self._tmp.name) / "source"
        for relative, text in ((".gitignore", "settings.local.json\n"),
                               ("README.md", "x\n"),
                               (".claude/settings.local.json", "{}\n")):
            (source / relative).parent.mkdir(parents=True, exist_ok=True)
            (source / relative).write_text(text, encoding="utf-8")
        subprocess.run(["git", "-C", str(source), "init", "-q"], check=True,
                       capture_output=True, env=git_env())
        self.assertEqual(fixture_manifest(source), [".gitignore", "README.md"])

    def test_unmodified_copy_passes(self):
        self.assertEqual(self.errors(), [])

    def test_cli_exit_codes(self):
        script = str(SCRIPTS / "validate_toolkit.py")
        ok = subprocess.run([sys.executable, script, "--root", str(self.fixture)],
                            capture_output=True, text=True, env=git_env())
        self.assertEqual(ok.returncode, 0, ok.stdout + ok.stderr)

        (self.fixture / "README.md").unlink()
        bad = subprocess.run([sys.executable, script, "--root", str(self.fixture)],
                             capture_output=True, text=True, env=git_env())
        self.assertEqual(bad.returncode, 1, bad.stdout + bad.stderr)
        self.assertIn("ERROR [toolkit] README.md: required file is missing", bad.stdout)
        (self.fixture / "README.md").write_text("restored\n", encoding="utf-8")

        (self.fixture / ".env").write_text("X=1\n", encoding="utf-8")
        planted = subprocess.run([sys.executable, script, "--root", str(self.fixture)],
                                 capture_output=True, text=True, env=git_env())
        self.assertEqual(planted.returncode, 1, planted.stdout + planted.stderr)
        self.assertIn("ERROR [toolkit] .env: private-only path", planted.stdout)

        missing = subprocess.run(
            [sys.executable, script, "--root", str(self.fixture / "no-such-dir")],
            capture_output=True, text=True, env=git_env())
        self.assertEqual(missing.returncode, 2)

    # required files
    def test_missing_agent_file(self):
        (self.fixture / AGENT).unlink()
        self.assert_rejected(AGENT + ": required file is missing")

    def test_missing_boundaries_doc(self):
        (self.fixture / "docs/repository-boundaries.md").unlink()
        self.assert_rejected("docs/repository-boundaries.md: required file is missing")

    def test_missing_skill_reference(self):
        (self.fixture / SKILL_REF).unlink()
        self.assert_rejected(SKILL_REF + ": required file is missing")
        self.assert_rejected("broken link (link target fingerprint %s)"
                             % fingerprint("references/clean-architecture.md"))

    # skill metadata
    def test_skill_without_frontmatter(self):
        path = self.fixture / SKILL
        path.write_text("# No frontmatter\n\nBody.\n", encoding="utf-8")
        self.assert_rejected("first line must be '---'")

    def test_skill_unclosed_frontmatter(self):
        path = self.fixture / SKILL
        path.write_text("---\nname: android-select-architecture\n\nBody.\n",
                        encoding="utf-8")
        self.assert_rejected("frontmatter is not closed")

    def test_skill_missing_description(self):
        path = self.fixture / SKILL
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(l for l in lines if not l.startswith("description:")),
                        encoding="utf-8")
        self.assert_rejected("'description' is required")

    def test_skill_name_differs_from_directory(self):
        self.edit(SKILL, "name: android-select-architecture", "name: android-architecture")
        self.assert_rejected("does not match directory")

    def test_skill_unknown_field(self):
        self.edit(SKILL, "name: android-select-architecture",
                  "name: android-select-architecture\nallowed_tools: Read")
        self.assert_rejected("unknown field field fingerprint %s"
                             % fingerprint("allowed_tools"))

    def test_skill_unquoted_colon_in_value(self):
        self.edit(SKILL, "description: ", "description: Note: ")
        self.assert_rejected("invalid YAML")

    def test_skill_empty_body(self):
        path = self.fixture / SKILL
        path.write_text(
            "---\nname: android-select-architecture\ndescription: Something.\n---\n",
            encoding="utf-8")
        self.assert_rejected("body is empty")

    def test_skill_directory_without_skill_file(self):
        (self.fixture / ".claude/skills/android-empty").mkdir()
        self.assert_rejected("skill directory has no SKILL.md")

    def test_skill_unlinked_supporting_file(self):
        orphan = self.fixture / ".claude/skills/android-select-architecture/references/orphan.md"
        orphan.write_text("# Orphan\n", encoding="utf-8")
        self.assert_rejected("supporting file is not linked from SKILL.md")

    def test_skill_name_claude_refuses(self):
        self.edit(SKILL, "name: android-select-architecture", 'name: "android-<select>"')
        self.assert_rejected("[claude]")
        self.assert_rejected("Claude Code refuses a skill name")

    def test_skill_name_with_zero_width_character(self):
        self.edit(SKILL, "name: android-select-architecture",
                  "name: android-select\u200b-architecture")
        self.assert_rejected("Claude Code refuses a skill name")

    def test_skill_description_over_listing_limit(self):
        self.edit(SKILL, "description: ", "description: " + "word " * 320)
        self.assert_rejected("the skill listing truncates at 1536")

    def test_skill_missing_name(self):
        path = self.fixture / SKILL
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(l for l in lines if not l.startswith("name:")),
                        encoding="utf-8")
        self.assert_rejected("'name' is required by this toolkit")

    def test_skill_name_with_consecutive_hyphens(self):
        self.edit(SKILL, "name: android-select-architecture",
                  "name: android--select-architecture")
        self.assert_rejected("'name' must be lowercase letters, digits and single hyphens")

    def test_duplicate_skill_name_rejected(self):
        """Two skills cannot share a name because a skill name must equal its
        directory name."""
        self.write(".claude/skills/android-other/SKILL.md",
                   "---\nname: android-select-architecture\n"
                   "description: A second skill.\n---\n\nBody.\n")
        self.assert_rejected("does not match directory 'android-other'")

    def _rename_skill(self, name):
        """Move the fixture skill directory to name and set its frontmatter
        name to match, so only the length rule is in play."""
        skills = self.fixture / ".claude" / "skills"
        (skills / "android-select-architecture").rename(skills / name)
        path = skills / name / "SKILL.md"
        text = path.read_text(encoding="utf-8")
        old = "name: android-select-architecture"
        self.assertIn(old, text, "fixture precondition")
        path.write_text(text.replace(old, "name: " + name, 1), encoding="utf-8")

    def test_skill_name_over_agent_skills_limit(self):
        self._rename_skill("a" * 65)
        self.assert_rejected("the Agent Skills specification allows at most 64")
        self.assertFalse(any("does not match directory" in e for e in self.errors()))

    def test_skill_name_at_agent_skills_limit(self):
        self._rename_skill("a" * 64)
        # The rename also breaks required-file, preload and link checks that
        # name the original directory, so assert on the two relevant rules.
        errors = self.errors()
        self.assertFalse(any("the Agent Skills specification" in e for e in errors), errors)
        self.assertFalse(any("does not match directory" in e for e in errors), errors)

    def test_skill_description_over_agent_skills_limit(self):
        self.edit(SKILL, "description: ", "description: " + "word " * 220)
        self.assert_rejected("the Agent Skills specification allows at most 1024")
        self.assertFalse(any("the skill listing truncates" in e for e in self.errors()))

    def test_skill_description_at_agent_skills_limit(self):
        path = self.fixture / SKILL
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        out = ["description: " + "a" * 1024 + "\n" if l.startswith("description:") else l
               for l in lines]
        path.write_text("".join(out), encoding="utf-8")
        self.assertEqual(self.errors(), [])

    def test_real_skill_within_agent_skills_limits(self):
        text = (Path(ROOT) / SKILL).read_text(encoding="utf-8")
        fm_lines, _ = validate_toolkit.split_frontmatter(text)
        data = validate_toolkit.parse_simple_yaml(fm_lines)
        self.assertLessEqual(len(data["name"]), 64)
        self.assertLessEqual(len(data["description"]), 1024)

    # source tags
    def test_convention_findings_are_tagged_toolkit(self):
        self.edit(SKILL, "name: android-select-architecture", "name: android-architecture")
        errors = self.errors()
        self.assertTrue(errors)
        self.assertTrue(all(e.startswith("[toolkit] ") for e in errors), errors)

    def test_claude_requirement_findings_are_tagged_claude(self):
        self.edit(AGENT, "name: android-architect\n", "")
        errors = self.errors()
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith("[claude] "), errors)

    def test_unsupported_yaml_is_tagged_toolkit_not_claude(self):
        self.edit(AGENT, "tools: Read, Glob, Grep",
                  "tools: Read, Glob, Grep\nhooks:\n  PreToolUse:\n    - matcher: Bash")
        errors = self.errors()
        self.assertTrue(any("nested mappings are not supported" in e
                            and e.startswith("[toolkit] ") for e in errors), errors)

    # agent metadata
    def test_agent_missing_name(self):
        self.edit(AGENT, "name: android-architect\n", "")
        self.assert_rejected("'name' is required")

    def test_agent_missing_description(self):
        path = self.fixture / AGENT
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        path.write_text("".join(l for l in lines if not l.startswith("description:")),
                        encoding="utf-8")
        self.assert_rejected("'description' is required")

    def test_agent_name_with_colon(self):
        self.edit(AGENT, "name: android-architect", 'name: "android:architect"')
        self.assert_rejected("not contain ':'")

    def test_agent_unknown_field(self):
        self.edit(AGENT, "tools: ", "allowed-tools: ")
        self.assert_rejected("unknown field 'allowed-tools'")

    def test_agent_preloads_missing_skill(self):
        self.edit(AGENT, "  - android-select-architecture", "  - android-missing-skill")
        self.assert_rejected("preloaded skill (fingerprint %s) does not exist"
                             % fingerprint("android-missing-skill"))

    def test_agent_name_differs_from_file(self):
        self.edit(AGENT, "name: android-architect", "name: architect")
        self.assert_rejected("does not match file name")

    def test_agent_tools_write_capable_rejected(self):
        original = (self.fixture / AGENT).read_text(encoding="utf-8")
        for tool in ("Write", "Edit", "Bash", "NotebookEdit", "WebFetch", "WebSearch"):
            with self.subTest(tool=tool):
                self.write(AGENT, original)
                self.edit(AGENT, "tools: Read, Glob, Grep",
                          "tools: Read, Glob, Grep, %s" % tool)
                errors = self.errors()
                fragment = ("tools entry (fingerprint %s) is not read-only"
                            % fingerprint(tool))
                self.assertTrue(any(fragment in e and e.startswith("[toolkit] ")
                                    for e in errors), errors)
                self.assertFalse(any(tool in e for e in errors), errors)

    def test_agent_tools_bash_with_specifier_rejected(self):
        self.edit(AGENT, "tools: Read, Glob, Grep",
                  'tools: [Read, Glob, Grep, "Bash(git log *)"]')
        self.assert_rejected("tools entry (fingerprint %s) is not read-only"
                             % fingerprint("Bash(git log *)"))

    def test_agent_without_tools_rejected(self):
        self.edit(AGENT, "tools: Read, Glob, Grep\n", "")
        self.assert_rejected("'tools' is required by this toolkit")

    def test_agent_plugin_ignored_fields_rejected(self):
        original = (self.fixture / AGENT).read_text(encoding="utf-8")
        for line in ("permissionMode: plan", "hooks: none", "mcpServers: none"):
            key = line.split(":")[0]
            with self.subTest(key=key):
                self.write(AGENT, original)
                self.edit(AGENT, "tools: Read, Glob, Grep",
                          "tools: Read, Glob, Grep\n%s" % line)
                self.assert_rejected("'%s' is ignored by Claude Code for plugin "
                                     "subagents" % key)

    def test_agent_disallowed_tools_accepted(self):
        self.edit(AGENT, "tools: Read, Glob, Grep",
                  "tools: Read, Glob, Grep\ndisallowedTools: Bash, Write, Edit")
        self.assertEqual(self.errors(), [])

    def test_agent_tool_exception_with_reason_accepted(self):
        self.edit(AGENT, "tools: Read, Glob, Grep", "tools: Read, Glob, Grep, ExampleTool")
        with mock.patch.dict(validate_toolkit.AGENT_TOOL_EXCEPTIONS,
                             {"android-architect": {"ExampleTool": "test reason"}}):
            self.assertEqual(self.errors(), [])

    def test_agent_tool_exception_without_reason_rejected(self):
        self.edit(AGENT, "tools: Read, Glob, Grep", "tools: Read, Glob, Grep, Bash")
        expected = "tools entry (fingerprint %s) is not read-only" % fingerprint("Bash")
        for reason in ("", "   ", None, 3):
            with self.subTest(reason=reason):
                with mock.patch.dict(validate_toolkit.AGENT_TOOL_EXCEPTIONS,
                                     {"android-architect": {"Bash": reason}}):
                    self.assertTrue(any(expected in e for e in self.errors()))

    def test_real_agent_is_read_only(self):
        errors = self.errors()
        for fragment in ("not read-only", "'tools' is required",
                         "ignored by Claude Code for plugin subagents"):
            self.assertFalse(any(fragment in e for e in errors), errors)
        self.assertEqual(errors, [])

    # links and portability
    def test_broken_link_in_docs(self):
        self.append("README.md", "\nSee [missing](docs/does-not-exist.md).\n")
        self.assert_rejected("broken link (link target fingerprint %s)"
                             % fingerprint("docs/does-not-exist.md"))

    def test_link_inside_code_block_is_ignored(self):
        self.append("README.md", "\n```\n[missing](docs/does-not-exist.md)\n```\n")
        self.assertEqual(self.errors(), [])

    def test_skill_link_leaving_skill_directory(self):
        self.append(SKILL, "\nSee [install](../../../docs/installation.md).\n")
        self.assert_rejected("leaves the skill directory")

    def test_link_leaving_repository(self):
        self.append("README.md", "\nSee [plan](../outside.md).\n")
        self.assert_rejected("leaves the repository")

    def test_sibling_planning_folder_reference(self):
        self.append("docs/architecture.md",
                    "\nRead `../" + "references/Some_Plan.md` first.\n")
        self.assert_rejected("sibling planning folder")

    def test_author_machine_path(self):
        self.append(SKILL, "\nCopy from `C:" + "\\Users\\someone\\toolkit`.\n")
        self.assert_rejected("absolute Windows user path")

    def test_example_app_name_in_reusable_asset(self):
        self.append(SKILL_REF, "\nThe Task " + "Manager app uses this.\n")
        self.assert_rejected("example-app name in a reusable asset")

    # diagnostics never echo link targets or frontmatter values
    MARKER = "Conf" + "idential" + "Codename" + "Q7x9Z2"

    def assert_cli_hides(self, target, fragment):
        result = self.run_cli()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn(fragment, result.stdout)
        self.assertIn("link target fingerprint %s" % fingerprint(target), result.stdout)
        self.assertNotIn(self.MARKER, output)
        self.assertNotIn(self.MARKER[4:20], output)

    def test_broken_link_target_is_not_printed(self):
        target = "missing-" + self.MARKER + ".md"
        self.append("docs/architecture.md", "\nSee [x](%s).\n" % target)
        self.assert_cli_hides(target, "broken link")

    def test_leaving_and_absolute_link_targets_are_not_printed(self):
        path = self.fixture / "docs/architecture.md"
        original = path.read_text(encoding="utf-8")
        for target, fragment in [("../../" + self.MARKER + ".md", "leaves the repository"),
                                 ("/" + self.MARKER + ".md", "absolute link")]:
            with self.subTest(fragment=fragment):
                try:
                    self.append("docs/architecture.md", "\nSee [x](%s).\n" % target)
                    self.assert_cli_hides(target, fragment)
                finally:
                    path.write_text(original, encoding="utf-8")

    def test_frontmatter_values_are_not_printed(self):
        name_line = "name: android-select-architecture"
        cases = [
            ("skill name", SKILL, name_line, "name: " + self.MARKER),
            ("agent skills", AGENT, "  - android-select-architecture",
             "  - " + self.MARKER),
            ("unparseable line", SKILL, name_line,
             name_line + "\nnot a key " + self.MARKER),
            ("indented line", SKILL, name_line, name_line + "\n  " + self.MARKER),
        ]
        for label, relative, old, new in cases:
            with self.subTest(case=label):
                path = self.fixture / relative
                original = path.read_text(encoding="utf-8")
                try:
                    self.edit(relative, old, new)
                    errors = self.errors()
                    self.assertTrue(errors, "fixture precondition: no error")
                    self.assertFalse([e for e in errors if self.MARKER in e], errors)
                finally:
                    path.write_text(original, encoding="utf-8")

    def test_unknown_frontmatter_key_is_never_printed(self):
        token = "gh" + "p_" + "A1b2" * 9  # synthetic, built from fragments
        for label, relative, anchor in [
                ("skill", SKILL, "name: android-select-architecture"),
                ("agent", AGENT, "tools: ")]:
            with self.subTest(case=label):
                path = self.fixture / relative
                original = path.read_text(encoding="utf-8")
                try:
                    self.edit(relative, anchor, token + ": x\n" + anchor)
                    result = self.run_cli()
                    output = result.stdout + result.stderr
                    self.assertEqual(result.returncode, 1, output)
                    self.assertNotIn(token, output)
                    self.assertNotIn(token[:12], output)
                    self.assertIn("field fingerprint %s" % fingerprint(token),
                                  result.stdout)
                finally:
                    path.write_text(original, encoding="utf-8")

    # no bundled application
    def test_bundled_gradle_project(self):
        app = self.fixture / "examples" / "app"
        app.mkdir(parents=True)
        (app / "settings.gradle.kts").write_text("rootProject.name = \"x\"\n",
                                                 encoding="utf-8")
        self.assert_rejected("must not bundle an application")


class BoundaryCase(FixtureBase):
    """Public and private repository boundary audit."""

    def file_set(self):
        with scrubbed_git_environ():
            return validate_toolkit.publishable_files(self.fixture)

    # file set
    def test_clean_checkout_passes_in_tree_mode(self):
        self.assertEqual(self.file_set().mode, "tree")
        self.assertEqual(self.errors(), [])
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("file set: tree", result.stdout)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_clean_checkout_passes_in_git_mode(self):
        self.git_init()
        self.assertEqual(self.file_set().mode, "git")
        self.assertEqual(self.errors(), [])
        result = self.run_cli()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("file set: git", result.stdout)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_ignores_gitignored_local_settings(self):
        self.write(".claude/settings.local.json", "{}\n")
        self.assertIn(".claude/settings.local.json", self.file_set().paths)
        self.assert_rejected(".claude/settings.local.json: private-only path")
        self.git_init()
        self.assertNotIn(".claude/settings.local.json", self.file_set().paths)
        self.assertEqual(self.errors(), [])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_catches_force_added_ignored_file(self):
        self.git_init()
        self.write(".claude/settings.local.json", "{}\n")
        self.git("add", "-f", ".claude/settings.local.json")
        self.assertIn(".claude/settings.local.json", self.file_set().paths)
        self.assert_rejected(".claude/settings.local.json: private-only path")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_catches_untracked_unignored_file(self):
        self.git_init()
        self.write("planning/roadmap.md", "# Roadmap\n")
        self.assertIn("planning/roadmap.md", self.file_set().paths)
        self.assert_rejected("planning/roadmap.md: private-only path")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_checks_path_of_staged_file_deleted_on_disk(self):
        self.git_init()
        self.write(".env", "X=1\n")
        self.git("add", "-f", ".env")
        (self.fixture / ".env").unlink()
        self.assert_rejected(".env: private-only path")

    # private paths
    PRIVATE_PATHS = [
        "CLAUDE.local.md",
        ".claude/settings.local.json",
        "planning/roadmap.md",
        "docs/planning/notes.md",
        ".claude/workflows/release.md",
        ".claude/prompts/review.md",
        ".env",
        ".env.production",
        "local.properties",
        "release.jks",
        "upload.keystore",
        "credentials.json",
        "id_ed25519",
    ]

    def test_private_paths_rejected(self):
        for relative in self.PRIVATE_PATHS:
            with self.subTest(path=relative):
                self.write(relative, "x\n")
                try:
                    self.assert_rejected(relative + ": private-only path (private-path")
                finally:
                    (self.fixture / relative).unlink()

    def test_private_path_findings_are_tagged_toolkit(self):
        self.write(".env", "x\n")
        errors = self.errors()
        self.assertEqual(len(errors), 1, errors)
        self.assertTrue(errors[0].startswith("[toolkit] .env: private-only path"), errors)

    def test_public_paths_not_flagged(self):
        for relative in ["docs/plan-review.md", "templates/environment.md",
                         ".claude/skills/android-select-architecture/references/keys.md"]:
            with self.subTest(path=relative):
                self.write(relative, "x\n")
                try:
                    self.assertFalse(
                        [e for e in self.errors() if "private-path" in e])
                finally:
                    (self.fixture / relative).unlink()

    # staged and working copies
    GIT_IDENTITY = ("-c", "user.name=t", "-c", "user.email=t@example.invalid",
                    "-c", "commit.gpgsign=false")

    def commit(self, message):
        self.git(*(self.GIT_IDENTITY + ("commit", "-q", "--no-verify", "-m", message)))

    def stage_secret_then_restore(self, relative):
        """Stage relative with a token appended, then put back the original
        working text. Return (token, line number of the staged token)."""
        token = "gh" + "p_" + "A1b2" * 9
        path = self.fixture / relative
        original = path.read_text(encoding="utf-8")
        line = self.append_line(relative, "token " + token)
        self.git("add", relative)
        path.write_text(original, encoding="utf-8")
        return token, line

    def assert_secret_reported(self, relative, line, rule="secret-github-token"):
        errors = self.errors()
        expected = "%s: line %d: " % (relative, line)
        self.assertTrue(any(expected in e and "(%s, fingerprint " % rule in e
                            for e in errors),
                        "expected %r with %s, got: %r" % (expected, rule, errors))

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_scans_staged_secret_with_clean_working_copy(self):
        self.git_init()
        _, line = self.stage_secret_then_restore("docs/status.md")
        self.assert_secret_reported("docs/status.md", line)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_scans_staged_secret_deleted_on_disk(self):
        self.git_init()
        _, line = self.stage_secret_then_restore("docs/status.md")
        (self.fixture / "docs/status.md").unlink()
        self.assert_secret_reported("docs/status.md", line)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_scans_unstaged_working_copy(self):
        self.git_init()
        line = self.append_line("docs/status.md", "token " + "gh" + "p_" + "A1b2" * 9)
        self.assert_secret_reported("docs/status.md", line)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_scans_untracked_unignored_file(self):
        self.git_init()
        self.write("docs/notes.md", "token " + "gh" + "p_" + "A1b2" * 9 + "\n")
        self.assertIn("docs/notes.md", self.file_set().paths)
        self.assert_secret_reported("docs/notes.md", 1)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_staged_and_working_secret_reported_once(self):
        self.git_init()
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/status.md", "token " + token)
        self.git("add", "docs/status.md")
        self.append("docs/status.md", "More text.\n")
        errors = self.errors()
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(fingerprint(token), errors[0])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_rejects_unmerged_index_entry(self):
        self.git_init()
        self.commit("base")
        self.git("checkout", "-q", "-b", "left")
        self.append("docs/status.md", "Left side.\n")
        self.git("add", "docs/status.md")
        self.commit("left")
        self.git("checkout", "-q", "-b", "right", "HEAD~1")
        self.append("docs/status.md", "Right side.\n")
        self.git("add", "docs/status.md")
        self.commit("right")
        merge = subprocess.run(
            ["git", "-C", str(self.fixture)] + list(self.GIT_IDENTITY)
            + ["-c", "merge.ff=only", "merge", "-q", "--no-ff", "--no-edit",
               "left"],
            capture_output=True, text=True, env=git_env())
        self.assertNotEqual(merge.returncode, 0, "fixture precondition: no conflict")
        self.assertIn("docs/status.md", self.file_set().unmerged)
        self.assert_rejected("docs/status.md: unmerged index entry (index")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_mode_fails_on_unreadable_index_blob(self):
        self.git_init()
        self.git("update-index", "--add", "--info-only", "--cacheinfo",
                 "100644,%s,docs/ghost.md" % ("1" * 40))
        self.assert_rejected("docs/ghost.md: staged copy cannot be read (index")

    # symbolic links and submodules
    LINK_ERROR = "symbolic link or submodule (link: not followed"

    def test_external_file_symlink_rejected_and_not_read(self):
        token = "gh" + "p_" + "A1b2" * 9
        target = self.outside("leak.md")
        target.write_text("token " + token + "\n", encoding="utf-8")
        self.symlink("docs/leak.md", target)
        result = self.run_cli()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertIn("ERROR [toolkit] docs/leak.md: " + self.LINK_ERROR, result.stdout)
        self.assertNotIn(fingerprint(token), output)
        self.assertNotIn(token, output)
        self.assertNotIn(self._tmp.name, output)
        self.assertNotIn(str(Path(self._tmp.name).resolve()), output)

    def test_directory_symlink_rejected_and_not_descended(self):
        target = self.outside("ext/inner.md").parent
        (target / "inner.md").write_text("[x](does-not-exist.md)\n", encoding="utf-8")
        self.symlink("docs/ext", target)
        errors = self.errors()
        self.assertEqual([e for e in errors if "docs/ext" in e],
                         ["[toolkit] docs/ext: " + self.LINK_ERROR
                          + "; use a regular file or directory)"], errors)
        self.assertFalse([e for e in errors if "docs/ext/" in e], errors)

    def test_dangling_symlink_rejected(self):
        self.symlink("docs/missing.md", self.outside("no-such-file.md"))
        self.assert_rejected("docs/missing.md: " + self.LINK_ERROR)

    def test_link_below_nested_git_directory_is_reported(self):
        nested = self.fixture / ".claude" / "skills" / "nested-skill" / ".git"
        nested.mkdir(parents=True, exist_ok=True)
        self.symlink(".claude/skills/nested-skill/.git/escape",
                     self.outside("target.md"))
        self.assert_rejected(".claude/skills/nested-skill/.git/escape: " + self.LINK_ERROR)

    def test_unlistable_skills_directory_is_an_error_not_a_traceback(self):
        real = os.scandir
        skills = os.stat(str(self.fixture / ".claude" / "skills"))

        def fail(target):
            if os.path.samestat(os.stat(target), skills):
                raise PermissionError(13, "Permission denied", "skills")
            return real(target)

        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            with self.subTest(by_fd=by_fd), \
                    mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                    mock.patch.object(validate_toolkit.os, "scandir", fail):
                errors = self.errors()
                files = validate_toolkit.distributable_files(self.fixture)
                # The walk gives a reason in parentheses; check_skills does not.
                self.assertTrue(any(".claude/skills: directory cannot be listed; "
                                    in e for e in errors), errors)
                self.assertEqual(files, sorted([AGENT,
                                                "templates/consumer-claude-guidance.md"]
                                               + UI_PIPELINE_AGENTS + SPECIALIST_AGENTS))

    AGENT = ".claude/agents/android-architect.md"
    INSTALLED = "android-select-architecture"

    def preload(self, skill):
        """Make the agent preload skill, and nothing else."""
        path = self.fixture / self.AGENT
        lines = path.read_text(encoding="utf-8").splitlines(keepends=True)
        end = lines.index("---\n", 1)
        kept, dropping = [], False
        for line in lines[1:end]:
            if line[0] not in " \t":
                dropping = line.startswith("skills:")
            if not dropping:
                kept.append(line)
        path.write_text("".join(["---\n"] + kept + ["skills: [%s]\n" % skill]
                                + lines[end:]), encoding="utf-8")
        # Keep the wiring catalog in step (AAT-STRUCT-129): the agent's other
        # preloaded routes become conditional, and a cataloged skill becomes
        # preloaded.
        catalog = self.fixture / WIRING
        data = json.loads(catalog.read_text(encoding="utf-8"))
        agent = Path(self.AGENT).stem
        for record in data["skills"]:
            routes = [record["primary"]] + record["secondary"]
            for route in routes:
                if route.get("agent") == agent and route["mode"] == "preloaded":
                    route["mode"] = "conditional"
            if record["skill"] == skill:
                route = next((r for r in routes if r.get("agent") == agent), None)
                if route is None:
                    record["secondary"].append({"agent": agent, "mode": "preloaded"})
                else:
                    route["mode"] = "preloaded"
        catalog.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def rules_at(self, *paths):
        with scrubbed_git_environ():
            found = validate_toolkit.validate_diagnostics(self.fixture)[0]
        return [[d["ruleId"] for d in found if d["path"] == path]
                for path in paths]

    def test_unlistable_skills_give_004_and_no_048(self):
        if os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0:
            self.skipTest("directory permissions are not enforced here")
        self.preload(self.INSTALLED)
        self.assertEqual(self.rules_at(self.AGENT), [[]])
        skills = self.fixture / ".claude" / "skills"
        # 0o311 can be entered but not listed; 0 allows neither.
        for mode in (0o311, 0):
            with self.subTest(mode=oct(mode)):
                skills.chmod(mode)
                try:
                    if os.access(str(skills), os.R_OK):
                        self.skipTest("directory permissions are not enforced here")
                    at_skills, at_agent = self.rules_at(
                        ".claude/skills", self.AGENT)
                finally:
                    skills.chmod(0o755)
                self.assertIn("AAT-STRUCT-004", at_skills)
                self.assertNotIn("AAT-STRUCT-048", at_agent)

    def test_linked_skills_directory_gives_no_048(self):
        self.preload(self.INSTALLED)
        skills = self.fixture / ".claude" / "skills"
        target = self.outside("skills")
        skills.rename(target)
        self.symlink(".claude/skills", target)
        at_skills, at_agent = self.rules_at(".claude/skills", self.AGENT)
        self.assertEqual(at_skills, ["AAT-STRUCT-011"])
        self.assertNotIn("AAT-STRUCT-048", at_agent)

    def test_empty_or_absent_skills_directory_still_gives_048(self):
        self.preload(self.INSTALLED)
        skills = self.fixture / ".claude" / "skills"
        shutil.rmtree(str(skills))
        self.assertIn("AAT-STRUCT-048", self.rules_at(self.AGENT)[0])
        skills.mkdir()
        self.assertIn("AAT-STRUCT-048", self.rules_at(self.AGENT)[0])

    def test_unreadable_directory_fails_the_audit(self):
        if os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0:
            self.skipTest("directory permissions are not enforced here")
        locked = self.fixture / "docs" / "locked"
        locked.mkdir()
        (locked / "note.md").write_text("x\n", encoding="utf-8")
        locked.chmod(0)
        try:
            if os.access(str(locked), os.R_OK | os.X_OK):
                self.skipTest("directory permissions are not enforced here")
            errors = self.errors()
            result = self.run_cli()
        finally:
            locked.chmod(0o755)
        self.assertTrue(any("docs/locked: directory cannot be listed" in e
                            for e in errors), errors)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertNotIn(self._tmp.name, result.stdout + result.stderr)

    def test_walk_error_is_reported_with_a_relative_path(self):
        real_scandir, real_open = os.scandir, os.open
        gone = self.fixture.resolve() / "docs" / "gone"
        gone.mkdir()

        def failing_scandir(top):
            if str(top) == str(gone):
                raise PermissionError(13, "Permission denied", str(gone))
            return real_scandir(top)

        def failing_open(path, *args, **kwargs):
            if path == "gone":
                raise PermissionError(13, "Permission denied", str(gone))
            return real_open(path, *args, **kwargs)

        for by_fd in {False, validate_toolkit.FD_WALK}:
            with self.subTest(by_fd=by_fd), \
                    mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                    mock.patch.object(validate_toolkit.os, "scandir", failing_scandir), \
                    mock.patch.object(validate_toolkit.os, "open", failing_open):
                errors = self.errors()
                self.assertTrue(any("docs/gone: directory cannot be listed "
                                    "(PermissionError: Permission denied)" in e
                                    for e in errors), errors)
                self.assertFalse([e for e in errors if self._tmp.name in e], errors)

    def test_tree_directory_unlistable_only_for_the_file_set_is_reported(self):
        self.write("docs/hidden/note.md", "token " + "gh" + "p_" + "A1b2" * 9 + "\n")
        hidden = self.fixture.resolve() / "docs" / "hidden"
        real_scandir, real_open = os.scandir, os.open
        real_files = validate_toolkit.publishable_files
        failing, failed = [], []

        def fail_for(path, name):
            if failing and str(path) == name:
                failed.append(name)
                raise PermissionError(13, "Permission denied", str(hidden))

        def scandir(path):
            fail_for(path, str(hidden))
            return real_scandir(path)

        def opening(path, *args, **kwargs):
            fail_for(path, "hidden")
            return real_open(path, *args, **kwargs)

        def files(*args):
            failing.append(True)
            try:
                return real_files(*args)
            finally:
                if not persistent:
                    failing.clear()

        key = ("docs/hidden/note.md", "secret-github-token", "0" * 12)
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for persistent in (False, True):
                failing.clear()
                failed.clear()
                with self.subTest(by_fd=by_fd, persistent=persistent), \
                        mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                        mock.patch.object(validate_toolkit.os, "scandir", scandir), \
                        mock.patch.object(validate_toolkit.os, "open", opening), \
                        mock.patch.object(validate_toolkit, "publishable_files",
                                          files), \
                        scrubbed_git_environ():
                    found, mode = validate_toolkit.validate_diagnostics(
                        self.fixture, {key: "Test entry."})
                    self.assertEqual(mode, "tree")
                    self.assertTrue(failed, "fixture precondition: not reached")
                    self.assertEqual([d["ruleId"] for d in found
                                      if d["path"] == "docs/hidden"],
                                     ["AAT-STRUCT-004"])
                    # Not scanned, so the allowlist entry is not called stale.
                    self.assertEqual([d["ruleId"] for d in found
                                      if d["path"] == key[0]], ["AAT-STRUCT-006"])
                    self.assertNotIn(self._tmp.name, json.dumps(found))

    def test_fifo_is_reported_and_never_opened(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("named pipes are not supported here")
        os.mkfifo(str(self.fixture / "docs" / "events.md"))
        try:
            result = self.run_cli(timeout=60)
        except subprocess.TimeoutExpired:
            self.fail("validator hung on a named pipe")
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("docs/events.md: not a regular file", result.stdout)

    def test_symlinked_skill_directory_rejected(self):
        target = self.outside("linked/SKILL.md").parent
        (target / "SKILL.md").write_text(
            "---\nname: linked\ndescription: A linked skill.\n---\n\nBody.\n",
            encoding="utf-8")
        self.symlink(".claude/skills/linked", target)
        errors = self.errors()
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(".claude/skills/linked: " + self.LINK_ERROR, errors[0])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_tracked_directory_replaced_by_symlink_not_read(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.write("docs/swapdir/note.md", "Clean staged text.\n")
        self.git_init()
        shutil.rmtree(str(self.fixture / "docs" / "swapdir"))
        external = self.outside("swapdir/note.md")
        external.write_text("token " + token + "\n", encoding="utf-8")
        self.symlink("docs/swapdir", external.parent)

        opened = []
        real_open, real_os_open = open, os.open

        def spy(file, *args, **kwargs):
            opened.append(str(file))
            return real_open(file, *args, **kwargs)

        names = []  # each component, where files are opened by descriptor

        def os_spy(path, *args, **kwargs):
            names.append(os.path.basename(str(path)))
            return real_os_open(path, *args, **kwargs)

        structural = []
        real_read = validate_toolkit.Validator.read

        def read_spy(validator, path):
            structural.append(str(path))
            return real_read(validator, path)

        with mock.patch("builtins.open", spy), mock.patch.object(
                validate_toolkit.Validator, "read", read_spy), \
                mock.patch.object(validate_toolkit.os, "open", os_spy):
            errors = self.errors()
        self.assertFalse({"swapdir", "note.md"} & set(names), names)
        self.assertTrue(any("docs/swapdir: " + self.LINK_ERROR in e for e in errors),
                        errors)
        self.assertTrue(structural, "fixture precondition: Validator.read not called")
        swapdir = os.path.join("docs", "swapdir")
        self.assertFalse([p for p in opened + structural if swapdir in p],
                         opened + structural)
        self.assertFalse([e for e in errors if fingerprint(token) in e], errors)
        result = self.run_cli()
        output = result.stdout + result.stderr
        self.assertEqual(result.returncode, 1, output)
        self.assertNotIn(fingerprint(token), output)
        self.assertNotIn(token, output)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_index_symlink_entry_rejected(self):
        self.git_init()
        oid = subprocess.run(
            ["git", "-C", str(self.fixture), "hash-object", "-w", "--stdin"],
            input="status.md", capture_output=True, text=True, check=True,
            env=git_env()).stdout.strip()
        self.git("update-index", "--add", "--cacheinfo", "120000,%s,docs/link" % oid)
        self.assertIn("docs/link", self.file_set().links)
        self.assert_rejected("docs/link: " + self.LINK_ERROR)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_index_gitlink_entry_rejected(self):
        self.git_init()
        self.git("update-index", "--add", "--cacheinfo",
                 "160000,%s,vendor/sub" % ("2" * 40))
        self.assertIn("vendor/sub", self.file_set().links)
        self.assert_rejected("vendor/sub: " + self.LINK_ERROR)

    GITLINK_DIR = ".claude/skills/android-select-architecture/vendor"

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_gitlink_under_a_skill_is_not_enumerated_as_distributable(self):
        self.git_init()
        self.git("update-index", "--add", "--cacheinfo",
                 "160000,%s,%s" % ("2" * 40, self.GITLINK_DIR))
        self.write(self.GITLINK_DIR + "/extra.txt", "x\n")
        self.write(self.GITLINK_DIR + "/settings.local.json", "{}\n")
        with scrubbed_git_environ():
            files = validate_toolkit.distributable_files(
                self.fixture, prune=self.file_set().links)
        self.assertFalse([f for f in files if "/vendor/" in f], files)
        errors = self.errors()
        self.assertTrue(any(self.GITLINK_DIR + ": " + self.LINK_ERROR in e
                            for e in errors), errors)
        self.assertFalse([e for e in errors if self.GITLINK_DIR + "/" in e], errors)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_gitlink_occupying_a_skill_directory_is_reported_once_not_walked(self):
        self.git_init()
        sub = ".claude/skills/vendored-skill"
        self.git("update-index", "--add", "--cacheinfo", "160000,%s,%s" % ("2" * 40, sub))
        self.write(sub + "/SKILL.md", "---\nname: vendored-skill\n---\n")
        self.write(sub + "/extra.txt", "x\n")
        with scrubbed_git_environ():
            files = validate_toolkit.distributable_files(
                self.fixture, prune=self.file_set().links)
        self.assertFalse([f for f in files if f.startswith(sub)], files)
        errors = self.errors()
        self.assertEqual(
            len([e for e in errors if sub + ": " + self.LINK_ERROR in e]), 1, errors)
        self.assertFalse([e for e in errors if sub + "/" in e], errors)

    # Windows junctions: simulated, because these tests run on any platform.
    def junction_dir(self):
        (self.fixture / "docs" / "jn").mkdir()
        (self.fixture / "docs" / "jn" / "inside.md").write_text("x\n", encoding="utf-8")
        return str(self.fixture / "docs" / "jn")

    def test_junction_helper_uses_isjunction_when_available(self):
        target = self.junction_dir()
        fake = lambda path: str(path) == target
        with mock.patch.object(validate_toolkit.os.path, "isjunction", fake,
                               create=True):
            self.assertTrue(validate_toolkit.is_link_or_junction(target))
            self.assertFalse(validate_toolkit.is_link_or_junction(
                str(self.fixture / "docs")))

    def test_junction_helper_falls_back_to_reparse_point_attribute(self):
        target = self.junction_dir()
        real_lstat = os.lstat

        def fake_lstat(path, *args, **kwargs):
            result = real_lstat(path, *args, **kwargs)
            attributes = 0x400 if str(path) == target else 0
            return mock.Mock(st_mode=result.st_mode, st_file_attributes=attributes)

        with mock.patch.object(validate_toolkit.os.path, "isjunction", None,
                               create=True), \
                mock.patch.object(validate_toolkit.os, "lstat", fake_lstat):
            self.assertTrue(validate_toolkit.is_link_or_junction(target))
            self.assertFalse(validate_toolkit.is_link_or_junction(
                str(self.fixture / "docs")))

    def test_junction_helper_without_any_junction_support_is_islink(self):
        target = self.junction_dir()
        with mock.patch.object(validate_toolkit.os.path, "isjunction", None,
                               create=True):
            self.assertFalse(validate_toolkit.is_link_or_junction(target))

    def test_walk_records_a_junction_and_does_not_descend(self):
        target = self.junction_dir()
        fake = lambda path: str(path) == target
        # Junctions exist only on Windows, which uses the path-based walk.
        with mock.patch.object(validate_toolkit, "FD_WALK", False), \
                mock.patch.object(validate_toolkit.os.path, "isjunction", fake,
                                  create=True):
            files, links = validate_toolkit._lexical_walk(self.fixture)
        self.assertIn("docs/jn", links)
        self.assertFalse([f for f in files if f.startswith("docs/jn/")], files)

    def test_any_link_sees_a_junction_above_the_path(self):
        target = self.junction_dir()
        fake = lambda path: str(path) == target
        with mock.patch.object(validate_toolkit.os.path, "isjunction", fake,
                               create=True):
            self.assertTrue(validate_toolkit._any_link(
                self.fixture, Path(target) / "inside.md"))
            self.assertFalse(validate_toolkit._any_link(
                self.fixture, self.fixture / "docs" / "status.md"))

    def make_worktree_named(self, name):
        """Point self.fixture at a copy of the product files in a directory
        called name, or skip when the filesystem refuses that name."""
        target = Path(self._tmp.name) / name
        try:
            copy_publishable(target)
        except (OSError, ValueError) as exc:
            self.skipTest("cannot create that directory name: %s"
                          % exc.__class__.__name__)
        self.fixture = target

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_worktree_directory_with_carriage_return_stays_in_git_mode(self):
        self.make_worktree_named("work\rtree")
        self.git_init()
        self.assertEqual(self.file_set().mode, "git")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_undecodable_worktree_path_does_not_raise(self):
        self.make_worktree_named(os.fsdecode(b"work\xfftree"))
        self.git_init()
        self.assertEqual(self.file_set().mode, "git")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_link_inside_a_checked_out_gitlink_is_not_walked(self):
        self.git_init()
        self.git("update-index", "--add", "--cacheinfo",
                 "160000,%s,vendor/sub" % ("2" * 40))
        self.write("vendor/sub/README.md", "x\n")
        self.symlink("vendor/sub/inner-link", self.fixture / "README.md")
        errors = self.errors()
        self.assertTrue(any("vendor/sub: " + self.LINK_ERROR in e for e in errors),
                        errors)
        self.assertFalse([e for e in errors if "vendor/sub/" in e], errors)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_gitlink_directory_on_disk_is_not_descended_or_read(self):
        self.git_init()
        self.git("update-index", "--add", "--cacheinfo",
                 "160000,%s,vendor/sub" % ("2" * 40))
        self.write("vendor/sub/README.md", "[gone](missing-target.md)\n")
        self.write("vendor/sub/build.gradle", "plugins {}\n")
        opened = []
        real_read = validate_toolkit.Validator.read

        def spy(validator, path):
            opened.append(str(path))
            return real_read(validator, path)

        with mock.patch.object(validate_toolkit.Validator, "read", spy):
            errors = self.errors()
        self.assertTrue(any("vendor/sub: " + self.LINK_ERROR in e for e in errors),
                        errors)
        self.assertFalse([p for p in opened if "vendor" in p], opened)
        self.assertFalse([e for e in errors if "vendor/sub/" in e], errors)

    def test_git_unavailable_falls_back_to_tree(self):
        # An archive or plain directory: no .git entry, so tree mode is right.
        self.assertFalse(os.path.lexists(self.fixture / ".git"))
        with mock.patch.object(validate_toolkit.shutil, "which", return_value=None):
            self.assertEqual(self.file_set().mode, "tree")
            self.assertEqual(self.errors(), [])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_checkout_without_git_fails_closed(self):
        self.git_init()
        with mock.patch.object(validate_toolkit.shutil, "which", return_value=None):
            file_set = self.file_set()
            self.assertEqual(file_set.mode, "git")
            self.assertTrue(file_set.failure)
            errors = self.errors()
        matching = [e for e in errors if "git is not available to inspect the checkout" in e]
        self.assertTrue(matching, errors)
        self.assertNotIn(self._tmp.name, " ".join(matching))

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_subdirectory_of_a_repository_uses_tree_mode(self):
        self.git_init()
        nested = self.fixture / "docs"
        with scrubbed_git_environ():
            self.assertEqual(validate_toolkit.publishable_files(nested).mode, "tree")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_replacement_ref_does_not_hide_staged_secret(self):
        self.git_init()
        token, line = self.stage_secret_then_restore("docs/status.md")
        self.commit("base")
        staged = subprocess.run(
            ["git", "-C", str(self.fixture), "rev-parse", ":docs/status.md"],
            capture_output=True, text=True, check=True,
            env=git_env()).stdout.strip()
        clean = subprocess.run(
            ["git", "-C", str(self.fixture), "hash-object", "-w", "--stdin"],
            input="clean\n", capture_output=True, text=True, check=True,
            env=git_env()).stdout.strip()
        self.git("replace", staged, clean)
        self.assert_secret_reported("docs/status.md", line)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_staged_blob_read_is_offline_and_unreplaced(self):
        calls = []
        real = subprocess.run

        def spy(command, *args, **kwargs):
            calls.append(list(command))
            return real(command, *args, **kwargs)

        self.git_init()
        with mock.patch.object(validate_toolkit.subprocess, "run", spy):
            with scrubbed_git_environ():
                validate_toolkit.publishable_files(self.fixture)
            validate_toolkit._read_blobs(self.fixture.resolve(), ["0" * 40])
        self.assertTrue(calls)
        for command in calls:
            if command[-1] == "version" or "rev-parse" in command:
                continue  # the option probe and rev-parse location discovery
            self.assertIn("--no-lazy-fetch", command, command)
            self.assertIn("--no-replace-objects", command, command)
            self.assertLess(command.index("--no-lazy-fetch"), command.index("-C"))

    def old_git_runner(self, calls):
        real = subprocess.run

        def old_git(command, *args, **kwargs):
            calls.append(list(command))
            if command[-1] == "version":
                return subprocess.CompletedProcess(command, 129, b"", b"unknown option")
            return real(command, *args, **kwargs)

        return old_git

    def with_unsupported_options(self, action):
        calls = []
        probe = validate_toolkit._git_supports_read_options
        probe.cache_clear()
        try:
            with mock.patch.object(validate_toolkit.subprocess, "run",
                                   self.old_git_runner(calls)):
                with scrubbed_git_environ():
                    return action(), calls
        finally:
            probe.cache_clear()

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_unsupported_git_read_options_fail_closed_in_a_checkout(self):
        self.git_init()
        result, calls = self.with_unsupported_options(
            lambda: validate_toolkit.main(["--root", str(self.fixture)]))
        self.assertEqual(result, 1)
        reads = [c for c in calls if c[-1] != "version" and "rev-parse" not in c]
        self.assertEqual(reads, [], calls)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_unsupported_git_read_options_report_a_redacted_error(self):
        self.git_init()
        file_set, _ = self.with_unsupported_options(self.file_set)
        self.assertEqual(file_set.mode, "git")
        self.assertTrue(file_set.failure)
        errors, _ = self.with_unsupported_options(self.validate)[0]
        matching = [e for e in errors if "cannot be audited from the index" in e]
        self.assertEqual(len(matching), 1, errors)
        self.assertTrue(matching[0].startswith("[toolkit] "), matching[0])
        self.assertNotIn("unknown option", matching[0])
        self.assertNotIn(self._tmp.name, matching[0])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_staged_only_secret_never_passes_when_options_are_unsupported(self):
        self.git_init()
        self.stage_secret_then_restore("docs/status.md")
        errors, _ = self.with_unsupported_options(self.validate)[0]
        self.assertTrue(errors)
        result, _ = self.with_unsupported_options(
            lambda: validate_toolkit.main(["--root", str(self.fixture)]))
        self.assertNotEqual(result, 0)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_index_enumeration_failure_fails_closed(self):
        self.git_init()
        real = subprocess.run

        def broken(command, *args, **kwargs):
            if "ls-files" in command and "--stage" in command:
                return subprocess.CompletedProcess(command, 128, b"", b"fatal: secret path")
            return real(command, *args, **kwargs)

        with mock.patch.object(validate_toolkit.subprocess, "run", broken):
            with scrubbed_git_environ():
                errors, _ = self.validate()
                result = validate_toolkit.main(["--root", str(self.fixture)])
        matching = [e for e in errors if "cannot be audited from the index" in e]
        self.assertEqual(len(matching), 1, errors)
        self.assertNotIn("fatal", matching[0])
        self.assertEqual(result, 1)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_uninspectable_checkout_fails_closed(self):
        (self.fixture / ".git").mkdir()
        real = subprocess.run

        def refuse(command, *args, **kwargs):
            if "--show-toplevel" in command:
                return subprocess.CompletedProcess(
                    command, 128, b"", b"fatal: dubious ownership in /secret/place")
            return real(command, *args, **kwargs)

        with mock.patch.object(validate_toolkit.subprocess, "run", refuse):
            with scrubbed_git_environ():
                file_set = validate_toolkit.publishable_files(self.fixture)
                errors, _ = self.validate()
                result = validate_toolkit.main(["--root", str(self.fixture)])
        self.assertEqual(file_set.mode, "git")
        self.assertTrue(file_set.failure)
        matching = [e for e in errors if "cannot be audited from the index" in e]
        self.assertEqual(len(matching), 1, errors)
        self.assertTrue(matching[0].startswith("[toolkit] "), matching[0])
        self.assertNotIn("dubious", matching[0])
        self.assertNotIn("/secret/place", matching[0])
        self.assertEqual(result, 1)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_linked_git_entry_is_rejected_without_running_git(self):
        external = self.outside("metadata")
        external.mkdir(parents=True)
        self.symlink(".git", external)
        calls = []

        def spy(command, *args, **kwargs):
            calls.append(list(command))
            raise AssertionError("git must not run")

        with mock.patch.object(validate_toolkit.subprocess, "run", spy):
            with scrubbed_git_environ():
                file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertEqual(calls, [])
        self.assertEqual(file_set.mode, "git")
        self.assertTrue(file_set.failure)
        self.assertNotIn(self._tmp.name, file_set.failure)

    def fake_git_location(self, directory):
        """Plant an executable named git in directory and return its path."""
        planted = Path(directory) / "git"
        planted.parent.mkdir(parents=True, exist_ok=True)
        planted.write_text("#!/bin/sh\nexit 0\n", encoding="utf-8")
        return str(planted)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_every_git_call_uses_the_resolved_absolute_path(self):
        self.git_init()
        trusted = os.path.realpath(shutil.which("git"))
        calls = []
        real = subprocess.run

        def spy(command, *args, **kwargs):
            calls.append(list(command))
            return real(command, *args, **kwargs)

        validate_toolkit._git_supports_read_options.cache_clear()
        try:
            with mock.patch.object(validate_toolkit.subprocess, "run", spy):
                with scrubbed_git_environ():
                    file_set = validate_toolkit.publishable_files(self.fixture)
                    validate_toolkit._read_blobs(self.fixture.resolve(), ["0" * 40])
        finally:
            validate_toolkit._git_supports_read_options.cache_clear()
        self.assertEqual(file_set.mode, "git")
        self.assertGreaterEqual(len(calls), 4, calls)
        for command in calls:
            self.assertEqual(command[0], trusted, command)
            self.assertTrue(os.path.isabs(command[0]), command)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_inside_the_root_is_unavailable_for_an_archive(self):
        planted = self.fake_git_location(self.fixture / "bin")
        calls = []
        with mock.patch.object(validate_toolkit.shutil, "which", return_value=planted):
            with mock.patch.object(validate_toolkit.subprocess, "run",
                                   lambda c, *a, **k: calls.append(c)):
                file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertEqual(calls, [])
        self.assertEqual(file_set.mode, "tree")
        self.assertFalse(file_set.failure)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_inside_the_root_is_an_audit_error_in_a_checkout(self):
        self.git_init()
        planted = self.fake_git_location(self.fixture / "bin")
        calls = []
        with mock.patch.object(validate_toolkit.shutil, "which", return_value=planted):
            with mock.patch.object(validate_toolkit.subprocess, "run",
                                   lambda c, *a, **k: calls.append(c)):
                file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertEqual(calls, [])
        self.assertEqual(file_set.mode, "git")
        self.assertTrue(file_set.failure)
        self.assertNotIn(self._tmp.name, file_set.failure)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_inherited_alternate_index_is_refused_not_trusted(self):
        self.git_init()
        bogus = Path(self._tmp.name) / "alt-index"
        with mock.patch.dict(os.environ, {"GIT_INDEX_FILE": str(bogus)}):
            file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertEqual(file_set.mode, "git")
        self.assertTrue(file_set.failure)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_inherited_git_dir_is_refused_not_trusted(self):
        self.git_init()
        other = Path(self._tmp.name) / "other-repo"
        other.mkdir()
        subprocess.run(["git", "init", "-q", str(other)], check=True,
                       capture_output=True, env=git_env())
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertTrue(file_set.failure)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_symlink_into_the_root_is_refused(self):
        if os.name == "nt":
            self.skipTest("symbolic links are not portable here")
        self.git_init()
        real = self.fake_git_location(self.fixture / "bin")
        os.chmod(real, 0o755)
        outside = Path(self._tmp.name) / "path-dir"
        outside.mkdir()
        os.symlink(real, str(outside / "git"))
        calls = []
        with mock.patch.object(validate_toolkit.shutil, "which",
                               return_value=str(outside / "git")):
            with mock.patch.object(validate_toolkit.subprocess, "run",
                                   lambda c, *a, **k: calls.append(c)):
                file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertEqual(calls, [])
        self.assertTrue(file_set.failure)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_git_in_the_current_directory_is_refused(self):
        self.git_init()
        elsewhere = Path(self._tmp.name) / "elsewhere"
        planted = self.fake_git_location(elsewhere)
        calls = []
        previous = os.getcwd()
        os.chdir(str(elsewhere))
        try:
            with mock.patch.object(validate_toolkit.shutil, "which", return_value=planted):
                with mock.patch.object(validate_toolkit.subprocess, "run",
                                       lambda c, *a, **k: calls.append(c)):
                    file_set = validate_toolkit.publishable_files(self.fixture)
                    blobs = validate_toolkit._read_blobs(self.fixture.resolve(), ["a" * 40])
        finally:
            os.chdir(previous)
        self.assertEqual(calls, [])
        self.assertTrue(file_set.failure)
        self.assertEqual(blobs, {"a" * 40: None})

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_listing_paths_use_the_filesystem_decoder(self):
        """Pathname bytes from git go through os.fsdecode, so a host whose
        filesystem encoding is not UTF-8 opens the file git named."""
        self.git_init()
        oid = "a" * 40
        listings = {
            "--stage": b"100644 " + oid.encode() + b" 0\tcaf\xc3\xa9.md\0",
            "--others": b"n\xc3\xa9w.md\0",
        }
        real = subprocess.run

        def listing(command, *args, **kwargs):
            for flag, output in listings.items():
                if "ls-files" in command and flag in command:
                    return subprocess.CompletedProcess(command, 0, output, b"")
            return real(command, *args, **kwargs)

        def latin1(raw):
            return raw.decode("latin-1") if isinstance(raw, bytes) else raw

        with mock.patch.object(validate_toolkit.subprocess, "run", listing):
            with mock.patch.object(validate_toolkit.os, "fsdecode", latin1):
                with scrubbed_git_environ():
                    file_set = validate_toolkit.publishable_files(self.fixture)
        self.assertEqual(file_set.paths, ["cafÃ©.md", "nÃ©w.md"])
        self.assertIn("cafÃ©.md", file_set.index)

    def test_working_copy_read_checks_real_path_components(self):
        """The index spells a path docs/swapdir/note.md while the walk
        recorded the link as docs/SWAPDIR. On a case-insensitive filesystem
        both name one junction, so the guard must test the real components."""
        external = self.outside("swap")
        external.mkdir(parents=True)
        (external / "note.md").write_text("outside content\n", encoding="utf-8")
        self.symlink("docs/SWAPDIR", external)
        real_lstat, real_islink = os.lstat, os.path.islink
        real_open = open

        def fold(path):
            """Resolve each component case-insensitively, as Windows would."""
            parts = Path(str(path)).parts
            current = Path(parts[0])
            for part in parts[1:]:
                try:
                    names = os.listdir(str(current))
                except OSError:
                    return str(path)
                match = [n for n in names if n.casefold() == part.casefold()]
                current = current / (match[0] if match else part)
            return str(current)

        validator = validate_toolkit.Validator(self.fixture)
        validator.links = ["docs/SWAPDIR"]
        with mock.patch.object(os, "lstat", lambda p, *a, **k: real_lstat(fold(p), *a, **k)):
            with mock.patch.object(os.path, "islink", lambda p: real_islink(fold(p))):
                with mock.patch.object(validate_toolkit, "open",
                                       lambda p, *a, **k: real_open(fold(p), *a, **k),
                                       create=True):
                    data = validator.read_working_copy("docs/swapdir/note.md")
        self.assertIsNone(data)
        self.assertEqual(validator.errors, [])

    def test_markdown_link_beneath_a_reported_link_skips_exists(self):
        external = self.outside("linked")
        external.mkdir(parents=True)
        self.symlink("docs/linkdir", external)
        self.write("docs/extra.md", "[x](linkdir/x.md)\n")
        real_lstat = os.lstat
        looked_up = []

        def lstat(path, *args, **kwargs):
            if str(path).endswith(os.path.join("linkdir", "x.md")):
                looked_up.append(path)
                raise PermissionError(13, "Permission denied")
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(os, "lstat", lstat):
            errors = self.errors()
        self.assertEqual(looked_up, [])
        self.assertTrue(any("docs/linkdir: " + self.LINK_ERROR in e for e in errors),
                        errors)
        self.assertFalse([e for e in errors if "docs/extra.md" in e and "broken" in e],
                         errors)

    def test_markdown_inaccessible_link_is_a_redacted_081(self):
        self.write("docs/extra.md", "[x](locked/locked-target.md)\n")
        real_exists, real_lstat = Path.exists, os.lstat

        def exists(path, *args, **kwargs):  # as on Python 3.14
            return (path.name != "locked-target.md"
                    and real_exists(path, *args, **kwargs))

        def lstat(path, *args, **kwargs):
            if os.path.basename(str(path)) == "locked-target.md":
                raise PermissionError(13, "Permission denied", str(path))
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(Path, "exists", exists), \
                mock.patch.object(os, "lstat", lstat), scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture)
            errors = self.errors()
        self.assertEqual([d["ruleId"] for d in found if d["path"] == "docs/extra.md"],
                         ["AAT-STRUCT-081"])
        matching = [e for e in errors if e.startswith("[toolkit] docs/extra.md: ")]
        self.assertEqual(len(matching), 1, errors)
        self.assertIn("cannot be checked", matching[0])
        self.assertNotIn("locked-target", matching[0])
        self.assertNotIn(self._tmp.name, matching[0])

    def test_markdown_link_below_a_regular_file_is_080(self):
        self.write("docs/extra.md", "[x](status.md/x.md)\n")
        self.assertEqual(self.rules_at("docs/extra.md"), [["AAT-STRUCT-080"]])

    def test_plain_directory_without_git_still_uses_tree_mode(self):
        self.assertFalse((self.fixture / ".git").exists())
        self.assertEqual(self.file_set().mode, "tree")
        self.assertEqual(self.errors(), [])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_unsupported_options_in_a_plain_directory_still_use_tree_mode(self):
        file_set, _ = self.with_unsupported_options(self.file_set)
        self.assertEqual(file_set.mode, "tree")
        self.assertFalse(file_set.failure)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_work_tree_path_ending_in_space_stays_in_git_mode(self):
        spaced = Path(self._tmp.name) / "spaced "
        try:
            spaced.mkdir()
        except OSError:
            self.skipTest("filesystem refuses a trailing space")
        if not spaced.name.endswith(" "):
            self.skipTest("filesystem strips a trailing space")
        (spaced / "a.txt").write_text("x\n", encoding="utf-8")
        subprocess.run(["git", "-C", str(spaced), "init", "-q"], check=True,
                       capture_output=True, env=git_env())
        subprocess.run(["git", "-C", str(spaced), "add", "-A"], check=True,
                       capture_output=True, env=git_env())
        with scrubbed_git_environ():
            self.assertEqual(validate_toolkit.publishable_files(spaced).mode, "git")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_unreadable_untracked_file_fails_with_redacted_diagnostic(self):
        self.git_init()
        self.write("notes.dat", "plain\n")
        with self.refuse_open("notes.dat"):
            errors = self.errors()
        matching = [e for e in errors if e.startswith("[toolkit] notes.dat: ")]
        self.assertEqual(len(matching), 1, errors)
        self.assertIn("working copy cannot be read", matching[0])
        self.assertIn("(read:", matching[0])
        self.assertNotIn(self._tmp.name, matching[0])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_unreadable_untracked_file_chmod(self):
        if os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0):
            self.skipTest("file modes are not enforced here")
        self.git_init()
        self.write("notes.dat", "plain\n")
        path = self.fixture / "notes.dat"
        path.chmod(0)
        try:
            result = self.run_cli()
        finally:
            path.chmod(0o600)
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn("notes.dat: working copy cannot be read", result.stdout)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_absent_working_copy_is_not_a_read_failure(self):
        self.git_init()
        (self.fixture / "docs/status.md").unlink()
        self.assertFalse([e for e in self.errors() if "cannot be read" in e])

    # secret scanner
    def append_line(self, relative, text):
        """Append text as a new last line and return its line number."""
        path = self.fixture / relative
        original = path.read_text(encoding="utf-8")
        separator = "\n" if original and not original.endswith(("\n", "\r")) else ""
        path.write_text(original + separator + text + "\n", encoding="utf-8")
        return len(original.splitlines()) + 1

    def test_append_line_separates_an_unterminated_last_line(self):
        for original, expected, number in [("only", "only\nnext\n", 2),
                                           ("a\nb", "a\nb\nnext\n", 3),
                                           ("a\n", "a\nnext\n", 2),
                                           ("", "next\n", 1)]:
            with self.subTest(original=original):
                self.write("docs/appended.md", original)
                self.assertEqual(self.append_line("docs/appended.md", "next"), number)
                self.assertEqual(
                    (self.fixture / "docs/appended.md").read_text(encoding="utf-8"),
                    expected)

    def test_secret_patterns_detected(self):
        for target in ["docs/architecture.md", SKILL_REF]:
            for rule, value in fake_secrets():
                with self.subTest(file=target, rule=rule, value=value[:8]):
                    path = self.fixture / target
                    original = path.read_text(encoding="utf-8")
                    try:
                        line = self.append_line(target, "Example: " + value)
                        errors = self.errors()
                        expected = "%s: line %d: " % (target, line)
                        self.assertTrue(
                            any(expected in e and "(%s, fingerprint " % rule in e
                                for e in errors),
                            "expected %r with %s, got: %r" % (expected, rule, errors))
                    finally:
                        path.write_text(original, encoding="utf-8")

    def test_secret_value_is_not_printed(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "token " + token)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
        self.assertIn(fingerprint(token), result.stdout)
        self.assertNotIn(token, result.stdout + result.stderr)
        self.assertNotIn(token[4:20], result.stdout + result.stderr)

    def test_placeholders_are_not_secrets(self):
        self.append("docs/architecture.md",
                    '\npassword = "<your-password>"\n'
                    'api_key: "${KEY}"\n'
                    'client_secret = "%CLIENT_SECRET%"\n'
                    'access_token: "{{ token }}"\n'
                    "Keep the password and the token out of the repository.\n")
        self.assertEqual(self.errors(), [])

    def assert_assignment(self, text, expect):
        """Append text as a new line and check whether secret-assignment is
        reported for that line."""
        number = self.append_line("docs/architecture.md", text)
        errors = self.errors()
        found = any("line %d: " % number in e
                    and "(secret-assignment, fingerprint " in e for e in errors)
        self.assertEqual(found, expect, "%r -> %r" % (text, errors))

    def test_unquoted_yaml_credential_detected(self):
        self.assert_assignment("api" + "_key: " + "Zq8" + "fT3" + "vLm9x", True)
        self.assert_assignment("client" + "_secret: " + "Zq8" + "fT3" + "vLm9x", True)

    def test_unquoted_properties_credential_detected(self):
        self.assert_assignment("db.pass" + "word=" + "Zq8" + "fT3" + "vLm9x", True)
        self.assert_assignment("store" + "Password = " + "Zq8" + "fT3" + "vLm9x", True)

    def test_prefixed_credential_key_detected(self):
        value = "Zq8" + "fT3" + "vLm9x"
        for text in ["DB_PASS" + "WORD=" + value,
                     "db.pass" + "word: " + value,
                     "aws-sec" + "ret: " + value,
                     "My.Db_Pass" + "word = " + '"' + value + '"']:
            with self.subTest(text=text):
                self.assert_assignment(text, True)

    def test_credential_name_inside_longer_identifier_is_ignored(self):
        value = "Zq8" + "fT3" + "vLm9x"
        self.assert_assignment("pass" + "word_hint_label = " + '"' + value + '"', False)
        self.assert_assignment("pass" + "word_hint_label: " + value, False)
        self.assert_assignment("my_api" + "_keyring = " + value, False)
        self.assert_assignment("pass" + "word_hint = " + value, False)
        self.assert_assignment("sec" + "retary: " + value, False)
        self.assert_assignment("token" + "izer: " + value, False)
        self.assert_assignment("db_sec" + "ret_name: " + value, False)
        self.assert_assignment("show" + "Secret: " + value, False)
        self.assert_assignment("is" + "Secret" + "Visible: " + value, False)

    def test_assignment_requires_matching_quotes(self):
        value = "Zq8" + "fT3" + "vLm9x"
        self.assert_assignment("pass" + "word = " + '"' + value + "'", False)
        self.assert_assignment("pass" + "word = " + "'" + value + '"', False)
        self.assert_assignment("pass" + "word = " + "'" + value + "'", True)

    def test_quoted_value_may_contain_the_other_quote_character(self):
        head, tail = "Zq8" + "fT3", "vLm9x"
        for text in ["pass" + "word = '" + head + '"' + tail + "'",
                     "pass" + "word = \"" + head + "'" + tail + '"',
                     "pass" + "word: '" + head + '"' + tail + "'",
                     "api" + "_key \"" + head + "'" + tail + '"']:
            with self.subTest(text=text):
                self.assert_assignment(text, True)

    def test_quoted_value_with_the_other_quote_still_needs_length(self):
        self.assert_assignment("pass" + "word = 'a\"b'", False)

    def test_unquoted_placeholders_are_not_secrets(self):
        for text in ["pass" + "word: <your-password>",
                     "api" + "_key=${API_KEY}",
                     "client" + "_secret: %CLIENT_SECRET%",
                     "pass" + "word=",
                     "pass" + "word: ",
                     "pass" + "word: your-password-here",
                     "api" + "_key: example-value-123",
                     "pass" + "word = changeme123",
                     "pass" + "word = System.getenv(" + '"X")',
                     "pass" + "word: short"]:
            with self.subTest(text=text):
                self.assert_assignment(text, False)

    PLACEHOLDER_WORDS = ["sample", "your", "example", "changeme", "placeholder",
                         "dummy", "redacted", "xxxx"]

    def test_values_that_only_start_with_a_placeholder_word_are_reported(self):
        for word in self.PLACEHOLDER_WORDS:
            tail = "-x9Q7z2Lm"  # synthetic, mixes letters and digits
            for text in ["pass" + "word = " + '"' + word + tail + '"',
                         "pass" + "word: " + word + tail]:
                with self.subTest(text=text):
                    self.assert_assignment(text, True)

    def test_quoted_value_with_delimiter_after_a_placeholder_word_is_reported(self):
        for value in ["example;x9Q7z2Lm", "example,x9Q7z2Lm", "redacted#x9Q7z2Lm",
                      "your-password;x9Q7z2Lm"]:
            for text in ["pass" + "word = " + '"' + value + '"',
                         "pass" + "word: " + "'" + value + "'"]:
                with self.subTest(text=text):
                    self.assert_assignment(text, True)

    def test_whole_placeholder_forms_are_not_secrets(self):
        for value in ["your-password-here", "your_api_key_here", "changeme",
                      "change-me", "changeme123", "example", "example-value-123",
                      "sample-token", "dummy_value", "placeholder", "redacted",
                      "xxxxxxxx", "XXXX-XXXX", "********", "<token-goes-here>",
                      "${SECRET_VALUE}", "{secret_value}", "%SECRET_VALUE%",
                      "$SECRET_VALUE"]:
            for text in ["pass" + "word = " + '"' + value + '"',
                         "pass" + "word: " + value]:
                with self.subTest(text=text):
                    self.assert_assignment(text, False)

    def test_non_utf8_file_is_warned_not_failed(self):
        (self.fixture / "docs" / "diagram.bin").write_bytes(b"\xff\xfe\x00\x81binary")
        errors, warnings = self.validate()
        self.assertEqual(errors, [])
        self.assertTrue(any(w.startswith("[toolkit] docs/diagram.bin: not scanned for secrets")
                            for w in warnings), warnings)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_inherited_git_dir_does_not_redirect_direct_validate_calls(self):
        other = Path(self._tmp.name) / "other-repo"
        other.mkdir()
        (other / ".env").write_text("X=1\n", encoding="utf-8")
        for args in (["init", "-q", "--object-format=sha1"], ["add", ".env"]):
            subprocess.run(["git", "-C", str(other)] + args, check=True,
                           capture_output=True, env=git_env())
        with mock.patch.dict(os.environ, {"GIT_DIR": str(other / ".git")}):
            errors, _warnings = self.validate()
            allowed = self.validate(allowlist={})[0]
        self.assertEqual(errors, [])
        self.assertEqual(allowed, [])

    # allowlist
    def test_allowlist_suppresses_exact_finding(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "token " + token)
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        self.assertEqual(self.validate(allowlist=allow)[0], [])

    def test_allowlist_does_not_cover_another_file(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "token " + token)
        self.append_line("docs/status.md", "token " + token)
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("docs/status.md: line", errors[0])

    def test_allowlist_does_not_cover_another_rule_on_the_same_line(self):
        token = "gh" + "p_" + "A1b2" * 9
        key_id = "AK" + "IA" + "Q" * 16
        self.append_line("docs/architecture.md", token + " " + key_id)
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("(secret-aws-key-id, fingerprint %s)" % fingerprint(key_id), errors[0])

    def test_allowlist_does_not_cover_changed_text(self):
        old = "gh" + "p_" + "A1b2" * 9
        new = "gh" + "p_" + "C3d4" * 9
        self.append_line("docs/architecture.md", "token " + new)
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(old)):
                 "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertTrue(any(fingerprint(new) in e for e in errors), errors)
        self.assertTrue(any("stale allowlist entry" in e for e in errors), errors)

    def test_allowlist_rejects_non_secret_rule(self):
        self.write(".env", "x\n")
        allow = {(".env", "private-path", ""): "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertTrue(any("private-only path" in e for e in errors), errors)
        self.assertTrue(any("allowlist only covers secret-* rules" in e for e in errors),
                        errors)

    def test_allowlist_entry_is_consumed_once(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "token " + token)
        second = self.append_line("docs/architecture.md", "again " + token)
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("line %d: " % second, errors[0])

    def test_same_line_duplicate_secret_needs_one_allowlist_entry_each(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "twice %s and %s" % (token, token))
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn(fingerprint(token), errors[0])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_same_line_duplicate_secret_reported_per_occurrence_across_copies(self):
        self.git_init()
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/status.md", "twice %s and %s" % (token, token))
        self.git("add", "docs/status.md")
        self.append("docs/status.md", "More text.\n")
        errors = self.errors()
        self.assertEqual(len(errors), 2, errors)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_shifted_line_between_staged_and_working_copy_is_one_finding(self):
        self.git_init()
        token = "gh" + "p_" + "A1b2" * 9
        staged_line = self.append_line("docs/status.md", "token " + token)
        self.git("add", "docs/status.md")
        path = self.fixture / "docs/status.md"
        lines = path.read_text(encoding="utf-8").splitlines()
        lines.insert(staged_line - 1, "An inserted line.")
        path.write_text("\n".join(lines) + "\n", encoding="utf-8")
        allow = {("docs/status.md", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        errors = self.validate(allowlist=allow)[0]
        self.assertEqual(errors, [])
        errors = self.validate(allowlist={})[0]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("line %d: " % staged_line, errors[0])

    def test_allowlist_reason_must_be_a_nonblank_string(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "token " + token)
        for reason in (False, None, 0, 1, True, ["x"]):
            with self.subTest(reason=reason):
                allow = {("docs/architecture.md", "secret-github-token",
                          fingerprint(token)): reason}
                errors = self.validate(allowlist=allow)[0]
                self.assertTrue(any("likely GitHub token" in e for e in errors), errors)
                self.assertTrue(any("allowlist entry has no reason" in e for e in errors),
                                errors)

    def test_stale_allowlist_entry_rejected(self):
        allow = {("docs/architecture.md", "secret-github-token", "0" * 12):
                 "no longer present"}
        errors = self.validate(allowlist=allow)[0]
        self.assertEqual(len(errors), 1, errors)
        self.assertIn("docs/architecture.md: stale allowlist entry", errors[0])

    def allowlist_rules(self, relative):
        """Rule IDs reported for relative when an allowlist entry for it
        matches nothing that can be scanned."""
        allow = {(relative, "secret-github-token", "0" * 12): "synthetic example"}
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture,
                                                             allowlist=allow)
        return [d["ruleId"] for d in found if d["path"] == relative]

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_allowlist_entry_is_not_stale_when_staged_copy_unreadable(self):
        self.git_init()
        self.git("update-index", "--add", "--info-only", "--cacheinfo",
                 "100644,%s,docs/status.md" % ("1" * 40))
        self.assertEqual(self.allowlist_rules("docs/status.md"),
                         ["AAT-STRUCT-006", "AAT-STRUCT-093"])
        # Another, fully scanned path is still reported.
        self.assertEqual(self.allowlist_rules("docs/architecture.md"),
                         ["AAT-STRUCT-099"])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_allowlist_entry_is_not_stale_when_path_unmerged(self):
        self.git_init()
        oid = subprocess.run(
            ["git", "-C", str(self.fixture), "rev-parse", ":docs/status.md"],
            check=True, capture_output=True, text=True, env=git_env()).stdout.strip()
        records = "0 %s\tdocs/status.md\n" % ("0" * 40) + "".join(
            "100644 %s %d\tdocs/status.md\n" % (oid, n) for n in (1, 2, 3))
        subprocess.run(["git", "-C", str(self.fixture), "update-index",
                        "--index-info"], input=records, check=True,
                       capture_output=True, text=True, env=git_env())
        self.assertEqual(self.allowlist_rules("docs/status.md"),
                         ["AAT-STRUCT-006", "AAT-STRUCT-092"])

    def test_allowlist_entry_is_not_stale_when_working_copy_unreadable(self):
        self.write("docs/data.bin", "x\n")
        with self.refuse_open("data.bin"):
            self.assertEqual(self.allowlist_rules("docs/data.bin"),
                             ["AAT-STRUCT-003", "AAT-STRUCT-006"])

    def test_allowlist_entry_is_not_stale_when_no_copy_is_utf8(self):
        (self.fixture / "docs/data.bin").write_bytes(b"\xff\xfe")
        self.assertEqual(self.allowlist_rules("docs/data.bin"),
                         ["AAT-STRUCT-005", "AAT-STRUCT-006"])

    def test_unverifiable_allowlist_entry_cannot_exit_0(self):
        (self.fixture / "docs/data.bin").write_bytes(b"\xff\xfe")
        plain = self.run_cli()  # the warning alone stays a warning
        self.assertEqual(plain.returncode, 0, plain.stdout)
        self.assertIn("AAT-STRUCT-005", plain.stdout)
        # The same CLI, in a process whose allowlist holds an unused entry.
        code = ("import sys; sys.path.insert(0, sys.argv[1]); "
                "import validate_toolkit as v; "
                "v.BOUNDARY_ALLOWLIST['docs/data.bin', 'secret-github-token', "
                "'0' * 12] = 'synthetic example'; "
                "sys.exit(v.main(sys.argv[2:]))")
        for extra in ([], ["--format", "json"]):
            with self.subTest(extra=extra):
                result = subprocess.run(
                    [sys.executable, "-B", "-c", code, str(SCRIPTS), "--root",
                     str(self.fixture)] + extra,
                    capture_output=True, text=True, env=git_env())
                self.assertEqual(result.returncode, 1, result.stdout + result.stderr)
                self.assertIn("allowlist entry could not be verified (file not "
                              "fully scanned)", result.stdout)
                self.assertIn("AAT-STRUCT-006", result.stdout)
                self.assertNotIn("AAT-STRUCT-099", result.stdout)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_used_allowlist_entry_on_a_partly_scanned_path_is_not_reported(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.git_init()
        path = self.fixture / "docs/data.bin"
        path.write_text("token " + token + "\n", encoding="utf-8")
        self.git("add", "docs/data.bin")
        path.write_bytes(b"\xff\xfe")
        allow = {("docs/data.bin", "secret-github-token", fingerprint(token)):
                 "synthetic example"}
        errors, warnings = self.validate(allowlist=allow)
        self.assertEqual(errors, [])
        self.assertEqual(len(without_budget_warning_lines(warnings)), 1, warnings)

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_allowlist_entry_is_not_stale_when_one_copy_is_not_utf8(self):
        self.git_init()
        path = self.fixture / "docs/data.bin"
        for staged, working in ((b"\xff\xfe", b"x\n"), (b"x\n", b"\xff\xfe")):
            with self.subTest(staged=staged, working=working):
                path.write_bytes(staged)
                self.git("add", "docs/data.bin")
                path.write_bytes(working)
                self.assertEqual(self.allowlist_rules("docs/data.bin"),
                                 ["AAT-STRUCT-005", "AAT-STRUCT-006"])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_allowlist_entry_is_stale_when_working_copy_is_absent(self):
        self.git_init()
        (self.fixture / "docs/status.md").unlink()
        self.assertIn("AAT-STRUCT-099", self.allowlist_rules("docs/status.md"))

    def test_allowlist_entry_is_not_stale_when_path_is_a_link(self):
        (self.fixture / "docs/status.md").unlink()
        self.symlink("docs/status.md", self.outside("status.md"))
        rules = self.allowlist_rules("docs/status.md")
        self.assertIn("AAT-STRUCT-011", rules)
        self.assertIn("AAT-STRUCT-006", rules)
        self.assertNotIn("AAT-STRUCT-099", rules)

    def test_allowlist_entry_without_reason_rejected(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.append_line("docs/architecture.md", "token " + token)
        allow = {("docs/architecture.md", "secret-github-token", fingerprint(token)): " "}
        errors = self.validate(allowlist=allow)[0]
        self.assertTrue(any("allowlist entry has no reason" in e for e in errors), errors)

    def test_shipped_allowlist_is_empty(self):
        self.assertEqual(validate_toolkit.BOUNDARY_ALLOWLIST, {})

    # distributable set
    def test_distributable_set_is_exactly_product_assets(self):
        files = validate_toolkit.distributable_files(ROOT)
        self.assertEqual(sorted(files), sorted([
            SKILL, SKILL_REF, INSPECT_SKILL, INSPECT_SKILL_REF, AGENT,
            "templates/consumer-claude-guidance.md"] + UI_PIPELINE_ASSETS
            + SPECIALIST_AGENTS + SPECIALIST_SKILLS + ANDROID_CLI_ASSETS))
        for relative in files:
            # Optional packs are copied only by `aat packs enable`.
            self.assertFalse(relative.startswith("packs/"), relative)
            self.assertFalse(relative.startswith(("docs/", "scripts/")), relative)
            self.assertNotIn(relative, ("CLAUDE.md", ".claude/CLAUDE.md", ".gitignore"))

    PYCACHE = ".claude/skills/android-select-architecture/__pycache__/cache.pyc"
    NOT_PUBLISHABLE = (": would be copied with the asset but is not in the "
                       "publishable file set (distributable")

    def test_extra_template_is_not_distributable(self):
        self.write("templates/notes.md", "# Notes\n")
        self.assertNotIn("templates/notes.md",
                         validate_toolkit.distributable_files(self.fixture))
        self.assertEqual(self.errors(), [])

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_ignored_pycache_in_skill_dir_rejected(self):
        self.git_init()
        path = self.fixture / self.PYCACHE
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\x00")
        self.assertNotIn(self.PYCACHE, self.file_set().paths)
        self.assert_rejected(self.PYCACHE + self.NOT_PUBLISHABLE)

    def test_pycache_in_skill_dir_rejected_in_tree_mode(self):
        path = self.fixture / self.PYCACHE
        path.parent.mkdir(parents=True)
        path.write_bytes(b"\x00")
        self.assertEqual(self.file_set().mode, "tree")
        # Tree mode now audits caches, so the file is publishable and is
        # rejected as an unlinked supporting file instead.
        self.assertIn(self.PYCACHE, self.file_set().paths)
        self.assert_rejected(self.PYCACHE + ": supporting file is not linked")

    def test_tree_mode_audits_cache_directories(self):
        token = "gh" + "p_" + "A1b2" * 9
        self.write("docs/__pycache__/.env", "X=1\n")
        self.write("docs/__pycache__/notes.txt", "token " + token + "\n")
        self.assertEqual(self.file_set().mode, "tree")
        self.assertIn("docs/__pycache__/.env", self.file_set().paths)
        self.assert_rejected("docs/__pycache__/.env: private-only path (private-path")
        self.assert_rejected("docs/__pycache__/notes.txt: line 1: likely ")

    def test_maintainer_file_in_skill_dir_rejected(self):
        shutil.copy2(str(self.fixture / ".claude/CLAUDE.md"),
                     str(self.fixture / ".claude/skills/android-select-architecture/CLAUDE.md"))
        self.assert_rejected(".claude/skills/android-select-architecture/CLAUDE.md: "
                             "maintainer-only or private file in a distributable asset "
                             "(distributable")

    def test_non_markdown_in_agents_dir_rejected(self):
        for relative in [".claude/agents/notes.txt", ".claude/agents/extra/helper.md"]:
            with self.subTest(path=relative):
                self.write(relative, "x\n")
                try:
                    self.assert_rejected(relative + ": .claude/agents/ holds only "
                                         "Markdown agent files (distributable")
                finally:
                    (self.fixture / relative).unlink()

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_staged_non_markdown_agent_file_deleted_on_disk_rejected(self):
        relative = ".claude/agents/notes.txt"
        self.git_init()
        self.write(relative, "x\n")
        self.git("add", relative)
        (self.fixture / relative).unlink()
        self.assertIn(relative, self.file_set().paths)
        self.assert_rejected(relative + ": .claude/agents/ holds only "
                             "Markdown agent files (distributable")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_staged_maintainer_file_in_skill_dir_deleted_on_disk_rejected(self):
        relative = ".claude/skills/android-select-architecture/CLAUDE.md"
        self.git_init()
        shutil.copy2(str(self.fixture / ".claude/CLAUDE.md"), str(self.fixture / relative))
        self.git("add", relative)
        (self.fixture / relative).unlink()
        self.assert_rejected(relative + ": maintainer-only or private file in a "
                             "distributable asset (distributable")

    # independence from private configuration
    def test_runs_without_private_config(self):
        with tempfile.TemporaryDirectory(prefix="toolkit-home-") as home, \
                tempfile.TemporaryDirectory(prefix="toolkit-cwd-") as cwd:
            env = {"PATH": os.environ.get("PATH", ""), "HOME": home, "USERPROFILE": home}
            if os.name == "nt":
                env["SYSTEMROOT"] = os.environ.get("SYSTEMROOT", "")
            result = self.run_cli(cwd=cwd, env=env)
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertIn("file set: tree", result.stdout)

    def test_validator_reads_no_environment_and_opens_no_network(self):
        source = (SCRIPTS / "validate_toolkit.py").read_text(encoding="utf-8")
        self.assertEqual(environment_or_network_uses(source), [])

    def test_environment_and_network_audit_detects_violations(self):
        bad = ("import os\nimport socket\nfrom urllib.request import urlopen\n"
               "from os import getenv\nx = os.environ['A']\ny = os.getenv('B')\n")
        self.assertEqual(len(environment_or_network_uses(bad)), 5)

    def test_environment_and_network_audit_sees_aliases_and_members(self):
        self.assertEqual(
            environment_or_network_uses("from urllib import request\n"),
            ["import urllib.request"])
        aliased = ("import os as operating_system\n"
                   "value = operating_system.getenv('C')\n")
        self.assertEqual(environment_or_network_uses(aliased), ["os.getenv"])
        self.assertEqual(
            environment_or_network_uses("from urllib import parse\nimport os.path\n"),
            [])

    # public dependency audit
    def test_scripts_import_only_stdlib(self):
        siblings = {p.stem for p in SCRIPTS.glob("*.py")}
        for script in sorted(SCRIPTS.glob("*.py")):
            for name in absolute_imports(script.read_text(encoding="utf-8")):
                with self.subTest(script=script.name, module=name):
                    self.assertTrue(name == "__future__" or name in siblings
                                    or module_is_stdlib(name),
                                    "%s imports non-standard module %s" % (script.name, name))

    def test_stdlib_audit_detects_non_stdlib_modules(self):
        self.assertTrue(module_is_stdlib("json"))
        self.assertTrue(module_is_stdlib("sys"))
        self.assertTrue(module_is_stdlib("unicodedata"))
        self.assertFalse(module_is_stdlib("validate_toolkit"))
        self.assertFalse(module_is_stdlib("no_such_module_for_toolkit_audit"))

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_ignored_file_in_skill_dir_rejected(self):
        self.git_init()
        relative = ".claude/skills/android-select-architecture/references/cache.pyc"
        (self.fixture / relative).write_bytes(b"\x00")
        self.assertNotIn(relative, self.file_set().paths)
        self.assert_rejected(relative + ": would be copied with the asset but is not "
                             "in the publishable file set (distributable")

    @unittest.skipUnless(HAS_GIT, "git that supports the validator's read options is not installed")
    def test_distributable_directory_unlistable_after_check_links_is_reported(self):
        skill = ".claude/skills/android-select-architecture"
        real_scandir = os.scandir
        real_links = validate_toolkit.Validator.check_links
        for directory in (skill + "/local", skill + "/local/deep", skill,
                          ".claude/agents"):
            for by_fd in sorted({False, validate_toolkit.FD_WALK}):
                for moment in ("never", "late", "always"):
                    with self.subTest(directory=directory, by_fd=by_fd,
                                      moment=moment):
                        self.tearDown()
                        self.setUp()
                        self.git_init()
                        ignored = directory + "/cache.pyc"
                        self.write(ignored, "x\n")
                        self.assertNotIn(ignored, self.file_set().paths)
                        sealed = os.stat(str(self.fixture / directory))
                        failing = [True] if moment == "always" else []
                        failed = []

                        def scandir(target):
                            if failing and os.path.samestat(os.stat(target), sealed):
                                failed.append(target)
                                raise PermissionError(13, "Permission denied",
                                                      str(self.fixture))
                            return real_scandir(target)

                        def links(validator):
                            real_links(validator)
                            if moment == "late":
                                failing.append(True)

                        out, err = io.StringIO(), io.StringIO()
                        with mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                                mock.patch.object(validate_toolkit.os, "scandir",
                                                  scandir), \
                                mock.patch.object(validate_toolkit.Validator,
                                                  "check_links", links), \
                                scrubbed_git_environ(), \
                                contextlib.redirect_stdout(out), \
                                contextlib.redirect_stderr(err):
                            code = validate_toolkit.main(
                                ["--root", str(self.fixture), "--format", "json"])
                        self.assertEqual(code, 1)
                        self.assertEqual(bool(failed), moment != "never")
                        found = json_findings(out.getvalue())
                        rules = [(d["ruleId"], d["path"]) for d in found]
                        if moment == "never":
                            self.assertIn(("AAT-STRUCT-097", ignored), rules)
                            self.assertNotIn("AAT-STRUCT-004", [r for r, _ in rules])
                            continue
                        # Once, also when check_links already reported it.
                        self.assertEqual([r for r in rules if r[0] == "AAT-STRUCT-004"],
                                         [("AAT-STRUCT-004", directory)])
                        self.assertNotIn(("AAT-STRUCT-097", ignored), rules)
                        self.assertNotIn(self._tmp.name,
                                         out.getvalue() + err.getvalue())

    def late_failure_rules(self, by_fd, *patches):
        """(ruleId, path) pairs of a JSON run under patches, which must exit 1
        and must not print the temporary directory."""
        out, err = io.StringIO(), io.StringIO()
        with contextlib.ExitStack() as stack:
            stack.enter_context(mock.patch.object(validate_toolkit, "FD_WALK", by_fd))
            for patch in patches:
                stack.enter_context(patch)
            stack.enter_context(scrubbed_git_environ())
            stack.enter_context(contextlib.redirect_stdout(out))
            stack.enter_context(contextlib.redirect_stderr(err))
            code = validate_toolkit.main(
                ["--root", str(self.fixture), "--format", "json"])
        self.assertEqual(code, 1)
        self.assertNotIn(self._tmp.name, out.getvalue() + err.getvalue())
        return [(d["ruleId"], d["path"]) for d in json_findings(out.getvalue())]

    def test_skills_unlistable_in_the_distributable_pass_is_reported(self):
        skills = ".claude/skills"
        real_scandir = os.scandir
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            # The second case fails check_skills too, which reports it first.
            for hooked in ("check_distributable", "check_skills"):
                with self.subTest(by_fd=by_fd, hooked=hooked):
                    sealed = os.stat(str(self.fixture / skills))
                    real_check = getattr(validate_toolkit.Validator, hooked)
                    failing, failed = [], []

                    def scandir(target):
                        if failing and os.path.samestat(os.stat(target), sealed):
                            failed.append(target)
                            raise PermissionError(13, "Permission denied",
                                                  str(self.fixture))
                        return real_scandir(target)

                    def check(validator):
                        failing.append(True)
                        return real_check(validator)

                    rules = self.late_failure_rules(
                        by_fd,
                        mock.patch.object(validate_toolkit.os, "scandir", scandir),
                        mock.patch.object(validate_toolkit.Validator, hooked, check))
                    self.assertTrue(failed)
                    self.assertEqual([r for r in rules if r[0] == "AAT-STRUCT-004"],
                                     [("AAT-STRUCT-004", skills)])
                    if hooked == "check_distributable":
                        self.assertEqual(rules, [("AAT-STRUCT-004", skills)])

    def test_link_made_after_check_links_is_reported_by_distributable(self):
        skill = ".claude/skills/android-select-architecture"
        # Where the swap happens: after the link audit, just before the
        # distributable pass, or just after a skills listing in that pass.
        cases = ((skill + "/local", "check_links"),
                 (skill + "/local/deep", "check_links"),
                 (skill + "/local", "check_distributable"),
                 (".claude/agents/local", "check_distributable"),
                 (skill, "check_distributable"),
                 (skill, "list_directories"),
                 (".claude/skills", "refused listing"))
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for relative, moment in cases:
                with self.subTest(by_fd=by_fd, relative=relative, moment=moment):
                    self.tearDown()
                    self.setUp()
                    external = self.outside("dir/inner.md")
                    external.write_text("x\n", encoding="utf-8")
                    self.symlink("probe", external.parent)  # or skip
                    (self.fixture / "probe").unlink()
                    path = self.fixture / relative
                    path.mkdir(parents=True, exist_ok=True)
                    listing = moment in ("list_directories", "refused listing")
                    owner = (validate_toolkit if listing
                             else validate_toolkit.Validator)
                    name = "list_directories" if listing else moment
                    before = moment in ("check_distributable", "refused listing")
                    real = getattr(owner, name)
                    calls = []

                    def hook(*args):
                        calls.append(name)
                        # check_skills makes the first listing.
                        swap = len(calls) == (2 if listing else 1)
                        result = None if before and swap else real(*args)
                        if swap:
                            path.rename(Path(self._tmp.name) / "moved")
                            os.symlink(str(external.parent), str(path),
                                       target_is_directory=True)
                        return real(*args) if before and swap else result

                    with self.no_outside_access():
                        rules = self.late_failure_rules(
                            by_fd, mock.patch.object(owner, name, hook))
                    self.assertTrue(path.is_symlink())
                    self.assertEqual(rules, [("AAT-STRUCT-011", relative)])

    # Paths the distributable pass tests itself, or that lie above one of them.
    DIRECT_ASSET_PATHS = ("templates/consumer-claude-guidance.md", "templates",
                          ".claude/skills", ".claude/agents", ".claude")

    def test_direct_asset_path_that_becomes_a_link_is_reported(self):
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for relative in self.DIRECT_ASSET_PATHS:
                # Just after the link audit or the secret scan, or just before
                # the distributable pass.
                for moment in ("check_links", "check_secrets",
                               "check_distributable"):
                    with self.subTest(by_fd=by_fd, relative=relative,
                                      moment=moment):
                        self.tearDown()
                        self.setUp()
                        self.symlink("probe", self.fixture)  # or skip
                        (self.fixture / "probe").unlink()
                        # Copied before the run, so that the guard knows every
                        # object behind the link.
                        path = self.fixture / relative
                        directory = path.is_dir()
                        target = self.outside("copy")
                        if directory:
                            shutil.copytree(str(path), str(target))
                        else:
                            shutil.copy2(str(path), str(target))
                        real = getattr(validate_toolkit.Validator, moment)
                        calls = []

                        def swap():
                            calls.append(moment)
                            path.rename(Path(self._tmp.name) / "moved")
                            os.symlink(str(target), str(path),
                                       target_is_directory=directory)

                        def hook(validator):
                            if moment == "check_distributable":
                                swap()
                                return real(validator)
                            result = real(validator)
                            swap()
                            return result

                        with self.no_outside_access():
                            rules = self.late_failure_rules(
                                by_fd, mock.patch.object(
                                    validate_toolkit.Validator, moment, hook))
                        self.assertEqual(calls, [moment])
                        self.assertTrue(path.is_symlink())
                        expected = [("AAT-STRUCT-011", relative)]
                        if moment == "check_links":  # other checks report too
                            rules = [r for r in rules if r[0] == "AAT-STRUCT-011"]
                        self.assertEqual(rules, expected)

    def test_link_reported_by_check_links_is_not_repeated_by_distributable(self):
        external = self.outside("dir/inner.md")
        external.write_text("x\n", encoding="utf-8")
        links = [".claude/skills/android-select-architecture/local",
                 ".claude/skills/local"]
        for relative in links:
            self.symlink(relative, external.parent)
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            with self.subTest(by_fd=by_fd):
                with self.no_outside_access():
                    rules = self.late_failure_rules(by_fd)
                self.assertEqual(rules, [("AAT-STRUCT-011", relative)
                                         for relative in links])

    def test_distributable_collects_no_skill_link_in_prune(self):
        external = self.outside("dir/inner.md")
        external.write_text("x\n", encoding="utf-8")
        relative = ".claude/skills/local"
        self.symlink(relative, external.parent)
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for prune, expected in (((), [relative]), ((relative,), []),
                                    ((".claude/skills",), [])):
                with self.subTest(by_fd=by_fd, prune=prune):
                    links = []
                    with self.no_outside_access(), mock.patch.object(
                            validate_toolkit, "FD_WALK", by_fd):
                        validate_toolkit.distributable_files(
                            self.fixture, prune, links=links)
                    self.assertEqual(links, expected)

    def test_linked_direct_asset_path_is_reported_once(self):
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for relative in self.DIRECT_ASSET_PATHS:
                with self.subTest(by_fd=by_fd, relative=relative):
                    self.tearDown()
                    self.setUp()
                    self.symlink("probe", self.fixture)  # or skip
                    (self.fixture / "probe").unlink()
                    path = self.fixture / relative
                    target = self.outside("moved")
                    path.rename(target)
                    os.symlink(str(target), str(path),
                               target_is_directory=target.is_dir())
                    with self.no_outside_access():
                        rules = self.late_failure_rules(by_fd)
                    self.assertEqual([r for r in rules if r[0] == "AAT-STRUCT-011"],
                                     [("AAT-STRUCT-011", relative)])


MANIFEST = ".claude-plugin/plugin.json"
DROP = object()


class PluginManifestCase(FixtureBase):
    """Plugin manifest loading, fields, paths and agent listing."""

    def manifest(self):
        return json.loads((self.fixture / MANIFEST).read_text(encoding="utf-8"))

    def set_manifest(self, **changes):
        data = self.manifest()
        for key, value in changes.items():
            if value is DROP:
                data.pop(key, None)
            else:
                data[key] = value
        self.write(MANIFEST, json.dumps(data, indent=2) + "\n")

    def fresh_fixture(self):
        self.tearDown()
        self.setUp()

    def test_invalid_json(self):
        self.write(MANIFEST, "{not json")
        self.assert_rejected("[claude] " + MANIFEST + ": not valid JSON")

    def raw_manifest(self):
        return (self.fixture / MANIFEST).read_text(encoding="utf-8")

    def test_nul_in_skills_path(self):
        self.set_manifest(skills="./.claude/skills/\x00")
        self.assert_rejected("'skills' path contains a null character")

    def test_nul_in_agents_entry(self):
        self.set_manifest(agents=["./.claude/agents/\x00.md"])
        self.assert_rejected("'agents' path contains a null character")

    def assert_toolkit_json_error(self, fragment):
        self.assert_rejected("[toolkit] " + MANIFEST + ": " + fragment)
        self.assertFalse(any("[claude]" in e for e in self.errors() if fragment in e))

    def test_duplicate_skills_key(self):
        text = self.raw_manifest().replace(
            '"skills":', '"skills": "./x/",\n  "skills":', 1)
        self.assertIn('"skills": "./x/"', text)
        self.write(MANIFEST, text)
        self.assert_toolkit_json_error("duplicate JSON object key")

    def test_duplicate_agents_key(self):
        text = self.raw_manifest().replace(
            '"agents":', '"agents": [],\n  "agents":', 1)
        self.assertIn('"agents": [],', text)
        self.write(MANIFEST, text)
        self.assert_toolkit_json_error("duplicate JSON object key")

    def test_duplicate_nested_author_name_key(self):
        text = json.dumps(self.manifest(), indent=2)
        text = text.replace('"author": {', '"author": {\n    "name": "dup",', 1)
        self.write(MANIFEST, text + "\n")
        self.assert_toolkit_json_error("duplicate JSON object key")

    def test_nan_constant(self):
        for constant in ("NaN", "Infinity", "-Infinity"):
            with self.subTest(constant=constant):
                self.fresh_fixture()
                text = self.raw_manifest().replace(
                    '"version":', '"version": %s, "x":' % constant, 1)
                self.write(MANIFEST, text)
                self.assert_toolkit_json_error(
                    "JSON constant %s is not allowed" % constant)

    def test_unknown_key_with_surrogate(self):
        escape = "\\" + "ud800"
        text = self.raw_manifest().replace(
            '"version":', '"%s": 1,\n  "version":' % escape, 1)
        self.assertIn('"%s": 1' % escape, text)
        self.write(MANIFEST, text)
        self.assert_rejected("[toolkit] " + MANIFEST + ": unknown key")

    def test_name_with_trailing_newline(self):
        self.set_manifest(name="agent-toolkit-for-android\n")
        self.assert_rejected("'name' must be lowercase")

    def test_fingerprint_unchanged_for_ordinary_text(self):
        self.assertEqual(validate_toolkit.fingerprint("abc"),
                         hashlib.sha256(b"abc").hexdigest()[:12])

    def test_non_object(self):
        self.write(MANIFEST, "[]\n")
        self.assert_rejected("[claude] " + MANIFEST + ": must be a JSON object")

    def test_missing_name(self):
        self.set_manifest(name=DROP)
        self.assert_rejected("[claude] " + MANIFEST + ": 'name' is required")

    def test_bad_name(self):
        self.set_manifest(name="Bad_Name")
        self.assert_rejected("[toolkit] " + MANIFEST + ": 'name' must be lowercase")

    def test_each_missing_toolkit_field(self):
        for key in ("version", "description", "license", "author"):
            with self.subTest(key=key):
                self.fresh_fixture()
                self.set_manifest(**{key: DROP})
                self.assertTrue(any(e.startswith("[toolkit] " + MANIFEST)
                                    and "'%s'" % key in e for e in self.errors()),
                                self.errors())

    def test_author_not_object(self):
        self.set_manifest(author="someone")
        self.assert_rejected("'author' must be an object")

    def test_author_blank_name(self):
        self.set_manifest(author={"name": "  "})
        self.assert_rejected("'author' must be an object")

    def test_unknown_key(self):
        self.set_manifest(unexpected="x")
        self.assert_rejected("[toolkit] " + MANIFEST + ": unknown key")

    def test_unshipped_keys(self):
        for key in ("hooks", "mcpServers"):
            with self.subTest(key=key):
                self.fresh_fixture()
                self.set_manifest(**{key: []})
                self.assert_rejected("'%s' is not shipped in this toolkit" % key)

    def test_forbidden_keys(self):
        for key in ("engines", "network"):
            with self.subTest(key=key):
                self.fresh_fixture()
                self.set_manifest(**{key: []})
                self.assert_rejected("'%s' is not allowed" % key)

    def test_path_without_dot_slash(self):
        self.set_manifest(skills=".claude/skills/")
        self.assert_rejected("[claude] " + MANIFEST + ": 'skills' path must be a "
                             "string starting with './'")

    def test_path_not_string(self):
        self.set_manifest(agents=[5])
        self.assert_rejected("[claude] " + MANIFEST + ": 'agents' path must be")

    def test_path_with_dotdot(self):
        self.set_manifest(skills="./.claude/../.claude/skills/")
        self.assert_rejected("'skills' path must not contain '..'")

    def test_missing_skills_path(self):
        shutil.rmtree(str(self.fixture / ".claude/skills"))
        self.assert_rejected("'skills' path is not a directory")

    def test_skills_path_must_be_canonical(self):
        self.set_manifest(skills="./docs/")
        self.assert_rejected("'skills' must be './.claude/skills/'")

    def test_missing_skills_key(self):
        self.set_manifest(skills=DROP)
        self.assert_rejected("[toolkit] " + MANIFEST + ": 'skills' is required "
                             "by this toolkit and must be './.claude/skills/'")

    def test_missing_agents_key(self):
        self.set_manifest(agents=DROP)
        self.assert_rejected("[toolkit] " + MANIFEST + ": 'agents' is required "
                             "by this toolkit")

    def test_agents_string_rejected_as_toolkit(self):
        self.set_manifest(agents="./.claude/agents/android-architect.md")
        self.assert_rejected("[toolkit] " + MANIFEST + ": 'agents' must be a "
                             "list of './' paths (toolkit convention)")

    def test_missing_agent_path(self):
        self.set_manifest(agents=["./.claude/agents/android-architect.md",
                                  "./.claude/agents/missing.md"])
        self.assert_rejected("'agents' entry does not exist")

    def test_duplicate_agents_entry(self):
        entry = "./.claude/agents/android-architect.md"
        self.set_manifest(agents=[entry, entry])
        self.assert_rejected("duplicate 'agents' entry")

    def test_unlisted_agent_file(self):
        self.set_manifest(agents=[])
        self.assert_rejected(AGENT + ": agent file is not listed")

    def test_non_md_agent_entry(self):
        self.write(".claude/agents/notes.txt", "x\n")
        self.set_manifest(agents=["./.claude/agents/android-architect.md",
                                  "./.claude/agents/notes.txt"])
        self.assert_rejected("'agents' entries must be .md files")

    def test_agent_entry_outside_agents_dir(self):
        self.set_manifest(agents=["./.claude/agents/android-architect.md",
                                  "./README.md"])
        self.assert_rejected("'agents' entries must be .md files")

    def test_homepage_not_https(self):
        for key in ("homepage", "repository"):
            with self.subTest(key=key):
                self.fresh_fixture()
                self.set_manifest(**{key: "http://example.com/x"})
                self.assert_rejected("[toolkit] " + MANIFEST + ": '%s' must be "
                                     "a string starting with 'https://'" % key)

    def test_homepage_not_string(self):
        self.set_manifest(homepage=3)
        self.assert_rejected("'homepage' must be a string")

    def test_real_manifest_has_homepage_and_repository(self):
        data = self.manifest()
        self.assertTrue(data["homepage"].startswith("https://"))
        self.assertTrue(data["repository"].startswith("https://"))
        self.assertEqual(self.errors(), [])


MARKETPLACE = ".claude-plugin/marketplace.json"


class MarketplaceCase(FixtureBase):
    """Marketplace manifest loading, fields and the root-plugin rule."""

    def marketplace(self):
        return json.loads((self.fixture / MARKETPLACE).read_text(encoding="utf-8"))

    def set_marketplace(self, **changes):
        data = self.marketplace()
        for key, value in changes.items():
            if value is DROP:
                data.pop(key, None)
            else:
                data[key] = value
        self.write(MARKETPLACE, json.dumps(data, indent=2) + "\n")

    def set_entry(self, **changes):
        data = self.marketplace()
        for key, value in changes.items():
            if value is DROP:
                data["plugins"][0].pop(key, None)
            else:
                data["plugins"][0][key] = value
        self.write(MARKETPLACE, json.dumps(data, indent=2) + "\n")

    def raw(self):
        return (self.fixture / MARKETPLACE).read_text(encoding="utf-8")

    def assert_tag(self, tag, fragment):
        self.assert_rejected("[%s] %s: %s" % (tag, MARKETPLACE, fragment))
        other = "toolkit" if tag == "claude" else "claude"
        self.assertFalse(any(e.startswith("[%s] %s" % (other, MARKETPLACE))
                             and fragment in e for e in self.errors()))

    def test_missing_file(self):
        (self.fixture / MARKETPLACE).unlink()
        self.assert_rejected(MARKETPLACE + ": required file is missing")

    def test_invalid_json(self):
        self.write(MARKETPLACE, "{not json")
        self.assert_tag("claude", "not valid JSON")

    def test_non_object(self):
        self.write(MARKETPLACE, "[]\n")
        self.assert_tag("claude", "must be a JSON object")

    def test_duplicate_key(self):
        text = self.raw().replace('"name":', '"name": "x",\n  "name":', 1)
        self.write(MARKETPLACE, text)
        self.assert_tag("toolkit", "duplicate JSON object key")

    def test_nan_constant(self):
        text = self.raw().replace('"name":', '"x": NaN, "name":', 1)
        self.write(MARKETPLACE, text)
        self.assert_tag("toolkit", "JSON constant NaN is not allowed")

    def test_entry_description_must_be_nonblank_string(self):
        for value in (None, {}, 5, "  "):
            with self.subTest(value=value):
                self.set_entry(description=value)
                self.assert_tag(
                    "toolkit",
                    "plugin entry 'description' must be a nonblank string")

    def test_top_level_description_must_be_nonblank_string(self):
        for value in (None, {}):
            with self.subTest(value=value):
                self.set_marketplace(description=value)
                self.assert_tag("toolkit",
                                "'description' must be a nonblank string")

    def test_missing_name(self):
        self.set_marketplace(name=DROP)
        self.assert_tag("claude", "'name' is required")

    def test_blank_name(self):
        self.set_marketplace(name="  ")
        self.assert_tag("claude", "'name' is required")

    def test_bad_name(self):
        self.set_marketplace(name="Bad_Name")
        self.assert_tag("toolkit", "'name' must be lowercase")

    def test_name_with_trailing_newline(self):
        self.set_marketplace(name="agent-toolkit-for-android\n")
        self.assert_tag("toolkit", "'name' must be lowercase")

    def test_missing_owner(self):
        self.set_marketplace(owner=DROP)
        self.assert_tag("claude", "'owner' must be an object")

    def test_missing_owner_name(self):
        self.set_marketplace(owner={})
        self.assert_tag("claude", "'owner' must be an object")

    def test_unknown_owner_key(self):
        self.set_marketplace(owner={"name": "x", "email": "y"})
        self.assert_tag("toolkit", "unknown key")

    def test_missing_plugins(self):
        self.set_marketplace(plugins=DROP)
        self.assert_tag("claude", "'plugins' must be a list")

    def test_plugins_not_a_list(self):
        self.set_marketplace(plugins={})
        self.assert_tag("claude", "'plugins' must be a list")

    def test_empty_plugins(self):
        self.set_marketplace(plugins=[])
        self.assert_tag("toolkit", "'plugins' must list exactly one plugin")

    def test_two_entries(self):
        entry = self.marketplace()["plugins"][0]
        self.set_marketplace(plugins=[entry, dict(entry)])
        self.assert_tag("toolkit", "'plugins' must list exactly one plugin")

    def test_entry_not_object(self):
        self.set_marketplace(plugins=["x"])
        self.assert_tag("claude", "each 'plugins' entry must be an object")

    def test_missing_entry_name(self):
        self.set_entry(name=DROP)
        self.assert_tag("claude", "plugin entry 'name' is required")

    def test_missing_entry_source(self):
        self.set_entry(source=DROP)
        self.assert_tag("claude", "plugin entry 'source' is required")

    def test_missing_entry_description(self):
        self.set_entry(description=DROP)
        self.assert_tag("toolkit", "plugin entry 'description' is required")

    def test_source_without_dot_slash(self):
        self.set_entry(source="other")
        self.assert_tag("claude", "plugin entry 'source' must start with './'")

    def test_source_with_dotdot(self):
        self.set_entry(source="./../x")
        self.assert_tag("claude", "plugin entry 'source' must not contain '..'")

    def test_source_not_the_root_plugin(self):
        self.write("other/.claude-plugin/plugin.json", "{}\n")
        self.set_entry(source="./other/")
        self.assert_tag("toolkit", "plugin entry 'source' must be './'")

    def test_object_source_rejected(self):
        self.set_entry(source={"source": "github", "repo": "x/y"})
        self.assert_tag("toolkit", "plugin entry 'source' must be './'")

    def test_source_rule_ids(self):
        path_rules = {"AAT-STRUCT-060", "AAT-STRUCT-064"}
        for value, expected in [({}, {"AAT-STRUCT-064"}),
                                (5, {"AAT-STRUCT-064"}),
                                (None, {"AAT-STRUCT-064"}),
                                ([], {"AAT-STRUCT-064"}),
                                ("./other/", {"AAT-STRUCT-060"}),
                                ("other", path_rules),
                                ("./", set())]:
            with self.subTest(source=value):
                self.set_entry(source=value)
                with scrubbed_git_environ():
                    found, _ = validate_toolkit.validate_diagnostics(self.fixture)
                self.assertEqual({d["ruleId"] for d in found
                                  if d["path"] == MARKETPLACE
                                  and d["ruleId"] in path_rules}, expected)

    def test_source_missing_directory(self):
        self.set_entry(source="./missing/")
        self.assert_tag("toolkit", "plugin entry 'source' does not contain "
                        ".claude-plugin/plugin.json")

    def test_nul_in_source(self):
        self.set_entry(source="./\x00")
        self.assert_tag("toolkit", "plugin entry 'source' contains a null")

    def test_entry_name_differs_from_plugin_json(self):
        self.set_entry(name="other-name")
        self.assert_tag("toolkit", "plugin entry 'name' must equal the plugin.json "
                        "'name'")

    def test_unknown_top_level_key(self):
        self.set_marketplace(unexpected="x")
        self.assert_tag("toolkit", "unknown key")

    def test_unknown_entry_key(self):
        self.set_entry(unexpected="x")
        self.assert_tag("toolkit", "unknown key")


class PackageAuditCase(unittest.TestCase):
    """Static check of the real repository's publishable file set.

    This covers the files git tracks and the validator would publish. It does
    not install the plugin; the comparison of an actual Claude Code plugin
    install against the tracked files is recorded separately in
    docs/verification/plugin-distribution.md.
    """

    def paths(self):
        with scrubbed_git_environ():
            return validate_toolkit.publishable_files(ROOT).paths

    def test_expected_files_are_publishable(self):
        paths = set(self.paths())
        for relative in (MANIFEST, MARKETPLACE, ".claude/CLAUDE.md", SKILL,
                         SKILL_REF, AGENT):
            self.assertIn(relative, paths)

    def test_no_listed_path_is_private(self):
        for relative in self.paths():
            with self.subTest(relative=relative):
                self.assertIsNone(validate_toolkit.private_path_reason(relative))

    def test_claude_directory_holds_only_public_assets(self):
        for relative in self.paths():
            if relative.startswith(".claude/"):
                self.assertTrue(
                    relative == ".claude/CLAUDE.md"
                    or relative.startswith((".claude/skills/", ".claude/agents/")),
                    relative)

    def test_no_root_claude_md_or_duplicate_directories(self):
        for relative in self.paths():
            self.assertNotEqual(relative, "CLAUDE.md")
            self.assertFalse(relative.startswith(("skills/", "agents/")), relative)


class PluginStructureCase(FixtureBase):
    """Required files, one canonical copy, and the real repository."""

    def test_missing_manifest(self):
        (self.fixture / MANIFEST).unlink()
        self.assert_rejected(MANIFEST + ": required file is missing")

    def test_missing_claude_md(self):
        (self.fixture / ".claude/CLAUDE.md").unlink()
        self.assert_rejected(".claude/CLAUDE.md: required file is missing")

    def test_root_claude_md_alone_is_not_enough(self):
        (self.fixture / ".claude/CLAUDE.md").unlink()
        self.write("CLAUDE.md", "# Maintainer notes\n")
        self.assert_rejected(".claude/CLAUDE.md: required file is missing")
        self.assert_rejected("[toolkit] CLAUDE.md: CLAUDE.md at the plugin "
                             "root is not loaded")

    def test_root_claude_md_rejected(self):
        self.write("CLAUDE.md", "# Maintainer notes\n")
        self.assert_rejected("[toolkit] CLAUDE.md: CLAUDE.md at the plugin "
                             "root is not loaded")

    def test_root_skills_directory(self):
        self.write("skills/x/readme.txt", "x\n")
        self.assert_rejected("skills: top-level directory duplicates .claude/skills/")

    def test_root_agents_directory(self):
        self.write("agents/x.txt", "x\n")
        self.assert_rejected("agents: top-level directory duplicates .claude/agents/")

    def test_stray_skill_md(self):
        self.write("docs/SKILL.md", "---\nname: x\n---\nbody\n")
        self.assert_rejected("docs/SKILL.md: SKILL.md outside .claude/skills/<name>/")

    def test_nested_skill_md(self):
        self.write(".claude/skills/android-select-architecture/references/SKILL.md",
                   "x\n")
        self.assert_rejected("SKILL.md outside .claude/skills/<name>/")

    def test_real_repository_validates(self):
        with scrubbed_git_environ():
            errors, _ = validate_toolkit.validate(ROOT)
        self.assertEqual(errors, [])

    def test_manifest_lists_agent_and_skills_directory(self):
        data = json.loads((ROOT / MANIFEST).read_text(encoding="utf-8"))
        self.assertIn("./.claude/agents/android-architect.md", data["agents"])
        self.assertEqual(data["skills"], "./.claude/skills/")
        self.assertTrue((ROOT / ".claude/skills/android-select-architecture").is_dir())

    def test_skill_and_agent_files_at_manual_copy_paths(self):
        for relative in (SKILL, SKILL_REF, AGENT):
            self.assertTrue((ROOT / relative).is_file(), relative)


class PluginBoundaryCase(unittest.TestCase):
    def test_claude_md_is_public(self):
        self.assertIsNone(validate_toolkit.private_path_reason(".claude/CLAUDE.md"))

    def test_other_claude_files_stay_private(self):
        for relative in (".claude/other.md", ".claude/settings.local.json",
                         ".claude/CLAUDE.local.md", ".claude/sub/CLAUDE.md"):
            with self.subTest(relative=relative):
                self.assertIsNotNone(validate_toolkit.private_path_reason(relative))


def json_findings(stdout):
    """The diagnostics in a --format json document, without the repository's
    known preload budget warnings (see without_budget_warnings)."""
    return without_budget_warnings(json.loads(stdout)["diagnostics"])


def diagnostic_key(found):
    return (found["path"], found["ruleId"], found["severity"], found["message"])


class ContractCase(FixtureBase):
    """The public contract: rule IDs, severities, paths, formats, exit codes."""

    def assert_no_traceback(self, result):
        self.assertIn(result.returncode, (0, 1), result.stderr)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def assert_finding(self, rule, path, severity="error", **kwargs):
        """Run the JSON format and return the message of the first finding
        with this rule, path and severity. kwargs go to run_cli."""
        result = self.run_cli("--format", "json", **kwargs)
        self.assert_no_traceback(result)
        self.assertEqual(result.returncode, 1, result.stdout)
        found = json_findings(result.stdout)
        matching = [d["message"] for d in found
                    if (d["ruleId"], d["path"], d["severity"])
                    == (rule, path, severity)]
        self.assertTrue(matching, "no %s %s at %s in %r"
                        % (severity, rule, path, found))
        return matching[0]

    def test_contract_valid_fixture(self):
        text = self.run_cli()
        self.assertEqual(text.returncode, 0, text.stdout + text.stderr)
        result = self.run_cli("--format", "json")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        document = json.loads(result.stdout)
        self.assertIs(document["ok"], True)
        self.assertEqual(without_budget_warnings(document["diagnostics"]), [])
        self.assertEqual(document["summary"], {"errors": 0,
                                               "warnings": len(BUDGET_WARNING_PATHS)})

    def test_contract_missing_manifest(self):
        (self.fixture / MANIFEST).unlink()
        message = self.assert_finding("AAT-STRUCT-010", MANIFEST)
        self.assertTrue(message.startswith("required file is missing; create it"))
        self.assertIn("a JSON object with at least 'name'", message)
        text = self.run_cli()
        self.assertEqual(text.returncode, 1)
        lines = [line for line in text.stdout.splitlines()
                 if line.startswith("ERROR [toolkit] %s: required file is missing"
                                    % MANIFEST)]
        self.assertEqual(len(lines), 1, text.stdout)
        self.assertTrue(lines[0].endswith(" [AAT-STRUCT-010]"), lines[0])

    def test_contract_malformed_manifest(self):
        self.write(MANIFEST, "{not json")
        self.assertEqual(self.assert_finding("AAT-STRUCT-050", MANIFEST),
                         "not valid JSON")
        self.assert_no_traceback(self.run_cli())

    def test_contract_missing_skill_md(self):
        (self.fixture / SKILL).unlink()
        message = self.assert_finding("AAT-STRUCT-028", SKILL.rsplit("/", 1)[0])
        self.assertIn("create SKILL.md", message)
        self.assertIn("'name'", message)
        self.assertIn("'description'", message)
        self.assertIn("create it at this path",
                      self.assert_finding("AAT-STRUCT-010", SKILL))

    def test_contract_missing_required_metadata(self):
        for relative, field, rule in [(SKILL, "description", "AAT-STRUCT-035"),
                                      (AGENT, "name", "AAT-STRUCT-040")]:
            with self.subTest(file=relative, field=field):
                path = self.fixture / relative
                original = path.read_text(encoding="utf-8")
                kept = [line for line in original.splitlines(keepends=True)
                        if not line.startswith(field + ":")]
                self.assertLess(len(kept), len(original.splitlines()))
                try:
                    path.write_text("".join(kept), encoding="utf-8")
                    message = self.assert_finding(rule, relative)
                    self.assertIn("'%s' is required" % field, message)
                finally:
                    path.write_text(original, encoding="utf-8")

    def test_contract_malformed_yaml(self):
        name = "name: android-select-architecture\n"
        tail = "description: A description.\n---\n\nBody.\n"
        tag = 'name: !!python/object/apply:os.system ["touch pwned"]\n'
        corpus = [
            ("unclosed", "---\n" + name, "AAT-STRUCT-020"),
            ("tab indentation", "---\n" + name + "\tkey: x\n" + tail, "AAT-STRUCT-021"),
            ("unterminated quote", '---\nname: "android\n' + tail, "AAT-STRUCT-021"),
            ("python tag", "---\n" + tag + tail, "AAT-STRUCT-023"),
            ("long line", "---\n" + name + "description: " + "a" * 200000
             + "\n---\n\nBody.\n", "AAT-STRUCT-036"),
            ("binary", bytes(range(256)) * 16, "AAT-STRUCT-003"),
            ("deep indentation", "---\n" + name + "metadata:\n"
             + "".join(" " * n + "k:\n" for n in range(1, 400)) + tail,
             "AAT-STRUCT-023"),
        ]
        path = self.fixture / SKILL
        original = path.read_bytes()
        work = self.outside("cwd/marker").parent
        for label, content, rule in corpus:
            with self.subTest(case=label):
                data = content if isinstance(content, bytes) else content.encode("utf-8")
                try:
                    path.write_bytes(data)
                    result = self.run_cli(cwd=str(work), timeout=120)
                    self.assert_no_traceback(result)
                    self.assert_finding(rule, SKILL, cwd=str(work))
                    for base in (self.fixture, work):
                        self.assertEqual(list(base.rglob("pwned")), [])
                finally:
                    path.write_bytes(original)

    def test_contract_yaml_list_item_quotes(self):
        head = "---\nname: android-select-architecture\n"
        tail = "description: A description.\n---\n\nBody.\n"
        malformed = [
            ('allowed-tools: ["Marker7Q]\n', 3),
            ("allowed-tools: [Read, 'Marker7Q]\n", 3),
            ('allowed-tools: ["Read, Marker7Q]\n', 3),
            ('allowed-tools: ["Read"Marker7Q"]\n', 3),
            ('allowed-tools: ["Marker7Q\\"]\n', 3),
            ('allowed-tools:\n  - Read\n\n  - "Marker7Q\n', 6),
            ("allowed-tools:\n  - 'Marker7Q\n", 4),
        ]
        for field, number in malformed:
            with self.subTest(malformed=field):
                self.write(SKILL, head + field + tail)
                message = self.assert_finding("AAT-STRUCT-021", SKILL)
                self.assertIn("'allowed-tools': line %d: quoted list item"
                              % number, message)
                self.assertNotIn("Marker7Q", message)
        valid = [
            ("[\"Read\", 'Glob', Grep]", ["Read", "Glob", "Grep"]),
            ('["Bash(a, b)", Read]', ["Bash(a, b)", "Read"]),
            ("[don't, Read]", ["don't", "Read"]),
            ("['it''s', \"a\\\"b\"]", ["it''s", 'a\\"b']),
            ('["", Read]', ["", "Read"]),
            ("[]", []),
            ("\n  - \"Read\"\n  - don't\n  - 'Glob'", ["Read", "don't", "Glob"]),
            ('\n  - "Read" # note', ["Read"]),
            ("\n  - 'Read' # it's \"x\"", ["Read"]),
            ('\n  - "Read # note"', ["Read # note"]),
            ('\n  - "Read # a" # b', ["Read # a"]),
            ('\n  - "Read": x', ['"Read": x']),
            ('["Read"] # note', ["Read"]),
            ('["Read"] # note]', ["Read"]),
            ('["Read # a"] # b', ["Read # a"]),
            ('["Read # note", Glob]', ["Read # note", "Glob"]),
            ("[Glob, 'it''s # x]']", ["Glob", "it''s # x]"]),
            ("[Read#x, Glob] # note", ["Read#x", "Glob"]),
            ("[] # note", []),
            ('["Read": "a # b"]', ['Read": "a # b']),
            ('["Read": "a,b", Glob]', ['Read": "a,b', "Glob"]),
            ('["Read":"a,b", Glob]', ['Read":"a,b', "Glob"]),
            ('["Read":"a # b", Glob]', ['Read":"a # b', "Glob"]),
            ('["Read":"a # b", Glob] # note', ['Read":"a # b', "Glob"]),
            ('["Read":"a]", Glob]', ['Read":"a]', "Glob"]),
            ("[Glob, Read: 'a,b']", ["Glob", "Read: 'a,b'"]),
            ('["Read": "a,b", "Glob": "c,d"]', ['Read": "a,b', 'Glob": "c,d']),
            ('[["a,b"], Glob]', ['["a,b"]', "Glob"]),
            ('[["a # b"], Glob]', ['["a # b"]', "Glob"]),
            ("[[Read], Glob]", ["[Read]", "Glob"]),
            ("[[Read]] # note]", ["[Read]"]),
            ("[Glob, {Read: [x]}] # note", ["Glob", "{Read: [x]}"]),
            ("['[', \"]\", Read]", ["[", "]", "Read"]),
        ]
        for text, expected in valid:
            with self.subTest(valid=text):
                lines = ("allowed-tools: " + text).split("\n")
                self.assertEqual(validate_toolkit.parse_simple_yaml(lines),
                                 {"allowed-tools": expected})

    def test_contract_yaml_inline_list_closed_only_in_a_comment(self):
        for value in ('["Read" # Marker7Q]', "[Read # Marker7Q]",
                      "[Read, # Marker7Q]", "[# Marker7Q]", "[ # Marker7Q]",
                      "['Read', 'Glob' # it's Marker7Q]",
                      '["Read" # "Marker7Q"]', '["Read": "Marker7Q]',
                      '["Read":"Marker7Q]', '["Read":"a" # Marker7Q]',
                      # The only closing bracket belongs to the nested list.
                      "[[Marker7Q]", "[[Read] # Marker7Q]", "[Glob, [Marker7Q]",
                      '[["Marker7Q]"]', "[Read, {Glob: [Marker7Q]",
                      "[Read, {Marker7Q]", "[Read] Marker7Q]",
                      "[Read]# Marker7Q]"):
            with self.subTest(value=value):
                self.write(SKILL, "---\nname: android-select-architecture\n"
                           "allowed-tools: " + value + "\n"
                           "description: A description.\n---\n\nBody.\n")
                message = self.assert_finding("AAT-STRUCT-021", SKILL)
                self.assertIn("'allowed-tools': unterminated inline list", message)
                self.assertNotIn("Marker7Q", message)

    def test_contract_yaml_nested_collections_in_agent_tools(self):
        original = (self.fixture / AGENT).read_text(encoding="utf-8")
        for field, rule in [
                ("tools:\n  Read: Marker7Q", "AAT-STRUCT-023"),
                ("tools:\n  - Read\n  Marker7Q:\n    - Glob", "AAT-STRUCT-023"),
                ("tools: {Read: Marker7Q}", "AAT-STRUCT-023"),
                ("tools: {Read: [Marker7Q", "AAT-STRUCT-023"),
                ("tools: Read: Marker7Q", "AAT-STRUCT-021"),
                ("tools: [[Marker7Q], Glob", "AAT-STRUCT-021"),
                ("tools: [Read, {Glob: Marker7Q}", "AAT-STRUCT-021"),
                ('tools:\n  - "Read" [Marker7Q]', "AAT-STRUCT-021"),
                # Kept as text, so the item never passes for a tool name.
                ("tools: [[Read], Glob]", "AAT-STRUCT-046"),
                ("tools: [Read, {Glob: Marker7Q}]", "AAT-STRUCT-046"),
                ("tools:\n  - [Read]", "AAT-STRUCT-046"),
                ("tools:\n  - - Read", "AAT-STRUCT-046"),
                ("tools:\n  - Read: Marker7Q", "AAT-STRUCT-046")]:
            with self.subTest(field=field):
                self.write(AGENT, original)
                self.edit(AGENT, "tools: Read, Glob, Grep", field)
                self.assertNotIn("Marker7Q", self.assert_finding(rule, AGENT))

    def test_contract_yaml_nested_collection_with_a_comma(self):
        name = "name: android-select-architecture"
        originals = {path: (self.fixture / path).read_text(encoding="utf-8")
                     for path in (AGENT, SKILL)}
        for path, key, old, new in [
                (AGENT, "tools", "tools: Read, Glob, Grep", "tools: "),
                (SKILL, "allowed-tools", name, name + "\nallowed-tools: ")]:
            for value, rule in [
                    ('[[Read, "Glob"], Grep]', "AAT-STRUCT-023"),
                    ('[[Read, "Marker7Q"], Grep] # note', "AAT-STRUCT-023"),
                    ("[[Read, 'Glob'], Marker7Q]", "AAT-STRUCT-023"),
                    ("[Grep, [Read, Marker7Q]]", "AAT-STRUCT-023"),
                    ("[Grep, {Read: x, 'Glob': Marker7Q}]", "AAT-STRUCT-023"),
                    ("[[[Read], [Marker7Q, Glob]], Grep]", "AAT-STRUCT-023"),
                    # A quoted item that is malformed is still reported as such.
                    ('[[Read, "Marker7Q], Grep]', "AAT-STRUCT-021"),
                    ('[[Read, Glob], "Marker7Q]', "AAT-STRUCT-021"),
                    ('["Read" [Glob, Marker7Q]]', "AAT-STRUCT-021")]:
                with self.subTest(key=key, value=value):
                    self.write(path, originals[path])
                    self.edit(path, old, new + value)
                    message = self.assert_finding(rule, path)
                    self.assertIn("'%s': " % key, message)
                    for text in ("Read", "Glob", "Grep", "Marker7Q"):
                        self.assertNotIn(text, message)
                    if rule == "AAT-STRUCT-023":
                        self.assertIn("nested list or mapping", message)
                        for text in ("quote", "not closed", "unterminated"):
                            self.assertNotIn(text, message)
            self.write(path, originals[path])

    def test_contract_duplicate_component_ids(self):
        copy = ".claude/agents/second-agent.md"
        shutil.copy2(str(self.fixture / AGENT), str(self.fixture / copy))
        message = self.assert_finding("AAT-STRUCT-071", copy)
        self.assertIn("also used by " + AGENT, message)

    def test_contract_broken_internal_reference(self):
        self.append("docs/architecture.md", "\nSee [x](no-such-file.md).\n")
        message = self.assert_finding("AAT-STRUCT-080", "docs/architecture.md")
        self.assertIn("broken link", message)

    def test_contract_traversal_attempt(self):
        marker = "Outside" + "Marker" + "K4w8"
        external = self.outside("outside.md")
        external.write_text(marker + "\n", encoding="utf-8")
        self.write("docs/inside-target.md", "Inside.\n")
        self.append("docs/architecture.md",
                    "\n[x](../../outside/outside.md) [y](inside-target.md) "
                    "[z](%2e%2e/%2e%2e/outside/escaped.md)\n")
        data = json.loads((self.fixture / MANIFEST).read_text(encoding="utf-8"))
        data["skills"] = "./../outside/"
        data["agents"].append("./../outside/outside.md")
        self.write(MANIFEST, json.dumps(data) + "\n")
        self.assertIn("link leaves the repository",
                      self.assert_finding("AAT-STRUCT-013", "docs/architecture.md"))
        self.assertIn("must not contain '..'",
                      self.assert_finding("AAT-STRUCT-015", MANIFEST))
        for extra in ((), ("--format", "json")):
            result = self.run_cli(*extra)
            self.assertNotIn(marker, result.stdout + result.stderr)

        touched = []

        def spy(real):
            def record(path, *args, **kwargs):
                touched.append(os.path.realpath(str(path)))
                return real(path, *args, **kwargs)
            return record

        # (calling function, path). The link tests call lstat as well, so the
        # caller tells the target check apart. No realpath: it calls lstat.
        looked_up, real_lstat = [], os.lstat

        def lstat(path, *args, **kwargs):
            looked_up.append((sys._getframe(1).f_code.co_name,
                              os.path.abspath(os.fsdecode(path))))
            return real_lstat(path, *args, **kwargs)

        with mock.patch.object(Path, "exists", spy(Path.exists)), \
                mock.patch.object(Path, "is_file", spy(Path.is_file)), \
                mock.patch.object(Path, "is_dir", spy(Path.is_dir)), \
                mock.patch.object(Path, "read_text", spy(Path.read_text)), \
                mock.patch("builtins.open", spy(open)), \
                mock.patch.object(os, "lstat", lstat):
            self.errors()
        self.assertTrue(touched, "fixture precondition: nothing was recorded")
        outside = os.path.realpath(str(external.parent))
        self.assertEqual([p for p in touched if p.startswith(outside)], [])
        inside = os.path.join(os.path.realpath(str(self.fixture)),
                              "docs", "inside-target.md")
        self.assertIn(("check_markdown", inside), looked_up)
        self.assertEqual([p for _, p in looked_up if p.startswith(outside)], [])

    def test_contract_symlink_escape(self):
        marker = "Outside" + "Marker" + "K4w8"
        external = self.outside("outside.md")
        external.write_text("---\n%s: x\n---\n[%s](missing.md)\n" % (marker, marker),
                            encoding="utf-8")
        self.symlink("docs/escape.md", external)
        self.assertIn("not followed",
                      self.assert_finding("AAT-STRUCT-011", "docs/escape.md"))
        for extra in ((), ("--format", "json")):
            result = self.run_cli(*extra)
            self.assertEqual(result.returncode, 1)
            self.assertNotIn(marker, result.stdout + result.stderr)
            self.assertNotIn(self._tmp.name, result.stdout + result.stderr)
        findings = json_findings(result.stdout)
        self.assertEqual([d["ruleId"] for d in findings
                          if d["path"] == "docs/escape.md"], ["AAT-STRUCT-011"])

    def several_errors(self):
        self.append("docs/architecture.md", "\n[x](b-missing.md) [y](a-missing.md)\n")
        (self.fixture / "NOTICE").unlink()
        self.write(".env", "X=1\n")
        self.write("docs/settings.gradle", "x\n")
        self.write(MARKETPLACE, "[]\n")
        (self.fixture / "docs" / "data.bin").write_bytes(b"\xff\xfe\x00")

    def test_contract_deterministic_ordering(self):
        self.several_errors()
        first = self.run_cli("--format", "json")
        second = self.run_cli("--format", "json")
        self.assertEqual(first.returncode, 1, first.stderr)
        self.assertEqual(first.stdout, second.stdout)
        findings = json_findings(first.stdout)
        self.assertGreater(len({d["path"] for d in findings}), 3)
        self.assertEqual(findings, sorted(findings, key=diagnostic_key))
        with scrubbed_git_environ():
            direct, mode = validate_toolkit.validate_diagnostics(self.fixture)
        self.assertEqual(without_budget_warnings(direct), findings)
        self.assertEqual(mode, json.loads(first.stdout)["fileSet"])
        with self.subTest(case="undecodable name next to an ordinary one"):
            self.write("docs/order/a.pem", "x\n")
            self.write_undecodable("docs/order", b"\xff.pem")
            found = json_findings(self.run_cli("--format", "json").stdout)
            # Sorted as printed: the escape comes before the letter.
            self.assertEqual([d["path"] for d in found
                              if d["path"].startswith("docs/order/")
                              and d["ruleId"] == "AAT-STRUCT-091"],
                             ["docs/order/\\xff.pem", "docs/order/a.pem"])
            with scrubbed_git_environ():
                direct, _ = validate_toolkit.validate_diagnostics(self.fixture)
            self.assertEqual(without_budget_warnings(direct), found)
            self.assertEqual(found, sorted(found, key=diagnostic_key))

    def test_contract_json_output(self):
        for broken in (False, True):
            with self.subTest(broken=broken):
                if broken:
                    self.several_errors()
                result = self.run_cli("--format", "json")
                self.assertEqual(result.stderr, "")
                document = json.loads(result.stdout)
                self.assertEqual(set(document), {
                    "schemaVersion", "tool", "ok", "fileSet", "summary",
                    "diagnostics"})
                self.assertEqual(document["schemaVersion"], 1)
                self.assertIs(type(document["schemaVersion"]), int)
                self.assertEqual(document["tool"], "validate_toolkit")
                self.assertIs(document["ok"], not broken)
                self.assertIn(document["fileSet"], ("git", "tree"))
                self.assertEqual(set(document["summary"]), {"errors", "warnings"})
                self.assertIsInstance(document["diagnostics"], list)
                for found in document["diagnostics"]:
                    self.assertEqual(set(found), {"ruleId", "severity", "source",
                                                  "path", "message"})
                    self.assertTrue(all(type(v) is str for v in found.values()), found)
                    self.assertRegex(found["ruleId"], r"^AAT-STRUCT-\d{3}$")
                    self.assertIn(found["ruleId"], validate_toolkit.RULES)
                    self.assertIn(found["severity"], {"error", "warning"})
                    self.assertIn(found["source"], {"claude", "toolkit"})
                    self.assertFalse(os.path.isabs(found["path"]), found)
                    self.assertNotIn("\\", found["path"])
                    self.assertNotIn("..", found["path"].split("/"))
                counts = {"errors": 0, "warnings": 0}
                for found in document["diagnostics"]:
                    counts[found["severity"] + "s"] += 1
                self.assertEqual(document["summary"], counts)
                self.assertEqual(result.returncode, 0 if document["ok"] else 1)
                if broken:
                    self.assertTrue(counts["errors"] and counts["warnings"], counts)
                    self.assertIn("claude", {d["source"]
                                             for d in document["diagnostics"]})


class LinkAndRootCase(FixtureBase):
    """Links never count as files and are never followed; an inaccessible
    root is a usage error."""

    MARKER = "Outside" + "Marker" + "K4w8"

    def findings(self):
        """Every finding except the repository's known budget warnings."""
        with scrubbed_git_environ():
            return without_budget_warnings(
                validate_toolkit.validate_diagnostics(self.fixture)[0])

    def make_swapped(self):
        """docs/swapped/victim.md, its twin outside and the swap actions."""
        external = self.outside("swapped/victim.md")
        self.token = "gh" + "p_" + "A1b2" * 9
        external.write_text("%s\n%s\n[x](%s.md)\n" % (
            self.MARKER, self.token, self.MARKER), encoding="utf-8")
        self.symlink("probe", external)  # skips where links are unavailable
        (self.fixture / "probe").unlink()
        self.write("docs/swapped/victim.md", "inside\n")
        directory = self.fixture / "docs" / "swapped"
        victim = directory / "victim.md"

        def swap_file():
            victim.unlink()
            os.symlink(str(external), str(victim))

        def swap_ancestor():
            directory.rename(Path(self._tmp.name) / "moved")
            os.symlink(str(external.parent), str(directory))

        return swap_file, swap_ancestor

    @contextlib.contextmanager
    def swap_at_open(self, trigger, swap, count=1):
        """Call swap just before the count-th open of trigger. Descriptors
        that are opened meanwhile must be closed."""
        real_open, real_close = os.open, os.close
        calls, live, swapping = [], set(), []

        def opening(path, *args, **kwargs):
            if path == trigger and not swapping:
                calls.append(path)
                if len(calls) == count:
                    swapping.append(True)
                    swap()
            fd = real_open(path, *args, **kwargs)
            live.add(fd)
            return fd

        def closing(fd):
            live.discard(fd)
            real_close(fd)

        with mock.patch.object(validate_toolkit.os, "open", opening), \
                mock.patch.object(validate_toolkit.os, "close", closing):
            yield
        self.assertTrue(swapping, "fixture precondition: swap not reached")
        self.assertEqual(live, set())

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative open here")
    def test_file_or_ancestor_swapped_for_a_link_before_open_is_not_read(self):
        relative = "docs/swapped/victim.md"
        for action, trigger, inside in (
                (0, "victim.md", False),   # the file itself
                (1, "swapped", False),     # an ancestor, before its own open
                (1, "victim.md", True)):   # an ancestor that is already open
            for method in ("read", "read_working_copy"):
                with self.subTest(action=action, trigger=trigger, method=method):
                    self.tearDown()
                    self.setUp()
                    swap = self.make_swapped()[action]
                    validator = validate_toolkit.Validator(self.fixture)
                    path = relative if method == "read_working_copy" \
                        else validator.root / relative
                    with self.no_outside_stat(), self.swap_at_open(trigger, swap):
                        data = getattr(validator, method)(path)
                    if inside:
                        self.assertIn(data, ("inside\n", b"inside\n"))
                        self.assertEqual(validator.diagnostics, [])
                        continue
                    self.assertIsNone(data)
                    self.assertEqual([(d["ruleId"], d["path"])
                                      for d in validator.diagnostics],
                                     [("AAT-STRUCT-003", relative)])
                    if method == "read_working_copy":
                        self.assertIn(relative, validator.incomplete_scans)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative open here")
    def test_swapped_file_content_never_reaches_the_output(self):
        for action, trigger in ((0, "victim.md"), (1, "swapped")):
            # Opens of victim.md: check_markdown, then check_secrets.
            for count in (1, 2, 3):
                if (trigger, count) == ("victim.md", 3):
                    continue
                with self.subTest(trigger=trigger, count=count):
                    self.tearDown()
                    self.setUp()
                    swap = self.make_swapped()[action]
                    with self.no_outside_open(), \
                            self.swap_at_open(trigger, swap, count):
                        _, out, err = self.run_main("--root", str(self.fixture),
                                                    "--format", "json")
                    for text in (self.MARKER, self.token, fingerprint(self.token),
                                 fingerprint(self.MARKER + ".md"), "Traceback",
                                 "AAT-STRUCT-001"):
                        self.assertNotIn(text, out + err)
                    self.assertFalse(json.loads(out)["ok"], out)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative open here")
    def test_file_swapped_for_a_pipe_before_open_is_irregular(self):
        if not hasattr(os, "mkfifo"):
            self.skipTest("named pipes are not supported here")
        self.write("docs/victim.md", "x\n")
        # A child process, so a blocking open fails this test, not the run.
        code = textwrap.dedent("""\
            import json, os, sys
            sys.path.insert(0, sys.argv[1])
            import validate_toolkit as v
            validator = v.Validator(sys.argv[2])
            path = validator.root / "docs" / "victim.md"
            real_open, real_close = os.open, os.close
            swapped, live = [], set()

            def opening(name, *args, **kwargs):
                if name == "victim.md" and not swapped:
                    swapped.append(name)
                    path.unlink()
                    os.mkfifo(str(path))
                fd = real_open(name, *args, **kwargs)
                live.add(fd)
                return fd

            def closing(fd):
                live.discard(fd)
                real_close(fd)

            os.open, os.close = opening, closing
            data = validator.read(path)
            print(json.dumps([swapped, data, len(live),
                              [d["ruleId"] for d in validator.diagnostics]]))
            """)
        try:
            result = subprocess.run(
                [sys.executable, "-B", "-c", code, str(SCRIPTS), str(self.fixture)],
                capture_output=True, text=True, env=git_env(), timeout=30)
        except subprocess.TimeoutExpired:
            self.fail("opening a named pipe blocked")
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        self.assertEqual(json.loads(result.stdout),
                         [["victim.md"], None, 0, ["AAT-STRUCT-012"]])

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_nested_walk_with_a_swapped_ancestor_lists_nothing_outside(self):
        for trigger, inside in (("mid", False), ("start", True)):
            for listing in ("walk", "directories"):
                with self.subTest(trigger=trigger, listing=listing):
                    self.tearDown()
                    self.setUp()
                    external = self.outside("mid/start/%s/x.md" % self.MARKER)
                    external.write_text("x\n", encoding="utf-8")
                    self.symlink("probe", external)
                    (self.fixture / "probe").unlink()
                    self.write("docs/mid/start/inner/x.md", "x\n")
                    mid = self.fixture / "docs" / "mid"

                    def swap():
                        mid.rename(Path(self._tmp.name) / "moved")
                        os.symlink(str(external.parents[2]), str(mid))

                    found = []
                    with self.no_outside_open(), self.swap_at_open(trigger, swap):
                        if listing == "walk":
                            found, links = validate_toolkit._lexical_walk(
                                self.fixture, start="docs/mid/start")
                            self.assertEqual(links, [] if inside else ["."])
                        elif inside:
                            found = validate_toolkit.list_directories(
                                self.fixture, "docs/mid/start")
                        else:
                            with self.assertRaises(validate_toolkit.PathRefused):
                                validate_toolkit.list_directories(
                                    self.fixture, "docs/mid/start")
                    # A directory that was already open is still the real one.
                    expected = ["inner/x.md"] if listing == "walk" else ["inner"]
                    self.assertEqual(found, expected if inside else [])

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_run_uses_one_pinned_root_and_closes_it(self):
        real_open, by_path, opened = os.open, [], []

        def opening(path, *args, **kwargs):
            by_name = kwargs.get("dir_fd") is None
            if by_name:
                by_path.append(str(path))
            fd = real_open(path, *args, **kwargs)
            if by_name:
                opened.append(fd)
            return fd

        validator = validate_toolkit.Validator(self.fixture)
        with scrubbed_git_environ(), \
                mock.patch.object(validate_toolkit.os, "open", opening):
            self.assertEqual(validator.run(), [])
        self.assertEqual(by_path, [str(validator.root)])
        self.assertIsNone(validator.root_fd)
        with self.assertRaises(OSError) as caught:
            os.fstat(opened[0])
        self.assertEqual(caught.exception.errno, errno.EBADF)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_root_swapped_for_a_link_is_not_audited(self):
        validator = validate_toolkit.Validator(self.fixture)
        target = self.outside("root")
        self.fixture.rename(target)
        self.symlink("", target)
        with scrubbed_git_environ():
            validator.run()
        self.assertEqual([(d["ruleId"], d["path"]) for d in validator.diagnostics],
                         [("AAT-STRUCT-004", ".")])
        self.assertEqual(validator.file_set.mode, "unknown")

    def replacement_root(self, valid):
        """Another toolkit outside, with one file the fixture does not have:
        a valid document, or one that gives a finding. Returns a function that
        puts it in place of the fixture, through a link or as a directory."""
        other = self.outside("other")
        copy_publishable(other)
        name = "docs/%s.%s" % (self.MARKER, "md" if valid else "pem")
        (other / name).write_text("# Extra\n", encoding="utf-8")
        with scrubbed_git_environ():
            errors = validate_toolkit.validate(other)[0]
        self.assertEqual(errors == [], valid, errors)

        def swap(link):
            self.fixture.rename(Path(self._tmp.name) / "moved")
            if link:
                self.symlink("", other)
            else:
                other.rename(self.fixture)

        return swap

    def assert_replacement_not_audited(self, validator):
        self.assertEqual([(d["ruleId"], d["path"], d["message"])
                          for d in validator.diagnostics],
                         [("AAT-STRUCT-004", ".", "root is no longer the opened "
                           "directory; the audit is incomplete")])
        self.assertTrue(validator.errors)
        self.assertFalse([p for p in validator.file_set.paths if self.MARKER in p])
        self.assertIsNone(validator.root_fd)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_root_replaced_right_after_it_is_opened_is_not_audited(self):
        for valid in (True, False):
            for link in (True, False):
                for in_git in sorted({False, HAS_GIT}):
                    with self.subTest(valid=valid, link=link, in_git=in_git):
                        self.tearDown()
                        self.setUp()
                        if in_git:
                            self.git_init()
                        swap = self.replacement_root(valid)
                        validator = validate_toolkit.Validator(self.fixture)
                        real, opened, ran = os.open, [], []

                        def opening(path, *args, **kwargs):
                            fd = real(path, *args, **kwargs)
                            opened.append(path)
                            if len(opened) == 1:
                                swap(link)
                            return fd

                        with scrubbed_git_environ(), \
                                mock.patch.object(validate_toolkit.os, "open",
                                                  opening), \
                                mock.patch.object(
                                    validate_toolkit.subprocess, "run",
                                    lambda *args, **kwargs: ran.append(args)):
                            validator.run()
                        self.assertEqual(opened, [str(validator.root)])
                        self.assertEqual(ran, [])
                        self.assertEqual(validator.file_set.mode, "unknown")
                        self.assert_replacement_not_audited(validator)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_root_replaced_later_in_the_run_is_not_audited(self):
        moments = [(validate_toolkit, name, before)
                   for name in ("_git_files", "distributable_files")
                   for before in (True, False)]
        moments.append((validate_toolkit.Validator, "check_allowlist", False))
        if HAS_GIT:
            moments += [(validate_toolkit, "_read_blobs", before)
                        for before in (True, False)]
        for owner, name, before in moments:
            for in_git in sorted({name == "_read_blobs", HAS_GIT}):
                with self.subTest(name=name, before=before, in_git=in_git):
                    self.tearDown()
                    self.setUp()
                    if in_git:
                        self.git_init()
                    swap = self.replacement_root(False)
                    real, swapped = getattr(owner, name), []

                    def call(*args, **kwargs):
                        swapped.append(name)
                        if before:
                            swap(False)
                        try:
                            return real(*args, **kwargs)
                        finally:
                            if not before:
                                swap(False)

                    validator = validate_toolkit.Validator(self.fixture)
                    with scrubbed_git_environ(), \
                            mock.patch.object(owner, name, call):
                        validator.run()
                    self.assertEqual(swapped, [name])
                    self.assert_replacement_not_audited(validator)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_root_replaced_while_git_runs_is_not_audited(self):
        if not HAS_GIT:
            self.skipTest("git that supports the validator's read options is "
                          "not installed")
        for command in ("ls-files", "cat-file"):
            with self.subTest(command=command):
                self.tearDown()
                self.setUp()
                self.git_init()
                swap = self.replacement_root(False)
                real, swapped = subprocess.run, []

                def run(args, **kwargs):
                    done = real(args, **kwargs)
                    if command in args and not swapped:
                        swapped.append(command)
                        swap(False)
                    return done

                validator = validate_toolkit.Validator(self.fixture)
                with scrubbed_git_environ(), \
                        mock.patch.object(validate_toolkit.subprocess, "run", run):
                    validator.run()
                self.assertEqual(swapped, [command])
                self.assert_replacement_not_audited(validator)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_publishable_and_distributable_files_keep_the_pinned_root(self):
        swap = self.replacement_root(False)
        root = self.fixture.resolve()
        calls = (
            lambda fd: validate_toolkit.publishable_files(root, fd),
            lambda fd: validate_toolkit.distributable_files(root, root_fd=fd),
            lambda fd: validate_toolkit._read_blobs(root, ["0" * 40], fd))
        with validate_toolkit._pinned_root(root) as root_fd:
            swap(False)
            for link in (False, True):
                if link:
                    self.fixture.rename(self.outside("other"))
                    self.symlink("", self.outside("other"))
                for call in calls:
                    with scrubbed_git_environ(), \
                            self.assertRaises(validate_toolkit.RootReplaced):
                        call(root_fd)

    def test_walk_and_list_directories_refuse_a_traversal_start(self):
        external = self.outside("%s/inner.md" % self.MARKER)
        external.write_text(self.MARKER + "\n", encoding="utf-8")
        outside = Path(self._tmp.name) / "outside"
        starts = ("../outside", "../outside/" + self.MARKER,
                  "docs/../../outside", "docs/..", "..", ".", "./docs",
                  "docs//verification", "docs/", "/", outside.as_posix(),
                  "docs/\0x")
        calls = []

        def spy(name, real):
            def record(*args, **kwargs):
                calls.append((name, args))
                return real(*args, **kwargs)
            return record

        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for start in starts:
                problems = []
                with self.subTest(by_fd=by_fd, start=start), \
                        contextlib.ExitStack() as stack:
                    for owner, name in ((os, "stat"), (os, "lstat"), (os, "open"),
                                        (os, "scandir"), (os.path, "islink")):
                        stack.enter_context(mock.patch.object(
                            owner, name, spy(name, getattr(owner, name))))
                    stack.enter_context(mock.patch.object(
                        validate_toolkit, "FD_WALK", by_fd))
                    for call in (
                            lambda: validate_toolkit.list_directories(
                                self.fixture, start),
                            lambda: validate_toolkit._lexical_walk(
                                self.fixture, problems=problems, start=start)):
                        with self.assertRaises(validate_toolkit.PathRefused) as caught:
                            call()
                        self.assertEqual(caught.exception.kind, "outside")
                        self.assertNotIn(self.MARKER, str(caught.exception))
                    self.assertEqual((calls, problems), ([], []))
        with self.assertRaises(validate_toolkit.PathRefused):
            validate_toolkit.list_directories(self.fixture, "")

    def test_walk_start_with_windows_traversal_syntax_is_refused(self):
        with mock.patch.object(validate_toolkit.os, "sep", "\\"):
            for start in ("..\\outside", "docs/..\\..", "C:", "C:/x", "\\x",
                          "docs/.. ", "docs/..."):
                with self.subTest(start=start), \
                        self.assertRaises(validate_toolkit.PathRefused):
                    validate_toolkit._start_parts(start)
            self.assertEqual(validate_toolkit._start_parts(".claude/skills"),
                             [".claude", "skills"])

    def test_walk_and_list_directories_refuse_a_linked_start(self):
        external = self.outside("dir/%s/inner.md" % self.MARKER)
        external.write_text("x\n", encoding="utf-8")
        self.symlink("docs/out", external.parents[1])
        self.write("real/sub/inner.md", "x\n")
        self.symlink("docs/in", self.fixture / "real")
        real = os.scandir
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for start in ("docs/out", "docs/in", "docs/in/sub",
                          "docs/out/" + self.MARKER):
                with self.subTest(by_fd=by_fd, start=start), \
                        mock.patch.object(validate_toolkit, "FD_WALK", by_fd):
                    problems, scanned = [], []

                    def scandir(target):
                        scanned.append(target)
                        return real(target)

                    # Outermost, because no_outside_stat lists outside itself.
                    with self.no_outside_stat(), mock.patch.object(
                            validate_toolkit.os, "scandir", scandir):
                        self.assertEqual(
                            validate_toolkit._lexical_walk(
                                self.fixture, problems=problems, start=start),
                            ([], ["."]))
                        with self.assertRaises(validate_toolkit.PathRefused) as caught:
                            validate_toolkit.list_directories(self.fixture, start)
                    self.assertEqual(caught.exception.kind, "link")
                    self.assertEqual((problems, scanned), ([], []))
            with mock.patch.object(validate_toolkit, "FD_WALK", by_fd):
                self.assertEqual(
                    validate_toolkit.list_directories(self.fixture, "real"), ["sub"])
                self.assertEqual(
                    validate_toolkit._lexical_walk(self.fixture, start="real"),
                    (["sub/inner.md"], []))

    def test_tree_link_seen_only_by_the_first_walk_is_reported_011(self):
        real_files = validate_toolkit.publishable_files
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for after in ("gone", "directory"):
                with self.subTest(by_fd=by_fd, after=after):
                    self.tearDown()
                    self.setUp()
                    external = self.outside("dir/x.md")
                    external.write_text(self.MARKER + "\n", encoding="utf-8")
                    self.symlink("docs/brief", external.parent)

                    def files(*args):
                        found = real_files(*args)
                        (self.fixture / "docs" / "brief").unlink()
                        if after == "directory":
                            self.write("docs/brief/%s.md" % self.MARKER,
                                       "[x](missing.md)\n")
                        return found

                    with mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                            mock.patch.object(validate_toolkit,
                                              "publishable_files", files), \
                            self.no_outside_stat(), scrubbed_git_environ():
                        found, mode = validate_toolkit.validate_diagnostics(
                            self.fixture)
                    self.assertEqual(mode, "tree")
                    self.assertEqual([(d["ruleId"], d["path"])
                                      for d in without_budget_warnings(found)],
                                     [("AAT-STRUCT-011", "docs/brief")])
                    self.assertNotIn(self.MARKER, json.dumps(found))

    def test_path_outside_the_root_is_never_accessed(self):
        external = self.outside("outside.md")
        external.write_text(self.MARKER + "\n", encoding="utf-8")
        validator = validate_toolkit.Validator(self.fixture)
        upward = validator.root / ".." / "outside" / "outside.md"
        nested = validator.root / "docs" / ".." / ".." / "outside" / "outside.md"
        calls = []

        def spy(name, real):
            def record(*args, **kwargs):
                calls.append((name, args))
                return real(*args, **kwargs)
            return record

        with contextlib.ExitStack() as stack:
            for owner, name in ((os, "stat"), (os, "lstat"), (os, "open"),
                                (os, "scandir"), (os.path, "islink")):
                stack.enter_context(mock.patch.object(
                    owner, name, spy(name, getattr(owner, name))))
            stack.enter_context(mock.patch("builtins.open", spy("open", open)))
            for by_fd in sorted({False, validate_toolkit.FD_WALK}):
                with mock.patch.object(validate_toolkit, "FD_WALK", by_fd):
                    for path in (external, upward, nested):
                        self.assertIsNone(validator.read(path))
                        self.assertTrue(validator.linked(path))
                        self.assertFalse(validator.contains(path))
                        self.assertEqual(validator.lexical_walk(path), ([], []))
                        with self.assertRaises(validate_toolkit.PathRefused) as caught:
                            validate_toolkit.safe_read(validator.root, path)
                        self.assertEqual(caught.exception.kind, "outside")
                        with self.assertRaises(ValueError):
                            validate_toolkit._any_link(validator.root, path)
                    for relative in ("../outside/outside.md",
                                     "docs/../../outside/outside.md"):
                        self.assertIsNone(validator.read_working_copy(relative))
        self.assertEqual(calls, [])
        self.assertEqual({(d["ruleId"], d["path"]) for d in validator.diagnostics},
                         {("AAT-STRUCT-003", ".")})
        self.assertNotIn(self.MARKER, json.dumps(validator.diagnostics))
        self.assertNotIn("outside.md", json.dumps(validator.diagnostics))

    def test_read_translates_line_endings(self):
        (self.fixture / "docs" / "crlf.md").write_bytes(b"a\r\nb\rc\n")
        validator = validate_toolkit.Validator(self.fixture)
        self.assertEqual(validator.read(validator.root / "docs" / "crlf.md"),
                         "a\nb\nc\n")

    def replace_with_link(self, relative, dangling):
        target = self.outside("target")
        path = self.fixture / relative
        if not dangling:
            shutil.copy2(str(path), str(target))
        path.unlink()
        self.symlink(relative, target)

    def test_required_file_that_is_a_link_is_missing(self):
        for dangling in (True, False):
            with self.subTest(dangling=dangling):
                self.tearDown()
                self.setUp()
                self.replace_with_link("NOTICE", dangling)
                with self.no_outside_stat():
                    found = [d for d in self.findings() if d["path"] == "NOTICE"]
                self.assertEqual([(d["ruleId"], d["severity"]) for d in found],
                                 [("AAT-STRUCT-010", "error"),
                                  ("AAT-STRUCT-011", "error")])
                self.assertTrue(found[0]["message"].startswith(
                    "required file is missing; a link does not count as the "
                    "required file"), found)

    def test_marketplace_source_manifest_that_is_a_link_is_missing(self):
        for dangling in (True, False):
            with self.subTest(dangling=dangling):
                self.tearDown()
                self.setUp()
                self.replace_with_link(MANIFEST, dangling)
                with self.no_outside_stat():
                    found = self.findings()
                self.assertIn(
                    (MARKETPLACE, "AAT-STRUCT-083", "error",
                     "plugin entry 'source' does not contain "
                     ".claude-plugin/plugin.json"),
                    [diagnostic_key(d) for d in found])
                self.assertEqual([d["ruleId"] for d in found if d["path"] == MANIFEST],
                                 ["AAT-STRUCT-010", "AAT-STRUCT-011"])

    def test_link_in_an_unlistable_directory_is_not_followed(self):
        if os.name == "nt" or getattr(os, "geteuid", lambda: 1)() == 0:
            self.skipTest("directory permissions are not enforced here")
        external = self.outside("outside.md")
        external.write_text("---\n%s: x\n---\n[%s](missing.md)\n"
                            % (self.MARKER, self.MARKER), encoding="utf-8")
        skill = ".claude/skills/sealed"
        self.symlink(skill + "/SKILL.md", external)
        self.append("docs/architecture.md", "\n[x](../%s/SKILL.md)\n" % skill)
        sealed = self.fixture / skill
        sealed.chmod(0o311)
        try:
            if os.access(str(sealed), os.R_OK):
                self.skipTest("directory permissions are not enforced here")
            with scrubbed_git_environ():
                mode = validate_toolkit.publishable_files(self.fixture).mode
            with self.no_outside_stat():
                found = self.findings()
            results = [self.run_cli(), self.run_cli("--format", "json")]
        finally:
            sealed.chmod(0o755)
        self.assertEqual(mode, "tree")
        # No finding may come from the linked content, and none is internal.
        self.assertEqual([(d["path"], d["ruleId"]) for d in found],
                         [(skill, "AAT-STRUCT-004")])
        for result in results:
            output = result.stdout + result.stderr
            self.assertEqual(result.returncode, 1, output)
            for text in (self.MARKER, fingerprint(self.MARKER), self._tmp.name,
                         "Traceback"):
                self.assertNotIn(text, output)

    def test_read_refuses_a_link(self):
        external = self.outside("outside.md")
        external.write_text(self.MARKER, encoding="utf-8")
        self.symlink("docs/escape.md", external)
        validator = validate_toolkit.Validator(self.fixture)
        with self.no_outside_stat():
            self.assertIsNone(validator.read(validator.root / "docs" / "escape.md"))
        self.assertEqual([d["ruleId"] for d in validator.diagnostics],
                         ["AAT-STRUCT-003"])

    def test_lexical_walk_never_stats_a_link_target(self):
        external = self.outside("dir/inner.md")
        external.write_text("x\n", encoding="utf-8")
        self.symlink("docs/dirlink", external.parent)
        self.symlink("docs/filelink.md", external)
        self.symlink("docs/dangling.md", self.outside("none.md"))
        real = os.scandir
        followed = []

        class Entry:
            def __init__(self, entry):
                self.name, self.path, self.entry = entry.name, entry.path, entry

            def is_symlink(self):
                return self.entry.is_symlink()

            def is_dir(self, *, follow_symlinks=True):
                if follow_symlinks:
                    followed.append(self.path)
                return self.entry.is_dir(follow_symlinks=follow_symlinks)

        @contextlib.contextmanager
        def scandir(path):
            with real(path) as listing:
                yield [Entry(entry) for entry in listing]

        # The independent os.walk result, without the links.
        expected = []
        for current, _, names in os.walk(str(self.fixture)):
            expected += [Path(current, n).relative_to(self.fixture).as_posix()
                         for n in names if not Path(current, n).is_symlink()]
        for by_fd in {False, validate_toolkit.FD_WALK}:
            with self.subTest(by_fd=by_fd):
                with mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                        mock.patch.object(validate_toolkit.os, "scandir", scandir):
                    files, links = validate_toolkit._lexical_walk(self.fixture)
                self.assertEqual(followed, [])
                self.assertEqual(links, ["docs/dangling.md", "docs/dirlink",
                                         "docs/filelink.md"])
                self.assertEqual(files, sorted(expected))

    def swap_before_open(self, swap):
        """Walk the fixture, calling swap just before docs/swapped is opened.
        Returns files, links, problems; checks that no descriptor leaks."""
        real_open, real_close, opened = os.open, os.close, []
        swapped = []

        def opening(path, *args, **kwargs):
            if path == "swapped" and not swapped:
                swapped.append(path)
                swap()
            fd = real_open(path, *args, **kwargs)
            opened.append(fd)
            return fd

        def closing(fd):
            if fd in opened:  # rmtree in swap may use descriptors of its own
                opened.remove(fd)
            real_close(fd)

        problems = []
        with mock.patch.object(validate_toolkit.os, "open", opening), \
                mock.patch.object(validate_toolkit.os, "close", closing):
            files, links = validate_toolkit._lexical_walk(
                self.fixture, problems=problems)
        self.assertTrue(swapped, "fixture precondition: swap not reached")
        self.assertEqual(opened, [])
        return files, links, problems

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_directory_swapped_for_a_link_is_not_enumerated(self):
        external = self.outside("dir/sub/" + self.MARKER + ".md")
        external.write_text("x\n", encoding="utf-8")
        self.symlink("probe", external)  # skips where links are unavailable
        (self.fixture / "probe").unlink()
        self.write("docs/swapped/sub/inner.md", "x\n")
        directory = self.fixture / "docs" / "swapped"

        def swap():
            shutil.rmtree(str(directory))
            os.symlink(str(external.parent.parent), str(directory))

        files, links, problems = self.swap_before_open(swap)
        self.assertEqual((links, problems), (["docs/swapped"], []))
        self.assertFalse([f for f in files if self.MARKER in f
                          or f.startswith("docs/swapped")], files)
        self.assertIn("docs/status.md", files)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_parent_swapped_for_a_link_does_not_redirect_a_child(self):
        external = self.outside("dir/swapped/" + self.MARKER + ".md")
        external.write_text("x\n", encoding="utf-8")
        self.symlink("probe", external)  # skips where links are unavailable
        (self.fixture / "probe").unlink()
        self.write("docs/swapped/inner.md", "x\n")
        docs = self.fixture / "docs"

        def swap():
            docs.rename(Path(self._tmp.name) / "moved")
            os.symlink(str(external.parent.parent), str(docs))

        files, _, _ = self.swap_before_open(swap)
        self.assertFalse([f for f in files if self.MARKER in f], files)
        self.assertIn("docs/swapped/inner.md", files)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_directory_swapped_for_a_file_is_not_a_regular_file(self):
        self.write("docs/swapped/inner.md", "x\n")
        directory = self.fixture / "docs" / "swapped"

        def swap():
            shutil.rmtree(str(directory))
            directory.write_text("x\n", encoding="utf-8")

        files, links, problems = self.swap_before_open(swap)
        self.assertEqual(links, [])
        self.assertEqual([(p[0], p[2]) for p in problems],
                         [("docs/swapped", "irregular")])
        self.assertFalse([f for f in files if f.startswith("docs/swapped")], files)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_walk_reports_an_ancestor_swapped_for_a_link_once(self):
        external = self.outside("dir/a/" + self.MARKER + ".md")
        external.write_text("x\n", encoding="utf-8")
        self.symlink("probe", external)  # skips where links are unavailable
        (self.fixture / "probe").unlink()
        for name in ("a", "b", "c"):
            self.write("docs/swapped/%s/inner.md" % name, "x\n")
        directory = self.fixture / "docs" / "swapped"
        real_open, opens, problems = os.open, [], []

        def opening(path, *args, **kwargs):
            if path == "swapped":
                opens.append(path)
                if len(opens) == 2:  # already listed, its children are pending
                    directory.rename(Path(self._tmp.name) / "moved")
                    os.symlink(str(external.parent.parent), str(directory))
            return real_open(path, *args, **kwargs)

        with mock.patch.object(validate_toolkit.os, "open", opening):
            files, links = validate_toolkit._lexical_walk(
                self.fixture, problems=problems)
        self.assertEqual((links, problems), (["docs/swapped"], []))
        self.assertFalse([f for f in files if f.startswith("docs/swapped")], files)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_walk_descriptor_count_does_not_grow_with_depth(self):
        relative = "docs/" + "d/" * 20 + "deep.md"
        self.write(relative, "x\n")
        real_open, real_close, real_scandir = os.open, os.close, os.scandir
        opened, counts = set(), []

        def opening(*args, **kwargs):
            fd = real_open(*args, **kwargs)
            opened.add(fd)
            counts.append(len(opened))
            return fd

        def closing(fd):
            real_close(fd)
            opened.remove(fd)

        def scandir(target):
            counts.append(len(opened) + 1)  # scandir duplicates the descriptor
            return real_scandir(target)

        with mock.patch.object(validate_toolkit.os, "open", opening), \
                mock.patch.object(validate_toolkit.os, "close", closing), \
                mock.patch.object(validate_toolkit.os, "scandir", scandir):
            files, _ = validate_toolkit._lexical_walk(self.fixture)
        self.assertIn(relative, files)
        self.assertEqual(opened, set())
        self.assertLessEqual(max(counts), 4)

    @unittest.skipUnless(validate_toolkit.FD_WALK, "no descriptor-relative walk here")
    def test_walk_of_a_deep_tree_under_a_low_descriptor_limit(self):
        try:
            import resource  # noqa: F401
        except ImportError:
            self.skipTest("no descriptor limit here")
        relative = "docs/" + "d/" * 70 + "deep.md"
        try:
            self.write(relative, "x\n")
        except OSError:
            self.skipTest("the filesystem refuses this depth")
        # A child process, so the limit does not affect the test run.
        code = ("import resource, sys; "
                "hard = resource.getrlimit(resource.RLIMIT_NOFILE)[1]; "
                "resource.setrlimit(resource.RLIMIT_NOFILE, (64, hard)); "
                "sys.path.insert(0, sys.argv[1]); "
                "import validate_toolkit as v; problems = []; "
                "files, _ = v._lexical_walk(sys.argv[2], problems=problems); "
                "found, _ = v.validate_diagnostics(sys.argv[2]); "
                "errors = [d for d in found if d['severity'] == 'error']; "
                "assert not problems and not errors, (problems, errors); "
                "assert sys.argv[3] in files")
        result = subprocess.run(
            [sys.executable, "-B", "-c", code, str(SCRIPTS), str(self.fixture),
             relative], capture_output=True, text=True, env=git_env())
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)

    def walk_with_failure(self, failing, failure):
        """(files, problems) of a walk where the metadata call failing raises
        failure for docs/vanish.md after it was listed. "stat" is os.stat and
        os.lstat."""
        real_scandir, real_stat, real_lstat = os.scandir, os.stat, os.lstat
        raised = []

        def check(call, name):
            if call == failing and os.path.basename(str(name)) == "vanish.md":
                raised.append(call)
                raise failure

        class Entry:
            def __init__(self, entry):
                self.name, self.path, self.entry = entry.name, entry.path, entry

            def is_symlink(self):
                check("is_symlink", self.name)
                return self.entry.is_symlink()

            def is_dir(self, *, follow_symlinks=True):
                check("is_dir", self.name)
                return self.entry.is_dir(follow_symlinks=follow_symlinks)

        @contextlib.contextmanager
        def scandir(path):
            with real_scandir(path) as listing:
                yield [Entry(entry) for entry in listing]

        def failing_stat(real):
            def call(path, *args, **kwargs):
                check("stat", path)
                return real(path, *args, **kwargs)
            return call

        problems = []
        with mock.patch.object(validate_toolkit.os, "scandir", scandir), \
                mock.patch.object(validate_toolkit, "is_link_or_junction",
                                  lambda path: False), \
                mock.patch.object(validate_toolkit.os, "stat",
                                  failing_stat(real_stat)), \
                mock.patch.object(validate_toolkit.os, "lstat",
                                  failing_stat(real_lstat)):
            files, _ = validate_toolkit._lexical_walk(
                self.fixture, problems=problems)
        self.assertTrue(raised, "fixture precondition: failure not reached")
        return files, problems

    def test_vanished_entry_is_not_irregular_012(self):
        self.write("docs/vanish.md", "x\n")
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            for failing in ("is_symlink", "is_dir", "stat"):
                for failure in (FileNotFoundError(errno.ENOENT, "gone"),
                                NotADirectoryError(errno.ENOTDIR, "gone")):
                    with self.subTest(by_fd=by_fd, failing=failing,
                                      failure=failure.__class__.__name__), \
                            mock.patch.object(validate_toolkit, "FD_WALK", by_fd):
                        files, problems = self.walk_with_failure(failing, failure)
                        self.assertNotIn("docs/vanish.md", files)
                        self.assertEqual(problems, [])

    def test_other_metadata_failure_is_still_irregular_012(self):
        self.write("docs/vanish.md", "x\n")
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            with self.subTest(by_fd=by_fd), \
                    mock.patch.object(validate_toolkit, "FD_WALK", by_fd):
                files, problems = self.walk_with_failure(
                    "stat", PermissionError(errno.EACCES, "denied"))
                self.assertNotIn("docs/vanish.md", files)
                self.assertEqual([(p[0], p[2]) for p in problems],
                                 [("docs/vanish.md", "irregular")])

    def test_unlinked_entry_gives_no_012_finding(self):
        self.write("docs/unlinked.txt", "x\n")
        path = self.fixture / "docs" / "unlinked.txt"
        real, removed = os.scandir, []

        @contextlib.contextmanager
        def scandir(target):
            with real(target) as listing:
                entries = list(listing)
            if any(entry.name == "unlinked.txt" for entry in entries):
                removed.append(target)
                path.unlink()
            yield entries

        validator = validate_toolkit.Validator(self.fixture)
        validator.file_set = validate_toolkit.FileSet("tree", [], {}, (), ())
        with mock.patch.object(validate_toolkit.os, "scandir", scandir):
            validator.check_links()
        self.assertEqual(len(removed), 1)
        self.assertEqual(validator.diagnostics, [])

    def run_main(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with scrubbed_git_environ(), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = validate_toolkit.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_inaccessible_root_is_a_usage_error(self):
        failure = PermissionError(13, "secret", "/abs/path")
        real_stat = os.stat

        def refuse(path, *args, **kwargs):
            if str(path) in (str(self.fixture), str(ROOT)):
                raise failure
            return real_stat(path, *args, **kwargs)

        for method in ("stat", "resolve"):
            for argv in ((), ("--root", str(self.fixture)),
                         ("--root", str(self.fixture), "--format", "json")):
                with self.subTest(method=method, argv=argv):
                    if method == "stat":
                        with mock.patch.object(os, "stat", refuse), \
                                mock.patch.object(Path, "is_dir", return_value=False):
                            code, out, err = self.run_main(*argv)
                    else:
                        with mock.patch.object(Path, method, side_effect=failure):
                            code, out, err = self.run_main(*argv)
                    self.assertEqual((code, out), (2, ""))
                    self.assertEqual(err, "usage error: root cannot be accessed "
                                          "(PermissionError)\n")

    def test_root_that_is_missing_or_a_file_is_a_usage_error(self):
        for root in (self.fixture / "absent", self.fixture / "README.md",
                     self.fixture / "README.md" / "below"):
            with self.subTest(root=root.name):
                self.assertEqual(
                    self.run_main("--root", str(root)),
                    (2, "", "usage error: root is not a directory: %s\n" % root))

    def test_inaccessible_root_in_the_constructor_is_redacted(self):
        failure = PermissionError(13, "secret", "/abs/path")
        with mock.patch.object(Path, "resolve", side_effect=failure):
            with self.assertRaises(validate_toolkit.RootError) as caught:
                validate_toolkit.Validator(self.fixture)
        self.assertEqual(str(caught.exception),
                         "root cannot be accessed (PermissionError)")
        self.assertTrue(caught.exception.__suppress_context__)

    def test_rule_is_required_and_keyword_only(self):
        validator = validate_toolkit.Validator(self.fixture)
        for report in (validator.error, validator.warn):
            with self.assertRaises(TypeError):
                report(validator.root, "message")
            with self.assertRaises(TypeError):
                report(validator.root, "message", "toolkit", "AAT-STRUCT-001")
        self.assertEqual(validator.diagnostics, [])


class PackRulesCase(FixtureBase):
    """Optional packs under packs/: AAT-STRUCT-120 to AAT-STRUCT-125 and the
    shared skill and agent rules applied to pack assets."""

    PACK = "packs/pack-specialist-devices"

    def rules(self):
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture)
        errors = [d for d in found if d["severity"] == "error"]
        return ([d["ruleId"] for d in errors],
                ["%s %s %s" % (d["ruleId"], d["path"], d["message"]) for d in errors])

    def assert_rule(self, rule, text=None):
        rules, errors = self.rules()
        self.assertIn(rule, rules, errors)
        if text is not None:
            self.assertTrue(any(text in e for e in errors if e.startswith(rule)), errors)
        return errors

    def manifest(self, mutate):
        path = self.fixture / self.PACK / "pack.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        mutate(data)
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")

    def test_fixture_packs_are_clean(self):
        self.assertTrue((self.fixture / self.PACK / "pack.json").is_file())
        rules, errors = self.rules()
        self.assertEqual(rules, [], errors)

    def test_pack_skill_location_is_accepted_and_others_are_not(self):
        self.write(self.PACK + "/other/SKILL.md", "---\nname: other\n---\nbody\n")
        errors = self.assert_rule("AAT-STRUCT-029")
        self.assertTrue(any(self.PACK + "/other/SKILL.md" in e for e in errors))
        self.assert_rule("AAT-STRUCT-124", "a pack holds only pack.json")

    def test_invalid_manifest_120(self):
        self.manifest(lambda d: d.pop("targets"))
        self.assert_rule("AAT-STRUCT-120", "missing field 'targets'")
        self.write(self.PACK + "/pack.json",
                   '{"id": "pack-specialist-devices", "id": "pack-specialist-devices"}')
        self.assert_rule("AAT-STRUCT-120", "not strict JSON")

    def test_tool_permissions_121(self):
        self.manifest(lambda d: d["tool_permissions"]["allowed"].append("Bash"))
        self.assert_rule("AAT-STRUCT-121", "read-only")
        self.manifest(lambda d: d["tool_permissions"].update(
            allowed=["Read", "Glob", "Grep"], denied=["Bash"]))
        self.assert_rule("AAT-STRUCT-121", "denied tools must include")

    def test_provenance_122(self):
        self.manifest(lambda d: d["provenance"].pop("license"))
        self.assert_rule("AAT-STRUCT-122", "provenance.license is missing")

    def test_isolation_123(self):
        self.manifest(lambda d: d["isolation"].update(build_dirs=["app/build"]))
        self.assert_rule("AAT-STRUCT-123", "not below the pack's own directory")
        self.manifest(lambda d: d["isolation"]["forbidden_env"].remove(
            "ANDROID_KEYSTORE_PASSWORD"))
        self.assert_rule("AAT-STRUCT-123", "ANDROID_KEYSTORE_PASSWORD")

    def test_asset_124(self):
        self.write(self.PACK + "/agents/unlisted.md",
                   "---\nname: unlisted\ndescription: x\ntools: Read\n---\nbody\n")
        self.assert_rule("AAT-STRUCT-124", "agents/unlisted.md is not listed")

    def test_catalog_traceability_124(self):
        path = self.fixture / "catalog" / "capability-inventory.v1.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        entry = next(e for e in data["capabilities"] if e["id"] == "SK-185")
        entry["asset_path"] = self.PACK + "/skills/projected-hardware/SKILL.md"
        path.write_text(json.dumps(data, indent=2), encoding="utf-8")
        self.assert_rule("AAT-STRUCT-124", "SK-185 has asset_path")

    def test_core_install_125(self):
        self.manifest(lambda d: d.update(default_enabled=True))
        self.assert_rule("AAT-STRUCT-125", "default_enabled must be false")

    def test_pack_asset_copied_into_core_125(self):
        source = self.fixture / self.PACK / "skills" / "wear-compose-m3" / "SKILL.md"
        self.write(".claude/skills/wear-compose-m3/SKILL.md", source.read_text(encoding="utf-8"))
        self.assert_rule("AAT-STRUCT-125", "wear-compose-m3 is also a core asset name")

    def test_shared_rules_apply_to_pack_assets(self):
        skill = self.PACK + "/skills/wear-compose-m3/SKILL.md"
        self.edit(skill, "allowed-tools: Read Glob Grep", "allowed-tools: Read Glob Grep Bash")
        self.assert_rule("AAT-STRUCT-113")
        self.edit(skill, "name: wear-compose-m3", "name: wear-other")
        self.assert_rule("AAT-STRUCT-034")
        agent = self.PACK + "/agents/device-form-factor-reviewer.md"
        self.edit(agent, "tools: Read, Glob, Grep", "tools: Read, Glob, Grep, Write")
        self.assert_rule("AAT-STRUCT-046")
        self.edit(agent, "  - wear-compose-m3", "  - no-such-skill")
        self.assert_rule("AAT-STRUCT-048", self.PACK + "/skills/ or .claude/skills/")

    def test_pack_skill_link_must_stay_in_its_directory(self):
        self.append(self.PACK + "/skills/wear-compose-m3/SKILL.md",
                    "\nSee [other](../projected-hardware/SKILL.md).\n")
        self.assert_rule("AAT-STRUCT-082")


class RuleRegistryCase(unittest.TestCase):
    """RULES, the call sites and docs/validator-rules.md agree."""

    def setUp(self):
        source = (SCRIPTS / "validate_toolkit.py").read_text(encoding="utf-8")
        self.tree = ast.parse(source)

    def reports(self):
        for node in ast.walk(self.tree):
            if (isinstance(node, ast.Call) and isinstance(node.func, ast.Attribute)
                    and node.func.attr in ("error", "warn")
                    and isinstance(node.func.value, ast.Name)
                    and node.func.value.id == "self"):
                yield node

    def test_rule_registry_call_sites_pass_a_registered_literal(self):
        calls = list(self.reports())
        self.assertGreater(len(calls), 50)
        for call in calls:
            with self.subTest(line=call.lineno):
                values = [k.value for k in call.keywords if k.arg == "rule"]
                self.assertEqual(len(values), 1)
                self.assertIsInstance(values[0], ast.Constant)
                self.assertIn(values[0].value, validate_toolkit.RULES)

    def test_rule_registry_severity_matches_the_call_site(self):
        text = (ROOT / "docs" / "validator-rules.md").read_text(encoding="utf-8")
        documented = dict(re.findall(r"^\| (AAT-STRUCT-\d+) \| (\w+) \|", text,
                                     re.MULTILINE))
        severities = {"error": "error", "warn": "warning"}
        for call in self.reports():
            with self.subTest(line=call.lineno):
                method = call.func.attr
                rule = next(k.value.value for k in call.keywords if k.arg == "rule")
                validator = validate_toolkit.Validator(ROOT)
                getattr(validator, method)(validator.root, "message", rule=rule)
                self.assertEqual([(d["ruleId"], d["severity"])
                                  for d in validator.diagnostics],
                                 [(rule, severities[method])])
                self.assertEqual((len(validator.errors), len(validator.warnings)),
                                 (1, 0) if method == "error" else (0, 1))
                self.assertEqual(documented[rule], severities[method])

    def test_rule_registry_ids_are_all_used(self):
        used = {k.value.value for call in self.reports() for k in call.keywords
                if k.arg == "rule" and isinstance(k.value, ast.Constant)}
        self.assertEqual(set(validate_toolkit.RULES) - used, set())

    def test_rule_registry_ids_are_unique_and_well_formed(self):
        # Read the literal: a duplicate key would vanish from the dict itself.
        literals = [node.value for node in self.tree.body
                    if isinstance(node, ast.Assign)
                    and any(isinstance(t, ast.Name) and t.id == "RULES"
                            for t in node.targets)]
        self.assertEqual(len(literals), 1)
        ids = [key.value for key in literals[0].keys]
        self.assertEqual(len(ids), len(set(ids)))
        self.assertEqual(ids, sorted(ids))
        for rule in ids:
            self.assertRegex(rule, r"^AAT-STRUCT-\d{3}$")
            title = validate_toolkit.RULES[rule]
            self.assertTrue(title.strip())
            self.assertNotIn("\n", title)

    def test_rule_registry_matches_the_documentation(self):
        text = (ROOT / "docs" / "validator-rules.md").read_text(encoding="utf-8")
        rows = re.findall(r"^\| (AAT-STRUCT-\d+) \|", text, re.MULTILINE)
        self.assertEqual(rows, list(validate_toolkit.RULES))
        self.assertEqual(set(re.findall(r"AAT-STRUCT-\d+", text)),
                         set(validate_toolkit.RULES))


class InternalErrorCase(FixtureBase):
    """An exception inside one check is contained and redacted."""

    def run_main(self, *extra):
        out, err = io.StringIO(), io.StringIO()
        with scrubbed_git_environ(), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = validate_toolkit.main(["--root", str(self.fixture)] + list(extra))
        return code, out.getvalue(), err.getvalue()

    def test_internal_error_in_one_check_is_contained(self):
        self.append("docs/architecture.md", "\n[x](no-such-file.md)\n")
        failure = RuntimeError("secret /abs/path")
        for extra in ((), ("--format", "json")):
            with self.subTest(extra=extra):
                with mock.patch.object(validate_toolkit.Validator,
                                       "check_required_files", side_effect=failure):
                    code, out, err = self.run_main(*extra)
                self.assertEqual(code, 1)
                for text in ("AAT-STRUCT-001", "AAT-STRUCT-080",
                             "internal validator error in check_required_files "
                             "(RuntimeError); the structure was not fully checked"):
                    self.assertIn(text, out)
                for text in ("Traceback", "secret", "/abs/path"):
                    self.assertNotIn(text, out + err)
        found = [d for d in json_findings(out) if d["ruleId"] == "AAT-STRUCT-001"]
        self.assertEqual([(d["path"], d["severity"]) for d in found], [(".", "error")])

    def test_internal_error_in_every_check_is_contained(self):
        names = [n for n in vars(validate_toolkit.Validator)
                 if n.startswith("check_") and n != "check_skill_resources_linked"]
        for name in names:
            with self.subTest(check=name):
                with mock.patch.object(validate_toolkit.Validator, name,
                                       side_effect=RecursionError("Marker7Q")):
                    code, out, err = self.run_main("--format", "json")
                self.assertEqual(code, 1)
                self.assertEqual([d["ruleId"] for d in json_findings(out)],
                                 ["AAT-STRUCT-001"])
                self.assertNotIn("Marker7Q", out + err)

    def test_internal_error_in_the_file_set_is_contained(self):
        with mock.patch.object(validate_toolkit, "publishable_files",
                               side_effect=RuntimeError("secret")):
            code, out, err = self.run_main("--format", "json")
        self.assertEqual(code, 1)
        self.assertEqual([d["ruleId"] for d in json_findings(out)],
                         ["AAT-STRUCT-001"])
        self.assertNotIn("secret", out + err)

    def test_internal_error_in_check_links_still_follows_no_link(self):
        marker = "Outside" + "Marker" + "Q7t2"
        external = self.outside("linked/SKILL.md")
        external.write_text("not frontmatter %s\n" % marker, encoding="utf-8")
        self.symlink(".claude/skills/linked", external.parent)
        for by_fd in sorted({False, validate_toolkit.FD_WALK}):
            with self.subTest(by_fd=by_fd), \
                    mock.patch.object(validate_toolkit, "FD_WALK", by_fd), \
                    mock.patch.object(validate_toolkit.Validator, "check_links",
                                      side_effect=RuntimeError("x")) as failing:
                with self.no_outside_access():
                    code, out, err = self.run_main("--format", "json")
                self.assertEqual(failing.call_count, 1)
                self.assertEqual(code, 1)
                self.assertEqual([d for d in json_findings(out) if d["path"]
                                  .startswith(".claude/skills/linked")], [])
                self.assertNotIn(marker, out + err)

    def test_outside_access_through_a_link_is_detected(self):
        """Control for the previous test: each kind of access is noticed."""
        external = self.outside("linked/SKILL.md")
        external.write_text("x\n", encoding="utf-8")
        self.symlink(".claude/skills/linked", external.parent)
        link = self.fixture / ".claude" / "skills" / "linked"
        path = link / "SKILL.md"

        def opened(target):
            os.close(os.open(str(target), os.O_RDONLY))

        def scanned():
            with os.scandir(str(link)) as listing:
                list(listing)

        def below_descriptor(call):
            fd = os.open(str(link.parent), os.O_RDONLY)
            try:
                call(fd)
            finally:
                os.close(fd)

        accesses = {
            "open": lambda: open(str(path), "rb").close(),
            "read_text": lambda: path.read_text(encoding="utf-8"),
            "read_bytes": path.read_bytes,
            "Path.open": lambda: path.open("rb").close(),
            "io.open": lambda: io.open(str(path), "rb").close(),
            "os.open": lambda: opened(path),
            "stat": lambda: os.stat(str(link)),
            "lstat": lambda: os.lstat(str(path)),
            "is_file": path.is_file,
            "scandir": scanned}
        if validate_toolkit.FD_WALK:
            accesses["stat dir_fd"] = lambda: below_descriptor(
                lambda fd: os.stat("linked/SKILL.md", dir_fd=fd))
            accesses["open dir_fd"] = lambda: below_descriptor(
                lambda fd: os.close(os.open("linked/SKILL.md", os.O_RDONLY,
                                            dir_fd=fd)))
        for name, access in accesses.items():
            with self.subTest(access=name), self.assertRaises(AssertionError):
                with self.no_outside_access():
                    access()
        with self.no_outside_access():  # the link itself may be inspected
            os.lstat(str(link))

    def test_failed_outside_lookup_through_a_link_is_detected(self):
        """Control: a lookup that fails outside is noticed as well."""
        external = self.outside("linked/SKILL.md")
        external.write_text("x\n", encoding="utf-8")
        self.symlink(".claude/skills/linked", external.parent)
        self.symlink(".claude/skills/dangling", external.parent / "gone")
        skills = self.fixture / ".claude" / "skills"
        missing = skills / "linked" / "gone.md"
        dangling = skills / "dangling"

        def below_descriptor(name, **kwargs):
            fd = os.open(str(skills), os.O_RDONLY)
            try:
                os.stat(name, dir_fd=fd, **kwargs)
            finally:
                os.close(fd)

        lookups = {
            "stat": lambda: os.stat(str(missing)),
            "lstat": lambda: os.lstat(str(missing)),
            "stat of a Path": lambda: os.stat(missing),
            "below a missing directory": lambda: os.lstat(str(missing / "x")),
            "scandir": lambda: os.scandir(str(missing)),
            "dangling link": lambda: os.stat(str(dangling)),
            "below a dangling link": lambda: os.lstat(str(dangling / "x"))}
        if validate_toolkit.FD_WALK:
            lookups["stat dir_fd"] = lambda: below_descriptor("linked/gone.md")
            lookups["lstat dir_fd"] = lambda: below_descriptor(
                "linked/gone.md", follow_symlinks=False)
            lookups["dangling dir_fd"] = lambda: below_descriptor("dangling")
        for name, lookup in lookups.items():
            with self.subTest(lookup=name), self.assertRaises(AssertionError):
                with self.no_outside_access():
                    with self.assertRaises(FileNotFoundError):
                        lookup()
        with self.no_outside_access():  # links and missing names inside
            os.lstat(str(dangling))
            for inside in (skills / "gone.md", skills / "gone" / "x"):
                with self.assertRaises(FileNotFoundError):
                    os.lstat(str(inside))
                with self.assertRaises(FileNotFoundError):
                    os.stat(str(inside))

    def test_deeply_nested_json_is_contained(self):
        self.write(MANIFEST, "[" * 200000)
        result = self.run_cli()
        self.assertEqual(result.returncode, 1)
        self.assertNotIn("Traceback", result.stdout + result.stderr)

    def test_undecodable_file_name_does_not_crash_text_output(self):
        self.write_undecodable("docs", b"bad-\xff.pem")
        for extra in ((), ("--format", "json")):
            result = self.run_cli(*extra)
            self.assertEqual(result.returncode, 1, result.stderr)
            self.assertIn("AAT-STRUCT-091", result.stdout)
            self.assertNotIn("Traceback", result.stderr)
        out = result.stdout
        out.encode("utf-8")  # strict
        found = [d for d in json_findings(out) if d["ruleId"] == "AAT-STRUCT-091"]
        self.assertEqual([d["path"] for d in found], ["docs/bad-\\xff.pem"])
        json.dumps(json.loads(out), ensure_ascii=False).encode("utf-8")  # strict

    def test_json_output_escapes_only_lone_surrogates(self):
        def report(validator):
            for name in ("é\U0001f600.md", "\udc80.md", "\udcff.md",
                         "\ud800.md", "\udc7f.md"):
                validator.error(validator.root / name, name,
                                rule="AAT-STRUCT-001")

        with mock.patch.object(validate_toolkit.Validator, "check_index", report):
            code, out, _ = self.run_main("--format", "json")
        self.assertEqual(code, 1)
        found = json_findings(out)
        expected = {"é\U0001f600.md", "\\x80.md", "\\xff.md",
                    "\\ud800.md", "\\udc7f.md"}
        self.assertEqual({d["path"] for d in found}, expected)
        self.assertEqual({d["message"] for d in found}, expected)
        self.assertEqual(found, sorted(found, key=diagnostic_key))

    @unittest.skipIf(os.name == "nt", "a backslash separates paths on Windows")
    def test_json_paths_with_an_escape_and_its_literal_text_differ(self):
        self.write_undecodable("docs", b"bad-\xff.pem")
        self.write_undecodable("docs", b"bad-\\xff.pem")
        found = json_findings(self.run_cli("--format", "json").stdout)
        self.assertEqual([d["path"] for d in found
                          if d["ruleId"] == "AAT-STRUCT-091"],
                         ["docs/bad-\\\\xff.pem", "docs/bad-\\xff.pem"])

    def test_json_messages_with_an_escape_and_its_literal_text_differ(self):
        def report(validator):
            for message in ("\udcff", "\\xff", "\ud800", "\\ud800"):
                validator.error(validator.root, message, rule="AAT-STRUCT-001")

        with mock.patch.object(validate_toolkit.Validator, "check_index", report):
            _, out, _ = self.run_main("--format", "json")
        self.assertEqual({d["message"] for d in json_findings(out)},
                         {"\\xff", "\\\\xff", "\\ud800", "\\\\ud800"})

    def test_control_characters_in_a_file_name_stay_on_one_line(self):
        name = "docs/a\nb\rc\td\x1be.pem"
        try:
            self.write(name, "x\n")
        except (OSError, ValueError):
            self.skipTest("filesystem refuses control characters")
        result = self.run_cli()
        self.assertEqual(result.returncode, 1, result.stderr)
        lines = without_budget_warning_lines(result.stdout.splitlines())
        self.assertEqual(len(lines), 2, lines)
        self.assertTrue(lines[0].startswith(
            "ERROR [toolkit] docs/a\\nb\\rc\\td\\x1be.pem: "), lines)
        self.assertTrue(lines[0].endswith(" [AAT-STRUCT-091]"), lines)
        self.assertTrue(lines[1].startswith("FAILED: 1 "), lines)
        found = json_findings(self.run_cli("--format", "json").stdout)
        self.assertEqual([d["path"] for d in found], [name])

    def test_control_characters_in_a_message_stay_on_one_line(self):
        def report(validator):
            validator.error(validator.root, "a\nb\x00\x7f\x85 c",
                            rule="AAT-STRUCT-001")

        with mock.patch.object(validate_toolkit.Validator, "check_index", report):
            _, out, _ = self.run_main()
        self.assertEqual(without_budget_warning_lines(out.splitlines())[0],
                         "ERROR [toolkit] .: "
                         "a\\nb\\x00\\x7f\\x85\\u2028c [AAT-STRUCT-001]")

    def test_allowlist_path_outside_the_root_is_not_printed(self):
        key = ("../elsewhere.md", "secret-github-token", "0" * 12)
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(
                self.fixture, allowlist={key: "reason"})
        self.assertEqual([(d["ruleId"], d["path"]) for d in without_budget_warnings(found)],
                         [("AAT-STRUCT-099", ".")])



class ShellCommandPermissionCase(FixtureBase):
    """AAT-STRUCT-114 (a skill that names shell commands pre-approves Bash or
    says the caller runs them) and AAT-STRUCT-115 (no bare aat invocation in
    skill, agent or command text)."""

    SKILL = ".claude/skills/shipping-and-launch/SKILL.md"
    NOTE = "Bash is not pre-approved by this skill"

    def rules(self):
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture)
        errors = [d for d in found if d["severity"] == "error"]
        return ([d["ruleId"] for d in errors],
                ["%s %s %s" % (d["ruleId"], d["path"], d["message"]) for d in errors])

    def assert_rule(self, rule, text=None):
        rules, errors = self.rules()
        self.assertIn(rule, rules, errors)
        if text is not None:
            self.assertTrue(any(text in e for e in errors if e.startswith(rule)), errors)
        return errors

    def drop_note(self, relative):
        path = self.fixture / relative
        text = path.read_text(encoding="utf-8")
        start = text.index(self.NOTE)
        end = text.index("\n\n", start)
        path.write_text(text[:start] + "Skill text." + text[end:], encoding="utf-8")

    def test_fixture_is_clean(self):
        self.assertEqual(self.rules()[0], [])

    def test_skill_naming_gradle_without_bash_or_note_is_rejected(self):
        self.drop_note(self.SKILL)
        self.assert_rule("AAT-STRUCT-114", self.SKILL)

    def test_pack_skill_naming_shell_commands_without_note_is_rejected(self):
        skill = "packs/pack-specialist-devices/skills/wear-compose-m3/SKILL.md"
        self.drop_note(skill)
        self.assert_rule("AAT-STRUCT-114", skill)

    COVERING = ("Bash(./gradlew:*) Bash(bundletool *) "
                "Bash(python3 -I -B <toolkit>/scripts/aat.py *)")

    def scope(self, entries, note=None):
        """Give the fixture skill allowed-tools Read Glob Grep plus entries,
        each with a written reason, and replace its caller note with note
        (None drops it)."""
        if note is None:
            self.drop_note(self.SKILL)
        else:
            self.replace_note(note)
        self.edit(self.SKILL, "allowed-tools: Read Glob Grep",
                  "allowed-tools: Read Glob Grep " + entries)
        reasons = {entry: "runs the release checks"
                   for entry in validate_toolkit.tool_permission_entries(entries)}
        return mock.patch.object(validate_toolkit, "SKILL_TOOL_EXCEPTIONS",
                                 {"shipping-and-launch": reasons})

    def replace_note(self, note):
        path = self.fixture / self.SKILL
        text = path.read_text(encoding="utf-8")
        start = text.index(self.NOTE)
        end = text.index("\n\n", start)
        path.write_text(text[:start] + note + text[end:], encoding="utf-8")

    def test_skill_with_bash_scopes_covering_every_command_passes_without_note(self):
        with self.scope(self.COVERING):
            self.assertEqual(self.rules()[0], [])

    def test_skill_with_unscoped_bash_passes_without_note(self):
        with self.scope("Bash"):
            self.assertEqual(self.rules()[0], [])

    def test_unrelated_bash_scope_without_note_is_rejected(self):
        with self.scope("Bash(git status:*)"):
            self.assert_rule("AAT-STRUCT-114", "the skill has no caller note")

    def test_bash_scope_covering_some_commands_without_note_is_rejected(self):
        with self.scope("Bash(./gradlew:*)"):
            errors = self.assert_rule("AAT-STRUCT-114", "fingerprint %s"
                                      % validate_toolkit.fingerprint(
                                          "python3 -I -B <toolkit>/scripts/aat.py "
                                          "inspect --root ."))
        self.assertTrue(any("no caller note" in e for e in errors), errors)

    def test_partial_bash_scope_with_a_scoped_caller_note_passes(self):
        note = ("Bash is not pre-approved by this skill: its `allowed-tools` "
                "pre-approve Bash only as `Bash(./gradlew:*)`. The caller runs\n"
                "each shell command named below that `allowed-tools` does not "
                "pre-approve in the invoking session, through the normal "
                "permission prompt, and records its exit code.")
        with self.scope("Bash(./gradlew:*)", note):
            self.assertEqual(self.rules()[0], [])

    def test_partial_bash_scope_with_the_read_only_note_is_rejected(self):
        with self.scope("Bash(./gradlew:*)", self.FULL_NOTE):
            self.assert_rule("AAT-STRUCT-114", "fingerprints %s"
                             % validate_toolkit.fingerprint("Bash(./gradlew:*)"))

    FULL_NOTE = ("Bash is not pre-approved by this skill: its `allowed-tools` "
                 "pre-approve only\nRead, Glob and Grep. The caller runs each "
                 "shell command named below in the\ninvoking session, through "
                 "the normal permission prompt, and records its exit\ncode.")

    def test_full_note_replaced_verbatim_passes(self):
        self.replace_note(self.FULL_NOTE)
        self.assertEqual(self.rules()[0], [])

    def test_marker_alone_is_an_incomplete_note(self):
        self.replace_note("Bash is not pre-approved.")
        self.assert_rule("AAT-STRUCT-114", "caller note is incomplete")

    def test_marker_wrapped_in_other_prose_is_an_incomplete_note(self):
        self.replace_note("This command is the only one. Bash is not\npre-approved: "
                          "it goes through the permission prompt.")
        self.assert_rule("AAT-STRUCT-114", "caller note is incomplete")

    def test_note_without_the_caller_sentence_is_incomplete(self):
        self.replace_note("Bash is not pre-approved by this skill: its `allowed-tools` "
                          "pre-approve only Read, Glob and Grep.")
        self.assert_rule("AAT-STRUCT-114", "caller note is incomplete")

    def test_note_without_the_exit_code_is_incomplete(self):
        self.replace_note("Bash is not pre-approved by this skill: its `allowed-tools` "
                          "pre-approve only Read, Glob and Grep. The caller runs each "
                          "shell command named below in the invoking session, "
                          "through the normal permission prompt.")
        self.assert_rule("AAT-STRUCT-114", "caller note is incomplete")

    def test_note_naming_other_tools_than_allowed_tools_is_rejected(self):
        self.replace_note(self.FULL_NOTE.replace("Read, Glob and Grep", "Read and Grep"))
        self.assert_rule("AAT-STRUCT-114", "does not match allowed-tools")

    def test_note_saying_no_allowed_tools_when_some_are_declared_is_rejected(self):
        self.replace_note("Bash is not pre-approved by this skill: it declares no "
                          "`allowed-tools`. The caller runs each shell command named "
                          "below in the invoking session, through the normal "
                          "permission prompt, and records its exit code.")
        self.assert_rule("AAT-STRUCT-114", "does not match allowed-tools")

    def test_bash_entry_covers(self):
        covers = validate_toolkit.bash_entry_covers
        self.assertTrue(covers("Bash", "adb devices"))
        self.assertTrue(covers("Bash(./gradlew:*)", "./gradlew lint"))
        self.assertTrue(covers("Bash(./gradlew:*)", "./gradlew"))
        self.assertFalse(covers("Bash(./gradlew:*)", "./gradlewx lint"))
        self.assertTrue(covers("Bash(git *)", "git status"))
        self.assertTrue(covers("Bash(git *)", "git"))
        self.assertFalse(covers("Bash(git *)", "gitk all"))
        self.assertTrue(covers("Bash(git status)", "git status"))
        self.assertFalse(covers("Bash(git status)", "git status --short"))
        self.assertFalse(covers("Bash(git status:*)", "./gradlew lint"))
        self.assertFalse(covers("Bash()", "git status"))
        self.assertFalse(covers("Read", "git status"))

    def test_compound_command_with_a_part_outside_the_scope_is_not_covered(self):
        covers = validate_toolkit.bash_entry_covers
        for entry in ("Bash(git:*)", "Bash(git *)"):
            for command in ("git status && ./gradlew lint",
                            "git status || ./gradlew lint",
                            "git status; ./gradlew lint",
                            "git status | ./gradlew lint",
                            "git status & ./gradlew lint",
                            "git status\n./gradlew lint",
                            "git log $(./gradlew lint)",
                            "git log `./gradlew lint`",
                            "git diff <(./gradlew lint)",
                            "git status &&",
                            "git status &"):
                with self.subTest(entry=entry, command=command):
                    self.assertFalse(covers(entry, command))
        self.assertFalse(validate_toolkit.bash_entries_cover(
            ["Bash(git:*)", "Bash(./gradlew:*)"], "git log $(git status)"))

    def test_compound_command_with_every_part_covered_is_covered(self):
        covers = validate_toolkit.bash_entry_covers
        for command in ("git status && git diff", "git status || git diff",
                        "git status; git diff", "git log | git diff"):
            with self.subTest(command=command):
                self.assertTrue(covers("Bash(git:*)", command))
                self.assertTrue(covers("Bash(git *)", command))
                self.assertTrue(covers("Bash", command))
        self.assertTrue(covers("Bash", "git log $(./gradlew lint)"))
        self.assertTrue(validate_toolkit.bash_entries_cover(
            ["Bash(git:*)", "Bash(./gradlew:*)"], "git status && ./gradlew lint"))
        self.assertFalse(validate_toolkit.bash_entries_cover(
            ["Bash(git:*)", "Bash(./gradlew:*)"], "git status && adb devices"))

    def test_compound_command_outside_a_scope_needs_the_caller_note(self):
        self.append(self.SKILL, "\nCheck `git status && adb devices`.\n")
        with self.scope(self.COVERING + " Bash(git:*)"):
            self.assert_rule("AAT-STRUCT-114", "fingerprint %s"
                             % validate_toolkit.fingerprint(
                                 "git status && adb devices"))

    def test_compound_command_with_every_part_in_scope_needs_no_note(self):
        self.append(self.SKILL, "\nCheck `git status && git diff`.\n")
        with self.scope(self.COVERING + " Bash(git:*)"):
            self.assertEqual(self.rules()[0], [])

    def run_both_formats(self):
        outputs = []
        for fmt in ("text", "json"):
            out, err = io.StringIO(), io.StringIO()
            with scrubbed_git_environ(), contextlib.redirect_stdout(out), \
                    contextlib.redirect_stderr(err):
                validate_toolkit.main(["--root", str(self.fixture), "--format", fmt])
            outputs.append(out.getvalue() + err.getvalue())
        return outputs

    def test_diagnostics_never_print_commands_or_scopes(self):
        self.append(self.SKILL, "\nRun `git push https://MARKER-CMD-TOKEN@host`.\n")
        note = ("Bash is not pre-approved by this skill: its `allowed-tools` "
                "pre-approve only Read and Grep. The caller runs each shell "
                "command named below in the invoking session, through the "
                "normal permission prompt, and records its exit code.")
        with self.scope("Bash(MARKER-SCOPE-TOKEN:*)", note):
            errors = self.assert_rule("AAT-STRUCT-114", "scoped Bash entries")
            outputs = self.run_both_formats()
        for output in outputs + ["\n".join(errors)]:
            self.assertIn("AAT-STRUCT-114", output)
            self.assertNotIn("MARKER-CMD-TOKEN", output)
            self.assertNotIn("MARKER-SCOPE-TOKEN", output)

    def test_mismatched_note_never_prints_allowed_tools(self):
        self.append(self.SKILL, "\nRun `git push https://MARKER-CMD-TOKEN@host`.\n")
        self.edit(self.SKILL, "allowed-tools: Read Glob Grep",
                  "allowed-tools: Read Glob Grep MARKER-TOOL-TOKEN")
        errors = self.assert_rule("AAT-STRUCT-114", "does not match allowed-tools")
        outputs = self.run_both_formats()
        for output in outputs + ["\n".join(errors)]:
            self.assertIn("AAT-STRUCT-114", output)
            self.assertNotIn("MARKER-CMD-TOKEN", output)
            self.assertNotIn("MARKER-TOOL-TOKEN", output)

    def test_skill_without_shell_commands_needs_no_note(self):
        self.write(".claude/skills/plain-notes/SKILL.md",
                   "---\nname: plain-notes\ndescription: Plain notes. Use when "
                   "reading notes.\nallowed-tools: Read Glob Grep\n---\n\n"
                   "Read `build.gradle.kts` and `android {` blocks.\n\n"
                   "```kotlin\nandroid {\n    namespace = \"x\"\n}\n```\n")
        rules, errors = self.rules()
        self.assertNotIn("AAT-STRUCT-114", rules, errors)

    def test_shell_command_lines_reads_prompts_and_double_backtick_spans(self):
        text = ("Run `$ ./gradlew lint` now.\n"
                "Run ``adb shell `id` `` now.\n"
                "```console\n$ git status\n```\n")
        self.assertEqual(validate_toolkit.shell_command_lines(text), [1, 2, 4])

    def test_inline_code_spans_match_backtick_runs_of_equal_length(self):
        spans = validate_toolkit.inline_code_spans
        self.assertEqual(spans("a `b` c ``d `e` f`` g"), ["b", "d `e` f"])
        self.assertEqual(spans("```x``` and `y`"), ["x", "y"])
        self.assertEqual(spans("one `two"), ["two"])
        self.assertEqual(spans("no code"), [])

    def test_shell_command_lines_reads_spans_and_shell_fences(self):
        text = ("Run `./gradlew lint` now.\n"
                "```\nadb shell am start\n```\n"
                "```kotlin\ngit status\n```\n"
                "`android:exported` and `gradle` are names.\n")
        self.assertEqual(validate_toolkit.shell_command_lines(text), [1, 3])

    def test_bare_aat_invocation_in_a_skill_is_rejected(self):
        self.append(self.SKILL, "\nThen run `aat verify --root .`.\n")
        self.assert_rule("AAT-STRUCT-115", "<toolkit>/scripts/aat.py <subcommand>")

    def test_bare_aat_invocation_after_a_shell_prompt_in_a_span_is_rejected(self):
        self.append(self.SKILL, "\nThen run `$ aat verify --root .`.\n")
        self.assert_rule("AAT-STRUCT-115", "<toolkit>/scripts/aat.py <subcommand>")

    def test_bare_aat_invocation_in_a_double_backtick_span_is_rejected(self):
        self.append(self.SKILL, "\nThen run ``aat find `ui` ``.\n")
        self.assert_rule("AAT-STRUCT-115", "<toolkit>/scripts/aat.py <subcommand>")

    def test_bare_aat_invocation_in_a_command_double_backtick_span_is_rejected(self):
        self.append("commands/find.md", "\nOr run `` $ aat show <name> ``.\n")
        self.assert_rule("AAT-STRUCT-115", '${CLAUDE_PLUGIN_ROOT}/scripts/aat.py')

    def test_bare_aat_invocation_in_a_skill_reference_is_rejected(self):
        reference = ".claude/skills/mobile-verification/references/visual-diff-spec.md"
        self.append(reference, "\n```\naat visual-diff --root .\n```\n")
        self.assert_rule("AAT-STRUCT-115", reference)

    def test_bare_aat_invocation_in_an_agent_is_rejected(self):
        agent = ".claude/agents/android-developer.md"
        self.append(agent, "\n- `aat inspect --root .` gives the profile.\n")
        self.assert_rule("AAT-STRUCT-115", agent)

    def test_bare_aat_invocation_in_a_command_names_the_plugin_root_form(self):
        self.append("commands/find.md", "\nOr run `aat show <name>`.\n")
        self.assert_rule("AAT-STRUCT-115", '${CLAUDE_PLUGIN_ROOT}/scripts/aat.py')

    def test_aat_outside_plugin_text_and_data_values_are_accepted(self):
        self.append("docs/cli.md", "\nRun `aat find`.\n")
        self.append(".claude/agents/android-developer.md",
                    '\nThe `tool` field is `"aat inspect"`; `aat` is the program.\n')
        self.assertEqual(self.rules()[0], [])

    def test_bare_aat_lines_finds_spans_and_fenced_lines(self):
        text = ("Use `aat find ui`.\n"
                "Use `python3 -I -B <toolkit>/scripts/aat.py find ui`.\n"
                "```\n$ aat inspect --root .\n```\n"
                "Prose names aat find without code.\n"
                "Use ``aat show `x` `` or `$ aat doctor`.\n"
                "```json\n{\"tool\": \"aat inspect\"}\n```\n"
                "```text\naat skills\n```\n")
        self.assertEqual(validate_toolkit.bare_aat_lines(text), [1, 4, 7, 12])

    def test_repository_skills_agents_and_commands_write_runnable_aat(self):
        roots = [ROOT / ".claude" / "skills", ROOT / ".claude" / "agents",
                 ROOT / "commands", ROOT / "packs"]
        for base in roots:
            for path in sorted(base.rglob("*.md")):
                with self.subTest(path=str(path.relative_to(ROOT))):
                    text = path.read_text(encoding="utf-8")
                    self.assertEqual(validate_toolkit.bare_aat_lines(text), [])

    def test_repository_skills_match_their_shell_instructions(self):
        skills = sorted((ROOT / ".claude" / "skills").glob("*/SKILL.md")) + sorted(
            (ROOT / "packs").glob("*/skills/*/SKILL.md"))
        self.assertGreater(len(skills), 40)
        for path in skills:
            with self.subTest(path=str(path.relative_to(ROOT))):
                text = path.read_text(encoding="utf-8")
                fm, _ = validate_toolkit.split_frontmatter(text)
                data = validate_toolkit.parse_simple_yaml(fm)
                self.assertFalse(validate_toolkit.allows_bash(
                    data.get("allowed-tools", "")))
                if validate_toolkit.shell_command_lines(text):
                    entries = (validate_toolkit.tool_permission_entries(
                        data["allowed-tools"]) if "allowed-tools" in data else None)
                    self.assertIsNone(validate_toolkit.Validator._caller_note_problem(
                        " ".join(text.split()), entries, []))


class UiPipelineAssetsCase(unittest.TestCase):
    """The increment 4 assets follow the toolkit's permission conventions."""

    def test_ui_commands_are_declared_read_only_subcommands(self):
        for name in ("ui", "ui-test", "visual-diff"):
            self.assertIn(name, validate_toolkit.COMMAND_AAT_SUBCOMMANDS)
            self.assertIn('Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)' % name,
                          validate_toolkit.COMMAND_DECLARED_TOOLS)
        for name in ("verify", "work", "review", "orchestrate", "run"):
            self.assertNotIn(name, validate_toolkit.COMMAND_AAT_SUBCOMMANDS)

    def test_vibe_command_declares_only_its_read_only_actions(self):
        for name in ("vibe preview", "vibe status"):
            self.assertIn(name, validate_toolkit.COMMAND_AAT_SUBCOMMANDS)
            self.assertIn('Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)' % name,
                          validate_toolkit.COMMAND_DECLARED_TOOLS)
        for name in ("vibe", "vibe start", "vibe answer", "vibe resume", "vibe amend",
                     "vibe export"):
            self.assertNotIn(name, validate_toolkit.COMMAND_AAT_SUBCOMMANDS)

    def test_ui_agents_are_read_only_and_listed_in_the_manifest(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json")
                              .read_text(encoding="utf-8"))
        self.assertEqual(validate_toolkit.AGENT_TOOL_EXCEPTIONS, {})
        self.assertEqual(validate_toolkit.SKILL_TOOL_EXCEPTIONS, {})
        for name in ("ui-impl", "ui-test-writer", "test-engineer"):
            path = ROOT / ".claude" / "agents" / (name + ".md")
            self.assertIn("./.claude/agents/%s.md" % name, manifest["agents"])
            fm, _ = validate_toolkit.split_frontmatter(path.read_text(encoding="utf-8"))
            data = validate_toolkit.parse_simple_yaml(fm)
            self.assertEqual(set(validate_toolkit.tool_permission_entries(data["tools"])),
                             {"Read", "Glob", "Grep"})


WIRING = "catalog/agent-wiring.v1.json"
DECISION_002 = "docs/decisions/002-contract-driven-specialist-orchestration.md"


class WiringRulesCase(FixtureBase):
    """AAT-STRUCT-126 to AAT-STRUCT-133: the agent wiring catalog, preload
    drift and the context limits of permanent preloads, each with a passing
    and a failing fixture."""

    WIRING_RULES = ["AAT-STRUCT-%d" % n for n in range(126, 134)]

    def diagnostics(self):
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture)
        return [d for d in found if d["ruleId"] in self.WIRING_RULES]

    def found(self, severity="error"):
        return [(d["ruleId"], d["path"], d["message"]) for d in self.diagnostics()
                if d["severity"] == severity]

    def assert_found(self, rule, path=None, text=None, severity="error"):
        found = self.found(severity)
        self.assertTrue(any(r == rule and (path is None or p == path)
                            and (text is None or text in m) for r, p, m in found), found)

    def catalog(self, change):
        path = self.fixture / WIRING
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    @staticmethod
    def record(data, skill):
        return next(r for r in data["skills"] if r["skill"] == skill)

    def exception(self, agent, rule):
        self.catalog(lambda d: d["exceptions"].append(
            {"agent": agent, "rule": rule, "decision": DECISION_002,
             "reason": "measured and reviewed"}))

    def grow(self, skill, data):
        self.append(".claude/skills/%s/SKILL.md" % skill, "\n" + data + "\n")

    def test_repository_passes_with_two_budget_warnings(self):
        self.assertEqual(self.found(), [])
        self.assertEqual(sorted(p for r, p, _ in self.found("warning")),
                         [".claude/agents/mobile-performance-reviewer.md",
                          "packs/pack-specialist-devices/agents/device-form-factor-reviewer.md"])
        self.assertEqual({r for r, _, _ in self.found("warning")}, {"AAT-STRUCT-131"})

    def test_126_missing_malformed_and_schema(self):
        os.remove(self.fixture / WIRING)
        self.assert_found("AAT-STRUCT-126", WIRING, "the file is missing")
        # Budgets are measured from the agent files even without a catalog.
        self.assert_found("AAT-STRUCT-131", ".claude/agents/mobile-performance-reviewer.md",
                          severity="warning")
        self.write(WIRING, "{not json")
        self.assert_found("AAT-STRUCT-126", WIRING)
        self.write(WIRING, json.dumps({"schema_version": 1, "tool": "agent-toolkit-for-android",
                                       "skills": [], "agents": [], "exceptions": []}))
        self.assert_found("AAT-STRUCT-126", WIRING, "nonempty list")
        # A shape-invalid catalog is not judged further.
        self.assertEqual({r for r, _, _ in self.found()}, {"AAT-STRUCT-126"})

    def test_126_every_parsed_value_that_is_not_an_object(self):
        for text in ("null", "[]", "1", '"catalog"', "true"):
            with self.subTest(text=text):
                self.write(WIRING, text)
                self.assert_found("AAT-STRUCT-126", WIRING, "must be a JSON object")
                self.assert_found("AAT-STRUCT-131",
                                  ".claude/agents/mobile-performance-reviewer.md",
                                  severity="warning")

    def test_without_an_inventory_routes_and_exceptions_are_still_checked(self):
        os.remove(self.fixture / "catalog" / "capability-inventory.v1.json")
        self.catalog(lambda d: self.record(d, "material3").update(
            primary={"agent": "ui-impl", "mode": "workflow"}))
        self.assert_found("AAT-STRUCT-128", WIRING, "consumption mode 'workflow'")
        self.catalog(lambda d: self.record(d, "material3").update(
            primary={"agent": "ui-impl", "mode": "conditional"}))
        self.catalog(lambda d: self.record(d, "mobile-memory").update(
            primary={"workflow": "cron", "mode": "workflow"}))
        self.assert_found("AAT-STRUCT-128", WIRING, "'cron' is not supported")
        self.catalog(lambda d: self.record(d, "mobile-memory").update(
            primary={"workflow": "main-session-checkpoint", "mode": "workflow"}))
        agent = ".claude/agents/android-code-fixer.md"
        self.grow("debugging-and-error-recovery", "word " * 6000)
        self.catalog(lambda d: d["exceptions"].append(
            {"agent": "android-code-fixer", "rule": "AAT-STRUCT-132",
             "decision": "docs/decisions/999-missing.md", "reason": "measured"}))
        self.assert_found("AAT-STRUCT-126", WIRING, "does not exist")
        # The invalid exception does not waive the budget error.
        self.assert_found("AAT-STRUCT-132", agent, "without an approved exception")

    def test_127_missing_route_and_duplicate_ownership(self):
        self.catalog(lambda d: d["skills"].remove(self.record(d, "expect-actual")))
        self.assert_found("AAT-STRUCT-127", WIRING, "'expect-actual' has no primary")
        self.catalog(lambda d: d["skills"].append(dict(self.record(d, "testing"))))
        self.assert_found("AAT-STRUCT-127", WIRING, "'testing' is also recorded")
        self.catalog(lambda d: self.record(d, "hilt-di")["secondary"].append(
            {"agent": "wiring-impl", "mode": "conditional"}))
        self.assert_found("AAT-STRUCT-127", WIRING, "one route per consumer")

    def test_128_unknown_agent_skill_mode_and_entry_point(self):
        self.catalog(lambda d: self.record(d, "material3").update(
            primary={"agent": "theme-wizard", "mode": "conditional"}))
        self.assert_found("AAT-STRUCT-128", WIRING, "'theme-wizard' is not a canonical agent")
        self.catalog(lambda d: self.record(d, "material3").update(
            primary={"agent": "ui-impl", "mode": "workflow"}))
        self.assert_found("AAT-STRUCT-128", WIRING, "consumption mode 'workflow'")
        self.catalog(lambda d: self.record(d, "mobile-memory").update(
            primary={"workflow": "cron", "mode": "workflow"}))
        self.assert_found("AAT-STRUCT-128", WIRING, "'cron' is not supported")
        self.catalog(lambda d: self.record(d, "material3").update(skill="material-you"))
        self.assert_found("AAT-STRUCT-128", WIRING, "'material-you' is not a canonical skill")

    def test_129_preload_drift_in_either_direction(self):
        self.edit(".claude/agents/wiring-impl.md", "  - navigation\n", "")
        self.assert_found("AAT-STRUCT-129", ".claude/agents/wiring-impl.md",
                          "catalog only: navigation; frontmatter only: none")
        self.edit(".claude/agents/android-code-fixer.md", "  - debugging-and-error-recovery\n",
                  "  - debugging-and-error-recovery\n  - material3\n")
        self.assert_found("AAT-STRUCT-129", ".claude/agents/android-code-fixer.md",
                          "frontmatter only: material3")
        self.edit(".claude/agents/unit-test-writer.md", "  - testing\n",
                  "  - testing\n  - testing\n")
        self.assert_found("AAT-STRUCT-129", ".claude/agents/unit-test-writer.md",
                          "listed twice")

    def test_129_catalog_preload_without_an_agent_file(self):
        os.remove(self.fixture / ".claude/agents/unit-test-writer.md")
        self.assert_found("AAT-STRUCT-129", WIRING, "'unit-test-writer' has preloaded routes")

    def test_129_moving_a_preload_to_a_conditional_route_needs_the_frontmatter_too(self):
        self.catalog(lambda d: self.record(d, "android-cli").update(
            primary={"agent": "mobile-performance-reviewer", "mode": "conditional"}))
        self.assert_found("AAT-STRUCT-129", ".claude/agents/mobile-performance-reviewer.md",
                          "frontmatter only: android-cli")
        self.edit(".claude/agents/mobile-performance-reviewer.md", "  - android-cli\n", "")
        self.assertEqual(self.found(), [])
        # 26.0 KiB less the Android CLI skill is below the warning threshold.
        self.assertNotIn(".claude/agents/mobile-performance-reviewer.md",
                         [p for _, p, _ in self.found("warning")])

    def test_130_prohibited_pack_reference(self):
        self.catalog(lambda d: self.record(d, "glance-canonical-layouts")["secondary"].append(
            {"agent": "ui-impl", "mode": "preloaded"}))
        self.edit(".claude/agents/ui-impl.md", "  - jetpack-compose-performance\n",
                  "  - jetpack-compose-performance\n  - glance-canonical-layouts\n")
        self.assert_found("AAT-STRUCT-130", WIRING, "core agent 'ui-impl' cannot consume")
        self.catalog(lambda d: next(a for a in d["agents"] if a["agent"] == "test-engineer")[
            "recommendedDownstream"].append("device-form-factor-reviewer"))
        self.assert_found("AAT-STRUCT-130", WIRING, "of the optional pack")

    def test_130_a_pack_agent_may_consume_a_core_skill(self):
        self.catalog(lambda d: self.record(d, "material3")["secondary"].append(
            {"agent": "device-form-factor-reviewer", "mode": "conditional"}))
        self.assertEqual(self.found(), [])

    def test_131_counts_utf8_bytes_not_characters(self):
        # 6,390 bytes plus 9,500 two-byte characters: under 24 KiB in
        # characters, over it in bytes.
        self.grow("debugging-and-error-recovery", "\u00e9" * 9500)
        self.assert_found("AAT-STRUCT-131", ".claude/agents/android-code-fixer.md",
                          "bytes of SKILL.md, not tokens", severity="warning")
        self.assertEqual(self.found(), [])

    def test_131_and_132_thresholds(self):
        agent = ".claude/agents/android-code-fixer.md"
        self.grow("debugging-and-error-recovery", "word " * 3600)  # about 23.8 KiB in all
        self.assertNotIn(agent, [p for _, p, _ in self.found("warning")])
        self.grow("debugging-and-error-recovery", "word " * 200)   # about 24.8 KiB
        self.assert_found("AAT-STRUCT-131", agent, severity="warning")
        self.assertEqual(self.found(), [])
        self.grow("debugging-and-error-recovery", "word " * 1700)  # about 33.1 KiB
        self.assert_found("AAT-STRUCT-132", agent, "without an approved exception")
        self.assertNotIn(agent, [p for _, p, _ in self.found("warning")])

    def test_132_approved_exception(self):
        agent = ".claude/agents/android-code-fixer.md"
        self.grow("debugging-and-error-recovery", "word " * 6000)
        self.assert_found("AAT-STRUCT-132", agent)
        self.exception("android-code-fixer", "AAT-STRUCT-132")
        self.assertEqual(self.found(), [])
        # The content is still above the warning threshold.
        self.assert_found("AAT-STRUCT-131", agent, severity="warning")
        # An exception for another rule, or with a missing record, does not help.
        self.catalog(lambda d: d["exceptions"][0].update(rule="AAT-STRUCT-133"))
        self.assert_found("AAT-STRUCT-132", agent)
        self.catalog(lambda d: d["exceptions"][0].update(
            rule="AAT-STRUCT-132", decision="docs/decisions/999-missing.md"))
        self.assert_found("AAT-STRUCT-126", WIRING, "does not exist")
        self.assert_found("AAT-STRUCT-132", agent)

    def test_133_more_than_four_preloads(self):
        agent = ".claude/agents/ui-impl.md"
        # ui-impl already has four, the limit.
        self.assertEqual(self.found(), [])
        self.catalog(lambda d: self.record(d, "material3").update(
            primary={"agent": "ui-impl", "mode": "preloaded"}))
        self.edit(agent, "  - jetpack-compose-performance\n",
                  "  - jetpack-compose-performance\n  - material3\n")
        self.assert_found("AAT-STRUCT-133", agent, "5 permanent preloads; at most 4")
        self.exception("ui-impl", "AAT-STRUCT-133")
        self.assertEqual(self.found(), [])

    def test_rule_rows_are_documented_with_their_severity(self):
        text = (ROOT / "docs" / "validator-rules.md").read_text(encoding="utf-8")
        for rule in self.WIRING_RULES:
            severity = "warning" if rule == "AAT-STRUCT-131" else "error"
            self.assertIn("| %s | %s | toolkit |" % (rule, severity), text)


REVIEWER = ".claude/agents/android-reviewer.md"
PACK_REVIEWER = "packs/pack-specialist-devices/agents/device-form-factor-reviewer.md"


class HandoffRulesCase(FixtureBase):
    """AAT-STRUCT-134 to AAT-STRUCT-136: the ## Handoffs section of every
    canonical agent file and its agreement with the wiring catalog, each
    with a passing and a failing fixture."""

    WIRING_RULES = ["AAT-STRUCT-%d" % n for n in range(126, 137)]
    HANDOFF_RULES = ("AAT-STRUCT-134", "AAT-STRUCT-135", "AAT-STRUCT-136")
    diagnostics = WiringRulesCase.diagnostics
    found = WiringRulesCase.found
    assert_found = WiringRulesCase.assert_found
    catalog = WiringRulesCase.catalog

    def agent(self, data, name):
        return next(a for a in data["agents"] if a["agent"] == name)

    def test_repository_passes(self):
        self.assertEqual([f for f in self.found() if f[0] in self.HANDOFF_RULES], [])

    def test_every_canonical_agent_has_the_section(self):
        agents = sorted((ROOT / ".claude" / "agents").glob("*.md")) + sorted(
            (ROOT / "packs").glob("*/agents/*.md"))
        self.assertEqual(len(agents), 17)
        for path in agents:
            with self.subTest(agent=path.stem):
                _, body = validate_toolkit.split_frontmatter(path.read_text(encoding="utf-8"))
                self.assertEqual(body.count("\n## Handoffs\n"), 1)

    def test_134_missing_section(self):
        text = (self.fixture / REVIEWER).read_text(encoding="utf-8")
        self.write(REVIEWER, text.split("\n## Handoffs\n")[0] + "\n")
        self.assert_found("AAT-STRUCT-134", REVIEWER, "no '## Handoffs' section")

    def test_134_pack_agent_is_checked(self):
        self.edit(PACK_REVIEWER, "\n### Escalation conditions\n", "\n### Escalations\n")
        self.assert_found("AAT-STRUCT-134", PACK_REVIEWER,
                          "subsection '### Escalation conditions' is missing")
        self.assert_found("AAT-STRUCT-134", PACK_REVIEWER,
                          "'### Escalations' is not part of the standard section")

    def test_134_a_fenced_heading_does_not_count(self):
        text = (self.fixture / REVIEWER).read_text(encoding="utf-8")
        head, tail = text.split("\n## Handoffs\n")
        self.write(REVIEWER, head + "\n```markdown\n## Handoffs\n" + tail + "```\n")
        self.assert_found("AAT-STRUCT-134", REVIEWER, "no '## Handoffs' section")
        self.write(REVIEWER, head + "\n## Handoffs\n" + tail.replace(
            "### Escalation conditions\n\n",
            "### Escalation conditions\n\n~~~\n### Required inputs\n## Notes\n~~~\n\n"))
        self.assertEqual([f for f in self.found() if f[0] in self.HANDOFF_RULES], [])

    def test_134_duplicate_order_and_empty(self):
        self.append(REVIEWER, "\n## Handoffs\n\nAgain.\n")
        self.assert_found("AAT-STRUCT-134", REVIEWER, "appears 2 times; keep one")
        text = (ROOT / REVIEWER).read_text(encoding="utf-8")
        head, authority = text.split("\n### Execution authority\n")
        head, escalation = head.split("\n### Escalation conditions\n")
        self.write(REVIEWER, head + "\n### Execution authority\n" + authority.rstrip("\n")
                   + "\n\n### Escalation conditions\n" + escalation)
        self.assert_found("AAT-STRUCT-134", REVIEWER, "out of order")
        self.write(REVIEWER, head + "\n### Escalation conditions\n\n### Execution authority\n"
                   + authority)
        self.assert_found("AAT-STRUCT-134", REVIEWER,
                          "subsection '### Escalation conditions' is empty")

    def test_134_section_ends_at_the_next_level_two_heading(self):
        text = (self.fixture / REVIEWER).read_text(encoding="utf-8")
        head, authority = text.split("\n### Execution authority\n")
        self.write(REVIEWER, head + "\n## Notes\n\n### Execution authority\n" + authority)
        self.assert_found("AAT-STRUCT-134", REVIEWER,
                          "subsection '### Execution authority' is missing")

    def test_134_missing_and_malformed_declarations(self):
        self.edit(REVIEWER, "Output kind: `review-findings`\n", "The kind is review findings.\n")
        self.assert_found("AAT-STRUCT-134", REVIEWER, "has no 'Output kind: ' declaration line")
        self.edit(REVIEWER, "The kind is review findings.\n",
                  "Output kind: `review-findings`\nOutput kind: `review-findings`\n")
        self.assert_found("AAT-STRUCT-134", REVIEWER, "2 'Output kind:' declaration lines")
        self.edit(REVIEWER, "Output kind: `review-findings`\nOutput kind: `review-findings`\n",
                  "Output kind: `review-findings`, `task-plan`\n")
        self.assert_found("AAT-STRUCT-134", REVIEWER, "it takes exactly one")
        self.edit(REVIEWER, "Output kind: `review-findings`, `task-plan`\n",
                  "Output kind: `review-findings`\n")
        for bad in ("Contract types: taskspec, evidence\n",
                    "Contract types: `taskspec`,`evidence`\n",
                    "Contract types:`taskspec`, `evidence`\n",
                    "Contract types: none\n",
                    "Contract types: `taskspec`, `taskspec`\n"):
            with self.subTest(line=bad):
                self.write(REVIEWER, (ROOT / REVIEWER).read_text(encoding="utf-8").replace(
                    "Contract types: `taskspec`, `evidence`\n", bad))
                self.assert_found("AAT-STRUCT-134", REVIEWER, "'Contract types:'")
        self.write(REVIEWER, (ROOT / REVIEWER).read_text(encoding="utf-8").replace(
            "Downstream: `android-security-reviewer`, `mobile-performance-reviewer`\n",
            "Downstream: None\n"))
        self.assert_found("AAT-STRUCT-134", REVIEWER, "or by none")

    def test_135_declarations_disagree_with_the_catalog(self):
        self.catalog(lambda d: self.agent(d, "android-reviewer").update(
            recommendedDownstream=["android-security-reviewer"]))
        self.assert_found("AAT-STRUCT-135", REVIEWER, "'Downstream:' declares "
                          "android-security-reviewer, mobile-performance-reviewer")
        self.edit(REVIEWER, ", `mobile-performance-reviewer`\n", "\n")
        self.assertEqual([f for f in self.found() if f[0] in self.HANDOFF_RULES], [])
        self.catalog(lambda d: self.agent(d, "android-reviewer").update(
            acceptedInputs=["evidence", "taskspec"]))
        self.assert_found("AAT-STRUCT-135", REVIEWER, "'Contract types:' declares taskspec, "
                          "evidence; catalog/agent-wiring.v1.json records evidence, taskspec")
        self.edit(REVIEWER, "Contract types: `taskspec`, `evidence`",
                  "Contract types: `evidence`, `taskspec`")
        self.edit(REVIEWER, "Output kind: `review-findings`", "Output kind: `security-verdict`")
        self.assert_found("AAT-STRUCT-135", REVIEWER, "'Output kind:' declares security-verdict")
        self.assertNotIn("AAT-STRUCT-136", [r for r, _, _ in self.found()])

    def test_135_none_against_a_catalog_recommendation(self):
        agent = ".claude/agents/test-engineer.md"
        self.catalog(lambda d: self.agent(d, "test-engineer").update(
            recommendedDownstream=["android-reviewer"]))
        self.assert_found("AAT-STRUCT-135", agent, "'Downstream:' declares none")

    def test_136_unsupported_values(self):
        cases = (("Contract types: `taskspec`, `evidence`", "Contract types: `run-event`",
                  "'run-event', which is not a supported contract type"),
                 ("Output kind: `review-findings`", "Output kind: `essay`",
                  "'essay', which is not a supported output kind"),
                 ("Downstream: `android-security-reviewer`, `mobile-performance-reviewer`",
                  "Downstream: `theme-wizard`", "'theme-wizard', which is not a canonical agent"),
                 ("Downstream: `android-security-reviewer`, `mobile-performance-reviewer`",
                  "Downstream: `android-reviewer`", "other than 'android-reviewer'"),
                 ("Authority: `read-only`", "Authority: `write`",
                  "'write', which is not a supported authority"),
                 ("Contract types: `taskspec`, `evidence`", "Contract types: `Task Spec!`",
                  "a value that is not a name"))
        original = (ROOT / REVIEWER).read_text(encoding="utf-8")
        for old, new, text in cases:
            with self.subTest(line=new):
                self.write(REVIEWER, original.replace(old + "\n", new + "\n"))
                self.assert_found("AAT-STRUCT-136", REVIEWER, text)
                # An unsupported value is reported once, not also as drift.
                self.assertNotIn(("AAT-STRUCT-135", REVIEWER),
                                 [(r, p) for r, p, _ in self.found()])

    def test_136_is_checked_when_the_catalog_is_invalid(self):
        self.catalog(lambda d: d.update(schema_version=2))
        self.edit(REVIEWER, "Authority: `read-only`", "Authority: `integrate`")
        self.assert_found("AAT-STRUCT-136", REVIEWER, "'integrate'")
        self.assertNotIn("AAT-STRUCT-135", [r for r, _, _ in self.found()])

    def test_a_recommendation_cycle_is_allowed(self):
        # A coordinator-controlled repair cycle: the reviewer recommends the
        # fixer, which recommends the reviewer. Recommendations are not task
        # dependencies, so the cycle is valid; contracts.check_graph still
        # rejects a cyclic task plan (scripts/test_contracts.py).
        self.catalog(lambda d: self.agent(d, "android-reviewer")[
            "recommendedDownstream"].append("android-code-fixer"))
        self.edit(REVIEWER, "`mobile-performance-reviewer`\n",
                  "`mobile-performance-reviewer`, `android-code-fixer`\n")
        self.assertEqual(self.found(), [])

    def test_handoff_rule_rows_are_documented(self):
        text = (ROOT / "docs" / "validator-rules.md").read_text(encoding="utf-8")
        for rule in self.HANDOFF_RULES:
            self.assertIn("| %s | error | toolkit |" % rule, text)


if __name__ == "__main__":
    unittest.main(verbosity=2)
