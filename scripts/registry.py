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
