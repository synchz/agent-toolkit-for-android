#!/usr/bin/env python3
"""Tests of scripts/init_project.py and `aat init`.

Usage:
    python -m unittest scripts.test_init -v

Every test works in temporary directories: a greenfield directory, a copy of
a discovery fixture, and projects with an existing CLAUDE.md. Covered: the
managed section is created, appended or refreshed while every byte outside
its markers is kept; running twice changes nothing; --dry-run writes nothing
in either format, and its text output is a unified diff; the JSON document;
links, hard links, FIFOs, files in place of directories, paths that leave the
root, broken markers, leftover temporary files, files over the size limit
before or after the change and the toolkit root are refused with nothing
written. A plan is bound to what it read: a CLAUDE.md edited, a root link
retargeted or a parent directory substituted between plan() and apply() is
refused. A report whose actions were edited after plan() is refused with
nothing written. A CLAUDE.md replaced right before the replacement syscall is
put back where the Linux exchange is available. A replacement is written
through a 0600 temporary file that is removed when the write fails. No
network. Standard library only.
"""

import copy
import dataclasses
import hashlib
import json
import os
import shutil
import subprocess
import sys
import tempfile
import threading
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

    def test_section_names_the_full_entry_point(self):
        root = self.project()
        self.run_init(root)
        text = (root / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("`python3 <toolkit>/scripts/aat.py init`", text)
        fixture = materialize("multi-kts")
        self.addCleanup(shutil.rmtree, str(fixture), True)
        self.run_init(fixture)
        text = (fixture / "CLAUDE.md").read_text(encoding="utf-8")
        self.assertIn("`python3 <toolkit>/scripts/aat.py inspect --root .`", text)
        for line in text.splitlines()[1:-1]:  # the markers keep their wording
            self.assertNotRegex(line, r"`aat ")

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

    def test_cr_only_file_keeps_cr(self):
        original = "# App\r\rOld Mac text\r"
        root = self.project(original)
        self.run_init(root)
        data = (root / "CLAUDE.md").read_bytes().decode("utf-8")
        self.assertTrue(data.startswith(original + "\r" + BEGIN + "\r"))
        self.assertNotIn("\n", data)
        self.assertTrue(data.endswith(END + "\r"))
        self.assertEqual(self.actions(self.run_init(root))["CLAUDE.md"], "unchanged")

    def test_cr_only_managed_section_is_refreshed_in_place(self):
        root = self.project("# App\r")
        self.run_init(root)
        path = root / "CLAUDE.md"
        path.write_bytes(path.read_bytes().replace(b"## Android toolkit assets",
                                                   b"## Edited") + b"tail\r")
        self.assertEqual(self.actions(self.run_init(root))["CLAUDE.md"], "update")
        data = path.read_bytes().decode("utf-8")
        self.assertTrue(data.startswith("# App\r\r" + BEGIN + "\r"))
        self.assertTrue(data.endswith(END + "\rtail\r"))
        self.assertEqual(data.count(BEGIN), 1)
        self.assertNotIn("\n", data)

    def test_split_lines_breaks_only_at_lf_crlf_and_cr(self):
        text = "a\r\nb\rc\nd\x0ce\u2028f"
        self.assertEqual(init_project.split_lines(text),
                         ["a\r\n", "b\r", "c\n", "d\x0ce\u2028f"])
        self.assertEqual(init_project.split_lines(""), [])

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
        self.assertIn("    | --- a/CLAUDE.md", lines)
        self.assertIn("    | +++ b/CLAUDE.md", lines)
        self.assertIn("    | +" + BEGIN, lines)
        self.assertIn("    | +" + END, lines)
        self.assertIn('    | +  "createdBy": "aat init",', lines)
        self.assertEqual(lines[-1], "nothing written (dry run)")

    def test_text_dry_run_of_an_update_is_a_concise_diff(self):
        root = self.project(USER_TEXT)
        self.run_init(root)
        path = root / "CLAUDE.md"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "## Android toolkit assets", "## Edited by hand"), encoding="utf-8")
        done = self.cli("--root", root, "--dry-run")
        self.assertEqual(done.returncode, 0, done.stderr)
        lines = done.stdout.splitlines()
        self.assertIn("  update CLAUDE.md", lines)
        self.assertIn("    | -## Edited by hand", lines)
        self.assertIn("    | +## Android toolkit assets", lines)
        self.assertTrue(any(line.startswith("    | @@ ") for line in lines))
        # Only the change and one line of context, not the whole file.
        self.assertNotIn("# My app", done.stdout)
        self.assertNotIn("| Command | Use |", done.stdout)
        self.assertIn("  unchanged .aat/config.json", lines)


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

    def test_json_privacy_is_documented(self):
        parser = aat.build_parser()
        commands = next(a for a in parser._actions if a.choices and "init" in a.choices)
        help_text = commands.choices["init"].format_help()
        self.assertIn("CLAUDE.md", help_text.split("--format", 1)[1])
        cli_doc = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        section = cli_doc.split("## init", 1)[1].split("\n## ", 1)[0]
        self.assertIn("confidential", section)
        self.assertIn("public logs", section)
        # The text diff of a change shows a line of the existing text as context.
        self.assertIn("text output of a change", section)
        self.assertIn("context", help_text.split("--format", 1)[1])
        self.assertIn("confidential", init_project.diff_lines.__doc__)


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

    def test_leftover_temporary_file_is_named_kept_and_nothing_replaced(self):
        for name, temporary in (("CLAUDE.md", ".CLAUDE.md.aat-init.tmp"),
                                (".claude/CLAUDE.md", ".CLAUDE.md.aat-init.tmp"),
                                ("CLAUDE.md", ".CLAUDE.md.aat-init.0123456789abcdef.tmp")):
            with self.subTest(name=name, temporary=temporary):
                root = self.project(USER_TEXT, name=name)
                leftover = (root / name).with_name(temporary)
                leftover.write_text("someone else's\n", encoding="utf-8")
                shown = name.replace("CLAUDE.md", temporary)
                self.assert_refused(root, shown + " is left over")
                done = self.cli("--root", root, "--dry-run")
                self.assertEqual(done.returncode, 2)
                self.assertIn(shown, done.stderr)
                self.assertEqual((root / name).read_text(encoding="utf-8"), USER_TEXT)
                self.assertEqual(leftover.read_text(encoding="utf-8"), "someone else's\n")

    def test_leftover_temporary_file_does_not_block_an_unchanged_run(self):
        root = self.project(USER_TEXT)
        self.run_init(root)
        (root / ".CLAUDE.md.aat-init.tmp").write_text("x\n", encoding="utf-8")
        report = self.run_init(root)
        self.assertEqual(set(self.actions(report).values()), {"unchanged"})

    def test_hard_linked_claude_md_is_refused(self):
        root = self.project()
        outside = root.parent / "shared.md"
        outside.write_text("shared\n", encoding="utf-8")
        os.link(outside, root / "CLAUDE.md")
        self.assert_refused(root, "hard link")
        self.assertEqual(outside.read_text(encoding="utf-8"), "shared\n")

    def test_dot_claude_file_is_refused(self):
        root = self.project()
        (root / ".claude").write_text("not a directory\n", encoding="utf-8")
        self.assert_refused(root, ".claude exists and is not a directory")

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs FIFOs")
    def test_claude_md_fifo_is_refused_without_blocking(self):
        root = self.project()
        os.mkfifo(root / "CLAUDE.md")
        done = subprocess.run([sys.executable, str(SCRIPTS / "aat.py"), "init", "--root",
                               str(root)], capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 2, done.stderr)
        self.assertIn("not a regular file", done.stderr)
        self.assert_refused(root, "not a regular file")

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


class PlanBindingCase(InitBase):
    """apply() refuses a plan whose root, directories or CLAUDE.md changed."""

    def plan(self, root):
        return init_project.plan(root, "9.9.9", ROOT)

    def assert_apply_refused(self, root, report, message, watched):
        before = snapshot(watched)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn(message, str(caught.exception))
        self.assertNotIn(str(watched), str(caught.exception))
        self.assertEqual(snapshot(watched), before)

    def test_concurrent_edit_of_claude_md_is_refused(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        edited = USER_TEXT + "A line written by someone else.\n"
        (root / "CLAUDE.md").write_text(edited, encoding="utf-8")
        self.assert_apply_refused(root, report, "CLAUDE.md changed after the plan", root)
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), edited)
        self.assertFalse((root / ".aat").exists())

    def test_same_size_edit_with_restored_mtime_is_refused(self):
        root = self.project(USER_TEXT)
        path = root / "CLAUDE.md"
        info = path.stat()
        report = self.plan(root)
        path.write_text(USER_TEXT.replace("My app", "My APP"), encoding="utf-8")
        os.utime(path, ns=(info.st_atime_ns, info.st_mtime_ns))
        self.assertEqual(path.stat().st_size, info.st_size)
        self.assert_apply_refused(root, report, "changed after the plan", root)

    def test_claude_md_replaced_by_another_file_is_refused(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        other = root / "other.md"
        other.write_text(USER_TEXT, encoding="utf-8")
        os.replace(other, root / "CLAUDE.md")
        self.assert_apply_refused(root, report, "changed after the plan", root)

    def test_retargeted_root_link_is_refused(self):
        first = self.project(USER_TEXT)
        second = first.parent / "second"
        second.mkdir()
        (second / "CLAUDE.md").write_text("# Another project\n", encoding="utf-8")
        link = first.parent / "current"
        link.symlink_to(first, target_is_directory=True)
        report = self.plan(link)
        link.unlink()
        link.symlink_to(second, target_is_directory=True)
        self.assert_apply_refused(link, report, "not the directory that was planned",
                                  first.parent)
        self.assertEqual((second / "CLAUDE.md").read_text(encoding="utf-8"),
                         "# Another project\n")
        self.assertEqual((first / "CLAUDE.md").read_text(encoding="utf-8"), USER_TEXT)

    def test_other_root_given_to_apply_is_refused(self):
        first, second = self.project(USER_TEXT), self.project(USER_TEXT)
        report = self.plan(first)
        self.assert_apply_refused(second, report, "not the directory that was planned",
                                  second)

    def test_parent_directory_swapped_for_a_link_is_refused(self):
        root = self.project(USER_TEXT, name=".claude/CLAUDE.md")
        outside = root.parent / "outside"
        outside.mkdir()
        (outside / "CLAUDE.md").write_text(USER_TEXT, encoding="utf-8")
        report = self.plan(root)
        (root / ".claude").rename(root / ".claude-old")
        (root / ".claude").symlink_to(outside, target_is_directory=True)
        self.assert_apply_refused(root, report, ".claude is a link", root.parent)

    def test_parent_directory_swapped_for_another_directory_is_refused(self):
        root = self.project(USER_TEXT, name=".claude/CLAUDE.md")
        report = self.plan(root)
        (root / ".claude").rename(root / ".claude-old")
        (root / ".claude").mkdir()
        shutil.copy2(root / ".claude-old" / "CLAUDE.md", root / ".claude" / "CLAUDE.md")
        self.assert_apply_refused(root, report, "parent directory of .claude/CLAUDE.md "
                                  "changed", root)

    def test_aat_directory_created_after_the_plan_is_refused(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        (root / ".aat").mkdir()
        self.assert_apply_refused(root, report, "changed after the plan", root)
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), USER_TEXT)

    def test_parent_swapped_during_the_write_is_not_followed(self):
        # The write goes through the descriptor of the directory that was
        # checked, so a link put in its place mid-write leads nowhere, and the
        # moved directory is not written either: the run is refused.
        root = self.project(USER_TEXT, name=".claude/CLAUDE.md")
        outside = root.parent / "outside"
        outside.mkdir()
        (outside / "CLAUDE.md").write_text("outside\n", encoding="utf-8")
        report = self.plan(root)
        real = init_project._write_all

        def swap_then_write(descriptor, data):
            if (root / ".claude").is_dir() and not (root / ".claude").is_symlink():
                (root / ".claude").rename(root / ".claude-old")
                (root / ".claude").symlink_to(outside, target_is_directory=True)
            real(descriptor, data)
        init_project._write_all = swap_then_write
        self.addCleanup(setattr, init_project, "_write_all", real)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn("moved during the run", str(caught.exception))
        self.assertEqual(sorted(p.name for p in outside.iterdir()), ["CLAUDE.md"])
        self.assertEqual((outside / "CLAUDE.md").read_text(encoding="utf-8"), "outside\n")
        self.assertEqual(sorted(p.name for p in (root / ".claude-old").iterdir()),
                         ["CLAUDE.md"])
        self.assertEqual((root / ".claude-old" / "CLAUDE.md").read_text(encoding="utf-8"),
                         USER_TEXT)
        self.assertFalse((root / ".aat").exists())

    def test_report_without_binding_is_refused(self):
        root = self.project(USER_TEXT)
        report = dict(self.plan(root))
        self.assert_apply_refused(root, report, "not made by plan()", root)

    @unittest.skipUnless(hasattr(os, "mkfifo"), "needs FIFOs")
    def test_fifo_put_in_place_after_the_plan_does_not_block(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        (root / "CLAUDE.md").unlink()
        os.mkfifo(root / "CLAUDE.md")
        outcome = []

        def attempt():
            try:
                init_project.apply(root, report)
            except init_project.InitError as exc:
                outcome.append(str(exc))
        worker = threading.Thread(target=attempt, daemon=True)
        worker.start()
        worker.join(30)
        self.assertFalse(worker.is_alive(), "apply() blocked on a FIFO")
        self.assertEqual(len(outcome), 1)
        self.assertIn("not a regular file", outcome[0])


class TemporaryFileCase(InitBase):
    def test_temporary_file_is_0600_and_empty_before_content_is_written(self):
        for mode in (0o600, 0o640, 0o644):
            with self.subTest(mode=oct(mode)):
                root = self.project(USER_TEXT)
                (root / "CLAUDE.md").chmod(mode)
                report = init_project.plan(root, "9.9.9", ROOT)
                real, seen = init_project._write_all, []

                def record(descriptor, data):
                    info = os.fstat(descriptor)
                    seen.append((info.st_mode & 0o777, info.st_size))
                    real(descriptor, data)
                init_project._write_all = record
                try:
                    init_project.apply(root, report)
                finally:
                    init_project._write_all = real
                # The first write is the CLAUDE.md replacement, the second the new config.
                self.assertEqual(seen[0], (0o600, 0))
                self.assertEqual((root / "CLAUDE.md").stat().st_mode & 0o777, mode)
                self.assertEqual((root / "CLAUDE.md").stat().st_nlink, 1)
                self.assertEqual(temporaries(root), [])

    def test_failed_write_removes_the_temporary_file(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        real = init_project._write_all

        def fail(descriptor, data):
            real(descriptor, data[:10])
            raise OSError("no space left")
        init_project._write_all = fail
        self.addCleanup(setattr, init_project, "_write_all", real)
        with self.assertRaises(OSError):
            init_project.apply(root, report)
        self.assertEqual(sorted(p.name for p in root.iterdir()), ["CLAUDE.md"])
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), USER_TEXT)

    def test_failed_rename_removes_the_temporary_file(self):
        def fail(*args, real, **kwargs):
            raise OSError("rename failed")
        for mode in ("exchange", "rename"):
            with self.subTest(mode=mode):
                root = self.project(USER_TEXT)
                report = init_project.plan(root, "9.9.9", ROOT)
                with replacement_mode(mode, fail):
                    with self.assertRaises(OSError):
                        init_project.apply(root, report)
                self.assertEqual(sorted(p.name for p in root.iterdir()), ["CLAUDE.md"])
                self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"),
                                 USER_TEXT)


class replacement_mode:
    """Run apply() with the replacement of CLAUDE.md done by the Linux
    exchange ("exchange") or by the rename fallback ("rename"), with wrapper,
    when given, called in place of that operation with the real one as its
    `real` keyword argument."""

    def __init__(self, mode, wrapper=None):
        self.mode, self.wrapper = mode, wrapper

    def __enter__(self):
        self.saved_exchange = init_project._exchange
        self.saved_rename = init_project.os.rename
        wrapper, real_exchange, real_rename = (self.wrapper, self.saved_exchange,
                                               self.saved_rename)
        if self.mode == "exchange":
            if wrapper is not None:
                init_project._exchange = lambda *a: wrapper(*a, real=real_exchange)
        else:
            init_project._exchange = lambda *a: False
            if wrapper is not None:
                init_project.os.rename = lambda *a, **k: wrapper(*a, real=real_rename, **k)
        return self

    def __exit__(self, *exc):
        init_project._exchange = self.saved_exchange
        init_project.os.rename = self.saved_rename
        return False


def exchange_supported(directory):
    """True when renameat2(RENAME_EXCHANGE) works in directory."""
    first, second = Path(directory, "exchange-a"), Path(directory, "exchange-b")
    first.write_text("a")
    second.write_text("b")
    descriptor = os.open(directory, os.O_RDONLY)
    try:
        return init_project._exchange(descriptor, first.name, second.name)
    except OSError:
        return False
    finally:
        os.close(descriptor)
        first.unlink()
        second.unlink()


def temporaries(top):
    """Every aat init temporary name under top."""
    return sorted(p.relative_to(top).as_posix() for p in Path(top).rglob("*")
                  if ".aat-init." in p.name)


class MovedOutOfRootCase(InitBase):
    """A directory moved out of the root mid-run is never written as if it
    were still the planned one, and the run does not report success (B02)."""

    def patch(self, name, replacement):
        real = getattr(init_project, name)
        setattr(init_project, name, replacement)
        self.addCleanup(setattr, init_project, name, real)

    def test_dot_claude_moved_out_during_the_write_is_not_written(self):
        root = self.project(USER_TEXT, name=".claude/CLAUDE.md")
        moved = root.parent / "moved"
        report = init_project.plan(root, "9.9.9", ROOT)
        real = init_project._write_all

        def move_then_write(descriptor, data):
            if (root / ".claude").exists():
                os.rename(root / ".claude", moved)
            real(descriptor, data)
        self.patch("_write_all", move_then_write)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn("moved during the run", str(caught.exception))
        self.assertIn("did not complete", str(caught.exception))
        self.assertNotIn(str(root.parent), str(caught.exception))
        self.assertEqual(sorted(p.name for p in moved.iterdir()), ["CLAUDE.md"])
        self.assertEqual((moved / "CLAUDE.md").read_text(encoding="utf-8"), USER_TEXT)
        self.assertEqual(sorted(p.name for p in root.iterdir()), [])

    def test_dot_claude_moved_out_after_the_rename_is_not_reported_as_written(self):
        for mode in ("exchange", "rename"):
            with self.subTest(mode=mode):
                root = self.project(USER_TEXT, name=".claude/CLAUDE.md")
                moved = root.parent / "moved"
                report = init_project.plan(root, "9.9.9", ROOT)
                done = []

                def replace_then_move(*args, real, **kwargs):
                    result = real(*args, **kwargs)
                    if not done:
                        done.append(1)
                        os.rename(root / ".claude", moved)
                    return result
                with replacement_mode(mode, replace_then_move):
                    with self.assertRaises(init_project.InitError) as caught:
                        init_project.apply(root, report)
                self.assertIn("moved during the run", str(caught.exception))
                self.assertFalse((root / ".aat").exists())
                self.assertEqual(temporaries(root.parent), [])

    def test_aat_moved_out_while_the_config_is_created_is_not_written(self):
        root = self.project(USER_TEXT)
        moved = root.parent / "moved"
        report = init_project.plan(root, "9.9.9", ROOT)
        real, calls = init_project._write_all, []

        def move_then_write(descriptor, data):
            calls.append(1)
            if len(calls) == 2:
                os.rename(root / ".aat", moved)
            real(descriptor, data)
        self.patch("_write_all", move_then_write)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn("a directory of .aat/config.json moved", str(caught.exception))
        self.assertEqual(list(moved.iterdir()), [])
        self.assertFalse((root / ".aat").exists())

    def test_root_moved_during_the_write_is_not_reported_as_written(self):
        root = self.project(USER_TEXT)
        moved = root.parent / "moved"
        report = init_project.plan(root, "9.9.9", ROOT)
        real = init_project._write_all

        def move_then_write(descriptor, data):
            if root.exists():
                os.rename(root, moved)
            real(descriptor, data)
        self.patch("_write_all", move_then_write)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn("the root moved during the run", str(caught.exception))
        self.assertEqual((moved / "CLAUDE.md").read_text(encoding="utf-8"), USER_TEXT)
        self.assertEqual(temporaries(moved), [])


class TemporarySubstitutionCase(InitBase):
    """The temporary name is checked against the written file before and after
    publishing, and cleanup never removes a file put in its place (B06)."""

    def swap_temporaries(self, directory, target):
        for path in Path(directory).iterdir():
            if ".aat-init." in path.name:
                path.unlink()
                path.symlink_to(target)

    def projects(self):
        yield "update", self.project(USER_TEXT)
        yield "create", self.project()

    def test_temporary_names_are_random(self):
        names = {init_project._temporary_name("CLAUDE.md") for _ in range(50)}
        self.assertEqual(len(names), 50)
        for name in names:
            self.assertRegex(name, r"\A\.CLAUDE\.md\.aat-init\.[0-9a-f]{16}\.tmp\Z")

    def test_temporary_swapped_for_a_link_after_the_write_is_refused(self):
        for kind, root in self.projects():
            with self.subTest(kind=kind):
                before = (root / "CLAUDE.md").read_bytes() if kind == "update" else None
                evil = root.parent / "evil.md"
                evil.write_text("evil\n", encoding="utf-8")
                report = init_project.plan(root, "9.9.9", ROOT)
                real = init_project.os.fsync

                def fsync_then_swap(descriptor, root=root, evil=evil):
                    real(descriptor)
                    self.swap_temporaries(root, evil)
                init_project.os.fsync = fsync_then_swap
                try:
                    with self.assertRaises(init_project.InitError) as caught:
                        init_project.apply(root, report)
                finally:
                    init_project.os.fsync = real
                self.assertIn("temporary file of CLAUDE.md was replaced",
                              str(caught.exception))
                self.assertFalse((root / "CLAUDE.md").is_symlink())
                if before is None:
                    self.assertFalse((root / "CLAUDE.md").exists())
                else:
                    self.assertEqual((root / "CLAUDE.md").read_bytes(), before)
                self.assertEqual(evil.read_text(encoding="utf-8"), "evil\n")
                # The swapped-in link was not removed by the cleanup.
                swapped = [p for p in root.iterdir() if ".aat-init." in p.name]
                self.assertEqual(len(swapped), 1)
                self.assertTrue(swapped[0].is_symlink())
                self.assertFalse((root / ".aat").exists())

    def test_temporary_swapped_right_before_publishing_is_detected_after(self):
        for kind, root in self.projects():
            with self.subTest(kind=kind):
                evil = root.parent / "evil.md"
                evil.write_text("evil\n", encoding="utf-8")
                report = init_project.plan(root, "9.9.9", ROOT)
                real, calls = init_project._attached, []

                def swap_then_check(root_fd, relative, directory, root=root, evil=evil):
                    if not calls:
                        self.swap_temporaries(root, evil)
                    calls.append(relative)
                    real(root_fd, relative, directory)
                init_project._attached = swap_then_check
                try:
                    with self.assertRaises(init_project.InitError) as caught:
                        init_project.apply(root, report)
                finally:
                    init_project._attached = real
                self.assertIn("CLAUDE.md was replaced by another file",
                              str(caught.exception))
                self.assertIn("did not complete", str(caught.exception))
                self.assertEqual(evil.read_text(encoding="utf-8"), "evil\n")
                self.assertFalse((root / ".aat").exists())


class PartialWriteCase(InitBase):
    """A failed create leaves no partial file, and the next run recovers (B05)."""

    def fail_on(self, call):
        real, calls = init_project._write_all, []

        def write(descriptor, data):
            calls.append(1)
            if len(calls) == call:
                real(descriptor, data[:10])
                raise OSError(28, "No space left on device")
            real(descriptor, data)
        init_project._write_all = write
        self.addCleanup(setattr, init_project, "_write_all", real)
        return real

    def test_partial_create_leaves_nothing_and_the_next_run_recovers(self):
        cases = (("CLAUDE.md", None, 1, []),
                 (".aat/config.json", None, 2, ["CLAUDE.md"]),
                 (".aat/config.json", USER_TEXT, 2, ["CLAUDE.md"]))
        for relative, existing, call, left in cases:
            with self.subTest(relative=relative, existing=existing is not None):
                root = self.project(existing)
                real = self.fail_on(call)
                with self.assertRaises(OSError):
                    self.run_init(root)
                init_project._write_all = real
                self.assertEqual(sorted(p.name for p in root.iterdir()), left)
                self.assertEqual(temporaries(root), [])
                report = self.run_init(root)
                self.assertEqual(self.actions(report)[relative], "create")
                self.assertIn(relative, report["written"])
                config = json.loads((root / ".aat" / "config.json").read_text(
                    encoding="utf-8"))
                self.assertEqual(config["claudeMd"], "CLAUDE.md")
                text = (root / "CLAUDE.md").read_text(encoding="utf-8")
                self.assertEqual(text.count(BEGIN), 1)
                self.assertEqual(text.count(END), 1)
                if existing is not None:
                    self.assertTrue(text.startswith(USER_TEXT))
                again = self.run_init(root)
                self.assertEqual(set(self.actions(again).values()), {"unchanged"})

    def test_file_created_by_someone_else_during_the_write_is_kept(self):
        root = self.project()
        report = init_project.plan(root, "9.9.9", ROOT)
        real = init_project._write_all

        def write_then_compete(descriptor, data):
            real(descriptor, data)
            if not (root / "CLAUDE.md").exists():
                (root / "CLAUDE.md").write_text("theirs\n", encoding="utf-8")
        init_project._write_all = write_then_compete
        self.addCleanup(setattr, init_project, "_write_all", real)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn("CLAUDE.md appeared after the plan", str(caught.exception))
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), "theirs\n")
        self.assertEqual(temporaries(root), [])
        self.assertFalse((root / ".aat").exists())


class UnchangedBindingCase(InitBase):
    """Unchanged actions are checked against the plan too (N03)."""

    def onboarded(self):
        root = self.project(USER_TEXT)
        self.run_init(root)
        return root

    def assert_refused_apply(self, root, report, message):
        before = snapshot(root)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn(message, str(caught.exception))
        self.assertEqual(snapshot(root), before)

    def test_unchanged_config_removed_after_the_plan_is_refused(self):
        root = self.onboarded()
        report = init_project.plan(root, "9.9.10", ROOT)
        self.assertEqual(self.actions(report),
                         {"CLAUDE.md": "update", ".aat/config.json": "unchanged"})
        (root / ".aat" / "config.json").unlink()
        self.assert_refused_apply(root, report, ".aat/config.json disappeared")

    def test_unchanged_config_replaced_after_the_plan_is_refused(self):
        root = self.onboarded()
        report = init_project.plan(root, "9.9.10", ROOT)
        other = root / ".aat" / "other.json"
        other.write_text("{}\n", encoding="utf-8")
        os.replace(other, root / ".aat" / "config.json")
        self.assert_refused_apply(root, report, ".aat/config.json changed after the plan")

    def test_unchanged_claude_md_edited_after_the_plan_is_refused(self):
        root = self.onboarded()
        (root / ".aat" / "config.json").unlink()
        (root / ".aat").rmdir()
        report = init_project.plan(root, "9.9.9", ROOT)
        self.assertEqual(self.actions(report),
                         {"CLAUDE.md": "unchanged", ".aat/config.json": "create"})
        with (root / "CLAUDE.md").open("a", encoding="utf-8") as handle:
            handle.write("A line written by someone else.\n")
        self.assert_refused_apply(root, report, "CLAUDE.md changed after the plan")
        self.assertFalse((root / ".aat").exists())


class SizeLimitCase(InitBase):
    def block(self):
        """The managed section init writes into an empty greenfield project."""
        report = self.run_init(self.project(), dry_run=True)
        return report["actions"][0]["content"]

    def filler(self, total):
        """Existing text that makes the appended file exactly total bytes."""
        size = total - len(self.block().encode("utf-8")) - 1  # one blank line between
        return "x" * (size - 1) + "\n"

    def test_result_of_exactly_the_limit_is_written_and_idempotent(self):
        root = self.project(self.filler(init_project.MAX_CLAUDE_BYTES))
        report = self.run_init(root)
        self.assertEqual(self.actions(report)["CLAUDE.md"], "append")
        self.assertEqual((root / "CLAUDE.md").stat().st_size, init_project.MAX_CLAUDE_BYTES)
        before = snapshot(root)
        again = self.run_init(root)
        self.assertEqual(set(self.actions(again).values()), {"unchanged"})
        self.assertEqual(snapshot(root), before)

    def test_result_over_the_limit_is_refused_with_nothing_written(self):
        existing = self.filler(init_project.MAX_CLAUDE_BYTES + 1)
        self.assertLessEqual(len(existing), init_project.MAX_CLAUDE_BYTES)
        root = self.project(existing)
        self.assert_refused(root, "would be larger than 1 MiB")
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), existing)

    def test_update_that_grows_past_the_limit_is_refused(self):
        root = self.project(self.filler(init_project.MAX_CLAUDE_BYTES))
        self.run_init(root)
        before = snapshot(root.parent)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.run(root, toolkit_version="9.9.9-longer", toolkit_root=ROOT)
        self.assertIn("would be larger than 1 MiB", str(caught.exception))
        self.assertEqual(snapshot(root.parent), before)


class PlanIntegrityCase(InitBase):
    """apply() writes only what plan() produced: a report whose actions were
    edited after plan() is refused before anything is written, and the bound
    execution plan cannot be changed in place (B01)."""

    def plan(self, root):
        return init_project.plan(root, "9.9.9", ROOT)

    def assert_tampered_refused(self, root, report):
        before = snapshot(root.parent)
        with self.assertRaises(init_project.InitError) as caught:
            init_project.apply(root, report)
        self.assertIn("actions were changed after plan()", str(caught.exception))
        self.assertNotIn(str(root), str(caught.exception))
        self.assertEqual(snapshot(root.parent), before)

    def edits(self):
        def content(actions):
            actions[0]["content"] = "# Unexpected content\n"

        def config_content(actions):
            actions[1]["content"] = '{"unexpected": true}\n'

        def unchanged_content(actions):
            actions[1]["action"] = "create"
            actions[1]["content"] = "{}\n"

        def path(actions):
            actions[0]["path"] = ".claude/CLAUDE.md"

        def path_to_other_file(actions):
            actions[1]["path"] = "settings.gradle.kts"

        def kind(actions):
            actions[0]["action"] = "unchanged"
            actions[0]["content"] = None

        def kind_only(actions):
            actions[0]["action"] = "update"

        def order(actions):
            actions.reverse()

        def dropped(actions):
            del actions[1]

        def added(actions):
            actions.append(dict(actions[1], path="extra.md"))

        def wrong_type(actions):
            actions[0]["content"] = b"bytes"

        def missing_key(actions):
            del actions[0]["content"]
        return [content, config_content, unchanged_content, path, path_to_other_file, kind,
                kind_only, order, dropped, added, wrong_type, missing_key]

    def test_every_edit_of_the_actions_after_plan_is_refused_without_writes(self):
        for existing in (None, USER_TEXT):
            for edit in self.edits():
                with self.subTest(existing=existing is not None, edit=edit.__name__):
                    root = self.project(existing)
                    if existing is None:
                        (root / ".aat").mkdir()
                        (root / ".aat" / "config.json").write_text("{}\n", encoding="utf-8")
                    report = self.plan(root)
                    edit(report["actions"])
                    self.assert_tampered_refused(root, report)

    def test_replaced_actions_list_is_refused(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        report["actions"] = [dict(a) for a in report["actions"]]
        report["actions"][0]["content"] = "# Unexpected content\n"
        self.assert_tampered_refused(root, report)
        report["actions"] = "not a list"
        self.assert_tampered_refused(root, report)

    def test_untouched_report_still_applies_and_writes_the_planned_content(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        planned = report["actions"][0]["content"]
        report["dryRun"] = False  # presentation fields are not part of the binding
        self.assertEqual(init_project.apply(root, report), ["CLAUDE.md", ".aat/config.json"])
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), planned)

    def test_bound_execution_plan_is_immutable(self):
        root = self.project(USER_TEXT)
        binding = self.plan(root).binding
        with self.assertRaises(Exception):
            binding.steps[0].content = b"# Unexpected content\n"
        with self.assertRaises(Exception):
            binding.digest = "0" * 64
        with self.assertRaises(TypeError):
            binding.steps[0] = binding.steps[1]
        with self.assertRaises(TypeError):
            binding.targets["CLAUDE.md"] = binding.targets[".aat/config.json"]
        with self.assertRaises(Exception):
            binding.targets["CLAUDE.md"].sha256 = None

    def test_binding_that_is_not_a_plan_binding_is_refused(self):
        root = self.project(USER_TEXT)
        report = self.plan(root)
        for copied in (init_project.Plan(report), copy.copy(report), copy.deepcopy(report)):
            self.assertIsNone(copied.binding)
            before = snapshot(root.parent)
            with self.assertRaises(init_project.InitError) as caught:
                init_project.apply(root, copied)
            self.assertIn("not made by plan()", str(caught.exception))
            self.assertEqual(snapshot(root.parent), before)

    def test_binding_cannot_be_reassigned_or_replaced(self):
        """N01: another valid _Binding with a matching digest cannot take the
        place of the one plan() made for this report."""
        root = self.project(USER_TEXT)
        report = self.plan(root)
        original = report.binding
        other_root = self.project(USER_TEXT)
        other = self.plan(other_root).binding
        self.assertEqual(other.digest, original.digest)
        self.assertNotEqual(other.root, original.root)
        forged = dataclasses.replace(original, root=other.root)
        for replacement in (other, forged, None):
            with self.assertRaises(AttributeError):
                report.binding = replacement
            with self.assertRaises(AttributeError):
                object.__setattr__(report, "binding", replacement)
        vars(report)["binding"] = forged  # an instance dict does not shadow it
        self.assertIs(report.binding, original)
        with self.assertRaises(AttributeError):
            del report.binding
        self.assertEqual(init_project.apply(root, report), ["CLAUDE.md", ".aat/config.json"])
        self.assertIn(init_project.BEGIN, (root / "CLAUDE.md").read_text(encoding="utf-8"))
        self.assertNotIn(init_project.BEGIN,
                         (other_root / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_binding_is_made_once_per_plan(self):
        report = self.plan(self.project(USER_TEXT))
        with self.assertRaises(init_project.InitError):
            init_project._bind(report, report.binding)


class ConcurrentReplacementCase(InitBase):
    """A CLAUDE.md replaced by another process right before the replacement
    syscall runs is never overwritten silently where the Linux exchange is
    available, and the fallback's remaining window is the documented one (B02)."""

    CONCURRENT = "# Written by another process\n"

    def replace_target(self, root):
        other = root / "other.md"
        other.write_text(self.CONCURRENT, encoding="utf-8")
        os.rename(other, root / "CLAUDE.md")

    def setUp(self):
        probe = self.scratch()
        if not exchange_supported(probe):
            self.skipTest("renameat2(RENAME_EXCHANGE) is not available here")

    def run_with_syscall_hook(self, root, report, hook):
        """apply() with hook(root) called right before the real
        renameat2(RENAME_EXCHANGE) syscall that publishes CLAUDE.md."""
        loaded = init_project._load_renameat2()
        real, get_errno = loaded
        calls = []

        def syscall(*args):
            calls.append(args)
            if len(calls) == 1:
                hook(root)
            return real(*args)
        init_project._renameat2[:] = [(syscall, get_errno)]
        self.addCleanup(init_project._renameat2.__setitem__, slice(None), [loaded])
        try:
            return init_project.apply(root, report)
        finally:
            init_project._renameat2[:] = [loaded]

    def test_target_replaced_right_before_the_exchange_is_put_back(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        with self.assertRaises(init_project.InitError) as caught:
            self.run_with_syscall_hook(root, report, self.replace_target)
        self.assertIn("was replaced by another process", str(caught.exception))
        self.assertIn("put back", str(caught.exception))
        self.assertNotIn(str(root), str(caught.exception))
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), self.CONCURRENT)
        self.assertEqual(temporaries(root), [])
        self.assertFalse((root / ".aat").exists())

    def test_target_edited_in_place_right_before_the_exchange_is_put_back(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        edited = USER_TEXT + "A line written by someone else.\n"

        def edit(top):
            with open(top / "CLAUDE.md", "a", encoding="utf-8") as handle:
                handle.write("A line written by someone else.\n")
        with self.assertRaises(init_project.InitError):
            self.run_with_syscall_hook(root, report, edit)
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"), edited)
        self.assertEqual(temporaries(root), [])

    def test_unchanged_target_is_exchanged_and_the_old_file_removed(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        old = (root / "CLAUDE.md").stat()
        written = self.run_with_syscall_hook(root, report, lambda top: None)
        self.assertEqual(written, ["CLAUDE.md", ".aat/config.json"])
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"),
                         report["actions"][0]["content"])
        self.assertNotEqual((root / "CLAUDE.md").stat().st_ino, old.st_ino)
        self.assertEqual(temporaries(root), [])

    def test_replacement_during_the_write_is_caught_by_the_check_before_publishing(self):
        for mode in ("exchange", "rename"):
            with self.subTest(mode=mode):
                root = self.project(USER_TEXT)
                report = init_project.plan(root, "9.9.9", ROOT)
                real = init_project._write_all

                def replace_then_write(descriptor, data):
                    self.replace_target(root)
                    real(descriptor, data)
                init_project._write_all = replace_then_write
                try:
                    with replacement_mode(mode):
                        with self.assertRaises(init_project.InitError) as caught:
                            init_project.apply(root, report)
                finally:
                    init_project._write_all = real
                self.assertIn("changed after the plan", str(caught.exception))
                self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"),
                                 self.CONCURRENT)
                self.assertEqual(temporaries(root), [])

    def test_unsupported_exchange_falls_back_to_rename(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        loaded = init_project._load_renameat2()

        def unsupported(*args):
            return -1
        init_project._renameat2[:] = [(unsupported, lambda: init_project.errno.EINVAL)]
        try:
            written = init_project.apply(root, report)
        finally:
            init_project._renameat2[:] = [loaded]
        self.assertEqual(written, ["CLAUDE.md", ".aat/config.json"])
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"),
                         report["actions"][0]["content"])

    def test_rename_fallback_cannot_see_a_replacement_in_its_last_window(self):
        """The documented limitation: without the exchange, a file put at the
        target between the last check and os.rename() is overwritten and
        apply() reports success (B02)."""
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)

        def replace_then_rename(*args, real, **kwargs):
            # os.rename is patched here, so the replacement uses the real one.
            other = root / "other.md"
            other.write_text(self.CONCURRENT, encoding="utf-8")
            real(other, root / "CLAUDE.md")
            return real(*args, **kwargs)
        with replacement_mode("rename", replace_then_rename):
            written = init_project.apply(root, report)
        self.assertEqual(written, ["CLAUDE.md", ".aat/config.json"])
        self.assertEqual((root / "CLAUDE.md").read_text(encoding="utf-8"),
                         report["actions"][0]["content"])
        self.assertNotIn(self.CONCURRENT, (root / "CLAUDE.md").read_text(encoding="utf-8"))

    def test_documentation_states_the_rename_fallback_window(self):
        """B02: the module docstring and docs/cli.md say the same thing, and
        neither claims every swap in the last window is reported."""
        module = init_project.__doc__
        cli = (ROOT / "docs" / "cli.md").read_text(encoding="utf-8")
        flat = " ".join(cli.split())
        self.assertNotIn("never as success", module)
        self.assertNotIn("never as success", flat)
        self.assertIn("The rename fallback cannot", module)
        self.assertIn("apply() returns success", " ".join(module.split()))
        self.assertIn("where the C library and file system support it",
                      " ".join(module.split()))
        self.assertIn("reports success, exit 0", flat)
        self.assertIn("where the C library and the file system support it", flat)


class ParentCleanupCase(InitBase):
    def test_directory_whose_open_fails_after_mkdir_is_removed(self):
        root = self.project(USER_TEXT)
        report = init_project.plan(root, "9.9.9", ROOT)
        real = init_project.os.open

        def fail_on_new_directory(path, flags, *args, **kwargs):
            if path == ".aat" and flags & os.O_DIRECTORY:
                raise PermissionError("open failed")
            return real(path, flags, *args, **kwargs)
        init_project.os.open = fail_on_new_directory
        try:
            with self.assertRaises(OSError):
                init_project.apply(root, report)
        finally:
            init_project.os.open = real
        self.assertFalse((root / ".aat").exists())
        self.assertEqual(temporaries(root), [])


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
