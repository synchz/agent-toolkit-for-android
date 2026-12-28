#!/usr/bin/env python3
"""Tests for aat.py.

Usage:
    python scripts/test_aat.py

Each test works on a temporary copy of the toolkit. `claude` is always a stub
or absent. No network. Standard library only.
"""

import argparse
import contextlib
import hashlib
import io
import json
import os
import re
import shlex
import shutil
import socket
import subprocess
import sys
import types
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import check_claude_code  # noqa: E402
import inspect_project  # noqa: E402
import validate_toolkit  # noqa: E402
from test_validate_toolkit import (  # noqa: E402
    FixtureBase, HAS_GIT, git_env, scrubbed_git_environ)

TESTED = check_claude_code.TESTED_VERSIONS[0]
UNTESTED = "0.0.1"
COMMANDS = ("validate", "doctor", "inspect", "detect")
RUN_COMMANDS = ("run", "status", "pause", "resume", "cancel")
WORKFLOW_COMMANDS = ("verify", "gate", "work", "review", "refine", "schedule", "bindings",
                     "evaluate", "device-matrix", "boundaries")
INVENTORY_COMMANDS = ("inventory",)
ORCHESTRATION_COMMANDS = ("orchestrate", "orchestrate-status", "orchestrate-pause",
                          "orchestrate-resume", "orchestrate-cancel", "orchestrate-approve",
                          "baseline-compare", "export-run")
DISCOVERY_COMMANDS = ("start", "help", "find", "show", "agents", "skills",
                      "discovery-benchmark")
UI_COMMANDS = ("ui", "ui-test", "visual-diff")
SPECIALIST_COMMANDS = ("packs", "perf-record", "perf-compare", "workflow-plan", "pattern",
                       "fast-path")
VIBE_COMMANDS = ("vibe",)
ONBOARDING_COMMANDS = ("init",)
STUDIO_COMMANDS = ("studio-config",)
ASSURANCE_COMMANDS = ("security-audit", "reliability-drills", "eval-scorecard",
                      "release-readiness", "onboarding-benchmark")
SHORTCUT_COMMANDS = ("build", "feature", "fix", "check")
FORMATS = ("text", "json")
CLI_DOC = ROOT / "docs" / "cli.md"


def snapshot(top):
    """{path: (mode, size, sha256)} of everything under top."""
    found = {}
    for current, dirs, files in os.walk(str(top)):
        for name in dirs + files:
            path = Path(current, name)
            info = path.lstat()
            digest = size = None
            if path.is_file() and not path.is_symlink():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
                size = info.st_size
            found[str(path)] = (info.st_mode, size, digest)
    return found


def parsers():
    """{command: parser}, with "" for the top level."""
    top = aat.build_parser()
    found = {"": top}
    for action in top._actions:
        if isinstance(action, argparse._SubParsersAction):
            found.update(action.choices)
    return found


def options(parser):
    return [o for action in parser._actions for o in action.option_strings]


class CliBase(FixtureBase):
    def setUp(self):
        super().setUp()
        self.tmp = Path(self._tmp.name)

    def env(self, path=None):
        """Environment without git redirection, bytecode settings or plugin
        session markers, so doctor behaves as it does outside a session."""
        env = {k: v for k, v in git_env().items()
               if not k.startswith("PYTHON") and k not in aat.SESSION_MARKERS}
        if path is not None:
            env["PATH"] = str(path)
        return env

    def empty_path(self):
        path = self.tmp / "empty-bin"
        path.mkdir(exist_ok=True)
        return path

    def stub(self, body=None, version=TESTED):
        """A PATH directory holding only a `claude` stub."""
        if os.name != "posix":
            self.skipTest("the stub is a shell script")
        path = self.tmp / "stub-bin"
        path.mkdir(exist_ok=True)
        claude = path / "claude"
        claude.write_text("#!/bin/sh\n%s\n" % (
            body or "echo '%s (Claude Code)'" % version), encoding="utf-8")
        claude.chmod(0o755)
        return path

    def aat(self, *args, env=None, script=None, **kwargs):
        return subprocess.run(
            [sys.executable, str(script or SCRIPTS / "aat.py")] + [str(a) for a in args],
            capture_output=True, env=self.env() if env is None else env, **kwargs)

    def direct(self, root, fmt, env=None):
        return subprocess.run(
            [sys.executable, str(SCRIPTS / "validate_toolkit.py"),
             "--root", str(root), "--format", fmt],
            capture_output=True, env=self.env() if env is None else env)

    def in_process(self, *args, path=None):
        """(code, stdout, stderr) of aat.main in this process."""
        out, err = io.StringIO(), io.StringIO()
        with scrubbed_git_environ(), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            for name in aat.SESSION_MARKERS:
                os.environ.pop(name, None)
            if path is not None:
                os.environ["PATH"] = str(path)
            try:
                code = aat.main([str(a) for a in args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def doctor(self, path, root=None):
        """(code, {id: check}, document) of doctor --format json in process."""
        code, out, err = self.in_process(
            "doctor", "--root", root or self.fixture, "--format", "json", path=path)
        self.assertEqual(err, "")
        document = json.loads(out)
        return code, {c["id"]: c for c in document["checks"]}, document

    def assert_refused(self, done, *private):
        """Exit 2, nothing on stdout, one stderr line with nothing private."""
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stdout, b"")
        err = os.fsdecode(done.stderr)
        self.assertEqual(len(err.splitlines()), 1, err)
        self.assertTrue(err.startswith("aat: "), err)
        for text in ("Traceback", str(self.tmp)) + private:
            self.assertNotIn(text, err)

    def assert_same_as_direct(self, root, code, env=None):
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                done = self.aat("validate", "--root", root, "--format", fmt, env=env)
                direct = self.direct(root, fmt, env=env)
                self.assertEqual(done.returncode, code, done.stdout + done.stderr)
                self.assertEqual(direct.returncode, code)
                self.assertEqual(done.stdout, direct.stdout)
                self.assertEqual(done.stderr, b"")


class VersionAndHelpCase(CliBase):
    def version(self):
        return self.aat("--version", script=self.fixture / "scripts" / "aat.py")

    def assert_version(self, expected):
        done = self.version()
        self.assertEqual((done.returncode, done.stdout, done.stderr),
                         (0, ("aat %s" % expected).encode() + os.linesep.encode(), b""))

    def test_version_is_the_manifest_version(self):
        manifest = json.loads((self.fixture / ".claude-plugin/plugin.json")
                              .read_text(encoding="utf-8"))
        self.assert_version(manifest["version"])

    def test_unusable_version_is_unknown(self):
        for name, text in {
                "missing": "{}", "number": '{"version": 1}',
                "null": '{"version": null}', "empty": '{"version": ""}',
                "two lines": '{"version": "1\\n2"}',
                "escape": '{"version": "\\u001b[31m1"}',
                "surrogate": '{"version": "\\ud800"}',
                "not an object": "[]", "malformed": "{", "deep": "[" * 200000,
                "constant": '{"version": "1", "x": NaN}',
                "infinity": '{"version": "1", "x": -Infinity}'}.items():
            with self.subTest(name):
                self.write(".claude-plugin/plugin.json", text)
                self.assert_version("unknown")
        (self.fixture / ".claude-plugin/plugin.json").write_bytes(b"\xff\xfe")
        self.assert_version("unknown")
        (self.fixture / ".claude-plugin/plugin.json").unlink()
        self.assert_version("unknown")

    def test_long_version_is_one_line(self):
        long = "1.0.0-" + "a " * 200 + "b"
        self.write(".claude-plugin/plugin.json", json.dumps({"version": long}))
        self.assert_version(long)

    def test_help_lists_every_option(self):
        found = parsers()
        every = set().union(*(options(p) for p in found.values()))
        for command, parser in found.items():
            with self.subTest(command):
                done = self.aat(*([command] if command else []), "--help")
                self.assertEqual((done.returncode, done.stderr), (0, b""))
                for option in every if not command else options(parser):
                    self.assertIn(option, done.stdout.decode())
        self.assertEqual(set(found), {""} | set(COMMANDS) | set(RUN_COMMANDS)
                         | set(WORKFLOW_COMMANDS) | set(INVENTORY_COMMANDS)
                         | set(DISCOVERY_COMMANDS) | set(ORCHESTRATION_COMMANDS)
                         | set(UI_COMMANDS) | set(SPECIALIST_COMMANDS)
                         | set(ASSURANCE_COMMANDS) | set(VIBE_COMMANDS)
                         | set(ONBOARDING_COMMANDS) | set(STUDIO_COMMANDS)
                         | set(SHORTCUT_COMMANDS))

    def test_inspect_help_says_the_root_is_the_project_directory(self):
        done = self.aat("inspect", "--help")
        text = " ".join(done.stdout.decode().split())
        self.assertIn("project directory to inspect", text)
        self.assertNotIn("workspace root directory", text)
        for command in ("validate", "doctor"):
            text = " ".join(self.aat(command, "--help").stdout.decode().split())
            self.assertIn("workspace root directory", text)


class UsageCase(CliBase):
    def test_usage_errors(self):
        private = str(self.outside("private-name"))
        root = ["--root", str(self.fixture)]
        cases = [[], [private], ["--" + private], ["--version=" + private]]
        for command in COMMANDS:
            cases += [[command], [command, "--root"],
                      [command] + root + [private],
                      [command] + root + ["--bogus=" + private],
                      [command] + root + ["--format", private],
                      [command] + root + ["--format", "JSON"],
                      [command] + root + ["--form", "json"],
                      [command] + root + ["x\ny"]]
        for args in cases:
            with self.subTest(args=args):
                self.assert_refused(self.aat(*args), "private-name")

    def test_usage_messages_are_specific(self):
        root = ["--root", self.fixture]
        for args, text in (
                (["validate"], "required: --root"), (["bogus"], "unknown command"),
                (["doctor", "--root"], "argument --root: expected one argument"),
                (["doctor"] + root + ["--format", "xml"], "invalid --format value"),
                (["doctor"] + root + ["--bogus"], "unknown option")):
            with self.subTest(args=args):
                self.assertIn(text, self.in_process(*args)[2])


class RootCase(CliBase):
    def assert_bad_root(self, root, text):
        for command in COMMANDS:
            with self.subTest(command=command, root=str(root)):
                done = self.aat(command, "--root=" + str(root))
                self.assert_refused(done)
                self.assertIn(text, done.stderr.decode())

    def test_bad_roots(self):
        regular = self.outside("file")
        regular.write_text("x", encoding="utf-8")
        self.assert_bad_root(self.tmp / "absent", "does not exist")
        self.assert_bad_root("", "does not exist")
        self.assert_bad_root(regular, "not a directory")
        self.assert_bad_root(regular / "below", "not a directory")

    def test_root_with_a_nul_is_refused(self):
        for command in COMMANDS:
            code, out, err = self.in_process(command, "--root", "a\0b")
            self.assertEqual((code, out), (2, ""))
            self.assertIn("root cannot be read", err)

    def test_unreadable_root(self):
        closed = self.tmp / "closed"
        closed.mkdir()
        closed.chmod(0)
        try:
            if os.access(closed, os.R_OK):
                self.skipTest("file permissions are not enforced here")
            self.assert_bad_root(closed, "cannot be read")
        finally:
            closed.chmod(0o700)  # before tearDown, which runs before cleanups

    def test_linked_root_is_the_target(self):
        link = self.tmp / "link"
        self.symlink("../link", self.fixture)
        stub = self.env(self.stub())
        for fmt in FORMATS:
            for command in COMMANDS:
                with self.subTest(command=command, format=fmt):
                    linked, target = [
                        self.aat(command, "--root", root, "--format", fmt, env=stub)
                        for root in (link, self.fixture)]
                    self.assertEqual(linked.returncode, 0, linked.stdout)
                    self.assertEqual(linked.stdout, target.stdout)
        self.append("docs/architecture.md", "\n[x](no-such-file.md)\n")
        self.assert_same_as_direct(link, 1)

    def test_bad_links(self):
        regular = self.outside("file")
        regular.write_text("x", encoding="utf-8")
        self.symlink("../dangling", self.tmp / "absent")
        self.symlink("../loop", self.tmp / "loop")
        self.symlink("../to-file", regular)
        self.assert_bad_root(self.tmp / "dangling", "does not exist")
        self.assert_bad_root(self.tmp / "loop", "cannot be read")
        self.assert_bad_root(self.tmp / "to-file", "not a directory")

    def test_root_with_spaces_or_a_leading_dash(self):
        spaced = self.tmp / "with some spaces" / "tool kit"
        shutil.copytree(self.fixture, spaced)
        shutil.copytree(self.fixture, self.tmp / "-dash")
        self.assert_same_as_direct(spaced, 0)
        env = self.env(self.stub())
        plain = self.aat("doctor", "--root", self.fixture, env=env)
        for root in (spaced, "-dash"):
            done = self.aat("doctor", "--root=" + str(root), env=env, cwd=self.tmp)
            self.assertEqual((done.returncode, done.stdout, done.stderr),
                             (0, plain.stdout, b""))
        done = self.aat("validate", "--root=-dash", cwd=self.tmp)
        self.assertEqual((done.returncode, done.stderr), (0, b""), done.stdout)


class ValidateCase(CliBase):
    def test_valid_tree(self):
        self.assert_same_as_direct(self.fixture, 0)

    def test_invalid_tree(self):
        (self.fixture / ".claude-plugin/plugin.json").unlink()
        self.append("docs/architecture.md", "\n[x](no-such-file.md)\n")
        self.assert_same_as_direct(self.fixture, 1)
        found = json.loads(self.aat("validate", "--root", self.fixture,
                                    "--format", "json").stdout)
        self.assertIn("AAT-STRUCT-080", [d["ruleId"] for d in found["diagnostics"]])

    def test_default_format_is_text(self):
        self.assertEqual(self.aat("validate", "--root", self.fixture).stdout,
                         self.direct(self.fixture, "text").stdout)

    def test_claude_is_not_needed(self):
        env = self.env(self.empty_path())
        self.assert_same_as_direct(self.fixture, 0, env=env)
        for fmt in FORMATS:
            self.assertEqual(
                self.aat("validate", "--root", self.fixture, "--format", fmt, env=env).stdout,
                self.aat("validate", "--root", self.fixture, "--format", fmt).stdout)
        done = self.aat("doctor", "--root", self.fixture, env=env)
        self.assertEqual(done.returncode, 3)
        self.assertIn(b"claude MISSING ", done.stdout)


class DoctorCase(CliBase):
    def test_document(self):
        code, checks, document = self.doctor(self.stub())
        self.assertEqual(set(document), {"schemaVersion", "tool", "ok", "checks"})
        self.assertIs(type(document["schemaVersion"]), int)
        self.assertEqual((document["schemaVersion"], document["tool"]), (1, "aat doctor"))
        self.assertIs(document["ok"], True)
        self.assertEqual([(c["id"], c["required"]) for c in document["checks"]],
                         [("python", True), ("platform", False), ("root", True),
                          ("git", False), ("android-sdk", False),
                          ("java", False), ("claude", True)])
        for check in document["checks"]:
            self.assertEqual(set(check), {"id", "required", "status", "detail"})
            self.assertIs(type(check["required"]), bool)
            self.assertIsInstance(check["detail"], str)
            self.assertIn(check["status"], aat.STATUSES)
        self.assertEqual(code, 0)

    def test_text_lines(self):
        code, out, err = self.in_process("doctor", "--root", self.fixture, path=self.stub())
        lines = out.splitlines()
        self.assertEqual((code, err, len(lines)), (0, "", 8))
        for line, name in zip(lines, ("python", "platform", "root", "git", "android-sdk",
                                      "java", "claude")):
            self.assertRegex(line, r"^%s (%s) .+ \((not )?required\)$"
                             % (name, "|".join(aat.STATUSES)))
        self.assertTrue(lines[-1].startswith("summary: 0 required"))

    def assert_claude(self, path, status, code):
        got, checks, document = self.doctor(path)
        self.assertEqual((got, checks["claude"]["status"], document["ok"]),
                         (code, status, code == 0))
        self.assertNotIn(str(self.tmp), json.dumps(document))
        return checks["claude"]["detail"]

    def test_claude_missing(self):
        self.assert_claude(self.empty_path(), "MISSING", 3)

    def test_claude_versions(self):
        self.assertIn(TESTED, self.assert_claude(self.stub(), "OK", 0))
        self.assertNotIn(UNTESTED, check_claude_code.TESTED_VERSIONS)
        for version in (UNTESTED, TESTED + "-beta.1"):
            self.assertIn(version, self.assert_claude(
                self.stub(version=version), "UNVERIFIED", 0))

    def test_claude_unreadable_version_is_unknown(self):
        for body in ("echo '%s'; exit 1" % TESTED, "echo 'Marker7Q v1'", ":",
                     "echo '%s' >&2" % TESTED, r"printf '\377\376'",
                     r"printf '1.2.\331\243\n'"):  # a non-ASCII digit
            with self.subTest(body):
                detail = self.assert_claude(self.stub(body), "UNKNOWN", 3)
                self.assertNotIn("Marker7Q", detail)

    def test_claude_probe_failures_are_unknown(self):
        path = self.stub()
        for failure in (subprocess.TimeoutExpired(["Marker7Q"], 1),
                        PermissionError(13, "Marker7Q"),
                        UnicodeDecodeError("utf-8", b"\xff", 0, 1, "Marker7Q"),
                        ValueError("Marker7Q")):
            with self.subTest(failure=type(failure).__name__), \
                    mock.patch.object(subprocess, "run", side_effect=failure):
                self.assertNotIn("Marker7Q", self.assert_claude(path, "UNKNOWN", 3))

    def test_python_below_the_minimum(self):
        path = self.stub()
        for version, status, code in (((3, 10, 9), "UNSUPPORTED", 3),
                                      ((3, 11, 0), "OK", 0)):
            with mock.patch.object(sys, "version_info", version + ("final", 0)):
                parts = aat._python_check()
            with mock.patch.object(aat, "_python_check", return_value=parts):
                got, checks, _ = self.doctor(path)
            self.assertEqual((got, checks["python"]["status"]), (code, status))

    def test_platforms(self):
        path = self.stub()
        for system, status in (("Linux", "OK"), ("Darwin", "OK"),
                               ("Windows", "UNVERIFIED"), ("", "UNVERIFIED")):
            with mock.patch.object(aat.platform, "system", return_value=system):
                code, checks, _ = self.doctor(path)
            self.assertEqual((code, checks["platform"]["status"]), (0, status))

    def test_android_sdk_is_reported_not_required(self):
        path = self.stub()
        clean = {k: v for k, v in os.environ.items()
                 if k not in ("ANDROID_HOME", "ANDROID_SDK_ROOT")}
        with mock.patch.dict(os.environ, clean, clear=True):
            code, checks, document = self.doctor(path)
            self.assertEqual((code, checks["android-sdk"]["status"], document["ok"]),
                             (0, "MISSING", True))
        for value, status in ((str(self.tmp), "OK"), (str(self.tmp / "absent"), "MISSING")):
            with mock.patch.dict(os.environ, dict(clean, ANDROID_HOME=value), clear=True):
                code, checks, document = self.doctor(path)
            self.assertEqual((code, checks["android-sdk"]["status"]), (0, status))
            self.assertNotIn(str(self.tmp), json.dumps(document))

    def doctor_env(self, path, **extra):
        """A subprocess environment for doctor with PATH, no Android SDK or
        JAVA_HOME variable and no session marker, plus extra."""
        env = {k: v for k, v in self.env(path).items()
               if k not in ("ANDROID_HOME", "ANDROID_SDK_ROOT", "JAVA_HOME")}
        env.update(extra)
        return env

    def doctor_json(self, env, root=None):
        done = self.aat("doctor", "--root", root or self.fixture, "--tools",
                        "--format", "json", env=env)
        self.assertEqual(done.stderr, b"")
        document = json.loads(done.stdout)
        self.assertNotIn(str(self.tmp), done.stdout.decode("ascii"))
        return done.returncode, {c["id"]: c for c in document["checks"]}, document

    def test_host_cli_missing_inside_a_plugin_session_is_unverified(self):
        # Issue #103: inside a plugin session the host CLI binary may be off
        # the tool shell PATH; doctor must not fail the gate for it.
        for marker in ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT"):
            with self.subTest(marker=marker):
                env = self.doctor_env(self.empty_path(), **{marker: "1"})
                code, checks, document = self.doctor_json(env)
                self.assertEqual((code, document["ok"]), (0, True))
                self.assertEqual((checks["claude"]["status"], checks["claude"]["required"]),
                                 ("UNVERIFIED", True))
                self.assertIn("plugin session", checks["claude"]["detail"])
                done = self.aat("doctor", "--root", self.fixture, "--tools",
                                "--format", "text", env=env)
                self.assertEqual(done.returncode, 0, done.stdout)
                self.assertIn(b"\nclaude UNVERIFIED not found on the tool shell PATH",
                              done.stdout)

    def test_host_cli_missing_outside_a_plugin_session_still_fails(self):
        for env in (self.doctor_env(self.empty_path()),
                    self.doctor_env(self.empty_path(), CLAUDECODE="")):
            code, checks, document = self.doctor_json(env)
            self.assertEqual((code, document["ok"], checks["claude"]["status"]),
                             (3, False, "MISSING"))
            done = self.aat("doctor", "--root", self.fixture, "--tools", env=env)
            self.assertEqual(done.returncode, 3)
            self.assertIn(b"\nclaude MISSING not found on PATH", done.stdout)

    def test_java_home_that_does_not_exist_is_missing(self):
        # Issue #103: java was OK and jdk UNKNOWN for a JAVA_HOME that does
        # not exist, with its bin directory on PATH.
        home = self.tmp / "no-such-jdk"
        path = os.pathsep.join([str(self.stub()), str(home / "bin")])
        code, checks, _ = self.doctor_json(self.doctor_env(path, JAVA_HOME=str(home)))
        self.assertEqual(code, 0)
        for name in ("java", "jdk"):
            self.assertEqual(checks[name]["status"], "MISSING", checks[name])
            self.assertIn("the configured JAVA_HOME names a directory that does not exist",
                          checks[name]["detail"])
        done = self.aat("doctor", "--root", self.fixture, "--tools",
                        env=self.doctor_env(path, JAVA_HOME=str(home)))
        self.assertNotIn(b"java OK", done.stdout)
        self.assertIn(b"\njava MISSING the configured JAVA_HOME", done.stdout)

    def test_existing_java_home_is_ok(self):
        home = self.tmp / "jdk"
        (home / "bin").mkdir(parents=True)
        (home / "bin" / "java").write_text("", encoding="utf-8")
        (home / "release").write_text('JAVA_VERSION="17.0.2"\n', encoding="utf-8")
        checks = self.doctor_json(self.doctor_env(self.stub(), JAVA_HOME=str(home)))[1]
        self.assertEqual((checks["java"]["status"], checks["jdk"]["status"]), ("OK", "OK"))
        self.assertEqual(checks["java"]["detail"], "java found in JAVA_HOME")
        (home / "bin" / "java").rename(home / "bin" / "java.exe")
        checks = self.doctor_json(self.doctor_env(self.stub(), JAVA_HOME=str(home)))[1]
        self.assertEqual(checks["java"]["status"], "OK")

    def test_java_home_without_a_java_executable_is_missing(self):
        empty = self.tmp / "empty-jdk"
        empty.mkdir()
        code, checks, _ = self.doctor_json(self.doctor_env(self.stub(), JAVA_HOME=str(empty)))
        self.assertEqual(code, 0)
        self.assertEqual(checks["java"]["status"], "MISSING")
        self.assertIn("the configured JAVA_HOME has no bin/java or bin/java.exe",
                      checks["java"]["detail"])

    def sdk(self, name):
        """An Android SDK directory with adb and emulator."""
        sdk = self.tmp / name
        for folder, tool in (("platform-tools", "adb"), ("emulator", "emulator")):
            (sdk / folder).mkdir(parents=True)
            (sdk / folder / tool).write_text("", encoding="utf-8")
        return sdk

    def project(self, properties):
        root = self.tmp / "app"
        root.mkdir(exist_ok=True)
        (root / "local.properties").write_text(properties, encoding="utf-8")
        return root

    def test_sdk_dir_in_local_properties_is_used_without_variables(self):
        # Issue #103: android-sdk, adb and emulator were MISSING although
        # local.properties named a valid sdk.dir.
        sdk = self.sdk("sdk: dir")
        # As Android Studio writes it: ":" escaped, and here a space as \u0020
        # and a continued line too.
        escaped = str(sdk).replace(":", "\\:").replace(" ", "\\u0020")
        middle = len(escaped) // 2
        root = self.project("# Location of the SDK\nsdk.dir=%s\\\n    %s\n"
                            % (escaped[:middle], escaped[middle:]))
        code, checks, _ = self.doctor_json(self.doctor_env(self.stub()), root=root)
        self.assertEqual(code, 0)
        self.assertEqual(checks["android-sdk"],
                         {"id": "android-sdk", "required": False, "status": "OK",
                          "detail": "directory named by sdk.dir in local.properties exists"})
        for name in ("adb", "emulator"):
            self.assertEqual(checks[name]["status"], "OK")
            self.assertIn("in the Android SDK named by sdk.dir in local.properties",
                          checks[name]["detail"])

    def test_variables_win_over_sdk_dir_and_a_bad_sdk_dir_is_reported(self):
        root = self.project("sdk.dir=%s\n" % self.sdk("from-file"))
        env = self.doctor_env(self.stub(), ANDROID_HOME=str(self.sdk("from-variable")))
        checks = self.doctor_json(env, root=root)[1]
        self.assertEqual(checks["android-sdk"]["detail"],
                         "directory named by ANDROID_HOME exists")
        root = self.project("sdk.dir=%s\n" % (self.tmp / "absent"))
        checks = self.doctor_json(self.doctor_env(self.stub()), root=root)[1]
        self.assertEqual(checks["android-sdk"]["status"], "MISSING")
        self.assertIn("sdk.dir in local.properties names a directory that does not exist",
                      checks["android-sdk"]["detail"])
        for name in ("adb", "emulator"):
            self.assertEqual(checks[name]["status"], "MISSING")

    def test_properties_values_are_unescaped_as_java_does(self):
        for text, value in (
                ("sdk.dir=C\\:\\\\Users\\\\me\\\\Sdk\n", "C:\\Users\\me\\Sdk"),
                ("  sdk.dir : /opt/sdk\n", "/opt/sdk"),
                ("sdk.dir /opt/a\\\n   b\n", "/opt/ab"),
                ("sdk.dir=/x\\u0041\n", "/xA"),
                ("# sdk.dir=/no\n! sdk.dir=/no\n", None),
                ("sdk.dirx=/no\n", None),
                ("sdk.dir=/first\nsdk.dir=/last\n", "/last")):
            with self.subTest(text=text):
                self.assertEqual(aat._properties_value(text, "sdk.dir"), value)

    def test_properties_lines_end_only_at_cr_lf_and_crlf(self):
        # Form feed, vertical tab and Unicode separators are not line ends.
        for sep in ("\f", "\v", "\x1c", "\x85", "\u2028", "\u2029"):
            with self.subTest(sep=ascii(sep)):
                self.assertEqual(aat._properties_value("sdk.dir=/a%sb\n" % sep, "sdk.dir"),
                                 "/a%sb" % sep)
        for end in ("\r", "\n", "\r\n"):
            with self.subTest(end=ascii(end)):
                self.assertEqual(aat._properties_value(
                    "sdk.dir=/a%sother=/b%s" % (end, end), "sdk.dir"), "/a")

    def test_properties_keys_are_unescaped_before_comparing(self):
        for text in ("\\u0073dk.dir=/opt/sdk\n", "sdk\\.dir=/opt/sdk\n",
                     "sdk.\\u0064ir : /opt/sdk\n"):
            with self.subTest(text=text):
                self.assertEqual(aat._properties_value(text, "sdk.dir"), "/opt/sdk")
        self.assertEqual(aat._properties_value("sdk\\ dir=/x\n", "sdk dir"), "/x")
        self.assertIsNone(aat._properties_value("\\u0073dk.dirx=/opt\n", "sdk.dir"))

    def test_malformed_unicode_escapes_are_rejected(self):
        for text in ("sdk.dir=C:\\u12/sdk\n", "sdk.dir=/a\\u\n", "sdk.dir=/a\\uXYZW\n",
                     "\\u00zzkey=1\nsdk.dir=/opt\n"):
            with self.subTest(text=text):
                with self.assertRaises(ValueError):
                    aat._properties_value(text, "sdk.dir")
        root = self.project("sdk.dir=C:\\u12/sdk\n")
        code, checks, _ = self.doctor_json(self.doctor_env(self.stub()), root=root)
        self.assertEqual(code, 0)
        self.assertEqual(checks["android-sdk"]["status"], "MISSING")
        self.assertIn("sdk.dir in local.properties cannot be read: malformed \\uxxxx escape",
                      checks["android-sdk"]["detail"])

    def test_escaped_surrogate_pairs_are_combined(self):
        self.assertEqual(aat._properties_value("sdk.dir=/a\\uD83D\\uDE00b\n", "sdk.dir"),
                         "/a\U0001F600b")
        sdk = self.sdk("sdk-\U0001F600")
        escaped = str(sdk).replace("\U0001F600", "\\uD83D\\uDE00")
        checks = self.doctor_json(self.doctor_env(self.stub()),
                                  root=self.project("sdk.dir=%s\n" % escaped))[1]
        self.assertEqual(checks["android-sdk"]["status"], "OK", checks["android-sdk"])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "needs POSIX permissions and a non-root user")
    def test_inaccessible_directories_fail_the_check_without_aborting(self):
        locked = self.tmp / "locked"
        (locked / "inner").mkdir(parents=True)
        target = locked / "inner"
        root = self.project("sdk.dir=%s\n" % target)
        env = self.doctor_env(self.stub(), JAVA_HOME=str(target))
        locked.chmod(0)
        try:
            code, checks, _ = self.doctor_json(env, root=root)
        finally:
            locked.chmod(0o700)
        self.assertEqual(code, 0)
        for name in ("java", "jdk"):
            self.assertEqual(checks[name]["status"], "MISSING")
            self.assertIn("the configured JAVA_HOME names a directory that cannot be accessed",
                          checks[name]["detail"])
        self.assertEqual(checks["android-sdk"]["status"], "MISSING")
        self.assertIn("sdk.dir in local.properties names a directory that cannot be accessed",
                      checks["android-sdk"]["detail"])

    @unittest.skipIf(os.name == "nt" or (hasattr(os, "geteuid") and os.geteuid() == 0),
                     "needs POSIX permissions and a non-root user")
    def test_inaccessible_sdk_tool_directories_do_not_abort_doctor(self):
        sdk = self.sdk("locked-tools")
        root = self.project("sdk.dir=%s\n" % sdk)
        folders = [sdk / "platform-tools", sdk / "emulator"]
        for folder in folders:
            folder.chmod(0)
        try:
            code, checks, document = self.doctor_json(self.doctor_env(self.stub()), root=root)
            # With the tools on PATH, the PATH fallback still finds them.
            path = os.pathsep.join([str(self.stub()), str(self.tmp / "path-tools")])
            (self.tmp / "path-tools").mkdir()
            for name in ("adb", "emulator"):
                tool = self.tmp / "path-tools" / name
                tool.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
                tool.chmod(0o755)
            fallback = self.doctor_json(self.doctor_env(path), root=root)[1]
        finally:
            for folder in folders:
                folder.chmod(0o700)
        self.assertEqual(code, 0)
        self.assertEqual(list(checks), ["python", "platform", "root", "git", "android-sdk",
                                        "java", "claude", "os", "git-version", "jdk",
                                        "adb", "emulator"])
        self.assertIs(document["ok"], True)
        self.assertEqual(checks["android-sdk"]["status"], "OK")
        for name, folder in (("adb", "platform-tools"), ("emulator", "emulator")):
            self.assertEqual(checks[name]["status"], "MISSING", checks[name])
            self.assertIn("the %s directory of the Android SDK named by sdk.dir in "
                          "local.properties cannot be accessed" % folder,
                          checks[name]["detail"])
            self.assertEqual(fallback[name]["status"], "OK", fallback[name])
            self.assertIn("on PATH", fallback[name]["detail"])

    def test_an_invalid_sdk_variable_does_not_hide_a_valid_one(self):
        env = self.doctor_env(self.stub(), ANDROID_HOME=str(self.tmp / "deleted"),
                              ANDROID_SDK_ROOT=str(self.sdk("from-root")))
        checks = self.doctor_json(env)[1]
        self.assertEqual(checks["android-sdk"]["detail"],
                         "directory named by ANDROID_SDK_ROOT exists")
        for name in ("adb", "emulator"):
            self.assertIn("named by ANDROID_SDK_ROOT", checks[name]["detail"])
        env = self.doctor_env(self.stub(), ANDROID_HOME=str(self.tmp / "deleted"),
                              ANDROID_SDK_ROOT=str(self.tmp / "gone"))
        root = self.project("sdk.dir=%s\n" % self.sdk("from-file"))
        checks = self.doctor_json(env, root=root)[1]
        self.assertEqual(checks["android-sdk"]["detail"],
                         "directory named by sdk.dir in local.properties exists")
        checks = self.doctor_json(env)[1]
        self.assertEqual(checks["android-sdk"]["status"], "MISSING")
        for name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
            self.assertIn("%s names a directory that does not exist" % name,
                          checks["android-sdk"]["detail"])

    def test_git_is_informational(self):
        path = self.stub()
        code, checks, _ = self.doctor(path)
        self.assertEqual((code, checks["git"]["status"]), (0, "MISSING"))
        git = path / "git"
        git.write_text("#!/bin/sh\nexit 1\n", encoding="utf-8")
        git.chmod(0o755)
        self.assertEqual(self.doctor(path)[1]["git"]["status"], "OK")


class OutputCase(CliBase):
    def test_output_is_one_plain_stable_document(self):
        env = self.env(self.stub())
        for command in COMMANDS:
            for fmt in FORMATS:
                with self.subTest(command=command, format=fmt):
                    first, second = [
                        self.aat(command, "--root", self.fixture, "--format", fmt, env=env)
                        for _ in range(2)]
                    self.assertEqual((first.returncode, first.stderr), (0, b""))
                    self.assertEqual(first.stdout, second.stdout)
                    self.assertNotIn(b"\x1b", first.stdout)
                    if fmt == "json":
                        text = first.stdout.decode("ascii")
                        self.assertIsInstance(json.loads(text), dict)
                        self.assertTrue(text.startswith("{") and text.rstrip("\r\n").endswith("}"))

    @unittest.skipUnless(os.path.exists("/dev/full"), "no /dev/full here")
    def test_unwritable_stdout_exits_3(self):
        for args in (["--version"], ["--help"], ["validate", "--root", self.fixture],
                     ["doctor", "--root", self.fixture],
                     ["inspect", "--root", self.fixture, "--format", "json"]):
            with self.subTest(args=args), open("/dev/full", "wb") as full:
                done = subprocess.run(
                    [sys.executable, str(SCRIPTS / "aat.py")] + [str(a) for a in args],
                    stdout=full, stderr=subprocess.PIPE, env=self.env(self.stub()))
                self.assertEqual((done.returncode, done.stderr.splitlines()),
                                 (3, [b"aat: internal error (OSError)"]))


class ExitCodeCase(CliBase):
    def test_every_documented_code(self):
        good, bad = self.fixture, self.tmp / "bad"
        shutil.copytree(good, bad)
        (bad / "README.md").unlink()
        found, empty = self.stub(), self.empty_path()
        for command, root, path, code in (
                ("validate", good, found, 0), ("validate", bad, found, 1),
                ("validate", self.tmp / "absent", found, 2),
                ("doctor", good, found, 0), ("doctor", good, empty, 3),
                ("doctor", bad, found, 0),
                ("doctor", self.tmp / "absent", found, 2),
                ("inspect", good, found, 0), ("inspect", bad, found, 0),
                ("inspect", self.tmp / "absent", found, 2)):
            for fmt in FORMATS:
                with self.subTest(command=command, code=code, format=fmt):
                    self.assertEqual(self.in_process(
                        command, "--root", root, "--format", fmt, path=path)[0], code)
        for args, code in ((["--version"], 0), (["--help"], 0), (["--bogus"], 2)):
            self.assertEqual(self.in_process(*args)[0], code)

    def test_worktree_inside_the_root_is_refused(self):
        store = self.tmp / "store"
        for inside in (self.fixture, self.fixture / "wt", self.fixture / "a" / ".."):
            with self.subTest(inside=inside):
                code, out, err = self.in_process(
                    "orchestrate-resume", "--root", self.fixture, "--store", store,
                    "--worktree", inside, "ORC-000000000000")
                self.assertEqual((code, out), (2, ""), err)
                self.assertIn("--worktree must lie outside the project root", err)
        self.assertFalse(store.exists())
        self.assertFalse((self.fixture / "wt").exists())

    def test_internal_errors_exit_3(self):
        secret = RuntimeError("secret /abs/path")
        for target, name, command in (
                (aat, "run_validate", "validate"), (aat, "run_doctor", "doctor"),
                (aat, "run_inspect", "inspect"),
                (inspect_project, "inspect", "inspect"),
                (validate_toolkit, "main", "validate"),
                (aat, "doctor_checks", "doctor"), (aat, "toolkit_version", None),
                (aat, "build_parser", "doctor")):
            args = [command, "--root", self.fixture] if command else ["--version"]
            with self.subTest(name=name), \
                    mock.patch.object(target, name, side_effect=secret):
                self.assertEqual(self.in_process(*args), (
                    3, "", "aat: internal error (RuntimeError)\n"))

    def test_missing_validator_exits_3(self):
        (self.fixture / "scripts/validate_toolkit.py").unlink()
        done = self.aat("validate", "--root", self.fixture,
                        script=self.fixture / "scripts/aat.py")
        self.assertEqual((done.returncode, done.stdout, done.stderr.splitlines()),
                         (3, b"", [b"aat: internal error (ModuleNotFoundError)"]))

    def test_keyboard_interrupt_is_not_caught(self):
        with mock.patch.object(aat, "run_doctor", side_effect=KeyboardInterrupt), \
                self.assertRaises(KeyboardInterrupt):
            self.in_process("doctor", "--root", self.fixture)

    def test_validator_internal_error_stays_1(self):
        for fmt in FORMATS:
            with mock.patch.object(validate_toolkit.Validator, "check_markdown",
                                   side_effect=RuntimeError("secret /abs/path")):
                code, out, err = self.in_process(
                    "validate", "--root", self.fixture, "--format", fmt)
            self.assertEqual((code, err), (1, ""))
            self.assertIn("AAT-STRUCT-001", out)
            self.assertNotIn("secret", out)

    @unittest.skipUnless(HAS_GIT, "needs git with the read options")
    def test_validator_environment_errors_stay_1(self):
        self.git_init()
        for fmt in FORMATS:
            code, out, err = self.in_process(
                "validate", "--root", self.fixture, "--format", fmt, path=self.empty_path())
            self.assertEqual((code, err), (1, ""))
            self.assertIn("AAT-STRUCT-002", out)

    def test_validator_root_open_error_stays_1(self):
        for fmt in FORMATS:
            with mock.patch.object(validate_toolkit, "_pinned_root",
                                   side_effect=PermissionError(13, "secret")):
                code, out, err = self.in_process(
                    "validate", "--root", self.fixture, "--format", fmt)
            self.assertEqual((code, err), (1, ""))
            self.assertIn("AAT-STRUCT-004", out)


class SiblingCase(CliBase):
    """The bundled modules are used whatever sys.path and sys.modules hold."""

    MODULES = {"validate": "validate_toolkit", "doctor": "check_claude_code",
               "inspect": "inspect_project"}

    def shadow(self, name):
        """(directory, marker): a module that records its import and exits 99."""
        path = self.tmp / "shadow"
        path.mkdir(exist_ok=True)
        marker = self.tmp / (name + ".imported")
        (path / (name + ".py")).write_text(
            "open(%r, 'w').close()\nraise SystemExit(99)\n" % str(marker),
            encoding="utf-8")
        return path, marker

    def assert_bundled(self, command, name, env_extra, *later):
        """The result equals that of a clean process; the shadow never ran."""
        path, marker = self.shadow(name)
        # env() drops every PYTHON* variable, so these are set after it.
        clean = self.env(self.stub())
        env = dict(clean, **env_extra)
        env["PYTHONPATH"] = os.pathsep.join([str(path)] + [str(p) for p in later])
        for fmt in FORMATS:
            with self.subTest(format=fmt):
                args = (command, "--root", self.fixture, "--format", fmt)
                plain, done = self.aat(*args, env=clean), self.aat(*args, env=env)
                self.assertFalse(marker.exists(), "the shadow was imported")
                self.assertEqual((done.returncode, done.stdout, done.stderr),
                                 (0, plain.stdout, b""))

    def assert_shadow_is_importable(self, name):
        """Control: the shadow works, so its absence means something."""
        path, marker = self.shadow(name)
        env = dict(self.env(), PYTHONPATH=os.pathsep.join([str(path), str(SCRIPTS)]))
        done = subprocess.run([sys.executable, "-B", "-c", "import " + name],
                              capture_output=True, env=env, cwd=self.tmp)
        self.assertEqual(done.returncode, 99, done.stderr)
        self.assertTrue(marker.exists())

    def test_shadow_control(self):
        for name in self.MODULES.values():
            self.assert_shadow_is_importable(name)

    def test_shadow_validator_on_pythonpath_is_not_imported(self):
        self.assert_bundled("validate", "validate_toolkit", {})

    def test_shadow_checker_on_pythonpath_is_not_imported(self):
        self.assert_bundled("doctor", "check_claude_code", {})

    def test_shadow_validator_before_scripts_on_safe_path(self):
        # PYTHONSAFEPATH: the script's directory is not put first by Python.
        self.assert_bundled("validate", "validate_toolkit",
                            {"PYTHONSAFEPATH": "1"}, SCRIPTS)

    def test_shadow_checker_before_scripts_on_safe_path(self):
        self.assert_bundled("doctor", "check_claude_code",
                            {"PYTHONSAFEPATH": "1"}, SCRIPTS)

    def test_shadow_inspector_on_pythonpath_is_not_imported(self):
        self.assert_bundled("inspect", "inspect_project", {})

    def test_shadow_inspector_before_scripts_on_safe_path(self):
        self.assert_bundled("inspect", "inspect_project",
                            {"PYTHONSAFEPATH": "1"}, SCRIPTS)

    def test_shadow_before_later_scripts_in_process(self):
        stub = self.stub()
        for command, name in self.MODULES.items():
            path, marker = self.shadow(name)
            others = [p for p in sys.path if p != str(SCRIPTS)]
            with self.subTest(command=command), mock.patch.dict(sys.modules), \
                    mock.patch.object(sys, "path", [str(path), str(SCRIPTS)] + others):
                del sys.modules[name]
                code, _, err = self.in_process(
                    command, "--root", self.fixture, path=stub)
                loaded = sys.modules[name].__file__
            self.assertFalse(marker.exists(), "the shadow was imported")
            self.assertEqual((code, err, loaded), (0, "", str(SCRIPTS / (name + ".py"))))

    def test_wrongly_sourced_cached_module_is_not_used(self):
        stub = self.stub()
        for command, name in self.MODULES.items():
            elsewhere = types.ModuleType(name)
            elsewhere.__file__ = str(self.shadow(name)[0] / (name + ".py"))
            for label, cached in (("other file", elsewhere),
                                  ("no file", types.ModuleType(name)),
                                  ("blocked", None)):
                with self.subTest(command=command, cached=label), \
                        mock.patch.dict(sys.modules, {name: cached}):
                    code, _, err = self.in_process(
                        command, "--root", self.fixture, path=stub)
                    self.assertEqual((code, err), (0, ""))
                    self.assertEqual(sys.modules[name].__file__,
                                     str(SCRIPTS / (name + ".py")))

    def test_bundled_cached_module_is_reused(self):
        for module in (validate_toolkit, check_claude_code, inspect_project):
            self.assertIs(aat._sibling(module.__name__), module)

    def test_missing_bundled_module_does_not_fall_back(self):
        stub = self.stub()
        for command, name in self.MODULES.items():
            path, marker = self.shadow(name)
            (self.fixture / "scripts" / (name + ".py")).unlink()
            env = dict(self.env(stub), PYTHONPATH=str(path))
            done = self.aat(command, "--root", self.fixture, env=env,
                            script=self.fixture / "scripts" / "aat.py")
            self.assertFalse(marker.exists(), "the shadow was imported")
            self.assertEqual((done.returncode, done.stdout, done.stderr.splitlines()),
                             (3, b"", [b"aat: internal error (ModuleNotFoundError)"]))

    def test_failed_load_restores_the_cache(self):
        path = self.outside("broken")
        path.mkdir()
        (path / "broken_sibling.py").write_text("1 / 0\n", encoding="utf-8")
        previous = types.ModuleType("broken_sibling")
        with mock.patch.object(aat, "SCRIPTS", path), \
                mock.patch.object(sys, "path", list(sys.path)), \
                mock.patch.dict(sys.modules):
            with self.assertRaises(ZeroDivisionError):
                aat._sibling("broken_sibling")
            self.assertNotIn("broken_sibling", sys.modules)
            sys.modules["broken_sibling"] = previous
            with self.assertRaises(ZeroDivisionError):
                aat._sibling("broken_sibling")
            self.assertIs(sys.modules["broken_sibling"], previous)


class SideEffectCase(CliBase):
    def test_nothing_is_written(self):
        self.outside("sibling").write_text("x", encoding="utf-8")
        env = self.env(self.stub())
        script = self.fixture / "scripts" / "aat.py"
        before = snapshot(self.tmp)
        for command in COMMANDS:
            for fmt in FORMATS:
                with self.subTest(command=command, format=fmt):
                    done = self.aat(command, "--root", self.fixture, "--format", fmt,
                                    env=env, script=script, cwd=self.tmp)
                    self.assertEqual(done.returncode, 0, done.stdout + done.stderr)
                    self.assertEqual(snapshot(self.tmp), before)
        for args in (["--version"], ["--help"], ["validate"]):
            self.aat(*args, env=env, script=script, cwd=self.tmp)
        self.assertEqual(snapshot(self.tmp), before)
        self.assertEqual(list(self.tmp.rglob("__pycache__")), [])

    def test_read_only_workspace(self):
        env = self.env(self.stub())
        script = self.fixture / "scripts" / "aat.py"
        run = lambda: [
            (d.returncode, d.stdout, d.stderr) for d in (
                self.aat(c, "--root", self.fixture, "--format", f, env=env, script=script)
                for c in COMMANDS for f in FORMATS)]
        writable = run()
        modes = [(p, p.stat().st_mode) for p in
                 [self.fixture] + sorted(self.fixture.rglob("*"))]
        try:
            for path, mode in modes:
                path.chmod(mode & ~0o222)
            if os.access(self.fixture, os.W_OK):
                self.skipTest("file permissions are not enforced here")
            before = snapshot(self.fixture)
            self.assertEqual(run(), writable)
            self.assertEqual([r[0] for r in writable], [0] * (len(COMMANDS) * len(FORMATS)))
            self.assertEqual(snapshot(self.fixture), before)
        finally:  # before tearDown, which runs before cleanups
            for path, mode in modes:
                path.chmod(mode)

    @unittest.skipUnless(HAS_GIT, "needs git with the read options")
    def test_only_the_allowed_subprocesses_and_no_network(self):
        self.git_init()
        stub = self.stub()
        path = str(stub) + os.pathsep + os.environ["PATH"]
        git = os.path.realpath(shutil.which("git"))
        root = str(self.fixture.resolve())
        options_ = [git] + validate_toolkit.GIT_READ_OPTIONS
        located = [git, "-C", root, "rev-parse"]
        listing = options_ + ["-C", root, "ls-files", "-z"]
        allowed = [located + ["--show-toplevel"], located + ["--absolute-git-dir"],
                   located + ["--git-path", "index"], options_ + ["version"],
                   listing + ["--stage"], listing + ["--others", "--exclude-standard"],
                   options_ + ["-C", root, "cat-file", "--batch"]]
        started, runs = [], []
        real_run = subprocess.run

        class Recorder(subprocess.Popen):
            def __init__(self, args, *rest, **kwargs):
                started.append((args, kwargs))
                super().__init__(args, *rest, **kwargs)

        def recording_run(*args, **kwargs):
            runs.append((args, kwargs))
            return real_run(*args, **kwargs)

        # The git option probe is cached per process; run it again here.
        validate_toolkit._git_supports_read_options.cache_clear()
        with mock.patch.object(subprocess, "Popen", Recorder), \
                mock.patch.object(subprocess, "run", recording_run), \
                mock.patch.object(socket, "socket") as sockets:
            code, out, _ = self.in_process("validate", "--root", self.fixture, path=path)
            self.assertEqual(code, 0, out)
            self.assertEqual([a for a, _ in started if a not in allowed], [])
            self.assertTrue(started)
            self.assertEqual([k for _, k in started if k.get("shell")], [])
            del started[:], runs[:]
            self.assertEqual(
                self.in_process("doctor", "--root", self.fixture, path=path)[0], 0)
        sockets.assert_not_called()
        probe = [str(stub / "claude"), "--version"]
        self.assertEqual([a for a, _ in started], [probe])
        self.assertEqual([a for a, _ in runs], [(probe,)])
        kwargs = runs[0][1]
        self.assertIs(kwargs.get("shell", False), False)
        self.assertEqual(kwargs["stdin"], subprocess.DEVNULL)
        self.assertEqual(kwargs["timeout"], check_claude_code.TIMEOUT_SECONDS)


class DocsCase(unittest.TestCase):
    def test_docs_parity(self):
        text = CLI_DOC.read_text(encoding="utf-8")
        for command, parser in parsers().items():
            self.assertIn(("aat " + command).strip(), text)
            for option in options(parser):
                self.assertRegex(text, r"(?<![\w-])%s(?![\w-])" % re.escape(option))
        for status in aat.STATUSES:
            self.assertRegex(text, r"\b%s\b" % status)
        for code in (0, 1, 2, 3):
            self.assertIn("\n| %d | " % code, text)
        for rule in ("AAT-STRUCT-001", "AAT-STRUCT-002", "AAT-STRUCT-004"):
            self.assertIn(rule, text)
        for check in ("python", "platform", "root", "git", "claude"):
            self.assertIn("| `%s` |" % check, text)

    def test_ui_commands_are_documented_as_read_only(self):
        text = " ".join(CLI_DOC.read_text(encoding="utf-8").split())
        for command in UI_COMMANDS:
            self.assertIn("`aat %s --root PATH --input FILE`" % command, text)
        self.assertIn("the UI commands (`ui`, `ui-test`, `visual-diff`) write no file", text)

    def test_specialist_commands_are_documented(self):
        text = " ".join(CLI_DOC.read_text(encoding="utf-8").split())
        for line in ("`aat packs list|info|enable|disable|status|validate",
                     "`aat perf-record --root PATH", "`aat perf-compare --root PATH",
                     "`aat workflow-plan W08|W09|W10|W14 --root PATH",
                     "`aat pattern list|route|run",
                     "`aat fast-path --root PATH --request TEXT [--max-files N]`"):
            self.assertIn(line.replace("|", "\\|"), text)

    def test_assurance_commands_are_documented(self):
        text = " ".join(CLI_DOC.read_text(encoding="utf-8").split())
        for line in ("`aat security-audit [--root PATH] [--write-manifests]",
                     "`aat reliability-drills [--root PATH]", "`aat eval-scorecard [--root PATH]",
                     "`aat release-readiness [--root PATH]",
                     "`aat onboarding-benchmark [--root PATH]"):
            self.assertIn(line, text)
        self.assertIn("never publishes", text)

    def test_entry_point_paths_and_arguments_are_quoted_one_by_one(self):
        text = " ".join(CLI_DOC.read_text(encoding="utf-8").split())
        self.assertIn("Each path and each argument is its own shell word", text)
        self.assertIn("never join the command and its arguments into one quoted string",
                      text)
        example = re.search(r"`(python3 -I -B '[^`]*)`", text)
        self.assertIsNotNone(example)
        words = shlex.split(example.group(1))
        self.assertEqual(words[:3], ["python3", "-I", "-B"])
        self.assertTrue(words[3].endswith("/scripts/aat.py"))
        self.assertIn(" ", words[3])
        self.assertEqual(words[4], "inspect")
        self.assertTrue(words[5].startswith("--root=") and " " in words[5])

    def test_readme_links_the_page(self):
        self.assertIn("(docs/cli.md)", (ROOT / "README.md").read_text(encoding="utf-8"))


class SpecialistCommandsCase(CliBase):
    """packs, perf-compare, workflow-plan and pattern in a project directory."""

    def project(self):
        root = self.tmp / "project"
        (root / "app").mkdir(parents=True)
        (root / "app" / "build.gradle.kts").write_text("plugins {}\n", encoding="utf-8")
        return root

    def test_read_only_commands_write_nothing(self):
        root = self.project()
        before = snapshot(root)
        for args in (("packs", "list"), ("packs", "status"), ("packs", "validate"),
                     ("packs", "info", "pack-specialist-devices"),
                     ("packs", "enable", "pack-specialist-devices", "--dry-run"),
                     ("workflow-plan", "W14"), ("pattern", "list")):
            with self.subTest(args=args):
                code, out, err = self.in_process(*args, "--root", root)
                self.assertEqual((code, err), (0, ""))
                self.assertTrue(out)
        self.assertEqual(snapshot(root), before)

    def test_enable_writes_only_claude_files_and_the_state(self):
        root = self.project()
        code, _, err = self.in_process("packs", "enable", "pack-specialist-devices",
                                       "--root", root)
        self.assertEqual((code, err), (0, ""))
        written = sorted(Path(p).relative_to(root).as_posix() for p in snapshot(root)
                         if Path(p).is_file())
        self.assertEqual([p for p in written if not p.startswith((".claude/", ".aat/"))],
                         ["app/build.gradle.kts"])
        self.assertIn(".aat/packs.json", written)

    def test_json_documents(self):
        root = self.project()
        for args, tool in ((("packs", "list"), "aat packs"),
                           (("pattern", "list"), "aat pattern"),
                           (("workflow-plan", "W14"), "aat workflow-plan")):
            with self.subTest(args=args):
                code, out, _ = self.in_process(*args, "--root", root, "--format", "json")
                body = json.loads(out)
                self.assertEqual((code, body["schemaVersion"], body["tool"]), (0, 1, tool))

    def test_an_aat_file_blocks_enable(self):
        root = self.project()
        (root / ".aat").write_text("not a directory", encoding="utf-8")
        code, out, err = self.in_process("packs", "enable", "pack-specialist-devices",
                                         "--root", root)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("ROOT/.aat exists and is not a directory", err)


class UiCommandsCase(CliBase):
    def test_ui_commands_take_input_and_refuse_a_missing_file(self):
        for command in UI_COMMANDS:
            with self.subTest(command):
                done = self.aat(command, "--help")
                self.assertEqual(done.returncode, 0)
                self.assertIn("--input", done.stdout.decode())
                done = self.aat(command, "--root", str(ROOT), "--input",
                                str(ROOT / "no-such-input.json"))
                self.assertEqual(done.returncode, 2)
                self.assertEqual(done.stdout, b"")
                self.assertEqual(done.stderr, b"aat: input cannot be read\n")


if __name__ == "__main__":
    unittest.main()
