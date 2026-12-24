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

The plan is bound to what it saw: the identity (device and inode) of the root
and of every parent directory, and the identity, size, times, mode and
SHA-256 digest of an existing CLAUDE.md. apply() checks all of them before it
writes anything and refuses a plan whose root, directories or file changed in
between. Every file operation is relative to a directory descriptor opened
with O_NOFOLLOW from the root descriptor, so a directory swapped for a link
after the check is not followed. A replacement is written to a temporary file
created with mode 0600, given the original mode with fchmod, and renamed over
the target; it is removed again when any step fails.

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

import difflib
import hashlib
import json
import os
import re
import stat
import sys
from pathlib import Path, PurePosixPath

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

    `binding` holds the identities apply() checks and `previews` the unified
    diff of each change for the text output. Neither is part of the JSON
    document. A copy made with dict() has no binding, and apply() refuses it.
    """

    binding = None
    previews = None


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
                  and {os.open, os.stat, os.mkdir, os.rename, os.unlink} <= os.supports_dir_fd
                  and os.stat in os.supports_follow_symlinks)


def _require_dir_fd():
    if not _DIR_FD_OK:
        raise InitError("this platform has no directory-relative file operations, which "
                        "aat init needs to write safely; nothing was changed")


def _identity(info):
    return [info.st_dev, info.st_ino]


def _state(info):
    """What must not change between plan and apply for an existing file."""
    return [info.st_dev, info.st_ino, info.st_size, info.st_mtime_ns, info.st_ctime_ns,
            stat.S_IMODE(info.st_mode), info.st_nlink]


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
                return current, parts[index:-1], parts[-1], identities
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
        return current, [], parts[-1], identities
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
    """A unified diff of old to new with one line of context, line endings removed."""
    before = [line.rstrip("\r\n") for line in split_lines(old)]
    after = [line.rstrip("\r\n") for line in split_lines(new)]
    return list(difflib.unified_diff(before, after, "a/" + relative, "b/" + relative,
                                     n=1, lineterm=""))


def _temporary_name(name):
    return "." + name + ".aat-init.tmp"


def _leftover_error(relative):
    shown = "/".join(relative.split("/")[:-1] + [_temporary_name(relative.split("/")[-1])])
    return InitError("%s is left over from an earlier run; look at it, remove it and run "
                     "aat init again, nothing was changed" % shown)


def _leftover(directory, name, relative):
    """Refuse when a temporary file of an earlier run is in the way. It is not
    removed: it may hold text nobody has looked at yet."""
    if _lstat_at(directory, _temporary_name(name)) is not None:
        raise _leftover_error(relative)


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
        data, leftover = None, False
        if info is not None and read:
            info, data = _read_at(directory, name, relative)
            leftover = _lstat_at(directory, _temporary_name(name)) is not None
        return {"parents": parents, "missing": missing, "exists": info is not None,
                "leftover": leftover,
                "state": _state(info) if data is not None else None,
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
        raise _leftover_error(relative)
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
    report.binding = {"root": root_identity, "targets": {
        relative: {k: seen[k] for k in ("parents", "missing", "exists", "state", "sha256")},
        CONFIG: {k: config[k] for k in ("parents", "missing", "exists", "state", "sha256")}}}
    report.previews = {relative: diff_lines(relative, existing, text)}
    if config_content is not None:
        report.previews[CONFIG] = diff_lines(CONFIG, "", config_content)
    return report


def _changed(relative):
    return InitError("%s changed after the plan; nothing was changed, run aat init again"
                     % relative)


def _prepare(root_fd, action, expected):
    """Check one action against its binding. Returns (directory descriptor,
    parents to create, name); the caller closes the descriptor."""
    relative = action["path"]
    directory, missing, name, parents = _walk(root_fd, relative)
    try:
        if parents != expected["parents"] or missing != expected["missing"]:
            raise InitError("a parent directory of %s changed after the plan; nothing was "
                            "changed" % relative)
        info = None if missing else _lstat_at(directory, name)
        _check_kind(info, relative)
        if action["action"] == CREATE:
            if info is not None:
                raise InitError("%s appeared after the plan; nothing was changed" % relative)
        else:
            if info is None:
                raise InitError("%s disappeared after the plan; nothing was changed"
                                % relative)
            current, data = _read_at(directory, name, relative)
            if (_state(current) != expected["state"]
                    or hashlib.sha256(data).hexdigest() != expected["sha256"]):
                raise _changed(relative)
            _leftover(directory, name, relative)
        return directory, missing, name
    except BaseException:
        os.close(directory)
        raise


def _write_all(descriptor, data):
    view = memoryview(data)
    while view:
        view = view[os.write(descriptor, view):]


def _create_at(directory, missing, name, relative, data):
    opened = []
    try:
        for part in missing:
            try:
                os.mkdir(part, 0o755, dir_fd=directory)
            except FileExistsError:
                raise InitError("%s appeared after the plan; nothing more was changed"
                                % part) from None
            directory = os.open(part, _DIR_FLAGS, dir_fd=directory)
            opened.append(directory)
        try:
            descriptor = os.open(name, _NEW_FLAGS, 0o644, dir_fd=directory)
        except FileExistsError:
            raise InitError("%s appeared after the plan; nothing more was changed"
                            % relative) from None
        try:
            _write_all(descriptor, data)
        finally:
            os.close(descriptor)
    finally:
        for descriptor in opened:
            os.close(descriptor)


def _replace_at(directory, name, relative, data, expected):
    """Write data to a 0600 temporary file beside name, give it the original
    mode and rename it over name. The temporary file is removed on failure."""
    temporary = _temporary_name(name)
    try:
        descriptor = os.open(temporary, _NEW_FLAGS, 0o600, dir_fd=directory)
    except FileExistsError:
        _leftover(directory, name, relative)
        raise
    try:
        try:
            _write_all(descriptor, data)
            os.fsync(descriptor)
            os.fchmod(descriptor, expected["state"][5])
        finally:
            os.close(descriptor)
        current = _lstat_at(directory, name)
        if current is None or _state(current) != expected["state"]:
            raise _changed(relative)
        os.rename(temporary, name, src_dir_fd=directory, dst_dir_fd=directory)
    except BaseException:
        try:
            os.unlink(temporary, dir_fd=directory)
        except OSError:
            pass
        raise


def apply(root, report):
    """Carry out the actions of a plan. Returns the paths written.

    Every action is checked against the plan before the first write; a root,
    parent directory or file that changed is refused with nothing written.
    """
    binding = getattr(report, "binding", None)
    if binding is None:
        raise InitError("the plan was not made by plan(); nothing was changed")
    _require_dir_fd()
    root_fd = _open_root(root, follow=True)
    prepared = []
    try:
        if _identity(os.fstat(root_fd)) != binding["root"]:
            raise InitError("the root is not the directory that was planned; nothing was "
                            "changed")
        pending = [a for a in report["actions"] if a["action"] != UNCHANGED]
        for action in pending:
            prepared.append(_prepare(root_fd, action, binding["targets"][action["path"]]))
        written = []
        for action, (directory, missing, name) in zip(pending, prepared):
            data = action["content"].encode("utf-8")
            if action["action"] == CREATE:
                _create_at(directory, missing, name, action["path"], data)
            else:
                _replace_at(directory, name, action["path"], data,
                            binding["targets"][action["path"]])
            written.append(action["path"])
        return written
    finally:
        for directory, _, _ in prepared:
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
