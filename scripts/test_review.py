"""Tests of the review bundle, findings, CI binding and the optional remote request."""

import hashlib
import json
import os
import subprocess
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import evidencecheck  # noqa: E402
import review  # noqa: E402
import verifier  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, capture_output=True,
                          text=True, check=True).stdout.strip()


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.repo = self.tmp / "repo"
        self.repo.mkdir()
        git(self.repo, "init", "-q")
        self.commit({"a.txt": "one\n"}, "base")
        self.base = git(self.repo, "rev-parse", "HEAD")
        self.head = self.commit({"a.txt": "two\n", "b.txt": "new\n"}, "change")

    def commit(self, files, message):
        for name, text in files.items():
            (self.repo / name).write_text(text, encoding="utf-8")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", message)
        return git(self.repo, "rev-parse", "HEAD")

    def evidence(self, verdict="passed", revision=None, criterion="C1", **changes):
        """A sealed record in the verifier's shape."""
        record = {"criterionId": criterion, "command": "./gradlew test", "verdict": verdict,
                  "revision": revision or self.head, "exitCode": 0, "executedTests": 2,
                  "trackedState": {"before": "1" * 64, "after": "1" * 64},
                  "skippedTrackedResults": []}
        record.update(changes)
        return evidencecheck.seal(record)

    def bundle(self, evidence=None, **kwargs):
        return review.build_bundle(self.repo, self.base, self.head,
                                   [self.evidence()] if evidence is None else evidence, **kwargs)


class BundleCase(Base):
    def test_inherited_git_variables_and_global_config_are_ignored(self):
        hostile = {"GIT_DIR": str(self.tmp / "nowhere"), "GIT_WORK_TREE": "/",
                   "GIT_CONFIG_GLOBAL": str(self.tmp / "nowhere.gitconfig"),
                   "GIT_EXTERNAL_DIFF": "false"}
        (self.tmp / "nowhere.gitconfig").write_text("[diff]\n\texternal = false\n",
                                                   encoding="utf-8")
        with mock.patch.dict(os.environ, hostile):
            bundle = self.bundle()
        self.assertEqual((bundle["base"], bundle["head"]), (self.base, self.head))
        self.assertGreater(bundle["patchBytes"], 0)

    def test_ready_bundle(self):
        bundle = self.bundle(risks=["sync not exercised on a device"], task_ids=["T1"])
        self.assertTrue(bundle["ready"])
        self.assertEqual(bundle["files"], ["a.txt", "b.txt"])
        self.assertEqual((bundle["base"], bundle["head"]), (self.base, self.head))
        self.assertEqual(review.check_bundle(self.repo, bundle), [])

    def test_stale_evidence_is_set_apart_and_blocks_readiness(self):
        bundle = self.bundle([self.evidence(), self.evidence(revision=self.base, criterion="C2")])
        self.assertEqual(len(bundle["staleEvidence"]), 1)
        self.assertEqual(len(bundle["evidence"]), 1)
        self.assertFalse(bundle["ready"])

    def test_not_ready_without_passing_evidence(self):
        self.assertFalse(self.bundle([])["ready"])
        self.assertFalse(self.bundle([self.evidence("failed")])["ready"])
        self.assertFalse(self.bundle([self.evidence(), self.evidence("skipped", criterion="C2")])["ready"])

    def test_empty_patch_and_wrong_direction(self):
        same = review.build_bundle(self.repo, self.head, self.head, [self.evidence()])
        self.assertFalse(same["ready"])
        backwards = review.build_bundle(self.repo, self.head, self.base,
                                        [self.evidence(revision=self.base)])
        self.assertFalse(backwards["descendsFromBase"])
        self.assertFalse(backwards["ready"])

    def test_bad_revisions(self):
        for rev in ("HEAD", "abc", "0" * 40, None):
            with self.subTest(rev), self.assertRaises(review.ReviewError):
                review.build_bundle(self.repo, rev, self.head, [])

    def test_bundle_goes_stale_when_the_patch_changes(self):
        bundle = self.bundle()
        bundle["patchSha256"] = "0" * 64
        self.assertIn("the patch no longer matches the bundle", review.check_bundle(self.repo, bundle))
        bundle = self.bundle()
        bundle["evidence"][0]["revision"] = self.base
        self.assertIn("evidence is for another revision", review.check_bundle(self.repo, bundle))
        self.assertTrue(review.check_bundle(self.repo, dict(bundle, head="f" * 40)))

    def test_a_ready_bundle_without_evidence_is_not_current(self):
        bundle = self.bundle()
        for evidence in ([], None):
            with self.subTest(evidence):
                changed = dict(bundle) if evidence is None else dict(bundle, evidence=evidence)
                if evidence is None:
                    del changed["evidence"]
                self.assertIn("a ready bundle has no evidence",
                              review.check_bundle(self.repo, changed))
        self.assertEqual(review.check_bundle(self.repo, dict(bundle, evidence=[], ready=False)),
                         [])

    def test_evidence_that_is_not_a_list_of_records_is_refused_cleanly(self):
        bundle = self.bundle()
        record = bundle["evidence"][0]
        for ready in (True, False):
            for evidence in (["x"], [record, 1], [None], [[record]], "x", {"a": record}, 3):
                with self.subTest((ready, evidence)):
                    found = review.check_bundle(self.repo,
                                                dict(bundle, ready=ready, evidence=evidence))
                    self.assertIn("evidence is not a list of records", found)

    def test_written_files(self):
        out = self.tmp / "out"
        bundle = self.bundle(risks=["risk one"])
        review.write_bundle(self.repo, bundle, out)
        self.assertEqual(sorted(p.name for p in out.iterdir()), ["bundle.json", "patch.diff", "summary.md"])
        self.assertEqual(json.loads((out / "bundle.json").read_text())["head"], self.head)
        git(self.repo, "apply", "--check", "-R", str(out / "patch.diff"))
        summary = (out / "summary.md").read_text()
        self.assertIn("risk one", summary)
        self.assertIn("ready: yes", summary)
        self.assertEqual(summary.count(self.head), 1)

    def test_write_refuses_a_changed_patch(self):
        bundle = self.bundle()
        bundle["patchSha256"] = "0" * 64
        with self.assertRaises(review.ReviewError):
            review.write_bundle(self.repo, bundle, self.tmp / "o")


class SharedRulesCase(Base):
    """Review accepts exactly what the verifier's gate accepts."""

    def variants(self):
        good = self.evidence()
        tampered = dict(good, executedTests=50)
        forged = dict(self.evidence(verdict="failed", exitCode=1), verdict="passed")
        unsealed = {k: v for k, v in good.items() if k != evidencecheck.DIGEST_FIELD}
        return {
            "failed": self.evidence("failed"), "skipped": self.evidence("skipped"),
            "blocked": self.evidence("blocked"), "exit code": self.evidence(exitCode=1),
            "bool exit code": self.evidence(exitCode=False),
            "no tests": self.evidence(executedTests=0),
            "tree changed": self.evidence(trackedState={"before": "1" * 64, "after": "2" * 64}),
            "no tree state": self.evidence(trackedState=None),
            "tampered": tampered, "forged verdict": forged, "unsealed": unsealed,
            "bad digest": dict(good, evidenceSha256="0" * 64),
        }

    def test_good_evidence_is_accepted_by_both(self):
        self.assertEqual(verifier.gate(self.evidence(), self.head), (True, []))
        self.assertTrue(self.bundle([self.evidence()])["ready"])

    def test_review_rejects_whatever_the_gate_rejects(self):
        for name, record in self.variants().items():
            with self.subTest(name):
                accepted, reasons = verifier.gate(record, self.head)
                self.assertFalse(accepted)
                bundle = self.bundle([record])
                self.assertFalse(bundle["ready"])
                self.assertEqual(bundle["evidenceProblems"], ["C1: " + r for r in reasons])

    def test_a_record_edited_after_the_bundle_was_built_is_found(self):
        bundle = self.bundle()
        self.assertEqual(review.check_bundle(self.repo, bundle), [])
        bundle["evidence"][0]["executedTests"] = 9
        self.assertIn("C1: evidence digest does not match its content",
                      review.check_bundle(self.repo, bundle))

    def test_review_uses_the_shared_function(self):
        calls = []
        real = evidencecheck.acceptance_problems

        def spy(record, sha):
            calls.append(sha)
            return real(record, sha)
        with mock.patch.object(evidencecheck, "acceptance_problems", spy):
            self.bundle()
            verifier.gate(self.evidence(), self.head)
        self.assertEqual(calls, [self.head, self.head])


class SignatureCase(unittest.TestCase):
    def test_seal_and_verify(self):
        record = evidencecheck.seal({"b": 1, "a": [1, "x"]})
        self.assertEqual(evidencecheck.verify_signature(record), [])
        self.assertEqual(verifier.verify_signature(record), [])
        self.assertEqual(evidencecheck.seal(record), record)

    def test_tampering_is_found(self):
        record = evidencecheck.seal({"verdict": "failed", "exitCode": 1})
        cases = {"value": dict(record, verdict="passed"), "added": dict(record, extra=1),
                 "removed": {k: v for k, v in record.items() if k != "exitCode"},
                 "digest": dict(record, evidenceSha256="f" * 64),
                 "missing digest": {k: v for k, v in record.items()
                                    if k != "evidenceSha256"},
                 "not canonical": dict(record, x=float("nan"))}
        for name, bad in cases.items():
            with self.subTest(name):
                self.assertTrue(evidencecheck.verify_signature(bad))
        self.assertEqual(evidencecheck.verify_signature(None), ["evidence is missing"])

    def test_key_order_does_not_matter(self):
        record = evidencecheck.seal({"a": 1, "b": 2})
        reordered = dict(reversed(list(record.items())))
        self.assertEqual(evidencecheck.verify_signature(reordered), [])

    def test_digest_is_over_the_canonical_json(self):
        record = {"z": "é", "a": 1}
        text = '{"a":1,"z":"\\u00e9"}'
        self.assertEqual(evidencecheck.canonical(record), text)
        self.assertEqual(evidencecheck.seal(record)["evidenceSha256"],
                         hashlib.sha256(text.encode("ascii")).hexdigest())


class FindingCase(unittest.TestCase):
    def finding(self, **changes):
        base = {"file": "app/A.kt", "line": 10, "severity": "major",
                "reproduction": "run test X", "request": "use a cache"}
        return dict(base, **changes)

    def test_valid_finding_becomes_a_task_with_an_owner(self):
        result = review.findings_to_tasks([self.finding()], {"app/A.kt": "UI"})
        self.assertEqual([t["owner"] for t in result["tasks"]], ["UI"])
        self.assertEqual(review.findings_to_tasks([self.finding()])["tasks"][0]["owner"], "lead")

    def test_finding_without_reproduction_is_not_a_task(self):
        result = review.findings_to_tasks([self.finding(reproduction=" ")])
        self.assertEqual((result["tasks"], len(result["needsReproduction"])), ([], 1))

    def test_malformed_findings(self):
        result = review.findings_to_tasks([{}, "x", self.finding(severity="huge"), self.finding(file="")])
        self.assertEqual((result["tasks"], len(result["invalid"])), ([], 4))

    def test_contradictory_blocking_requests_are_escalated(self):
        result = review.findings_to_tasks([self.finding(), self.finding(request="remove the cache")])
        self.assertEqual(result["tasks"], [])
        self.assertEqual(len(result["contradictory"]), 1)

    def test_same_request_twice_and_non_blocking_do_not_conflict(self):
        result = review.findings_to_tasks([self.finding(), self.finding(),
                                           self.finding(severity="nit", request="rename")])
        self.assertEqual((len(result["tasks"]), result["contradictory"]), (3, []))
        self.assertEqual(len({t["id"] for t in result["tasks"]}), 3)


class CiCase(Base):
    def test_ci_must_match_the_head_and_succeed(self):
        bundle = self.bundle()
        self.assertTrue(review.ci_satisfies({"sha": self.head, "state": "success"}, bundle))
        self.assertFalse(review.ci_satisfies({"sha": self.base, "state": "success"}, bundle))
        self.assertFalse(review.ci_satisfies({"sha": self.head, "state": "pending"}, bundle))
        self.assertFalse(review.ci_satisfies(None, bundle))


class FakeProvider:
    def __init__(self, timeout_after_create=False, timeout_without_create=False, fail=False):
        self.store, self.creates = {}, 0
        self.timeout_after_create = timeout_after_create
        self.timeout_without_create = timeout_without_create
        self.fail = fail

    def find(self, key):
        return self.store.get(key)

    def create(self, key, bundle):
        self.creates += 1
        if self.fail:
            raise RuntimeError("remote secret")
        if self.timeout_without_create:
            raise TimeoutError()
        self.store[key] = {"id": "R-%d" % self.creates}
        if self.timeout_after_create:
            raise TimeoutError()
        return self.store[key]


class RemoteCase(Base):
    def test_publishing_is_off_by_default(self):
        provider = FakeProvider()
        with self.assertRaises(review.ReviewError):
            review.Remote(provider).request(self.bundle())
        self.assertEqual(provider.creates, 0)

    def test_not_ready_bundle_is_refused(self):
        provider = FakeProvider()
        with self.assertRaises(review.ReviewError):
            review.Remote(provider, True).request(self.bundle([]))
        self.assertEqual(provider.creates, 0)

    def test_one_request_per_head(self):
        provider = FakeProvider()
        remote = review.Remote(provider, True)
        first = remote.request(self.bundle())
        second = remote.request(self.bundle())
        self.assertEqual((first["created"], second["created"], provider.creates), (True, False, 1))
        self.assertEqual(first["request"], second["request"])

    def test_timeout_after_the_request_exists_is_reconciled(self):
        provider = FakeProvider(timeout_after_create=True)
        result = review.Remote(provider, True).request(self.bundle())
        self.assertEqual((result["created"], provider.creates), (False, 1))

    def test_timeout_without_a_request_is_reported(self):
        with self.assertRaises(review.ReviewError):
            review.Remote(FakeProvider(timeout_without_create=True), True).request(self.bundle())

    def test_provider_failure_hides_remote_text(self):
        with self.assertRaises(review.ReviewError) as caught:
            review.Remote(FakeProvider(fail=True), True).request(self.bundle())
        self.assertNotIn("secret", str(caught.exception))

    def test_different_heads_get_different_keys(self):
        other = self.commit({"c.txt": "x\n"}, "more")
        second = review.build_bundle(self.repo, self.base, other, [self.evidence(revision=other)])
        self.assertNotEqual(review.Remote.key(self.bundle()), review.Remote.key(second))


if __name__ == "__main__":
    unittest.main()
