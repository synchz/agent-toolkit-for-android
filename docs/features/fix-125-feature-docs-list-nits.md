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
- A line that leaves a list item known to be open and starts with a closing
  or self-closing tag of `pre`, `script`, `style` or `textarea` (`</pre>`,
  `</script>`, `</style>`, `</textarea>`, `<pre/>`) starts an HTML block
  that runs to the next blank line, so the headings right after it do not
  count. A type 1 to 5 start on that line (`<pre>`, `<script>`, `<?`,
  `<!DOCTYPE`, `<![CDATA[`) keeps its own end condition.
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
    block quote, a thematic break or a line without a list marker.
  - `_is_tag_line(line)` says whether a line starts only a type 7 HTML
    block, a complete tag alone on its line, and not a block of types 1 to 6.
  - `headings()` tracks `item`, the content column of the outermost list
    item known to be open, and `fresh`, which is true at the start of the
    document, after a blank line and after a column-0 heading. On a fresh
    line `item` is set from `_item_column`; it is cleared by a line indented
    less than it, a blank line, a fence, an HTML block, a line inside an HTML
    comment and a heading. A type 7 tag line indented at least to `item`
    starts a block that also ends at the first non-blank line indented less
    than `item`, and that line is then read as usual.
  - `_RAW_TAG_EDGE` matches a line that starts with a closing or
    self-closing tag of a type 1 name. When the line that leaves a list item
    matches it and is not itself a type 1 to 5 start, `headings()` starts an
    HTML block there that runs to the next blank line, instead of reading
    the line as paragraph text.
  - When a blank line ends an HTML block, `headings()` resets the same state
    as any other blank line: no paragraph, table or list item is open and
    the next line is fresh.
  - The module docstring, the `headings()` docstring and the `--help`
    description state the new rule and the remaining limits, and say that
    only type 6 and type 7 blocks inside a list item run to the next blank
    line, while types 1 to 5 keep their own end conditions.
- `scripts/test_feature_docs.py`: ten tests, one of which replaces an
  earlier test, listed under Tests and evidence, and a documentation
  assertion that the
  docstring, `--help`, [ci.md](../ci.md) and [README.md](README.md) state
  that an HTML block inside a list item runs to the next blank line.
- [ci.md](../ci.md#feature-docs-check) and [README.md](README.md) describe
  the rule and the limits. The index row in [README.md](README.md) links
  pull request #126.
- The permission manifest and SBOM were regenerated with
  `python3 scripts/aat.py security-audit --root . --write-manifests`.

## Out of scope and known limits

- The check is still not a full CommonMark parser. It fails closed, not
  counting headings that Markdown renders, when it cannot tell that a list
  item is open. Any other HTML block inside a list item runs to the next
  blank line, though Markdown ends it at the first line that leaves the
  item. Examples: a tag line in a list item whose first line follows
  paragraph text (`Text`, `- a`, `  - b`, `  <span>`), a tag line after a
  blank line in the item, a block tag such as `<div>` in a list item, a tag
  line after an HTML comment in the item, and a tag line after a lazy line
  that follows a list item starting with indented code.
- Renderers disagree on a tag line that ends a list item or block quote,
  such as `-<tab>item` followed by `  <span>`. commonmark.js and
  markdown-it read it as a lazy continuation of the item's paragraph and
  render the headings after it; pandoc 3.9 (`commonmark` and `gfm`) starts
  an HTML block and hides them. The check keeps hiding them.
- Two false passes that the check already had at `9d08d10` are not changed
  here; they are listed under Follow-ups. Both were found by the
  differential runs recorded under Tests and evidence.

## Tests and evidence

New and updated tests in `scripts/test_feature_docs.py`:

- `test_tag_line_inside_an_open_list_item_does_not_hide_headings`: tag
  lines indented 2, 3 and 4 spaces after `- a` and `  -<tab>b`, after
  `-<tab><tab>item` and after `-<tab>   item`, and further cases such as
  `-     item`, an empty `-` item and `1.<tab><tab>item`.
- `test_item_column_follows_the_list_item_rules`: the content column of 22
  first lines, including the five-column and empty item rules.
- `test_html_block_inside_a_list_item_ends_at_the_first_line_leaving_it`: the
  line that leaves the item is read as usual, so a fence or a tag line on it
  still hides the headings.
- `test_tag_line_not_inside_an_open_list_item_still_starts_a_block`: controls
  that must hide the headings, including column-0 and 1-space `<span>` lines,
  `-<tab>item` followed by a 2- or 3-space `<span>`, `> quote` followed by
  `<span>`, and a `-` after paragraph text.
- `test_html_block_inside_a_list_item_fails_closed_when_the_item_is_unknown`:
  the known limits above still fail closed. It replaces
  `test_html_block_inside_a_list_item_fails_closed`, whose `- a` / `  - b`,
  `-     item` and empty `-` cases now pass.
- `test_tag_line_inside_an_open_list_item_passes_end_to_end`: a `feat/x`
  branch in a real temporary git repository with a feature doc that has the
  three reported cases passes.
- `test_tag_line_inside_a_list_item_without_its_content_column_fails_end_to_end`:
  the same kind of branch with `-<tab><tab>item` followed by a 1-space
  `<span>` fails with every section missing.
- `test_raw_tag_line_leaving_a_list_item_starts_a_block`: the two reported
  documents (`-<tab><tab>item` or `- a` and `  -<tab>b`, then `  <span>`,
  then `</pre>` and the headings) and the same with `</script>`,
  `</style>`, `</textarea>`, `<pre/>`, `</PRE>`, an indented `</pre>` with
  text after it and an empty `-` item all fail with every section missing,
  and so do `<pre>`, `<script>`, `<?x`, `<!DOCTYPE html` and `<![CDATA[`
  on the line that leaves the item. With a blank line after `</pre>` or
  `<pre/>` the headings count.
- `test_raw_tag_line_leaving_a_list_item_fails_end_to_end`: a `fix/x`
  branch in a real temporary git repository with the first reported
  document fails (exit 1) with every section missing.
- `test_blank_line_ending_an_html_block_lets_a_list_item_start`: `<span>`,
  a blank line, `-` and `  <span>`, and two similar documents, now pass;
  controls after a type 1 or 3 block, or with a tag line that is not in a
  list item known to be open, still fail with every section missing.
- `test_heading_rule_is_documented` now also asserts the list item rule,
  the type 6 and type 7 next-blank-line limit, the types 1 to 5 end
  conditions and the `<pre/>` rule.

Differential runs: every probe was rendered by commonmark.js 0.31,
markdown-it-py 4.4.0 in CommonMark mode and pandoc 3.9 with the
`commonmark` and `gfm` readers. A false pass is a document the check passes
while any of the four renderers hides a section heading. Each probe was
also run through the check at `9d08d10`.

- 19 reported cases and 45 test inputs: no false pass; the 6 remaining
  false rejects are the known limits above.
- 18,500 generated probes (a list item first line, a middle line, a tag line
  at 11 indents and a following line, then the headings): the new check has
  no false pass that the check at `9d08d10` does not also have, and no
  reject where the old check passed.
- 13,500 random documents built from a vocabulary of list, quote, tag,
  fence and comment lines, with the section headings either at the end or
  between the lines: no reject where the old check passed. Four documents
  pass the new check while a renderer hides a heading and the old check
  rejected them. Each of them has a column-0 `</pre>` line, the existing
  false pass listed under Follow-ups, which the old check did not reach
  because an earlier tag line already hid the rest of the document. With
  `</pre>` replaced by plain text, the check and all four renderers agree.

The three new tests fail against the script at `c68c8d3` (13 failures,
counting subtests) and pass on the fix.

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

The differential runs above were not repeated for this fix.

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

- Fix an existing false pass: a fence opened inside a list item with 1 to 3
  spaces of indent (`- item`, then `` ``` `` indented 2 spaces) is closed by
  the check at a column-0 fence line, but Markdown ends the item and its
  fence at that line and opens a new fence there, which hides the headings
  after it.
- Fix an existing false pass: a closing tag of a raw HTML element alone on a
  line outside a paragraph and outside the line that leaves a list item
  known to be open (`</pre>`, `</script>`, `</style>`,
  `</textarea>`) or `<pre/>` is read as text by the check, but commonmark.js,
  markdown-it and pandoc start an HTML block there that hides the headings
  up to the next blank line.
- Decide whether to treat a block tag such as `<div>` inside a list item
  known to be open in the same way as a tag line.
