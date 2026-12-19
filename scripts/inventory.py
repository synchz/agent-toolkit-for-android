"""The canonical capability inventory: load, check and summarize it.

The inventory is catalog/capability-inventory.v1.json. It lists every planned
agent, skill and reference document of the toolkit, implemented or not, with
its pack, status, evidence and provenance. Its shape is
schemas/capability-inventory.v1.schema.json; docs/schemas.md describes it.

check() applies the schema constraints and the ones a schema cannot express:
unique IDs, names and aliases that do not collide, packs declared at the top
level, asset files present for implemented entries, and status, evidence and
provenance that agree with each other. Each problem has a stable code:

    json             the file is not strict JSON (parse and load only)
    schema           the document or an entry does not match the schema
    duplicate-id     an ID appears more than once
    alias-collision  a name or alias equals another, ignoring case
    invalid-pack     a pack is unknown or not declared in `packs`
    provenance       provenance is missing or incomplete
    missing-asset    an implemented entry has no asset file
    evidence         status, evidence and asset path disagree

Problems are returned in catalog order, so the result is deterministic.
Standard library only. Nothing is run and nothing is written.
"""

from __future__ import annotations

import json
import re
from collections import namedtuple
from pathlib import Path

CATALOG_PATH = "catalog/capability-inventory.v1.json"
SCHEMA_PATH = "schemas/capability-inventory.v1.schema.json"
SCHEMA_VERSION = 1
TOOL = "android-agent-toolkit"
MAX_BYTES = 8 * 1024 * 1024

TOP_LEVEL_KEYS = ("schema_version", "tool", "generated_from", "packs", "capabilities")
CAPABILITY_KEYS = ("id", "kind", "canonical_name", "aliases", "summary", "pack", "status",
                   "evidence", "asset_path", "provenance")
EVIDENCE_LEVELS = ("structural_valid", "exercised_in_claude", "verified_on_target")
PROVENANCE_KEYS = ("origin", "license", "notice_required")

PACKS = ("core-android", "pack-kmp", "pack-apple", "pack-backend", "pack-specialist-devices")
KINDS = ("agent", "skill", "reference_doc")
STATUSES = ("implemented", "partially_implemented", "missing", "blocked", "verified")
ORIGINS = ("original", "adapted", "planned")
KIND_PREFIX = {"agent": "AG", "skill": "SK", "reference_doc": "REF"}
# Statuses that claim an asset exists in this repository.
ASSET_STATUSES = ("implemented", "partially_implemented", "verified")

ID_RE = re.compile(r"(AG|SK|REF)-[0-9]{3}", re.ASCII)  # used with fullmatch
CONTROL_RE = re.compile("[\\x00-\\x1f\\x7f-\\x9f]")
CODES = ("json", "schema", "duplicate-id", "alias-collision", "invalid-pack", "provenance",
         "missing-asset", "evidence")

Problem = namedtuple("Problem", "code where message")


class InventoryError(Exception):
    """The catalog cannot be used. kind is "missing", "unreadable" or "json".
    The message names no absolute path."""

    def __init__(self, message, kind="json"):
        super().__init__(message)
        self.kind = kind


# Loading

def _unique_keys(pairs):
    seen = set()
    for key, _ in pairs:
        if key in seen:
            raise InventoryError("duplicate JSON object key %r" % key)
        seen.add(key)
    return dict(pairs)


def _no_constant(name):
    raise InventoryError("JSON constant %s is not allowed" % name)


def parse(text):
    """The document in text: strict JSON, no duplicate key, NaN or Infinity."""
    try:
        return json.loads(text, object_pairs_hook=_unique_keys, parse_constant=_no_constant)
    except InventoryError:
        raise
    except (ValueError, RecursionError):
        raise InventoryError("not valid JSON") from None


def load(path):
    """Parse the catalog file at path. Raises InventoryError."""
    path = Path(path)
    try:
        if path.stat().st_size > MAX_BYTES:
            raise InventoryError("%s is too large" % CATALOG_PATH, "unreadable")
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise InventoryError("%s does not exist" % CATALOG_PATH, "missing") from None
    except (OSError, UnicodeDecodeError):
        raise InventoryError("%s cannot be read as UTF-8 text" % CATALOG_PATH,
                             "unreadable") from None
    return parse(text)


# Checking

def _nonblank(value):
    return isinstance(value, str) and bool(value.strip())


def asset_path_problem(value):
    """Why value is not a usable relative asset path, or None."""
    if not isinstance(value, str) or not value:
        return "asset_path must be null or a nonblank string"
    if "\\" in value or CONTROL_RE.search(value):
        return "asset_path must use '/' and hold no control character"
    if value.startswith("/") or re.match(r"[A-Za-z]:", value):
        return "asset_path must be relative to the toolkit root"
    if any(part in ("", ".", "..") for part in value.split("/")):
        return "asset_path must not hold an empty, '.' or '..' segment"
    return None


def _top_level(document):
    """Problems of the top level, and the packs to check entries against."""
    found = []
    for key in TOP_LEVEL_KEYS:
        if key not in document:
            found.append(Problem("schema", "(root)", "missing field %r" % key))
    for key in sorted(set(document) - set(TOP_LEVEL_KEYS)):
        found.append(Problem("schema", "(root)", "unknown field %r" % key))
    version = document.get("schema_version")
    if "schema_version" in document and (isinstance(version, bool) or version != SCHEMA_VERSION):
        found.append(Problem("schema", "(root)", "schema_version must be %d" % SCHEMA_VERSION))
    if "tool" in document and document["tool"] != TOOL:
        found.append(Problem("schema", "(root)", "tool must be %r" % TOOL))
    if "generated_from" in document and not _nonblank(document["generated_from"]):
        found.append(Problem("schema", "(root)", "generated_from must be a nonblank string"))
    declared = set(PACKS)
    packs = document.get("packs")
    if "packs" in document:
        if not isinstance(packs, list) or not packs:
            found.append(Problem("schema", "(root)", "packs must be a nonempty list"))
        else:
            seen = set()
            for pack in packs:
                if not isinstance(pack, str):
                    found.append(Problem("schema", "(root)", "packs must hold strings"))
                elif pack not in PACKS:
                    found.append(Problem("invalid-pack", "(root)",
                                         "pack %r is not a known pack" % pack))
                elif pack in seen:
                    found.append(Problem("schema", "(root)", "pack %r is listed twice" % pack))
                seen.add(pack)
            declared = {p for p in packs if isinstance(p, str) and p in PACKS}
    return found, declared


def _provenance(entry, where):
    if "provenance" not in entry:
        return [Problem("provenance", where, "provenance is missing")]
    provenance = entry["provenance"]
    if not isinstance(provenance, dict):
        return [Problem("provenance", where, "provenance must be an object")]
    found = [Problem("provenance", where, "provenance.%s is missing" % key)
             for key in PROVENANCE_KEYS if key not in provenance]
    found += [Problem("provenance", where, "provenance has unknown field %r" % key)
              for key in sorted(set(provenance) - set(PROVENANCE_KEYS))]
    origin = provenance.get("origin")
    if "origin" in provenance and origin not in ORIGINS:
        found.append(Problem("provenance", where, "provenance.origin must be one of %s"
                             % ", ".join(ORIGINS)))
    if "license" in provenance and not _nonblank(provenance["license"]):
        found.append(Problem("provenance", where,
                             "provenance.license must be a nonblank string"))
    if "notice_required" in provenance and not isinstance(provenance["notice_required"], bool):
        found.append(Problem("provenance", where, "provenance.notice_required must be a boolean"))
    if origin == "planned" and entry.get("status") in ASSET_STATUSES:
        found.append(Problem("provenance", where,
                             "provenance.origin is 'planned' but status is %r" % entry["status"]))
    return found


def _evidence(entry, where):
    """Shape of evidence, and whether it agrees with status and asset path."""
    evidence = entry.get("evidence")
    if not isinstance(evidence, dict):
        return [Problem("schema", where, "evidence must be an object")]
    found = [Problem("schema", where, "evidence.%s is missing" % key)
             for key in EVIDENCE_LEVELS if key not in evidence]
    found += [Problem("schema", where, "evidence has unknown field %r" % key)
              for key in sorted(set(evidence) - set(EVIDENCE_LEVELS))]
    found += [Problem("schema", where, "evidence.%s must be a boolean" % key)
              for key in EVIDENCE_LEVELS if key in evidence and not isinstance(evidence[key], bool)]
    if found or entry.get("status") not in STATUSES:
        return found
    status = entry["status"]
    structural, exercised, on_target = (evidence[key] for key in EVIDENCE_LEVELS)
    if status == "missing":
        if structural or exercised or on_target:
            found.append(Problem("evidence", where,
                                 "status is 'missing' but evidence is recorded"))
        if entry.get("asset_path") is not None:
            found.append(Problem("evidence", where,
                                 "status is 'missing' but asset_path is set"))
    if status in ASSET_STATUSES and not structural:
        found.append(Problem("evidence", where,
                             "status is %r but structural_valid is false" % status))
    if (exercised or on_target) and not structural:
        found.append(Problem("evidence", where,
                             "a higher evidence level is set without structural_valid"))
    if on_target != (status == "verified"):
        found.append(Problem("evidence", where,
                             "verified_on_target must be true exactly when status is 'verified'"))
    return found


def _entry(entry, index, declared, asset_exists):
    """Problems of one entry, except duplicates and collisions."""
    where = entry["id"] if isinstance(entry.get("id"), str) and ID_RE.fullmatch(
        entry["id"]) else "capabilities[%d]" % index
    found = [Problem("schema", where, "missing field %r" % key)
             for key in CAPABILITY_KEYS if key not in entry and key != "provenance"]
    found += [Problem("schema", where, "unknown field %r" % key)
              for key in sorted(set(entry) - set(CAPABILITY_KEYS))]
    if "id" in entry and where != entry["id"]:
        found.append(Problem("schema", where, "id must match AG-NNN, SK-NNN or REF-NNN"))
    kind = entry.get("kind")
    if "kind" in entry and kind not in KINDS:
        found.append(Problem("schema", where, "kind must be one of %s" % ", ".join(KINDS)))
    elif kind in KINDS and where == entry.get("id") and not where.startswith(
            KIND_PREFIX[kind] + "-"):
        found.append(Problem("schema", where, "kind %r needs an id starting with %s-"
                             % (kind, KIND_PREFIX[kind])))
    for key in ("canonical_name", "summary"):
        if key in entry and not _nonblank(entry[key]):
            found.append(Problem("schema", where, "%s must be a nonblank string" % key))
    aliases = entry.get("aliases")
    if "aliases" in entry:
        if not isinstance(aliases, list) or not all(_nonblank(a) for a in aliases):
            found.append(Problem("schema", where, "aliases must be a list of nonblank strings"))
        elif len(set(aliases)) != len(aliases):
            found.append(Problem("schema", where, "aliases must not repeat"))
        else:
            seen = set()
            for alias in aliases:
                key = alias.casefold()
                if key in seen:
                    found.append(Problem(
                        "alias-collision", where,
                        "alias %r equals another name or alias, ignoring case" % alias))
                seen.add(key)
    pack = entry.get("pack")
    if "pack" in entry:
        if not isinstance(pack, str):
            found.append(Problem("schema", where, "pack must be a string"))
        elif pack not in PACKS:
            found.append(Problem("invalid-pack", where, "pack %r is not a known pack" % pack))
        elif pack not in declared:
            found.append(Problem("invalid-pack", where,
                                 "pack %r is not declared in packs" % pack))
    status = entry.get("status")
    if "status" in entry and status not in STATUSES:
        found.append(Problem("schema", where, "status must be one of %s" % ", ".join(STATUSES)))
    if "evidence" in entry:
        found += _evidence(entry, where)
    found += _provenance(entry, where)
    if "asset_path" in entry:
        path = entry["asset_path"]
        problem = None if path is None else asset_path_problem(path)
        if problem:
            found.append(Problem("schema", where, problem))
        elif path is None and status in ASSET_STATUSES:
            found.append(Problem("missing-asset", where,
                                 "status is %r but asset_path is null" % status))
        elif (path is not None and status in STATUSES and status != "missing"
              and asset_exists is not None and not asset_exists(path)):
            found.append(Problem("missing-asset", where,
                                 "asset_path %r is not a file in the toolkit" % path))
    return where, found


def _collisions(entries, wheres):
    """Duplicate IDs, and names or aliases equal to another ignoring case.

    Canonical names are registered first, so an alias is reported at the
    entry that owns it, and a repeat at the later entry.
    """
    found = {}
    ids = set()
    names = {}
    for index, entry in entries:
        entry_id = entry.get("id")
        if isinstance(entry_id, str):
            if entry_id in ids:
                found.setdefault(index, []).append(Problem(
                    "duplicate-id", wheres[index], "id %s appears more than once" % entry_id))
            ids.add(entry_id)
        name = entry.get("canonical_name")
        if _nonblank(name):
            key = name.casefold()
            if key in names:
                found.setdefault(index, []).append(Problem(
                    "alias-collision", wheres[index],
                    "canonical_name %r is already the name of %s" % (name, names[key])))
            else:
                names[key] = wheres[index]
    aliases = {}
    for index, entry in entries:
        values = entry.get("aliases")
        if not isinstance(values, list):
            continue
        for alias in values:
            if not _nonblank(alias):
                continue
            key = alias.casefold()
            owner = names.get(key) or aliases.get(key)
            if owner is not None and (owner != wheres[index] or key in names):
                found.setdefault(index, []).append(Problem(
                    "alias-collision", wheres[index],
                    "alias %r collides with a name or alias of %s" % (alias, owner)))
            aliases.setdefault(key, wheres[index])
    return found


def check(document, asset_exists=None):
    """Every problem of document, in catalog order.

    asset_exists(relative_path) says whether an asset file is present; when it
    is None, files are not looked up.
    """
    if not isinstance(document, dict):
        return [Problem("schema", "(root)", "the inventory must be a JSON object")]
    found, declared = _top_level(document)
    capabilities = document.get("capabilities")
    if "capabilities" in document and (not isinstance(capabilities, list) or not capabilities):
        found.append(Problem("schema", "(root)", "capabilities must be a nonempty list"))
        return found
    entries, wheres, per_entry = [], {}, {}
    for index, entry in enumerate(capabilities or []):
        if not isinstance(entry, dict):
            found.append(Problem("schema", "capabilities[%d]" % index,
                                 "a capability must be an object"))
            continue
        wheres[index], per_entry[index] = _entry(entry, index, declared, asset_exists)
        entries.append((index, entry))
    collisions = _collisions(entries, wheres)
    for index, _ in entries:
        found += collisions.get(index, []) + per_entry[index]
    return found


def validate_root(root):
    """(document, problems) for the catalog under root. A file that is not
    strict JSON gives (None, [one "json" problem]). Raises InventoryError
    when the catalog is missing or cannot be read."""
    root = Path(root)
    try:
        document = load(root / CATALOG_PATH)
    except InventoryError as exc:
        if exc.kind != "json":
            raise
        return None, [Problem("json", "(root)", str(exc))]

    def exists(relative):
        """A regular file reached without following a link below root."""
        current = root
        try:
            for part in relative.split("/"):
                current = current / part
                if current.is_symlink():
                    return False
            return current.is_file()
        except OSError:
            return False
    return document, check(document, exists)


# Summarizing

def select(document, pack=None, status=None):
    """The well-formed entries of document that match the filters, in order."""
    capabilities = document.get("capabilities") if isinstance(document, dict) else None
    if not isinstance(capabilities, list):
        return []
    return [entry for entry in capabilities if isinstance(entry, dict)
            and (pack is None or entry.get("pack") == pack)
            and (status is None or entry.get("status") == status)]


def summarize(document, pack=None, status=None):
    """Counts by kind, pack, status, evidence level and provenance origin of
    the entries that match the filters. Every known value has a key."""
    entries = select(document, pack, status)

    def count(values, get):
        counts = dict.fromkeys(values, 0)
        for entry in entries:
            value = get(entry)
            if isinstance(value, str) and value in counts:
                counts[value] += 1
        return counts

    def evidence(level):
        return sum(isinstance(e.get("evidence"), dict) and e["evidence"].get(level) is True
                   for e in entries)

    def origin(entry):
        provenance = entry.get("provenance")
        return provenance.get("origin") if isinstance(provenance, dict) else None

    return {
        "total": len(entries),
        "kind": count(KINDS, lambda e: e.get("kind")),
        "pack": count(PACKS, lambda e: e.get("pack")),
        "status": count(STATUSES, lambda e: e.get("status")),
        "evidence": {level: evidence(level) for level in EVIDENCE_LEVELS},
        "origin": count(ORIGINS, origin),
    }


def listing(document, pack=None, status=None):
    """A short row for each entry that matches the filters, in catalog order."""
    return [{key: entry.get(key) for key in ("id", "kind", "canonical_name", "pack", "status",
                                             "asset_path")}
            for entry in select(document, pack, status)]
