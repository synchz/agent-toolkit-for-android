"""Optional capability packs: manifests, isolation (W14) and opt-in enablement.

A pack is a directory packs/<pack-id>/ beside the core toolkit. It holds a
manifest, packs/<pack-id>/pack.json, and the pack's own agents and skills:

    packs/<pack-id>/agents/<name>.md
    packs/<pack-id>/skills/<name>/SKILL.md

Packs are never part of the core install. The plugin manifest names
.claude/skills/ and .claude/agents/ only, and every manifest sets
`default_enabled` to false, so a consumer gets a pack only by asking for it:
`aat packs enable <pack-id> --root <project>` copies the pack's agents and
skills into <project>/.claude/ and records each copied file with its SHA-256
in a state file (default <project>/.aat/packs.json). `aat packs disable`
removes exactly the recorded files that are still unchanged and keeps any
file a person edited. The state is not trusted: a state file that records a
path outside .claude/agents/ or .claude/skills/, an absolute path or a '..'
segment is refused before anything is hashed or removed.

check_manifest() checks one manifest; check_isolation() checks the W14 rules
across manifests: every build and cache directory is the pack's own, no two
packs share an environment variable prefix, and no pack's prefix would pass
on a credential that belongs to core Android or to another pack.
scoped_environment() is the enforcement primitive: the names of the variables
a pack's tools may see, and the credentials withheld from it.

Problems carry a stable code:

    json        the manifest is not strict JSON or not an object
    schema      a field is missing, unknown or of the wrong type
    id          the id does not match its directory or the known packs
    default     default_enabled is not false
    permissions tool permissions are missing, not least privilege or overlap
    provenance  license provenance is missing or incomplete
    isolation   a W14 isolation rule is broken
    asset       a listed asset is missing, unlisted, misnamed or escapes
    workflow    a workflow ID is malformed or W14 is not declared
    collision   an asset name is also a core asset name or another pack's

Standard library only. Reading never changes anything; enable and disable
write only below the project root (or the state directory given).
"""

from __future__ import annotations

import fnmatch
import hashlib
import json
import os
import re
from collections import namedtuple
from datetime import datetime, timezone
from pathlib import Path

PACKS_DIR = "packs"
MANIFEST_NAME = "pack.json"
SCHEMA_VERSION = 1
STATE_SCHEMA_VERSION = 1
STATE_DIR = ".aat"
STATE_NAME = "packs.json"
# The only places a recorded pack file may be; see tracked_path_problem().
TRACKED_PREFIXES = (".claude/agents/", ".claude/skills/")
SHA256 = re.compile(r"[0-9a-f]{64}")
MAX_BYTES = 1024 * 1024
PACK_IDS = ("pack-kmp", "pack-apple", "pack-backend", "pack-specialist-devices")

MANIFEST_KEYS = ("schema_version", "id", "name", "version", "description",
                 "default_enabled", "platforms", "targets", "agents", "skills",
                 "tool_permissions", "provenance", "isolation", "workflows")
ASSET_KEYS = ("name", "path", "capabilities")
PERMISSION_KEYS = ("allowed", "denied")
PROVENANCE_KEYS = ("origin", "license", "notice_required", "third_party_licenses",
                   "attribution")
ISOLATION_KEYS = ("env_prefixes", "credential_env", "forbidden_env", "forbidden_paths",
                  "build_dirs", "cache_dirs")
ORIGINS = ("original", "adapted")
READ_ONLY_TOOLS = ("Read", "Glob", "Grep")
# Tools a pack asset never gets: they write, run commands, reach the network
# or start other agents. Every manifest must deny all of them.
REQUIRED_DENIED = ("Bash", "Edit", "Write", "NotebookEdit", "WebFetch", "WebSearch",
                   "Agent", "Task")
# Credentials of core Android that no pack may see (signing and Play upload).
CORE_CREDENTIAL_ENV = ("ANDROID_KEYSTORE_PASSWORD", "ANDROID_KEY_ALIAS",
                       "ANDROID_KEY_PASSWORD", "ANDROID_SIGNING_STORE_FILE",
                       "PLAY_SERVICE_ACCOUNT_JSON")
# Files of core Android that no pack may read or write.
CORE_FORBIDDEN_PATHS = ("local.properties", "*.jks", "*.keystore", "keystore.properties")
# Variables any tool needs to start; they hold no credential.
BASE_ENV = ("HOME", "LANG", "LC_ALL", "PATH", "SHELL", "TERM", "TMPDIR", "USER")
# Directories of the core Android build a pack may never claim.
CORE_BUILD_DIRS = (".gradle", "build", "app/build", ".idea")
BUILD_ROOT = "build/aat-packs"

ID_RE = re.compile(r"pack-[a-z0-9]+(?:-[a-z0-9]+)*", re.ASCII)
NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.ASCII)
VERSION_RE = re.compile(r"[0-9]+\.[0-9]+\.[0-9]+(?:-[0-9A-Za-z.-]+)?", re.ASCII)
WORKFLOW_RE = re.compile(r"W[0-9]{2}", re.ASCII)
CAPABILITY_RE = re.compile(r"(AG|SK)-[0-9]{3}", re.ASCII)
ENV_RE = re.compile(r"[A-Z][A-Z0-9_]*", re.ASCII)
PLATFORM_RE = re.compile(r"[a-z][a-z0-9-]*", re.ASCII)

Problem = namedtuple("Problem", "code where message")


class PackError(Exception):
    """A request refused. The message names no absolute path."""


# Loading

def _unique(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise ValueError("duplicate key")
        seen.add(key)
    return dict(pairs)


def _no_constant(name):
    raise ValueError("JSON constant")


def parse(text):
    """Strict JSON: no duplicate key, NaN or Infinity. Raises ValueError."""
    return json.loads(text, object_pairs_hook=_unique, parse_constant=_no_constant)


def _regular(path):
    """A regular file, not a link, below no link of its parents' own."""
    try:
        return path.is_file() and not path.is_symlink()
    except OSError:
        return False


def packs_dir(toolkit_root):
    return Path(toolkit_root) / PACKS_DIR


def pack_ids(toolkit_root):
    """IDs of the pack directories that hold a manifest, sorted."""
    directory = packs_dir(toolkit_root)
    if directory.is_symlink() or not directory.is_dir():
        return []
    return sorted(p.name for p in directory.iterdir()
                  if p.is_dir() and not p.is_symlink() and (p / MANIFEST_NAME).is_file())


def load_manifest(toolkit_root, pack_id):
    """(manifest, problems). A manifest that cannot be parsed gives None."""
    where = "%s/%s/%s" % (PACKS_DIR, pack_id, MANIFEST_NAME)
    path = packs_dir(toolkit_root) / pack_id / MANIFEST_NAME
    if not _regular(path):
        return None, [Problem("json", where, "the manifest is missing or not a regular file")]
    try:
        if path.stat().st_size > MAX_BYTES:
            return None, [Problem("json", where, "the manifest is too large")]
        data = parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        return None, [Problem("json", where, "the manifest is not strict JSON")]
    if not isinstance(data, dict):
        return None, [Problem("json", where, "the manifest must be a JSON object")]
    return data, []


def load_all(toolkit_root):
    """{pack_id: manifest} of every manifest that parses, and the problems."""
    manifests, problems = {}, []
    for pack_id in pack_ids(toolkit_root):
        manifest, found = load_manifest(toolkit_root, pack_id)
        problems += found
        if manifest is not None:
            manifests[pack_id] = manifest
    return manifests, problems


# Checking one manifest

def _strings(value, pattern=None, nonempty=True):
    return (isinstance(value, list) and (bool(value) or not nonempty)
            and all(isinstance(v, str) and v.strip() for v in value)
            and len(set(value)) == len(value)
            and (pattern is None or all(pattern.fullmatch(v) for v in value)))


def _relative_problem(value):
    if not isinstance(value, str) or not value:
        return "must be a nonblank relative path"
    if "\\" in value or value.startswith("/") or re.match(r"[A-Za-z]:", value):
        return "must be relative and use '/'"
    if any(part in ("", ".", "..") for part in value.split("/")):
        return "must not hold an empty, '.' or '..' segment"
    return None


def _frontmatter(text):
    """{key: value} of simple frontmatter lines; lists joined with spaces."""
    lines = text.splitlines()
    if lines[:1] != ["---"]:
        return None
    data, key = {}, None
    for line in lines[1:]:
        if line == "---":
            return data
        if line.startswith("  - ") and key:
            data[key] = (data[key] + " " + line[4:].strip()).strip()
            continue
        if ":" in line and not line.startswith(" "):
            key, _, value = line.partition(":")
            data[key.strip()] = value.strip().strip("'\"")
    return None


def _tools(value):
    return [t for t in re.split(r"[\s,]+", value or "") if t]


def check_manifest(manifest, pack_id, toolkit_root=None, platforms=None):
    """Problems of one manifest. With toolkit_root, the asset files are
    checked too; with platforms (from the discovery routing), the declared
    platforms must equal them."""
    where = "%s/%s/%s" % (PACKS_DIR, pack_id, MANIFEST_NAME)
    if not isinstance(manifest, dict):
        return [Problem("json", where, "the manifest must be a JSON object")]
    found = [Problem("schema", where, "missing field %r" % key)
             for key in MANIFEST_KEYS if key not in manifest]
    found += [Problem("schema", where, "unknown field %r" % key)
              for key in sorted(set(manifest) - set(MANIFEST_KEYS))]
    version = manifest.get("schema_version")
    if "schema_version" in manifest and (isinstance(version, bool) or version != SCHEMA_VERSION):
        found.append(Problem("schema", where, "schema_version must be %d" % SCHEMA_VERSION))
    if "id" in manifest:
        if manifest["id"] != pack_id:
            found.append(Problem("id", where, "id must equal the directory name"))
        if not (isinstance(manifest["id"], str) and ID_RE.fullmatch(manifest["id"])
                and manifest["id"] in PACK_IDS):
            found.append(Problem("id", where, "id must be one of %s" % ", ".join(PACK_IDS)))
    for key in ("name", "description"):
        if key in manifest and not (isinstance(manifest[key], str) and manifest[key].strip()):
            found.append(Problem("schema", where, "%s must be nonblank text" % key))
    if "version" in manifest and not (isinstance(manifest["version"], str)
                                      and VERSION_RE.fullmatch(manifest["version"])):
        found.append(Problem("schema", where, "version must be a semantic version"))
    if "default_enabled" in manifest and manifest["default_enabled"] is not False:
        found.append(Problem("default", where, "default_enabled must be false: a pack is "
                                               "never part of the core install"))
    if "platforms" in manifest:
        if not _strings(manifest["platforms"], PLATFORM_RE):
            found.append(Problem("schema", where, "platforms must be a list of lowercase names"))
        elif platforms is not None and sorted(manifest["platforms"]) != sorted(platforms):
            found.append(Problem("schema", where, "platforms must equal the pack's platforms "
                                                  "in the discovery routing"))
    if "targets" in manifest and not _strings(manifest["targets"]):
        found.append(Problem("schema", where, "targets must be a nonempty list of names"))
    found += _check_workflows(manifest, where)
    found += _check_permissions(manifest, where)
    found += _check_provenance(manifest, where)
    found += _check_isolation_fields(manifest, pack_id, where)
    found += _check_assets(manifest, pack_id, toolkit_root, where)
    return found


def _check_workflows(manifest, where):
    if "workflows" not in manifest:
        return []
    value = manifest["workflows"]
    if not _strings(value, WORKFLOW_RE):
        return [Problem("workflow", where, "workflows must be a list of IDs such as W14")]
    if "W14" not in value:
        return [Problem("workflow", where, "every pack declares W14, cross-platform isolation")]
    return []


def _check_permissions(manifest, where):
    if "tool_permissions" not in manifest:
        return []
    value = manifest["tool_permissions"]
    if not (isinstance(value, dict) and set(value) == set(PERMISSION_KEYS)
            and _strings(value["allowed"]) and _strings(value["denied"])):
        return [Problem("permissions", where,
                        "tool_permissions must hold nonempty 'allowed' and 'denied' lists")]
    found = []
    extra = sorted(set(value["allowed"]) - set(READ_ONLY_TOOLS))
    if extra:
        found.append(Problem("permissions", where, "allowed tools must be read-only (%s); "
                             "not allowed: %s" % (", ".join(READ_ONLY_TOOLS), ", ".join(extra))))
    both = sorted(set(value["allowed"]) & set(value["denied"]))
    if both:
        found.append(Problem("permissions", where, "a tool is both allowed and denied: %s"
                             % ", ".join(both)))
    missing = [t for t in REQUIRED_DENIED if t not in value["denied"]]
    if missing:
        found.append(Problem("permissions", where, "denied tools must include %s"
                             % ", ".join(missing)))
    return found


def _check_provenance(manifest, where):
    if "provenance" not in manifest:
        return []
    value = manifest["provenance"]
    if not isinstance(value, dict):
        return [Problem("provenance", where, "provenance must be an object")]
    found = [Problem("provenance", where, "provenance.%s is missing" % key)
             for key in PROVENANCE_KEYS if key not in value]
    found += [Problem("provenance", where, "provenance has unknown field %r" % key)
              for key in sorted(set(value) - set(PROVENANCE_KEYS))]
    if "origin" in value and value["origin"] not in ORIGINS:
        found.append(Problem("provenance", where, "provenance.origin must be one of %s"
                             % ", ".join(ORIGINS)))
    if "license" in value and not (isinstance(value["license"], str) and value["license"].strip()):
        found.append(Problem("provenance", where, "provenance.license must be nonblank"))
    if "attribution" in value and not (isinstance(value["attribution"], str)
                                       and value["attribution"].strip()):
        found.append(Problem("provenance", where, "provenance.attribution must be nonblank"))
    notice = value.get("notice_required")
    if "notice_required" in value and not isinstance(notice, bool):
        found.append(Problem("provenance", where, "provenance.notice_required must be a boolean"))
    third = value.get("third_party_licenses")
    if "third_party_licenses" in value:
        if not (isinstance(third, list) and all(
                isinstance(t, dict) and set(t) == {"name", "license", "source"}
                and all(isinstance(t[k], str) and t[k].strip() for k in t) for t in third)):
            found.append(Problem("provenance", where, "third_party_licenses must list objects "
                                 "with name, license and source"))
        elif value.get("origin") == "adapted" and not third:
            found.append(Problem("provenance", where, "adapted content must name its third "
                                 "party licenses"))
        elif third and notice is False:
            found.append(Problem("provenance", where, "third party content requires "
                                 "notice_required true"))
    return found


def _check_isolation_fields(manifest, pack_id, where):
    if "isolation" not in manifest:
        return []
    value = manifest["isolation"]
    if not (isinstance(value, dict) and set(value) == set(ISOLATION_KEYS)):
        return [Problem("isolation", where, "isolation must hold exactly %s"
                        % ", ".join(ISOLATION_KEYS))]
    found = []
    for key in ("env_prefixes", "credential_env", "forbidden_env"):
        if not _strings(value[key], ENV_RE, nonempty=key != "credential_env"):
            found.append(Problem("isolation", where, "%s must be a list of upper-case "
                                                     "variable names" % key))
    for key in ("forbidden_paths", "build_dirs", "cache_dirs"):
        if not _strings(value[key]):
            found.append(Problem("isolation", where, "%s must be a nonempty list" % key))
    if found:
        return found
    for name in CORE_CREDENTIAL_ENV:
        if name not in value["forbidden_env"]:
            found.append(Problem("isolation", where, "forbidden_env must include the core "
                                                     "Android credential %s" % name))
    for pattern in CORE_FORBIDDEN_PATHS:
        if pattern not in value["forbidden_paths"]:
            found.append(Problem("isolation", where, "forbidden_paths must include %s"
                                 % pattern))
    for name in value["credential_env"]:
        if not any(name.startswith(p) for p in value["env_prefixes"]):
            found.append(Problem("isolation", where, "credential %s is outside the pack's own "
                                                     "prefixes" % name))
        if name in value["forbidden_env"]:
            found.append(Problem("isolation", where, "credential %s is also forbidden" % name))
    for prefix in value["env_prefixes"]:
        for name in CORE_CREDENTIAL_ENV:
            if name.startswith(prefix):
                found.append(Problem("isolation", where, "prefix %s would pass on the core "
                                                         "credential %s" % (prefix, name)))
    own = "%s/%s" % (BUILD_ROOT, pack_id)
    for key in ("build_dirs", "cache_dirs"):
        for directory in value[key]:
            problem = _relative_problem(directory)
            if problem:
                found.append(Problem("isolation", where, "%s entry %s" % (key, problem)))
            elif not (directory == own or directory.startswith(own + "/")):
                found.append(Problem("isolation", where, "%s entry %s is not below the pack's "
                                                         "own directory %s"
                                     % (key, directory, own)))
    return found


def _assets(manifest):
    """[(kind, entry)] of the agents and skills lists that are well formed."""
    out = []
    for kind in ("agents", "skills"):
        for entry in manifest.get(kind) or []:
            if isinstance(entry, dict):
                out.append((kind, entry))
    return out


def asset_paths(manifest, pack_id):
    """Toolkit-relative paths of the listed assets."""
    return ["%s/%s/%s" % (PACKS_DIR, pack_id, entry.get("path"))
            for _, entry in _assets(manifest) if isinstance(entry.get("path"), str)]


def _check_assets(manifest, pack_id, toolkit_root, where):
    found = []
    for kind in ("agents", "skills"):
        if kind not in manifest:
            continue
        value = manifest[kind]
        if not isinstance(value, list) or (kind == "skills" and not value):
            found.append(Problem("schema", where, "%s must be a list%s"
                                 % (kind, " with at least one skill" if kind == "skills" else "")))
            continue
        names = set()
        for index, entry in enumerate(value):
            label = "%s[%d]" % (kind, index)
            if not (isinstance(entry, dict) and set(entry) == set(ASSET_KEYS)):
                found.append(Problem("schema", where, "%s must hold %s"
                                     % (label, ", ".join(ASSET_KEYS))))
                continue
            name, path = entry["name"], entry["path"]
            if not (isinstance(name, str) and NAME_RE.fullmatch(name)):
                found.append(Problem("asset", where, "%s name must be lowercase words and "
                                                     "hyphens" % label))
                continue
            if name in names:
                found.append(Problem("asset", where, "%s name %s is listed twice" % (label, name)))
            names.add(name)
            expected = ("agents/%s.md" % name if kind == "agents"
                        else "skills/%s/SKILL.md" % name)
            if path != expected:
                found.append(Problem("asset", where, "%s path must be %s" % (label, expected)))
            if not _strings(entry["capabilities"], CAPABILITY_RE):
                found.append(Problem("asset", where, "%s capabilities must list IDs such as "
                                                     "SK-090" % label))
    if found or toolkit_root is None:
        return found
    base = packs_dir(toolkit_root) / pack_id
    listed = set()
    permissions = manifest.get("tool_permissions") or {}
    allowed = set(permissions.get("allowed") or ())
    for kind, entry in _assets(manifest):
        listed.add(entry["path"])
        path = base / entry["path"]
        if not _regular(path):
            found.append(Problem("asset", where, "%s is missing or not a regular file"
                                 % entry["path"]))
            continue
        try:
            text = path.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            found.append(Problem("asset", where, "%s cannot be read as UTF-8" % entry["path"]))
            continue
        front = _frontmatter(text)
        if front is None:
            found.append(Problem("asset", where, "%s has no frontmatter" % entry["path"]))
            continue
        if front.get("name") != entry["name"]:
            found.append(Problem("asset", where, "%s frontmatter name must be %s"
                                 % (entry["path"], entry["name"])))
        key = "tools" if kind == "agents" else "allowed-tools"
        tools = _tools(front.get(key))
        if not tools:
            found.append(Problem("permissions", where, "%s declares no %s"
                                 % (entry["path"], key)))
        for tool in tools:
            if tool not in allowed:
                found.append(Problem("permissions", where, "%s uses %s, which the manifest "
                                     "does not allow" % (entry["path"], tool)))
    for kind, pattern in (("agents", "*.md"), ("skills", "*/SKILL.md")):
        directory = base / kind
        if directory.is_dir() and not directory.is_symlink():
            for path in sorted(directory.glob(pattern)):
                relative = path.relative_to(base).as_posix()
                if relative not in listed:
                    found.append(Problem("asset", where, "%s is not listed in the manifest"
                                         % relative))
    return found


# Isolation across packs (W14)

def _overlaps(a, b):
    a, b = a.rstrip("/"), b.rstrip("/")
    return a == b or a.startswith(b + "/") or b.startswith(a + "/")


def check_isolation(manifests):
    """W14 problems across manifests {pack_id: manifest}: shared prefixes,
    prefixes that pass on another pack's credential, and shared or core
    build and cache directories."""
    found = []
    isolations = {pid: m.get("isolation") for pid, m in sorted(manifests.items())
                  if isinstance(m, dict) and isinstance(m.get("isolation"), dict)}
    ids = sorted(isolations)
    for pid in ids:
        mine = isolations[pid]
        where = "%s/%s/%s" % (PACKS_DIR, pid, MANIFEST_NAME)
        for directory in list(mine.get("build_dirs") or []) + list(mine.get("cache_dirs") or []):
            if not isinstance(directory, str):
                continue
            for core in CORE_BUILD_DIRS:
                if directory.rstrip("/") == core:
                    found.append(Problem("isolation", where, "%s is a core Android build "
                                                             "directory" % directory))
        for other in ids:
            if other == pid:
                continue
            theirs = isolations[other]
            for prefix in mine.get("env_prefixes") or []:
                for their_prefix in theirs.get("env_prefixes") or []:
                    if other > pid and (prefix.startswith(their_prefix)
                                        or their_prefix.startswith(prefix)):
                        found.append(Problem("isolation", where, "prefix %s overlaps prefix %s "
                                             "of %s" % (prefix, their_prefix, other)))
                for credential in theirs.get("credential_env") or []:
                    if credential.startswith(prefix):
                        found.append(Problem("isolation", where, "prefix %s would pass on the "
                                             "%s credential %s" % (prefix, other, credential)))
            if other > pid:
                for a in list(mine.get("build_dirs") or []) + list(mine.get("cache_dirs") or []):
                    for b in (list(theirs.get("build_dirs") or [])
                              + list(theirs.get("cache_dirs") or [])):
                        if isinstance(a, str) and isinstance(b, str) and _overlaps(a, b):
                            found.append(Problem("isolation", where, "directory %s overlaps "
                                                 "%s of %s" % (a, b, other)))
    return found


def withheld_credentials(pack_id, manifests):
    """Credential variable names a pack's tools must never see."""
    names = set(CORE_CREDENTIAL_ENV)
    for other, manifest in manifests.items():
        if other != pack_id and isinstance(manifest.get("isolation"), dict):
            names.update(manifest["isolation"].get("credential_env") or [])
    own = manifests.get(pack_id, {}).get("isolation") or {}
    names.update(own.get("forbidden_env") or [])
    return sorted(names)


def scoped_environment(pack_id, manifests, environ):
    """(passed, withheld) variable names for a pack's tools, from the names in
    environ. Values are never read into the result. A variable passes when it
    is a base variable or has one of the pack's prefixes and is not a
    credential of core Android or of another pack."""
    isolation = manifests.get(pack_id, {}).get("isolation") or {}
    prefixes = tuple(isolation.get("env_prefixes") or ())
    blocked = set(withheld_credentials(pack_id, manifests))
    passed, withheld = [], []
    for name in sorted(environ):
        if name in blocked:
            withheld.append(name)
        elif name in BASE_ENV or (prefixes and name.startswith(prefixes)):
            passed.append(name)
    return passed, withheld


def isolation_report(manifests, enabled, environ, project_root=None):
    """The W14 report: manifest isolation problems, per enabled pack the
    variables passed and withheld, credentials set in the environment for a
    pack that is not enabled, and build directories that are links."""
    problems = [p._asdict() for p in check_isolation(manifests)]
    packs = []
    for pack_id in sorted(enabled):
        if pack_id not in manifests:
            problems.append({"code": "isolation", "where": pack_id,
                             "message": "enabled pack %s has no manifest" % pack_id})
            continue
        passed, withheld = scoped_environment(pack_id, manifests, environ)
        isolation = manifests[pack_id].get("isolation") or {}
        dirs = []
        for directory in list(isolation.get("build_dirs") or []) + list(
                isolation.get("cache_dirs") or []):
            state = "absent"
            if project_root is not None:
                path = Path(project_root) / directory
                current = Path(project_root)
                linked = False
                for part in directory.split("/"):
                    current = current / part
                    if current.is_symlink():
                        linked = True
                        break
                if linked:
                    state = "link"
                    problems.append({"code": "isolation", "where": pack_id,
                                     "message": "%s goes through a link and could be shared "
                                                "with another build" % directory})
                elif path.is_dir():
                    state = "present"
            dirs.append({"path": directory, "state": state})
        packs.append({"pack": pack_id, "passed": passed, "withheld": withheld,
                      "directories": dirs})
    stray = []
    for pack_id, manifest in sorted(manifests.items()):
        if pack_id in enabled:
            continue
        for name in (manifest.get("isolation") or {}).get("credential_env") or []:
            if name in environ:
                stray.append({"pack": pack_id, "variable": name})
    return {"workflow": "W14", "ok": not problems, "problems": problems, "packs": packs,
            "strayCredentials": stray,
            "note": "variable names only; no value is read or printed"}


# The core install excludes packs

def core_exclusion_problems(toolkit_root):
    """Why the core plugin would ship a pack asset, or []: the manifest must
    name no path under packs/, and no pack asset may sit in .claude/."""
    root = Path(toolkit_root)
    found = []
    manifest = root / ".claude-plugin" / "plugin.json"
    try:
        data = json.loads(manifest.read_text(encoding="utf-8"))
    except (OSError, ValueError, UnicodeDecodeError):
        return ["the plugin manifest cannot be read"]
    values = []
    for key in ("skills", "agents", "commands"):
        value = data.get(key) if isinstance(data, dict) else None
        values += value if isinstance(value, list) else [value]
    for value in values:
        if isinstance(value, str) and value.lstrip("./").startswith(PACKS_DIR + "/"):
            found.append("the plugin manifest names a pack path")
    manifests, _ = load_all(root)
    for pack_id, manifest in manifests.items():
        for kind, entry in _assets(manifest):
            name = entry.get("name")
            if not isinstance(name, str):
                continue
            core = (root / ".claude" / "agents" / ("%s.md" % name) if kind == "agents"
                    else root / ".claude" / "skills" / name)
            if core.exists():
                found.append("%s asset %s is also in the core .claude/ directory"
                             % (pack_id, name))
    return found


def name_collisions(manifests, core_agents, core_skills):
    """Problems for asset names shared with core or with another pack."""
    found, owners = [], {}
    for pack_id, manifest in sorted(manifests.items()):
        where = "%s/%s/%s" % (PACKS_DIR, pack_id, MANIFEST_NAME)
        for kind, entry in _assets(manifest):
            name = entry.get("name")
            if not isinstance(name, str):
                continue
            core = core_agents if kind == "agents" else core_skills
            if name in core:
                found.append(Problem("collision", where, "%s %s is also a core asset name"
                                     % (kind[:-1], name)))
            key = (kind, name)
            if key in owners and owners[key] != pack_id:
                found.append(Problem("collision", where, "%s %s is also in %s"
                                     % (kind[:-1], name, owners[key])))
            owners.setdefault(key, pack_id)
    return found


def validate(toolkit_root, pack_id=None, platforms=None):
    """Every problem of the packs under toolkit_root (or of one pack)."""
    root = Path(toolkit_root)
    manifests, found = load_all(root)
    if pack_id is not None:
        if pack_id not in manifests:
            return [Problem("id", pack_id, "no pack has this id")]
        found = []
    for pid, manifest in sorted(manifests.items()):
        if pack_id is None or pid == pack_id:
            found += check_manifest(manifest, pid, root,
                                    (platforms or {}).get(pid) if platforms else None)
    core_agents = {p.stem for p in (root / ".claude" / "agents").glob("*.md")}
    core_skills = {p.name for p in (root / ".claude" / "skills").glob("*") if p.is_dir()}
    found += [p for p in name_collisions(manifests, core_agents, core_skills)
              if pack_id is None or ("/%s/" % pack_id) in p.where]
    found += [p for p in check_isolation(manifests)
              if pack_id is None or ("/%s/" % pack_id) in p.where]
    found += [Problem("isolation", "(core)", message)
              for message in core_exclusion_problems(root)]
    return found


# Enablement state

def state_path(project_root, state_dir=None):
    base = Path(state_dir) if state_dir else Path(project_root) / STATE_DIR
    return base / STATE_NAME


def empty_state():
    return {"schemaVersion": STATE_SCHEMA_VERSION, "tool": "aat packs", "packs": {}}


def load_state(path):
    """The state at path, or an empty state when there is none. Raises
    PackError for a file that is not a usable state."""
    path = Path(path)
    if path.is_symlink():
        raise PackError("the pack state file is a link and is not read")
    if not path.exists():
        return empty_state()
    try:
        data = parse(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError, RecursionError):
        raise PackError("the pack state file is not strict JSON") from None
    if not (isinstance(data, dict) and data.get("schemaVersion") == STATE_SCHEMA_VERSION
            and isinstance(data.get("packs"), dict)):
        raise PackError("the pack state file has an unknown shape")
    for pack_id, entry in data["packs"].items():
        problem = _state_entry_problem(entry)
        if problem:
            raise PackError("the pack state file entry %s %s; nothing was changed"
                            % (pack_id, problem))
    return data


def tracked_path_problem(value):
    """Why a file path read from the state cannot be trusted, or None. Only
    project-relative paths under .claude/agents/ or .claude/skills/, without
    empty, '.' or '..' segments, are hashed or removed."""
    problem = _relative_problem(value)
    if problem:
        return problem
    if not value.startswith(TRACKED_PREFIXES):
        return "must be under %s" % " or ".join(TRACKED_PREFIXES)
    return None


def _state_entry_problem(entry):
    if not isinstance(entry, dict):
        return "is not an object"
    files = entry.get("files", [])
    if not isinstance(files, list):
        return "has files that are not a list"
    for item in files:
        if not isinstance(item, dict):
            return "has a file record that is not an object"
        problem = tracked_path_problem(item.get("path"))
        if problem:
            return "has an unsafe file path %r: it %s" % (item.get("path"), problem)
        if not (isinstance(item.get("sha256"), str) and SHA256.fullmatch(item["sha256"])):
            return "has a file record %s without a SHA-256" % item["path"]
    return None


def _inside(project_root, relative):
    """Whether project_root/relative resolves inside the project's .claude/."""
    base = (Path(project_root) / ".claude").resolve()
    target = (Path(project_root) / relative).resolve()
    return base in target.parents


def save_state(path, state):
    """Write the state atomically (a temporary file, then a rename)."""
    path = Path(path)
    path.parent.mkdir(parents=True, exist_ok=True)
    temporary = path.with_name(path.name + ".tmp")
    temporary.write_text(json.dumps(state, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(temporary, path)


def enabled_packs(state):
    return sorted(pid for pid, entry in state.get("packs", {}).items()
                  if isinstance(entry, dict) and entry.get("enabled"))


def _sha256(data):
    return hashlib.sha256(data).hexdigest()


def _now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def install_plan(toolkit_root, manifest, pack_id):
    """[(source path, project-relative destination)] of a pack's assets. A
    skill is copied whole: SKILL.md and every supporting file beside it."""
    base = packs_dir(toolkit_root) / pack_id
    plan = []
    for kind, entry in _assets(manifest):
        if kind == "agents":
            plan.append((base / entry["path"], ".claude/agents/%s.md" % entry["name"]))
            continue
        directory = (base / entry["path"]).parent
        files = [directory / "SKILL.md"] + sorted(
            f for f in directory.rglob("*")
            if f.name != "SKILL.md" or f.parent != directory)
        for source in files:
            if source.is_symlink() or not source.is_file():
                continue
            relative = source.relative_to(directory).as_posix()
            plan.append((source, ".claude/skills/%s/%s" % (entry["name"], relative)))
    return plan


def _through_link(root, relative):
    current = Path(root)
    for part in relative.split("/"):
        current = current / part
        if current.is_symlink():
            return True
    return False


def enable(toolkit_root, project_root, pack_id, state_file, dry_run=False, clock=_now):
    """Copy a pack's assets into the project's .claude/ and record them.

    Refuses (PackError) an unknown or invalid pack, a destination through a
    link, and a destination file that exists and was not installed by this
    pack. Enabling an enabled pack again repairs missing files only.
    Returns the report.
    """
    if pack_id not in PACK_IDS:
        raise PackError("unknown pack (choose from %s)" % ", ".join(PACK_IDS))
    manifest, problems = load_manifest(toolkit_root, pack_id)
    if manifest is None:
        raise PackError("pack %s has no usable manifest" % pack_id)
    problems = check_manifest(manifest, pack_id, toolkit_root)
    if problems:
        raise PackError("pack %s is invalid: %s" % (pack_id, problems[0].message))
    state = load_state(state_file)
    recorded = {f["path"]: f["sha256"] for f in
                (state["packs"].get(pack_id) or {}).get("files", [])}
    actions, files = [], []
    for source, destination in install_plan(toolkit_root, manifest, pack_id):
        if _through_link(project_root, destination):
            raise PackError("destination %s goes through a link" % destination)
        data = source.read_bytes()
        digest = _sha256(data)
        target = Path(project_root) / destination
        if target.exists():
            current = _sha256(target.read_bytes()) if target.is_file() else None
            if current == digest:
                actions.append({"path": destination, "action": "unchanged"})
            elif destination in recorded and current == recorded[destination]:
                actions.append({"path": destination, "action": "update"})
            else:
                raise PackError("%s exists and was not installed by %s; nothing was changed"
                                % (destination, pack_id))
        else:
            actions.append({"path": destination, "action": "create"})
        files.append({"path": destination, "sha256": digest, "data": data})
    if not dry_run:
        for item in files:
            target = Path(project_root) / item["path"]
            target.parent.mkdir(parents=True, exist_ok=True)
            target.write_bytes(item["data"])
        state["packs"][pack_id] = {
            "enabled": True, "version": manifest["version"], "enabledAt": clock(),
            "files": [{"path": f["path"], "sha256": f["sha256"]} for f in files]}
        save_state(state_file, state)
    return {"pack": pack_id, "action": "enable", "dryRun": bool(dry_run), "changes": actions,
            "enabled": True if not dry_run else pack_id in enabled_packs(state)}


def disable(project_root, pack_id, state_file, dry_run=False):
    """Remove the recorded, unchanged files of a pack and mark it disabled.
    A file a person changed is kept and reported."""
    if pack_id not in PACK_IDS:
        raise PackError("unknown pack (choose from %s)" % ", ".join(PACK_IDS))
    state = load_state(state_file)
    entry = state["packs"].get(pack_id)
    if not entry or not entry.get("enabled"):
        return {"pack": pack_id, "action": "disable", "dryRun": bool(dry_run), "changes": [],
                "enabled": False, "note": "the pack was not enabled"}
    actions = []
    for item in entry.get("files", []):
        target = Path(project_root) / item["path"]
        if (_through_link(project_root, item["path"])
                or not _inside(project_root, item["path"])):
            actions.append({"path": item["path"], "action": "kept-link"})
        elif not target.is_file():
            actions.append({"path": item["path"], "action": "already-absent"})
        elif _sha256(target.read_bytes()) != item["sha256"]:
            actions.append({"path": item["path"], "action": "kept-modified"})
        else:
            actions.append({"path": item["path"], "action": "remove"})
            if not dry_run:
                target.unlink()
                parent = target.parent
                skills = Path(project_root) / ".claude" / "skills"
                while (parent != skills and skills in parent.parents and parent.is_dir()
                       and not any(parent.iterdir())):
                    parent.rmdir()
                    parent = parent.parent
    if not dry_run:
        kept = [{"path": a["path"], "sha256": i["sha256"]}
                for a, i in zip(actions, entry.get("files", []))
                if a["action"].startswith("kept")]
        state["packs"][pack_id] = {"enabled": False, "version": entry.get("version"),
                                   "files": kept}
        save_state(state_file, state)
    return {"pack": pack_id, "action": "disable", "dryRun": bool(dry_run), "changes": actions,
            "enabled": bool(dry_run)}


def status(toolkit_root, project_root, state_file):
    """Per pack: enabled or not, and the integrity of each installed file."""
    state = load_state(state_file)
    manifests, _ = load_all(toolkit_root)
    rows = []
    for pack_id in sorted(set(manifests) | set(state["packs"])):
        entry = state["packs"].get(pack_id) or {}
        files = []
        for item in entry.get("files", []):
            target = Path(project_root) / item["path"]
            if (_through_link(project_root, item["path"])
                    or not _inside(project_root, item["path"])):
                condition = "link"
            elif not target.is_file():
                condition = "missing"
            elif _sha256(target.read_bytes()) != item["sha256"]:
                condition = "modified"
            else:
                condition = "ok"
            files.append({"path": item["path"], "state": condition})
        rows.append({"pack": pack_id, "enabled": bool(entry.get("enabled")),
                     "version": entry.get("version"),
                     "defaultEnabled": (manifests.get(pack_id) or {}).get("default_enabled"),
                     "files": files})
    return rows


def summary(manifest, pack_id, enabled=False):
    """A short row for list and info."""
    return {"id": pack_id, "name": manifest.get("name"), "version": manifest.get("version"),
            "defaultEnabled": manifest.get("default_enabled"), "enabled": bool(enabled),
            "platforms": list(manifest.get("platforms") or []),
            "targets": list(manifest.get("targets") or []),
            "agents": [a.get("name") for a in manifest.get("agents") or []
                       if isinstance(a, dict)],
            "skills": [s.get("name") for s in manifest.get("skills") or []
                       if isinstance(s, dict)],
            "workflows": list(manifest.get("workflows") or [])}


def capabilities_of(manifest):
    """{capability ID: asset name} of a manifest."""
    out = {}
    for _, entry in _assets(manifest):
        for capability in entry.get("capabilities") or []:
            out[capability] = entry.get("name")
    return out


def matches_forbidden_path(relative, manifest):
    """Whether a project-relative path is forbidden to the pack."""
    patterns = (manifest.get("isolation") or {}).get("forbidden_paths") or []
    name = relative.rsplit("/", 1)[-1]
    return any(fnmatch.fnmatchcase(relative, p) or fnmatch.fnmatchcase(name, p)
               for p in patterns)


def catalog_problems(document, manifests):
    """Traceability between the capability inventory and the manifests:
    every capability a manifest lists is an implemented inventory entry of
    that pack whose asset_path is the listed asset; every inventory entry of
    an optional pack that is implemented points into that pack's directory
    and is listed by its manifest. Problems carry the code "asset"."""
    entries = {e.get("id"): e for e in (document or {}).get("capabilities") or []
               if isinstance(e, dict)}
    found, listed = [], {}
    for pack_id, manifest in sorted(manifests.items()):
        where = "%s/%s" % (pack_id, MANIFEST_NAME)
        for _, entry in _assets(manifest):
            path = "%s/%s/%s" % (PACKS_DIR, pack_id, entry.get("path"))
            for capability in entry.get("capabilities") or []:
                listed[capability] = (pack_id, path)
                item = entries.get(capability)
                if item is None:
                    found.append(Problem("asset", where, "%s is not in the capability "
                                                         "inventory" % capability))
                elif item.get("pack") != pack_id:
                    found.append(Problem("asset", where, "%s belongs to %s, not %s"
                                         % (capability, item.get("pack"), pack_id)))
                elif item.get("asset_path") != path:
                    found.append(Problem("asset", where, "%s has asset_path %s in the "
                                         "inventory, not %s" % (capability,
                                                                item.get("asset_path"), path)))
                elif item.get("status") not in ("implemented", "partially_implemented",
                                                "verified"):
                    found.append(Problem("asset", where, "%s is listed but is %s in the "
                                         "inventory" % (capability, item.get("status"))))
    for capability, item in sorted(entries.items()):
        pack = item.get("pack")
        path = str(item.get("asset_path") or "")
        if pack in PACK_IDS and item.get("status") in ("implemented", "partially_implemented",
                                                       "verified"):
            if not path.startswith("%s/%s/" % (PACKS_DIR, pack)):
                found.append(Problem("asset", "(catalog)", "%s of %s must live under %s/%s/, "
                                     "outside the core install" % (capability, pack,
                                                                   PACKS_DIR, pack)))
            elif capability not in listed:
                found.append(Problem("asset", "(catalog)", "%s is not listed in the %s "
                                     "manifest" % (capability, pack)))
        elif path.startswith(PACKS_DIR + "/") and pack not in PACK_IDS:
            found.append(Problem("asset", "(catalog)", "%s of %s points into %s/"
                                 % (capability, pack, PACKS_DIR)))
    return found
