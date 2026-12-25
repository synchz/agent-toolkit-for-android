#!/usr/bin/env python3
"""Tests of the plugin and manual steps in docs/installation.md.

Usage:
    python -m unittest scripts.test_installation_docs -v

The Bash blocks are extracted from the document and run as written against
temporary directories, so the text a consumer sees is what is tested. Only the
path placeholders are replaced. The plugin blocks run against a stub `claude`.
PowerShell blocks are not run; only their text is checked. No Claude Code, no
network. Standard library only.
"""

import hashlib
import os
import re
import shutil
import stat
import subprocess
import tempfile
import unittest
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DOC = ROOT / "docs" / "installation.md"
SKILL = ".claude/skills/android-select-architecture"
AGENT = ".claude/agents/android-architect.md"
PARENTS = {".claude", ".claude/skills", ".claude/agents"}
TOOLKIT_PLACEHOLDER = "<path to agent-toolkit-for-android>"
APP_PLACEHOLDER = "<path to your Android app repository>"
NEW_PLACEHOLDER = "<path to a clean clone of the revision you want>"
REFUSAL = "Destination already exists"
LINK_REFUSAL = "is a symbolic link"
PLUGIN = "agent-toolkit-for-android@agent-toolkit-for-android"
ADD = "plugin marketplace add %s --scope local"
INSTALL = "plugin install %s --scope local" % PLUGIN
UNINSTALL = "plugin uninstall %s --scope local" % PLUGIN
MARKETPLACE_REMOVE = (
    "plugin marketplace remove agent-toolkit-for-android --scope local")
LIST = "plugin list"

PARENT_CHECK = (
    'for DIR in "$APP/.claude" "$APP/.claude/skills" "$APP/.claude/agents"',
    '[ ! -L "$DIR" ]',
)
COPY_SHAPE = (
    'TOOLKIT="%s"' % TOOLKIT_PLACEHOLDER,
    'APP="%s"' % APP_PLACEHOLDER,
    'SKILL_SRC="$TOOLKIT/%s"' % SKILL,
    'AGENT_SRC="$TOOLKIT/%s"' % AGENT,
    'SKILL_DST="$APP/%s"' % SKILL,
    'AGENT_DST="$APP/%s"' % AGENT,
    '[ -e "$SKILL_DST" ]', '[ -L "$SKILL_DST" ]',
    '[ -e "$AGENT_DST" ]', '[ -L "$AGENT_DST" ]',
    'mkdir -p -- "$APP/.claude/skills" "$APP/.claude/agents" ||\n',
    'cp -R -- "$SKILL_SRC" "$SKILL_DST" || undo "$SKILL_DST"\n',
    'cp -- "$AGENT_SRC" "$AGENT_DST" || undo "$SKILL_DST" "$AGENT_DST"\n',
    REFUSAL,
) + PARENT_CHECK
REMOVAL_SHAPE = (
    'APP="%s"' % APP_PLACEHOLDER,
    'SKILL_DST="$APP/%s"' % SKILL,
    'AGENT_DST="$APP/%s"' % AGENT,
    'rm -r -- "$SKILL_DST" ||',
    'rm -- "$AGENT_DST" ||',
) + PARENT_CHECK
# Every filesystem change each block may make, in order.
COPY_COMMANDS = ['rm -rf -- "$@"', "mkdir -p --", "cp -R --", "cp --"]
REMOVAL_COMMANDS = ["rm -r --", "rm --"]
PLUGIN_BLOCKS = {
    "install": ("## Plugin install (local clone)",
                "TOOLKIT", TOOLKIT_PLACEHOLDER, (ADD, INSTALL, LIST)),
    "removal": ("Removal for the plugin path:",
                None, None, (UNINSTALL, MARKETPLACE_REMOVE, LIST)),
    "replacement": ("### Updating and rolling back the plugin",
                    "TOOLKIT_NEW", NEW_PLACEHOLDER,
                    (UNINSTALL, MARKETPLACE_REMOVE, ADD, INSTALL, LIST)),
}


class ShapeError(Exception):
    """The document no longer has the block this test expects."""


def bash_block(text, heading):
    """The only bash block under the level two heading given."""
    sections = re.findall(
        r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(heading), text, re.M | re.S)
    if len(sections) != 1:
        raise ShapeError("expected one section %r, found %d"
                         % (heading, len(sections)))
    blocks = re.findall(r"^```bash\n(.*?)^```$", sections[0], re.M | re.S)
    if len(blocks) != 1:
        raise ShapeError("expected one bash block under %r, found %d"
                         % (heading, len(blocks)))
    return blocks[0]


def checked(block, shape, placeholders):
    for part in shape:
        if part not in block:
            raise ShapeError("block no longer contains %r" % part)
    for placeholder in placeholders:
        if block.count(placeholder) != 1:
            raise ShapeError("expected placeholder %r exactly once"
                             % placeholder)
    if sorted(re.findall(r"<[^>\n]*>", block)) != sorted(placeholders):
        raise ShapeError("unexpected placeholder in block")
    return block


def check_commands(block, expected):
    """The block changes files with exactly the commands expected.

    The options are part of each command, so a missing "--" is a difference.
    """
    found = re.findall(r'^ *((?:rm|cp|mkdir)(?: -\S+)*(?: "\$@")?)(?= )',
                       block, re.M)
    if found != expected:
        raise ShapeError("block has an unexpected command: %r" % found)
    return block


def copy_block(text):
    return check_commands(
        checked(bash_block(text, "Copy: Bash (macOS, Linux, Git Bash)"),
                COPY_SHAPE, (TOOLKIT_PLACEHOLDER, APP_PLACEHOLDER)),
        COPY_COMMANDS)


def removal_block(text):
    return check_commands(
        checked(bash_block(text, "Removal"), REMOVAL_SHAPE,
                (APP_PLACEHOLDER,)), REMOVAL_COMMANDS)


def plugin_block(text, name):
    """The first bash block after the marker line of a plugin procedure."""
    marker, variable, placeholder, commands = PLUGIN_BLOCKS[name]
    found = re.findall(r"^%s\n(.*?)^```bash\n(.*?)^```$" % re.escape(marker),
                       text, re.M | re.S)
    if len(found) != 1 or re.search(r"^#|^```", found[0][0], re.M):
        raise ShapeError("expected one bash block after %r" % marker)
    shape = ['APP="%s"' % APP_PLACEHOLDER, 'cd -- "$APP" ||']
    placeholders = [APP_PLACEHOLDER]
    if variable:
        shape.append('%s="%s"' % (variable, placeholder))
        placeholders.append(placeholder)
    block = checked(found[0][1], shape, placeholders)
    for path in filter(None, ("APP", variable)):
        # Empty is refused before "./" is added, and cd never gets a bare "-".
        steps = [block.find(step % {"path": path}) for step in (
            '[ -d "$%(path)s" ]',
            'refuse "%(path)s is not a readable',
            'case "$%(path)s" in /*) ;; *) %(path)s="./$%(path)s" ;; esac\n',
            'cd -- "$%(path)s"')]
        if -1 in steps or steps != sorted(steps):
            raise ShapeError("%s is not checked, made explicit and entered "
                             "in that order" % path)
    expected = ["claude " + (c % '"$CLONE"' if c == ADD else c)
                for c in commands]
    lines = re.findall(r"^ *(claude .*?)(?: &&| \|\| \{)?$", block, re.M)
    if lines != expected:
        raise ShapeError("unexpected plugin commands: %r" % lines)
    return block


def powershell_blocks(text):
    return re.findall(r"^```powershell\n(.*?)^```$", text, re.M | re.S)


def snapshot(top):
    """{relative path: (type, mode, size, sha256 or link target)}."""
    found = {}
    for current, dirs, files in os.walk(str(top)):
        for name in dirs + files:
            path = Path(current, name)
            info = path.lstat()
            size = detail = None
            if path.is_symlink():
                detail = os.readlink(str(path))
            elif path.is_file():
                size = info.st_size
                detail = hashlib.sha256(path.read_bytes()).hexdigest()
            found[path.relative_to(top).as_posix()] = (
                stat.S_IFMT(info.st_mode), stat.S_IMODE(info.st_mode),
                size, detail)
    return found


def installed(path):
    return path in (SKILL, AGENT) or path.startswith(SKILL + "/")


def write(path, text):
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(text, encoding="utf-8")


class ShapeTests(unittest.TestCase):
    """A changed document fails with a message, not with a partial run."""

    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")

    def test_current_document_has_the_expected_blocks(self):
        copy_block(self.text)
        removal_block(self.text)
        for name in PLUGIN_BLOCKS:
            plugin_block(self.text, name)
        self.assertEqual(len(powershell_blocks(self.text)), 2)

    def test_missing_heading_is_reported(self):
        with self.assertRaisesRegex(ShapeError, "expected one section"):
            copy_block(self.text.replace("## Copy: Bash", "## Other"))

    def test_wrong_block_language_is_reported(self):
        with self.assertRaisesRegex(ShapeError, "expected one bash block"):
            copy_block(self.text.replace("```bash", "```sh"))

    def test_changed_destination_is_reported(self):
        with self.assertRaisesRegex(ShapeError, "no longer contains"):
            copy_block(self.text.replace("$APP/" + AGENT, "$APP/other.md"))

    def test_extra_removal_command_is_reported(self):
        extra = self.text.replace('  rm -- "$AGENT_DST" ||',
                                  '  rm -r -- "$APP"\n'
                                  '  rm -- "$AGENT_DST" ||')
        with self.assertRaisesRegex(ShapeError, "unexpected command"):
            removal_block(extra)

    def test_missing_end_of_options_is_reported(self):
        for extract, command in (
                (copy_block, "mkdir -p"), (copy_block, "cp -R"),
                (copy_block, "cp"), (copy_block, "rm -rf"),
                (removal_block, "rm -r"), (removal_block, "rm")):
            with self.subTest(command):
                changed, found = re.subn(r"^( *%s) -- " % command, r"\1 ",
                                         self.text, flags=re.M)
                self.assertEqual(found, 1)
                with self.assertRaises(ShapeError):
                    extract(changed)

    def test_every_marketplace_remove_command_names_the_local_scope(self):
        found = re.findall(r"claude plugin marketplace remove[^\n&`|]*",
                           self.text)
        self.assertTrue(found)
        for command in found:
            self.assertIn("--scope local", command)

    def test_removed_path_prefix_is_reported(self):
        for name, (_, variable, _, _) in PLUGIN_BLOCKS.items():
            for path in filter(None, ("APP", variable)):
                with self.subTest(name, path=path):
                    changed = self.text.replace(
                        '*) %s="./$%s" ;;' % (path, path), "*) ;;")
                    with self.assertRaisesRegex(ShapeError, "in that order"):
                        plugin_block(changed, name)

    def test_extra_plugin_command_is_reported(self):
        extra = self.text.replace("  claude plugin list ||",
                                  "  claude plugin prune\n"
                                  "  claude plugin list ||")
        for name in PLUGIN_BLOCKS:
            with self.assertRaisesRegex(ShapeError, "unexpected plugin"):
                plugin_block(extra, name)


class PowerShellTextTests(unittest.TestCase):
    """The PowerShell blocks are not run; their text is checked."""

    def setUp(self):
        self.text = DOC.read_text(encoding="utf-8")
        self.copy, self.removal = powershell_blocks(self.text)

    def test_path_commands_use_literal_paths(self):
        for block in (self.copy, self.removal):
            uses = re.findall(
                r"\b(?:Test-Path|Get-Item|Get-ChildItem|Copy-Item|"
                r"Remove-Item)\b[^\n]*", block)
            self.assertTrue(uses)
            for use in uses:
                self.assertRegex(use, r"^[\w-]+ -LiteralPath ")
            self.assertNotRegex(block, r"\bNew-Item\b")

    def test_checks_come_before_any_change(self):
        for block, change in ((self.copy, "::CreateDirectory("),
                              (self.removal, "Remove-Item")):
            start = block.index(change)
            for check in ('$ErrorActionPreference = "Stop"',
                          "Get-Item -LiteralPath $App",
                          "-isnot [IO.DirectoryInfo]",
                          '".claude"), @($Claude, "skills")',
                          '@($Claude, "agents")',
                          "if ($Entry -and (Test-Reparse $Entry))"):
                self.assertIn(check, block)
                self.assertLess(block.index(check), start, check)
        self.assertLess(self.copy.index(REFUSAL),
                        self.copy.index("::CreateDirectory("))

    def test_removal_states_ownership_and_backup(self):
        section = self.text.split("\n## Removal\n")[1]
        prose = " ".join(section.split("```")[0].split())
        self.assertIn("only if you have confirmed that the toolkit installed",
                      prose)
        self.assertIn("Back up locally modified assets first", prose)


class BashTestCase(unittest.TestCase):
    """Temporary directories, stub executables and a minimal environment."""

    def setUp(self):
        if os.name != "posix" or not shutil.which("bash"):
            self.skipTest("needs a POSIX system with bash")
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name)
        self.home = self.base / "home"
        self.home.mkdir()
        self.bin = self.base / "bin"
        self.bin.mkdir()
        self.text = DOC.read_text(encoding="utf-8")

    def stub(self, name, body):
        path = self.bin / name
        write(path, "#!/bin/sh\n" + body)
        path.chmod(0o755)

    def run_bash(self, script, cwd=None, **env):
        return subprocess.run(
            [shutil.which("bash"), "--noprofile", "--norc", "-c", script],
            cwd=str(cwd or self.base), stdin=subprocess.DEVNULL,
            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True,
            timeout=30,
            env=dict({"PATH": "%s:%s" % (self.bin, os.environ["PATH"]),
                      "HOME": str(self.home), "LC_ALL": "C"}, **env))


class PluginBlockTests(BashTestCase):
    """The stub records its folder and arguments, and fails on request."""

    def setUp(self):
        super().setUp()
        self.log = self.base / "calls.log"
        self.stub("claude", 'printf "%s|%s\\n" "$PWD" "$*" >> "$LOG"\n'
                            'if [ -n "$FAIL" ]; then\n'
                            '  case "$*" in "$FAIL"*) exit 7;; esac\n'
                            'fi\n')
        self.app = self.base / "my app"
        self.app.mkdir()
        self.clone = self.base / "new clone"
        for name in ("marketplace.json", "plugin.json"):
            write(self.clone / ".claude-plugin" / name, "{}\n")

    def run_block(self, name, app=None, clone=None, fail="", cwd=None, **env):
        block = plugin_block(self.text, name)
        block = block.replace(
            APP_PLACEHOLDER, str(self.app if app is None else app))
        placeholder = PLUGIN_BLOCKS[name][2]
        if placeholder:
            block = block.replace(
                placeholder, str(self.clone if clone is None else clone))
        return self.run_bash(block, cwd, LOG=str(self.log), FAIL=fail, **env)

    def calls(self):
        if not self.log.exists():
            return []
        return self.log.read_text(encoding="utf-8").splitlines()

    def expected(self, name):
        return ["%s|%s" % (self.app, c % self.clone if c == ADD else c)
                for c in PLUGIN_BLOCKS[name][3]]

    def test_success_runs_every_command_in_the_app(self):
        for name in PLUGIN_BLOCKS:
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                result = self.run_block(name)
                self.assertEqual((result.returncode, result.stderr), (0, ""))
                self.assertEqual(self.calls(), self.expected(name))

    def test_each_failed_command_stops_the_sequence(self):
        for name, (_, _, _, commands) in PLUGIN_BLOCKS.items():
            for index, command in enumerate(commands):
                with self.subTest(name, command=command):
                    self.log.unlink(missing_ok=True)
                    result = self.run_block(name, fail=command.split(" %s")[0])
                    self.assertNotEqual(result.returncode, 0)
                    self.assertIn("If a plugin command fails", result.stderr)
                    self.assertEqual(self.calls(),
                                     self.expected(name)[:index + 1])

    def assert_not_started(self, name, **arguments):
        result = self.run_block(name, **arguments)
        self.assertEqual(self.calls(), [])
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Refused", result.stderr)

    def test_invalid_app_starts_nothing(self):
        regular = self.base / "file"
        write(regular, "x\n")
        for name in PLUGIN_BLOCKS:
            for app in ("", self.base / "missing", regular):
                with self.subTest(name, app=str(app)):
                    self.assert_not_started(name, app=app)

    def test_failing_cd_starts_nothing(self):
        # A directory that passes the checks but cannot be entered.
        for name in PLUGIN_BLOCKS:
            with self.subTest(name):
                block = plugin_block(self.text, name)
                block = block.replace(APP_PLACEHOLDER, str(self.app))
                if PLUGIN_BLOCKS[name][2]:
                    block = block.replace(PLUGIN_BLOCKS[name][2],
                                          str(self.clone))
                failing = ('cd() { case "$*" in *"my app") return 1;; esac; '
                           'builtin cd "$@"; }\n')
                result = self.run_bash(failing + block, LOG=str(self.log),
                                       FAIL="")
                self.assertEqual(self.calls(), [])
                self.assertNotEqual(result.returncode, 0)

    def test_invalid_clone_starts_nothing(self):
        empty = self.base / "empty"
        empty.mkdir()
        partial = self.base / "partial"
        write(partial / ".claude-plugin" / "plugin.json", "{}\n")
        for name in ("install", "replacement"):
            for clone in ("", self.base / "missing", empty, partial):
                with self.subTest(name, clone=str(clone)):
                    self.assert_not_started(name, clone=clone)

    def test_relative_clone_is_resolved_before_entering_the_app(self):
        for name in ("install", "replacement"):
            with self.subTest(name):
                self.log.unlink(missing_ok=True)
                result = self.run_block(name, clone="new clone")
                self.assertEqual(result.returncode, 0)
                self.assertEqual(self.calls(), self.expected(name))

    def assert_hyphen_paths(self, name, hyphen_app, hyphen_clone):
        """The bare relative path "-" is a directory, never $OLDPWD."""
        # OLDPWD is valid as an app and as a clone, so that going there by
        # mistake does not fail for another reason.
        previous = self.base / "previous"
        for part in ("marketplace.json", "plugin.json"):
            write(previous / ".claude-plugin" / part, "{}\n")
        parent = self.base / "parent"
        app, clone = self.app, self.clone
        arguments = {}
        if hyphen_app:
            app = parent / "-"
            arguments["app"] = "-"
        if hyphen_clone:
            clone = parent / "-"
            arguments["clone"] = "-"
            for part in ("marketplace.json", "plugin.json"):
                write(clone / ".claude-plugin" / part, "{}\n")
        (parent / "-").mkdir(parents=True, exist_ok=True)
        # Bash drops an inherited OLDPWD that is not a directory; this one is.
        check = self.run_bash('printf %s "$OLDPWD"', parent,
                              OLDPWD=str(previous))
        self.assertEqual(check.stdout, str(previous))
        self.log.unlink(missing_ok=True)
        result = self.run_block(name, cwd=parent, OLDPWD=str(previous),
                                **arguments)
        expected = ["%s|%s" % (app, c % clone if c == ADD else c)
                    for c in PLUGIN_BLOCKS[name][3]]
        self.assertEqual(self.calls(), expected)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "", ""))

    def test_install_enters_an_app_named_hyphen(self):
        self.assert_hyphen_paths("install", True, False)

    def test_removal_enters_an_app_named_hyphen(self):
        self.assert_hyphen_paths("removal", True, False)

    def test_replacement_enters_an_app_named_hyphen(self):
        self.assert_hyphen_paths("replacement", True, False)

    def test_install_resolves_a_clone_named_hyphen(self):
        self.assert_hyphen_paths("install", False, True)

    def test_replacement_resolves_a_clone_named_hyphen(self):
        self.assert_hyphen_paths("replacement", False, True)

    def test_empty_path_is_refused_inside_a_valid_directory(self):
        # "./" from an empty value would be the current directory.
        for name in PLUGIN_BLOCKS:
            with self.subTest(name, empty="app"):
                self.assert_not_started(name, app="", cwd=self.app)
            if PLUGIN_BLOCKS[name][2]:
                with self.subTest(name, empty="clone"):
                    self.assert_not_started(name, clone="", cwd=self.clone)

    def test_cdpath_does_not_redirect_the_app(self):
        decoy = self.base / "decoy"
        (decoy / "my app").mkdir(parents=True)
        result = self.run_block("removal", app="my app", CDPATH=str(decoy))
        self.assertEqual(result.returncode, 0)
        self.assertEqual(self.calls(), self.expected("removal"))


class ManualCopyTests(BashTestCase):

    def setUp(self):
        super().setUp()
        self.toolkit = self.make_toolkit("toolkit")
        self.app = self.make_app("app")

    def make_toolkit(self, name):
        top = self.base / name
        for relative in (SKILL, AGENT):
            source, target = ROOT / relative, top / relative
            target.parent.mkdir(parents=True, exist_ok=True)
            if source.is_dir():
                shutil.copytree(str(source), str(target))
            else:
                shutil.copy2(str(source), str(target))
        write(top / ".claude" / "CLAUDE.md", "toolkit maintainer file\n")
        return top

    def make_app(self, name):
        top = self.base / name
        write(top / "settings.gradle.kts", 'rootProject.name = "Sample"\n')
        write(top / "app" / "build.gradle.kts", "plugins {}\n")
        return top

    def copy(self, toolkit=None, app=None, cwd=None):
        block = copy_block(self.text)
        block = block.replace(TOOLKIT_PLACEHOLDER, str(toolkit or self.toolkit))
        return self.run_bash(
            block.replace(APP_PLACEHOLDER, str(app or self.app)), cwd)

    def remove(self, app=None, cwd=None):
        return self.run_bash(removal_block(self.text).replace(
            APP_PLACEHOLDER, str(app or self.app)), cwd)

    def assert_installed(self, before, toolkit=None, app=None):
        """Assets equal the source, and nothing else in the app changed."""
        toolkit, app = toolkit or self.toolkit, app or self.app
        after = snapshot(app)
        assets = lambda found: {p: v for p, v in found.items() if installed(p)}
        self.assertEqual(assets(after), assets(snapshot(toolkit)))
        others = {p: v for p, v in after.items()
                  if not installed(p) and not (p in PARENTS and p not in before)}
        self.assertEqual(others, before)

    def assert_round_trip(self):
        before = snapshot(self.app)
        result = self.copy()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        self.assert_installed(before)
        result = self.remove()
        self.assertEqual((result.returncode, result.stderr), (0, ""))
        after = snapshot(self.app)
        self.assertEqual(
            {p: v for p, v in after.items() if p in before}, before)
        self.assertLessEqual(set(after) - set(before), PARENTS)

    def assert_refused(self, message=REFUSAL, action=None, **arguments):
        before = snapshot(self.base)
        result = (action or self.copy)(**arguments)
        self.assertNotEqual(result.returncode, 0)
        self.assertIn(message, result.stderr)
        self.assertEqual(snapshot(self.base), before)

    def test_clean_consumer(self):
        self.assert_round_trip()

    def test_existing_claude_md_files(self):
        write(self.app / "CLAUDE.md", "# App\nOwn guidance.\n")
        write(self.app / ".claude" / "CLAUDE.md", "# More own guidance\n")
        self.assert_round_trip()

    def test_existing_settings(self):
        write(self.app / ".claude" / "settings.json", '{"model": "x"}\n')
        write(self.app / ".claude" / "settings.local.json",
              '{"enabledPlugins": {"other@other": false}}\n')
        self.assert_round_trip()

    def test_removal_keeps_sibling_skill_and_agent(self):
        write(self.app / ".claude/skills/own-skill/SKILL.md", "own\n")
        write(self.app / ".claude/skills/android-select-architecture-2/SKILL.md",
              "similar name\n")
        write(self.app / ".claude/agents/own-agent.md", "own\n")
        self.assert_round_trip()

    def test_second_copy_refuses(self):
        self.assertEqual(self.copy().returncode, 0)
        self.assert_refused()

    def test_only_skill_destination_exists(self):
        write(self.app / SKILL / "SKILL.md", "own\n")
        self.assert_refused()

    def test_only_agent_destination_exists(self):
        write(self.app / AGENT, "own\n")
        self.assert_refused()

    def test_dangling_link_at_skill_destination(self):
        path = self.app / SKILL
        path.parent.mkdir(parents=True)
        path.symlink_to(self.base / "elsewhere-skill")
        self.assert_refused()

    def test_dangling_link_at_agent_destination(self):
        path = self.app / AGENT
        path.parent.mkdir(parents=True)
        path.symlink_to(self.base / "elsewhere-agent.md")
        self.assert_refused()

    def test_live_link_at_agent_destination(self):
        write(self.base / "shared.md", "shared\n")
        path = self.app / AGENT
        path.parent.mkdir(parents=True)
        path.symlink_to(self.base / "shared.md")
        self.assert_refused()

    def link_parent(self, relative):
        """Replace a parent with a link to a folder that holds both assets."""
        shared = self.base / "shared"
        shutil.copytree(str(self.toolkit / ".claude"), str(shared / ".claude"))
        path = self.app / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(shared / relative)
        # The sibling parent is real and holds its asset, so that only the
        # link can be the reason for a refusal to remove.
        for other in (SKILL, AGENT):
            if not (self.app / other).exists():
                source, target = self.toolkit / other, self.app / other
                target.parent.mkdir(parents=True, exist_ok=True)
                if source.is_dir():
                    shutil.copytree(str(source), str(target))
                else:
                    shutil.copy2(str(source), str(target))

    def assert_copy_through_link_refused(self, relative):
        # An empty target: no destination conflict can be the reason.
        target = self.base / "outside"
        target.mkdir()
        path = self.app / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.symlink_to(target)
        self.assert_refused(LINK_REFUSAL)

    def test_copy_refuses_linked_claude(self):
        self.assert_copy_through_link_refused(".claude")

    def test_copy_refuses_linked_skills(self):
        self.assert_copy_through_link_refused(".claude/skills")

    def test_copy_refuses_linked_agents(self):
        self.assert_copy_through_link_refused(".claude/agents")

    def test_copy_refuses_dangling_linked_parent(self):
        (self.app / ".claude").symlink_to(self.base / "nowhere")
        self.assert_refused(LINK_REFUSAL)

    def test_removal_refuses_linked_claude(self):
        self.link_parent(".claude")
        self.assert_refused(LINK_REFUSAL, self.remove)

    def test_removal_refuses_linked_skills(self):
        self.link_parent(".claude/skills")
        self.assert_refused(LINK_REFUSAL, self.remove)

    def test_removal_refuses_linked_agents(self):
        self.link_parent(".claude/agents")
        self.assert_refused(LINK_REFUSAL, self.remove)

    def test_removal_refuses_linked_assets(self):
        for relative in (SKILL, AGENT):
            with self.subTest(relative):
                self.assertEqual(self.copy().returncode, 0)
                path, moved = self.app / relative, self.base / "moved"
                path.rename(moved)
                path.symlink_to(moved)
                self.assert_refused("Refused", self.remove)
                path.unlink()
                moved.rename(path)
                self.assertEqual(self.remove().returncode, 0)

    def test_removal_refuses_when_an_asset_is_missing(self):
        self.assert_refused("Refused", self.remove)
        write(self.app / AGENT, "own\n")
        self.assert_refused("Refused", self.remove)
        (self.app / AGENT).unlink()
        write(self.app / SKILL / "SKILL.md", "own\n")
        self.assert_refused("Refused", self.remove)

    def test_invalid_app_is_refused(self):
        for action in (self.copy, self.remove):
            self.assert_refused("Refused", action, app=self.base / "missing")

    def test_failed_removal_stops_and_reports(self):
        self.assertEqual(self.copy().returncode, 0)
        before = snapshot(self.app)
        self.stub("rm", "exit 1\n")
        result = self.remove()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Removal incomplete", result.stderr)
        self.assertNotIn(AGENT, result.stderr)
        self.assertEqual(snapshot(self.app), before)

    def test_missing_source_skill(self):
        shutil.rmtree(str(self.toolkit / SKILL))
        self.assert_refused("the skill is missing")

    def test_missing_source_agent(self):
        (self.toolkit / AGENT).unlink()
        self.assert_refused("the agent is missing")

    def test_parent_that_is_a_file_is_refused(self):
        for relative in (".claude", ".claude/skills", ".claude/agents"):
            with self.subTest(relative):
                write(self.app / relative, "a file\n")
                self.assert_refused("is not a directory")
                (self.app / relative).unlink()

    def test_parent_creation_failure_copies_nothing(self):
        self.stub("mkdir", "exit 1\n")
        self.assert_refused("Cannot create the destination folders")

    def failing_cp(self, part):
        """A cp that leaves a partial result and fails for one source."""
        self.stub("cp", 'printf "%%s\\n" "$*" >> "%s"\n'
                  'for last; do :; done\n'
                  'case "$*" in *%s)\n'
                  '  case "$1" in -R) mkdir "$last"; last="$last/part";; esac\n'
                  '  echo partial > "$last"; exit 1;;\n'
                  'esac\nexec "%s" "$@"\n'
                  % (self.base / "cp.log", part, shutil.which("cp")))

    def assert_failed_copy(self, part, attempts):
        write(self.app / ".claude/skills/own-skill/SKILL.md", "own\n")
        write(self.app / ".claude/agents/own-agent.md", "own\n")
        before = snapshot(self.app)
        self.failing_cp(part)
        result = self.copy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("Copy failed", result.stderr)
        log = (self.base / "cp.log").read_text(encoding="utf-8")
        self.assertEqual(len(log.splitlines()), attempts)
        self.assertEqual(snapshot(self.app), before)

    def test_failed_skill_copy_stops_and_is_undone(self):
        self.assert_failed_copy("android-select-architecture", 1)

    def test_failed_agent_copy_is_undone(self):
        self.assert_failed_copy("android-architect.md", 2)

    def test_failed_cleanup_reports_an_incomplete_installation(self):
        self.failing_cp("android-architect.md")
        self.stub("rm", "exit 1\n")
        result = self.copy()
        self.assertNotEqual(result.returncode, 0)
        self.assertIn("installation incomplete", result.stderr)
        self.assertIn(str(self.app / SKILL), result.stderr)
        self.assertIn(str(self.app / AGENT), result.stderr)
        self.assertNotIn("was removed", result.stderr)

    def test_paths_containing_spaces(self):
        self.toolkit = self.make_toolkit("tool kit clone")
        self.app = self.make_app("my android app")
        self.assert_round_trip()

    def make_decoy(self):
        """The folder that "-tdecoy/<asset>" would name as options to GNU cp.

        Both asset paths are directories, so cp -t could write into them.
        """
        decoy = self.base / "parent" / "decoy"
        write(decoy / SKILL / "SKILL.md", "decoy skill\n")
        write(decoy / AGENT / "keep.md", "decoy agent\n")
        return decoy

    def assert_hyphen_copy(self, app=None, toolkit=None):
        decoy = self.make_decoy()
        parent = decoy.parent
        if app:
            self.app = self.make_app("parent/" + app)
        if toolkit:
            self.toolkit = self.make_toolkit("parent/" + toolkit)
        before = snapshot(self.app)
        source, other = snapshot(self.toolkit), snapshot(decoy)
        entries = sorted(os.listdir(str(parent)))
        # The names alone, relative to the parent: an absolute path would not
        # start with "-".
        result = self.copy(app=app, toolkit=toolkit, cwd=parent)
        # Checked first: a wrong write matters more than the exit status.
        self.assertEqual(snapshot(decoy), other)
        self.assertEqual((result.returncode, result.stdout, result.stderr),
                         (0, "", ""))
        self.assert_installed(before)
        self.assertEqual(snapshot(self.toolkit), source)
        self.assertEqual(sorted(os.listdir(str(parent))), entries)

    def test_copy_into_a_relative_app_starting_with_hyphen(self):
        for name in ("-", "-rf", "-tdecoy"):
            with self.subTest(name):
                self.assert_hyphen_copy(app=name)

    def test_copy_from_a_relative_toolkit_starting_with_hyphen(self):
        for name in ("-", "-rf", "-tdecoy"):
            with self.subTest(name):
                self.app = self.make_app("app for " + name)
                self.assert_hyphen_copy(toolkit=name)

    def test_copy_between_relative_paths_starting_with_hyphen(self):
        self.assert_hyphen_copy(app="-", toolkit="-toolkit")

    def test_removal_from_a_relative_app_starting_with_hyphen(self):
        decoy = self.make_decoy()
        for name in ("-", "-rf", "-tdecoy"):
            with self.subTest(name):
                app = self.make_app("parent/" + name)
                write(app / ".claude/skills/own-skill/SKILL.md", "own\n")
                write(app / ".claude/agents/own-agent.md", "own\n")
                before = snapshot(app)
                # Installed without the copy block, so that only the removal
                # block is under test.
                shutil.copytree(str(self.toolkit / SKILL), str(app / SKILL))
                shutil.copy2(str(self.toolkit / AGENT), str(app / AGENT))
                other = snapshot(decoy)
                result = self.remove(app=name, cwd=decoy.parent)
                self.assertEqual(snapshot(decoy), other)
                self.assertEqual(
                    (result.returncode, result.stdout, result.stderr),
                    (0, "", ""))
                self.assertEqual(snapshot(app), before)

    def test_upgrade_by_removal_then_copy_leaves_no_stale_file(self):
        newer = self.make_toolkit("newer")
        write(self.toolkit / SKILL / "references" / "dropped.md", "old\n")
        write(newer / SKILL / "SKILL.md", "newer skill\n")
        write(newer / AGENT, "newer agent\n")
        before = snapshot(self.app)
        self.assertEqual(self.copy().returncode, 0)
        self.assertTrue((self.app / SKILL / "references/dropped.md").exists())
        self.assertEqual(self.remove().returncode, 0)
        self.assertEqual(self.copy(toolkit=newer).returncode, 0)
        self.assert_installed(before, toolkit=newer)

    def test_removal_does_not_use_an_inherited_or_unset_app(self):
        # The block runs in a new shell, so it must set APP itself.
        first = removal_block(self.text).lstrip().splitlines()[0]
        self.assertTrue(first.startswith("APP="), first)


DEVELOPMENT = ROOT / "docs" / "development.md"
CI_WORKFLOW = ROOT / ".github" / "workflows" / "ci.yml"
SUITE_PREFIX = "python -m unittest scripts."
CODE_PATH = re.compile(r"`((?:scripts|docs|schemas|templates)/[^`\s*<>]*)`")
PLUGIN_SKILL_COMMAND = "/agent-toolkit-for-android:android-select-architecture"


def onboarding_pages():
    """The public pages a user or contributor reads, outside the records."""
    return ([ROOT / "README.md", ROOT / "CONTRIBUTING.md"]
            + sorted((ROOT / "docs").glob("*.md")))


def suite_lines(text):
    return [line.strip() for line in text.splitlines()
            if line.strip().startswith(SUITE_PREFIX)]


def section(text, heading):
    """Text under a level-2 heading, up to the next level-2 heading."""
    match = re.search(r"^## %s\n(.*?)(?=^## |\Z)" % re.escape(heading),
                      text, re.M | re.S)
    if not match:
        raise ShapeError("no section: " + heading)
    return match.group(1)


class OnboardingDocsTests(unittest.TestCase):
    """The onboarding pages agree with each other and with the repository."""

    def read(self, path):
        return path.read_text(encoding="utf-8")

    def test_development_page_gives_one_suite_command_of_existing_modules(self):
        lines = suite_lines(section(self.read(DEVELOPMENT), "Tests"))
        self.assertEqual(len(lines), 1, lines)
        modules = lines[0][len("python -m unittest "):].split()
        self.assertIn("scripts.test_installation_docs", modules)
        for module in modules:
            path = ROOT / (module.replace(".", "/") + ".py")
            self.assertTrue(path.is_file(), module)
        scripts = sorted(p.stem for p in (ROOT / "scripts").glob("test_*.py"))
        self.assertEqual(sorted(m.split(".")[1] for m in modules), scripts)

    def test_every_page_that_states_the_suite_states_the_same_one(self):
        expected = suite_lines(section(self.read(DEVELOPMENT), "Tests"))[0]
        for page in onboarding_pages():
            for line in suite_lines(self.read(page)):
                self.assertEqual(line, expected, page.name)

    def test_ci_test_step_runs_only_modules_of_the_suite(self):
        expected = suite_lines(section(self.read(DEVELOPMENT), "Tests"))[0]
        run = [line.split("run:", 1)[1].strip()
               for line in self.read(CI_WORKFLOW).splitlines()
               if "run: " + SUITE_PREFIX in line]
        self.assertEqual(len(run), 1, run)
        self.assertLessEqual(set(run[0].split()[3:]), set(expected.split()[3:]))

    def test_ci_checks_job_timeout_is_45_minutes_and_documented(self):
        # A slow runner once hit a 30-minute limit; the suite is not sharded.
        workflow = self.read(CI_WORKFLOW)
        job = re.search(r"^  checks:\n(.*?)(?=^  \S|\Z)", workflow, re.M | re.S)
        self.assertIsNotNone(job)
        limits = re.findall(r"^    timeout-minutes: (\d+)$", job.group(1), re.M)
        self.assertEqual(limits, ["45"])
        ci_page = " ".join(self.read(ROOT / "docs" / "ci.md").split())
        self.assertIn("45-minute limit per job", ci_page)
        self.assertNotIn("30-minute limit", ci_page)

    def test_code_span_paths_exist(self):
        for page in onboarding_pages():
            for path in CODE_PATH.findall(self.read(page)):
                self.assertTrue((ROOT / path).exists(),
                                "%s names %s" % (page.name, path))

    def test_installation_sections_named_by_other_pages_exist(self):
        install = self.read(DOC)
        cited = {
            "troubleshooting.md": ("If a plugin command fails",
                                   "After you copy",
                                   "Do not install both ways",
                                   "Leftovers observed after removal"),
            "security.md": ("Before you copy",),
        }
        for name, sections in cited.items():
            text = " ".join(self.read(ROOT / "docs" / name).split())
            for title in sections:
                self.assertIn('"%s"' % title, text, name)
                self.assertRegex(install, r"(?m)^(#+ )?%s:?$" % re.escape(title),
                                 "%s names %s" % (name, title))

    def test_no_reference_to_private_material(self):
        for page in onboarding_pages():
            text = self.read(page).lower()
            for phrase in ("decision log", "planning notes"):
                self.assertNotIn(phrase, text, page.name)

    def test_readme_links_user_and_contributor_pages_separately(self):
        docs = section(self.read(ROOT / "README.md"), "Documentation")
        users, contributors = docs.split("For contributors:")
        for link in ("(docs/installation.md)", "(docs/compatibility.md)",
                     "(docs/troubleshooting.md)", "(docs/security.md)"):
            self.assertIn(link, users)
            self.assertNotIn(link, contributors)
        for link in ("(CONTRIBUTING.md)", "(docs/development.md)",
                     "(docs/ci.md)"):
            self.assertIn(link, contributors)
            self.assertNotIn(link, users)

    def test_first_task_is_named_and_linked(self):
        text = self.read(DEVELOPMENT)
        self.assertTrue(section(text, "First task").strip())
        for page in (ROOT / "README.md", ROOT / "CONTRIBUTING.md"):
            self.assertIn("docs/development.md", self.read(page), page.name)
        self.assertIn("First task", self.read(ROOT / "CONTRIBUTING.md"))

    def test_readme_quickstart_leads_with_the_plugin_install(self):
        quickstart = section(self.read(ROOT / "README.md"), "Quickstart")
        self.assertIn("Plugin install (local clone)", quickstart)
        self.assertIn("## Plugin install (local clone)", self.read(DOC))
        self.assertIn(PLUGIN_SKILL_COMMAND + " . <your-first-feature-name>",
                      quickstart)
        self.assertLess(quickstart.index(PLUGIN_SKILL_COMMAND),
                        quickstart.index("/android-select-architecture`"))

    def test_status_claims_match_the_records(self):
        readme = self.read(ROOT / "README.md")
        self.assertNotIn("not yet been exercised", readme)
        for record in ("skill-architecture-selection.md",
                       "agent-architect-readonly.md"):
            self.assertIn("docs/verification/" + record, readme)
        status = self.read(ROOT / "docs" / "status.md")
        self.assertNotIn("Blocked on sign-in", status)
        self.assertIn("No live run recorded", status)


if __name__ == "__main__":
    unittest.main()
