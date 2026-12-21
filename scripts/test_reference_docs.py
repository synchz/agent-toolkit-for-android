#!/usr/bin/env python3
"""Tests for the reference documents REF-001 to REF-003 under
docs/reference-docs/, and a reference-integrity check over the toolkit.

The contract tests check that each reference document exists, is not empty,
holds its required sections and required behavior, links only to files that
exist, names only harness functions and `aat` commands that exist, and is not
installed as an agent.

The integrity check walks every internal reference of the toolkit: the asset
path of every catalog entry, the agent list of the plugin manifest, the assets
of every pack manifest, and every relative Markdown link (plus every
`references/...` path a skill names) in the agents, skills, plugin commands,
packs, templates and documentation. A fixture with one broken reference of
each kind shows that it catches them.

Usage:
    python -m unittest scripts.test_reference_docs

Standard library only. No network and no Claude session.
"""

import argparse
import ast
import json
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from urllib.parse import unquote

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import inventory  # noqa: E402
import validate_toolkit  # noqa: E402

REFERENCE_DIR = "docs/reference-docs"
REFERENCE_DOCS = {
    "REF-001": "mobile-compactor",
    "REF-002": "mobile-pattern-extractor",
    "REF-003": "mobile-verifier",
}
COMMON_SECTIONS = ("## Purpose", "## When to use", "## Procedure", "## Stop conditions",
                   "## Relies on", "## Evidence level")
SPECIFIC_SECTIONS = {
    "mobile-compactor": ("## Inputs", "## Output"),
    "mobile-pattern-extractor": ("## Inputs: accepted examples only", "## Pattern record"),
    "mobile-verifier": ("## Inputs", "## Criterion map", "## Output"),
}
# The required behavior of each issue, as phrases the procedure must state.
REQUIRED_BEHAVIOR = {
    "mobile-compactor": ("open decisions", "pending test evidence", "next safe operation",
                         "active constraints", "last verified checkpoint",
                         "Remove secrets", "repeated transcripts"),
    "mobile-pattern-extractor": ("accepted examples", "repeated edits", "Trigger:",
                                 "Transformation:", "Counterexample:", "Scope:",
                                 "Attach evidence", "not recorded"),
    "mobile-verifier": ("acceptance criterion", "build output", "test result", "screenshot",
                        "Flag stale evidence", "unmet prerequisite"),
}
# Harness modules and pages each document must link to, relative to the root.
REQUIRED_LINKS = {
    "mobile-compactor": ("scripts/checkpoint.py", "scripts/recorder.py",
                         "scripts/clarification.py", "scripts/evidencecheck.py",
                         "scripts/redaction.py", "docs/recording-and-export.md",
                         ".claude/skills/mobile-memory/SKILL.md"),
    "mobile-pattern-extractor": ("scripts/recorder.py", "scripts/evidencecheck.py",
                                 "scripts/clarification.py", "scripts/redaction.py",
                                 "docs/verifier.md", "docs/recording-and-export.md",
                                 ".claude/skills/mobile-memory/SKILL.md"),
    "mobile-verifier": ("scripts/verifier.py", "scripts/evidencecheck.py",
                        "scripts/clarification.py", "scripts/release.py",
                        "scripts/recorder.py", "docs/verifier.md",
                        ".claude/skills/mobile-verification/SKILL.md"),
}
# `module.name` or `module.Class.method` in inline code, with or without a call.
API_RE = re.compile(r"`([a-z_]+)\.([A-Za-z_]+)(?:\.([a-z_]+))?(?:\([^`]*\))?`")
AAT_RE = re.compile(r"`aat ([a-z][a-z-]*)")
SKILL_REFERENCE_RE = re.compile(r"(?<![\w/.-])(references/[A-Za-z0-9_./-]+\.md)")


def doc_path(name, root=ROOT):
    return Path(root) / REFERENCE_DIR / (name + ".md")


def relative_links(text):
    """Relative link targets of Markdown text, outside code, without anchors."""
    for number, line in enumerate(validate_toolkit.strip_code(text), start=1):
        for match in validate_toolkit.LINK_RE.finditer(line):
            target = match.group(1).strip("<>").strip()
            if target.startswith("#") or validate_toolkit.SCHEME_RE.match(target):
                continue
            file_part = unquote(target.split("#", 1)[0])
            if file_part:
                yield number, file_part


def _inside(path, root):
    try:
        path.resolve().relative_to(root.resolve())
    except ValueError:
        return False
    return True


def _markdown_files(root):
    """The Markdown files whose references are checked."""
    root = Path(root)
    found = set()
    for pattern in (".claude/CLAUDE.md", ".claude/agents/*.md", ".claude/skills/*/**/*.md",
                    "commands/*.md", "packs/*/**/*.md", "templates/*.md", "docs/**/*.md",
                    "*.md"):
        found.update(p for p in root.glob(pattern) if p.is_file() and not p.is_symlink())
    return sorted(found)


def broken_references(root):
    """Every internal reference of the toolkit at root that does not resolve,
    as sorted (where, target) pairs. An empty list means none is broken."""
    root = Path(root)
    found = []

    def missing(where, relative, base=root):
        target = base / relative
        if not _inside(target, root) or not target.exists():
            found.append((where, relative))

    catalog = root / inventory.CATALOG_PATH
    if catalog.is_file():
        for entry in json.loads(catalog.read_text(encoding="utf-8")).get("capabilities", []):
            if entry.get("asset_path") is not None:
                where = "%s asset_path" % entry.get("id")
                if not (root / entry["asset_path"]).is_file():
                    found.append((where, entry["asset_path"]))

    manifest = root / ".claude-plugin" / "plugin.json"
    if manifest.is_file():
        document = json.loads(manifest.read_text(encoding="utf-8"))
        agents = document.get("agents", [])
        for agent in agents if isinstance(agents, list) else [agents]:
            missing(".claude-plugin/plugin.json agents", agent)
        for key in ("skills", "commands"):
            if isinstance(document.get(key), str):
                missing(".claude-plugin/plugin.json " + key, document[key])

    for pack_json in sorted(root.glob("packs/*/pack.json")):
        where = pack_json.relative_to(root).as_posix()
        document = json.loads(pack_json.read_text(encoding="utf-8"))
        for key in ("agents", "skills"):
            for item in document.get(key, []):
                missing(where + " " + key, item.get("path", ""), pack_json.parent)

    for path in _markdown_files(root):
        where = path.relative_to(root).as_posix()
        text = path.read_text(encoding="utf-8")
        for number, target in relative_links(text):
            missing("%s:%d" % (where, number), target, path.parent)
        if path.name == "SKILL.md":
            for number, line in enumerate(validate_toolkit.strip_code(text), start=1):
                for match in SKILL_REFERENCE_RE.finditer(line):
                    missing("%s:%d" % (where, number), match.group(1), path.parent)
    return sorted(set(found))


def module_names(module):
    """Top-level functions and classes of scripts/<module>.py, and the methods
    of each class as 'Class.method'."""
    tree = ast.parse((SCRIPTS / (module + ".py")).read_text(encoding="utf-8"))
    names = set()
    for node in tree.body:
        if isinstance(node, (ast.FunctionDef, ast.ClassDef)):
            names.add(node.name)
        if isinstance(node, ast.ClassDef):
            names.update("%s.%s" % (node.name, item.name) for item in node.body
                         if isinstance(item, ast.FunctionDef))
    return names


def aat_commands():
    parser = aat.build_parser()
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            return set(action.choices)
    return set()


class ReferenceDocumentContractCase(unittest.TestCase):
    def setUp(self):
        self.catalog = {e["id"]: e for e in
                        inventory.load(ROOT / inventory.CATALOG_PATH)["capabilities"]}

    def text(self, name):
        return doc_path(name).read_text(encoding="utf-8")

    def test_documents_exist_and_are_not_empty(self):
        for entry_id, name in REFERENCE_DOCS.items():
            with self.subTest(name):
                path = doc_path(name)
                self.assertTrue(path.is_file())
                self.assertFalse(path.is_symlink())
                text = self.text(name)
                self.assertGreater(len(text.split()), 300)
                self.assertTrue(text.startswith("# %s\n" % name))
                self.assertIn("Reference document %s of the capability inventory" % entry_id,
                              text)

    def test_catalog_points_at_each_document(self):
        for entry_id, name in REFERENCE_DOCS.items():
            with self.subTest(entry_id):
                entry = self.catalog[entry_id]
                self.assertEqual((entry["kind"], entry["canonical_name"]),
                                 ("reference_doc", name))
                self.assertEqual(entry["asset_path"], "%s/%s.md" % (REFERENCE_DIR, name))

    def test_required_sections(self):
        for name in REFERENCE_DOCS.values():
            headings = [line for line in self.text(name).splitlines()
                        if line.startswith("## ")]
            for section in COMMON_SECTIONS + SPECIFIC_SECTIONS[name]:
                with self.subTest(name=name, section=section):
                    self.assertIn(section, headings)

    def test_required_behavior(self):
        for name in REFERENCE_DOCS.values():
            text = " ".join(self.text(name).split())
            for phrase in REQUIRED_BEHAVIOR[name]:
                with self.subTest(name=name, phrase=phrase):
                    self.assertIn(phrase, text)

    def test_links_resolve_and_name_the_harness(self):
        for name in REFERENCE_DOCS.values():
            path = doc_path(name)
            targets = set()
            for number, target in relative_links(self.text(name)):
                resolved = (path.parent / target).resolve()
                with self.subTest(name=name, line=number, target=target):
                    self.assertTrue(_inside(resolved, ROOT))
                    self.assertTrue(resolved.exists())
                targets.add(resolved.relative_to(ROOT.resolve()).as_posix())
            for required in REQUIRED_LINKS[name]:
                with self.subTest(name=name, required=required):
                    self.assertIn(required, targets)

    def test_named_harness_functions_exist(self):
        """Every `module.function` a document names is defined in scripts/."""
        modules = {p.stem for p in SCRIPTS.glob("*.py")}
        for name in REFERENCE_DOCS.values():
            for module, first, second in API_RE.findall(self.text(name)):
                if module not in modules:
                    continue
                attribute = first + ("." + second if second else "")
                with self.subTest(name=name, reference="%s.%s" % (module, attribute)):
                    self.assertIn(attribute, module_names(module))

    def test_named_aat_commands_exist(self):
        commands = aat_commands()
        self.assertIn("verify", commands)
        for name in REFERENCE_DOCS.values():
            for command in AAT_RE.findall(self.text(name)):
                with self.subTest(name=name, command=command):
                    self.assertIn(command, commands)

    def test_documents_are_not_installed_as_agents_or_skills(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json")
                              .read_text(encoding="utf-8"))
        for name in REFERENCE_DOCS.values():
            with self.subTest(name):
                self.assertFalse((ROOT / ".claude" / "agents" / (name + ".md")).exists())
                self.assertFalse((ROOT / ".claude" / "skills" / name).exists())
                self.assertFalse(any(name in agent for agent in manifest["agents"]))
                self.assertFalse(self.text(name).startswith("---"))

    def test_index_lists_every_document(self):
        index = (ROOT / REFERENCE_DIR / "README.md").read_text(encoding="utf-8")
        for entry_id, name in REFERENCE_DOCS.items():
            with self.subTest(entry_id):
                self.assertIn("| %s | [%s.md](%s.md) |" % (entry_id, name, name), index)
        listed = {p.stem for p in (ROOT / REFERENCE_DIR).glob("*.md") if p.name != "README.md"}
        self.assertEqual(listed, set(REFERENCE_DOCS.values()))

    def test_no_claim_above_structural(self):
        for name in REFERENCE_DOCS.values():
            with self.subTest(name):
                section = self.text(name).split("## Evidence level", 1)[1]
                self.assertIn("Structurally valid only", section)
                self.assertIn("has not been followed in a recorded", section)


class ReferenceIntegrityCase(unittest.TestCase):
    def test_toolkit_has_no_broken_reference(self):
        self.assertEqual(broken_references(ROOT), [])

    def test_the_check_covers_every_kind_of_source(self):
        checked = {p.relative_to(ROOT).as_posix() for p in _markdown_files(ROOT)}
        for expected in (".claude/CLAUDE.md", ".claude/agents/android-architect.md",
                         ".claude/skills/mobile-verification/SKILL.md",
                         ".claude/skills/mobile-verification/references/visual-diff-spec.md",
                         "docs/reference-docs/mobile-verifier.md", "docs/status.md",
                         "README.md"):
            with self.subTest(expected):
                self.assertIn(expected, checked)
        self.assertTrue(any(p.startswith("commands/") for p in checked))
        self.assertTrue(any(p.startswith("packs/") for p in checked))


class BrokenReferenceFixtureCase(unittest.TestCase):
    """A copy of the parts of the toolkit the check reads, broken one
    reference at a time."""

    def setUp(self):
        self.tmp = Path(tempfile.mkdtemp())
        self.addCleanup(shutil.rmtree, self.tmp, ignore_errors=True)
        for name in (".claude", ".claude-plugin", "catalog", "commands", "docs", "packs",
                     "templates", "scripts", "schemas"):
            shutil.copytree(ROOT / name, self.tmp / name,
                            ignore=shutil.ignore_patterns("__pycache__"))
        for path in ROOT.glob("*.md"):
            shutil.copy2(path, self.tmp / path.name)
        shutil.copy2(ROOT / "LICENSE", self.tmp / "LICENSE")
        shutil.copy2(ROOT / "NOTICE", self.tmp / "NOTICE")
        github = ROOT / ".github"
        if github.is_dir():
            shutil.copytree(github, self.tmp / ".github")

    def append(self, relative, text):
        path = self.tmp / relative
        path.write_text(path.read_text(encoding="utf-8") + text, encoding="utf-8")

    def test_fixture_starts_clean(self):
        self.assertEqual(broken_references(self.tmp), [])

    def test_broken_link_in_a_reference_document(self):
        self.append("docs/reference-docs/mobile-verifier.md",
                    "\nSee [gone](../../scripts/no_such_module.py).\n")
        found = broken_references(self.tmp)
        self.assertEqual(len(found), 1, found)
        self.assertTrue(found[0][0].startswith("docs/reference-docs/mobile-verifier.md:"))
        self.assertEqual(found[0][1], "../../scripts/no_such_module.py")

    def test_deleted_harness_module_breaks_the_reference_documents(self):
        (self.tmp / "scripts" / "evidencecheck.py").unlink()
        sources = {where.split(":", 1)[0] for where, target in broken_references(self.tmp)
                   if target.endswith("evidencecheck.py")}
        for name in REFERENCE_DOCS.values():
            with self.subTest(name):
                self.assertIn("%s/%s.md" % (REFERENCE_DIR, name), sources)

    def test_missing_catalog_asset(self):
        (self.tmp / REFERENCE_DIR / "mobile-compactor.md").unlink()
        found = broken_references(self.tmp)
        self.assertIn(("REF-001 asset_path", "docs/reference-docs/mobile-compactor.md"), found)

    def test_missing_skill_reference_file(self):
        (self.tmp / ".claude/skills/mobile-verification/references/visual-diff-spec.md").unlink()
        found = broken_references(self.tmp)
        self.assertIn(("references/visual-diff-spec.md"),
                      {target for _, target in found})
        self.assertTrue(any(where.startswith(".claude/skills/mobile-verification/SKILL.md:")
                            for where, _ in found))

    def test_skill_reference_named_in_code(self):
        self.append(".claude/skills/mobile-memory/SKILL.md",
                    "\nRead references/no-such-reference.md first.\n")
        found = broken_references(self.tmp)
        self.assertEqual([t for _, t in found], ["references/no-such-reference.md"])

    def test_missing_agent_named_by_the_manifest(self):
        (self.tmp / ".claude/agents/test-engineer.md").unlink()
        found = broken_references(self.tmp)
        self.assertIn((".claude-plugin/plugin.json agents", "./.claude/agents/test-engineer.md"),
                      found)

    def test_missing_pack_asset(self):
        pack = self.tmp / "packs" / "pack-specialist-devices"
        shutil.rmtree(pack / "skills" / "wear-compose-m3")
        found = broken_references(self.tmp)
        self.assertIn(("packs/pack-specialist-devices/pack.json skills",
                       "skills/wear-compose-m3/SKILL.md"), found)

    def test_broken_link_in_a_command(self):
        command = sorted((self.tmp / "commands").glob("*.md"))[0]
        self.append("commands/" + command.name, "\n[missing](../docs/no-such-page.md)\n")
        found = broken_references(self.tmp)
        self.assertEqual([t for _, t in found], ["../docs/no-such-page.md"])

    def test_link_leaving_the_root_is_broken(self):
        self.append("docs/status.md", "\n[outside](../../outside.md)\n")
        self.assertEqual([t for _, t in broken_references(self.tmp)], ["../../outside.md"])

    def test_links_in_code_and_anchors_are_ignored(self):
        self.append("docs/status.md",
                    "\n`[code](no-such.md)`\n\n```\n[block](no-such.md)\n```\n"
                    "[anchor](#status) [web](https://example.com/x.md)\n")
        self.assertEqual(broken_references(self.tmp), [])


if __name__ == "__main__":
    unittest.main()
