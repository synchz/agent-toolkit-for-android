"""Read-only core of static project discovery.

A Context reads one inspected root and nothing outside it. The root is opened
once as a directory descriptor; every path component is opened relative to
its parent's descriptor with O_NOFOLLOW and O_DIRECTORY, and the last one is
examined with a no-follow stat on that descriptor, so a symbolic link is never
followed, read or descended, even if a directory is replaced by a link while
discovery runs. Without descriptor-relative open, stat and scandir support the
Context refuses to start. Only regular files are read, as strict UTF-8, within
a size limit. Walks have a depth limit and an entry limit that bounds the
names read, not only the names kept. A path or directory that cannot be
examined is reported as unreadable, never as absent. Problems become
findings.

The helpers build the evidence, observation and count observation objects of
schemas/project-profile.v1.schema.json and enforce their status rules.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import errno
import os
import re
import stat
from pathlib import Path

SCHEMA_VERSION = 1
TOOL = "aat inspect"
STATUSES = ("detected", "not-detected", "unknown")
SEVERITIES = ("unsupported", "warning", "info")
ENVIRONMENT_SUPPORT = ("supported", "unsupported", "unverified", "unknown")
PROFILE_SUPPORT = ("supported", "partial", "unsupported")
TEST_SOURCE_KINDS = ("unit", "instrumented", "fixtures")

MAX_SCRIPT_BYTES = 1048576
MAX_SOURCE_BYTES = 262144
MAX_WALK_ENTRIES = 20000
MAX_DEPTH = 12
MAX_EVIDENCE = 5
MAX_ITEMS = 500

SKIPPED_NAMES = ("build", "node_modules")
REASON = re.compile(r"^[a-z0-9-]{0,64}$")
CODE = re.compile(r"^[a-z][a-z0-9-]{0,63}$")
UNUSUAL_NAME = re.compile(r"[\x00-\x1f\x7f\\]")

READ_FINDINGS = {
    "symbolic-link": ("symbolic-link-skipped", "info",
                      "A symbolic link was found and not followed."),
    "file-too-large": ("file-too-large", "warning",
                       "The file is larger than the read limit and was not read."),
    "not-utf8": ("not-utf8", "warning", "The file is not valid UTF-8 and was not used."),
    "unreadable": ("unreadable-file", "warning", "The file could not be read."),
}


def join(*parts):
    """Join relative POSIX paths; "." parts add no prefix."""
    kept = [p for p in parts if p not in ("", ".")]
    return "/".join(kept) or "."


def skipped_name(name):
    """True for names a search or walk does not enter."""
    return name.startswith(".") or name in SKIPPED_NAMES


class UnsafePlatformError(RuntimeError):
    """The platform cannot give the descriptor-relative, no-follow file access
    that discovery needs; nothing is read."""


# The functions as imported, so the check still holds while a test wraps them.
_OPEN, _STAT, _SCANDIR = os.open, os.stat, os.scandir


def require_safe_platform():
    """Raise UnsafePlatformError unless descriptor-relative access is available."""
    missing = []
    if _OPEN not in os.supports_dir_fd:
        missing.append("open with dir_fd")
    if _STAT not in os.supports_dir_fd or _STAT not in os.supports_follow_symlinks:
        missing.append("stat with dir_fd and follow_symlinks")
    if _SCANDIR not in os.supports_fd:
        missing.append("scandir on a descriptor")
    for flag in ("O_NOFOLLOW", "O_DIRECTORY"):
        if not hasattr(os, flag):
            missing.append(flag)
    if missing:
        raise UnsafePlatformError("no safe file access on this platform: "
                                  + ", ".join(missing))


class Walk(list):
    """Sorted relative file paths.

    limited is True when a limit cut the walk; incomplete is True when a
    directory could not be listed. Either way the search is not complete.
    """

    def __init__(self, paths=(), limited=False, incomplete=False):
        super().__init__(paths)
        self.limited = limited
        self.incomplete = incomplete

    @property
    def problem(self):
        """The unknown reason of an incomplete search, or ""."""
        if self.limited:
            return "limit-reached"
        return "unreadable" if self.incomplete else ""


class Entries(list):
    """Sorted (name, kind) pairs of one directory.

    examined is the number of names read from the directory; truncated is True
    when the directory holds more names than the limit given, in which case
    the list is empty; incomplete is True when the directory, or an entry in
    it, could not be read.
    """

    def __init__(self, items=()):
        super().__init__(items)
        self.examined = 0
        self.truncated = False
        self.incomplete = False


class Context:
    """Read-only access to one inspected root.

    Every access goes through a directory descriptor opened on the root.
    Components are opened one by one with O_NOFOLLOW and O_DIRECTORY relative
    to the descriptor of their parent, and the last component is examined
    with a no-follow stat on that descriptor, so a component replaced by a
    link after a check can never lead outside the root. Close the context, or
    use it in a with statement, to release the descriptor.
    """

    def __init__(self, root):
        require_safe_platform()
        self.root = Path(root).resolve()
        self.findings = []
        self.files_read = 0
        self.limit_reached = False
        self.plugin_version_conflicts = []
        self._texts = {}
        self._finding_keys = set()
        self._root_fd = os.open(self.root, os.O_RDONLY | os.O_DIRECTORY
                                | getattr(os, "O_CLOEXEC", 0))

    def close(self):
        descriptor, self._root_fd = self._root_fd, None
        if descriptor is not None:
            os.close(descriptor)

    def __enter__(self):
        return self

    def __exit__(self, *exc_info):
        self.close()

    def __del__(self):
        try:
            self.close()
        except Exception:  # noqa: BLE001 - nothing to report from a finaliser
            pass

    def _parts(self, rel):
        if not isinstance(rel, str) or rel.startswith("/") or "\\" in rel:
            raise ValueError("not a relative path: %r" % (rel,))
        parts = [p for p in rel.split("/") if p not in ("", ".")]
        if ".." in parts:
            raise ValueError("path leaves the root: %r" % (rel,))
        return parts

    def _classify(self, name, parent, error):
        """"missing", "link" or "error" for a failed no-follow open of name."""
        if error.errno == errno.ENOENT:
            return "missing"
        if error.errno in (errno.ELOOP, errno.ENOTDIR):
            try:
                found = os.stat(name, dir_fd=parent, follow_symlinks=False)
            except FileNotFoundError:
                return "missing"
            except OSError:
                return "error"
            return "link" if stat.S_ISLNK(found.st_mode) else "missing"
        return "error"

    def _open_directory(self, parts):
        """(descriptor, "") for the directory at parts, else (None, outcome).

        outcome is "missing" (absent, or something that is not a directory is
        in the way), "link" (a component is a symbolic link) or "error" (the
        path could not be examined). The caller closes the descriptor with
        _release.
        """
        current = self._root_descriptor()
        for name in parts:
            try:
                following = os.open(name, os.O_RDONLY | os.O_DIRECTORY | os.O_NOFOLLOW
                                    | getattr(os, "O_CLOEXEC", 0), dir_fd=current)
            except OSError as error:
                outcome = self._classify(name, current, error)
                self._release(current)
                return None, outcome
            self._release(current)
            current = following
        return current, ""

    def _root_descriptor(self):
        if self._root_fd is None:
            raise ValueError("the context is closed")
        return self._root_fd

    def _release(self, descriptor):
        if descriptor != self._root_fd:
            os.close(descriptor)

    def _lstat(self, rel):
        """(outcome, stat result): "ok", "link", "missing" or "error"."""
        parts = self._parts(rel)
        if not parts:
            return "ok", os.fstat(self._root_descriptor())
        parent, outcome = self._open_directory(parts[:-1])
        if parent is None:
            return outcome, None
        try:
            result = os.stat(parts[-1], dir_fd=parent, follow_symlinks=False)
        except (FileNotFoundError, NotADirectoryError):
            return "missing", None
        except OSError:
            return "error", None
        finally:
            self._release(parent)
        if stat.S_ISLNK(result.st_mode):
            return "link", None
        return "ok", result

    def lstat(self, rel):
        """(outcome, stat result) of rel, never following a link at any
        component: "ok" with the result, or "link", "missing" or "error"
        with None. "link" means rel or a directory above it is a symbolic
        link; "error" means it could not be examined. Records no finding."""
        return self._lstat(rel)

    def kind(self, rel):
        """"file", "dir", "link", "other", "unreadable" or None, never
        following a link. None means the path is absent; "unreadable" means
        it could not be examined, and is recorded as a finding."""
        outcome, result = self._lstat(rel)
        if outcome == "link":
            return "link"
        if outcome == "missing":
            return None
        if outcome == "error":
            self.note_unreadable(rel, "unreadable-path", "The path could not be examined.")
            return "unreadable"
        if stat.S_ISREG(result.st_mode):
            return "file"
        if stat.S_ISDIR(result.st_mode):
            return "dir"
        return "other"

    def add_finding(self, code, severity, path, line, message):
        """Append a finding once; an identical finding is not repeated."""
        item = finding(code, severity, path, line, message)
        key = (code, severity, path, line, message)
        if key not in self._finding_keys:
            self._finding_keys.add(key)
            self.findings.append(item)

    def note_link(self, rel):
        """Record that a symbolic link at rel was not followed."""
        code, severity, message = READ_FINDINGS["symbolic-link"]
        self.add_finding(code, severity, rel, 0, message)

    def note_limit(self, rel, message):
        self.limit_reached = True
        self.add_finding("limit-reached", "warning", rel, 0, message)

    def note_unreadable(self, rel, code, message):
        """Record that rel could not be examined, so a search is incomplete."""
        self.add_finding(code, "warning", rel or ".", 0, message)

    def read_text(self, rel, max_bytes):
        """(text, "") or (None, reason); see the module docstring.

        A result is kept per path and limit, so a different limit is a new
        read and never gets another limit's answer.
        """
        rel = join(*self._parts(rel))
        key = (rel, max_bytes)
        if key not in self._texts:
            text, reason = self._read(rel, max_bytes)
            if reason in READ_FINDINGS:
                code, severity, message = READ_FINDINGS[reason]
                self.add_finding(code, severity, rel, 0, message)
            self._texts[key] = (text, reason)
        return self._texts[key]

    def read_bytes(self, rel, max_bytes):
        """(bytes, "") or (None, reason) of the regular file rel, read with
        the same no-follow rules as read_text but not decoded, not cached
        and without recording a finding. reason is "file-missing",
        "symbolic-link", "not-regular-file", "file-too-large" or
        "unreadable"."""
        parts = self._parts(rel)
        if not parts:
            return None, "not-regular-file"
        parent, outcome = self._open_directory(parts[:-1])
        if parent is None:
            return None, {"link": "symbolic-link", "missing": "file-missing"}.get(
                outcome, "unreadable")
        try:
            return self._bytes_in(parent, parts[-1], max_bytes)
        finally:
            self._release(parent)

    def _read(self, rel, max_bytes):
        data, reason = self.read_bytes(rel, max_bytes)
        if data is None:
            return None, reason
        try:
            text = data.decode("utf-8-sig")
        except UnicodeDecodeError:
            return None, "not-utf8"
        return text.replace("\r\n", "\n").replace("\r", "\n"), ""

    def _bytes_in(self, parent, name, max_bytes):
        try:
            result = os.stat(name, dir_fd=parent, follow_symlinks=False)
        except (FileNotFoundError, NotADirectoryError):
            return None, "file-missing"
        except OSError:
            return None, "unreadable"
        if stat.S_ISLNK(result.st_mode):
            return None, "symbolic-link"
        if not stat.S_ISREG(result.st_mode):
            return None, "not-regular-file"
        if result.st_size > max_bytes:
            return None, "file-too-large"
        flags = os.O_RDONLY | os.O_NOFOLLOW | getattr(os, "O_NONBLOCK", 0) \
            | getattr(os, "O_CLOEXEC", 0)
        try:
            descriptor = os.open(name, flags, dir_fd=parent)
        except OSError as error:
            return None, "symbolic-link" if error.errno == errno.ELOOP else "unreadable"
        self.files_read += 1
        try:
            with os.fdopen(descriptor, "rb") as handle:
                if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                    return None, "not-regular-file"
                data = handle.read(max_bytes + 1)
        except OSError:
            return None, "unreadable"
        if len(data) > max_bytes:
            return None, "file-too-large"
        return data, ""

    def entries(self, rel_dir, limit=None):
        """Sorted (name, kind) of the entries directly in a directory.

        Links are listed with kind "link" and never followed. Names that are
        not valid UTF-8 or hold a control character or a backslash are left
        out, with one unusual-file-name finding for the directory.

        At most limit names (MAX_WALK_ENTRIES by default) are read from the
        directory, and no entry is examined until the count is known to be
        within the limit. A larger directory gives an empty, truncated result
        and one limit-reached finding. A directory that cannot be listed, or
        an entry that cannot be examined, makes the result incomplete, with
        one unreadable-directory finding. An absent directory, a link and a
        file give an empty, complete result.
        """
        rel_dir = join(*self._parts(rel_dir))
        limit = MAX_WALK_ENTRIES if limit is None else limit
        result = Entries()
        directory, outcome = self._open_directory(self._parts(rel_dir))
        if directory is None:
            if outcome == "error":
                self._incomplete_listing(rel_dir, result)
            return result
        try:
            names = []
            try:
                with os.scandir(directory) as scanned:
                    for entry in scanned:
                        names.append(entry.name)
                        if len(names) > limit:
                            break
            except OSError:
                self._incomplete_listing(rel_dir, result)
                return result
            result.examined = len(names)
            if len(names) > limit:
                result.truncated = True
                self.note_limit(rel_dir, "A walk limit was reached; the search is incomplete.")
                return result
            unusual = False
            for name in sorted(names):
                try:
                    name.encode("utf-8")
                except UnicodeEncodeError:
                    unusual = True
                    continue
                if UNUSUAL_NAME.search(name):
                    unusual = True
                    continue
                result.append((name, self._entry_kind(directory, name, result)))
            if result.incomplete:
                self._incomplete_listing(rel_dir, result)
            if unusual:
                self.add_finding("unusual-file-name", "info", rel_dir, 0,
                                 "Entries with unusual names were skipped.")
            return result
        finally:
            self._release(directory)

    def _incomplete_listing(self, rel_dir, result):
        result.incomplete = True
        self.note_unreadable(rel_dir, "unreadable-directory",
                             "A directory could not be listed; the search is incomplete.")

    def _entry_kind(self, directory, name, result):
        try:
            found = os.stat(name, dir_fd=directory, follow_symlinks=False)
        except FileNotFoundError:
            return None
        except OSError:
            result.incomplete = True
            return "unreadable"
        if stat.S_ISLNK(found.st_mode):
            return "link"
        if stat.S_ISREG(found.st_mode):
            return "file"
        return "dir" if stat.S_ISDIR(found.st_mode) else "other"

    def walk(self, rel_dir, exclude=()):
        """Sorted relative file paths below rel_dir.

        Skips names that start with "." and the names in SKIPPED_NAMES, does
        not enter the relative directories in exclude, records and does not
        follow links, stops below MAX_DEPTH levels and after MAX_WALK_ENTRIES
        names read in all. Once the budget is spent nothing more is listed or
        entered; the directory that exceeded it contributes no entries, so the
        result does not depend on the order the system lists names in. A cut
        sets limited, limit_reached and one limit-reached finding at
        rel_dir. A directory that cannot be listed sets incomplete.
        """
        rel_dir = join(*self._parts(rel_dir))
        excluded = {join(*self._parts(e)) for e in exclude}
        files = []
        seen = 0
        limited = False
        cut = False
        incomplete = False
        pending = [(rel_dir, 0)]
        while pending:
            directory, depth = pending.pop()
            listing = self.entries(directory, MAX_WALK_ENTRIES - seen)
            seen += listing.examined
            incomplete = incomplete or listing.incomplete
            if listing.truncated:
                limited = True  # entries() recorded the finding
                break
            below = []
            for name, kind in listing:
                if skipped_name(name):
                    continue
                rel = join(directory, name)
                if kind == "link":
                    self.note_link(rel)
                elif kind == "file":
                    files.append(rel)
                elif kind == "dir" and rel not in excluded:
                    if depth + 1 >= MAX_DEPTH:
                        limited = cut = True
                    else:
                        below.append((rel, depth + 1))
            pending.extend(reversed(below))
        if cut:
            self.note_limit(rel_dir, "A walk limit was reached; the search is incomplete.")
        return Walk(sorted(files), limited, incomplete)


def evidence(path, line, rule):
    if not path or path.startswith("/") or not isinstance(line, int) or line < 0:
        raise ValueError("bad evidence location: %r %r" % (path, line))
    if not CODE.match(rule):
        raise ValueError("bad rule: %r" % (rule,))
    return {"path": path, "line": line, "rule": rule}


def evidence_list(items):
    """Evidence entries sorted by (path, line, rule), unique, cut to MAX_EVIDENCE."""
    unique = {(e["path"], e["line"], e["rule"]) for e in items}
    return [evidence(*key) for key in sorted(unique)[:MAX_EVIDENCE]]


def _check_status(status, reason, evidence_list):
    if status not in STATUSES:
        raise ValueError("unknown status: %r" % (status,))
    if not REASON.match(reason):
        raise ValueError("bad reason: %r" % (reason,))
    if status == "detected" and (reason or not evidence_list):
        raise ValueError("detected needs evidence and no reason")
    if status != "detected" and not reason:
        raise ValueError("%s needs a reason" % status)


def observation(status, value="", reason="", evidence=()):
    """An observation object; raises ValueError when the status rules break."""
    items = evidence_list(evidence)
    _check_status(status, reason, items)
    if not isinstance(value, str) or (status != "detected" and value):
        raise ValueError("%s takes no value" % status)
    return {"status": status, "value": value, "reason": reason, "evidence": items}


def count_observation(status, file_count=0, reason="", evidence=()):
    """A count observation; file_count is a non-negative integer, above 0
    exactly when detected, so exactly 0 for not-detected and unknown."""
    items = evidence_list(evidence)
    _check_status(status, reason, items)
    if (not isinstance(file_count, int) or isinstance(file_count, bool) or file_count < 0
            or (file_count > 0) != (status == "detected")):
        raise ValueError("file count does not match the status")
    return {"status": status, "fileCount": file_count, "reason": reason, "evidence": items}


def finding(code, severity, path, line, message):
    """A finding object; raises ValueError for a bad code, severity or place."""
    if not isinstance(code, str) or not CODE.match(code) or severity not in SEVERITIES:
        raise ValueError("bad finding: %r %r" % (code, severity))
    if (not isinstance(path, str) or not path or path.startswith("/")
            or not isinstance(line, int) or line < 0 or not message):
        raise ValueError("bad finding location or message")
    return {"code": code, "severity": severity, "path": path, "line": line,
            "message": message}


def sorted_findings(findings):
    return sorted(findings, key=lambda f: (f["path"], f["line"], f["code"], f["message"]))


# Text helpers for Gradle scripts. Build scripts are only ever read as text:
# comments are blanked, string literals are recognised, and blocks are found
# by brace matching. Block comments nest, as in Kotlin. An unterminated
# single-line string ends at the end of its line; an unterminated
# triple-quoted string or block comment runs to the end of the text.
_START = re.compile(r'"""|\'\'\'|"|\'|//|/\*')
_SINGLE_LITERAL = re.compile(r'"((?:\\.|[^"\\\n])*)"|\'((?:\\.|[^\'\\\n])*)\'')
_TRIPLE_LITERAL = re.compile(r'"""([\s\S]*?)"""|\'\'\'([\s\S]*?)\'\'\'')
_ESCAPES = {"\\": "\\", '"': '"', "'": "'", "n": "\n", "t": "\t", "r": "\r", "b": "\b"}
_ESCAPE = re.compile(r"\\(.)", re.S)


def _single_line_end(text, start):
    """End offset of the single-line string that starts at start."""
    quote, index, size = text[start], start + 1, len(text)
    while index < size:
        char = text[index]
        if char == quote:
            return index + 1
        if char == "\n":
            return index
        if char == "\\":
            if index + 1 < size and text[index + 1] != "\n":
                index += 2
                continue
            return index
        index += 1
    return size


def _block_comment_end(text, start):
    """End offset of the block comment at start, nested comments included."""
    depth, index, size = 1, start + 2, len(text)
    while index < size:
        if text.startswith("/*", index):
            depth += 1
            index += 2
        elif text.startswith("*/", index):
            depth -= 1
            index += 2
            if depth == 0:
                return index
        else:
            index += 1
    return size


def _tokens(text):
    """(start, end, is_comment) of every string literal and comment, in order."""
    index = 0
    while True:
        match = _START.search(text, index)
        if match is None:
            return
        start, opener = match.start(), match.group()
        if opener in ('"""', "'''"):
            close = text.find(opener, start + 3)
            end = len(text) if close < 0 else close + 3
        elif opener in ('"', "'"):
            end = _single_line_end(text, start)
        elif opener == "//":
            close = text.find("\n", start)
            end = len(text) if close < 0 else close
        else:
            end = _block_comment_end(text, start)
        yield start, end, opener in ("//", "/*")
        index = max(end, start + 1)


def string_spans(text):
    """(start, end) offsets of every string literal outside comments."""
    return [(start, end) for start, end, comment in _tokens(text) if not comment]


def strip_comments(text):
    """text with every comment outside a string literal replaced by spaces.

    The result has the same length and the same line breaks, so offsets and
    line numbers stay valid.
    """
    parts, last = [], 0
    for start, end, comment in _tokens(text):
        if comment:
            parts.append(text[last:start])
            parts.append(re.sub(r"[^\n]", " ", text[start:end]))
            last = end
    parts.append(text[last:])
    return "".join(parts)


def string_literal(token):
    """The content of one quoted literal with no "$" inside, else None.

    Single-line forms ("..." and '...') take backslash escapes; an unknown
    escape gives None. Triple-quoted forms are raw.
    """
    token = token.strip()
    triple = _TRIPLE_LITERAL.fullmatch(token)
    if triple:
        content = triple.group(1) if triple.group(1) is not None else triple.group(2)
    else:
        single = _SINGLE_LITERAL.fullmatch(token)
        if not single:
            return None
        raw = single.group(1) if single.group(1) is not None else single.group(2)
        if any(m.group(1) not in _ESCAPES for m in _ESCAPE.finditer(raw)):
            return None
        content = _ESCAPE.sub(lambda m: _ESCAPES[m.group(1)], raw)
    if "$" in content:
        return None
    return content


def mask_strings(text):
    """text with every string literal, quotes and line breaks included,
    replaced by spaces.

    The result has the same length, so a search on it finds code only, at
    the offsets of the original text; take line numbers from the original.
    """
    parts, last = [], 0
    for start, end in string_spans(text):
        parts.append(text[last:start])
        parts.append(" " * (end - start))
        last = end
    parts.append(text[last:])
    return "".join(parts)


def find_blocks(text, name):
    """(open, close) offsets of the braces of every `name {` block.

    The name must be a whole word directly followed by optional white space
    and "{"; `name(...) {` is not matched. Braces are counted outside string
    literals. An unclosed block gives close == len(text).
    """
    masked = mask_strings(text)
    blocks = []
    for match in re.finditer(r"(?<![\w$])%s\s*\{" % re.escape(name), masked):
        opening = match.end() - 1
        depth, close = 0, len(text)
        for index in range(opening, len(masked)):
            char = masked[index]
            if char == "{":
                depth += 1
            elif char == "}":
                depth -= 1
                if depth == 0:
                    close = index
                    break
        blocks.append((opening, close))
    return blocks


def line_of(text, offset):
    """1-based line of offset in text."""
    return text.count("\n", 0, offset) + 1
