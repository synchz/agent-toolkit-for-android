#!/usr/bin/env python3
"""Tests for the capability registry: scripts/registry.py, the routing
metadata in catalog/discovery-routing.v1.json, the 40-prompt discovery
benchmark in catalog/discovery-benchmark.v1.json, the plugin command files
and the validator rules AAT-STRUCT-108 and AAT-STRUCT-110 to AAT-STRUCT-113.

Usage:
    python -m unittest scripts.test_registry

Standard library only. No network and no Claude session.
"""

import copy
import hashlib
import json
import os
import re
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import boundaries  # noqa: E402
import inventory  # noqa: E402
import registry  # noqa: E402
import validate_toolkit  # noqa: E402
from test_inventory import EXPECTED_IDS, REFERENCE_DOCS, make_planned  # noqa: E402
from test_validate_toolkit import FixtureBase, scrubbed_git_environ  # noqa: E402

CORE_COMMANDS = ("start", "doctor", "help", "find", "agents", "skills", "inspect")
UI_COMMANDS = ("ui", "ui-test", "visual-diff")
PLUGIN_COMMANDS = CORE_COMMANDS + UI_COMMANDS + ("vibe",)
# Read-only actions a command with actions may run; every other command runs itself.
PINNED_ACTIONS = {"vibe": ("vibe preview", "vibe status")}


def documents():
    return (inventory.load(ROOT / inventory.CATALOG_PATH), registry.load_routing(ROOT))


def build(document=None, routing=None, root=ROOT):
    real_document, real_routing = documents()
    return registry.Registry(real_document if document is None else document,
                             real_routing if routing is None else routing, root)


def ids(result):
    return [row["id"] for row in result["results"]]


def resolved(registry_, expected):
    """The expected IDs and the entries they were consolidated into: search
    lists only the entry that replaced a consolidated one."""
    return set(expected) | {registry_.consolidated[e]["into"] for e in expected
                            if e in registry_.consolidated}


class RoutingCase(unittest.TestCase):
    def setUp(self):
        self.document, self.routing = documents()

    def problems(self):
        return registry.check_routing(self.routing, self.document)

    def codes(self):
        return {p.code for p in self.problems()}

    def test_real_routing_is_valid(self):
        self.assertEqual(self.problems(), [])

    def test_dangling_references_are_rejected(self):
        for mutate in (lambda r: r["terms"].update({"SK-999": "x"}),
                       lambda r: r["categories"]["ui"]["members"].append("AG-999"),
                       lambda r: r["capability_platforms"].update({"SK-998": ["android"]}),
                       lambda r: r["pack_platforms"].update({"pack-unknown": ["x"]}),
                       lambda r: r["consolidations"].append(
                           {"from": "SK-001", "into": "SK-999", "reason": "x"})):
            with self.subTest():
                self.routing = documents()[1]
                mutate(self.routing)
                self.assertIn("dangling", self.codes())

    def test_consolidation_chain_and_self_reference_are_cycles(self):
        self.routing["consolidations"].append(
            {"from": "SK-027", "into": "SK-007", "reason": "chain"})
        self.assertIn("cycle", self.codes())
        self.routing = documents()[1]
        self.routing["consolidations"].append(
            {"from": "SK-032", "into": "SK-032", "reason": "self"})
        self.assertIn("cycle", self.codes())

    def test_implemented_entry_cannot_be_consolidated(self):
        self.routing["consolidations"].append(
            {"from": "SK-015", "into": "SK-021", "reason": "x"})
        self.assertIn("implemented", self.codes())

    def test_an_entry_sharing_its_owners_asset_may_be_consolidated(self):
        # SK-094 koin-patterns is implemented by the hilt-di asset (SK-078).
        entry = next(e for e in self.document["capabilities"] if e["id"] == "SK-094")
        self.assertEqual(entry["status"], "implemented")
        self.assertEqual(entry["asset_path"], ".claude/skills/hilt-di/SKILL.md")
        self.assertEqual(self.problems(), [])
        # Into an entry with another asset, it is refused.
        item = next(c for c in self.routing["consolidations"] if c["from"] == "SK-094")
        item["into"] = "SK-015"
        self.assertIn("implemented", self.codes())

    def test_a_shared_asset_needs_a_consolidation_into_its_owner(self):
        self.routing["consolidations"] = [c for c in self.routing["consolidations"]
                                          if c["from"] != "SK-094"]
        found = self.problems()
        self.assertEqual([(p.code, p.where) for p in found], [("asset", "SK-094")])

    def test_every_requirement_id_resolves_to_an_installed_asset(self):
        registry_ = build()
        for entry_id in EXPECTED_IDS:
            if not entry_id.startswith("REF-"):
                self.assert_resolves(registry_, entry_id)

    def assert_resolves(self, registry_, entry_id):
        with self.subTest(entry_id):
            entry = registry_.by_id[entry_id]
            resolution = registry_.resolve(entry["canonical_name"])
            self.assertTrue(registry.Registry.invocation(registry_, resolution.entry))
            self.assertEqual(resolution.entry["asset_path"], entry["asset_path"])

    def test_legacy_plugin_name_must_differ(self):
        self.routing["plugin"]["legacy_names"].append("Agent-Toolkit-For-Android")
        self.assertIn("collision", self.codes())

    def test_shape_problems(self):
        for mutate in (lambda r: r.pop("synonyms"),
                       lambda r: r.update(extra=1),
                       lambda r: r.update(schema_version=2),
                       lambda r: r.update(tool="other"),
                       lambda r: r["synonyms"].update({"x": "not a list"}),
                       lambda r: r["pack_platforms"].update({"core-android": []}),
                       lambda r: r["pack_platforms"].pop("pack-specialist-devices"),
                       lambda r: r["categories"].update({"Bad Name": {"terms": "", "members": []}}),
                       lambda r: r["consolidations"].append({"from": "SK-001"})):
            with self.subTest():
                self.routing = documents()[1]
                mutate(self.routing)
                self.assertIn("schema", self.codes())

    def test_registry_refuses_invalid_routing(self):
        self.routing["terms"]["SK-999"] = "x"
        with self.assertRaises(registry.RegistryError):
            registry.Registry(self.document, self.routing, ROOT)

    def test_every_declared_pack_has_platforms(self):
        self.assertEqual(set(self.routing["pack_platforms"]), set(self.document["packs"]))


class SearchCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.registry = build()

    def search(self, query, **kwargs):
        return self.registry.search(query, **kwargs)

    def test_screenshot_routes_to_the_image_to_ui_capability(self):
        # A01: "make this screenshot interactive".
        result = self.search("make this screenshot interactive")
        self.assertEqual(ids(result)[0], "SK-181")
        self.assertTrue(any("screenshot" in reason for reason in result["results"][0]["reasons"]))

    def test_visual_queries_reach_visual_capabilities(self):
        visual = set(build().categories["visual"][1])
        for query in ("ui diff of two renders", "compose preview against a mockup",
                      "visual diff of the login screen", "recreate this UI from a png"):
            with self.subTest(query=query):
                self.assertTrue(set(ids(self.search(query, limit=3))) & visual, query)

    def test_synonyms_expand_the_query(self):
        result = self.search("inject dependencies with dagger")
        self.assertEqual(ids(result)[0], "SK-078")
        self.assertTrue(any("synonym of 'dagger'" in r for r in result["results"][0]["reasons"]))
        self.assertIn(self.registry.consolidated["SK-156"]["into"],
                      ids(self.search("obfuscate my release apk", limit=3)))
        self.assertIn(self.registry.consolidated["SK-023"]["into"],
                      ids(self.search("the app hangs", limit=3)))

    def test_domain_routing(self):
        cases = {
            "crash on startup": {"AG-008", "SK-056"},
            "memory leak": {"AG-036", "SK-020", "SK-146"},
            "room database schema change": {"AG-041", "SK-161", "SK-160"},
            "hilt": {"SK-078"},
            "kotlin multiplatform shared code": {"SK-141", "SK-164", "SK-065"},
            "workmanager periodic job": {"SK-008"},
            "harden app security": {"SK-162", "SK-130", "AG-042"},
            "gradle build fails": {"AG-026", "SK-076", "AG-014"},
            "github actions ci": {"SK-030", "SK-031"},
            "play store release checklist": {"SK-167", "AG-010", "SK-152"},
            "compose recomposition performance": {"SK-089", "SK-040", "AG-022"},
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertTrue(set(ids(self.search(query, limit=3)))
                                & resolved(self.registry, expected), query)

    def test_held_out_paraphrases(self):
        # Prompts written after the routing metadata and not in the benchmark.
        held_out = [
            ("convert a design screenshot to jetpack compose code", {"SK-181"}),
            ("app is laggy when scrolling a list", {"SK-089", "SK-040", "AG-036"}),
            ("ktor http client", {"SK-139"}),
            ("paging library load more items", {"SK-145"}),
            ("home screen widget with glance", {"SK-072", "SK-071"}),
            ("take a photo with the camera", {"SK-028"}),
            ("translate strings into spanish", {"SK-115"}),
            ("run a small language model on the phone", {"SK-113"}),
            ("android tv app leanback", {"SK-111"}),
            ("encrypt sensitive user data", {"SK-130"}),
            ("navigate between screens in compose", {"SK-137"}),
            ("animations and transitions in compose", {"SK-036"}),
            ("analytics events tracking", {"SK-005"}),
            ("feature flags rollout", {"SK-067"}),
            ("main thread blocked", {"SK-023"}),
            ("what does this project contain", {"SK-015"}),
        ]
        hits = sum(bool(set(ids(self.search(q, limit=3))) & resolved(self.registry, e))
                   for q, e in held_out)
        self.assertGreaterEqual(hits / len(held_out), 0.85)

    def test_filters(self):
        for kwargs, check in (
                ({"kind": "agent"}, lambda r: r["kind"] == "agent"),
                ({"pack": "pack-specialist-devices"},
                 lambda r: r["pack"] == "pack-specialist-devices"),
                ({"platform": "wear"}, lambda r: "wear" in r["platforms"]),
                ({"status": "implemented"}, lambda r: r["status"] == "implemented"),
                ({"category": "testing"}, lambda r: r["id"] in self.registry.categories[
                    "testing"][1])):
            with self.subTest(kwargs=kwargs):
                result = self.search("review test architecture screen", **kwargs)
                self.assertTrue(result["results"])
                self.assertTrue(all(check(row) for row in result["results"]))

    def test_installed_and_planned_status_aliases(self):
        installed = {"status": "implemented", "asset_path": ".claude/skills/x/SKILL.md"}
        for entry, expected in ((installed, "installed"),
                                ({"status": "missing", "asset_path": None}, "planned"),
                                ({"status": "blocked", "asset_path": None}, "planned"),
                                ({"status": "implemented", "asset_path": None}, "planned")):
            with self.subTest(entry=entry):
                self.assertTrue(registry._status_matches(entry, expected))
                other = "planned" if expected == "installed" else "installed"
                self.assertFalse(registry._status_matches(entry, other))
        self.assertTrue(registry._status_matches(installed, "implemented"))
        self.assertFalse(registry._status_matches(installed, "missing"))
        rows = self.registry.browse(status="installed")
        self.assertTrue(rows and all(r["installed"] for r in rows))
        document, _ = documents()
        make_planned(next(e for e in document["capabilities"] if e["id"] == "REF-001"))
        planned = build(document)
        self.assertEqual([r["id"] for r in planned.browse(status="planned")], ["REF-001"])
        self.assertNotIn("REF-001", [r["id"] for r in planned.browse(status="installed")])

    def test_deterministic_and_tie_broken_by_id(self):
        first = self.search("compose ui", limit=50)
        self.assertEqual(first, build().search("compose ui", limit=50))
        rows = first["results"]
        for a, b in zip(rows, rows[1:]):
            self.assertTrue((-a["score"], a["id"]) <= (-b["score"], b["id"]))

    def test_limit_and_total(self):
        result = self.search("compose", limit=2)
        self.assertEqual(len(result["results"]), 2)
        self.assertGreater(result["total"], 2)
        self.assertEqual(self.search("compose", limit=0)["results"], [])

    def test_no_match_and_stopwords_only(self):
        self.assertEqual(self.search("zzqx")["results"], [])
        self.assertEqual(self.search("how do I")["results"], [])

    def test_consolidated_entries_are_not_listed_separately(self):
        self.assertNotIn("SK-007", ids(self.search("android architecture layers", limit=50)))
        self.assertNotIn("SK-007", [r["id"] for r in self.registry.browse()])

    def test_summaries_are_short_routing_rows(self):
        row = self.search("hilt")["results"][0]
        self.assertEqual(set(row), {"id", "canonical_name", "kind", "pack", "status",
                                    "installed", "summary", "platforms", "invocation",
                                    "notice", "score", "reasons"})

    def test_installed_entries_carry_an_invocation(self):
        rows = {r["id"]: r for r in self.registry.browse()}
        self.assertEqual(rows["SK-021"]["invocation"],
                         "/agent-toolkit-for-android:android-select-architecture")
        self.assertIn("agent-toolkit-for-android:android-architect", rows["AG-013"]["invocation"])
        self.assertEqual(rows["SK-181"]["invocation"],
                         "/agent-toolkit-for-android:ui-from-image")
        self.assertTrue(rows["SK-181"]["installed"])
        self.assertIn("agent-toolkit-for-android:test-engineer", rows["AG-045"]["invocation"])
        # A reference document is read by the main session; it has no plugin
        # invocation even though its document is present.
        self.assertIsNone(rows["REF-001"]["invocation"])
        self.assertTrue(rows["REF-001"]["installed"])
        self.assertEqual(rows["SK-076"]["invocation"],
                         "/agent-toolkit-for-android:gradle-troubleshooting")
        self.assertIn("agent-toolkit-for-android:android-build-resolver",
                      rows["AG-014"]["invocation"])

    def test_pack_entries_are_invoked_after_enabling_the_pack(self):
        rows = {r["id"]: r for r in self.registry.browse()}
        self.assertEqual(rows["SK-185"]["invocation"],
                         "aat packs enable pack-specialist-devices --root <project>, "
                         "then /wear-compose-m3")
        self.assertEqual(rows["AG-052"]["invocation"],
                         "aat packs enable pack-specialist-devices --root <project>, then ask "
                         "for the device-form-factor-reviewer agent")
        self.assertNotIn("agent-toolkit-for-android:", rows["AG-052"]["invocation"])


class AliasCase(unittest.TestCase):
    """A12: aliases and renamed or consolidated capabilities."""

    @classmethod
    def setUpClass(cls):
        cls.registry = build()

    def test_legacy_skill_alias_resolves_with_a_notice(self):
        resolution = self.registry.resolve("android-inspector")
        self.assertEqual(resolution.entry["id"], "SK-015")
        self.assertEqual(resolution.matched_by, "alias")
        self.assertIn("canonical name is 'android-inspect-project'", resolution.notice)

    def test_consolidated_name_resolves_to_its_replacement(self):
        resolution = self.registry.resolve("android-architecture")
        self.assertEqual(resolution.entry["id"], "SK-021")
        self.assertEqual(resolution.matched_by, "consolidation")
        self.assertIn("'android-select-architecture'", resolution.notice)
        self.assertIn("SK-007", resolution.notice)

    def test_legacy_plugin_prefix_resolves_with_a_notice(self):
        resolution = self.registry.resolve("/android-agent-toolkit:android-select-architecture")
        self.assertEqual(resolution.entry["id"], "SK-021")
        self.assertIn("'agent-toolkit-for-android'", resolution.notice)
        current = self.registry.resolve("/agent-toolkit-for-android:android-select-architecture")
        self.assertEqual((current.entry["id"], current.notice), ("SK-021", None))

    def test_search_for_the_legacy_plugin_name_gives_a_notice(self):
        result = self.registry.search("android-agent-toolkit")
        self.assertEqual(len(result["notices"]), 1)
        self.assertIn("now 'agent-toolkit-for-android'", result["notices"][0])

    def test_search_for_an_alias_ranks_the_canonical_entry_first(self):
        for query, expected in (("android-inspector", "SK-015"),
                                ("Android Architecture", "SK-021"),
                                ("OpenSpec SDD Planner", "AG-024"),
                                ("and-code-fixer", "AG-008"),
                                ("gradle-resolver", "AG-014")):
            with self.subTest(query=query):
                row = self.registry.search(query)["results"][0]
                self.assertEqual(row["id"], expected)
                self.assertIn(self.registry.by_id[expected]["canonical_name"], row["notice"])

    def test_names_ids_and_case(self):
        self.assertEqual(self.registry.resolve("SK-015").entry["id"], "SK-015")
        self.assertEqual(self.registry.resolve("sk-015").matched_by, "id")
        self.assertEqual(self.registry.resolve("ANDROID_ARCHITECT").entry["id"], "AG-013")
        self.assertIsNone(self.registry.resolve("android-architect").notice)
        self.assertIsNone(self.registry.resolve("no-such-capability"))
        self.assertIsNone(self.registry.resolve("   "))

    def test_catalog_aliases_resolve_to_their_owner(self):
        for entry in self.registry.entries:
            for alias in entry["aliases"]:
                with self.subTest(alias=alias):
                    resolution = self.registry.resolve(alias)
                    target = self.registry.consolidated.get(entry["id"], {}).get("into",
                                                                                 entry["id"])
                    self.assertEqual(resolution.entry["id"], target)
                    self.assertTrue(resolution.notice)


class ProgressiveDisclosureCase(unittest.TestCase):
    def setUp(self):
        self.registry = build()

    def test_discovery_reads_no_asset(self):
        refuse = mock.patch.object(registry.Registry, "_read_asset",
                                   side_effect=AssertionError("asset read"))
        files = mock.patch.object(registry.Registry, "_supporting_files",
                                  side_effect=AssertionError("supporting files listed"))
        with refuse, files:
            self.registry.search("architecture")
            self.registry.search("android-inspector")
            self.registry.browse(kind="skill")
            self.registry.resolve("android-architect")
            self.registry.benchmark(registry.load_benchmark(ROOT))

    def test_summaries_hold_no_instructions(self):
        for row in self.registry.search("architecture", limit=50)["results"]:
            self.assertNotIn("instructions", row)
            self.assertNotIn("supporting_files", row)

    def test_select_loads_an_installed_skill(self):
        detail = self.registry.select("android-inspector")
        self.assertTrue(detail["available"])
        self.assertEqual(detail["id"], "SK-015")
        self.assertIn("name: android-inspect-project", detail["instructions"])
        self.assertEqual(detail["supporting_files"],
                         [".claude/skills/android-inspect-project/references/profile-fields.md"])
        self.assertIn("alias", detail["notice"])

    def test_select_loads_an_installed_agent(self):
        detail = self.registry.select("AG-013")
        self.assertTrue(detail["available"])
        self.assertTrue(detail["instructions"].startswith("---\nname: android-architect"))
        self.assertEqual(detail["supporting_files"], [])

    def test_select_loads_each_reference_document(self):
        for entry_id, path in REFERENCE_DOCS.items():
            for name in (entry_id, self.registry.by_id[entry_id]["canonical_name"]):
                with self.subTest(name):
                    detail = self.registry.select(name)
                    self.assertEqual(detail["id"], entry_id)
                    self.assertTrue(detail["available"])
                    self.assertEqual(detail["asset_path"], path)
                    self.assertEqual(detail["instructions"],
                                     (ROOT / path).read_text(encoding="utf-8"))
                    self.assertTrue(detail["instructions"].startswith(
                        "# " + detail["canonical_name"] + "\n"))
                    self.assertEqual(detail["supporting_files"], [])
                    self.assertIsNone(detail["message"])

    def test_select_reports_a_planned_capability_from_the_catalog(self):
        document, _ = documents()
        make_planned(next(e for e in document["capabilities"] if e["id"] == "REF-001"))
        detail = build(document).select("mobile-compactor")
        self.assertFalse(detail["available"])
        self.assertIsNone(detail["instructions"])
        self.assertIsNone(detail["asset_path"])
        self.assertIn("no implementation", detail["message"])
        self.assertEqual(detail["evidence"], {"structural_valid": False,
                                              "exercised_in_claude": False,
                                              "verified_on_target": False})

    def test_select_of_a_consolidated_name_loads_the_replacement(self):
        detail = self.registry.select("android-architecture")
        self.assertEqual((detail["id"], detail["matched_by"]), ("SK-021", "consolidation"))
        self.assertEqual(detail["consolidates"],
                         ["SK-007", "SK-027", "SK-032", "SK-140", "SK-141"])
        self.assertTrue(detail["available"])

    def test_select_unknown_raises(self):
        with self.assertRaises(KeyError):
            self.registry.select("no-such-capability")

    def test_asset_through_a_link_is_not_read(self):
        with mock.patch.object(Path, "is_symlink", return_value=True):
            with self.assertRaises(registry.RegistryError):
                self.registry._read_asset(".claude/agents/android-architect.md")
        with self.assertRaises(registry.RegistryError):
            self.registry._read_asset("../outside.md")
        with self.assertRaises(registry.RegistryError):
            build(root=None)._read_asset(".claude/agents/android-architect.md")


class BenchmarkCase(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        cls.document, cls.routing = documents()
        cls.dataset = registry.load_benchmark(ROOT)
        cls.registry = build()

    def test_dataset_is_valid_and_has_sixty_two_prompts(self):
        self.assertEqual(registry.check_benchmark(self.dataset, self.document), [])
        self.assertEqual(len(self.dataset["prompts"]), 62)
        self.assertEqual(self.dataset["top_k"], 3)
        self.assertEqual(self.dataset["threshold"], 0.9)
        scenarios = {p.get("scenario") for p in self.dataset["prompts"]}
        self.assertLessEqual({"A01", "A12"}, scenarios)
        topics = {p["topic"] for p in self.dataset["prompts"]}
        for topic in ("visual", "alias", "architecture", "compose", "persistence",
                      "networking", "testing", "build", "kmp", "security", "release",
                      "performance", "accessibility", "ui"):
            self.assertIn(topic, topics)

    def test_top3_accuracy_meets_the_gate(self):
        result = self.registry.benchmark(self.dataset)
        self.assertEqual((result["prompts"], result["k"]), (62, 3))
        misses = [(r["id"], r["top"]) for r in result["rows"] if r["rank"] is None]
        self.assertGreaterEqual(result["topk"], 0.90, misses)
        self.assertTrue(result["passed"])
        self.assertGreaterEqual(result["top1"], 0.75)

    def test_benchmark_is_deterministic(self):
        self.assertEqual(self.registry.benchmark(self.dataset), build().benchmark(self.dataset))

    def test_prompts_are_not_hardcoded(self):
        # Ranking must come from general metadata, not from the labeled prompts.
        source = (SCRIPTS / "registry.py").read_text(encoding="utf-8").casefold()
        routing = json.dumps(self.routing).casefold()
        for item in self.dataset["prompts"]:
            if len(item["prompt"].split()) < 3:
                continue  # a bare name or alias is meant to be found verbatim
            with self.subTest(prompt=item["id"]):
                self.assertNotIn(item["prompt"].casefold(), source)
                self.assertNotIn(item["prompt"].casefold(), routing)

    def test_dataset_problems_are_reported(self):
        broken = copy.deepcopy(self.dataset)
        broken["prompts"][0]["expected"] = ["SK-999"]
        broken["prompts"][1]["filters"] = {"colour": "red"}
        broken["prompts"].append(dict(broken["prompts"][2]))
        codes = [p.code for p in registry.check_benchmark(broken, self.document)]
        self.assertEqual(sorted(codes), ["dangling", "schema", "schema"])
        self.assertTrue(registry.check_benchmark({"prompts": []}, self.document))

    def test_command_line_entry_point(self):
        with mock.patch("sys.stdout") as out:
            code = registry.main(["--root", str(ROOT), "--format", "json", "benchmark"])
        self.assertEqual(code, 0)
        printed = "".join(call.args[0] for call in out.write.call_args_list)
        document = json.loads(printed)
        self.assertEqual((document["tool"], document["prompts"]), ("registry benchmark", 62))


class PluginCommandsCase(unittest.TestCase):
    def test_the_seven_core_commands_exist(self):
        commands = {c["name"]: c for c in registry.plugin_commands(ROOT)}
        self.assertEqual(set(commands), set(PLUGIN_COMMANDS))
        for name in PLUGIN_COMMANDS:
            self.assertEqual(commands[name]["invocation"], "/agent-toolkit-for-android:" + name)
            self.assertTrue(commands[name]["description"])

    def test_manifest_lists_the_commands_directory(self):
        manifest = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text("utf-8"))
        self.assertEqual(manifest["commands"], validate_toolkit.MANIFEST_COMMANDS_PATH)
        self.assertEqual(manifest["name"], registry.PLUGIN_NAME)

    def test_each_command_runs_only_its_own_read_only_subcommand(self):
        for name in PLUGIN_COMMANDS:
            text = (ROOT / "commands" / (name + ".md")).read_text(encoding="utf-8")
            fm, body = validate_toolkit.split_frontmatter(text)
            data = validate_toolkit.parse_simple_yaml(fm)
            tools = validate_toolkit.tool_permission_entries(data["allowed-tools"])
            pinned = PINNED_ACTIONS.get(name, (name,))
            self.assertEqual(tools, ['Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)'
                                     % p for p in pinned])
            runs = re.findall(r'^python3 "\$\{CLAUDE_PLUGIN_ROOT\}/scripts/aat.py" (\S+'
                              r'(?: (?!-)\S+)?)', body, re.MULTILINE)
            if name not in PINNED_ACTIONS:
                runs = [r.split()[0] for r in runs]
            self.assertEqual(set(runs), set(pinned))
            self.assertNotIn("gradlew", body.replace("never runs Gradle, the wrapper", ""))

    def test_no_project_command_directory(self):
        # Project commands there would shadow built-ins such as /help.
        self.assertFalse((ROOT / ".claude" / "commands").exists())


class BoundaryCase(unittest.TestCase):
    def test_registry_is_a_classified_toolkit_module(self):
        self.assertEqual(boundaries.classify("registry"), "toolkit")
        source = (SCRIPTS / "registry.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("registry", source), [])


class CapabilityBinderCase(unittest.TestCase):
    """Runtime binding of a canonical specialist and skill context (ORCH-04)."""

    IMPLEMENTER = ("implementation-result", "fix-proposal", "test-proposal")

    @classmethod
    def setUpClass(cls):
        cls.binder = registry.CapabilityBinder.from_root(ROOT)

    def codes(self, specialist, skills=(), kinds=None, binder=None):
        return [(b["name"], b["code"])
                for b in (binder or self.binder).check(specialist, skills, kinds)]

    def test_a_valid_selection_is_read_with_digests_and_without_frontmatter(self):
        bound = self.binder.bind("data-impl", ["room", "offline-first"], self.IMPLEMENTER)
        self.assertEqual(bound["blockers"], [])
        self.assertEqual(bound["outputKind"], "implementation-result")
        agent = bound["specialist"]
        raw = (ROOT / ".claude/agents/data-impl.md").read_bytes()
        self.assertEqual(agent["sha256"], hashlib.sha256(raw).hexdigest())
        self.assertEqual(agent["assetPath"], ".claude/agents/data-impl.md")
        self.assertFalse(agent["text"].startswith("---"))
        self.assertNotIn("\ntools:", agent["text"][:200])
        self.assertEqual(agent["bytes"], len(agent["text"].encode("utf-8")))
        self.assertEqual([s["name"] for s in bound["skills"]], ["room", "offline-first"])

    def test_blockers_name_what_cannot_be_supplied(self):
        self.assertEqual(self.codes("no-such-agent"), [("no-such-agent", "absent")])
        self.assertEqual(self.codes("room"), [("room", "absent")])
        self.assertEqual(self.codes("Data Impl"), [("Data Impl", "unresolved")])
        self.assertEqual(self.codes("and-code-fixer"), [("and-code-fixer", "unresolved")])
        self.assertEqual(self.codes("data-impl", ["material3"]),
                         [("material3", "unresolved")])
        self.assertEqual(self.codes("android-developer", ["wear-compose-m3"]),
                         [("wear-compose-m3", "disabled")])
        self.assertEqual(self.codes("device-form-factor-reviewer"),
                         [("device-form-factor-reviewer", "disabled")])
        self.assertEqual(self.codes("android-security-reviewer", (), self.IMPLEMENTER),
                         [("android-security-reviewer", "incompatible")])
        alias = self.binder.check("and-code-fixer")[0]["reason"]
        self.assertIn("alias of android-code-fixer", alias)

    def test_an_enabled_pack_resolves(self):
        enabled = registry.CapabilityBinder(self.binder.registry, self.binder.wiring,
                                            ["pack-specialist-devices"])
        self.assertEqual(self.codes("device-form-factor-reviewer", ["wear-compose-m3"],
                                    ("review-findings",), binder=enabled), [])

    def test_select_validates_suggestions(self):
        chosen = self.binder.select([{"kind": "skill", "name": "room"},
                                     {"kind": "skill", "name": "material3"},
                                     {"kind": "agent", "name": "android-security-reviewer"},
                                     {"kind": "agent", "name": "data-impl"}],
                                    "android-developer", self.IMPLEMENTER)
        self.assertEqual(chosen["specialist"], "data-impl")
        self.assertEqual(chosen["skills"], ["room"])
        rejected = {r["name"]: r["reason"] for r in chosen["rejected"]}
        self.assertIn("does not produce", rejected["android-security-reviewer"])
        self.assertIn("not routed to data-impl", rejected["material3"])
        fallback = self.binder.select([{"kind": "skill", "name": "platform"}],
                                      "android-developer", self.IMPLEMENTER)
        self.assertEqual(fallback, {"specialist": None, "skills": ["platform"], "rejected": []})
        many = self.binder.select([{"kind": "skill", "name": n} for n in
                                   ("room", "networking", "offline-first")],
                                  "data-impl", self.IMPLEMENTER)
        self.assertEqual(len(many["skills"]), registry.MAX_SELECTED_SKILLS)
        self.assertIn("at most 2", many["rejected"][0]["reason"])

    def test_every_canonical_agent_fits_the_budget_with_two_routed_skills(self):
        wiring = self.binder.wiring
        for agent in wiring.agents:
            if agent == "device-form-factor-reviewer":
                continue
            skills = [s for s in wiring.skills_of(agent) if not s.startswith(
                ("glance", "leanback", "projected", "wear"))]
            sizes = sorted((s["bytes"] for s in self.binder.bind(agent, skills)["skills"]),
                           reverse=True)[:2]
            agent_bytes = self.binder.bind(agent)["specialist"]["bytes"]
            with self.subTest(agent):
                self.assertLessEqual(agent_bytes + sum(sizes), registry.GUIDANCE_BUDGET_BYTES)

    def test_project_pack_state(self):
        with tempfile.TemporaryDirectory() as tmp:
            self.assertEqual(registry.project_enabled_packs(tmp), ())
            state = Path(tmp) / ".aat" / "packs.json"
            state.parent.mkdir()
            state.write_text("not json", encoding="utf-8")
            self.assertEqual(registry.project_enabled_packs(tmp), ())
            state.write_text(json.dumps({"schemaVersion": 1, "tool": "aat packs", "packs": {
                "pack-specialist-devices": {"enabled": True, "files": []}}}), encoding="utf-8")
            self.assertEqual(registry.project_enabled_packs(tmp), ("pack-specialist-devices",))


class ValidatorCase(FixtureBase):
    """Plugin commands, tool permissions and routing metadata in the validator."""

    def rules(self):
        """(rule IDs of the errors, "rule message" strings) of the fixture."""
        with scrubbed_git_environ():
            found, _ = validate_toolkit.validate_diagnostics(self.fixture)
        errors = [d for d in found if d["severity"] == "error"]
        return ([d["ruleId"] for d in errors],
                ["%s %s" % (d["ruleId"], d["message"]) for d in errors])

    def assert_rule(self, rule, text=None):
        rules, errors = self.rules()
        self.assertIn(rule, rules, errors)
        if text is not None:
            self.assertTrue(any(text in e for e in errors if e.startswith(rule)), errors)

    def manifest(self, **changes):
        path = self.fixture / ".claude-plugin" / "plugin.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        for key, value in changes.items():
            if value is None:
                data.pop(key, None)
            else:
                data[key] = value
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def test_fixture_is_clean(self):
        self.assertEqual(self.rules()[0], [])

    def test_undeclared_command_tool_is_rejected(self):
        for tool in ("Write", "Bash", "Bash(rm -rf *)", "Bash(./gradlew assembleDebug)",
                     'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" run *)',
                     'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *) && rm'):
            with self.subTest(tool=tool):
                original = (self.fixture / "commands/find.md").read_text(encoding="utf-8")
                self.edit("commands/find.md",
                          """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'""",
                          "  - '%s'" % tool)
                try:
                    self.assert_rule("AAT-STRUCT-113", "not a declared tool permission")
                    _, errors = self.rules()
                    self.assertFalse(any("rm -rf" in e for e in errors))  # fingerprint only
                finally:
                    self.write("commands/find.md", original)

    def test_declared_command_tools_are_accepted(self):
        self.edit("commands/find.md",
                  """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'""",
                  "  - Read\n  - Grep")
        self.assertEqual(self.rules()[0], [])

    def test_vibe_command_may_pre_approve_only_its_read_only_actions(self):
        line = """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" vibe status *)'"""
        for action in ("start", "answer", "resume", "amend", "export"):
            with self.subTest(action=action):
                original = (self.fixture / "commands/vibe.md").read_text(encoding="utf-8")
                self.edit("commands/vibe.md", line, line.replace("status", action))
                try:
                    self.assert_rule("AAT-STRUCT-113", "not a declared tool permission")
                finally:
                    self.write("commands/vibe.md", original)
        original = (self.fixture / "commands/vibe.md").read_text(encoding="utf-8")
        self.edit("commands/vibe.md", line, line.replace("vibe status", "vibe"))
        try:
            self.assert_rule("AAT-STRUCT-113", "not a declared tool permission")
        finally:
            self.write("commands/vibe.md", original)
        self.assertEqual(self.rules()[0], [])

    def test_ui_commands_may_pre_approve_only_their_read_only_subcommand(self):
        for name in ("ui", "ui-test", "visual-diff"):
            with self.subTest(name=name):
                self.edit("commands/find.md",
                          """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'""",
                          """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)'"""
                          % name)
                try:
                    self.assertEqual(self.rules()[0], [])
                finally:
                    self.edit("commands/find.md",
                              """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)'"""
                              % name,
                              """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'""")
        for name in ("verify", "work", "orchestrate"):
            with self.subTest(name=name):
                self.edit("commands/find.md",
                          """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'""",
                          """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)'"""
                          % name)
                try:
                    self.assert_rule("AAT-STRUCT-113", "not a declared tool permission")
                finally:
                    self.edit("commands/find.md",
                              """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)'"""
                              % name,
                              """  - 'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" find *)'""")

    def test_undeclared_skill_tool_is_rejected(self):
        # Bash(python3 *) covers the skill's one shell command, so only the
        # declaration (AAT-STRUCT-113) is under test, not AAT-STRUCT-114.
        skill = ".claude/skills/android-inspect-project/SKILL.md"
        self.edit(skill, "allowed-tools: Read Glob Grep", "allowed-tools: Read Bash(python3 *)")
        self.assert_rule("AAT-STRUCT-113")
        exceptions = {"android-inspect-project": {"Bash(python3 *)": "a written reason"}}
        with mock.patch.object(validate_toolkit, "SKILL_TOOL_EXCEPTIONS", exceptions):
            self.assertEqual(self.rules()[0], [])
        blank = {"android-inspect-project": {"Bash(python3 *)": "  "}}
        with mock.patch.object(validate_toolkit, "SKILL_TOOL_EXCEPTIONS", blank):
            self.assert_rule("AAT-STRUCT-113")

    def test_plugin_wide_permission_keys_are_rejected(self):
        for key in sorted(validate_toolkit.MANIFEST_PERMISSION_KEYS):
            with self.subTest(key=key):
                self.manifest(**{key: ["Bash"]})
                self.assert_rule("AAT-STRUCT-113", "grant tool permissions")
                self.manifest(**{key: None})

    def test_command_entries_must_be_top_level_markdown(self):
        self.write("commands/notes.txt", "x\n")
        self.write("commands/nested/deep.md", "---\ndescription: x\n---\nbody\n")
        rules, _ = self.rules()
        self.assertEqual(rules.count("AAT-STRUCT-110"), 2)

    def test_command_needs_a_description_and_a_body(self):
        self.write("commands/extra.md", "---\nargument-hint: x\n---\n\n")
        rules, _ = self.rules()
        self.assertIn("AAT-STRUCT-111", rules)
        self.assertIn("AAT-STRUCT-025", rules)

    def test_command_frontmatter_is_checked(self):
        self.write("commands/extra.md", "---\ndescription: x\nname: extra\n---\nbody\n")
        self.assert_rule("AAT-STRUCT-024")
        self.write("commands/extra.md", "no frontmatter\n")
        self.assert_rule("AAT-STRUCT-020")

    def test_command_name_format(self):
        self.write("commands/Bad_Name.md", "---\ndescription: x\n---\nbody\n")
        self.assert_rule("AAT-STRUCT-112")

    def test_manifest_commands_path(self):
        self.manifest(commands="./other/")
        self.assert_rule("AAT-STRUCT-060", "'commands' must be './commands/'")
        self.manifest(commands=None)
        self.assert_rule("AAT-STRUCT-054", "'commands' is required")

    def test_invalid_routing_is_reported(self):
        path = self.fixture / registry.ROUTING_PATH
        routing = json.loads(path.read_text(encoding="utf-8"))
        routing["terms"]["SK-999"] = "dangling"
        routing["consolidations"].append({"from": "REF-001", "into": "SK-007", "reason": "x"})
        path.write_text(json.dumps(routing), encoding="utf-8")
        rules, errors = self.rules()
        # The dangling term, the chain into the consolidated SK-007, and
        # REF-001 being implemented with its own asset.
        self.assertEqual(rules.count("AAT-STRUCT-108"), 3, errors)
        path.write_text('{"schema_version": 1, "schema_version": 1}', encoding="utf-8")
        self.assert_rule("AAT-STRUCT-108", "duplicate JSON object key")

    def test_missing_routing_is_not_an_error(self):
        os.remove(self.fixture / registry.ROUTING_PATH)
        self.assertEqual(self.rules()[0], [])


# Agent wiring catalog (docs/decisions/002-contract-driven-specialist-orchestration.md)

# Each agent's skills: frontmatter at the ORCH-01 baseline (beta at 3c783f3).
BASELINE_PRELOADS = {
    "android-architect": ["android-select-architecture"],
    "android-build-resolver": ["gradle-troubleshooting", "gradle-build"],
    "android-code-fixer": ["debugging-and-error-recovery"],
    "android-developer": ["fundamentals", "viewmodel-stateflow"],
    "android-release-engineer": ["shipping-and-launch"],
    "android-reviewer": ["code-review-and-quality", "jetpack-compose-performance"],
    "android-security-reviewer": ["security-and-hardening"],
    "data-impl": ["room", "networking"],
    "device-form-factor-reviewer": ["wear-compose-m3", "glance-canonical-layouts",
                                    "leanback-to-compose-tv-migration", "projected-hardware"],
    "feature-planner": ["planning-and-task-breakdown"],
    "mobile-performance-reviewer": ["performance-optimization", "jetpack-compose-performance",
                                    "android-cli"],
    "room-migration-planner": ["room", "deprecation-and-migration"],
    "test-engineer": ["mobile-verification", "android-accessibility"],
    "ui-impl": ["ui-from-image", "android-ui-engineering", "jetpack-compose",
                "jetpack-compose-performance"],
    "ui-test-writer": ["compose-ui-testing-patterns", "android-accessibility"],
    "unit-test-writer": ["testing"],
    "wiring-impl": ["hilt-di"],
}
# DEC-03: the only permanent preloads this milestone adds.
DEC03_PRELOADS = {
    "android-architect": "modularization",
    "android-developer": "coroutines-patterns",
    "android-release-engineer": "ci-cd-and-automation",
    "feature-planner": "feature-vertical-slice",
    "wiring-impl": "navigation",
}
# The remaining 14 primary routes: (consumer, mode).
LOCKED_PRIMARY = {
    "android-background-work": ("android-developer", "conditional"),
    "android-inspect-project": ("project-inspection", "workflow"),
    "documentation-and-adrs": ("android-architect", "conditional"),
    "expect-actual": ("android-architect", "conditional"),
    "kotlin-api-design": ("android-architect", "conditional"),
    "localization-patterns": ("ui-impl", "conditional"),
    "ml-kit-genai-decision": ("android-architect", "conditional"),
    "mobile-memory": ("main-session-checkpoint", "workflow"),
    "observability-and-instrumentation": ("mobile-performance-reviewer", "conditional"),
    "offline-first": ("data-impl", "conditional"),
    "adaptive": ("ui-impl", "conditional"),
    "material3": ("ui-impl", "conditional"),
    "orchestrate": ("main-session-orchestration", "workflow"),
    "platform": ("android-developer", "conditional"),
}
# Secondary consumers that are never preloaded.
LOCKED_SECONDARY = {
    "android-background-work": {"data-impl", "test-engineer"},
    "android-inspect-project": {"android-architect"},
    "coroutines-patterns": {"data-impl", "android-code-fixer", "unit-test-writer"},
    "ci-cd-and-automation": {"android-build-resolver"},
    "documentation-and-adrs": {"feature-planner"},
    "kotlin-api-design": {"android-developer", "android-reviewer"},
    "localization-patterns": {"ui-test-writer", "test-engineer"},
    "observability-and-instrumentation": {"android-developer", "android-security-reviewer"},
    "offline-first": {"android-architect", "test-engineer"},
    "adaptive": {"device-form-factor-reviewer", "test-engineer"},
    "navigation": {"ui-impl", "feature-planner", "ui-test-writer"},
    "platform": {"android-build-resolver", "android-security-reviewer",
                 "device-form-factor-reviewer"},
}
LOCKED_DOWNSTREAM = {
    "android-architect": ["feature-planner"],
    "android-build-resolver": ["android-code-fixer", "android-release-engineer"],
    "android-code-fixer": ["test-engineer", "android-reviewer"],
    "android-developer": ["unit-test-writer", "android-reviewer"],
    "android-release-engineer": [],
    "android-reviewer": ["android-security-reviewer", "mobile-performance-reviewer"],
    "android-security-reviewer": [],
    "data-impl": ["wiring-impl", "unit-test-writer"],
    "device-form-factor-reviewer": ["ui-impl", "test-engineer"],
    "feature-planner": [],
    "mobile-performance-reviewer": [],
    "room-migration-planner": ["data-impl", "unit-test-writer"],
    "test-engineer": [],
    "ui-impl": ["ui-test-writer", "wiring-impl"],
    "ui-test-writer": ["test-engineer"],
    "unit-test-writer": ["test-engineer"],
    "wiring-impl": ["test-engineer", "android-reviewer"],
}


def wiring_documents():
    document, routing = documents()
    return registry.load_wiring(ROOT), document, routing


def skill_record(wiring, name):
    return next(r for r in wiring["skills"] if r["skill"] == name)


def agent_record(wiring, name):
    return next(r for r in wiring["agents"] if r["agent"] == name)


def consumer(route):
    return route.get("agent", route.get("workflow"))


class WiringCatalogCase(unittest.TestCase):
    """The content of catalog/agent-wiring.v1.json and the shared reader."""

    def setUp(self):
        self.wiring, self.document, self.routing = wiring_documents()
        self.catalog = registry.Wiring(self.wiring, self.document, self.routing)

    def problems(self, change=None):
        wiring = copy.deepcopy(self.wiring)
        if change is not None:
            change(wiring)
        return registry.check_wiring(wiring, self.document, self.routing,
                                     lambda relative: (ROOT / relative).is_file())

    def assert_code(self, code, change, text=None):
        found = self.problems(change)
        self.assertIn(code, {p.code for p in found}, found)
        if text is not None:
            self.assertTrue(any(text in p.message for p in found if p.code == code), found)

    def test_real_catalog_is_valid(self):
        self.assertEqual(self.problems(), [])

    def test_all_canonical_skills_and_agents_are_recorded_once(self):
        assets = registry.canonical_assets(self.document)
        skills = sorted(n for k, n in assets if k == "skill")
        agents = sorted(n for k, n in assets if k == "agent")
        self.assertEqual((len(skills), len(agents)), (47, 17))
        self.assertEqual([r["skill"] for r in self.wiring["skills"]], skills)
        self.assertEqual([r["agent"] for r in self.wiring["agents"]], agents)
        on_disk = sorted([p.parent.name for p in (ROOT / ".claude" / "skills").glob("*/SKILL.md")]
                         + [p.parent.name for p in (ROOT / "packs").glob("*/skills/*/SKILL.md")])
        self.assertEqual(skills, on_disk)
        self.assertEqual(agents, sorted(BASELINE_PRELOADS))

    def test_preloads_are_the_baseline_plus_exactly_the_five_dec03_additions(self):
        for agent, before in sorted(BASELINE_PRELOADS.items()):
            expected = set(before) | ({DEC03_PRELOADS[agent]} if agent in DEC03_PRELOADS
                                      else set())
            with self.subTest(agent=agent):
                self.assertEqual(set(self.catalog.preloads(agent)), expected)
        added = {(a, s) for a in BASELINE_PRELOADS for s in self.catalog.preloads(a)
                 if s not in BASELINE_PRELOADS[a]}
        self.assertEqual(added, set(DEC03_PRELOADS.items()))

    def test_every_skill_has_one_primary_route_and_no_orphan(self):
        for name in self.catalog.skills:
            with self.subTest(skill=name):
                routes = self.catalog.routes(name)
                self.assertEqual(routes[0], self.catalog.primary(name))
                consumers = [consumer(r) for r in routes]
                self.assertEqual(len(consumers), len(set(consumers)))
        for skill, (owner, mode) in LOCKED_PRIMARY.items():
            with self.subTest(skill=skill):
                primary = self.catalog.primary(skill)
                self.assertEqual((consumer(primary), primary["mode"]), (owner, mode))
        for agent, skill in DEC03_PRELOADS.items():
            self.assertEqual(self.catalog.primary(skill), {"agent": agent, "mode": "preloaded"})

    def test_locked_secondary_consumers_are_conditional(self):
        for skill, expected in LOCKED_SECONDARY.items():
            with self.subTest(skill=skill):
                secondary = self.catalog.routes(skill)[1:]
                self.assertEqual({r["agent"] for r in secondary}, expected)
                self.assertEqual({r["mode"] for r in secondary}, {"conditional"})
        locked = set(LOCKED_SECONDARY)
        for name in self.catalog.skills:
            if name not in locked:
                for route in self.catalog.routes(name)[1:]:
                    with self.subTest(skill=name, route=route):
                        # Only a skill several agents already preloaded has
                        # another secondary route: the extra preload itself.
                        self.assertEqual(route["mode"], "preloaded")
                        self.assertIn(name, BASELINE_PRELOADS[route["agent"]])

    def test_downstream_recommendations_match_the_matrix(self):
        for agent, expected in LOCKED_DOWNSTREAM.items():
            with self.subTest(agent=agent):
                self.assertEqual(self.catalog.downstream(agent), expected)
                self.assertIn(self.catalog.output_kind(agent), registry.OUTPUT_KINDS)
        # Cycles are allowed: they are coordinator-mediated recommendations.
        self.assertIn("android-reviewer", self.catalog.downstream("android-code-fixer"))

    def test_catalog_repeats_no_inventory_metadata(self):
        text = (ROOT / registry.WIRING_PATH).read_text(encoding="utf-8")
        for word in ('"summary"', '"aliases"', '"description"', '"tools"', '"pack"',
                     '"permissions"', '"asset_path"'):
            self.assertNotIn(word, text)

    def test_exceptions_are_empty_and_lookups_work(self):
        self.assertEqual(self.wiring["exceptions"], [])
        self.assertIsNone(self.catalog.exception("ui-impl", "AAT-STRUCT-133"))
        self.assertEqual(self.catalog.skills_of("android-architect", "conditional"),
                         ["android-inspect-project", "documentation-and-adrs",
                          "expect-actual", "kotlin-api-design", "ml-kit-genai-decision",
                          "offline-first"])

    def test_from_root_and_a_visualizer_need_only_the_catalog_and_inventory(self):
        loaded = registry.Wiring.from_root(ROOT)
        self.assertEqual(loaded.skills, self.catalog.skills)
        # A consumer resolves descriptions through the inventory by name.
        assets = registry.canonical_assets(self.document)
        for name in loaded.skills:
            self.assertTrue(assets[("skill", name)]["summary"])
        for name in loaded.agents:
            self.assertTrue(assets[("agent", name)]["summary"])

    def test_registry_wiring_resolves_aliases_ids_and_former_names(self):
        reg = build()
        alias = reg.wiring("and-code-fixer", self.catalog)
        self.assertEqual((alias["name"], alias["matched_by"]), ("android-code-fixer", "alias"))
        self.assertIn("alias", alias["notice"])
        self.assertEqual(alias["downstream"], ["test-engineer", "android-reviewer"])
        self.assertEqual(alias["acceptedInputs"], ["taskspec", "evidence"])
        self.assertEqual(reg.wiring("android-inspector", self.catalog)["primary"],
                         {"workflow": "project-inspection", "mode": "workflow"})
        by_id = reg.wiring("AG-013", self.catalog)
        self.assertIn("modularization", by_id["preloads"])
        former = reg.wiring("06-architecture", self.catalog)
        self.assertEqual((former["name"], former["matched_by"]),
                         ("android-architect", "consolidation"))
        plugin = reg.wiring("agent-toolkit-for-android:navigation", self.catalog)
        self.assertEqual(plugin["primary"], {"agent": "wiring-impl", "mode": "preloaded"})
        with self.assertRaises(KeyError):
            reg.wiring("no-such-capability", self.catalog)
        with self.assertRaises(KeyError):
            reg.wiring("REF-001", self.catalog)
        self.assertEqual(build().wiring("orchestrate")["primary"]["workflow"],
                         "main-session-orchestration")

    def test_wiring_refuses_an_invalid_catalog(self):
        broken = copy.deepcopy(self.wiring)
        broken["skills"].pop()
        with self.assertRaises(registry.RegistryError):
            registry.Wiring(broken, self.document, self.routing)

    def test_shape_problems_are_schema(self):
        for change in (lambda w: w.pop("agents"), lambda w: w.update(tool="x"),
                       lambda w: w.update(schema_version=True),
                       lambda w: w["skills"][0].update(primary={"agent": "ui-impl"}),
                       lambda w: w["skills"][0].update(secondary={}),
                       lambda w: w["agents"][0].update(recommendedDownstream=["a", "a"]),
                       lambda w: w["skills"].append(["not", "an", "object"])):
            self.assert_code("schema", change)
        self.assertEqual(registry.check_wiring([], self.document)[0].code, "schema")

    def test_missing_route_and_duplicate_records(self):
        def drop(name):
            return lambda w: w["skills"].remove(skill_record(w, name))
        self.assert_code("route", drop("material3"), "'material3' has no primary")
        self.assert_code("route", lambda w: w["skills"].append(
            copy.deepcopy(skill_record(w, "room"))), "also recorded")
        self.assert_code("route", lambda w: w["agents"].append(
            copy.deepcopy(agent_record(w, "ui-impl"))), "also recorded")
        self.assert_code("route", lambda w: w["agents"].remove(agent_record(w, "ui-impl")),
                         "'ui-impl' has no record")
        self.assert_code("route", lambda w: skill_record(w, "room")["secondary"].append(
            {"agent": "data-impl", "mode": "conditional"}), "one route per consumer")

    def test_unknown_identifiers_modes_and_entry_points(self):
        def primary(value):
            return lambda w: skill_record(w, "material3").update(primary=value)
        self.assert_code("reference", primary({"agent": "ui-wizard", "mode": "conditional"}),
                         "not a canonical agent")
        self.assert_code("reference", primary({"agent": "ui-impl", "mode": "always"}),
                         "consumption mode")
        self.assert_code("reference", primary({"agent": "ui-impl", "mode": "workflow"}),
                         "consumption mode")
        self.assert_code("reference", primary({"workflow": "nightly", "mode": "workflow"}),
                         "not supported")
        self.assert_code("reference", primary({"workflow": "project-inspection",
                                               "mode": "conditional"}), "mode 'workflow'")
        self.assert_code("reference", lambda w: skill_record(w, "material3").update(
            skill="material-you"), "not a canonical skill")
        self.assert_code("reference", lambda w: agent_record(w, "ui-impl")[
            "recommendedDownstream"].append("ui-wizard"), "recommended downstream agent")
        self.assert_code("reference", lambda w: agent_record(w, "ui-impl")[
            "recommendedDownstream"].append("ui-impl"), "recommends itself")
        # An alias is not a canonical name, and the message names the owner.
        self.assert_code("reference", lambda w: skill_record(w, "android-inspect-project")[
            "secondary"][0].update(agent="06-architecture"), "'android-architect'")
        self.assert_code("reference", lambda w: w["exceptions"].append(
            {"agent": "ui-wizard", "rule": "AAT-STRUCT-133",
             "decision": "docs/decisions/002-contract-driven-specialist-orchestration.md",
             "reason": "r"}), "not a canonical agent")

    def test_exception_records(self):
        record = {"agent": "ui-impl", "rule": "AAT-STRUCT-133",
                  "decision": "docs/decisions/002-contract-driven-specialist-orchestration.md",
                  "reason": "reviewed"}
        self.assertEqual(self.problems(lambda w: w["exceptions"].append(dict(record))), [])
        self.assert_code("schema", lambda w: w["exceptions"].extend([dict(record),
                                                                     dict(record)]),
                         "already has an exception")
        self.assert_code("schema", lambda w: w["exceptions"].append(
            dict(record, decision="docs/decisions/999-missing.md")), "does not exist")
        self.assert_code("schema", lambda w: w["exceptions"].append(
            dict(record, rule="AAT-STRUCT-131")), "may lift only")

    def test_without_an_inventory_the_inventory_independent_checks_still_run(self):
        def problems(change=None):
            wiring = copy.deepcopy(self.wiring)
            if change is not None:
                change(wiring)
            return registry.check_wiring(wiring, None, self.routing,
                                         lambda relative: (ROOT / relative).is_file())

        self.assertEqual(problems(), [])
        # Names are not judged without the inventory.
        self.assertEqual(problems(lambda w: skill_record(w, "material3").update(
            primary={"agent": "theme-wizard", "mode": "conditional"})), [])
        cases = [
            (lambda w: skill_record(w, "material3").update(
                primary={"agent": "ui-impl", "mode": "workflow"}),
             "reference", "consumption mode 'workflow'"),
            (lambda w: skill_record(w, "orchestrate").update(
                primary={"workflow": "slack-bot", "mode": "workflow"}),
             "reference", "not supported"),
            (lambda w: skill_record(w, "orchestrate").update(
                primary={"workflow": "project-inspection", "mode": "preloaded"}),
             "reference", "mode 'workflow'"),
            (lambda w: w["skills"].append(dict(skill_record(w, "testing"))),
             "route", "also recorded"),
            (lambda w: w["exceptions"].append(
                {"agent": "ui-impl", "rule": "AAT-STRUCT-133",
                 "decision": "docs/decisions/999-missing.md", "reason": "r"}),
             "schema", "does not exist"),
        ]
        for change, code, text in cases:
            with self.subTest(text=text):
                found = problems(change)
                self.assertTrue(any(p.code == code and text in p.message for p in found),
                                found)

    def test_an_invalid_exception_lifts_nothing(self):
        wiring = copy.deepcopy(self.wiring)
        wiring["exceptions"] = [
            {"agent": "ui-impl", "rule": "AAT-STRUCT-133",
             "decision": "docs/decisions/002-contract-driven-specialist-orchestration.md",
             "reason": "r"},
            {"agent": "android-code-fixer", "rule": "AAT-STRUCT-132",
             "decision": "docs/decisions/999-missing.md", "reason": "r"}]
        found = registry.check_wiring(wiring, self.document, self.routing,
                                      lambda relative: (ROOT / relative).is_file())
        self.assertEqual(registry.wiring_exceptions(wiring, found),
                         {("ui-impl", "AAT-STRUCT-133")})

    def test_from_root_requires_the_decision_record_of_an_exception(self):
        with tempfile.TemporaryDirectory() as work:
            root = Path(work)
            shutil.copytree(ROOT / "catalog", root / "catalog")
            wiring_file = root / registry.WIRING_PATH
            data = json.loads(wiring_file.read_text(encoding="utf-8"))
            decision = "docs/decisions/002-contract-driven-specialist-orchestration.md"
            data["exceptions"].append({"agent": "ui-impl", "rule": "AAT-STRUCT-133",
                                       "decision": decision, "reason": "reviewed"})
            wiring_file.write_text(json.dumps(data), encoding="utf-8")
            with self.assertRaises(registry.RegistryError) as raised:
                registry.Wiring.from_root(root)
            self.assertIn("does not exist", str(raised.exception))
            # A copy that ships the record beside the catalog reads normally.
            (root / decision).parent.mkdir(parents=True)
            shutil.copyfile(ROOT / decision, root / decision)
            catalog = registry.Wiring.from_root(root)
            self.assertIsNotNone(catalog.exception("ui-impl", "AAT-STRUCT-133"))
        # The real toolkit root, which an installed plugin copies whole.
        self.assertEqual(registry.Wiring.from_root(ROOT).skills, self.catalog.skills)

    def test_pack_and_platform_boundaries(self):
        self.assert_code("boundary", lambda w: skill_record(w, "wear-compose-m3")[
            "secondary"].append({"agent": "ui-impl", "mode": "conditional"}),
            "core agent 'ui-impl' cannot consume")
        self.assert_code("boundary", lambda w: skill_record(w, "wear-compose-m3").update(
            primary={"workflow": "project-inspection", "mode": "workflow"}), "workflow route")
        self.assert_code("boundary", lambda w: skill_record(w, "adaptive").update(
            primary={"agent": "device-form-factor-reviewer", "mode": "conditional"},
            secondary=[{"agent": "ui-impl", "mode": "conditional"}]), "primary route")
        self.assert_code("boundary", lambda w: agent_record(w, "ui-impl")[
            "recommendedDownstream"].append("device-form-factor-reviewer"), "optional pack")
        routing = copy.deepcopy(self.routing)
        material3 = next(e["id"] for e in self.document["capabilities"]
                         if e["canonical_name"] == "material3")
        routing["capability_platforms"][material3] = ["ios"]
        found = registry.check_wiring(self.wiring, self.document, routing)
        self.assertEqual([p.code for p in found], ["boundary"])
        self.assertIn("not an Android capability", found[0].message)

    def test_disabled_pack_is_not_required_by_core_agents(self):
        pack_skills = {"wear-compose-m3", "glance-canonical-layouts",
                       "leanback-to-compose-tv-migration", "projected-hardware"}
        for agent in self.catalog.agents:
            if agent == "device-form-factor-reviewer":
                continue
            with self.subTest(agent=agent):
                self.assertFalse(set(self.catalog.skills_of(agent)) & pack_skills)
                self.assertNotIn("device-form-factor-reviewer", self.catalog.downstream(agent))
        for name in self.catalog.skills:
            if name not in pack_skills:
                self.assertNotEqual(self.catalog.primary(name).get("agent"),
                                    "device-form-factor-reviewer")


HANDOFF_BODY = """
# Agent

Text.

## Handoffs

Coordinator note.

### Required inputs

Contract types: `taskspec`, `evidence`

### Expected outputs

Output kind: `review-findings`

### Recommended downstream specialists

Downstream: none

### Escalation conditions

- Stop.

### Execution authority

Authority: `read-only`
"""


class HandoffParserCase(unittest.TestCase):
    """parse_handoffs and check_handoffs, the rules behind AAT-STRUCT-134 to
    AAT-STRUCT-136."""

    def setUp(self):
        self.wiring = registry.load_wiring(ROOT)
        self.agents = {r["agent"] for r in self.wiring["agents"]}

    def test_a_standard_section_parses(self):
        parsed = registry.parse_handoffs(HANDOFF_BODY)
        self.assertEqual(parsed.problems, [])
        self.assertEqual(parsed.declarations, {
            "Contract types": ["taskspec", "evidence"], "Output kind": ["review-findings"],
            "Downstream": [], "Authority": ["read-only"]})

    def test_every_agent_file_projects_its_catalog_record(self):
        files = {p.stem: p for p in (ROOT / ".claude" / "agents").glob("*.md")}
        files.update({p.stem: p for p in (ROOT / "packs").glob("*/agents/*.md")})
        self.assertEqual(set(files), self.agents)
        for record in self.wiring["agents"]:
            name = record["agent"]
            with self.subTest(agent=name):
                _, body = validate_toolkit.split_frontmatter(
                    files[name].read_text(encoding="utf-8"))
                parsed = registry.parse_handoffs(body)
                self.assertEqual(parsed.problems, [])
                self.assertEqual(parsed.declarations, {
                    "Contract types": record["acceptedInputs"],
                    "Output kind": [record["outputKind"]],
                    "Downstream": record["recommendedDownstream"],
                    "Authority": ["read-only"]})
                self.assertEqual(registry.check_handoffs(name, parsed.declarations, record,
                                                         self.agents), [])

    def test_headings_inside_fences_and_closing_hashes(self):
        body = HANDOFF_BODY.replace("### Escalation conditions\n",
                                    "### Escalation conditions ###\n\n````\n## Other\n"
                                    "```\n### Required inputs\n````\n")
        self.assertEqual(registry.parse_handoffs(body).problems, [])
        fenced = "```\n" + HANDOFF_BODY + "```\n"
        self.assertEqual(registry.parse_handoffs(fenced).problems,
                         ["no '## Handoffs' section"])

    def test_malformed_sections(self):
        cases = (
            (HANDOFF_BODY.replace("## Handoffs", "## Handoff"), "no '## Handoffs' section"),
            (HANDOFF_BODY.replace("### Expected outputs", "#### Expected outputs"),
             "'### Expected outputs' is missing"),
            (HANDOFF_BODY + "\n### Notes\n\nMore.\n", "'### Notes' is not part"),
            (HANDOFF_BODY + "\n### Escalation conditions\n\nMore.\n",
             "'### Escalation conditions' appears 2 times"),
            (HANDOFF_BODY.replace("- Stop.\n", ""), "'### Escalation conditions' is empty"),
            (HANDOFF_BODY.replace("Authority: `read-only`", "  Authority: `read-only`"),
             "no 'Authority: ' declaration line"),
            (HANDOFF_BODY.replace("Downstream: none", "Downstream: none, `ui-impl`"),
             "'Downstream:' must be followed"),
            (HANDOFF_BODY.replace("Contract types: `taskspec`, `evidence`",
                                  "Contract types: `taskspec` `evidence`"),
             "'Contract types:' must be followed"),
            (HANDOFF_BODY.replace("Authority: `read-only`", "Authority: `read-only`, `write`"),
             "'Authority:' names 2 values; it takes exactly one"),
        )
        for body, text in cases:
            with self.subTest(text=text):
                problems = registry.parse_handoffs(body).problems
                self.assertTrue(any(text in p for p in problems), problems)

    def test_fenced_and_commented_declarations_are_not_declarations(self):
        # A fenced or commented example line never counts as the declaration.
        for opener, closer in (("```text\n", "```\n"), ("~~~~\n", "~~~~\n"),
                               ("<!--\n", "-->\n")):
            with self.subTest(opener=opener):
                hidden = HANDOFF_BODY.replace(
                    "Output kind: `review-findings`\n",
                    opener + "Output kind: `review-findings`\n" + closer + "\nSee above.\n")
                self.assertIn("subsection '### Expected outputs' has no 'Output kind: ' "
                              "declaration line", registry.parse_handoffs(hidden).problems)
                extra = HANDOFF_BODY.replace(
                    "Output kind: `review-findings`\n",
                    "Output kind: `review-findings`\n\n" + opener
                    + "Output kind: `essay`\n" + closer)
                parsed = registry.parse_handoffs(extra)
                self.assertEqual(parsed.problems, [])
                self.assertEqual(parsed.declarations["Output kind"], ["review-findings"])
        # A fence left open hides the rest of the file, its headings included.
        unclosed = HANDOFF_BODY.replace("### Escalation conditions\n",
                                        "```\n### Escalation conditions\n")
        self.assertTrue(any("'### Escalation conditions' is missing" in p
                            for p in registry.parse_handoffs(unclosed).problems))
        # A backtick line whose info string holds a backtick does not open a fence.
        inline = HANDOFF_BODY.replace("- Stop.\n", "``` not a `fence`\n- Stop.\n")
        self.assertEqual(registry.parse_handoffs(inline).problems, [])

    def test_indented_and_closed_headings_follow_markdown(self):
        body = HANDOFF_BODY.replace("## Handoffs\n", "   ## Handoffs ##\n")
        self.assertEqual(registry.parse_handoffs(body).problems, [])
        joined = HANDOFF_BODY.replace("### Execution authority", "###Execution authority")
        self.assertTrue(any("'### Execution authority' is missing" in p
                            for p in registry.parse_handoffs(joined).problems))

    def test_declarations_outside_their_subsection_fail(self):
        body = HANDOFF_BODY.replace("- Stop.\n", "- Stop.\n\nContract types: `workitem`\n")
        self.assertIn("'Contract types:' declaration line is outside '### Required inputs'",
                      registry.parse_handoffs(body).problems)
        before = HANDOFF_BODY.replace("### Required inputs\n",
                                      "Authority: `read-only`\n\n### Required inputs\n")
        self.assertIn("'Authority:' declaration line is outside '### Execution authority'",
                      registry.parse_handoffs(before).problems)

    def test_values_are_whole_backticked_tokens(self):
        cases = (
            ("Contract types: `taskspec`, `evidence`", "Contract types: `taskspec, evidence`",
             ["taskspec, evidence"]),
            ("Contract types: `taskspec`, `evidence`", "Contract types: `taskspec`,`evidence`",
             None),
            ("Contract types: `taskspec`, `evidence`", "Contract types: `taskspec`, `evidence` ",
             None),
            ("Contract types: `taskspec`, `evidence`", "Contract types:`taskspec`", None),
            ("Contract types: `taskspec`, `evidence`", "Contract types: ``", None),
            ("Contract types: `taskspec`, `evidence`", "Contract types: `taskspec`, evidence",
             None),
            ("Downstream: none", "Downstream: `none`", ["none"]),
            ("Downstream: none", "Downstream: none.", None),
        )
        for old, new, names in cases:
            with self.subTest(line=new):
                parsed = registry.parse_handoffs(HANDOFF_BODY.replace(old, new))
                label = new.split(":")[0]
                if names is None:
                    self.assertNotIn(label, parsed.declarations)
                    self.assertTrue(any("'%s:' must be followed" % label in p
                                        for p in parsed.problems), parsed.problems)
                else:
                    self.assertEqual(parsed.declarations[label], names)
        # A token holding a separator is one value, and it is not a supported name.
        declarations = registry.parse_handoffs(HANDOFF_BODY.replace(
            "`taskspec`, `evidence`", "`taskspec, evidence`")).declarations
        found = registry.check_handoffs("android-reviewer", declarations, None, self.agents)
        self.assertEqual([(p.code, p.where) for p in found],
                         [("unsupported", "Required inputs")])
        self.assertIn("a value that is not a name", found[0].message)

    def test_check_reports_unsupported_before_disagreement(self):
        record = agent_record(self.wiring, "android-reviewer")
        declarations = {"Contract types": ["run"], "Output kind": ["review-findings"],
                        "Downstream": ["android-reviewer"], "Authority": ["write"]}
        found = registry.check_handoffs("android-reviewer", declarations, record, self.agents)
        self.assertEqual([(p.code, p.where) for p in found],
                         [("unsupported", "Required inputs"),
                          ("unsupported", "Recommended downstream specialists"),
                          ("unsupported", "Execution authority")])

    def test_check_compares_with_the_catalog_in_order(self):
        record = agent_record(self.wiring, "android-reviewer")
        declarations = {"Contract types": ["evidence", "taskspec"],
                        "Output kind": ["review-findings"], "Downstream": [],
                        "Authority": ["read-only"]}
        found = registry.check_handoffs("android-reviewer", declarations, record, self.agents)
        self.assertEqual([(p.code, p.where) for p in found],
                         [("disagree", "Required inputs"),
                          ("disagree", "Recommended downstream specialists")])
        # Without a catalog record only support is judged.
        self.assertEqual(registry.check_handoffs("android-reviewer", declarations, None,
                                                 self.agents), [])

    def test_downstream_is_not_judged_without_a_known_agent_set(self):
        declarations = {"Downstream": ["ui-impl"], "Authority": ["write"]}
        found = registry.check_handoffs("device-form-factor-reviewer", declarations, None,
                                        None)
        self.assertEqual([(p.code, p.where) for p in found],
                         [("unsupported", "Execution authority")])

    def test_contract_types_are_the_handoff_kinds_of_the_catalog(self):
        used = {kind for r in self.wiring["agents"] for kind in r["acceptedInputs"]}
        self.assertLessEqual(used, set(registry.HANDOFF_CONTRACT_TYPES))
        self.assertEqual(registry.HANDOFF_AUTHORITIES, ("read-only",))


class EscalationConditionsCase(unittest.TestCase):
    """The escalation conditions of the agents whose contracts report a gap
    and continue (PR #138 review): missing evidence never stops a partial
    review, and the performance reviewer compares a baseline and candidate of
    different revisions."""

    AGENTS = (".claude/agents/mobile-performance-reviewer.md",
              ".claude/agents/test-engineer.md",
              ".claude/agents/ui-test-writer.md",
              "packs/pack-specialist-devices/agents/device-form-factor-reviewer.md")

    def section(self, path):
        text = (ROOT / path).read_text(encoding="utf-8")
        start = text.index("### Escalation conditions\n")
        return " ".join(text[start:text.index("### Execution authority", start)].split())

    def test_gaps_are_reported_and_the_work_continues(self):
        for path in self.AGENTS:
            with self.subTest(agent=path):
                section = self.section(path)
                self.assertIn("not a reason to stop", section)
                self.assertIn("withhold only", section)
                self.assertNotIn("Stop and return", section)
                self.assertIn("Return to the coordinator, with the reason, only when", section)

    def test_revisions_may_differ_but_device_and_variant_may_not(self):
        section = self.section(self.AGENTS[0])
        self.assertNotIn("variants or revisions", section)
        self.assertIn("A different revision is expected", section)
        self.assertIn("device, ABI, variant or iterations", section)


class WiringValidatorCase(ValidatorCase):
    """AAT-STRUCT-126 to AAT-STRUCT-128 and 130 through the validator; the
    preload and budget rules are in test_validate_toolkit.WiringRulesCase."""

    def wiring(self, change):
        path = self.fixture / registry.WIRING_PATH
        data = json.loads(path.read_text(encoding="utf-8"))
        change(data)
        path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")

    def test_missing_and_malformed_catalogs(self):
        os.remove(self.fixture / registry.WIRING_PATH)
        self.assert_rule("AAT-STRUCT-126", "the file is missing")
        (self.fixture / registry.WIRING_PATH).write_text('{"tool": 1, "tool": 2}',
                                                       encoding="utf-8")
        self.assert_rule("AAT-STRUCT-126", "duplicate JSON object key")
        (self.fixture / registry.WIRING_PATH).write_text("[]", encoding="utf-8")
        self.assert_rule("AAT-STRUCT-126", "must be a JSON object")

    def test_schema_violation(self):
        self.wiring(lambda w: w.update(schema_version=2))
        self.assert_rule("AAT-STRUCT-126", "schema_version must be 1")

    def test_missing_primary_route(self):
        self.wiring(lambda w: w["skills"].remove(skill_record(w, "mobile-memory")))
        self.assert_rule("AAT-STRUCT-127", "'mobile-memory' has no primary")

    def test_unknown_reference(self):
        self.wiring(lambda w: skill_record(w, "orchestrate").update(
            primary={"workflow": "slack-bot", "mode": "workflow"}))
        self.assert_rule("AAT-STRUCT-128", "not supported")

    def test_pack_boundary(self):
        self.wiring(lambda w: skill_record(w, "projected-hardware")["secondary"].append(
            {"agent": "android-developer", "mode": "conditional"}))
        self.assert_rule("AAT-STRUCT-130", "cannot consume")


# The Android CLI subcommands and flags documented on developer.android.com
# that the toolkit may name (docs/references.md, "Android CLI and Compose
# performance"). A group mapped to None takes no subcommand.
VERIFIED_ANDROID_COMMANDS = {
    "update": None, "init": None, "info": None, "analyze": None, "input": None,
    "auth": {"login": None},
    "skills": {"list": None, "find": None, "add": None, "update": None},
    "preview": {"list": None, "render": None, "release": None},
    "signals": {"context": None,
                "crashes": {"list", "facets", "samples", "describe"},
                "heaps": {"list", "describe", "download"}},
    "profiler": {"systemtrace": {"prepare", "start", "stop"},
                 "heapdump": {"capture"},
                 "session": {"list", "status", "terminate"}},
    "device": {"remote": {"projects", "models", "create"}, "hub": None},
}
VERIFIED_ANDROID_FLAGS = {
    "-h", "--help", "-v", "-vv", "-vvv", "--verbose", "-V", "--version", "--sdk",
    "--no-metrics", "--all", "--agent", "--project", "--build-system",
    "--build-working-dir", "--build-workspace", "-f", "--format", "--component-tree",
    "--no-image", "-o", "--output", "--daemon", "--fqn", "--package", "--launch",
    "--keep-session", "--session", "--process", "--gc", "--type", "--analysis",
    "--firebase-app", "--include",
}
WORD = re.compile(r"[a-z][a-z-]*\Z")


def android_command_lines(text):
    """Every inline code span and fenced code command that starts with
    `android `. A fenced line ending in a backslash continues on the next
    line, and an inline span may wrap across lines; both are joined."""
    lines = []
    fenced = re.compile(r"^```[^\n]*\n(.*?)^```", re.S | re.M)
    for block in fenced.findall(text):
        pending = ""
        for line in block.splitlines():
            line = line.strip()
            if line.endswith("\\"):
                pending += line[:-1].strip() + " "
                continue
            lines.append(pending + line)
            pending = ""
        if pending:
            lines.append(pending.strip())
    for span in re.findall(r"`([^`]+)`", fenced.sub("", text)):
        if "\n\n" not in span:
            lines.append(" ".join(span.split()))
    return [line for line in lines if line.startswith("android ")]


def android_command_errors(line):
    """Why `line` is not a verified Android CLI command line, or []. Global
    options before the command (`android --no-metrics preview ...`) are
    skipped so that the subcommands after them are still checked."""
    errors = []
    words = line.split()[1:]
    while words and words[0].startswith("-"):
        words.pop(0)
    level = VERIFIED_ANDROID_COMMANDS
    for word in words:
        if not isinstance(level, (dict, set)) or not WORD.match(word):
            break
        if word not in level:
            errors.append("unknown subcommand %s" % word)
            break
        level = level[word] if isinstance(level, dict) else None
    for flag in re.findall(r"(?<![\w-])(--?[A-Za-z][\w-]*)", line):
        if flag not in VERIFIED_ANDROID_FLAGS:
            errors.append("unknown flag %s" % flag)
    return errors


class AndroidCliAndComposePerformanceCase(unittest.TestCase):
    """The android-cli (SK-010) and jetpack-compose-performance (SK-089)
    skills: files, read-only tools, catalog wiring, routing and verified
    command lines."""

    SKILLS = {
        "android-cli": ("SK-010", "references/android-cli-commands.md"),
        "jetpack-compose-performance": ("SK-089",
                                        "references/compose-performance-categories.md"),
    }
    CATEGORIES = ("State, snapshots and stability", "Layouts and measurement",
                  "Lazy layouts", "Animation and shared transitions",
                  "Effects, lifecycle and threading", "Graphics and custom drawing",
                  "Custom modifiers with `Modifier.Node`")

    @classmethod
    def setUpClass(cls):
        cls.registry = build()

    def skill_text(self, name):
        return (ROOT / ".claude" / "skills" / name / "SKILL.md").read_text(encoding="utf-8")

    def test_skills_are_read_only_and_link_their_reference(self):
        for name, (_, reference) in self.SKILLS.items():
            with self.subTest(name):
                frontmatter, _ = validate_toolkit.split_frontmatter(self.skill_text(name))
                self.assertIn("name: %s" % name, frontmatter)
                self.assertIn("allowed-tools: Read Glob Grep", frontmatter)
                self.assertIn("](%s)" % reference, self.skill_text(name))
                self.assertTrue((ROOT / ".claude" / "skills" / name / reference).is_file())

    def test_catalog_entries_own_the_new_assets(self):
        for name, (entry_id, _) in self.SKILLS.items():
            with self.subTest(name):
                entry = self.registry.by_id[entry_id]
                self.assertEqual(entry["canonical_name"], name)
                self.assertEqual(entry["asset_path"], ".claude/skills/%s/SKILL.md" % name)
                self.assertNotIn(entry_id, self.registry.consolidated)
                detail = self.registry.select(name)
                self.assertEqual((detail["id"], detail["matched_by"]),
                                 (entry_id, "canonical_name"))
                self.assertIn(".claude/skills/%s/%s" % (name, self.SKILLS[name][1]),
                              detail["supporting_files"])
        self.assertEqual(self.registry.consolidated["SK-040"]["into"], "SK-089")
        self.assertEqual(self.registry.select("compose-performance")["id"], "SK-089")
        self.assertNotIn("android-cli", self.skill_text("gradle-troubleshooting"))
        covers = re.search(r"^Covers:[^\n]*(?:\n[^\n]+)*",
                           self.skill_text("performance-optimization"), re.M).group(0)
        self.assertNotIn("compose-performance", covers)

    def test_discovery_routes_cli_and_compose_performance_prompts(self):
        cases = {
            "render compose preview png component tree": "SK-010",
            "android preview": "SK-010",
            "android signals": "SK-010",
            "android cli": "SK-010",
            "crashlytics field crashes and oom heap dumps": "SK-010",
            "perfetto systemtrace with android profiler": "SK-010",
            "android analyze apk r8 dex size permissions": "SK-010",
            "compose performance audit strong skipping modifier node": "SK-089",
        }
        for query, expected in cases.items():
            with self.subTest(query=query):
                self.assertIn(expected, ids(self.search(query)))

    def search(self, query):
        return self.registry.search(query, limit=3)

    def test_compose_performance_covers_the_seven_categories(self):
        reference = (ROOT / ".claude" / "skills" / "jetpack-compose-performance" /
                     self.SKILLS["jetpack-compose-performance"][1]).read_text(encoding="utf-8")
        headings = re.findall(r"^## \d\. (.+)$", reference, re.M)
        self.assertEqual(headings, list(self.CATEGORIES))
        skill = self.skill_text("jetpack-compose-performance")
        for prerequisite in ("Release-like build", "R8 enabled", "Baseline Profiles",
                             "Compose Compiler", "aat perf-record", "aat perf-compare",
                             "android profiler systemtrace"):
            self.assertIn(prerequisite, skill)

    def test_android_cli_skill_has_a_fallback(self):
        skill = self.skill_text("android-cli")
        self.assertIn("command -v android", skill)
        self.assertIn("## Step 3: fallback without the Android CLI", skill)
        for fallback in ("Macrobenchmark", "adb shell perfetto", "apkanalyzer",
                         "Crashlytics console"):
            self.assertIn(fallback, skill)

    def test_agents_preload_the_new_skills_read_only(self):
        expected = {
            "ui-impl": {"jetpack-compose-performance"},
            "mobile-performance-reviewer": {"jetpack-compose-performance", "android-cli"},
            "android-reviewer": {"jetpack-compose-performance"},
        }
        for agent, skills in expected.items():
            with self.subTest(agent):
                text = (ROOT / ".claude" / "agents" / (agent + ".md")).read_text(
                    encoding="utf-8")
                frontmatter, _ = validate_toolkit.split_frontmatter(text)
                self.assertIn("tools: Read, Glob, Grep", frontmatter)
                listed = {line[4:] for line in frontmatter if line.startswith("  - ")}
                self.assertLessEqual(skills, listed)
        for agent in ("ui-test-writer", "test-engineer"):
            text = (ROOT / ".claude" / "agents" / (agent + ".md")).read_text(encoding="utf-8")
            self.assertIn("android preview render", text)

    def test_every_android_command_line_is_verified(self):
        files = sorted((ROOT / ".claude").rglob("*.md")) + [ROOT / "docs" / "references.md"]
        checked = 0
        for path in files:
            for line in android_command_lines(path.read_text(encoding="utf-8")):
                where = "%s: %s" % (path.relative_to(ROOT).as_posix(), line)
                with self.subTest(where):
                    self.assertEqual(android_command_errors(line), [], where)
                    checked += 1
        self.assertGreater(checked, 30)

    def test_command_checker_joins_continuations_and_skips_global_options(self):
        text = ("```\nandroid preview render :app --daemon \\\n"
                "  --fqn=com.example.app.HomeKt.HomePreview \\\n"
                "  --output=build/previews\n```\n"
                "Run `android profiler systemtrace start\n--package=<package>` first.\n")
        lines = android_command_lines(text)
        self.assertEqual(lines, [
            "android preview render :app --daemon "
            "--fqn=com.example.app.HomeKt.HomePreview --output=build/previews",
            "android profiler systemtrace start --package=<package>"])
        for line in lines:
            self.assertEqual(android_command_errors(line), [], line)
        self.assertEqual(android_command_errors("android --no-metrics preveiw render :app"),
                         ["unknown subcommand preveiw"])
        self.assertEqual(android_command_errors("android -v --sdk=<path> preview rendr :app"),
                         ["unknown subcommand rendr"])
        continued = android_command_lines(
            "```\nandroid preview render :app \\\n  --made-up-flag\n```\n")
        self.assertEqual(continued, ["android preview render :app --made-up-flag"])
        self.assertEqual(android_command_errors(continued[0]),
                         ["unknown flag --made-up-flag"])


if __name__ == "__main__":
    unittest.main()
