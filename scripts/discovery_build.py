"""Build script and version catalog inventory for static project discovery.

discover_version_catalog(ctx, workspace) returns (versionCatalog, index): the
`versionCatalog` part of a project profile, read from the default catalog
gradle/libs.versions.toml with the standard TOML reader, and a lookup index
from catalog accessor names to entries ({"libraries": {...}, "plugins":
{...}}), used to resolve `libs.` references.

discover_build_script(ctx, module, index) returns the `buildScript` part of
one module: DSL, plugins with versions, module type and the literal Android
namespace and SDK levels.

Build scripts are read as text. Comments are blanked and only literal forms
are used; anything computed is reported as unknown, never guessed.
Convention plugins, unresolved catalog aliases, Kotlin Multiplatform and
custom catalogs become findings on ctx.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import re
import tomllib

import discovery_core as core

CATALOG = "gradle/libs.versions.toml"
MAX_VALUE = 200
CONTROL = re.compile(r"[\x00-\x1f\x7f]")

ANDROID_TYPES = (
    ("com.android.application", "android-application"),
    ("com.android.library", "android-library"),
    ("com.android.dynamic-feature", "android-dynamic-feature"),
    ("com.android.test", "android-test"),
)
OTHER_TYPES = (
    ("org.jetbrains.kotlin.multiplatform", "kotlin-multiplatform"),
    ("com.android.kotlin.multiplatform.library", "kotlin-multiplatform"),
    ("org.jetbrains.kotlin.jvm", "kotlin-jvm"),
    ("java-library", "java-library"),
    ("java", "java"),
)
MULTIPLATFORM = ("org.jetbrains.kotlin.multiplatform",
                 "com.android.kotlin.multiplatform.library")
RECOGNISED_PREFIXES = ("com.android.", "org.jetbrains.kotlin.", "com.google.", "androidx.",
                       "app.cash.", "io.realm.", "io.objectbox", "com.apollographql.")
RECOGNISED_IDS = {"kotlin-android", "kotlin-kapt", "kotlin-parcelize", "kotlin-dsl",
                  "application", "maven-publish"}

STRING = r"""(?:"(?:\\.|[^"\\\n])*"|'(?:\\.|[^'\\\n])*')"""
END = r"[ \t]*(?=;|\n|\}|$)"
SUFFIX = re.compile(
    r"(?:\s*\.?\s*version\s*(?:\(\s*(?P<v1>%s)\s*\)|(?P<v2>%s)|(?P<vx>[^\s)]+)))?"
    r"(?:\s*\.?\s*apply\s*(?:\(\s*(?P<a1>true|false)\s*\)|(?P<a2>true|false)))?" % (STRING, STRING))
DECLARATION = re.compile(
    r"(?<![\w$.])(?:(?P<kind>id|kotlin|alias)\b\s*(?P<paren>\()?"
    r"|`(?P<tick>[A-Za-z0-9_.-]+)`)")
LEGACY = re.compile(
    r"(?<![\w$.])apply\s*(?:\(\s*plugin\s*=\s*(?P<k>[^)\n]*?)\s*\)|plugin\s*:\s*(?P<g>[^\n;]*?)"
    r"[ \t]*(?=;|\n|$))")
ALIAS = re.compile(r"\s*libs\s*\.\s*plugins\s*\.\s*([A-Za-z0-9_]+(?:\s*\.\s*[A-Za-z0-9_]+)*)\s*\)")
ARGUMENT = re.compile(r"\s*(%s)\s*\)" % STRING)
GROOVY_ARGUMENT = re.compile(r"[ \t]*(%s)" % STRING)
SECTION = re.compile(r"^[ \t]*\[")

ANDROID_FIELDS = (
    ("namespace", ("namespace",), "android-namespace"),
    ("compileSdk", ("compileSdkVersion", "compileSdk"), "android-compile-sdk"),
    ("minSdk", ("minSdkVersion", "minSdk"), "android-min-sdk"),
    ("targetSdk", ("targetSdkVersion", "targetSdk"), "android-target-sdk"),
)
NAMESPACE_VALUE = re.compile(r"(?:[ \t]*=(?!=)[ \t]*|[ \t]+)(%s)%s" % (STRING, END))
SDK_VALUE = re.compile(r"(?:[ \t]*=(?!=)[ \t]*|[ \t]+)(\d+)%s|[ \t]*\([ \t]*(\d+)[ \t]*\)%s"
                       % (END, END))


def _usable(value):
    """True for a value that may be copied into the profile."""
    return isinstance(value, str) and 0 < len(value) <= MAX_VALUE and not CONTROL.search(value)


def accessor(alias):
    """The catalog accessor of an alias: "-" and "_" become "."."""
    return alias.replace("-", ".").replace("_", ".")


# Version catalog

def _empty_catalog(status, reason):
    return ({"file": core.observation(status, reason=reason), "libraries": [], "plugins": []},
            {"libraries": {}, "plugins": {}})


def _rich_version(value, versions):
    """A version string from a string, a {ref} table or a rich version table;
    None when the form is not usable."""
    if isinstance(value, str):
        return value if value == "" or _usable(value) else None
    if not isinstance(value, dict):
        return None
    if "ref" in value:
        ref = value["ref"]
        if not isinstance(ref, str):
            return None
        target = versions.get(ref, "") if isinstance(versions, dict) else ""
        if isinstance(target, dict) and "ref" in target:
            return ""
        found = _rich_version(target, {})
        return "" if found is None else found
    for key in ("require", "strictly", "prefer"):
        if key in value:
            return _rich_version(value[key], versions)
    return None


def _library(value, versions):
    """(module, version) of a library entry, or None when it fits no form."""
    if isinstance(value, str):
        parts = value.split(":")
        if len(parts) in (2, 3) and all(_usable(p) for p in parts):
            return ":".join(parts[:2]), parts[2] if len(parts) == 3 else ""
        return None
    if not isinstance(value, dict):
        return None
    if "module" in value:
        module = value["module"]
        if not isinstance(module, str) or len(module.split(":")) != 2 or not all(
                _usable(p) for p in module.split(":")):
            return None
    elif _usable(value.get("group")) and _usable(value.get("name")):
        if ":" in value["group"] + value["name"]:
            return None
        module = "%s:%s" % (value["group"], value["name"])
    else:
        return None
    version = _rich_version(value.get("version", ""), versions)
    return None if version is None else (module, version)


def _plugin(value, versions):
    """(id, version) of a plugin entry, or None when it fits no form."""
    if isinstance(value, str):
        plugin_id, colon, version = value.partition(":")
        if colon and _usable(plugin_id) and _usable(version):
            return plugin_id, version
        return None
    if not isinstance(value, dict) or not _usable(value.get("id")):
        return None
    version = _rich_version(value.get("version", ""), versions)
    return None if version is None else (value["id"], version)


def _alias_lines(text, section):
    """{alias key: first line} of the keys directly below [section]."""
    lines = text.split("\n")
    found = {}
    inside = False
    header = re.compile(r"^[ \t]*\[[ \t]*%s[ \t]*\][ \t]*(?:#.*)?$" % re.escape(section))
    key = re.compile(r"""^[ \t]*(?:([A-Za-z0-9_-]+)|"([^"\\]*)"|'([^']*)')[ \t]*=""")
    for number, line in enumerate(lines, 1):
        if header.match(line):
            inside = True
            continue
        if inside and SECTION.match(line):
            inside = False
        if inside:
            match = key.match(line)
            if match:
                name = next(g for g in match.groups() if g is not None)
                found.setdefault(name, number)
    return found


def _entries(ctx, path, text, data, section, reader, rule, fields):
    table = data.get(section, {})
    if not isinstance(table, dict):
        return []
    versions = data.get("versions", {})
    lines = _alias_lines(text, section)
    items = []
    for alias in sorted(table):
        if not _usable(alias):
            continue
        read = reader(table[alias], versions)
        if read is None:
            continue
        proof = [core.evidence(path, lines.get(alias, 0), rule)]
        items.append(dict(zip(("alias",) + fields + ("evidence",), (alias,) + read + (proof,))))
    if len(items) > core.MAX_ITEMS:
        ctx.note_limit(path, "The version catalog lists more than %d %s; only the first %d by "
                       "alias are listed." % (core.MAX_ITEMS, section, core.MAX_ITEMS))
    return items


def _custom_catalogs(ctx, workspace):
    """A versionCatalogs block in the settings file is reported, not read."""
    settings = workspace["settingsFile"]
    if settings["status"] != "detected":
        return
    text, _ = ctx.read_text(settings["value"], core.MAX_SCRIPT_BYTES)
    if text is None:
        return
    stripped = core.strip_comments(text)
    for opening, _ in core.find_blocks(stripped, "versionCatalogs"):
        ctx.add_finding("custom-version-catalog", "warning", settings["value"],
                        core.line_of(stripped, opening),
                        "The settings file declares version catalogs; only the default "
                        "catalog gradle/libs.versions.toml is read.")


def discover_version_catalog(ctx, workspace):
    """(versionCatalog, index) for the Gradle root found by discover_workspace."""
    if workspace["gradleRoot"]["status"] != "detected":
        return _empty_catalog("unknown", "no-gradle-root")
    _custom_catalogs(ctx, workspace)
    path = core.join(workspace["gradleRoot"]["value"], CATALOG)
    text, reason = ctx.read_text(path, core.MAX_SCRIPT_BYTES)
    if reason == "file-missing":
        return _empty_catalog("not-detected", "not-present")
    if text is None:
        return _empty_catalog("unknown", reason)
    try:
        data = tomllib.loads(text)
    except tomllib.TOMLDecodeError:
        ctx.add_finding("version-catalog-parse-error", "warning", path, 0,
                        "The version catalog is not valid TOML and was not used.")
        return _empty_catalog("unknown", "parse-error")
    libraries = _entries(ctx, path, text, data, "libraries", _library, "catalog-library",
                         ("module", "version"))
    plugins = _entries(ctx, path, text, data, "plugins", _plugin, "catalog-plugin",
                       ("id", "version"))
    index = {"libraries": {accessor(e["alias"]): e for e in libraries},
             "plugins": {accessor(e["alias"]): e for e in plugins}}
    catalog = {
        "file": core.observation("detected", path, evidence=[
            core.evidence(path, 0, "default-version-catalog")]),
        "libraries": libraries[:core.MAX_ITEMS],
        "plugins": plugins[:core.MAX_ITEMS],
    }
    return catalog, index


# Build script

class _Script:
    """The declarations of one build script."""

    def __init__(self, ctx, path, text, index):
        self.ctx = ctx
        self.path = path
        self.text = core.strip_comments(text)
        self.masked = core.mask_strings(self.text)
        self.index = index
        self.declared = {}
        self.versions = {}
        self.unresolved = False
        self.not_literal = False

    def line(self, offset):
        return core.line_of(self.text, offset)

    def in_code(self, offset):
        return self.masked[offset] == self.text[offset] and not self.text[offset].isspace()

    def add(self, plugin_id, version, applied, offset, rule):
        if not _usable(plugin_id):
            self.not_literal = True
            return
        entry = self.declared.setdefault(plugin_id, {"id": plugin_id, "version": "",
                                                     "applied": False, "evidence": []})
        proof = core.evidence(self.path, self.line(offset), rule)
        if version:
            self.versions.setdefault(plugin_id, {}).setdefault(version, []).append(proof)
            entry["version"] = entry["version"] or version
        entry["applied"] = entry["applied"] or applied
        entry["evidence"].append(proof)

    def suffix(self, end):
        """(version, applied, end) of the optional version and apply parts."""
        match = SUFFIX.match(self.text, end)
        version = ""
        literal = match.group("v1") or match.group("v2")
        if literal is not None:
            version = core.string_literal(literal) or ""
        if not _usable(version):
            version = ""
        applied = (match.group("a1") or match.group("a2")) != "false"
        return version, applied, match.end()

    def plugins_block(self, opening, close):
        position = opening + 1
        while True:
            match = DECLARATION.search(self.text, position, close)
            if match is None:
                return
            position = match.end()
            if not self.in_code(match.start()):
                continue
            if match.group("tick"):
                version, applied, position = self.suffix(match.end())
                self.add(match.group("tick"), version, applied, match.start(), "plugin-id")
                continue
            kind = match.group("kind")
            if kind == "alias":
                self.alias(match, close)
                continue
            argument = (ARGUMENT.match(self.text, match.end()) if match.group("paren")
                        else GROOVY_ARGUMENT.match(self.text, match.end())
                        if kind == "id" else None)
            literal = core.string_literal(argument.group(1)) if argument else None
            if literal is None:
                self.not_literal = True
                continue
            version, applied, position = self.suffix(argument.end())
            if kind == "kotlin":
                self.add("org.jetbrains.kotlin." + literal, version, applied, match.start(),
                         "plugin-kotlin-shorthand")
            else:
                self.add(literal, version, applied, match.start(), "plugin-id")

    def alias(self, match, close):
        found = ALIAS.match(self.text, match.end()) if match.group("paren") else None
        if found is None:
            self.not_literal = True
            return
        name = re.sub(r"\s+", "", found.group(1))
        entry = self.index["plugins"].get(name)
        if entry is None:
            self.unresolved = True
            self.ctx.add_finding("unresolved-catalog-alias", "warning", self.path,
                                 self.line(match.start()),
                                 "The plugin alias libs.plugins.%s has no entry in the "
                                 "version catalog." % name)
            return
        _, applied, _ = self.suffix(found.end())
        self.add(entry["id"], entry["version"], applied, match.start(), "plugin-catalog-alias")

    def legacy(self):
        for match in LEGACY.finditer(self.text):
            if not self.in_code(match.start()):
                continue
            literal = core.string_literal(match.group("k") if match.group("k") is not None
                                          else match.group("g"))
            if literal is None:
                self.not_literal = True
            else:
                self.add(literal, "", True, match.start(), "plugin-legacy-apply")

    def plugins(self):
        for opening, close in core.find_blocks(self.text, "plugins"):
            self.plugins_block(opening, close)
        self.legacy()
        found = []
        for plugin_id in sorted(self.declared):
            entry = self.declared[plugin_id]
            if len(self.versions.get(plugin_id, {})) > 1:
                entry = dict(entry, version=self.conflict(plugin_id))
            found.append(dict(entry, evidence=core.evidence_list(entry["evidence"])))
        if len(found) > core.MAX_ITEMS:
            self.ctx.note_limit(self.path, "More than %d plugins are declared; only the first "
                                "%d by id are listed." % (core.MAX_ITEMS, core.MAX_ITEMS))
        return found[:core.MAX_ITEMS]

    def conflict(self, plugin_id):
        """Record that a plugin is declared with different versions: a finding,
        and one declaration per version on ctx.plugin_version_conflicts for the
        environment. No version is chosen, so the entry's version is empty."""
        versions = self.versions[plugin_id]
        first = min(e["line"] for items in versions.values() for e in items)
        self.ctx.add_finding("conflicting-plugin-versions", "warning", self.path, first,
                             "The plugin %s is declared with different versions; none "
                             "was chosen." % plugin_id)
        for version in sorted(versions):
            self.ctx.plugin_version_conflicts.append(
                (plugin_id, version, core.evidence_list(versions[version])))
        return ""

    def android_values(self):
        """{field: [(value or None, offset)]}, or None without an android block."""
        blocks = core.find_blocks(self.text, "android")
        if not blocks:
            return None
        values = {field: {} for field, _, _ in ANDROID_FIELDS}
        for opening, close in blocks:
            for field, names, _ in ANDROID_FIELDS:
                pattern = re.compile(r"(?:^|(?<=[{;]))[ \t]*(%s)\b" % "|".join(names), re.M)
                for match in pattern.finditer(self.text, opening + 1, close):
                    start = match.start(1)
                    if not self.in_code(start):
                        continue
                    values[field][start] = self.android_value(field, match.end(1))
        return {field: sorted((offset, value) for offset, value in found.items())
                for field, found in values.items()}

    def android_value(self, field, end):
        if field == "namespace":
            match = NAMESPACE_VALUE.match(self.text, end)
            value = core.string_literal(match.group(1)) if match else None
        else:
            match = SDK_VALUE.match(self.text, end)
            value = (match.group(1) or match.group(2)) if match else None
        return value if value is not None and _usable(value) else None


def _android_observation(script, found, rule):
    if not found:
        return core.observation("not-detected", reason="not-declared")
    proof = [core.evidence(script.path, script.line(offset), rule) for offset, _ in found]
    values = {value for _, value in found}
    if None in values:
        return core.observation("unknown", reason="not-literal", evidence=proof)
    if len(values) > 1:
        return core.observation("unknown", reason="ambiguous", evidence=proof)
    return core.observation("detected", values.pop(), evidence=proof)


def _recognised(plugin_id):
    return (plugin_id in RECOGNISED_IDS or plugin_id.startswith(RECOGNISED_PREFIXES)
            or plugin_id in dict(ANDROID_TYPES + OTHER_TYPES))


def _type(ctx, script, plugins):
    applied = {p["id"]: p for p in plugins if p["applied"]}
    for plugin_id in MULTIPLATFORM:
        if plugin_id in applied:
            ctx.add_finding("kotlin-multiplatform", "unsupported", script.path,
                            applied[plugin_id]["evidence"][0]["line"],
                            "A Kotlin Multiplatform plugin is applied; multiplatform modules "
                            "are not supported.")
    android = [(p, t) for p, t in ANDROID_TYPES if p in applied]
    if len(android) > 1:
        return core.observation("unknown", reason="ambiguous", evidence=[
            e for p, _ in android for e in applied[p]["evidence"]])
    for plugin_id, value in android + [(p, t) for p, t in OTHER_TYPES if p in applied]:
        return core.observation("detected", value, evidence=applied[plugin_id]["evidence"])
    unknown = [p for p in applied.values() if not _recognised(p["id"])]
    if unknown:
        for plugin in unknown:
            ctx.add_finding("convention-plugin", "info", script.path,
                            plugin["evidence"][0]["line"],
                            "The plugin %s is not recognised; build logic may live in a "
                            "convention plugin." % plugin["id"])
        return core.observation("unknown", reason="convention-plugin",
                                evidence=[e for p in unknown for e in p["evidence"]])
    if script.unresolved:
        return core.observation("unknown", reason="unresolved-alias")
    if script.not_literal:
        return core.observation("unknown", reason="not-literal")
    return core.observation("not-detected", reason="no-type-plugin")


def _all_fields(status, reason):
    value = core.observation(status, reason=reason)
    return {"dsl": value, "type": value, "plugins": [], "namespace": value,
            "compileSdk": value, "minSdk": value, "targetSdk": value}


def _explicit_without_build_file(ctx, module):
    return any(f["code"] == "build-file-missing" and f["path"] == module["directory"]
               for f in ctx.findings)


def discover_build_script(ctx, module, index):
    """The `buildScript` object of one module from discover_settings.

    index is the second value of discover_version_catalog.
    """
    build_file = module["buildFile"]
    if build_file["status"] != "detected":
        if build_file["status"] == "not-detected" and _explicit_without_build_file(ctx, module):
            return _all_fields("unknown", "file-missing")
        return _all_fields(build_file["status"], build_file["reason"])
    path = build_file["value"]
    text, reason = ctx.read_text(path, core.MAX_SCRIPT_BYTES)
    if text is None:
        return _all_fields("unknown", reason)
    kotlin = path.endswith(".kts")
    dsl = core.observation("detected", "kotlin" if kotlin else "groovy", evidence=[
        core.evidence(path, 0, "kotlin-dsl-file" if kotlin else "groovy-dsl-file")])
    script = _Script(ctx, path, text, index)
    plugins = script.plugins()
    result = {"dsl": dsl, "type": _type(ctx, script, plugins), "plugins": plugins}
    values = script.android_values()
    for field, _, rule in ANDROID_FIELDS:
        if values is None:
            result[field] = core.observation("not-detected", reason="no-android-block")
        else:
            result[field] = _android_observation(script, values[field], rule)
    return result
