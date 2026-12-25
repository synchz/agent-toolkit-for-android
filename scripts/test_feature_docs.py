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
from unittest import mock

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

    def assert_doc_fails_with_all_sections_missing(self, text):
        self.branch("feat/x", {"docs/features/x.md": text})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, out)
        self.assertIn("docs/features/x.md is missing section heading(s): %s"
                      % ", ".join(cfd.SECTIONS), out)
        self.assertNotIn("has all 7 sections", out)

    def test_headings_only_inside_a_four_backtick_fence_fail(self):
        # B02: a ``` line inside a ```` block does not close it.
        self.assert_doc_fails_with_all_sections_missing(
            "Intro.\n\n````markdown\n```\n" + full_doc() + "\n```\n````\n")

    def test_three_backtick_line_does_not_close_a_four_backtick_fence(self):
        text = "````\n```\n## Requirement\n````\n" + full_doc(skip=("Requirement",))
        self.branch("feat/x", {"docs/features/x.md": text})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, out)
        self.assertIn("missing section heading(s): Requirement", out)

    def test_headings_only_inside_a_backtick_fence_fail(self):
        self.assert_doc_fails_with_all_sections_missing("```\n" + full_doc() + "\n```\n")

    def test_headings_only_inside_a_tilde_fence_fail(self):
        self.assert_doc_fails_with_all_sections_missing("~~~~\n~~~\n" + full_doc() + "\n~~~~\n")

    def test_one_fence_character_does_not_close_the_other(self):
        self.assert_doc_fails_with_all_sections_missing(
            "```\n~~~\n" + full_doc() + "\n```\n")
        self.assertEqual(cfd.missing_sections("~~~\n```\n" + full_doc() + "\n~~~\n"),
                         list(cfd.SECTIONS))

    def test_closing_fence_with_trailing_text_does_not_close_the_fence(self):
        self.assert_doc_fails_with_all_sections_missing(
            "```\ncode\n``` not a close\n" + full_doc() + "\n")

    def test_headings_only_inside_an_html_comment_fail(self):
        self.assert_doc_fails_with_all_sections_missing("<!--\n" + full_doc() + "\n-->\n")

    def test_headings_inside_single_line_html_comments_fail(self):
        text = "\n".join("<!-- ## %s -->" % s for s in cfd.SECTIONS) + "\n"
        text += "\n".join("<!-- c -->## %s" % s for s in cfd.SECTIONS) + "\n"
        self.assert_doc_fails_with_all_sections_missing(text)

    def test_valid_closing_fence_followed_by_headings_passes(self):
        text = ("Example:\n\n````md\n```\n## Requirement\n```\n````  \n\n"
                "~~~\n## Use cases\n~~~~\n\n<!-- note\n## Follow-ups\n-->\n"
                + full_doc().replace("## Requirement", "## Requirement <!-- r -->"))
        self.branch("feat/x", {"docs/features/x.md": text})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, out)
        self.assertIn("OK: docs/features/x.md has all 7 sections.", out)

    def test_backtick_line_with_a_backtick_info_string_is_not_a_fence(self):
        text = "``` inline ` code ```\n" + full_doc()
        self.assertEqual(cfd.missing_sections(text), [])

    def test_headings_in_a_fence_indented_under_a_list_item_fail(self):
        # B03: a fence indented four spaces under a list item is code in
        # Markdown, though not a top-level fence; its indented headings must
        # not count.
        text = ("- Example\n\n    ```markdown\n"
                + "".join("  ## %s\n" % s for s in cfd.SECTIONS) + "    ```\n")
        self.assert_doc_fails_with_all_sections_missing(text)

    def test_headings_in_a_deeper_fence_under_a_list_item_fail(self):
        # B03: the list item layout from the review, a fence six spaces in
        # with headings four spaces in; Markdown renders them all as code.
        text = ("- Example\n\n      ```markdown\n"
                + "".join("    ## %s\n" % s for s in cfd.SECTIONS) + "      ```\n")
        self.assert_doc_fails_with_all_sections_missing(text)

    def test_headings_only_inside_a_blockquote_fail(self):
        text = "".join("> ## %s\n>\n> Text.\n>\n" % s for s in cfd.SECTIONS)
        self.assert_doc_fails_with_all_sections_missing(text)

    def test_headings_only_inside_an_indented_code_block_fail(self):
        text = "Example:\n\n" + "".join("    ## %s\n" % s for s in cfd.SECTIONS)
        self.assert_doc_fails_with_all_sections_missing(text)

    def test_column_zero_headings_pass(self):
        self.branch("feat/x", {"docs/features/x.md": full_doc()})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, out)
        self.assertIn("OK: docs/features/x.md has all 7 sections.", out)

    def test_indented_headings_do_not_count(self):
        for indent in (1, 2, 3):
            with self.subTest(indent=indent):
                text = full_doc().replace("## Requirement", " " * indent + "## Requirement")
                self.assertEqual(cfd.missing_sections(text), ["Requirement"])
        self.assertEqual(cfd.missing_sections(full_doc()), [])

    def test_comment_marker_in_inline_code_does_not_hide_headings(self):
        # N03: a `<!--` inside a code span is code, not a comment opener.
        text = ("Write `<!--` to start a comment and ``a ` <!-- b`` too.\n\n"
                + full_doc())
        self.branch("feat/x", {"docs/features/x.md": text})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, out)
        self.assertIn("OK: docs/features/x.md has all 7 sections.", out)

    def test_comment_marker_in_a_fence_does_not_hide_headings(self):
        text = "Example:\n\n```html\n<!-- open\n```\n\n" + full_doc()
        self.branch("feat/x", {"docs/features/x.md": text})
        code, out = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, out)
        self.assertIn("OK: docs/features/x.md has all 7 sections.", out)

    def test_real_comment_after_inline_code_is_still_stripped(self):
        text = ("Use `x` here <!-- start\n" + full_doc() + "\n-->\n")
        self.assertEqual(cfd.missing_sections(text), list(cfd.SECTIONS))
        text = "An unclosed ` backtick <!--\n" + full_doc() + "\n-->\n"
        self.assertEqual(cfd.missing_sections(text), list(cfd.SECTIONS))
        text = "``<!--` not closed by one backtick\n" + full_doc() + "\n-->\n"
        self.assertEqual(cfd.missing_sections(text), list(cfd.SECTIONS))

    # B04: headings inside CommonMark raw HTML blocks are raw text, not
    # headings. Types 1-5 run to their closing marker, across blank lines;
    # types 6 and 7 run to a blank line.

    def test_headings_only_inside_raw_html_blocks_fail(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        cases = {
            "pre": "<pre>\n" + full_doc() + "\n</pre>\n",
            "script": "<script>\n" + full_doc() + "\n</script>\n",
            "style": "<STYLE type=\"text/css\">\n" + full_doc() + "\n</style>\n",
            "textarea": "<textarea>\n" + full_doc() + "\n</textarea>\n",
            "processing instruction": "<?x a ?\n" + full_doc() + "\n? b ?>\n",
            "cdata": "<![CDATA[\n" + full_doc() + "\n]]>\n",
            "declaration": "<!DOCTYPE html\n" + full_doc() + "\n>\n",
            "div": "<div>\n" + tight + "</div>\n",
            "details": "<details>\n<summary>More</summary>\n" + tight + "</details>\n",
            "complete tag": "Intro.\n\n<span class=\"x\">\n" + tight + "</span>\n",
            "closing tag": "</custom-tag>\n" + tight,
            "unclosed pre": "<pre>\n" + full_doc(),
        }
        for name, text in cases.items():
            with self.subTest(block=name):
                self.assertEqual(cfd.missing_sections(text), list(cfd.SECTIONS))

    def test_div_followed_by_a_blank_line_and_headings_passes(self):
        text = "<div>\n\n" + full_doc() + "\n</div>\n"
        self.assertEqual(cfd.missing_sections(text), [])
        text = "<div align=\"center\"><img src=\"x.png\"></div>\n\n" + full_doc()
        self.assertEqual(cfd.missing_sections(text), [])

    def test_headings_after_a_closed_raw_html_block_pass(self):
        for block in ("<pre>\ncode\n</pre>", "<pre>x</pre>", "<script>\nx\n</SCRIPT>",
                      "<!DOCTYPE html>", "<?x ?>", "<![CDATA[ x ]]>",
                      "<details>\n<summary>s</summary>"):
            with self.subTest(block=block):
                text = block + "\n" + full_doc()
                if block.startswith("<details>"):
                    text = block + "\n\n" + full_doc()
                self.assertEqual(cfd.missing_sections(text), [])

    def test_complete_tag_line_does_not_interrupt_a_paragraph(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        self.assertEqual(cfd.missing_sections("Some text\n<span>\n" + tight), [])
        self.assertEqual(cfd.missing_sections("Some text\n  more\n<span>\n" + tight), [])
        # A block tag (type 6) does interrupt a paragraph.
        self.assertEqual(cfd.missing_sections("Some text\n<div>\n" + tight),
                         list(cfd.SECTIONS))

    # B05: a tag line indented less than the content of a list item or block
    # quote ends the container, so a type 7 block starts there, even after
    # lazy continuation lines; the paragraph in the container does not stop it.

    def test_complete_tag_line_after_a_list_item_or_block_quote_starts_a_block(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        cases = {
            "bullet": "- item\n",
            "ordered": "1. item\n",
            "ordered with a parenthesis": "1) item\n",
            "block quote": "> quote\n",
            "nested list": "- a\n  - b\n",
            "list in a block quote": "> - item\n",
            "list item continuation": "- item\n  more\n",
            "lazy list line": "- item\nlazy\n",
            "lazy block quote line": "> quote\nlazy\n",
            "list item paragraph after a blank line": "- item\n\n  para\n",
            "tag indented less than the content": "1. item\n ",
            "tag indented less than a wide content": "-    item\n  ",
        }
        for name, prefix in cases.items():
            with self.subTest(container=name):
                self.assertEqual(cfd.missing_sections(prefix + "<span>\n" + tight),
                                 list(cfd.SECTIONS))

    def test_complete_tag_line_inside_a_list_item_or_block_quote_continues_it(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("- item\n  <span>\n", "> quote\n> <span>\n",
                       "1. item\n   <span>\n", "- item\n  more\n  <span>\n",
                       "- item\nlazy\n  <span>\n", "> - item\n>   <span>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), [])

    def test_complete_tag_line_after_a_fence_in_a_container_starts_a_block(self):
        # N06: a fence in a block quote or list item ends with its container;
        # the tag line after it starts a type 7 block.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("> ```\n> code\n", "> ~~~\n> code\n", "> ```\n> code\n> ```\n",
                       "- ```\n  code\n", "- ```\n  code\n  ```\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + "<span>\n" + tight),
                                 list(cfd.SECTIONS))

    def test_tag_line_after_a_list_item_fails_end_to_end(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        self.assert_doc_fails_with_all_sections_missing("- item\n<span>\n" + tight)

    # B06: a tab after a list marker advances to the next tab stop (a multiple
    # of four columns from the start of the line), so `-<tab>item` has its
    # content at column 4 and a tag line indented 2 or 3 spaces ends the item.

    def test_tag_line_after_a_tab_after_the_list_marker_starts_a_block(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for marker in ("-", "*", "+", "1.", "1)"):
            for indent in ("  ", "   "):
                for middle in ("", "lazy\n", "  more\n"):
                    text = "%s\titem\n%s%s<span>\n%s" % (marker, middle, indent, tight)
                    with self.subTest(text=text):
                        self.assertEqual(cfd.missing_sections(text), list(cfd.SECTIONS))
        # The tab stop is counted from the start of the line, not the marker.
        for prefix in ("-\t item\n   ", " -\titem\n   ", "-\t-item\n  "):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + "<span>\n" + tight),
                                 list(cfd.SECTIONS))

    def test_tag_line_after_a_tab_after_the_list_marker_controls(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for marker in ("-", "*", "+", "1."):
            for indent in ("", " "):
                with self.subTest(marker=marker, indent=indent):
                    self.assertEqual(cfd.missing_sections(
                        "%s\titem\n%s<span>\n%s" % (marker, indent, tight)),
                        list(cfd.SECTIONS))
            for indent in ("\t", "    "):
                for middle in ("", "lazy\n"):
                    with self.subTest(marker=marker, indent=indent, middle=middle):
                        self.assertEqual(cfd.missing_sections(
                            "%s\titem\n%s%s<span>\n%s" % (marker, middle, indent, tight)),
                            [])

    def test_indent_uses_tab_stops(self):
        self.assertEqual(cfd._indent("\tx"), 4)
        self.assertEqual(cfd._indent(" \tx"), 4)
        self.assertEqual(cfd._indent("   \tx"), 4)
        self.assertEqual(cfd._indent("    \tx"), 8)
        self.assertEqual(cfd._indent("\t\tx"), 8)
        self.assertEqual(cfd._paragraph_reach("-\titem", None), 4)
        self.assertEqual(cfd._paragraph_reach("1.\titem", None), 4)
        self.assertEqual(cfd._paragraph_reach(" -\titem", None), 4)
        self.assertEqual(cfd._paragraph_reach("-\t item", None), 5)

    # A tag line indented at least to the content column of a list item that
    # is still open is inside the item. Whatever it starts there, an HTML
    # block or a lazy paragraph line, ends at the first line that leaves the
    # item, so column-0 headings right after it render and count. A list
    # item whose first line is followed by five or more columns of
    # whitespace, or that is empty, has its content one column after the
    # marker.

    def test_tag_line_inside_an_open_list_item_does_not_hide_headings(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("- a\n  -\tb\n", "-\t\titem\n", "-\t   item\n"):
            for indent in ("  ", "   ", "    "):
                text = prefix + indent + "<span>\n" + tight
                with self.subTest(text=text):
                    self.assertEqual(cfd.missing_sections(text), [])
        for prefix in ("-     item\n  <span>\n", "-      item\n   <span>\n",
                       "-\n  <span>\n", "-   \n  <span>\n", "-\n    <span>\n",
                       "- a\n  - b\n  <span>\n", "1.\t\titem\n   <span>\n",
                       "1.\n   </span>\n", "Intro.\n\n- a\n  -\tb\n  <span>\n",
                       "# Title\n-\t\titem\n  <span>\n", "-\t\titem\n\t<span>\n",
                       "-\t\titem\n  <span>\n  more\n",
                       "-\t\titem\n  <span>\nlazy\n<span>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), [])

    def test_item_column_follows_the_list_item_rules(self):
        cases = {"- a": 2, "-\titem": 4, " -\titem": 4, "-\t item": 5,
                 "-\t\titem": 2, "-\t   item": 2, "-     item": 2, "-    item": 5,
                 "-": 2, "-   ": 2, "-\t": 2, "1.\t\titem": 3, "10.\titem": 4,
                 "1) x": 3, "   -     a": 5, "- a\t": 2,
                 "> - a": None, "- - -": None, "* * *": None, "text": None,
                 "-x": None, "    - a": None}
        for line, column in cases.items():
            with self.subTest(line=line):
                self.assertEqual(cfd._item_column(line), column)

    def test_html_block_inside_a_list_item_ends_at_the_first_line_leaving_it(self):
        # The line that leaves the item is read as usual, so a fence or a tag
        # line there still hides the headings after it.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("-\t\titem\n  <span>\n  ```\n```\n",
                       "-\t\titem\n  <span>\n <span>\n",
                       "-\t\titem\n  <span>\n<span>\n",
                       "- a\n  -\tb\n  <span>\n <span>\n",
                       "-\n  <span>\n<div>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), list(cfd.SECTIONS))

    def test_raw_tag_line_leaving_a_list_item_starts_a_block(self):
        # B01: a closing or self-closing tag of a type 1 name, such as
        # `</pre>` or `<pre/>`, on the line that leaves the item starts an
        # HTML block that runs to the next blank line, so the headings right
        # after it do not count. A type 1 to 5 start on that line keeps its
        # own end condition.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("-\t\titem\n  <span>\n</pre>\n",
                       "- a\n  -\tb\n  <span>\n</pre>\n",
                       "-\t\titem\n  <span>\n</script>\n",
                       "-\t\titem\n  <span>\n</style>\n",
                       "-\t\titem\n  <span>\n</textarea>\n",
                       "-\t\titem\n  <span>\n<pre/>\n",
                       "-\t\titem\n  <span>\n</PRE>\n",
                       "-\t\titem\n  <span>\n<pre />\n",
                       "-\t\titem\n  <span>\n </pre> text\n",
                       "-\n  <span>\n</pre>\n",
                       "-\t\titem\n  <span>\n<pre>\n",
                       "-\t\titem\n  <span>\n<script>\n",
                       "-\t\titem\n  <span>\n<?x\n",
                       "-\t\titem\n  <span>\n<!DOCTYPE html\n",
                       "-\t\titem\n  <span>\n<![CDATA[\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), list(cfd.SECTIONS))
        # The block ends at the next blank line, and the headings after it
        # count.
        for prefix in ("-\t\titem\n  <span>\n</pre>\n\n",
                       "-\t\titem\n  <span>\n<pre/>\n\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), [])

    def test_raw_tag_line_leaving_a_list_item_fails_end_to_end(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        self.branch("fix/x", {"docs/features/x.md":
                              "-\t\titem\n  <span>\n</pre>\n" + tight})
        code, out = self.run_check("fix/x")
        self.assertEqual(code, cfd.FAIL, out)
        self.assertIn("docs/features/x.md is missing section heading(s): %s"
                      % ", ".join(cfd.SECTIONS), out)
        self.assertNotIn("has all 7 sections", out)

    def test_blank_line_ending_an_html_block_lets_a_list_item_start(self):
        # A blank line that ends a type 6 or 7 HTML block leaves no paragraph
        # open, so the list item on the next line is known to be open.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("<span>\n\n-\n  <span>\n", "<div>\n\n- a\n  -\tb\n  <span>\n",
                       "- a\n  <div>\n\n-\t\titem\n  <span>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), [])
        # Controls: the blank line does not end a type 1 to 5 block, and a
        # tag line after the blank line but outside an item still hides.
        for prefix in ("<pre>\n\n-\n  <span>\n", "<?x\n\n-\n  <span>\n",
                       "<span>\n\n<span>\n", "<span>\n\n-\titem\n  <span>\n",
                       "- a\n  <div>\n\n  <span>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), list(cfd.SECTIONS))

    def test_tag_line_not_inside_an_open_list_item_still_starts_a_block(self):
        # Controls: the tag line is indented less than the content of every
        # open list item, or no list item is open, or the line before the
        # item may be paragraph text, so a type 7 block starts and hides the
        # headings.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("-\titem\n", "-\titem\nlazy\n", "> quote\n", "- a\n  -\tb\n",
                       "-\t\titem\n", "-\n", "1.\t\titem\n"):
            for indent in ("", " "):
                text = prefix + indent + "<span>\n" + tight
                with self.subTest(text=text):
                    self.assertEqual(cfd.missing_sections(text), list(cfd.SECTIONS))
        for prefix in ("-\titem\n  <span>\n", "-\titem\n   <span>\n",
                       "1.\t\titem\n  <span>\n", "> quote\n  <span>\n",
                       "text\n-\n  <span>\n", "a | b\n--|--\nc\n-\n  <span>\n",
                       "-\n\n  <span>\n", "- a\n\n  <span>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), list(cfd.SECTIONS))

    def test_html_block_inside_a_list_item_fails_closed_when_the_item_is_unknown(self):
        # Known limit: Markdown renders these headings, but the check cannot
        # tell that the list item is still open, so it runs the HTML block to
        # the next blank line and does not count them.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for prefix in ("Text\n- a\n  - b\n  <span>\n", "- a\n\n  - b\n  <span>\n",
                       "- a\n  <div>\n", "-\t\titem\n  <span>\n\n  <span>\n",
                       "- a\n  <!--\n  -->\n  <span>\n", "-\t\titem\nlazy\n <span>\n"):
            with self.subTest(prefix=prefix):
                self.assertEqual(cfd.missing_sections(prefix + tight), list(cfd.SECTIONS))

    def test_tag_line_inside_an_open_list_item_passes_end_to_end(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        doc = ("# X-01: Example\n\n- a\n  -\tb\n  <span>\n" + tight
               + "\n-\t\titem\n   <span>\n" + tight
               + "\n-\t   item\n    <span>\n" + tight)
        self.branch("feat/x", {"docs/features/x.md": doc})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, text)
        self.assertIn("OK: docs/features/x.md has all 7 sections.", text)

    def test_tag_line_inside_a_list_item_without_its_content_column_fails_end_to_end(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        self.assert_doc_fails_with_all_sections_missing(
            "# X-01: Example\n\n-\t\titem\n <span>\n" + tight)

    def test_tag_line_after_a_tab_after_the_list_marker_fails_end_to_end(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        self.assert_doc_fails_with_all_sections_missing("-\titem\n  <span>\n" + tight)

    def test_type_1_tag_names_must_end(self):
        # `<scriptx>` is not `<script>`: alone on a line it is a type 7 tag,
        # which cannot interrupt a paragraph and ends at a blank line.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for line in ("<scriptx>", "<prex>", "<stylesheet>", "<textareas>"):
            with self.subTest(line=line):
                self.assertEqual(cfd.missing_sections("Text\n" + line + "\n" + tight), [])
                self.assertEqual(cfd.missing_sections(line + "\n\n" + tight), [])
                self.assertEqual(cfd.missing_sections(line + "\n" + tight),
                                 list(cfd.SECTIONS))
        for line in ("<script>", "<script type=x>", "<script\t", "<script"):
            with self.subTest(line=line):
                self.assertEqual(cfd.missing_sections("Text\n" + line + "\n\n" + tight),
                                 list(cfd.SECTIONS))

    def test_comment_marker_in_a_raw_text_block_is_text(self):
        # In <script>, <style> and <textarea>, `<!--` is text; a comment opened
        # after the closing tag on the same line still counts.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for block in ("<textarea>\n<!--\n</textarea>", "<script>x <!-- y</script>",
                      "<style>\n<!--\n</style>", "<script>\n<!--\n</pre>"):
            with self.subTest(block=block):
                self.assertEqual(cfd.missing_sections(block + "\n\n" + tight), [])
        for block in ("<textarea>a</textarea> <!--", "<style>\n</style> <!--"):
            with self.subTest(block=block):
                self.assertEqual(cfd.missing_sections(block + "\n\n" + tight),
                                 list(cfd.SECTIONS))

    def test_comment_marker_in_other_html_blocks_opens_a_comment(self):
        # That HTML is passed through, and a browser reads `<!--` in it as a
        # comment that hides what follows, so the check fails closed.
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for block in ("<pre>\n<!--\n</pre>", "<div>\n<!--", "<span>\n<!--"):
            with self.subTest(block=block):
                self.assertEqual(cfd.missing_sections(block + "\n\n" + tight),
                                 list(cfd.SECTIONS))
                self.assertEqual(cfd.missing_sections(block + "\n-->\n\n" + tight), [])

    def test_ordinary_text_starting_with_a_tag_is_not_an_html_block(self):
        tight = "".join("## %s\n" % s for s in cfd.SECTIONS)
        for line in ("<span>text</span> more", "<prefix> words", "<a href=x>link</a>",
                     "<presentation> words", "</pre>", "< div>", "    <div>"):
            with self.subTest(line=line):
                self.assertEqual(cfd.missing_sections("\n" + line + "\n" + tight), [])

    def test_headings_only_inside_a_pre_block_fail_end_to_end(self):
        self.assert_doc_fails_with_all_sections_missing(
            "Intro.\n\n<pre>\n" + full_doc() + "\n</pre>\n")

    def test_unreadable_feature_doc_object_is_an_error(self):
        # N02: a git failure while reading a changed feature doc is ERROR, not
        # a missing document.
        self.branch("feat/x", {"docs/features/x.md": full_doc()})
        sha = git(self.repo, "rev-parse", "HEAD:docs/features/x.md").strip()
        (self.repo / ".git" / "objects" / sha[:2] / sha[2:]).unlink()
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.ERROR, text)
        self.assertIn("ERROR: cannot read a changed feature doc", text)
        self.assertNotIn("Feature docs check", text)

    def test_failing_tree_lookup_is_an_error(self):
        self.branch("feat/x", {"docs/features/x.md": full_doc()})
        real = cfd._git

        def failing(root, *args):
            if "ls-tree" in args:
                raise cfd.GitError("git ls-tree failed (exit 128): simulated")
            return real(root, *args)

        with mock.patch.object(cfd, "_git", failing):
            code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.ERROR, text)
        self.assertIn("simulated", text)

    def test_index_names_are_excluded_in_any_case(self):
        for name in ("README.md", "readme.md", "Readme.md", "INDEX.md", "index.md", "Index.md"):
            with self.subTest(name=name):
                self.assertFalse(cfd.is_feature_doc_path("docs/features/" + name))
        self.branch("feat/x", {"docs/features/readme.md": "# Index\n",
                               "docs/features/INDEX.md": "# Index\n",
                               "docs/features/index.md": "# Index\n"})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("FAIL: branch 'feat/x'", text)
        self.assertNotIn("missing section heading", text)

    def test_upper_case_md_suffix_is_a_feature_doc(self):
        for name in ("x.MD", "x.Md", "x.mD"):
            self.assertTrue(cfd.is_feature_doc_path("docs/features/" + name), name)
        for name in ("README.MD", "Index.Md", ".MD"):
            self.assertFalse(cfd.is_feature_doc_path("docs/features/" + name), name)
        self.branch("feat/x", {"docs/features/x.MD": full_doc()})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.PASS, text)
        self.assertIn("OK: feature doc changed: docs/features/x.MD", text)
        self.assertIn("OK: docs/features/x.MD has all 7 sections.", text)

    def test_incomplete_upper_case_md_doc_fails(self):
        self.branch("feat/x", {"docs/features/x.Md": full_doc(skip=("Follow-ups",))})
        code, text = self.run_check("feat/x")
        self.assertEqual(code, cfd.FAIL, text)
        self.assertIn("docs/features/x.Md is missing section heading(s): Follow-ups", text)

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


def feature_docs(directory=ROOT / "docs" / "features"):
    """The feature docs in `directory`, found the way the gate finds them."""
    return sorted(p for p in directory.iterdir()
                  if p.is_file() and cfd.is_feature_doc_path("docs/features/" + p.name))


class RepositoryFeatureDocsTests(unittest.TestCase):
    """The feature docs committed in this repository follow the convention."""

    def test_real_feature_docs_have_every_section(self):
        docs = feature_docs()
        self.assertTrue(docs)
        for path in docs:
            with self.subTest(path=path.name):
                self.assertEqual(
                    cfd.missing_sections(path.read_text(encoding="utf-8")), [])

    def test_index_lists_every_feature_doc(self):
        index = (ROOT / "docs" / "features" / "README.md").read_text(encoding="utf-8")
        for path in feature_docs():
            self.assertIn("(%s)" % path.name, index, path.name)

    def test_feature_doc_discovery_matches_the_gate(self):
        # N05: discovery is not limited to a lower-case .md suffix.
        with tempfile.TemporaryDirectory() as tmp:
            directory = Path(tmp)
            for name in ("a.md", "b.MD", "c.Md", "README.md", "index.MD", "x.txt"):
                (directory / name).write_text("x\n", encoding="utf-8")
            (directory / "sub.md").mkdir()
            self.assertEqual([p.name for p in feature_docs(directory)],
                             ["a.md", "b.MD", "c.Md"])

    def test_heading_rule_is_documented(self):
        texts = {
            "docstring": cfd.__doc__,
            "help": cfd.build_parser().format_help(),
            "features README": (ROOT / "docs" / "features" / "README.md").read_text(encoding="utf-8"),
            "ci.md": (ROOT / "docs" / "ci.md").read_text(encoding="utf-8"),
        }
        for name, text in texts.items():
            flat = " ".join(text.split())
            with self.subTest(doc=name):
                self.assertIn("column-0 ATX headings count", flat)
                self.assertIn("raw HTML blocks", flat)
                self.assertIn("type 6 or type 7 HTML block inside a list item runs to "
                              "the next blank line", flat)
                self.assertIn("types 1 to 5", flat)
                self.assertIn("keep their own end conditions", flat)
                self.assertIn("<pre/>", flat)
                self.assertIn("known to be open", flat)
        for name in ("docstring", "features README", "ci.md"):
            flat = " ".join(texts[name].split())
            with self.subTest(doc=name):
                self.assertIn("fail", flat)
                self.assertIn("`<!-- c -->## Requirement`", flat)
                self.assertIn("setext headings", flat)
                self.assertIn("after a list item or block quote line", flat)
                self.assertIn("`<script>`, `<style>` or `<textarea>`", flat)

    def test_pull_request_template_names_every_section(self):
        template = (ROOT / ".github" / "pull_request_template.md").read_text(encoding="utf-8")
        self.assertEqual(cfd.missing_sections(template), [])
        self.assertIn("docs/features/<story-id>-<slug>.md", template)
        self.assertIn("CHANGELOG.md", template)


if __name__ == "__main__":
    unittest.main()
