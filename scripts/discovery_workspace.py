"""Workspace and Gradle root detection for static project discovery.

discover_workspace(ctx) returns the `workspace` part of a project profile:
the Gradle root, settings file, root build file, DSL, wrapper and buildSrc,
each an observation with evidence or an explicit reason. Only directory
listings and lstat are used; no file content is read. Unsupported layouts
become findings on ctx.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import discovery_core as core

SETTINGS_FILES = ("settings.gradle", "settings.gradle.kts")
BUILD_FILES = ("build.gradle", "build.gradle.kts")
OTHER_BUILD_FILES = ("pom.xml", "WORKSPACE", "WORKSPACE.bazel", "MODULE.bazel",
                     "BUILD.bazel", "BUCK")
WRAPPER_PROPERTIES = "gradle/wrapper/gradle-wrapper.properties"
WRAPPER_SCRIPTS = ("gradlew", "gradlew.bat")
FIELDS = ("gradleRoot", "settingsFile", "rootBuildFile", "dsl", "wrapper", "buildSrc")


def regular_files(ctx, directory, names):
    """(paths of the names that are regular files, reason for one that is not).

    A link is recorded and never followed; the reason is "symbolic-link",
    "unreadable" or "not-regular-file" when a name exists or may exist but
    cannot be used, else "".
    """
    found, blocked = [], ""
    for name in names:
        rel = core.join(directory, name)
        kind = ctx.kind(rel)
        if kind == "file":
            found.append(rel)
        elif kind == "link":
            ctx.note_link(rel)
            blocked = blocked or "symbolic-link"
        elif kind == "unreadable":
            blocked = blocked or "unreadable"
        elif kind is not None:
            blocked = blocked or "not-regular-file"
    return found, blocked


def _subdirectories(ctx, directory):
    """(searchable directories directly in directory, reason the listing is
    incomplete or ""); links are recorded. At most core.MAX_WALK_ENTRIES names
    are read."""
    found = []
    listing = ctx.entries(directory)
    for name, kind in listing:
        if core.skipped_name(name):
            continue
        rel = core.join(directory, name)
        if kind == "dir":
            found.append(rel)
        elif kind == "link":
            ctx.note_link(rel)
    problem = "limit-reached" if listing.truncated else "unreadable" if listing.incomplete else ""
    return found, problem


def _nested_candidates(ctx):
    """(settings files of the shallowest level, one or two below the root,
    reason the search was incomplete or "")."""
    level, problem = _subdirectories(ctx, ".")
    for depth in (1, 2):
        candidates = []
        for directory in level:
            found, blocked = regular_files(ctx, directory, SETTINGS_FILES)
            candidates += found
            problem = problem or (blocked if blocked == "unreadable" else "")
        if candidates or depth == 2:
            return candidates, problem
        deeper = []
        for directory in level:
            subdirectories, reason = _subdirectories(ctx, directory)
            deeper += subdirectories
            problem = problem or reason
        level = deeper
    return [], problem


def _unreadable_reason(*reasons):
    """"unreadable" when a root file could not be examined, else ""."""
    return "unreadable" if "unreadable" in reasons else ""


def _parent(path):
    return path.rsplit("/", 1)[0] if "/" in path else "."


def _all_unknown(gradle_root=None):
    unknown = core.observation("unknown", reason="no-gradle-root")
    workspace = {field: unknown for field in FIELDS}
    if gradle_root is not None:
        workspace["gradleRoot"] = gradle_root
    return workspace


def _no_gradle_root(ctx, problem):
    """The workspace when no Gradle root was found. When the search was
    incomplete, absence is not claimed: the root is unknown, with the reason."""
    for name in OTHER_BUILD_FILES:
        kind = ctx.kind(name)
        problem = problem or ("unreadable" if kind == "unreadable" else "")
        if kind == "file":
            ctx.add_finding("unsupported-build-system", "unsupported", name, 0,
                            "A %s build file was found and no Gradle settings or build "
                            "file; only Gradle projects are inspected." % name)
            return _all_unknown()
    if problem:
        return _all_unknown(core.observation("unknown", reason=problem))
    ctx.add_finding("no-gradle-project", "unsupported", ".", 0,
                    "No Gradle settings or build file was found at the root or up to "
                    "two levels below it.")
    return _all_unknown()


def _single_file(found, blocked, rule, absent_status, absent_reason):
    """Observation of a file that should exist at most once."""
    if len(found) > 1:
        return core.observation("unknown", reason="ambiguous",
                                evidence=[core.evidence(p, 0, rule) for p in found])
    if found:
        return core.observation("detected", found[0], evidence=[core.evidence(found[0], 0, rule)])
    if blocked:
        return core.observation("unknown", reason=blocked)
    return core.observation(absent_status, reason=absent_reason)


def _dsl(files):
    kotlin = [p for p in files if p.endswith(".kts")]
    groovy = [p for p in files if not p.endswith(".kts")]
    value = "mixed" if kotlin and groovy else "kotlin" if kotlin else "groovy"
    proof = ([core.evidence(p, 0, "kotlin-dsl-file") for p in kotlin]
             + [core.evidence(p, 0, "groovy-dsl-file") for p in groovy])
    return core.observation("detected", value, evidence=proof)


def _wrapper(ctx, root):
    properties = core.join(root, WRAPPER_PROPERTIES)
    kind = ctx.kind(properties)
    if kind == "link":
        ctx.note_link(properties)
        return core.observation("unknown", reason="symbolic-link")
    if kind is None:
        return core.observation("not-detected", reason="not-present")
    if kind == "unreadable":
        return core.observation("unknown", reason="unreadable")
    if kind != "file":
        return core.observation("unknown", reason="not-regular-file")
    scripts = regular_files(ctx, root, WRAPPER_SCRIPTS)[0]
    proof = ([core.evidence(properties, 0, "wrapper-properties")]
             + [core.evidence(p, 0, "wrapper-script") for p in scripts])
    return core.observation("detected", properties, evidence=proof)


def _build_src(ctx, root):
    path = core.join(root, "buildSrc")
    kind = ctx.kind(path)
    if kind == "dir":
        return core.observation("detected", path,
                                evidence=[core.evidence(path, 0, "buildsrc-directory")])
    if kind == "link":
        ctx.note_link(path)
        return core.observation("unknown", reason="symbolic-link")
    if kind == "unreadable":
        return core.observation("unknown", reason="unreadable")
    return core.observation("not-detected", reason="not-present")


def discover_workspace(ctx):
    """The `workspace` object of the profile for ctx.root; findings go to ctx."""
    settings, settings_blocked = regular_files(ctx, ".", SETTINGS_FILES)
    builds, builds_blocked = regular_files(ctx, ".", BUILD_FILES)
    if settings:
        root, root_proof = ".", [core.evidence(p, 0, "settings-file") for p in settings]
    elif builds:
        root, root_proof = ".", [core.evidence(p, 0, "build-file") for p in builds]
        ctx.add_finding("settings-file-missing", "warning", ".", 0,
                        "The Gradle root was found through a build file only; there is "
                        "no settings file.")
    else:
        candidates, problem = _nested_candidates(ctx)
        directories = sorted({_parent(p) for p in candidates})
        if not directories:
            return _no_gradle_root(ctx, problem or _unreadable_reason(
                settings_blocked, builds_blocked))
        if len(directories) > 1:
            for path in candidates:
                ctx.add_finding("multiple-gradle-roots", "unsupported", path, 0,
                                "Several Gradle roots were found below the inspected "
                                "root; none was chosen.")
            return _all_unknown(core.observation(
                "unknown", reason="ambiguous",
                evidence=[core.evidence(p, 0, "settings-file") for p in candidates]))
        root = directories[0]
        ctx.add_finding("nested-gradle-root", "info", root, 0,
                        "The Gradle root is a subdirectory of the inspected root.")
        settings, settings_blocked = regular_files(ctx, root, SETTINGS_FILES)
        builds, builds_blocked = regular_files(ctx, root, BUILD_FILES)
        root_proof = [core.evidence(p, 0, "settings-file") for p in settings]
    if len(settings) > 1:
        ctx.add_finding("conflicting-settings-files", "unsupported", root, 0,
                        "Both settings.gradle and settings.gradle.kts exist in the Gradle "
                        "root.")
    return {
        "gradleRoot": core.observation("detected", root, evidence=root_proof),
        "settingsFile": _single_file(settings, settings_blocked, "settings-file",
                                     "unknown", "file-missing"),
        "rootBuildFile": _single_file(builds, builds_blocked, "build-file",
                                      "not-detected", "not-present"),
        "dsl": _dsl(settings + builds),
        "wrapper": _wrapper(ctx, root),
        "buildSrc": _build_src(ctx, root),
    }
