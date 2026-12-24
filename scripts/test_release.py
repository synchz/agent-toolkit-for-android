"""Tests of the release plan check, the production watch and the rollout drill."""

import contextlib
import copy
import io
import json
import os
import socket
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
from pathlib import Path

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import release as rl  # noqa: E402

REV = "a" * 40
ART = "b" * 64
REQUIRED = ["unit", "lint", "device"]


def plan():
    return {
        "versionCode": 42, "versionName": "1.4.0", "changelog": "Adds history sync", "revision": REV,
        "artifact": {"sha256": ART},
        "checks": [{"id": c, "verdict": "passed", "revision": REV, "artifactSha256": ART} for c in REQUIRED],
        "stages": [{"name": n, "artifactSha256": ART} for n in ("internal", "closed", "staged", "full")],
        "signing": {"service": "release-signing"},
        "migrationImpact": "additive",
        "watch": {"owner": "reliability", "windowHours": 24, "minSessions": 1000,
                  "stopConditions": ["crash free drop above 0.5 points"]},
    }


def problems(p=None, previous=41):
    return rl.check_release_plan(p or plan(), previous, REQUIRED)


class PlanCase(unittest.TestCase):
    def test_valid_plan(self):
        self.assertEqual(problems(), [])

    def edit(self, mutate):
        p = plan()
        mutate(p)
        return " | ".join(problems(p))

    def test_version_code_must_grow(self):
        self.assertIn("versionCode", " | ".join(problems(previous=42)))
        self.assertIn("versionCode", self.edit(lambda p: p.update(versionCode="43")))
        self.assertIn("versionCode", self.edit(lambda p: p.update(versionCode=True)))

    def test_missing_name_and_changelog(self):
        self.assertIn("versionName", self.edit(lambda p: p.update(versionName=" ")))
        self.assertIn("changelog", self.edit(lambda p: p.pop("changelog")))

    def test_checks_must_pass_and_be_bound(self):
        self.assertIn("required check device is missing", self.edit(lambda p: p["checks"].pop()))
        self.assertIn("did not pass", self.edit(lambda p: p["checks"][0].update(verdict="skipped")))
        self.assertIn("not bound", self.edit(lambda p: p["checks"][1].update(revision="c" * 40)))
        self.assertIn("not bound", self.edit(lambda p: p["checks"][2].update(artifactSha256="d" * 64)))

    def test_artifact_digest(self):
        self.assertIn("sha256 digest", self.edit(lambda p: p["artifact"].update(sha256="short")))

    def test_promotion_starts_internal_and_reuses_the_artifact(self):
        self.assertIn("first stage must be internal", self.edit(lambda p: p["stages"].pop(0)))
        self.assertIn("does not use the planned artifact",
                      self.edit(lambda p: p["stages"][2].update(artifactSha256="e" * 64)))
        self.assertIn("unique and in order", self.edit(lambda p: p["stages"].reverse() or None))
        self.assertIn("unique and in order", self.edit(lambda p: p["stages"].append(p["stages"][1])))

    def test_signing_service_is_named_and_secrets_are_refused(self):
        self.assertIn("signing service", self.edit(lambda p: p.update(signing={})))
        found = self.edit(lambda p: p["signing"].update(storePassword="hunter2"))
        self.assertIn("storePassword", found)
        self.assertNotIn("hunter2", found)
        found = self.edit(lambda p: p.update(changelog="-----" + "BEGIN RSA PRIVATE" + " KEY-----" + " abc"))
        self.assertIn("secret material", found)
        found = self.edit(lambda p: p["signing"].update(note="Zm9vYmFyYmF6cXV4Zm9vYmFyYmF6cXV4Zm9vYmFyYmF6"))
        self.assertIn("secret material", found)

    def test_digests_and_revisions_are_not_mistaken_for_secrets(self):
        self.assertEqual(rl.secret_problems(plan()), [])

    def test_migration_impact(self):
        self.assertIn("migrationImpact", self.edit(lambda p: p.update(migrationImpact="maybe")))
        self.assertIn("approval", self.edit(lambda p: p.update(migrationImpact="destructive")))
        self.assertEqual(problems(dict(plan(), migrationImpact="destructive", approval="owner")), [])

    def test_watch_needs_an_owner_window_and_stop_conditions(self):
        self.assertIn("owner", self.edit(lambda p: p["watch"].update(owner="")))
        self.assertIn("windowHours", self.edit(lambda p: p["watch"].update(windowHours=0)))
        self.assertIn("stop conditions", self.edit(lambda p: p["watch"].update(stopConditions=[])))
        self.assertIn("watch", self.edit(lambda p: p.pop("watch")))


GOOD = {"sessions": 5000, "crashFreePct": 99.6, "anrRatePct": 0.20, "startupP50Ms": 800}


def cohort(**changes):
    return dict(GOOD, **changes)


class WatchCase(unittest.TestCase):
    def test_comparable_cohorts_are_ok(self):
        got = rl.compare_cohorts(GOOD, cohort(crashFreePct=99.5, startupP50Ms=850))
        self.assertEqual((got["status"], got["reasons"]), ("ok", []))

    def test_each_regression_is_found(self):
        self.assertIn("crash free", rl.compare_cohorts(GOOD, cohort(crashFreePct=98.9))["reasons"][0])
        self.assertIn("ANR", rl.compare_cohorts(GOOD, cohort(anrRatePct=0.5))["reasons"][0])
        self.assertIn("startup", rl.compare_cohorts(GOOD, cohort(startupP50Ms=1000))["reasons"][0])
        self.assertEqual(len(rl.compare_cohorts(GOOD, cohort(crashFreePct=90, anrRatePct=2))["reasons"]), 2)

    def test_insufficient_traffic_is_pending_never_ok(self):
        for small in (cohort(sessions=999), cohort(sessions=None), {}):
            with self.subTest(small):
                self.assertEqual(rl.compare_cohorts(GOOD, small)["status"], "pending")
                self.assertEqual(rl.compare_cohorts(small, GOOD)["status"], "pending")

    def test_a_pending_report_never_satisfies_a_regression_check(self):
        got = rl.compare_cohorts(GOOD, cohort(sessions=10, crashFreePct=10))
        self.assertEqual(got["status"], "pending")


class ResponseCase(unittest.TestCase):
    def test_regression_actions(self):
        report = {"status": "regression", "reasons": ["x"]}
        got = rl.respond(report, may_pause=True, flag_available=True)
        self.assertEqual(got["actions"], ["pause-expansion", "disable-feature-flag",
                                          "collect-sanitized-reproduction", "create-hotfix"])
        self.assertTrue(any("installed versions" in n for n in got["notes"]))

    def test_without_authority_the_owner_is_asked(self):
        got = rl.respond({"status": "regression"}, may_pause=False)
        self.assertEqual(got["actions"][0], "ask-owner-to-pause")
        self.assertNotIn("disable-feature-flag", got["actions"])

    def test_ok_and_pending(self):
        self.assertEqual(rl.respond({"status": "ok"})["actions"], ["continue"])
        self.assertEqual(rl.respond({"status": "pending"})["actions"], ["keep-observing"])


OK = {"status": "ok", "reasons": []}
PENDING = {"status": "pending", "reasons": []}
BAD = {"status": "regression", "reasons": ["crash free sessions dropped"]}


class RolloutCase(unittest.TestCase):
    def test_healthy_rollout_reaches_the_last_stage(self):
        got = rl.rehearse(plan(), [OK, OK, OK, OK])
        self.assertEqual((got["stage"], got["paused"]), ("full", False))
        self.assertEqual([e[0] for e in got["log"]], ["start", "advanced", "advanced", "advanced"])

    def test_seeded_regression_pauses_and_starts_recovery(self):
        got = rl.rehearse(plan(), [OK, BAD, OK], may_pause=True, flag_available=True)
        self.assertEqual((got["stage"], got["paused"]), ("closed", True))
        self.assertIn("create-hotfix", got["lastActions"])
        self.assertIn(("paused", "closed"), got["log"])

    def test_pending_does_not_advance(self):
        got = rl.rehearse(plan(), [PENDING, PENDING])
        self.assertEqual((got["stage"], got["paused"]), ("internal", False))

    def test_cannot_advance_when_paused_or_unhealthy(self):
        rollout = rl.Rollout(plan())
        with self.assertRaises(ValueError):
            rollout.advance(PENDING)
        rollout.observe(BAD)
        with self.assertRaises(ValueError):
            rollout.advance(OK)

    def test_resume_needs_a_new_artifact(self):
        rollout = rl.Rollout(plan())
        with self.assertRaises(ValueError):
            rollout.resume("c" * 64, ART)  # not paused
        rollout.observe(BAD)
        with self.assertRaises(ValueError):
            rollout.resume(ART, ART)
        rollout.resume("c" * 64, ART)
        self.assertEqual(rollout.advance(OK), "closed")

    def test_cannot_advance_past_the_last_stage(self):
        rollout = rl.Rollout(plan())
        for _ in range(3):
            rollout.advance(OK)
        with self.assertRaises(ValueError):
            rollout.advance(OK)

    def test_plan_is_not_changed_by_a_drill(self):
        p = plan()
        before = copy.deepcopy(p)
        rl.rehearse(p, [OK, BAD])
        self.assertEqual(p, before)


ALL_PASS = {gate: {"status": "pass", "detail": "ok"} for gate, _ in rl.AUTOMATED_GATES}
MANUAL = ["physical-device-verification", "branch-protection", "signing", "owner-approval"]


class ReadinessCase(unittest.TestCase):
    def test_all_automated_gates_pass_but_release_is_never_authorized(self):
        got = rl.evaluate_release_readiness(ALL_PASS)
        self.assertTrue(got["automatedReady"])
        self.assertFalse(got["releaseReady"])
        self.assertEqual((got["autoPublish"], got["publishBlocked"]), (False, True))
        self.assertEqual([g["id"] for g in got["manualGates"]], MANUAL)
        self.assertTrue(all(g["status"] == "pending-human" for g in got["manualGates"]))
        self.assertEqual(got["blockers"], MANUAL)
        self.assertIn("a person publishes", got["nextStep"])
        self.assertEqual(got["stoppedBefore"], list(rl.PUBLICATION_STEPS))
        for step in ("git-tag-push", "github-release-create", "package-upload"):
            self.assertIn(step, got["stoppedBefore"])

    def test_a_failing_missing_or_unknown_gate_blocks(self):
        for change in ({"security-audit": {"status": "fail", "detail": "x"}},
                       {"evaluation": None}, {"validator": {"status": "passed"}},
                       {"boundaries": "pass"}):
            with self.subTest(change):
                results = dict(ALL_PASS, **change)
                if change.get("evaluation", 1) is None:
                    results.pop("evaluation")
                got = rl.evaluate_release_readiness(results)
                self.assertFalse(got["automatedReady"])
                self.assertFalse(got["releaseReady"])
                self.assertTrue(got["publishBlocked"])
                self.assertEqual(got["blockers"][0], list(change)[0])
                self.assertIn("fix the failing automated gates", got["nextStep"])
        got = rl.evaluate_release_readiness(None)
        self.assertEqual({g["status"] for g in got["automatedGates"]}, {"not-run"})

    def test_input_is_not_changed(self):
        results = copy.deepcopy(ALL_PASS)
        rl.evaluate_release_readiness(results)
        self.assertEqual(results, ALL_PASS)

    def test_every_publication_step_is_refused(self):
        for step in rl.PUBLICATION_STEPS + ("anything-else",):
            with self.subTest(step):
                with self.assertRaises(ValueError):
                    rl.refuse_publication(step)


class ReadinessCliCase(unittest.TestCase):
    def test_release_readiness_runs_every_gate_and_stops_before_publication(self):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main(["release-readiness", "--root", str(ROOT), "--format", "json"])
        body = json.loads(out.getvalue())
        self.assertEqual(body["tool"], "aat release-readiness")
        self.assertEqual([g["id"] for g in body["automatedGates"]],
                         [g for g, _ in rl.AUTOMATED_GATES])
        for gate in body["automatedGates"]:
            if gate["id"] != "validator":
                self.assertEqual(gate["status"], "pass", gate)
        # The validator reads the git file set, which may not hold files that
        # are not yet tracked; its gate is checked on a committed tree in CI.
        self.assertEqual(code, 0 if body["automatedReady"] else 1)
        self.assertFalse(body["releaseReady"])
        self.assertFalse(body["autoPublish"])
        self.assertTrue(body["publishBlocked"])
        self.assertEqual([g["id"] for g in body["manualGates"]], MANUAL)
        self.assertTrue(body["distribution"]["ok"], body["distribution"])
        self.assertFalse(body["distribution"]["network"])


VERSION = "1.2.3-rc.1"


def write_toolkit(top, version=VERSION, marketplace=True, pack=True):
    """A minimal distributable toolkit tree below `top`."""
    files = {
        ".claude-plugin/plugin.json": json.dumps({
            "name": "sample-toolkit", "version": version, "description": "Sample",
            "author": {"name": "maintainer"}, "license": "Apache-2.0",
            "homepage": "https://example.invalid/sample",
            "skills": "./.claude/skills/", "commands": "./commands/",
            "agents": ["./.claude/agents/reviewer.md"]}),
        ".claude/skills/sample-skill/SKILL.md": "---\nname: sample-skill\n---\nBody\n",
        ".claude/skills/sample-skill/references/notes.md": "Notes\n",
        ".claude/agents/reviewer.md": "---\nname: reviewer\n---\nBody\n",
        "commands/doctor.md": "---\ndescription: Doctor\n---\nBody\n",
        "scripts/unrelated.py": "print('not shipped')\n",
    }
    if marketplace:
        files[".claude-plugin/marketplace.json"] = json.dumps({
            "name": "sample-toolkit", "owner": {"name": "maintainer"},
            "plugins": [{"name": "sample-toolkit", "source": "./", "description": "Sample"}]})
    if pack:
        files["packs/pack-extra/pack.json"] = json.dumps(
            {"id": "pack-extra", "version": version, "default_enabled": False})
        files["packs/pack-extra/agents/extra-reviewer.md"] = "---\nname: extra-reviewer\n---\n"
        files["packs/pack-extra/skills/extra-skill/SKILL.md"] = "---\nname: extra-skill\n---\n"
    for relative, text in files.items():
        path = Path(top) / relative
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return Path(top)


def edit_json(path, mutate):
    data = json.loads(path.read_text(encoding="utf-8"))
    mutate(data)
    path.write_text(json.dumps(data), encoding="utf-8")


class DistributionCase(unittest.TestCase):
    def setUp(self):
        self.work = tempfile.TemporaryDirectory()
        self.addCleanup(self.work.cleanup)
        self.root = write_toolkit(self.work.name)
        self.plugin = self.root / ".claude-plugin" / "plugin.json"
        self.marketplace = self.root / ".claude-plugin" / "marketplace.json"

    def check(self, version=VERSION, **kwargs):
        return rl.check_distribution(self.root, version, **kwargs)

    def failing(self, report):
        return {c["id"]: c["problems"] for c in report["checks"] if not c["ok"]}

    def snapshot(self):
        return sorted((p.relative_to(self.root).as_posix(), p.read_bytes())
                      for p in self.root.rglob("*") if p.is_file())

    def test_valid_distribution_manifests_pass(self):
        got = self.check()
        self.assertTrue(got["ok"], self.failing(got))
        self.assertEqual([c["id"] for c in got["checks"]], list(rl.DISTRIBUTION_CHECKS))
        self.assertFalse(got["network"])
        self.assertEqual(got["archive"]["files"], 6)
        self.assertRegex(got["archive"]["archiveSha256"], r"^[0-9a-f]{64}$")
        gate = rl.distribution_gate(got)
        self.assertEqual(gate["status"], "pass")
        self.assertIn("offline install of 6 file(s)", gate["detail"])

    def test_marketplace_is_optional(self):
        self.marketplace.unlink()
        got = self.check()
        self.assertTrue(got["ok"], self.failing(got))
        self.assertEqual(got["archive"]["files"], 5)

    def test_incomplete_plugin_manifest_is_rejected(self):
        for key in ("name", "version", "description", "license", "author", "skills", "commands",
                    "agents"):
            with self.subTest(key):
                original = self.plugin.read_text(encoding="utf-8")
                self.addCleanup(self.plugin.write_text, original, encoding="utf-8")
                edit_json(self.plugin, lambda d: d.pop(key))
                got = self.failing(self.check())
                self.assertIn("plugin-manifest", got)
                self.assertIn(key, " | ".join(got["plugin-manifest"]))
                self.assertIn("not run", " | ".join(got["offline-install"]))
                self.plugin.write_text(original, encoding="utf-8")

    def test_strict_json_is_required(self):
        self.plugin.write_text('{"name": "a", "name": "b"}', encoding="utf-8")
        self.assertIn("duplicate key", " | ".join(self.failing(self.check())["plugin-manifest"]))
        self.plugin.write_text("[1]", encoding="utf-8")
        self.assertIn("JSON object", " | ".join(self.failing(self.check())["plugin-manifest"]))
        self.plugin.write_text('{"version": NaN}', encoding="utf-8")
        self.assertIn("strict JSON", " | ".join(self.failing(self.check())["plugin-manifest"]))
        self.plugin.unlink()
        got = self.failing(self.check())
        self.assertIn("missing", got["plugin-manifest"][0])
        self.assertEqual(set(got), set(rl.DISTRIBUTION_CHECKS))

    def test_incomplete_marketplace_is_rejected(self):
        cases = (
            (lambda d: d.pop("owner"), "owner"),
            (lambda d: d.update(plugins=[]), "nonempty list"),
            (lambda d: d["plugins"][0].update(name="other"), "no plugin named"),
            (lambda d: d["plugins"][0].update(source="./../elsewhere"), "'..'"),
            (lambda d: d["plugins"][0].update(source="/abs/path"), "'./'"),
            (lambda d: d["plugins"][0].update(source={"source": "github"}), "relative path"),
            (lambda d: d["plugins"][0].update(source="./missing"), "must be './'"),
            (lambda d: d["plugins"].append(dict(d["plugins"][0])), "exactly one entry"),
            (lambda d: d["plugins"].append(dict(d["plugins"][0], source="./other")),
             "exactly one entry"),
            (lambda d: d["plugins"].extend([{"name": "other", "source": "./"},
                                            {"name": "other", "source": "./"}]),
             "repeats the name 'other'"),
        )
        original = self.marketplace.read_text(encoding="utf-8")
        for mutate, expected in cases:
            with self.subTest(expected):
                self.marketplace.write_text(original, encoding="utf-8")
                edit_json(self.marketplace, mutate)
                got = self.failing(self.check())
                self.assertIn(expected, " | ".join(got["marketplace-manifest"]))

    def test_duplicate_marketplace_entries_block_the_install(self):
        edit_json(self.marketplace, lambda d: d["plugins"].append(dict(d["plugins"][0])))
        report = self.check()
        got = self.failing(report)
        self.assertEqual(list(got), ["marketplace-manifest", "offline-install"])
        self.assertIn("repeats the name 'sample-toolkit' of plugins/0",
                      " | ".join(got["marketplace-manifest"]))
        self.assertIn("not run", got["offline-install"][0])
        self.assertEqual(rl.distribution_gate(report)["status"], "fail")

    def test_subdirectory_marketplace_source_is_rejected(self):
        # A nested plugin would need its own manifest in the archive; the
        # offline archive holds only the root manifest, so the source is refused.
        nested = write_toolkit(self.root / "nested", pack=False)
        self.assertTrue((nested / ".claude-plugin/plugin.json").is_file())
        edit_json(self.marketplace, lambda d: d["plugins"][0].update(source="./nested"))
        got = self.failing(self.check())
        self.assertEqual(list(got), ["marketplace-manifest", "offline-install"])
        self.assertIn("source ./nested must be './'", got["marketplace-manifest"][0])
        self.assertIn("not run", got["offline-install"][0])
        edit_json(self.marketplace, lambda d: d["plugins"][0].update(source="./."))
        self.assertNotIn("marketplace-manifest", self.failing(self.check()))

    def test_trailing_newline_is_refused_in_name_and_version(self):
        self.assertIsNone(rl.PLUGIN_NAME.fullmatch("sample-toolkit\n"))
        self.assertIsNone(rl.VERSION.fullmatch(VERSION + "\n"))
        edit_json(self.plugin, lambda d: d.update(name="sample-toolkit\n"))
        self.assertIn("single hyphens",
                      " | ".join(self.failing(self.check())["plugin-manifest"]))
        edit_json(self.plugin, lambda d: d.update(name="sample-toolkit", version=VERSION + "\n"))
        got = self.failing(self.check(version=VERSION + "\n"))
        self.assertIn("semantic version", " | ".join(got["version-parity"]))
        self.assertIn("not run", got["offline-install"][0])

    def test_version_must_be_strict_semver(self):
        valid = ("0.0.0", "1.2.3", "10.20.30", "1.2.3-rc.1", "1.0.0-0", "1.0.0-alpha-a.b-c",
                 "1.0.0-0A.is.legal", "1.0.0--", "1.0.0+001", "1.0.0-x.7.z.92+exp.sha.5114f85")
        invalid = ("01.2.3", "1.02.3", "1.2.03", "1.2.3-rc..1", "1.2.3-01", "1.2.3-rc.01",
                   "1.2.3-", "1.2.3+", "1.2.3+a..b", "1.2.3-.rc", "1.2", "1.2.3.4", " 1.2.3",
                   "v1.2.3", "1.2.3-r\u00e7")
        for version in valid:
            with self.subTest(valid=version):
                self.assertIsNotNone(rl.VERSION.fullmatch(version))
        for version in invalid:
            with self.subTest(invalid=version):
                self.assertIsNone(rl.VERSION.fullmatch(version))
        for version in ("01.2.3", "1.2.3-rc..1", "1.2.3-01"):
            with self.subTest(report=version):
                edit_json(self.plugin, lambda d: d.update(version=version))
                got = self.failing(self.check(version=version))
                self.assertIn("semantic version", " | ".join(got["version-parity"]))
        edit_json(self.plugin, lambda d: d.update(version="1.0.0-0A.is.legal"))
        self.assertNotIn("version-parity", self.failing(self.check(version="1.0.0-0A.is.legal")))

    def test_null_asset_path_is_validated(self):
        for key in ("skills", "commands"):
            with self.subTest(key):
                original = self.plugin.read_text(encoding="utf-8")
                self.addCleanup(self.plugin.write_text, original, encoding="utf-8")
                edit_json(self.plugin, lambda d: d.update({key: None}))
                report = self.check()
                got = self.failing(report)
                self.assertEqual(list(got), ["asset-paths", "offline-install"])
                self.assertIn("plugin.json '%s' is not a path string" % key, got["asset-paths"])
                self.assertEqual(got["offline-install"], ["not run: the manifest checks failed"])
                self.assertEqual(report["archive"], {})
                gate = rl.distribution_gate(report)
                self.assertEqual(gate["status"], "fail")
                self.assertIn("asset-paths", gate["detail"])
                self.plugin.write_text(original, encoding="utf-8")

    def test_version_mismatch_is_rejected(self):
        got = self.failing(self.check(version="1.2.4"))
        self.assertEqual(list(got), ["version-parity", "offline-install"])
        self.assertIn("differs from the command line version", got["version-parity"][0])
        self.assertIn("not run", got["offline-install"][0])
        for unknown in ("unknown", "", None):
            with self.subTest(unknown):
                self.assertIn("no toolkit version",
                              " | ".join(self.failing(self.check(version=unknown))
                                         ["version-parity"]))
        edit_json(self.marketplace, lambda d: d["plugins"][0].update(version="0.0.1"))
        self.assertIn("marketplace.json version",
                      " | ".join(self.failing(self.check())["version-parity"]))
        edit_json(self.marketplace, lambda d: d["plugins"][0].pop("version"))
        edit_json(self.plugin, lambda d: d.update(version="one"))
        self.assertIn("semantic version",
                      " | ".join(self.failing(self.check(version="one"))["version-parity"]))
        gate = rl.distribution_gate(self.check(version="9.9.9"))
        self.assertEqual(gate["status"], "fail")
        self.assertIn("version-parity", gate["detail"])

    def test_missing_asset_is_rejected(self):
        cases = (
            (lambda: (self.root / ".claude/agents/reviewer.md").unlink(), "agent", "missing"),
            (lambda: (self.root / ".claude/skills/sample-skill/SKILL.md").unlink(), "skill",
             "no SKILL.md"),
            (lambda: (self.root / "commands/doctor.md").unlink(), "commands", "no command"),
            (lambda: edit_json(self.plugin, lambda d: d.update(skills="./nowhere/")), "skills",
             "not a directory"),
            (lambda: edit_json(self.plugin, lambda d: d.update(commands="commands/")),
             "commands", "'./'"),
            (lambda: edit_json(self.plugin, lambda d: d["agents"].append("./../x.md")),
             "agents", "'..'"),
            (lambda: edit_json(self.plugin, lambda d: d["agents"].append("C:\\x.md")),
             "agents", "backslash"),
            (lambda: edit_json(self.plugin, lambda d: d["agents"].append(d["agents"][0])),
             "agent", "twice"),
            (lambda: (self.root / ".claude/agents/unlisted.md").write_text("x"), "unlisted",
             "not listed"),
        )
        for mutate, *expected in cases:
            with self.subTest(expected):
                work = tempfile.TemporaryDirectory()
                self.addCleanup(work.cleanup)
                self.root = write_toolkit(work.name)
                self.plugin = self.root / ".claude-plugin" / "plugin.json"
                mutate()
                got = self.failing(self.check())
                self.assertIn("asset-paths", got)
                joined = " | ".join(got["asset-paths"])
                for part in expected:
                    self.assertIn(part, joined)
                self.assertIn("not run", got["offline-install"][0])

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are not available")
    def test_linked_asset_is_rejected(self):
        try:
            os.symlink(str(self.root / "commands/doctor.md"),
                       str(self.root / ".claude/skills/sample-skill/link.md"))
        except OSError:
            self.skipTest("symbolic links cannot be created here")
        self.assertIn("symbolic link", " | ".join(self.failing(self.check())["asset-paths"]))

    def test_pack_leakage_is_rejected(self):
        cases = (
            (lambda: edit_json(self.plugin, lambda d: d["agents"].append(
                "./packs/pack-extra/agents/extra-reviewer.md")), "packs directory"),
            (lambda: edit_json(self.plugin, lambda d: d.update(skills="./packs/pack-extra/skills/")),
             "packs directory"),
            (lambda: edit_json(self.marketplace, lambda d: d["plugins"].append(
                {"name": "extra", "source": "./packs/pack-extra"})), "packs directory"),
            (lambda: edit_json(self.root / "packs/pack-extra/pack.json",
                               lambda d: d.update(default_enabled=True)), "enabled by default"),
            (lambda: write_skill(self.root, "extra-skill"), "also shipped"),
        )
        for mutate, expected in cases:
            with self.subTest(expected):
                work = tempfile.TemporaryDirectory()
                self.addCleanup(work.cleanup)
                self.root = write_toolkit(work.name)
                self.plugin = self.root / ".claude-plugin" / "plugin.json"
                self.marketplace = self.root / ".claude-plugin" / "marketplace.json"
                mutate()
                got = self.failing(self.check())
                self.assertIn("pack-leakage", got)
                self.assertIn(expected, " | ".join(got["pack-leakage"]))

    def test_pack_names_are_compared_with_agents_and_skills_only(self):
        # A command or a skill reference file that shares a pack asset name is
        # not a pack asset in the plugin.
        (self.root / "commands/extra-reviewer.md").write_text("---\ndescription: x\n---\n")
        (self.root / "commands/extra-skill.md").write_text("---\ndescription: x\n---\n")
        (self.root / ".claude/skills/sample-skill/references/extra-skill.md").write_text("x")
        (self.root / ".claude/skills/sample-skill/references/extra-reviewer.md").write_text("x")
        got = self.check()
        self.assertTrue(got["ok"], self.failing(got))
        (self.root / ".claude/agents/extra-reviewer.md").write_text("---\nname: x\n---\n")
        edit_json(self.plugin, lambda d: d["agents"].append("./.claude/agents/extra-reviewer.md"))
        write_skill(self.root, "extra-skill")
        got = self.failing(self.check())
        self.assertEqual(sorted(got["pack-leakage"]), [
            "pack pack-extra asset extra-reviewer is also shipped by the plugin",
            "pack pack-extra asset extra-skill is also shipped by the plugin"])

    def test_tree_without_packs_has_no_leakage(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        self.root = write_toolkit(work.name, pack=False)
        self.assertTrue(self.check()["ok"])

    def test_offline_archive_install_is_verified_without_network(self):
        before = self.snapshot()
        calls = []

        def refuse(*args, **kwargs):
            calls.append(args)
            raise AssertionError("a network call was attempted")

        with unittest.mock.patch.object(socket, "socket", refuse), \
                unittest.mock.patch.object(socket, "create_connection", refuse), \
                unittest.mock.patch.object(socket, "getaddrinfo", refuse):
            first = self.check()
            second = self.check()
        self.assertEqual(calls, [])
        self.assertTrue(first["ok"], self.failing(first))
        install = {c["id"]: c for c in first["checks"]}["offline-install"]
        self.assertEqual(install["problems"], [])
        self.assertEqual(first["archive"], second["archive"])
        self.assertEqual(self.snapshot(), before)
        self.assertFalse(list(self.root.rglob("*.zip")))

    def test_archive_is_reproducible_and_holds_only_the_payload(self):
        out = Path(self.work.name) / "out"
        out.mkdir()
        files = [self.root / ".claude-plugin/plugin.json", self.root / "commands/doctor.md"]
        first = rl.build_archive(self.root, files, out / "a.zip")
        second = rl.build_archive(self.root, list(reversed(files)), out / "b.zip")
        self.assertEqual(first, second)
        with zipfile.ZipFile(out / "a.zip") as archive:
            self.assertEqual(archive.namelist(), [".claude-plugin/plugin.json", "commands/doctor.md"])
        self.assertNotIn("scripts/unrelated.py", zipfile.ZipFile(out / "a.zip").namelist())
        target = out / "install"
        target.mkdir()
        problems, names = rl.extract_archive(out / "a.zip", target)
        self.assertEqual(problems, [])
        self.assertEqual((target / "commands/doctor.md").read_bytes(),
                         (self.root / "commands/doctor.md").read_bytes())
        self.assertEqual(len(names), 2)

    def test_unsafe_archive_members_are_refused(self):
        out = Path(self.work.name) / "out"
        out.mkdir()
        for name, mode in (("../escape.md", 0o100644), ("/abs.md", 0o100644),
                           ("link.md", 0o120777)):
            with self.subTest(name):
                archive_path = out / "bad.zip"
                with zipfile.ZipFile(archive_path, "w") as archive:
                    info = zipfile.ZipInfo(name)
                    info.external_attr = mode << 16
                    archive.writestr(info, "x")
                target = out / ("install-%d" % len(list(out.iterdir())))
                target.mkdir()
                problems, names = rl.extract_archive(archive_path, target)
                self.assertTrue(problems)
                self.assertEqual((names, list(target.iterdir())), ([], []))

    def test_installed_copy_that_differs_is_reported(self):
        real = rl.extract_archive

        def corrupt(archive_path, destination):
            problems, names = real(archive_path, destination)
            (destination / "commands/doctor.md").write_text("changed", encoding="utf-8")
            return problems, names

        with unittest.mock.patch.object(rl, "extract_archive", corrupt):
            got = self.failing(self.check())
        self.assertIn("commands/doctor.md differs", " | ".join(got["offline-install"]))

    def test_installed_tree_is_rechecked(self):
        real = rl.extract_archive

        def drop(archive_path, destination):
            problems, names = real(archive_path, destination)
            (destination / ".claude/agents/reviewer.md").unlink()
            return problems, names

        with unittest.mock.patch.object(rl, "extract_archive", drop):
            got = self.failing(self.check())
        self.assertIn("after install: plugin.json agent ./.claude/agents/reviewer.md is missing",
                      got["offline-install"])

    def test_this_repository_is_ready_for_distribution(self):
        got = rl.check_distribution(ROOT, aat.toolkit_version())
        self.assertTrue(got["ok"], self.failing(got))
        self.assertGreater(got["archive"]["files"], 0)


def write_skill(root, name):
    path = root / ".claude/skills" / name / "SKILL.md"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text("---\nname: %s\n---\n" % name, encoding="utf-8")


if __name__ == "__main__":
    unittest.main()
