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
import io
import json
import os
import shutil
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
import packs  # noqa: E402
import registry  # noqa: E402

DEVICES = "pack-specialist-devices"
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


class BoundaryCase(unittest.TestCase):
    def test_packs_is_a_classified_toolkit_module(self):
        self.assertEqual(boundaries.classify("packs"), "toolkit")
        source = (SCRIPTS / "packs.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("packs", source), [])


if __name__ == "__main__":
    unittest.main()
