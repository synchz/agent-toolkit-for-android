#!/usr/bin/env python3
"""Tests for the discovery commands of aat.py: start, doctor --tools, help,
find, show, agents, skills, inspect and discovery-benchmark, and a clean
consumer workspace smoke check of the plugin commands.

Usage:
    python -m unittest scripts.test_discovery_commands

The smoke check builds a fresh temporary Android-shaped consumer workspace
whose `gradlew`, `gradle` and `adb` stubs write a sentinel file when run, then
runs each plugin command line exactly as commands/*.md gives it (the UI
commands with small request files written outside the workspace), with
${CLAUDE_PLUGIN_ROOT} set to this toolkit. It passes only when every file of
the workspace is unchanged and no sentinel was written. `claude` is always a
stub. No network and no Claude session. Standard library only.
"""

import contextlib
import hashlib
import io
import json
import os
import re
import shlex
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
import check_claude_code  # noqa: E402
import designcheck  # noqa: E402

TESTED = check_claude_code.TESTED_VERSIONS[0]
CORE_COMMANDS = ("start", "doctor", "help", "find", "agents", "skills", "inspect")
UI_COMMANDS = ("ui", "ui-test", "visual-diff")
VIBE_COMMANDS = ("vibe",)
PLUGIN_COMMANDS = CORE_COMMANDS + UI_COMMANDS + VIBE_COMMANDS
VIBE_BRIEF = ("# Notes\n\n## Requirements\n\n- A person creates a note with a title of at most "
              "80 characters\n  - When the title is empty the note is rejected with an error\n"
              "\n## Out of scope\n\n- Sharing notes\n")
BASE_CHECKS = ["python", "platform", "root", "git", "android-sdk", "java", "claude"]
TOOL_CHECKS = ["os", "git-version", "jdk", "adb", "emulator"]

CONSUMER_FILES = {
    "settings.gradle.kts": 'rootProject.name = "sample"\ninclude(":app")\n',
    "build.gradle.kts": 'plugins {\n    id("com.android.application") version "8.7.0" '
                        'apply false\n}\n',
    "app/build.gradle.kts": 'plugins {\n    id("com.android.application")\n}\n\n'
                            'android {\n    namespace = "org.example.sample"\n'
                            '    compileSdk = 35\n}\n',
    "app/src/main/AndroidManifest.xml": '<manifest xmlns:android='
                                        '"http://schemas.android.com/apk/res/android" />\n',
    "app/src/main/kotlin/org/example/sample/MainActivity.kt":
        "package org.example.sample\n\nclass MainActivity\n",
    "gradle/libs.versions.toml": '[versions]\nagp = "8.7.0"\n',
    "gradle/wrapper/gradle-wrapper.properties":
        "distributionUrl=https\\://services.gradle.org/distributions/gradle-8.10-bin.zip\n",
}


def snapshot(top):
    """{relative path: (mode, sha256 or None)} of everything under top."""
    found = {}
    for current, dirs, files in os.walk(str(top)):
        for name in sorted(dirs + files):
            path = Path(current, name)
            info = path.lstat()
            digest = None
            if path.is_file() and not path.is_symlink():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            found[path.relative_to(top).as_posix()] = (info.st_mode, info.st_mtime_ns, digest)
    return found


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory(prefix="aat-discovery-")
        self.tmp = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def bin_dir(self, claude=True, sentinel=None):
        """A PATH directory with a `claude` stub and, given a sentinel path,
        `gradle`, `gradlew` and `adb` stubs that write it when run."""
        if os.name != "posix":
            self.skipTest("the stubs are shell scripts")
        path = self.tmp / "bin"
        path.mkdir(exist_ok=True)
        stubs = {}
        if claude:
            stubs["claude"] = "echo '%s (Claude Code)'" % TESTED
        if sentinel is not None:
            for name in ("gradle", "gradlew", "adb", "emulator", "java"):
                stubs[name] = "echo %s >> %s" % (name, shlex.quote(str(sentinel)))
        for name, body in stubs.items():
            stub = path / name
            stub.write_text("#!/bin/sh\n%s\n" % body, encoding="utf-8")
            stub.chmod(0o755)
        return path

    def in_process(self, *args, path=None, env=None):
        """(code, stdout, stderr) of aat.main in this process."""
        out, err = io.StringIO(), io.StringIO()
        environ = dict(os.environ if env is None else env)
        if path is not None:
            environ["PATH"] = str(path)
        with mock.patch.dict(os.environ, environ, clear=True), \
                contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            try:
                code = aat.main([str(a) for a in args])
            except SystemExit as exc:
                code = exc.code
        return code, out.getvalue(), err.getvalue()

    def json_of(self, *args, **kwargs):
        code, out, err = self.in_process(*(args + ("--format", "json")), **kwargs)
        return code, json.loads(out), err


class FindCase(Base):
    def test_ranked_text_output(self):
        code, out, err = self.in_process("find", "make", "this", "screenshot", "interactive",
                                         "--limit", "3")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertTrue(lines[0].startswith("1. SK-181 ui-from-image (skill, core-android,"))
        self.assertTrue(lines[-1].startswith("3 of "))
        self.assertIn("   why ", out)

    def test_json_document(self):
        code, document, _ = self.json_of("find", "room", "migration", "--kind", "agent")
        self.assertEqual(code, 0)
        self.assertEqual((document["tool"], document["schemaVersion"], document["ok"]),
                         ("aat find", 1, True))
        self.assertEqual(document["results"][0]["id"], "AG-041")
        self.assertTrue(all(r["kind"] == "agent" for r in document["results"]))
        self.assertTrue(all("instructions" not in r for r in document["results"]))

    def test_filters(self):
        for option, value, key in (("--pack", "pack-specialist-devices", "pack"),
                                   ("--status", "implemented", "status")):
            with self.subTest(option=option):
                _, document, _ = self.json_of("find", "wear", "architecture", option, value)
                self.assertTrue(document["results"])
                self.assertTrue(all(r[key] == value for r in document["results"]))
        _, document, _ = self.json_of("find", "screen", "--platform", "wear")
        self.assertTrue(document["results"])
        self.assertTrue(all("wear" in r["platforms"] for r in document["results"]))
        _, document, _ = self.json_of("find", "test", "--category", "testing", "--all")
        self.assertEqual(len(document["results"]), document["total"])

    def test_alias_notice(self):
        _, document, _ = self.json_of("find", "android-inspector")
        top = document["results"][0]
        self.assertEqual(top["id"], "SK-015")
        self.assertIn("canonical name is 'android-inspect-project'", top["notice"])
        code, out, _ = self.in_process("find", "android-architecture")
        self.assertIn("notice 'android-architecture' (SK-007) was consolidated into "
                      "'android-select-architecture'", out)
        _, document, _ = self.json_of("find", "android-agent-toolkit")
        self.assertIn("agent-toolkit-for-android", document["notices"][0])

    def test_browse_all(self):
        _, document, _ = self.json_of("find", "--all")
        # 241 entries; 161 are consolidated into the asset that implements them.
        self.assertEqual(document["total"], 67)
        self.assertEqual(len(document["results"]), 67)

    def test_select_loads_instructions(self):
        code, out, _ = self.in_process("find", "--select", "android-inspector")
        self.assertEqual(code, 0)
        self.assertIn("notice 'android-inspector' is an alias", out)
        self.assertIn("name: android-inspect-project", out)
        _, document, _ = self.json_of("find", "--select", "mobile-compactor")
        self.assertTrue(document["selected"]["available"])
        self.assertIn("# mobile-compactor", document["selected"]["instructions"])

    def test_usage_errors(self):
        for args, text in ((["find"], "give a QUERY, or --all"),
                           (["find", "x", "--limit", "0"], "--limit must be at least 1"),
                           (["find", "x", "--kind", "plugin"], "invalid usage"),
                           (["help", "nonsense"], "unknown help topic")):
            with self.subTest(args=args):
                code, out, err = self.in_process(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(text, err)

    def test_missing_catalog_is_a_usage_error(self):
        code, out, err = self.in_process("find", "x", "--root", str(self.tmp))
        self.assertEqual((code, out), (2, ""))
        self.assertIn("does not exist", err)
        self.assertNotIn(str(self.tmp), err)


class ShowCase(Base):
    def test_installed_agent(self):
        code, out, _ = self.in_process("show", "android-architect")
        self.assertEqual(code, 0)
        self.assertIn("AG-013 android-architect (agent, core-android, implemented)", out)
        self.assertIn("You are an Android architecture specialist.", out)

    def test_reference_documents_are_no_longer_missing(self):
        """REF-001 to REF-003 were listed as missing; show now prints their text."""
        expected = {"REF-001": "mobile-compactor", "REF-002": "mobile-pattern-extractor",
                    "REF-003": "mobile-verifier"}
        for entry_id, name in expected.items():
            with self.subTest(entry_id):
                code, document, _ = self.json_of("show", entry_id)
                self.assertEqual(code, 0)
                selected = document["selected"]
                self.assertEqual(selected["canonical_name"], name)
                self.assertEqual(selected["status"], "implemented")
                self.assertTrue(selected["available"])
                self.assertIsNone(selected["message"])
                self.assertEqual(selected["asset_path"], "docs/reference-docs/%s.md" % name)
                self.assertIn("Reference document %s" % entry_id, selected["instructions"])
                self.assertEqual(selected["evidence"], {"structural_valid": True,
                                                        "exercised_in_claude": False,
                                                        "verified_on_target": False})
                code, out, _ = self.in_process("show", entry_id)
                self.assertEqual(code, 0)
                self.assertIn("%s %s (reference_doc, core-android, implemented)"
                              % (entry_id, name), out)
                self.assertIn("# " + name, out)
                code, document, _ = self.json_of("find", "--select", name)
                self.assertEqual(code, 0)
                self.assertEqual(document["selected"]["id"], entry_id)
                self.assertTrue(document["selected"]["available"])

    def test_consolidated_capability_loads_its_asset(self):
        code, document, _ = self.json_of("show", "room-patterns")
        self.assertEqual(code, 0)
        selected = document["selected"]
        self.assertEqual((selected["id"], selected["matched_by"]), ("SK-160", "consolidation"))
        self.assertTrue(selected["available"])
        self.assertIn("name: room", selected["instructions"])
        self.assertIn("SK-161", selected["consolidates"])

    def test_unknown_name_suggests(self):
        code, out, _ = self.in_process("show", "hilt-dependency-injection")
        self.assertEqual(code, 1)
        self.assertTrue(out.startswith("no capability has that name, alias or ID"))
        self.assertIn("did you mean SK-078 hilt-di", out)


class ListingCase(Base):
    def test_agents_and_skills(self):
        # Consolidated entries are listed through the entry that replaced them.
        for command, kind, total in (("agents", "agent", 17), ("skills", "skill", 47)):
            with self.subTest(command=command):
                code, document, _ = self.json_of(command)
                self.assertEqual((code, document["total"]), (0, total))
                self.assertTrue(all(r["kind"] == kind for r in document["results"]))
                self.assertTrue(all("instructions" not in r for r in document["results"]))

    def test_filters_and_query(self):
        _, document, _ = self.json_of("skills", "--status", "implemented")
        names = [r["canonical_name"] for r in document["results"]]
        self.assertEqual(len(names), 47)
        self.assertLessEqual({"android-accessibility", "android-inspect-project",
                              "android-select-architecture", "android-ui-engineering",
                              "compose-ui-testing-patterns", "jetpack-compose",
                              "mobile-verification", "ui-from-image", "gradle-troubleshooting",
                              "deprecation-and-migration", "performance-optimization",
                              "expect-actual", "wear-compose-m3"}, set(names))
        _, document, _ = self.json_of("agents", "--pack", "pack-specialist-devices")
        self.assertEqual({r["pack"] for r in document["results"]}, {"pack-specialist-devices"})
        _, document, _ = self.json_of("agents", "security", "review")
        self.assertTrue(all(r["kind"] == "agent" for r in document["results"]))
        self.assertIn(document["results"][0]["id"], ("AG-018", "AG-037"))

    def test_installed_and_planned_status_aliases(self):
        # Issue 91: the command docs split installed from planned entries.
        for command, total in (("agents", 17), ("skills", 47)):
            with self.subTest(command=command):
                code, installed, err = self.json_of(command, "--status", "installed")
                self.assertEqual((code, err, installed["total"]), (0, "", total))
                self.assertTrue(all(r["installed"] for r in installed["results"]))
                code, planned, err = self.json_of(command, "--status", "planned")
                self.assertEqual((code, err), (0, ""))
                self.assertFalse(any(r["installed"] for r in planned["results"]))
                self.assertEqual(installed["total"] + planned["total"],
                                 self.json_of(command)[1]["total"])
                code, _, err = self.in_process(command, "--status", "bogus")
                self.assertEqual(code, 2)

    def test_text_marks_installed(self):
        code, out, _ = self.in_process("agents", "--status", "implemented")
        self.assertEqual(code, 0)
        self.assertEqual(out.splitlines()[0],
                         "AG-008 android-code-fixer (agent, core-android, installed) "
                         "Diagnose and fix Android code defects.")
        self.assertIn("AG-013 android-architect (agent, core-android, installed) "
                      "Recommend Android architecture, boundaries and trade-offs. This "
                      "toolkit's version is read-only.", out.splitlines())


class HelpCase(Base):
    def test_all_topics(self):
        code, out, _ = self.in_process("help")
        self.assertEqual(code, 0)
        for topic in aat.HELP_TOPICS:
            self.assertIn("[%s]" % topic, out)
        for name in PLUGIN_COMMANDS:
            self.assertIn("/agent-toolkit-for-android:%s " % name, out)

    def test_one_topic_json(self):
        code, document, _ = self.json_of("help", "aliases")
        self.assertEqual((code, document["topics"]), (0, ["aliases"]))
        self.assertEqual({c["name"] for c in document["commands"]}, set(PLUGIN_COMMANDS))


class BenchmarkCommandCase(Base):
    def test_benchmark_passes_the_gate(self):
        code, document, _ = self.json_of("discovery-benchmark")
        self.assertEqual(code, 0)
        self.assertEqual((document["prompts"], document["k"]), (62, 3))
        self.assertGreaterEqual(document["topk"], 0.9)
        code, out, _ = self.in_process("discovery-benchmark")
        self.assertRegex(out, r"(?m)^top-3 accuracy 1\.0000$|^top-3 accuracy 0\.9[0-9]{3}$")


class StartCase(Base):
    def consumer(self):
        root = self.tmp / "consumer"
        for relative, text in CONSUMER_FILES.items():
            path = root / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        return root

    def test_android_project(self):
        code, document, err = self.json_of("start", "--root", self.consumer(),
                                           path=self.bin_dir())
        self.assertEqual((code, err), (0, ""))
        self.assertTrue(document["project"]["gradleProject"])
        self.assertEqual(document["project"]["modules"], 2)
        self.assertEqual([s["canonical_name"] for s in document["nextSteps"]],
                         ["android-inspect-project", "android-architect"])
        packs = {p["pack"]: p for p in document["packs"]}
        self.assertEqual(packs["core-android"]["state"], "installed")
        self.assertEqual(packs["pack-specialist-devices"]["state"], "optional")
        self.assertEqual(packs["pack-specialist-devices"]["installed"], 5)
        # Issue 90: the pack counts are the rows aat skills and aat agents list.
        for pack, row in packs.items():
            listed = [json.loads(self.in_process(kind, "--pack", pack, "--format", "json")[1])
                      for kind in ("agents", "skills")]
            self.assertEqual(row["kinds"].get("agent", 0), listed[0]["total"])
            self.assertEqual(row["kinds"].get("skill", 0), listed[1]["total"])
            self.assertEqual(row["installed"] + row["planned"], sum(row["kinds"].values()))
            self.assertGreater(row["consolidated"], 0)
        self.assertEqual(set(packs), {"core-android", "pack-specialist-devices"})
        self.assertNotIn(str(self.tmp), json.dumps(document))

    def test_empty_directory(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        clean = {k: v for k, v in os.environ.items() if k not in aat.SESSION_MARKERS}
        code, out, _ = self.in_process("start", "--root", empty, path=self.bin_dir(claude=False),
                                       env=clean)
        self.assertEqual(code, 0)
        self.assertIn("project gradle not found", out)
        self.assertIn("next /agent-toolkit-for-android:android-select-architecture", out)
        self.assertIn("tool claude MISSING", out)
        self.assertTrue(out.rstrip().endswith("nothing was changed and no build was run"))

    def test_claude_missing_inside_a_plugin_session_is_unverified(self):
        empty = self.tmp / "empty"
        empty.mkdir()
        clean = {k: v for k, v in os.environ.items() if k not in aat.SESSION_MARKERS}
        for marker in ("CLAUDECODE", "CLAUDE_PLUGIN_ROOT"):
            with self.subTest(marker=marker), \
                    mock.patch.object(subprocess, "run", side_effect=AssertionError("ran")):
                code, document, _ = self.json_of(
                    "start", "--root", empty, path=self.bin_dir(claude=False),
                    env=dict(clean, **{marker: "1"}))
                self.assertEqual(code, 0)
                tools = {t["id"]: t for t in document["tools"]}
                self.assertEqual(tools["claude"]["status"], "UNVERIFIED")
                self.assertIn("plugin session", tools["claude"]["detail"])

    def test_start_does_not_run_claude(self):
        with mock.patch.object(subprocess, "run", side_effect=AssertionError("ran")), \
                mock.patch.object(subprocess, "Popen", side_effect=AssertionError("ran")):
            code, _, err = self.in_process("start", "--root", self.consumer(),
                                           path=self.bin_dir())
        self.assertEqual((code, err), (0, ""))

    def test_bad_root(self):
        code, out, err = self.in_process("start", "--root", self.tmp / "absent")
        self.assertEqual((code, out), (2, ""))
        self.assertIn("root does not exist", err)


class DoctorToolsCase(Base):
    def environ(self, **extra):
        env = {k: v for k, v in os.environ.items()
               if k not in ("JAVA_HOME", "ANDROID_HOME", "ANDROID_SDK_ROOT")}
        env.update(extra)
        return env

    def checks(self, *extra, env=None, path=None):
        code, document, err = self.json_of("doctor", "--root", self.tmp, *extra,
                                           env=env or self.environ(),
                                           path=path or self.bin_dir())
        self.assertEqual(err, "")
        return code, document, {c["id"]: c for c in document["checks"]}

    def test_default_contract_is_unchanged(self):
        code, document, _ = self.checks()
        self.assertEqual([c["id"] for c in document["checks"]], BASE_CHECKS)
        self.assertEqual(code, 0)

    def test_tools_add_checks_that_are_never_required(self):
        code, document, checks = self.checks("--tools")
        self.assertEqual([c["id"] for c in document["checks"]], BASE_CHECKS + TOOL_CHECKS)
        self.assertEqual(code, 0)
        for name in TOOL_CHECKS:
            self.assertIs(checks[name]["required"], False)
            self.assertIn(checks[name]["status"], aat.STATUSES)
        for name in ("jdk", "adb", "emulator"):
            self.assertEqual(checks[name]["status"], "MISSING")
            self.assertIn("fallback:", checks[name]["detail"])
        self.assertIn("device tests stay blocked", checks["adb"]["detail"])

    def test_jdk_version_from_the_release_file(self):
        for version, status in (('"17.0.12"', "OK"), ('"21"', "OK"), ('"11.0.2"', "UNSUPPORTED"),
                                ('"1.8.0_392"', "UNSUPPORTED")):
            with self.subTest(version=version):
                home = self.tmp / ("jdk" + re.sub(r"\W", "", version))
                home.mkdir()
                (home / "release").write_text("JAVA_VERSION=%s\n" % version, encoding="utf-8")
                _, _, checks = self.checks("--tools", env=self.environ(JAVA_HOME=str(home)))
                self.assertEqual(checks["jdk"]["status"], status)
                self.assertNotIn(str(self.tmp), checks["jdk"]["detail"])
        bare = self.tmp / "bare-jdk"
        bare.mkdir()
        _, _, checks = self.checks("--tools", env=self.environ(JAVA_HOME=str(bare)))
        self.assertEqual(checks["jdk"]["status"], "UNKNOWN")

    def test_sdk_tools_from_the_sdk(self):
        sdk = self.tmp / "sdk"
        for folder, name, revision in (("platform-tools", "adb", "35.0.2"),
                                       ("emulator", "emulator", None)):
            (sdk / folder).mkdir(parents=True)
            (sdk / folder / name).write_text("", encoding="utf-8")
            if revision:
                (sdk / folder / "source.properties").write_text(
                    "Pkg.Desc=Android SDK Platform-Tools\nPkg.Revision=%s\n" % revision,
                    encoding="utf-8")
        _, _, checks = self.checks("--tools", env=self.environ(ANDROID_HOME=str(sdk)))
        self.assertEqual(checks["adb"], {"id": "adb", "required": False, "status": "OK",
                                         "detail": "found in the Android SDK named by ANDROID_HOME, "
                                                   "version 35.0.2"})
        self.assertEqual(checks["emulator"]["detail"],
                         "found in the Android SDK named by ANDROID_HOME, version not recorded")

    def test_git_version(self):
        path = self.bin_dir()
        for output, status in (("git version 2.47.3", "OK"), ("git version 2.39.5", "UNVERIFIED"),
                               ("no version here", "UNKNOWN")):
            with self.subTest(output=output):
                git = path / "git"
                git.write_text("#!/bin/sh\necho '%s'\n" % output, encoding="utf-8")
                git.chmod(0o755)
                _, _, checks = self.checks("--tools", path=path)
                self.assertEqual(checks["git-version"]["status"], status)

    def test_os(self):
        for system, status in (("Linux", "OK"), ("Windows", "UNVERIFIED")):
            with self.subTest(system=system), \
                    mock.patch.object(aat.platform, "system", return_value=system):
                _, _, checks = self.checks("--tools")
            self.assertEqual(checks["os"]["status"], status)

    def test_tools_never_start_java_adb_or_gradle(self):
        sentinel = self.tmp / "sentinel"
        path = self.bin_dir(sentinel=sentinel)
        code, _, checks = self.checks("--tools", path=path)
        self.assertEqual(code, 0)
        self.assertFalse(sentinel.exists())
        self.assertEqual(checks["adb"]["detail"], "found on PATH, version not recorded")

    def test_tools_output_matches_the_doctor_schema(self):
        import test_schemas
        schema = test_schemas.load(ROOT / "schemas" / "doctor-report.v1.schema.json")
        for extra in ((), ("--tools",)):
            with self.subTest(extra=extra):
                _, document, _ = self.checks(*extra)
                self.assertEqual(test_schemas.evaluate(schema, document), set())
                problems = test_schemas.doctor_problems(document)
                self.assertEqual(problems, set() if not extra else {"ids"})

    def test_text_summary(self):
        code, out, _ = self.in_process("doctor", "--root", self.tmp, "--tools",
                                       path=self.bin_dir(), env=self.environ())
        self.assertEqual(code, 0)
        lines = out.splitlines()
        self.assertEqual(len(lines), len(BASE_CHECKS + TOOL_CHECKS) + 1)
        self.assertTrue(lines[-1].startswith("summary: 0 required"))


class CleanWorkspaceSmokeCase(Base):
    """Plugin discovery and the core commands in a fresh consumer workspace."""

    def setUp(self):
        super().setUp()
        self.workspace = self.tmp / "consumer"
        for relative, text in CONSUMER_FILES.items():
            path = self.workspace / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        (self.workspace / "design").mkdir()
        (self.workspace / "design" / "home.png").write_bytes(designcheck.encode_png(
            2, 2, [[(255, 255, 255)] * 2] * 2))
        self.sentinel = self.tmp / "executed"
        gradlew = self.workspace / "gradlew"
        gradlew.write_text("#!/bin/sh\necho gradlew >> %s\n" % shlex.quote(str(self.sentinel)),
                           encoding="utf-8")
        gradlew.chmod(0o755)
        self.path = self.bin_dir(sentinel=self.sentinel)

    def ui_inputs(self):
        """{command: input file} for the UI commands, written outside the workspace.

        The PNG files they name are written by setUp, before the snapshot.
        """
        requests = {
            "ui": {"version": 1, "screen": "home", "mode": "screenshot",
                   "sources": [{"id": "shot", "kind": "screenshot", "image": "design/home.png",
                                "elements": [{"id": "save", "component": "Button",
                                              "text": "Save"}]}]},
            "ui-test": {"version": 1, "screen": "home", "toolkit": "xml",
                        "tests": [{"layer": "T05", "name": "saveClick", "framework": "espresso",
                                   "result": "passed"}],
                        "controls": [{"id": "save", "role": "button", "onClick": "onSave",
                                      "contentDescription": "Save", "widthDp": 48,
                                      "heightDp": 48, "foreground": "#ffffff",
                                      "background": "#112233"}],
                        "interactions": [{"control": "save", "expectState": "saved",
                                          "observedState": "saved"}]},
            "visual-diff": {"version": 1, "pairs": [{"id": "home",
                                                     "reference": "design/home.png",
                                                     "actual": "design/home.png"}]},
        }
        found = {}
        for name, document in requests.items():
            path = self.tmp / ("%s-input.json" % name)
            path.write_text(json.dumps(document), encoding="utf-8")
            found[name] = path
        return found

    def command_lines(self):
        """{name: argv} for each plugin command, taken from commands/*.md."""
        found = {}
        for name in PLUGIN_COMMANDS:
            text = (ROOT / "commands" / (name + ".md")).read_text(encoding="utf-8")
            match = re.search(r'^python3 "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/aat.py" (%s.+)$'
                              % ("vibe preview" if name == "vibe" else ""), text, re.MULTILINE)
            self.assertIsNotNone(match, name)
            line = match.group(1).replace("<search words>", "screenshot")
            if name == "vibe":
                brief = self.tmp / "vibe-brief.md"
                brief.write_text(VIBE_BRIEF, encoding="utf-8")
                line = line.replace("<brief-file>", shlex.quote(str(brief)))
            if name in UI_COMMANDS:
                placeholder = "<spec-file>" if name == "visual-diff" else "<request-file>"
                line = line.replace(placeholder, shlex.quote(str(self.ui_inputs()[name])))
            argv = shlex.split(line.replace("<project-path>", "."))
            self.assertFalse([w for w in argv if w.startswith("<")], name)
            found[name] = argv
        return found

    def run_aat(self, argv):
        env = {"PATH": str(self.path), "HOME": str(self.tmp), "LANG": "C.UTF-8",
               "CLAUDE_PLUGIN_ROOT": str(ROOT), "PYTHONDONTWRITEBYTECODE": "1"}
        return subprocess.run([sys.executable, str(SCRIPTS / "aat.py")] + argv,
                              cwd=str(self.workspace), env=env, capture_output=True,
                              timeout=120, check=False)

    def test_plugin_commands_mutate_nothing_and_run_no_build(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        self.assertEqual(manifest["commands"], "./commands/")
        lines = self.command_lines()
        self.assertEqual(set(lines), set(PLUGIN_COMMANDS))
        before = snapshot(self.workspace)
        extra = [["show", "android-inspector"], ["find", "--select", "android-architecture"],
                 ["find", "make", "this", "screenshot", "interactive", "--format", "json"],
                 ["agents", "--format", "json"], ["skills", "--format", "json"],
                 ["inspect", "--root", ".", "--format", "json"],
                 ["start", "--root", ".", "--format", "json"],
                 ["doctor", "--root", ".", "--tools", "--format", "json"],
                 ["discovery-benchmark"]]
        for argv in list(lines.values()) + extra:
            with self.subTest(argv=argv):
                done = self.run_aat(argv)
                self.assertEqual(done.returncode, 0, done.stderr.decode())
                self.assertEqual(done.stderr, b"")
                self.assertTrue(done.stdout.strip())
        self.assertEqual(snapshot(self.workspace), before)
        self.assertFalse(self.sentinel.exists(), "a build tool or device tool was run")

    def test_start_in_the_workspace_reports_the_project(self):
        done = self.run_aat(["start", "--root", ".", "--format", "json"])
        document = json.loads(done.stdout)
        self.assertTrue(document["project"]["gradleProject"])
        self.assertEqual(document["nextSteps"][0]["invocation"],
                         "/agent-toolkit-for-android:android-inspect-project")


if __name__ == "__main__":
    unittest.main()
