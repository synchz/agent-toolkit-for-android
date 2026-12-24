"""Tests of the release plan check, the production watch and the rollout drill."""

import contextlib
import copy
import io
import json
import sys
import tempfile
import unittest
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


def link_tree(files):
    """A temporary repository holding `files`, a mapping of relative path to text."""
    holder = tempfile.TemporaryDirectory()
    root = Path(holder.name)
    for name, text in files.items():
        path = root / name
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(text, encoding="utf-8")
    return holder, root


class MarkdownLinkCase(unittest.TestCase):
    def check(self, files):
        holder, root = link_tree(files)
        self.addCleanup(holder.cleanup)
        return rl.check_markdown_links(root)

    def test_valid_links_pass(self):
        got = self.check({
            "README.md": "See [docs](docs/a.md), [b](docs/sub/b.md#part) and ![i](docs/i.png).\n"
                         "[ref]: CONTRIBUTING.md\n",
            "CONTRIBUTING.md": "[home](README.md) [dir](docs/) [space](docs/a%20b.md)\n",
            "docs/a.md": "[up](../README.md) [sub](sub/b.md) [anchor](#top) [root](/README.md)\n",
            "docs/a b.md": "x\n",
            "docs/i.png": "",
            "docs/sub/b.md": "[a](../a.md \"title\") [web](https://example.com/x.md) "
                             "[mail](mailto:x@example.com) [angle](<../a b.md>)\n",
        })
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["files"], 5)
        self.assertEqual(got["links"], 12)

    def test_broken_link_fails_with_file_line_and_target(self):
        got = self.check({
            "README.md": "fine\n\nSee [gone](docs/missing.md#x).\n",
            "docs/a.md": "[ok](../README.md)\n[bad ref]: nowhere.md\n",
        })
        self.assertFalse(got["ok"])
        self.assertEqual(
            [(p["file"], p["line"], p["target"], p["reason"]) for p in got["problems"]],
            [("README.md", 3, "docs/missing.md#x", "target does not exist"),
             ("docs/a.md", 2, "nowhere.md", "target does not exist")])

    def test_target_outside_the_repository_fails(self):
        got = self.check({"docs/a.md": "[out](../../elsewhere.md)\n"})
        self.assertEqual([p["reason"] for p in got["problems"]],
                         ["target is outside the repository"])

    def test_code_is_not_read_as_links(self):
        got = self.check({"docs/a.md": "```\n[x](missing.md)\n```\n"
                                       "~~~~\n[y](missing.md)\n```\n~~~~\n"
                                       "Run `[z](missing.md)` here.\n"})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 0)

    def test_only_readme_contributing_and_docs_are_read(self):
        got = self.check({"other/a.md": "[bad](missing.md)\n",
                          "notes.md": "[bad](missing.md)\n",
                          "docs/deep/er/a.md": "[bad](missing.md)\n"})
        self.assertEqual([p["file"] for p in got["problems"]], ["docs/deep/er/a.md"])

    def test_this_repository_has_no_broken_links(self):
        got = rl.check_markdown_links(ROOT)
        self.assertEqual(got["problems"], [])
        self.assertGreater(got["links"], 0)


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


if __name__ == "__main__":
    unittest.main()
