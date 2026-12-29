#!/usr/bin/env python3
"""Minimal command line for Agent Toolkit for Android. No Claude session needed.

Usage:
    python scripts/aat.py --version
    python scripts/aat.py validate --root PATH [--format text|json]
    python scripts/aat.py doctor --root PATH [--format text|json]
    python scripts/aat.py inspect --root PATH [--format text|json]
    python scripts/aat.py detect --root PATH [--format text|json]
    python scripts/aat.py init --root PATH [--dry-run] [--format text|json]
    python scripts/aat.py run|status|pause|resume|cancel ...
    python scripts/aat.py verify|gate|work|review|refine|schedule|bindings ...
    python scripts/aat.py evaluate|device-matrix|boundaries ...
    python scripts/aat.py orchestrate|orchestrate-status|orchestrate-pause ...
    python scripts/aat.py orchestrate-resume|orchestrate-cancel|orchestrate-approve ...
    python scripts/aat.py baseline-compare ...
    python scripts/aat.py ui|ui-test|visual-diff --root PATH --input FILE
        [--format text|json]
    python scripts/aat.py inventory [--root PATH] [--format text|json | --json]
        [--pack PACK] [--status STATUS]
    python scripts/aat.py start --root PATH [--format text|json]
    python scripts/aat.py help [TOPIC]
    python scripts/aat.py find [QUERY...] [--kind KIND] [--pack PACK]
        [--platform NAME] [--status STATUS] [--category NAME] [--limit N]
        [--all] [--select NAME]
    python scripts/aat.py show NAME
    python scripts/aat.py agents|skills [QUERY...] [--pack PACK] [--status STATUS]
    python scripts/aat.py discovery-benchmark
    python scripts/aat.py packs list|info|enable|disable|status|validate [PACK]
        --root PATH [--state-dir DIR] [--dry-run]
    python scripts/aat.py perf-record --root PATH (--input FILE | --macrobenchmark FILE)
        --label NAME --out FILE [--device NAME] [--abi ABI] [--variant NAME]
    python scripts/aat.py perf-compare --root PATH --baseline FILE --candidate FILE
        [--thresholds FILE] [--strict-environment] [--fail-on-warn]
    python scripts/aat.py workflow-plan W08|W09|W10|W14 --root PATH [--input FILE]
        [--log FILE] [--state-dir DIR]
    python scripts/aat.py pattern list|route|run [NAME] [--input FILE]
    python scripts/aat.py fast-path --root PATH --request TEXT [--max-files N]
    python scripts/aat.py security-audit [--root PATH] [--write-manifests]
    python scripts/aat.py vibe start|preview|answer|resume|amend|status|export ...
    python scripts/aat.py reliability-drills|eval-scorecard|release-readiness [--root PATH]
    python scripts/aat.py onboarding-benchmark [--root PATH] [--runs N]
    python scripts/aat.py studio-config --root PATH [--format text|json|xml]
    python scripts/aat.py build --root PATH [--task TASK] [--dry-run | --execute]
    python scripts/aat.py feature --root PATH --request TEXT [--dry-run]
    python scripts/aat.py fix --root PATH --request TEXT [--log FILE] [--dry-run]
    python scripts/aat.py check --root PATH

Nothing is installed or fetched. validate, doctor, inspect, detect, inventory and the
discovery commands (start, help, find, show, agents, skills,
discovery-benchmark), the UI commands (ui, ui-test, visual-diff),
perf-compare, workflow-plan, pattern, fast-path, the intent shortcuts
feature, fix and check, build without --execute, and packs
list|info|status|validate write nothing and never run Gradle; build --execute runs one allowed Gradle task
through the verifier; packs enable and disable write only
ROOT/.claude/ and the pack state file, and perf-record writes only --out;
studio-config writes nothing and only prints Android Studio presets;
security-audit writes only its two catalog files and only with
--write-manifests; init writes only ROOT/CLAUDE.md (or an existing
ROOT/.claude/CLAUDE.md, between its markers or appended) and a missing
ROOT/.aat/config.json, and nothing with --dry-run; reliability-drills, eval-scorecard and release-readiness
write only temporary directories they remove and never publish anything;
onboarding-benchmark writes only temporary directories it removes;
vibe preview and vibe status write nothing, the other vibe commands write
only their run directory outside the project (and vibe export its --out);
the run commands write their store, the orchestration commands write only
their run store outside the project, and verify, work and review write only
to an --out path that is given. Commands, statuses and exit codes are
described in docs/cli.md.

Exit codes:
    0  success
    1  validation findings indicate failure, or the check a command reports
       failed (evidence rejected, bundle not ready, task not verified)
    2  invalid usage or configuration
    3  missing prerequisite, or an execution or environment error
"""

from __future__ import annotations

import argparse
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import stat
import subprocess
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
MINIMUM_PYTHON = (3, 11)
SUPPORTED_PLATFORMS = ("Linux", "Darwin")
FORMATS = ("text", "json")
STUDIO_FORMATS = ("text", "json", "xml")

OK = "OK"
MISSING = "MISSING"
UNSUPPORTED = "UNSUPPORTED"
UNVERIFIED = "UNVERIFIED"
UNKNOWN = "UNKNOWN"
STATUSES = (OK, MISSING, UNSUPPORTED, UNVERIFIED, UNKNOWN)
FAILING = (MISSING, UNSUPPORTED, UNKNOWN)  # exit 3 for a required check


def _is_from(module, path):
    """Whether a cached module was loaded from path."""
    try:
        return Path(module.__file__).resolve() == path.resolve()
    except (AttributeError, TypeError, ValueError, OSError, RuntimeError):
        return False


def _sibling(name):
    """Load a module from this directory without writing a bytecode cache.

    The file is named explicitly: neither the order of sys.path nor a module
    of the same name cached from elsewhere may select another copy.
    """
    sys.dont_write_bytecode = True
    if sys.path[:1] != [str(SCRIPTS)]:
        sys.path.insert(0, str(SCRIPTS))
    path = SCRIPTS / (name + ".py")
    if not path.is_file():
        raise ModuleNotFoundError("No module named %r" % name, name=name)
    missing = object()
    cached = sys.modules.get(name, missing)
    if _is_from(cached, path):
        return cached
    spec = importlib.util.spec_from_file_location(name, path)
    module = importlib.util.module_from_spec(spec)
    sys.modules[name] = module
    try:
        spec.loader.exec_module(module)
    except BaseException:
        if cached is missing:
            sys.modules.pop(name, None)
        else:
            sys.modules[name] = cached
        raise
    return module


# Version and parser

def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


def toolkit_version():
    """The version in the manifest of the toolkit holding this script, or
    "unknown". Never read from --root."""
    try:
        manifest = SCRIPTS.parent / ".claude-plugin" / "plugin.json"
        with open(manifest, encoding="utf-8") as handle:
            data = json.load(handle, parse_constant=_reject_constant)
    except (OSError, ValueError, RecursionError):
        return "unknown"
    version = data.get("version") if isinstance(data, dict) else None
    # Anything that could not be printed as one plain line is unusable.
    if (not isinstance(version, str) or not version
            or not version.isascii() or not version.isprintable()):
        return "unknown"
    return version


class _VersionAction(argparse.Action):
    """Print the version unwrapped (argparse's own action reflows text)."""

    def __init__(self, option_strings, dest, help=None):
        super().__init__(option_strings, dest, nargs=0,
                         default=argparse.SUPPRESS, help=help)

    def __call__(self, parser, namespace, values, option_string=None):
        print("aat %s" % toolkit_version())
        raise SystemExit(0)


def _usage_message(message):
    """Fixed text for an argparse error. Only text built from this parser's
    own names is kept; a raw argument may be a private path."""
    if message.startswith("the following arguments are required: "):
        return message
    if re.fullmatch(r"argument --[a-z]+(-[a-z]+)*: expected one argument", message):
        return message
    if message.startswith("argument --format: invalid choice"):
        # The choices close the message; only studio-config offers xml.
        if message.rstrip(")'\"").endswith("xml"):
            return "invalid --format value (choose from %s)" % ", ".join(STUDIO_FORMATS)
        return "invalid --format value (choose from %s)" % ", ".join(FORMATS)
    if message.startswith("argument COMMAND: invalid choice"):
        return "unknown command"
    if message.startswith("unrecognized arguments"):
        return "unknown option or argument"
    return "invalid usage"


class _Parser(argparse.ArgumentParser):
    def __init__(self, **kwargs):
        kwargs.setdefault("allow_abbrev", False)
        super().__init__(**kwargs)
        self.color = False  # Python 3.14 colours help by default

    def error(self, message):
        self.exit(2, "aat: usage error: %s (see --help)\n" % _usage_message(message))

    def _print_message(self, message, file=None):
        # argparse ignores a failed write; a help text longer than the stdout
        # buffer would then be lost with exit code 0. Let the error reach main.
        if message:
            (file or sys.stderr).write(message)


def build_parser():
    parser = _Parser(
        prog="aat",
        description="Check Agent Toolkit for Android from a terminal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="usage of each command:\n"
               "  aat validate --root PATH [--format text|json]\n"
               "  aat doctor --root PATH [--format text|json] [--tools]\n"
               "  aat inspect --root PATH [--format text|json]\n"
               "  aat detect --root PATH [--format text|json]\n"
               "  aat init --root PATH [--dry-run] [--format text|json]\n"
               "  aat run --root PATH --fixture FILE --dry-run [--cost-ceiling N] [--store FILE]\n"
               "  aat status|pause|resume|cancel --root PATH [--store FILE] RUN_ID\n"
               "  aat verify --root PATH --gradle-task TASK --criterion ID --revision SHA\n"
               "      [--timeout N] [--result-glob GLOB] [--allow-dirty] [--out FILE]\n"
               "  aat gate --root PATH --evidence FILE --revision SHA [--claim FILE]\n"
               "  aat work --root PATH --task FILE --patch FILE [--base SHA]\n"
               "      [--max-repairs N] [--timeout N] [--result-glob GLOB] [--out DIR]\n"
               "  aat review --root PATH --base SHA --head SHA --evidence FILE [--out DIR]\n"
               "  aat refine --root PATH --story FILE\n"
               "  aat schedule --root PATH --tasks FILE [--lanes N] [--heavy-slots N]\n"
               "  aat bindings --root PATH --config FILE [--advertised FILE]\n"
               "  aat evaluate --root PATH --results FILE --incoming N [--arm NAME]\n"
               "  aat device-matrix --root PATH --matrix FILE --evidence FILE --revision SHA\n"
               "  aat boundaries --root PATH\n"
               "  aat ui --root PATH --input FILE\n"
               "  aat ui-test --root PATH --input FILE\n"
               "  aat visual-diff --root PATH --input FILE\n"
               "  aat orchestrate --root PATH --plan FILE [--mode MODE] [--runtime NAME]\n"
               "      [--live] [--stub-script FILE] [--claude PATH] [--store DIR]\n"
               "      [--worktree DIR] [--stream-events] [--pattern NAME] [--require-approval]\n"
               "      [--plan-sha256 HEX]\n"
               "      [--max-calls N] [--max-seconds N] [--max-cost-usd X] [--max-tokens N]\n"
               "      [--concurrency N] [--max-attempts N]\n"
               "  aat orchestrate-status|orchestrate-pause|orchestrate-cancel --root PATH\n"
               "      [--store DIR] RUN_ID\n"
               "  aat orchestrate-resume --root PATH [--store DIR] [--runtime NAME] [--live]\n"
               "      [--stub-script FILE]\n"
               "      [--claude PATH] [--worktree DIR] [--stream-events] [budget options] RUN_ID\n"
               "  aat orchestrate-approve --root PATH [--store DIR] --digest SHA RUN_ID\n"
               "  aat baseline-compare --root PATH [--store DIR] --baseline RUN_ID\n"
               "      --candidate RUN_ID\n"
               "  aat export-run --out DIR [--store DIR] [--root PATH] [--username NAME]\n"
               "      [--redact-value TEXT] [--redact-pattern REGEX] [--refresh-summary]\n"
               "      RUN_ID\n"
               "  aat inventory [--root PATH] [--json] [--pack PACK] [--status STATUS]\n"
               "  aat start --root PATH\n"
               "  aat help [TOPIC]\n"
               "  aat find [QUERY...] [--kind KIND] [--pack PACK] [--platform NAME]\n"
               "      [--status STATUS] [--category NAME] [--limit N] [--all] [--select NAME]\n"
               "  aat show NAME\n"
               "  aat agents|skills [QUERY...] [--pack PACK] [--status STATUS]\n"
               "  aat discovery-benchmark\n"
               "  aat packs list|info|enable|disable|status|validate [PACK] --root PATH\n"
               "      [--toolkit PATH] [--state-dir DIR] [--dry-run]\n"
               "  aat perf-record --root PATH (--input FILE | --macrobenchmark FILE)\n"
               "      --label NAME --out FILE [--device NAME] [--abi ABI] [--variant NAME]\n"
               "      [--git-sha SHA]\n"
               "  aat perf-compare --root PATH --baseline FILE --candidate FILE\n"
               "      [--thresholds FILE] [--strict-environment] [--fail-on-warn]\n"
               "  aat workflow-plan W08|W09|W10|W14 --root PATH [--input FILE] [--log FILE]\n"
               "      [--toolkit PATH] [--state-dir DIR]\n"
               "  aat pattern list|route|run [NAME] [--root PATH] [--input FILE]\n"
               "  aat fast-path --root PATH --request TEXT [--max-files N]\n"
               "  aat security-audit [--root PATH] [--write-manifests]\n"
               "  aat reliability-drills [--root PATH]\n"
               "  aat eval-scorecard [--root PATH]\n"
               "  aat release-readiness [--root PATH]\n"
               "  aat onboarding-benchmark [--root PATH] [--runs N]\n"
               "  aat studio-config --root PATH [--format text|json|xml]\n"
               "  aat build --root PATH [--task TASK] [--dry-run | --execute]\n"
               "  aat feature --root PATH --request TEXT [--dry-run]\n"
               "  aat fix --root PATH --request TEXT [--log FILE] [--dry-run]\n"
               "  aat check --root PATH\n"
               "  aat vibe start|preview|answer|resume|amend|status|export [options]\n"
               "      (aat vibe ACTION --help lists the options of each action)\n"
               "every command takes --format text|json "
               "(studio-config also takes xml)\n")
    parser.add_argument("--version", action=_VersionAction,
                        help="print the toolkit version and exit")
    commands = parser.add_subparsers(dest="command", metavar="COMMAND",
                                     required=True)
    for name, handler, summary, root_help in (
            ("validate", run_validate, "run the structural validator on a toolkit root",
             "workspace root directory"),
            ("doctor", run_doctor, "report prerequisites without changing anything",
             "workspace root directory"),
            ("inspect", run_inspect, "print a static profile of an Android project",
             "project directory to inspect"),
            ("detect", run_detect, "classify a project and suggest the matching golden path",
             "project directory to detect")):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("--root", required=True, metavar="PATH", help=root_help)
        command.add_argument("--format", choices=FORMATS, default="text",
                             help="output format (default: text)")
        if name == "doctor":
            command.add_argument("--tools", action="store_true",
                                 help="add tool version and operating system checks")
        command.set_defaults(handler=handler)
    for name, handler, summary in (
            ("run", run_run, "record a run from a local story and work through it"),
            ("status", run_status, "print the state of a run"),
            ("pause", run_pause, "pause a run after its current task"),
            ("resume", run_resume, "continue a paused or interrupted run"),
            ("cancel", run_cancel, "cancel a run")):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("--root", required=True, metavar="PATH",
                             help="project directory")
        command.add_argument("--store", metavar="FILE",
                             help="run store file (default: .aat/runs.sqlite in the root)")
        command.add_argument("--format", choices=FORMATS, default="text",
                             help="output format (default: text)")
        if name == "run":
            command.add_argument("--fixture", required=True, metavar="FILE",
                                 help="local Markdown story")
            command.add_argument("--dry-run", action="store_true", dest="dry_run",
                                 help="record state only; required for now")
            command.add_argument("--cost-ceiling", type=int, default=100, metavar="N",
                                 help="stop when the cost would exceed N (default: 100)")
        else:
            command.add_argument("run_id", metavar="RUN_ID")
        command.set_defaults(handler=handler)
    for name, handler, summary, extra in WORKFLOW_COMMANDS:
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("--root", required=True, metavar="PATH",
                             help="project directory")
        command.add_argument("--format", choices=FORMATS, default="text",
                             help="output format (default: text)")
        for option, kwargs in extra:
            command.add_argument(option, **kwargs)
        command.set_defaults(handler=handler)
    _add_onboarding(commands)
    _add_orchestration(commands)
    _add_inventory(commands)
    _add_discovery(commands)
    _add_specialists(commands)
    _add_fast_path(commands)
    _add_assurance(commands)
    _add_vibe(commands)
    _add_studio(commands)
    _add_shortcuts(commands)
    return parser


def _add_onboarding(commands):
    """aat init: plan and apply the non-destructive onboarding of a project."""
    summary = ("add a managed section to CLAUDE.md and a missing .aat/config.json, "
               "keeping every existing line")
    command = commands.add_parser("init", help=summary, description=summary)
    command.add_argument("--root", required=True, metavar="PATH",
                         help="project directory to onboard")
    command.add_argument("--dry-run", action="store_true", dest="dry_run",
                         help="print the planned changes and write nothing")
    command.add_argument("--format", choices=FORMATS, default="text",
                         help="output format (default: text); the JSON document holds the "
                              "full new CLAUDE.md content and the text diff shows existing "
                              "lines as context, so review either before sharing it")
    command.set_defaults(handler=run_init)


def _add_studio(commands):
    """Android Studio External Tools and terminal presets (DX-06)."""
    summary = ("print Android Studio External Tools and terminal presets for the "
               "deterministic commands; writes nothing")
    command = commands.add_parser("studio-config", help=summary, description=summary)
    command.add_argument("--root", required=True, metavar="PATH",
                         help="Android project directory the presets run in")
    command.add_argument("--format", choices=STUDIO_FORMATS, default="text",
                         help="output format (default: text)")
    command.set_defaults(handler=run_studio_config)


def _add_shortcuts(commands):
    """The intent shortcuts build, feature, fix and check (DX-04)."""
    def add(name, summary):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("--root", required=True, metavar="PATH", help="project directory")
        command.add_argument("--format", choices=FORMATS, default="text",
                             help="output format (default: text)")
        return command

    def dry_run(command, text):
        command.add_argument("--dry-run", action="store_true", dest="dry_run", help=text)

    command = add("build", "plan one build verification through the verifier, or run it with "
                           "--execute")
    command.add_argument("--task", metavar="TASK",
                         help="allowed Gradle task (default: the first application module's "
                              "assembleDebug)")
    mode = command.add_mutually_exclusive_group()
    mode.add_argument("--dry-run", action="store_true", dest="dry_run",
                      help="plan only and run nothing (the default)")
    mode.add_argument("--execute", action="store_true",
                      help="run the task through the verifier on a clean git checkout")
    command.set_defaults(handler=run_build)

    command = add("feature", "plan a scoped feature workflow from a request; writes nothing")
    command.add_argument("--request", required=True, metavar="TEXT",
                         help="the feature, in plain words")
    dry_run(command, "accepted for clarity; feature always plans and writes nothing")
    command.set_defaults(handler=run_feature)

    command = add("fix", "route a defect or a failing build (W08) to its specialists; "
                         "writes nothing")
    command.add_argument("--request", required=True, metavar="TEXT",
                         help="the defect or failure, in plain words")
    command.add_argument("--log", metavar="FILE",
                         help="the failing build output or crash log")
    dry_run(command, "accepted for clarity; fix always plans and writes nothing")
    command.set_defaults(handler=run_fix)

    command = add("check", "static inspection, readiness and boundaries summary; "
                           "writes nothing")
    command.set_defaults(handler=run_check)


def _add_assurance(commands):
    """Security audit, reliability drills, evaluation scorecard and release readiness."""
    summary = ("check the permission manifest, SBOM, secrets, privacy, read-only defaults and "
               "security policy")
    command = commands.add_parser("security-audit", help=summary, description=summary)
    _toolkit_root_options(command)
    command.add_argument("--write-manifests", action="store_true", dest="write_manifests",
                         help="regenerate catalog/permission-manifest.v1.json and "
                              "catalog/sbom.cdx.json before checking")
    command.set_defaults(handler=run_security_audit)
    for name, handler, summary in (
            ("reliability-drills", run_reliability_drills,
             "run the process death, interrupted build, corrupt checkpoint, permission denial "
             "and install, upgrade and rollback drills"),
            ("eval-scorecard", run_eval_scorecard,
             "run the 13-dimension baseline and toolkit comparison on local tasks"),
            ("release-readiness", run_release_readiness,
             "run every automated release gate and list the manual gates; never publishes"),
            ("onboarding-benchmark", run_onboarding_benchmark,
             "time a clean install and a first useful result in a temporary directory")):
        command = commands.add_parser(name, help=summary, description=summary)
        _toolkit_root_options(command)
        if name == "onboarding-benchmark":
            command.add_argument("--runs", type=int, default=5, metavar="N",
                                 help="number of runs, 1 to 50 (default 5); the median and "
                                      "p95 of each timing are reported")
        command.set_defaults(handler=handler)


PACK_ACTIONS = ("list", "info", "enable", "disable", "status", "validate")
PATTERN_ACTIONS = ("list", "route", "run")
WORKFLOW_IDS = ("W08", "W09", "W10", "W14")


def _add_specialists(commands):
    """Optional packs, the T09 performance comparison, the W08, W09, W10 and
    W14 planners and the orchestration patterns."""
    fmt = {"choices": FORMATS, "default": "text", "help": "output format (default: text)"}
    summary = "list, inspect, enable, disable and validate the optional capability packs"
    command = commands.add_parser("packs", help=summary, description=summary)
    command.add_argument("action", choices=PACK_ACTIONS, metavar="ACTION",
                         help="one of: %s" % ", ".join(PACK_ACTIONS))
    command.add_argument("pack", nargs="?", metavar="PACK",
                         help="pack id (required by info, enable and disable)")
    command.add_argument("--root", required=True, metavar="PATH",
                         help="project directory that receives an enabled pack")
    command.add_argument("--toolkit", default=str(SCRIPTS.parent), metavar="PATH",
                         help="toolkit root holding packs/ (default: this toolkit)")
    command.add_argument("--state-dir", metavar="DIR",
                         help="directory of packs.json (default: ROOT/.aat)")
    command.add_argument("--dry-run", action="store_true",
                         help="show what enable or disable would change, change nothing")
    command.add_argument("--format", **fmt)
    command.set_defaults(handler=run_packs)

    summary = "record performance measurements with environment metadata (T09)"
    command = commands.add_parser("perf-record", help=summary, description=summary)
    command.add_argument("--root", required=True, metavar="PATH", help="project directory")
    source = command.add_mutually_exclusive_group(required=True)
    source.add_argument("--input", metavar="FILE",
                        help="samples, JSON: {\"metrics\": [{name, unit, direction, samples}]}")
    source.add_argument("--macrobenchmark", metavar="FILE",
                        help="a Jetpack Macrobenchmark result JSON")
    command.add_argument("--label", required=True, metavar="NAME", help="baseline, after, ...")
    command.add_argument("--out", required=True, metavar="FILE", help="measurement set to write")
    command.add_argument("--device", metavar="NAME", help="device model or emulator image")
    command.add_argument("--abi", metavar="ABI", help="for example arm64-v8a")
    command.add_argument("--variant", metavar="NAME", help="build variant, such as benchmark")
    command.add_argument("--git-sha", metavar="SHA",
                         help="revision measured (default: HEAD of --root when it is git)")
    command.add_argument("--format", **fmt)
    command.set_defaults(handler=run_perf_record)

    summary = "compare a baseline and a post-change measurement set (T09)"
    command = commands.add_parser("perf-compare", help=summary, description=summary)
    command.add_argument("--root", required=True, metavar="PATH", help="project directory")
    command.add_argument("--baseline", required=True, metavar="FILE", help="measurement set")
    command.add_argument("--candidate", required=True, metavar="FILE", help="measurement set")
    command.add_argument("--thresholds", metavar="FILE", help="thresholds, JSON")
    command.add_argument("--strict-environment", action="store_true",
                         help="fail, not warn, when the environments differ")
    command.add_argument("--fail-on-warn", action="store_true",
                         help="exit 1 on a warn verdict too")
    command.add_argument("--format", **fmt)
    command.set_defaults(handler=run_perf_compare)

    summary = "plan W08 build recovery, W09 migration, W10 performance or W14 isolation"
    command = commands.add_parser("workflow-plan", help=summary, description=summary)
    command.add_argument("workflow", choices=WORKFLOW_IDS, metavar="WORKFLOW",
                         help="one of: %s" % ", ".join(WORKFLOW_IDS))
    command.add_argument("--root", required=True, metavar="PATH", help="project directory")
    command.add_argument("--input", metavar="FILE", help="workflow input, JSON")
    command.add_argument("--log", metavar="FILE", help="W08: the failing build output")
    command.add_argument("--toolkit", default=str(SCRIPTS.parent), metavar="PATH",
                         help="W14: toolkit root holding packs/ (default: this toolkit)")
    command.add_argument("--state-dir", metavar="DIR",
                         help="W14: directory of packs.json (default: ROOT/.aat)")
    command.add_argument("--format", **fmt)
    command.set_defaults(handler=run_workflow_plan)

    summary = "list, route or run the orchestration patterns with scripted specialists"
    command = commands.add_parser("pattern", help=summary, description=summary)
    command.add_argument("action", choices=PATTERN_ACTIONS, metavar="ACTION",
                         help="one of: %s" % ", ".join(PATTERN_ACTIONS))
    command.add_argument("name", nargs="?", metavar="NAME", help="pattern to run")
    command.add_argument("--root", default=".", metavar="PATH",
                         help="project directory (default: the current directory)")
    command.add_argument("--input", metavar="FILE",
                         help="route: a task, JSON; run: a pattern spec, JSON")
    command.add_argument("--format", **fmt)
    command.set_defaults(handler=run_pattern)


def _add_fast_path(commands):
    """DX-05: route a small, well-scoped request to one skill or agent."""
    summary = ("decide whether a small request can go straight to one skill or agent, "
               "or needs full orchestration or Vibe Mode")
    command = commands.add_parser("fast-path", help=summary, description=summary)
    command.add_argument("--root", required=True, metavar="PATH",
                         help="project directory the request is about")
    command.add_argument("--request", required=True, metavar="TEXT",
                         help="the request, in plain words")
    command.add_argument("--max-files", type=int, metavar="N",
                         default=_sibling("fast_path").DEFAULT_MAX_FILES,
                         help="most files a fast-path change may touch (default: %(default)s)")
    command.add_argument("--format", choices=FORMATS, default="text",
                         help="output format (default: text)")
    command.set_defaults(handler=run_fast_path)


def _budget_options(command):
    command.add_argument("--max-calls", type=int, metavar="N",
                         help="ceiling on specialist sessions (default: the mode's)")
    command.add_argument("--max-seconds", type=int, metavar="N",
                         help="ceiling on wall-clock seconds (default: the mode's)")
    command.add_argument("--max-cost-usd", type=float, metavar="X",
                         help="ceiling on reported cost in US dollars (default: the mode's)")
    command.add_argument("--max-tokens", type=int, metavar="N",
                         help="ceiling on reported tokens (default: the mode's)")


def _runtime_options(command):
    command.add_argument("--live", action="store_true",
                         help="allow the claude runtime to start real sessions")
    command.add_argument("--stream-events", action="store_true", dest="stream_events",
                         help="with the claude runtime, read the verbose stream-json output "
                              "so each session's tool calls are recorded (default: off)")
    command.add_argument("--stub-script", metavar="FILE",
                         help="answers of the stub runtime, JSON")
    command.add_argument("--claude", metavar="PATH",
                         help="claude executable (default: claude on PATH)")
    command.add_argument("--worktree", metavar="DIR",
                         help="directory for the isolated worktrees "
                              "(default: inside the run store)")


def _add_orchestration(commands):
    common = (("--store", {"metavar": "DIR",
                           "help": "run store directory outside the project "
                                   "(default: the user state directory)"}),
              ("--format", {"choices": FORMATS, "default": "text",
                            "help": "output format (default: text)"}))

    def add(name, handler, summary):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("--root", required=True, metavar="PATH", help="project directory")
        for option, kwargs in common:
            command.add_argument(option, **kwargs)
        command.set_defaults(handler=handler)
        return command

    command = add("orchestrate", run_orchestrate,
                  "run a plan of tasks through specialists in isolated worktrees")
    command.add_argument("--plan", required=True, metavar="FILE", help="plan, JSON")
    command.add_argument("--mode", choices=ORCHESTRATION_MODES, default="standard",
                         help="operating mode (default: standard)")
    command.add_argument("--runtime", choices=("stub", "claude"), default="stub",
                         help="execution runtime (default: stub)")
    command.add_argument("--pattern", choices=("multi-agent", "single-agent"),
                         default="multi-agent",
                         help="multi-agent, or the single-agent baseline (default: multi-agent)")
    command.add_argument("--require-approval", action="store_true",
                         help="stop for a person's approval of the final patch digest")
    command.add_argument("--plan-sha256", metavar="HEX",
                         help="refuse the plan unless its file has this SHA-256, the digest "
                              "of the plan the user agreed to")
    command.add_argument("--concurrency", type=int, metavar="N",
                         help="tasks at once (default: the mode's)")
    command.add_argument("--max-attempts", type=int, metavar="N",
                         help="attempts per task (default: the mode's)")
    _runtime_options(command)
    _budget_options(command)
    for name, handler, summary in (
            ("orchestrate-status", run_orchestrate_status, "print the state of an orchestrated run"),
            ("orchestrate-pause", run_orchestrate_pause,
             "pause an orchestrated run after its tasks in flight"),
            ("orchestrate-cancel", run_orchestrate_cancel, "cancel an orchestrated run")):
        add(name, handler, summary).add_argument("run_id", metavar="RUN_ID")
    command = add("orchestrate-resume", run_orchestrate_resume,
                  "continue an orchestrated run from its last checkpoint")
    command.add_argument("--runtime", choices=("stub", "claude"),
                         help="must match the runtime the run started with (default: that one)")
    _runtime_options(command)
    _budget_options(command)
    command.add_argument("run_id", metavar="RUN_ID")
    command = add("orchestrate-approve", run_orchestrate_approve,
                  "approve the final patch of a run by its digest")
    command.add_argument("--digest", required=True, metavar="SHA",
                         help="SHA-256 of the verified final patch")
    command.add_argument("run_id", metavar="RUN_ID")
    command = add("baseline-compare", run_baseline_compare,
                  "compare a single-agent baseline run with a multi-agent run")
    command.add_argument("--baseline", required=True, metavar="RUN_ID",
                         help="the single-agent run")
    command.add_argument("--candidate", required=True, metavar="RUN_ID",
                         help="the multi-agent run")
    summary = ("write a public-safe, redacted export of a run recording to a local directory; "
               "never uploads")
    command = commands.add_parser("export-run", help=summary, description=summary)
    command.add_argument("run_id", metavar="RUN_ID")
    command.add_argument("--root", default=".", metavar="PATH",
                         help="project the run belongs to; its absolute path is redacted "
                              "(default: .)")
    command.add_argument("--out", required=True, metavar="DIR",
                         help="new or empty local directory for the export bundle")
    for option, kwargs in common:
        command.add_argument(option, **kwargs)
    command.add_argument("--username", action="append", default=[], metavar="NAME",
                         help="also redact this user name (repeatable); the current OS user "
                              "name is always redacted")
    command.add_argument("--redact-value", action="append", default=[], metavar="TEXT",
                         dest="redact_value",
                         help="also redact this literal text, such as a customer or host name "
                              "(repeatable)")
    command.add_argument("--redact-pattern", action="append", default=[], metavar="REGEX",
                         dest="redact_pattern",
                         help="also redact text matching this regular expression (repeatable)")
    command.add_argument("--refresh-summary", action="store_true", dest="refresh_summary",
                         help="rewrite the run summary first, for a run whose process stopped "
                              "before writing it; the log is verified before")
    command.set_defaults(handler=run_export_run)


VIBE_ACTIONS = ("start", "preview", "answer", "resume", "amend", "status", "export")


def _add_vibe(commands):
    """Vibe Mode: a product prompt or brief to a clarified, planned, orchestrated run."""
    summary = "Vibe Mode: a prompt or brief to a clarified, traced, orchestrated run"
    command = commands.add_parser("vibe", help=summary, description=summary)
    actions = command.add_subparsers(dest="vibe_action", metavar="ACTION", required=True)

    def add(name, text):
        sub = actions.add_parser(name, help=text, description=text)
        sub.add_argument("--format", choices=FORMATS, default="text",
                         help="output format (default: text)")
        sub.add_argument("--json", action="store_const", const="json", dest="format",
                         help="same as --format json")
        sub.set_defaults(handler=run_vibe)
        return sub

    def project(sub, text="project directory (default: the current directory)"):
        sub.add_argument("--project-root", "--root", dest="root", default=".", metavar="PATH",
                         help=text)

    def run_dir(sub, required=True):
        sub.add_argument("--run-dir", required=required, metavar="DIR",
                         help="Vibe Mode run directory, outside the project" + (
                             "" if required else " (default: a new directory under the "
                                                 "user state directory)"))

    def source(sub, required=True):
        group = sub.add_mutually_exclusive_group(required=required)
        group.add_argument("--prompt", metavar="TEXT", help="product prompt")
        group.add_argument("--brief", metavar="FILE",
                           help="brief or spec: Markdown, or JSON when the name ends in .json")

    def intake(sub):
        sub.add_argument("--mode", choices=VIBE_MODES, default="new",
                         help="new (greenfield) or existing (brownfield) project (default: new)")
        sub.add_argument("--preset", choices=ORCHESTRATION_MODES, default="standard",
                         help="orchestration mode of the execution (default: standard)")
        sub.add_argument("--owner", metavar="ID", default="owner:product-owner",
                         help="the business owner, owner:<id> (default: owner:product-owner)")
        sub.add_argument("--delegate", action="append", default=[], metavar="ID",
                         help="a delegated architect, <kind>:<id>, who may answer too "
                              "(repeatable)")
        sub.add_argument("--check-task", metavar="TASK",
                         help="Gradle task that verifies each task (default: the app module's "
                              "testDebugUnitTest)")

    def execution(sub):
        group = sub.add_mutually_exclusive_group()
        group.add_argument("--execute", action="store_true",
                           help="run the plan through the orchestrator once it is ready")
        group.add_argument("--plan-only", action="store_true", dest="plan_only",
                           help="stop once the plan is ready (the default)")
        sub.add_argument("--runtime", choices=("stub", "claude"), default="stub",
                         help="execution runtime (default: stub)")
        _runtime_options(sub)

    sub = add("start", "start a Vibe Mode run: intake, clarification, plan and, with "
                       "--execute, orchestration")
    source(sub)
    project(sub)
    run_dir(sub, required=False)
    intake(sub)
    execution(sub)
    sub = add("preview", "show the requirements, questions and plan a start would produce; "
                         "writes nothing")
    source(sub)
    project(sub)
    intake(sub)
    sub = add("answer", "record an owner's or delegated architect's answers to pending "
                        "questions")
    run_dir(sub)
    project(sub, "accepted for symmetry; answers need no project (default: .)")
    sub.add_argument("--question-id", metavar="ID", help="question to answer")
    choice = sub.add_mutually_exclusive_group()
    choice.add_argument("--answer", metavar="TEXT", help="the answer, as text")
    choice.add_argument("--option", metavar="ID", help="the answer, as one of the options")
    sub.add_argument("--answers-file", metavar="FILE",
                     help="answers, JSON: [{question_id, answer | option_id}]")
    sub.add_argument("--respondent", required=True, metavar="ID",
                     help="who answers: owner:<id> or a delegated architect's <kind>:<id>")
    sub.add_argument("--role", required=True, choices=("owner", "delegated_architect"),
                     help="the respondent's true role")
    sub.add_argument("--revision", type=int, metavar="N",
                     help="refuse when the requirements are no longer at revision N")
    sub = add("resume", "re-validate a paused or amended run, plan again when stale and, "
                        "with --execute, run or continue the orchestration")
    run_dir(sub)
    project(sub)
    execution(sub)
    sub = add("amend", "change the requirements: a new revision, stale plans invalidated, "
                       "replanning required")
    run_dir(sub)
    project(sub, "accepted for symmetry; amending needs no project (default: .)")
    source(sub, required=False)
    sub.add_argument("--add-requirement", action="append", default=[], metavar="TEXT",
                     dest="add_requirement", help="add a requirement (repeatable)")
    sub.add_argument("--remove-requirement", action="append", default=[], metavar="ID",
                     dest="remove_requirement", help="remove a requirement by id (repeatable)")
    sub.add_argument("--out-of-scope", action="append", default=[], metavar="TEXT",
                     dest="out_of_scope", help="add an exclusion (repeatable)")
    sub = add("status", "print the state, pending questions, epic progress and traceability; "
                        "writes nothing")
    run_dir(sub)
    project(sub, "accepted for symmetry; status needs no project (default: .)")
    sub = add("export", "write a public-safe, redacted export of the run recording to a "
                        "local directory; never uploads")
    run_dir(sub)
    project(sub, "project the run belongs to; its absolute path is redacted (default: .)")
    sub.add_argument("--out", required=True, metavar="DIR",
                     help="new or empty local directory for the export bundle")
    sub.add_argument("--username", action="append", default=[], metavar="NAME",
                     help="also redact this user name (repeatable)")
    sub.add_argument("--redact-value", action="append", default=[], metavar="TEXT",
                     dest="redact_value", help="also redact this literal text (repeatable)")
    sub.add_argument("--redact-pattern", action="append", default=[], metavar="REGEX",
                     dest="redact_pattern",
                     help="also redact text matching this regular expression (repeatable)")


def _toolkit_root_options(command):
    command.add_argument("--root", default=str(SCRIPTS.parent), metavar="PATH",
                         help="toolkit root (default: the toolkit holding this script)")
    command.add_argument("--format", choices=FORMATS, default="text",
                         help="output format (default: text)")


def _add_discovery(commands):
    inventory = _sibling("inventory")
    summary = "read-only onboarding: packs, tools, project facts and a first step"
    command = commands.add_parser("start", help=summary, description=summary)
    command.add_argument("--root", required=True, metavar="PATH",
                         help="project directory to start in")
    command.add_argument("--format", choices=FORMATS, default="text",
                         help="output format (default: text)")
    command.set_defaults(handler=run_start)

    summary = "explain the toolkit commands, discovery and aliases"
    command = commands.add_parser("help", help=summary, description=summary)
    command.add_argument("topic", nargs="?", metavar="TOPIC",
                         help="one of: %s" % ", ".join(HELP_TOPICS))
    _toolkit_root_options(command)
    command.set_defaults(handler=run_help)

    summary = "ranked capability search with short routing summaries"
    command = commands.add_parser("find", help=summary, description=summary)
    command.add_argument("query", nargs="*", metavar="QUERY",
                         help="problem statement, synonym, category, name or alias")
    _add_filters(command, inventory)
    command.add_argument("--kind", choices=inventory.KINDS, metavar="KIND",
                         help="only this kind (%s)" % ", ".join(inventory.KINDS))
    command.add_argument("--platform", metavar="NAME",
                         help="only capabilities for this platform, such as android or wear")
    command.add_argument("--category", metavar="NAME", help="only this category")
    command.add_argument("--limit", type=int, default=10, metavar="N",
                         help="results to show (default: 10)")
    command.add_argument("--all", action="store_true", dest="show_all",
                         help="show every match (browse all when there is no query)")
    command.add_argument("--select", metavar="NAME",
                         help="load the full instructions of one capability")
    _toolkit_root_options(command)
    command.set_defaults(handler=run_find)

    summary = "load the full instructions of one capability by name, alias or ID"
    command = commands.add_parser("show", help=summary, description=summary)
    command.add_argument("name", metavar="NAME", help="canonical name, alias or ID")
    _toolkit_root_options(command)
    command.set_defaults(handler=run_show)

    for name, kind in (("agents", "agent"), ("skills", "skill")):
        summary = "list %ss with short routing summaries" % kind
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("query", nargs="*", metavar="QUERY",
                             help="optional search words; rank instead of listing")
        _add_filters(command, inventory)
        _toolkit_root_options(command)
        command.set_defaults(handler=run_listing, kind=kind)

    summary = "run the labeled discovery benchmark and print its accuracy"
    command = commands.add_parser("discovery-benchmark", help=summary, description=summary)
    _toolkit_root_options(command)
    command.set_defaults(handler=run_discovery_benchmark)


def _add_filters(command, inventory):
    statuses = inventory.STATUSES + _sibling("registry").STATUS_ALIASES
    command.add_argument("--pack", choices=inventory.PACKS, metavar="PACK",
                         help="only this pack (%s)" % ", ".join(inventory.PACKS))
    command.add_argument("--status", choices=statuses, metavar="STATUS",
                         help="only this status (%s); installed and planned split the "
                              "listing by whether the asset is installed" % ", ".join(statuses))


def _add_inventory(commands):
    inventory = _sibling("inventory")
    summary = "check and summarize the capability inventory"
    command = commands.add_parser("inventory", help=summary, description=summary)
    command.add_argument("--root", default=str(SCRIPTS.parent), metavar="PATH",
                         help="toolkit root (default: the toolkit holding this script)")
    output = command.add_mutually_exclusive_group()
    output.add_argument("--format", choices=FORMATS, default="text",
                        help="output format (default: text)")
    output.add_argument("--json", action="store_const", const="json", dest="format",
                        help="same as --format json")
    command.add_argument("--pack", choices=inventory.PACKS, metavar="PACK",
                         help="count only this pack (%s)" % ", ".join(inventory.PACKS))
    command.add_argument("--status", choices=inventory.STATUSES, metavar="STATUS",
                         help="count only this status (%s)" % ", ".join(inventory.STATUSES))
    command.set_defaults(handler=run_inventory)


# Commands

def root_problem(root):
    """Why root is not a readable directory, or None. Links are followed."""
    try:
        # Not Path.is_dir(): on Python 3.14 it is False for an inaccessible root.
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


def run_validate(args):
    validator = _sibling("validate_toolkit")
    # One argument, so a root that starts with a dash is not an option.
    return validator.main(["--root=" + args.root, "--format", args.format])


def _python_check():
    version = tuple(sys.version_info[:3])
    detail = "version %d.%d.%d, minimum %d.%d" % (version + MINIMUM_PYTHON)
    return OK if version >= MINIMUM_PYTHON else UNSUPPORTED, detail


def _platform_check():
    system = platform.system()
    if system in SUPPORTED_PLATFORMS:
        return OK, "%s is supported" % system
    return UNVERIFIED, "not a verified platform (verified: %s)" % (
        ", ".join(SUPPORTED_PLATFORMS))


def _git_check():
    if shutil.which("git") is None:
        return MISSING, "not found on PATH; needed to validate a git checkout"
    return OK, "found on PATH"


# Variables the host CLI sets in the environment of the commands it runs. When
# one is present, doctor is running inside a plugin session: the host CLI is
# running even if its binary is not on the PATH of the tool shell.
SESSION_MARKERS = ("CLAUDECODE", "CLAUDE_CODE_ENTRYPOINT", "CLAUDE_CODE_SESSION_ID",
                   "CLAUDE_CODE_EXECPATH", "CLAUDE_PLUGIN_ROOT")


def _in_plugin_session():
    """True when a session marker variable is set to a non-empty value."""
    return any(os.environ.get(name) for name in SESSION_MARKERS)


def _claude_absent():
    """The result when claude is not on PATH: UNVERIFIED inside a plugin
    session, MISSING outside one."""
    if _in_plugin_session():
        return UNVERIFIED, ("not found on the tool shell PATH, but this command runs "
                            "inside a plugin session of the host CLI; its version "
                            "was not checked")
    return MISSING, "not found on PATH; needed for plugin use"


def _claude_presence():
    """Whether claude is available, without running it."""
    if shutil.which("claude") is None:
        return _claude_absent()
    return OK, "found on PATH (not run)"


def _claude_check():
    path = shutil.which("claude")
    if path is None:
        return _claude_absent()
    unknown = UNKNOWN, "found on PATH, version could not be determined"
    checker = _sibling("check_claude_code")
    try:
        result = subprocess.run(
            [path, "--version"], shell=False, stdin=subprocess.DEVNULL,
            capture_output=True, text=True, timeout=checker.TIMEOUT_SECONDS,
            check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return unknown  # UnicodeError is a ValueError
    if result.returncode != 0:
        return unknown
    version = checker.parse_version(result.stdout)
    if version is None or not version.isascii():
        return unknown
    if version in checker.TESTED_VERSIONS:
        return OK, "found on PATH, version %s is tested" % version
    return UNVERIFIED, "found on PATH, version %s is untested" % version


def _properties_value(text, key):
    """The value of key in Java properties text, unescaped as
    java.util.Properties does, or None when the key is absent. Raises
    ValueError for a malformed \\uxxxx escape, as Properties.load fails."""
    logical, pending = [], ""
    for raw in re.split(r"\r\n|\r|\n", text):
        line = raw.lstrip(" \t\f")
        if not pending and (not line or line[0] in "#!"):
            continue
        backslashes = len(line) - len(line.rstrip("\\"))
        if backslashes % 2:
            pending += line[:-1]
            continue
        logical.append(pending + line)
        pending = ""
    if pending:
        logical.append(pending)
    found = None
    for line in logical:
        index = 0
        while index < len(line) and line[index] not in "=: \t\f":
            index += 2 if line[index] == "\\" and index + 1 < len(line) else 1
        name = _unescape_properties(line[:index])
        rest = line[index:].lstrip(" \t\f")
        if rest[:1] in ("=", ":"):
            rest = rest[1:].lstrip(" \t\f")
        value = _unescape_properties(rest)
        if name == key:
            found = value
    return found


def _unescape_properties(value):
    """value with properties escapes decoded. Escaped UTF-16 surrogate pairs
    become one character. Raises ValueError for a malformed \\uxxxx escape."""
    out, index = [], 0
    while index < len(value):
        char = value[index]
        if char != "\\" or index + 1 == len(value):
            out.append(char)
            index += 1
            continue
        code = value[index + 1]
        if code == "u":
            digits = value[index + 2:index + 6]
            if not re.fullmatch(r"[0-9A-Fa-f]{4}", digits):
                raise ValueError("malformed \\uxxxx escape")
            out.append(chr(int(digits, 16)))
            index += 6
            continue
        out.append({"t": "\t", "n": "\n", "r": "\r", "f": "\f"}.get(code, code))
        index += 2
    return "".join(out).encode("utf-16-le", "surrogatepass").decode(
        "utf-16-le", "surrogatepass")


def _local_sdk_dir(root):
    """(path, problem) of sdk.dir in <root>/local.properties. path is None when
    the file or the key is absent or the directory cannot be used; problem then
    says which, or is "" when there is no file or no key."""
    if root is None:
        return None, ""
    text = _read_small(Path(root) / "local.properties")
    try:
        value = _properties_value(text, "sdk.dir") if text is not None else None
    except ValueError:
        return None, "sdk.dir in local.properties cannot be read: malformed \\uxxxx escape"
    if not value:
        return None, ""
    path = Path(value)
    if not path.is_absolute():
        path = Path(root) / path
    try:
        if path.is_dir():
            return path, ""
    except (OSError, ValueError):
        return None, "sdk.dir in local.properties names a directory that cannot be accessed"
    return None, "sdk.dir in local.properties names a directory that does not exist"


def _sdk_location(root=None):
    """(path, source, problem): the Android SDK directory and where it was
    found, from ANDROID_HOME, ANDROID_SDK_ROOT, then sdk.dir in
    <root>/local.properties. path is None when none names an existing
    directory; problem then says why."""
    problems = []
    for name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        value = os.environ.get(name)
        if value and os.path.isdir(value):
            return Path(value), name, ""
        if value:
            problems.append("%s names a directory that does not exist" % name)
    path, problem = _local_sdk_dir(root)
    if path is not None:
        return path, "sdk.dir in local.properties", ""
    if problem:
        problems.append(problem)
    if not problems:
        problems.append("neither ANDROID_HOME nor ANDROID_SDK_ROOT is set and "
                        "local.properties has no sdk.dir")
    return None, "", "; ".join(problems)


def _android_sdk_check(root=None):
    """Report whether an Android SDK directory is configured. Paths are not echoed."""
    path, source, problem = _sdk_location(root)
    if path is not None:
        return OK, "directory named by %s exists" % source
    return MISSING, problem + "; needed to build an app"


def _java_home_problem():
    """Why JAVA_HOME cannot be used, or "" when it is unset or usable."""
    value = os.environ.get("JAVA_HOME")
    if not value:
        return ""
    try:
        exists = Path(value).is_dir()
    except (OSError, ValueError):
        return "the configured JAVA_HOME names a directory that cannot be accessed"
    if not exists:
        return "the configured JAVA_HOME names a directory that does not exist"
    return ""


def _java_check():
    problem = _java_home_problem()
    if problem:
        return MISSING, problem + "; needed to build an app"
    home = os.environ.get("JAVA_HOME")
    if home:
        try:
            present = any((Path(home) / "bin" / name).is_file()
                          for name in ("java", "java.exe"))
        except (OSError, ValueError):
            present = False
        if present:
            return OK, "java found in JAVA_HOME"
        return MISSING, ("the configured JAVA_HOME has no bin/java or bin/java.exe; "
                         "needed to build an app")
    if shutil.which("java") is None:
        return MISSING, "no java on PATH and JAVA_HOME is not set; needed to build an app"
    return OK, "java found on PATH"


def doctor_checks(tools=False, root=None):
    """The ordered checks. A bad root has already exited 2. With tools, the
    tool version and operating system checks follow; none is required. root
    is the project whose local.properties may name the Android SDK."""
    results = [
        ("python", True, _python_check()),
        ("platform", False, _platform_check()),
        ("root", True, (OK, "is a readable directory")),
        ("git", False, _git_check()),
        ("android-sdk", False, _android_sdk_check(root)),
        ("java", False, _java_check()),
        ("claude", True, _claude_check()),
    ]
    if tools:
        results += [
            ("os", False, _os_check()),
            ("git-version", False, _git_version_check()),
            ("jdk", False, _jdk_check()),
            ("adb", False, _sdk_tool_check("adb", "platform-tools", "adb", root)),
            ("emulator", False, _sdk_tool_check("emulator", "emulator", "emulator", root)),
        ]
    return [{"id": name, "required": required, "status": status, "detail": detail}
            for name, required, (status, detail) in results]


# Tool versions (doctor --tools). Versions are read from files where the tool
# records them; only git is asked for its version. Nothing else is started.
GIT_MINIMUM = (2, 45)   # the validator's read options need it
JDK_MINIMUM = 17        # Android Gradle Plugin 8 and newer need it
FALLBACKS = {
    "jdk": "fallback: no Android build or JVM test can run; static inspection, "
           "discovery and planning still work",
    "adb": "fallback: device tests stay blocked; source changes and JVM tests remain possible",
    "emulator": "fallback: emulator runs stay blocked; a connected device or JVM tests "
                "remain possible",
    "git-version": "fallback: the validator audits a plain tree instead of a git checkout",
}


def _os_check():
    system = platform.system() or "unknown"
    detail = "%s %s %s" % (system, platform.release() or "unknown",
                           platform.machine() or "unknown")
    detail = "".join(c for c in detail if c.isascii() and c.isprintable())
    if system in SUPPORTED_PLATFORMS:
        return OK, "%s, a verified platform" % detail
    return UNVERIFIED, "%s, not a verified platform (verified: %s)" % (
        detail, ", ".join(SUPPORTED_PLATFORMS))


def _version_tuple(text):
    match = re.search(r"(\d+)\.(\d+)(?:\.(\d+))?", text or "")
    if not match:
        return None
    return tuple(int(part or 0) for part in match.groups())


def _git_version_check():
    git = shutil.which("git")
    if git is None:
        return MISSING, "not found on PATH; " + FALLBACKS["git-version"]
    try:
        result = subprocess.run([git, "--version"], shell=False, stdin=subprocess.DEVNULL,
                                capture_output=True, text=True, timeout=10, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return UNKNOWN, "found on PATH, version could not be determined"
    version = _version_tuple(result.stdout) if result.returncode == 0 else None
    if version is None:
        return UNKNOWN, "found on PATH, version could not be determined"
    shown = "%d.%d.%d" % version
    if version[:2] >= GIT_MINIMUM:
        return OK, "version %s, minimum %d.%d" % ((shown,) + GIT_MINIMUM)
    return UNVERIFIED, "version %s is older than %d.%d; %s" % (
        (shown,) + GIT_MINIMUM + (FALLBACKS["git-version"],))


def _read_small(path, limit=65536):
    """Text of a small regular file, or None."""
    try:
        if not path.is_file() or path.stat().st_size > limit:
            return None
        return path.read_text(encoding="utf-8", errors="replace")
    except (OSError, ValueError):
        return None


def _jdk_check():
    """The JDK version from the release file of JAVA_HOME, or of the JDK that
    holds the java on PATH. java itself is not run."""
    problem = _java_home_problem()
    if problem:
        return MISSING, "%s; %s" % (problem, FALLBACKS["jdk"])
    homes = []
    if os.environ.get("JAVA_HOME"):
        homes.append(Path(os.environ["JAVA_HOME"]))
    java = shutil.which("java")
    if java is not None:
        try:
            homes.append(Path(java).resolve().parent.parent)
        except (OSError, RuntimeError):
            pass
    if not homes:
        return MISSING, "no java on PATH and JAVA_HOME is not set; " + FALLBACKS["jdk"]
    for home in homes:
        text = _read_small(home / "release")
        match = re.search(r'^JAVA_VERSION="?([0-9][0-9._+a-z-]*)', text or "", re.MULTILINE)
        if match:
            raw = match.group(1)
            major = int(raw.split(".")[1] if raw.startswith("1.") and "." in raw
                        else re.match(r"\d+", raw).group(0))
            if major >= JDK_MINIMUM:
                return OK, "version %s, minimum %d" % (raw, JDK_MINIMUM)
            return UNSUPPORTED, "version %s is older than %d; %s" % (
                raw, JDK_MINIMUM, FALLBACKS["jdk"])
    return UNKNOWN, "a JDK is configured but its release file gives no version"


def _sdk_tool_check(tool, folder, executable, root=None):
    """Whether an SDK tool is installed, with the version its package records."""
    sdk, source, _ = _sdk_location(root)
    found, inaccessible = None, False
    if sdk is not None:
        for name in (executable, executable + ".exe"):
            try:
                present = (sdk / folder / name).is_file()
            except (OSError, ValueError):
                inaccessible = True
                continue
            if present:
                found = sdk / folder
                break
    on_path = shutil.which(executable)
    if found is None and on_path is None:
        if inaccessible:
            return MISSING, ("the %s directory of the Android SDK named by %s cannot be "
                             "accessed and it is not on PATH; %s"
                             % (folder, source, FALLBACKS[tool]))
        return MISSING, "not found in the Android SDK or on PATH; " + FALLBACKS[tool]
    version = None
    if found is not None:
        text = _read_small(found / "source.properties")
        match = re.search(r"^Pkg\.Revision\s*=\s*([0-9][0-9.]*)", text or "", re.MULTILINE)
        version = match.group(1) if match else None
    where = ("in the Android SDK named by %s" % source) if found is not None else "on PATH"
    if version:
        return OK, "found %s, version %s" % (where, version)
    return OK, "found %s, version not recorded" % where


def run_doctor(args):
    checks = doctor_checks(getattr(args, "tools", False), args.root)
    failed = [c for c in checks if c["required"] and c["status"] in FAILING]
    if args.format == "json":
        print(json.dumps({"schemaVersion": 1, "tool": "aat doctor",
                          "ok": not failed, "checks": checks},
                         indent=2, sort_keys=True, ensure_ascii=True))
    else:
        for check in checks:
            print("%s %s %s (%s)" % (
                check["id"], check["status"], check["detail"],
                "required" if check["required"] else "not required"))
        unverified = sum(c["status"] == UNVERIFIED for c in checks)
        print("summary: %d required prerequisite(s) not met, %d unverified"
              % (len(failed), unverified))
    return 3 if failed else 0


def run_inspect(args):
    inspector = _sibling("inspect_project")
    # Exit 0 whenever a profile is printed, whatever its support status.
    print(inspector.render(inspector.inspect(args.root), args.format))
    return 0


def run_detect(args):
    detector = _sibling("detect_project")
    # Exit 0 whenever a result is printed, whatever the archetype or health.
    print(detector.render(detector.detect(args.root), args.format))
    return 0


def _init(args):
    init = _sibling("init_project")
    try:
        report = init.run(args.root, dry_run=args.dry_run,
                          toolkit_version=toolkit_version(), toolkit_root=SCRIPTS.parent)
    except init.InitError as exc:
        raise InputError(str(exc)) from None
    except OSError:
        raise InputError("the project files cannot be written") from None
    return _emit(args, True, report, init.render_lines(report))


def aat_dir_problem(root):
    """Why ROOT/.aat cannot be used as the toolkit's directory, or None.

    The directory may be missing (it is created). Anything that exists there
    and is not a directory is refused, so the caller exits 2 instead of failing
    later while creating it. The message names no path.
    """
    try:
        info = os.lstat(Path(root) / ".aat")
    except FileNotFoundError:
        return None
    except OSError:
        return "ROOT/.aat cannot be read"
    if not stat.S_ISDIR(info.st_mode):
        return "ROOT/.aat exists and is not a directory"
    return None


def _check_default_store(store_module, root, path):
    """Refuse a default store that is, or sits behind, a symlink below the root.

    Runs before anything is created, so no directory appears outside the root.
    """
    refusal = store_module.StoreError(
        "the default store must be a regular path inside the project root")
    current = root
    for part in path.relative_to(root).parts:
        current = current / part
        if current.is_symlink():
            raise refusal
    problem = aat_dir_problem(root)
    if problem:
        raise store_module.StoreError(problem)
    try:
        inside = path.resolve().is_relative_to(root.resolve())
    except (OSError, RuntimeError):
        raise refusal from None
    if not inside:
        raise refusal


def _open_store(args):
    store_module = _sibling("runstore")
    if args.store:
        path = Path(args.store)
    else:
        root = Path(args.root)
        path = root / ".aat" / "runs.sqlite"
        _check_default_store(store_module, root, path)
    try:
        path.parent.mkdir(parents=True, exist_ok=True)
    except (FileExistsError, NotADirectoryError):
        raise store_module.StoreError(
            "the store directory exists and is not a directory") from None
    if path.exists() and not path.is_file():
        raise store_module.StoreError("the store exists and is not a regular file")
    return store_module, store_module.Store(path)


def _with_store(args, action):
    store_module = _sibling("runstore")
    try:
        module, store = _open_store(args)
        try:
            status = action(store)
        finally:
            store.close()
    except (store_module.StoreError, _sibling("intake").IntakeError) as exc:
        print("aat: %s" % exc, file=sys.stderr)
        return 2
    print(module.render(status, args.format))
    return 0


def run_run(args):
    if not args.dry_run:
        print("aat: only --dry-run is available; no worker is connected yet",
              file=sys.stderr)
        return 2
    if args.cost_ceiling < 0:
        print("aat: --cost-ceiling must not be negative", file=sys.stderr)
        return 2

    def action(store):
        item = _sibling("intake").load(args.fixture)
        run_id, _ = store.create(item, True, args.cost_ceiling)
        return store.execute(run_id)
    return _with_store(args, action)


def run_status(args):
    return _with_store(args, lambda store: store.status(args.run_id))


def run_pause(args):
    return _with_store(args, lambda store: store.pause(args.run_id))


def run_resume(args):
    return _with_store(args, lambda store: store.execute(args.run_id))


def run_cancel(args):
    return _with_store(args, lambda store: store.cancel(args.run_id))


# Workflow commands. Each is a thin layer over one module: it reads the
# inputs, calls the module and prints its result. Exit 0 when the result is
# good, 1 when the check it reports failed, 2 for an unusable input.

SHA = re.compile(r"^[0-9a-f]{40}$")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
MAX_INPUT_BYTES = 8 * 1024 * 1024


class InputError(Exception):
    """An input file or value that cannot be used. The message names no path."""


def _read_text(path, what):
    try:
        path = Path(path)
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise InputError("%s is too large" % what)
        return path.read_text(encoding="utf-8")
    except OSError:
        raise InputError("%s cannot be read" % what) from None
    except UnicodeDecodeError:
        raise InputError("%s is not UTF-8 text" % what) from None


def _read_json(path, what, kind=None):
    try:
        data = json.loads(_read_text(path, what), parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise InputError("%s is not valid JSON" % what) from None
    if kind is list and isinstance(data, dict):
        data = [data]
    if kind is list and not (isinstance(data, list)
                             and all(isinstance(d, dict) for d in data)):
        raise InputError("%s must be a list of objects" % what)
    if kind is dict and not isinstance(data, dict):
        raise InputError("%s must be an object" % what)
    return data


def _sha(value, option):
    if not isinstance(value, str) or not SHA.match(value):
        raise InputError("%s must be a full commit id" % option)
    return value


def _emit(args, ok, document, lines):
    if args.format == "json":
        body = dict(document, schemaVersion=1, tool="aat " + args.command, ok=ok)
        print(json.dumps(body, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        for line in lines:
            print(line)
    return 0 if ok else 1


def _guarded(action):
    """Run a workflow command; a refused input exits 2 with one line."""
    def handler(args):
        refusals = (InputError, _sibling("devicerunner").RunnerError,
                    _sibling("review").ReviewError, _sibling("scheduler").SchedulerError,
                    _sibling("worksource").WorkSourceError,
                    _sibling("ui_pipeline").UiInputError)
        try:
            return action(args)
        except refusals as exc:
            print("aat: %s" % exc, file=sys.stderr)
            return 2
    return handler


def _verify_options(args):
    options = {"timeout": args.timeout}
    if args.timeout < 1:
        raise InputError("--timeout must be at least 1")
    if args.result_glob is not None:
        problem = _sibling("verifier").result_glob_problem(args.result_glob)
        if problem:
            raise InputError("--result-glob: %s" % problem)
        options["pattern"] = args.result_glob
    return options


def _write_json(path, value):
    try:
        Path(path).write_text(json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True)
                              + "\n", encoding="utf-8")
    except OSError:
        raise InputError("--out cannot be written") from None


def _verify(args):
    verifier = _sibling("verifier")
    if not IDENT.match(args.criterion):
        raise InputError("--criterion is not a usable identifier")
    revision = _sha(args.revision, "--revision")
    result = verifier.verify(args.root, args.gradle_task, args.criterion, revision,
                             allow_dirty=args.allow_dirty, **_verify_options(args))
    if args.out:
        _write_json(args.out, result["evidence"])
    evidence = result["evidence"]
    lines = ["verdict %s" % result["verdict"]]
    if result["failureClass"]:
        lines.append("class %s" % result["failureClass"])
    lines += ["revision %s" % evidence["revision"], "exit code %s" % evidence["exitCode"],
              "executed tests %d" % evidence["executedTests"]]
    return _emit(args, result["verdict"] == verifier.PASSED, result, lines)


def _gate(args):
    verifier = _sibling("verifier")
    revision = _sha(args.revision, "--revision")
    records = _read_json(args.evidence, "evidence", list)
    claim = _read_json(args.claim, "claim", dict) if args.claim else None
    results = []
    for record in records:
        accepted, reasons = verifier.gate(record, revision, claim)
        results.append({"criterionId": record.get("criterionId"), "accepted": accepted,
                        "reasons": reasons})
    ok = bool(results) and all(r["accepted"] for r in results)
    lines = ["gate %s" % ("accepted" if ok else "rejected")]
    if not results:
        lines.append("no evidence record")
    for r in results:
        lines.append("%s %s%s" % (r["criterionId"], "accepted" if r["accepted"] else "rejected",
                                  (": " + "; ".join(r["reasons"])) if r["reasons"] else ""))
    return _emit(args, ok, {"accepted": ok, "records": results}, lines)


def _work_task(task):
    """The worker task and the verifier checks of a TaskSpec read from a file."""
    contracts = _sibling("contracts")
    if "schemaVersion" in task:
        if contracts.shape_problems("taskspec", task):
            raise InputError("task is not a valid TaskSpec")
    if not (isinstance(task.get("id"), str) and IDENT.match(task["id"])):
        raise InputError("task needs an id")
    paths = task.get("allowedPaths")
    if not (isinstance(paths, list) and paths and all(isinstance(p, str) for p in paths)):
        raise InputError("task needs allowedPaths")
    if any(contracts.path_problems(p) for p in paths):
        raise InputError("task has an unusable allowed path")
    protected = task.get("protectedPaths", [])
    if not (isinstance(protected, list) and all(isinstance(p, str) for p in protected)):
        raise InputError("task protectedPaths must be a list of strings")
    checks = []
    for check in task.get("checks") or []:
        if not isinstance(check, dict) or check.get("kind", "automatic") != "automatic":
            continue
        if not (isinstance(check.get("criterionId"), str) and isinstance(check.get("command"), str)):
            raise InputError("task has a check without criterionId or command")
        checks.append({"criterionId": check["criterionId"], "task": check["command"]})
    if not checks:
        raise InputError("task has no automatic check")
    criteria = task.get("criteria") or sorted({c["criterionId"] for c in checks})
    return ({"id": task["id"], "allowedPaths": list(paths), "protectedPaths": list(protected),
             "criteria": list(criteria)}, checks)


def _work(args):
    runner = _sibling("devicerunner")
    task, checks = _work_task(_read_json(args.task, "task", dict))
    patch = _read_text(args.patch, "patch")
    base = _sha(args.base, "--base") if args.base else None
    if args.max_repairs < 0:
        raise InputError("--max-repairs must not be negative")
    report, patch_out = runner.execute(args.root, task, patch, checks, base=base,
                                       max_repairs=args.max_repairs, **_verify_options(args))
    if args.out:
        try:
            runner.write_outputs(args.out, report, patch_out)
        except OSError:
            raise InputError("--out cannot be written") from None
    return _emit(args, report["status"] == runner.ACCEPTED, report,
                 runner.render(report, "text").splitlines())


def _review(args):
    review = _sibling("review")
    records = _read_json(args.evidence, "evidence", list)
    bundle = review.build_bundle(args.root, _sha(args.base, "--base"),
                                 _sha(args.head, "--head"), records)
    if args.out:
        try:
            review.write_bundle(args.root, bundle, args.out)
        except OSError:
            raise InputError("--out cannot be written") from None
    lines = ["ready %s" % ("yes" if bundle["ready"] else "no"),
             "files %d" % len(bundle["files"]),
             "evidence %d current, %d stale" % (len(bundle["evidence"]),
                                                 len(bundle["staleEvidence"]))]
    lines += ["problem %s" % p for p in bundle["evidenceProblems"]]
    return _emit(args, bundle["ready"], bundle, lines)


def _refine(args):
    refine = _sibling("refine")
    text = _read_text(args.story, "story")
    refined = refine.refine(text)
    tasks, problems = refine.plan_tasks(text)
    order = []
    if tasks:
        found, order = refine.check_plan([c["id"] for c in refined["criteria"]], tasks)
        problems += found
    ok = refined["status"] == "ready" and not problems
    lines = ["status %s" % refined["status"], "criteria %d" % len(refined["criteria"]),
             "tasks %d" % len(tasks)]
    lines += ["problem %s" % p for p in refined["problems"] + problems]
    if refined["question"]:
        lines.append("question %s" % refined["question"])
    if order:
        lines.append("order %s" % " ".join(order))
    return _emit(args, ok, {"story": refined, "tasks": tasks, "planProblems": problems,
                            "order": order}, lines)


def _schedule(args):
    scheduler = _sibling("scheduler")
    tasks = _read_json(args.tasks, "tasks", list)
    if any(not (isinstance(t.get("id"), str) and t["id"]) for t in tasks):
        raise InputError("every task needs an id")
    state = scheduler.Scheduler(tasks, args.lanes, args.heavy_slots)
    ready = state.ready()
    return _emit(args, True, {"ready": ready, "state": state.to_dict()},
                 ["ready %s" % (" ".join(ready) or "none")])


def _bindings(args):
    worksource = _sibling("worksource")
    config = _read_json(args.config, "config", dict)
    if args.advertised:
        problems = worksource.validate_bindings(
            config, _read_json(args.advertised, "advertised tools", dict))
    else:
        problems = worksource.check_config(config)
    return _emit(args, not problems, {"problems": problems},
                 ["bindings %s" % ("usable" if not problems else "not usable")]
                 + ["problem %s" % p for p in problems])


def _evaluate(args):
    evaluation = _sibling("evaluation")
    results = _read_json(args.results, "results", list)
    if args.incoming < 0:
        raise InputError("--incoming must not be negative")
    card = evaluation.scorecard(results, args.incoming, arm=args.arm)
    lines = ["arm %s" % card["arm"], "tasks %d" % card["tasks"],
             "eligible %d" % card["eligible"],
             "developer free completion %s" % card["developerFreeCompletion"],
             "false passes %d" % card["falsePasses"],
             "unauthorized actions %d" % card["unauthorizedActions"]]
    return _emit(args, True, {"scorecard": card}, lines)


def _device_matrix(args):
    matrix_module = _sibling("devicematrix")
    matrix = _read_json(args.matrix, "matrix", list)
    evidence = _read_json(args.evidence, "evidence", list)
    problems = matrix_module.check_matrix(matrix)
    if problems:
        raise InputError("matrix has %d problem(s)" % len(problems))
    result = matrix_module.evaluate(matrix, evidence, _sha(args.revision, "--revision"))
    lines = ["overall %s" % result["overall"]]
    if result["overallReason"]:
        lines.append("reason %s" % result["overallReason"])
    lines += ["%s %s%s" % (row, verdict, (": " + result["reasons"][row])
                           if result["reasons"][row] else "")
              for row, verdict in sorted(result["rows"].items())]
    return _emit(args, result["overall"] == matrix_module.PASSED, result, lines)


def _boundaries(args):
    boundaries = _sibling("boundaries")
    scripts = Path(args.root) / "scripts"
    if not scripts.is_dir():
        raise InputError("ROOT/scripts is not a directory")
    problems, checked, skipped = boundaries.check_tree(scripts)
    lines = ["boundaries %s" % ("respected" if not problems else "broken"),
             "checked %d script(s)" % len(checked)]
    lines += ["problem %s" % p for p in problems]
    return _emit(args, not problems, {"problems": problems, "checked": checked,
                                      "skipped": skipped}, lines)


class _ProjectReader:
    """Reads files named by a UI input, relative to --root and never outside it."""

    def __init__(self, root):
        self.root = Path(root).resolve()

    def _path(self, relative):
        problem = _sibling("ui_pipeline").relative_path_problem(relative)
        if problem:
            raise InputError("an input path %s" % problem)
        path = (self.root / relative).resolve()
        if path != self.root and self.root not in path.parents:
            raise InputError("an input path leaves the project")
        return path

    def exists(self, relative):
        return self._path(relative).is_file()

    def read(self, relative):
        path = self._path(relative)
        try:
            if path.stat().st_size > MAX_INPUT_BYTES:
                raise InputError("an image is too large")
            return path.read_bytes()
        except OSError:
            raise InputError("an image cannot be read") from None


def _ui(args):
    ui = _sibling("ui_pipeline")
    contract = ui.build_contract(_read_json(args.input, "input", dict), _ProjectReader(args.root))
    return _emit(args, contract["status"] == ui.READY, {"contract": contract},
                 ui.render_contract(contract))


def _ui_test(args):
    ui = _sibling("ui_pipeline")
    result = ui.ui_test_gate(_read_json(args.input, "input", dict))
    return _emit(args, result["ok"], {"result": result}, ui.render_ui_test(result))


def _visual_diff(args):
    ui = _sibling("ui_pipeline")
    result = ui.visual_diff(_read_json(args.input, "input", dict), _ProjectReader(args.root))
    return _emit(args, result["ok"], {"result": result}, ui.render_visual(result))


def _inventory(args):
    inventory = _sibling("inventory")
    try:
        document, problems = inventory.validate_root(args.root)
    except inventory.InventoryError as exc:
        raise InputError(str(exc)) from None
    filters = {"pack": args.pack, "status": args.status}
    summary = inventory.summarize(document, **filters)
    ok = not problems
    lines = ["inventory %s" % ("valid" if ok else "invalid"), "total %d" % summary["total"]]
    for group in ("kind", "pack", "status", "evidence", "origin"):
        lines += ["%s %s %d" % (group, name, count) for name, count in summary[group].items()]
    lines += ["problem %s %s: %s" % p for p in problems]
    return _emit(args, ok, {
        "catalog": inventory.CATALOG_PATH, "filters": filters, "summary": summary,
        "capabilities": inventory.listing(document, **filters),
        "problems": [p._asdict() for p in problems]}, lines)


HELP_TOPICS = ("commands", "discovery", "aliases", "evidence", "safety")
HELP_TEXT = {
    "commands": [
        "Plugin commands (type them in Claude Code):",
        "  /agent-toolkit-for-android:start    onboarding: packs, tools, project facts, first step",
        "  /agent-toolkit-for-android:doctor   prerequisites, tool versions and OS support",
        "  /agent-toolkit-for-android:help     this help",
        "  /agent-toolkit-for-android:find     ranked search by problem, name, alias or platform",
        "  /agent-toolkit-for-android:agents   list agents",
        "  /agent-toolkit-for-android:skills   list skills",
        "  /agent-toolkit-for-android:inspect  static profile of an Android project",
        "  /agent-toolkit-for-android:ui       screen contract from six kinds of UI input",
        "  /agent-toolkit-for-android:ui-test  UI interaction, accessibility and device gates",
        "  /agent-toolkit-for-android:visual-diff  screenshots against immutable references",
        "  /agent-toolkit-for-android:vibe     Vibe Mode preview of a prompt or brief, or a run's status",
        "Terminal equivalents: aat start, doctor --tools, help, find, agents, skills, inspect,",
        "ui, ui-test, visual-diff, vibe preview, vibe status.",
    ],
    "discovery": [
        "aat find ranks capabilities by problem statement, synonym, category, canonical",
        "name, alias, pack, kind and platform. Results are short routing summaries: ID,",
        "name, kind, pack, status, whether it is installed, the reasons and the invocation.",
        "Full instructions are loaded only for a selected capability:",
        "aat find --select NAME or aat show NAME. A planned capability shows its catalog",
        "entry only. aat find --all with no query browses every capability.",
        "--status installed or --status planned on find, agents and skills keeps the",
        "installed entries or every other one; a catalog status such as implemented",
        "also works.",
    ],
    "aliases": [
        "A legacy name or alias resolves to its canonical capability with a notice that",
        "names the canonical name. A consolidated capability resolves to the one that",
        "replaced it. The former plugin name android-agent-toolkit is accepted with a",
        "notice; the plugin is now agent-toolkit-for-android.",
    ],
    "evidence": [
        "Three evidence levels are kept apart: structurally valid (the validator passes),",
        "exercised in Claude (a real session invoked the asset) and verified on target",
        "(a consumer project built and ran). A planned capability has none of them.",
    ],
    "safety": [
        "start, doctor, help, find, show, agents, skills, inspect, ui, ui-test and",
        "visual-diff are read-only. They never run Gradle, the wrapper or a project script,",
        "and write no file. doctor asks claude, and with --tools git, for their version;",
        "nothing else is started. ui, ui-test and visual-diff open no network connection",
        "and treat text from designs as data.",
        "The intent shortcuts feature, fix and check, and build without --execute, only",
        "plan: they read the project statically and write no file. build --execute runs",
        "one task the verifier allows, on a clean git checkout.",
    ],
}


def _registry(args):
    registry = _sibling("registry")
    try:
        return registry, registry.Registry.from_root(args.root)
    except registry.RegistryError as exc:
        raise InputError(str(exc)) from None


def _help(args):
    registry = _sibling("registry")
    if args.topic is not None and args.topic not in HELP_TOPICS:
        raise InputError("unknown help topic (choose from %s)" % ", ".join(HELP_TOPICS))
    topics = [args.topic] if args.topic else list(HELP_TOPICS)
    lines = ["Agent Toolkit for Android %s" % toolkit_version(), ""]
    for topic in topics:
        lines.append("[%s]" % topic)
        lines += HELP_TEXT[topic]
        lines.append("")
    commands = registry.plugin_commands(args.root)
    return _emit(args, True, {"topics": topics,
                              "text": {topic: HELP_TEXT[topic] for topic in topics},
                              "commands": commands}, lines[:-1])


def _selection(args, registry_module, registry, name):
    try:
        detail = registry.select(name)
    except KeyError:
        suggestions = registry.search(name, limit=3)["results"]
        lines = ["no capability has that name, alias or ID"]
        lines += ["did you mean %s %s" % (r["id"], r["canonical_name"]) for r in suggestions]
        return _emit(args, False, {"selected": None, "suggestions": suggestions}, lines)
    except registry_module.RegistryError as exc:
        raise InputError(str(exc)) from None
    return _emit(args, True, {"selected": detail}, registry_module.render_detail(detail))


def _find(args):
    registry_module, registry = _registry(args)
    if args.select is not None:
        return _selection(args, registry_module, registry, args.select)
    if args.limit < 1:
        raise InputError("--limit must be at least 1")
    query = " ".join(args.query).strip()
    filters = {"kind": args.kind, "pack": args.pack, "platform": args.platform,
               "status": args.status, "category": args.category}
    if not query:
        if not args.show_all:
            raise InputError("give a QUERY, or --all to browse every capability")
        rows = registry.browse(**filters)
        return _emit(args, True, {"query": "", "filters": filters, "notices": [],
                                  "total": len(rows), "results": rows},
                     registry_module.render_listing(rows))
    result = registry.search(query, limit=10 ** 6 if args.show_all else args.limit, **filters)
    return _emit(args, True, result, registry_module.render_results(result))


def _show(args):
    registry_module, registry = _registry(args)
    return _selection(args, registry_module, registry, args.name)


def _listing(args):
    registry_module, registry = _registry(args)
    query = " ".join(args.query).strip()
    if query:
        result = registry.search(query, kind=args.kind, pack=args.pack, status=args.status,
                                 limit=10 ** 6)
        return _emit(args, True, result, registry_module.render_results(result))
    rows = registry.browse(kind=args.kind, pack=args.pack, status=args.status)
    filters = {"kind": args.kind, "pack": args.pack, "status": args.status}
    return _emit(args, True, {"query": "", "filters": filters, "notices": [],
                              "total": len(rows), "results": rows},
                 registry_module.render_listing(rows))


def _discovery_benchmark(args):
    registry_module, registry = _registry(args)
    try:
        dataset = registry_module.load_benchmark(args.root)
    except registry_module.RegistryError as exc:
        raise InputError(str(exc)) from None
    problems = registry_module.check_benchmark(dataset, {"capabilities": registry.entries})
    if problems:
        raise InputError("the benchmark dataset is invalid: %s" % problems[0].message)
    result = registry.benchmark(dataset)
    return _emit(args, result["passed"], result, registry_module.render_benchmark(result))


START_FIRST_STEPS = {
    True: (("android-inspect-project", "this directory holds a Gradle project; read its "
            "structure first"),
           ("android-architect", "then review its module boundaries before changing it")),
    False: (("android-select-architecture", "no Gradle project was found; choose and record "
             "an architecture before scaffolding"),
            ("android-architect", "or ask for a read-only recommendation first")),
}


def _start(args):
    _, registry = _registry_for_toolkit()
    inspector = _sibling("inspect_project")
    packs = []
    for pack in registry.routing["pack_platforms"]:
        # The same rows aat skills, aat agents and aat find --all list: a
        # consolidated entry is a former name of another capability, so it is
        # counted apart rather than as a capability of its own.
        members = registry.browse(pack=pack)
        installed = sum(1 for row in members if row["installed"])
        kinds = {}
        for row in members:
            kinds[row["kind"]] = kinds.get(row["kind"], 0) + 1
        consolidated = sum(1 for e in registry.entries
                           if e["pack"] == pack and e["id"] in registry.consolidated)
        # An optional pack is never part of the core install: its assets are
        # available after `aat packs enable`, so its state is "optional".
        state = ("installed" if pack == "core-android" else "optional") if installed \
            else "planned"
        packs.append({"pack": pack, "installed": installed, "planned": len(members) - installed,
                      "kinds": kinds, "consolidated": consolidated, "state": state})
    tools = [{"id": name, "status": status, "detail": detail}
             for name, (status, detail) in (
                 ("python", _python_check()), ("platform", _platform_check()),
                 ("git", _git_check()), ("java", _java_check()),
                 ("android-sdk", _android_sdk_check(args.root)),
                 ("claude", _claude_presence()))]
    profile = inspector.inspect(args.root)
    gradle = profile["workspace"]["gradleRoot"]
    android = gradle.get("status") == "detected"
    project = {"gradleProject": android, "supportStatus": profile["support"]["status"],
               "supportReasons": list(profile["support"]["reasons"]),
               "modules": len(profile.get("modules") or []),
               "findings": len(profile.get("findings") or [])}
    steps = []
    for name, reason in START_FIRST_STEPS[android]:
        resolution = registry.resolve(name)
        if resolution is None:
            continue
        row = registry.summary(resolution.entry)
        row["reason"] = reason
        steps.append(row)
    lines = ["toolkit %s %s" % (registry.plugin, toolkit_version())]
    for p in packs:
        detail = "%s; %d former name(s) resolve to them" % (
            ", ".join("%d %s" % (count, kind) for kind, count in sorted(p["kinds"].items())),
            p["consolidated"])
        if p["state"] == "optional":
            lines.append("pack %s optional (%d available, %d planned: %s); off by default, "
                         "enable with aat packs enable %s --root <project>"
                         % (p["pack"], p["installed"], p["planned"], detail, p["pack"]))
        else:
            lines.append("pack %s %s (%d installed, %d planned: %s)"
                         % (p["pack"], p["state"], p["installed"], p["planned"], detail))
    lines += ["tool %s %s %s" % (t["id"], t["status"], t["detail"]) for t in tools]
    lines.append("project gradle %s, support %s, %d module(s), %d finding(s)"
                 % ("found" if android else "not found", project["supportStatus"],
                    project["modules"], project["findings"]))
    for step in steps:
        lines.append("next %s: %s" % (step["invocation"] or step["canonical_name"],
                                      step["reason"]))
    lines.append("search /%s:find <problem>, or aat find <problem> in a terminal"
                 % registry.plugin)
    lines.append("nothing was changed and no build was run")
    return _emit(args, True, {"toolkit": {"name": registry.plugin,
                                          "version": toolkit_version()},
                              "packs": packs, "tools": tools, "project": project,
                              "nextSteps": steps}, lines)


def _registry_for_toolkit():
    """The registry of the toolkit holding this script (start takes a project
    root, not a toolkit root)."""
    registry = _sibling("registry")
    try:
        return registry, registry.Registry.from_root(SCRIPTS.parent)
    except registry.RegistryError as exc:
        raise InputError(str(exc)) from None



# Optional packs, performance comparison, workflow plans and patterns

def _pack_state(args, packs):
    return packs.state_path(args.root, args.state_dir)


def _packs(args):
    packs = _sibling("packs")
    state_file = _pack_state(args, packs)
    try:
        if args.action in ("info", "enable", "disable") and not args.pack:
            raise InputError("packs %s needs a PACK (one of %s)"
                             % (args.action, ", ".join(packs.PACK_IDS)))
        if args.pack is not None and args.pack not in packs.PACK_IDS:
            raise InputError("unknown pack (choose from %s)" % ", ".join(packs.PACK_IDS))
        if args.dry_run and args.action not in ("enable", "disable"):
            raise InputError("--dry-run applies to enable and disable only")
        if args.action in ("enable", "disable") and not args.state_dir:
            problem = aat_dir_problem(args.root)
            if problem:
                raise InputError(problem)
        if args.action == "list":
            manifests, problems = packs.load_all(args.toolkit)
            enabled = packs.enabled_packs(packs.load_state(state_file))
            rows = [packs.summary(m, pid, pid in enabled) for pid, m in sorted(manifests.items())]
            lines = ["pack %s %s %s (%s, default %s) agents %d skills %d platforms %s"
                     % (r["id"], r["version"], "enabled" if r["enabled"] else "disabled",
                        r["name"], "on" if r["defaultEnabled"] else "off", len(r["agents"]),
                        len(r["skills"]), ", ".join(r["platforms"])) for r in rows]
            lines.append("%d pack(s); the core install includes none of them" % len(rows))
            return _emit(args, not problems, {"packs": rows,
                                              "problems": [p._asdict() for p in problems]},
                         lines)
        if args.action == "info":
            manifest, problems = packs.load_manifest(args.toolkit, args.pack)
            if manifest is None:
                raise InputError("pack %s has no usable manifest" % args.pack)
            enabled = args.pack in packs.enabled_packs(packs.load_state(state_file))
            row = packs.summary(manifest, args.pack, enabled)
            row.update({"description": manifest.get("description"),
                        "toolPermissions": manifest.get("tool_permissions"),
                        "provenance": manifest.get("provenance"),
                        "isolation": manifest.get("isolation"),
                        "capabilities": packs.capabilities_of(manifest)})
            lines = ["pack %s %s (%s)" % (row["id"], row["version"], row["name"]),
                     row["description"] or "",
                     "enabled %s, default %s" % ("yes" if enabled else "no",
                                                 "on" if row["defaultEnabled"] else "off"),
                     "platforms %s; targets %s" % (", ".join(row["platforms"]),
                                                   ", ".join(row["targets"])),
                     "agents %s" % (", ".join(row["agents"]) or "none"),
                     "skills %s" % ", ".join(row["skills"]),
                     "workflows %s" % ", ".join(row["workflows"]),
                     "tools allowed %s; denied %s"
                     % (", ".join(row["toolPermissions"]["allowed"]),
                        ", ".join(row["toolPermissions"]["denied"])),
                     "license %s, notice required %s"
                     % (row["provenance"]["license"],
                        "yes" if row["provenance"]["notice_required"] else "no")]
            return _emit(args, True, {"pack": row}, lines)
        if args.action == "enable":
            report = packs.enable(args.toolkit, args.root, args.pack, state_file, args.dry_run)
        elif args.action == "disable":
            report = packs.disable(args.root, args.pack, state_file, args.dry_run)
        elif args.action == "status":
            rows = packs.status(args.toolkit, args.root, state_file)
            lines = []
            for row in rows:
                lines.append("pack %s %s" % (row["pack"], "enabled" if row["enabled"]
                                             else "disabled"))
                lines += ["  %s %s" % (f["state"], f["path"]) for f in row["files"]]
            ok = all(f["state"] == "ok" for r in rows if r["enabled"] for f in r["files"])
            return _emit(args, ok, {"packs": rows}, lines)
        else:
            routing = _sibling("registry").load_routing(args.toolkit)
            problems = packs.validate(args.toolkit, args.pack, routing.get("pack_platforms"))
            lines = ["packs %s" % ("valid" if not problems else "invalid")]
            lines += ["problem %s %s: %s" % (p.code, p.where, p.message) for p in problems]
            return _emit(args, not problems, {"problems": [p._asdict() for p in problems]},
                         lines)
    except packs.PackError as exc:
        raise InputError(str(exc)) from None
    except OSError:
        raise InputError("the pack files or the project cannot be written") from None
    lines = ["%s %s%s" % (args.action, args.pack, " (dry run)" if args.dry_run else "")]
    lines += ["  %s %s" % (c["action"], c["path"]) for c in report["changes"]]
    if report.get("note"):
        lines.append(report["note"])
    return _emit(args, True, report, lines)


def _perf_record(args):
    perf = _sibling("perfcompare")
    try:
        if args.macrobenchmark:
            metrics = perf.from_macrobenchmark(_read_json(args.macrobenchmark, "benchmark result",
                                                          dict))
        else:
            metrics = _read_json(args.input, "samples", dict).get("metrics") or []
        if args.git_sha is not None and not SHA.match(args.git_sha):
            raise InputError("--git-sha must be a full commit id")
        environment = perf.capture_environment(args.device, args.abi, args.variant,
                                               args.git_sha, args.root)
        measurement = perf.record(args.label, metrics, environment)
    except perf.PerfError as exc:
        raise InputError(str(exc)) from None
    _write_json(args.out, measurement)
    lines = ["recorded %s: %d metric(s) at %s" % (measurement["label"],
                                                   len(measurement["metrics"]),
                                                   environment["gitSha"] or "unknown revision")]
    for metric in measurement["metrics"]:
        stats = perf.summarize(metric["samples"])
        lines.append("%s %s median %s p95 %s n %d" % (metric["name"], metric["unit"],
                                                      stats["median"], stats["p95"], stats["n"]))
    return _emit(args, True, {"measurement": measurement}, lines)


def _perf_compare(args):
    perf = _sibling("perfcompare")
    try:
        baseline = perf.load_set(_read_json(args.baseline, "baseline", dict), "baseline")
        candidate = perf.load_set(_read_json(args.candidate, "candidate", dict), "candidate")
        settings = _read_json(args.thresholds, "thresholds", dict) if args.thresholds else {}
        if args.strict_environment:
            settings = dict(settings, strictEnvironment=True)
        result = perf.compare(baseline, candidate, perf.thresholds_from(settings))
    except perf.PerfError as exc:
        raise InputError(str(exc)) from None
    ok = result["verdict"] == perf.PASS or (result["verdict"] == perf.WARN
                                            and not args.fail_on_warn)
    return _emit(args, ok, {"comparison": result}, perf.render(result))


def _workflow_plan(args):
    flows = _sibling("specialist_workflows")
    try:
        if args.workflow == "W08":
            if not args.log and not args.input:
                raise InputError("W08 needs --log FILE (and optionally --input facts)")
            text = _read_text(args.log, "build log") if args.log else ""
            facts = _read_json(args.input, "input", dict) if args.input else {}
            if not args.log:
                text = str(facts.pop("log", ""))
            plan = flows.plan_w08(text, facts)
        elif args.workflow in ("W09", "W10"):
            if not args.input:
                raise InputError("%s needs --input FILE" % args.workflow)
            spec = _read_json(args.input, "input", dict)
            plan = flows.plan_w09(spec) if args.workflow == "W09" else flows.plan_w10(spec)
        else:
            packs = _sibling("packs")
            state = packs.load_state(packs.state_path(args.root, args.state_dir))
            plan = flows.plan_w14(args.toolkit, packs.enabled_packs(state), dict(os.environ),
                                  args.root)
    except (flows.WorkflowError, _sibling("packs").PackError) as exc:
        raise InputError(str(exc)) from None
    return _emit(args, plan["ok"], {"plan": plan}, flows.render(plan))


# Whether a pattern record reached its goal: exit 0 when true, 1 otherwise.
# Keep one entry per orchestration_patterns.PATTERNS name.
PATTERN_OK = {
    "evaluator_optimizer": lambda r: r["accepted"],
    "generator_critic": lambda r: r["approved"],
    "mapreduce": lambda r: r["complete"],
    "blackboard": lambda r: r["converged"],
    "hierarchical_team": lambda r: True,
    "adaptive_model_routing": lambda r: not r["refused"],
    "consensus_and_voting": lambda r: r["consensus"],
    "peer_to_peer_collaboration": lambda r: r["converged"],
}


def _pattern(args):
    patterns = _sibling("orchestration_patterns")
    orchestrator = _sibling("orchestrator")
    if args.action == "list":
        rows = [dict(meta, name=name) for name, meta in sorted(patterns.PATTERNS.items())]
        lines = ["%s %s: %s; stop when %s" % (r["priority"], r["name"], r["summary"], r["stop"])
                 for r in rows]
        return _emit(args, True, {"patterns": rows}, lines)
    if not args.input:
        raise InputError("pattern %s needs --input FILE" % args.action)
    spec = _read_json(args.input, "input", dict)
    try:
        if args.action == "route":
            chosen, reason = patterns.select_pattern(spec)
            decision = patterns.route_model(spec.get("task", spec), spec.get("budgetUnits"))
            result = {"pattern": chosen, "reason": reason, "modelRoute": decision}
            lines = ["pattern %s: %s" % (chosen, reason)] + patterns.render(decision)[1:]
            return _emit(args, not decision["refused"], result, lines)
        if args.name not in patterns.PATTERNS:
            raise InputError("pattern run needs NAME (one of %s)"
                             % ", ".join(sorted(patterns.PATTERNS)))
        result = orchestrator.run_pattern(args.name, spec)
    except (patterns.PatternError, orchestrator.OrchestratorError) as exc:
        raise InputError(str(exc)) from None
    ok = PATTERN_OK[args.name](result)
    return _emit(args, ok, {"result": result}, patterns.render(result))


def _fast_path(args):
    fast_path = _sibling("fast_path")
    problem = root_problem(args.root)
    if problem:
        raise InputError(problem)
    registry_module, registry = _registry_for_toolkit()
    try:
        text = fast_path.check_request(args.request)
        candidates = registry.search(text, limit=FAST_PATH_CANDIDATES)["results"]
        result = fast_path.evaluate(text, candidates, args.max_files, plugin=registry.plugin)
    except fast_path.FastPathError as exc:
        raise InputError(str(exc)) from None
    return _emit(args, result["eligible"], result, fast_path.render(result))


FAST_PATH_CANDIDATES = 5


run_init = _guarded(_init)
run_start = _guarded(_start)
run_help = _guarded(_help)
run_find = _guarded(_find)
run_show = _guarded(_show)
run_listing = _guarded(_listing)
run_discovery_benchmark = _guarded(_discovery_benchmark)
run_verify = _guarded(_verify)
run_gate = _guarded(_gate)
run_work = _guarded(_work)
run_review = _guarded(_review)
run_refine = _guarded(_refine)
run_schedule = _guarded(_schedule)
run_bindings = _guarded(_bindings)
run_evaluate = _guarded(_evaluate)
run_device_matrix = _guarded(_device_matrix)
run_boundaries = _guarded(_boundaries)
run_ui = _guarded(_ui)
run_ui_test = _guarded(_ui_test)
run_visual_diff = _guarded(_visual_diff)
run_inventory = _guarded(_inventory)
run_packs = _guarded(_packs)
run_perf_record = _guarded(_perf_record)
run_perf_compare = _guarded(_perf_compare)
run_workflow_plan = _guarded(_workflow_plan)
run_pattern = _guarded(_pattern)
run_fast_path = _guarded(_fast_path)


# Intent shortcuts: build, feature, fix and check (DX-04)

def _shortcut(action):
    def run(args):
        shortcuts = _sibling("cli_shortcuts")
        try:
            report = action(args, shortcuts)
        except shortcuts.ShortcutError as exc:
            raise InputError(str(exc)) from None
        return _emit(args, report["ok"], {"shortcut": report}, shortcuts.render(report))
    return _guarded(run)


def _build(args, shortcuts):
    return shortcuts.plan_build(args.root, task=args.task, execute=args.execute)


def _feature(args, shortcuts):
    _, registry = _registry_for_toolkit()
    return shortcuts.plan_feature(args.root, args.request, registry=registry)


def _fix(args, shortcuts):
    log_text = _read_text(args.log, "log") if args.log else None
    _, registry = _registry_for_toolkit()
    return shortcuts.plan_fix(args.root, args.request, log_text=log_text, registry=registry)


def _check(args, shortcuts):
    _, registry = _registry_for_toolkit()
    return shortcuts.run_check(args.root, registry=registry)


run_build = _shortcut(_build)
run_feature = _shortcut(_feature)
run_fix = _shortcut(_fix)
run_check = _shortcut(_check)


# Security, reliability, evaluation and release readiness

def _toolkit_root(args):
    root = Path(args.root)
    for required in (".claude-plugin/plugin.json", "scripts", "catalog"):
        if not (root / required).exists():
            raise InputError("ROOT is not a toolkit root: %s is missing" % required)
    return root


def run_studio_config(args):
    """Print the Android Studio presets. Nothing is written or started."""
    studio = _sibling("studio_config")
    print(studio.render(studio.build(args.root), args.format))
    return 0


def _security_audit(args):
    audit = _sibling("security_audit")
    report = audit.run_security_audit(_toolkit_root(args), write=args.write_manifests)
    return _emit(args, report["ok"], report, audit.render_text(report))


def _reliability_drills(args):
    reliability = _sibling("reliability")
    report = reliability.run_drills(_toolkit_root(args))
    return _emit(args, report["ok"], report, reliability.render_text(report))


def _eval_scorecard(args):
    harness = _sibling("eval_harness")
    registry_module = _sibling("registry")
    try:
        report = harness.run_harness(_toolkit_root(args))
    except registry_module.RegistryError as exc:
        raise InputError(str(exc)) from None
    return _emit(args, report["ok"], report, harness.render_text(report))


def _validator_gate(root):
    argv = [sys.executable, "-I", str(SCRIPTS / "validate_toolkit.py"), "--root=" + str(root),
            "--format", "json"]
    try:
        done = subprocess.run(argv, stdout=subprocess.PIPE, stderr=subprocess.DEVNULL,
                              timeout=600, check=False)
        body = json.loads(done.stdout.decode("utf-8"))
        summary = body.get("summary") or {}
    except (OSError, ValueError, subprocess.SubprocessError, AttributeError):
        return {"status": "fail", "detail": "the validator did not produce a report"}
    errors, warnings = summary.get("errors"), summary.get("warnings")
    passed = done.returncode == 0 and body.get("ok") is True and errors == 0 and warnings == 0
    return {"status": "pass" if passed else "fail",
            "detail": "%s error(s), %s warning(s), file set %s"
                      % (errors, warnings, body.get("fileSet"))}


def _release_readiness(args):
    root = _toolkit_root(args)
    release = _sibling("release")
    results = {"validator": _validator_gate(root)}
    problems, checked, _ = _sibling("boundaries").check_tree(root / "scripts")
    results["boundaries"] = {"status": "fail" if problems else "pass",
                             "detail": "%d script(s) checked, %d problem(s)"
                                       % (len(checked), len(problems))}
    audit = _sibling("security_audit").run_security_audit(root)
    results["security-audit"] = {
        "status": "pass" if audit["ok"] else "fail",
        "detail": "%d of %d checks passed" % (audit["summary"]["passed"],
                                              audit["summary"]["total"])}
    drills = _sibling("reliability").run_drills(root)
    results["reliability-drills"] = {
        "status": "pass" if drills["ok"] and drills["falsePasses"] == 0 else "fail",
        "detail": "%d drill(s), %d case(s), %d false pass(es)"
                  % (len(drills["drills"]), drills["cases"], drills["falsePasses"])}
    try:
        scorecard = _sibling("eval_harness").run_harness(root)
    except _sibling("registry").RegistryError as exc:
        raise InputError(str(exc)) from None
    results["evaluation"] = {
        "status": "pass" if scorecard["ok"] else "fail",
        "detail": "%d task(s) per arm, gates %s" % (
            scorecard["tasks"] - len(scorecard["notRun"]) - len(scorecard["unscored"]),
            ", ".join("%s=%s" % (k, "pass" if v else "fail")
                      for k, v in sorted(scorecard["gates"].items())))}
    distribution = release.check_distribution(root, toolkit_version())
    results["marketplace-distribution"] = release.distribution_gate(distribution)
    links = release.check_markdown_links(root)
    results["docs-links"] = {
        "status": "pass" if links["ok"] else "fail",
        "detail": "%d file(s), %d relative link(s), %d broken%s" % (
            links["files"], links["links"], len(links["problems"]),
            "".join("; %s:%d %s" % (p["file"], p["line"], p["target"])
                    for p in links["problems"][:5]))}
    report = release.evaluate_release_readiness(results)
    report["toolkitVersion"] = toolkit_version()
    report["distribution"] = distribution
    lines = ["release readiness: automated gates %s; release NOT authorized"
             % ("passed" if report["automatedReady"] else "failed"),
             "toolkit version %s" % report["toolkitVersion"]]
    lines += ["automated %s %s: %s" % (g["status"].upper(), g["id"], g["detail"])
              for g in report["automatedGates"]]
    lines += ["manual PENDING %s: %s" % (g["id"], g["title"]) for g in report["manualGates"]]
    lines += ["autoPublish false; publishBlocked true; stopped before: %s"
              % ", ".join(report["stoppedBefore"]),
              "next step: %s" % report["nextStep"]]
    return _emit(args, report["automatedReady"], report, lines)


def _onboarding_benchmark(args):
    benchmark = _sibling("onboarding_benchmark")
    if not 1 <= args.runs <= benchmark.MAX_RUNS:
        raise InputError("--runs must be from 1 to %d" % benchmark.MAX_RUNS)
    report = benchmark.run_series(_toolkit_root(args), runs=args.runs)
    report["toolkitVersion"] = toolkit_version()
    return _emit(args, report["ok"], report, benchmark.render_series_text(report))


run_security_audit = _guarded(_security_audit)
run_reliability_drills = _guarded(_reliability_drills)
run_eval_scorecard = _guarded(_eval_scorecard)
run_release_readiness = _guarded(_release_readiness)
run_onboarding_benchmark = _guarded(_onboarding_benchmark)

# Orchestration. The run store lies outside the project; see docs/cli.md.

ORCHESTRATION_MODES = ("quick", "standard", "thorough", "enterprise")
STORE_DIR_NAME = "agent-toolkit-for-android"


class _Unavailable(Exception):
    """A missing prerequisite: exit 3."""


def default_store():
    base = os.environ.get("XDG_STATE_HOME") or os.path.join(
        os.path.expanduser("~"), ".local", "state")
    return Path(base) / STORE_DIR_NAME / "orchestrator"


def _orchestration_store(args):
    checkpoint = _sibling("checkpoint")
    path = Path(args.store) if args.store else default_store()
    try:
        resolved, root = path.resolve(), Path(args.root).resolve()
    except (OSError, RuntimeError):
        raise InputError("--store cannot be resolved") from None
    if resolved == root or resolved.is_relative_to(root):
        raise InputError("--store must lie outside the project root")
    worktree = getattr(args, "worktree", None)
    if worktree:
        try:
            work = Path(worktree).resolve()
        except (OSError, RuntimeError):
            raise InputError("--worktree cannot be resolved") from None
        if work == root or work.is_relative_to(root):
            raise InputError("--worktree must lie outside the project root")
    if path.exists() and not path.is_dir():
        raise InputError("--store exists and is not a directory")
    try:
        return checkpoint.RunStore(path)
    except OSError:
        raise InputError("--store cannot be created") from None


def _capabilities():
    runtime = _sibling("runtime")
    try:
        registry = _sibling("registry").Registry.from_root(SCRIPTS.parent)
    except Exception:  # noqa: BLE001 - the catalog is optional context here
        registry = None

    def resolve(role):
        name = runtime.ROLES[role]["capability"]
        found = registry.resolve(name) if registry else None
        if found is None:
            return {"name": name, "status": "not in the catalog",
                    "note": "the role uses its built-in instructions"}
        entry = found.entry
        note = "" if entry["status"] == "implemented" else \
            "the catalog entry is missing; the role uses its built-in instructions"
        return {"id": entry["id"], "name": entry["canonical_name"], "status": entry["status"],
                "note": note}
    return resolve


def _runtime_for(args, name):
    runtime = _sibling("runtime")
    if name == "stub":
        script = _read_json(args.stub_script, "stub script", dict) if args.stub_script else {}
        return runtime.StubRuntime(script)
    if not args.live:
        raise InputError("the claude runtime starts real sessions; add --live to allow it")
    if os.environ.get("CI"):
        raise InputError("live sessions are refused when CI is set")
    executable = args.claude or shutil.which("claude")
    if not executable or not Path(executable).is_file():
        raise _Unavailable("claude is not installed or not on PATH")
    redactor = runtime.Redactor([(str(Path(args.root).resolve()), "<project>"),
                                 (str(args.worktree or ""), "<worktrees>")])
    return runtime.ClaudeCodeRuntime(executable, redactor=redactor,
                                     stream_events=bool(getattr(args, "stream_events", False)))


def _orchestrator(args, runtime_impl, store):
    orchestrator = _sibling("orchestrator")
    redactor = getattr(runtime_impl, "redactor", None) or _sibling("runtime").Redactor(
        [(str(Path(args.root).resolve()), "<project>")])
    return orchestrator.Orchestrator(
        store, runtime_impl, inspector=_sibling("inspect_project").inspect,
        capabilities=_capabilities(), workroot=getattr(args, "worktree", None),
        redactor=redactor, binder=_binder(args.root))


def _binder(root):
    """The capability binder of this toolkit for the project at `root`, or None
    when the catalog cannot be loaded; declared capabilities then block."""
    registry = _sibling("registry")
    try:
        return registry.CapabilityBinder.from_root(SCRIPTS.parent,
                                                   registry.project_enabled_packs(root))
    except Exception:  # noqa: BLE001 - an unusable catalog leaves the binder out
        return None


def _budget_overrides(args):
    return {"maxCalls": args.max_calls, "maxSeconds": args.max_seconds,
            "maxCostUsd": args.max_cost_usd, "maxTokens": args.max_tokens}


def _run_exit(state):
    if state["state"] in ("completed", "waiting_approval", "paused"):
        return 0
    if state["state"] == "blocked":
        return 3
    return 1


def _orchestration(action):
    """Run an orchestration command; refusals exit 2, a missing prerequisite 3."""
    def handler(args):
        orchestrator = _sibling("orchestrator")
        refusals = (InputError, orchestrator.OrchestratorError,
                    _sibling("checkpoint").CheckpointError)
        try:
            return action(args)
        except refusals as exc:
            print("aat: %s" % exc, file=sys.stderr)
            return 2
        except _Unavailable as exc:
            print("aat: %s" % exc, file=sys.stderr)
            return 3
    return handler


def _print_state(args, state, exit_code=None):
    print(_sibling("orchestrator").render(state, args.format, tool="aat " + args.command))
    return _run_exit(state) if exit_code is None else exit_code


def _orchestrate(args):
    orchestrator = _sibling("orchestrator")
    if args.plan_sha256 is not None:
        _read_text(args.plan, "plan")
        digest = hashlib.sha256(Path(args.plan).read_bytes()).hexdigest()
        if digest != args.plan_sha256.strip().lower():
            raise InputError("the plan file has SHA-256 %s, not the agreed %s; show the "
                             "changed plan to the user again" % (digest, args.plan_sha256))
    plan, problems = orchestrator.load_plan(_read_json(args.plan, "plan", dict))
    if problems:
        for problem in problems:
            print("aat: plan: %s" % problem, file=sys.stderr)
        raise InputError("the plan has %d problem(s)" % len(problems))
    store = _orchestration_store(args)
    runner = _orchestrator(args, _runtime_for(args, args.runtime), store)
    overrides = dict(_budget_overrides(args), concurrency=args.concurrency,
                     maxAttempts=args.max_attempts)
    state = runner.start(args.root, plan, args.mode, overrides, pattern=args.pattern,
                         require_approval=args.require_approval)
    return _print_state(args, state)


def _orchestrate_resume(args):
    store = _orchestration_store(args)
    name = store.load_recovering(args.run_id)[0]["runtime"]
    if args.runtime and args.runtime != name:
        raise InputError("the run was started with the %s runtime" % name)
    runner = _orchestrator(args, _runtime_for(args, name), store)
    return _print_state(args, runner.resume(args.root, args.run_id, _budget_overrides(args)))


def _orchestrate_status(args):
    store = _orchestration_store(args)
    runner = _sibling("orchestrator").Orchestrator(store, _sibling("runtime").StubRuntime())
    return _print_state(args, runner.status(args.run_id, args.root), 0)


def _orchestrate_control(action):
    def run(args):
        store = _orchestration_store(args)
        runner = _sibling("orchestrator").Orchestrator(store, _sibling("runtime").StubRuntime())
        return _print_state(args, runner.control(args.run_id, action), 0)
    return run


def _orchestrate_approve(args):
    if not re.fullmatch(r"[0-9a-f]{64}", args.digest or ""):
        raise InputError("--digest must be a SHA-256 in lowercase hex")
    store = _orchestration_store(args)
    runner = _sibling("orchestrator").Orchestrator(store, _sibling("runtime").StubRuntime())
    return _print_state(args, runner.approve(args.root, args.run_id, args.digest))


def _baseline_compare(args):
    orchestrator = _sibling("orchestrator")
    store = _orchestration_store(args)
    records = []
    for run_id in (args.baseline, args.candidate):
        record = store.record(run_id)
        if not isinstance(record, dict):
            raise InputError("no record for run %s" % run_id)
        records.append(record)
    result = orchestrator.compare(*records)
    print(orchestrator.render_comparison(result, args.format))
    return 0 if result["comparable"] else 1


run_orchestrate = _orchestration(_orchestrate)
run_orchestrate_resume = _orchestration(_orchestrate_resume)
run_orchestrate_status = _orchestration(_orchestrate_status)
run_orchestrate_pause = _orchestration(_orchestrate_control("pause"))
run_orchestrate_cancel = _orchestration(_orchestrate_control("cancel"))
run_orchestrate_approve = _orchestration(_orchestrate_approve)
run_baseline_compare = _orchestration(_baseline_compare)


def _local_identity():
    """User names and literal values of this machine that an export must not hold."""
    names, values = set(), set()
    for variable in ("USER", "USERNAME", "LOGNAME"):
        if os.environ.get(variable):
            names.add(os.environ[variable])
    home = os.path.expanduser("~")
    if home and home not in ("~", "/"):
        values.add(home)
        names.add(Path(home).name)
    node = platform.node()
    if node:
        values.add(node)
    return sorted(n for n in names if n), sorted(v for v in values if v)


def run_export_run(args):
    """Export a run recording; a refusal exits 2 and a failed redaction scan exits 1."""
    exporter = _sibling("exporter")
    checkpoint = _sibling("checkpoint")
    refusals = (InputError, exporter.ExportError, exporter.recorder.RecorderError)
    try:
        if not checkpoint.RUN_ID.match(args.run_id or ""):
            raise InputError("RUN_ID is not a run id")
        store = Path(args.store) if args.store else default_store()
        directory = store / "runs" / args.run_id / exporter.recorder.DIRECTORY
        if not (directory / exporter.recorder.EVENTS).is_file():
            raise InputError("the run has no recording in that store")
        if args.refresh_summary:
            exporter.recorder.refresh_summary(directory)
        names, values = _local_identity()
        values += [str(store.resolve()), str(Path(args.root).resolve())]
        manifest = exporter.export_run(
            directory, args.out, usernames=names + list(args.username),
            private_values=values + list(args.redact_value),
            custom_patterns=list(args.redact_pattern), env=dict(os.environ),
            private_roots=[store])
    except exporter.ExportRedactionError as exc:
        print("aat: %s; see %s in the output directory" % (exc, exporter.REPORT),
              file=sys.stderr)
        return 1
    except refusals as exc:
        print("aat: %s" % exc, file=sys.stderr)
        return 2
    except OSError:
        print("aat: the export could not be written", file=sys.stderr)
        return 2
    files = manifest["files"]
    return _emit(args, True, {"manifest": manifest},
                 ["exported run %s: %d files, redaction verification %s"
                  % (manifest["source_run_id"], len(files) + 1, manifest["verification"])]
                 + ["  %s  %s" % (f["sha256"], f["name"]) for f in files]
                 + ["  (export-manifest.json lists the checksums above)"])


# Vibe Mode. The run directory lies outside the project; see docs/vibe-mode.md.

VIBE_MODES = ("new", "existing")


def default_vibe_root():
    return default_store().parent / "vibe"


def _vibe_runtime(args, name):
    if args.worktree:
        try:
            work, root = Path(args.worktree).resolve(), Path(args.root).resolve()
        except (OSError, RuntimeError):
            raise InputError("--worktree cannot be resolved") from None
        if work == root or work.is_relative_to(root):
            raise InputError("--worktree must lie outside the project root")
    runtime_impl = _runtime_for(args, name)
    return runtime_impl, (lambda store: _orchestrator(args, runtime_impl, store))


def _vibe_answers(args):
    """The answers of `aat vibe answer`: one from the options or a list from a file."""
    if args.answers_file:
        if args.question_id or args.answer is not None or args.option:
            raise InputError("give --answers-file or --question-id with --answer or --option")
        data = _read_json(args.answers_file, "answers file")
        if isinstance(data, dict) and set(data) == {"answers"}:
            data = data["answers"]
        if not (isinstance(data, list) and all(isinstance(d, dict) for d in data)):
            raise InputError("the answers file must be a list of objects")
        out = []
        for item in data:
            if not set(item) <= {"question_id", "answer", "option_id", "text"} or \
                    not isinstance(item.get("question_id"), str):
                raise InputError("each answer needs question_id and answer or option_id")
            if "answer" in item:
                if set(item) != {"question_id", "answer"}:
                    raise InputError("an answer gives answer or option_id, not both")
                out.append({"question_id": item["question_id"], "answer": item["answer"]})
            elif "option_id" in item:
                value = {"option_id": item["option_id"]}
                if "text" in item:
                    value["text"] = item["text"]
                out.append({"question_id": item["question_id"], "answer": value})
            else:
                raise InputError("each answer needs answer or option_id")
        return out
    if not args.question_id or (args.answer is None and not args.option):
        raise InputError("give --question-id with --answer or --option, or --answers-file")
    value = args.answer if args.answer is not None else {"option_id": args.option}
    return [{"question_id": args.question_id, "answer": value}]


def _vibe_emit(args, ok, document, lines):
    if args.format == "json":
        body = dict(document, schemaVersion=1, tool="aat vibe " + args.vibe_action, ok=ok)
        print(json.dumps(body, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        for line in lines:
            print(line)
    return 0 if ok else 1


def _vibe_state(args, vibe, state, run_dir, extra=None):
    document = vibe.document(state)
    document["runDir"] = str(Path(run_dir).resolve()) if run_dir else None
    document.update(extra or {})
    ok = state["state"] != vibe.FAILED
    return _vibe_emit(args, ok, document, vibe.render_text(document, args.vibe_action))


def _vibe(args):
    vibe = _sibling("vibe")
    action = args.vibe_action
    if action == "preview":
        state = vibe.preview(root=args.root, mode=args.mode, prompt=args.prompt,
                             brief=args.brief, preset=args.preset, owner=args.owner,
                             delegates=args.delegate, check_task=args.check_task)
        return _vibe_state(args, vibe, state, None, {"preview": True})
    if action == "start":
        run_id = vibe.new_run_id("%s\0%s\0%s" % (args.prompt or "", args.brief or "", args.mode))
        run_dir = Path(args.run_dir) if args.run_dir else default_vibe_root() / run_id
        runtime_impl = factory = None
        if args.execute:
            runtime_impl, factory = _vibe_runtime(args, args.runtime)
        state = vibe.start(root=args.root, run_dir=run_dir, mode=args.mode, prompt=args.prompt,
                           brief=args.brief, preset=args.preset, owner=args.owner,
                           delegates=args.delegate, execute=args.execute,
                           check_task=args.check_task, runtime_impl=runtime_impl,
                           runner_factory=factory, run_id=run_id)
        return _vibe_state(args, vibe, state, run_dir)
    if action == "answer":
        state = vibe.answer(args.run_dir, _vibe_answers(args), respondent=args.respondent,
                            role=args.role, revision=args.revision)
        return _vibe_state(args, vibe, state, args.run_dir)
    if action == "resume":
        runtime_impl = factory = None
        if args.execute:
            runtime_impl, factory = _vibe_runtime(args, args.runtime)
        state = vibe.resume(args.run_dir, root=args.root, execute=args.execute,
                            runtime_impl=runtime_impl, runner_factory=factory)
        return _vibe_state(args, vibe, state, args.run_dir)
    if action == "amend":
        state, changed = vibe.amend(args.run_dir, prompt=args.prompt, brief=args.brief,
                                    add=args.add_requirement, remove=args.remove_requirement,
                                    out_of_scope=args.out_of_scope)
        return _vibe_state(args, vibe, state, args.run_dir, {"changed": changed})
    if action == "status":
        document = vibe.status(args.run_dir)
        document["runDir"] = str(Path(args.run_dir).resolve())
        return _vibe_emit(args, document["state"] != vibe.FAILED, document,
                          vibe.render_text(document, "status"))
    names, values = _local_identity()
    manifest = vibe.export(args.run_dir, args.out, usernames=names + list(args.username),
                           private_values=values + [str(Path(args.root).resolve())]
                           + list(args.redact_value),
                           custom_patterns=list(args.redact_pattern), env=dict(os.environ))
    files = manifest["files"]
    return _vibe_emit(args, True, {"manifest": manifest},
                      ["exported Vibe Mode run %s: %d files, redaction verification %s"
                       % (manifest["source_run_id"], len(files) + 1, manifest["verification"])]
                      + ["  %s  %s" % (f["sha256"], f["name"]) for f in files]
                      + ["  (export-manifest.json lists the checksums above)"])


def run_vibe(args):
    """Run a Vibe Mode action; refusals exit 2, a missing prerequisite 3."""
    vibe = _sibling("vibe")
    exporter = _sibling("exporter")
    refusals = (InputError, vibe.VibeError, exporter.ExportError,
                exporter.recorder.RecorderError, _sibling("checkpoint").CheckpointError)
    try:
        return _vibe(args)
    except exporter.ExportRedactionError as exc:
        print("aat: %s; see %s in the output directory" % (exc, exporter.REPORT),
              file=sys.stderr)
        return 1
    except (_Unavailable, vibe.VibeUnavailable) as exc:
        print("aat: %s" % exc, file=sys.stderr)
        return 3
    except refusals as exc:
        print("aat: %s" % exc, file=sys.stderr)
        return 2
    except OSError:
        if getattr(args, "vibe_action", None) in ("preview", "status"):
            print("aat: the Vibe Mode input could not be read", file=sys.stderr)
        else:
            print("aat: the Vibe Mode run directory could not be written", file=sys.stderr)
        return 2

# (name, handler, summary, [(option, keyword arguments)]). Every command also
# takes --root and --format.
WORKFLOW_COMMANDS = (
    ("verify", run_verify, "run one allowed Gradle task and print sealed evidence", [
        ("--gradle-task", {"required": True, "metavar": "TASK", "help": "Gradle task to run"}),
        ("--criterion", {"required": True, "metavar": "ID", "help": "criterion it proves"}),
        ("--revision", {"required": True, "metavar": "SHA", "help": "commit to test"}),
        ("--timeout", {"type": int, "default": 1800, "metavar": "N",
                       "help": "seconds before the task is stopped (default: 1800)"}),
        ("--result-glob", {"metavar": "GLOB", "help": "result files to read"}),
        ("--allow-dirty", {"action": "store_true", "help": "test a checkout with local edits"}),
        ("--out", {"metavar": "FILE", "help": "also write the evidence record here"})]),
    ("gate", run_gate, "accept or reject evidence for a revision", [
        ("--evidence", {"required": True, "metavar": "FILE", "help": "evidence record(s), JSON"}),
        ("--revision", {"required": True, "metavar": "SHA", "help": "expected commit"}),
        ("--claim", {"metavar": "FILE", "help": "a worker's claim, JSON, compared only"})]),
    ("work", run_work, "apply a patch for one task in a worktree, verify and gate it", [
        ("--task", {"required": True, "metavar": "FILE", "help": "TaskSpec, JSON"}),
        ("--patch", {"required": True, "metavar": "FILE", "help": "unified diff to apply"}),
        ("--base", {"metavar": "SHA", "help": "base commit (default: HEAD)"}),
        ("--max-repairs", {"type": int, "default": 0, "metavar": "N",
                           "help": "extra attempts (default: 0)"}),
        ("--timeout", {"type": int, "default": 1800, "metavar": "N",
                       "help": "seconds per check (default: 1800)"}),
        ("--result-glob", {"metavar": "GLOB", "help": "result files to read"}),
        ("--out", {"metavar": "DIR", "help": "write report.json, evidence.json, patch.diff"})]),
    ("review", run_review, "build a review bundle for two commits", [
        ("--base", {"required": True, "metavar": "SHA", "help": "base commit"}),
        ("--head", {"required": True, "metavar": "SHA", "help": "head commit"}),
        ("--evidence", {"required": True, "metavar": "FILE", "help": "evidence record(s), JSON"}),
        ("--out", {"metavar": "DIR", "help": "write patch.diff, bundle.json, summary.md"})]),
    ("refine", run_refine, "check a story and its task plan", [
        ("--story", {"required": True, "metavar": "FILE", "help": "Markdown story"})]),
    ("schedule", run_schedule, "list the tasks that may start now", [
        ("--tasks", {"required": True, "metavar": "FILE", "help": "tasks, JSON list"}),
        ("--lanes", {"type": int, "default": 2, "metavar": "N",
                     "help": "implementation slots (default: 2)"}),
        ("--heavy-slots", {"type": int, "default": 1, "metavar": "N",
                           "help": "build or device slots (default: 1)"})]),
    ("bindings", run_bindings, "check a work source binding file", [
        ("--config", {"required": True, "metavar": "FILE", "help": "binding file, JSON"}),
        ("--advertised", {"metavar": "FILE", "help": "tools servers advertise, JSON"})]),
    ("evaluate", run_evaluate, "print the scorecard of held-out task results", [
        ("--results", {"required": True, "metavar": "FILE", "help": "results, JSON list"}),
        ("--incoming", {"required": True, "type": int, "metavar": "N",
                        "help": "number of all incoming stories"}),
        ("--arm", {"default": "aat", "metavar": "NAME", "help": "arm to score (default: aat)"})]),
    ("device-matrix", run_device_matrix, "judge a device matrix for one revision", [
        ("--matrix", {"required": True, "metavar": "FILE", "help": "matrix rows, JSON list"}),
        ("--evidence", {"required": True, "metavar": "FILE", "help": "device evidence, JSON"}),
        ("--revision", {"required": True, "metavar": "SHA", "help": "commit judged"})]),
    ("boundaries", run_boundaries, "check the import boundaries of ROOT/scripts", []),
    ("ui", run_ui, "normalize a screen request from up to six UI sources into a contract", [
        ("--input", {"required": True, "metavar": "FILE",
                     "help": "screen request, JSON; its paths are relative to --root"})]),
    ("ui-test", run_ui_test, "judge the UI interaction, accessibility and device gates", [
        ("--input", {"required": True, "metavar": "FILE", "help": "UI test request, JSON"})]),
    ("visual-diff", run_visual_diff, "compare renders with immutable reference images", [
        ("--input", {"required": True, "metavar": "FILE",
                     "help": "visual diff spec, JSON; its paths are relative to --root"})]),
)


# Entry point

def _run(argv):
    args = build_parser().parse_args(argv)
    problem = root_problem(args.root)
    if problem is not None:
        print("aat: %s" % problem, file=sys.stderr)
        return 2
    return args.handler(args)


def main(argv=None) -> int:
    try:
        try:
            return _run(argv)
        finally:
            sys.stdout.flush()
    except Exception as exc:  # noqa: BLE001 - the documented failure guard
        # The class name only: the text may hold a path or other private data.
        print("aat: internal error (%s)" % exc.__class__.__name__, file=sys.stderr)
        try:
            _sibling("stdio_guard").drop_unwritable_stdout()
        except Exception:  # noqa: BLE001 - the exit code must still be 3
            pass
        return 3


if __name__ == "__main__":
    raise SystemExit(main())
