# FIX-125: list item follow-ups in the feature docs check

A follow-up to pull request #125, which added `scripts/check_feature_docs.py`.
This page records what the change fixes, how it was checked and what it
leaves out. Evidence levels follow [status.md](../status.md): the change is
structurally valid and tested with fixtures and real temporary git
repositories; it was not exercised in a Claude Code session and not verified
in Android, and neither applies to a documentation check.

## Requirement

- The review of #125 at `1016c28` approved the check and listed follow-ups,
  all of which failed closed: a complete tag line such as `<span>`, indented
  2 to 4 spaces, made the check reject a feature doc whose headings Markdown
  renders when it followed `- a` and `  -<tab>b` (a nested list item with a
  tab after the inner marker), `-<tab><tab>item` (two tabs after the marker)
  or `-<tab>   item` (a tab and three spaces after the marker).
- The same review asked that the module docstring state that an HTML block
  inside a list item runs to the next blank line.
- The review of #126 at `c68c8d3` found one false pass that the new exit
  path introduced: a closing or self-closing tag line of a type 1 name,
  such as `</pre>` or `<pre/>`, on the line that leaves a list item known
  to be open was read as paragraph text, so the headings after it counted,
  while Markdown hides them up to the next blank line. The same review
  asked that the documentation say which HTML block types run to the next
  blank line inside a list item.
- Two further reviews of #126 at `c68c8d3` asked for these changes:
  - a column-0 `</pre>`, `</script>`, `</style>`, `</textarea>` or `<pre/>`
    line that does not continue a paragraph starts an HTML block that runs
    to the next blank line, at the top level as well as on the line that
    leaves a list item (`-     item`, `  <span>`, `## Requirement`,
    `</pre>` and the other six headings passed at `c68c8d3`);
  - a no-break space or other Unicode space after a list marker is item
    content, not blank (`-   ` and a no-break space, then `  <span>`,
    passed at `c68c8d3`);
  - a fence opened inside a list item ends with the item, and the line that
    leaves the item is read again, so a column-0 fence line there opens a
    new fence (`- item`, a fence indented 2 spaces and a column-0 fence
    passed at `c68c8d3`); where the fence's container is not known, the
    check fails closed;
  - the index row and the changelog link #126, the documentation says that
    only type 6 and type 7 blocks inside a list item run to the next blank
    line, and each list item prefix of the end-to-end positive test has its
    own fixture.
- The check must never count a heading that Markdown hides. Every case where
  the tag line ends the list item and opens a type 7 HTML block at the top
  level, such as `-<tab>item` followed by `<span>` indented 0 to 3 spaces,
  or `> quote` followed by `<span>`, must still hide the headings after it.

## Use cases

1. A contributor nests an inline tag in a list item.
   - Actor: a contributor writing a feature doc.
   - Goal: the doc passes when its section headings render.
   - Flow: the doc has `- a`, `  -<tab>b` and `  <span>`, then the section
     headings at column 0; `python3 scripts/check_feature_docs.py --base
     origin/beta` reports all seven sections.
2. A contributor writes a list item that starts with indented code.
   - Actor: a contributor.
   - Goal: the doc passes when a tag line inside that item is followed by
     the section headings.
   - Flow: the doc has `-<tab><tab>item` or `-<tab>   item` (or
     `-     item`, or an empty `-` item), then `  <span>`, then the
     headings; the check counts them.
3. A reviewer relies on the gate not to count hidden headings.
   - Actor: a reviewer of a pull request.
   - Goal: a heading inside an HTML block is never counted.
   - Flow: after `-<tab>item`, a `<span>` indented 0 to 3 spaces still
     hides the headings that follow it, and so does a `<span>` after
     `> quote`.
4. A contributor puts a fenced code block in a list item.
   - Actor: a contributor.
   - Goal: the headings after the item count, and none that Markdown hides
     in a fence does.
   - Flow: the doc has `- item`, a fence indented 2 spaces and code, then the
     section headings at column 0, which end the item and its fence and
     count; a column-0 fence line right after the indented fence opens a
     new fence that hides them.

## Acceptance criteria

- A complete tag line alone on a line, indented at least to the content
  column of a list item that is known to be open, does not hide the
  column-0 headings after it. The item is known to be open when its first
  line follows a blank line, a column-0 heading or the start of the
  document, and every line since then is indented at least to that column,
  with no blank line, fence, HTML block or HTML comment between.
- The block that such a tag line starts ends at the first line indented less
  than the content column, and that line is read as usual: a fence, a tag
  line or an HTML block start on it still hides the headings after it.
- The content column follows the CommonMark list item rules, with tabs
  expanded to tab stops of four columns from the start of the line: the
  column after the marker and the whitespace after it, but one column after
  the marker when the item is empty or when five or more columns of
  whitespace follow the marker.
- A tag line after `- a` and `  -<tab>b`, after `-<tab><tab>item` and after
  `-<tab>   item`, indented 2, 3 or 4 spaces, no longer hides the headings.
  The same holds for `-     item` and an empty `-` item followed by a tag
  line indented 2 spaces.
- Every case where Markdown ends the list item and opens a type 7 HTML
  block still hides the headings: `-<tab>item` followed by `<span>` indented
  0, 1, 2 or 3 spaces, `-<tab><tab>item` or an empty `-` followed by
  `<span>` indented 0 or 1 space, `> quote` followed by `<span>`, and a `-`
  line that follows paragraph text, where it is a setext underline.
- A closing or self-closing tag of `pre`, `script`, `style` or `textarea`
  alone on a line (`</pre>`, `</script>`, `</style>`, `</textarea>`,
  `<pre/>`) that does not continue a paragraph starts an HTML block that
  runs to the next blank line, at the top level and on the line that leaves
  a list item, so the headings right after it do not count. It cannot
  interrupt a paragraph. A type 1 to 5 start on the line that leaves a list
  item (`<pre>`, `<script>`, `<?`, `<!DOCTYPE`, `<![CDATA[`) keeps its own
  end condition.
- Only spaces and tabs are blank after a list marker: `-   ` followed by
  U+00A0, U+2003, U+202F or U+3000 has its content at column 4.
- A fence opened inside a list item known to be open ends at the first
  non-blank line indented less than the item's content column, and that
  line is read as usual. A fence at the top level, including one indented 1
  to 3 spaces, closes on a closing fence of any indent up to 3 spaces. A
  fence indented 2 or 3 spaces whose container is not known stops the count
  of headings at its first line indented less than the fence.
- Where the check's guess about an HTML block or comment may differ from
  Markdown, an opener inside it that would change how later lines are read
  (a fence, or an HTML block that does not end at a blank line) stops the
  count of headings; so does the end of an HTML block with a comment still
  open in it. A heading that leaves a `<!--` open does not count.
- Lines end only at LF, CR or CR LF.
- A blank line that ends an HTML block leaves no paragraph open, so a list
  item on the next line is known to be open, as after any other blank line.
- The module docstring, `--help`, [ci.md](../ci.md#feature-docs-check) and
  [README.md](README.md) state the behaviour and state that any other type
  6 or type 7 HTML block inside a list item runs to the next blank line,
  while HTML blocks of types 1 to 5 keep their own end conditions.

## What was implemented

- `scripts/check_feature_docs.py`:
  - `_LIST_MARKER` and `_item_column(line)` give the content column of the
    list item a line starts, by the CommonMark rules above, or None for a
    block quote, a thematic break or a line without a list marker. The
    blank-item test is `_BLANK.fullmatch(after)`, spaces and tabs only, in
    place of `str.strip()`, which also strips Unicode spaces.
  - `_is_tag_line(line)` says whether a line starts only a type 7 HTML
    block, a complete tag alone on its line, and not a block of types 1 to
    6. `_html_block_end()` and `_is_tag_line()` no longer exclude the names
    `pre`, `script`, `style` and `textarea` from type 7, as in the CommonMark
    reference implementations; `<pre>` and the other type 1 openers still
    match type 1 first, so only closing and self-closing tags such as
    `</pre>` and `<pre/>` change. `_RAW_TAG_NAMES` and the earlier
    `_RAW_TAG_EDGE` special case on the line that leaves a list item are
    removed; that line is now read as usual and starts the block itself.
  - `headings()` tracks `item`, the content column of the outermost list
    item known to be open, and `fresh`, which is true at the start of the
    document, after a blank line and after a column-0 heading. On a fresh
    line `item` is set from `_item_column`; it is cleared by a line indented
    less than it, a blank line, a fence, an HTML block, a line inside an HTML
    comment and a heading. A type 7 tag line indented at least to `item`
    starts a block that also ends at the first non-blank line indented less
    than `item`, and that line is then read as usual.
  - `headings()` keeps the container of each fence: `fence_leave` is the
    content column of the list item it was opened in, `fence_top` says it is
    at the top level (opened at an indent of 0 or 1, or while `top` says no
    list item or block quote can be open) and `fence_unknown` says neither
    is known. A fence in a known item ends at the first non-blank line
    indented less than the item, and that line is read again as a possible
    opener. A fence whose container is not known stops the count at its
    first non-blank line indented less than the fence. `top` is true at the
    start, after a column-0 heading and after a top-level fence closes, and
    false after any line with a list or block quote marker.
  - `settled` says that no paragraph can be open before a line, and
    `html_unsure` marks an HTML block that Markdown may not have: a type 7
    block whose first line may continue a paragraph, or a block indented in
    a list item that is not known to be open. `_opens_block()` finds a fence
    opener or an HTML block start of types 1 to 5 (and, for comments, of any
    type). Such a line inside an unsure HTML block, or inside an HTML comment
    that Markdown may end sooner (`comment_unsure`: one opened inside a line
    of text, or an indented comment block in a list item that is not known
    to be open), stops the count, as does the end of an HTML block with a
    comment still open in it. A heading that leaves a comment open is not
    counted.
  - `_LINE_END` splits the text at LF, CR and CR LF only, in place of
    `str.splitlines()`.
  - When a blank line ends an HTML block, `headings()` resets the same state
    as any other blank line: no paragraph, table or list item is open and
    the next line is fresh.
  - The module docstring, the `headings()` docstring and the `--help`
    description state the rules and the remaining limits, and say that
    only type 6 and type 7 blocks inside a list item run to the next blank
    line, while types 1 to 5 keep their own end conditions.
- `scripts/test_feature_docs.py`: the tests listed under Tests and evidence,
  two helpers that commit one feature doc per branch and assert exit 1 or
  exit 0, and documentation assertions that the docstring, `--help`,
  [ci.md](../ci.md) and [README.md](README.md) state the rules.
- [ci.md](../ci.md#feature-docs-check) and [README.md](README.md) describe
  the rules and the limits. The index row in [README.md](README.md) links
  pull request #126, and so does the line in `CHANGELOG.md`.
- The permission manifest and SBOM were regenerated with
  `python3 scripts/aat.py security-audit --root . --write-manifests`.

## Out of scope and known limits

- The check is still not a full CommonMark parser. It fails closed, not
  counting headings that Markdown renders, when it cannot tell that a list
  item is open. Any other type 6 or type 7 HTML block inside a list item
  runs to the next blank line, though Markdown ends it at the first line
  that leaves the item. Examples: a tag line in a list item whose first line
  follows paragraph text (`Text`, `- a`, `  - b`, `  <span>`), a tag line
  after a blank line in the item, a block tag such as `<div>` in a list
  item, a tag line after an HTML comment in the item, and a tag line after
  a lazy line that follows a list item starting with indented code.
- The new stop rules fail closed for the rest of the document. A fence
  indented 2 or 3 spaces after a blank line in a list item, with a line
  inside it indented less than the fence, hides every later heading, even
  where the fence is at the top level and Markdown renders them. So does a
  fence or `<pre>` line right after a tag line that may continue a
  paragraph, without a blank line between. In a random sample of 20,000
  generated documents the share with a heading the check does not count
  while markdown-it-py renders it went from 3,741 at `9d08d10` to 4,231.
- Renderers disagree on a tag line that ends a list item or block quote,
  such as `-<tab>item` followed by `  <span>`. commonmark.js and
  markdown-it read it as a lazy continuation of the item's paragraph and
  render the headings after it; pandoc 3.9 (`commonmark` and `gfm`) starts
  an HTML block and hides them. The check keeps hiding them. The same holds
  for a no-break space after `-   `: markdown-it-py renders the headings
  after `  <span>`, and the check hides them.
- A fence line indented 4 or more spaces from the start of the line, which
  Markdown reads as a fence inside a list item with a deep enough content
  column, is not recognised as a fence; such lines are read as text, as
  before.

## Tests and evidence

Tests added or changed in `scripts/test_feature_docs.py` for the reviews of
`c68c8d3`:

- `test_closing_or_self_closing_raw_tag_line_starts_a_block`: `</pre>`,
  `</script>`, `</style>`, `</textarea>`, `<pre/>`, `</PRE>`, `</pre >`,
  `  </pre>`, `<script/>` and `<textarea/>` are tag lines for both
  `_is_tag_line()` and `_html_block_end()`, hide the headings after them at
  the top level, do not interrupt a paragraph and end at a blank line;
  `<pre />` and `<style />` open type 1 blocks; and the top-level case from
  the review hides the six headings after `</pre>`.
- `test_closing_raw_tag_line_at_the_top_level_fails_end_to_end`: Git-backed,
  exit 1, for the review's top-level case and for `</script>`, `</style>`,
  `</textarea>` and `<pre/>`.
- `test_raw_tag_line_leaving_a_list_item_starts_a_block` and
  `test_raw_tag_line_leaving_a_list_item_fails_end_to_end`: both reported
  list-exit documents, the second one Git-backed on its own branch, exit 1.
  `  </pre> text` on that line is paragraph text, so the headings count, as
  in Markdown.
- `test_ordinary_text_starting_with_a_tag_is_not_an_html_block`: no longer
  asserts that `</pre>` alone is text; `</pre> words`, `<pre/> words`,
  `</pre` and an indented `    </pre>` are.
- `test_item_column_follows_the_list_item_rules`: U+00A0, U+2003, U+202F and
  U+3000 after `-   ` give column 4.
- `test_unicode_whitespace_after_a_list_marker_is_item_content` and
  `test_unicode_whitespace_after_a_list_marker_fails_end_to_end`
  (Git-backed, exit 1).
- `test_only_lf_cr_and_crlf_end_a_line`, with a Git-backed case.
- `test_fence_inside_a_list_item_ends_with_the_item`: backtick, tilde and
  four-backtick fences in `- item`, `1. item`, nested and indented-code
  items, alone and combined with the review's tag line case; a closing
  fence inside the item and a heading that leaves the item still count.
- `test_indented_fence_at_the_top_level_closes_at_any_indent`: top-level
  fences indented 1 to 3 spaces close on a less indented closing fence.
- `test_fence_in_an_unknown_container_fails_closed` and
  `test_fence_inside_a_list_item_fails_end_to_end` (Git-backed, exit 1, four
  documents: the review's backtick and tilde cases and two standalone
  ones).
- `test_opener_inside_an_html_block_markdown_may_not_have_fails_closed`,
  `test_opener_inside_a_comment_markdown_may_end_sooner_fails_closed`,
  `test_heading_that_leaves_a_comment_open_does_not_count` and the updated
  `test_comment_marker_in_other_html_blocks_opens_a_comment`: the stop
  rules, with controls that still count.
- `test_tag_line_inside_an_open_list_item_passes_end_to_end`: now one
  Git-backed branch and feature doc per list item prefix.
- `test_heading_rule_is_documented`: also asserts the fence, line ending,
  no-break space and open comment rules.

Differential runs for this round compared the check with markdown-it-py
4.4.0 in CommonMark mode, the only reference renderer available in the
environment (pandoc and commonmark.js were not installed). A false pass is
a document in which the check counts a section heading that markdown-it-py
does not render.

- The cases from the three reviews and the queued false rejects: the check
  agrees with markdown-it-py on every false pass case; the queued cases
  (`- a` / `  -<tab>b`, `-<tab><tab>item`, `-<tab>   item`, `-     item`,
  an empty `-`, `- a` / `  - b` and `- > quote`, each followed by
  `  <span>`) still pass; the controls (`-<tab>item` followed by `<span>`
  indented 2 or 3 spaces, `> quote` / `<span>` and `- item` / `<span>`)
  still fail.
- 40,000 random documents per seed, built from 52 list, quote, tag, fence,
  comment and text lines with the section headings between them: 0 false
  passes for the check on seed 7 (6,529 for the check at `9d08d10`). With a
  wider vocabulary of 77 lines that adds inline comments, more tags and
  CDATA: 0 false passes on seed 5 (7,182 at `9d08d10`). Minimised false
  passes that only the new check has: none on seeds 1 to 5, 8, 9, 11 and 12.
- All 167 Markdown files of the repository give the same headings as with
  the check at `9d08d10`.

The new tests fail against the script at `c68c8d3` (101 failures, counting
subtests), and pass on the fix.

On commit `cceb727` (tree `afde612`), the fix of the reviews of `c68c8d3`,
with Python 3.13.5 on Linux:

- `python3 -m unittest scripts.test_feature_docs`: exit 0, `Ran 91 tests`,
  `OK`.
- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0,
  `Ran 3214 tests`, `OK (skipped=4)`.
- `python3 scripts/validate_toolkit.py`: exit 0, `0 warning(s)`.
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`.
- `python3 scripts/aat.py security-audit --root .`: exit 0, 7 of 7 checks
  passed.
- `ruff check --no-cache .` (ruff 0.17.6): exit 0, `All checks passed!`.
- `python3 scripts/check_feature_docs.py --base origin/beta`: exit 0,
  `Feature docs check passed.`

On commit `6d63eaa`, the fix of the review of #126, with Python 3.13.5 on
Linux:

- `python3 -m unittest scripts.test_feature_docs`: exit 0, `Ran 79 tests`,
  `OK`.
- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0,
  `Ran 3202 tests`, `OK (skipped=4)`.
- `python3 scripts/validate_toolkit.py`: exit 0, `0 warning(s)`.
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`.
- `python3 scripts/aat.py security-audit --root .`: exit 0, 7 of 7 checks
  passed.
- `ruff check --no-cache .`: exit 0, `All checks passed!`.
- `python3 scripts/check_feature_docs.py --base origin/beta`: exit 0,
  `Feature docs check passed.`

On commit `9803d7a`, with Python 3.13.5 on Linux:

- `python3 -m unittest scripts.test_feature_docs`: exit 0, `Ran 76 tests`,
  `OK` (70 tests at `9d08d10`).
- `python3 -m unittest discover -s scripts -p "test_*.py"`: exit 0,
  `Ran 3199 tests`, `OK (skipped=4)`.
- `python3 scripts/validate_toolkit.py`: exit 0, `OK: structural checks
  passed, 0 warning(s), file set: git`.
- `python3 scripts/validate_toolkit.py --format json`: exit 0, `"ok": true`.
- `python3 scripts/aat.py security-audit --root .`: exit 0, `security audit
  passed (7 of 7 checks passed)`.
- `ruff check --no-cache .`: exit 0, `All checks passed!`.
- `python3 scripts/check_feature_docs.py --base origin/beta`: exit 0,
  `Feature docs check passed.`

Not run: no Claude Code session, no Gradle build, no Android device or
emulator. CI run: see the pull request checks.

## Follow-ups

- Decide whether to treat a block tag such as `<div>` inside a list item
  known to be open in the same way as a tag line.
- Reduce the false rejects of the stop rules, for example by tracking a
  list item across blank lines, so that an indented fence after a blank
  line in a list item has a known container.
