"""Tests of the Android Studio presets generator and `aat studio-config` (DX-06).

Run from the repository root:

    python -m unittest scripts.test_studio_config
"""

from __future__ import annotations

import ast
import hashlib
import json
import os
import shlex
import subprocess
import sys
import tempfile
import unittest
import xml.etree.ElementTree as ET
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT / "scripts"))
sys.dont_write_bytecode = True

import studio_config as sc  # noqa: E402

AAT = ROOT / "scripts" / "aat.py"
MODULE = ROOT / "scripts" / "studio_config.py"
DOC = ROOT / "docs" / "android-studio.md"
EXPECTED_IDS = ["inspect", "doctor", "verify", "gate", "security-audit"]


def snapshot(top):
    """{relative path: sha256 or None} of everything under top."""
    found = {}
    for current, dirs, files in os.walk(str(top)):
        for name in dirs + files:
            path = Path(current, name)
            digest = None
            if path.is_file() and not path.is_symlink():
                digest = hashlib.sha256(path.read_bytes()).hexdigest()
            found[str(path.relative_to(top))] = digest
    return found


class Base(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.addCleanup(self.temp.cleanup)
        # A name that must never be echoed.
        self.project = Path(self.temp.name) / "private-project-name"
        self.project.mkdir()

    def aat(self, *args):
        env = dict(os.environ, PYTHONDONTWRITEBYTECODE="1")
        return subprocess.run([sys.executable, str(AAT), *args], cwd=self.temp.name,
                              stdin=subprocess.DEVNULL, capture_output=True, text=True,
                              timeout=60, check=False, env=env)

    def studio(self, *extra):
        return self.aat("studio-config", "--root", str(self.project), *extra)


class PresetCase(Base):
    def test_presets_cover_the_deterministic_commands_in_order(self):
        self.assertEqual([p["id"] for p in sc.presets()], EXPECTED_IDS)

    def test_every_preset_runs_the_toolkit_script_from_the_project(self):
        for preset in sc.presets():
            with self.subTest(preset["id"]):
                self.assertEqual(preset["program"], "python3")
                self.assertEqual(preset["workingDirectory"], "$ProjectFileDir$")
                self.assertTrue(preset["parameters"].startswith(
                    '"$AAT_TOOLKIT$/scripts/aat.py" %s ' % preset["id"]))
                self.assertTrue(preset["terminal"].startswith(
                    'python3 "$AAT_TOOLKIT/scripts/aat.py" %s ' % preset["id"]))

    def test_project_commands_target_the_project_and_the_audit_the_toolkit(self):
        found = {p["id"]: p for p in sc.presets()}
        for preset_id in ("inspect", "doctor", "verify", "gate"):
            self.assertIn('--root "$ProjectFileDir$"', found[preset_id]["parameters"])
            self.assertIn("--root . ", found[preset_id]["terminal"] + " ")
        self.assertIn('--root "$AAT_TOOLKIT$"', found["security-audit"]["parameters"])
        self.assertIn('--root "$AAT_TOOLKIT"', found["security-audit"]["terminal"])
        self.assertNotIn("--write-manifests", found["security-audit"]["terminal"])

    def test_verify_and_gate_share_one_evidence_file_and_a_revision(self):
        found = {p["id"]: p for p in sc.presets()}
        self.assertIn("--out build/aat-evidence.json", found["verify"]["terminal"])
        self.assertIn("--evidence build/aat-evidence.json", found["gate"]["terminal"])
        for preset_id in ("verify", "gate"):
            self.assertIn('--revision "$(git rev-parse HEAD)"', found[preset_id]["terminal"])
            self.assertIn('--revision "$Prompt$"', found[preset_id]["parameters"])

    def test_verify_preset_uses_a_task_the_verifier_allows(self):
        verifier = __import__("verifier")
        self.assertTrue(verifier.task_allowed(sc.VERIFY_TASK))

    def test_terminal_presets_parse_as_aat_commands(self):
        aat = __import__("aat")
        parser = aat.build_parser()
        for preset in sc.presets():
            with self.subTest(preset["id"]):
                words = shlex.split(preset["terminal"])[2:]
                args = parser.parse_args(words)
                self.assertEqual(args.command, preset["id"])


class OutputCase(Base):
    def test_text_output(self):
        done = self.studio()
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        self.assertIn("studio-config Agent Toolkit for Android", done.stdout)
        self.assertIn("android project no", done.stdout)
        for preset in sc.presets():
            self.assertIn("%s: %s" % (preset["name"], preset["description"]), done.stdout)
            self.assertIn("  terminal: %s" % preset["terminal"], done.stdout)
            self.assertIn("  external tool arguments: %s" % preset["parameters"], done.stdout)
        self.assertIn("docs/android-studio.md", done.stdout)

    def test_json_output(self):
        done = self.studio("--format", "json")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        document = json.loads(done.stdout)
        self.assertEqual(document["schemaVersion"], 1)
        self.assertEqual(document["tool"], "aat studio-config")
        self.assertIs(document["ok"], True)
        self.assertIs(document["androidProject"], False)
        self.assertEqual(document["toolkitVariable"], "AAT_TOOLKIT")
        self.assertEqual(document["presets"], sc.presets())
        self.assertEqual(sorted(document), ["androidProject", "externalToolsXml", "ok",
                                            "presets", "schemaVersion", "tool", "toolSet",
                                            "toolkitVariable"])
        ET.fromstring(document["externalToolsXml"])

    def test_xml_output_is_well_formed_external_tools(self):
        done = self.studio("--format", "xml")
        self.assertEqual((done.returncode, done.stderr), (0, ""))
        tree = ET.fromstring(done.stdout)
        self.assertEqual(tree.tag, "toolSet")
        self.assertEqual(tree.get("name"), "Agent Toolkit for Android")
        tools = tree.findall("tool")
        self.assertEqual([t.get("name") for t in tools], ["aat " + i for i in EXPECTED_IDS])
        for tool, preset in zip(tools, sc.presets()):
            with self.subTest(preset["id"]):
                options = {o.get("name"): o.get("value") for o in tool.findall("exec/option")}
                self.assertEqual(options, {"COMMAND": "python3",
                                           "PARAMETERS": preset["parameters"],
                                           "WORKING_DIRECTORY": "$ProjectFileDir$"})
                self.assertEqual(tool.get("useConsole"), "true")
                self.assertEqual(tool.get("disabled"), "false")

    def test_xml_escapes_quotes_and_round_trips(self):
        text = sc.external_tools_xml()
        self.assertIn("&quot;$AAT_TOOLKIT$/scripts/aat.py&quot;", text)
        self.assertNotIn("<!DOCTYPE", text)
        self.assertNotIn("<!ENTITY", text)
        self.assertEqual(ET.tostring(ET.fromstring(text), encoding="unicode").count("<tool "),
                         len(EXPECTED_IDS))

    def test_output_is_deterministic(self):
        for fmt in sc.FORMATS:
            with self.subTest(fmt):
                self.assertEqual(self.studio("--format", fmt).stdout,
                                 self.studio("--format", fmt).stdout)

    def test_android_project_is_detected_from_the_settings_file(self):
        for name in sc.SETTINGS_FILES:
            with self.subTest(name):
                marker = self.project / name
                marker.write_text("", encoding="utf-8")
                try:
                    self.assertIs(sc.build(str(self.project))["androidProject"], True)
                    self.assertIn("android project yes", self.studio().stdout)
                finally:
                    marker.unlink()

    def test_unknown_format_and_bad_root_are_usage_errors(self):
        done = self.studio("--format", "yaml")
        self.assertEqual(done.returncode, 2)
        self.assertIn("choose from text, json, xml", done.stderr)
        self.assertNotIn("private-project-name", done.stderr)
        missing = self.aat("studio-config", "--root", str(self.project / "absent"))
        self.assertEqual((missing.returncode, missing.stdout), (2, ""))
        self.assertNotIn("private-project-name", missing.stderr)
        self.assertEqual(self.aat("studio-config").returncode, 2)

    def test_other_commands_still_refuse_xml(self):
        done = self.aat("doctor", "--root", str(self.project), "--format", "xml")
        self.assertEqual(done.returncode, 2)
        self.assertIn("choose from text, json)", done.stderr)


class SafetyCase(Base):
    def test_no_absolute_path_or_root_name_is_echoed(self):
        home = os.path.expanduser("~")
        for fmt in sc.FORMATS:
            with self.subTest(fmt):
                done = self.studio("--format", fmt)
                for private in ("private-project-name", self.temp.name, str(ROOT), home):
                    self.assertNotIn(private, done.stdout)
                    self.assertNotIn(private, done.stderr)

    def test_presets_hold_only_macros_and_relative_paths(self):
        for preset in sc.presets():
            for field in ("parameters", "terminal", "workingDirectory"):
                words = preset[field].replace('"', "").split()
                for word in words:
                    with self.subTest(preset["id"], field=field, word=word):
                        self.assertFalse(word.startswith("/"), word)
                        self.assertFalse(word.startswith("~"), word)
                        self.assertNotIn("..", word)
                        self.assertNotRegex(word, r"^[A-Za-z]:[\\/]")

    def test_nothing_is_written_in_the_project_or_the_working_directory(self):
        (self.project / "settings.gradle.kts").write_text("", encoding="utf-8")
        before = snapshot(self.temp.name)
        for fmt in sc.FORMATS:
            self.assertEqual(self.studio("--format", fmt).returncode, 0)
        self.assertEqual(snapshot(self.temp.name), before)

    def test_generator_imports_only_safe_standard_library_modules(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        roots = set()
        for node in ast.walk(tree):
            if isinstance(node, ast.Import):
                roots.update(a.name.split(".")[0] for a in node.names)
            elif isinstance(node, ast.ImportFrom) and node.module:
                roots.add(node.module.split(".")[0])
        self.assertLessEqual(roots, set(sys.stdlib_module_names))
        self.assertEqual(roots & {"socket", "ssl", "http", "urllib", "subprocess", "shutil",
                                  "ftplib", "smtplib", "webbrowser", "importlib"}, set())

    def test_generator_has_no_write_or_process_calls(self):
        tree = ast.parse(MODULE.read_text(encoding="utf-8"))
        names = {n.attr for n in ast.walk(tree) if isinstance(n, ast.Attribute)}
        names |= {n.id for n in ast.walk(tree) if isinstance(n, ast.Name)}
        for forbidden in ("open", "write_text", "write_bytes", "mkdir", "makedirs", "remove",
                          "unlink", "rename", "system", "popen", "write"):
            self.assertNotIn(forbidden, names)


class DocsCase(unittest.TestCase):
    def test_the_guide_covers_terminal_import_and_keybindings(self):
        text = " ".join(DOC.read_text(encoding="utf-8").split())
        for needle in ("aat studio-config --root", "--format xml", "External Tools",
                       "$ProjectFileDir$", "AAT_TOOLKIT", "Keymap", "Terminal"):
            self.assertIn(needle, text)
        for preset in sc.presets():
            self.assertIn(preset["name"], text)

    def test_the_cli_page_lists_the_command(self):
        text = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        self.assertIn("`aat studio-config --root PATH [--format text\\|json\\|xml]`", text)


if __name__ == "__main__":
    unittest.main()
