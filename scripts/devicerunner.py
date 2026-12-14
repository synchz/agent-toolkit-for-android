#!/usr/bin/env python3
"""Run one story through refinement, the worker and the verifier on a checkout.

Usage:
    python scripts/devicerunner.py --checkout PATH --config FILE --story FILE
        --out DIR [--patch FILE] [--base SHA] [--format text|json]

The runner needs no network and no model. The worker step is scripted: the
patch comes from `--patch`, or from the `edits` of the config, and is proposed
unchanged on every attempt. The story is checked with `refine` and gives the
task and its `allowedPaths`. The worker applies the patch in its own worktree
of the checkout, commits it and asks the verifier to run each configured
check, a Gradle task such as `:app:connectedDebugAndroidTest`, on that commit.
Every evidence record then goes through `verifier.gate`. The checkout itself
is never changed.

Config (JSON)::

    {"version": 1,
     "taskId": "T1",                       (optional when the story has one task)
     "checks": [{"criterionId": "C1", "task": ":app:connectedDebugAndroidTest"}],
     "edits": [{"path": "dir/File.md", "content": "text\\n"}],   (or --patch)
     "protectedPaths": [],                 (optional, added to the worker defaults)
     "resultGlob": "**/build/outputs/androidTest-results/connected/**/TEST-*.xml",
     "allowedTasks": ["^:app:connected[A-Za-z]*AndroidTest$"],   (optional)
     "timeoutSeconds": 1800, "maxRepairs": 0}

`--out DIR` receives `report.json`, `evidence.json` (the sealed records) and
`patch.diff`.

Exit codes: 0 every criterion has accepted evidence, 1 the story needs input,
the task failed or the gate rejected evidence, 2 usage or input error,
3 internal error.
"""

from __future__ import annotations

import argparse
import difflib
import json
import os
import posixpath
import re
import sys
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
if str(SCRIPTS) not in sys.path:
    sys.path.insert(0, str(SCRIPTS))

import gitenv  # noqa: E402
import refine  # noqa: E402
import verifier  # noqa: E402
import worker  # noqa: E402

FORMATS = ("text", "json")
IDENT = re.compile(r"^[A-Za-z0-9][A-Za-z0-9._-]{0,63}$")
SHA = re.compile(r"^[0-9a-f]{40}$")
MAX_INPUT_BYTES = 1024 * 1024
CONFIG_KEYS = {"version", "taskId", "checks", "edits", "protectedPaths", "resultGlob",
               "allowedTasks", "timeoutSeconds", "maxRepairs"}
ACCEPTED, REJECTED, NEEDS_INPUT = "accepted", "rejected", "needs_input"


class RunnerError(Exception):
    """Unusable input. The message names no path and quotes no input."""


# Input

def read_text(path, what):
    try:
        path = Path(path)
        if path.stat().st_size > MAX_INPUT_BYTES:
            raise RunnerError("%s is too large" % what)
        return path.read_text(encoding="utf-8")
    except OSError:
        raise RunnerError("%s cannot be read" % what) from None
    except UnicodeDecodeError:
        raise RunnerError("%s is not UTF-8 text" % what) from None


def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


def read_json(path, what):
    try:
        return json.loads(read_text(path, what), parse_constant=_reject_constant)
    except (ValueError, RecursionError):
        raise RunnerError("%s is not valid JSON" % what) from None


def _bad_path(path):
    return (not isinstance(path, str) or not path or path.startswith("/") or "\\" in path
            or ".." in path.split("/") or posixpath.normpath(path) != path)


def check_config(config):
    """Problems of a runner config. Empty means it can be used."""
    if not isinstance(config, dict) or config.get("version") != 1:
        return ["version must be 1"]
    found = ["unknown key %s" % k for k in sorted(set(config) - CONFIG_KEYS)]
    checks = config.get("checks")
    if not isinstance(checks, list) or not checks:
        found.append("checks must be a non empty list")
    else:
        for index, check in enumerate(checks):
            if not (isinstance(check, dict) and isinstance(check.get("criterionId"), str)
                    and IDENT.match(check["criterionId"])
                    and isinstance(check.get("task"), str) and check["task"]):
                found.append("check %d needs a criterionId and a task" % index)
    for index, edit in enumerate(config.get("edits") or []):
        if not (isinstance(edit, dict) and not _bad_path(edit.get("path"))
                and isinstance(edit.get("content"), str)):
            found.append("edit %d needs a relative path and a content string" % index)
    for key in ("protectedPaths", "allowedTasks"):
        value = config.get(key, [])
        if not (isinstance(value, list) and all(isinstance(v, str) and v for v in value)):
            found.append("%s must be a list of strings" % key)
    for pattern in config.get("allowedTasks") or []:
        try:
            re.compile(pattern)
        except (re.error, TypeError):
            found.append("allowedTasks holds an invalid pattern")
    if "resultGlob" in config and not (isinstance(config["resultGlob"], str)
                                       and config["resultGlob"]):
        found.append("resultGlob must be a string")
    for key, minimum in (("timeoutSeconds", 1), ("maxRepairs", 0)):
        value = config.get(key, minimum)
        if not isinstance(value, int) or isinstance(value, bool) or value < minimum:
            found.append("%s must be an integer of at least %d" % (key, minimum))
    if "taskId" in config and not (isinstance(config["taskId"], str)
                                   and IDENT.match(config["taskId"])):
        found.append("taskId is not a usable identifier")
    return found


def plan_task(story_text, task_id=None):
    """(refined story, task) from a story. The task is None when input is needed."""
    refined = refine.refine(story_text)
    if refined["status"] != "ready":
        return refined, None
    tasks, problems = refine.plan_tasks(story_text)
    problems += refine.check_plan([c["id"] for c in refined["criteria"]], tasks)[0]
    if problems:
        raise RunnerError("the story's task plan has %d problem(s)" % len(problems))
    if task_id is None:
        if len(tasks) != 1:
            raise RunnerError("the story has %d tasks; name one with taskId" % len(tasks))
        return refined, tasks[0]
    chosen = [t for t in tasks if t["id"] == task_id]
    if not chosen:
        raise RunnerError("the story has no task with the configured taskId")
    return refined, chosen[0]


# Scripted worker step

def git_head(checkout):
    done = gitenv.run(checkout, "rev-parse", "--verify", "HEAD^{commit}",
                      capture_output=True, text=True, timeout=60)
    sha = done.stdout.strip()
    if done.returncode != 0 or not SHA.match(sha):
        raise RunnerError("the checkout has no readable HEAD commit")
    return sha


def _base_text(checkout, base, path):
    """The file at `base`, or None when it does not exist there."""
    done = gitenv.run(checkout, "cat-file", "-p", "%s:%s" % (base, path),
                      capture_output=True, timeout=60)
    if done.returncode != 0:
        return None
    try:
        return done.stdout.decode("utf-8")
    except UnicodeDecodeError:
        raise RunnerError("an edited file is not UTF-8 text") from None


def edits_patch(checkout, base, edits):
    """A git patch that writes each edit's content to its path, against `base`."""
    parts = []
    for edit in edits:
        path, content = edit["path"], edit["content"]
        if content and not content.endswith("\n"):
            content += "\n"
        old = _base_text(checkout, base, path)
        if old is not None and old and not old.endswith("\n"):
            raise RunnerError("an edited file does not end with a line break")
        new_lines = content.splitlines(keepends=True)
        if old is None:
            header = ["diff --git a/%s b/%s\n" % (path, path), "new file mode 100644\n",
                      "--- /dev/null\n", "+++ b/%s\n" % path]
            old_lines = []
        else:
            header = ["diff --git a/%s b/%s\n" % (path, path),
                      "--- a/%s\n" % path, "+++ b/%s\n" % path]
            old_lines = old.splitlines(keepends=True)
        body = list(difflib.unified_diff(old_lines, new_lines, n=3))[2:]
        if body:
            parts.append("".join(header + body))
    if not parts:
        raise RunnerError("the edits change nothing")
    return "".join(parts)


def scripted_proposer(patch_text):
    """A proposer that returns the same patch on every attempt."""
    def propose(task, feedback):
        return patch_text
    return propose


def checks_verifier(checks, collected, **options):
    """A `verify(worktree, head)` for the worker that runs every check in order.

    It stops at the first check that does not pass and reports that one; the
    evidence of every check that ran is kept in `collected[head]`.
    """
    def verify(worktree, head):
        results = []
        for check in checks:
            result = verifier.verify(worktree, check["task"], check["criterionId"], head,
                                     **options)
            results.append(result)
            if result["verdict"] != verifier.PASSED:
                break
        collected[head] = [r["evidence"] for r in results]
        return results[-1]
    return verify


def execute(checkout, task, patch_text, checks, *, base=None, max_repairs=0,
            workroot=None, **verify_options):
    """Run the worker with a scripted patch and gate its evidence.

    Returns `(report, patch)`. `report["status"]` is `accepted` only when the
    worker verified the task and every criterion of the task has evidence the
    gate accepts at the task's head.
    """
    base = base or git_head(checkout)
    collected = {}
    outcome = worker.run_task(checkout, base, task, scripted_proposer(patch_text),
                              checks_verifier(checks, collected, **verify_options),
                              max_repairs=max_repairs, workroot=workroot)
    heads = [a["head"] for a in outcome["attempts"] if a.get("head")]
    head = outcome["head"] or (heads[-1] if heads else "")
    evidence = collected.get(head, [])
    gates = []
    for record in evidence:
        accepted, reasons = verifier.gate(record, head)
        gates.append({"criterionId": record.get("criterionId"), "accepted": accepted,
                      "reasons": reasons})
    proven = {g["criterionId"] for g in gates if g["accepted"]}
    missing = sorted(set(task.get("criteria", [])) - proven)
    accepted = (outcome["status"] == worker.VERIFIED and bool(gates)
                and all(g["accepted"] for g in gates) and not missing)
    report = {"schemaVersion": 1, "tool": "devicerunner", "taskId": task["id"],
              "allowedPaths": list(task["allowedPaths"]), "base": base, "head": head,
              "status": ACCEPTED if accepted else REJECTED,
              "worker": {"status": outcome["status"], "reason": outcome["reason"],
                         "attempts": outcome["attempts"]},
              "gate": gates, "unprovenCriteria": missing, "evidence": evidence}
    return report, outcome["patch"]


def write_outputs(out_dir, report, patch):
    out = Path(out_dir)
    out.mkdir(parents=True, exist_ok=True)
    (out / "report.json").write_text(render(report, "json") + "\n", encoding="utf-8")
    (out / "evidence.json").write_text(
        json.dumps(report.get("evidence", []), indent=2, sort_keys=True, ensure_ascii=True)
        + "\n", encoding="utf-8")
    (out / "patch.diff").write_text(patch or "", encoding="utf-8")


def render(report, fmt):
    if fmt == "json":
        return json.dumps(report, indent=2, sort_keys=True, ensure_ascii=True)
    lines = ["status %s" % report["status"]]
    if report.get("taskId"):
        lines.append("task %s" % report["taskId"])
    if report.get("head"):
        lines.append("head %s" % report["head"])
    if report.get("worker"):
        lines.append("worker %s%s" % (report["worker"]["status"],
                                      (": " + report["worker"]["reason"])
                                      if report["worker"]["reason"] else ""))
    for gate in report.get("gate", []):
        lines.append("gate %s %s%s" % (gate["criterionId"],
                                       "accepted" if gate["accepted"] else "rejected",
                                       (": " + "; ".join(gate["reasons"]))
                                       if gate["reasons"] else ""))
    if report.get("question"):
        lines.append("question %s" % report["question"])
    return "\n".join(lines)


def verify_options(config, runner=None):
    options = {"timeout": config.get("timeoutSeconds", 1800)}
    if config.get("resultGlob"):
        options["pattern"] = config["resultGlob"]
    if config.get("allowedTasks"):
        options["allowed"] = tuple(config["allowedTasks"])
    if runner is not None:
        options["runner"] = runner
    return options


def run(checkout, config, story_text, out_dir, patch_text=None, base=None, runner=None,
        workroot=None):
    """The whole runner on parsed inputs. Returns `(code, report)`."""
    problems = check_config(config)
    if problems:
        raise RunnerError("config: " + "; ".join(problems))
    if base is not None and not SHA.match(base):
        raise RunnerError("--base must be a full commit id")
    refined, task = plan_task(story_text, config.get("taskId"))
    if task is None:
        report = {"schemaVersion": 1, "tool": "devicerunner", "status": NEEDS_INPUT,
                  "question": refined["question"], "problems": refined["problems"]}
        write_outputs(out_dir, report, "")
        return 1, report
    checks = config["checks"]
    unchecked = sorted(set(task["criteria"]) - {c["criterionId"] for c in checks})
    if unchecked:
        raise RunnerError("no check is configured for criterion %s" % ", ".join(unchecked))
    task = dict(task, protectedPaths=list(config.get("protectedPaths") or []))
    base = base or git_head(checkout)
    if patch_text is None:
        if not config.get("edits"):
            raise RunnerError("give --patch or edits in the config")
        patch_text = edits_patch(checkout, base, config["edits"])
    report, patch = execute(checkout, task, patch_text, checks, base=base,
                            max_repairs=config.get("maxRepairs", 0), workroot=workroot,
                            **verify_options(config, runner))
    write_outputs(out_dir, report, patch)
    return (0 if report["status"] == ACCEPTED else 1), report


# Command line

class _Parser(argparse.ArgumentParser):
    def error(self, message):
        self.exit(2, "devicerunner: usage error (see --help)\n")


def build_parser():
    parser = _Parser(prog="devicerunner", description=__doc__.split("\n\n")[0])
    parser.add_argument("--checkout", required=True, metavar="PATH",
                        help="git checkout of the Android project")
    parser.add_argument("--config", required=True, metavar="FILE", help="runner config (JSON)")
    parser.add_argument("--story", required=True, metavar="FILE", help="Markdown story")
    parser.add_argument("--out", required=True, metavar="DIR", help="directory for the evidence")
    parser.add_argument("--patch", metavar="FILE", help="patch to propose instead of the edits")
    parser.add_argument("--base", metavar="SHA", help="base commit (default: HEAD)")
    parser.add_argument("--format", choices=FORMATS, default="text")
    return parser


def main(argv=None):
    args = build_parser().parse_args(argv)
    try:
        if not os.path.isdir(args.checkout):
            raise RunnerError("the checkout is not a directory")
        config = read_json(args.config, "config")
        story = read_text(args.story, "story")
        patch = read_text(args.patch, "patch") if args.patch else None
        code, report = run(args.checkout, config, story, args.out, patch, args.base)
    except RunnerError as exc:
        print("devicerunner: %s" % exc, file=sys.stderr)
        return 2
    except Exception as exc:  # noqa: BLE001 - the documented failure guard
        print("devicerunner: internal error (%s)" % exc.__class__.__name__, file=sys.stderr)
        return 3
    print(render(report, args.format))
    return code


if __name__ == "__main__":
    raise SystemExit(main())
