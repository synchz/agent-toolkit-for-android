#!/usr/bin/env python3
"""Static project discovery: print one project profile for an Android project.

Usage:
    python scripts/inspect_project.py --root PATH [--format text|json]
    python scripts/aat.py inspect --root PATH [--format text|json]

inspect(root) runs every discovery step in order and returns one document
shaped as schemas/project-profile.v1.schema.json. render(profile, fmt) gives
the JSON document (sorted keys, ASCII) or a short text summary. Both entry
points print the same bytes. The output holds no absolute path, time stamp or
host information, and the same tree gives the same output.

Exit codes:
    0  a profile was printed, whatever its support status
    2  invalid usage, or a root that is missing, not a directory or unreadable
    3  internal error

Static only: this module starts no process, evaluates no text, reads no
environment variable, opens no network connection and writes no file.
Standard library only.
"""

import argparse
import json
import os
import re
import stat
import sys

sys.dont_write_bytecode = True  # nothing is written, not even a bytecode cache

import discovery_build  # noqa: E402
import discovery_core as core  # noqa: E402
import discovery_environment  # noqa: E402
import discovery_indicators  # noqa: E402
import discovery_modules  # noqa: E402
import discovery_sources  # noqa: E402
import discovery_test_sources  # noqa: E402
import discovery_workspace  # noqa: E402
import stdio_guard  # noqa: E402

FORMATS = ("text", "json")
PROG = "inspect_project"


def inspect(root):
    """The project profile of the directory root."""
    with core.Context(root) as ctx:
        return _inspect(ctx)


def _inspect(ctx):
    workspace = discovery_workspace.discover_workspace(ctx)
    settings, modules = discovery_modules.discover_settings(ctx, workspace)
    catalog, index = discovery_build.discover_version_catalog(ctx, workspace)
    scripts = [discovery_build.discover_build_script(ctx, module, index) for module in modules]
    declarations = [(p["id"], p["version"], p["evidence"]) for p in catalog["plugins"]]
    for module, script in zip(modules, scripts):
        others = [m["directory"] for m in modules if m is not module]
        module["buildScript"] = script
        module["sources"] = discovery_sources.discover_sources(
            ctx, module, others, script["plugins"])
        module["indicators"] = discovery_indicators.discover_indicators(
            ctx, module, others, index, script)
        module["testSourceSets"] = discovery_test_sources.discover_test_source_sets(
            ctx, module, others)
        declarations += [(p["id"], p["version"], p["evidence"]) for p in script["plugins"]]
    declarations += ctx.plugin_version_conflicts
    environment = discovery_environment.discover_environment(ctx, workspace, declarations)
    support = discovery_environment.summarize_support(
        ctx.findings, settings, environment, modules)
    return {
        "schemaVersion": core.SCHEMA_VERSION,
        "tool": core.TOOL,
        "discovery": {"mode": "static", "buildScriptsExecuted": False,
                      "filesRead": ctx.files_read, "limitReached": ctx.limit_reached},
        "support": support,
        "workspace": workspace,
        "settings": settings,
        "versionCatalog": catalog,
        "environment": environment,
        "modules": sorted(modules, key=lambda m: m["path"]),
        "findings": core.sorted_findings(ctx.findings),
    }


def _plain(text):
    """text as printable ASCII; anything else is escaped."""
    text = text.encode("ascii", "backslashreplace").decode("ascii")
    return re.sub(r"[\x00-\x1f\x7f]", lambda m: "\\x%02x" % ord(m.group()), text)


def _shown(observation):
    if observation["status"] == "detected":
        return observation["value"] or "detected"
    return "%s (%s)" % (observation["status"], observation["reason"])


def render_text(profile):
    """A short summary of a profile; the wording is not a contract."""
    support = profile["support"]
    lines = ["support: %s%s" % (support["status"], " (%s)" % ", ".join(support["reasons"])
                                 if support["reasons"] else ""),
             "gradle root: %s" % _shown(profile["workspace"]["gradleRoot"]),
             "modules: %d" % len(profile["modules"])]
    for module in profile["modules"]:
        script = module["buildScript"]
        label = module["path"]
        if label == discovery_modules.ROOT_PATH:
            label += " (root project)"
        lines.append("module %s type %s dsl %s" % (
            label, _shown(script["type"]), _shown(script["dsl"])))
    for name in discovery_environment.ENVIRONMENT_FIELDS:
        entry = profile["environment"][name]
        lines.append("%s: %s, support %s" % (name, _shown(entry), entry["support"]))
    for item in profile["findings"]:
        lines.append("finding %s %s at %s:%d: %s" % (
            item["severity"], item["code"], item["path"], item["line"], item["message"]))
    return "\n".join(_plain(line) for line in lines)


def render(profile, fmt):
    """The output of one profile in fmt, without the final line break."""
    if fmt == "json":
        return json.dumps(profile, indent=2, sort_keys=True, ensure_ascii=True)
    return render_text(profile)


def root_problem(root):
    """Why root is not a readable directory, or None. Links are followed."""
    try:
        if not stat.S_ISDIR(os.stat(root).st_mode):
            return "root is not a directory"
        with os.scandir(root) as entries:
            next(entries, None)
    except FileNotFoundError:
        return "root does not exist"
    except NotADirectoryError:
        return "root is not a directory"
    except (OSError, ValueError):
        return "root cannot be read"
    return None


def _usage_message(message):
    """Fixed text for an argparse error; a raw argument may be a private path."""
    if message.startswith("the following arguments are required: "):
        return message
    if re.fullmatch(r"argument --[a-z]+: expected one argument", message):
        return message
    if message.startswith("argument --format: invalid choice"):
        return "invalid --format value (choose from %s)" % ", ".join(FORMATS)
    if message.startswith("unrecognized arguments"):
        return "unknown option or argument"
    return "invalid usage"


class _Parser(argparse.ArgumentParser):
    def __init__(self, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(**kwargs)
        self.color = False  # Python 3.14 colours help by default

    def error(self, message):
        self.exit(2, "%s: usage error: %s (see --help)\n" % (PROG, _usage_message(message)))


def build_parser():
    parser = _Parser(prog=PROG, description="Inspect an Android project statically and "
                     "print one project profile. Nothing is run or written.")
    parser.add_argument("--root", required=True, metavar="PATH",
                        help="project directory to inspect")
    parser.add_argument("--format", choices=FORMATS, default="text",
                        help="output format (default: text)")
    return parser


def _run(argv):
    args = build_parser().parse_args(argv)
    problem = root_problem(args.root)
    if problem is not None:
        print("%s: %s" % (PROG, problem), file=sys.stderr)
        return 2
    print(render(inspect(args.root), args.format))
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
