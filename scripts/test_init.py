#!/usr/bin/env python3
"""Tests of scripts/init_project.py and `aat init`.

Usage:
    python -m unittest scripts.test_init -v

Every test works in temporary directories: a greenfield directory, a copy of
a discovery fixture, and projects with an existing CLAUDE.md. Covered: the
managed section is created, appended or refreshed while every byte outside
its markers is kept; running twice changes nothing; --dry-run writes nothing
in either format; the JSON document; links, files in place of directories,
paths that leave the root, broken markers and the toolkit root are refused
with nothing written. No network. Standard library only.
"""

import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))
sys.dont_write_bytecode = True

import aat  # noqa: E402
import boundaries  # noqa: E402
import init_project  # noqa: E402
import security_audit  # noqa: E402
from test_discovery_workspace import materialize  # noqa: E402

BEGIN, END = init_project.BEGIN, init_project.END
USER_TEXT = "# My app\n\nBuild with ./gradlew assembleDebug.\n"


def snapshot(top):
    """{relative path: (mode, sha256 or link target)} of everything under top."""
    found = {}
    top = Path(top)
    for current, dirs, files in os.walk(top):
        for name in dirs + files:
            path = Path(current, name)
            info = path.lstat()
            if path.is_symlink():
                content = "link:" + os.readlink(path)
            elif path.is_file():
                content = hashlib.sha256(path.read_bytes()).hexdigest()
            else:
                content = None
            found[path.relative_to(top).as_posix()] = (info.st_mode, content)
    return found


class InitBase(unittest.TestCase):
    def scratch(self):
        path = Path(tempfile.mkdtemp(prefix="aat-init-")).resolve()
        self.addCleanup(shutil.rmtree, str(path), True)
        return path

    def project(self, existing=None, name="CLAUDE.md"):
        root = self.scratch() / "app"
        root.mkdir()
        if existing is not None:
            target = root / name
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(existing.encode("utf-8") if isinstance(existing, str)
                               else existing)
        return root

    def run_init(self, root, dry_run=False):
        return init_project.run(root, dry_run=dry_run, toolkit_version="9.9.9",
                                toolkit_root=ROOT)

    def cli(self, *args):
        env = {k: v for k, v in os.environ.items() if not k.startswith("PYTHON")}
        return subprocess.run([sys.executable, str(SCRIPTS / "aat.py"), "init"]
                              + [str(a) for a in args],
                              capture_output=True, text=True, env=env, timeout=120)

    def actions(self, report):
        return {a["path"]: a["action"] for a in report["actions"]}

    def assert_refused(self, root, message=None):
        before = snapshot(root.parent)
        with self.assertRaises(init_project.InitError) as caught:
            self.run_init(root)
        self.assertEqual(snapshot(root.parent), before)
        if message:
            self.assertIn(message, str(caught.exception))
        self.assertNotIn(str(root), str(caught.exception))
        done = self.cli("--root", root)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual(done.stdout, "")
        self.assertTrue(done.stderr.startswith("aat: "), done.stderr)
        self.assertNotIn(str(root), done.stderr)
        self.assertEqual(snapshot(root.parent), before)


class GreenfieldCase(InitBase):
    def test_empty_directory_gets_claude_md_and_config(self):
        root = self.project()
        report = self.run_init(root)
        self.assertEqual(self.actions(report),
                         {"CLAUDE.md": "create", ".aat/config.json": "create"})
        self.assertEqual(report["written"], ["CLAUDE.md", ".aat/config.json"])
        self.assertFalse(report["dryRun"])
        self.assertEqual(report["project"]["kind"], "greenfield")
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(BEGIN + "\n"))
        self.assertTrue(text.endswith(END + "\n"))
        self.assertIn("android-select-architecture", text)
        self.assertIn("9.9.9", text)
        config = json.loads((root / ".aat" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config, {"schemaVersion": 1, "createdBy": "aat init",
                                  "toolkitVersion": "9.9.9", "claudeMd": "CLAUDE.md"})
        self.assertEqual(sorted(snapshot(root)), [".aat", ".aat/config.json", "CLAUDE.md"])

    def test_android_project_is_inspected_and_left_alone(self):
        root = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, str(root), True)
        before = snapshot(root)
        report = self.run_init(root)
        self.assertEqual(report["project"]["kind"], "android-gradle")
        self.assertIn(":app", report["project"]["modules"])
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("found %d Gradle module(s)" % len(report["project"]["modules"]), text)
        after = snapshot(root)
        for path in ("CLAUDE.md", ".aat", ".aat/config.json"):
            after.pop(path)
        self.assertEqual(after, before)

    def test_section_has_no_absolute_path_or_date(self):
        root = self.project()
        self.run_init(root)
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertNotIn(str(root), text)
        self.assertNotRegex(text, r"\d{4}-\d{2}-\d{2}")


class PreservationCase(InitBase):
    def test_existing_claude_md_is_appended_to_byte_for_byte(self):
        root = self.project(USER_TEXT)
        report = self.run_init(root)
        self.assertEqual(self.actions(report)["CLAUDE.md"], "append")
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(USER_TEXT + "\n" + BEGIN + "\n"))
        self.assertEqual(text.count(BEGIN), 1)

    def test_text_after_the_section_and_inside_edits_are_handled(self):
        tail = "\n## Later notes\n\nkeep this too\n"
        root = self.project(USER_TEXT)
        self.run_init(root)
        path = root / "CLAUDE.md"
        text = path.read_text(encoding="utf-8")
        edited = text.replace("## Android toolkit assets", "## Edited by hand") + tail
        path.write_text(edited, encoding="utf-8")
        report = self.run_init(root)
        self.assertEqual(self.actions(report)["CLAUDE.md"], "update")
        self.assertEqual(path.read_text(encoding="utf-8"), text + tail)

    def test_file_without_final_newline_keeps_its_text(self):
        root = self.project("no newline at end")
        self.run_init(root)
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith("no newline at end\n\n" + BEGIN))

    def test_crlf_file_keeps_crlf(self):
        original = "# App\r\n\r\nWindows text\r\n"
        root = self.project(original)
        self.run_init(root)
        data = (root / "CLAUDE.md").read_bytes().decode("utf-8")
        self.assertTrue(data.startswith(original))
        self.assertNotIn("\n", data.replace("\r\n", ""))
        self.assertEqual(self.actions(self.run_init(root))["CLAUDE.md"], "unchanged")

    def test_empty_existing_file_is_appended_not_created(self):
        root = self.project("")
        report = self.run_init(root)
        self.assertEqual(self.actions(report)["CLAUDE.md"], "append")

    def test_dot_claude_claude_md_is_used_when_it_is_the_only_one(self):
        root = self.project(USER_TEXT, name=".claude/CLAUDE.md")
        report = self.run_init(root)
        self.assertEqual(self.actions(report), {".claude/CLAUDE.md": "append",
                                                ".aat/config.json": "create"})
        self.assertFalse((root / "CLAUDE.md").exists())
        text = (root / ".claude" / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(USER_TEXT))
        config = json.loads((root / ".aat" / "config.json").read_text(encoding="utf-8"))
        self.assertEqual(config["claudeMd"], ".claude/CLAUDE.md")

    def test_root_claude_md_wins_over_dot_claude(self):
        root = self.project(USER_TEXT)
        (root / ".claude").mkdir()
        (root / ".claude" / "CLAUDE.md").write_text("other\n", encoding="utf-8")
        report = self.run_init(root)
        self.assertEqual(self.actions(report)["CLAUDE.md"], "append")
        self.assertEqual((root / ".claude" / "CLAUDE.md").read_text(encoding="utf-8"),
                         "other\n")

    def test_existing_config_is_never_changed(self):
        root = self.project()
        (root / ".aat").mkdir()
        (root / ".aat" / "config.json").write_text('{"mine": true}\n', encoding="utf-8")
        report = self.run_init(root)
        self.assertEqual(self.actions(report)[".aat/config.json"], "unchanged")
        self.assertEqual((root / ".aat" / "config.json").read_text(encoding="utf-8"),
                         '{"mine": true}\n')

    def test_file_mode_is_kept_on_update(self):
        root = self.project(USER_TEXT)
        (root / "CLAUDE.md").chmod(0o600)
        self.run_init(root)
        self.assertEqual((root / "CLAUDE.md").stat().st_mode & 0o777, 0o600)
        self.assertEqual(sorted(p.name for p in root.iterdir()), [".aat", "CLAUDE.md"])


class IdempotencyCase(InitBase):
    def test_second_run_changes_nothing(self):
        for existing in (None, USER_TEXT):
            with self.subTest(existing=existing is not None):
                root = self.project(existing)
                self.run_init(root)
                before = snapshot(root)
                report = self.run_init(root)
                self.assertEqual(set(self.actions(report).values()), {"unchanged"})
                self.assertEqual(report["written"], [])
                self.assertEqual(snapshot(root), before)
                text = (root / "CLAUDE.md").read_text(encoding="utf-8")
                self.assertEqual((text.count(BEGIN), text.count(END)), (1, 1))

    def test_cli_twice_reports_nothing_to_change(self):
        root = self.project(USER_TEXT)
        self.assertEqual(self.cli("--root", root).returncode, 0)
        done = self.cli("--root", root)
        self.assertEqual(done.returncode, 0, done.stderr)
        self.assertIn("unchanged CLAUDE.md", done.stdout)
        self.assertIn("nothing to change", done.stdout)

    def test_new_toolkit_version_refreshes_only_the_section(self):
        root = self.project(USER_TEXT)
        self.run_init(root)
        report = init_project.run(root, toolkit_version="10.0.0", toolkit_root=ROOT)
        self.assertEqual(self.actions(report), {"CLAUDE.md": "update",
                                                ".aat/config.json": "unchanged"})
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertTrue(text.startswith(USER_TEXT))
        self.assertIn("10.0.0", text)
        self.assertNotIn("9.9.9", text)
        self.assertEqual(text.count(BEGIN), 1)


class DryRunCase(InitBase):
    def test_dry_run_writes_nothing(self):
        for existing in (None, USER_TEXT):
            for fmt in ("text", "json"):
                with self.subTest(existing=existing is not None, format=fmt):
                    root = self.project(existing)
                    before = snapshot(root.parent)
                    done = self.cli("--root", root, "--dry-run", "--format", fmt)
                    self.assertEqual(done.returncode, 0, done.stderr)
                    self.assertEqual(done.stderr, "")
                    self.assertEqual(snapshot(root.parent), before)

    def test_dry_run_in_process_writes_nothing_and_matches_the_real_plan(self):
        root = self.project(USER_TEXT)
        before = snapshot(root)
        planned = self.run_init(root, dry_run=True)
        self.assertEqual(snapshot(root), before)
        self.assertTrue(planned["dryRun"])
        self.assertEqual(planned["written"], [])
        applied = self.run_init(root)
        self.assertEqual(planned["actions"], applied["actions"])
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"),
                         planned["actions"][0]["content"])

    def test_text_dry_run_shows_every_planned_line(self):
        root = self.project(USER_TEXT)
        done = self.cli("--root", root, "--dry-run")
        lines = done.stdout.splitlines()
        self.assertEqual(lines[0], "init (dry run)")
        self.assertIn("  append CLAUDE.md", lines)
        self.assertIn("  create .aat/config.json", lines)
        self.assertIn("    | " + BEGIN, lines)
        self.assertIn("    | " + END, lines)
        self.assertIn('    |   "createdBy": "aat init",', lines)
        self.assertEqual(lines[-1], "nothing written (dry run)")


class JsonCase(InitBase):
    def test_json_document(self):
        root = self.project(USER_TEXT)
        done = self.cli("--root", root, "--dry-run", "--format", "json")
        document = json.loads(done.stdout)
        self.assertEqual(document["schemaVersion"], 1)
        self.assertEqual(document["tool"], "aat init")
        self.assertIs(document["ok"], True)
        self.assertIs(document["dryRun"], True)
        self.assertEqual(document["written"], [])
        self.assertEqual(document["markers"], {"begin": BEGIN, "end": END})
        self.assertEqual([(a["path"], a["action"]) for a in document["actions"]],
                         [("CLAUDE.md", "append"), (".aat/config.json", "create")])
        section = document["actions"][0]
        self.assertEqual(section["section"][0], BEGIN)
        self.assertEqual(section["section"][-1], END)
        self.assertTrue(section["content"].startswith(USER_TEXT))
        self.assertEqual(json.loads(document["actions"][1]["content"])["createdBy"],
                         "aat init")
        self.assertNotIn(str(root), done.stdout)

    def test_json_after_apply_lists_written_files(self):
        root = self.project()
        done = self.cli("--root", root, "--format", "json")
        self.assertEqual(done.returncode, 0, done.stderr)
        document = json.loads(done.stdout)
        self.assertIs(document["dryRun"], False)
        self.assertEqual(document["written"], ["CLAUDE.md", ".aat/config.json"])
        again = json.loads(self.cli("--root", root, "--format", "json").stdout)
        self.assertEqual(again["written"], [])
        self.assertTrue(all(a["content"] is None for a in again["actions"]))


class PathSafetyCase(InitBase):
    def test_relative_problem(self):
        for value in ("", ".", "..", "../x", "a/../b", "/etc/passwd", "a//b", "a/./b",
                      "a\\b", "a\x00b", None):
            with self.subTest(value=value):
                self.assertIsNotNone(init_project.relative_problem(value))
        for value in ("CLAUDE.md", ".claude/CLAUDE.md", ".aat/config.json"):
            self.assertIsNone(init_project.relative_problem(value))

    def test_target_refuses_traversal(self):
        root = self.project()
        for value in ("../outside", "../app/CLAUDE.md", "/tmp/x"):
            with self.subTest(value=value), self.assertRaises(init_project.InitError):
                init_project.target(root, value)

    def test_claude_md_link_out_of_the_root_is_refused(self):
        root = self.project()
        outside = root.parent / "outside.md"
        outside.write_text("private\n", encoding="utf-8")
        (root / "CLAUDE.md").symlink_to(outside)
        self.assert_refused(root, "CLAUDE.md is a link")
        self.assertEqual(outside.read_text(encoding="utf-8"), "private\n")

    def test_aat_link_is_refused_before_claude_md_is_written(self):
        root = self.project(USER_TEXT)
        elsewhere = root.parent / "elsewhere"
        elsewhere.mkdir()
        (root / ".aat").symlink_to(elsewhere, target_is_directory=True)
        self.assert_refused(root, ".aat is a link")
        self.assertEqual(list(elsewhere.iterdir()), [])

    def test_aat_file_is_refused(self):
        root = self.project()
        (root / ".aat").write_text("x", encoding="utf-8")
        self.assert_refused(root, "not a directory")

    def test_config_link_is_refused(self):
        root = self.project()
        (root / ".aat").mkdir()
        (root / ".aat" / "config.json").symlink_to(root.parent / "missing.json")
        self.assert_refused(root, "is a link")

    def test_dot_claude_link_is_refused(self):
        root = self.project()
        elsewhere = root.parent / "shared-config"
        elsewhere.mkdir()
        (elsewhere / "CLAUDE.md").write_text("shared\n", encoding="utf-8")
        (root / ".claude").symlink_to(elsewhere, target_is_directory=True)
        self.assert_refused(root, ".claude is a link")

    def test_claude_md_directory_is_refused(self):
        root = self.project()
        (root / "CLAUDE.md").mkdir()
        self.assert_refused(root, "not a regular file")

    def test_broken_markers_are_refused(self):
        for text in (USER_TEXT + BEGIN + "\n", USER_TEXT + END + "\n",
                     END + "\n" + BEGIN + "\n",
                     (BEGIN + "\nx\n" + END + "\n") * 2):
            with self.subTest(text=text):
                self.assert_refused(self.project(text), "markers")

    def test_non_utf8_and_oversized_claude_md_are_refused(self):
        self.assert_refused(self.project(b"\xff\xfe bad"), "not UTF-8")
        big = "x" * (init_project.MAX_CLAUDE_BYTES + 1)
        self.assert_refused(self.project(big), "too large")

    def test_toolkit_root_is_refused(self):
        before = snapshot(ROOT / ".claude")
        with self.assertRaises(init_project.InitError):
            self.run_init(ROOT)
        done = self.cli("--root", ROOT, "--dry-run")
        self.assertEqual(done.returncode, 2)
        self.assertIn("toolkit itself", done.stderr)
        self.assertFalse((ROOT / "CLAUDE.md").exists())
        self.assertEqual(snapshot(ROOT / ".claude"), before)

    def test_missing_or_file_root_exits_2(self):
        base = self.scratch()
        (base / "file").write_text("x", encoding="utf-8")
        for root in (base / "missing", base / "file"):
            with self.subTest(root=root.name):
                done = self.cli("--root", root)
                self.assertEqual(done.returncode, 2)
                self.assertNotIn(str(base), done.stderr)

    def test_linked_root_is_resolved(self):
        root = self.project(USER_TEXT)
        link = root.parent / "link"
        link.symlink_to(root, target_is_directory=True)
        self.assertEqual(self.cli("--root", link).returncode, 0)
        self.assertTrue((root / ".aat" / "config.json").is_file())

    def test_leftover_temporary_file_is_kept_and_nothing_replaced(self):
        root = self.project(USER_TEXT)
        leftover = root / ".CLAUDE.md.aat-init.tmp"
        leftover.write_text("someone else's\n", encoding="utf-8")
        done = self.cli("--root", root)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), USER_TEXT)
        self.assertEqual(leftover.read_text(encoding="utf-8"), "someone else's\n")

    def test_link_put_in_place_after_the_plan_is_refused(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        outside = root.parent / "outside.md"
        outside.write_text("private\n", encoding="utf-8")
        (root / "CLAUDE.md").unlink()
        (root / "CLAUDE.md").symlink_to(outside)
        with self.assertRaises(init_project.InitError):
            init_project.apply(root, report)
        self.assertEqual(outside.read_text(encoding="utf-8"), "private\n")


class SourceCase(unittest.TestCase):
    def test_no_process_or_network_and_justified_writes(self):
        facts = security_audit.script_facts(
            (SCRIPTS / "init_project.py").read_text(encoding="utf-8"))
        self.assertEqual((facts["processes"], facts["network"]), ([], []))
        self.assertTrue(facts["writes"])
        self.assertIn("writes", security_audit.SCRIPT_JUSTIFICATIONS["init_project"])

    def test_respects_import_boundaries(self):
        self.assertEqual(boundaries.classify("init_project"), "android")
        source = (SCRIPTS / "init_project.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("init_project", source), [])

    def test_cli_registers_init(self):
        parser = aat.build_parser()
        args = parser.parse_args(["init", "--root", ".", "--dry-run", "--format", "json"])
        self.assertIs(args.handler, aat.run_init)
        self.assertTrue(args.dry_run)


if __name__ == "__main__":
    unittest.main()
