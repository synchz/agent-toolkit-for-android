"""Non-destructive onboarding of an Android project: `aat init`.

Usage:
    python scripts/aat.py init --root PATH [--dry-run] [--format text|json]

plan(root, ...) inspects the project read-only (the same static discovery as
`aat inspect`) and returns the onboarding actions it would take:

- CLAUDE.md: add or refresh one managed section between two marker lines.
  Everything outside the markers is kept byte for byte, with its LF, CRLF or
  CR line endings. An existing file is never replaced by a new one: the
  section is appended, or only the text between the markers is rewritten.
  ROOT/CLAUDE.md is used when it exists, otherwise an existing
  ROOT/.claude/CLAUDE.md, otherwise ROOT/CLAUDE.md is created.
- .aat/config.json: created when absent, never changed when present.

apply(root, report) carries out a plan. Running twice gives the same files:
the second plan reports every action as `unchanged`.

The plan is bound to what it saw and to what it will write. Its private,
frozen binding, kept in a module registry keyed by the plan object rather
than in an attribute a caller can replace, holds the identity (device and inode) of the root and of every
parent directory, the identity, size, times, mode and SHA-256 digest of an
existing CLAUDE.md, the identity, size, times and mode of an existing
.aat/config.json, and an immutable execution plan: the path, action and exact
bytes of every step, with a digest over the path, action and content digest
of each, in order. apply() refuses a report whose actions no longer match
that plan before it opens the root, writes only the bound bytes, and checks
every step, unchanged ones included, before it writes anything, refusing a
plan whose root, directories or files changed in between. Every file
operation is relative to a directory descriptor opened with O_NOFOLLOW from
the root descriptor, so a directory swapped for a link after the check is not
followed.

Each file is written to a temporary file with a random name, created with
O_CREAT|O_EXCL|O_NOFOLLOW beside the target and fsynced. A new file is
published with link(), which never replaces an existing name, so a failed
write leaves no partial file. A replacement is created with mode 0600, given
the original mode with fchmod, and the target is checked against the plan
right before it is replaced. On Linux, where the C library and file system
support renameat2(RENAME_EXCHANGE), the temporary file and the target are
then exchanged atomically: no file is unlinked by the exchange, the file
taken from the target is compared with what plan() read (identity, size,
mtime, mode, link count and digest), and if it is another file it is
exchanged back and the run fails. Elsewhere the temporary file is renamed
over the target. Right before publishing, the temporary name must still be
the file written (same device and inode, a regular file) and the parent path,
walked again from the root with O_NOFOLLOW, must still end at the checked
directory, and the root path must still name the planned root. Right after
publishing, and again after the last write, the target must be that file in
that place. A temporary name is removed only while it is still the file this
run wrote, and directories this run created are removed when their file
could not be created.

These checks narrow the window for a concurrent change but cannot close it.
POSIX has no compare-and-replace: rename() replaces whatever the name holds
when it runs. Only the Linux exchange, where the C library and file system
support it, detects a CLAUDE.md replaced between the last check and the
replacement; even then the exchange back can itself race with another
writer. The rename fallback cannot: a file another process puts at the
target between the last check and the rename is overwritten, and apply()
returns success. A process that swaps a directory or a name between the last
check and the link, exchange or rename can still misdirect the write; the
checks after publishing report such a move as an error when they see it, but
a change that is undone before they run is not seen, and nothing is undone.
Removing a temporary name or a created directory is also a check followed by
unlink() or rmdir(), not one atomic step. aat init protects against mistakes
and links or files put in place before or during the run, not against a
concurrent writer it cannot lock out.

Fail closed: a target that is a link, a hard-linked CLAUDE.md, a parent
directory that is a link or not a directory, a CLAUDE.md that is not a regular
file, not UTF-8 text or larger than 1 MiB before or after the change, a
leftover temporary file, and repeated or unbalanced markers are refused with
InitError before anything is written. Messages name no absolute path. A
platform without directory-relative file operations is refused.

Writes only the two files above (and the ROOT/.aat directory). Starts no
process and opens no network connection. Standard library only.
"""

from __future__ import annotations

import dataclasses
import difflib
import errno
import hashlib
import json
import os
import re
import stat
import sys
import weakref
from pathlib import Path, PurePosixPath
from types import MappingProxyType

sys.dont_write_bytecode = True  # the project tree gets no bytecode cache

import inspect_project  # noqa: E402

SCHEMA_VERSION = 1
BEGIN = "<!-- agent-toolkit-for-android:begin (managed by aat init) -->"
END = "<!-- agent-toolkit-for-android:end -->"
CLAUDE_CANDIDATES = ("CLAUDE.md", ".claude/CLAUDE.md")
CONFIG = ".aat/config.json"
MAX_CLAUDE_BYTES = 1024 * 1024
CREATE, APPEND, UPDATE, UNCHANGED = "create", "append", "update", "unchanged"
ENTRY = "python3 <toolkit>/scripts/aat.py"

_NOFOLLOW = getattr(os, "O_NOFOLLOW", 0)
_DIRECTORY = getattr(os, "O_DIRECTORY", 0)
_CLOEXEC = getattr(os, "O_CLOEXEC", 0)
_NONBLOCK = getattr(os, "O_NONBLOCK", 0)
_DIR_FLAGS = os.O_RDONLY | _DIRECTORY | _NOFOLLOW | _CLOEXEC
_NEW_FLAGS = os.O_WRONLY | os.O_CREAT | os.O_EXCL | _NOFOLLOW | _CLOEXEC
_READ_FLAGS = os.O_RDONLY | _NOFOLLOW | _NONBLOCK | _CLOEXEC


class InitError(Exception):
    """A project that cannot be onboarded safely. The message names no path."""


class Plan(dict):
    """A report, a plain dict for output, bound to the files plan() saw.

    `binding` is a read-only view of the frozen _Binding that plan() made for
    this object: the identities apply() checks and the immutable steps
    apply() carries out. The binding itself is kept in a private registry
    keyed by the plan object, so it cannot be reassigned or replaced with
    another _Binding. `previews` holds the unified diff of each change for the
    text output. Neither is part of the JSON document. A copy made with
    dict(), copy() or deepcopy() has no binding, and apply() refuses it. The
    dict itself is only the presentation: apply() writes the content of the
    binding's steps, never of report["actions"], and refuses a report whose
    actions no longer match the steps.
    """

    previews = None

    @property
    def binding(self):
        return _binding_of(self)


# id(plan) -> (weak reference to the plan, its _Binding). The entry is removed
# when the plan is collected; the weak reference guards against a reused id.
_BINDINGS = {}


def _bind(report, binding):
    key = id(report)
    if key in _BINDINGS:
        raise InitError("a plan is bound only once")
    _BINDINGS[key] = (weakref.ref(report), binding)
    weakref.finalize(report, _BINDINGS.pop, key, None)


def _binding_of(report):
    entry = _BINDINGS.get(id(report))
    if entry is None or entry[0]() is not report:
        return None
    return entry[1]


@dataclasses.dataclass(frozen=True)
class _Expected:
    """What plan() saw of one target: parent identities, parents still
    missing, whether the file exists, its state and its SHA-256 digest (only
    for a file plan() read)."""

    parents: tuple
    missing: tuple
    exists: bool
    state: tuple | None
    sha256: str | None


@dataclasses.dataclass(frozen=True)
class _Step:
    """One planned action as apply() carries it out. content is the exact
    UTF-8 bytes to write, None for an unchanged target."""

    path: str
    action: str
    content: bytes | None

    def fingerprint(self):
        digest = None if self.content is None else hashlib.sha256(self.content).hexdigest()
        return [self.path, self.action, digest]


@dataclasses.dataclass(frozen=True)
class _Binding:
    """The private, immutable half of a Plan. digest covers the path, action
    and content digest of every step, in order."""

    root: tuple
    targets: MappingProxyType
    steps: tuple
    digest: str


def _digest(fingerprints):
    encoded = json.dumps(fingerprints, ensure_ascii=True, separators=(",", ":"))
    return hashlib.sha256(encoded.encode("ascii")).hexdigest()


def _report_fingerprints(report):
    """The fingerprints of report["actions"] as the caller now holds them, or
    None when they are not a list of well-formed actions."""
    try:
        actions = report["actions"]
        if not isinstance(actions, list):
            return None
        found = []
        for action in actions:
            path, kind, content = action["path"], action["action"], action["content"]
            if not isinstance(path, str) or not isinstance(kind, str):
                return None
            if content is not None and not isinstance(content, str):
                return None
            digest = (None if content is None
                      else hashlib.sha256(content.encode("utf-8")).hexdigest())
            found.append([path, kind, digest])
        return found
    except (KeyError, TypeError, UnicodeEncodeError):
        return None


# Path safety

def relative_problem(value):
    """Why value is not a safe project-relative POSIX path, or None."""
    if not isinstance(value, str) or not value:
        return "is empty"
    if "\x00" in value or "\\" in value:
        return "holds a forbidden character"
    path = PurePosixPath(value)
    if path.is_absolute() or value.startswith("/"):
        return "is absolute"
    if any(part in ("", ".", "..") for part in value.split("/")):
        return "is not a plain relative path"
    return None


_DIR_FD_OK = bool(_NOFOLLOW and _DIRECTORY
                  and {os.open, os.stat, os.mkdir, os.rename, os.unlink, os.link,
                       os.rmdir} <= os.supports_dir_fd
                  and {os.stat, os.link} <= os.supports_follow_symlinks
                  and os.listdir in os.supports_fd)


def _require_dir_fd():
    if not _DIR_FD_OK:
        raise InitError("this platform has no directory-relative file operations, which "
                        "aat init needs to write safely; nothing was changed")


def _identity(info):
    return (info.st_dev, info.st_ino)


def _state(info):
    """What must not change between plan and apply for an existing file."""
    return (info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            stat.S_IMODE(info.st_mode), info.st_nlink)


def _moved_state(state):
    """_state without the change time, which a rename of the file updates."""
    return None if state is None else state[:4] + state[5:]


def _lstat_at(directory, name):
    try:
        return os.stat(name, dir_fd=directory, follow_symlinks=False)
    except FileNotFoundError:
        return None


def _open_root(root, follow):
    """A descriptor of the root directory. A link as last component is followed
    only when follow is true (the root as the user named it)."""
    flags = os.O_RDONLY | _DIRECTORY | _CLOEXEC | (0 if follow else _NOFOLLOW)
    try:
        return os.open(root, flags)
    except OSError:
        raise InitError("root cannot be opened as a directory; nothing was changed") from None


def _walk(root_fd, relative):
    """Open the existing parents of relative from root_fd without following links.

    Returns (descriptor of the deepest existing parent, parent names still to
    create, file name, identities of the existing parents). The caller closes
    the descriptor. A parent that is a link or not a directory is refused.
    """
    problem = relative_problem(relative)
    if problem:
        raise InitError("the path %s %s" % (relative, problem))
    parts = relative.split("/")
    current = os.dup(root_fd)
    identities, done = [], []
    try:
        for index, part in enumerate(parts[:-1]):
            done.append(part)
            shown = "/".join(done)
            info = _lstat_at(current, part)
            if info is None:
                return current, tuple(parts[index:-1]), parts[-1], tuple(identities)
            if stat.S_ISLNK(info.st_mode):
                raise InitError("%s is a link; nothing was changed" % shown)
            if not stat.S_ISDIR(info.st_mode):
                raise InitError("%s exists and is not a directory; nothing was changed"
                                % shown)
            try:
                child = os.open(part, _DIR_FLAGS, dir_fd=current)
            except OSError:
                raise InitError("%s changed while it was checked; nothing was changed"
                                % shown) from None
            if _identity(os.fstat(child)) != _identity(info):
                os.close(child)
                raise InitError("%s changed while it was checked; nothing was changed"
                                % shown)
            os.close(current)
            current = child
            identities.append(_identity(info))
        return current, (), parts[-1], tuple(identities)
    except BaseException:
        os.close(current)
        raise


def _check_kind(info, relative):
    if info is not None and stat.S_ISLNK(info.st_mode):
        raise InitError("%s is a link; nothing was changed" % relative)
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise InitError("%s exists and is not a regular file; nothing was changed" % relative)


def target(root, relative):
    """(path, lstat or None) of root/relative after the boundary checks.

    Every existing parent must be a real directory, not a link, and an
    existing target must be a regular file, not a link.
    """
    _require_dir_fd()
    root = Path(root).resolve()
    root_fd = _open_root(root, follow=False)
    try:
        directory, missing, name, _ = _walk(root_fd, relative)
        try:
            info = None if missing else _lstat_at(directory, name)
        finally:
            os.close(directory)
    finally:
        os.close(root_fd)
    _check_kind(info, relative)
    return root.joinpath(*relative.split("/")), info


# Content

def project_summary(profile):
    """The facts of a profile that the plan reports, with no absolute path."""
    gradle_root = profile["workspace"]["gradleRoot"]
    return {"support": profile["support"]["status"],
            "gradleRoot": gradle_root.get("value") if gradle_root["status"] == "detected"
            else None,
            "modules": sorted(m["path"] for m in profile["modules"]),
            "kind": "android-gradle" if profile["modules"] else "greenfield"}


def managed_section(toolkit_version, project):
    """The lines between and including the markers. Deterministic: no date."""
    if project["kind"] == "greenfield":
        facts = ("No Gradle module was found: start with the `android-select-architecture` "
                 "skill to choose the module structure.")
    else:
        facts = ("Static inspection found %d Gradle module(s), support status `%s`. Run "
                 "`%s inspect --root .` for the full profile."
                 % (len(project["modules"]), project["support"], ENTRY))
    return [
        BEGIN,
        "## Android toolkit assets",
        "",
        "Added by `%s init` from Agent Toolkit for Android %s, where `<toolkit>` is the "
        "toolkit checkout. The text between these markers is rewritten when that command "
        "runs again; keep project instructions outside them." % (ENTRY, toolkit_version),
        "",
        facts,
        "",
        "| Command | Use |",
        "|---|---|",
        "| `/agent-toolkit-for-android:start` | Read-only first step: packs, missing tools, "
        "project facts and a suggested capability |",
        "| `/agent-toolkit-for-android:doctor` | Prerequisites and tool versions, without "
        "changing anything |",
        "| `/agent-toolkit-for-android:find <problem>` | Find the right skill or agent for a "
        "task |",
        "| `/agent-toolkit-for-android:help` | Commands, discovery, aliases and evidence "
        "levels |",
        "",
        "- All toolkit agents read and report only. Review what a skill proposes before "
        "accepting a change.",
        "- Report a build, test or device check as passed only with the command, its exit "
        "code and its output.",
        "- The full guidance to merge here is the toolkit's "
        "`templates/consumer-claude-guidance.md`.",
        END,
    ]


def config_text(toolkit_version, claude_md):
    document = {"schemaVersion": SCHEMA_VERSION, "createdBy": "aat init",
                "toolkitVersion": toolkit_version, "claudeMd": claude_md}
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


_LINE = re.compile(r"[^\r\n]*(?:\r\n|\r|\n)|[^\r\n]+\Z")
_ENDING = re.compile(r"\r\n|\r|\n")


def split_lines(text):
    """text as lines that keep their LF, CRLF or CR ending; "".join gives text.

    Only these three end a line, unlike str.splitlines, so a form feed or a
    Unicode line separator inside a line is kept as part of it.
    """
    return _LINE.findall(text)


def _marker_lines(lines, marker):
    return [i for i, line in enumerate(lines) if line.strip() == marker]


def merge(existing, section):
    """(action, new text) for existing CLAUDE.md text and the section lines.

    Text outside the markers is kept exactly. The first line ending of the
    file (LF, CRLF or CR) is reused. Repeated, unbalanced or reversed markers
    are refused.
    """
    found = _ENDING.search(existing)
    newline = found.group() if found else "\n"
    block = newline.join(section) + newline
    lines = split_lines(existing)
    begins, ends = _marker_lines(lines, BEGIN), _marker_lines(lines, END)
    if not begins and not ends:
        if not existing:
            return CREATE, block
        prefix = existing if existing.endswith(("\n", "\r")) else existing + newline
        return APPEND, prefix + newline + block
    if len(begins) != 1 or len(ends) != 1 or ends[0] < begins[0]:
        raise InitError("CLAUDE.md has repeated or unbalanced aat init markers; fix them by "
                        "hand, nothing was changed")
    updated = "".join(lines[:begins[0]]) + block + "".join(lines[ends[0] + 1:])
    return (UNCHANGED if updated == existing else UPDATE), updated


def diff_lines(relative, old, new):
    """A unified diff of old to new with one line of context, line endings removed.

    The context lines are existing CLAUDE.md text, which may be confidential
    project instructions, like the full `content` of the JSON document.
    """
    before = [line.rstrip("\r\n") for line in split_lines(old)]
    after = [line.rstrip("\r\n") for line in split_lines(new)]
    return list(difflib.unified_diff(before, after, "a/" + relative, "b/" + relative,
                                     n=1, lineterm=""))


def _temporary_name(name):
    """A new temporary name beside name, with a random part."""
    return ".%s.aat-init.%s.tmp" % (name, os.urandom(8).hex())


def _leftovers(directory, name):
    """Temporary files of earlier runs beside name, including the fixed name
    `.<name>.aat-init.tmp` of earlier versions."""
    prefix = "." + name + ".aat-init."
    return sorted(entry for entry in os.listdir(directory)
                  if entry.startswith(prefix) and entry.endswith(".tmp"))


def _leftover_error(relative, found):
    shown = "/".join(relative.split("/")[:-1] + [found])
    return InitError("%s is left over from an earlier run; look at it, remove it and run "
                     "aat init again, nothing was changed" % shown)


def _leftover(directory, name, relative):
    """Refuse when a temporary file of an earlier run is in the way. It is not
    removed: it may hold text nobody has looked at yet."""
    found = _leftovers(directory, name)
    if found:
        raise _leftover_error(relative, found[0])


def _read_at(directory, name, relative):
    """(fstat, bytes) of an existing CLAUDE.md, opened without following a link
    and without blocking on a FIFO."""
    try:
        descriptor = os.open(name, _READ_FLAGS, dir_fd=directory)
    except OSError:
        raise InitError("%s cannot be read; nothing was changed" % relative) from None
    try:
        info = os.fstat(descriptor)
        _check_kind(info, relative)
        if info.st_nlink > 1:
            raise InitError("%s has more than one hard link, so replacing it would split it "
                            "from its other names; nothing was changed" % relative)
        if info.st_size > MAX_CLAUDE_BYTES:
            raise InitError("%s is too large; nothing was changed" % relative)
        chunks, total = [], 0
        while True:
            chunk = os.read(descriptor, 65536)
            if not chunk:
                break
            total += len(chunk)
            if total > MAX_CLAUDE_BYTES:
                raise InitError("%s is too large; nothing was changed" % relative)
            chunks.append(chunk)
    except OSError:
        raise InitError("%s cannot be read; nothing was changed" % relative) from None
    finally:
        os.close(descriptor)
    return info, b"".join(chunks)


def _observe(root_fd, relative, read):
    """What plan() records of one target: parents, state and digest."""
    directory, missing, name, parents = _walk(root_fd, relative)
    try:
        info = None if missing else _lstat_at(directory, name)
        _check_kind(info, relative)
        data, leftover = None, None
        if info is not None and read:
            info, data = _read_at(directory, name, relative)
            leftover = next(iter(_leftovers(directory, name)), None)
        return {"parents": parents, "missing": missing, "exists": info is not None,
                "leftover": leftover,
                "state": _state(info) if info is not None else None,
                "sha256": hashlib.sha256(data).hexdigest() if data is not None else None,
                "data": data}
    finally:
        os.close(directory)


def _claude_relative(root_fd):
    for relative in CLAUDE_CANDIDATES:
        if _observe(root_fd, relative, read=False)["exists"]:
            return relative
    return CLAUDE_CANDIDATES[0]


# Plan and apply

def plan(root, toolkit_version="unknown", toolkit_root=None):
    """The onboarding report for root, a Plan bound to what it read. Writes nothing."""
    _require_dir_fd()
    try:
        resolved = Path(root).resolve(strict=True)
    except (OSError, RuntimeError):
        raise InitError("root cannot be resolved") from None
    if toolkit_root is not None and resolved == Path(toolkit_root).resolve():
        raise InitError("root is the toolkit itself; run aat init in an Android project")
    root_fd = _open_root(resolved, follow=False)
    try:
        root_identity = _identity(os.fstat(root_fd))
        project = project_summary(inspect_project.inspect(resolved))
        relative = _claude_relative(root_fd)
        seen = _observe(root_fd, relative, read=True)
        # The walk of .aat/config.json refuses a ROOT/.aat that is a link or a file.
        config = _observe(root_fd, CONFIG, read=False)
    finally:
        os.close(root_fd)
    section = managed_section(toolkit_version, project)
    try:
        existing = "" if seen["data"] is None else seen["data"].decode("utf-8")
    except UnicodeDecodeError:
        raise InitError("%s is not UTF-8 text; nothing was changed" % relative) from None
    action, text = merge(existing, section)
    if not seen["exists"]:
        action = CREATE
    elif action == CREATE:  # an existing empty file is appended to, not created
        action = APPEND
    if action in (APPEND, UPDATE) and seen["leftover"]:
        raise _leftover_error(relative, seen["leftover"])
    if action != UNCHANGED and len(text.encode("utf-8")) > MAX_CLAUDE_BYTES:
        raise InitError("%s would be larger than 1 MiB with the managed section; nothing was "
                        "changed" % relative)
    config_content = None if config["exists"] else config_text(toolkit_version, relative)
    actions = [{"path": relative, "action": action, "section": section,
                "content": text if action != UNCHANGED else None},
               {"path": CONFIG, "action": UNCHANGED if config["exists"] else CREATE,
                "section": None, "content": config_content}]
    report = Plan(dryRun=True, project=project, actions=actions,
                  markers={"begin": BEGIN, "end": END}, written=[])
    steps = tuple(_Step(a["path"], a["action"],
                        None if a["content"] is None else a["content"].encode("utf-8"))
                  for a in actions)
    targets = {path: _Expected(*(observed[k] for k in
                                 ("parents", "missing", "exists", "state", "sha256")))
               for path, observed in ((relative, seen), (CONFIG, config))}
    _bind(report, _Binding(root_identity, MappingProxyType(targets), steps,
                           _digest([step.fingerprint() for step in steps])))
    report.previews = {relative: diff_lines(relative, existing, text)}
    if config_content is not None:
        report.previews[CONFIG] = diff_lines(CONFIG, "", config_content)
    return report


def _changed(relative):
    return InitError("%s changed after the plan; nothing was changed, run aat init again"
                     % relative)


def _prepare(root_fd, step, expected):
    """Check one step, unchanged ones included, against its binding. Returns
    (directory descriptor, parents to create, name); the caller closes the
    descriptor."""
    relative = step.path
    directory, missing, name, parents = _walk(root_fd, relative)
    try:
        if parents != expected.parents or missing != expected.missing:
            raise InitError("a parent directory of %s changed after the plan; nothing was "
                            "changed" % relative)
        info = None if missing else _lstat_at(directory, name)
        _check_kind(info, relative)
        if step.action == CREATE:
            if info is not None:
                raise InitError("%s appeared after the plan; nothing was changed" % relative)
        elif info is None:
            raise InitError("%s disappeared after the plan; nothing was changed" % relative)
        elif expected.sha256 is None:
            # A file plan() did not read (an existing .aat/config.json) is bound
            # to its identity, size, times, mode and link count.
            if _state(info) != expected.state:
                raise _changed(relative)
        else:
            current, data = _read_at(directory, name, relative)
            if (_state(current) != expected.state
                    or hashlib.sha256(data).hexdigest() != expected.sha256):
                raise _changed(relative)
            if step.action != UNCHANGED:
                _leftover(directory, name, relative)
        return directory, missing, name
    except BaseException:
        os.close(directory)
        raise


def _write_all(descriptor, data):
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view):]


def _same_file(directory, name, info):
    """True when name in directory is, without following a link, the regular
    file that info (an fstat of an open descriptor) describes."""
    current = _lstat_at(directory, name)
    return (current is not None and stat.S_ISREG(current.st_mode)
            and _identity(current) == _identity(info))


def _moved(relative):
    return InitError("a directory of %s moved during the run, so the planned path no longer "
                     "names the directory that was checked; check %s, the run did not "
                     "complete" % (relative, relative))


def _attached(root_fd, relative, directory):
    """Raise unless walking the parents of relative again from root_fd, without
    following links, ends at the directory descriptor (same device and inode).

    A descriptor stays valid when its directory is moved, even out of the root,
    so the descriptor alone does not prove that a write lands under the root.
    """
    try:
        current, missing, _, _ = _walk(root_fd, relative)
    except InitError:
        raise _moved(relative) from None
    try:
        same = not missing and _identity(os.fstat(current)) == _identity(os.fstat(directory))
    finally:
        os.close(current)
    if not same:
        raise _moved(relative)


def _make_parents(directory, missing, opened, created):
    """Create the missing parent directories below directory. Each descriptor
    is added to opened (the caller closes them) and each new directory to
    created as (parent descriptor, name, identity) right after mkdir(), before
    it is opened, so the caller's _remove_parents also removes a directory
    whose open failed. Returns the deepest."""
    for part in missing:
        try:
            os.mkdir(part, 0o755, dir_fd=directory)
        except FileExistsError:
            raise InitError("%s appeared after the plan; nothing more was changed"
                            % part) from None
        made = _lstat_at(directory, part)
        if made is None or not stat.S_ISDIR(made.st_mode):
            raise InitError("%s was replaced right after it was created; nothing more was "
                            "changed" % part)
        created.append((directory, part, _identity(made)))
        child = os.open(part, _DIR_FLAGS, dir_fd=directory)
        opened.append(child)
        if _identity(os.fstat(child)) != _identity(made):
            raise InitError("%s was replaced right after it was created; nothing more was "
                            "changed" % part)
        directory = child
    return directory


def _remove_parents(created):
    """Remove the directories _make_parents created, deepest first, while each is
    still the directory this run made. A directory that is not empty stays.

    The identity check and rmdir() are two steps, not one atomic conditional
    removal: a process that swaps the name for another empty directory between
    them has that directory removed instead. rmdir() never removes a directory
    that has entries, so no file is lost.
    """
    for parent, part, identity in reversed(created):
        current = _lstat_at(parent, part)
        if current is None or not stat.S_ISDIR(current.st_mode) or _identity(current) != identity:
            return
        try:
            os.rmdir(part, dir_fd=parent)
        except OSError:
            return


def _new_temporary(directory, name, mode):
    for _ in range(4):
        temporary = _temporary_name(name)
        try:
            return temporary, os.open(temporary, _NEW_FLAGS, mode, dir_fd=directory)
        except FileExistsError:
            continue
    raise InitError("no unused temporary name was found beside %s; nothing more was changed"
                    % name)


def _discard(directory, temporary, info):
    """Remove the temporary name only while it is still the file info
    describes, so a file someone put in its place is normally left alone.

    The identity check and unlink() are two steps: POSIX has no unlink that
    is conditional on the inode, so a process that swaps the random temporary
    name between them has its file unlinked instead. Only that name is
    affected; the target is never removed here.
    """
    try:
        if _same_file(directory, temporary, info):
            os.unlink(temporary, dir_fd=directory)
    except OSError:
        pass


_RENAME_EXCHANGE = 2  # linux/fs.h
_UNSUPPORTED = frozenset({errno.ENOSYS, errno.EINVAL, errno.EOPNOTSUPP,
                          getattr(errno, "ENOTSUP", errno.EOPNOTSUPP)})
_renameat2 = []  # [function or None], filled on first use


def _load_renameat2():
    if not _renameat2:
        function = None
        if sys.platform.startswith("linux"):
            try:
                import ctypes
                function = getattr(ctypes.CDLL(None, use_errno=True), "renameat2", None)
                if function is not None:
                    function.argtypes = (ctypes.c_int, ctypes.c_char_p, ctypes.c_int,
                                         ctypes.c_char_p, ctypes.c_uint)
                    function.restype = ctypes.c_int
                    function = (function, ctypes.get_errno)
            except (ImportError, OSError, AttributeError):
                function = None
        _renameat2.append(function)
    return _renameat2[0]


def _exchange(directory, first, second):
    """Atomically swap the names first and second in directory with Linux
    renameat2(RENAME_EXCHANGE). Neither file is unlinked. Returns False, having
    changed nothing, when the platform, C library or file system does not
    support the exchange."""
    loaded = _load_renameat2()
    if loaded is None:
        return False
    function, get_errno = loaded
    if function(directory, os.fsencode(first), directory, os.fsencode(second),
                _RENAME_EXCHANGE) == 0:
        return True
    code = get_errno()
    if code in _UNSUPPORTED:
        return False
    raise OSError(code, os.strerror(code))


def _displaced_is_expected(directory, temporary, expected):
    """True when the file now at the temporary name (the one an exchange took
    from the target) is the file plan() read: same identity, size, mtime, mode
    and link count, and the same SHA-256 digest. The change time is not
    compared because the exchange itself updates it."""
    try:
        info = _lstat_at(directory, temporary)
        if info is None or not stat.S_ISREG(info.st_mode):
            return False, info
        if _moved_state(_state(info)) != _moved_state(expected.state):
            return False, info
        current, data = _read_at(directory, temporary, temporary)
    except (InitError, OSError):
        return False, None
    return (_identity(current) == _identity(info)
            and hashlib.sha256(data).hexdigest() == expected.sha256), info


def _replace(directory, temporary, name, relative, expected, info):
    """Put the written temporary file at name in place of the planned file.

    The target is checked against expected right before the replacement. On
    Linux with a file system that supports it, the two names are exchanged
    atomically, so a file put at name after that check is never destroyed: it
    ends up at the temporary name, is compared with what plan() read and, when
    it is not that file, is exchanged back to name and the run fails. Elsewhere
    the temporary file is renamed over name, and a file put at name between the
    check and the rename is overwritten without being detected.
    """
    current = _lstat_at(directory, name)
    if current is None or _state(current) != expected.state:
        raise _changed(relative)
    if not _exchange(directory, temporary, name):
        os.rename(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
        return
    same, displaced = _displaced_is_expected(directory, temporary, expected)
    if same:
        _discard(directory, temporary, displaced)  # the planned file, now replaced
        return
    try:
        restored = (_same_file(directory, name, info)
                    and _exchange(directory, temporary, name))
    except OSError:
        restored = False
    if restored:
        raise InitError("%s was replaced by another process while it was written; that file "
                        "was put back and kept, nothing more was changed" % relative)
    raise InitError("%s was replaced by another process while it was written and could not "
                    "be put back; check %s and its .aat-init temporary files, the run did "
                    "not complete" % (relative, relative))


def _publish(directory, name, relative, data, check, expected=None):
    """Write data to a new temporary file beside name and publish it as name.

    The temporary file has a random name and is created with O_EXCL and
    O_NOFOLLOW. A new file (expected is None) is created with mode 0644 (less
    the umask) and published with link(), which fails when name exists, so a
    failure at any step leaves no partial name. A replacement is created with
    mode 0600, given the original mode with fchmod and put in place by
    _replace(). Right before publishing, the temporary name must still be the
    file written (same device and inode, a regular file) and check() must
    pass; right after, name must be that file. The temporary name is removed
    on failure only while it is still that file. Returns the fstat of the
    published file.
    """
    temporary, descriptor = _new_temporary(directory, name,
                                           0o644 if expected is None else 0o600)
    try:
        info = os.fstat(descriptor)
        try:
            _write_all(descriptor, data)
            os.fsync(descriptor)
            if expected is not None:
                os.fchmod(descriptor, expected.state[5])
            if not _same_file(directory, temporary, info):
                raise InitError("the temporary file of %s was replaced during the write; "
                                "%s was not written" % (relative, relative))
            check()
            if expected is None:
                try:
                    os.link(temporary, name, src_dir_fd=directory, dst_dir_fd=directory,
                            follow_symlinks=False)
                except FileExistsError:
                    raise InitError("%s appeared after the plan; nothing more was changed"
                                    % relative) from None
            else:
                _replace(directory, temporary, name, relative, expected, info)
        except BaseException:
            _discard(directory, temporary, info)
            raise
        _discard(directory, temporary, info)  # the second name a link() leaves
        if not _same_file(directory, name, info):
            raise InitError("%s was replaced by another file while it was written; check "
                            "%s, the run did not complete" % (relative, relative))
        check()
        return info
    finally:
        os.close(descriptor)


def apply(root, report):
    """Carry out the steps of a plan. Returns the paths written.

    The report's actions must still match the immutable steps bound by plan()
    (path, action and content digest of each, in order); a report edited
    after plan() is refused before the root is opened. What is written is the
    content of those bound steps. Every step, unchanged ones included, is
    checked against the plan before the first write; a root, parent
    directory or file that changed is refused with nothing written. Each file
    is published only while its directory is still where the plan found it
    under the root, and the run reports success only when, after the last
    write, every written path still names the validated directory and the
    file this run wrote.
    """
    binding = _binding_of(report) if isinstance(report, Plan) else None
    if not isinstance(binding, _Binding):
        raise InitError("the plan was not made by plan(); nothing was changed")
    if (_digest([step.fingerprint() for step in binding.steps]) != binding.digest
            or _report_fingerprints(report) != [s.fingerprint() for s in binding.steps]):
        raise InitError("the plan's actions were changed after plan(); nothing was changed, "
                        "run aat init again")
    _require_dir_fd()
    root_fd = _open_root(root, follow=True)
    opened, published = [], []

    def root_in_place():
        moved = InitError("the root moved during the run; check the project, the run did "
                          "not complete")
        try:
            again = _open_root(root, follow=True)
        except InitError:
            raise moved from None
        try:
            if _identity(os.fstat(again)) != binding.root:
                raise moved
        finally:
            os.close(again)

    def in_place(relative, directory):
        def check():
            _attached(root_fd, relative, directory)
            root_in_place()
        return check

    try:
        if _identity(os.fstat(root_fd)) != binding.root:
            raise InitError("the root is not the directory that was planned; nothing was "
                            "changed")
        prepared = []
        for step in binding.steps:
            prepared.append(_prepare(root_fd, step, binding.targets[step.path]))
            opened.append(prepared[-1][0])
        for step, (directory, missing, name) in zip(binding.steps, prepared):
            if step.action == UNCHANGED:
                continue
            relative = step.path
            if step.action == CREATE:
                created = []
                try:
                    directory = _make_parents(directory, missing, opened, created)
                    info = _publish(directory, name, relative, step.content,
                                    in_place(relative, directory))
                except BaseException:
                    _remove_parents(created)
                    raise
            else:
                info = _publish(directory, name, relative, step.content,
                                in_place(relative, directory), binding.targets[relative])
            published.append((relative, directory, name, info))
        for relative, directory, name, info in published:
            _attached(root_fd, relative, directory)
            if not _same_file(directory, name, info):
                raise InitError("%s was replaced by another file during the run; check %s, "
                                "the run did not complete" % (relative, relative))
        if published:
            root_in_place()
        return [relative for relative, _, _, _ in published]
    finally:
        for directory in opened:
            os.close(directory)
        os.close(root_fd)


def run(root, dry_run=False, toolkit_version="unknown", toolkit_root=None):
    """Plan, and apply unless dry_run. Returns the report."""
    report = plan(root, toolkit_version, toolkit_root)
    report["dryRun"] = bool(dry_run)
    if not dry_run:
        report["written"] = apply(root, report)
    return report


def render_lines(report):
    """The text output of a report; the wording is not a contract.

    Each change is shown as a unified diff, so lines a refresh removes from
    the managed section are visible as well as the lines it adds.
    """
    project = report["project"]
    previews = getattr(report, "previews", None) or {}
    lines = ["init%s" % (" (dry run)" if report["dryRun"] else ""),
             "project %s, support %s, %d module(s)"
             % (project["kind"], project["support"], len(project["modules"]))]
    for action in report["actions"]:
        lines.append("  %s %s" % (action["action"], action["path"]))
        if action["action"] == UNCHANGED:
            continue
        shown = previews.get(action["path"])
        if shown is None:
            shown = action["section"] or action["content"].splitlines()
        lines += ["    | %s" % line for line in shown]
    if report["dryRun"]:
        lines.append("nothing written (dry run)")
    elif report["written"]:
        lines.append("wrote %s" % ", ".join(report["written"]))
    else:
        lines.append("nothing to change")
    return [inspect_project._plain(line) for line in lines]
