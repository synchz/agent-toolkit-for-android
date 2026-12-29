"""Tests of the reliability drills and `aat reliability-drills`.

Run from the repository root:
    python -m unittest scripts.test_reliability

Each drill runs for real in a temporary directory. The negative tests break
one safeguard on purpose and check that the drill reports a false pass
instead of passing.
"""

import contextlib
import io
import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
ROOT = HERE.parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import boundaries  # noqa: E402
import checkpoint  # noqa: E402
import reliability as rl  # noqa: E402
import security_audit  # noqa: E402
import verifier  # noqa: E402


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.work = Path(self._tmp.name)

    def assert_clean(self, drill):
        failed = [c for c in drill["cases"] if not c["ok"] or c["falsePass"]]
        self.assertEqual(failed, [])
        self.assertTrue(drill["ok"])
        self.assertEqual(drill["falsePasses"], 0)


class ProcessDeathCase(Base):
    def test_death_in_save_and_external_kill_recover_the_last_checkpoint(self):
        drill = rl.drill_process_death(self.work)
        self.assert_clean(drill)
        cases = {c["case"]: c["details"] for c in drill["cases"]}
        death = cases["death inside save"]
        self.assertEqual((death["exitCode"], death["seq"]), (137, 2))
        self.assertGreaterEqual(death["strayBeforeRecovery"], 1)
        self.assertEqual(death["removedTemporaries"], death["strayBeforeRecovery"])
        self.assertEqual(death["strayTemporaries"], 0)
        killed = cases["killed from outside while saving"]
        self.assertGreaterEqual(killed["loadedSeq"], killed["reportedSeq"])
        self.assertNotEqual(killed["exitCode"], 0)


class InterruptedBuildCase(Base):
    def test_every_incomplete_build_is_rejected_and_the_control_passes(self):
        drill = rl.drill_interrupted_build(self.work)
        self.assert_clean(drill)
        rows = {c["case"]: c["details"] for c in drill["cases"]}
        self.assertTrue(rows["complete passing build"]["accepted"])
        self.assertEqual(sum(1 for d in rows.values() if d["accepted"]), 1)
        self.assertEqual(rows["interrupted build, truncated results, exit 0"]["failureClass"],
                         verifier.MALFORMED_RESULTS)
        self.assertEqual(rows["interrupted before results, exit 0"]["failureClass"],
                         verifier.NO_RESULTS)
        self.assertEqual(rows["timed out"]["failureClass"], verifier.TIMEOUT)

    def test_a_gate_that_trusts_the_claim_is_reported_as_false_passes(self):
        with mock.patch.object(verifier, "gate", lambda evidence, sha, claim=None: (True, [])):
            drill = rl.drill_interrupted_build(self.work)
        self.assertFalse(drill["ok"])
        self.assertEqual(drill["falsePasses"], len(rl.BUILD_SCENARIOS) - 1)


class CorruptCheckpointCase(Base):
    def test_each_corruption_is_detected_quarantined_and_recovered(self):
        drill = rl.drill_corrupt_checkpoint(self.work)
        self.assert_clean(drill)
        self.assertEqual(len(drill["cases"]), len(rl.CORRUPTIONS) + 1)
        for case in drill["cases"][:-1]:
            self.assertTrue(case["details"]["detected"], case["case"])
            self.assertEqual(case["details"]["recoveredSeq"], 1)
            self.assertEqual(case["details"]["quarantined"], 1)

    def test_a_disabled_seal_lets_tampering_through_and_is_reported(self):
        with mock.patch.object(checkpoint, "check_seal", lambda state: []):
            drill = rl.drill_corrupt_checkpoint(self.work)
        self.assertFalse(drill["ok"])
        failed = {c["case"] for c in drill["cases"] if c["falsePass"]}
        self.assertEqual(failed, {"tampered status", "seal removed"})

    def test_recovery_writes_back_a_sealed_checkpoint(self):
        store, _ = rl.seed_run(self.work / "s")
        (store.run_dir(rl.RUN_ID) / "checkpoint.json").write_bytes(b"{")
        state, info = store.load_recovering(rl.RUN_ID)
        self.assertEqual(store.load(rl.RUN_ID), state)
        self.assertEqual(info["source"], "checkpoint.prev.json")
        self.assertEqual(store.load_recovering(rl.RUN_ID)[1]["recovered"], False)


class PermissionDenialCase(Base):
    def test_restricted_actions_are_denied_and_the_file_is_not_written(self):
        drill = rl.drill_permission_denial(self.work, ROOT)
        self.assert_clean(drill)
        first = drill["cases"][0]["details"]
        self.assertGreater(first["components"], 50)
        self.assertEqual(first["allowed"], 0)
        stub = [c for c in drill["cases"] if c["case"] == "read-only session edits a file"][0]
        self.assertEqual(stub["details"]["status"], "permission_denied")
        self.assertFalse((self.work / "stub-project" / "app/src/main/A.kt").exists())

    def test_a_permissive_check_is_reported_as_false_passes(self):
        allow = lambda component, action: {"allowed": True, "decision": "allow",
                                           "rule": "x", "audit": {"recordSha256": "0"}}
        with mock.patch.object(security_audit, "check_permission_denial", allow):
            drill = rl.drill_permission_denial(self.work, ROOT)
        self.assertFalse(drill["ok"])
        self.assertGreater(drill["falsePasses"], 5)

    def test_a_manifest_that_fails_to_build_fails_the_drill(self):
        for error in (OSError, ValueError, SyntaxError):
            with self.subTest(error=error.__name__):
                with mock.patch.object(security_audit, "build_permission_manifest",
                                       side_effect=error("broken")):
                    drill = rl.drill_permission_denial(self.work, ROOT)
                self.assertFalse(drill["ok"])
                self.assertEqual(drill["cases"], [rl._case("manifest built", False,
                                                           error=error.__name__)])

    def test_a_tree_without_components_uses_a_fallback_reader(self):
        drill = rl.drill_permission_denial(self.work, self.work / "missing")
        self.assert_clean(drill)
        self.assertEqual(drill["cases"][0]["details"]["components"], 1)


class InstallDrillCase(Base):
    def test_install_upgrade_and_rollback_with_the_real_assets(self):
        drill = rl.drill_install_upgrade_rollback(self.work, ROOT)
        self.assert_clean(drill)
        names = [c["case"] for c in drill["cases"]]
        self.assertEqual(names, ["clean install", "second install is refused",
                                 "failed upgrade rolls back by itself",
                                 "upgrade keeps user files and replaces toolkit files",
                                 "explicit rollback restores the exact prior state",
                                 "upgrade over a user edit stops",
                                 "Windows-style and escaping paths"])



class CampaignInstallCase(Base):
    """ORCH-06: an installed copy carries every wired core asset byte for
    byte, and upgrade and rollback keep that copy exact."""

    def test_install_upgrade_and_rollback_keep_every_wired_core_asset(self):
        import maintenance
        import registry
        wiring = registry.Wiring.from_root(ROOT)
        core_agents = {p.stem for p in (ROOT / ".claude" / "agents").glob("*.md")}
        core_skills = {p.parent.name for p in (ROOT / ".claude" / "skills").glob("*/SKILL.md")}
        # Every core asset is in the wiring catalog; the pack assets are not
        # part of the core install.
        self.assertTrue(core_agents <= set(wiring.agents))
        self.assertTrue(core_skills <= set(wiring.skills))
        self.assertEqual((len(core_agents), len(core_skills)), (16, 43))
        project = self.work / "project"
        project.mkdir()
        maintenance.install(ROOT, project, "1.0.0")

        def assert_exact():
            self.assertEqual(maintenance.verify_installation(project), [])
            for name in core_agents:
                relative = ".claude/agents/%s.md" % name
                self.assertEqual((project / relative).read_bytes(),
                                 (ROOT / relative).read_bytes(), relative)
            for name in core_skills:
                relative = ".claude/skills/%s/SKILL.md" % name
                self.assertEqual((project / relative).read_bytes(),
                                 (ROOT / relative).read_bytes(), relative)

        assert_exact()
        maintenance.upgrade(ROOT, project, "1.0.1")
        assert_exact()
        maintenance.rollback(project)
        assert_exact()
        self.assertFalse((project / "packs").exists())


class RunDrillsCase(unittest.TestCase):
    def test_every_drill_passes_with_zero_false_passes(self):
        report = rl.run_drills(ROOT)
        self.assertTrue(report["ok"], rl.render_text(report))
        self.assertEqual(report["falsePasses"], 0)
        self.assertEqual([d["id"] for d in report["drills"]], list(rl.DRILLS))
        self.assertEqual(report["cases"], sum(len(d["cases"]) for d in report["drills"]))
        text = "\n".join(rl.render_text(report))
        self.assertIn("reliability drills passed", text)
        self.assertNotIn("failed case", text)

    def test_reliability_is_an_android_module_that_respects_its_layer(self):
        self.assertEqual(boundaries.classify("reliability"), "android")
        source = (HERE / "reliability.py").read_text(encoding="utf-8")
        self.assertEqual(boundaries.check_module("reliability", source), [])


class CliCase(unittest.TestCase):
    def run_aat(self, *args):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err):
            code = aat.main([str(a) for a in args])
        return code, out.getvalue(), err.getvalue()

    def test_text_and_json(self):
        code, out, err = self.run_aat("reliability-drills", "--root", ROOT)
        self.assertEqual((code, err), (0, ""))
        self.assertIn("0 false pass(es)", out.splitlines()[0])
        code, out, _ = self.run_aat("reliability-drills", "--root", ROOT, "--format", "json")
        body = json.loads(out)
        self.assertEqual((code, body["tool"], body["ok"], body["falsePasses"]),
                         (0, "aat reliability-drills", True, 0))

    def test_failing_drill_exits_one(self):
        with mock.patch.object(verifier, "gate", lambda evidence, sha, claim=None: (True, [])):
            code, out, _ = self.run_aat("reliability-drills", "--root", ROOT)
        self.assertEqual(code, 1)
        self.assertIn("FAIL interrupted_build", out)
        self.assertIn("(false pass)", out)

    def test_not_a_toolkit_root(self):
        with tempfile.TemporaryDirectory() as temp:
            code, out, err = self.run_aat("reliability-drills", "--root", temp)
        self.assertEqual((code, out), (2, ""))
        self.assertIn("ROOT is not a toolkit root", err)


if __name__ == "__main__":
    unittest.main()
