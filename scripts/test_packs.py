#!/usr/bin/env python3
"""Tests for the optional capability packs: scripts/packs.py, the manifests
under packs/, the W14 isolation rules and `aat packs`.

Usage:
    python -m unittest scripts.test_packs

Standard library only. No network and no Claude session. Every enable and
disable runs against a temporary project and a temporary state directory;
the repository is never changed.
"""

import contextlib
import copy
import hashlib
import io
import json
import os
import shutil
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import boundaries  # noqa: E402
import inventory  # noqa: E402
import packs  # noqa: E402
import registry  # noqa: E402
import specialist_workflows  # noqa: E402

DEVICES = "pack-specialist-devices"
# Skill and agent text names the runnable entry point, never a bare `aat`
# command (AAT-STRUCT-115).
AAT_ENTRY = "python3 -I -B <toolkit>/scripts/aat.py"
OTHER = "pack-other"
PACK_ASSETS = {
    "pack-specialist-devices": ({"device-form-factor-reviewer"},
                                {"wear-compose-m3", "glance-canonical-layouts",
                                 "leanback-to-compose-tv-migration", "projected-hardware"}),
}


def manifests():
    found, problems = packs.load_all(ROOT)
    assert problems == [], problems
    return found


def with_other_pack(found):
    """found plus a synthetic second pack, OTHER, with its own prefix, credential
    and directories, for the W14 rules that compare packs with each other."""
    other = copy.deepcopy(found[DEVICES])
    other["id"] = OTHER
    other["isolation"].update(env_prefixes=["AAT_OTHER_"], credential_env=["AAT_OTHER_TOKEN"],
                              build_dirs=["build/aat-packs/%s/build" % OTHER],
                              cache_dirs=["build/aat-packs/%s/cache" % OTHER])
    found = dict(found)
    found[OTHER] = other
    return found


def platforms():
    return registry.load_routing(ROOT)["pack_platforms"]


def codes(found):
    return {p.code for p in found}


class RealPacksCase(unittest.TestCase):
    """The one pack in the repository, pack-specialist-devices."""

    def test_the_pack_exists_and_is_valid(self):
        self.assertEqual(packs.PACK_IDS, (DEVICES,))
        self.assertEqual(packs.pack_ids(ROOT), sorted(packs.PACK_IDS))
        self.assertEqual(packs.validate(ROOT, platforms=platforms()), [])

    def test_every_pack_is_off_by_default(self):
        for pack_id, manifest in manifests().items():
            with self.subTest(pack_id):
                self.assertIs(manifest["default_enabled"], False)

    def test_assets_match_the_expected_lists(self):
        for pack_id, manifest in manifests().items():
            with self.subTest(pack_id):
                agents, skills = PACK_ASSETS[pack_id]
                self.assertEqual({a["name"] for a in manifest["agents"]}, agents)
                self.assertEqual({s["name"] for s in manifest["skills"]}, skills)
                for path in packs.asset_paths(manifest, pack_id):
                    self.assertTrue((ROOT / path).is_file(), path)

    def test_tool_permissions_are_least_privilege(self):
        for pack_id, manifest in manifests().items():
            with self.subTest(pack_id):
                permissions = manifest["tool_permissions"]
                self.assertLessEqual(set(permissions["allowed"]), set(packs.READ_ONLY_TOOLS))
                self.assertLessEqual(set(packs.REQUIRED_DENIED), set(permissions["denied"]))

    def test_license_provenance(self):
        for pack_id, manifest in manifests().items():
            with self.subTest(pack_id):
                provenance = manifest["provenance"]
                self.assertEqual(provenance["license"], "Apache-2.0")
                self.assertEqual(provenance["origin"], "original")
                self.assertEqual(provenance["third_party_licenses"], [])
                self.assertIs(provenance["notice_required"], False)
                self.assertTrue(provenance["attribution"].strip())

    def test_every_pack_declares_w14_and_forbids_core_credentials(self):
        for pack_id, manifest in manifests().items():
            with self.subTest(pack_id):
                self.assertIn("W14", manifest["workflows"])
                isolation = manifest["isolation"]
                self.assertLessEqual(set(packs.CORE_CREDENTIAL_ENV),
                                     set(isolation["forbidden_env"]))
                self.assertLessEqual(set(packs.CORE_FORBIDDEN_PATHS),
                                     set(isolation["forbidden_paths"]))
                for directory in isolation["build_dirs"] + isolation["cache_dirs"]:
                    self.assertTrue(directory.startswith("build/aat-packs/%s/" % pack_id))

    def test_platforms_match_the_discovery_routing(self):
        routing = platforms()
        for pack_id, manifest in manifests().items():
            with self.subTest(pack_id):
                self.assertEqual(sorted(manifest["platforms"]), sorted(routing[pack_id]))

    def test_no_isolation_problem_across_packs(self):
        self.assertEqual(packs.check_isolation(manifests()), [])


class CoreExclusionCase(unittest.TestCase):
    """The core install ships no pack asset."""

    def test_plugin_manifest_names_no_pack_path(self):
        data = json.loads((ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8"))
        self.assertEqual(data["skills"], "./.claude/skills/")
        for agent in data["agents"]:
            self.assertTrue(agent.startswith("./.claude/agents/"), agent)
        self.assertEqual(packs.core_exclusion_problems(ROOT), [])

    def test_no_pack_asset_is_in_the_core_directories(self):
        core_agents = {p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")}
        core_skills = {p.name for p in (ROOT / ".claude" / "skills").iterdir() if p.is_dir()}
        for pack_id, (agents, skills) in PACK_ASSETS.items():
            with self.subTest(pack_id):
                self.assertEqual(agents & core_agents, set())
                self.assertEqual(skills & core_skills, set())

    def test_a_pack_path_in_the_plugin_manifest_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "packs", root / "packs")
            (root / ".claude-plugin").mkdir()
            data = json.loads((ROOT / ".claude-plugin" / "plugin.json")
                              .read_text(encoding="utf-8"))
            data["agents"].append("./packs/%s/agents/device-form-factor-reviewer.md" % DEVICES)
            (root / ".claude-plugin" / "plugin.json").write_text(json.dumps(data),
                                                                 encoding="utf-8")
            self.assertIn("the plugin manifest names a pack path",
                          packs.core_exclusion_problems(root))

    def test_a_pack_asset_copied_into_core_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            root = Path(tmp)
            shutil.copytree(ROOT / "packs", root / "packs")
            shutil.copytree(ROOT / ".claude-plugin", root / ".claude-plugin")
            (root / ".claude" / "skills" / "wear-compose-m3").mkdir(parents=True)
            self.assertTrue(any("wear-compose-m3" in p
                                for p in packs.core_exclusion_problems(root)))


class PackWiringCase(unittest.TestCase):
    """The agent wiring catalog keeps the pack boundary (AAT-STRUCT-130): an
    optional pack is never required by a core agent, its skills stay with
    its own agents, and pack availability stays with pack.json."""

    def setUp(self):
        self.wiring = registry.load_wiring(ROOT)
        self.document = inventory.load(ROOT / inventory.CATALOG_PATH)
        self.routing = registry.load_routing(ROOT)
        self.catalog = registry.Wiring(self.wiring, self.document, self.routing)

    def boundary(self, change):
        wiring = copy.deepcopy(self.wiring)
        change(wiring)
        return [p for p in registry.check_wiring(wiring, self.document, self.routing)
                if p.code == "boundary"]

    @staticmethod
    def record(wiring, skill):
        return next(r for r in wiring["skills"] if r["skill"] == skill)

    def test_pack_skills_are_preloaded_only_by_their_own_agent(self):
        for pack_id, (agents, skills) in PACK_ASSETS.items():
            manifest = manifests()[pack_id]
            self.assertEqual({a["name"] for a in manifest["agents"]}, agents)
            for skill in skills:
                with self.subTest(pack=pack_id, skill=skill):
                    self.assertEqual({r.get("agent") for r in self.catalog.routes(skill)},
                                     agents)
            for agent in agents:
                self.assertEqual(set(self.catalog.preloads(agent)), skills)

    def test_core_agents_need_no_disabled_pack(self):
        self.assertIs(manifests()[DEVICES]["default_enabled"], False)
        pack_agents = set().union(*(a for a, _ in PACK_ASSETS.values()))
        pack_skills = set().union(*(s for _, s in PACK_ASSETS.values()))
        core = [a for a in self.catalog.agents if a not in pack_agents]
        self.assertEqual(len(core), 16)
        for agent in core:
            with self.subTest(agent=agent):
                self.assertEqual(set(self.catalog.skills_of(agent)) & pack_skills, set())
                self.assertEqual(set(self.catalog.downstream(agent)) & pack_agents, set())
        for skill in self.catalog.skills:
            if skill not in pack_skills:
                self.assertNotIn(self.catalog.primary(skill).get("agent"), pack_agents)

    def test_a_pack_agent_may_consume_core_skills_conditionally(self):
        reviewer = "device-form-factor-reviewer"
        self.assertEqual(self.catalog.skills_of(reviewer, "conditional"),
                         ["adaptive", "platform"])
        self.assertEqual(self.catalog.downstream(reviewer), ["ui-impl", "test-engineer"])

    def test_prohibited_pack_references_are_boundary_problems(self):
        cases = {
            "core agent preloads a pack skill": lambda w: self.record(
                w, "wear-compose-m3")["secondary"].append(
                {"agent": "android-developer", "mode": "preloaded"}),
            "core agent conditionally consumes a pack skill": lambda w: self.record(
                w, "leanback-to-compose-tv-migration")["secondary"].append(
                {"agent": "ui-impl", "mode": "conditional"}),
            "pack skill as a workflow": lambda w: self.record(w, "projected-hardware").update(
                primary={"workflow": "main-session-orchestration", "mode": "workflow"}),
            "core skill owned by a pack agent": lambda w: self.record(w, "material3").update(
                primary={"agent": "device-form-factor-reviewer", "mode": "conditional"}),
            "core agent recommends a pack agent": lambda w: next(
                a for a in w["agents"] if a["agent"] == "android-reviewer")[
                "recommendedDownstream"].append("device-form-factor-reviewer"),
        }
        self.assertEqual(self.boundary(lambda w: None), [])
        for name, change in cases.items():
            with self.subTest(case=name):
                self.assertEqual(len(self.boundary(change)), 1)

    def test_catalog_does_not_repeat_pack_metadata(self):
        text = (ROOT / registry.WIRING_PATH).read_text(encoding="utf-8")
        for word in (DEVICES, "default_enabled", "tool_permissions", "isolation"):
            self.assertNotIn(word, text)


class ManifestCase(unittest.TestCase):
    """check_manifest() on mutated copies of a real manifest."""

    def setUp(self):
        self.original = manifests()[DEVICES]
        self.manifest = copy.deepcopy(self.original)

    def check(self, **kwargs):
        return packs.check_manifest(self.manifest, DEVICES, **kwargs)

    def assert_code(self, code):
        found = self.check()
        self.assertIn(code, codes(found), found)
        return found

    def test_the_real_manifest_is_clean(self):
        self.assertEqual(self.check(toolkit_root=ROOT, platforms=platforms()[DEVICES]), [])

    def test_default_enabled_must_be_false(self):
        for value in (True, None, "false", 0):
            with self.subTest(value=value):
                self.manifest = copy.deepcopy(self.original)
                self.manifest["default_enabled"] = value
                self.assert_code("default")

    def test_schema_problems(self):
        for mutate in (lambda m: m.pop("targets"), lambda m: m.update(extra=1),
                       lambda m: m.update(schema_version=2), lambda m: m.update(version="1"),
                       lambda m: m.update(name=" "), lambda m: m.update(platforms=["Wear"])):
            with self.subTest():
                self.manifest = copy.deepcopy(self.original)
                mutate(self.manifest)
                self.assert_code("schema")

    def test_id_must_match_the_directory(self):
        self.manifest["id"] = OTHER
        self.assert_code("id")

    def test_platforms_must_match_the_routing(self):
        self.manifest["platforms"] = ["wear"]
        found = self.check(platforms=["android", "wear"])
        self.assertIn("schema", codes(found))

    def test_write_or_command_tools_are_refused(self):
        for mutate in (lambda m: m["tool_permissions"]["allowed"].append("Bash"),
                       lambda m: m["tool_permissions"]["denied"].remove("Write"),
                       lambda m: m["tool_permissions"]["denied"].append("Read"),
                       lambda m: m.update(tool_permissions={"allowed": ["Read"]})):
            with self.subTest():
                self.manifest = copy.deepcopy(self.original)
                mutate(self.manifest)
                self.assert_code("permissions")

    def test_license_provenance_is_required(self):
        for mutate in (lambda m: m["provenance"].pop("license"),
                       lambda m: m["provenance"].update(license=""),
                       lambda m: m["provenance"].update(origin="planned"),
                       lambda m: m["provenance"].pop("attribution"),
                       lambda m: m["provenance"].update(origin="adapted"),
                       lambda m: m["provenance"].update(third_party_licenses=[
                           {"name": "x", "license": "MIT", "source": "y"}]),
                       lambda m: m["provenance"].update(third_party_licenses=[{"name": "x"}]),
                       lambda m: m["provenance"].update(notice_required="no")):
            with self.subTest():
                self.manifest = copy.deepcopy(self.original)
                mutate(self.manifest)
                self.assert_code("provenance")

    def test_third_party_content_with_a_notice_is_accepted(self):
        self.manifest["provenance"].update(origin="adapted", notice_required=True,
                                           third_party_licenses=[
                                               {"name": "x", "license": "MIT", "source": "y"}])
        self.assertNotIn("provenance", codes(self.check()))

    def test_isolation_rules(self):
        isolation = self.original["isolation"]
        cases = {
            "core credential not forbidden": lambda i: i["forbidden_env"].remove(
                "ANDROID_KEY_PASSWORD"),
            "core file not forbidden": lambda i: i["forbidden_paths"].remove("local.properties"),
            "build dir of another pack": lambda i: i.update(
                build_dirs=["build/aat-packs/%s/build" % OTHER]),
            "build dir outside the pack": lambda i: i.update(build_dirs=["app/build"]),
            "escaping build dir": lambda i: i.update(cache_dirs=["../outside"]),
            "prefix that passes on a core credential": lambda i: i["env_prefixes"].append(
                "ANDROID_"),
            "credential outside the prefixes": lambda i: i["credential_env"].append("GH_TOKEN"),
            "credential also forbidden": lambda i: i.update(
                credential_env=["AAT_DEVICES_TOKEN"],
                forbidden_env=i["forbidden_env"] + ["AAT_DEVICES_TOKEN"]),
            "lower-case variable": lambda i: i["env_prefixes"].append("aat_devices_"),
            "missing key": lambda i: i.pop("cache_dirs"),
        }
        self.assertEqual(isolation["credential_env"], [])
        for name, mutate in cases.items():
            with self.subTest(name):
                self.manifest = copy.deepcopy(self.original)
                mutate(self.manifest["isolation"])
                self.assert_code("isolation")

    def test_workflows_need_w14(self):
        for value in (["W08"], ["W8"], [], "W14"):
            with self.subTest(value=value):
                self.manifest = copy.deepcopy(self.original)
                self.manifest["workflows"] = value
                self.assert_code("workflow")

    def test_asset_entries(self):
        for mutate in (lambda m: m["agents"][0].update(path="agents/other.md"),
                       lambda m: m["agents"][0].update(name="Bad_Name"),
                       lambda m: m["skills"][0].update(capabilities=["XX-1"]),
                       lambda m: m["agents"].append(dict(m["agents"][0]))):
            with self.subTest():
                self.manifest = copy.deepcopy(self.original)
                mutate(self.manifest)
                self.assertIn("asset", codes(self.check()))
        self.manifest = copy.deepcopy(self.original)
        self.manifest["skills"] = []
        self.assert_code("schema")


class AssetFilesCase(unittest.TestCase):
    """Asset checks against the files of a copied toolkit."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        shutil.copytree(ROOT / "packs", self.root / "packs")
        self.base = self.root / "packs" / DEVICES

    def tearDown(self):
        self._tmp.cleanup()

    def problems(self):
        manifest, _ = packs.load_manifest(self.root, DEVICES)
        return packs.check_manifest(manifest, DEVICES, self.root)

    def test_copy_is_clean(self):
        self.assertEqual(self.problems(), [])

    def test_missing_asset(self):
        (self.base / "skills" / "wear-compose-m3" / "SKILL.md").unlink()
        self.assertIn("asset", codes(self.problems()))

    def test_unlisted_asset(self):
        (self.base / "agents" / "extra.md").write_text(
            "---\nname: extra\ndescription: x\ntools: Read\n---\nbody\n", encoding="utf-8")
        found = self.problems()
        self.assertTrue(any("not listed" in p.message for p in found), found)

    def test_agent_tool_outside_the_manifest(self):
        path = self.base / "agents" / "device-form-factor-reviewer.md"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "tools: Read, Glob, Grep", "tools: Read, Glob, Grep, Bash", 1), encoding="utf-8")
        self.assertIn("permissions", codes(self.problems()))

    def test_frontmatter_name_must_match(self):
        path = self.base / "skills" / "wear-compose-m3" / "SKILL.md"
        path.write_text(path.read_text(encoding="utf-8").replace(
            "name: wear-compose-m3", "name: wear-other", 1), encoding="utf-8")
        self.assertIn("asset", codes(self.problems()))

    def test_malformed_manifest(self):
        (self.base / "pack.json").write_text('{"id": "%s", "id": "x"}' % DEVICES,
                                             encoding="utf-8")
        manifest, found = packs.load_manifest(self.root, DEVICES)
        self.assertIsNone(manifest)
        self.assertEqual(codes(found), {"json"})


class CatalogTraceabilityCase(unittest.TestCase):
    """Every pack capability maps to its real asset inside packs/<pack-id>/."""

    def setUp(self):
        self.document = inventory.load(ROOT / inventory.CATALOG_PATH)

    def test_real_catalog_and_manifests_agree(self):
        self.assertEqual(packs.catalog_problems(self.document, manifests()), [])

    def test_every_pack_entry_is_listed_by_its_manifest(self):
        listed = {}
        for pack_id, manifest in manifests().items():
            for capability, name in packs.capabilities_of(manifest).items():
                listed[capability] = pack_id
        for entry in self.document["capabilities"]:
            if entry["pack"] in packs.PACK_IDS:
                with self.subTest(entry["id"]):
                    self.assertEqual(listed.get(entry["id"]), entry["pack"])
                    self.assertEqual(entry["status"], "implemented")
                    self.assertTrue(entry["asset_path"].startswith("packs/%s/" % entry["pack"]))

    def test_wrong_asset_path_is_reported(self):
        entry = next(e for e in self.document["capabilities"] if e["id"] == "SK-186")
        entry["asset_path"] = ".claude/skills/wear-compose-m3/SKILL.md"
        found = packs.catalog_problems(self.document, manifests())
        self.assertTrue(any("SK-186" in p.message for p in found), found)

    def test_entry_of_another_pack_is_reported(self):
        manifest = copy.deepcopy(manifests())
        manifest[DEVICES]["skills"][0]["capabilities"].append("SK-160")
        found = packs.catalog_problems(self.document, manifest)
        self.assertTrue(any("belongs to core-android" in p.message for p in found), found)

    def test_unlisted_pack_entry_is_reported(self):
        manifest = copy.deepcopy(manifests())
        skills = manifest[DEVICES]["skills"]
        manifest[DEVICES]["skills"] = [s for s in skills if s["name"] != "projected-hardware"]
        found = packs.catalog_problems(self.document, manifest)
        self.assertTrue(any("SK-153 is not listed" in p.message for p in found), found)


class IsolationCase(unittest.TestCase):
    """W14: credentials, environment variables and build directories."""

    def setUp(self):
        self.manifests = with_other_pack(copy.deepcopy(manifests()))

    def test_the_real_pack_and_a_second_pack_are_isolated(self):
        self.assertEqual(packs.check_isolation(self.manifests), [])

    def test_overlapping_prefixes_are_reported(self):
        self.manifests[DEVICES]["isolation"]["env_prefixes"].append("AAT_OTHER_")
        self.assertIn("isolation", codes(packs.check_isolation(self.manifests)))

    def test_prefix_leaking_another_packs_credential_is_reported(self):
        self.manifests[DEVICES]["isolation"]["env_prefixes"].append("AAT_OTHER_TOK")
        found = packs.check_isolation(self.manifests)
        self.assertTrue(any("AAT_OTHER_TOKEN" in p.message for p in found), found)

    def test_shared_build_directories_are_reported(self):
        self.manifests[OTHER]["isolation"]["cache_dirs"] = list(
            self.manifests[DEVICES]["isolation"]["build_dirs"])
        found = packs.check_isolation(self.manifests)
        self.assertTrue(any("overlaps" in p.message for p in found), found)

    def test_core_build_directory_is_reported(self):
        self.manifests[DEVICES]["isolation"]["build_dirs"] = ["build"]
        found = packs.check_isolation(self.manifests)
        self.assertTrue(any("core Android build directory" in p.message for p in found))

    def test_scoped_environment_withholds_core_and_other_credentials(self):
        environ = {"PATH": "x", "HOME": "x", "AAT_DEVICES_FLAG": "x",
                   "AAT_OTHER_TOKEN": "x", "AAT_OTHER_FLAG": "x",
                   "ANDROID_KEY_PASSWORD": "x", "UNRELATED": "x"}
        passed, withheld = packs.scoped_environment(DEVICES, self.manifests, environ)
        self.assertEqual(passed, ["AAT_DEVICES_FLAG", "HOME", "PATH"])
        self.assertEqual(withheld, ["AAT_OTHER_TOKEN", "ANDROID_KEY_PASSWORD"])
        passed, withheld = packs.scoped_environment(OTHER, self.manifests, environ)
        self.assertEqual(passed, ["AAT_OTHER_FLAG", "AAT_OTHER_TOKEN", "HOME", "PATH"])
        self.assertEqual(withheld, ["ANDROID_KEY_PASSWORD"])

    def test_report_names_no_value(self):
        environ = {"AAT_OTHER_TOKEN": "zq7", "PATH": "x"}
        report = packs.isolation_report(self.manifests, [DEVICES], environ)
        self.assertTrue(report["ok"])
        self.assertEqual(report["strayCredentials"],
                         [{"pack": OTHER, "variable": "AAT_OTHER_TOKEN"}])
        self.assertNotIn("zq7", json.dumps(report))

    def test_report_on_a_broken_manifest_set(self):
        self.manifests[DEVICES]["isolation"]["env_prefixes"].append("AAT_OTHER_")
        report = packs.isolation_report(self.manifests, [], {})
        self.assertFalse(report["ok"])

    def test_linked_build_directory_is_reported(self):
        with tempfile.TemporaryDirectory() as tmp:
            project = Path(tmp) / "project"
            (project / "build" / "aat-packs" / DEVICES).mkdir(parents=True)
            shared = Path(tmp) / "shared"
            shared.mkdir()
            try:
                os.symlink(str(shared), str(project / "build" / "aat-packs" / DEVICES
                                            / "build"), target_is_directory=True)
            except (OSError, NotImplementedError):
                self.skipTest("cannot create symbolic links here")
            report = packs.isolation_report(self.manifests, [DEVICES], {}, project)
            self.assertFalse(report["ok"])
            states = {d["path"]: d["state"] for d in report["packs"][0]["directories"]}
            self.assertEqual(states["build/aat-packs/%s/build" % DEVICES], "link")

    def test_forbidden_paths(self):
        devices = self.manifests[DEVICES]
        self.assertTrue(packs.matches_forbidden_path("app/release.jks", devices))
        self.assertTrue(packs.matches_forbidden_path("local.properties", devices))
        self.assertTrue(packs.matches_forbidden_path("wear/upload.keystore", devices))
        self.assertFalse(packs.matches_forbidden_path("wear/build.gradle.kts", devices))


class LifecycleCase(unittest.TestCase):
    """Opt-in enable, status and disable against a temporary project."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "project"
        self.project.mkdir()
        self.state = Path(self._tmp.name) / "state" / packs.STATE_NAME

    def tearDown(self):
        self._tmp.cleanup()

    def files(self):
        return sorted(p.relative_to(self.project).as_posix()
                      for p in self.project.rglob("*") if p.is_file())

    def test_nothing_is_enabled_by_default(self):
        self.assertEqual(packs.enabled_packs(packs.load_state(self.state)), [])
        rows = packs.status(ROOT, self.project, self.state)
        self.assertEqual({r["pack"] for r in rows}, set(packs.PACK_IDS))
        self.assertFalse(any(r["enabled"] for r in rows))
        self.assertEqual(self.files(), [])

    def test_dry_run_changes_nothing(self):
        report = packs.enable(ROOT, self.project, DEVICES, self.state, dry_run=True)
        self.assertEqual({c["action"] for c in report["changes"]}, {"create"})
        self.assertEqual(self.files(), [])
        self.assertFalse(self.state.exists())

    def test_enable_status_disable(self):
        report = packs.enable(ROOT, self.project, DEVICES, self.state,
                              clock=lambda: "2026-12-20T00:00:00Z")
        self.assertTrue(report["enabled"])
        self.assertEqual(self.files(), [".claude/agents/device-form-factor-reviewer.md",
                                        ".claude/skills/glance-canonical-layouts/SKILL.md",
                                        ".claude/skills/leanback-to-compose-tv-migration/SKILL.md",
                                        ".claude/skills/projected-hardware/SKILL.md",
                                        ".claude/skills/wear-compose-m3/SKILL.md"])
        self.assertEqual((self.project / ".claude/skills/wear-compose-m3/SKILL.md").read_bytes(),
                         (ROOT / "packs" / DEVICES / "skills/wear-compose-m3/SKILL.md")
                         .read_bytes())
        state = json.loads(self.state.read_text(encoding="utf-8"))
        self.assertEqual(state["packs"][DEVICES]["enabledAt"], "2026-12-20T00:00:00Z")
        self.assertEqual(packs.enabled_packs(state), [DEVICES])
        again = packs.enable(ROOT, self.project, DEVICES, self.state)
        self.assertEqual({c["action"] for c in again["changes"]}, {"unchanged"})
        rows = {r["pack"]: r for r in packs.status(ROOT, self.project, self.state)}
        self.assertEqual({f["state"] for f in rows[DEVICES]["files"]}, {"ok"})
        report = packs.disable(self.project, DEVICES, self.state)
        self.assertEqual({c["action"] for c in report["changes"]}, {"remove"})
        self.assertEqual(self.files(), [])
        self.assertEqual(packs.enabled_packs(packs.load_state(self.state)), [])

    def test_disable_keeps_an_edited_file(self):
        packs.enable(ROOT, self.project, DEVICES, self.state)
        edited = self.project / ".claude/skills/wear-compose-m3/SKILL.md"
        edited.write_text(edited.read_text(encoding="utf-8") + "\nlocal note\n",
                          encoding="utf-8")
        rows = {r["pack"]: r for r in packs.status(ROOT, self.project, self.state)}
        self.assertIn("modified", {f["state"] for f in rows[DEVICES]["files"]})
        report = packs.disable(self.project, DEVICES, self.state)
        actions = {c["path"]: c["action"] for c in report["changes"]}
        self.assertEqual(actions[".claude/skills/wear-compose-m3/SKILL.md"], "kept-modified")
        self.assertEqual(self.files(), [".claude/skills/wear-compose-m3/SKILL.md"])

    def test_a_foreign_file_blocks_enable_and_nothing_is_written(self):
        foreign = self.project / ".claude" / "skills" / "wear-compose-m3" / "SKILL.md"
        foreign.parent.mkdir(parents=True)
        foreign.write_text("someone else's skill\n", encoding="utf-8")
        with self.assertRaises(packs.PackError):
            packs.enable(ROOT, self.project, DEVICES, self.state)
        self.assertEqual(self.files(), [".claude/skills/wear-compose-m3/SKILL.md"])
        self.assertFalse(self.state.exists())

    def test_disable_leaves_the_project_s_own_assets(self):
        own = self.project / ".claude" / "agents" / "app-reviewer.md"
        own.parent.mkdir(parents=True)
        own.write_text("the project's own agent\n", encoding="utf-8")
        packs.enable(ROOT, self.project, DEVICES, self.state)
        self.assertEqual(packs.enabled_packs(packs.load_state(self.state)), [DEVICES])
        packs.disable(self.project, DEVICES, self.state)
        self.assertEqual(self.files(), [".claude/agents/app-reviewer.md"])

    def test_a_skill_is_copied_with_its_supporting_files(self):
        toolkit = Path(self._tmp.name) / "toolkit"
        shutil.copytree(ROOT / "packs", toolkit / "packs")
        extra = toolkit / "packs" / DEVICES / "skills/wear-compose-m3/references/notes.md"
        extra.parent.mkdir()
        extra.write_text("notes\n", encoding="utf-8")
        packs.enable(toolkit, self.project, DEVICES, self.state)
        self.assertTrue((self.project / ".claude/skills/wear-compose-m3/references/notes.md")
                        .is_file())
        packs.disable(self.project, DEVICES, self.state)
        self.assertEqual(self.files(), [])
        self.assertFalse((self.project / ".claude/skills/wear-compose-m3").exists())

    def test_unknown_pack_and_disabled_pack(self):
        with self.assertRaises(packs.PackError):
            packs.enable(ROOT, self.project, "pack-windows", self.state)
        report = packs.disable(self.project, DEVICES, self.state)
        self.assertEqual(report["changes"], [])

    def test_unusable_state_files(self):
        self.state.parent.mkdir(parents=True)
        for text in ("{", '{"schemaVersion": 2, "packs": {}}', "[]"):
            with self.subTest(text=text):
                self.state.write_text(text, encoding="utf-8")
                with self.assertRaises(packs.PackError):
                    packs.load_state(self.state)

    def test_tampered_state_cannot_reach_outside_claude(self):
        packs.enable(ROOT, self.project, DEVICES, self.state)
        outside = Path(self._tmp.name) / "outside.txt"
        outside.write_text("keep me\n", encoding="utf-8")
        inside = self.project / "app.txt"
        inside.write_text("keep me too\n", encoding="utf-8")
        digest = packs._sha256(b"keep me\n")
        good = json.loads(self.state.read_text(encoding="utf-8"))
        for path in ("../../outside.txt", "../outside.txt", outside.as_posix(),
                     "app.txt", ".claude/skills/../../app.txt", ".claude/agents/./x.md",
                     "C:/outside.txt", ".claude\\agents\\x.md", None):
            with self.subTest(path=path):
                state = json.loads(json.dumps(good))
                state["packs"][DEVICES]["files"].append({"path": path, "sha256": digest})
                self.state.write_text(json.dumps(state), encoding="utf-8")
                with self.assertRaises(packs.PackError):
                    packs.load_state(self.state)
                with self.assertRaises(packs.PackError):
                    packs.status(ROOT, self.project, self.state)
                with self.assertRaises(packs.PackError):
                    packs.disable(self.project, DEVICES, self.state)
                self.assertTrue(outside.is_file())
                self.assertTrue(inside.is_file())
                self.assertEqual(json.loads(self.state.read_text(encoding="utf-8")), state)
        state = json.loads(json.dumps(good))
        state["packs"][DEVICES]["files"][0]["sha256"] = "not a digest"
        self.state.write_text(json.dumps(state), encoding="utf-8")
        with self.assertRaises(packs.PackError):
            packs.load_state(self.state)

    def test_a_tracked_path_through_a_link_is_neither_hashed_nor_removed(self):
        if not hasattr(os, "symlink"):
            self.skipTest("no symlink support")
        packs.enable(ROOT, self.project, DEVICES, self.state)
        outside = Path(self._tmp.name) / "elsewhere"
        outside.mkdir()
        victim = outside / "SKILL.md"
        victim.write_bytes((self.project / ".claude/skills/wear-compose-m3/SKILL.md")
                           .read_bytes())
        shutil.rmtree(self.project / ".claude/skills/wear-compose-m3")
        try:
            os.symlink(outside, self.project / ".claude/skills/wear-compose-m3",
                       target_is_directory=True)
        except OSError:
            self.skipTest("symlinks are not permitted here")
        rows = {r["pack"]: r for r in packs.status(ROOT, self.project, self.state)}
        states = {f["path"]: f["state"] for f in rows[DEVICES]["files"]}
        self.assertEqual(states[".claude/skills/wear-compose-m3/SKILL.md"], "link")
        report = packs.disable(self.project, DEVICES, self.state)
        actions = {c["path"]: c["action"] for c in report["changes"]}
        self.assertEqual(actions[".claude/skills/wear-compose-m3/SKILL.md"], "kept-link")
        self.assertTrue(victim.is_file())

    def test_default_state_path(self):
        self.assertEqual(packs.state_path(self.project),
                         self.project / ".aat" / "packs.json")
        self.assertEqual(packs.state_path(self.project, "elsewhere"),
                         Path("elsewhere") / "packs.json")


class CommandLineCase(unittest.TestCase):
    """aat packs, in process."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name)

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(["packs"] + [str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def json_of(self, *args):
        code, out, err = self.run_aat(*args, "--format", "json")
        return code, (json.loads(out) if out else None), err

    def test_list_and_info(self):
        code, body, _ = self.json_of("list", "--root", self.project)
        self.assertEqual((code, body["tool"], body["ok"]), (0, "aat packs", True))
        self.assertEqual([p["id"] for p in body["packs"]], sorted(packs.PACK_IDS))
        self.assertFalse(any(p["enabled"] or p["defaultEnabled"] for p in body["packs"]))
        code, body, _ = self.json_of("info", DEVICES, "--root", self.project)
        self.assertEqual(code, 0)
        self.assertEqual(body["pack"]["capabilities"],
                         {"AG-052": "device-form-factor-reviewer", "SK-185": "wear-compose-m3",
                          "SK-186": "wear-compose-m3", "SK-072": "glance-canonical-layouts",
                          "SK-071": "glance-canonical-layouts",
                          "SK-111": "leanback-to-compose-tv-migration",
                          "SK-153": "projected-hardware"})
        self.assertEqual(body["pack"]["provenance"]["license"], "Apache-2.0")

    def test_enable_status_disable_with_the_default_state(self):
        code, out, _ = self.run_aat("enable", "pack-specialist-devices", "--root", self.project)
        self.assertEqual(code, 0)
        self.assertIn("create .claude/skills/wear-compose-m3/SKILL.md", out)
        self.assertTrue((self.project / ".aat" / "packs.json").is_file())
        code, body, _ = self.json_of("status", "--root", self.project)
        self.assertEqual(code, 0)
        enabled = [p["pack"] for p in body["packs"] if p["enabled"]]
        self.assertEqual(enabled, ["pack-specialist-devices"])
        code, _, _ = self.run_aat("disable", "pack-specialist-devices", "--root", self.project)
        self.assertEqual(code, 0)
        self.assertFalse((self.project / ".claude/skills/wear-compose-m3").exists())

    def test_state_dir_keeps_the_project_free_of_state(self):
        state_dir = self.project / "outside-state"
        code, _, _ = self.run_aat("enable", DEVICES, "--root", self.project,
                                  "--state-dir", state_dir, "--dry-run")
        self.assertEqual(code, 0)
        self.assertFalse(state_dir.exists())
        self.assertFalse((self.project / ".claude").exists())

    def test_validate(self):
        code, body, _ = self.json_of("validate", "--root", self.project)
        self.assertEqual((code, body["problems"]), (0, []))
        code, body, _ = self.json_of("validate", DEVICES, "--root", self.project)
        self.assertEqual((code, body["problems"]), (0, []))

    def test_usage_errors(self):
        for args, text in ((("enable", "--root", self.project), "needs a PACK"),
                           (("enable", "pack-windows", "--root", self.project), "unknown pack"),
                           (("list", "--root", self.project, "--dry-run"), "--dry-run")):
            with self.subTest(args=args):
                code, out, err = self.run_aat(*args)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(text, err)


# pack-specialist-devices asset by asset: name, kind, capability IDs, the
# installed path in a consumer project and a problem statement that routes to
# it first.
DEVICE_ASSETS = (
    ("device-form-factor-reviewer", "agent", ("AG-052",),
     ".claude/agents/device-form-factor-reviewer.md",
     "review foldable wear tv auto form factor support"),
    ("wear-compose-m3", "skill", ("SK-185", "SK-186"),
     ".claude/skills/wear-compose-m3/SKILL.md",
     "build a wear os watch app with compose material 3"),
    ("glance-canonical-layouts", "skill", ("SK-072", "SK-071"),
     ".claude/skills/glance-canonical-layouts/SKILL.md",
     "glance app widget canonical layout"),
    ("leanback-to-compose-tv-migration", "skill", ("SK-111",),
     ".claude/skills/leanback-to-compose-tv-migration/SKILL.md",
     "migrate a leanback tv app to compose for tv"),
    ("projected-hardware", "skill", ("SK-153",),
     ".claude/skills/projected-hardware/SKILL.md",
     "android xr projected glasses camera hardware"),
)
# Capabilities folded into another asset of the pack: (alias, canonical).
DEVICE_CONSOLIDATIONS = (("wear-widgets", "wear-compose-m3"),
                         ("glance-appwidget-updates-and-memory", "glance-canonical-layouts"))
# Capability IDs folded into another ID of the same asset (the routing
# catalog's consolidations): they resolve to the asset by "consolidation".
DEVICE_CONSOLIDATED_IDS = {"SK-186": "SK-185", "SK-071": "SK-072"}
# disable prunes each skill directory it empties but keeps .claude/skills
# itself, which enable created in a project that had no skills.
LEFTOVER_SKILLS_DIRECTORY = ".claude/skills"
CONSUMER_FILES = {
    "settings.gradle.kts": 'rootProject.name = "consumer"\n'
                           'include(":app", ":wear", ":tv")\n',
    "app/build.gradle.kts": 'plugins { id("com.android.application") }\n',
    "wear/build.gradle.kts": 'plugins { id("com.android.application") }\n',
    "tv/build.gradle.kts": 'plugins { id("com.android.application") }\n',
    ".claude/agents/app-reviewer.md": "the project's own agent\n",
}


def tree_digest(root):
    """{relative path: fingerprint} of everything below root: the sha256 of
    each file, "link -> <target>" for each symbolic link (never followed) and
    "empty directory" for each directory with no entries."""
    root = Path(root)
    if not root.exists():
        return {}
    out = {}
    for current, directories, files in os.walk(root, followlinks=False):
        base = Path(current)
        if base != root and not directories and not files:
            out[base.relative_to(root).as_posix()] = "empty directory"
        for name in directories + files:
            path = base / name
            relative = path.relative_to(root).as_posix()
            if path.is_symlink():
                out[relative] = "link -> %s" % os.readlink(path)
            elif name in files:
                out[relative] = hashlib.sha256(path.read_bytes()).hexdigest()
    return dict(sorted(out.items()))


class TreeDigestCase(unittest.TestCase):
    """The fingerprint the lifecycle cases use to detect leaks."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.root = Path(self._tmp.name)
        (self.root / "a.txt").write_text("a", encoding="utf-8")
        (self.root / "kept").mkdir()

    def tearDown(self):
        self._tmp.cleanup()

    def test_an_empty_directory_is_recorded(self):
        before = tree_digest(self.root)
        self.assertEqual(before["kept"], "empty directory")
        (self.root / "new" / "deeper").mkdir(parents=True)
        after = tree_digest(self.root)
        self.assertNotEqual(after, before)
        self.assertEqual(after["new/deeper"], "empty directory")
        self.assertNotIn("new", after)
        (self.root / "kept" / "file").write_text("x", encoding="utf-8")
        self.assertNotIn("kept", tree_digest(self.root))

    def test_file_contents_are_compared(self):
        before = tree_digest(self.root)
        (self.root / "a.txt").write_text("b", encoding="utf-8")
        self.assertNotEqual(tree_digest(self.root), before)

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are not available")
    def test_a_link_target_is_recorded_and_not_followed(self):
        try:
            os.symlink("a.txt", self.root / "link")
        except OSError as error:  # Windows without the privilege
            self.skipTest("cannot create a symbolic link: %s" % error)
        os.symlink("kept", self.root / "dirlink")
        (self.root / "kept" / "inner").write_text("x", encoding="utf-8")
        before = tree_digest(self.root)
        self.assertEqual(before["link"], "link -> a.txt")
        self.assertEqual(before["dirlink"], "link -> kept")
        self.assertNotIn("dirlink/inner", before)
        (self.root / "link").unlink()
        os.symlink("kept/inner", self.root / "link")
        self.assertEqual(tree_digest(self.root)["link"], "link -> kept/inner")


class SpecialistDevicesAssetsCase(unittest.TestCase):
    """Each of the four skills and the agent of pack-specialist-devices."""

    def setUp(self):
        self.manifest = manifests()[DEVICES]
        self.entries = {e["name"]: (kind, e) for kind, e in packs._assets(self.manifest)}

    def test_manifest_lists_every_asset_with_its_capabilities(self):
        self.assertEqual(set(self.entries), {a[0] for a in DEVICE_ASSETS})
        for name, kind, capabilities, _, _ in DEVICE_ASSETS:
            with self.subTest(name):
                listed_kind, entry = self.entries[name]
                self.assertEqual(listed_kind, kind + "s")
                self.assertEqual(sorted(entry["capabilities"]), sorted(capabilities))
        self.assertEqual(self.manifest["workflows"], ["W09", "W10", "W14"])

    def test_asset_files_declare_their_name_pack_and_isolation(self):
        base = ROOT / "packs" / DEVICES
        for name, kind, _, _, _ in DEVICE_ASSETS:
            with self.subTest(name):
                text = (base / self.entries[name][1]["path"]).read_text(encoding="utf-8")
                frontmatter = packs._frontmatter(text)
                self.assertEqual(frontmatter["name"], name)
                self.assertTrue(frontmatter["description"].strip())
                tools = frontmatter.get("tools" if kind == "agent" else "allowed-tools")
                self.assertLessEqual(set(packs._tools(tools)), set(packs.READ_ONLY_TOOLS))
                self.assertIn("%s packs enable %s --root ." % (AAT_ENTRY, DEVICES), text)
                self.assertIn("%s workflow-plan W14 --root ." % AAT_ENTRY, text)
                self.assertIn("Pack isolation (W14)", text)
                self.assertIn("Covers: %s" % name, text)
                self.assertNotIn("/Users/", text)
                self.assertNotIn("/home/", text)

    def test_tv_migration_names_the_w09_plan(self):
        path = ROOT / "packs" / DEVICES / "skills/leanback-to-compose-tv-migration/SKILL.md"
        self.assertIn("%s workflow-plan W09 --root . --input" % AAT_ENTRY,
                      path.read_text(encoding="utf-8"))

    def test_catalog_entries_point_into_the_pack(self):
        document = inventory.load(ROOT / inventory.CATALOG_PATH)
        by_id = {e["id"]: e for e in document["capabilities"]}
        for name, kind, capabilities, _, _ in DEVICE_ASSETS:
            for capability in capabilities:
                with self.subTest(capability):
                    entry = by_id[capability]
                    self.assertEqual((entry["kind"], entry["pack"], entry["status"]),
                                     (kind, DEVICES, "implemented"))
                    self.assertEqual(entry["asset_path"], "packs/%s/%s"
                                     % (DEVICES, self.entries[name][1]["path"]))


class SpecialistDevicesLifecycleCase(unittest.TestCase):
    """aat packs enable, status and disable of pack-specialist-devices in a
    consumer Android project, with the toolkit checked for leaks."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "consumer"
        for relative, text in CONSUMER_FILES.items():
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        self.toolkit_before = (tree_digest(ROOT / ".claude"), tree_digest(ROOT / "packs"),
                               tree_digest(ROOT / ".claude-plugin"))
        self.consumer_before = tree_digest(self.project)

    def tearDown(self):
        self._tmp.cleanup()
        self.assertEqual((tree_digest(ROOT / ".claude"), tree_digest(ROOT / "packs"),
                          tree_digest(ROOT / ".claude-plugin")), self.toolkit_before,
                         "the toolkit changed during a consumer lifecycle")

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def packs_json(self, *args):
        code, out, err = self.run_aat("packs", *args, "--root", self.project,
                                      "--format", "json")
        self.assertEqual(err, "")
        return code, json.loads(out)

    def pack_files(self):
        return sorted(p for p in tree_digest(self.project) if p not in self.consumer_before)

    def installed(self):
        return sorted(a[3] for a in DEVICE_ASSETS)

    def test_pack_specialists_are_routed_only_while_the_pack_is_enabled(self):
        # ORCH-06 pack boundary: the binder that aat orchestrate and aat vibe
        # build for the project follows the project's pack state.
        import runtime as rt
        reviewer = rt.ROLES["reviewer"]["outputKinds"]
        selection = ("device-form-factor-reviewer", ["wear-compose-m3"])

        def binder():
            self.assertIsNotNone(aat._binder(self.project))
            return aat._binder(self.project)

        def codes():
            return sorted({b["code"] for b in binder().check(*selection, reviewer)})

        self.assertEqual(registry.project_enabled_packs(self.project), ())
        self.assertEqual(codes(), ["disabled"])
        code, _ = self.packs_json("enable", DEVICES)
        self.assertEqual(code, 0)
        self.assertEqual(registry.project_enabled_packs(self.project), (DEVICES,))
        self.assertEqual(codes(), [])
        bound = binder().bind(*selection, reviewer)
        self.assertEqual([s["name"] for s in bound["skills"]], ["wear-compose-m3"])
        # The guidance is read from the toolkit's pack, not from the copy in
        # the project, so an edited copy cannot change what a session gets.
        self.assertEqual(bound["specialist"]["assetPath"],
                         "packs/%s/agents/device-form-factor-reviewer.md" % DEVICES)
        self.assertEqual(bound["specialist"]["sha256"], hashlib.sha256(
            (ROOT / bound["specialist"]["assetPath"]).read_bytes()).hexdigest())
        # A core specialist is unaffected by the pack in either state.
        self.assertEqual(binder().check("android-reviewer", [], reviewer), [])
        code, _ = self.packs_json("disable", DEVICES)
        self.assertEqual(code, 0)
        self.assertEqual(registry.project_enabled_packs(self.project), ())
        self.assertEqual(codes(), ["disabled"])
        self.assertEqual(binder().check("android-reviewer", [], reviewer), [])

    def test_dry_run_enable_lists_every_asset_and_writes_nothing(self):
        code, body = self.packs_json("enable", DEVICES, "--dry-run")
        self.assertEqual((code, body["dryRun"], body["enabled"]), (0, True, False))
        self.assertEqual(sorted(c["path"] for c in body["changes"]), self.installed())
        self.assertEqual({c["action"] for c in body["changes"]}, {"create"})
        self.assertEqual(tree_digest(self.project), self.consumer_before)
        self.assertFalse((self.project / ".aat").exists())

    def test_enable_installs_each_asset_byte_for_byte(self):
        code, body = self.packs_json("enable", DEVICES)
        self.assertEqual((code, body["enabled"]), (0, True))
        self.assertEqual(self.pack_files(), sorted(self.installed() + [".aat/packs.json"]))
        base = ROOT / "packs" / DEVICES
        entries = {e["name"]: e for _, e in packs._assets(manifests()[DEVICES])}
        for name, _, _, installed, _ in DEVICE_ASSETS:
            with self.subTest(name):
                self.assertEqual((self.project / installed).read_bytes(),
                                 (base / entries[name]["path"]).read_bytes())
        # The project's own files are untouched.
        for relative, digest in self.consumer_before.items():
            self.assertEqual(tree_digest(self.project)[relative], digest)
        code, body = self.packs_json("status")
        rows = {r["pack"]: r for r in body["packs"]}
        self.assertEqual(code, 0)
        self.assertTrue(rows[DEVICES]["enabled"])
        self.assertEqual(rows[DEVICES]["version"], manifests()[DEVICES]["version"])
        self.assertEqual({f["path"]: f["state"] for f in rows[DEVICES]["files"]},
                         {path: "ok" for path in self.installed()})
        code, body = self.packs_json("list")
        self.assertEqual([(p["id"], p["enabled"], p["defaultEnabled"]) for p in body["packs"]],
                         [(DEVICES, True, False)])

    def damage_two_assets(self):
        """Enable the pack, delete the agent and edit the TV skill."""
        self.packs_json("enable", DEVICES)
        agent = self.project / ".claude/agents/device-form-factor-reviewer.md"
        agent.unlink()
        tv = self.project / ".claude/skills/leanback-to-compose-tv-migration/SKILL.md"
        tv.write_text(tv.read_text(encoding="utf-8") + "\nlocal note\n", encoding="utf-8")
        return agent, tv

    def test_status_reports_a_missing_and_an_edited_asset(self):
        agent, tv = self.damage_two_assets()
        code, body = self.packs_json("status")
        states = {f["path"]: f["state"] for f in body["packs"][0]["files"]}
        self.assertEqual(code, 1)
        expected = {path: "ok" for path in self.installed()}
        expected[".claude/agents/device-form-factor-reviewer.md"] = "missing"
        expected[".claude/skills/leanback-to-compose-tv-migration/SKILL.md"] = "modified"
        self.assertEqual(states, expected)

    def test_enable_refuses_while_an_edited_asset_exists(self):
        agent, tv = self.damage_two_assets()
        edited = tv.read_bytes()
        state_file = packs.state_path(self.project)
        state_before = state_file.read_bytes()
        project_before = tree_digest(self.project)
        for options in (("--dry-run",), ()):
            with self.subTest(options=options):
                code, out, err = self.run_aat("packs", "enable", DEVICES, "--root",
                                              self.project, *options)
                self.assertEqual((code, out), (2, ""))
                self.assertIn(".claude/skills/leanback-to-compose-tv-migration/SKILL.md "
                              "exists and was not installed by %s; nothing was changed"
                              % DEVICES, err)
                # The edit is kept, the missing agent is not restored and the
                # recorded pack state is byte for byte the same.
                self.assertEqual(tv.read_bytes(), edited)
                self.assertFalse(agent.exists())
                self.assertEqual(state_file.read_bytes(), state_before)
                self.assertEqual(tree_digest(self.project), project_before)
        code, body = self.packs_json("status")
        self.assertEqual(code, 1)
        self.assertTrue(body["packs"][0]["enabled"])

    def test_enable_restores_missing_assets_once_the_edit_is_removed(self):
        agent, tv = self.damage_two_assets()
        tv.unlink()
        code, body = self.packs_json("enable", DEVICES)
        actions = {c["path"]: c["action"] for c in body["changes"]}
        self.assertEqual(code, 0)
        self.assertEqual(actions[".claude/agents/device-form-factor-reviewer.md"], "create")
        self.assertEqual(actions[".claude/skills/leanback-to-compose-tv-migration/SKILL.md"],
                         "create")
        for path in self.installed():
            if path not in (".claude/agents/device-form-factor-reviewer.md",
                            ".claude/skills/leanback-to-compose-tv-migration/SKILL.md"):
                self.assertEqual(actions[path], "unchanged", path)
        entries = {e["name"]: e for _, e in packs._assets(manifests()[DEVICES])}
        base = ROOT / "packs" / DEVICES
        for name, path in (("device-form-factor-reviewer", agent),
                           ("leanback-to-compose-tv-migration", tv)):
            self.assertEqual(path.read_bytes(), (base / entries[name]["path"]).read_bytes())
        code, body = self.packs_json("status")
        self.assertEqual(code, 0)
        self.assertEqual({f["state"] for f in body["packs"][0]["files"]}, {"ok"})

    def test_dry_run_disable_keeps_files_then_disable_removes_only_pack_files(self):
        self.packs_json("enable", DEVICES)
        code, body = self.packs_json("disable", DEVICES, "--dry-run")
        self.assertEqual((code, body["dryRun"]), (0, True))
        self.assertEqual({c["action"] for c in body["changes"]}, {"remove"})
        for installed in self.installed():
            self.assertTrue((self.project / installed).is_file(), installed)
        self.assertEqual(packs.enabled_packs(packs.load_state(packs.state_path(self.project))),
                         [DEVICES])
        code, body = self.packs_json("disable", DEVICES)
        self.assertEqual((code, body["enabled"]), (0, False))
        self.assertEqual(sorted(c["path"] for c in body["changes"]), self.installed())
        self.assertEqual(self.pack_files(), [".aat/packs.json", LEFTOVER_SKILLS_DIRECTORY])
        self.assertEqual(tree_digest(self.project)[LEFTOVER_SKILLS_DIRECTORY],
                         "empty directory")
        for relative, digest in self.consumer_before.items():
            self.assertEqual(tree_digest(self.project)[relative], digest)
        for name in ("wear-compose-m3", "glance-canonical-layouts",
                     "leanback-to-compose-tv-migration", "projected-hardware"):
            self.assertFalse((self.project / ".claude/skills" / name).exists(), name)
        code, body = self.packs_json("status")
        self.assertEqual((code, body["packs"][0]["enabled"], body["packs"][0]["files"]),
                         (0, False, []))
        code, body = self.packs_json("disable", DEVICES)
        self.assertEqual((code, body["changes"], body["note"]),
                         (0, [], "the pack was not enabled"))

    def test_enable_disable_enable_round_trip(self):
        for _ in range(2):
            code, body = self.packs_json("enable", DEVICES)
            self.assertEqual(code, 0)
            self.assertEqual({c["action"] for c in body["changes"]}, {"create"})
            code, _ = self.packs_json("disable", DEVICES)
            self.assertEqual(code, 0)
        self.assertEqual(self.pack_files(), [".aat/packs.json", LEFTOVER_SKILLS_DIRECTORY])

    def test_state_dir_outside_the_project(self):
        state_dir = Path(self._tmp.name) / "state"
        code, body = self.packs_json("enable", DEVICES, "--state-dir", state_dir)
        self.assertEqual(code, 0)
        self.assertEqual(self.pack_files(), self.installed())
        self.assertTrue((state_dir / packs.STATE_NAME).is_file())
        code, body = self.packs_json("status")
        self.assertFalse(body["packs"][0]["enabled"])  # the default state knows nothing
        code, body = self.packs_json("disable", DEVICES, "--state-dir", state_dir)
        self.assertEqual(code, 0)
        self.assertEqual(self.pack_files(), [LEFTOVER_SKILLS_DIRECTORY])

    def test_enable_never_writes_the_toolkit_claude_directory(self):
        core_agents = {p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")}
        core_skills = {p.name for p in (ROOT / ".claude" / "skills").iterdir() if p.is_dir()}
        self.packs_json("enable", DEVICES)
        names = {a[0] for a in DEVICE_ASSETS}
        self.assertEqual(names & (core_agents | core_skills), set())
        self.assertFalse((ROOT / ".claude/agents/device-form-factor-reviewer.md").exists())
        for name in names:
            self.assertFalse((ROOT / ".claude/skills" / name).exists(), name)
        self.assertEqual(packs.core_exclusion_problems(ROOT), [])
        plugin = (ROOT / ".claude-plugin" / "plugin.json").read_text(encoding="utf-8")
        self.assertNotIn("packs/", plugin)
        for name in names:
            self.assertNotIn(name, plugin)
        self.packs_json("disable", DEVICES)

    def test_enable_refuses_a_project_asset_of_the_same_name(self):
        own = self.project / ".claude/skills/projected-hardware/SKILL.md"
        own.parent.mkdir(parents=True)
        own.write_text("the project's own skill\n", encoding="utf-8")
        code, out, err = self.run_aat("packs", "enable", DEVICES, "--root", self.project)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("was not installed by %s" % DEVICES, err)
        self.assertEqual(own.read_text(encoding="utf-8"), "the project's own skill\n")
        self.assertFalse((self.project / ".claude/skills/wear-compose-m3").exists())
        self.assertFalse((self.project / ".aat").exists())


class SpecialistDevicesDiscoveryCase(unittest.TestCase):
    """Alias, ID and problem-statement routing to the pack assets."""

    @classmethod
    def setUpClass(cls):
        cls.registry = registry.Registry.from_root(ROOT)

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_names_ids_and_plugin_prefix_resolve(self):
        plugin = self.registry.plugin
        seen = set()
        for name, kind, capabilities, _, _ in DEVICE_ASSETS:
            queries = [(name, "canonical_name"), ("%s:%s" % (plugin, name), "canonical_name"),
                       ("/" + name, "canonical_name")]
            for capability in capabilities:
                how = "consolidation" if capability in DEVICE_CONSOLIDATED_IDS else "id"
                queries += [(capability, how), (capability.lower(), how)]
                seen.add(capability)
            for query, matched_by in queries:
                with self.subTest(query=query):
                    resolution = self.registry.resolve(query)
                    self.assertEqual(resolution.entry["canonical_name"], name)
                    self.assertEqual(resolution.entry["kind"], kind)
                    self.assertEqual(resolution.matched_by, matched_by)
        # Every capability ID of the pack was resolved, the second IDs of the
        # Wear (SK-186) and Glance (SK-071) skills included.
        self.assertEqual(seen, {"AG-052", "SK-185", "SK-186", "SK-072", "SK-071", "SK-111",
                                "SK-153"})
        self.assertEqual(seen, {c for e in packs._assets(manifests()[DEVICES])
                                for c in e[1]["capabilities"]})
        routing = registry.load_routing(ROOT)
        self.assertEqual({c["from"]: c["into"] for c in routing["consolidations"]
                          if c["from"] in seen}, DEVICE_CONSOLIDATED_IDS)

    def test_consolidated_capabilities_route_to_their_asset(self):
        for alias, canonical in DEVICE_CONSOLIDATIONS:
            with self.subTest(alias):
                resolution = self.registry.resolve(alias)
                self.assertEqual((resolution.entry["canonical_name"], resolution.matched_by),
                                 (canonical, "consolidation"))
                self.assertIn("use the canonical name '%s'" % canonical, resolution.notice)
                self.assertEqual(self.registry.search(alias)["results"][0]["canonical_name"],
                                 canonical)

    def test_problem_statements_route_first_to_the_pack_asset(self):
        for name, _, _, _, query in DEVICE_ASSETS:
            with self.subTest(query):
                top = self.registry.search(query, limit=3)["results"][0]
                self.assertEqual((top["canonical_name"], top["pack"]), (name, DEVICES))

    def test_invocation_names_the_enable_step(self):
        for name, kind, capabilities, _, _ in DEVICE_ASSETS:
            with self.subTest(name):
                row = self.registry.summary(self.registry.by_id[capabilities[0]])
                first = "aat packs enable %s --root <project>, then " % DEVICES
                self.assertTrue(row["invocation"].startswith(first), row["invocation"])
                self.assertEqual(row["invocation"].endswith("/" + name), kind == "skill")
                self.assertNotIn(self.registry.plugin + ":", row["invocation"])
                self.assertTrue(row["installed"])

    def test_pack_filter_and_platforms(self):
        rows = self.registry.browse(pack=DEVICES)
        self.assertEqual(sorted(r["canonical_name"] for r in rows),
                         sorted(a[0] for a in DEVICE_ASSETS))
        for row in rows:
            self.assertIn("android", row["platforms"])
        found = self.registry.search("wear tile complication", pack="core-android")
        self.assertNotIn("wear-compose-m3", [r["canonical_name"] for r in found["results"]])

    def test_find_and_show_from_the_command_line(self):
        code, out, err = self.run_aat("find", "--root", ROOT, "--format", "json",
                                      "--pack", DEVICES, "--all")
        body = json.loads(out)
        self.assertEqual((code, err, body["total"]), (0, "", len(DEVICE_ASSETS)))
        code, out, _ = self.run_aat("find", "--root", ROOT, "--format", "json", "--limit", "1",
                                    "migrate", "leanback", "to", "compose", "for", "tv")
        self.assertEqual(json.loads(out)["results"][0]["id"], "SK-111")
        code, out, _ = self.run_aat("show", "--root", ROOT, "--format", "json", "wear-widgets")
        selected = json.loads(out)["selected"]
        self.assertEqual((code, selected["id"], selected["available"]), (0, "SK-185", True))
        self.assertEqual(selected["asset_path"],
                         "packs/%s/skills/wear-compose-m3/SKILL.md" % DEVICES)
        self.assertIn("Covers: wear-compose-m3, wear-widgets.", selected["instructions"])
        self.assertEqual(selected["consolidates"], ["SK-186"])


class SpecialistDevicesWorkflowCase(unittest.TestCase):
    """W09, W10 and W14 plans for a consumer project with the pack enabled."""

    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.project = Path(self._tmp.name) / "consumer"
        for relative, text in CONSUMER_FILES.items():
            path = self.project / relative
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")

    def tearDown(self):
        self._tmp.cleanup()

    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def plan(self, workflow, *args):
        code, out, err = self.run_aat("workflow-plan", workflow, "--root", self.project,
                                      "--format", "json", *args)
        self.assertEqual(err, "")
        return code, json.loads(out)["plan"]

    def write(self, name, data):
        path = Path(self._tmp.name) / name
        path.write_text(json.dumps(data), encoding="utf-8")
        return path

    def test_w14_without_the_pack_reports_nothing_enabled(self):
        code, plan = self.plan("W14")
        self.assertEqual((code, plan["ok"], plan["enabled"], plan["packs"]), (0, True, [], []))

    def test_w14_scopes_the_environment_of_the_enabled_pack(self):
        self.run_aat("packs", "enable", DEVICES, "--root", self.project)
        environ = {"PATH": "/usr/bin", "HOME": "h", "AAT_DEVICES_AVD": "wear_round",
                   "ANDROID_KEY_PASSWORD": "zq7", "PLAY_SERVICE_ACCOUNT_JSON": "zq8",
                   "UNRELATED_TOKEN": "zq9"}
        with mock.patch.dict(os.environ, environ, clear=True):
            code, out, err = self.run_aat("workflow-plan", "W14", "--root", self.project,
                                          "--format", "json")
        self.assertEqual((code, err), (0, ""))
        for secret in ("zq7", "zq8", "zq9"):
            self.assertNotIn(secret, out)
        plan = json.loads(out)["plan"]
        self.assertEqual((plan["ok"], plan["enabled"]), (True, [DEVICES]))
        row = plan["packs"][0]
        self.assertEqual(row["passed"], ["AAT_DEVICES_AVD", "HOME", "PATH"])
        self.assertEqual(row["withheld"], ["ANDROID_KEY_PASSWORD", "PLAY_SERVICE_ACCOUNT_JSON"])
        self.assertEqual({d["path"]: d["state"] for d in row["directories"]},
                         {"build/aat-packs/%s/build" % DEVICES: "absent",
                          "build/aat-packs/%s/avd-cache" % DEVICES: "absent"})
        self.assertEqual(plan["routing"], {"agents": ["android-security-reviewer"],
                                           "skills": ["security-and-hardening"]})

    def test_w14_fails_when_a_pack_build_directory_is_a_link(self):
        self.run_aat("packs", "enable", DEVICES, "--root", self.project)
        parent = self.project / "build" / "aat-packs" / DEVICES
        parent.mkdir(parents=True)
        (parent / "build").mkdir()
        shared = Path(self._tmp.name) / "shared-cache"
        shared.mkdir()
        try:
            os.symlink(str(shared), str(parent / "avd-cache"), target_is_directory=True)
        except (OSError, NotImplementedError):
            self.skipTest("cannot create symbolic links here")
        code, plan = self.plan("W14")
        self.assertEqual((code, plan["ok"]), (1, False))
        states = {d["path"]: d["state"] for d in plan["packs"][0]["directories"]}
        self.assertEqual(states, {"build/aat-packs/%s/build" % DEVICES: "present",
                                  "build/aat-packs/%s/avd-cache" % DEVICES: "link"})

    def test_w09_stages_a_tv_library_migration(self):
        spec = self.write("migration.json", {"kind": "library", "from": "1.0.0",
                                             "to": "2.0.0", "modules": [":tv"]})
        code, plan = self.plan("W09", "--input", spec)
        self.assertEqual((code, plan["ok"], plan["kind"]), (0, True, "library"))
        self.assertEqual([s["stage"] for s in plan["stages"]], [0, 1])
        self.assertIn("./gradlew :tv:assembleDebug", plan["stages"][1]["gates"])
        self.assertIn("revert the stage 1 commit", plan["stages"][1]["rollback"])
        self.assertIn("deprecation-and-migration", plan["routing"]["skills"])
        direct = specialist_workflows.plan_w09(json.loads(spec.read_text(encoding="utf-8")))
        self.assertEqual(direct, plan)

    def test_w10_compares_wear_startup_with_remediation(self):
        perf = specialist_workflows.perfcompare
        env = {"os": "Linux", "python": "3.11.9", "device": "Wear OS emulator round",
               "abi": "x86_64", "buildVariant": "benchmark", "timestamp": "t"}
        name = "wearStartup.timeToInitialDisplayMs"
        base = perf.record("baseline", [{"name": name, "samples": [610, 605, 612, 608]}],
                           dict(env, gitSha="a" * 40))
        slow = perf.record("after", [{"name": name, "samples": [700, 705, 698, 702]}],
                           dict(env, gitSha="b" * 40))
        code, plan = self.plan("W10", "--input", self.write("w10.json", {"baseline": base,
                                                                          "candidate": slow}))
        self.assertEqual((code, plan["ok"], plan["verdict"]), (1, False, "fail"))
        self.assertEqual(plan["actions"][0]["metric"], name)
        self.assertTrue(any("Baseline Profile" in s for s in plan["actions"][0]["steps"]))
        fast = perf.record("after", [{"name": name, "samples": [540, 545, 538, 542]}],
                           dict(env, gitSha="b" * 40))
        code, plan = self.plan("W10", "--input", self.write("w10b.json", {"baseline": base,
                                                                           "candidate": fast}))
        self.assertEqual((code, plan["ok"], plan["verdict"], plan["actions"]),
                         (0, True, "pass", []))
        code, plan = self.plan("W10", "--input", self.write("w10c.json", {"baseline": base}))
        self.assertEqual((code, plan["phase"]), (0, "measure"))


class BoundaryCase(unittest.TestCase):
    def test_packs_is_a_classified_toolkit_module(self):
        self.assertEqual(boundaries.classify("packs"), "toolkit")
        source = (SCRIPTS / "packs.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("packs", source), [])


if __name__ == "__main__":
    unittest.main()
