"""Language and UI indicators for static project discovery.

discover_sources(ctx, module, other_dirs, plugins) returns the `sources` part
of one module: how many Kotlin and Java files and XML layouts its `src`
directory holds, all source sets included, and whether Jetpack Compose is in
use, each with evidence.

The walk of `<module directory>/src` does not enter the directories in
other_dirs, so a module nested in another one is counted once. Compose is
detected from `compose = true` inside `buildFeatures` inside `android`, or
`android.buildFeatures.compose = true`, in the build script, the applied Compose compiler plugin in plugins (the
`buildScript.plugins` list of the module) or an `import androidx.compose.`
line in the code of a Kotlin file, comments and string literals excluded. A
Kotlin file that cannot be read (over the source size limit, not UTF-8,
unreadable) is counted but not scanned, and without other evidence Compose is
then unknown with the reason of the read, never not-detected. Files are read
as text only; nothing is parsed or evaluated.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import re

import discovery_core as core

COMPOSE_PLUGIN = "org.jetbrains.kotlin.plugin.compose"
COMPOSE_FEATURE = re.compile(
    r"(?:^|(?<=[{;]))[ \t]*(compose)(?:[ \t]*=(?!=)[ \t]*|[ \t]+)true\b", re.M)
COMPOSE_DOTTED = re.compile(
    r"(?<![\w$.])android\s*\.\s*buildFeatures\s*\.\s*(compose)"
    r"(?:[ \t]*=(?!=)[ \t]*|[ \t]+)true\b")
COMPOSE_IMPORT = re.compile(r"^[ \t]*import[ \t]+androidx\.compose\.", re.M)
COUNTS = (
    ("kotlin", "kotlin-source", "no-kotlin-source"),
    ("java", "java-source", "no-java-source"),
    ("xmlLayouts", "layout-resource", "no-layout-resource"),
)


def _kind_of(relative):
    """"kotlin", "java", "xmlLayouts" or None for a path relative to src."""
    parts = relative.split("/")
    if parts[-1].endswith(".kt"):
        return "kotlin"
    if parts[-1].endswith(".java"):
        return "java"
    if (parts[-1].endswith(".xml") and len(parts) == 4 and parts[1] == "res"
            and (parts[2] == "layout" or (parts[2].startswith("layout-")
                                          and len(parts[2]) > len("layout-")))):
        return "xmlLayouts"
    return None


def _all_unknown(reason):
    count = core.count_observation("unknown", reason=reason)
    return {"kotlin": count, "java": count,
            "compose": core.observation("unknown", reason=reason), "xmlLayouts": count}


def _build_file_compose(ctx, module):
    """(evidence, reason): compose = true lines of the build script, and the
    reason when the build script exists but could not be read."""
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
    found = []
    for opening, close in core.find_blocks(stripped, "android"):
        for inner, end in core.find_blocks(stripped, "buildFeatures"):
            if not opening < inner < close:
                continue
            for match in COMPOSE_FEATURE.finditer(masked, inner + 1, end):
                found.append(core.evidence(path, core.line_of(stripped, match.start(1)),
                                           "compose-build-feature"))
    for match in COMPOSE_DOTTED.finditer(masked):
        found.append(core.evidence(path, core.line_of(stripped, match.start(1)),
                                   "compose-build-feature"))
    return found, ""


def _plugin_compose(plugins):
    found = []
    for plugin in plugins:
        if plugin["id"] == COMPOSE_PLUGIN and plugin["applied"] and plugin["evidence"]:
            first = plugin["evidence"][0]
            found.append(core.evidence(first["path"], first["line"], "compose-compiler-plugin"))
    return found


def _import_compose(ctx, kotlin_files):
    """(evidence, reason): compose import lines of the Kotlin files, found in
    code only, and the reason of the first file that could not be read."""
    found, unread = [], ""
    for path in kotlin_files:
        text, reason = ctx.read_text(path, core.MAX_SOURCE_BYTES)
        if text is None:
            unread = unread or reason
            continue
        masked = core.mask_strings(core.strip_comments(text))
        match = COMPOSE_IMPORT.search(masked)
        if match:
            found.append(core.evidence(path, core.line_of(text, match.start()),
                                       "compose-import"))
    return found, unread


def _compose(proof, reason):
    if proof:
        return core.observation("detected", evidence=proof)
    if reason:
        return core.observation("unknown", reason=reason)
    return core.observation("not-detected", reason="no-compose-indicator")


def discover_sources(ctx, module, other_dirs, plugins):
    """The `sources` object of one module from discover_settings.

    other_dirs holds the directories of every other module; plugins is the
    module's `buildScript.plugins` list and may be empty.
    """
    directory = module["directory"]
    directory_kind = ctx.kind(directory) if directory else None
    if directory_kind != "dir":
        build_file = module["buildFile"]
        reason = build_file["reason"] if build_file["status"] == "unknown" else ""
        if directory_kind == "unreadable":
            reason = "unreadable"
        return _all_unknown(reason or "module-directory-missing")
    proof, unread = _build_file_compose(ctx, module)
    proof += _plugin_compose(plugins)
    src = core.join(directory, "src")
    kind = ctx.kind(src)
    if kind != "dir":
        if kind == "link":
            ctx.note_link(src)
            count = core.count_observation("unknown", reason="symbolic-link")
        elif kind == "unreadable":
            count = core.count_observation("unknown", reason="unreadable")
        else:
            count = core.count_observation("not-detected", reason="no-source-directory")
        return {"kotlin": count, "java": count, "compose": _compose(proof, unread),
                "xmlLayouts": count}
    exclude = [d for d in other_dirs if d and d != directory]
    files = ctx.walk(src, exclude=exclude)
    grouped = {name: [] for name, _, _ in COUNTS}
    for path in files:
        found = _kind_of(path[len(src) + 1:])
        if found:
            grouped[found].append(path)
    result = {}
    for name, rule, absent in COUNTS:
        paths = grouped[name]
        if files.problem:
            result[name] = core.count_observation("unknown", reason=files.problem)
        elif paths:
            result[name] = core.count_observation(
                "detected", len(paths), evidence=[core.evidence(p, 0, rule) for p in paths])
        else:
            result[name] = core.count_observation("not-detected", reason=absent)
    imported, unread_source = _import_compose(ctx, grouped["kotlin"])
    proof += imported
    result["compose"] = _compose(proof, unread or files.problem or unread_source)
    return {key: result[key] for key in ("kotlin", "java", "compose", "xmlLayouts")}
