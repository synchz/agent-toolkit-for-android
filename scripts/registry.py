#!/usr/bin/env python3
"""Capability registry: ranked discovery search, alias resolution and
progressive disclosure over the canonical capability inventory.

Usage:
    python scripts/registry.py benchmark [--root PATH] [--format text|json]
    python scripts/registry.py find QUERY... [--kind KIND] [--pack PACK]
        [--platform NAME] [--limit N] [--format text|json]
    python scripts/registry.py show NAME [--format text|json]
    python scripts/registry.py check [--root PATH] [--format text|json]

The registry reads three files of the toolkit and nothing else until a
capability is selected:

    catalog/capability-inventory.v1.json  the canonical entries (inventory.py)
    catalog/discovery-routing.v1.json     synonyms, categories, search terms,
                                          platforms, consolidations and the
                                          legacy plugin name
    catalog/discovery-benchmark.v1.json   labeled prompts for the benchmark

and, through load_wiring(), Wiring and Registry.wiring(), the agent wiring
catalog, catalog/agent-wiring.v1.json: the consumption route of every
canonical skill and the accepted input contract types, output kind and
recommended downstream specialists of every canonical agent. check_wiring()
holds its rules; the validator applies them. parse_handoffs() reads the
standardized ## Handoffs section of an agent file and check_handoffs()
compares its declarations with the catalog. CapabilityBinder resolves the
canonical specialist and skill context of one headless dispatch against the
inventory and the wiring catalog, reads their files from the toolkit root
with their SHA-256 digests, and reports what cannot be supplied as blockers;
project_enabled_packs() reads which optional packs a project enabled.

Search, browse and resolve return short routing summaries built from those
files only. The instructions of a capability (its SKILL.md or agent file and
the names of its supporting files) are read only by select(), after an
explicit choice. A planned capability, whose asset_path is null, is reported
from its catalog entry.

Ranking is a field-weighted BM25 score over the canonical name, aliases,
summary, search terms, categories and platforms of each entry, with synonym
expansion of the query and a bonus for an exact name, alias or ID. Ties are
broken by ID, so results are deterministic.

check_routing() rejects routing metadata that refers to an unknown ID or
pack, consolidates an entry into another consolidated entry or into itself,
or declares a synonym or legacy name that collides. Problems have the codes:

    json        the file is not strict JSON
    schema      a field is missing, unknown or of the wrong type
    dangling    an ID, pack or category member does not exist in the catalog
    collision   a legacy plugin name equals the plugin name
    cycle       a consolidation points at a consolidated entry or itself
    implemented a consolidated entry has an implementation of its own: an
                implemented entry may be consolidated only into an installed
                entry with the same asset_path (one asset covers both)
    asset       an implemented entry whose name differs from its asset's name
                is not consolidated into the entry that owns that asset

Standard library only. Nothing is run and nothing is written.
"""

from __future__ import annotations

import argparse
import hashlib
import json
import math
import re
import sys
from collections import namedtuple
from pathlib import Path

_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import inventory  # noqa: E402
import packs  # noqa: E402

ROUTING_PATH = "catalog/discovery-routing.v1.json"
BENCHMARK_PATH = "catalog/discovery-benchmark.v1.json"
COMMANDS_DIR = "commands"
PLUGIN_NAME = "agent-toolkit-for-android"
TOOL = "agent-toolkit-for-android"
SCHEMA_VERSION = 1
MAX_ASSET_BYTES = 1024 * 1024
DEFAULT_LIMIT = 10
FORMATS = ("text", "json")

ROUTING_KEYS = ("schema_version", "tool", "plugin", "pack_platforms", "capability_platforms",
                "consolidations", "synonyms", "categories", "terms")
BENCHMARK_KEYS = ("schema_version", "tool", "description", "top_k", "threshold", "prompts")
FILTER_KEYS = ("kind", "pack", "platform", "status", "category")
PLATFORM_RE = re.compile(r"[a-z][a-z0-9-]*", re.ASCII)

# Field weights of the BM25 document. Names count most, platforms least.
FIELD_WEIGHTS = {
    "name": 3.0,
    "alias": 2.5,
    "terms": 2.0,
    "summary": 1.0,
    "category": 1.0,
    "consolidated": 1.0,
    "platform": 0.5,
}
SYNONYM_WEIGHT = 0.5
EXACT_BONUS = 25.0     # the whole query is a name, alias or ID
CONTAINED_BONUS = 3.0  # the query contains a hyphenated name of two or more words
BM25_K1 = 1.2
BM25_B = 0.5

STOPWORDS = frozenset("""
a about after all also am an and any are as at be been before but by can could
do does doing done each for from get got has have having help how i if in into
is it its just let lets me my need needs of on or our please should so some than
that the their them then there these this those through to too up us use using
want wants was we what when where which while who why will with without would
you your
""".split())

Problem = namedtuple("Problem", "code where message")
Resolution = namedtuple("Resolution", "entry notice matched_by")


class RegistryError(Exception):
    """A registry file cannot be used. kind is "missing", "unreadable",
    "json" or "invalid". The message names no absolute path."""

    def __init__(self, message, kind="invalid"):
        super().__init__(message)
        self.kind = kind


# Text normalization

def stem(token):
    """A light, deterministic suffix strip applied to documents and queries."""
    if len(token) > 4 and token.endswith("ies"):
        return token[:-3] + "y"
    if len(token) > 5 and token.endswith(("shes", "ches", "xes", "sses")):
        return token[:-2]
    if len(token) > 6 and token.endswith("ing"):
        return token[:-3]
    if len(token) > 3 and token.endswith("s") and not token.endswith(("ss", "us", "is")):
        return token[:-1]
    return token


def tokens(text, keep_stopwords=False):
    """Lowercase stemmed word tokens of text; stopwords dropped by default."""
    words = re.findall(r"[a-z0-9]+", str(text).casefold())
    return [stem(w) for w in words if keep_stopwords or w not in STOPWORDS]


def phrase(text):
    """The normalized form of a name, alias or synonym key."""
    return " ".join(tokens(text))


def name_key(text):
    """The form a name or alias is compared in: case and separators ignored."""
    return "-".join(re.findall(r"[a-z0-9]+", str(text).casefold()))


# Loading

def _parse(text, label):
    try:
        return inventory.parse(text)
    except inventory.InventoryError as exc:
        raise RegistryError("%s: %s" % (label, exc), "json") from None


def _load_json(root, relative):
    path = Path(root) / relative
    try:
        if path.is_symlink():
            raise RegistryError("%s is a link and is not read" % relative, "unreadable")
        if path.stat().st_size > inventory.MAX_BYTES:
            raise RegistryError("%s is too large" % relative, "unreadable")
        text = path.read_text(encoding="utf-8")
    except FileNotFoundError:
        raise RegistryError("%s does not exist" % relative, "missing") from None
    except (OSError, UnicodeDecodeError):
        raise RegistryError("%s cannot be read as UTF-8 text" % relative,
                            "unreadable") from None
    return _parse(text, relative)


def load_routing(root):
    return _load_json(root, ROUTING_PATH)


def load_benchmark(root):
    return _load_json(root, BENCHMARK_PATH)


# Checking the routing metadata

def _string_list(value):
    return isinstance(value, list) and all(isinstance(v, str) and v.strip() for v in value)


def check_routing(routing, document):
    """Every problem of the routing metadata against the inventory document."""
    if not isinstance(routing, dict):
        return [Problem("schema", "(root)", "the routing metadata must be a JSON object")]
    found = [Problem("schema", "(root)", "missing field %r" % key)
             for key in ROUTING_KEYS if key not in routing]
    found += [Problem("schema", "(root)", "unknown field %r" % key)
              for key in sorted(set(routing) - set(ROUTING_KEYS))]
    if found:
        return found
    if routing["schema_version"] != SCHEMA_VERSION or isinstance(routing["schema_version"], bool):
        found.append(Problem("schema", "(root)", "schema_version must be %d" % SCHEMA_VERSION))
    if routing["tool"] != TOOL:
        found.append(Problem("schema", "(root)", "tool must be %r" % TOOL))
    entries = {e.get("id"): e for e in inventory.select(document)}
    packs = set(document.get("packs") or []) if isinstance(document, dict) else set()

    plugin = routing["plugin"]
    if not (isinstance(plugin, dict) and set(plugin) == {"name", "legacy_names"}
            and isinstance(plugin["name"], str) and _string_list(plugin["legacy_names"])):
        found.append(Problem("schema", "plugin", "plugin must hold a name and legacy_names"))
    else:
        if plugin["name"] != PLUGIN_NAME:
            found.append(Problem("schema", "plugin", "plugin.name must be %r" % PLUGIN_NAME))
        for legacy in plugin["legacy_names"]:
            if name_key(legacy) == name_key(plugin["name"]):
                found.append(Problem("collision", "plugin",
                                     "legacy name %r equals the plugin name" % legacy))

    def platforms_problem(where, value):
        if not (isinstance(value, list) and value and all(
                isinstance(p, str) and PLATFORM_RE.fullmatch(p) for p in value)):
            found.append(Problem("schema", where,
                                 "platforms must be a nonempty list of lowercase names"))

    pack_platforms = routing["pack_platforms"]
    if not isinstance(pack_platforms, dict):
        found.append(Problem("schema", "pack_platforms", "pack_platforms must be an object"))
    else:
        for pack, value in pack_platforms.items():
            if pack not in packs:
                found.append(Problem("dangling", "pack_platforms",
                                     "pack %r is not declared in the inventory" % pack))
            platforms_problem("pack_platforms.%s" % pack, value)
        for pack in sorted(packs - set(pack_platforms)):
            found.append(Problem("schema", "pack_platforms",
                                 "pack %r has no platforms" % pack))
    capability_platforms = routing["capability_platforms"]
    if not isinstance(capability_platforms, dict):
        found.append(Problem("schema", "capability_platforms",
                             "capability_platforms must be an object"))
    else:
        for entry_id, value in capability_platforms.items():
            if entry_id not in entries:
                found.append(Problem("dangling", "capability_platforms",
                                     "%s is not in the inventory" % entry_id))
            platforms_problem("capability_platforms.%s" % entry_id, value)

    consolidations = routing["consolidations"]
    if not isinstance(consolidations, list):
        found.append(Problem("schema", "consolidations", "consolidations must be a list"))
        consolidations = []
    sources = {}
    for index, item in enumerate(consolidations):
        where = "consolidations[%d]" % index
        if not (isinstance(item, dict) and set(item) == {"from", "into", "reason"}
                and all(isinstance(item[k], str) and item[k].strip() for k in item)):
            found.append(Problem("schema", where,
                                 "a consolidation holds from, into and a nonblank reason"))
            continue
        for key in ("from", "into"):
            if item[key] not in entries:
                found.append(Problem("dangling", where, "%s is not in the inventory" % item[key]))
        if item["from"] in sources:
            found.append(Problem("schema", where, "%s is consolidated twice" % item["from"]))
        sources[item["from"]] = item["into"]
        source = entries.get(item["from"])
        target = entries.get(item["into"])
        if source is not None and source.get("status") in inventory.ASSET_STATUSES and not (
                target is not None and _is_installed(target)
                and source.get("asset_path") == target.get("asset_path")):
            found.append(Problem("implemented", where,
                                 "%s is implemented and cannot be consolidated unless it shares "
                                 "the asset of %s" % (item["from"], item["into"])))
    for source, target in sources.items():
        if target == source or target in sources:
            found.append(Problem("cycle", "consolidations",
                                 "%s is consolidated into %s, which is consolidated itself"
                                 % (source, target)))
    for entry_id, entry in entries.items():
        if not _is_installed(entry):
            continue
        owner = asset_name(entry)
        if owner is None or owner == entry.get("canonical_name"):
            continue
        target = entries.get(sources.get(entry_id))
        if target is None or target.get("canonical_name") != owner:
            found.append(Problem("asset", entry_id,
                                 "%s uses the asset %s but is not consolidated into the entry "
                                 "named %s" % (entry_id, entry.get("asset_path"), owner)))

    synonyms = routing["synonyms"]
    if not isinstance(synonyms, dict):
        found.append(Problem("schema", "synonyms", "synonyms must be an object"))
    else:
        for key, value in synonyms.items():
            if not phrase(key) or not _string_list(value):
                found.append(Problem("schema", "synonyms.%s" % key,
                                     "a synonym maps a phrase to a list of nonblank terms"))
    categories = routing["categories"]
    if not isinstance(categories, dict):
        found.append(Problem("schema", "categories", "categories must be an object"))
    else:
        for name, item in categories.items():
            where = "categories.%s" % name
            if not (PLATFORM_RE.fullmatch(name) and isinstance(item, dict)
                    and set(item) == {"terms", "members"} and isinstance(item["terms"], str)
                    and _string_list(item["members"])):
                found.append(Problem("schema", where,
                                     "a category holds terms text and a members list"))
                continue
            for member in item["members"]:
                if member not in entries:
                    found.append(Problem("dangling", where, "%s is not in the inventory" % member))
    terms = routing["terms"]
    if not isinstance(terms, dict):
        found.append(Problem("schema", "terms", "terms must be an object"))
    else:
        for entry_id, value in terms.items():
            if entry_id not in entries:
                found.append(Problem("dangling", "terms", "%s is not in the inventory" % entry_id))
            if not (isinstance(value, str) and value.strip()):
                found.append(Problem("schema", "terms.%s" % entry_id,
                                     "terms must be nonblank text"))
    return found


def check_benchmark(benchmark, document):
    """Problems of the benchmark dataset: shape and dangling expected IDs."""
    if not isinstance(benchmark, dict):
        return [Problem("schema", "(root)", "the benchmark must be a JSON object")]
    found = [Problem("schema", "(root)", "missing field %r" % key)
             for key in BENCHMARK_KEYS if key not in benchmark]
    found += [Problem("schema", "(root)", "unknown field %r" % key)
              for key in sorted(set(benchmark) - set(BENCHMARK_KEYS))]
    if found:
        return found
    ids = {e.get("id") for e in inventory.select(document)}
    prompts = benchmark["prompts"]
    if not isinstance(prompts, list) or not prompts:
        return [Problem("schema", "prompts", "prompts must be a nonempty list")]
    seen = set()
    for index, item in enumerate(prompts):
        where = "prompts[%d]" % index
        if not (isinstance(item, dict) and isinstance(item.get("id"), str)
                and isinstance(item.get("prompt"), str) and item["prompt"].strip()
                and _string_list(item.get("expected")) and item["expected"]):
            found.append(Problem("schema", where, "a prompt holds id, prompt and expected IDs"))
            continue
        if item["id"] in seen:
            found.append(Problem("schema", where, "id %s appears twice" % item["id"]))
        seen.add(item["id"])
        for expected in item["expected"]:
            if expected not in ids:
                found.append(Problem("dangling", where, "%s is not in the inventory" % expected))
        filters = item.get("filters", {})
        if not isinstance(filters, dict) or set(filters) - set(FILTER_KEYS):
            found.append(Problem("schema", where, "filters may hold %s" % ", ".join(FILTER_KEYS)))
    return found


# The registry

PACKS_PREFIX = "packs/"


def _is_installed(entry):
    return entry.get("status") in inventory.ASSET_STATUSES and entry.get("asset_path") is not None


# Status filter aliases: "installed" keeps the entries a listing marks as
# installed, "planned" every other entry, so the two split a listing in full.
STATUS_ALIASES = ("installed", "planned")


def _status_matches(entry, status):
    if status == "installed":
        return _is_installed(entry)
    if status == "planned":
        return not _is_installed(entry)
    return entry["status"] == status


def asset_name(entry):
    """The name of the asset an entry points at: an agent's file stem or a
    skill's directory name. None without an asset path."""
    path = entry.get("asset_path")
    if not isinstance(path, str) or "/" not in path:
        return None
    parts = path.split("/")
    if entry.get("kind") == "skill" and len(parts) >= 2:
        return parts[-2]
    return parts[-1].rsplit(".", 1)[0]


def is_pack_asset(entry):
    """Whether an entry lives in an optional pack outside the core install."""
    return str(entry.get("asset_path") or "").startswith(PACKS_PREFIX)


class Registry:
    """An index of the inventory. Build it with from_root() or directly from
    the two parsed documents; root is needed only by select()."""

    def __init__(self, document, routing, root=None):
        problems = check_routing(routing, document)
        if problems:
            raise RegistryError("routing metadata is invalid: %s: %s"
                                % (problems[0].where, problems[0].message))
        self.root = None if root is None else Path(root)
        self.routing = routing
        self.plugin = routing["plugin"]["name"]
        self.legacy_plugins = tuple(routing["plugin"]["legacy_names"])
        self.entries = [e for e in inventory.select(document)
                        if isinstance(e.get("id"), str)]
        self.by_id = {e["id"]: e for e in self.entries}
        self.consolidated = {c["from"]: c for c in routing["consolidations"]}
        self.categories = {name: (tokens(item["terms"]), list(item["members"]))
                           for name, item in sorted(routing["categories"].items())}
        self._names = {}
        self._aliases = {}
        self._exact_names = {}
        self._exact_aliases = {}
        for entry in self.entries:
            self._names[name_key(entry["canonical_name"])] = entry["id"]
            self._exact_names[entry["canonical_name"].casefold()] = entry["id"]
            for alias in entry.get("aliases") or []:
                self._aliases[name_key(alias)] = (entry["id"], alias)
                self._exact_aliases[alias.casefold()] = (entry["id"], alias)
        self._synonyms = {}
        for key, values in routing["synonyms"].items():
            expansion = [t for value in values for t in tokens(value)]
            self._synonyms.setdefault(phrase(key), []).extend(expansion)
        self._index()

    @classmethod
    def from_root(cls, root):
        root = Path(root)
        try:
            document = inventory.load(root / inventory.CATALOG_PATH)
        except inventory.InventoryError as exc:
            raise RegistryError(str(exc), exc.kind) from None
        return cls(document, load_routing(root), root)

    # -- metadata -----------------------------------------------------------

    def platforms(self, entry):
        override = self.routing["capability_platforms"].get(entry["id"])
        return list(override or self.routing["pack_platforms"].get(entry.get("pack"), []))

    def categories_of(self, entry_id):
        return [name for name, (_, members) in self.categories.items() if entry_id in members]

    def invocation(self, entry):
        """How a user calls an installed entry through the plugin, or None."""
        if not _is_installed(entry):
            return None
        if is_pack_asset(entry):
            # Pack assets are copied into the project's .claude/ by
            # `aat packs enable`, so they are project skills and agents.
            first = "aat packs enable %s --root <project>, then " % entry["pack"]
            if entry["kind"] == "skill":
                return first + "/" + entry["canonical_name"]
            return first + "ask for the %s agent" % entry["canonical_name"]
        name = "%s:%s" % (self.plugin, entry["canonical_name"])
        if entry["kind"] == "skill":
            return "/" + name
        if entry["kind"] == "agent":
            return "Ask for the %s agent" % name
        return None

    # -- index --------------------------------------------------------------

    def _fields(self, entry):
        entry_id = entry["id"]
        fields = {
            "name": tokens(entry["canonical_name"]),
            "alias": [t for alias in entry.get("aliases") or [] for t in tokens(alias)],
            "summary": tokens(entry.get("summary", "")),
            "terms": tokens(self.routing["terms"].get(entry_id, "")),
            "category": [t for name in self.categories_of(entry_id)
                         for t in tokens(name) + self.categories[name][0]],
            "platform": [t for p in self.platforms(entry) for t in tokens(p)],
            "consolidated": [],
        }
        for source, item in self.consolidated.items():
            if item["into"] == entry_id and source in self.by_id:
                merged = self.by_id[source]
                fields["consolidated"] += tokens(merged["canonical_name"])
                fields["consolidated"] += tokens(merged.get("summary", ""))
                fields["consolidated"] += tokens(self.routing["terms"].get(source, ""))
        return fields

    def _index(self):
        self._docs = {}
        frequency = {}
        for entry in self.entries:
            if entry["id"] in self.consolidated:
                continue
            fields = self._fields(entry)
            weights = {}
            where = {}
            for field, words in fields.items():
                for word in words:
                    weights[word] = weights.get(word, 0.0) + FIELD_WEIGHTS[field]
                    where.setdefault(word, [])
                    if field not in where[word]:
                        where[word].append(field)
            length = sum(FIELD_WEIGHTS[f] * len(w) for f, w in fields.items())
            self._docs[entry["id"]] = (weights, where, length)
            for word in weights:
                frequency[word] = frequency.get(word, 0) + 1
        count = len(self._docs) or 1
        self._idf = {word: math.log(1.0 + (count - df + 0.5) / (df + 0.5))
                     for word, df in frequency.items()}
        self._average = (sum(d[2] for d in self._docs.values()) / count) or 1.0

    # -- resolution ---------------------------------------------------------

    def strip_plugin(self, name):
        """(name without a plugin prefix or leading slash, notice or None)."""
        text = str(name).strip().lstrip("/@").strip()
        prefix, sep, rest = text.partition(":")
        if sep and rest.strip():
            key = name_key(prefix)
            if key == name_key(self.plugin):
                return rest.strip(), None
            for legacy in self.legacy_plugins:
                if key == name_key(legacy):
                    return rest.strip(), self.plugin_notice(legacy)
        return text, None

    def plugin_notice(self, legacy):
        return ("'%s' is the former plugin name; the plugin is now '%s'. Use "
                "/%s:<command> and %s:<skill-or-agent>."
                % (legacy, self.plugin, self.plugin, self.plugin))

    def legacy_plugin(self, text):
        key = name_key(text)
        for legacy in self.legacy_plugins:
            if key == name_key(legacy):
                return legacy
        return None

    def resolve(self, name):
        """Resolution(entry, notice, matched_by) for a name, alias or ID, or
        None. A consolidated entry resolves to its replacement."""
        text, plugin_notice = self.strip_plugin(name)
        key = name_key(text)
        if not key:
            return None
        notices = [plugin_notice] if plugin_notice else []
        entry_id = None
        matched_by = None
        upper = text.strip().upper()
        folded = text.strip().casefold()
        alias = None
        if upper in self.by_id:
            entry_id, matched_by = upper, "id"
        elif folded in self._exact_names:
            entry_id, matched_by = self._exact_names[folded], "canonical_name"
        elif folded in self._exact_aliases:
            entry_id, alias = self._exact_aliases[folded]
        elif key in self._names:
            entry_id, matched_by = self._names[key], "canonical_name"
        elif key in self._aliases:
            entry_id, alias = self._aliases[key]
        if alias is not None:
            matched_by = "alias"
            notices.append("'%s' is an alias; the canonical name is '%s' (%s)."
                           % (alias, self.by_id[entry_id]["canonical_name"], entry_id))
        if entry_id is None:
            return None
        if entry_id in self.consolidated:
            item = self.consolidated[entry_id]
            old = self.by_id[entry_id]
            new = self.by_id[item["into"]]
            notices.append("'%s' (%s) was consolidated into '%s' (%s); use the canonical "
                           "name '%s'. %s" % (old["canonical_name"], old["id"],
                                              new["canonical_name"], new["id"],
                                              new["canonical_name"], item["reason"]))
            entry_id = new["id"]
            matched_by = "consolidation"
        return Resolution(self.by_id[entry_id], " ".join(notices) or None, matched_by)

    # -- summaries ----------------------------------------------------------

    def summary(self, entry, score=None, reasons=(), notice=None):
        """The short routing summary of an entry. Nothing is read from disk."""
        row = {
            "id": entry["id"],
            "canonical_name": entry["canonical_name"],
            "kind": entry["kind"],
            "pack": entry["pack"],
            "status": entry["status"],
            "installed": _is_installed(entry),
            "summary": entry.get("summary", ""),
            "platforms": self.platforms(entry),
            "invocation": self.invocation(entry),
            "notice": notice,
        }
        if score is not None:
            row["score"] = round(score, 4)
            row["reasons"] = list(reasons)
        return row

    def _matches(self, entry, kind=None, pack=None, platform=None, status=None, category=None):
        return ((kind is None or entry["kind"] == kind)
                and (pack is None or entry["pack"] == pack)
                and (status is None or _status_matches(entry, status))
                and (platform is None or platform in self.platforms(entry))
                and (category is None or entry["id"] in self.categories.get(category, ((), ()))[1]))

    def browse(self, kind=None, pack=None, platform=None, status=None, category=None):
        """Summaries of every entry matching the filters, in catalog order.
        Consolidated entries are left out; their replacement is listed."""
        return [self.summary(e) for e in self.entries
                if e["id"] not in self.consolidated
                and self._matches(e, kind, pack, platform, status, category)]

    # -- search -------------------------------------------------------------

    def _query_terms(self, query):
        """{term: (weight, origin)} of a query, with synonym expansion."""
        words = tokens(query)
        terms = {}
        for word in words:
            terms[word] = (1.0, word)
        spans = [" ".join(words[i:j]) for i in range(len(words))
                 for j in range(i + 1, min(len(words), i + 3) + 1)]
        for span in spans:
            for expansion in self._synonyms.get(span, []):
                if expansion not in terms or terms[expansion][0] < SYNONYM_WEIGHT:
                    terms[expansion] = (SYNONYM_WEIGHT, span)
        return terms

    def _exact(self, query):
        """IDs of entries whose name, alias or ID the query is, or contains as
        a whole hyphenated name of two or more words."""
        hits = {}
        resolution = self.resolve(query)
        if resolution is not None:
            hits[resolution.entry["id"]] = (resolution.matched_by, resolution.notice,
                                            EXACT_BONUS)
        key = "-" + name_key(query) + "-"
        for name, entry_id in sorted(self._names.items()):
            if "-" in name and ("-" + name + "-") in key and entry_id not in hits:
                if entry_id in self.consolidated:
                    resolved = self.resolve(name)
                    hits.setdefault(resolved.entry["id"], ("consolidation", resolved.notice,
                                                           CONTAINED_BONUS))
                else:
                    hits[entry_id] = ("contained_name", None, CONTAINED_BONUS)
        return hits

    def search(self, query, kind=None, pack=None, platform=None, status=None,
               category=None, limit=DEFAULT_LIMIT):
        """Ranked short summaries for a problem statement, name or alias."""
        text, plugin_notice = self.strip_plugin(query)
        notices = []
        if plugin_notice:
            notices.append(plugin_notice)
        legacy = self.legacy_plugin(text)
        if legacy is not None:
            notices.append(self.plugin_notice(legacy))
            text = ""
        terms = self._query_terms(text)
        exact = self._exact(text) if text.strip() else {}
        scored = []
        for entry in self.entries:
            entry_id = entry["id"]
            if entry_id in self.consolidated or not self._matches(
                    entry, kind, pack, platform, status, category):
                continue
            weights, where, length = self._docs[entry_id]
            score = 0.0
            reasons = []
            for term, (weight, origin) in sorted(terms.items()):
                tf = weights.get(term)
                if not tf:
                    continue
                norm = BM25_K1 * (1.0 - BM25_B + BM25_B * length / self._average)
                score += weight * self._idf[term] * tf * (BM25_K1 + 1.0) / (tf + norm)
                fields = "/".join(where[term])
                if origin == term:
                    reasons.append("'%s' in %s" % (term, fields))
                else:
                    reasons.append("'%s' (synonym of '%s') in %s" % (term, origin, fields))
            notice = None
            if entry_id in exact:
                matched_by, notice, bonus = exact[entry_id]
                score += bonus
                reasons.insert(0, "exact %s match" % matched_by.replace("_", " ")
                               if bonus == EXACT_BONUS else "query contains the name")
            if score > 0:
                scored.append((-score, entry_id, reasons, notice))
        scored.sort()
        results = [self.summary(self.by_id[entry_id], -negative, reasons[:6], notice)
                   for negative, entry_id, reasons, notice in scored[:max(0, limit)]]
        return {
            "query": str(query),
            "filters": {"kind": kind, "pack": pack, "platform": platform, "status": status,
                        "category": category},
            "notices": notices,
            "total": len(scored),
            "results": results,
        }

    # -- selection (progressive disclosure) ---------------------------------

    def _read_asset(self, relative):
        """Text of an asset file below the toolkit root, never through a link."""
        if self.root is None:
            raise RegistryError("no toolkit root to read the asset from", "unreadable")
        problem = inventory.asset_path_problem(relative)
        if problem:
            raise RegistryError(problem, "invalid")
        current = self.root
        for part in relative.split("/"):
            current = current / part
            if current.is_symlink():
                raise RegistryError("the asset goes through a link and is not read",
                                    "unreadable")
        try:
            if not current.is_file() or current.stat().st_size > MAX_ASSET_BYTES:
                raise RegistryError("the asset is missing or too large", "unreadable")
            return current.read_text(encoding="utf-8")
        except (OSError, UnicodeDecodeError):
            raise RegistryError("the asset cannot be read as UTF-8 text", "unreadable") from None

    def _supporting_files(self, entry):
        """Relative paths of the files beside a skill's SKILL.md (names only)."""
        if entry["kind"] != "skill" or not entry.get("asset_path"):
            return []
        directory = self.root / entry["asset_path"].rsplit("/", 1)[0]
        found = []
        if directory.is_symlink() or not directory.is_dir():
            return found
        for path in sorted(directory.rglob("*")):
            if path.is_file() and not path.is_symlink() and path.name != "SKILL.md":
                found.append(path.relative_to(self.root).as_posix())
        return found

    def select(self, name):
        """The full detail of one capability chosen by name, alias or ID.

        Raises KeyError when nothing matches. An installed entry includes its
        instructions and the names of its supporting files; a planned entry
        reports its catalog metadata with instructions set to None.
        """
        resolution = self.resolve(name)
        if resolution is None:
            raise KeyError(name)
        entry = resolution.entry
        detail = self.summary(entry, notice=resolution.notice)
        detail.update({
            "matched_by": resolution.matched_by,
            "aliases": list(entry.get("aliases") or []),
            "categories": self.categories_of(entry["id"]),
            "evidence": dict(entry.get("evidence") or {}),
            "provenance": dict(entry.get("provenance") or {}),
            "asset_path": entry.get("asset_path"),
            "consolidates": sorted(s for s, c in self.consolidated.items()
                                   if c["into"] == entry["id"]),
        })
        if entry.get("asset_path") is None or not _is_installed(entry):
            detail.update({"available": False, "instructions": None, "supporting_files": [],
                           "message": "%s is %s in the catalog and has no implementation in "
                                      "this toolkit yet; only its catalog metadata is shown."
                                      % (entry["canonical_name"], entry["status"])})
            return detail
        detail.update({"available": True,
                       "instructions": self._read_asset(entry["asset_path"]),
                       "supporting_files": self._supporting_files(entry),
                       "message": None})
        return detail

    # -- wiring -------------------------------------------------------------

    def wiring(self, name, catalog=None):
        """The wiring of one agent or skill chosen by name, alias or ID.

        catalog is a Wiring; without it the catalog is loaded from the root.
        An alias or consolidated ID resolves to its canonical asset first and
        the notice says so. Raises KeyError when nothing matches or the match
        has no wiring record (a reference document, or a planned entry).
        """
        resolution = self.resolve(name)
        if resolution is None:
            raise KeyError(name)
        entry = resolution.entry
        asset = asset_name(entry) if _is_installed(entry) else None
        if catalog is None:
            if self.root is None:
                raise RegistryError("no toolkit root to read the wiring catalog from",
                                    "unreadable")
            catalog = Wiring.from_root(self.root)
        detail = {"id": entry["id"], "kind": entry["kind"], "name": asset,
                  "pack": entry["pack"], "notice": resolution.notice,
                  "matched_by": resolution.matched_by}
        if entry["kind"] == "skill" and asset in catalog.skills:
            detail.update(primary=catalog.primary(asset), routes=catalog.routes(asset))
            return detail
        if entry["kind"] == "agent" and asset in catalog.agents:
            detail.update(preloads=catalog.preloads(asset),
                          conditional=catalog.skills_of(asset, "conditional"),
                          downstream=catalog.downstream(asset),
                          acceptedInputs=catalog.accepted_inputs(asset),
                          outputKind=catalog.output_kind(asset))
            return detail
        raise KeyError(name)

    # -- benchmark ----------------------------------------------------------

    def benchmark(self, dataset, k=None):
        """Top-1 and top-k accuracy of search on a labeled dataset. An expected
        ID that is consolidated is matched by the entry that replaced it,
        because search lists only the replacement."""
        k = int(k or dataset.get("top_k") or 3)
        rows = []
        for item in dataset["prompts"]:
            filters = {key: item.get("filters", {}).get(key) for key in FILTER_KEYS}
            ranked = [r["id"] for r in self.search(item["prompt"], limit=k, **filters)["results"]]
            expected = list(item["expected"])
            expected += [self.consolidated[e]["into"] for e in item["expected"]
                         if e in self.consolidated and self.consolidated[e]["into"] not in expected]
            rank = next((i + 1 for i, entry_id in enumerate(ranked) if entry_id in expected), None)
            rows.append({"id": item["id"], "prompt": item["prompt"], "expected": expected,
                         "top": ranked, "rank": rank})
        total = len(rows) or 1
        top1 = sum(r["rank"] == 1 for r in rows) / total
        topk = sum(r["rank"] is not None for r in rows) / total
        threshold = float(dataset.get("threshold", 0.9))
        return {"prompts": len(rows), "k": k, "top1": round(top1, 4), "topk": round(topk, 4),
                "threshold": threshold, "passed": topk >= threshold, "rows": rows}


# The agent wiring catalog
#
# catalog/agent-wiring.v1.json holds the consumption routes of every canonical
# skill and, for every canonical agent, the record kinds it accepts as input
# (acceptedInputs), the role semantics of its result (outputKind) and its
# recommended downstream specialists.
# Names in it are canonical asset names (an agent's file stem, a skill's
# directory name); descriptions, aliases, packs and permissions stay in the
# inventory, the routing metadata and the pack manifests, so they are never
# repeated here. check_wiring() returns problems with these codes:
#
#     json        the file is not strict JSON
#     schema      a field is missing, unknown, of the wrong type or malformed
#     route       a canonical skill has no record or no primary route, a
#                 canonical agent has no record, or a skill, agent or route
#                 is recorded twice
#     reference   a route or recommendation names an unknown agent, skill,
#                 consumption mode or workflow entry point, or a name that is
#                 only an alias
#     boundary    a route or recommendation crosses an optional pack or the
#                 Android platform boundary

WIRING_PATH = "catalog/agent-wiring.v1.json"
WIRING_SCHEMA_PATH = "schemas/agent-wiring.v1.schema.json"
WIRING_KEYS = ("schema_version", "tool", "skills", "agents", "exceptions")
WIRING_SKILL_KEYS = ("skill", "primary", "secondary")
WIRING_AGENT_KEYS = ("agent", "acceptedInputs", "outputKind", "recommendedDownstream")
WIRING_EXCEPTION_KEYS = ("agent", "rule", "decision", "reason")
AGENT_ROUTE_KEYS = ("agent", "mode")
WORKFLOW_ROUTE_KEYS = ("workflow", "mode")
CONSUMPTION_MODES = ("preloaded", "conditional", "workflow")
AGENT_MODES = ("preloaded", "conditional")
# Invocation paths of the main session or the control plane that a workflow
# route may name: the existing project inspection workflow (the
# android-inspect-project skill and aat inspect), the main-session checkpoint
# workflow (checkpoints as git commits) and the main-session orchestration
# workflow (the orchestrate skill, aat orchestrate and aat vibe).
WORKFLOW_ENTRY_POINTS = ("main-session-checkpoint", "main-session-orchestration",
                         "project-inspection")
# Role semantics of an agent's result. They are not separate schemas.
OUTPUT_KINDS = ("architecture-decision", "build-diagnosis", "fix-proposal",
                "implementation-result", "migration-plan", "release-readiness",
                "review-findings", "security-verdict", "task-plan", "test-proposal",
                "test-strategy")
# Record kinds of scripts/contracts.py (HANDOFF_KINDS) that a coordinator may
# hand to an agent. Toolkit scripts do not import contracts.py, so this is a
# copy; scripts/test_contracts.py asserts that the two agree.
HANDOFF_CONTRACT_TYPES = ("workitem", "taskspec", "evidence", "policy", "clarification",
                          "vibe-plan", "requirements-traceability")
# Context limits of permanent preloads (docs/decisions/002). Preloaded content
# is the UTF-8 byte length of the complete SKILL.md files an agent preloads; a
# byte count is not a token count.
PRELOAD_COUNT_LIMIT = 4
PRELOAD_WARNING_BYTES = 24 * 1024
PRELOAD_ERROR_BYTES = 32 * 1024
# Rules an approved exception may lift, and where its decision record lives.
EXCEPTION_RULES = ("AAT-STRUCT-132", "AAT-STRUCT-133")
DECISIONS_PREFIX = "docs/decisions/"
CORE_PACK = "core-android"
ANDROID_PLATFORM = "android"
WIRING_NAME_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*", re.ASCII)
DECISION_RE = re.compile(r"docs/decisions/[0-9]{3}-[a-z0-9]+(?:-[a-z0-9]+)*\.md", re.ASCII)


def load_wiring(root):
    """The parsed wiring catalog of a toolkit root (RegistryError if it is
    missing, unreadable or not strict JSON)."""
    return _load_json(root, WIRING_PATH)


def canonical_assets(document):
    """{(kind, name): entry} of the inventory entries that own an installed
    agent or skill asset: their canonical name is the asset's name."""
    found = {}
    for entry in inventory.select(document) if isinstance(document, dict) else []:
        if entry.get("kind") not in ("agent", "skill") or not _is_installed(entry):
            continue
        name = asset_name(entry)
        if name is not None and entry.get("canonical_name") == name:
            found.setdefault((entry["kind"], name), entry)
    return found


def _alias_owners(document):
    """{(kind, name_key): canonical asset name} for every other name or alias
    of an installed entry, to explain a wiring name that is only an alias."""
    found = {}
    for entry in inventory.select(document) if isinstance(document, dict) else []:
        owner = asset_name(entry) if _is_installed(entry) else None
        if owner is None:
            continue
        for name in [entry.get("canonical_name")] + list(entry.get("aliases") or []):
            if isinstance(name, str) and name != owner:
                found.setdefault((entry.get("kind"), name_key(name)), owner)
    return found


def _route_shape(route, where):
    """Problems of one route object, or [] when its shape is valid."""
    if not isinstance(route, dict):
        return [Problem("schema", where, "a route must be an object")]
    keys = set(route)
    if keys not in (set(AGENT_ROUTE_KEYS), set(WORKFLOW_ROUTE_KEYS)):
        return [Problem("schema", where, "a route holds agent and mode, or workflow and mode")]
    if not all(isinstance(route[k], str) and route[k].strip() for k in route):
        return [Problem("schema", where, "route values must be nonblank strings")]
    return []


def _check_shape(wiring):
    """Schema problems of the wiring catalog, checked before any reference."""
    if not isinstance(wiring, dict):
        return [Problem("schema", "(root)", "the wiring catalog must be a JSON object")]
    found = [Problem("schema", "(root)", "missing field %r" % key)
             for key in WIRING_KEYS if key not in wiring]
    found += [Problem("schema", "(root)", "unknown field %r" % key)
              for key in sorted(set(wiring) - set(WIRING_KEYS))]
    if found:
        return found
    version = wiring["schema_version"]
    if isinstance(version, bool) or version != SCHEMA_VERSION:
        found.append(Problem("schema", "(root)", "schema_version must be %d" % SCHEMA_VERSION))
    if wiring["tool"] != TOOL:
        found.append(Problem("schema", "(root)", "tool must be %r" % TOOL))
    for key, fields in (("skills", WIRING_SKILL_KEYS), ("agents", WIRING_AGENT_KEYS),
                        ("exceptions", WIRING_EXCEPTION_KEYS)):
        records = wiring[key]
        if not isinstance(records, list) or (key != "exceptions" and not records):
            found.append(Problem("schema", key, "%s must be a %slist" % (
                key, "" if key == "exceptions" else "nonempty ")))
            continue
        for index, record in enumerate(records):
            where = "%s[%d]" % (key, index)
            if not isinstance(record, dict):
                found.append(Problem("schema", where, "a record must be an object"))
                continue
            found += [Problem("schema", where, "missing field %r" % f)
                      for f in fields if f not in record]
            found += [Problem("schema", where, "unknown field %r" % f)
                      for f in sorted(set(record) - set(fields))]
            if set(record) != set(fields):
                continue
            found += _record_shape(key, record, where)
    return found


def _record_shape(key, record, where):
    found = []
    name_field = {"skills": "skill", "agents": "agent", "exceptions": "agent"}[key]
    name = record[name_field]
    if not (isinstance(name, str) and WIRING_NAME_RE.fullmatch(name)):
        found.append(Problem("schema", where, "%s must be lowercase letters, digits and "
                                              "single hyphens" % name_field))
    if key == "skills":
        found += _route_shape(record["primary"], where + ".primary")
        if not isinstance(record["secondary"], list):
            found.append(Problem("schema", where + ".secondary", "secondary must be a list"))
        else:
            for index, route in enumerate(record["secondary"]):
                found += _route_shape(route, "%s.secondary[%d]" % (where, index))
    elif key == "agents":
        inputs = record["acceptedInputs"]
        if not (isinstance(inputs, list) and inputs
                and all(isinstance(i, str) and i in HANDOFF_CONTRACT_TYPES for i in inputs)):
            found.append(Problem("schema", where, "acceptedInputs must be a nonempty list of "
                                 "%s" % ", ".join(HANDOFF_CONTRACT_TYPES)))
        elif len(set(inputs)) != len(inputs):
            found.append(Problem("schema", where, "acceptedInputs names a contract type twice"))
        if record["outputKind"] not in OUTPUT_KINDS:
            found.append(Problem("schema", where, "outputKind must be one of %s"
                                 % ", ".join(OUTPUT_KINDS)))
        downstream = record["recommendedDownstream"]
        if not (isinstance(downstream, list) and all(
                isinstance(d, str) and WIRING_NAME_RE.fullmatch(d) for d in downstream)):
            found.append(Problem("schema", where, "recommendedDownstream must be a list of "
                                                  "agent names"))
        elif len(set(downstream)) != len(downstream):
            found.append(Problem("schema", where, "recommendedDownstream names an agent twice"))
    else:
        if record["rule"] not in EXCEPTION_RULES:
            found.append(Problem("schema", where, "an exception may lift only %s"
                                 % " or ".join(EXCEPTION_RULES)))
        if not (isinstance(record["decision"], str) and DECISION_RE.fullmatch(record["decision"])):
            found.append(Problem("schema", where, "decision must be a record under %s"
                                 % DECISIONS_PREFIX))
        if not (isinstance(record["reason"], str) and record["reason"].strip()):
            found.append(Problem("schema", where, "reason must be nonblank text"))
    return found


def check_wiring(wiring, document, routing=None, exists=None):
    """Every problem of the wiring catalog against the inventory document.

    document may be None when no valid capability inventory is available:
    the canonical names, missing routes and pack boundaries are then not
    judged, but the shape, duplicate records and consumers, route modes,
    workflow entry points, duplicate exceptions and decision records still
    are. routing, when given, supplies the platforms of each capability for
    the Android platform boundary; exists(relative), when given, tells
    whether a decision record named by an exception is a file.
    """
    found = _check_shape(wiring)
    if found:
        return found
    inventoried = document is not None
    assets = canonical_assets(document) if inventoried else {}
    aliases = _alias_owners(document) if inventoried else {}
    skills = {name for kind, name in assets if kind == "skill"}
    agents = {name for kind, name in assets if kind == "agent"}

    def pack_of(kind, name):
        entry = assets.get((kind, name))
        return entry.get("pack") if entry else None

    def unknown(kind, name, where, label=None):
        """True when name is not a canonical asset; without an inventory
        nothing is judged unknown."""
        if not inventoried or (kind, name) in assets:
            return False
        owner = aliases.get((kind, name_key(name)))
        text = "%s %r is not a canonical %s" % (label or kind, name, kind)
        if owner is not None:
            text += "; it is an alias or former name of %r, use the canonical name" % owner
        found.append(Problem("reference", where, text))
        return True

    seen_skills = {}
    for index, record in enumerate(wiring["skills"]):
        where = "skills[%d]" % index
        skill = record["skill"]
        if skill in seen_skills:
            found.append(Problem("route", where, "skill %r is also recorded at %s"
                                 % (skill, seen_skills[skill])))
            continue
        seen_skills[skill] = where
        known_skill = not unknown("skill", skill, where)
        consumers = {}
        routes = [("primary", record["primary"])] + [
            ("secondary[%d]" % i, r) for i, r in enumerate(record["secondary"])]
        for label, route in routes:
            at = "%s.%s" % (where, label)
            if "agent" in route:
                consumer = ("agent", route["agent"])
                if route["mode"] not in AGENT_MODES:
                    found.append(Problem("reference", at, "consumption mode %r is not one of "
                                         "%s for an agent route"
                                         % (route["mode"], ", ".join(AGENT_MODES))))
                if not unknown("agent", route["agent"], at) and known_skill and inventoried:
                    found += _route_boundary(skill, route["agent"], label == "primary",
                                             pack_of, at)
            else:
                consumer = ("workflow", route["workflow"])
                if route["mode"] != "workflow":
                    found.append(Problem("reference", at, "a workflow route has mode 'workflow', "
                                         "not %r" % route["mode"]))
                if route["workflow"] not in WORKFLOW_ENTRY_POINTS:
                    found.append(Problem("reference", at, "workflow entry point %r is not "
                                         "supported; use one of %s"
                                         % (route["workflow"], ", ".join(WORKFLOW_ENTRY_POINTS))))
                elif inventoried and pack_of("skill", skill) != CORE_PACK:
                    found.append(Problem("boundary", at, "a workflow route is core; the optional "
                                         "pack skill %r cannot have one" % skill))
            if consumer in consumers:
                found.append(Problem("route", at, "%s %r already consumes %r at %s; a skill "
                                     "has one route per consumer"
                                     % (consumer[0], consumer[1], skill, consumers[consumer])))
            consumers.setdefault(consumer, at)
    for name in sorted(skills - set(seen_skills)):
        found.append(Problem("route", "skills", "canonical skill %r has no primary "
                                                "consumption route" % name))

    seen_agents = {}
    for index, record in enumerate(wiring["agents"]):
        where = "agents[%d]" % index
        agent = record["agent"]
        if agent in seen_agents:
            found.append(Problem("route", where, "agent %r is also recorded at %s"
                                 % (agent, seen_agents[agent])))
            continue
        seen_agents[agent] = where
        known_agent = not unknown("agent", agent, where)
        for target in record["recommendedDownstream"]:
            if target == agent:
                found.append(Problem("reference", where, "agent %r recommends itself" % agent))
                continue
            if unknown("agent", target, where, "recommended downstream agent"):
                continue
            if inventoried and known_agent and pack_of("agent", agent) == CORE_PACK \
                    and pack_of("agent", target) != CORE_PACK:
                found.append(Problem("boundary", where, "core agent %r recommends %r of the "
                                     "optional pack %s" % (agent, target,
                                                           pack_of("agent", target))))
    for name in sorted(agents - set(seen_agents)):
        found.append(Problem("route", "agents", "canonical agent %r has no record" % name))

    seen_exceptions = set()
    for index, record in enumerate(wiring["exceptions"]):
        where = "exceptions[%d]" % index
        unknown("agent", record["agent"], where)
        if (record["agent"], record["rule"]) in seen_exceptions:
            found.append(Problem("schema", where, "%s already has an exception for %s"
                                 % (record["agent"], record["rule"])))
        seen_exceptions.add((record["agent"], record["rule"]))
        if exists is not None and not exists(record["decision"]):
            found.append(Problem("schema", where, "decision record %s does not exist"
                                 % record["decision"]))

    if inventoried and isinstance(routing, dict):
        found += _platform_boundary(wiring, assets, routing)
    return found


def _route_boundary(skill, agent, primary, pack_of, where):
    """Pack boundary of one agent route: a core agent never consumes a pack
    skill, a pack skill stays inside its pack, and a core skill's primary
    route never depends on an optional pack."""
    skill_pack, agent_pack = pack_of("skill", skill), pack_of("agent", agent)
    if skill_pack != CORE_PACK and agent_pack != skill_pack:
        return [Problem("boundary", where, "%s agent %r cannot consume %r of the optional "
                        "pack %s" % ("core" if agent_pack == CORE_PACK else "pack", agent,
                                     skill, skill_pack))]
    if skill_pack == CORE_PACK and agent_pack != CORE_PACK and primary:
        return [Problem("boundary", where, "the primary route of core skill %r needs the "
                        "optional pack %s; give it a core consumer" % (skill, agent_pack))]
    return []


def _platform_boundary(wiring, assets, routing):
    """Every wired agent and skill is an Android capability: the toolkit is
    Android only, so no route reaches a capability without the android
    platform."""
    pack_platforms = routing.get("pack_platforms") or {}
    overrides = routing.get("capability_platforms") or {}
    found = []

    def check(kind, name, where):
        entry = assets.get((kind, name))
        if entry is None:
            return
        platforms = overrides.get(entry["id"]) or pack_platforms.get(entry.get("pack")) or []
        if ANDROID_PLATFORM not in platforms:
            found.append(Problem("boundary", where, "%s %r is not an Android capability"
                                 % (kind, name)))

    for index, record in enumerate(wiring["skills"]):
        check("skill", record["skill"], "skills[%d]" % index)
        for route in [record["primary"]] + list(record["secondary"]):
            if "agent" in route:
                check("agent", route["agent"], "skills[%d]" % index)
    for index, record in enumerate(wiring["agents"]):
        check("agent", record["agent"], "agents[%d]" % index)
    return found


class Wiring:
    """Read access to a checked wiring catalog. Build it with from_root() or
    from the parsed catalog and inventory; it raises RegistryError when the
    catalog has a problem. Names are canonical asset names; Registry.wiring()
    resolves aliases first."""

    def __init__(self, wiring, document, routing=None, exists=None):
        problems = check_wiring(wiring, document, routing, exists)
        if problems:
            raise RegistryError("wiring catalog is invalid: %s: %s"
                                % (problems[0].where, problems[0].message))
        self.document = wiring
        self._skills = {r["skill"]: r for r in wiring["skills"]}
        self._agents = {r["agent"]: r for r in wiring["agents"]}
        self._exceptions = {(r["agent"], r["rule"]): r for r in wiring["exceptions"]}

    @classmethod
    def from_root(cls, root):
        root = Path(root)
        try:
            document = inventory.load(root / inventory.CATALOG_PATH)
        except inventory.InventoryError as exc:
            raise RegistryError(str(exc), exc.kind) from None
        def exists(relative):
            # A decision record ships with the catalog: the plugin root and
            # an installed copy both hold docs/decisions/ beside catalog/.
            target = root / relative
            return not target.is_symlink() and target.is_file()

        return cls(load_wiring(root), document, load_routing(root), exists)

    @property
    def skills(self):
        return sorted(self._skills)

    @property
    def agents(self):
        return sorted(self._agents)

    def primary(self, skill):
        """The primary route of a skill: {agent, mode} or {workflow, mode}."""
        return dict(self._skills[skill]["primary"])

    def routes(self, skill):
        """Every route of a skill, the primary first."""
        record = self._skills[skill]
        return [dict(record["primary"])] + [dict(r) for r in record["secondary"]]

    def skills_of(self, agent, mode=None):
        """Skills routed to an agent, in catalog order, optionally of one mode."""
        return [name for name, record in self._skills.items()
                for route in [record["primary"]] + record["secondary"]
                if route.get("agent") == agent and (mode is None or route["mode"] == mode)]

    def preloads(self, agent):
        """The permanent preloads of an agent: its skills: frontmatter."""
        return self.skills_of(agent, "preloaded")

    def downstream(self, agent):
        return list(self._agents[agent]["recommendedDownstream"])

    def accepted_inputs(self, agent):
        """The record kinds of scripts/contracts.py an agent accepts as input."""
        return list(self._agents[agent]["acceptedInputs"])

    def output_kind(self, agent):
        return self._agents[agent]["outputKind"]

    def exception(self, agent, rule):
        """The approved exception record of an agent for a rule, or None."""
        record = self._exceptions.get((agent, rule))
        return dict(record) if record else None


def preload_map(wiring):
    """{agent: [skill, ...]} of the preloaded routes of a wiring catalog whose
    shape is valid, in catalog order; used by the validator, which compares
    them with each agent's skills: frontmatter."""
    found = {}
    for record in wiring["skills"]:
        for route in [record["primary"]] + list(record["secondary"]):
            if route.get("mode") == "preloaded" and "agent" in route:
                found.setdefault(route["agent"], []).append(record["skill"])
    return found


def wiring_exceptions(wiring, problems=()):
    """{(agent, rule)} of the approved exceptions of a shape-valid catalog.
    An exception named by one of problems (from check_wiring), for example
    one whose decision record is missing or whose agent is unknown, is not
    approved and lifts nothing."""
    invalid = {p.where for p in problems if p.where.startswith("exceptions[")}
    return {(r["agent"], r["rule"]) for index, r in enumerate(wiring["exceptions"])
            if "exceptions[%d]" % index not in invalid}


def wiring_shape_problems(wiring):
    """The schema problems of a parsed wiring catalog, without references."""
    return _check_shape(wiring)


# Agent handoff sections
#
# Every canonical agent file ends its instructions with this section
# (docs/decisions/002, DEC-04):
#
#     ## Handoffs
#     ### Required inputs                     Contract types: `taskspec`, `evidence`
#     ### Expected outputs                    Output kind: `review-findings`
#     ### Recommended downstream specialists  Downstream: `test-engineer` (or none)
#     ### Escalation conditions               prose only
#     ### Execution authority                 Authority: `read-only`
#
# The five subsections appear once each, in this order. Four of them hold one
# declaration line, written at column 0 as "<label>: " followed by `none` or
# by backticked names separated by ", ". The declarations are a projection of
# the wiring catalog, which stays the only machine-readable graph: they are
# parsed to be compared with it, never read as routing by themselves.

HANDOFF_HEADING = "Handoffs"
HANDOFF_SUBSECTIONS = ("Required inputs", "Expected outputs",
                       "Recommended downstream specialists", "Escalation conditions",
                       "Execution authority")
# {subsection: (declaration label, catalog field or None, allows none, single value)}
HANDOFF_DECLARATIONS = {
    "Required inputs": ("Contract types", "acceptedInputs", False, False),
    "Expected outputs": ("Output kind", "outputKind", False, True),
    "Recommended downstream specialists": ("Downstream", "recommendedDownstream", True, False),
    "Execution authority": ("Authority", None, False, True),
}
# Every canonical agent reads and reports only. A recommendation never grants
# launch, write, network or integration authority (DEC-06).
HANDOFF_AUTHORITIES = ("read-only",)
_FENCE_RE = re.compile(r"^ {0,3}(`{3,}|~{3,})(.*)$")
_COMMENT_RE = re.compile(r"^ {0,3}<!--")
_HEADING_RE = re.compile(r"^ {0,3}(#{1,6})(?:[ \t]+(.*?))?[ \t]*$")
_CLOSING_HASHES_RE = re.compile(r"(?:^|[ \t]+)#+$")
_VALUE_LIST_RE = re.compile(r"`[^`\n]+`(?:, `[^`\n]+`)*")
_VALUE_RE = re.compile(r"`([^`\n]+)`")


# A parsed ## Handoffs section. declarations maps a declaration label to its
# list of values (empty for none) when the line is well formed; problems lists
# what is missing or malformed in the section.
Handoffs = namedtuple("Handoffs", "declarations problems")


def _hidden_lines(lines):
    """Indexes of the lines that are not Markdown text: the lines of fenced
    code blocks and of HTML comments, delimiters included. An unclosed fence
    or comment runs to the end. Headings and declarations are read only from
    the other lines, so a fenced or commented example is never one."""
    hidden, fence, comment = set(), None, False
    for index, line in enumerate(lines):
        if fence is not None:
            hidden.add(index)
            closing = _FENCE_RE.match(line)
            if closing and closing.group(1)[0] == fence[0] \
                    and len(closing.group(1)) >= len(fence) and not closing.group(2).strip():
                fence = None
            continue
        if comment:
            hidden.add(index)
            comment = "-->" not in line
            continue
        opened = _FENCE_RE.match(line)
        # A backtick fence's info string cannot hold a backtick (CommonMark).
        if opened and not (opened.group(1)[0] == "`" and "`" in opened.group(2)):
            fence = opened.group(1)
            hidden.add(index)
        elif _COMMENT_RE.match(line):
            hidden.add(index)
            comment = "-->" not in line[line.index("<!--") + 4:]
    return hidden


def _headings(lines, hidden):
    """[(line index, level, title)] of the ATX headings of Markdown lines,
    outside fenced code blocks and HTML comments."""
    found = []
    for index, line in enumerate(lines):
        match = None if index in hidden else _HEADING_RE.match(line)
        if match:
            title = _CLOSING_HASHES_RE.sub("", match.group(2) or "").strip()
            found.append((index, len(match.group(1)), title))
    return found


def parse_handoffs(body):
    """The ## Handoffs section of an agent file body (the text after its
    frontmatter), as Handoffs. Nothing here knows the catalog."""
    lines = body.splitlines()
    hidden = _hidden_lines(lines)
    headings = _headings(lines, hidden)
    sections = [h for h in headings if h[1] == 2 and h[2] == HANDOFF_HEADING]
    if not sections:
        return Handoffs({}, ["no '## %s' section" % HANDOFF_HEADING])
    problems = []
    if len(sections) > 1:
        problems.append("'## %s' appears %d times; keep one" % (HANDOFF_HEADING, len(sections)))
    start = sections[0][0]
    end = next((i for i, level, _ in headings if i > start and level <= 2), len(lines))
    subsections = [(i, title) for i, level, title in headings
                   if start < i < end and level == 3]
    titles = [title for _, title in subsections]
    for title in HANDOFF_SUBSECTIONS:
        if title not in titles:
            problems.append("subsection '### %s' is missing" % title)
        elif titles.count(title) > 1:
            problems.append("subsection '### %s' appears %d times" % (title, titles.count(title)))
    for title in titles:
        if title not in HANDOFF_SUBSECTIONS:
            problems.append("subsection '### %s' is not part of the standard section" % title)
    present = [t for t in dict.fromkeys(titles) if t in HANDOFF_SUBSECTIONS]
    if present != [t for t in HANDOFF_SUBSECTIONS if t in present]:
        problems.append("subsections are out of order; use %s"
                        % ", ".join("'%s'" % t for t in HANDOFF_SUBSECTIONS))
    declarations = {}
    bounds = [i for i, _ in subsections] + [end]
    owner = {}  # line index: the subsection title it belongs to
    for position, (index, title) in enumerate(subsections):
        owner.update((i, title) for i in range(index + 1, bounds[position + 1]))
    for index in range(start + 1, end):
        if index in hidden:
            continue
        for title, (label, _, _, _) in HANDOFF_DECLARATIONS.items():
            if lines[index].startswith(label + ":") and owner.get(index) != title:
                problems.append("'%s:' declaration line is outside '### %s'" % (label, title))
    for position, (index, title) in enumerate(subsections):
        if title not in HANDOFF_SUBSECTIONS or titles.count(title) > 1:
            continue
        content = [line for line in lines[index + 1:bounds[position + 1]] if line.strip()]
        if not content:
            problems.append("subsection '### %s' is empty" % title)
            continue
        if title not in HANDOFF_DECLARATIONS:
            continue
        label, _, allows_none, single = HANDOFF_DECLARATIONS[title]
        prefix = label + ":"
        found = [line for i, line in enumerate(lines[index + 1:bounds[position + 1]], index + 1)
                 if i not in hidden and line.startswith(prefix)]
        if not found:
            problems.append("subsection '### %s' has no '%s ' declaration line"
                            % (title, prefix))
            continue
        if len(found) > 1:
            problems.append("subsection '### %s' has %d '%s' declaration lines; keep one"
                            % (title, len(found), prefix))
            continue
        value = found[0][len(prefix):]
        if value.startswith(" ") and value[1:] == "none" and allows_none:
            declarations[label] = []
            continue
        value = value[1:] if value.startswith(" ") else None
        if value is None or not _VALUE_LIST_RE.fullmatch(value):
            problems.append("'%s' must be followed by %s separated by ', '%s"
                            % (prefix, "one backticked name" if single
                               else "backticked names", " or by none" if allows_none else ""))
            continue
        names = _VALUE_RE.findall(value)
        if single and len(names) != 1:
            problems.append("'%s' names %d values; it takes exactly one" % (prefix, len(names)))
        elif len(set(names)) != len(names):
            problems.append("'%s' names a value twice" % prefix)
        else:
            declarations[label] = names
    return Handoffs(declarations, problems)


def _shown(value):
    return repr(value) if WIRING_NAME_RE.fullmatch(value) else "a value that is not a name"


def check_handoffs(agent, declarations, record, agents):
    """Problems of the well-formed declarations of one agent's handoff
    section. agents is the set of canonical agent names, or None when it is
    not known, and then downstream names are not judged; record is the
    agent's catalog record, or None when the catalog cannot be compared.

    Codes: unsupported  a contract type, output kind, authority or
                        downstream specialist the toolkit does not support
           disagree     a supported declaration that differs from the catalog
    """
    supported = {"Contract types": HANDOFF_CONTRACT_TYPES, "Output kind": OUTPUT_KINDS,
                 "Downstream": None if agents is None else set(agents) - {agent},
                 "Authority": HANDOFF_AUTHORITIES}
    found = []
    for title, (label, field, _, _) in HANDOFF_DECLARATIONS.items():
        values = declarations.get(label)
        if values is None:
            continue
        if supported[label] is None:
            continue
        bad = [v for v in values if v not in supported[label]]
        if bad:
            what = {"Contract types": "a supported contract type (%s)"
                                      % ", ".join(HANDOFF_CONTRACT_TYPES),
                    "Output kind": "a supported output kind",
                    "Downstream": "a canonical agent other than %r" % agent,
                    "Authority": "a supported authority (%s)"
                                 % ", ".join(HANDOFF_AUTHORITIES)}[label]
            found.append(Problem("unsupported", title, "'%s:' names %s, which is not %s"
                                 % (label, ", ".join(_shown(v) for v in bad), what)))
            continue
        if record is None or field is None:
            continue
        expected = record[field] if isinstance(record[field], list) else [record[field]]
        if values != expected:
            found.append(Problem("disagree", title, "'%s:' declares %s; %s records %s for %r"
                                 % (label, ", ".join(values) or "none", WIRING_PATH,
                                    ", ".join(expected) or "none", agent)))
    return found


# Runtime capability binding
#
# A headless dispatch keeps three things apart (docs/decisions/002, DEC-11):
# the execution role (authority, tools, write rules), the canonical
# specialist whose agent guidance applies, and the selected skill context.
# CapabilityBinder resolves the last two against the capability inventory
# and the wiring catalog and reads their canonical files from the toolkit
# root, never from the project being changed. It grants nothing: the caller
# keeps the execution role's tools and paths. A capability that cannot be
# supplied is returned as a blocker with one of these codes:
#
#     absent        not in the inventory, not of the expected kind, or not
#                   implemented
#     unresolved    a name that is only an alias, an asset with no wiring
#                   record, or a skill not routed to the specialist
#     disabled      an asset of an optional pack that is not enabled
#     incompatible  a specialist whose output kind the execution role cannot
#                   produce
#     unreadable    the asset file cannot be read
#     budget        the guidance does not fit the context budget

BLOCKER_CODES = ("absent", "unresolved", "disabled", "incompatible", "unreadable", "budget")
MAX_SELECTED_SKILLS = 2
# The byte budget of the guidance supplied to one session: the specialist's
# agent instructions and its selected skills, without frontmatter. It equals
# the preloaded content error threshold of DEC-03.
GUIDANCE_BUDGET_BYTES = PRELOAD_ERROR_BYTES


def _body(text):
    """The Markdown body of an agent or skill file, without its frontmatter."""
    if text.startswith("---\n"):
        end = text.find("\n---", 4)
        if end != -1:
            rest = text[end + 4:]
            newline = rest.find("\n")
            return rest[newline + 1:] if newline != -1 else ""
    return text


def _blocker(kind, name, code, reason):
    return {"kind": kind, "name": str(name), "code": code, "reason": reason}


class CapabilityBinder:
    """Resolve and read the specialist and skill context of one dispatch.

    enabled_packs names the optional packs enabled in the project; an asset
    of any other pack is reported as disabled. Build it with from_root() or
    from a Registry with a root and a Wiring.
    """

    def __init__(self, reg, wiring, enabled_packs=()):
        if reg.root is None:
            raise RegistryError("the binder needs a registry with a toolkit root", "unreadable")
        self.registry = reg
        self.wiring = wiring
        self.enabled_packs = tuple(sorted(set(enabled_packs)))

    @classmethod
    def from_root(cls, root, enabled_packs=()):
        reg = Registry.from_root(root)
        return cls(reg, Wiring.from_root(root), enabled_packs)

    def _entry(self, kind, name):
        """(entry, blocker): the inventory entry of a canonical asset name."""
        if not isinstance(name, str) or not WIRING_NAME_RE.fullmatch(name):
            return None, _blocker(kind, name, "unresolved", "%r is not a canonical %s name"
                                  % (name, kind))
        resolution = self.registry.resolve(name)
        if resolution is None:
            return None, _blocker(kind, name, "absent", "%s %s is not in the capability "
                                  "inventory" % (kind, name))
        entry = resolution.entry
        if entry["kind"] != kind:
            return None, _blocker(kind, name, "absent", "%s is a %s, not a %s"
                                  % (name, entry["kind"], kind))
        if not _is_installed(entry):
            return None, _blocker(kind, name, "absent", "%s %s has no implementation"
                                  % (kind, name))
        canonical = asset_name(entry)
        if canonical != name:
            return None, _blocker(kind, name, "unresolved", "%s is an alias of %s; name the "
                                  "canonical %s" % (name, canonical, kind))
        known = self.wiring.agents if kind == "agent" else self.wiring.skills
        if name not in known:
            return None, _blocker(kind, name, "unresolved", "%s %s has no record in %s"
                                  % (kind, name, WIRING_PATH))
        if is_pack_asset(entry) and entry.get("pack") not in self.enabled_packs:
            return None, _blocker(kind, name, "disabled", "%s %s is in the optional pack %s, "
                                  "which is not enabled" % (kind, name, entry.get("pack")))
        return entry, None

    def _asset(self, kind, entry):
        """The digest and supplied text of one asset, or a blocker."""
        name = asset_name(entry)
        try:
            text = self.registry._read_asset(entry["asset_path"])
        except RegistryError as exc:
            return None, _blocker(kind, name, "unreadable", str(exc))
        body = _body(text)
        return {"kind": kind, "name": name, "id": entry["id"],
                "assetPath": entry["asset_path"],
                "sha256": hashlib.sha256(text.encode("utf-8")).hexdigest(),
                "bytes": len(body.encode("utf-8")), "text": body}, None

    def check(self, specialist, skills=(), output_kinds=None):
        """The blockers of a specialist and skill selection, without reading files."""
        blockers = []
        entry, problem = self._entry("agent", specialist)
        if problem:
            blockers.append(problem)
        elif output_kinds is not None and self.wiring.output_kind(specialist) not in output_kinds:
            blockers.append(_blocker("agent", specialist, "incompatible",
                                     "%s returns %s, which the execution role does not "
                                     "produce (%s)" % (specialist,
                                                       self.wiring.output_kind(specialist),
                                                       ", ".join(output_kinds))))
        for skill in skills:
            _, problem = self._entry("skill", skill)
            if problem:
                blockers.append(problem)
                continue
            consumers = [r.get("agent") for r in self.wiring.routes(skill)]
            if entry is not None and specialist not in consumers:
                blockers.append(_blocker("skill", skill, "unresolved",
                                         "skill %s is not routed to %s in %s"
                                         % (skill, specialist, WIRING_PATH)))
        return blockers

    def bind(self, specialist, skills=(), output_kinds=None):
        """Resolve and read one selection.

        Returns {"specialist", "skills", "outputKind", "blockers"}: the
        specialist and each skill as {"kind", "name", "id", "assetPath",
        "sha256", "bytes", "text"} (None or absent when blocked), the
        specialist's output kind, and the blockers. Budgeting the text is the
        caller's job.
        """
        skills = list(skills)
        blockers = self.check(specialist, skills, output_kinds)
        bound = {"specialist": None, "skills": [], "outputKind": None, "blockers": blockers}
        blocked = {(b["kind"], b["name"]) for b in blockers}
        if ("agent", specialist) not in blocked:
            entry, _ = self._entry("agent", specialist)
            asset, problem = self._asset("agent", entry)
            if problem:
                blockers.append(problem)
            bound["specialist"] = asset
            bound["outputKind"] = self.wiring.output_kind(specialist)
        for skill in skills:
            if ("skill", skill) in blocked:
                continue
            entry, _ = self._entry("skill", skill)
            asset, problem = self._asset("skill", entry)
            if problem:
                blockers.append(problem)
            else:
                bound["skills"].append(asset)
        return bound

    def select(self, suggestions, default, output_kinds=None):
        """Validate suggested capabilities into a selection for one execution role.

        suggestions are {"kind", "name"} rows, such as the registry search
        results Vibe Mode keeps. The first suggested agent that resolves and
        whose output kind the role produces becomes the specialist; otherwise
        default (the role's own specialist) applies and specialist is None.
        A suggested skill is selected only when it resolves and is routed to
        the effective specialist, up to MAX_SELECTED_SKILLS. Returns
        {"specialist", "skills", "rejected"}; rejected lists each suggestion
        that was not selected, with the reason.
        """
        chosen, picked, rejected = None, [], []
        for row in suggestions:
            if row.get("kind") != "agent":
                continue
            name = row.get("name")
            problems = self.check(name, (), output_kinds)
            if chosen is None and not problems:
                chosen = name
            elif name != chosen:
                rejected.append({"kind": "agent", "name": str(name), "reason":
                                 problems[0]["reason"] if problems
                                 else "another specialist was selected"})
        effective = chosen or default
        for row in suggestions:
            if row.get("kind") != "skill":
                continue
            name = row.get("name")
            problems = [b for b in self.check(effective, (name,)) if b["kind"] == "skill"]
            if problems:
                rejected.append({"kind": "skill", "name": str(name),
                                 "reason": problems[0]["reason"]})
            elif len(picked) >= MAX_SELECTED_SKILLS:
                rejected.append({"kind": "skill", "name": str(name), "reason":
                                 "at most %d skills are selected per dispatch"
                                 % MAX_SELECTED_SKILLS})
            elif name not in picked:
                picked.append(name)
        return {"specialist": chosen, "skills": picked, "rejected": rejected}


def project_enabled_packs(project_root):
    """The optional packs enabled in a project, or () when its pack state is
    missing or unusable (a pack is then treated as disabled)."""
    try:
        return tuple(packs.enabled_packs(packs.load_state(packs.state_path(project_root))))
    except (packs.PackError, OSError):
        return ()


# Plugin commands

def plugin_commands(root):
    """[{name, description, invocation}] of the plugin command files under
    ROOT/commands, from their frontmatter description only."""
    directory = Path(root) / COMMANDS_DIR
    found = []
    if directory.is_symlink() or not directory.is_dir():
        return found
    for path in sorted(directory.glob("*.md")):
        if path.is_symlink() or not path.is_file():
            continue
        description = ""
        lines = path.read_text(encoding="utf-8").splitlines()
        if lines[:1] == ["---"]:
            for line in lines[1:]:
                if line == "---":
                    break
                if line.startswith("description:"):
                    description = line.split(":", 1)[1].strip().strip("'\"")
        found.append({"name": path.stem, "description": description,
                      "invocation": "/%s:%s" % (PLUGIN_NAME, path.stem)})
    return found


# Rendering

def render_results(document):
    lines = []
    for notice in document.get("notices", []):
        lines.append("notice %s" % notice)
    results = document["results"]
    if not results:
        lines.append("no match")
    for rank, row in enumerate(results, start=1):
        state = "installed" if row["installed"] else row["status"]
        lines.append("%d. %s %s (%s, %s, %s) score %.2f"
                     % (rank, row["id"], row["canonical_name"], row["kind"], row["pack"],
                        state, row.get("score", 0.0)))
        lines.append("   %s" % row["summary"])
        if row.get("notice"):
            lines.append("   notice %s" % row["notice"])
        if row.get("reasons"):
            lines.append("   why %s" % "; ".join(row["reasons"]))
        if row.get("invocation"):
            lines.append("   use %s" % row["invocation"])
    lines.append("%d of %d match(es) shown" % (len(results), document["total"]))
    return lines


def render_listing(rows):
    lines = ["%s %s (%s, %s, %s) %s" % (row["id"], row["canonical_name"], row["kind"],
                                         row["pack"], "installed" if row["installed"]
                                         else row["status"], row["summary"]) for row in rows]
    lines.append("%d capability(ies)" % len(rows))
    return lines


def render_detail(detail):
    lines = ["%s %s (%s, %s, %s)" % (detail["id"], detail["canonical_name"], detail["kind"],
                                      detail["pack"], detail["status"])]
    if detail.get("notice"):
        lines.append("notice %s" % detail["notice"])
    lines.append("summary %s" % detail["summary"])
    if detail.get("invocation"):
        lines.append("use %s" % detail["invocation"])
    if not detail["available"]:
        lines.append(detail["message"])
        return lines
    for path in detail["supporting_files"]:
        lines.append("supporting file %s" % path)
    lines.append("")
    lines.append(detail["instructions"].rstrip("\n"))
    return lines


def render_benchmark(result):
    lines = ["prompts %d" % result["prompts"], "top-1 accuracy %.4f" % result["top1"],
             "top-%d accuracy %.4f" % (result["k"], result["topk"]),
             "threshold %.2f %s" % (result["threshold"],
                                    "passed" if result["passed"] else "failed")]
    for row in result["rows"]:
        lines.append("%s rank %s top %s" % (row["id"], row["rank"] or "-", " ".join(row["top"])))
    return lines


def _emit(fmt, tool, ok, document, lines):
    if fmt == "json":
        payload = dict(document)
        payload.update({"schemaVersion": 1, "tool": tool, "ok": ok})
        print(json.dumps(payload, indent=2, sort_keys=True, ensure_ascii=True))
    else:
        for line in lines:
            print(line)


def main(argv=None):
    parser = argparse.ArgumentParser(prog="registry", description="Capability registry.")
    parser.add_argument("--root", default=str(Path(_SCRIPTS_DIR).parent), metavar="PATH",
                        help="toolkit root (default: the toolkit holding this script)")
    parser.add_argument("--format", choices=FORMATS, default="text")
    commands = parser.add_subparsers(dest="command", required=True)
    commands.add_parser("benchmark", help="run the discovery benchmark")
    commands.add_parser("check", help="check the routing metadata and the benchmark")
    find = commands.add_parser("find", help="ranked search")
    find.add_argument("query", nargs="+")
    find.add_argument("--kind", choices=inventory.KINDS)
    find.add_argument("--pack", choices=inventory.PACKS)
    find.add_argument("--platform")
    find.add_argument("--limit", type=int, default=DEFAULT_LIMIT)
    show = commands.add_parser("show", help="load one capability")
    show.add_argument("name")
    args = parser.parse_args(argv)
    try:
        registry = Registry.from_root(args.root)
        if args.command == "benchmark":
            result = registry.benchmark(load_benchmark(args.root))
            _emit(args.format, "registry benchmark", result["passed"], result,
                  render_benchmark(result))
            return 0 if result["passed"] else 1
        if args.command == "check":
            document = inventory.load(Path(args.root) / inventory.CATALOG_PATH)
            problems = check_benchmark(load_benchmark(args.root), document)
            _emit(args.format, "registry check", not problems,
                  {"problems": [p._asdict() for p in problems]},
                  ["registry %s" % ("valid" if not problems else "invalid")]
                  + ["problem %s %s: %s" % p for p in problems])
            return 0 if not problems else 1
        if args.command == "find":
            result = registry.search(" ".join(args.query), kind=args.kind, pack=args.pack,
                                     platform=args.platform, limit=args.limit)
            _emit(args.format, "registry find", True, result, render_results(result))
            return 0
        detail = registry.select(args.name)
        _emit(args.format, "registry show", True, detail, render_detail(detail))
        return 0
    except KeyError:
        print("registry: no capability has that name, alias or ID", file=sys.stderr)
        return 1
    except (RegistryError, inventory.InventoryError) as exc:
        print("registry: %s" % exc, file=sys.stderr)
        return 2


if __name__ == "__main__":
    raise SystemExit(main())
