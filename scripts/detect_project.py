#!/usr/bin/env python3
"""Automatic project detection: classify a project and suggest a golden path.

Usage:
    python scripts/detect_project.py --root PATH [--format text|json]
    python scripts/aat.py detect --root PATH [--format text|json]

detect(root) builds on the static project profile of inspect_project.py and
returns one document with:

- archetype: greenfield (no Gradle build), brownfield_single_module,
  brownfield_multi_module, or unsupported (a non-Gradle build, several
  Gradle roots, or a root whose layout could not be read);
- uiStack: compose, xml_views, hybrid or unknown, from the Compose and
  layout resource evidence of every module;
- health: build and setup indicators (wrapper script and JAR, wrapper
  properties, settings file, module and build files, version catalog, SDK
  location hint), each with a severity, and an overall status of healthy,
  degraded, broken or not-applicable;
- recommendation: the matching golden path (greenfield-vibe,
  brownfield-feature, build-recovery, multi-module-architecture or
  project-triage) and the exact aat commands to run next.

Suggested commands use `--root .` and `--project-root .`: they are meant to
be run from the project directory. Placeholders are written in angle
brackets. The output holds no absolute path, time stamp or host information,
and the same tree gives the same output.

Exit codes:
    0  a detection result was printed, whatever the archetype or health
    2  invalid usage, or a root that is missing, not a directory or unreadable
    3  internal error

Static only: this module starts no process, evaluates no text, reads no
environment variable, opens no network connection and writes no file. It
never runs Gradle, the wrapper or any project script. Standard library only.
"""

import json
import os
import re
import stat
import sys

sys.dont_write_bytecode = True  # nothing is written, not even a bytecode cache

import discovery_core as core  # noqa: E402
import inspect_project  # noqa: E402
import stdio_guard  # noqa: E402

SCHEMA_VERSION = 1
TOOL = "aat detect"
FORMATS = ("text", "json")
PROG = "detect_project"

ARCHETYPES = ("greenfield", "brownfield_single_module", "brownfield_multi_module",
              "unsupported")
UI_STACKS = ("compose", "xml_views", "hybrid", "unknown")
HEALTH_STATUSES = ("healthy", "degraded", "broken", "not-applicable")
SEVERITIES = ("error", "warning", "info")
GOLDEN_PATHS = ("greenfield-vibe", "brownfield-feature", "build-recovery",
                "multi-module-architecture", "project-triage")

# Discovery findings that make a build fail or a sync impossible, with the
# health indicator code they become.
FAILING_FINDINGS = {
    "settings-file-missing": "missing-settings",
    "conflicting-settings-files": "broken-settings",
    "module-directory-missing": "module-directory-missing",
    "build-file-missing": "build-file-missing",
    "conflicting-build-files": "conflicting-build-files",
    "unresolved-catalog-alias": "unresolved-catalog-alias",
    "version-catalog-parse-error": "broken-version-catalog",
}
# Discovery findings that are reported as they are, with the severity used.
PASSED_SEVERITY = {"unsupported": "warning", "warning": "warning", "info": "info"}
# Findings that only explain the archetype; they are not health indicators.
ARCHETYPE_FINDINGS = frozenset({"no-gradle-project", "unsupported-build-system",
                                "multiple-gradle-roots"})

WRAPPER_JAR = "gradle/wrapper/gradle-wrapper.jar"
WRAPPER_PROPERTIES = "gradle/wrapper/gradle-wrapper.properties"
LOCAL_PROPERTIES = "local.properties"
MAX_PROPERTIES_BYTES = 64 * 1024
SDK_DIR = re.compile(r"^[ \t]*sdk\.dir[ \t]*[=:]", re.M)

SUMMARIES = {
    "greenfield-vibe": "No Gradle build was found: start a new app with Vibe Mode, "
                       "beginning with a preview that writes nothing.",
    "brownfield-feature": "An existing single-module Gradle project: add a feature as a "
                          "vertical slice in the UI toolkit it already uses.",
    "build-recovery": "The build setup has failing indicators: recover the build before "
                      "changing features.",
    "multi-module-architecture": "An existing multi-module Gradle project: review module "
                                 "boundaries and dependency direction before adding work.",
    "project-triage": "The project could not be classified as a single Gradle build: "
                      "inspect it and decide the layout by hand.",
}


def _join(directory, name):
    return name if directory in ("", ".") else directory + "/" + name


def _examine(ctx, rel):
    """(outcome, stat result) of root/rel through the descriptor-relative,
    no-follow access of discovery_core.Context: "ok" with the result, or
    "link" (rel, or a directory above it, is a symbolic link), "missing" or
    "error" (it could not be examined) with None. No link is followed."""
    try:
        return ctx.lstat(rel)
    except ValueError:
        return "error", None


def _small_text(ctx, rel):
    """(text, "") of a small regular file, or (None, reason) with the reasons
    of discovery_core.Context.read_bytes. No link is followed at any
    component, and the file is opened with O_NOFOLLOW relative to its
    directory's descriptor."""
    try:
        data, reason = ctx.read_bytes(rel, MAX_PROPERTIES_BYTES)
    except (OSError, ValueError):
        return None, "unreadable"
    if data is None:
        return None, reason
    return data.decode("utf-8", "replace"), ""


def _indicator(code, severity, path, message):
    return {"code": code, "severity": severity, "path": path, "message": message}


# Archetype

def _counted_modules(profile):
    """Gradle paths of the declared subprojects that have, or should have, a
    build file. The root project and plain intermediate directories such as
    `:core` without a build file are not counted."""
    return [m["path"] for m in profile["modules"]
            if m["path"] != ":" and m["buildFile"]["status"] != "not-detected"]


def classify_archetype(profile):
    """{"value", "reasons", "gradleRoot", "modules"} of a project profile."""
    codes = {f["code"] for f in profile["findings"]}
    root = profile["workspace"]["gradleRoot"]
    if root["status"] == "detected":
        modules = _counted_modules(profile)
        value = "brownfield_multi_module" if len(modules) >= 2 else "brownfield_single_module"
        count = ("no-subprojects" if not modules else "one-subproject" if len(modules) == 1
                 else "several-subprojects")
        return {"value": value, "reasons": ["gradle-root-detected", count],
                "gradleRoot": root["value"], "modules": sorted(modules)}
    if "no-gradle-project" in codes:
        return {"value": "greenfield", "reasons": ["no-gradle-build"], "gradleRoot": "",
                "modules": []}
    reasons = sorted(codes & ARCHETYPE_FINDINGS) or [root["reason"] or "gradle-root-unknown"]
    return {"value": "unsupported", "reasons": reasons, "gradleRoot": "", "modules": []}


# UI stack

def detect_ui_stack(profile):
    """{"value", "composeModules", "xmlModules", "unknownModules"} of a profile."""
    compose, xml, unknown = [], [], []
    for module in profile["modules"]:
        sources = module["sources"]
        if sources["compose"]["status"] == "detected":
            compose.append(module["path"])
        if sources["xmlLayouts"]["status"] == "detected":
            xml.append(module["path"])
        if "unknown" in (sources["compose"]["status"], sources["xmlLayouts"]["status"]):
            unknown.append(module["path"])
    if compose and xml:
        value = "hybrid"
    elif compose:
        value = "compose"
    elif xml:
        value = "xml_views"
    else:
        value = "unknown"
    return {"value": value, "composeModules": sorted(compose), "xmlModules": sorted(xml),
            "unknownModules": sorted(unknown)}


# Build and setup health

def _wrapper_file(ctx, rel, missing_code, severity, missing_message):
    """(indicators, stat result or None) of one wrapper file. Only a regular
    file is taken as present: a link at rel or above it is reported, never
    followed; a directory, FIFO, socket or device is reported as not regular;
    a path that cannot be examined is reported apart from a missing one. Each
    keeps the severity of the missing-file indicator, except an unexaminable
    path, which is a warning."""
    outcome, info = _examine(ctx, rel)
    if outcome == "missing":
        return [_indicator(missing_code, severity, rel, missing_message)], None
    if outcome == "link":
        return [_indicator(
            "wrapper-file-link", severity, rel,
            "This wrapper file, or a directory above it, is a symbolic link, which was "
            "not followed; replace it with a regular file inside the project.")], None
    if outcome == "error":
        return [_indicator(
            "wrapper-file-unreadable", "warning", rel,
            "This wrapper file could not be examined; check its permissions.")], None
    if not stat.S_ISREG(info.st_mode):
        return [_indicator(
            "wrapper-file-not-regular", severity, rel,
            "This wrapper path is a directory or another non-regular file, such as a "
            "FIFO or socket; replace it with a regular file.")], None
    return [], info


def _wrapper_indicators(ctx, gradle_root, profile):
    found = []
    gradlew = _join(gradle_root, "gradlew")
    items, info = _wrapper_file(
        ctx, gradlew, "missing-gradlew", "error",
        "No gradlew script at the Gradle root; restore the Gradle wrapper before building.")
    found += items
    if info is not None and os.name == "posix" and not info.st_mode & 0o111:
        found.append(_indicator(
            "gradlew-not-executable", "warning", gradlew,
            "gradlew is not executable; run it through sh or restore its executable bit."))
    found += _wrapper_file(
        ctx, _join(gradle_root, "gradlew.bat"), "missing-gradlew-bat", "info",
        "No gradlew.bat; the wrapper cannot be run on Windows.")[0]
    properties = _join(gradle_root, WRAPPER_PROPERTIES)
    items, info = _wrapper_file(
        ctx, properties, "missing-wrapper-properties", "error",
        "No gradle-wrapper.properties; the wrapper does not know which Gradle "
        "distribution to use.")
    found += items
    if info is not None and profile["environment"]["gradle"]["status"] != "detected":
        found.append(_indicator(
            "wrapper-distribution-unknown", "warning", properties,
            "No literal Gradle distribution version was found in gradle-wrapper.properties."))
    found += _wrapper_file(
        ctx, _join(gradle_root, WRAPPER_JAR), "missing-wrapper-jar", "error",
        "No gradle-wrapper.jar; gradlew cannot start without it.")[0]
    return found


def _sdk_indicators(ctx, gradle_root):
    path = _join(gradle_root, LOCAL_PROPERTIES)
    text, reason = _small_text(ctx, path)
    if reason == "file-missing":
        return [_indicator(
            "sdk-location-not-recorded", "info", path,
            "No local.properties; set sdk.dir there or ANDROID_HOME in the "
            "environment before building.")]
    if reason == "symbolic-link":
        return [_indicator(
            "local-properties-link", "info", path,
            "local.properties, or a directory above it, is a symbolic link, which was not "
            "followed; set sdk.dir in a regular local.properties or ANDROID_HOME in the "
            "environment before building.")]
    if text is None:
        return [_indicator(
            "local-properties-unreadable", "info", path,
            "local.properties could not be read as a small regular file; set sdk.dir "
            "there or ANDROID_HOME in the environment before building.")]
    if not SDK_DIR.search(text):
        return [_indicator(
            "sdk-dir-not-set", "info", path,
            "local.properties sets no sdk.dir; set it or ANDROID_HOME before building.")]
    return []


def _environment_indicators(profile):
    found = []
    for name in ("gradle", "androidGradlePlugin", "kotlin"):
        entry = profile["environment"][name]
        if entry["status"] == "detected" and entry["support"] == "unsupported":
            proof = entry["evidence"][0]["path"] if entry["evidence"] else "."
            found.append(_indicator(
                "unsupported-%s-version" % re.sub(r"([A-Z])", r"-\1", name).lower(),
                "warning", proof,
                "%s %s is outside the supported range." % (name, entry["value"])))
    return found


def _finding_indicators(profile):
    found = []
    for finding in profile["findings"]:
        code = finding["code"]
        if code in ARCHETYPE_FINDINGS:
            continue
        if code in FAILING_FINDINGS:
            found.append(_indicator(FAILING_FINDINGS[code], "error", finding["path"],
                                    finding["message"]))
        else:
            found.append(_indicator(code, PASSED_SEVERITY.get(finding["severity"], "info"),
                                    finding["path"], finding["message"]))
    return found


def _unique(indicators):
    seen, kept = set(), []
    for item in indicators:
        key = (item["code"], item["path"], item["message"])
        if key not in seen:
            seen.add(key)
            kept.append(item)
    rank = {severity: index for index, severity in enumerate(SEVERITIES)}
    return sorted(kept, key=lambda i: (rank[i["severity"]], i["code"], i["path"], i["message"]))


def assess_health(ctx, profile, archetype):
    """{"status", "indicators"} of the build and setup, from files only, read
    through the discovery_core.Context ctx of the root."""
    if archetype["value"] == "greenfield":
        return {"status": "not-applicable", "indicators": []}
    if archetype["value"] == "unsupported":
        return {"status": "not-applicable", "indicators": _unique(_finding_indicators(profile))}
    gradle_root = archetype["gradleRoot"]
    indicators = _unique(_wrapper_indicators(ctx, gradle_root, profile)
                         + _finding_indicators(profile)
                         + _environment_indicators(profile)
                         + _sdk_indicators(ctx, gradle_root))
    severities = {i["severity"] for i in indicators}
    status = ("broken" if "error" in severities
              else "degraded" if "warning" in severities else "healthy")
    return {"status": status, "indicators": indicators}


# Recommendation

UI_SKILL = {"compose": "jetpack-compose", "xml_views": "android-ui-engineering",
            "hybrid": "android-ui-engineering"}


def _commands(path, ui_stack):
    if path == "greenfield-vibe":
        return ["aat doctor --root .",
                'aat vibe preview --project-root . --prompt "<product prompt>"',
                'aat vibe start --project-root . --run-dir ../vibe-run '
                '--prompt "<product prompt>"',
                "aat show android-select-architecture"]
    if path == "build-recovery":
        return ["aat inspect --root .",
                "aat workflow-plan W08 --root . --log <failing-build-log>",
                "aat show android-build-resolver",
                "aat show gradle-troubleshooting"]
    if path == "multi-module-architecture":
        return ["aat inspect --root . --format json",
                "aat show modularization",
                "aat show android-architect",
                'aat vibe preview --mode existing --project-root . '
                '--prompt "<feature request>"']
    if path == "brownfield-feature":
        found = ["aat start --root .", "aat show feature-vertical-slice"]
        if ui_stack in UI_SKILL:
            found.append("aat show %s" % UI_SKILL[ui_stack])
        found.append('aat vibe preview --mode existing --project-root . '
                     '--prompt "<feature request>"')
        return found
    return ["aat inspect --root .", "aat show android-inspect-project"]


def recommend(archetype, ui_stack, health):
    """{"goldenPath", "summary", "commands", "followUp"}."""
    follow_up = ""
    if archetype["value"] == "greenfield":
        path = "greenfield-vibe"
    elif archetype["value"] == "unsupported":
        path = "project-triage"
    else:
        steady = ("multi-module-architecture" if archetype["value"] == "brownfield_multi_module"
                  else "brownfield-feature")
        if health["status"] == "broken":
            path, follow_up = "build-recovery", steady
        else:
            path = steady
    return {"goldenPath": path, "summary": SUMMARIES[path],
            "commands": _commands(path, ui_stack["value"]), "followUp": follow_up}


# Entry points

def detect(root):
    """The detection result of the directory root."""
    profile = inspect_project.inspect(root)
    archetype = classify_archetype(profile)
    ui_stack = detect_ui_stack(profile)
    with core.Context(root) as ctx:
        health = assess_health(ctx, profile, archetype)
    return {
        "schemaVersion": SCHEMA_VERSION,
        "tool": TOOL,
        "detection": {"mode": "static", "buildScriptsExecuted": False,
                      "networkCalls": 0},
        "support": profile["support"],
        "archetype": archetype,
        "uiStack": ui_stack,
        "health": health,
        "recommendation": recommend(archetype, ui_stack, health),
    }


def render_text(result):
    """A short summary of a detection result; the wording is not a contract."""
    archetype, ui, health = result["archetype"], result["uiStack"], result["health"]
    advice = result["recommendation"]
    lines = ["archetype: %s (%s)" % (archetype["value"], ", ".join(archetype["reasons"]))]
    if archetype["gradleRoot"]:
        lines.append("gradle root: %s" % archetype["gradleRoot"])
    if archetype["modules"]:
        lines.append("modules: %s" % ", ".join(archetype["modules"]))
    lines.append("ui stack: %s" % ui["value"])
    lines.append("build health: %s" % health["status"])
    for item in health["indicators"]:
        lines.append("  %s %s at %s: %s" % (item["severity"], item["code"], item["path"],
                                            item["message"]))
    lines.append("golden path: %s" % advice["goldenPath"])
    lines.append("  %s" % advice["summary"])
    if advice["followUp"]:
        lines.append("  then: %s" % advice["followUp"])
    lines.append("next commands (run from the project directory):")
    lines += ["  %s" % command for command in advice["commands"]]
    return "\n".join(inspect_project._plain(line) for line in lines)


def render(result, fmt):
    """The output of one result in fmt, without the final line break."""
    if fmt == "json":
        return json.dumps(result, indent=2, sort_keys=True, ensure_ascii=True)
    return render_text(result)


class _Parser(inspect_project._Parser):
    def error(self, message):
        self.exit(2, "%s: usage error: %s (see --help)\n"
                  % (PROG, inspect_project._usage_message(message)))


def build_parser():
    parser = _Parser(
        prog=PROG, description="Detect the archetype, UI stack and build health of a "
        "project statically and suggest a golden path. Nothing is run or written.")
    parser.add_argument("--root", required=True, metavar="PATH",
                        help="project directory to detect")
    parser.add_argument("--format", choices=FORMATS, default="text",
                        help="output format (default: text)")
    return parser


def _run(argv):
    args = build_parser().parse_args(argv)
    problem = inspect_project.root_problem(args.root)
    if problem is not None:
        print("%s: %s" % (PROG, problem), file=sys.stderr)
        return 2
    print(render(detect(args.root), args.format))
    return 0


def main(argv=None):
    try:
        try:
            return _run(argv)
        finally:
            sys.stdout.flush()
    except Exception as exc:  # noqa: BLE001 - the documented failure guard
        # The class name only: the text may hold a path or other private data.
        print("%s: internal error (%s)" % (PROG, exc.__class__.__name__), file=sys.stderr)
        stdio_guard.drop_unwritable_stdout()
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
