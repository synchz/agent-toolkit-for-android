"""Android Studio External Tools and terminal presets for the toolkit (DX-06).

`aat studio-config --root PATH [--format text|json|xml]` prints presets for
the deterministic toolkit commands `inspect`, `doctor`, `verify`, `gate` and
`security-audit`: an External Tools file that Android Studio can import, and
the same commands for the Android Studio terminal.

The generator is read-only. It writes no file, never touches an IDE
configuration directory or the project, opens no network connection and
starts no process. The only thing it learns about the project is whether a
Gradle settings file exists at its root. No absolute path appears in the
output: the project is the IDE macro `$ProjectFileDir$` (or `.` in the
terminal), and the toolkit is the path variable `$AAT_TOOLKIT$` (or the
environment variable `AAT_TOOLKIT` in the terminal), which the user defines
once. Only the standard library is used.
"""

from __future__ import annotations

import json
import os
import xml.etree.ElementTree as ET

FORMATS = ("text", "json", "xml")
TOOL_SET = "Agent Toolkit for Android"
TOOLKIT_VARIABLE = "AAT_TOOLKIT"
PROJECT_MACRO = "$ProjectFileDir$"
PROMPT_MACRO = "$Prompt$"
PROGRAM = "python3"
EVIDENCE = "build/aat-evidence.json"
VERIFY_TASK = ":app:testDebugUnitTest"
VERIFY_CRITERION = "unit-tests"
SETTINGS_FILES = ("settings.gradle.kts", "settings.gradle")

# id, menu name, description, then the arguments after `aat.py`. "{project}"
# is the project directory, "{toolkit}" the toolkit root, "{revision}" the
# commit to check and "{evidence}" the evidence file.
PRESETS = (
    ("inspect", "aat inspect",
     "Print a static profile of the project; never runs Gradle",
     ("inspect", "--root", "{project}")),
    ("doctor", "aat doctor",
     "Report prerequisites and tool versions without changing anything",
     ("doctor", "--root", "{project}", "--tools")),
    ("verify", "aat verify",
     "Run one allowed Gradle task and write sealed evidence to " + EVIDENCE,
     ("verify", "--root", "{project}", "--gradle-task", VERIFY_TASK,
      "--criterion", VERIFY_CRITERION, "--revision", "{revision}",
      "--out", "{evidence}")),
    ("gate", "aat gate",
     "Accept or reject the evidence in " + EVIDENCE + " for a revision",
     ("gate", "--root", "{project}", "--evidence", "{evidence}",
      "--revision", "{revision}")),
    ("security-audit", "aat security-audit",
     "Check the toolkit's permission manifest, SBOM, secrets and read-only defaults",
     ("security-audit", "--root", "{toolkit}")),
)

IDE_VALUES = {
    "project": PROJECT_MACRO,
    "toolkit": "$%s$" % TOOLKIT_VARIABLE,
    "revision": PROMPT_MACRO,
    "evidence": PROJECT_MACRO + "/" + EVIDENCE,
}
TERMINAL_VALUES = {
    "project": ".",
    "toolkit": "$%s" % TOOLKIT_VARIABLE,
    "revision": "$(git rev-parse HEAD)",
    "evidence": EVIDENCE,
}


def _quote(value):
    """One argument for the IDE or a POSIX shell. A value with a macro, an
    expansion or a space is double-quoted, so the shell still expands it;
    no value here holds a double quote or a backslash."""
    return '"%s"' % value if ("$" in value or " " in value) else value


def _fill(arguments, values):
    return [a.format(**values) for a in arguments]


def _ide_script():
    return "$%s$/scripts/aat.py" % TOOLKIT_VARIABLE


def _terminal_script():
    return "$%s/scripts/aat.py" % TOOLKIT_VARIABLE


def presets():
    """The presets as plain data, in a fixed order."""
    found = []
    for preset_id, name, description, arguments in PRESETS:
        ide = [_ide_script()] + _fill(arguments, IDE_VALUES)
        shell = [_terminal_script()] + _fill(arguments, TERMINAL_VALUES)
        found.append({
            "id": preset_id,
            "name": name,
            "description": description,
            "program": PROGRAM,
            "parameters": " ".join(_quote(a) for a in ide),
            "workingDirectory": PROJECT_MACRO,
            "terminal": " ".join([PROGRAM] + [_quote(a) for a in shell]),
        })
    return found


def android_project(root):
    """Whether root holds a Gradle settings file. Only names are checked."""
    return any(os.path.isfile(os.path.join(root, name)) for name in SETTINGS_FILES)


def external_tools_xml(items=None):
    """The External Tools file, built with ElementTree so it is well-formed."""
    tool_set = ET.Element("toolSet", {"name": TOOL_SET})
    for preset in items if items is not None else presets():
        tool = ET.SubElement(tool_set, "tool", {
            "name": preset["name"],
            "description": preset["description"],
            "showInMainMenu": "true",
            "showInEditor": "false",
            "showInProject": "true",
            "showInSearchPopup": "true",
            "disabled": "false",
            "useConsole": "true",
            "showConsoleOnStdOut": "false",
            "showConsoleOnStdErr": "false",
            "synchronizeAfterRun": "true",
        })
        execute = ET.SubElement(tool, "exec")
        for option, value in (("COMMAND", preset["program"]),
                              ("PARAMETERS", preset["parameters"]),
                              ("WORKING_DIRECTORY", preset["workingDirectory"])):
            ET.SubElement(execute, "option", {"name": option, "value": value})
    ET.indent(tool_set, space="  ")
    return ET.tostring(tool_set, encoding="unicode") + "\n"


def build(root):
    """The whole document for root. Nothing is written."""
    items = presets()
    return {
        "toolSet": TOOL_SET,
        "toolkitVariable": TOOLKIT_VARIABLE,
        "androidProject": android_project(root),
        "presets": items,
        "externalToolsXml": external_tools_xml(items),
    }


def render_text(document):
    lines = ["studio-config %s" % document["toolSet"],
             "android project %s" % ("yes" if document["androidProject"] else
                                     "no (no settings.gradle or settings.gradle.kts at the root)"),
             "toolkit variable %s (define it once: a path variable in Android Studio, "
             "an environment variable in the terminal)" % document["toolkitVariable"],
             ""]
    for preset in document["presets"]:
        lines += ["%s: %s" % (preset["name"], preset["description"]),
                  "  terminal: %s" % preset["terminal"],
                  "  external tool program: %s" % preset["program"],
                  "  external tool arguments: %s" % preset["parameters"],
                  "  external tool working directory: %s" % preset["workingDirectory"],
                  ""]
    lines.append("import: run with --format xml and save the output as "
                 "tools/%s.xml in the Android Studio configuration directory; "
                 "see docs/android-studio.md" % document["toolSet"])
    return lines


def render(document, fmt):
    """The output text for one format."""
    if fmt == "xml":
        return document["externalToolsXml"].rstrip("\n")
    if fmt == "json":
        body = dict(document, schemaVersion=1, tool="aat studio-config", ok=True)
        return json.dumps(body, indent=2, sort_keys=True, ensure_ascii=True)
    return "\n".join(render_text(document))
