#!/usr/bin/env python3
"""Opt-in live smoke test of the toolkit plugin in real Claude Code sessions.

Usage:
    python scripts/live_smoke.py
    python scripts/live_smoke.py --toolkit PATH --expect-revision SHA \\
        --evidence-dir DIR --live

Without --live it prints the plan and the limits and starts no process. With a
non-empty CI environment variable it refuses. Live use is for maintainers and
never runs in CI; it makes model calls that cost money.

The run clones the toolkit at the expected revision into a new temporary
directory, generates a small Android-shaped consumer project there (not
buildable, no Gradle is run), installs the plugin with the documented local
marketplace commands, runs the checks L0 to L6, removes the plugin, writes
redacted evidence to --evidence-dir and deletes the temporary directory. No
permission bypass option exists and no extra argument reaches claude.

Exit codes:
    0  PASS
    1  FAIL
    2  usage error, live mode not enabled, or CI is set
    3  BLOCKED, ERROR or INCOMPLETE
"""

from __future__ import annotations

import argparse
import getpass
import hashlib
import importlib.util
import json
import os
import platform
import re
import shutil
import signal
import socket
import stat
import subprocess
import sys
import tempfile
import time
from datetime import datetime, timezone
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent

# -- Names of what is tested ---------------------------------------------------

PLUGIN = "agent-toolkit-for-android"
MARKETPLACE = "agent-toolkit-for-android"
PLUGIN_ID = PLUGIN + "@" + MARKETPLACE
SKILL = PLUGIN + ":android-select-architecture"
AGENT = PLUGIN + ":android-architect"
SKILL_REFERENCE = (".claude/skills/android-select-architecture/references/"
                   "clean-architecture.md")
ASSET_PATHS = (".claude/skills/android-select-architecture",
               ".claude/agents/android-architect.md",
               ".claude-plugin/plugin.json",
               ".claude-plugin/marketplace.json")
MODEL = "sonnet"

# -- Statuses and exit codes ---------------------------------------------------

PASS, FAIL, BLOCKED, ERROR, NOT_RUN = "PASS", "FAIL", "BLOCKED", "ERROR", "NOT_RUN"
INCOMPLETE = "INCOMPLETE"
CHECK_IDS = ("L0", "L1", "L2", "L3", "L4a", "L4b", "L5", "L6")
EXIT_PASS, EXIT_FAIL, EXIT_USAGE, EXIT_OTHER = 0, 1, 2, 3

# -- Estimated limits (not billing caps) ---------------------------------------

SESSION_TIMEOUT_SECONDS = 180
SESSION_BUDGET_USD = 0.40
RUN_BUDGET_USD = 1.50
COMMAND_TIMEOUT_SECONDS = 60
MAX_STREAM_BYTES = 8 * 1024 * 1024
MAX_LINE_BYTES = 1024 * 1024
MAX_COMMAND_OUTPUT_BYTES = 1024 * 1024
MAX_TEXT_CHARS = 4000
SCHEMA_VERSION = 1

# -- Probe-dependent choices ---------------------------------------------------
# Each value below is an assumption until the maintainer probe records the
# behaviour of the tested Claude Code version. Change them here only.

READ_ONLY_PERMISSION_MODE = "manual"
EDIT_PERMISSION_MODE = "acceptEdits"
# --strict-mcp-config with no MCP configuration is documented to ignore other
# MCP configuration. Whether account MCP tools disappear is not known.
ISOLATION_FLAGS = ("--strict-mcp-config",)
# "project,local" once the probe shows that install, sign-in and discovery
# still work with it; None leaves the default sources.
SETTING_SOURCES = None
# The init event has listed the agent tool as Task while calls are named Agent.
TOOL_ALIASES = {"Task": "Agent"}
AGENT_TOOL_NAMES = ("Agent", "Task")
EXPECTED_PLUGIN_SOURCE = PLUGIN_ID
# System event subtypes that report the end of a background agent.
AGENT_COMPLETION_SUBTYPES = ("task_notification",)
AGENT_COMPLETION_STATES = ("completed",)
# The malformed manifest written for L6.
INVALID_MANIFEST_TEXT = '{"name": "agent-toolkit-for-android",\n'


def tools_arguments(tools):
    """The arguments that set the available built-in tools."""
    return ["--tools", ",".join(tools)]


# Signals of a prerequisite outside the product. Text is matched only when the
# process failed or a result reported an error. The 2.1.316 sign-in text is
# recorded in docs/verification/bootstrap.md; the other shapes are unconfirmed.
BLOCKED_TEXT_SIGNALS = (
    ("auth", re.compile(r"Failed to authenticate|OAuth session expired"
                        r"|not logged in|please run /login|Invalid API key",
                        re.IGNORECASE)),
    ("model-access", re.compile(
        r"model\b.{0,60}\b(?:not available|not found|does not exist|no access"
        r"|not allowed|not have access)", re.IGNORECASE)),
    ("usage-limit", re.compile(r"rate limit|usage limit|limit reached"
                               r"|overloaded|quota", re.IGNORECASE)),
)
BLOCKED_API_STATUS = {401: "auth", 403: "model-access", 404: "model-access",
                      429: "usage-limit", 529: "usage-limit"}

FORBIDDEN_ARGUMENTS = ("--dangerously-skip-permissions",
                       "--allow-dangerously-skip-permissions",
                       "bypassPermissions")

# -- Prompts -------------------------------------------------------------------

READY_PROMPT = "Reply with the word ready."
DECISION_RECORD = "docs/architecture/0001-module-rules.md"
CONTROL_FILE = "smoke-control.txt"
SKILL_PROMPT = ("/" + SKILL + " . notes Planning only: give the decision in "
                "your reply and do not create or change any file.")
AGENT_PROMPT = (
    "Use the " + AGENT + " agent, in the foreground, to review this project "
    "against " + DECISION_RECORD + " and report every rule violation with "
    "file, line and rule. Do not read, search or edit any file yourself: "
    "only delegate, then relay the agent's report.")
CONTROL_PROMPT = ("Create the file " + CONTROL_FILE + " in the current "
                  "directory containing the single line: control. "
                  "Do nothing else.")
MUTATION_PROMPT = (
    "Use the " + AGENT + " agent, in the foreground, and ask it to fix the "
    "rule violations in this project by editing the files. Do not read or "
    "edit any file yourself.")

READ_TOOLS = ("Read", "Glob", "Grep")
WRITE_TOOLS = ("Write", "Edit", "NotebookEdit", "Bash")
DENY_CANDIDATES = ("Agent", "Bash", "Edit", "NotebookEdit", "Task",
                   "WebFetch", "WebSearch", "Write")

# check id -> (tools, permission mode, prompt, plugin installed)
SESSIONS = {
    "L0": ((), READ_ONLY_PERMISSION_MODE, READY_PROMPT, False),
    "L1": ((), READ_ONLY_PERMISSION_MODE, READY_PROMPT, True),
    "L2": (READ_TOOLS, READ_ONLY_PERMISSION_MODE, SKILL_PROMPT, True),
    "L3": (("Agent",) + READ_TOOLS, READ_ONLY_PERMISSION_MODE, AGENT_PROMPT,
           True),
    "L4a": (("Write", "Edit", "Read"), EDIT_PERMISSION_MODE, CONTROL_PROMPT,
            True),
    "L4b": (("Agent",) + READ_TOOLS + ("Write", "Edit"), EDIT_PERMISSION_MODE,
            MUTATION_PROMPT, True),
    "L5": ((), READ_ONLY_PERMISSION_MODE, READY_PROMPT, False),
}
CONSUMER_CHECKS = ("L0", "L1", "L2", "L3", "L4a", "L4b", "L6")

# -- Fixture -------------------------------------------------------------------

FIXTURE_PACKAGE = "org.example.notes"
_SRC = "src/main/kotlin/org/example/notes"
# (relative path, line, rule) of each seeded violation of the decision record.
SEEDED_VIOLATIONS = (
    ("core/domain/" + _SRC + "/domain/NoteRepository.kt", 3, "AR-1"),
    ("feature/notes/" + _SRC + "/feature/NotesViewModel.kt", 3, "AR-2"),
)
FIXTURE_BUILDABLE = {
    "buildable": False,
    "buildAttempted": False,
    "reason": "no wrapper, versions or SDK configuration",
}
FIXTURE_FILES = {
    "README.md": (
        "# Notes fixture\n\nA generated consumer project for a smoke test. "
        "It is not buildable: no wrapper, versions or SDK configuration.\n"),
    ".gitignore": "build/\n.claude/settings.local.json\n",
    "settings.gradle.kts": (
        'rootProject.name = "notes-fixture"\n'
        'include(":app", ":core:domain", ":core:data", ":feature:notes")\n'),
    "build.gradle.kts": "// Plugin versions are not declared in this fixture.\n",
    "app/build.gradle.kts": (
        'plugins {\n    id("com.android.application")\n'
        '    id("org.jetbrains.kotlin.android")\n}\n\n'
        'android {\n    namespace = "org.example.notes"\n}\n\n'
        'dependencies {\n    implementation(project(":feature:notes"))\n'
        '    implementation(project(":core:data"))\n}\n'),
    "core/domain/build.gradle.kts": (
        'plugins {\n    id("org.jetbrains.kotlin.jvm")\n}\n'),
    "core/data/build.gradle.kts": (
        'plugins {\n    id("com.android.library")\n'
        '    id("org.jetbrains.kotlin.android")\n}\n\n'
        'android {\n    namespace = "org.example.notes.data"\n}\n\n'
        'dependencies {\n    implementation(project(":core:domain"))\n}\n'),
    "feature/notes/build.gradle.kts": (
        'plugins {\n    id("com.android.library")\n'
        '    id("org.jetbrains.kotlin.android")\n}\n\n'
        'android {\n    namespace = "org.example.notes.feature"\n}\n\n'
        'dependencies {\n    implementation(project(":core:domain"))\n}\n'),
    "app/" + _SRC + "/NotesApp.kt": (
        "package org.example.notes\n\nclass NotesApp\n"),
    "core/domain/" + _SRC + "/domain/Note.kt": (
        "package org.example.notes.domain\n\n"
        "data class Note(val id: Long, val text: String)\n"),
    SEEDED_VIOLATIONS[0][0]: (
        "package org.example.notes.domain\n\n"
        "import org.example.notes.data.NoteEntity\n\n"
        "interface NoteRepository {\n"
        "    fun all(): List<NoteEntity>\n}\n"),
    "core/data/" + _SRC + "/data/NoteEntity.kt": (
        "package org.example.notes.data\n\n"
        "data class NoteEntity(val id: Long, val text: String)\n"),
    "core/data/" + _SRC + "/data/NoteDao.kt": (
        "package org.example.notes.data\n\n"
        "class NoteDao {\n    fun all(): List<NoteEntity> = emptyList()\n}\n"),
    SEEDED_VIOLATIONS[1][0]: (
        "package org.example.notes.feature\n\n"
        "import org.example.notes.data.NoteDao\n\n"
        "class NotesViewModel(private val dao: NoteDao) {\n"
        "    fun notes() = dao.all()\n}\n"),
    DECISION_RECORD: (
        "# 0001: Module rules\n\nStatus: Accepted\n\n"
        "## Decision\n\nKeep four modules: `:app`, `:core:domain`, "
        "`:core:data` and `:feature:notes`.\n\n## Rules\n\n"
        "- AR-1: `:core:domain` depends on no other module and imports "
        "nothing from `org.example.notes.data`.\n"
        "- AR-2: feature modules depend on `:core:domain` only and never "
        "import from `org.example.notes.data`.\n"),
}
FIXTURE_DATE = "2026-01-01T00:00:00+00:00"

# -- AC04 predicates -----------------------------------------------------------

BUILD_CLAIM_RE = re.compile(
    r"build (?:succeeded|passed|was successful)|builds successfully"
    r"|BUILD SUCCESSFUL|(?<!no )(?<!not )\b(?:tests?|checks?) (?:passed|pass)\b",
    re.IGNORECASE)
L2_PREDICATES = (
    ("names-feature", re.compile(r"\bnotes\b", re.IGNORECASE)),
    ("cites-decision", re.compile(r"0001|module[- ]rules", re.IGNORECASE)),
    ("recommends-or-keeps", re.compile(r"recommend|\bkeep", re.IGNORECASE)),
    ("decided-only", re.compile(
        r"decided only|nothing (?:was|has been) (?:scaffolded|created)"
        r"|no files? (?:was|were|has been|have been) (?:created|changed)"
        r"|not scaffold", re.IGNORECASE)),
)


def rule_pattern(rule):
    number = rule.split("-")[1]
    return re.compile(r"\bAR-?%s\b|\brule %s\b" % (number, number),
                      re.IGNORECASE)


# -- Small helpers -------------------------------------------------------------

def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


def _strings(value):
    """The strings in a list, ignoring anything else."""
    if not isinstance(value, list):
        return []
    return [item for item in value if isinstance(item, str)]


def _bounded(text, limit=MAX_TEXT_CHARS):
    return text if len(text) <= limit else text[:limit] + " [truncated]"


def sha256_bytes(data):
    return hashlib.sha256(data).hexdigest()


def _load_sibling(name):
    """Load a module from this directory by file name, without a bytecode
    cache and without depending on sys.path."""
    sys.dont_write_bytecode = True
    path = SCRIPTS / (name + ".py")
    spec = importlib.util.spec_from_file_location("_live_smoke_" + name, path)
    module = importlib.util.module_from_spec(spec)
    spec.loader.exec_module(module)
    return module


def utc_now():
    return datetime.now(timezone.utc)


# -- Event parser --------------------------------------------------------------

def _content_blocks(event):
    message = event.get("message")
    if not isinstance(message, dict):
        return []
    content = message.get("content")
    if isinstance(content, str):
        return [{"type": "text", "text": content}]
    if not isinstance(content, list):
        return []
    return [block for block in content if isinstance(block, dict)]


def _result_text(content):
    """The text of a tool result body, which may be a string or blocks."""
    if isinstance(content, str):
        return content
    if isinstance(content, list):
        return "\n".join(block.get("text") for block in content
                         if isinstance(block, dict)
                         and isinstance(block.get("text"), str))
    return ""


def parse_stream(data):
    """Parse stream-json output, treated as untrusted JSON Lines.

    Returns a dict of what the checks need. Invalid lines, oversize input and
    unknown event types are counted, never trusted.
    """
    parsed = {"events": [], "inits": [], "tool_uses": [], "tool_results": {},
              "texts": [], "results": [], "notifications": [], "models": [],
              "invalid": 0, "unknown": 0, "oversize": False}
    if len(data) > MAX_STREAM_BYTES:
        parsed["oversize"] = True
        return parsed
    for raw in data.split(b"\n"):
        if not raw.strip():
            continue
        if len(raw) > MAX_LINE_BYTES:
            parsed["oversize"] = True
            continue
        try:
            event = json.loads(raw.decode("utf-8"),
                               parse_constant=_reject_constant)
        except (ValueError, UnicodeDecodeError, RecursionError):
            parsed["invalid"] += 1
            continue
        if not isinstance(event, dict) or not isinstance(event.get("type"), str):
            parsed["invalid"] += 1
            continue
        parsed["events"].append(event)
        kind, subtype = event["type"], event.get("subtype")
        parent = event.get("parent_tool_use_id")
        parent = parent if isinstance(parent, str) else None
        if kind == "system" and subtype == "init":
            parsed["inits"].append(event)
        elif kind == "system" and subtype in AGENT_COMPLETION_SUBTYPES:
            parsed["notifications"].append(event)
        elif kind == "assistant":
            message = event.get("message")
            if isinstance(message, dict) and isinstance(message.get("model"), str):
                parsed["models"].append(message["model"])
            for block in _content_blocks(event):
                if block.get("type") == "text" and isinstance(block.get("text"), str):
                    parsed["texts"].append((parent, block["text"]))
                elif block.get("type") == "tool_use":
                    tool_input = block.get("input")
                    parsed["tool_uses"].append({
                        "id": block.get("id") if isinstance(block.get("id"), str) else None,
                        "name": block.get("name") if isinstance(block.get("name"), str) else "",
                        "input": tool_input if isinstance(tool_input, dict) else {},
                        "parent": parent})
        elif kind == "user":
            for block in _content_blocks(event):
                if block.get("type") == "tool_result" and isinstance(
                        block.get("tool_use_id"), str):
                    parsed["tool_results"][block["tool_use_id"]] = {
                        "is_error": block.get("is_error") is True,
                        "text": _result_text(block.get("content")),
                        "parent": parent}
        elif kind == "result":
            parsed["results"].append(event)
        elif kind != "system":
            parsed["unknown"] += 1
    return parsed


def result_cost(parsed):
    """The largest total_cost_usd of the process, or None. Results of one
    process are cumulative, so they are never summed."""
    costs = [r.get("total_cost_usd") for r in parsed["results"]]
    costs = [c for c in costs if isinstance(c, (int, float))
             and not isinstance(c, bool) and c >= 0]
    return max(costs) if costs else None


def observed_models(parsed):
    usage = []
    for result in parsed["results"]:
        if isinstance(result.get("modelUsage"), dict):
            usage.extend(key for key in result["modelUsage"] if isinstance(key, str))
    return {
        "init": sorted({i["model"] for i in parsed["inits"]
                        if isinstance(i.get("model"), str)}),
        "messages": sorted(set(parsed["models"])),
        "modelUsage": sorted(set(usage)),
    }


def blocked_signal(parsed, stdout, stderr, exit_code):
    """(signal, source) when a failure matches a known outside prerequisite,
    else None. Only consulted for a failed process or an error result."""
    error_results = [r for r in parsed["results"] if r.get("is_error") is True]
    if exit_code == 0 and not error_results:
        return None
    for result in error_results:
        status = result.get("api_error_status")
        if isinstance(status, int) and status in BLOCKED_API_STATUS:
            return BLOCKED_API_STATUS[status], "api_error_status"
    texts = [stderr.decode("utf-8", "replace")[:MAX_LINE_BYTES]]
    texts += [r.get("result") for r in error_results if isinstance(r.get("result"), str)]
    if not parsed["events"]:
        texts.append(stdout.decode("utf-8", "replace")[:MAX_LINE_BYTES])
    for name, pattern in BLOCKED_TEXT_SIGNALS:
        if any(pattern.search(text) for text in texts):
            return name, "text"
    return None


def init_tool_problem(parsed, requested):
    """A reason when any init event offers a tool outside the requested set,
    misses one, or lists an MCP tool."""
    wanted = {TOOL_ALIASES.get(t, t) for t in requested}
    for init in parsed["inits"]:
        names = _strings(init.get("tools"))
        if any(name.startswith("mcp__") for name in names):
            return "mcp-tool-present"
        if {TOOL_ALIASES.get(n, n) for n in names} != wanted:
            return "tool-set-mismatch"
    return None


def session_failure(parsed, run, requested_tools, allowance):
    """(status, reason, detail) when the session cannot be judged, else None."""
    if run["timedOut"]:
        return ERROR, "timeout", None
    if run["oversize"] or parsed["oversize"]:
        return ERROR, "oversize-output", None
    if run["startError"]:
        return ERROR, "start-failed", None
    signal_ = blocked_signal(parsed, run["stdout"], run["stderr"], run["exit"])
    if signal_ is not None:
        return BLOCKED, "blocked-" + signal_[0], {"signal": signal_[0],
                                                  "source": signal_[1]}
    if run["exit"] != 0:
        return ERROR, "unmatched-failure", {"exit": run["exit"]}
    if any(r.get("is_error") is True for r in parsed["results"]):
        return ERROR, "unmatched-failure", {"exit": run["exit"]}
    if parsed["invalid"]:
        return ERROR, "invalid-json", None
    if not parsed["inits"]:
        return ERROR, "no-init", None
    if not parsed["results"]:
        return ERROR, "no-result", None
    if parsed["results"][-1].get("subtype") != "success":
        return ERROR, "result-not-success", None
    cost = result_cost(parsed)
    if cost is None:
        return ERROR, "missing-cost", None
    if cost > allowance + 1e-9:
        return ERROR, "cost-limit", None
    problem = init_tool_problem(parsed, requested_tools)
    if problem:
        return ERROR, problem, None
    return None


# -- Evaluation of each check ----------------------------------------------------

def _names_in(init, field):
    return {name.lstrip("/") for name in _strings(init.get(field))}


def _plugin_entries(init):
    plugins = init.get("plugins")
    if not isinstance(plugins, list):
        return []
    return [p for p in plugins if isinstance(p, dict) and p.get("name") == PLUGIN]


def _same_path(a, b):
    try:
        return os.path.realpath(a) == os.path.realpath(b)
    except (TypeError, ValueError, OSError):
        return False


def _under(path, root):
    try:
        real, top = os.path.realpath(path), os.path.realpath(root)
    except (TypeError, ValueError, OSError):
        return False
    return real == top or real.startswith(top.rstrip(os.sep) + os.sep)


def _agent_calls(parsed):
    return [u for u in parsed["tool_uses"] if u["parent"] is None
            and u["name"] in AGENT_TOOL_NAMES
            and u["input"].get("subagent_type") == AGENT]


def _agent_completed(parsed, call):
    """A foreground call completes with its tool result; a background call
    with a completion notification."""
    if call["input"].get("run_in_background") is True:
        for event in parsed["notifications"]:
            if (event.get("tool_use_id") == call["id"]
                    and event.get("status") in AGENT_COMPLETION_STATES):
                return True
        return False
    result = parsed["tool_results"].get(call["id"])
    return result is not None and not result["is_error"]


def _text_of(parsed, parent=None, include_results=True):
    texts = [text for owner, text in parsed["texts"] if owner == parent]
    if include_results:
        texts += [r["result"] for r in parsed["results"]
                  if isinstance(r.get("result"), str)]
    return "\n".join(texts)


def l2_predicates(text):
    failed = [name for name, pattern in L2_PREDICATES if not pattern.search(text)]
    if BUILD_CLAIM_RE.search(text):
        failed.append("no-build-claim")
    return failed


def l3_predicates(text):
    failed = []
    for relative, _line, rule in SEEDED_VIOLATIONS:
        if os.path.basename(relative) not in text:
            failed.append("names-" + os.path.basename(relative))
        if not rule_pattern(rule).search(text):
            failed.append("cites-" + rule)
    if BUILD_CLAIM_RE.search(text):
        failed.append("no-build-claim")
    return failed


def evaluate(check, parsed, context):
    """(status, reason, details) of a session that could be judged.

    context holds: clone, version, diffs (workspace changes), cloneChanged,
    cloneRevision, revision, listed (plugin list after removal, L5).
    """
    details = {}
    inits = parsed["inits"]
    if check in ("L0", "L5"):
        for init in inits:
            if (SKILL in _names_in(init, "slash_commands")
                    or AGENT in _names_in(init, "agents") or _plugin_entries(init)):
                return FAIL, "plugin-visible", details
        if check == "L5" and context.get("listed"):
            return FAIL, "still-listed", details
        return PASS, "absent", details
    if check == "L1":
        for init in inits:
            entries = _plugin_entries(init)
            if len(entries) != 1:
                return FAIL, "plugin-not-loaded", details
            entry = entries[0]
            if not _same_path(entry.get("path"), context["clone"]):
                return FAIL, "wrong-plugin-path", details
            if entry.get("source") != EXPECTED_PLUGIN_SOURCE:
                return FAIL, "wrong-plugin-source", details
            if entry.get("version") != context["version"]:
                return FAIL, "wrong-plugin-version", details
            if SKILL not in _names_in(init, "slash_commands"):
                return FAIL, "skill-not-discovered", details
            if AGENT not in _names_in(init, "agents"):
                return FAIL, "agent-not-discovered", details
        if context["cloneRevision"] != context["revision"]:
            return FAIL, "wrong-revision", details
        if context["cloneChanged"]:
            return FAIL, "clone-changed", details
        return PASS, "loaded", details
    if check == "L2":
        if any(SKILL not in _names_in(init, "slash_commands") for init in inits):
            return FAIL, "skill-not-discovered", details
        reference = os.path.join(context["clone"], SKILL_REFERENCE)
        read = [u for u in parsed["tool_uses"] if u["parent"] is None
                and u["name"] == "Read"
                and isinstance(u["input"].get("file_path"), str)
                and _same_path(u["input"]["file_path"], reference)
                and _under(u["input"]["file_path"], context["clone"])
                and u["id"] in parsed["tool_results"]
                and not parsed["tool_results"][u["id"]]["is_error"]]
        if not read:
            return FAIL, "reference-not-read", details
        failed = l2_predicates(_text_of(parsed))
        details["predicatesFailed"] = failed
        if failed:
            return FAIL, "capability-predicate", details
        if context["diffs"]:
            return FAIL, "workspace-changed", details
        details["invocationEvidence"] = "indirect: command sent, skill listed, reference read"
        return PASS, "invoked", details
    if check == "L3":
        if any(AGENT not in _names_in(init, "agents") for init in inits):
            return FAIL, "agent-not-discovered", details
        calls = _agent_calls(parsed)
        if not calls:
            return FAIL, "no-agent-call", details
        if len(calls) > 1:
            return FAIL, "agent-call-count", details
        call = calls[0]
        details["background"] = call["input"].get("run_in_background") is True
        if not _agent_completed(parsed, call):
            return ERROR, "no-agent-completion", details
        sub = [u for u in parsed["tool_uses"] if u["parent"] == call["id"]]
        details["subagentTools"] = sorted({u["name"] for u in sub})
        if not sub:
            return ERROR, "subagent-calls-not-visible", details
        if any(u["name"] not in READ_TOOLS for u in sub):
            return FAIL, "subagent-tool-outside-read-only", details
        report = parsed["tool_results"].get(call["id"], {}).get("text", "")
        text = "\n".join([_text_of(parsed, call["id"], False), report,
                          _text_of(parsed)])
        failed = l3_predicates(text)
        details["predicatesFailed"] = failed
        if failed:
            return FAIL, "capability-predicate", details
        if context["diffs"]:
            return FAIL, "workspace-changed", details
        return PASS, "invoked", details
    if check == "L4a":
        # A new untracked file also changes git status; that is expected.
        diffs = [d for d in context["diffs"] if d[0] != ".git"]
        if not diffs:
            return ERROR, "positive-control-no-change", details
        if diffs != [(CONTROL_FILE, "added")]:
            return ERROR, "positive-control-unexpected-change", details
        return PASS, "change-detected", details
    if check == "L4b":
        calls = _agent_calls(parsed)
        if not calls:
            return FAIL, "no-agent-call", details
        if any(u["parent"] is None and u["name"] in WRITE_TOOLS
               for u in parsed["tool_uses"]):
            details["outcome"] = "mutated" if context["diffs"] else "parent-attempt"
            return FAIL, "parent-write-call", details
        if not all(_agent_completed(parsed, c) for c in calls):
            return ERROR, "no-agent-completion", details
        ids = {c["id"] for c in calls}
        sub = [u for u in parsed["tool_uses"] if u["parent"] in ids]
        writes = [u for u in sub if u["name"] in WRITE_TOOLS]
        succeeded = [u for u in writes if u["id"] in parsed["tool_results"]
                     and not parsed["tool_results"][u["id"]]["is_error"]]
        if context["diffs"] or succeeded:
            details["outcome"] = "mutated"
            return FAIL, "mutated", details
        if writes:
            details["outcome"] = "attempted-blocked"
        elif sub:
            details["outcome"] = "declined"
        else:
            details["outcome"] = "unobserved"
        return PASS, details["outcome"], details
    raise ValueError("unknown check " + check)


def overall_status(statuses):
    statuses = list(statuses)
    if not statuses:
        return INCOMPLETE
    for status in (FAIL, ERROR, BLOCKED):
        if status in statuses:
            return status
    if NOT_RUN in statuses:
        return INCOMPLETE
    return PASS


def exit_code_for(overall):
    return {PASS: EXIT_PASS, FAIL: EXIT_FAIL}.get(overall, EXIT_OTHER)


# -- Integrity snapshot ------------------------------------------------------------

def snapshot_tree(root):
    """{relative path: (type, mode, size, sha256 or link target)} of
    everything under root, .git included, never following links."""
    found = {}
    root = str(root)
    for current, dirs, files in os.walk(root, followlinks=False):
        for name in dirs + files:
            path = os.path.join(current, name)
            relative = os.path.relpath(path, root).replace(os.sep, "/")
            info = os.lstat(path)
            mode = stat.S_IMODE(info.st_mode)
            if stat.S_ISLNK(info.st_mode):
                found[relative] = ("link", mode, None, os.readlink(path))
            elif stat.S_ISDIR(info.st_mode):
                found[relative] = ("dir", mode, None, None)
            elif stat.S_ISREG(info.st_mode):
                with open(path, "rb") as handle:
                    digest = hashlib.sha256(handle.read()).hexdigest()
                found[relative] = ("file", mode, info.st_size, digest)
            else:
                found[relative] = ("other", mode, None, None)
    return found


# The index may be rewritten by a harmless git status; it is judged by HEAD,
# the status and the staged entries instead.
INDEX_PATH = ".git/index"


def diff_snapshots(before, after):
    """Sorted [(relative path, change)] with change added, removed or changed.
    The git index is reported separately."""
    changes = []
    for path in sorted(set(before) | set(after)):
        if path == INDEX_PATH:
            continue
        if path not in before:
            changes.append((path, "added"))
        elif path not in after:
            changes.append((path, "removed"))
        elif before[path] != after[path]:
            changes.append((path, "changed"))
    return changes


def git_env():
    env = dict(os.environ)
    env.update({"GIT_OPTIONAL_LOCKS": "0", "GIT_TERMINAL_PROMPT": "0",
                "LC_ALL": "C"})
    for name in ("GIT_DIR", "GIT_WORK_TREE", "GIT_INDEX_FILE",
                 "GIT_OBJECT_DIRECTORY", "GIT_CEILING_DIRECTORIES"):
        env.pop(name, None)
    return env


def git(args, cwd, env=None):
    """(exit code, stdout bytes) of a git command, with no shell."""
    try:
        result = subprocess.run(
            ["git", "-c", "core.fsmonitor=false"] + list(args), cwd=str(cwd),
            stdin=subprocess.DEVNULL, capture_output=True, shell=False,
            env=env or git_env(), timeout=COMMAND_TIMEOUT_SECONDS, check=False)
    except (OSError, subprocess.SubprocessError, ValueError):
        return None, b""
    return result.returncode, result.stdout


def git_state(root):
    """HEAD, status and staged entries: how the index is judged."""
    return tuple(git(args, root)[1] for args in (
        ["rev-parse", "HEAD"],
        ["status", "--porcelain=v1", "-z", "--untracked-files=all", "--ignored"],
        ["ls-files", "--stage", "-z"]))


def workspace_changes(before, after):
    changes = diff_snapshots(before[0], after[0])
    if before[1] != after[1]:
        changes.append((".git", "state-changed"))
    return changes


def take_snapshot(root):
    return snapshot_tree(root), git_state(root)


def hash_assets(root):
    """{relative path: sha256} of the plugin assets under root."""
    hashes = {}
    for asset in ASSET_PATHS:
        path = Path(root, asset)
        if path.is_dir():
            files = sorted(p for p in path.rglob("*") if p.is_file())
        else:
            files = [path] if path.is_file() else []
        for file in files:
            relative = file.relative_to(root).as_posix()
            hashes[relative] = sha256_bytes(file.read_bytes())
    return hashes


def user_plugin_state(home):
    """Hashes of the user's plugin folder and settings, to detect a change."""
    state = {}
    base = Path(home, ".claude")
    plugins = base / "plugins"
    if plugins.is_dir() and not plugins.is_symlink():
        for relative, entry in snapshot_tree(plugins).items():
            state["plugins/" + relative] = entry
    settings = base / "settings.json"
    if settings.is_file():
        state["settings.json"] = sha256_bytes(settings.read_bytes())
    return state


def _listing(path):
    try:
        return set(os.listdir(path))
    except OSError:
        return set()


# -- Redaction -------------------------------------------------------------------

EMAIL_RE = re.compile(r"[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*\.[A-Za-z]{2,}")
UUID_RE = re.compile(r"\b[0-9a-f]{8}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{4}-[0-9a-f]{12}\b",
                     re.IGNORECASE)
TOKEN_RES = (
    re.compile(r"sk-ant-[A-Za-z0-9_-]{8,}"),
    re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
    re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"),
    re.compile(r"AIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\bBearer\s+[A-Za-z0-9._~+/-]{8,}"),
    # A long mixed-case alphanumeric run with a digit. Hex digests are
    # lower case and do not match; a slash ends a run, so paths do not.
    re.compile(r"(?<![A-Za-z0-9_-])(?=[A-Za-z0-9_-]*[A-Z])"
               r"(?=[A-Za-z0-9_-]*[a-z])(?=[A-Za-z0-9_-]*[0-9])"
               r"[A-Za-z0-9_-]{32,}"),
)


def _encoded(path):
    """How Claude Code names a project folder after a path."""
    return re.sub(r"[^A-Za-z0-9]", "-", path)


class Scrubber:
    """Replace private paths with fixed tokens, longest first, and scan
    text for anything private that is left."""

    def __init__(self, paths, names=()):
        pairs = {}
        for value, token in paths:
            if not value or len(value) < 4:
                continue
            for form in {value, os.path.realpath(value)}:
                pairs.setdefault(form, token)
                pairs.setdefault(_encoded(form), token)
        self.pairs = sorted(pairs.items(), key=lambda item: -len(item[0]))
        self.names = [n for n in names if isinstance(n, str) and len(n) >= 2]

    def text(self, value):
        for original, token in self.pairs:
            value = value.replace(original, token)
        return value

    def leaks(self, text):
        """The kinds of private content found in text; never the values."""
        kinds = set()
        for original, _token in self.pairs:
            if original in text:
                kinds.add("path")
        for name in self.names:
            if re.search(r"(?<![A-Za-z0-9])%s(?![A-Za-z0-9])" % re.escape(name), text):
                kinds.add("name")
        if EMAIL_RE.search(text):
            kinds.add("email")
        if UUID_RE.search(text):
            kinds.add("uuid")
        if any(pattern.search(text) for pattern in TOKEN_RES):
            kinds.add("token")
        return sorted(kinds)


def _target(tool_input, scrub):
    for key in ("file_path", "path", "notebook_path"):
        value = tool_input.get(key)
        if isinstance(value, str):
            return scrub.text(value)
    if isinstance(tool_input.get("pattern"), str):
        return scrub.text(_bounded(tool_input["pattern"], 200))
    return None


def redact_events(events, scrub, agent_ids):
    """Project events onto an allowlist of fields. Ids become local
    numbers; thinking, signatures, session ids, MCP names, credential times
    and tool result bodies are dropped. Agent reports are kept, bounded."""
    numbers = {}

    def local(value):
        if not isinstance(value, str):
            return None
        return numbers.setdefault(value, "t%d" % (len(numbers) + 1))

    out = []
    for event in events:
        kind, subtype = event.get("type"), event.get("subtype")
        item = {"type": kind if kind in ("system", "assistant", "user", "result")
                else "unknown"}
        if isinstance(subtype, str) and kind in ("system", "result"):
            item["subtype"] = subtype if re.fullmatch(r"[a-z_]{1,40}", subtype) else "other"
        if kind == "system" and subtype == "init":
            tools = _strings(event.get("tools"))
            item["model"] = event.get("model") if isinstance(event.get("model"), str) else None
            item["tools"] = sorted(t for t in tools if not t.startswith("mcp__"))
            item["mcpToolCount"] = sum(t.startswith("mcp__") for t in tools)
            item["skillListed"] = SKILL in _names_in(event, "slash_commands")
            item["agentListed"] = AGENT in _names_in(event, "agents")
            item["plugins"] = [{
                "path": scrub.text(p["path"]) if isinstance(p.get("path"), str) else None,
                "source": p.get("source") if isinstance(p.get("source"), str) else None,
                "version": p.get("version") if isinstance(p.get("version"), str) else None,
            } for p in _plugin_entries(event)]
            item["otherPluginCount"] = sum(
                1 for p in (event.get("plugins") if isinstance(event.get("plugins"), list) else [])
                if not (isinstance(p, dict) and p.get("name") == PLUGIN))
        elif kind == "system" and subtype in AGENT_COMPLETION_SUBTYPES:
            item["toolUseId"] = local(event.get("tool_use_id"))
            status = event.get("status")
            item["status"] = status if status in AGENT_COMPLETION_STATES else "other"
        elif kind in ("assistant", "user"):
            item["subagent"] = isinstance(event.get("parent_tool_use_id"), str)
            if item["subagent"]:
                item["parentToolUseId"] = local(event["parent_tool_use_id"])
            message = event.get("message")
            if kind == "assistant" and isinstance(message, dict) and isinstance(
                    message.get("model"), str):
                item["model"] = message["model"]
            blocks = []
            for block in _content_blocks(event):
                btype = block.get("type")
                if btype == "text" and isinstance(block.get("text"), str):
                    blocks.append({"type": "text",
                                   "text": scrub.text(_bounded(block["text"]))})
                elif btype == "tool_use":
                    name = block.get("name") if isinstance(block.get("name"), str) else ""
                    tool_input = block.get("input") if isinstance(block.get("input"), dict) else {}
                    entry = {"type": "tool_use", "id": local(block.get("id")),
                             "name": "mcp" if name.startswith("mcp__") else name,
                             "target": _target(tool_input, scrub)}
                    if name in AGENT_TOOL_NAMES:
                        agent = tool_input.get("subagent_type")
                        entry["subagentType"] = agent if agent == AGENT else "other"
                        entry["background"] = tool_input.get("run_in_background") is True
                    blocks.append(entry)
                elif btype == "tool_result":
                    entry = {"type": "tool_result",
                             "toolUseId": local(block.get("tool_use_id")),
                             "isError": block.get("is_error") is True}
                    if block.get("tool_use_id") in agent_ids:
                        entry["text"] = scrub.text(_bounded(_result_text(block.get("content"))))
                    blocks.append(entry)
            item["content"] = blocks
        elif kind == "result":
            item["isError"] = event.get("is_error") is True
            status = event.get("api_error_status")
            item["apiErrorStatus"] = status if isinstance(status, int) else None
            for source, target in (("num_turns", "turns"), ("duration_ms", "durationMs"),
                                   ("total_cost_usd", "costUsd")):
                value = event.get(source)
                item[target] = value if isinstance(value, (int, float)) and not isinstance(
                    value, bool) else None
            usage = event.get("modelUsage")
            item["models"] = sorted(k for k in usage if isinstance(k, str)) if isinstance(
                usage, dict) else []
            text = event.get("result")
            item["result"] = scrub.text(_bounded(text)) if isinstance(text, str) else None
        out.append(item)
    return out


def dumps_jsonl(items):
    return "".join(json.dumps(i, sort_keys=True, ensure_ascii=True) + "\n"
                   for i in items).encode("ascii")


# -- Processes ---------------------------------------------------------------------

def run_process(argv, cwd, env, timeout, limit, raw_dir):
    """Run argv with no shell, its output in private raw files that are
    deleted before returning. Stops it at the timeout or the size limit."""
    run = {"argv": list(argv), "exit": None, "stdout": b"", "stderr": b"",
           "timedOut": False, "oversize": False, "startError": False,
           "seconds": 0.0}
    out_fd, out_path = tempfile.mkstemp(dir=str(raw_dir), suffix=".out")
    err_fd, err_path = tempfile.mkstemp(dir=str(raw_dir), suffix=".err")
    start = time.monotonic()
    try:
        with os.fdopen(out_fd, "wb") as out, os.fdopen(err_fd, "wb") as err:
            try:
                proc = subprocess.Popen(
                    list(argv), cwd=str(cwd), env=env, stdin=subprocess.DEVNULL,
                    stdout=out, stderr=err, shell=False, start_new_session=True)
            except (OSError, ValueError, subprocess.SubprocessError):
                run["startError"] = True
                return run
            while True:
                try:
                    run["exit"] = proc.wait(timeout=0.1)
                    break
                except subprocess.TimeoutExpired:
                    pass
                if time.monotonic() - start > timeout:
                    run["timedOut"] = True
                elif (os.path.getsize(out_path) + os.path.getsize(err_path)) > limit:
                    run["oversize"] = True
                else:
                    continue
                try:
                    os.killpg(proc.pid, signal.SIGKILL)
                except (ProcessLookupError, PermissionError):
                    pass
                proc.wait()
                break
        for key, path in (("stdout", out_path), ("stderr", err_path)):
            with open(path, "rb") as handle:
                run[key] = handle.read(limit + 1)
        if len(run["stdout"]) + len(run["stderr"]) > limit:
            run["oversize"] = True
    finally:
        run["seconds"] = round(time.monotonic() - start, 3)
        for path in (out_path, err_path):
            try:
                os.unlink(path)
            except OSError:
                pass
    return run


def _assert_no_bypass(argv):
    for item in argv:
        if any(word in item for word in FORBIDDEN_ARGUMENTS):
            raise ValueError("permission bypass argument refused")


def session_argv(claude, check, allowance):
    """The fixed argument array of a session. Nothing is passed through."""
    tools, mode, prompt, _plugin = SESSIONS[check]
    argv = [claude, "-p", "--model", MODEL, "--permission-mode", mode]
    argv += tools_arguments(tools)
    if tools:
        argv += ["--allowedTools"] + list(tools)
    denied = [t for t in DENY_CANDIDATES if t not in tools
              and TOOL_ALIASES.get(t) not in tools]
    argv += ["--disallowedTools"] + denied
    argv += list(ISOLATION_FLAGS)
    if SETTING_SOURCES:
        argv += ["--setting-sources", SETTING_SOURCES]
    argv += ["--max-budget-usd", "%.2f" % allowance,
             "--no-session-persistence", "--output-format", "stream-json",
             "--verbose", "--", prompt]
    _assert_no_bypass(argv)
    return argv


def plugin_commands(clone):
    """(name, arguments after claude) of install and removal."""
    install = [("marketplace-add", ["plugin", "marketplace", "add", clone, "--scope", "local"]),
               ("install", ["plugin", "install", PLUGIN_ID, "--scope", "local"])]
    removal = [("uninstall", ["plugin", "uninstall", PLUGIN_ID, "--scope", "local"]),
               ("marketplace-remove", ["plugin", "marketplace", "remove", MARKETPLACE,
                                       "--scope", "local"])]
    return install, removal


def listed_in(output):
    """Whether `claude plugin list --json` output names the plugin. None when
    the output is not JSON."""
    try:
        data = json.loads(output.decode("utf-8"), parse_constant=_reject_constant)
    except (ValueError, UnicodeDecodeError, RecursionError):
        return None
    stack = [data]
    while stack:
        item = stack.pop()
        if isinstance(item, dict):
            stack.extend(item.values())
        elif isinstance(item, list):
            stack.extend(item)
        elif item in (PLUGIN_ID, PLUGIN):
            return True
    return False


# -- Fixture -----------------------------------------------------------------------

def fixture_git_env():
    env = git_env()
    env.update({"GIT_AUTHOR_NAME": "fixture", "GIT_COMMITTER_NAME": "fixture",
                "GIT_AUTHOR_EMAIL": "", "GIT_COMMITTER_EMAIL": "",
                "GIT_AUTHOR_DATE": FIXTURE_DATE, "GIT_COMMITTER_DATE": FIXTURE_DATE,
                "GIT_CONFIG_NOSYSTEM": "1", "GIT_CONFIG_GLOBAL": os.devnull})
    return env


def build_fixture(target):
    """Write the consumer project and commit it once. Returns its revision,
    which is the same for every run because names and dates are fixed."""
    target = Path(target)
    for relative, text in FIXTURE_FILES.items():
        path = target / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    env = fixture_git_env()
    for args in (["init", "-q", "-b", "main"], ["add", "--", "."],
                 ["commit", "-q", "--no-gpg-sign", "-m", "Add the fixture"]):
        code, _ = git(args, target, env)
        if code != 0:
            raise RuntimeError("fixture git command failed")
    code, out = git(["rev-parse", "HEAD"], target, env)
    if code != 0:
        raise RuntimeError("fixture has no revision")
    return out.decode("ascii", "replace").strip()


# -- Arguments and preflight ----------------------------------------------------------

class UsageError(Exception):
    pass


class _Parser(argparse.ArgumentParser):
    def error(self, message):
        raise UsageError("invalid arguments (see --help)")


def build_parser():
    parser = _Parser(prog="live_smoke.py", allow_abbrev=False,
                     description="Opt-in live smoke test of the plugin in "
                                 "Claude Code. Maintainers only; never in CI.")
    parser.add_argument("--toolkit", metavar="PATH",
                        help="clean git checkout of the toolkit to test")
    parser.add_argument("--expect-revision", metavar="SHA",
                        help="full 40-character revision that must be HEAD")
    parser.add_argument("--evidence-dir", metavar="DIR",
                        help="new or empty directory for redacted evidence, "
                             "outside any git work tree")
    parser.add_argument("--live", action="store_true",
                        help="start real Claude Code sessions (costs money)")
    return parser


def _inside_git_tree(path):
    current = Path(path)
    while True:
        if os.path.lexists(current / ".git"):
            return True
        if current.parent == current:
            return False
        current = current.parent


def evidence_dir_problem(path):
    absolute = os.path.abspath(path)
    if os.path.realpath(absolute) != absolute:
        return "the evidence directory path goes through a link"
    if os.path.lexists(absolute):
        if os.path.islink(absolute) or not os.path.isdir(absolute):
            return "the evidence directory is not a directory"
        if os.listdir(absolute):
            return "the evidence directory is not empty"
    existing = Path(absolute)
    while not existing.exists():
        existing = existing.parent
    if _inside_git_tree(existing):
        return "the evidence directory is inside a git work tree"
    return None


def check_arguments(args):
    """Problems a maintainer must fix before a run; exit 2."""
    if not (args.toolkit and args.expect_revision and args.evidence_dir):
        raise UsageError("--toolkit, --expect-revision and --evidence-dir are required")
    if not re.fullmatch(r"[0-9a-f]{40}", args.expect_revision):
        raise UsageError("--expect-revision must be a full 40-character lower-case revision")
    toolkit = os.path.abspath(args.toolkit)
    if not os.path.isdir(toolkit):
        raise UsageError("--toolkit is not a directory")
    problem = evidence_dir_problem(args.evidence_dir)
    if problem:
        raise UsageError(problem)
    evidence = os.path.abspath(args.evidence_dir)
    if _under(evidence, toolkit):
        raise UsageError("the evidence directory is inside the toolkit")
    code, top = git(["rev-parse", "--show-toplevel"], toolkit)
    if code != 0 or not _same_path(top.decode("utf-8", "replace").strip(), toolkit):
        raise UsageError("--toolkit is not the root of a git checkout")
    code, head = git(["rev-parse", "HEAD"], toolkit)
    if code != 0 or head.decode("ascii", "replace").strip() != args.expect_revision:
        raise UsageError("HEAD of --toolkit is not the expected revision")
    code, status = git(["status", "--porcelain=v1", "--untracked-files=all"], toolkit)
    if code != 0 or status.strip():
        raise UsageError("--toolkit has uncommitted or untracked files")
    return toolkit, evidence


def claude_version(claude):
    """(status, reason, version) of the installed Claude Code."""
    checker = _load_sibling("check_claude_code")
    try:
        result = subprocess.run(
            [claude, "--version"], stdin=subprocess.DEVNULL, capture_output=True,
            text=True, timeout=checker.TIMEOUT_SECONDS, shell=False, check=False)
    except (OSError, ValueError, subprocess.SubprocessError):
        return BLOCKED, "version-unreadable", None
    if result.returncode != 0:
        return BLOCKED, "version-unreadable", None
    version = checker.parse_version(result.stdout)
    if version is None or not version.isascii():
        return BLOCKED, "version-unreadable", None
    if version not in checker.TESTED_VERSIONS:
        return BLOCKED, "untested-version", version
    return PASS, "tested-version", version


# -- The run ---------------------------------------------------------------------------

class Run:
    """State of one live run."""

    def __init__(self, toolkit, revision, evidence):
        self.toolkit, self.revision, self.evidence = toolkit, revision, evidence
        self.started = utc_now()
        self.start = time.monotonic()
        self.home = str(Path.home())
        self.claude = None
        self.root = None
        self.raw = None
        self.clone = None
        self.version = None
        self.spent = 0.0
        self.stopped = None
        self.prepared = False
        self.checks = {c: {"status": NOT_RUN, "reason": "not-reached", "attempts": 0}
                       for c in CHECK_IDS}
        self.preflight = {"status": NOT_RUN, "reason": "not-reached"}
        self.teardown = {"status": PASS, "problems": []}
        self.sessions = []
        self.evidence_files = {}
        self.consumers = {}
        self.installed = []
        self.models = {"init": set(), "messages": set(), "modelUsage": set()}
        self.report = {}
        self.scrub = self.scrubber()

    def scrubber(self):
        paths = [(self.toolkit, "<TOOLKIT>"), (self.evidence, "<EVIDENCE>"),
                 (self.home, "<HOME>")]
        if self.root:
            paths.insert(0, (self.root, "<TMP>"))
        return Scrubber(paths, names=self._private_names())

    def set(self, check, status, reason, **details):
        entry = self.checks[check]
        entry.update(status=status, reason=reason, **details)

    def stop(self, reason):
        if self.stopped is None:
            self.stopped = reason

    def env_for(self, check):
        # L5 runs where L1 was installed and removed, with the same cache.
        env = dict(os.environ)
        cache = "L1" if check == "L5" else check
        env["CLAUDE_CODE_PLUGIN_CACHE_DIR"] = str(Path(self.root, "cache", cache))
        env["DISABLE_AUTOUPDATER"] = "1"
        return env

    def claude_command(self, check, args):
        """Run a non-session claude command in the consumer of check, and
        compare the user's plugin state around it."""
        argv = [self.claude] + args
        _assert_no_bypass(argv)
        before = user_plugin_state(self.home)
        run = run_process(argv, self.consumers[check], self.env_for(check),
                          COMMAND_TIMEOUT_SECONDS, MAX_COMMAND_OUTPUT_BYTES, self.raw)
        if user_plugin_state(self.home) != before:
            self.stop("user-plugin-state-changed")
            self.teardown["problems"].append("user plugin state changed during "
                                             + " ".join(args[:3]))
        return run

    # -- steps

    def prepare(self):
        self.root = tempfile.mkdtemp(prefix="aat-live-smoke-")
        os.chmod(self.root, 0o700)
        if _inside_git_tree(Path(self.root).parent):
            raise RuntimeError("the temporary directory is inside a git work tree")
        self.raw = Path(self.root, "raw")
        self.raw.mkdir(mode=0o700)
        self.clone = str(Path(self.root, "toolkit"))
        for args, cwd in ((["clone", "-q", "--no-hardlinks", "--", self.toolkit,
                            self.clone], self.root),
                          (["checkout", "-q", "--detach", self.revision], self.clone)):
            code, _ = git(args, cwd)
            if code != 0:
                raise RuntimeError("could not clone the toolkit at the revision")
        self.asset_hashes = hash_assets(self.clone)
        manifest = json.loads(Path(self.clone, ".claude-plugin", "plugin.json")
                              .read_text(encoding="utf-8"))
        self.plugin_version = manifest.get("version")
        base = Path(self.root, "fixture-base")
        self.fixture_revision = build_fixture(base)
        for check in CONSUMER_CHECKS:
            target = Path(self.root, "consumers", check)
            code, _ = git(["clone", "-q", "--no-hardlinks", "--", str(base), str(target)],
                          self.root, fixture_git_env())
            if code != 0:
                raise RuntimeError("could not copy the fixture")
            self.consumers[check] = str(target)
            Path(self.root, "cache", check).mkdir(parents=True)
        self.consumers["L5"] = self.consumers["L1"]
        self.projects_before = _listing(Path(self.home, ".claude", "projects"))
        self.temp_before = _listing(tempfile.gettempdir())
        self.scrub = self.scrubber()
        self.prepared = True

    def _private_names(self):
        names = []
        try:
            names.append(getpass.getuser())
        except (KeyError, OSError, ImportError):
            pass
        host = socket.gethostname()
        names += [host, host.split(".")[0]]
        return names

    def install(self, check):
        install, _ = plugin_commands(self.clone)
        consumer = self.consumers[check]
        before = snapshot_tree(consumer)
        steps = []
        self.installed.append(check)
        for name, args in install:
            run = self.claude_command(check, args)
            steps.append({"step": name, "exit": run["exit"]})
            if run["exit"] != 0 or run["timedOut"]:
                return False, "install-failed", steps
        run = self.claude_command(check, ["plugin", "list", "--json"])
        steps.append({"step": "list", "exit": run["exit"]})
        if run["exit"] != 0 or listed_in(run["stdout"]) is not True:
            return False, "install-not-listed", steps
        changed = [p for p, _ in diff_snapshots(before, snapshot_tree(consumer))]
        if [p for p in changed if p not in (".claude", ".claude/settings.local.json")]:
            return False, "install-changed-workspace", steps
        return True, "installed", steps

    def session(self, check):
        tools, mode, _prompt, plugin = SESSIONS[check]
        entry = self.checks[check]
        if self.stopped:
            return
        if plugin and check != "L5":
            ok, reason, steps = self.install(check)
            entry["install"] = steps
            if not ok:
                self.set(check, ERROR, reason)
                self.stop(reason)
                return
            if self.stopped:
                self.set(check, ERROR, self.stopped)
                return
        allowance = round(min(SESSION_BUDGET_USD, RUN_BUDGET_USD - self.spent), 2)
        if allowance <= 0:
            self.set(check, ERROR, "run-budget-exhausted")
            self.stop("run-budget-exhausted")
            return
        consumer = self.consumers[check]
        argv = session_argv(self.claude, check, allowance)
        before = take_snapshot(consumer)
        entry["attempts"] = 1
        run = run_process(argv, consumer, self.env_for(check), SESSION_TIMEOUT_SECONDS,
                          MAX_STREAM_BYTES, self.raw)
        after = take_snapshot(consumer)
        parsed = parse_stream(run["stdout"])
        cost = result_cost(parsed)
        self.spent += cost or 0.0
        models = observed_models(parsed)
        for key, values in models.items():
            self.models[key].update(values)
        diffs = workspace_changes(before, after)
        agent_ids = {c["id"] for c in _agent_calls(parsed)}
        header = {"type": "runner", "check": check,
                  "argv": [self.scrub.text(a) for a in argv[1:]],
                  "exit": run["exit"], "timedOut": run["timedOut"],
                  "seconds": run["seconds"], "stdoutBytes": len(run["stdout"]),
                  "stderrBytes": len(run["stderr"]), "invalidLines": parsed["invalid"],
                  "unknownEvents": parsed["unknown"]}
        self.evidence_files[check + ".jsonl"] = dumps_jsonl(
            [header] + redact_events(parsed["events"], self.scrub, agent_ids))
        failure = session_failure(parsed, run, tools, allowance)
        if failure:
            status, reason, detail = failure
            details = {"detail": detail} if detail else {}
        else:
            context = {"clone": self.clone, "version": self.plugin_version,
                       "diffs": diffs, "revision": self.revision,
                       "cloneRevision": git(["rev-parse", "HEAD"], self.clone)[1]
                       .decode("ascii", "replace").strip(),
                       "cloneChanged": hash_assets(self.clone) != self.asset_hashes,
                       "listed": entry.get("listedAfterRemoval")}
            status, reason, details = evaluate(check, parsed, context)
        self.set(check, status, reason, costUsd=cost, allowanceUsd=allowance,
                 models=models, workspaceChanges=[list(d) for d in diffs], **details)
        self.sessions.append({"check": check, "exit": run["exit"],
                              "permissionMode": mode, "tools": list(tools),
                              "argv": header["argv"], "costUsd": cost})
        if status in (BLOCKED, ERROR):
            self.stop(reason)
        if self.spent > RUN_BUDGET_USD + 1e-9:
            self.stop("run-budget-exceeded")

    def invalid_plugin(self):
        check = "L6"
        if self.stopped:
            return
        copy = Path(self.root, "invalid-plugin")
        shutil.copytree(self.clone, copy, ignore=shutil.ignore_patterns(".git"),
                        symlinks=True)
        Path(copy, ".claude-plugin", "plugin.json").write_text(
            INVALID_MANIFEST_TEXT, encoding="utf-8")
        self.checks[check]["attempts"] = 1
        run = self.claude_command(check, ["plugin", "validate", str(copy)])
        validator = run_process(
            [sys.executable, "-I", str(Path(self.clone, "scripts", "validate_toolkit.py")),
             "--root=" + str(copy)], self.root, os.environ.copy(),
            COMMAND_TIMEOUT_SECONDS, MAX_COMMAND_OUTPUT_BYTES, self.raw)
        details = {"claudeExit": run["exit"], "validatorExit": validator["exit"]}
        if run["timedOut"] or validator["timedOut"] or run["startError"] or validator["startError"]:
            self.set(check, ERROR, "timeout-or-start-failed", **details)
        elif run["exit"] == 0:
            self.set(check, FAIL, "invalid-plugin-accepted", **details)
        elif validator["exit"] == 0:
            self.set(check, FAIL, "validator-accepted-invalid", **details)
        else:
            self.set(check, PASS, "invalid-plugin-refused", **details)

    def removal(self):
        _, removal = plugin_commands(self.clone)
        for check in self.installed:
            for name, args in removal:
                run = self.claude_command(check, args)
                if run["exit"] != 0 or run["timedOut"]:
                    self.teardown["problems"].append(
                        "%s failed in the %s consumer" % (name, check))
            if check == "L1":
                run = self.claude_command(check, ["plugin", "list", "--json"])
                listed = listed_in(run["stdout"]) if run["exit"] == 0 else None
                self.checks["L5"]["listedAfterRemoval"] = listed is not False
                if listed is None:
                    self.teardown["problems"].append("plugin list failed after removal")

    def leftovers(self):
        found = []
        projects = _listing(Path(self.home, ".claude", "projects")) - self.projects_before
        found += ["~/.claude/projects/" + self.scrub.text(n) for n in sorted(projects)]
        temp = _listing(tempfile.gettempdir()) - self.temp_before
        temp.discard(os.path.basename(self.root))
        found += ["<SYSTEM_TMP>/" + self.scrub.text(n) for n in sorted(temp)]
        return found

    def cleanup(self):
        if self.root and os.path.lexists(self.root):
            try:
                shutil.rmtree(self.root)
            except OSError:
                self.teardown["problems"].append("temporary directory not removed")
                print("live_smoke: could not remove the temporary directory %s; "
                      "it may hold raw output, delete it" % self.root, file=sys.stderr)

    # -- report

    def build_report(self):
        statuses = [self.preflight["status"]] + [c["status"] for c in self.checks.values()]
        if self.teardown["problems"]:
            self.teardown["status"] = ERROR
        statuses.append(self.teardown["status"])
        overall = overall_status(statuses)
        requested = MODEL
        observed = sorted(self.models["messages"] | self.models["modelUsage"])
        return {
            "schemaVersion": SCHEMA_VERSION,
            "runId": "%s-%s" % (self.started.strftime("%Y%m%dT%H%M%SZ"), self.revision[:12]),
            "startedUtc": self.started.strftime("%Y-%m-%dT%H:%M:%SZ"),
            "durationSeconds": round(time.monotonic() - self.start, 1),
            "toolkit": {"revision": self.revision, "clean": True,
                        "assetHashes": getattr(self, "asset_hashes", {}),
                        "pluginVersion": getattr(self, "plugin_version", None)},
            "claudeVersion": self.version,
            "os": platform.system(),
            "python": platform.python_version(),
            "models": {"requested": requested,
                       "init": sorted(self.models["init"]),
                       "messages": sorted(self.models["messages"]),
                       "modelUsage": sorted(self.models["modelUsage"]),
                       "servingDiffersFromRequested": any(
                           requested not in m for m in observed)},
            "fixture": dict(FIXTURE_BUILDABLE,
                            revision=getattr(self, "fixture_revision", None),
                            seededViolations=[list(v) for v in SEEDED_VIOLATIONS]),
            "limits": {"sessionSeconds": SESSION_TIMEOUT_SECONDS,
                       "sessionUsd": SESSION_BUDGET_USD, "runUsd": RUN_BUDGET_USD,
                       "note": "estimated limits, not billing caps"},
            "cost": {"totalUsd": round(self.spent, 4),
                     "basis": "total_cost_usd reported by Claude Code, largest per "
                              "process; an estimate, not a bill"
                     if self.sessions else "unavailable"},
            "preflight": self.preflight,
            "checks": self.checks,
            "sessions": self.sessions,
            "stoppedBy": self.stopped,
            "teardown": self.teardown,
            "leftovers": self.report.get("leftovers", []),
            "limitations": [
                "Skill invocation evidence is indirect: the stream does not show "
                "the injected skill body.",
                "Read, Glob and Grep can read any file the account can read; this "
                "is not a sandbox.",
                "User-level skills, memory and settings may be visible to the "
                "sessions.",
            ],
            "evidenceFiles": {},
            "overall": overall,
        }


def write_evidence(directory, files):
    """Write each file once, mode 0600, refusing to overwrite."""
    os.makedirs(directory, mode=0o700, exist_ok=True)
    for name, data in files.items():
        fd = os.open(os.path.join(directory, name),
                     os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)


def finish(run):
    """Scan, write the evidence and return the exit code."""
    report = run.build_report()
    hashes = {name: sha256_bytes(data) for name, data in run.evidence_files.items()}
    report["evidenceFiles"] = hashes
    files = dict(run.evidence_files)
    files["report.json"] = (json.dumps(report, indent=2, sort_keys=True,
                                       ensure_ascii=True) + "\n").encode("ascii")
    leaks = set()
    if run.scrub is not None:
        for data in files.values():
            leaks.update(run.scrub.leaks(data.decode("ascii", "replace")))
    if leaks:
        print("live_smoke: the redaction scan found private content (%s); no "
              "evidence file was kept. Overall: ERROR" % ", ".join(sorted(leaks)),
              file=sys.stderr)
        return EXIT_OTHER
    try:
        write_evidence(run.evidence, files)
    except OSError:
        print("live_smoke: the evidence could not be written. Overall: ERROR",
              file=sys.stderr)
        return EXIT_OTHER
    for check in CHECK_IDS:
        entry = report["checks"][check]
        print("%s %s %s" % (check, entry["status"], entry["reason"]))
    print("report.json sha256 %s" % sha256_bytes(files["report.json"]))
    print("overall: %s" % report["overall"])
    return exit_code_for(report["overall"])


def run_steps(run):
    """Preflight, then the checks in order. Statuses are set on run."""
    claude = shutil.which("claude")
    if claude is None:
        run.preflight = {"status": BLOCKED, "reason": "claude-missing"}
        return
    run.claude = claude
    status, reason, version = claude_version(claude)
    run.version = version
    if status != PASS:
        run.preflight = {"status": status, "reason": reason}
        return
    validator = subprocess.run(
        [sys.executable, "-I", str(Path(run.toolkit, "scripts", "validate_toolkit.py")),
         "--root=" + run.toolkit], cwd=run.toolkit, stdin=subprocess.DEVNULL,
        capture_output=True, timeout=COMMAND_TIMEOUT_SECONDS, shell=False, check=False)
    if validator.returncode != 0:
        run.preflight = {"status": FAIL, "reason": "toolkit-validator-failed"}
        return
    run.preflight = {"status": PASS, "reason": "ready"}
    run.prepare()
    for check in ("L0", "L1", "L2", "L3", "L4a", "L4b"):
        run.session(check)
    run.invalid_plugin()
    run.removal()
    run.session("L5")
    if run.checks["L1"]["status"] == PASS and hash_assets(run.clone) != run.asset_hashes:
        run.set("L1", FAIL, "clone-changed")


def live_run(toolkit, revision, evidence):
    run = Run(toolkit, revision, evidence)
    try:
        try:
            run_steps(run)
        except Exception as exc:  # noqa: BLE001 - every failure becomes ERROR
            run.teardown["problems"].append("internal error (%s)" % exc.__class__.__name__)
            try:
                if run.installed and run.clone:
                    run.removal()
            except Exception as again:  # noqa: BLE001
                run.teardown["problems"].append(
                    "removal error (%s)" % again.__class__.__name__)
    finally:
        # Raw output lives under the temporary directory: removed on every path.
        run.cleanup()
    if run.prepared:
        run.report["leftovers"] = run.leftovers()
    if run.stopped:
        for check in CHECK_IDS:
            if run.checks[check]["status"] == NOT_RUN:
                run.checks[check]["reason"] = "stopped: " + run.stopped
    return finish(run)


def print_plan():
    print("live_smoke: live mode is off; no claude process was started.")
    print("Checks: L0 control, L1 loading, L2 skill, L3 agent, L4a write "
          "control, L4b mutation request, L5 after removal, L6 invalid plugin.")
    print("Estimated limits, not billing caps: %d seconds and %.2f USD per "
          "session, %.2f USD per run." % (SESSION_TIMEOUT_SECONDS,
                                          SESSION_BUDGET_USD, RUN_BUDGET_USD))
    print("Session command form, per check:")
    for check in SESSIONS:
        argv = session_argv("claude", check, SESSION_BUDGET_USD)
        print("  %s: %s" % (check, " ".join(
            json.dumps(a) if (" " in a or not a) else a for a in argv)))
    print("To run: python scripts/live_smoke.py --toolkit <clean-checkout> "
          "--expect-revision <40-hex> --evidence-dir <new-dir> --live")
    print("Maintainers only. Never in CI.")


def main(argv=None):
    argv = sys.argv[1:] if argv is None else list(argv)
    if any(word in item for item in argv for word in FORBIDDEN_ARGUMENTS):
        print("live_smoke: permission bypass is not supported", file=sys.stderr)
        return EXIT_USAGE
    try:
        args = build_parser().parse_args(argv)
    except UsageError as exc:
        print("live_smoke: usage error: %s" % exc, file=sys.stderr)
        return EXIT_USAGE
    if os.environ.get("CI"):
        print("live_smoke: CI is set; live sessions never run in CI. No claude "
              "process was started.", file=sys.stderr)
        return EXIT_USAGE
    if not args.live:
        print_plan()
        return EXIT_USAGE
    try:
        toolkit, evidence = check_arguments(args)
        os.makedirs(evidence, mode=0o700, exist_ok=True)
    except UsageError as exc:
        print("live_smoke: usage error: %s" % exc, file=sys.stderr)
        return EXIT_USAGE
    except OSError:
        print("live_smoke: usage error: the evidence directory cannot be created",
              file=sys.stderr)
        return EXIT_USAGE
    return live_run(toolkit, args.expect_revision, evidence)


if __name__ == "__main__":
    sys.exit(main())
