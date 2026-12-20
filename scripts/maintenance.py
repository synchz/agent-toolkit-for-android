"""Maintenance helpers: review provider mappings, version compatibility,
deprecation scans, regression isolation, and installing, upgrading and rolling
back the toolkit's skills and agents in a project.

Everything except the installation functions works on plain data. Nothing
contacts a provider or runs a build. The installation functions (`install`,
`upgrade`, `rollback`, `verify_installation`) read a toolkit source tree and
write only under the project root they are given: the toolkit's files in
`.claude/skills/` and `.claude/agents/`, and `.aat/install-manifest.json` with
`.aat/backups/`. A file the toolkit did not install, such as the project's own
`.claude/settings.json` or `CLAUDE.md`, is never written or removed. Version compatibility is data supplied by the caller, taken from
the official release notes of the project's own toolchain, because those facts
change; this module only applies a table it is given. Only the standard
library is used.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import shutil
from pathlib import Path, PurePosixPath

CANONICAL_THREAD = ("id", "state", "file", "line", "body", "author")
THREAD_STATES = ("open", "resolved")


# Review provider mappings

def _pointer(document, path):
    current = document
    for raw in path.lstrip("/").split("/") if path else []:
        part = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current


def check_mapping(mapping):
    """Problems of a review mapping: every canonical field mapped, states mapped."""
    found = []
    fields = mapping.get("fields", {})
    for name in CANONICAL_THREAD:
        if name not in fields:
            found.append("field %s is not mapped" % name)
        elif not isinstance(fields[name], str) or not fields[name].startswith("/"):
            found.append("field %s needs a JSON Pointer" % name)
    states = mapping.get("states", {})
    if not states or not set(states.values()) <= set(THREAD_STATES):
        found.append("states must map provider values to open or resolved")
    return found


def normalize_thread(mapping, payload):
    """A canonical review thread from a provider payload, or raise ValueError.

    A state the mapping does not know is an error, never a guess.
    """
    problems = check_mapping(mapping)
    if problems:
        raise ValueError("mapping is not usable")
    out = {}
    for name in CANONICAL_THREAD:
        try:
            out[name] = _pointer(payload, mapping["fields"][name])
        except KeyError:
            raise ValueError("payload has no value for %s" % name) from None
    if out["state"] not in mapping["states"]:
        raise ValueError("payload state is not mapped")
    out["state"] = mapping["states"][out["state"]]
    if not isinstance(out["line"], int) or isinstance(out["line"], bool) or out["line"] < 1:
        raise ValueError("payload line is not a positive integer")
    return out


# Version compatibility

def _version(text):
    parts = re.findall(r"\d+", str(text))
    return tuple(int(p) for p in parts[:3]) + (0,) * (3 - len(parts[:3]))


def check_versions(versions, table):
    """Apply a compatibility table to a project's versions.

    `versions` has `agp`, `gradle`, `kotlin` and `jdk`. `table` is a list of
    rows with `agp` (a version prefix, such as "8.5"), `minGradle`, `minJdk` and
    optional `kotlinMin` and `kotlinMax`. Returns problems; an unknown AGP is a
    problem, not a pass.
    """
    rows = [r for r in table if str(versions.get("agp", "")).startswith(r["agp"])]
    if not rows:
        return ["the AGP version is not in the compatibility table"]
    row = max(rows, key=lambda r: len(r["agp"]))
    found = []
    if _version(versions.get("gradle")) < _version(row["minGradle"]):
        found.append("Gradle %s is older than the required %s" % (versions.get("gradle"), row["minGradle"]))
    if _version(versions.get("jdk")) < _version(row["minJdk"]):
        found.append("JDK %s is older than the required %s" % (versions.get("jdk"), row["minJdk"]))
    if "kotlinMin" in row and _version(versions.get("kotlin")) < _version(row["kotlinMin"]):
        found.append("Kotlin %s is older than the supported %s" % (versions.get("kotlin"), row["kotlinMin"]))
    if "kotlinMax" in row and _version(versions.get("kotlin")) > _version(row["kotlinMax"]):
        found.append("Kotlin %s is newer than the tested %s" % (versions.get("kotlin"), row["kotlinMax"]))
    return found


# Deprecation scan

DEFAULT_RULES = (
    {"id": "legacy-configuration", "pattern": r"^\s*(compile|testCompile|androidTestCompile)\s*[\(\"']",
     "message": "removed dependency configuration", "replacement": "implementation or testImplementation"},
    {"id": "jcenter", "pattern": r"\bjcenter\s*\(\s*\)", "message": "jcenter is no longer served",
     "replacement": "mavenCentral()"},
    {"id": "extensions-plugin", "pattern": r"kotlin-android-extensions|kotlin\(\"android\.extensions\"\)",
     "message": "synthetic view binding plugin was removed", "replacement": "view binding"},
)


def scan_deprecations(files, rules=DEFAULT_RULES):
    """Findings in build files: `files` maps a path to its text.

    Returns `[{path, line, rule, message, replacement}]` sorted by path and
    line. Text in a comment line is ignored.
    """
    found = []
    for path in sorted(files):
        for number, line in enumerate(files[path].splitlines(), 1):
            if line.lstrip().startswith(("//", "#", "*", "/*")):
                continue
            for rule in rules:
                if re.search(rule["pattern"], line):
                    found.append({"path": path, "line": number, "rule": rule["id"],
                                  "message": rule["message"], "replacement": rule["replacement"]})
    return found


# Regression isolation

def bisect(commits, passes):
    """Find the first commit at which `passes(commit)` is false.

    `commits` runs from oldest to newest. The oldest must pass and the newest
    must fail, or there is no regression to isolate. Assumes the history changes
    from passing to failing once. Returns a dict with `status` (`found`,
    `not-a-regression`, `no-good-baseline` or `empty`), the `culprit`, and how
    many checks were run.
    """
    if not commits:
        return {"status": "empty", "culprit": None, "checks": 0}
    checks = 0

    def check(commit):
        nonlocal checks
        checks += 1
        return bool(passes(commit))

    if not check(commits[0]):
        return {"status": "no-good-baseline", "culprit": None, "checks": checks}
    if check(commits[-1]):
        return {"status": "not-a-regression", "culprit": None, "checks": checks}
    low, high = 0, len(commits) - 1  # commits[low] passes, commits[high] fails
    while high - low > 1:
        middle = (low + high) // 2
        if check(commits[middle]):
            low = middle
        else:
            high = middle
    return {"status": "found", "culprit": commits[high], "checks": checks}


def route_repair(culprit_files, owners, default="lead"):
    """Owners of the files a culprit commit changed, most specific path first."""
    found = []
    for path in culprit_files:
        best = max((p for p in owners if path == p.rstrip("/") or path.startswith(p.rstrip("/") + "/")),
                   key=len, default=None)
        found.append(owners[best] if best else default)
    return sorted(set(found)) or [default]


# Installation, upgrade and rollback

INSTALL_MANIFEST = ".aat/install-manifest.json"
BACKUP_ROOT = ".aat/backups"
ASSET_ROOTS = (".claude/skills", ".claude/agents")


class InstallError(Exception):
    """A refused or failed installation step. The message names no absolute path."""


def safe_relpath(path):
    """A normalized relative POSIX path, or ValueError.

    Backslashes are read as separators, so a Windows-style path is handled the
    same way. Absolute paths, drive letters, `~` and any `..` are refused.
    """
    if not isinstance(path, str) or not path.strip() or "\0" in path:
        raise ValueError("empty path")
    text = path.replace("\\", "/")
    if text.startswith("/") or re.match(r"^[A-Za-z]:", text) or text.startswith("~"):
        raise ValueError("absolute path")
    parts = [p for p in PurePosixPath(text).parts if p not in ("", ".")]
    if not parts or any(p == ".." for p in parts):
        raise ValueError("path leaves the root")
    return "/".join(parts)


def _target(root, rel):
    return Path(root).joinpath(*safe_relpath(rel).split("/"))


def _sha(path):
    return hashlib.sha256(Path(path).read_bytes()).hexdigest()


def plan_assets(source_root):
    """`{relative path: source file}` of every skill and agent file in a toolkit tree."""
    source_root = Path(source_root)
    plan = {}
    for base in ASSET_ROOTS:
        directory = source_root.joinpath(*base.split("/"))
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*")):
            if path.is_symlink():
                raise InstallError("the toolkit source holds a symbolic link")
            if path.is_file() and "__pycache__" not in path.parts:
                rel = path.relative_to(source_root).as_posix()
                plan[safe_relpath(rel)] = path
    if not plan:
        raise InstallError("the toolkit source has no skills or agents")
    return plan


def _read_manifest(project_root):
    path = _target(project_root, INSTALL_MANIFEST)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, ValueError):
        raise InstallError("the install manifest cannot be read") from None
    if not isinstance(data, dict) or not isinstance(data.get("files"), dict):
        raise InstallError("the install manifest is not valid")
    return data


def _write_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    temp = path.with_name(path.name + ".part")
    temp.write_text(json.dumps(value, indent=2, sort_keys=True) + "\n", encoding="utf-8")
    os.replace(str(temp), str(path))


def _refuse_links(project_root):
    for base in (".claude", ".claude/skills", ".claude/agents", ".aat"):
        if _target(project_root, base).is_symlink():
            raise InstallError("%s is a symbolic link" % base)


def verify_installation(project_root):
    """Problems: a recorded file is missing or differs from its recorded digest."""
    manifest = _read_manifest(project_root)
    if manifest is None:
        return ["no installation is recorded"]
    found = []
    for rel, digest in sorted(manifest["files"].items()):
        path = _target(project_root, rel)
        if not path.is_file():
            found.append("%s is missing" % rel)
        elif _sha(path) != digest:
            found.append("%s differs from the installed version" % rel)
    return found


def _copy_plan(plan, project_root, fail_after=None):
    copied = {}
    for count, (rel, source) in enumerate(sorted(plan.items()), 1):
        if fail_after is not None and count > fail_after:
            raise InstallError("copy interrupted")
        target = _target(project_root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(source), str(target))
        copied[rel] = _sha(target)
    return copied


def install(source_root, project_root, version, fail_after=None):
    """Clean install of the toolkit's skills and agents into a project.

    Refuses when an installation is already recorded or when a destination
    file exists that the toolkit would overwrite. A failed copy removes what
    it wrote. Returns `{status, version, files}`.
    """
    _refuse_links(project_root)
    if _read_manifest(project_root) is not None:
        raise InstallError("an installation is already recorded; upgrade instead")
    plan = plan_assets(source_root)
    clashes = sorted(rel for rel in plan if _target(project_root, rel).exists())
    if clashes:
        raise InstallError("%d destination file(s) already exist; nothing was copied" % len(clashes))
    try:
        files = _copy_plan(plan, project_root, fail_after)
    except (InstallError, OSError):
        for rel in plan:
            _target(project_root, rel).unlink(missing_ok=True)
        _prune(project_root)
        raise InstallError("the copy failed and was undone") from None
    _write_json(_target(project_root, INSTALL_MANIFEST),
                {"schemaVersion": 1, "version": str(version), "files": files})
    return {"status": "installed", "version": str(version), "files": len(files)}


def _prune(project_root):
    """Remove directories left empty under the asset roots."""
    for base in ASSET_ROOTS:
        directory = _target(project_root, base)
        if not directory.is_dir():
            continue
        for path in sorted(directory.rglob("*"), key=lambda p: -len(p.parts)):
            if path.is_dir() and not any(path.iterdir()):
                path.rmdir()


def _backups(project_root):
    base = _target(project_root, BACKUP_ROOT)
    if not base.is_dir():
        return []
    return sorted((p for p in base.iterdir() if (p / "backup.json").is_file()),
                  key=lambda p: p.name)


def _backup(project_root, manifest):
    index = len(_backups(project_root)) + 1
    name = "%04d-%s" % (index, re.sub(r"[^A-Za-z0-9._-]", "_", manifest["version"]))
    directory = _target(project_root, "%s/%s" % (BACKUP_ROOT, name))
    for rel in sorted(manifest["files"]):
        source = _target(project_root, rel)
        target = directory.joinpath("files", *rel.split("/"))
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(source), str(target))
    _write_json(directory / "backup.json", {"manifest": manifest})
    return directory


def upgrade(source_root, project_root, version, fail_after=None):
    """Replace the installed toolkit files with those of a newer source.

    The installed files are verified first; a file the user changed stops the
    upgrade (`conflict`) and nothing is written. The current files are backed
    up, files the new version no longer has are removed and the new ones are
    copied. Files the toolkit did not install are not touched. If the copy
    fails the backup is restored (`rolled-back`). Returns `{status, ...}`.
    """
    _refuse_links(project_root)
    manifest = _read_manifest(project_root)
    if manifest is None:
        raise InstallError("no installation is recorded; install first")
    changed = verify_installation(project_root)
    if changed:
        return {"status": "conflict", "problems": changed, "version": manifest["version"]}
    plan = plan_assets(source_root)
    clashes = sorted(rel for rel in plan if rel not in manifest["files"]
                     and _target(project_root, rel).exists())
    if clashes:
        return {"status": "conflict", "version": manifest["version"],
                "problems": ["%s exists and is not a toolkit file" % rel for rel in clashes]}
    backup = _backup(project_root, manifest)
    try:
        for rel in sorted(set(manifest["files"]) - set(plan)):
            _target(project_root, rel).unlink(missing_ok=True)
        files = _copy_plan(plan, project_root, fail_after)
    except (InstallError, OSError):
        restored = _restore(project_root, backup, plan)
        if not restored:
            shutil.rmtree(str(backup))
        return {"status": "rolled-back", "version": manifest["version"],
                "problems": restored}
    _prune(project_root)
    _write_json(_target(project_root, INSTALL_MANIFEST),
                {"schemaVersion": 1, "version": str(version), "files": files,
                 "previous": manifest["version"]})
    return {"status": "upgraded", "from": manifest["version"], "version": str(version),
            "files": len(files), "backup": backup.name}


def _restore(project_root, backup, extra=()):
    data = json.loads((backup / "backup.json").read_text(encoding="utf-8"))
    old = data["manifest"]
    current = _read_manifest(project_root) or {"files": {}}
    for rel in sorted((set(current["files"]) | set(extra)) - set(old["files"])):
        _target(project_root, rel).unlink(missing_ok=True)
    for rel in sorted(old["files"]):
        target = _target(project_root, rel)
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copyfile(str(backup.joinpath("files", *rel.split("/"))), str(target))
    _prune(project_root)
    _write_json(_target(project_root, INSTALL_MANIFEST), old)
    return verify_installation(project_root)


def rollback(project_root):
    """Restore the most recent backup exactly. Returns `{status, version, problems}`."""
    _refuse_links(project_root)
    backups = _backups(project_root)
    if not backups:
        raise InstallError("there is no backup to roll back to")
    latest = backups[-1]
    problems = _restore(project_root, latest)
    shutil.rmtree(str(latest))
    manifest = _read_manifest(project_root)
    return {"status": "rolled-back" if not problems else "failed",
            "version": manifest["version"], "problems": problems}
