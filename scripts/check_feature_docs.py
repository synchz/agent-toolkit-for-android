"""Check that a pull request branch carries its feature document.

The convention is described in docs/features/README.md: every `feat/`,
`feature/` or `fix/` pull request adds or updates
`docs/features/<story-id>-<slug>.md`, and every feature document has the
seven sections in `SECTIONS`.

The check compares two git revisions with `git diff --name-only BASE...HEAD`,
the changes on HEAD since it left BASE, and reads file contents from HEAD,
not from the working tree. Usage:

    python scripts/check_feature_docs.py --base origin/beta --head HEAD \
        --branch feat/<slug>

Pass and fail:

- A feature doc is a Markdown file (`.md`) directly under `docs/features/`,
  other than an index file: `README.md` or `INDEX.md` in any case (for
  example `readme.md` or `index.md`). Files in subdirectories of
  `docs/features/` and files of other types are not feature docs. The `.md`
  suffix is matched in any case: `x.MD` and `x.Md` are feature docs, so they
  satisfy the gate and are checked for sections like `x.md`.
- A branch whose name starts with `feat/`, `feature/` or `fix/`, in any
  case (for example `Feat/` or `FIX/`), fails unless at least one changed
  feature doc exists at HEAD. Other branches are not required to change a
  feature doc.
- On every branch, each changed feature doc that exists at HEAD must contain
  the seven section headings as Markdown ATX headings (any level,
  case-insensitive) that start at column 0: the `#` is the first character
  of the line. A heading indented by any number of spaces does not count,
  even where Markdown would render it as a heading, so a heading cannot be
  hidden in a code block nested in a list item, in a 4-space indented code
  block or in a block quote (`> ## Requirement`). Headings inside fenced
  code blocks and inside HTML comments do not count. A fence opens with
  three or more backticks or tildes and closes only on a line of the same
  character, at least as long as the opening run, followed by nothing but
  whitespace; an unclosed fence runs to the end of the document. A fence
  opened inside a list item known to be open (see below) ends at the first
  non-blank line indented less than the item's content column, and that
  line is read as usual, so a column-0 fence line there opens a new fence.
  A fence indented one to three spaces at the top level closes on a closing
  fence indented up to three spaces, whatever its own indent. Lines end
  only at LF, CR or CR LF, as in CommonMark; U+2028, U+0085, a form feed
  and the other characters Python also treats as line breaks do not end a
  line. An HTML
  comment runs from `<!--` to the next `-->`, across lines if need be, and
  is removed before headings are looked for. A `<!--` inside an inline code span (text between two equal
  runs of backticks on one line, such as `` `<!--` ``) is code, not the start
  of a comment.
- Only column-0 ATX headings count. Headings inside CommonMark raw HTML
  blocks do not count: `<pre>`, `<script>`, `<style>` or `<textarea>` up to
  the line holding `</pre>`, `</script>`, `</style>` or `</textarea>`; `<?`
  up to `?>`; `<!` and a letter, such as `<!DOCTYPE`, up to `>`;
  `<![CDATA[` up to `]]>`; and a block tag such as `<div>`, `<details>` or
  `<table>`, or a complete open or closing tag alone on a line that does not
  continue a paragraph, up to the next blank line. A closing or
  self-closing tag of `pre`, `script`, `style` or `textarea` alone on a
  line, such as `</pre>` or `<pre/>`, is such a tag line, as in the
  CommonMark reference implementations, at the top level and on a line
  that leaves a list item alike. A tag line after a list
  item or block quote line, indented less than the item's content (a tag
  line never continues a block quote), ends the container and starts a
  block, even after lazy continuation lines or a fence in the container.
  Columns are counted with tab stops of four from the start of the line,
  so after `-<tab>item` the item's content is at column 4 and a tag line
  indented 2 or 3 spaces ends it. An HTML block that is never closed runs
  to the end of the document. A `<!--` inside a `<script>`, `<style>` or
  `<textarea>` block is text.
- A complete tag line alone on a line (such as `<span>`) inside a list item
  that is known to be open does not hide the headings after the item. The
  item is known to be open when its first line follows a blank line, a
  column-0 heading or the start of the document, and every line since then
  is indented at least to the item's content column, with no blank line,
  fence, HTML block or HTML comment between. A tag line indented at least
  that far is inside the item, so the block it starts ends at the first
  line indented less, such as a column-0 heading, and that line is read as
  usual. The content column follows the CommonMark list item rules: the
  column after the marker and the whitespace after it, but one column after
  the marker when the item is empty (`-` alone) or when five or more columns
  of whitespace follow the marker (`-     item`, `-<tab><tab>item` or
  `-<tab>   item`), since the item then starts with an indented code block.
  Only spaces and tabs count as whitespace there: a no-break space or other
  Unicode space after the marker is item content. For example, `  <span>`
  after `- a` and `  -<tab>b`, or after `-<tab><tab>item`, is inside the
  outer item.
- These fail closed (the heading does not count, though Markdown may render
  it): a heading on the same line as the end of a comment
  (`<!-- c -->## Requirement`), any heading after a code span that crosses
  lines and contains `<!--`, setext headings (text underlined with `=`
  or `-`), headings after a `<!--` inside an HTML block other than
  `<script>`, `<style>` or `<textarea>` (a browser reads it as a comment),
  and headings right after a tag line that follows a paragraph indented by
  two or more spaces (it may be in a list item). Any other type 6 or
  type 7 HTML block inside a list item runs to the next blank line, though
  Markdown ends it at the first line that leaves the item, so headings
  right after it do not count. HTML blocks of types 1 to 5 (`<pre>`,
  `<script>`, `<style>`, `<textarea>`, `<!-- -->`, `<? ?>`, `<!X >` and
  CDATA) keep their own end conditions, inside a list item or not. That
  covers a block tag such as `<div>` in a list item, and a tag line in a
  list item that the check does not know to be open: one whose first line
  follows paragraph text, or with a blank line, fence, HTML block, HTML
  comment or lazy continuation line between the item's first line and the
  tag line. Container tracking is approximate: when unsure, the check lets
  an HTML block start, which hides headings rather than counting them.
  Where that guess may differ from Markdown, the check stops counting
  headings for the rest of the document on these lines, since every later
  fence and block could be read differently: a line indented less than a
  fence indented two or three spaces whose container is not known (it may
  be in a list item); a line opening a fence or an HTML block of types 1
  to 5 inside an HTML block that Markdown may not read as one (it starts
  with a tag line that may continue a paragraph, or is indented in a list
  item that is not known to be open); a line opening a fence or any HTML
  block inside an HTML comment that Markdown may end sooner (one opened
  inside a line of text, or a comment block indented in a list item that
  is not known to be open); and the end of an HTML block with a comment
  still open in it, which a later `-->` in Markdown text cannot close. A
  heading that leaves a `<!--` open does not count either, since the
  `<!--` is text in the heading.

Exit codes: 0 when the check passes, 1 when it fails, 2 when it cannot run
(a revision that does not resolve, no merge base, git missing or failing,
including a failure to read a changed feature doc at HEAD; a feature doc
that was deleted on HEAD is not an error).

Only the standard library is used. git runs without a shell, with read-only
commands only, isolated from the system and global git configuration, from
hooks and from inherited `GIT_*` variables.
"""

from __future__ import annotations

import argparse
import os
import re
import subprocess
import sys

FEATURE_DIR = "docs/features/"
INDEX = FEATURE_DIR + "README.md"
INDEX_NAMES = ("readme.md", "index.md")
GATED_PREFIXES = ("feat/", "feature/", "fix/")
SECTIONS = (
    "Requirement",
    "Use cases",
    "Acceptance criteria",
    "What was implemented",
    "Out of scope and known limits",
    "Tests and evidence",
    "Follow-ups",
)

PASS, FAIL, ERROR = 0, 1, 2

_HEADING = re.compile(r"^#{1,6}[ \t]+(.*?)(?:[ \t]+#+)?[ \t]*$")
_FENCE_OPEN = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_FENCE_CLOSE = re.compile(r"^ {0,3}(`{3,}|~{3,})[ \t]*$")
_COMMENT_OPEN, _COMMENT_CLOSE = "<!--", "-->"
_COMMENT_START = re.compile(r"^ {0,3}<!--")
_CODE_OR_COMMENT = re.compile(r"`+|<!--")

# CommonMark raw HTML blocks (spec section 4.6). Each start condition is
# paired with its end condition: a pattern searched for on each line, from
# the start line on. Type 2 (`<!--` ... `-->`) is the HTML comment handling
# above. Types 6 and 7 end at a blank line; type 7 cannot interrupt a
# paragraph.
_BLANK = re.compile(r"^[ \t]*$")
_RAW_TAGS = "pre|script|style|textarea"
_BLOCK_TAGS = (
    "address|article|aside|base|basefont|blockquote|body|caption|center|col|"
    "colgroup|dd|details|dialog|dir|div|dl|dt|fieldset|figcaption|figure|"
    "footer|form|frame|frameset|h1|h2|h3|h4|h5|h6|head|header|hr|html|iframe|"
    "legend|li|link|main|menu|menuitem|nav|noframes|ol|optgroup|option|p|"
    "param|search|section|source|summary|table|tbody|td|tfoot|th|thead|title|"
    "tr|track|ul")
_HTML_BLOCKS = (
    (re.compile(r"^ {0,3}<(?:%s)(?:[ \t>]|$)" % _RAW_TAGS, re.I),
     re.compile(r"</(?:%s)>" % _RAW_TAGS, re.I)),
    (re.compile(r"^ {0,3}<\?"), re.compile(r"\?>")),
    (re.compile(r"^ {0,3}<![A-Za-z]"), re.compile(r">")),
    (re.compile(r"^ {0,3}<!\[CDATA\["), re.compile(r"\]\]>")),
    (re.compile(r"^ {0,3}</?(?:%s)(?:[ \t]|/?>|$)" % _BLOCK_TAGS, re.I), _BLANK),
)
_ATTRIBUTE = (r"[ \t]+[A-Za-z_:][A-Za-z0-9_.:-]*"
              r"(?:[ \t]*=[ \t]*(?:[^ \t\"'=<>`]+|'[^']*'|\"[^\"]*\"))?")
_HTML_TAG_LINE = re.compile(
    r"^ {0,3}(?:<(?P<open>[A-Za-z][A-Za-z0-9-]*)(?:%s)*[ \t]*/?>"
    r"|</(?P<close>[A-Za-z][A-Za-z0-9-]*)[ \t]*>)[ \t]*$" % _ATTRIBUTE)
# Blocks whose content HTML reads as text: a `<!--` in them is not a comment.
_RAW_TEXT_OPEN = re.compile(r"^ {0,3}<(?:script|style|textarea)(?:[ \t>]|$)", re.I)
# Line endings: CommonMark ends a line only at LF, CR or CR LF, unlike
# `str.splitlines`, which also splits at U+2028, U+0085, form feed and others.
_LINE_END = re.compile(r"\r\n|\r|\n")

# Lines that are not paragraph text, used only to decide whether a type 7
# HTML block may start on the next line.
_CONTAINER = re.compile(r"^ {0,3}(?:>|(?:[-+*]|[0-9]{1,9}[.)])(?=[ \t]|$))[ \t]?")
_LIST_MARKER = re.compile(r"^ {0,3}(?:[-+*]|[0-9]{1,9}[.)])(?=[ \t]|$)")
_INDENTED = re.compile(r"^(?: {4}| {0,3}\t)")
_THEMATIC_BREAK = re.compile(r"^ {0,3}([-*_])(?:[ \t]*\1){2,}[ \t]*$")
_SETEXT_UNDERLINE = re.compile(r"^ {0,3}(?:=+|-+)[ \t]*$")
_TABLE_DELIMITER = re.compile(
    r"^ {0,3}\|?[ \t]*:?-+:?[ \t]*(?:\|[ \t]*:?-+:?[ \t]*)*\|?[ \t]*$")
_ANY_HEADING = re.compile(r"^ {0,3}#{1,6}(?:[ \t]|$)")
_QUOTED = float("inf")


GIT_CONFIG = ("-c", "core.hooksPath=" + os.devnull, "-c", "core.fsmonitor=false",
              "-c", "core.pager=cat", "-c", "gc.auto=0", "-c", "maintenance.auto=false")


class GitError(Exception):
    """A git command could not run or failed."""


def _git_env():
    env = {k: v for k, v in os.environ.items() if not k.upper().startswith("GIT_")}
    env.update(GIT_CONFIG_NOSYSTEM="1", GIT_CONFIG_GLOBAL=os.devnull,
               GIT_TERMINAL_PROMPT="0", GIT_OPTIONAL_LOCKS="0")
    return env


def _git(root, *args):
    argv = ["git", *GIT_CONFIG, "-C", str(root), *args]
    try:
        done = subprocess.run(argv, shell=False, check=False, capture_output=True,
                              stdin=subprocess.DEVNULL, env=_git_env(), timeout=120)
    except (OSError, subprocess.TimeoutExpired) as exc:
        raise GitError("git %s could not run: %s" % (args[0], exc)) from exc
    if done.returncode != 0:
        detail = done.stderr.decode("utf-8", "replace").strip()
        raise GitError("git %s failed (exit %d)%s" % (
            " ".join(args), done.returncode, ": " + detail if detail else ""))
    return done.stdout


def resolve(root, ref):
    """The commit `ref` names, or GitError when it does not resolve."""
    try:
        out = _git(root, "rev-parse", "--verify", "--quiet", "--end-of-options",
                   ref + "^{commit}")
    except GitError:
        raise GitError("cannot resolve %r to a commit. In CI, check out with "
                       "fetch-depth: 0 so the base branch is present; locally, "
                       "run git fetch first." % ref) from None
    return out.decode("ascii").strip()


def changed_paths(root, base, head):
    """Paths changed on `head` since it diverged from `base`."""
    out = _git(root, "diff", "--name-only", "--no-renames", "--no-ext-diff",
               "--no-textconv", "-z", "%s...%s" % (base, head), "--")
    return [p for p in out.decode("utf-8", "surrogateescape").split("\0") if p]


def read_at(root, rev, path):
    """The text of `path` at `rev`, or None when no file is there.

    A path absent from the tree of `rev` (deleted on HEAD) and a path that
    names something other than a file give None. Any git failure, such as an
    unreadable object, raises GitError so that it is not mistaken for a
    missing document.
    """
    out = _git(root, "--literal-pathspecs", "ls-tree", "-z", "--full-tree",
               rev, "--", path)
    for entry in out.split(b"\0"):
        meta, sep, name = entry.partition(b"\t")
        if not sep or name.decode("utf-8", "surrogateescape") != path:
            continue
        fields = meta.split()
        if len(fields) != 3 or fields[1] != b"blob":
            return None
        return _git(root, "cat-file", "blob", fields[2].decode("ascii")).decode(
            "utf-8", "replace")
    return None


def _normalize(text):
    return " ".join(text.split()).casefold()


def _strip_comments(line, in_comment):
    """`line` without HTML comment text, and whether a comment is still open.

    `in_comment` says whether the line starts inside a comment. Outside a
    comment, an inline code span, a run of backticks closed by a run of the
    same length on the same line, is kept as it is, so a `<!--` inside it
    does not open a comment. A backtick run with no closing run is literal
    text. Inside a comment, backticks have no meaning.
    """
    kept, pos = [], 0
    while pos < len(line):
        if in_comment:
            end = line.find(_COMMENT_CLOSE, pos)
            if end < 0:
                return "".join(kept), True
            pos, in_comment = end + len(_COMMENT_CLOSE), False
            continue
        found = _CODE_OR_COMMENT.search(line, pos)
        if found is None:
            kept.append(line[pos:])
            break
        if found.group() == _COMMENT_OPEN:
            kept.append(line[pos:found.start()])
            pos, in_comment = found.end(), True
            continue
        run, end = found.group(), found.end()
        closing = re.compile(r"(?<!`)%s(?!`)" % run).search(line, end)
        stop = closing.end() if closing else end
        kept.append(line[pos:stop])
        pos = stop
    return "".join(kept), in_comment


def _html_block_end(line, in_paragraph):
    """The end pattern of the raw HTML block `line` opens, or None.

    `in_paragraph` says whether `line` would continue a paragraph; a type 7
    block (a complete open or closing tag alone on its line) cannot
    interrupt one. A line starting with `<!--` is left to the comment
    handling. Any tag name may form a type 7 line, as in the CommonMark
    reference implementations: `<pre>`, `<script>`, `<style>` and
    `<textarea>` open a type 1 block first, so this only affects a closing
    or self-closing tag of those names, such as `</pre>` or `<pre/>`, which
    then starts a block that runs to the next blank line.
    """
    for start, end in _HTML_BLOCKS:
        if start.match(line):
            return end
    if not in_paragraph and _HTML_TAG_LINE.match(line):
        return _BLANK
    return None


def _is_tag_line(line):
    """Whether `line` starts only a type 7 HTML block: a complete tag alone.

    Lines that start an HTML block of types 1 to 6 give False.
    """
    if any(start.match(line) for start, _ in _HTML_BLOCKS):
        return False
    return bool(_HTML_TAG_LINE.match(line))


def _opens_block(line, any_html=False):
    """Whether `line` opens a fence or an HTML block of types 1 to 5.

    Such a block does not end at a blank line, so where the check and
    Markdown disagree about whether the line is inside an HTML block, they
    disagree about the lines after it too. With `any_html`, a line that
    starts an HTML block of type 6 or 7 also counts.
    """
    opening = _FENCE_OPEN.match(line)
    if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
        return True
    if any_html and _html_block_end(line, False) is not None:
        return True
    return bool(_COMMENT_START.match(line)
                or any(start.match(line) for start, _ in _HTML_BLOCKS[:4]))


def _is_paragraph_text(line, in_paragraph):
    """Whether `line`, outside fences, comments and HTML blocks, is paragraph text.

    Text after block quote and list item markers counts, since a following
    line may continue it lazily. Blank lines, headings, thematic breaks,
    setext underlines, table delimiter rows, fence openers, HTML block
    starts and indented code that does not continue a paragraph are not
    paragraph text. When in doubt the answer is no, which lets a type 7 HTML
    block start and so hides headings rather than counting them.
    """
    if in_paragraph and (_SETEXT_UNDERLINE.match(line)
                         or ("|" in line and _TABLE_DELIMITER.match(line))):
        return False
    if not in_paragraph and _INDENTED.match(line):
        return False
    rest = line
    while True:
        if _THEMATIC_BREAK.match(rest):
            return False
        marker = _CONTAINER.match(rest)
        if marker is None:
            break
        rest = rest[marker.end():]
    return not (_BLANK.match(rest) or _ANY_HEADING.match(rest)
                or _FENCE_OPEN.match(rest) or rest.lstrip(" ").startswith(_COMMENT_OPEN)
                or _html_block_end(rest, False) is not None)


def _indent(line):
    """The column of the first non-blank character of `line`.

    A tab advances to the next tab stop, a multiple of four columns counted
    from the start of the line, as in CommonMark.
    """
    width = 0
    for char in line:
        if char == " ":
            width += 1
        elif char == "\t":
            width += 4 - width % 4
        else:
            break
    return width


def _item_column(line):
    """The content column of the list item that `line` starts, or None.

    `line` must follow a blank line, a column-0 heading or the start of the
    document, so that no paragraph is open and a list marker in its first
    four columns always starts a list item. A line that starts with a block
    quote marker or is a thematic break gives None. The column follows the
    CommonMark list item rules, with tabs expanded to tab stops of four
    columns from the start of the line: the column after the marker and the
    whitespace after it, but the column right after the marker plus one
    when the item is empty (`-` alone) or when five or more columns of
    whitespace follow the marker (`-     item`, `-<tab><tab>item`), because
    the item then starts with an indented code block. A list item nested
    on the same line or on a later line has a deeper content column, so
    this is the column of the outermost item.
    """
    line = line.expandtabs(4)
    if _THEMATIC_BREAK.match(line):
        return None
    marker = _LIST_MARKER.match(line)
    if marker is None:
        return None
    after = line[marker.end():]
    spaces = _indent(after)
    if _BLANK.fullmatch(after) or spaces >= 5:
        return marker.end() + 1
    return marker.end() + spaces


def _paragraph_reach(line, reach):
    """The indent a later tag line needs to continue the paragraph `line` is in.

    `line` is paragraph text and `reach` is the value for the paragraph open
    before it, or None when none was open. A complete tag line indented by
    at least the result continues the paragraph, so it cannot start a type 7
    HTML block; a tag line indented less ends the containers of the
    paragraph and may start one. A top-level paragraph gives 0. A paragraph
    in a block quote gives infinity, since a tag line, which starts with
    `<`, never continues a block quote. A paragraph in a list item gives the
    item's content column, counting every space after the marker. A line
    without container markers keeps the reach of the paragraph it continues,
    lazily or not. A new paragraph indented by two or more spaces might be
    in a list item that a blank line did not end, so its own indent is
    used. Each estimate errs high, which lets a type 7 block start and hides
    headings rather than counting them. Tabs are expanded to tab stops of
    four columns from the start of the line first, so `-<tab>item` has its
    content at column 4.
    """
    line = line.expandtabs(4)
    rest, column, quoted, content = line, 0, False, None
    while not _THEMATIC_BREAK.match(rest):
        marker = _CONTAINER.match(rest)
        if marker is None:
            break
        after = rest[marker.end():]
        if marker.group().lstrip(" ").startswith(">"):
            quoted = True
        else:
            content = column + marker.end() + _indent(after)
        column += marker.end()
        rest = after
    if quoted:
        return _QUOTED
    if content is not None:
        return content
    if reach is not None:
        return reach
    indent = _indent(line)
    return indent if indent >= 2 else 0


def headings(text):
    """The Markdown ATX headings of `text`, normalized.

    Only headings whose `#` is in column 0 count; an indented heading is
    left out, and so is one in a block quote. Headings inside fenced code
    blocks, HTML comments and raw HTML blocks are left out. A fence is
    closed only by a run of the opening character at least as long as the
    opening run with nothing but whitespace after it, so a shorter run, the
    other fence character or a run followed by text stays inside the block.

    A raw HTML block follows the CommonMark start and end conditions:
    `<pre`, `<script`, `<style` or `<textarea` runs to a line containing
    `</pre>`, `</script>`, `</style>` or `</textarea>`; `<?` to `?>`;
    `<!` and a letter to `>`; `<![CDATA[` to `]]>`; a block tag such as
    `<div>`, `<details>` or `<table>`, or a complete open or closing tag
    alone on a line that does not continue a paragraph, to a blank line. A
    tag line indented less than the content of the list item or block quote
    holding the open paragraph ends those containers and starts a block,
    even after lazy continuation lines (see `_paragraph_reach`). A tag line
    indented at least to the content column of a list item known to be open
    (see `_item_column`) is inside the item: the block it starts ends at the
    first line indented less, which is then read as usual and may start a
    new block; a closing or self-closing tag of a type 1 name, such as
    `</pre>` or `<pre/>`, is a type 7 tag line there as anywhere. Any other
    type 6 or type 7 HTML block inside a list item runs to the next blank
    line, which fails closed; blocks of types 1 to 5 keep their own end
    conditions. A blank line that ends an HTML block leaves no paragraph
    open, like any other blank line. An HTML block or fence that is never
    closed runs to the end of the document. A fence opened inside a list
    item known to be open ends at the first non-blank line indented less
    than the item's content column, which is then read as usual. Where the
    check cannot tell how Markdown reads a fence, HTML block or comment and
    the readings would differ about later fences and blocks, it returns
    the headings found so far (see the module docstring).
    A `<!--` inside a `<script>`, `<style>` or `<textarea>` block is text.
    A `<!--` inside any other HTML block opens a comment, since that HTML is
    passed through and a browser reads it as one.
    """
    found, fence, in_comment, html_end, html_raw = [], None, False, None, False
    reach, in_table = None, False
    # `item` is the content column of the outermost list item known to be
    # open, or None; `html_item` is that column for a type 7 HTML block that
    # started inside the item; `fresh` says that no paragraph can be open;
    # `top` says that no list item or block quote can be open.
    item, html_item, fresh, top = None, None, True, True
    # For an open fence, `fence_leave` is the column a non-blank line must
    # reach to stay inside it, or None when no indent ends it;
    # `fence_unknown` says that the fence's container is not known;
    # `fence_top` says that the fence is at the top level.
    fence_leave, fence_unknown, fence_top = None, False, False
    # `settled` says that the line before ended with no paragraph open for
    # sure. `html_unsure` says that Markdown may not read the open HTML
    # block as one: its first line may continue a paragraph, or it may end
    # earlier with a list item it is in.
    settled, html_unsure = True, False
    # For an open HTML comment, `comment_block` says that a line starting
    # with `<!--` opened it, an HTML block that ends at the first line with
    # `-->`; `comment_unsure` says that Markdown may end it sooner: a block
    # indented in a list item that is not known to be open ends with the
    # item, and a comment opened inside a line of text is no comment at all
    # unless it closes inside the same paragraph.
    comment_block, comment_unsure = False, False
    for line in _LINE_END.split(text):
        if _CONTAINER.match(line):
            top = False
        if fence is not None:
            if (fence_leave is not None and not _BLANK.match(line)
                    and _indent(line) < fence_leave):
                if fence_unknown:
                    # Markdown may end the fence here, with the list item
                    # it is in, or keep it open at the top level. The two
                    # readings disagree about every later line, so no later
                    # heading counts.
                    return found
                # The line leaves the list item, which ends the fence in
                # it; the line itself is read as usual and may open a new
                # fence or HTML block.
                fence = fence_leave = None
                settled = True
            else:
                close = _FENCE_CLOSE.match(line)
                if (close and close.group(1)[0] == fence[0]
                        and len(close.group(1)) >= len(fence)):
                    fence = fence_leave = None
                    settled = True
                    if fence_top:
                        top = True
                continue
        if html_end is not None and html_unsure and _opens_block(line):
            # Where Markdown does not read the HTML block as one, this line
            # opens a fence or an HTML block with its own end condition, and
            # the two readings disagree about the lines after it, so no
            # later heading counts.
            if html_item is None or _BLANK.match(line) or _indent(line) >= html_item:
                return found
        if html_end is not None and html_raw:
            close = html_end.search(line)
            if close:
                html_end = None
                settled = not html_unsure
                in_comment = _strip_comments(line[close.end():], False)[1]
                if in_comment:
                    return found
            continue
        started_in_comment = in_comment
        visible, in_comment = _strip_comments(line, in_comment)
        if html_end is not None:
            if html_item is None or _BLANK.match(line) or _indent(line) >= html_item:
                if html_end.search(line):
                    if in_comment:
                        return found
                    html_end = html_item = None
                    settled = not html_unsure
                    if _BLANK.match(line):
                        # A blank line ends the block: no paragraph is open.
                        reach, in_table, item, fresh, settled = None, False, None, True, True
                continue
            # The line leaves the list item, which ends the HTML block in it;
            # the line itself is read as usual and may start a new block.
            if started_in_comment:
                return found
            html_end = html_item = None
            settled = not html_unsure
        if started_in_comment:
            if comment_unsure and _opens_block(line, any_html=True):
                # Where Markdown has ended the comment, this line opens a
                # block it does not end where the check expects.
                return found
            if comment_block and in_comment and _COMMENT_CLOSE in line:
                # The HTML block ends at this line, but its last `<!--` is
                # passed through and hides what follows up to a `-->` the
                # check cannot place.
                return found
        elif in_comment:
            if _COMMENT_START.match(line):
                if _COMMENT_CLOSE in line:
                    return found
                comment_block = True
                comment_unsure = _indent(line) > 0 and not top
            else:
                comment_block, comment_unsure = False, True
        if started_in_comment:
            reach = item = None
            fresh = settled = False
            continue
        if _BLANK.match(line):
            reach, in_table, item, fresh, settled = None, False, None, True, True
            continue
        indent = _indent(line)
        if fresh:
            item = _item_column(line)
        elif item is not None and indent < item:
            item = None
        fresh = False
        opening = _FENCE_OPEN.match(line)
        if opening and not (opening.group(1)[0] == "`" and "`" in opening.group(2)):
            fence, in_comment, reach = opening.group(1), False, None
            if indent <= 1:
                # No list item has its content before column 2, and a fence
                # never continues a paragraph lazily: this is the top level.
                fence_leave, fence_unknown, fence_top = None, False, True
            elif item is not None and indent >= item:
                # Inside the list item known to be open. A fence indented at
                # most three spaces cannot be in a deeper item, whose content
                # starts at column 4 or later.
                fence_leave, fence_unknown, fence_top = item, False, False
            elif top:
                fence_leave, fence_unknown, fence_top = None, False, True
            else:
                # Maybe inside a list item whose content column is not known
                # (2 up to the fence's indent), maybe at the top level.
                fence_leave, fence_unknown, fence_top = indent, True, False
            item = None
            continue
        end = _html_block_end(line, reach is not None and indent >= reach)
        if end is not None:
            tag_line = _is_tag_line(line)
            if item is not None and indent >= item and tag_line:
                html_item = item
            # A type 7 block is not sure to start where a paragraph may be
            # open, and a block indented in a list item that is not known
            # to be open may end before its own end condition.
            html_unsure = ((tag_line and not settled)
                           or (indent > 0 and not top and html_item is None))
            reach = item = None
            close = end.search(line)
            html_raw = bool(_RAW_TEXT_OPEN.match(line))
            if html_raw:
                in_comment = bool(close) and _strip_comments(line[close.end():], False)[1]
            if close:
                if in_comment:
                    return found
                html_item = None
                settled = not html_unsure
            else:
                html_end = end
            continue
        heading = _HEADING.match(visible)
        if heading and _HEADING.match(line):
            if not in_comment:
                # A `<!--` that a heading leaves open is text in the heading
                # (a comment cannot span lines there), so the heading's name
                # is not what is left once it is removed.
                found.append(_normalize(heading.group(1)))
            # A column-0 heading ends every list item and block quote.
            reach, item, fresh, top, settled = None, None, True, True, True
            continue
        settled = False
        if reach is not None and "|" in line and _TABLE_DELIMITER.match(line):
            in_table = True
        if not in_table and _is_paragraph_text(line, reach is not None):
            reach = _paragraph_reach(line, reach)
        else:
            reach = None
    return found


def missing_sections(text):
    """The required section titles that `text` has no heading for."""
    present = set(headings(text))
    return [s for s in SECTIONS if _normalize(s) not in present]


def is_gated(branch):
    """A branch that must change a feature doc: a gated prefix, in any case."""
    return branch.casefold().startswith(GATED_PREFIXES)


def is_feature_doc_path(path):
    """A feature doc: a Markdown file directly under docs/features/, not an index.

    Only these paths satisfy the gate, and every one of them is checked for
    the seven sections. Index names (README.md, INDEX.md) are excluded in
    any case. The `.md` suffix is matched in any case, so `x.MD` and `x.Md`
    are feature docs and are checked like `x.md`.
    """
    if not path.startswith(FEATURE_DIR):
        return False
    rest = path[len(FEATURE_DIR):]
    if "/" in rest or rest.casefold() in INDEX_NAMES:
        return False
    name = rest.casefold()
    return name.endswith(".md") and name != ".md"


def _prefixes():
    return ", ".join(GATED_PREFIXES[:-1]) + " or " + GATED_PREFIXES[-1]


def check(root, base, head, branch):
    """Run the check. Returns (exit code, list of message lines)."""
    lines = []
    try:
        base_sha = resolve(root, base)
        head_sha = resolve(root, head)
        paths = changed_paths(root, base_sha, head_sha)
    except GitError as exc:
        return ERROR, ["ERROR: %s" % exc]

    lines.append("Comparing %s...%s (%s...%s), branch %r: %d changed path(s)." % (
        base, head, base_sha[:12], head_sha[:12], branch, len(paths)))
    failed = False

    candidates = [p for p in paths if is_feature_doc_path(p)]
    try:
        present = {p: read_at(root, head_sha, p) for p in candidates}
    except GitError as exc:
        return ERROR, lines + ["ERROR: cannot read a changed feature doc at %s: %s"
                               % (head, exc)]
    present = {p: text for p, text in present.items() if text is not None}

    if is_gated(branch):
        if present:
            for path in sorted(present):
                lines.append("OK: feature doc changed: %s" % path)
        else:
            failed = True
            lines.append(
                "FAIL: branch %r starts with %s, but no feature doc (a .md "
                "file directly under %s other than an index such as %s) was "
                "added or changed (and still exists at %s). Add or update "
                "%s<story-id>-<slug>.md with the sections: %s." % (
                    branch, _prefixes(), FEATURE_DIR, INDEX,
                    head, FEATURE_DIR, ", ".join(SECTIONS)))
    else:
        lines.append("OK: branch %r does not start with %s; a feature doc is "
                     "not required." % (branch, _prefixes()))

    for path in sorted(present):
        missing = missing_sections(present[path])
        if missing:
            failed = True
            lines.append("FAIL: %s is missing section heading(s): %s" % (
                path, ", ".join(missing)))
        else:
            lines.append("OK: %s has all %d sections." % (path, len(SECTIONS)))

    lines.append("Feature docs check %s." % ("FAILED" if failed else "passed"))
    return (FAIL if failed else PASS), lines


def current_branch(root):
    try:
        name = _git(root, "rev-parse", "--abbrev-ref", "HEAD").decode(
            "utf-8", "replace").strip()
    except GitError:
        return None
    return None if name in ("", "HEAD") else name


def build_parser():
    parser = argparse.ArgumentParser(
        prog="check_feature_docs.py",
        description=(
            "Check the feature-documentation convention of docs/features/README.md "
            "for the changes in BASE...HEAD. A feat/, feature/ or fix/ branch "
            "(prefix in any case) must add or update a feature doc, a .md file "
            "directly under docs/features/ other than an index (README.md or "
            "INDEX.md, in any case). The .md suffix matches in any case, so "
            "x.MD is a feature doc too. Every changed feature doc must "
            "contain the sections as Markdown headings that start at column "
            "0 (an indented or quoted heading does not count), outside code "
            "fences, HTML comments and raw HTML blocks such as <pre> or "
            "<div>; only column-0 ATX headings count, so setext headings do "
            "not. A tag line such as <span> inside a list item that is known "
            "to be open ends with the item; any other type 6 or type 7 HTML "
            "block inside a list item runs to the next blank line, which hides "
            "the headings after it (the check fails closed). HTML blocks of "
            "types 1 to 5 (<pre>, <script>, <style>, <textarea>, <!-- -->, "
            "<? ?>, <!X > and CDATA) keep their own end conditions. A line "
            "such as </pre> or <pre/> alone starts an HTML block that runs to "
            "the next blank line, as any other tag line does. A fence opened "
            "inside a list item that is known to be open ends with the item. "
            "Where it cannot tell how Markdown reads a fence, HTML block or "
            "comment, the check stops counting headings. Sections: %s." % (
                ", ".join(SECTIONS))),
        epilog="Exit codes: 0 pass, 1 fail, 2 the check could not run.")
    parser.add_argument("--base", required=True,
                        help="base revision, for example origin/beta")
    parser.add_argument("--head", default="HEAD",
                        help="head revision (default: HEAD)")
    parser.add_argument("--branch",
                        help="head branch name, for example feat/<slug> "
                             "(default: the branch checked out at --root)")
    parser.add_argument("--root", default=".",
                        help="git repository to inspect (default: the current "
                             "directory)")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    branch = args.branch
    if branch is None:
        branch = current_branch(args.root)
        if branch is None:
            print("ERROR: no --branch given and HEAD is not on a branch; pass "
                  "--branch <head branch name>.", file=sys.stderr)
            return ERROR
    code, lines = check(args.root, args.base, args.head, branch)
    stream = sys.stderr if code == ERROR else sys.stdout
    for line in lines:
        print(line, file=stream)
    return code


if __name__ == "__main__":
    sys.exit(main())
