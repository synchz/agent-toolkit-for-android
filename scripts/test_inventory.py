#!/usr/bin/env python3
"""Tests for the capability inventory: scripts/inventory.py, the catalog in
catalog/capability-inventory.v1.json, its schema, `aat inventory` and the
validator rules AAT-STRUCT-100 to AAT-STRUCT-107.

Usage:
    python -m unittest scripts.test_inventory

Standard library only. No network and no Claude session.
"""

import contextlib
import copy
import io
import json
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import inventory  # noqa: E402
import validate_toolkit  # noqa: E402
from test_validate_toolkit import FixtureBase, scrubbed_git_environ  # noqa: E402

CATALOG = ROOT / inventory.CATALOG_PATH
SCHEMA = ROOT / "schemas" / "capability-inventory.v1.schema.json"
# Every agent and skill requirement ID, by the asset that implements it:
# owner ID -> (asset path, IDs consolidated into the owner). Written out here
# rather than read from the catalog, so the catalog is checked against it.
TRACEABILITY = {
    "AG-008": (".claude/agents/android-code-fixer.md", []),
    "AG-010": (".claude/agents/android-release-engineer.md", ["AG-007"]),
    "AG-013": (".claude/agents/android-architect.md", ["AG-006", "AG-030", "AG-034"]),
    "AG-014": (".claude/agents/android-build-resolver.md", ["AG-009", "AG-025", "AG-026"]),
    "AG-015": (".claude/agents/android-developer.md", ["AG-001", "AG-002", "AG-016", "AG-019"]),
    "AG-017": (".claude/agents/android-reviewer.md", ["AG-020", "AG-022", "AG-031"]),
    "AG-018": (".claude/agents/android-security-reviewer.md", ["AG-011", "AG-037", "AG-042"]),
    "AG-023": (".claude/agents/data-impl.md", ["AG-004", "AG-005", "AG-039", "AG-043"]),
    "AG-024": (".claude/agents/feature-planner.md", ["AG-040"]),
    "AG-036": (".claude/agents/mobile-performance-reviewer.md", []),
    "AG-041": (".claude/agents/room-migration-planner.md", []),
    "AG-045": (".claude/agents/test-engineer.md", ["AG-035"]),
    "AG-046": (".claude/agents/ui-impl.md", ["AG-003", "AG-021", "AG-033"]),
    "AG-047": (".claude/agents/ui-test-writer.md", []),
    "AG-048": (".claude/agents/unit-test-writer.md", ["AG-012", "AG-038"]),
    "AG-049": (".claude/agents/wiring-impl.md", []),
    "AG-052": ("packs/pack-specialist-devices/agents/device-form-factor-reviewer.md", []),
    "SK-003": (".claude/skills/adaptive/SKILL.md", ["SK-063"]),
    "SK-006": (".claude/skills/android-accessibility/SKILL.md", ["SK-001", "SK-002"]),
    "SK-008": (".claude/skills/android-background-work/SKILL.md", []),
    "SK-010": (".claude/skills/android-cli/SKILL.md", []),
    "SK-015": (".claude/skills/android-inspect-project/SKILL.md", []),
    "SK-021": (".claude/skills/android-select-architecture/SKILL.md",
               ["SK-007", "SK-027", "SK-032", "SK-140", "SK-141"]),
    "SK-022": (".claude/skills/android-ui-engineering/SKILL.md", ["SK-042", "SK-180"]),
    "SK-030": (".claude/skills/ci-cd-and-automation/SKILL.md", ["SK-031", "SK-070"]),
    "SK-033": (".claude/skills/code-review-and-quality/SKILL.md", ["SK-034", "SK-168"]),
    "SK-043": (".claude/skills/compose-ui-testing-patterns/SKILL.md", []),
    "SK-051": (".claude/skills/coroutines-patterns/SKILL.md", ["SK-044", "SK-050", "SK-097"]),
    "SK-056": (".claude/skills/debugging-and-error-recovery/SKILL.md", []),
    "SK-059": (".claude/skills/deprecation-and-migration/SKILL.md",
               ["SK-004", "SK-100", "SK-102", "SK-103", "SK-104", "SK-105", "SK-120", "SK-150"]),
    "SK-061": (".claude/skills/documentation-and-adrs/SKILL.md", ["SK-077", "SK-170"]),
    "SK-065": (".claude/skills/expect-actual/SKILL.md", ["SK-164"]),
    "SK-068": (".claude/skills/feature-vertical-slice/SKILL.md", ["SK-066", "SK-082"]),
    "SK-069": (".claude/skills/fundamentals/SKILL.md", ["SK-018", "SK-025"]),
    "SK-072": ("packs/pack-specialist-devices/skills/glance-canonical-layouts/SKILL.md",
               ["SK-071"]),
    "SK-073": (".claude/skills/gradle-build/SKILL.md", ["SK-074", "SK-106", "SK-107", "SK-179"]),
    "SK-076": (".claude/skills/gradle-troubleshooting/SKILL.md", ["SK-075", "SK-108"]),
    "SK-078": (".claude/skills/hilt-di/SKILL.md", ["SK-094"]),
    "SK-088": (".claude/skills/jetpack-compose/SKILL.md",
               ["SK-036", "SK-037", "SK-038", "SK-039", "SK-041"]),
    "SK-089": (".claude/skills/jetpack-compose-performance/SKILL.md", ["SK-040"]),
    "SK-095": (".claude/skills/kotlin-api-design/SKILL.md", ["SK-024", "SK-098"]),
    "SK-111": ("packs/pack-specialist-devices/skills/leanback-to-compose-tv-migration/SKILL.md",
               []),
    "SK-115": (".claude/skills/localization-patterns/SKILL.md", []),
    "SK-117": (".claude/skills/material3/SKILL.md", ["SK-116", "SK-118"]),
    "SK-121": (".claude/skills/ml-kit-genai-decision/SKILL.md",
               ["SK-113", "SK-114", "SK-122", "SK-123", "SK-124"]),
    "SK-129": (".claude/skills/mobile-memory/SKILL.md",
               ["SK-047", "SK-048", "SK-125", "SK-126", "SK-127", "SK-128"]),
    "SK-132": (".claude/skills/mobile-verification/SKILL.md", ["SK-155"]),
    "SK-133": (".claude/skills/modularization/SKILL.md", []),
    "SK-135": (".claude/skills/navigation/SKILL.md", ["SK-057", "SK-136", "SK-137", "SK-138"]),
    "SK-139": (".claude/skills/networking/SKILL.md", ["SK-080", "SK-159"]),
    "SK-142": (".claude/skills/observability-and-instrumentation/SKILL.md", ["SK-005"]),
    "SK-143": (".claude/skills/offline-first/SKILL.md", ["SK-145"]),
    "SK-144": (".claude/skills/orchestrate/SKILL.md",
               ["SK-046", "SK-058", "SK-081", "SK-110", "SK-166", "SK-169", "SK-182"]),
    "SK-146": (".claude/skills/performance-optimization/SKILL.md",
               ["SK-009", "SK-020", "SK-023"]),
    "SK-148": (".claude/skills/planning-and-task-breakdown/SKILL.md",
               ["SK-045", "SK-062", "SK-079", "SK-085", "SK-165", "SK-171", "SK-178"]),
    "SK-149": (".claude/skills/platform/SKILL.md",
               ["SK-014", "SK-026", "SK-028", "SK-060", "SK-064", "SK-083", "SK-084", "SK-119",
                "SK-154"]),
    "SK-153": ("packs/pack-specialist-devices/skills/projected-hardware/SKILL.md", []),
    "SK-160": (".claude/skills/room/SKILL.md", ["SK-011", "SK-055", "SK-161", "SK-172"]),
    "SK-162": (".claude/skills/security-and-hardening/SKILL.md",
               ["SK-016", "SK-017", "SK-019", "SK-052", "SK-053", "SK-054", "SK-130", "SK-147",
                "SK-158", "SK-183"]),
    "SK-167": (".claude/skills/shipping-and-launch/SKILL.md",
               ["SK-029", "SK-067", "SK-151", "SK-152", "SK-156", "SK-157"]),
    "SK-176": (".claude/skills/testing/SKILL.md",
               ["SK-012", "SK-013", "SK-131", "SK-175", "SK-177"]),
    "SK-181": (".claude/skills/ui-from-image/SKILL.md", []),
    "SK-184": (".claude/skills/viewmodel-stateflow/SKILL.md", ["SK-134"]),
    "SK-185": ("packs/pack-specialist-devices/skills/wear-compose-m3/SKILL.md", ["SK-186"]),
}
# The reference documents (docs/reference-docs/README.md) are read by the main
# session; they are not agents or skills and nothing is consolidated into them.
REFERENCE_DOCS = {
    "REF-001": "docs/reference-docs/mobile-compactor.md",
    "REF-002": "docs/reference-docs/mobile-pattern-extractor.md",
    "REF-003": "docs/reference-docs/mobile-verifier.md",
}
TRACEABILITY.update({entry_id: (path, []) for entry_id, path in REFERENCE_DOCS.items()})
# Owner -> path, and every ID -> the path of its owner's asset.
IMPLEMENTED = {}
for _owner, (_path, _members) in TRACEABILITY.items():
    for _entry_id in [_owner] + _members:
        IMPLEMENTED[_entry_id] = _path
ASSET_OWNERS = {path: owner for owner, (path, _) in TRACEABILITY.items()}
CONSOLIDATED = {member: owner for owner, (_, members) in TRACEABILITY.items()
                for member in members}
# (structural_valid, exercised_in_claude, verified_on_target), per docs/status.md.
# Every agent and skill ID was exercised in a Claude Code session in the
# validation campaign (docs/verification/validation-campaign.md); a
# consolidated ID through its canonical asset. The reference documents were
# not. No entry is verified on target: per-entry emulator and physical-device
# checks are still pending.
IMPLEMENTED_EVIDENCE = {entry_id: (True, not entry_id.startswith("REF-"), False)
                        for entry_id in IMPLEMENTED}
# The renamed owners keep their catalog names as aliases.
RENAMED = {"AG-008": "and-code-fixer", "AG-010": "and-release-engineer"}
# The Kotlin Multiplatform, Apple and backend capabilities were removed with
# their packs; AG-052 was added for the specialist devices pack.
REMOVED_IDS = {"AG-027", "AG-028", "AG-029", "AG-032", "AG-044", "AG-050", "AG-051",
               "SK-035", "SK-049", "SK-086", "SK-087", "SK-090", "SK-091", "SK-092",
               "SK-093", "SK-096", "SK-099", "SK-101", "SK-109", "SK-112", "SK-163",
               "SK-173", "SK-174"}
EXPECTED_IDS = [entry_id for entry_id in (["AG-%03d" % n for n in range(1, 53)]
                                          + ["SK-%03d" % n for n in range(1, 187)]
                                          + ["REF-%03d" % n for n in range(1, 4)])
                if entry_id not in REMOVED_IDS]



def make_planned(entry):
    """Turn an entry into a planned one with no asset, as REF-001 to REF-003
    were before their documents existed, for the rules about missing entries."""
    entry.update(status="missing", asset_path=None,
                 evidence={"structural_valid": False, "exercised_in_claude": False,
                           "verified_on_target": False})
    entry["provenance"]["origin"] = "planned"
    return entry


def real_document():
    return inventory.load(CATALOG)


def on_disk(root):
    return lambda relative: (Path(root) / relative).is_file()


def codes(problems):
    return {p.code for p in problems}


class RealCatalogCase(unittest.TestCase):
    def setUp(self):
        self.document = real_document()
        self.entries = self.document["capabilities"]

    def test_counts(self):
        summary = inventory.summarize(self.document)
        self.assertEqual(summary["total"], 218)
        self.assertEqual(summary["kind"], {"agent": 45, "skill": 170, "reference_doc": 3})
        self.assertEqual(summary["status"]["implemented"], 218)
        self.assertEqual(summary["status"]["missing"], 0)
        self.assertEqual(summary["evidence"], {"structural_valid": 218,
                                               "exercised_in_claude": 215,
                                               "verified_on_target": 0})
        self.assertEqual(sum(summary["pack"].values()), 218)
        self.assertEqual(summary["pack"], {"core-android": 211, "pack-specialist-devices": 7})

    def test_every_id_once_in_canonical_order(self):
        self.assertEqual([e["id"] for e in self.entries], EXPECTED_IDS)

    def test_kind_matches_the_id_prefix(self):
        for entry in self.entries:
            with self.subTest(entry["id"]):
                self.assertEqual(inventory.KIND_PREFIX[entry["kind"]],
                                 entry["id"].split("-")[0])

    def test_catalog_is_valid(self):
        self.assertEqual(inventory.check(self.document, on_disk(ROOT)), [])

    def test_no_duplicate_ids_or_alias_collisions(self):
        ids = [e["id"] for e in self.entries]
        self.assertEqual(len(ids), len(set(ids)))
        names = [n.casefold() for e in self.entries
                 for n in [e["canonical_name"]] + e["aliases"]]
        self.assertEqual(len(names), len(set(names)))

    def test_implemented_entries(self):
        implemented = {e["id"]: e for e in self.entries if e["status"] != "missing"}
        self.assertEqual(sorted(implemented), sorted(IMPLEMENTED))
        for entry_id, path in IMPLEMENTED.items():
            entry = implemented[entry_id]
            with self.subTest(entry_id):
                self.assertEqual(entry["status"], "implemented")
                self.assertEqual(entry["asset_path"], path)
                self.assertTrue((ROOT / path).is_file())
                evidence = entry["evidence"]
                self.assertEqual((evidence["structural_valid"], evidence["exercised_in_claude"],
                                  evidence["verified_on_target"]),
                                 IMPLEMENTED_EVIDENCE[entry_id])
                self.assertEqual(entry["provenance"], {"origin": "original",
                                                       "license": "Apache-2.0",
                                                       "notice_required": False})

    def test_implemented_names_match_their_assets(self):
        """The owner of an asset carries the asset's name; every other entry
        on that asset is consolidated into the owner."""
        by_id = {e["id"]: e for e in self.entries}
        for entry in self.entries:
            if entry["asset_path"] is None:
                continue
            with self.subTest(entry["id"]):
                path = Path(entry["asset_path"])
                name = path.parent.name if entry["kind"] == "skill" else path.stem
                owner = by_id[ASSET_OWNERS[entry["asset_path"]]]
                self.assertEqual(owner["canonical_name"], name)
                if entry["id"] != owner["id"]:
                    self.assertEqual(CONSOLIDATED[entry["id"]], owner["id"])
                    self.assertEqual(entry["kind"], owner["kind"])
                    self.assertEqual(entry["pack"], owner["pack"])

    def test_every_requirement_id_is_traced_to_an_implemented_asset(self):
        """Every remaining ID from AG-001 to AG-052 and SK-001 to SK-186 names a real
        asset file."""
        by_id = {e["id"]: e for e in self.entries}
        required = [entry_id for entry_id in EXPECTED_IDS if not entry_id.startswith("REF-")]
        self.assertEqual(sorted(set(required) - set(IMPLEMENTED)), [])
        for entry_id in required:
            with self.subTest(entry_id):
                entry = by_id[entry_id]
                self.assertEqual(entry["status"], "implemented")
                self.assertEqual(entry["asset_path"], IMPLEMENTED[entry_id])
                self.assertTrue((ROOT / entry["asset_path"]).is_file())

    def test_assets_name_every_capability_they_cover(self):
        """A consolidated name is findable in the text of its asset."""
        for entry in self.entries:
            if entry["asset_path"] is None:
                continue
            with self.subTest(entry["id"]):
                text = (ROOT / entry["asset_path"]).read_text(encoding="utf-8")
                names = [entry["canonical_name"]] + entry["aliases"]
                self.assertTrue(any(name in text for name in names), names)

    def test_pack_entries_live_in_their_pack(self):
        for entry in self.entries:
            if entry["asset_path"] is None:
                continue
            with self.subTest(entry["id"]):
                if entry["kind"] == "reference_doc":
                    self.assertTrue(entry["asset_path"].startswith("docs/reference-docs/"))
                elif entry["pack"] == "core-android":
                    self.assertTrue(entry["asset_path"].startswith(".claude/"))
                else:
                    self.assertTrue(entry["asset_path"].startswith(
                        "packs/%s/" % entry["pack"]))

    def test_renamed_owners_keep_their_old_names_as_aliases(self):
        by_id = {e["id"]: e for e in self.entries}
        for entry_id, old in RENAMED.items():
            with self.subTest(entry_id):
                self.assertEqual(by_id[entry_id]["aliases"], [old])

    def test_no_entry_is_missing(self):
        self.assertEqual([e["id"] for e in self.entries if e["id"] not in IMPLEMENTED], [])
        self.assertEqual([e["id"] for e in self.entries
                          if e["status"] == "missing" or e["asset_path"] is None], [])

    def test_reference_documents_are_implemented_structurally_only(self):
        """REF-001 to REF-003 point at their documents and claim no evidence
        above structural validity."""
        by_id = {e["id"]: e for e in self.entries}
        for entry_id, path in REFERENCE_DOCS.items():
            with self.subTest(entry_id):
                entry = by_id[entry_id]
                self.assertEqual(entry["kind"], "reference_doc")
                self.assertEqual(entry["status"], "implemented")
                self.assertEqual(entry["asset_path"], path)
                self.assertTrue((ROOT / path).is_file())
                self.assertEqual(entry["evidence"], {"structural_valid": True,
                                                     "exercised_in_claude": False,
                                                     "verified_on_target": False})
                self.assertEqual(entry["provenance"]["origin"], "original")

    def test_every_agent_and_skill_on_disk_is_in_the_catalog(self):
        paths = {e["asset_path"] for e in self.entries if e["asset_path"]}
        on_disk_assets = ({p.relative_to(ROOT).as_posix()
                           for p in (ROOT / ".claude" / "agents").glob("*.md")}
                          | {p.relative_to(ROOT).as_posix()
                             for p in (ROOT / ".claude" / "skills").glob("*/SKILL.md")}
                          | {p.relative_to(ROOT).as_posix()
                             for p in (ROOT / "packs").glob("*/agents/*.md")}
                          | {p.relative_to(ROOT).as_posix()
                             for p in (ROOT / "packs").glob("*/skills/*/SKILL.md")}
                          | {p.relative_to(ROOT).as_posix()
                             for p in (ROOT / "docs" / "reference-docs").glob("*.md")
                             if p.name != "README.md"})
        self.assertEqual(paths, on_disk_assets)

    def test_catalog_is_strict_json_and_stable(self):
        text = CATALOG.read_text(encoding="utf-8")
        self.assertTrue(text.endswith("}\n"))
        self.assertEqual(json.dumps(inventory.parse(text), indent=2, ensure_ascii=False) + "\n",
                         text)


class SchemaFileCase(unittest.TestCase):
    """The schema file and the constants of inventory.py say the same thing."""

    def setUp(self):
        self.schema = json.loads(SCHEMA.read_text(encoding="utf-8"))
        self.capability = self.schema["$defs"]["capability"]["properties"]

    def test_top_level(self):
        self.assertEqual(self.schema["$schema"], "https://json-schema.org/draft/2020-12/schema")
        self.assertIs(self.schema["additionalProperties"], False)
        self.assertEqual(tuple(self.schema["required"]), inventory.TOP_LEVEL_KEYS)
        self.assertEqual(self.schema["properties"]["schema_version"]["const"],
                         inventory.SCHEMA_VERSION)
        self.assertEqual(self.schema["properties"]["tool"]["const"], inventory.TOOL)

    def test_enums(self):
        self.assertEqual(tuple(self.schema["$defs"]["pack"]["enum"]), inventory.PACKS)
        self.assertEqual(tuple(self.capability["kind"]["enum"]), inventory.KINDS)
        self.assertEqual(tuple(self.capability["status"]["enum"]), inventory.STATUSES)
        provenance = self.capability["provenance"]
        self.assertEqual(tuple(provenance["properties"]["origin"]["enum"]), inventory.ORIGINS)

    def test_objects_are_closed_and_fields_match(self):
        definition = self.schema["$defs"]["capability"]
        self.assertIs(definition["additionalProperties"], False)
        self.assertEqual(tuple(definition["required"]), inventory.CAPABILITY_KEYS)
        self.assertEqual(sorted(definition["properties"]), sorted(inventory.CAPABILITY_KEYS))
        for name, keys in (("evidence", inventory.EVIDENCE_LEVELS),
                           ("provenance", inventory.PROVENANCE_KEYS)):
            with self.subTest(name):
                self.assertIs(self.capability[name]["additionalProperties"], False)
                self.assertEqual(tuple(self.capability[name]["required"]), keys)

    def test_id_pattern(self):
        self.assertEqual(self.capability["id"]["pattern"], "^(AG|SK|REF)-\\d{3}$")
        for good in ("AG-001", "SK-186", "REF-003"):
            self.assertTrue(inventory.ID_RE.fullmatch(good), good)
        for bad in ("AG-1", "XX-001", "ag-001", "SK-0001", "SK-001\n", "SK-\u0661\u0662\u0663"):
            self.assertFalse(inventory.ID_RE.fullmatch(bad), bad)

    def test_schema_validates_the_listing_in_the_docs(self):
        text = (ROOT / "docs" / "schemas.md").read_text(encoding="utf-8")
        self.assertIn("schemas/capability-inventory.v1.schema.json", text)
        self.assertIn("catalog/capability-inventory.v1.json", text)


class NegativeCase(unittest.TestCase):
    """Each broken document gives exactly the expected problem codes."""

    def setUp(self):
        self.document = real_document()

    def entry(self, entry_id):
        return next(e for e in self.document["capabilities"] if e["id"] == entry_id)

    def problems(self, exists=None):
        return inventory.check(self.document, exists or on_disk(ROOT))

    def assert_codes(self, expected, exists=None):
        found = self.problems(exists)
        self.assertEqual(codes(found), set(expected), found)
        return found

    def test_duplicate_id(self):
        clone = copy.deepcopy(self.entry("SK-002"))
        clone["canonical_name"] = "another-name"
        self.document["capabilities"].append(clone)
        found = self.assert_codes({"duplicate-id"})
        self.assertEqual([p.where for p in found], ["SK-002"])

    def test_alias_collision_with_another_name(self):
        self.entry("SK-001")["aliases"] = [self.entry("SK-002")["canonical_name"].upper()]
        found = self.assert_codes({"alias-collision"})
        self.assertEqual(found[0].where, "SK-001")

    def test_alias_collision_between_aliases(self):
        self.entry("SK-001")["aliases"] = ["shared-alias"]
        self.entry("AG-001")["aliases"] = ["Shared-Alias"]
        self.assertEqual([p.where for p in self.assert_codes({"alias-collision"})], ["SK-001"])

    def test_alias_repeating_its_own_name(self):
        entry = self.entry("SK-001")
        entry["aliases"] = [entry["canonical_name"]]
        self.assert_codes({"alias-collision"})

    def test_alias_repeating_another_alias_ignoring_case(self):
        self.entry("SK-001")["aliases"] = ["Foo", "foo"]
        found = self.assert_codes({"alias-collision"})
        self.assertEqual([p.where for p in found], ["SK-001"])
        self.assertIn("ignoring case", found[0].message)

    def test_duplicate_canonical_name(self):
        self.entry("SK-001")["canonical_name"] = self.entry("SK-002")["canonical_name"]
        self.assert_codes({"alias-collision"})

    def test_invalid_pack(self):
        self.entry("SK-001")["pack"] = "pack-windows"
        self.assert_codes({"invalid-pack"})

    def test_pack_not_declared_at_the_top_level(self):
        self.document["packs"].remove("pack-specialist-devices")
        found = self.assert_codes({"invalid-pack"})
        self.assertEqual(len(found), 7)  # the seven pack-specialist-devices entries

    def test_unknown_top_level_pack(self):
        self.document["packs"].append("pack-windows")
        self.assert_codes({"invalid-pack"})

    def test_missing_provenance(self):
        del self.entry("SK-001")["provenance"]
        self.assert_codes({"provenance"})

    def test_incomplete_provenance(self):
        for key, value in (("origin", "borrowed"), ("license", " "), ("license", None),
                           ("notice_required", "no")):
            with self.subTest(key=key, value=value):
                self.document = real_document()
                self.entry("SK-001")["provenance"][key] = value
                self.assert_codes({"provenance"})
        for key in inventory.PROVENANCE_KEYS:
            with self.subTest(missing=key):
                self.document = real_document()
                del self.entry("SK-001")["provenance"][key]
                self.assert_codes({"provenance"})
        self.document = real_document()
        self.entry("SK-001")["provenance"]["source"] = "x"
        self.assert_codes({"provenance"})

    def test_planned_origin_for_an_implemented_entry(self):
        self.entry("AG-013")["provenance"]["origin"] = "planned"
        self.assert_codes({"provenance"})

    def test_implemented_entry_without_asset_file(self):
        found = self.assert_codes({"missing-asset"},
                                  lambda p: p != IMPLEMENTED["SK-015"] and on_disk(ROOT)(p))
        self.assertEqual([p.where for p in found], ["SK-015"])

    def test_implemented_entry_with_null_asset_path(self):
        self.entry("SK-021")["asset_path"] = None
        self.assert_codes({"missing-asset"})

    def test_existence_is_skipped_without_a_callback(self):
        self.assertEqual(inventory.check(self.document, None), [])

    def test_unsafe_asset_path(self):
        for path in ("/etc/passwd", "../outside.md", ".claude/../x.md", "C:/x.md",
                     "a\\b.md", "", "a//b.md", "./a.md"):
            with self.subTest(path=path):
                self.document = real_document()
                self.entry("SK-015")["asset_path"] = path
                self.assert_codes({"schema"}, lambda p: True)

    def test_status_and_evidence_disagree(self):
        cases = [
            ("REF-001", "evidence", {"structural_valid": True, "exercised_in_claude": False,
                                     "verified_on_target": False}),
            ("REF-001", "asset_path", IMPLEMENTED["SK-015"]),
            ("REF-002", "evidence", {"structural_valid": False, "exercised_in_claude": False,
                                     "verified_on_target": False}),
            ("AG-013", "status", "verified"),
            ("AG-013", "evidence", {"structural_valid": False, "exercised_in_claude": True,
                                    "verified_on_target": False}),
            ("AG-013", "evidence", {"structural_valid": True, "exercised_in_claude": True,
                                    "verified_on_target": True}),
        ]
        for entry_id, key, value in cases:
            with self.subTest(entry_id=entry_id, key=key, value=value):
                self.document = real_document()
                if entry_id == "REF-001":
                    make_planned(self.entry(entry_id))
                self.entry(entry_id)[key] = value
                self.assert_codes({"evidence"})

    def test_schema_errors(self):
        mutations = {
            "root not an object": lambda d: d.clear() or d.update({"x": 1}),
            "unknown top-level field": lambda d: d.update(extra=1),
            "missing top-level field": lambda d: d.pop("generated_from"),
            "wrong version": lambda d: d.update(schema_version=2),
            "boolean version": lambda d: d.update(schema_version=True),
            "wrong tool": lambda d: d.update(tool="other"),
            "blank generated_from": lambda d: d.update(generated_from=" "),
            "packs not a list": lambda d: d.update(packs="core-android"),
            "duplicate pack": lambda d: d["packs"].append("core-android"),
            "empty capabilities": lambda d: d.update(capabilities=[]),
            "entry not an object": lambda d: d["capabilities"].append("SK-999"),
            "bad id": lambda d: d["capabilities"][0].update(id="AG-1"),
            "id not a string": lambda d: d["capabilities"][0].update(id=["AG-001"]),
            "name not a string": lambda d: d["capabilities"][0].update(canonical_name={}),
            "kind and prefix differ": lambda d: d["capabilities"][0].update(kind="skill"),
            "unknown kind": lambda d: d["capabilities"][0].update(kind="hook"),
            "blank name": lambda d: d["capabilities"][0].update(canonical_name=""),
            "aliases not a list": lambda d: d["capabilities"][0].update(aliases="x"),
            "blank alias": lambda d: d["capabilities"][0].update(aliases=[""]),
            "repeated alias": lambda d: d["capabilities"][0].update(aliases=["x", "x"]),
            "blank summary": lambda d: d["capabilities"][0].update(summary="  "),
            "unknown status": lambda d: d["capabilities"][0].update(status="done"),
            "evidence not an object": lambda d: d["capabilities"][0].update(evidence=[]),
            "evidence not boolean": lambda d: d["capabilities"][0]["evidence"].update(
                structural_valid=0),
            "evidence field missing": lambda d: d["capabilities"][0]["evidence"].pop(
                "verified_on_target"),
            "unknown entry field": lambda d: d["capabilities"][0].update(notes="x"),
            "missing entry field": lambda d: d["capabilities"][0].pop("summary"),
            "asset path not a string": lambda d: d["capabilities"][0].update(asset_path=3),
            "pack not a string": lambda d: d["capabilities"][0].update(pack=1),
        }
        for name, mutate in mutations.items():
            with self.subTest(name):
                self.document = real_document()
                mutate(self.document)
                found = self.problems()
                self.assertIn("schema", codes(found), found)

    def test_problems_are_deterministic(self):
        self.entry("SK-001")["pack"] = "pack-windows"
        self.entry("AG-002")["aliases"] = ["03-ui-development"]
        del self.entry("REF-001")["provenance"]
        first = self.problems()
        second = inventory.check(copy.deepcopy(self.document), on_disk(ROOT))
        self.assertEqual(first, second)
        self.assertEqual([p.where for p in first], ["AG-002", "SK-001", "REF-001"])


class ParseCase(unittest.TestCase):
    def test_strict_json(self):
        for text in ('{"a": 1, "a": 2}', '[NaN]', '{', ''):
            with self.subTest(text=text), self.assertRaises(inventory.InventoryError):
                inventory.parse(text)

    def test_load_missing_file(self):
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(inventory.InventoryError):
                inventory.load(Path(tmp) / "none.json")

    def test_summary_filters(self):
        document = real_document()
        summary = inventory.summarize(document, pack="pack-specialist-devices")
        self.assertEqual(summary["total"], 7)
        self.assertEqual(summary["pack"]["core-android"], 0)
        summary = inventory.summarize(document, status="implemented")
        self.assertEqual(summary["total"], 218)
        self.assertEqual(summary["kind"], {"agent": 45, "skill": 170, "reference_doc": 3})
        summary = inventory.summarize(document, pack="pack-specialist-devices",
                                      status="implemented")
        self.assertEqual(summary["total"], 7)
        summary = inventory.summarize(document, status="missing")
        self.assertEqual(summary["kind"], {"agent": 0, "skill": 0, "reference_doc": 0})
        self.assertEqual(list(summary["status"]), list(inventory.STATUSES))

    def test_validate_root(self):
        document, problems = inventory.validate_root(ROOT)
        self.assertEqual(problems, [])
        self.assertEqual(len(document["capabilities"]), 218)
        with tempfile.TemporaryDirectory() as tmp:
            with self.assertRaises(inventory.InventoryError):
                inventory.validate_root(tmp)


class BoundaryCase(unittest.TestCase):
    def test_inventory_is_a_toolkit_module_with_no_imports_outside_the_stdlib(self):
        self.assertEqual(boundaries.classify("inventory"), "toolkit")
        source = (SCRIPTS / "inventory.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("inventory", source), [])
        roots, dynamic = boundaries.imports_of(source)
        self.assertFalse(dynamic)
        self.assertTrue(roots <= boundaries.STDLIB, roots)
        self.assertNotIn("subprocess", roots)


class CliCase(unittest.TestCase):
    def run_aat(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def fixture_root(self, document=None, text=None):
        tmp = tempfile.TemporaryDirectory()
        self.addCleanup(tmp.cleanup)
        root = Path(tmp.name)
        if document is not None or text is not None:
            path = root / inventory.CATALOG_PATH
            path.parent.mkdir(parents=True)
            path.write_text(text if text is not None else json.dumps(document),
                            encoding="utf-8")
        return root

    def test_json_on_the_toolkit_root(self):
        code, out, err = self.run_aat("inventory", "--json")
        self.assertEqual((code, err), (0, ""))
        body = json.loads(out)
        self.assertEqual((body["schemaVersion"], body["tool"], body["ok"]),
                         (1, "aat inventory", True))
        self.assertEqual(body["problems"], [])
        self.assertEqual(body["summary"]["total"], 218)
        self.assertEqual(body["summary"]["kind"],
                         {"agent": 45, "skill": 170, "reference_doc": 3})
        self.assertEqual(body["filters"], {"pack": None, "status": None})
        self.assertEqual(len(body["capabilities"]), 218)
        self.assertEqual(body["catalog"], inventory.CATALOG_PATH)
        self.assertEqual(out, self.run_aat("inventory", "--format", "json")[1])
        self.assertEqual(out, self.run_aat("inventory", "--root", str(ROOT), "--json")[1])

    def test_filters(self):
        code, out, _ = self.run_aat("inventory", "--json", "--status", "implemented")
        body = json.loads(out)
        self.assertEqual(code, 0)
        self.assertEqual([c["id"] for c in body["capabilities"]],
                         [e for e in EXPECTED_IDS if e in IMPLEMENTED])
        self.assertEqual(body["filters"], {"pack": None, "status": "implemented"})
        code, out, _ = self.run_aat("inventory", "--json", "--pack",
                                    "pack-specialist-devices")
        body = json.loads(out)
        self.assertEqual((code, body["summary"]["total"]), (0, 7))
        self.assertTrue(all(c["pack"] == "pack-specialist-devices" for c in body["capabilities"]))

    def test_text(self):
        code, out, err = self.run_aat("inventory")
        self.assertEqual((code, err), (0, ""))
        lines = out.splitlines()
        self.assertEqual(lines[0], "inventory valid")
        self.assertIn("total 218", lines)
        self.assertIn("kind skill 170", lines)
        self.assertIn("status implemented 218", lines)
        self.assertIn("status missing 0", lines)
        self.assertIn("evidence verified_on_target 0", lines)

    def test_invalid_catalog_exits_1(self):
        document = real_document()
        document["capabilities"][1]["pack"] = "pack-windows"
        root = self.fixture_root(document)
        code, out, err = self.run_aat("inventory", "--root", str(root), "--json")
        body = json.loads(out)
        self.assertEqual((code, err, body["ok"]), (1, "", False))
        # The assets of the implemented entries are not in the fixture either.
        self.assertEqual({p["code"] for p in body["problems"]},
                         {"invalid-pack", "missing-asset"})
        self.assertIn({"code": "invalid-pack", "where": "AG-002",
                       "message": "pack 'pack-windows' is not a known pack"}, body["problems"])
        code, out, _ = self.run_aat("inventory", "--root", str(root))
        self.assertEqual(code, 1)
        self.assertIn("inventory invalid", out)

    def test_malformed_catalog_exits_1(self):
        root = self.fixture_root(text='{"schema_version": 1, "schema_version": 1}')
        code, out, _ = self.run_aat("inventory", "--root", str(root), "--json")
        self.assertEqual(code, 1)
        self.assertEqual([p["code"] for p in json.loads(out)["problems"]], ["json"])

    def test_missing_catalog_exits_2(self):
        root = self.fixture_root()
        code, out, err = self.run_aat("inventory", "--root", str(root), "--json")
        self.assertEqual((code, out), (2, ""))
        self.assertEqual(err, "aat: %s does not exist\n" % inventory.CATALOG_PATH)
        self.assertNotIn(str(root), err)

    def test_bad_filter_is_a_usage_error(self):
        for option in ("--pack", "--status"):
            with self.subTest(option), self.assertRaises(SystemExit) as raised, \
                    contextlib.redirect_stderr(io.StringIO()):
                aat.main(["inventory", option, "nope"])
            self.assertEqual(raised.exception.code, 2)


class ValidatorCase(FixtureBase):
    def diagnostics(self):
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture)
        return found

    def inventory_rules(self):
        return sorted({d["ruleId"] for d in self.diagnostics()
                       if d["path"] == inventory.CATALOG_PATH})

    def rewrite(self, mutate):
        path = self.fixture / inventory.CATALOG_PATH
        document = json.loads(path.read_text(encoding="utf-8"))
        mutate(document)
        path.write_text(json.dumps(document, indent=2) + "\n", encoding="utf-8")

    def test_real_catalog_passes(self):
        self.assertTrue((self.fixture / inventory.CATALOG_PATH).is_file())
        self.assertEqual(self.inventory_rules(), [])

    def test_absent_catalog_is_not_checked(self):
        (self.fixture / inventory.CATALOG_PATH).unlink()
        self.assertEqual(self.inventory_rules(), [])
        errors, _ = self.validate()
        self.assertEqual(errors, [])

    def test_rule_for_each_problem(self):
        def entry(document, entry_id):
            return next(e for e in document["capabilities"] if e["id"] == entry_id)

        cases = {
            "AAT-STRUCT-101": lambda d: d.update(extra=1),
            "AAT-STRUCT-102": lambda d: d["capabilities"].append(
                dict(entry(d, "SK-002"), canonical_name="another-name")),
            "AAT-STRUCT-103": lambda d: entry(d, "SK-001").update(aliases=["02-platform"]),
            "AAT-STRUCT-104": lambda d: entry(d, "SK-001").update(pack="pack-windows"),
            "AAT-STRUCT-105": lambda d: entry(d, "SK-001").pop("provenance"),
            "AAT-STRUCT-106": lambda d: entry(d, "SK-015").update(
                asset_path=".claude/skills/no-such-skill/SKILL.md"),
            "AAT-STRUCT-107": lambda d: entry(d, "REF-001")["evidence"].update(
                structural_valid=False),
        }
        for rule, mutate in cases.items():
            with self.subTest(rule):
                path = self.fixture / inventory.CATALOG_PATH
                original = path.read_text(encoding="utf-8")
                try:
                    self.rewrite(mutate)
                    self.assertEqual(self.inventory_rules(), [rule])
                finally:
                    path.write_text(original, encoding="utf-8")

    def test_case_only_repeated_alias_rule(self):
        self.rewrite(lambda d: next(e for e in d["capabilities"] if e["id"] == "SK-001")
                     .update(aliases=["Foo", "foo"]))
        self.assertEqual(self.inventory_rules(), ["AAT-STRUCT-103"])

    def test_malformed_json(self):
        self.write(inventory.CATALOG_PATH, "{")
        self.assertEqual(self.inventory_rules(), ["AAT-STRUCT-100"])
        self.write(inventory.CATALOG_PATH, '{"tool": 1, "tool": 2}')
        self.assertEqual(self.inventory_rules(), ["AAT-STRUCT-100"])

    def test_message_names_the_capability(self):
        self.rewrite(lambda d: d["capabilities"][3].update(pack="pack-windows"))
        found = [d for d in self.diagnostics() if d["ruleId"] == "AAT-STRUCT-104"]
        self.assertEqual(found, [{
            "ruleId": "AAT-STRUCT-104", "severity": "error", "source": "toolkit",
            "path": inventory.CATALOG_PATH,
            "message": "capability inventory: AG-004: pack 'pack-windows' is not a known pack"}])

    def test_isolated_mode_finds_the_inventory_module(self):
        # python -I leaves the script directory off sys.path; live_smoke runs it so.
        with tempfile.TemporaryDirectory() as elsewhere:
            done = subprocess.run(
                [sys.executable, "-I", str(self.fixture / "scripts" / "validate_toolkit.py"),
                 "--root=" + str(self.fixture)], cwd=elsewhere, capture_output=True,
                stdin=subprocess.DEVNULL, timeout=120, check=False)
        self.assertEqual(done.returncode, 0, done.stdout + done.stderr)

    def test_main_exit_codes(self):
        out = io.StringIO()
        with scrubbed_git_environ(), contextlib.redirect_stdout(out):
            self.assertEqual(validate_toolkit.main(["--root", str(self.fixture)]), 0)
        self.rewrite(lambda d: d["capabilities"][0].pop("provenance"))
        out = io.StringIO()
        with scrubbed_git_environ(), contextlib.redirect_stdout(out):
            code = validate_toolkit.main(["--root", str(self.fixture), "--format", "json"])
        self.assertEqual(code, 1)
        self.assertEqual([d["ruleId"] for d in json.loads(out.getvalue())["diagnostics"]
                          if d["severity"] == "error"], ["AAT-STRUCT-105"])


if __name__ == "__main__":
    unittest.main()
