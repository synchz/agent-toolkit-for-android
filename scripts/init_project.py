"""Non-destructive onboarding of an Android project: `aat init`.

Usage:
    python scripts/aat.py init --root PATH [--dry-run] [--format text|json]

plan(root, ...) inspects the project read-only (the same static discovery as
`aat inspect`) and returns the onboarding actions it would take:

- CLAUDE.md: add or refresh one managed section between two marker lines.
  Everything outside the markers is kept byte for byte. An existing file is
  never replaced by a new one: the section is appended, or only the text
  between the markers is rewritten. ROOT/CLAUDE.md is used when it exists,
  otherwise an existing ROOT/.claude/CLAUDE.md, otherwise ROOT/CLAUDE.md is
  created.
- .aat/config.json: created when absent, never changed when present.

apply(root, report) carries out a plan. Running twice gives the same files:
the second plan reports every action as `unchanged`.

Fail closed: a target that is a link, a parent directory that is a link or
not a directory, a path that leaves the root, a CLAUDE.md that is not UTF-8
text or too large, and repeated or unbalanced markers are refused with
InitError before anything is written. Messages name no absolute path.

Writes only the two files above (and the ROOT/.aat directory). Starts no
process and opens no network connection. Standard library only.
"""

from __future__ import annotations

import json
import os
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


class InitError(Exception):
    """A project that cannot be onboarded safely. The message names no path."""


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


def target(root, relative):
    """(path, lstat or None) of root/relative after the boundary checks.

    Every existing parent must be a real directory, not a link; an existing
    target must be a regular file, not a link; and the resolved path must stay
    inside the resolved root.
    """
    problem = relative_problem(relative)
    if problem:
        raise InitError("the path %s %s" % (relative, problem))
    root = Path(root).resolve()
    current = root
    parts = relative.split("/")
    for part in parts[:-1]:
        current = current / part
        try:
            info = os.lstat(current)
        except FileNotFoundError:
            break
        if stat.S_ISLNK(info.st_mode):
            raise InitError("%s is a link; nothing was changed"
                            % current.relative_to(root).as_posix())
        if not stat.S_ISDIR(info.st_mode):
            raise InitError("%s exists and is not a directory; nothing was changed"
                            % current.relative_to(root).as_posix())
    path = root.joinpath(*parts)
    try:
        info = os.lstat(path)
    except FileNotFoundError:
        info = None
    if info is not None and stat.S_ISLNK(info.st_mode):
        raise InitError("%s is a link; nothing was changed" % relative)
    if info is not None and not stat.S_ISREG(info.st_mode):
        raise InitError("%s exists and is not a regular file; nothing was changed" % relative)
    resolved = path.resolve()
    if resolved != root and root not in resolved.parents:
        raise InitError("%s leaves the project; nothing was changed" % relative)
    return path, info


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
                 "`aat inspect --root .` for the full profile."
                 % (len(project["modules"]), project["support"]))
    return [
        BEGIN,
        "## Android toolkit assets",
        "",
        "Added by `aat init` from Agent Toolkit for Android %s. The text between these "
        "markers is rewritten when `aat init` runs again; keep project instructions "
        "outside them." % toolkit_version,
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


def _marker_lines(lines, marker):
    return [i for i, line in enumerate(lines) if line.strip() == marker]


def merge(existing, section):
    """(action, new text) for existing CLAUDE.md text and the section lines.

    Text outside the markers is kept exactly. The line ending of the file is
    reused. Repeated, unbalanced or reversed markers are refused.
    """
    newline = "\r\n" if "\r\n" in existing else "\n"
    block = newline.join(section) + newline
    lines = existing.splitlines(keepends=True)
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


def _read_claude(path, info, relative):
    if info.st_size > MAX_CLAUDE_BYTES:
        raise InitError("%s is too large; nothing was changed" % relative)
    try:
        data = path.read_bytes()
    except OSError:
        raise InitError("%s cannot be read; nothing was changed" % relative) from None
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError:
        raise InitError("%s is not UTF-8 text; nothing was changed" % relative) from None


def _claude_relative(root):
    for relative in CLAUDE_CANDIDATES:
        if target(root, relative)[1] is not None:
            return relative
    return CLAUDE_CANDIDATES[0]


# Plan and apply

def plan(root, toolkit_version="unknown", toolkit_root=None):
    """The onboarding report for root. Reads only; writes nothing."""
    try:
        root = Path(root).resolve(strict=True)
    except (OSError, RuntimeError):
        raise InitError("root cannot be resolved") from None
    if toolkit_root is not None and root == Path(toolkit_root).resolve():
        raise InitError("root is the toolkit itself; run aat init in an Android project")
    project = project_summary(inspect_project.inspect(root))
    relative = _claude_relative(root)
    path, info = target(root, relative)
    section = managed_section(toolkit_version, project)
    existing = "" if info is None else _read_claude(path, info, relative)
    action, text = merge(existing, section)
    if info is None:
        action = CREATE
    elif action == CREATE:  # an existing empty file is appended to, not created
        action = APPEND
    actions = [{"path": relative, "action": action, "section": section,
                "content": text if action != UNCHANGED else None}]
    # The parent check of target() refuses a ROOT/.aat that is a link or a file.
    _, config_info = target(root, CONFIG)
    actions.append({"path": CONFIG, "action": UNCHANGED if config_info else CREATE,
                    "section": None,
                    "content": None if config_info else config_text(toolkit_version, relative)})
    return {"dryRun": True, "project": project, "actions": actions,
            "markers": {"begin": BEGIN, "end": END}, "written": []}


def _write_new(path, data):
    flags = os.O_WRONLY | os.O_CREAT | os.O_EXCL | getattr(os, "O_NOFOLLOW", 0)
    descriptor = os.open(path, flags, 0o644)
    with os.fdopen(descriptor, "wb") as handle:
        handle.write(data)


def _replace(path, data):
    """Write data beside path, then rename it over path, keeping the mode."""
    mode = stat.S_IMODE(os.lstat(path).st_mode)
    temporary = path.with_name("." + path.name + ".aat-init.tmp")
    _write_new(temporary, data)  # refuses a leftover file or link of that name
    try:
        os.chmod(temporary, mode)
        os.replace(temporary, path)
    except BaseException:
        try:
            os.unlink(temporary)
        except OSError:
            pass
        raise


def apply(root, report):
    """Carry out the actions of a plan. Returns the paths written."""
    root = Path(root).resolve()
    written = []
    for action in report["actions"]:
        if action["action"] == UNCHANGED:
            continue
        # Checked again just before writing, so a link put in place since the
        # plan is refused.
        path, info = target(root, action["path"])
        data = action["content"].encode("utf-8")
        if action["action"] == CREATE:
            if info is not None:
                raise InitError("%s appeared after the plan; nothing more was changed"
                                % action["path"])
            if action["path"] == CONFIG and not path.parent.exists():
                os.mkdir(path.parent, 0o755)
            _write_new(path, data)
        else:
            if info is None:
                raise InitError("%s disappeared after the plan; nothing more was changed"
                                % action["path"])
            _replace(path, data)
        written.append(action["path"])
    return written


def run(root, dry_run=False, toolkit_version="unknown", toolkit_root=None):
    """Plan, and apply unless dry_run. Returns the report."""
    report = plan(root, toolkit_version, toolkit_root)
    report["dryRun"] = bool(dry_run)
    if not dry_run:
        report["written"] = apply(root, report)
    return report


def render_lines(report):
    """The text output of a report; the wording is not a contract."""
    project = report["project"]
    lines = ["init%s" % (" (dry run)" if report["dryRun"] else ""),
             "project %s, support %s, %d module(s)"
             % (project["kind"], project["support"], len(project["modules"]))]
    for action in report["actions"]:
        lines.append("  %s %s" % (action["action"], action["path"]))
        if action["action"] == UNCHANGED:
            continue
        shown = action["section"] if action["section"] else action["content"].splitlines()
        lines += ["    | %s" % line for line in shown]
    if report["dryRun"]:
        lines.append("nothing written (dry run)")
    elif report["written"]:
        lines.append("wrote %s" % ", ".join(report["written"]))
    else:
        lines.append("nothing to change")
    return [inspect_project._plain(line) for line in lines]
