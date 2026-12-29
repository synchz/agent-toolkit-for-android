"""Tests of the durable run store: atomic checkpoints, control requests, the
driver lock, artifacts and the revision-fingerprinted profile cache. Uses a
real temporary git repository; no network."""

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

import checkpoint as cp  # noqa: E402

ENV = dict(os.environ, GIT_AUTHOR_NAME="t", GIT_AUTHOR_EMAIL="t@localhost.invalid",
           GIT_COMMITTER_NAME="t", GIT_COMMITTER_EMAIL="t@localhost.invalid")
RUN = "ORC-0123456789ab"


def git(cwd, *args):
    return subprocess.run(["git", "-C", str(cwd)] + list(args), env=ENV, check=True,
                          capture_output=True, text=True).stdout


class Base(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.store = cp.RunStore(self.tmp / "store")

    def state(self, **changes):
        return dict({"schemaVersion": 1, "runId": RUN, "state": "running", "seq": 0},
                    **changes)


class AtomicCase(Base):
    def test_save_replaces_atomically_and_counts(self):
        state = self.state()
        self.assertEqual(self.store.save(state, {"runId": RUN}), 1)
        self.assertEqual(self.store.save(state), 2)
        self.assertEqual(self.store.load(RUN)["seq"], 2)
        self.assertEqual(self.store.record(RUN), {"runId": RUN})
        leftovers = [p.name for p in self.store.run_dir(RUN).iterdir()
                     if p.name.startswith(".tmp-")]
        self.assertEqual(leftovers, [])

    def test_a_failed_replace_keeps_the_previous_checkpoint(self):
        state = self.state(value=1)
        self.store.save(state)
        state["value"] = 2
        with mock.patch.object(cp.os, "replace", side_effect=OSError("disk")):
            with self.assertRaises(OSError):
                self.store.save(state)
        self.assertEqual(self.store.load(RUN)["value"], 1)
        self.assertEqual([p for p in self.store.run_dir(RUN).iterdir()
                          if p.name.startswith(".tmp-")], [])

    def test_fsync_is_called_before_replace(self):
        order = []
        real_fsync, real_replace = os.fsync, os.replace
        with mock.patch.object(cp.os, "fsync", side_effect=lambda fd: (
                order.append("fsync"), real_fsync(fd))), \
                mock.patch.object(cp.os, "replace", side_effect=lambda a, b: (
                    order.append("replace"), real_replace(a, b))):
            cp.atomic_write_json(self.tmp / "x.json", {"a": 1})
        self.assertEqual(order[:2], ["fsync", "replace"])

    def test_unknown_or_damaged_runs_are_refused(self):
        with self.assertRaises(cp.CheckpointError):
            self.store.load(RUN)
        with self.assertRaises(cp.CheckpointError):
            self.store.run_dir("../escape")
        self.store.run_dir(RUN).mkdir(parents=True)
        (self.store.run_dir(RUN) / "checkpoint.json").write_text("{", encoding="utf-8")
        with self.assertRaises(cp.CheckpointError):
            self.store.load(RUN)

    def test_events_survive_a_torn_last_line(self):
        self.store.save(self.state())
        self.store.event(RUN, "created")
        self.store.event(RUN, "dispatched", "T1", seq=2)
        with open(self.store.run_dir(RUN) / "events.jsonl", "a", encoding="ascii") as f:
            f.write('{"kind": "torn')
        self.assertEqual([e["kind"] for e in self.store.events(RUN)], ["created", "dispatched"])
        self.assertEqual(self.store.list_runs(), [RUN])


class RecoveryCase(Base):
    def write_legacy(self):
        """A checkpoint written before seals existed: valid schema, no seal."""
        directory = self.store.run_dir(RUN)
        directory.mkdir(parents=True)
        path = directory / "checkpoint.json"
        cp.atomic_write_json(path, self.state(seq=3))
        return path

    def test_an_unsealed_legacy_checkpoint_is_refused_and_left_in_place(self):
        path = self.write_legacy()
        before = path.read_bytes()
        with self.assertRaises(cp.CheckpointError) as caught:
            self.store.load_recovering(RUN)
        self.assertIn("predates integrity seals", str(caught.exception))
        self.assertEqual(path.read_bytes(), before)
        self.assertFalse((self.store.run_dir(RUN) / "quarantine").exists())
        with self.assertRaises(cp.CheckpointError):
            self.store.load(RUN)

    def test_an_unsealed_checkpoint_beside_a_previous_one_is_quarantined(self):
        self.store.save(self.state())
        self.store.save(self.state(seq=1))
        path = self.store.run_dir(RUN) / "checkpoint.json"
        data = json.loads(path.read_text(encoding="utf-8"))
        del data[cp.SEAL]
        path.write_text(json.dumps(data), encoding="utf-8")
        state, info = self.store.load_recovering(RUN)
        self.assertTrue(info["recovered"])
        self.assertEqual(state["seq"], 1)
        self.assertEqual(len(info["quarantined"]), 1)

    def test_a_waiting_clarification_state_survives_a_restart(self):
        import clarification
        ledger = clarification.open_ledger(RUN, {"requirements": [
            {"id": "R1", "text": "The list works offline.", "tasks": ["T1"]}]},
            [{"id": "owner:example", "role": "owner"}], now="2026-01-01T00:00:00Z")
        self.store.save(self.state(state="waiting_for_input", clarification=ledger))
        loaded = cp.RunStore(self.tmp / "store").load(RUN)
        self.assertEqual(loaded["state"], "waiting_for_input")
        self.assertEqual(loaded["clarification"], ledger)
        self.assertEqual(cp.waiting_for_input(loaded),
                         sorted(q["question_id"] for q in ledger["questions"]
                                if q["blocking"]))
        self.assertEqual(cp.waiting_for_input(self.state()), [])

    def test_a_tampered_clarification_state_is_refused_on_load(self):
        import clarification
        owner = "owner:example"
        ledger = clarification.open_ledger(RUN, {"requirements": [
            {"id": "R1", "text": "The list works offline.", "tasks": ["T1"]}]},
            [{"id": owner, "role": "owner"}], now="2026-01-01T00:00:00Z")
        item = clarification.open_questions(ledger, True)[0]
        ledger, _ = clarification.apply_answers(ledger, [{
            "question_id": item["question_id"], "answer": "Last write wins.",
            "answered_by": owner, "respondent_role": "owner",
            "requirement_revision": ledger["requirementRevision"],
            "requirement_digest": ledger["requirementDigest"]}],
            now="2026-01-01T00:00:01Z")
        self.assertEqual(cp.clarification_problems({"clarification": ledger}), [])

        def forged(book):
            clarification.question(book, item["question_id"]).update(
                answered_by="worker:impl", respondent_role="owner")

        def digest(book):
            book["requirementDigest"] = "0" * 64

        def renumbered(book):
            book["history"][-1]["seq"] = len(book["history"]) + 1

        for change in (forged, digest, renumbered):
            with self.subTest(change.__name__):
                book = json.loads(json.dumps(ledger))
                change(book)
                self.store.save(self.state(clarification=book))
                with self.assertRaises(cp.CheckpointError) as caught:
                    cp.RunStore(self.tmp / "store").load(RUN)
                self.assertIn("clarification state is malformed", str(caught.exception))

    def test_a_malformed_clarification_state_is_refused(self):
        self.store.save(self.state(clarification={"questions": [{"status": "open"}],
                                                  "history": [], "requirementRevision": 1}))
        with self.assertRaises(cp.CheckpointError) as caught:
            self.store.load(RUN)
        self.assertIn("clarification state is malformed", str(caught.exception))
        self.assertEqual(cp.clarification_problems({"clarification": []}),
                         ["checkpoint clarification state is malformed"])

    def test_stray_temporaries_are_removed_on_recovery_and_on_lock(self):
        self.store.save(self.state())
        directory = self.store.run_dir(RUN)
        (directory / "artifacts").mkdir()
        for path in (directory / ".tmp-a.part", directory / "artifacts" / ".tmp-b.part"):
            path.write_bytes(b"cut short")
        state, info = self.store.load_recovering(RUN)
        self.assertEqual(info["removedTemporaries"], [".tmp-a.part", ".tmp-b.part"])
        self.assertEqual(self.store.stray_temporaries(RUN), [])
        (directory / ".tmp-c.part").write_bytes(b"cut short")
        self.store.acquire(RUN)
        self.assertEqual(self.store.stray_temporaries(RUN), [])
        self.store.release(RUN)

    def test_a_live_driver_keeps_its_temporaries(self):
        self.store.save(self.state())
        other = cp.RunStore(self.tmp / "store", pid=os.getppid())
        other.acquire(RUN)
        (self.store.run_dir(RUN) / ".tmp-live.part").write_bytes(b"in flight")
        _, info = self.store.load_recovering(RUN)
        self.assertEqual(info["removedTemporaries"], [])
        self.assertEqual(self.store.stray_temporaries(RUN), [".tmp-live.part"])


class ControlCase(Base):
    def test_requests(self):
        with self.assertRaises(cp.CheckpointError):
            self.store.request(RUN, "pause")
        self.store.save(self.state())
        self.assertIsNone(self.store.pending(RUN))
        self.store.request(RUN, "pause")
        self.assertEqual(self.store.pending(RUN), "pause")
        self.store.clear_request(RUN)
        self.store.clear_request(RUN)
        self.assertIsNone(self.store.pending(RUN))
        with self.assertRaises(cp.CheckpointError):
            self.store.request(RUN, "explode")

    def test_lock_refuses_a_live_driver_and_takes_over_a_dead_one(self):
        self.store.save(self.state())
        other = cp.RunStore(self.tmp / "store", pid=os.getppid())
        other.acquire(RUN)
        self.assertEqual(self.store.holder(RUN), os.getppid())
        with self.assertRaises(cp.CheckpointError):
            self.store.acquire(RUN)
        child = subprocess.Popen([sys.executable, "-c", "pass"])
        child.wait()
        cp.atomic_write_json(self.store.run_dir(RUN) / "lock", {"pid": child.pid})
        self.assertIsNone(self.store.holder(RUN))
        self.store.acquire(RUN)
        self.store.release(RUN)
        self.assertFalse((self.store.run_dir(RUN) / "lock").exists())

    def test_lock_is_created_exclusively_and_a_stale_one_is_replaced(self):
        self.store.save(self.state())
        lock = self.store.run_dir(RUN) / "lock"
        lock.write_text("not json", encoding="utf-8")
        self.store.acquire(RUN)
        self.assertEqual(json.loads(lock.read_text(encoding="utf-8"))["pid"], self.store.pid)
        if os.name == "posix":
            self.assertEqual(lock.stat().st_mode & 0o777, 0o600)
        other = cp.RunStore(self.tmp / "store", pid=os.getppid())
        with mock.patch.object(cp, "_alive", return_value=True):
            with self.assertRaises(cp.CheckpointError):
                other.acquire(RUN)
        self.assertEqual(json.loads(lock.read_text(encoding="utf-8"))["pid"], self.store.pid)
        with mock.patch.object(cp.os, "open", side_effect=FileExistsError):
            with self.assertRaises(cp.CheckpointError):
                other.acquire(RUN)

    def test_alive_never_signals_off_posix(self):
        with mock.patch.object(cp.os, "name", "nt"), mock.patch.object(cp.os, "kill") as kill:
            self.assertFalse(cp._alive(os.getpid()))
        kill.assert_not_called()


class ArtifactCase(Base):
    def test_named_by_digest(self):
        self.store.save(self.state())
        ref = self.store.write_artifact(RUN, "patch", "diff\n")
        self.assertEqual(ref["bytes"], 5)
        self.assertEqual(ref["name"], "patch-" + ref["sha256"][:16])
        self.assertEqual(self.store.read_artifact(RUN, ref["name"]), b"diff\n")
        self.assertEqual(self.store.write_artifact(RUN, "patch", b"diff\n"), ref)
        for bad in ("../checkpoint.json", "patch", ""):
            with self.assertRaises(cp.CheckpointError):
                self.store.read_artifact(RUN, bad)


class ProfileCacheCase(Base):
    def setUp(self):
        super().setUp()
        self.repo = self.tmp / "project"
        for name, text in {"settings.gradle.kts": 'include(":app")\n',
                           "app/build.gradle.kts": "plugins {}\n",
                           "gradle/libs.versions.toml": "[versions]\n",
                           "app/src/main/A.kt": "a\n",
                           "app/build/generated/build.gradle": "ignored\n",
                           ".gitignore": "build/\n"}.items():
            path = self.repo / name
            path.parent.mkdir(parents=True, exist_ok=True)
            path.write_text(text, encoding="utf-8")
        git(self.repo, "init", "-q")
        git(self.repo, "add", "-A")
        git(self.repo, "commit", "-q", "-m", "base")
        self.cache = cp.ProfileCache(self.tmp / "store" / "cache")
        self.builds = 0

    def build(self, root):
        self.builds += 1
        return {"n": self.builds}

    def test_build_files_found_and_build_dirs_skipped(self):
        self.assertEqual(cp.build_files(self.repo), ["app/build.gradle.kts",
                                                     "gradle/libs.versions.toml",
                                                     "settings.gradle.kts"])

    def test_hit_and_deterministic_invalidation(self):
        profile, info = self.cache.get(self.repo, self.build)
        self.assertEqual((profile, info["result"]), ({"n": 1}, "miss"))
        profile, info = self.cache.get(self.repo, self.build)
        self.assertEqual((profile, info["result"], self.builds), ({"n": 1}, "hit", 1))

        (self.repo / "app/build.gradle.kts").write_text("plugins { x }\n", encoding="utf-8")
        profile, info = self.cache.get(self.repo, self.build)
        self.assertEqual(info["result"], "refreshed")
        self.assertIn("build file changed: app/build.gradle.kts", info["reasons"])
        self.assertIn("working tree status changed", info["reasons"])
        self.assertEqual(profile, {"n": 2})

        git(self.repo, "commit", "-q", "-am", "change")
        profile, info = self.cache.get(self.repo, self.build)
        self.assertEqual(info["result"], "refreshed")
        self.assertIn("git HEAD changed", info["reasons"])
        self.assertNotIn("build file changed: app/build.gradle.kts", info["reasons"])

        (self.repo / "gradle/libs.versions.toml").unlink()
        _, info = self.cache.get(self.repo, self.build)
        self.assertIn("build file changed: gradle/libs.versions.toml", info["reasons"])
        self.assertEqual(self.builds, 4)

    def test_a_source_change_also_invalidates_and_nothing_is_written_in_the_project(self):
        before = sorted(str(p) for p in self.repo.rglob("*") if ".git" not in p.parts)
        self.cache.get(self.repo, self.build)
        (self.repo / "app/src/main/A.kt").write_text("b\n", encoding="utf-8")
        _, info = self.cache.get(self.repo, self.build)
        self.assertEqual(info["reasons"], ["working tree status changed"])
        after = sorted(str(p) for p in self.repo.rglob("*") if ".git" not in p.parts)
        self.assertEqual(before, after)
        stored = json.loads(next((self.tmp / "store" / "cache").rglob("latest.json"))
                            .read_text(encoding="utf-8"))
        self.assertEqual(len(stored["fingerprint"]["head"]), 40)



class ReviewObligationCase(unittest.TestCase):
    def state(self, **record):
        task = {"id": "T1", "requiredReviews": ["security-reviewer"]}
        base = {"requiredReviews": ["security-reviewer"],
                "roles": ["implementer", "security-reviewer"],
                "reviewGate": {"required": ["security-reviewer"], "verdicts": {},
                               "stale": []}}
        base.update(record)
        return {"plan": {"tasks": [task, {"id": "T2"}]},
                "tasks": {"T1": base, "T2": {"roles": ["implementer"]}}}

    def test_a_sound_state_and_a_plan_without_mandatory_reviews(self):
        self.assertEqual(cp.review_obligation_problems(self.state()), [])
        self.assertEqual(cp.review_obligation_problems(
            {"plan": {"tasks": [{"id": "T1"}]}, "tasks": {"T1": {}}}), [])

    def test_a_lost_obligation_is_reported(self):
        cases = {"does not keep its mandatory reviews": {"requiredReviews": []},
                 "does not allocate its mandatory security-reviewer": {"roles": ["implementer"]},
                 "has no review gate": {"reviewGate": None}}
        for text, change in cases.items():
            with self.subTest(text):
                found = cp.review_obligation_problems(self.state(**change))
                self.assertTrue(any(text in p for p in found), found)
        missing = self.state()
        del missing["tasks"]["T1"]
        self.assertEqual(cp.review_obligation_problems(missing), ["task T1 has no record"])
        self.assertEqual(cp.review_obligation_problems(None),
                         ["checkpoint state is not an object"])


if __name__ == "__main__":
    unittest.main()
