"""Tests of the release plan check, the production watch and the rollout drill."""

import contextlib
import copy
import io
import json
import os
import re
import shutil
import socket
import subprocess
import sys
import tempfile
import unittest
import unittest.mock
import zipfile
from pathlib import Path
from unittest import mock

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

    def problems_of(self, files):
        got = self.check(files)
        return [(p["file"], p["line"], p["target"], p["reason"]) for p in got["problems"]]

    def test_fence_indented_inside_a_list_item_is_code(self):
        got = self.check({"docs/a.md": "- Step one:\n\n    ```\n    [x](missing.md)\n    ```\n"
                                       "1. Step two:\n   ~~~\n   [y](missing.md)\n   ~~~\n"})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 0)

    def test_fence_indented_four_spaces_outside_a_list_is_not_a_fence(self):
        self.assertEqual(self.problems_of({"docs/a.md": "Text.\n\n    ```\n[x](missing.md)\n"}),
                         [("docs/a.md", 4, "missing.md", "target does not exist")])

    def test_inline_link_needs_its_closing_parenthesis(self):
        got = self.check({"docs/a.md": "See [x](missing.md for details.\n"
                                       "[t](b.md \"A title\") [u](b.md 'single') [v](b.md (paren))\n",
                          "docs/b.md": ""})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 3)

    def test_destination_on_the_next_line_is_checked(self):
        self.assertEqual(
            self.problems_of({"docs/a.md": "Intro.\n\nSee [x](\n  missing.md) and [ok](\nb.md).\n\n"
                                           "[ref]:\n    gone.md\n",
                              "docs/b.md": ""}),
            [("docs/a.md", 3, "missing.md", "target does not exist"),
             ("docs/a.md", 7, "gone.md", "target does not exist")])

    def test_fence_line_with_trailing_text_does_not_close_the_block(self):
        self.assertEqual(
            self.problems_of({"docs/a.md": "```\ncode\n```kotlin\n[in](missing.md)\n```  \n"
                                           "[after](gone.md)\n"}),
            [("docs/a.md", 6, "gone.md", "target does not exist")])

    def test_backticks_in_a_destination_are_kept(self):
        self.assertEqual(
            self.problems_of({"docs/a.md": "[x](a`b`.md) `[z](missing.md)` ``[w](x`y.md)``\n",
                              "docs/ab.md": ""}),
            [("docs/a.md", 1, "a`b`.md", "target does not exist")])
        got = self.check({"docs/a.md": "[x](a`b`.md)\n", "docs/a`b`.md": ""})
        self.assertTrue(got["ok"], got["problems"])

    def test_reference_definition_inside_a_code_span_is_skipped(self):
        got = self.check({"docs/a.md": "`\n[r]: missing.md\n`\n"})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 0)

    def test_backslash_escapes_are_decoded(self):
        got = self.check({"docs/a.md": "[x](foo\\(bar\\).md) [y](un\\(open.md) [z](sp%20\\_a.md)\n"
                                       "[r]: foo\\(bar\\).md\n",
                          "docs/foo(bar).md": "", "docs/un(open.md": "", "docs/sp _a.md": ""})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 4)

    def link_outside(self, name):
        """A repository whose `name` is a symbolic link to a Markdown file outside it."""
        holder, root = link_tree({"docs/ok.md": "[home](ok.md)\n"})
        self.addCleanup(holder.cleanup)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        foreign = Path(outside.name).resolve() / "foreign.md"
        foreign.write_text("[bad](missing.md)\n", encoding="utf-8")
        link = root / name
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            link.symlink_to(foreign)
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available: %s" % error)
        return root, foreign

    def test_source_outside_the_repository_through_a_link_is_never_read(self):
        original = Path.read_text
        for name in ("README.md", "CONTRIBUTING.md", "docs/deep/linked.md"):
            with self.subTest(name):
                root, foreign = self.link_outside(name)
                read = []

                def recording(path, *args, **kwargs):
                    read.append(Path(path).resolve())
                    return original(path, *args, **kwargs)

                with mock.patch.object(Path, "read_text", recording):
                    got = rl.check_markdown_links(root)
                self.assertNotIn(foreign, read)
                self.assertIn((root / "docs/ok.md").resolve(), read)
                self.assertEqual(
                    [(p["file"], p["line"], p["target"], p["reason"]) for p in got["problems"]],
                    [(name, 0, "", "source is outside the repository")])
                self.assertFalse(got["ok"])

    def test_link_to_a_source_inside_the_repository_is_read(self):
        holder, root = link_tree({"docs/real.md": "[bad](missing.md)\n"})
        self.addCleanup(holder.cleanup)
        try:
            (root / "README.md").symlink_to(root / "docs/real.md")
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available: %s" % error)
        got = rl.check_markdown_links(root)
        self.assertEqual([(p["file"], p["reason"]) for p in got["problems"]],
                         [("README.md", "target does not exist"),
                          ("docs/real.md", "target does not exist")])

    def test_fence_in_a_list_item_ends_when_a_line_leaves_the_item(self):
        self.assertEqual(
            self.problems_of({"docs/a.md": "- Example:\n\n  ```text\n  [in](inside.md)\n\n"
                                           "Outside the list.\n\n[Broken](missing.md)\n"}),
            [("docs/a.md", 8, "missing.md", "target does not exist")])

    def test_fence_in_a_list_item_keeps_its_blank_and_indented_lines(self):
        got = self.check({"docs/a.md": "- Example:\n\n  ```\n  [x](missing.md)\n\n"
                                       "  [y](missing.md)\n  ```\n- Next:\n\n  ~~~\n"
                                       "    [z](missing.md)\n"})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 0)

    def test_top_level_fence_still_runs_to_its_closing_fence(self):
        got = self.check({"docs/a.md": "```\n[x](missing.md)\n\nText.\n[y](missing.md)\n```\n"
                                       "~~~\nNo closing fence.\n[z](missing.md)\n"})
        self.assertTrue(got["ok"], got["problems"])
        self.assertEqual(got["links"], 0)

    def symlinked_directory(self, name, files):
        """A repository whose `name` is a symbolic link to a directory outside it holding `files`."""
        holder, root = link_tree({"README.md": "[ok](CONTRIBUTING.md)\n", "CONTRIBUTING.md": ""})
        self.addCleanup(holder.cleanup)
        outside = tempfile.TemporaryDirectory()
        self.addCleanup(outside.cleanup)
        external = Path(outside.name).resolve()
        for relative, text in files.items():
            (external / relative).parent.mkdir(parents=True, exist_ok=True)
            (external / relative).write_text(text, encoding="utf-8")
        link = root / name
        link.parent.mkdir(parents=True, exist_ok=True)
        try:
            link.symlink_to(external, target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available: %s" % error)
        return root, external

    def scan_recorded(self, root):
        """`check_markdown_links(root)` and every directory listed or file read meanwhile."""
        seen = []
        scandir, read_text = os.scandir, Path.read_text

        def listing(path=".", *args, **kwargs):
            seen.append(Path(path).resolve())
            return scandir(path, *args, **kwargs)

        def reading(path, *args, **kwargs):
            seen.append(Path(path).resolve())
            return read_text(path, *args, **kwargs)

        with mock.patch.object(rl.os, "scandir", listing), \
                mock.patch.object(Path, "read_text", reading), \
                mock.patch.object(Path, "rglob", side_effect=AssertionError("rglob")):
            got = rl.check_markdown_links(root)
        return got, seen

    def test_symlinked_docs_directory_outside_the_repository_fails_unlisted(self):
        for label, files in (("empty", {}),
                             ("populated", {"a.md": "[bad](missing.md)\n",
                                            "sub/b.md": "[bad](missing.md)\n"})):
            with self.subTest(label):
                root, external = self.symlinked_directory("docs", files)
                got, seen = self.scan_recorded(root)
                self.assertFalse(got["ok"])
                self.assertEqual(
                    [(p["file"], p["line"], p["target"], p["reason"]) for p in got["problems"]],
                    [("docs", 0, "", "source directory is outside the repository")])
                self.assertEqual(got["files"], 2)
                self.assertFalse([p for p in seen if p == external or external in p.parents],
                                 seen)

    def test_symlinked_directory_inside_docs_is_reported_unlisted(self):
        root, external = self.symlinked_directory("docs/linked", {"a.md": "[bad](missing.md)\n"})
        (root / "docs/real.md").write_text("[home](../README.md)\n", encoding="utf-8")
        got, seen = self.scan_recorded(root)
        self.assertFalse(got["ok"])
        self.assertEqual(
            [(p["file"], p["line"], p["target"], p["reason"]) for p in got["problems"]],
            [("docs/linked", 0, "", "source directory is outside the repository")])
        self.assertEqual(got["files"], 3)
        self.assertIn((root / "docs/real.md").resolve(), seen)
        self.assertFalse([p for p in seen if p == external or external in p.parents], seen)

    def test_symlinked_directory_to_a_place_inside_the_repository_is_reported(self):
        holder, root = link_tree({"docs/real/a.md": "[bad](missing.md)\n"})
        self.addCleanup(holder.cleanup)
        try:
            (root / "docs/alias").symlink_to(root / "docs/real", target_is_directory=True)
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available: %s" % error)
        self.assertEqual(
            [(p["file"], p["reason"]) for p in rl.check_markdown_links(root)["problems"]],
            [("docs/alias", "source directory is a symbolic link and is not followed"),
             ("docs/real/a.md", "target does not exist")])

    def test_unresolvable_targets_are_link_problems(self):
        holder, root = link_tree({"docs/a.md": "[loop](loop)\n[nul](a%00b.md)\n"
                                               "[ok](../README.md)\n",
                                  "README.md": ""})
        self.addCleanup(holder.cleanup)
        try:
            (root / "docs/loop").symlink_to(root / "docs/loop")
        except (OSError, NotImplementedError) as error:
            self.skipTest("symbolic links are not available: %s" % error)
        got = rl.check_markdown_links(root)
        self.assertFalse(got["ok"])
        self.assertEqual(got["links"], 3)
        problems = [(p["file"], p["line"], p["target"]) for p in got["problems"]]
        self.assertEqual(problems, [("docs/a.md", 1, "loop"), ("docs/a.md", 2, "a%00b.md")])
        self.assertEqual(got["problems"][1]["reason"], "target path cannot be resolved")
        self.assertIn(got["problems"][0]["reason"],
                      ("target does not exist", "target path cannot be resolved"))

    def test_unresolvable_target_errors_are_link_problems(self):
        got_errors = []
        for error in (RuntimeError("Symlink loop"), OSError(40, "Too many levels")):
            holder, root = link_tree({"docs/a.md": "[x](b.md)\n"})
            self.addCleanup(holder.cleanup)
            original = Path.resolve

            def failing(path, *args, _error=error, **kwargs):
                if path.name == "b.md":
                    raise _error
                return original(path, *args, **kwargs)

            with mock.patch.object(Path, "resolve", failing):
                got_errors.append(rl.check_markdown_links(root)["problems"])
        for problems in got_errors:
            self.assertEqual([(p["line"], p["target"], p["reason"]) for p in problems],
                             [(1, "b.md", "target path cannot be resolved")])

    def test_this_repository_has_no_broken_links(self):
        got = rl.check_markdown_links(ROOT)
        self.assertEqual(got["problems"], [])
        self.assertGreater(got["links"], 0)


WALKTHROUGH = ROOT / "docs" / "demo-walkthrough.md"


def walkthrough_git_commands():
    """The shell lines of the walkthrough that create the sample repository."""
    text = WALKTHROUGH.read_text(encoding="utf-8")
    start = text.index('git -C "$DEMO" init')
    return text[start:text.index("```", start)]


class DemoWalkthroughCase(unittest.TestCase):
    def test_prerequisites_name_git_2_29(self):
        before = WALKTHROUGH.read_text(encoding="utf-8").split("## 1.")[0]
        self.assertIn("Git 2.29 or newer", before)
        self.assertIn("--object-format", before)

    def test_sample_repository_uses_sha1_and_never_signs(self):
        commands = walkthrough_git_commands()
        self.assertIn('git -C "$DEMO" init -q --object-format=sha1\n', commands)
        commit = commands.split('add .\n', 1)[1]
        self.assertIn("-c commit.gpgsign=false", commit)
        self.assertIn('commit -qm "Demo project"', commit)

    @unittest.skipUnless(shutil.which("git") and shutil.which("sh"), "git and sh are needed")
    def test_sample_commands_give_a_40_character_revision_under_hostile_git_settings(self):
        work = tempfile.TemporaryDirectory()
        self.addCleanup(work.cleanup)
        demo = Path(work.name) / "demo-app"
        demo.mkdir()
        (demo / "file.txt").write_text("x\n", encoding="utf-8")
        config = Path(work.name) / "gitconfig"
        config.write_text("[init]\n\tdefaultObjectFormat = sha256\n"
                          "[commit]\n\tgpgsign = true\n"
                          "[gpg]\n\tprogram = %s\n" % (Path(work.name) / "no-signer"),
                          encoding="utf-8")
        env = dict(os.environ, DEMO=str(demo), GIT_CONFIG_GLOBAL=str(config),
                   GIT_CONFIG_NOSYSTEM="1", HOME=work.name)
        done = subprocess.run(["sh", "-ec", walkthrough_git_commands()], env=env,
                              capture_output=True, text=True, timeout=60)
        self.assertEqual(done.returncode, 0, done.stderr)
        head = subprocess.run(["git", "-C", str(demo), "rev-parse", "HEAD"], env=env,
                              capture_output=True, text=True, timeout=60).stdout.strip()
        self.assertRegex(head, r"^[0-9a-f]{40}$")

    def test_doctor_exit_zero_is_not_described_as_all_ok(self):
        text = WALKTHROUGH.read_text(encoding="utf-8")
        self.assertNotIn("every required check is OK", text)
        explanation = text[text.index("Exit 0:"):]
        explanation = re.sub(r"\s+", " ", explanation[:explanation.index("## 3.")])
        self.assertIn("Exit 0: no required check failed.", explanation)
        self.assertIn("`UNVERIFIED`", explanation)
        self.assertIn("Read the unverified count as well as the exit code.", explanation)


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

    def test_marketplace_is_required(self):
        # The structural validator requires marketplace.json too.
        self.marketplace.unlink()
        got = self.failing(self.check())
        self.assertEqual(sorted(got), ["marketplace-manifest", "offline-install"])
        self.assertIn("missing", got["marketplace-manifest"][0])
        self.assertIn("not run", got["offline-install"][0])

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

    def link_directory(self, relative, external):
        """Move the directory `relative` away and put a symbolic link to it in
        its place, pointing inside the toolkit or, with `external`, outside."""
        source = self.root / relative
        if external:
            outside = tempfile.TemporaryDirectory()
            self.addCleanup(outside.cleanup)
            target = Path(outside.name) / "moved"
        else:
            target = self.root / ("moved-" + relative.replace("/", "-"))
        shutil.move(str(source), str(target))
        try:
            os.symlink(str(target), str(source), target_is_directory=True)
        except OSError:
            self.skipTest("symbolic links cannot be created here")
        return target

    def check_without_install(self):
        """Run the check with the install steps recorded; fail if one runs."""
        calls = []

        def record(name):
            def refuse(*args, **kwargs):
                calls.append(name)
                raise AssertionError("%s ran although a path check failed" % name)
            return refuse

        reads = []
        read_text, read_bytes = Path.read_text, Path.read_bytes

        def spy_text(path, *args, **kwargs):
            reads.append(os.path.realpath(str(path)))
            return read_text(path, *args, **kwargs)

        def spy_bytes(path, *args, **kwargs):
            reads.append(os.path.realpath(str(path)))
            return read_bytes(path, *args, **kwargs)

        with unittest.mock.patch.object(rl, "_install_problems", record("_install_problems")), \
                unittest.mock.patch.object(rl, "build_archive", record("build_archive")), \
                unittest.mock.patch.object(rl, "extract_archive", record("extract_archive")), \
                unittest.mock.patch.object(Path, "read_text", spy_text), \
                unittest.mock.patch.object(Path, "read_bytes", spy_bytes):
            got = self.check()
        self.assertEqual(calls, [])
        return got, reads

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are not available")
    def test_linked_parent_directory_is_rejected_before_install(self):
        # Each case links a parent directory of a manifest or an asset; the
        # last path component is a plain file or directory.
        cases = (
            (".claude", False, "asset-paths"),
            (".claude", True, "asset-paths"),
            (".claude-plugin", False, "plugin-manifest"),
            (".claude-plugin", True, "plugin-manifest"),
            (".claude/agents", False, "asset-paths"),
            (".claude/agents", True, "asset-paths"),
            (".claude/skills", False, "asset-paths"),
            ("commands", True, "asset-paths"),
        )
        for relative, external, check in cases:
            with self.subTest(relative=relative, external=external):
                work = tempfile.TemporaryDirectory()
                self.addCleanup(work.cleanup)
                self.root = write_toolkit(work.name)
                target = self.link_directory(relative, external)
                got, reads = self.check_without_install()
                self.assertFalse(got["ok"])
                failing = self.failing(got)
                self.assertIn(check, failing)
                self.assertIn("symbolic link %s" % relative, " | ".join(failing[check]))
                self.assertIn("not run", failing["offline-install"][0])
                self.assertEqual(got["archive"], {})
                real = os.path.realpath(str(target))
                self.assertEqual([r for r in reads if r == real or r.startswith(real + os.sep)],
                                 [], "a file below the linked directory was read")

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are not available")
    def test_linked_pack_directory_is_reported(self):
        self.link_directory("packs/pack-extra/agents", True)
        got, _ = self.check_without_install()
        self.assertIn("symbolic link packs/pack-extra/agents",
                      " | ".join(self.failing(got)["pack-leakage"]))

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are not available")
    def test_looping_pack_directory_is_refused_without_an_exception(self):
        # Python 3.12 raises RuntimeError when it resolves a symbolic link
        # loop and Python 3.13 does not; both must give a failed report.
        for loop in ("self", "through another link"):
            with self.subTest(loop=loop):
                work = tempfile.TemporaryDirectory()
                self.addCleanup(work.cleanup)
                self.root = write_toolkit(work.name)
                shutil.rmtree(str(self.root / "packs"))
                try:
                    if loop == "self":
                        os.symlink("packs", str(self.root / "packs"), target_is_directory=True)
                    else:
                        os.symlink("other", str(self.root / "packs"), target_is_directory=True)
                        os.symlink("packs", str(self.root / "other"), target_is_directory=True)
                except OSError:
                    self.skipTest("symbolic links cannot be created here")
                got, _ = self.check_without_install()
                self.assertFalse(got["ok"])
                failing = self.failing(got)
                self.assertEqual(failing["pack-leakage"],
                                 ["packs goes through the symbolic link packs"])
                self.assertEqual(failing["offline-install"],
                                 ["not run: the manifest checks failed"])
                self.assertEqual(got["archive"], {})

    def test_unresolvable_shipped_path_is_a_pack_leakage_problem(self):
        # A resolution error, RuntimeError on Python 3.12 or OSError, is a
        # structured problem and not an exception.
        for error in (RuntimeError("Symlink loop"), OSError(40, "Too many levels")):
            with self.subTest(error=type(error).__name__):
                with unittest.mock.patch.object(Path, "resolve", side_effect=error):
                    self.assertIsNone(rl._resolves_inside(self.root / "a.md", self.root))
                    found = rl._pack_problems(self.root, self.root, {}, {},
                                              [self.root / "commands/doctor.md"], set())
                self.assertEqual(found, ["commands/doctor.md cannot be resolved"])

    @unittest.skipUnless(hasattr(os, "symlink"), "symbolic links are not available")
    def test_unsafe_path_checks_every_component_and_the_real_path(self):
        self.link_directory(".claude", False)
        self.assertEqual(rl._unsafe_path(self.root, self.root / ".claude/agents/reviewer.md"),
                         "goes through the symbolic link .claude")
        self.assertIsNone(rl._unsafe_path(self.root, self.root / "commands/doctor.md"))
        self.assertIsNone(rl._unsafe_path(self.root, self.root / "commands/absent.md"))
        self.assertEqual(rl._unsafe_path(self.root, self.root / "../elsewhere.md"),
                         "is outside the toolkit")

    def test_payload_paths_are_rechecked_before_the_archive_is_written(self):
        # A link that appears between the static checks and the install is
        # still refused before any archive is built.
        real = rl._unsafe_path
        state = {"install": False}

        def unsafe_once_installing(root, path):
            if state["install"] and Path(path).name == "doctor.md":
                return "goes through the symbolic link commands"
            return real(root, path)

        original = rl._install_problems

        def install(*args, **kwargs):
            state["install"] = True
            return original(*args, **kwargs)

        with unittest.mock.patch.object(rl, "_unsafe_path", unsafe_once_installing), \
                unittest.mock.patch.object(rl, "_install_problems", install), \
                unittest.mock.patch.object(rl, "build_archive",
                                           side_effect=AssertionError("archived")):
            got = self.failing(self.check())
        self.assertEqual(got["offline-install"],
                         ["payload file commands/doctor.md goes through the symbolic link "
                          "commands"])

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
