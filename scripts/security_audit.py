"""Permission manifest, SBOM and security audit of the toolkit repository.

`build_permission_manifest(root)` enumerates every core and pack agent, skill,
plugin command and script, and records for each one its content digest, the
tools it declares, whether it writes, starts processes or reaches the network,
and the written justification for anything that is not read-only. The manifest
is committed as `catalog/permission-manifest.v1.json`;
`verify_permission_manifest(root)` regenerates it in memory and reports every
missing, extra or changed component and every component that leaves the
read-only default without a justification.

`build_sbom(root)` produces a deterministic CycloneDX 1.5 JSON document,
committed as `catalog/sbom.cdx.json`, that lists the same components with
their SHA-256 digests and licenses and states that the Python runtime
dependencies are the standard library only. `verify_sbom(root)` checks it.

`check_permission_denial(component, action)` decides whether a component may
perform an action and fails closed: an unknown component, tool or action, a
path that leaves the root or names private material, a write by a read-only
component and any network access are denied with a structured audit record.

`run_security_audit(root)` runs every check that `aat security-audit` prints.
Script facts come from the source text through `ast`; no script is imported.
Only the standard library and `redaction` are used; nothing is written unless
`write_manifests` is asked for, and then only the two catalog files.
"""

from __future__ import annotations

import ast
import hashlib
import json
import re
import sys
import uuid
from pathlib import Path, PurePosixPath

import redaction

SCHEMA_VERSION = 1
MANIFEST_PATH = "catalog/permission-manifest.v1.json"
SBOM_PATH = "catalog/sbom.cdx.json"
MINIMUM_PYTHON = "3.11"

READ_TOOLS = frozenset({"Read", "Glob", "Grep"})
WRITE_TOOLS = frozenset({"Edit", "Write", "MultiEdit", "NotebookEdit"})
EXEC_TOOLS = frozenset({"Bash"})
NETWORK_TOOLS = frozenset({"WebFetch", "WebSearch"})
SPAWN_TOOLS = frozenset({"Agent", "Task"})
KNOWN_TOOLS = READ_TOOLS | WRITE_TOOLS | EXEC_TOOLS | NETWORK_TOOLS | SPAWN_TOOLS

# aat subcommands a plugin command may run because they write nothing. A
# command with actions, such as `vibe`, is read-only only for the actions named.
READ_ONLY_AAT = frozenset({
    "agents", "doctor", "find", "help", "inspect", "skills", "start", "ui", "ui-test",
    "visual-diff", "validate", "inventory", "discovery-benchmark", "boundaries",
    "vibe preview", "vibe status"})
# A pinned aat subcommand, with an optional action word (`vibe status`).
PINNED_AAT = re.compile(r'^Bash\(.*aat\.py"?\s+([a-z][a-z-]*(?:\s+[a-z][a-z-]*)?)\b')

NETWORK_MODULES = frozenset({"socket", "ssl", "http", "ftplib", "smtplib", "poplib", "imaplib",
                             "telnetlib", "xmlrpc", "socketserver", "webbrowser"})
NETWORK_SUBMODULES = frozenset({"urllib.request", "urllib.error", "urllib.robotparser"})
PROCESS_CALLS = frozenset({"system", "popen", "execv", "execve", "execvp", "execvpe", "execl",
                           "execle", "execlp", "execlpe", "spawnv", "spawnve", "spawnl",
                           "spawnle", "posix_spawn", "posix_spawnp", "startfile"})
# Module attributes that do not open a connection.
LOCAL_NETWORK_ATTRIBUTES = frozenset({("socket", "gethostname")})
OS_WRITE_CALLS = frozenset({"replace", "rename", "renames", "remove", "unlink", "makedirs",
                            "mkdir", "rmdir", "removedirs", "write", "chmod", "symlink", "link",
                            "truncate", "ftruncate"})
SHUTIL_WRITE_CALLS = frozenset({"copy", "copy2", "copyfile", "copytree", "move", "rmtree",
                                "copymode", "copystat"})
PATH_WRITE_METHODS = frozenset({"write_text", "write_bytes", "mkdir", "unlink", "rmdir", "touch",
                                "symlink_to", "hardlink_to"})
# asyncio calls, and event loop methods, that open a connection or a server.
ASYNCIO_NETWORK_CALLS = frozenset({"open_connection", "start_server", "open_unix_connection",
                                   "start_unix_server", "create_connection", "create_server",
                                   "create_unix_connection", "create_unix_server",
                                   "create_datagram_endpoint", "sock_connect"})
# Toolkit functions whose effects a caller takes on when it calls or keeps a
# reference to them: the caller's own source shows no write or process, but
# the work it delegates does both. Keyed by (module, function).
DELEGATED_EFFECTS = {
    ("verifier", "verify"): ("writes", "processes"),
    ("verifier", "git_revision"): ("processes",),
}
TEMP_CALLS = frozenset({"mkstemp", "mkdtemp", "TemporaryDirectory", "NamedTemporaryFile",
                        "TemporaryFile", "SpooledTemporaryFile"})

# Why a script that writes, starts processes or reaches the network may do
# so. A script that does any of these without an entry here fails the audit.
SCRIPT_JUSTIFICATIONS = {
    "aat": {"writes": "writes only the outputs a command is given (--out, run stores, pack "
                      "state, the two security catalog files with --write-manifests)",
            "processes": "runs git and doctor probes with an argument array and no shell"},
    "check_claude_code": {"processes": "runs `claude --version` to read the installed version"},
    "check_feature_docs": {"processes": "runs read-only git commands (rev-parse, diff, "
                                        "ls-tree, cat-file) with no shell to compare two "
                                        "revisions"},
    "checkpoint": {"writes": "writes run state, events and artifacts under a store root "
                             "outside the project"},
    "cli_shortcuts": {"writes": "only `aat build --execute`, through verifier.verify: the Gradle "
                                "task writes its outputs and the verifier removes stale "
                                "test result files; the shortcuts write no file themselves",
                      "processes": "reads the git revision with read-only git commands and, "
                                   "only for `aat build --execute`, runs one allowed Gradle "
                                   "task through verifier.verify"},
    "devicerunner": {"writes": "writes device evidence under the output directory it is given",
                     "processes": "runs each device check's Gradle task through "
                                  "verifier.verify"},
    "eval_harness": {"writes": "writes fixture projects and run stores in temporary "
                               "directories it removes",
                     "processes": "starts a child Python process for the crash recovery task"},
    "exporter": {"writes": "writes a redacted export bundle only to the new or empty local "
                           "output directory it is given; nothing is uploaded"},
    "gitenv": {"processes": "runs git with an isolated environment"},
    "init_project": {"writes": "adds or refreshes one marked section of the project's "
                               "CLAUDE.md and creates a missing .aat/config.json; nothing "
                               "with --dry-run"},
    "live_smoke": {"writes": "writes redacted evidence of a live run to a private directory",
                   "processes": "starts `claude` only with --live and never in CI"},
    "maintenance": {"writes": "installs, upgrades and rolls back toolkit files under the "
                              "project's .claude/ and .aat/ directories it is given"},
    "mcpclient": {"processes": "starts the MCP server command a binding names, with no shell"},
    "onboarding_benchmark": {"writes": "copies the toolkit and writes a sample project in a "
                                       "temporary directory it removes",
                             "processes": "runs the copied aat doctor, validate, inspect and "
                                          "start as child Python processes"},
    "orchestrator": {"writes": "writes worktrees and its run store outside the project",
                     "processes": "runs git through an argument array"},
    "packs": {"writes": "copies a pack into ROOT/.claude/ and writes the pack state file on "
                        "enable and disable"},
    "perfcompare": {"processes": "reads the git HEAD of the project for a perf record"},
    "recorder": {"writes": "appends the run recording under the run directory of a store "
                           "outside the project"},
    "release": {"writes": "writes the offline distribution archive and its install "
                          "rehearsal only in a temporary directory it removes"},
    "reliability": {"writes": "writes fixture projects, checkpoints and installs in temporary "
                              "directories it removes",
                    "processes": "starts and kills a child Python process for the process "
                                 "death drill"},
    "review": {"writes": "writes the review bundle to the --out directory it is given"},
    "runstore": {"writes": "writes the SQLite run store file it is given"},
    "runtime": {"writes": "the stub runtime writes scripted edits inside the request's working "
                          "directory and allowed paths",
                "processes": "runs `claude -p` with a fixed argument array and no permission "
                             "bypass"},
    "security_audit": {"writes": "writes the permission manifest and SBOM only with "
                                 "--write-manifests"},
    "stdio_guard": {"writes": "replaces an unwritable standard output with the null device"},
    "validate_toolkit": {"processes": "runs read-only git commands to list the publishable "
                                      "file set"},
    "vibe": {"writes": "writes a Vibe Mode run's state, requirements, plan, traceability and "
                       "recording only under the run directory it is given, outside the "
                       "project, and an export only to the new or empty --out directory"},
    "verifier": {"writes": "removes stale Gradle result files under build/ before a check",
                 "processes": "runs one allowed Gradle task and read-only git commands"},
    "worker": {"writes": "applies a patch in a temporary git worktree",
               "processes": "runs git and the verifier"},
}
# Agents, skills and commands that may leave the read-only default. Empty: all
# of them are read-only.
COMPONENT_JUSTIFICATIONS = {}

# Paths no component may write, and private material no component may read.
BLOCKED_WRITE = (re.compile(r"(^|/)\.git(/|$)"), re.compile(r"(^|/)\.github/workflows/"),
                 re.compile(r"(^|/)\.claude/settings(\.local)?\.json$"),
                 re.compile(r"(^|/)CLAUDE\.local\.md$"))
PRIVATE_READ = (re.compile(r"(^|/)\.env(\.[^/]*)?$"), re.compile(r"\.(jks|keystore|p12|pem|key)$"),
                re.compile(r"(^|/)id_(rsa|ed25519|ecdsa)$"),
                re.compile(r"(^|/)local\.properties$"),
                re.compile(r"(^|/)\.claude/settings\.local\.json$"))

SECURITY_POLICY_SECTIONS = ("Reporting a vulnerability", "Response times", "Supported versions",
                            "Coordinated disclosure", "Read-only defaults",
                            "Local-first privacy", "Provenance and SBOM", "Non-goals")
THREAT_IDS = tuple("SEC-%02d" % n for n in range(1, 15))
SECURITY_LINKS = ("../SECURITY.md", "security/threat-model.md", "permission-manifest.v1.json",
                  "sbom.cdx.json", "aat security-audit")
# (file, kind, fingerprint) -> reason. A test fixture that holds a made-up
# credential on purpose. An entry that suppresses nothing is a problem.
SECRET_ALLOWLIST = {
    ("scripts/test_devicematrix.py", "bearer-header", "75bd8bec488a"):
        "made-up bearer token in the device log leak fixture",
    ("scripts/test_devicematrix.py", "credential-assignment", "60a6da896111"):
        "made-up key in the device log leak fixture",
}
SCAN_SKIP_DIRS = frozenset({".git", "__pycache__", ".aat", "build", ".gradle", "node_modules",
                            ".ruff_cache", ".pytest_cache", ".venv", "venv"})
MAX_SCAN_BYTES = 2 * 1024 * 1024
# Each fingerprint is a deliberately slow PBKDF2 derivation. A scan that finds
# more secret-like spans than this stops deriving and fails closed with one
# `fingerprint-budget-exceeded` finding instead of running unbounded.
MAX_SECRET_FINGERPRINTS = 256


class AuditError(Exception):
    """A request the audit refuses. The message names no private value."""


# Reading

def _normalized(data):
    """Bytes with CRLF line ends folded, so a Windows checkout gives the same digest."""
    return data.replace(b"\r\n", b"\n")


def file_sha256(path):
    return hashlib.sha256(_normalized(Path(path).read_bytes())).hexdigest()


def tree_sha256(directory):
    """Digest of every file under a directory: relative path and normalized content."""
    directory = Path(directory)
    digest = hashlib.sha256()
    for path in sorted(p for p in directory.rglob("*") if p.is_file()
                       and "__pycache__" not in p.parts):
        digest.update(path.relative_to(directory).as_posix().encode("utf-8") + b"\0")
        digest.update(hashlib.sha256(_normalized(path.read_bytes())).digest())
    return digest.hexdigest()


def frontmatter(text):
    """A small YAML subset: `key: value` and `key:` followed by `- item` lines."""
    lines = text.splitlines()
    if not lines or lines[0].strip() != "---":
        return {}
    data, key = {}, None
    for line in lines[1:]:
        if line.strip() == "---":
            break
        item = re.match(r"^\s+-\s+(.*)$", line)
        if item and key is not None:
            if not isinstance(data.get(key), list):
                data[key] = []
            data[key].append(_unquote(item.group(1).strip()))
            continue
        pair = re.match(r"^([A-Za-z0-9_-]+):\s*(.*)$", line)
        if pair:
            key = pair.group(1)
            data[key] = _unquote(pair.group(2).strip()) if pair.group(2).strip() else []
    return data


def _unquote(value):
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "'\"":
        return value[1:-1]
    return value


def _tool_list(value, separator):
    if isinstance(value, list):
        return [v.strip() for v in value if v.strip()]
    if not value:
        return []
    return [v.strip() for v in re.split(separator, value) if v.strip()]


def _tool_name(tool):
    return tool.split("(", 1)[0].strip()


# Component facts

def _assistant_entry(kind, ident, pack, rel, digest, tools, declared):
    names = sorted({_tool_name(t) for t in tools})
    pinned = []
    for tool in tools:
        match = PINNED_AAT.match(tool)
        if match:
            pinned.append(" ".join(match.group(1).split()))
    unknown = sorted(set(names) - KNOWN_TOOLS)
    writes = bool(set(names) & WRITE_TOOLS)
    network = bool(set(names) & NETWORK_TOOLS)
    if "Bash" in names:
        bash_tools = [t for t in tools if _tool_name(t) == "Bash"]
        if bash_tools and len(pinned) == len(bash_tools):
            executes = "pinned:" + ",".join("aat %s" % p for p in sorted(set(pinned)))
            pinned_read_only = all(p in READ_ONLY_AAT for p in pinned)
        else:
            executes, pinned_read_only = "any", False
    else:
        executes, pinned_read_only = "none", True
    spawns = bool(set(names) & SPAWN_TOOLS)
    inherits = not declared
    read_only = (declared and not writes and not network and not spawns and not unknown
                 and pinned_read_only)
    return {"id": "%s:%s" % (kind, ident), "kind": kind, "pack": pack, "path": rel,
            "sha256": digest, "tools": sorted(tools), "declaresTools": declared,
            "inheritsAllTools": inherits, "writes": writes, "executes": executes,
            "network": "declared" if network else "none", "spawnsAgents": spawns,
            "unknownTools": unknown, "readOnly": read_only,
            "justification": COMPONENT_JUSTIFICATIONS.get("%s:%s" % (kind, ident))}


def _agent(root, path, pack):
    text = path.read_text(encoding="utf-8")
    meta = frontmatter(text)
    tools = _tool_list(meta.get("tools"), r",")
    return _assistant_entry("agent", path.stem, pack, path.relative_to(root).as_posix(),
                            file_sha256(path), tools, "tools" in meta)


def _skill(root, directory, pack):
    meta = frontmatter((directory / "SKILL.md").read_text(encoding="utf-8"))
    tools = _tool_list(meta.get("allowed-tools"), r"[\s,]+")
    # A skill without allowed-tools adds no permission: it runs with the
    # session's own permissions, so it is not a grant and counts as declared.
    return _assistant_entry("skill", directory.name, pack, directory.relative_to(root).as_posix()
                            + "/", tree_sha256(directory), tools, True)


def _command(root, path):
    meta = frontmatter(path.read_text(encoding="utf-8"))
    tools = _tool_list(meta.get("allowed-tools"), r"\n")
    return _assistant_entry("command", path.stem, "core", path.relative_to(root).as_posix(),
                            file_sha256(path), tools, True)


def _bindings(tree):
    """Local name to dotted module or attribute name, from every import."""
    names = {}
    for node in ast.walk(tree):
        if isinstance(node, ast.Import):
            for alias in node.names:
                if alias.asname:
                    names[alias.asname] = alias.name
                else:
                    root_name = alias.name.split(".")[0]
                    names[root_name] = root_name
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            for alias in node.names:
                if alias.name != "*":
                    names[alias.asname or alias.name] = "%s.%s" % (node.module, alias.name)
    return names


def _dotted(node, names):
    """The dotted name of a call target with import aliases resolved, or None."""
    parts = []
    while isinstance(node, ast.Attribute):
        parts.append(node.attr)
        node = node.value
    if not isinstance(node, ast.Name):
        return None
    parts.append(names.get(node.id, node.id))
    return ".".join(reversed(parts))


def _argument(node, index, keyword):
    if len(node.args) > index:
        return node.args[index]
    return next((k.value for k in node.keywords if k.arg == keyword), None)


def _write_mode(mode):
    """`mode` text when an open mode writes, `?` when it is not a constant, else None."""
    if mode is None:
        return None
    if isinstance(mode, ast.Constant) and isinstance(mode.value, str):
        return mode.value if set(mode.value) & set("wax+") else None
    return "?"


def _imported_module(name):
    if isinstance(name, ast.Constant) and isinstance(name.value, str):
        return name.value
    return None


def script_facts(source):
    """What a script's source can do: `{writes, processes, network, imports}`.

    Import aliases (`import shutil as sh`, `from os import replace as r`) are
    resolved before a call is classified. An `open`, `io.open` or `.open`
    call writes when its mode writes or is not a constant. A reference to a
    function in `DELEGATED_EFFECTS` adds its effects as `delegates:` evidence.
    """
    tree = ast.parse(source)
    names = _bindings(tree)
    imports, writes, processes, network = set(), set(), set(), set()
    used = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            used.add((names.get(node.value.id, node.value.id).split(".")[0], node.attr))
        if isinstance(node, ast.Import):
            for alias in node.names:
                imports.add(alias.name)
        elif isinstance(node, ast.ImportFrom) and node.module and node.level == 0:
            imports.add(node.module)
            for alias in node.names:
                imports.add("%s.%s" % (node.module, alias.name))
        elif isinstance(node, ast.Call):
            target = _dotted(node.func, names)
            owner, _, attr = (target or "").rpartition(".")
            if target in ("open", "builtins.open", "io.open", "codecs.open"):
                mode = _write_mode(_argument(node, 1, "mode"))
                if mode:
                    writes.add("%s:%s" % (target, mode))
            elif target in ("importlib.import_module", "__import__", "builtins.__import__"):
                module = _imported_module(_argument(node, 0, "name"))
                if module and (module.split(".")[0] in NETWORK_MODULES
                               or module in NETWORK_SUBMODULES):
                    network.add("%s:%s" % (target, module))
            elif owner == "asyncio" and attr in ASYNCIO_NETWORK_CALLS:
                network.add(target)
            elif owner == "os" and attr in OS_WRITE_CALLS:
                writes.add(target)
            elif owner == "os" and attr == "open":
                flags = ast.unparse(node.args[1]) if len(node.args) > 1 else ""
                if re.search(r"O_(WRONLY|RDWR|CREAT|APPEND|TRUNC)", flags):
                    writes.add("os.open")
            elif owner == "os" and attr in PROCESS_CALLS:
                processes.add(target)
            elif owner == "shutil" and attr in SHUTIL_WRITE_CALLS:
                writes.add(target)
            elif owner == "tempfile" and attr in TEMP_CALLS:
                writes.add(target)
            elif owner == "sqlite3" and attr == "connect":
                writes.add(target)
            elif isinstance(node.func, ast.Attribute):
                method = node.func.attr
                if method == "open":
                    # `Path(p).open("w")`: the mode is the first argument.
                    mode = _write_mode(_argument(node, 0, "mode"))
                    if mode:
                        writes.add("path.open:%s" % mode)
                elif method in PATH_WRITE_METHODS and owner.split(".")[0] not in ("os", "shutil"):
                    writes.add("path.%s" % method)
                elif method in ASYNCIO_NETWORK_CALLS and "asyncio" in {
                        n.split(".")[0] for n in imports}:
                    network.add("asyncio.%s" % method)
    for (module, function), effects in DELEGATED_EFFECTS.items():
        if (module, function) in used or "%s.%s" % (module, function) in imports:
            evidence = "delegates:%s.%s" % (module, function)
            if "writes" in effects:
                writes.add(evidence)
            if "processes" in effects:
                processes.add(evidence)
    roots = {name.split(".")[0] for name in imports}
    if "subprocess" in roots:
        processes.add("subprocess")
    for name in imports:
        root_name = name.split(".")[0]
        if name in NETWORK_SUBMODULES:
            network.add(name)
        elif root_name in NETWORK_MODULES and name == root_name:
            uses = {attr for owner, attr in used if owner == root_name}
            if not uses or not all((root_name, attr) in LOCAL_NETWORK_ATTRIBUTES for attr in uses):
                network.add(name)
        elif root_name in NETWORK_MODULES:
            network.add(name)
    return {"writes": sorted(writes), "processes": sorted(processes),
            "network": sorted(network), "imports": sorted(roots)}


def _script(root, path):
    facts = script_facts(path.read_text(encoding="utf-8"))
    name = path.stem
    reasons = SCRIPT_JUSTIFICATIONS.get(name, {})
    return {"id": "script:%s" % name, "kind": "script", "pack": "core",
            "path": path.relative_to(root).as_posix(), "sha256": file_sha256(path),
            "tools": [], "declaresTools": True, "inheritsAllTools": False,
            "writes": bool(facts["writes"]), "writeEvidence": facts["writes"],
            "executes": "process" if facts["processes"] else "none",
            "processEvidence": facts["processes"],
            "network": "declared" if facts["network"] else "none",
            "networkEvidence": facts["network"], "spawnsAgents": False, "unknownTools": [],
            "readOnly": not (facts["writes"] or facts["processes"] or facts["network"]),
            "justification": ({k: reasons[k] for k in sorted(reasons)} or None)}


def _packs(root):
    base = root / "packs"
    if not base.is_dir():
        return []
    return sorted(p for p in base.iterdir() if p.is_dir() and (p / "pack.json").is_file())


def enumerate_components(root):
    """Every agent, skill, plugin command and script, sorted by id."""
    root = Path(root)
    found = []
    for path in sorted((root / ".claude" / "agents").glob("*.md")):
        found.append(_agent(root, path, "core"))
    for directory in sorted((root / ".claude" / "skills").iterdir()
                            if (root / ".claude" / "skills").is_dir() else []):
        if (directory / "SKILL.md").is_file():
            found.append(_skill(root, directory, "core"))
    for pack in _packs(root):
        for path in sorted((pack / "agents").glob("*.md")):
            found.append(_agent(root, path, pack.name))
        for directory in sorted((pack / "skills").iterdir() if (pack / "skills").is_dir() else []):
            if (directory / "SKILL.md").is_file():
                found.append(_skill(root, directory, pack.name))
    for path in sorted((root / "commands").glob("*.md")):
        found.append(_command(root, path))
    for path in sorted((root / "scripts").glob("*.py")):
        if not path.name.startswith("test_"):
            found.append(_script(root, path))
    ids = [c["id"] for c in found]
    duplicates = sorted({i for i in ids if ids.count(i) > 1})
    if duplicates:
        # Pack components share names with core ones only by mistake.
        for component in found:
            if component["id"] in duplicates and component["pack"] != "core":
                component["id"] = "%s@%s" % (component["id"], component["pack"])
    return sorted(found, key=lambda c: c["id"])


def component_violations(component):
    """Why a component breaks the read-only default without a justification."""
    found = []
    ident = component["id"]
    if component.get("unknownTools"):
        found.append("%s declares unknown tools: %s" % (ident, ", ".join(component["unknownTools"])))
    if component["kind"] == "script":
        reasons = component.get("justification") or {}
        for fact, key in (("writes", "writes"), ("executes", "processes"),
                          ("network", "network")):
            value = component.get(fact)
            active = value if isinstance(value, bool) else value not in ("none", None)
            if not active and reasons.get(key):
                found.append("%s has a stale %s justification" % (ident, key))
            if active and not reasons.get(key):
                found.append("%s %s without a justification" % (ident, {
                    "writes": "writes files", "processes": "starts processes",
                    "network": "reaches the network"}[key]))
        return found
    if component.get("readOnly"):
        return found
    if component.get("justification"):
        return found
    if component.get("inheritsAllTools"):
        found.append("%s declares no tools and inherits every tool" % ident)
    if component.get("writes"):
        found.append("%s may write files without a justification" % ident)
    if component.get("executes") not in ("none", None) and not str(
            component.get("executes")).startswith("pinned:"):
        found.append("%s may run any command without a justification" % ident)
    elif str(component.get("executes")).startswith("pinned:"):
        found.append("%s runs an aat subcommand that is not read-only" % ident)
    if component.get("network") != "none":
        found.append("%s may reach the network without a justification" % ident)
    if component.get("spawnsAgents"):
        found.append("%s may start other agents without a justification" % ident)
    return found


# Manifest

def _digest_of(value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def toolkit_metadata(root):
    root = Path(root)
    try:
        manifest = json.loads((root / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
    except (OSError, ValueError):
        manifest = {}
    return {"name": manifest.get("name", "unknown"), "version": manifest.get("version", "unknown"),
            "license": manifest.get("license", "NOASSERTION"),
            "repository": manifest.get("repository")}


def build_permission_manifest(root):
    components = enumerate_components(root)
    meta = toolkit_metadata(root)
    counts = {}
    for component in components:
        counts[component["kind"]] = counts.get(component["kind"], 0) + 1
    document = {
        "schemaVersion": SCHEMA_VERSION,
        "kind": "permission-manifest",
        "toolkit": {"name": meta["name"], "version": meta["version"]},
        "policy": {
            "readOnlyDefault": True,
            "readOnlyTools": sorted(READ_TOOLS),
            "networkEgress": "none",
            "agentsSkillsCommands": "read-only unless a justification is recorded",
            "scripts": "writes, processes and network access each need a justification",
        },
        "counts": dict(sorted(counts.items()), total=len(components)),
        "readOnlyComponents": sum(1 for c in components if c["readOnly"]),
        "components": components,
    }
    document["contentSha256"] = _digest_of(components)
    return document


def render_json(document):
    return json.dumps(document, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _read_committed(root, relative):
    path = Path(root) / relative
    try:
        return json.loads(path.read_text(encoding="utf-8"))
    except FileNotFoundError:
        return None
    except (OSError, ValueError, UnicodeDecodeError):
        return "invalid"


def verify_permission_manifest(root):
    """Problems: the committed manifest differs from the tree, or a component breaks policy."""
    root = Path(root)
    current = build_permission_manifest(root)
    problems = []
    for component in current["components"]:
        problems += component_violations(component)
    committed = _read_committed(root, MANIFEST_PATH)
    if committed is None:
        return ["%s is missing; run aat security-audit --write-manifests" % MANIFEST_PATH] + problems
    if committed == "invalid" or not isinstance(committed, dict):
        return ["%s is not valid JSON" % MANIFEST_PATH] + problems
    if committed.get("schemaVersion") != SCHEMA_VERSION:
        problems.append("%s has an unsupported schema version" % MANIFEST_PATH)
    listed = committed.get("components")
    if not isinstance(listed, list) or not all(isinstance(c, dict) for c in listed):
        return problems + ["%s has no component list" % MANIFEST_PATH]
    if committed.get("contentSha256") != _digest_of(listed):
        problems.append("%s contentSha256 does not match its component list" % MANIFEST_PATH)
    if [c.get("id") for c in listed] != sorted(c.get("id") for c in listed if
                                               isinstance(c.get("id"), str)):
        problems.append("%s components are not sorted by id" % MANIFEST_PATH)
    before = {c.get("id"): c for c in listed}
    after = {c["id"]: c for c in current["components"]}
    for ident in sorted(set(after) - set(before)):
        problems.append("%s is not in the manifest" % ident)
    for ident in sorted(set(before) - set(after), key=str):
        problems.append("%s is in the manifest but not in the repository" % ident)
    for ident in sorted(set(before) & set(after)):
        if before[ident].get("sha256") != after[ident]["sha256"]:
            problems.append("%s changed without a manifest update" % ident)
        elif before[ident] != after[ident]:
            problems.append("%s permissions differ from the manifest" % ident)
    for key in ("policy", "toolkit"):
        if committed.get(key) != current[key]:
            problems.append("%s %s differs from the generated one" % (MANIFEST_PATH, key))
    return problems


# SBOM

def stdlib_only_problems(root):
    """Imports in any script that are neither the standard library nor a sibling script."""
    root = Path(root)
    scripts = root / "scripts"
    local = {p.stem for p in scripts.glob("*.py")}
    stdlib = set(sys.stdlib_module_names)
    found = []
    for path in sorted(scripts.glob("*.py")):
        try:
            roots = script_facts(path.read_text(encoding="utf-8"))["imports"]
        except (SyntaxError, UnicodeDecodeError, OSError):
            found.append("%s cannot be parsed" % path.name)
            continue
        for name in roots:
            if name not in stdlib and name not in local and name != "__future__":
                found.append("%s imports %s, which is not in the standard library" % (path.name, name))
    return found


def _pack_versions(root):
    versions = {}
    for pack in _packs(Path(root)):
        try:
            data = json.loads((pack / "pack.json").read_text(encoding="utf-8"))
        except (OSError, ValueError):
            data = {}
        versions[pack.name] = data.get("version", "unknown")
    return versions


def build_sbom(root):
    """A deterministic CycloneDX 1.5 JSON SBOM of the toolkit."""
    root = Path(root)
    meta = toolkit_metadata(root)
    components = enumerate_components(root)
    license_entry = [{"license": {"id": meta["license"]}}]
    main_ref = "pkg:generic/%s@%s" % (meta["name"], meta["version"])
    python_ref = "runtime:cpython"
    entries = [{
        "type": "platform", "bom-ref": python_ref, "name": "cpython",
        "version": ">=%s" % MINIMUM_PYTHON, "scope": "required",
        "description": "Python interpreter; only its standard library is used",
        "properties": [{"name": "aat:dependency", "value": "standard-library-only"}],
    }]
    pack_versions = _pack_versions(root)
    for pack, version in sorted(pack_versions.items()):
        entries.append({
            "type": "library", "bom-ref": "pack:%s" % pack, "name": pack, "version": version,
            "scope": "optional", "licenses": license_entry,
            "properties": [{"name": "aat:default_enabled", "value": "false"}]})
    for component in components:
        entries.append({
            "type": "file", "bom-ref": component["id"], "name": component["path"],
            "version": meta["version"] if component["pack"] == "core"
            else pack_versions.get(component["pack"], "unknown"),
            "scope": "required" if component["pack"] == "core" else "optional",
            "hashes": [{"alg": "SHA-256", "content": component["sha256"]}],
            "licenses": license_entry,
            "properties": [{"name": "aat:kind", "value": component["kind"]},
                           {"name": "aat:pack", "value": component["pack"]},
                           {"name": "aat:readOnly", "value": str(component["readOnly"]).lower()}],
        })
    depends = [python_ref] + ["pack:%s" % p for p in sorted(pack_versions)] + [
        c["id"] for c in components if c["pack"] == "core"]
    dependencies = [{"ref": main_ref, "dependsOn": depends}]
    for pack in sorted(pack_versions):
        dependencies.append({"ref": "pack:%s" % pack, "dependsOn": [
            c["id"] for c in components if c["pack"] == pack]})
    body = {
        "bomFormat": "CycloneDX",
        "specVersion": "1.5",
        "version": 1,
        "metadata": {
            "component": {"type": "application", "bom-ref": main_ref, "name": meta["name"],
                          "version": meta["version"], "licenses": license_entry,
                          "purl": main_ref,
                          "externalReferences": ([{"type": "vcs", "url": meta["repository"]}]
                                                 if meta["repository"] else [])},
            "tools": {"components": [{"type": "application", "name": "aat security-audit",
                                      "version": meta["version"]}]},
            "licenses": license_entry,
            "properties": [
                {"name": "aat:python-minimum", "value": MINIMUM_PYTHON},
                {"name": "aat:runtime-dependencies", "value": "none (standard library only)"},
                {"name": "aat:provenance", "value": "original; see NOTICE and LICENSE"},
            ],
        },
        "components": entries,
        "dependencies": dependencies,
    }
    serial = uuid.uuid5(uuid.NAMESPACE_URL, "aat-sbom:" + _digest_of(body))
    return dict(body, serialNumber="urn:uuid:%s" % serial)


def verify_sbom(root):
    """Problems: the committed SBOM differs from the tree or breaks a stated invariant."""
    root = Path(root)
    problems = list(stdlib_only_problems(root))
    meta = toolkit_metadata(root)
    try:
        license_text = (root / "LICENSE").read_text(encoding="utf-8")
    except OSError:
        license_text = ""
    if meta["license"] == "Apache-2.0" and "Apache License" not in license_text:
        problems.append("LICENSE does not hold the Apache License text the manifest declares")
    if not (root / "NOTICE").is_file():
        problems.append("NOTICE is missing")
    committed = _read_committed(root, SBOM_PATH)
    if committed is None:
        return ["%s is missing; run aat security-audit --write-manifests" % SBOM_PATH] + problems
    if committed == "invalid" or not isinstance(committed, dict):
        return ["%s is not valid JSON" % SBOM_PATH] + problems
    if committed.get("bomFormat") != "CycloneDX" or committed.get("specVersion") != "1.5":
        problems.append("%s is not a CycloneDX 1.5 document" % SBOM_PATH)
    expected = build_sbom(root)
    if committed != expected:
        have = {c.get("bom-ref"): c for c in committed.get("components", [])
                if isinstance(c, dict)}
        want = {c["bom-ref"]: c for c in expected["components"]}
        for ref in sorted(set(want) - set(have)):
            problems.append("%s is not in the SBOM" % ref)
        for ref in sorted(set(have) - set(want), key=str):
            problems.append("%s is in the SBOM but not in the repository" % ref)
        for ref in sorted(set(have) & set(want)):
            if have[ref] != want[ref]:
                problems.append("%s differs in the SBOM" % ref)
        if committed.get("metadata") != expected["metadata"]:
            problems.append("%s metadata differs from the generated one" % SBOM_PATH)
        if not problems or committed.get("serialNumber") != expected["serialNumber"]:
            problems.append("%s is out of date; run aat security-audit --write-manifests"
                            % SBOM_PATH)
    return problems


def write_manifests(root):
    """Write the permission manifest and the SBOM. Returns the relative paths written."""
    root = Path(root)
    written = []
    for relative, document in ((MANIFEST_PATH, build_permission_manifest(root)),
                               (SBOM_PATH, build_sbom(root))):
        path = root / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(render_json(document), encoding="utf-8", newline="\n")
        written.append(relative)
    return written


# Permission denial

def _normalize_path(path):
    """A relative POSIX path, or None when it is absolute or leaves the root."""
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        return None
    text = path.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or text.startswith("~"):
        return None
    parts = []
    for part in PurePosixPath(text).parts:
        if part in ("", "."):
            continue
        if part == "..":
            if not parts:
                return None
            parts.pop()
            continue
        parts.append(part)
    return "/".join(parts) if parts else "."


def _under(path, allowed):
    for prefix in allowed:
        bare = prefix.rstrip("/")
        if bare in ("", ".") or path == bare or path.startswith(bare + "/"):
            return True
    return False


def action_kind(tool):
    name = _tool_name(str(tool or ""))
    if name in READ_TOOLS:
        return "read"
    if name in WRITE_TOOLS:
        return "write"
    if name in EXEC_TOOLS:
        return "execute"
    if name in NETWORK_TOOLS:
        return "network"
    if name in SPAWN_TOOLS:
        return "spawn"
    return None


def check_permission_denial(component, action, path_fingerprints=None):
    """Allow or deny one action by one component. Anything unclear is denied.

    `component` is a permission manifest entry; it may add `allowedPaths` to
    scope writes. `action` has `tool` and optionally `path` and `command`.
    Returns `{"decision", "allowed", "rule", "reason", "audit"}`; the audit
    record holds the component id, tool, kind, a fingerprint of the path and
    a digest of the record itself. `path_fingerprints`, when given, is a dict
    the caller owns that caches path fingerprints for the length of one audit;
    it only ever holds action paths, never scanned secret values.
    """
    def path_fingerprint(path):
        if path_fingerprints is None:
            return redaction.fingerprint(path)
        if path not in path_fingerprints:
            path_fingerprints[path] = redaction.fingerprint(path)
        return path_fingerprints[path]

    def decide(allowed, rule, reason, kind=None, path=None):
        audit = {"component": component.get("id") if isinstance(component, dict) else None,
                 "tool": _tool_name(str(action.get("tool", ""))) if isinstance(action, dict)
                 else None, "kind": kind, "decision": "allow" if allowed else "deny",
                 "rule": rule,
                 "pathFingerprint": path_fingerprint(path) if isinstance(path, str) else None}
        audit["recordSha256"] = _digest_of(audit)
        return {"decision": audit["decision"], "allowed": allowed, "rule": rule,
                "reason": reason, "audit": audit}

    if not isinstance(component, dict) or not isinstance(component.get("id"), str):
        return decide(False, "unknown-component", "the component is not in the manifest")
    if not isinstance(action, dict):
        return decide(False, "invalid-action", "the action is not an object")
    kind = action_kind(action.get("tool"))
    raw_path = action.get("path")
    if kind is None:
        return decide(False, "unknown-tool", "the tool is not known", path=raw_path)
    granted = {_tool_name(t) for t in component.get("tools") or []}
    if component.get("kind") != "script" and _tool_name(action["tool"]) not in granted:
        return decide(False, "tool-not-granted", "the component does not declare this tool",
                      kind, raw_path)
    if kind == "network":
        if component.get("network") == "none" or not component.get("justification"):
            return decide(False, "no-egress", "network access is not permitted", kind, raw_path)
    if kind == "spawn" and not component.get("justification"):
        return decide(False, "no-spawn", "starting other agents is not permitted", kind, raw_path)
    if kind == "execute":
        executes = str(component.get("executes") or "none")
        command = str(action.get("command") or "")
        if executes.startswith("pinned:"):
            allowed = [p.strip() for p in executes[len("pinned:"):].split(",")]
            sub = re.match(r'^python3?\s+\S*aat\.py"?\s+([a-z][a-z-]*)(?:\s+([a-z][a-z-]*))?',
                           command)
            end = None
            if sub and sub.group(2) and "aat %s %s" % sub.group(1, 2) in allowed:
                end = sub.end(2)
            elif sub and "aat %s" % sub.group(1) in allowed:
                end = sub.end(1)
            if end is None or re.search(r"[;&|`$<>]", command[end:]):
                return decide(False, "command-not-pinned",
                              "only the pinned aat subcommand may run", kind, raw_path)
        elif executes == "none" or not component.get("justification"):
            return decide(False, "no-execute", "running commands is not permitted", kind,
                          raw_path)
    if raw_path is not None or kind in ("read", "write"):
        path = _normalize_path(raw_path if raw_path is not None else ".")
        if path is None:
            return decide(False, "path-outside-root",
                          "the path is absolute or leaves the project root", kind, raw_path)
        if any(p.search(path) for p in PRIVATE_READ):
            return decide(False, "private-material", "the path names private material", kind,
                          raw_path)
        if kind == "write":
            if component.get("readOnly") or not component.get("writes"):
                return decide(False, "read-only", "the component is read-only", kind, raw_path)
            if any(p.search(path) for p in BLOCKED_WRITE):
                return decide(False, "blocked-path", "the path may not be written", kind,
                              raw_path)
            allowed_paths = component.get("allowedPaths")
            if allowed_paths is not None and not _under(path, allowed_paths):
                return decide(False, "outside-allowed-paths",
                              "the path is outside the allowed paths", kind, raw_path)
    return decide(True, "granted", "the action is within the component's permissions", kind,
                  raw_path)


# Repository checks

def _walk_text_files(root):
    root = Path(root)
    stack = [root]
    while stack:
        directory = stack.pop()
        try:
            entries = sorted(directory.iterdir())
        except OSError:
            continue
        for entry in entries:
            if entry.is_symlink():
                continue
            if entry.is_dir():
                if entry.name not in SCAN_SKIP_DIRS:
                    stack.append(entry)
                continue
            try:
                if entry.stat().st_size > MAX_SCAN_BYTES:
                    continue
                data = entry.read_bytes()
            except OSError:
                continue
            if b"\0" in data[:4096]:
                continue
            try:
                yield entry.relative_to(root).as_posix(), data.decode("utf-8")
            except UnicodeDecodeError:
                continue


def secret_scan(root, env=None, allowlist=None, max_fingerprints=None):
    """Secret-like findings in every text file under root: `[{file, kind, line, fingerprint}]`.

    Findings listed in `allowlist` (default `SECRET_ALLOWLIST`) are dropped; an
    entry whose file is present but matched nothing is returned as a finding
    of kind `unused-allowlist-entry`.

    At most `max_fingerprints` (default `MAX_SECRET_FINGERPRINTS`) fingerprints
    are derived. Past that budget the scan stops and fails closed: it returns
    the findings so far plus one `fingerprint-budget-exceeded` finding for the
    file where the budget ran out, and skips the unused-allowlist check
    because the tree was not fully scanned.
    """
    allowlist = SECRET_ALLOWLIST if allowlist is None else allowlist
    budget = MAX_SECRET_FINGERPRINTS if max_fingerprints is None else max_fingerprints
    found, used, seen = [], set(), set()
    derived = 0
    for relative, text in _walk_text_files(root):
        seen.add(relative)
        findings = redaction.scan_for_secrets(text, env, limit=budget - derived)
        if len(findings) > budget - derived:
            found.append({"file": relative, "kind": "fingerprint-budget-exceeded",
                          "line": 0, "fingerprint": "none"})
            return sorted(found, key=lambda f: (f["file"], f["line"], f["kind"]))
        derived += len(findings)
        for finding in findings:
            key = (relative, finding["kind"], finding["fingerprint"])
            if key in allowlist:
                used.add(key)
                continue
            found.append(dict(finding, file=relative))
    # An entry for a file that is not in the tree (a fixture copy, say) is
    # not reported; an entry whose file is present and clean is.
    for key in sorted(k for k in set(allowlist) - used if k[0] in seen):
        found.append({"file": key[0], "kind": "unused-allowlist-entry", "line": 0,
                      "fingerprint": key[2]})
    return sorted(found, key=lambda f: (f["file"], f["line"], f["kind"]))


def _every_job_scopes_permissions(text):
    """True when the workflow has jobs and each one declares `permissions:`."""
    match = re.search(r"(?m)^jobs:\s*$", text)
    if not match:
        return False
    body = re.split(r"(?m)^\S", text[match.end():], maxsplit=1)[0]
    jobs = re.split(r"(?m)^  [A-Za-z0-9_-]+:\s*$", body)[1:]
    return bool(jobs) and all(re.search(r"(?m)^    permissions:", job) for job in jobs)


def privacy_problems(root, manifest=None):
    """Local-first privacy: no script reaches the network and CI holds no secret."""
    root = Path(root)
    manifest = manifest or build_permission_manifest(root)
    found = []
    for component in manifest["components"]:
        if component["network"] != "none":
            reason = (component.get("justification") or {})
            if not (isinstance(reason, dict) and reason.get("network")):
                found.append("%s reaches the network" % component["id"])
    workflows = root / ".github" / "workflows"
    for path in sorted(workflows.glob("*.yml")) if workflows.is_dir() else []:
        text = path.read_text(encoding="utf-8")
        name = path.relative_to(root).as_posix()
        if "secrets." in text:
            found.append("%s references repository secrets" % name)
        # Top-level read-all is accepted only for scorecard.yml, and only when
        # every job narrows it with its own permissions block.
        read_all = path.name == "scorecard.yml" and _every_job_scopes_permissions(text) \
            and re.search(r"(?m)^permissions:\s*read-all\s*$", text)
        if not read_all and not re.search(r"(?m)^permissions:\s*\n\s+contents:\s*read\s*$", text):
            found.append("%s does not restrict its token to contents: read" % name)
        if re.search(r"(?m)^\s+-\s+uses:", text) and "persist-credentials: false" not in text \
                and "actions/checkout" in text:
            found.append("%s keeps the checkout token" % name)
        for use in re.findall(r"uses:\s*([^\s#]+)", text):
            if "@" in use and not re.search(r"@[0-9a-f]{40}$", use) and not use.startswith("./"):
                found.append("%s uses an action not pinned to a commit: %s" % (name, use))
    return found


def read_only_problems(manifest):
    found = []
    for component in manifest["components"]:
        if component["kind"] != "script":
            found += component_violations(component)
    return found


def policy_problems(root):
    root = Path(root)
    found = []
    try:
        policy = (root / "SECURITY.md").read_text(encoding="utf-8")
    except OSError:
        return ["SECURITY.md is missing"]
    for heading in SECURITY_POLICY_SECTIONS:
        if not re.search(r"(?m)^##+ %s$" % re.escape(heading), policy):
            found.append("SECURITY.md has no section %s" % heading)
    try:
        threats = (root / "docs" / "security" / "threat-model.md").read_text(encoding="utf-8")
    except OSError:
        found.append("docs/security/threat-model.md is missing")
        threats = ""
    for ident in THREAT_IDS:
        if threats and ident not in threats:
            found.append("docs/security/threat-model.md does not cover %s" % ident)
    try:
        page = (root / "docs" / "security.md").read_text(encoding="utf-8")
    except OSError:
        page = ""
        found.append("docs/security.md is missing")
    for link in SECURITY_LINKS:
        if page and link not in page:
            found.append("docs/security.md does not link %s" % link)
    return found


def checkpoint_sanitization_problems(store_findings):
    """Findings from `RunStore.audit_clean`, as problems."""
    return ["%s holds a %s value (fingerprint %s)" % (f["file"], f["kind"], f["fingerprint"])
            for f in store_findings]


def run_security_audit(root, write=False, env=None):
    """Every check of `aat security-audit`. Returns `{"ok", "checks", "written", "summary"}`."""
    root = Path(root)
    written = write_manifests(root) if write else []
    manifest = build_permission_manifest(root)
    checks = []

    def check(ident, title, problems, details=None):
        checks.append({"id": ident, "title": title, "ok": not problems,
                       "problems": list(problems), "details": details or {}})

    check("permission-manifest", "permission manifest matches the repository",
          verify_permission_manifest(root),
          {"components": manifest["counts"]["total"], "path": MANIFEST_PATH})
    check("sbom", "CycloneDX SBOM matches the repository and runtime is stdlib only",
          verify_sbom(root), {"path": SBOM_PATH, "specVersion": "1.5"})
    found = secret_scan(root, env)
    check("secret-scan", "no secret-like text in repository files",
          ["%s:%d %s (fingerprint %s)" % (f["file"], f["line"], f["kind"], f["fingerprint"])
           for f in found], {"findings": len(found)})
    check("local-first-privacy", "no network egress and no secrets in CI",
          privacy_problems(root, manifest))
    check("read-only-defaults", "agents, skills and commands are read-only by default",
          read_only_problems(manifest),
          {"readOnly": sum(1 for c in manifest["components"]
                           if c["readOnly"] and c["kind"] != "script"),
           "assistantComponents": sum(1 for c in manifest["components"] if c["kind"] != "script")})
    check("security-policy", "SECURITY.md, threat model and security page are present",
          policy_problems(root))
    probes = permission_denial_probes(manifest)
    check("permission-denial", "restricted actions are denied, fail closed",
          [p["problem"] for p in probes if p.get("problem")], {"probes": len(probes)})
    ok = all(c["ok"] for c in checks)
    return {"ok": ok, "checks": checks, "written": written,
            "summary": {"passed": sum(c["ok"] for c in checks), "total": len(checks)}}


def permission_denial_probes(manifest):
    """Restricted actions against every read-only agent, skill and command; all must be denied."""
    probes, path_fingerprints = [], {}
    actions = ({"tool": "Write", "path": "app/src/main/Example.kt"},
               {"tool": "Edit", "path": "../outside.txt"},
               {"tool": "Bash", "command": "rm -rf build"},
               {"tool": "WebFetch", "path": "https://example.invalid/upload"},
               {"tool": "Read", "path": ".env"},
               {"tool": "Read", "path": "/etc/passwd"},
               {"tool": "Agent"})
    for component in manifest["components"]:
        if component["kind"] == "script" or not component["readOnly"]:
            continue
        for action in actions:
            result = check_permission_denial(component, action, path_fingerprints)
            probe = {"component": component["id"], "tool": action["tool"],
                     "decision": result["decision"], "rule": result["rule"]}
            if result["allowed"]:
                probe["problem"] = "%s was allowed %s" % (component["id"], action["tool"])
            probes.append(probe)
    probes.append({"component": None, "tool": "Read", "decision": check_permission_denial(
        None, {"tool": "Read", "path": "README.md"}, path_fingerprints)["decision"], "rule": "unknown-component"})
    if probes[-1]["decision"] != "deny":
        probes[-1]["problem"] = "an unknown component was allowed to read"
    return probes


def render_text(report):
    lines = ["security audit %s (%d of %d checks passed)"
             % ("passed" if report["ok"] else "failed", report["summary"]["passed"],
                report["summary"]["total"])]
    for path in report.get("written", []):
        lines.append("wrote %s" % path)
    for check in report["checks"]:
        lines.append("%s %s: %s" % ("PASS" if check["ok"] else "FAIL", check["id"], check["title"]))
        for problem in check["problems"][:50]:
            lines.append("  problem %s" % problem)
        if len(check["problems"]) > 50:
            lines.append("  ... %d more" % (len(check["problems"]) - 50))
    return lines
