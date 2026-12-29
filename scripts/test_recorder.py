"""Tests of the structured run recorder, its orchestrator wiring and stream capture.

The orchestrator cases reuse the temporary git project and stub `gradlew` of
test_orchestrator.py, so the worker and the independent verifier run for real
without Gradle, a JDK or a model. Made-up credentials are assembled at run
time so that the repository secret scan does not see them. No network.
"""

import json
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import checkpoint  # noqa: E402
import contracts  # noqa: E402
import orchestrator as orch  # noqa: E402
import recorder  # noqa: E402
import runtime as rt  # noqa: E402
from test_clarification import OWNER, RESPONDENTS, answer_for, offline_gap_scope  # noqa: E402
from test_orchestrator import BINDER, Base, Crash, RoutingBase, edit, task  # noqa: E402

RUN = "ORC-0123456789ab"
SCHEMA = HERE.parent / "schemas" / "records" / "run-event.v1.schema.json"
GITHUB_TOKEN = "gh" + "p_" + "A1b2C3d4E5f6G7h8I9j0K1l2M3n4O5p6Q7r8"


def clock():
    """A deterministic clock: one second per call."""
    state = {"n": 0}

    def now():
        state["n"] += 1
        return "2026-01-01T00:%02d:%02d.000000Z" % divmod(state["n"], 60)
    return now


def lines(path):
    return [json.loads(line) for line in Path(path).read_text(encoding="ascii").splitlines()]


class TempCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.dir = Path(self._tmp.name) / "recording"

    def recorder(self):
        return recorder.RunRecorder(self.dir, RUN, clock=clock())

    def populated(self):
        rec = self.recorder()
        rec.record("run_started", status="running", key="start", payload={"workflow": "feature"})
        rec.record("agent_dispatched", actor="specialist:implementer", task_id="T1",
                   status="dispatched", payload={"role": "implementer", "attempt": 1})
        rec.record("agent_completed", actor="specialist:implementer", task_id="T1",
                   status="completed", payload={"usage": {"tokens": 10}},
                   unavailable=[("usage.costUsd", "the stub runtime does not report it")])
        rec.record("verification_run", actor="verifier:independent", task_id="T1",
                   status="failed", payload={"kind": "test", "exitCode": 1})
        rec.record("issue_raised", task_id="T1", status="failed",
                   payload={"category": "verification", "reason": "tests failed",
                            "links": ["https://example.invalid/pr/1"]})
        rec.record("repair_attempt", task_id="T1", status="retry", payload={"nextAttempt": 2})
        rec.record("clarification_answered", actor="owner:example", status="answered",
                   requirement_revision=2, payload={"respondent_role": "owner"})
        rec.record("run_finished", status="completed", key="finish")
        rec.write_summary()
        return rec


class SchemaCase(unittest.TestCase):
    def test_committed_schema_matches_the_field_table(self):
        self.assertEqual(json.loads(SCHEMA.read_text(encoding="utf-8")),
                         contracts.json_schema("run-event"))
        schema = contracts.json_schema("run-event")
        self.assertEqual(schema["properties"]["schema_version"]["const"], 1)
        self.assertNotIn("schemaVersion", schema["properties"])
        self.assertEqual(schema["properties"]["payload"], {
            "type": "object", "description": "Structured detail of the event; open by design."})
        self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]))

    def test_event_shape_problems(self):
        with tempfile.TemporaryDirectory() as tmp:
            event = recorder.RunRecorder(Path(tmp), RUN).record("run_started")
        self.assertEqual(recorder.event_problems(event), [])
        for change in ({"seq": 0}, {"timestamp": "yesterday"}, {"event_type": "other"},
                       {"actor": "nobody"}, {"event_id": "x"}, {"extra": 1},
                       {"schema_version": 2}, {"status": "Has Spaces"},
                       {"artifact_refs": [{"name": "a"}]},
                       {"availability_notes": [{"field": "x"}]},
                       {"prev_event_sha256": "abc"}):
            with self.subTest(change):
                self.assertTrue(recorder.event_problems(dict(event, **change)))
        self.assertTrue(recorder.event_problems({k: v for k, v in event.items()
                                                 if k != "payload"}))

    def test_every_event_type_names_a_known_stream(self):
        streams = set(recorder.STREAM_FILES)
        for kind, stream in contracts.RUN_EVENT_STREAMS.items():
            with self.subTest(kind):
                self.assertTrue(stream is None or stream in streams)


class AppendCase(TempCase):
    def test_sequence_chain_and_streams(self):
        rec = self.populated()
        events = lines(self.dir / recorder.EVENTS)
        self.assertEqual([e["seq"] for e in events], list(range(1, 9)))
        self.assertIsNone(events[0]["prev_event_sha256"])
        for before, after in zip(events, events[1:]):
            self.assertEqual(after["prev_event_sha256"], recorder.event_sha256(before))
        self.assertEqual(len({e["event_id"] for e in events}), 8)
        self.assertEqual([e["event_type"] for e in lines(self.dir / "agent-runs.jsonl")],
                         ["agent_dispatched", "agent_completed"])
        self.assertEqual([e["seq"] for e in lines(self.dir / "issues-raised.jsonl")], [5, 6])
        self.assertEqual(len(lines(self.dir / "verification-runs.jsonl")), 1)
        self.assertEqual(lines(self.dir / "clarifications.jsonl")[0]["actor"], "owner:example")
        self.assertEqual(recorder.verify_recording(self.dir), [])
        self.assertEqual(rec.watermark(), {"eventSeq": 8,
                                           "chainSha256": recorder.event_sha256(events[-1])})

    def test_a_key_is_recorded_once_also_after_reopening(self):
        rec = self.recorder()
        self.assertIsNotNone(rec.record("run_started", key="start"))
        self.assertIsNone(rec.record("run_started", key="start"))
        self.assertTrue(rec.has("start"))
        again = self.recorder()
        self.assertEqual(again.seq, 1)
        self.assertIsNone(again.record("run_started", key="start"))
        first = again.record("issue_raised", status="failed", payload={"reason": "same"})
        second = again.record("issue_raised", status="failed", payload={"reason": "same"})
        self.assertNotEqual(first["event_id"], second["event_id"])  # never collapsed
        self.assertEqual(again.seq, 3)

    def test_a_second_recorder_of_the_same_run_continues_the_log(self):
        first, second = self.recorder(), self.recorder()
        first.record("run_started")
        second.record("run_resumed")
        first.record("run_finished")
        self.assertEqual([e["seq"] for e in lines(self.dir / recorder.EVENTS)], [1, 2, 3])
        first.write_summary()
        self.assertEqual(recorder.verify_recording(self.dir), [])

    def test_failed_attempts_are_counted_never_dropped(self):
        summary = self.populated().write_summary()
        self.assertEqual(summary["issues"]["failures"], 1)
        self.assertEqual(summary["issues"]["repairAttempts"], 1)
        self.assertEqual(summary["issues"]["links"], ["https://example.invalid/pr/1"])
        self.assertEqual(summary["verification"], {"runs": 1, "byVerdict": {"failed": 1},
                                                   "byKind": {"test": 1}, "failed": 1})
        self.assertEqual(summary["tasks"]["T1"]["failures"], 1)
        self.assertEqual(summary["tasks"]["T1"]["attempts"], 1)
        self.assertEqual(summary["final_status"], "completed")
        self.assertEqual(summary["requirement_revisions"], [2])
        self.assertEqual(summary["agent_runs"]["tokens"], 10)
        self.assertEqual(summary["agent_runs"]["unavailable"], {"usage.costUsd": 1})
        # Reported by nobody: null, never a made-up zero.
        self.assertIsNone(summary["agent_runs"]["costUsd"])
        self.assertIsNone(summary["agent_runs"]["seconds"])
        self.assertEqual(summary["agent_runs"]["reportedBy"],
                         {"tokens": 1, "costUsd": 0, "seconds": 0, "toolCalls": 1})
        self.assertEqual(summary["clarifications"]["byRespondentRole"], {"owner": 1})
        self.assertEqual(summary["timeline"]["first_seq"], 1)
        self.assertEqual(summary["timeline"]["last_seq"], 8)
        self.assertEqual(summary["streams"], {"clarifications": 1, "agent_runs": 2,
                                              "verification_runs": 1, "issues_raised": 2})

    def test_capability_claims_are_counted_apart(self):
        rec = self.recorder()
        binding = {"suggested": [{"kind": "skill", "name": "material3"}],
                   "selected": {"specialist": "data-impl", "skills": ["room"]},
                   "supplied": {"via": "headless-prompt",
                                "specialist": {"name": "data-impl", "sha256": "a" * 64},
                                "skills": [{"name": "room", "sha256": "b" * 64}]},
                   "notSupplied": [], "nativeSubagentInvoked": False}
        rec.record("agent_dispatched", task_id="T1", status="dispatched",
                   payload={"role": "implementer", "attempt": 1, "capabilityBinding": binding})
        rec.record("agent_dispatched", task_id="T1", status="dispatched",
                   payload={"role": "security-reviewer", "attempt": 1, "capabilityBinding": {
                       "selected": {"specialist": "android-security-reviewer", "skills": []},
                       "supplied": {"via": "none", "specialist": None, "skills": []},
                       "notSupplied": [{"kind": "agent", "name": "android-security-reviewer"}],
                       "nativeSubagentInvoked": False}})
        rec.record("verification_run", task_id="T1", status="approve",
                   payload={"scope": "review", "kind": "security", "mandatoryReview": True})
        summary = rec.write_summary()
        caps = summary["capabilities"]
        self.assertEqual(caps["dispatches"], 2)
        self.assertEqual(caps["suggested"], {"skill:material3": 1})
        self.assertEqual(caps["selectedSpecialists"], {"data-impl": 1,
                                                       "android-security-reviewer": 1})
        self.assertEqual(caps["selectedSkills"], {"room": 1})
        self.assertEqual(caps["suppliedSpecialists"], {"data-impl": 1})
        self.assertEqual(caps["suppliedSkills"], {"room": 1})
        self.assertEqual(caps["suppliedVia"], {"headless-prompt": 1, "none": 1})
        self.assertEqual(caps["notSupplied"], 1)
        self.assertEqual(caps["nativeSubagentInvoked"], 0)
        self.assertEqual(summary["mandatory_reviews"], {"reviews": 1,
                                                        "byVerdict": {"approve": 1}})
        self.assertEqual(recorder.verify_recording(self.dir), [])

    def test_partial_reporting_is_counted(self):
        rec = self.recorder()
        rec.record("agent_completed", task_id="T1", status="completed",
                   payload={"usage": {"tokens": 7}},
                   unavailable=[("usage.costUsd", "x"), ("usage.seconds", "x")])
        rec.record("agent_completed", task_id="T1", status="completed", payload={"usage": {}},
                   unavailable=[("usage.tokens", "x"), ("usage.costUsd", "x"),
                                ("usage.seconds", "x"), ("tool_calls", "x")])
        agents = rec.write_summary()["agent_runs"]
        self.assertEqual(agents["tokens"], 7)
        self.assertEqual(agents["reportedBy"],
                         {"tokens": 1, "costUsd": 0, "seconds": 0, "toolCalls": 1})
        self.assertEqual(agents["toolCalls"], 0)  # one session observed, and saw none

    def test_a_summary_with_no_sessions_reports_no_metric(self):
        rec = self.recorder()
        rec.record("run_started", status="running")
        agents = rec.write_summary()["agent_runs"]
        for name in ("tokens", "costUsd", "seconds", "toolCalls"):
            self.assertIsNone(agents[name], name)

    def test_unavailable_fields_are_marked(self):
        event = self.recorder().record(
            "agent_completed", unavailable=[("usage.tokens", "not reported")])
        self.assertEqual(event["availability_notes"],
                         [{"field": "usage.tokens", "reason": "not reported"}])
        self.assertEqual(event["payload"], {})

    def test_secrets_are_redacted_and_a_surviving_secret_withholds_the_payload(self):
        event = self.recorder().record("issue_raised", payload={"reason": "x " + GITHUB_TOKEN})
        self.assertEqual(event["payload"]["reason"], "x [redacted:github-token]")
        with mock.patch.object(recorder.redaction, "redact_structure", lambda v, env=None: v):
            event = self.recorder().record("issue_raised",
                                           payload={"reason": "x " + GITHUB_TOKEN})
        self.assertEqual(event["payload"], {"withheld": True})
        self.assertEqual(event["availability_notes"][-1]["field"], "payload")
        self.assertNotIn(GITHUB_TOKEN.encode(), (self.dir / recorder.EVENTS).read_bytes())

    def test_a_malformed_event_is_refused_and_nothing_is_written(self):
        rec = self.recorder()
        with self.assertRaises(recorder.RecorderError):
            rec.record("no_such_event")
        with self.assertRaises(recorder.RecorderError):
            rec.record("run_started", actor="not an actor")
        with self.assertRaises(recorder.RecorderError):
            rec.record("run_started", task_id="bad id with spaces")
        self.assertEqual(rec.seq, 0)
        self.assertFalse((self.dir / recorder.EVENTS).exists())
        with self.assertRaises(recorder.RecorderError):
            recorder.RunRecorder(self.dir, "not a run id")

    def test_long_and_odd_values_are_bounded(self):
        event = self.recorder().record("run_started", payload={
            "text": "a" * 10000, "number": float("nan"), "items": list(range(1000)),
            "obj": object()})
        self.assertTrue(event["payload"]["text"].endswith("[truncated]"))
        self.assertIsNone(event["payload"]["number"])
        self.assertEqual(len(event["payload"]["items"]), 500)
        self.assertIsInstance(event["payload"]["obj"], str)


class CrashRecoveryCase(TempCase):
    def test_a_torn_last_line_is_quarantined_and_recorded(self):
        self.populated()
        with open(self.dir / recorder.EVENTS, "ab") as handle:
            handle.write(b'{"seq": 9, "cut')
        rec = self.recorder()
        self.assertEqual(len(rec.repairs), 1)
        gap = rec.events[-1]
        self.assertEqual((gap["seq"], gap["event_type"], gap["status"]),
                         (9, "recording_gap", "repaired"))
        self.assertEqual(gap["availability_notes"][0]["field"], "event")
        quarantined = list((self.dir / recorder.QUARANTINE).iterdir())
        self.assertEqual([p.read_bytes() for p in quarantined], [b'{"seq": 9, "cut'])
        rec.write_summary()
        self.assertEqual(recorder.verify_recording(self.dir), [])

    def test_a_missing_stream_line_is_written_again(self):
        self.populated()
        path = self.dir / "issues-raised.jsonl"
        kept = path.read_text(encoding="ascii").splitlines()[:-1]
        path.write_text("".join(line + "\n" for line in kept), encoding="ascii")
        self.assertTrue(any("issues-raised.jsonl" in p
                            for p in recorder.verify_recording(self.dir)))
        self.recorder().write_summary()
        self.assertEqual(recorder.verify_recording(self.dir), [])

    def test_watermark_reconcile(self):
        rec = self.populated()
        mark = rec.watermark()
        self.assertEqual(rec.reconcile(mark), [])
        self.assertEqual(rec.reconcile(None), [])
        rec.record("run_resumed")
        self.assertEqual(rec.reconcile(mark), [])  # the log may be ahead
        self.assertIn("events were lost", rec.reconcile(dict(mark, eventSeq=50))[0])
        self.assertIn("not the one", rec.reconcile(dict(mark, chainSha256="0" * 64))[0])
        self.assertIn("malformed", rec.reconcile({"eventSeq": "x"})[0])

    def test_refresh_summary(self):
        self.populated()
        self.recorder().record("run_resumed")
        self.assertTrue(any("checksum" in p for p in recorder.verify_recording(self.dir)))
        summary = recorder.refresh_summary(self.dir)
        self.assertEqual(summary["event_count"], 9)
        self.assertEqual(recorder.verify_recording(self.dir), [])


class TamperCase(TempCase):
    def rewrite(self, change):
        path = self.dir / recorder.EVENTS
        events = path.read_text(encoding="ascii").splitlines()
        events = change(events)
        path.write_text("".join(line + "\n" for line in events), encoding="ascii")
        return recorder.verify_recording(self.dir)

    def test_an_edited_payload_is_detected(self):
        self.populated()

        def edit_line(events):
            event = json.loads(events[3])
            event["status"] = "passed"
            events[3] = recorder.canonical(event)
            return events
        problems = self.rewrite(edit_line)
        self.assertTrue(any("chain is broken" in p for p in problems), problems)
        self.assertTrue(any("checksum" in p for p in problems), problems)
        self.assertTrue(any("verification-runs.jsonl" in p for p in problems), problems)

    def test_a_removed_or_reordered_line_is_detected(self):
        self.populated()
        problems = self.rewrite(lambda events: events[:2] + events[3:])
        self.assertTrue(any("breaks the sequence" in p for p in problems), problems)
        problems = self.rewrite(lambda events: [events[1], events[0]] + events[2:])
        self.assertTrue(any("breaks the sequence" in p for p in problems), problems)
        self.assertTrue(any("chain is broken" in p for p in problems), problems)

    def test_schema_violations_and_garbage_are_detected(self):
        self.populated()

        def bad(events):
            event = json.loads(events[0])
            event["event_type"] = "made_up"
            return [recorder.canonical(event), "not json"] + events[2:]
        problems = self.rewrite(bad)
        self.assertTrue(any("event_type" in p for p in problems), problems)
        self.assertTrue(any("not a JSON object" in p for p in problems), problems)
        with self.assertRaises(recorder.RecorderError):
            self.recorder()  # refuses to append to a damaged log

    def test_a_missing_or_foreign_summary_is_detected(self):
        self.populated()
        (self.dir / recorder.SUMMARY).unlink()
        self.assertIn("run-summary.json is missing", recorder.verify_recording(self.dir))
        self.assertEqual(recorder.verify_recording(self.dir, require_summary=False), [])
        checkpoint.atomic_write_json(self.dir / recorder.SUMMARY, {"schema_version": 9})
        self.assertTrue(recorder.verify_recording(self.dir))
        self.assertEqual(recorder.verify_recording(Path(self._tmp.name) / "none"),
                         ["no recording in that directory"])


class StreamJsonCase(unittest.TestCase):
    def request(self, tmp):
        return rt.make_request(run_id=RUN, task_id="T1", role="implementer", attempt=1,
                               lease_token=1, base_revision="a" * 40, packet={}, cwd=tmp,
                               allowed_paths=["app/"], timeout_seconds=10, budget_usd=1.0)

    def stream(self, private_path):
        events = [
            {"type": "system", "subtype": "init"},
            {"type": "assistant", "message": {"content": [
                {"type": "text", "text": "reading"},
                {"type": "tool_use", "id": "tu1", "name": "Read",
                 "input": {"file_path": private_path + "/app/A.kt"}},
                {"type": "tool_use", "id": "tu2", "name": "Write",
                 "input": {"file_path": "/etc/hosts"}},
                {"type": "tool_use", "id": "tu3", "name": "Grep", "input": {"pattern": "x"}}]}},
            {"type": "user", "message": {"content": [
                {"type": "tool_result", "tool_use_id": "tu1", "is_error": False},
                {"type": "tool_result", "tool_use_id": "tu2", "is_error": True}]}},
            {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
             "result": 'done\n{"status": "completed", "summary": "ok"}',
             "total_cost_usd": 0.25, "usage": {"input_tokens": 100, "output_tokens": 20}}]
        return ("\n".join(json.dumps(e) for e in events) + "\nnot json\n").encode("utf-8")

    def test_tool_calls_and_usage_are_observed(self):
        redactor = rt.Redactor([("/workspace/project", "<project>")])
        body = rt.parse_stream_result(self.stream("/workspace/project"), b"", 0, False, 2.0,
                                      redactor)
        self.assertEqual(body["status"], rt.COMPLETED)
        self.assertEqual(body["usage"]["tokens"], 120)
        self.assertEqual(body["usage"]["costUsd"], 0.25)
        calls = body["observed"]["toolCalls"]
        self.assertEqual([(c["tool"], c["status"]) for c in calls],
                         [("Read", "ok"), ("Write", "error"), ("Grep", "no_result")])
        self.assertEqual(calls[0]["target"], "<project>/app/A.kt")
        self.assertEqual(body["observed"]["unreadableLines"], 1)
        self.assertTrue(body["observed"]["resultSeen"])

    def test_a_stream_cut_by_a_timeout_keeps_what_was_seen(self):
        partial = b"\n".join(self.stream("/x").splitlines()[:2])
        body = rt.parse_stream_result(partial, b"", -9, True, 9.0, rt.Redactor())
        self.assertEqual(body["status"], rt.TIMEOUT)
        self.assertEqual(len(body["observed"]["toolCalls"]), 3)
        self.assertFalse(body["observed"]["resultSeen"])

    def test_stream_mode_is_opt_in(self):
        with tempfile.TemporaryDirectory() as tmp:
            request = self.request(tmp)
            plain = rt.claude_argv("claude", request)
            self.assertEqual(plain[plain.index("--output-format") + 1], "json")
            self.assertNotIn("--verbose", plain)
            streamed = rt.claude_argv("claude", request, stream=True)
            self.assertEqual(streamed[streamed.index("--output-format") + 1], "stream-json")
            self.assertIn("--verbose", streamed[:streamed.index("--")])
            stream = self.stream(tmp)
            runner = lambda argv, cwd, env, timeout: (0, stream, b"", False)  # noqa: E731
            off = rt.ClaudeCodeRuntime("claude", runner=lambda *a: (
                0, json.dumps({"result": "ok", "usage": {}}).encode(), b"", False), env={})
            self.assertNotIn("observed", off.invoke(request))
            on = rt.ClaudeCodeRuntime("claude", runner=runner, env={}, stream_events=True)
            self.assertIn("--verbose", on.argv(request))
            response = on.invoke(request)
            self.assertEqual(len(response["observed"]["toolCalls"]), 3)
            self.assertEqual(rt.ClaudeCodeRuntime.observes,
                             ("tokens", "costUsd", "seconds", "turns"))
            self.assertEqual(rt.StubRuntime.observes, ())


class OrchestratedCase(Base):
    SCRIPT = {"T1:implementer": edit("app/src/main/A.kt", "changed A\n"),
              "T2:implementer": edit("app/src/main/B.kt", "changed B\n")}

    def recording(self, run_id):
        return self.store.run_dir(run_id) / recorder.DIRECTORY

    def events(self, run_id):
        return lines(self.recording(run_id) / recorder.EVENTS)

    def test_a_run_with_a_failed_attempt_and_a_repair_is_recorded(self):
        script = {"T1:implementer": [edit("app/src/main/A.kt", "FAIL\n"),
                         dict(edit("app/src/main/A.kt", "fixed\n"), toolCalls=[
                             {"tool": "Edit", "target": "app/src/main/A.kt", "status": "ok"}])]}
        state, _, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"]))
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        run_id = state["runId"]
        events = self.events(run_id)
        kinds = [e["event_type"] for e in events]
        self.assertEqual(kinds[0], "run_started")
        self.assertEqual(kinds[-1], "run_finished")
        self.assertEqual(events[-1]["status"], orch.COMPLETED)
        # Two implementer attempts and the reviewer of the second; every
        # dispatch records its capability binding.
        dispatched = [e for e in events if e["event_type"] == "agent_dispatched"]
        self.assertEqual([e["payload"]["role"] for e in dispatched],
                         ["implementer", "implementer", "reviewer"])
        self.assertTrue(all("capabilityBinding" in e["payload"] for e in dispatched))
        failures = [e for e in events if e["event_type"] == "issue_raised"]
        self.assertEqual(len(failures), 1)
        self.assertEqual(failures[0]["payload"]["category"], "verification")
        self.assertTrue(failures[0]["payload"]["willRetry"])
        repairs = [e for e in events if e["event_type"] == "repair_attempt"]
        self.assertEqual(repairs[0]["payload"]["nextAttempt"], 2)
        verifications = [e for e in events if e["event_type"] == "verification_run"]
        scopes = [(v["payload"]["scope"], v["status"]) for v in verifications]
        self.assertIn(("worker", "failed"), scopes)
        self.assertIn(("independent", "passed"), scopes)
        self.assertIn(("final", "passed"), scopes)
        self.assertTrue(all(v["payload"]["kind"] == "test" for v in verifications
                            if v["payload"]["scope"] != "review"))
        completed = [e for e in events if e["event_type"] == "agent_completed"]
        notes = {n["field"] for n in completed[0]["availability_notes"]}
        self.assertLessEqual({"usage.tokens", "usage.costUsd", "usage.seconds",
                              "tool_calls"}, notes)
        self.assertNotIn("tokens", completed[0]["payload"]["usage"])  # never a made-up zero
        tools = [e for e in events if e["event_type"] == "tool_call"]
        self.assertEqual([(t["payload"]["tool"], t["status"]) for t in tools], [("Edit", "ok")])
        accepted = [e for e in events if e["event_type"] == "run_transition"
                    and e["payload"]["label"] == "accepted"]
        self.assertEqual(accepted[0]["artifact_refs"][0]["sha256"],
                         state["tasks"]["T1"]["patch"]["sha256"])
        self.assertEqual(recorder.verify_recording(self.recording(run_id)), [])
        summary = json.loads((self.recording(run_id) / recorder.SUMMARY).read_text())
        self.assertEqual(summary["issues"]["failures"], 1)
        self.assertEqual(summary["issues"]["repairAttempts"], 1)
        self.assertEqual(summary["tasks"]["T1"]["attempts"], 2)
        agents = summary["agent_runs"]
        for name in ("tokens", "costUsd", "seconds"):
            self.assertIsNone(agents[name], name)  # the stub reports none of them
        # Only the second session exposed tool calls.
        self.assertEqual(agents["reportedBy"]["toolCalls"], 1)
        self.assertEqual(agents["toolCalls"], 1)
        self.assertEqual(summary["final_status"], orch.COMPLETED)
        saved = self.store.load(run_id)
        # The last checkpoint was saved before its transition and run_finished events.
        self.assertEqual(saved["recording"]["eventSeq"], len(events) - 2)
        transitions = [e["payload"]["checkpointSeq"] for e in events
                       if e["event_type"] == "run_transition"]
        self.assertEqual(transitions, sorted(transitions))
        self.assertEqual(transitions[-1], saved["seq"])
        self.assertEqual(self.store.audit_clean(run_id), [])

    def test_exhausted_attempts_are_recorded_as_failures(self):
        state, _, _ = self.run_plan({"T1:implementer": edit("app/src/main/A.kt", "FAIL\n")},
                                    task("T1", ["app/src/main/A.kt"]), mode="quick")
        self.assertEqual(state["state"], orch.FAILED)
        events = self.events(state["runId"])
        failures = [e for e in events if e["event_type"] == "issue_raised"]
        self.assertEqual(len(failures), state["tasks"]["T1"]["failures"])
        self.assertFalse(failures[-1]["payload"]["willRetry"])
        self.assertEqual(events[-1]["event_type"], "run_finished")
        self.assertEqual(events[-1]["status"], orch.FAILED)

    def test_resume_continues_the_log_without_duplicates(self):
        engine = self.orchestrator(rt.StubRuntime(self.SCRIPT), self.crash_at("accepted:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(task("T1", ["app/src/main/A.kt"]),
                                              task("T2", ["app/src/main/B.kt"])),
                         "standard", {"concurrency": 1})
        run_id = self.store.list_runs()[0]
        before = self.events(run_id)
        done = self.orchestrator(rt.StubRuntime(self.SCRIPT)).resume(self.repo, run_id)
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        events = self.events(run_id)
        self.assertEqual(events[:len(before)], before)  # append-only
        self.assertEqual([e["seq"] for e in events], list(range(1, len(events) + 1)))
        self.assertEqual(len({e["event_id"] for e in events}), len(events))
        self.assertEqual(sum(e["event_type"] == "run_started" for e in events), 1)
        self.assertEqual(sum(e["event_type"] == "run_resumed" for e in events), 1)
        self.assertFalse(any(e["event_type"] == "recording_gap" for e in events))
        self.assertEqual(recorder.verify_recording(self.recording(run_id)), [])

    def crash_at(self, label):
        def hook(name):
            if name == label:
                raise Crash()
        return hook

    def test_a_transition_saved_but_not_recorded_is_marked_as_a_gap(self):
        engine = self.orchestrator(rt.StubRuntime(self.SCRIPT))
        real = engine._rec_transition

        def crash(state, label, task_id=""):
            if label == "accepted":
                raise Crash()
            return real(state, label, task_id)
        with mock.patch.object(engine, "_rec_transition", crash), self.assertRaises(Crash):
            engine.start(self.repo, self.plan(task("T1", ["app/src/main/A.kt"])))
        run_id = self.store.list_runs()[0]
        done = self.orchestrator(rt.StubRuntime(self.SCRIPT)).resume(self.repo, run_id)
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        gaps = [e for e in self.events(run_id) if e["event_type"] == "recording_gap"]
        self.assertEqual(len(gaps), 1)
        self.assertEqual(gaps[0]["availability_notes"][0]["field"], "transition")
        self.assertEqual(recorder.verify_recording(self.recording(run_id)), [])

    def test_a_shortened_log_is_reported_on_resume(self):
        engine = self.orchestrator(rt.StubRuntime(self.SCRIPT), self.crash_at("accepted:T1"))
        with self.assertRaises(Crash):
            engine.start(self.repo, self.plan(task("T1", ["app/src/main/A.kt"]),
                                              task("T2", ["app/src/main/B.kt"])),
                         "standard", {"concurrency": 1})
        run_id = self.store.list_runs()[0]
        path = self.recording(run_id) / recorder.EVENTS
        kept = path.read_text(encoding="ascii").splitlines()[:3]
        path.write_text("".join(line + "\n" for line in kept), encoding="ascii")
        done = self.orchestrator(rt.StubRuntime(self.SCRIPT)).resume(self.repo, run_id)
        self.assertEqual(done["state"], orch.COMPLETED)  # the run is never stopped by it
        issues = [e for e in self.events(run_id) if e["event_type"] == "issue_raised"]
        self.assertEqual(issues[0]["payload"]["category"], "recording-integrity")
        self.assertIn("events were lost", issues[0]["payload"]["reason"])

    def test_clarifications_are_recorded_with_attribution(self):
        engine = self.orchestrator(rt.StubRuntime(self.SCRIPT))
        state = engine.start(self.repo, self.plan(task("T1", ["app/src/main/A.kt"])), "quick",
                             {"concurrency": 1}, clarification={
                                 "scope": offline_gap_scope(), "respondents": RESPONDENTS})
        self.assertEqual(state["state"], orch.WAITING_FOR_INPUT)
        book = state["clarification"]
        open_ = [q for q in book["questions"] if q["status"] == "open" and q["blocking"]]
        with self.assertRaises(orch.OrchestratorError):
            engine.answer(self.repo, state["runId"],
                          [answer_for(book, q, "worker:x") for q in open_])
        engine.answer(self.repo, state["runId"], [answer_for(book, q) for q in open_])
        run_id = state["runId"]
        stream = lines(self.recording(run_id) / "clarifications.jsonl")
        kinds = [e["event_type"] for e in stream]
        self.assertEqual(kinds[0], "clarification_opened")
        self.assertEqual(kinds.count("clarification_asked"), len(book["questions"]))
        self.assertIn("clarification_answer_refused", kinds)
        answered = [e for e in stream if e["event_type"] == "clarification_answered"]
        self.assertEqual(len(answered), len(open_))
        self.assertEqual({e["actor"] for e in answered}, {OWNER})
        self.assertEqual({e["payload"]["respondent_role"] for e in answered}, {"owner"})
        self.assertTrue(all(e["requirement_revision"] >= 1 for e in stream))
        asked = [e for e in stream if e["event_type"] == "clarification_asked"][0]
        self.assertTrue(asked["payload"]["question_text"])
        done = self.orchestrator(rt.StubRuntime(self.SCRIPT)).resume(self.repo, run_id)
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        again = lines(self.recording(run_id) / "clarifications.jsonl")
        self.assertEqual(len({e["event_id"] for e in again}), len(again))
        self.assertEqual(recorder.verify_recording(self.recording(run_id)), [])

    def test_recording_can_be_turned_off(self):
        redactor = rt.Redactor([(str(self.repo), "<project>")])
        engine = orch.Orchestrator(self.store, rt.StubRuntime(self.SCRIPT), redactor=redactor,
                                   verify_timeout=60, recording=False)
        state = engine.start(self.repo, self.plan(task("T1", ["app/src/main/A.kt"])))
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertFalse(self.recording(state["runId"]).exists())
        self.assertNotIn("recording", state)

    def test_a_recording_failure_never_stops_the_run(self):
        with mock.patch.object(recorder.RunRecorder, "record", side_effect=OSError("disk")):
            state, _, _ = self.run_plan(self.SCRIPT, task("T1", ["app/src/main/A.kt"]))
        self.assertEqual(state["state"], orch.COMPLETED)
        self.assertEqual(state["recordingProblems"], ["OSError: disk"])

    def test_secret_text_from_a_specialist_never_reaches_the_recording(self):
        secret = "see %s with %s" % (self.repo, "sk-" + "ant-" + "api03-abcdefghijk")
        plan = self.plan(task("T1", ["app/"], checks=False), workflow="explain")
        state = self.orchestrator(rt.StubRuntime({"T1": {"summary": secret}})).start(
            self.repo, plan, "enterprise")
        for path in self.recording(state["runId"]).iterdir():
            self.assertNotIn(b"sk-ant", path.read_bytes(), path.name)



class RoutedRecordingCase(RoutingBase):
    """ORCH-06: the retained evidence of an interrupted routed run with a
    mandatory security review is complete, append-only and redacted."""

    SCRIPT = {"T1:implementer": edit("app/src/main/A.kt", "changed A\n"),
              "T2:implementer": edit("app/src/main/B.kt", "changed B\n")}

    def test_an_interrupted_routed_run_keeps_complete_redacted_evidence(self):
        tasks = (task("T1", ["app/src/main/A.kt"], specialist="data-impl", skills=["room"],
                      requiredReviews=["security-reviewer"]),
                 task("T2", ["app/src/main/B.kt"], ["T1"], specialist="unit-test-writer",
                      skills=["testing"]))

        def hook(name):
            if name == "accepted:T1":
                raise Crash()

        with self.assertRaises(Crash):
            self.orchestrator(rt.StubRuntime(self.SCRIPT), hook).start(
                self.repo, self.plan(*tasks), "standard")
        run_id = self.store.list_runs()[0]
        done = self.orchestrator(rt.StubRuntime(self.SCRIPT)).resume(self.repo, run_id)
        self.assertEqual(done["state"], orch.COMPLETED, done["stopReason"])
        directory = self.store.run_dir(run_id) / recorder.DIRECTORY
        self.assertEqual(recorder.verify_recording(directory), [])
        events = lines(directory / recorder.EVENTS)
        dispatched = [e for e in events if e["event_type"] == "agent_dispatched"]
        # T1 implementer, reviewer and security reviewer; T2 implementer and
        # reviewer. Nothing accepted before the interruption is dispatched again.
        roles = sorted((e["task_id"], e["payload"]["role"]) for e in dispatched)
        self.assertEqual(roles, [("T1", "implementer"), ("T1", "reviewer"),
                                 ("T1", "security-reviewer"), ("T2", "implementer"),
                                 ("T2", "reviewer")])
        for event in dispatched:
            binding = event["payload"]["capabilityBinding"]
            with self.subTest(task=event["task_id"], role=event["payload"]["role"]):
                self.assertIs(binding["nativeSubagentInvoked"], False)
                self.assertEqual(binding["supplied"]["via"], "headless-prompt")
                self.assertEqual(binding["executionRole"], event["payload"]["role"])
        summary = json.loads((directory / "run-summary.json").read_text(encoding="utf-8"))
        caps = summary["capabilities"]
        self.assertEqual(caps["dispatches"], 5)
        self.assertEqual(caps["suppliedSpecialists"]["data-impl"], 1)
        self.assertEqual(caps["suppliedSpecialists"]["unit-test-writer"], 1)
        self.assertEqual(caps["suppliedSpecialists"]["android-security-reviewer"], 1)
        self.assertEqual(caps["nativeSubagentInvoked"], 0)
        self.assertEqual(summary["mandatory_reviews"]["byVerdict"], {"approve": 1})
        self.assertEqual(sum(e["event_type"] == "run_resumed" for e in events), 1)
        # Names and digests only: no guidance text, no local path.
        guidance = BINDER.bind("data-impl", ["room"])
        texts = [guidance["specialist"]["text"][:300], guidance["skills"][0]["text"][:300]]
        stored = [directory / name for name in sorted(p.name for p in directory.iterdir())]
        stored += [self.store.run_dir(run_id) / "record.json"]
        for path in stored:
            data = path.read_text(encoding="utf-8")
            with self.subTest(path=path.name):
                for text in texts:
                    self.assertNotIn(text, data)
                self.assertNotIn(str(self.tmp), data)


class IssueCategoryCase(unittest.TestCase):
    def test_categories_and_check_kinds(self):
        self.assertEqual(orch.issue_category("worker: a file outside the allowed paths"), "scope")
        self.assertEqual(orch.issue_category("independent verification rejected C1: x"),
                         "verification")
        self.assertEqual(orch.issue_category("specialist failed: x"), "specialist-failure")
        self.assertEqual(orch.issue_category("something new"), "other")
        self.assertEqual(orch.check_kind(":app:testDebugUnitTest"), "test")
        self.assertEqual(orch.check_kind(":app:lintDebug"), "lint")
        self.assertEqual(orch.check_kind(":app:assembleDebug"), "build")
        self.assertEqual(orch.check_kind(":app:connectedDebugAndroidTest"), "emulator")
        self.assertEqual(orch.check_kind("other"), "check")


if __name__ == "__main__":
    unittest.main()
