"""Tests of scripts/check_feature_docs.py, with real temporary git
repositories. Each test commits a base on `main`, branches, commits the
change under test and runs the check on `main...HEAD`."""

import contextlib
import io
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import check_feature_docs as cfd  # noqa: E402

IDENTITY = {"GIT_AUTHOR_NAME": "Test", "GIT_AUTHOR_EMAIL": "test@example.invalid",
            "GIT_COMMITTER_NAME": "Test", "GIT_COMMITTER_EMAIL": "test@example.invalid"}


def full_doc(title="X-01: Example", skip=()):
    parts = ["# %s\n" % title]
    for section in cfd.SECTIONS:
        if section not in skip:
            parts.append("## %s\n\nText.\n" % section)
    return "\n".join(parts)


def git(cwd, *args):
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(IDENTITY, GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull)
    return subprocess.run(["git", "-C", str(cwd), "-c", "commit.gpgsign=false",
                           "-c", "core.hooksPath=" + os.devnull] + list(args),
                          env=env, capture_output=True, text=True, check=True).stdout


class FeatureDocsGateTests(unittest.TestCase):
    def setUp(self):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        self.repo = Path(tmp.name) / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q", "-b", "main")
        self.commit({"README.md": "base\n",
                     "docs/features/README.md": "# Feature docs\n"}, "base")

    def commit(self, files, message, remove=()):
        for name, text in files.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
            git(self.repo, "add", "--", name)
        for name in remove:
            git(self.repo, "rm", "-q", "--", name)
        git(self.repo, "commit", "-q", "-m", message)

    def branch(self, name, files, remove=()):
        git(self.repo, "switch", "-q", "-c", name)
        self.commit(files, "change", remove=remove)

    def run_check(self, branch, base="main", head="HEAD"):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = cfd.main(["--root", str(self.repo), "--base", base,
                             "--head", head, "--branch", branch])
        return code, out.getvalue() + err.getvalue()

    def test_feat_branch_without_a_feature_doc_fails(self):
        self.branch("feat/x", {"scripts/x.py": "x = 1\n"})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("FAIL: branch 'feat/x'", text)
        self.assertIn("docs/features/<story-id>-<slug>.md", text)

    def test_feat_branch_with_a_complete_feature_doc_passes(self):
        self.branch("feat/x", {"scripts/x.py": "x = 1\n",
                               "docs/features/x.md": full_doc()})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, text)
        self.assertIn("OK: feature doc changed: docs/features/x.md", text)
        self.assertIn("OK: docs/features/x.md has all 7 sections.", text)

    def test_fix_branch_changing_only_the_index_fails(self):
        self.branch("fix/y", {"docs/features/README.md": "# Feature docs\n\nMore.\n"})
        code, text = self.run_check("fix/y")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("FAIL: branch 'fix/y'", text)

    def test_feat_branch_adding_only_a_non_markdown_file_fails(self):
        # B01: a file under docs/features/ that is not a feature doc does not
        # satisfy the gate.
        self.branch("feat/x", {"docs/features/assets/pic.txt": "not a doc\n"})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("FAIL: branch 'feat/x'", text)
        self.assertNotIn("OK: feature doc changed", text)

    def test_feat_branch_adding_only_a_nested_markdown_file_fails(self):
        # B01: a sectionless Markdown file in a subdirectory is not a feature
        # doc, so it neither satisfies the gate nor passes unchecked.
        self.branch("feat/x", {"docs/features/sub/x.md": "# No sections\n"})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("FAIL: branch 'feat/x'", text)
        self.assertNotIn("OK: feature doc changed", text)

    def test_non_markdown_file_directly_under_features_does_not_count(self):
        self.branch("fix/y", {"docs/features/notes.txt": "text\n"})
        code, text = self.run_check("fix/y")
        self.assertEqual(code, cfd.FAIL, text)

    def test_every_changed_feature_doc_is_checked(self):
        self.branch("feat/x", {"docs/features/a.md": full_doc(),
                               "docs/features/b.md": full_doc(skip=("Requirement",)),
                               "docs/features/assets/pic.txt": "x\n"})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("OK: docs/features/a.md has all 7 sections.", text)
        self.assertIn("docs/features/b.md is missing section heading(s): Requirement", text)
        self.assertNotIn("pic.txt", text.split("changed path(s).", 1)[1])

    def test_feature_doc_path_rule(self):
        for path in ("docs/features/dx-08-x.md", "docs/features/x.md"):
            self.assertTrue(cfd.is_feature_doc_path(path), path)
        for path in ("docs/features/README.md", "docs/features/assets/pic.txt",
                     "docs/features/sub/x.md", "docs/features/x.txt",
                     "docs/features/.md", "docs/features/", "docs/x.md",
                     "docs/featuresx.md"):
            self.assertFalse(cfd.is_feature_doc_path(path), path)

    def test_feature_and_case_variant_branches_are_gated(self):
        for name in ("feature/x", "Feat/x", "FIX/y", "Feature/z", "FEAT/x", "Fix/y"):
            with self.subTest(branch=name):
                self.assertTrue(cfd.is_gated(name))
        for name in ("chore/z", "docs/x", "feat-x", "features/x", "fixup/x", "featx/y"):
            with self.subTest(branch=name):
                self.assertFalse(cfd.is_gated(name))

    def test_feature_branch_without_a_feature_doc_fails(self):
        self.branch("feature/12-x", {"scripts/x.py": "x = 1\n"})
        code, text = self.run_check("feature/12-x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("FAIL: branch 'feature/12-x' starts with feat/, feature/ or fix/", text)

    def test_case_variant_branch_without_a_feature_doc_fails(self):
        self.branch("Feat/x", {"scripts/x.py": "x = 1\n"})
        for name in ("Feat/x", "FIX/x", "Feature/x"):
            with self.subTest(branch=name):
                code, text = self.run_check(name)
                self.assertEqual(code, cfd.FAIL, text)

    def test_case_variant_branch_with_a_complete_feature_doc_passes(self):
        self.branch("FIX/y", {"docs/features/y.md": full_doc()})
        code, text = self.run_check("FIX/y")
        self.assertEqual(code, cfd.PASS, text)
        self.assertIn("OK: feature doc changed: docs/features/y.md", text)

    def test_chore_branch_without_docs_passes(self):
        self.branch("chore/z", {"scripts/z.py": "z = 1\n"})
        code, text = self.run_check("chore/z")
        self.assertEqual(code, cfd.PASS, text)
        self.assertIn("a feature doc is not required", text)

    def test_feature_doc_missing_a_section_fails(self):
        self.branch("feat/x", {"docs/features/x.md": full_doc(skip=("Follow-ups",))})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("docs/features/x.md is missing section heading(s): Follow-ups", text)

    def test_incomplete_feature_doc_fails_on_any_branch(self):
        self.branch("chore/z", {"docs/features/x.md": full_doc(skip=("Use cases",))})
        code, text = self.run_check("chore/z")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("missing section heading(s): Use cases", text)

    def test_headings_match_case_insensitively_at_any_level(self):
        text = full_doc().replace("## Tests and evidence", "### TESTS AND EVIDENCE")
        self.branch("feat/x", {"docs/features/x.md": text})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, out)

    def test_section_names_in_plain_text_or_code_fences_do_not_count(self):
        text = full_doc(skip=("Follow-ups",)) + "\nFollow-ups\n\n```\n## Follow-ups\n```\n"
        self.assertEqual(cfd.missing_sections(text), ["Follow-ups"])

    def test_deleted_feature_doc_does_not_satisfy_the_gate(self):
        self.commit({"docs/features/old.md": full_doc()}, "old doc")
        self.branch("feat/x", {"scripts/x.py": "x = 1\n"}, remove=("docs/features/old.md",))
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)

    def test_head_is_read_from_the_revision_not_the_working_tree(self):
        self.branch("feat/x", {"docs/features/x.md": full_doc()})
        (self.repo / "docs/features/x.md").write_text("# emptied\n", encoding="utf-8")
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, text)

    def test_unresolvable_base_is_an_error(self):
        self.branch("feat/x", {"docs/features/x.md": full_doc()})
        code, text = self.run_check("feat/x", base="origin/missing")
        self.assertEqual(code, cfd.ERROR, text)
        self.assertIn("cannot resolve 'origin/missing'", text)
        self.assertIn("fetch-depth: 0", text)

    def test_unresolvable_head_is_an_error(self):
        code, text = self.run_check("feat/x", head="no-such-ref")
        self.assertEqual(code, cfd.ERROR, text)

    def test_branch_defaults_to_the_checked_out_branch(self):
        self.branch("feat/x", {"scripts/x.py": "x = 1\n"})
        out = io.StringIO()
        with contextlib.redirect_stdout(out):
            code = cfd.main(["--root", str(self.repo), "--base", "main"])
        self.assertEqual(code, cfd.FAIL, out.getvalue())

    def test_help_exits_zero_and_describes_the_rule(self):
        out = io.StringIO()
        with contextlib.redirect_stdout(out), self.assertRaises(SystemExit) as caught:
            cfd.main(["--help"])
        self.assertEqual(caught.exception.code, 0)
        for flag in ("--base", "--head", "--branch"):
            self.assertIn(flag, out.getvalue())


class RepositoryFeatureDocsTests(unittest.TestCase):
    """The feature docs committed in this repository follow the convention."""

    def test_real_feature_docs_have_every_section(self):
        docs = sorted(p for p in (ROOT / "docs" / "features").glob("*.md")
                      if p.name != "README.md")
        self.assertTrue(docs)
        for path in docs:
            with self.subTest(path=path.name):
                self.assertEqual(
                    cfd.missing_sections(path.read_text(encoding="utf-8")), [])

    def test_index_lists_every_feature_doc(self):
        index = (ROOT / "docs" / "features" / "README.md").read_text(encoding="utf-8")
        for path in (ROOT / "docs" / "features").glob("*.md"):
            if path.name != "README.md":
                self.assertIn("(%s)" % path.name, index, path.name)

    def test_pull_request_template_names_every_section(self):
        template = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
        self.assertEqual(cfd.missing_sections(template), [])
        self.assertIn("docs/features/<story-id>-<slug>.md", template)
        self.assertIn("CHANGELOG.md", template)


if __name__ == "__main__":
    unittest.main()
