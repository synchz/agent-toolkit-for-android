"""Environment reporting and the support summary for static project discovery.

discover_environment(ctx, workspace, declarations) returns the `environment`
part of a project profile: the Gradle version from the wrapper distribution
URL, and the Android Gradle Plugin and Kotlin versions from the plugin
declarations passed in, each an environment entry with evidence or an
explicit reason, and a support level from SUPPORT_TABLE.

summarize_support(findings, settings, environment, modules) returns the
`support` part: supported, partial or unsupported, with sorted unique reason
codes.

Only the wrapper properties file is read. No host information is reported and
no local configuration file (gradle.properties, local.properties) is opened.

Static only: this module starts no process, evaluates no text, reads no
environment variable and opens no network connection. Standard library only.
"""

import re

import discovery_core as core

ANDROID_GRADLE_PLUGIN_IDS = (
    "com.android.application",
    "com.android.library",
    "com.android.dynamic-feature",
    "com.android.test",
    "com.android.kotlin.multiplatform.library",
)
KOTLIN_ID_PREFIX = "org.jetbrains.kotlin."

# Support table, version 1. For each entry: (lowest supported major.minor,
# lowest unverified major.minor). Below the first is unsupported; from the
# second on is unverified (newer than the versions the rules target).
SUPPORT_TABLE = {
    "gradle": ((8, 0), (9, 0)),
    "androidGradlePlugin": ((8, 0), (9, 0)),
    "kotlin": ((1, 9), (3, 0)),
}

WORKSPACE_CODES = ("no-gradle-project", "unsupported-build-system",
                   "multiple-gradle-roots", "conflicting-settings-files")
TYPE_UNKNOWN_REASONS = ("unresolved-alias", "not-literal", "ambiguous")
ENVIRONMENT_FIELDS = ("gradle", "androidGradlePlugin", "kotlin")
ENVIRONMENT_REASONS = {
    "unsupported": "environment-unsupported",
    "unverified": "environment-unverified",
    "unknown": "environment-unknown",
}

MAX_VALUE_LENGTH = 200
# Version grammar. A fixed release is two to four numeric parts. A prerelease
# is a fixed release with a "-" qualifier (rc, beta, snapshot, milestone ...).
# Anything else, such as a dynamic selector ("8.+", "[8.0,9.0)", "latest.release")
# or a malformed text ("8.4invalid"), has no support level.
_RELEASE = re.compile(r"(\d+)\.(\d+)(?:\.\d+){0,2}")
_PRERELEASE = re.compile(r"(\d+)\.(\d+)(?:\.\d+){0,2}-[A-Za-z0-9][A-Za-z0-9.+-]*")
_CONTROL = re.compile(r"[\x00-\x1f\x7f]")
_URL_LINE = re.compile(r"^distributionUrl(?:[ \t\f]*[=:][ \t\f]*|[ \t\f]+)(.*)$")
_ESCAPE = re.compile(r"\\(.)")
_DISTRIBUTION = re.compile(r"^gradle-(.+)-(?:bin|all)\.zip$")


def support_level(entry, value):
    """The support level of a detected value for one entry of SUPPORT_TABLE.

    A fixed release and a prerelease are compared with the table by their
    major and minor numbers. A dynamic selector or a malformed version is
    unknown, never read by its numeric prefix.
    """
    match = _RELEASE.fullmatch(value) or _PRERELEASE.fullmatch(value)
    if not match:
        return "unknown"
    version = (int(match.group(1)), int(match.group(2)))
    lowest, unverified = SUPPORT_TABLE[entry]
    if version < lowest:
        return "unsupported"
    if version >= unverified:
        return "unverified"
    return "supported"


def _entry(name, status, value="", reason="", evidence=()):
    item = core.observation(status, value, reason, evidence)
    item["support"] = support_level(name, value) if status == "detected" else "unknown"
    return item


def _usable(value):
    """True for a value that may be copied into the profile (contract 4.4)."""
    return bool(value) and len(value) <= MAX_VALUE_LENGTH and not _CONTROL.search(value)


def _url_version(raw):
    """The Gradle version in a distributionUrl property value, or None."""
    if re.search(r"(?<!\\)(?:\\\\)*\\$", raw):
        return None
    if any(m.group(1) not in ":=\\ #!" for m in _ESCAPE.finditer(raw)):
        return None
    url = _ESCAPE.sub(lambda m: m.group(1), raw).strip()
    match = _DISTRIBUTION.match(url.rsplit("/", 1)[-1])
    if not match or not _usable(match.group(1)):
        return None
    return match.group(1)


def _gradle(ctx, wrapper):
    if wrapper["status"] == "not-detected":
        return _entry("gradle", "unknown", reason="file-missing")
    if wrapper["status"] != "detected":
        return _entry("gradle", "unknown", reason=wrapper["reason"])
    path = wrapper["value"]
    text, reason = ctx.read_text(path, core.MAX_SCRIPT_BYTES)
    if text is None:
        return _entry("gradle", "unknown", reason=reason)
    found = None
    for number, line in enumerate(text.split("\n"), 1):
        match = _URL_LINE.match(line.lstrip(" \t\f"))
        if match:
            found = (number, match.group(1))
    if found is None:
        return _entry("gradle", "unknown", reason="not-literal")
    version = _url_version(found[1])
    if version is None:
        return _entry("gradle", "unknown", reason="not-literal",
                      evidence=[core.evidence(path, found[0], "wrapper-distribution-url")])
    return _entry("gradle", "detected", version,
                  evidence=[core.evidence(path, found[0], "wrapper-distribution-url")])


def _declared(name, declarations, matches):
    """Entry from the declarations whose id matches; empty versions ignored."""
    proof = {}
    for plugin_id, version, evidence_list in declarations:
        if matches(plugin_id) and version:
            proof.setdefault(version, []).extend(
                core.evidence(e["path"], e["line"], e["rule"]) for e in evidence_list)
    if not proof:
        return _entry(name, "unknown", reason="no-declaration-found")
    if len(proof) > 1:
        return _entry(name, "unknown", reason="ambiguous",
                      evidence=[e for items in proof.values() for e in items])
    (version, items), = proof.items()
    if not _usable(version):
        return _entry(name, "unknown", reason="not-literal", evidence=items)
    return _entry(name, "detected", version, evidence=items)


def discover_environment(ctx, workspace, declarations):
    """The `environment` object of the profile.

    declarations is a list of (plugin_id, version, evidence_list) from the
    version catalog plugins and every module's build script plugins.
    """
    if workspace["gradleRoot"]["status"] != "detected":
        return {name: _entry(name, "unknown", reason="no-gradle-root")
                for name in ENVIRONMENT_FIELDS}
    return {
        "gradle": _gradle(ctx, workspace["wrapper"]),
        "androidGradlePlugin": _declared("androidGradlePlugin", declarations,
                                         lambda i: i in ANDROID_GRADLE_PLUGIN_IDS),
        "kotlin": _declared("kotlin", declarations,
                            lambda i: i.startswith(KOTLIN_ID_PREFIX)),
    }


def _coverage_reasons(findings, modules):
    """Reason codes for conditions that stop static discovery from covering
    the project: build logic in plugins or aliases that cannot be resolved,
    a limit that cut a search and a directory that could not be listed. An
    ordinary absence, such as a module with no test source set, is not one."""
    reasons = set()
    for module in modules:
        script_type = module["buildScript"]["type"]
        if script_type["status"] != "unknown":
            continue
        if script_type["reason"] == "convention-plugin":
            reasons.add("convention-plugin")
        elif script_type["reason"] in TYPE_UNKNOWN_REASONS:
            reasons.add("module-type-unknown")
    codes = {f["code"] for f in findings}
    if "limit-reached" in codes:
        reasons.add("discovery-limit-reached")
    if codes & {"unreadable-directory", "unreadable-path"}:
        reasons.add("discovery-incomplete")
    return reasons


def summarize_support(findings, settings, environment, modules=()):
    """The `support` object of the profile (contract section 5.2).

    modules is the module list with each `buildScript`; a module whose type
    is unknown because of a convention plugin, an unresolved alias, a plugin
    id that is not a literal or conflicting Android plugins makes the profile
    partial, as does a cut or incomplete search.
    """
    blocking = {f["code"] for f in findings if f["code"] in WORKSPACE_CODES}
    if blocking:
        return {"status": "unsupported", "reasons": sorted(blocking)}
    reasons = {f["code"] for f in findings if f["severity"] == "unsupported"}
    reasons |= _coverage_reasons(findings, modules)
    if settings["moduleInventory"]["status"] == "unknown":
        reasons.add("module-inventory-unknown")
    for name in ENVIRONMENT_FIELDS:
        level = environment[name]["support"]
        if level in ENVIRONMENT_REASONS:
            reasons.add(ENVIRONMENT_REASONS[level])
    return {"status": "partial" if reasons else "supported", "reasons": sorted(reasons)}
