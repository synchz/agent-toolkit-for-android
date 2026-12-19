"""Test source-set inventory for static project discovery.

discover_test_source_sets(ctx, module) returns the `testSourceSets` part of
one module: the test source set directories directly under its `src`
directory, each with its kind and its Kotlin and Java file counts.

`testFixtures` is a fixtures set; `androidTest` and `androidTest<Variant>` are
instrumented sets; `test` and `test<Variant>` are unit test sets. Any other
directory is not a test source set. The directories of other modules are
not counted. A `sourceSets` word in the comment-stripped
build script raises a `custom-source-sets` warning, because the build may
declare test sources elsewhere; with no standard directory the status is then
unknown, never a guess. Files are only listed and counted; none is parsed.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import re

import discovery_core as core

RULE = "test-source-directory"
SOURCE_SETS = re.compile(r"(?<![\w$])sourceSets(?![\w$])")
KINDS = (
    (re.compile(r"testFixtures"), "fixtures"),
    (re.compile(r"androidTest(?:[A-Z].*)?", re.S), "instrumented"),
    (re.compile(r"test(?:[A-Z].*)?", re.S), "unit"),
)
CUSTOM_MESSAGE = ("The build script configures sourceSets; test sources declared there are "
                  "not read, so the list of test source sets may be incomplete.")


def kind_of(name):
    """"unit", "instrumented", "fixtures" or None for a directory name in src."""
    for pattern, kind in KINDS:
        if pattern.fullmatch(name):
            return kind
    return None


def _result(status, reason="", items=()):
    items = list(items)
    if status not in core.STATUSES or not core.REASON.match(reason):
        raise ValueError("bad test source set status or reason")
    if (status == "detected") != bool(items) or (status == "detected") == bool(reason):
        raise ValueError("test source sets do not match the status")
    return {"status": status, "reason": reason, "items": items}


def _source_sets_lines(ctx, module):
    """(lines, reason): lines of `sourceSets` words in the build script, and
    the reason when the build script exists but could not be read."""
    build_file = module["buildFile"]
    if build_file["status"] == "unknown":
        return [], build_file["reason"]
    if build_file["status"] != "detected":
        return [], ""
    path = build_file["value"]
    text, reason = ctx.read_text(path, core.MAX_SCRIPT_BYTES)
    if text is None:
        return [], reason
    stripped = core.strip_comments(text)
    masked = core.mask_strings(stripped)
    lines = sorted({core.line_of(stripped, match.start())
                    for match in SOURCE_SETS.finditer(masked)})
    for line in lines:
        ctx.add_finding("custom-source-sets", "warning", path, line, CUSTOM_MESSAGE)
    return lines, ""


def _item(ctx, directory, name, kind, exclude):
    """(item, reason) for one test source set directory; reason is the unknown
    reason when its walk was incomplete, else ""."""
    files = ctx.walk(directory, exclude=exclude)
    kotlin = sum(1 for path in files if path.endswith(".kt"))
    java = sum(1 for path in files if path.endswith(".java"))
    item = {"name": name, "kind": kind, "directory": directory, "kotlinFiles": kotlin,
            "javaFiles": java, "evidence": [core.evidence(directory, 0, RULE)]}
    return item, files.problem


def discover_test_source_sets(ctx, module, other_dirs=()):
    """The `testSourceSets` object of one module from discover_settings.

    other_dirs holds the directories of every other module; a walk does not
    enter them, so a module nested below a test source set is counted once.
    """
    directory = module["directory"]
    exclude = [d for d in other_dirs if d and d != directory]
    directory_kind = ctx.kind(directory) if directory else None
    if directory_kind != "dir":
        build_file = module["buildFile"]
        reason = build_file["reason"] if build_file["status"] == "unknown" else ""
        if directory_kind == "unreadable":
            reason = "unreadable"
        return _result("unknown", reason or "module-directory-missing")
    custom, unread = _source_sets_lines(ctx, module)
    src = core.join(directory, "src")
    kind = ctx.kind(src)
    if kind == "link":
        ctx.note_link(src)
        return _result("unknown", "symbolic-link")
    if kind == "unreadable":
        return _result("unknown", "unreadable")
    if kind != "dir":
        if custom:
            return _result("unknown", "custom-source-sets")
        return _result("not-detected", "no-source-directory")
    items, problem, linked = [], "", False
    listing = ctx.entries(src)
    if listing.truncated or listing.incomplete:
        problem = "limit-reached" if listing.truncated else "unreadable"
    for name, entry_kind in listing:
        found = kind_of(name)
        if found is None:
            continue
        path = core.join(src, name)
        if entry_kind == "link":
            ctx.note_link(path)
            linked = True
            continue
        if entry_kind != "dir":
            continue
        if len(items) == core.MAX_ITEMS:
            ctx.note_limit(src, "The test source set list was cut at its limit.")
            problem = "limit-reached"
            break
        item, cut = _item(ctx, path, name, found, exclude)
        items.append(item)
        problem = problem if problem == "limit-reached" else cut or problem
    if problem:
        return _result("unknown", problem)
    if items:
        return _result("detected", items=sorted(items, key=lambda item: item["name"]))
    if custom:
        return _result("unknown", "custom-source-sets")
    if linked:
        return _result("unknown", "symbolic-link")
    if unread:
        return _result("unknown", unread)
    return _result("not-detected", "no-test-source-set")
