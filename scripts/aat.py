#!/usr/bin/env python3
"""Minimal command line for android-agent-toolkit. No Claude session needed.

Usage:
    python scripts/aat.py --version
    python scripts/aat.py validate --root PATH [--format text|json]
    python scripts/aat.py doctor --root PATH [--format text|json]
    python scripts/aat.py inspect --root PATH [--format text|json]

Nothing is written, installed or fetched. Commands, statuses and exit codes
are described in docs/cli.md.

Exit codes:
    0  success
    1  validation findings indicate failure
    2  invalid usage or configuration
    3  missing prerequisite, or an execution or environment error
"""

from __future__ import annotations

import argparse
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
    if re.fullmatch(r"argument --[a-z]+: expected one argument", message):
        return message
    if message.startswith("argument --format: invalid choice"):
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


def build_parser():
    parser = _Parser(
        prog="aat",
        description="Check the android-agent-toolkit from a terminal.",
        formatter_class=argparse.RawDescriptionHelpFormatter,
        epilog="usage of each command:\n"
               "  aat validate --root PATH [--format text|json]\n"
               "  aat doctor --root PATH [--format text|json]\n"
               "  aat inspect --root PATH [--format text|json]\n"
               "  aat run --root PATH --fixture FILE --dry-run [--cost-ceiling N] [--store FILE]\n"
               "  aat status|pause|resume|cancel --root PATH [--store FILE] RUN_ID\n"
               "  aat refine --root PATH --story FILE [--format text|json]\n"
               "  aat verify --root PATH --task TASK --criterion ID --expect-sha SHA\n"
               "             [--timeout SECONDS] [--allow-dirty] [--prefix ARG ...]\n")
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
             "project directory to inspect")):
        command = commands.add_parser(name, help=summary, description=summary)
        command.add_argument("--root", required=True, metavar="PATH", help=root_help)
        command.add_argument("--format", choices=FORMATS, default="text",
                             help="output format (default: text)")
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
    refine = commands.add_parser("refine", help="check a local story and say if it is ready",
                                 description="check a local story and say if it is ready")
    refine.add_argument("--root", required=True, metavar="PATH", help="project directory")
    refine.add_argument("--story", required=True, metavar="FILE", help="local Markdown story")
    refine.add_argument("--format", choices=FORMATS, default="text",
                        help="output format (default: text)")
    refine.set_defaults(handler=run_refine)
    verify = commands.add_parser(
        "verify", help="run one allowed Gradle task and print a verdict",
        description="run one allowed Gradle task through the project wrapper and decide "
                    "the verdict from the exit code, result files and tested revision")
    verify.add_argument("--root", required=True, metavar="PATH", help="project directory")
    verify.add_argument("--task", required=True, metavar="TASK", help="Gradle task, such as :app:testDebugUnitTest")
    verify.add_argument("--criterion", required=True, metavar="ID", help="criterion the check covers")
    verify.add_argument("--expect-sha", required=True, metavar="SHA", dest="expect_sha",
                        help="full commit id that must be the checked out head")
    verify.add_argument("--timeout", type=int, default=1800, metavar="SECONDS",
                        help="time limit in seconds (default: 1800)")
    verify.add_argument("--allow-dirty", action="store_true", dest="allow_dirty",
                        help="allow uncommitted changes in the tree")
    verify.add_argument("--prefix", action="append", default=[], metavar="ARG",
                        help="command to put before the wrapper, one argument per option")
    verify.add_argument("--format", choices=FORMATS, default="text",
                        help="output format (default: text)")
    verify.set_defaults(handler=run_verify)
    return parser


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


def _claude_check():
    path = shutil.which("claude")
    if path is None:
        return MISSING, "not found on PATH; needed for plugin use"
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


def _android_sdk_check():
    """Report whether an Android SDK directory is configured. Paths are not echoed."""
    for name in ("ANDROID_HOME", "ANDROID_SDK_ROOT"):
        value = os.environ.get(name)
        if value and os.path.isdir(value):
            return OK, "directory named by %s exists" % name
        if value:
            return MISSING, "%s names a directory that does not exist" % name
    return MISSING, "neither ANDROID_HOME nor ANDROID_SDK_ROOT is set; needed to build an app"


def _java_check():
    if shutil.which("java") is None and not os.environ.get("JAVA_HOME"):
        return MISSING, "no java on PATH and JAVA_HOME is not set; needed to build an app"
    return OK, "java found"


def doctor_checks():
    """The ordered checks. A bad root has already exited 2."""
    results = (
        ("python", True, _python_check()),
        ("platform", False, _platform_check()),
        ("root", True, (OK, "is a readable directory")),
        ("git", False, _git_check()),
        ("android-sdk", False, _android_sdk_check()),
        ("java", False, _java_check()),
        ("claude", True, _claude_check()),
    )
    return [{"id": name, "required": required, "status": status, "detail": detail}
            for name, required, (status, detail) in results]


def run_doctor(args):
    checks = doctor_checks()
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
    path.parent.mkdir(parents=True, exist_ok=True)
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


MAX_STORY_BYTES = 256 * 1024


def run_refine(args):
    refiner = _sibling("refine")
    try:
        story = Path(args.story)
        if story.stat().st_size > MAX_STORY_BYTES:
            raise ValueError("story is too large")
        text = story.read_text(encoding="utf-8")
    except (OSError, ValueError):
        print("aat: story cannot be read", file=sys.stderr)
        return 2
    result = refiner.refine(text)
    if args.format == "json":
        print(json.dumps(dict(result, tool="aat refine"), indent=2, sort_keys=True,
                         ensure_ascii=True))
    else:
        print("status %s" % result["status"])
        for problem in result["problems"]:
            print("problem %s" % problem)
        if result["question"]:
            print("question %s" % result["question"])
    return 0 if result["status"] == "ready" else 1


def run_verify(args):
    verifier = _sibling("verifier")
    if args.timeout < 1:
        print("aat: --timeout must be positive", file=sys.stderr)
        return 2
    result = verifier.verify(args.root, args.task, args.criterion, args.expect_sha,
                             timeout=args.timeout, prefix=tuple(args.prefix),
                             allow_dirty=args.allow_dirty)
    if args.format == "json":
        print(verifier.render(dict(result, tool="aat verify")))
    else:
        evidence = result["evidence"]
        print("verdict %s%s" % (result["verdict"],
                                " (%s)" % result["failureClass"] if result["failureClass"] else ""))
        print("revision %s" % evidence["revision"])
        print("executed-tests %d" % evidence["executedTests"])
    return 0 if result["verdict"] == "passed" else 1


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
