"""Tests of the public-safe run export and of `aat export-run`.

Recordings are written with `recorder.RunRecorder` in temporary directories,
holding made-up private values: paths, emails, user names, identifiers and
credentials. The credentials are assembled at run time so that the repository
secret scan does not see them. The CLI cases run `aat.main` in this process.
No network.
"""

import contextlib
import io
import json
import os
import re
import sys
import tempfile
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import aat  # noqa: E402
import exporter  # noqa: E402
import orchestrator as orch  # noqa: E402
import recorder  # noqa: E402
import redaction  # noqa: E402
import runtime as rt  # noqa: E402
from test_orchestrator import Base, edit, task  # noqa: E402

RUN = "ORC-00112233aabb"
USER = "alicedev"
HOME = "/home/" + USER
EMAIL = USER + "@example.com"
HOST = "build-host-7"
DEVICE = "123e4567-e89b-12d3-a456-426614174000"
GITHUB_TOKEN = "gh" + "p_" + "Z9y8X7w6V5u4T3s2R1q0P9o8N7m6L5k4J3i2"
AWS_KEY = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
OPENAI_KEY = "sk-" + "proj-" + "abcDEF123_ghiJKL456-mnoPQR789stu"
SLACK = "xox" + "b-" + "1234567890-abcdefghij"
GOOGLE_OAUTH = "ya" + "29." + "a0AfH6SMBx1234567890abcdefghij"
BEARER = "Authorization: Bearer " + "abcDEF0123456789ghiJKL"
COOKIE = "Cookie: " + "sid=9f8e7d6c5b4a39281706"
PRIVATE = (USER, HOME, EMAIL, HOST, DEVICE, GITHUB_TOKEN, AWS_KEY, OPENAI_KEY, SLACK,
           GOOGLE_OAUTH, "abcDEF0123456789ghiJKL", "9f8e7d6c5b4a39281706", "ACME-4411",
           "C:\\Users\\" + USER, "sess-0042")


def clock():
    state = {"n": 0}

    def now():
        state["n"] += 1
        return "2026-01-01T00:00:%02d.000000Z" % state["n"]
    return now


def write_recording(directory):
    """A recording that holds every kind of private value the export must remove."""
    rec = recorder.RunRecorder(directory, RUN, clock=clock())
    rec.record("run_started", status="running", key="start",
               payload={"workflow": "feature", "mode": "standard", "pattern": "multi-agent",
                        "runtime": "stub", "root": HOME + "/projects/app",
                        "windowsRoot": "C:\\Users\\" + USER + "\\app", "host": HOST})
    rec.record("clarification_asked", actor="orchestrator:clarification", status="open",
               requirement_revision=1,
               payload={"category": "offline_and_sync",
                        "question_text": "Which copy wins after %s edits offline?" % USER,
                        "authorized_respondent": "owner:" + USER})
    rec.record("clarification_answered", actor="owner:" + USER, status="answered",
               requirement_revision=1,
               payload={"respondent_role": "owner", "answered_by": "owner:" + USER,
                        "answer": "Server wins; mail %s for exceptions" % EMAIL})
    rec.record("agent_dispatched", actor="specialist:implementer", task_id="T1",
               status="dispatched", payload={"role": "implementer", "attempt": 1,
                                             "allowedPaths": ["app/src/main/"]})
    rec.record("agent_completed", actor="specialist:implementer", task_id="T1",
               status="failed", payload={"summary": "wrote %s/app/A.kt" % HOME,
                                         "sessionId": "sess-0042", "deviceId": DEVICE,
                                         "usage": {"calls": 1}},
               unavailable=[("usage.tokens", "the stub runtime does not report it")])
    rec.record("tool_call", actor="specialist:implementer", task_id="T1", status="ok",
               payload={"tool": "Read", "target": HOME + "/projects/app/A.kt"})
    rec.record("verification_run", actor="verifier:independent", task_id="T1",
               status="failed", payload={"scope": "independent", "kind": "test",
                                         "exitCode": 1, "executedTests": 2,
                                         "command": "./gradlew :app:testDebugUnitTest"})
    rec.record("issue_raised", task_id="T1", status="failed", payload={
        "category": "verification", "reason": "log: %s %s %s" % (BEARER, AWS_KEY, OPENAI_KEY),
        "details": "%s\n%s\n%s ticket ACME-4411 device %s" % (COOKIE, SLACK, GOOGLE_OAUTH,
                                                            DEVICE),
        "links": ["https://github.com/example/repo/pull/7"]})
    rec.record("repair_attempt", task_id="T1", status="retry",
               payload={"nextAttempt": 2, "feedback": "token " + GITHUB_TOKEN})
    rec.record("run_finished", status="completed", key="finish", payload={"stopReason": ""})
    rec.write_summary()
    return rec


class ExportCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.recording = self.tmp / "store" / "runs" / RUN / "recording"
        write_recording(self.recording)
        self.out = self.tmp / "export"

    def export(self, **kwargs):
        options = dict(usernames=[USER], private_values=[HOST],
                       custom_patterns=[("ticket", r"ACME-[0-9]+")],
                       now="2026-01-02T00:00:00Z")
        options.update(kwargs)
        return exporter.export_run(self.recording, self.out, **options)

    def bundle_text(self):
        return {p.name: p.read_text(encoding="utf-8") for p in self.out.iterdir()}

    def test_the_bundle_holds_no_private_value(self):
        manifest = self.export()
        texts = self.bundle_text()
        self.assertEqual(sorted(texts), sorted(exporter.BUNDLE_FILES + (exporter.MANIFEST,)))
        for name, text in texts.items():
            for value in PRIVATE:
                with self.subTest(file=name, value=value[:6]):
                    self.assertNotIn(value, text)
            self.assertNotIn("[redacted:", text)  # private-layer markers are converted
        self.assertEqual(manifest["verification"], "passed")
        self.assertEqual(manifest["network"], "none")
        self.assertEqual(manifest["source_run_id"], RUN)
        self.assertEqual(exporter.verify_export(self.out, redaction.PublicRedactor(
            [USER], [HOST], [("ticket", r"ACME-[0-9]+")])), [])

    def test_markers_sequence_and_omission_reasons_are_transparent(self):
        self.export()
        events = [json.loads(line) for line in
                  (self.out / "events.jsonl").read_text(encoding="ascii").splitlines()]
        self.assertEqual([e["seq"] for e in events], list(range(1, 11)))
        start = events[0]["payload"]
        self.assertEqual(start["root"], "[REDACTED:path]")
        self.assertEqual(start["windowsRoot"], "[REDACTED:path]")
        self.assertEqual(start["host"], "[REDACTED:private_id]")
        self.assertEqual(events[2]["actor"], "owner:[REDACTED:username]")
        self.assertEqual(events[2]["payload"]["answered_by"], "owner:[REDACTED:username]")
        self.assertIn("[REDACTED:email]", events[2]["payload"]["answer"])
        self.assertIn("[REDACTED:username]", events[1]["payload"]["question_text"])
        completed = events[4]
        self.assertEqual(completed["payload"]["sessionId"], "[REDACTED:private_id]")
        self.assertEqual(completed["payload"]["deviceId"], "[REDACTED:private_id]")
        self.assertEqual(completed["redactions"]["omittedFields"],
                         ["/events.jsonl/4/payload/deviceId", "/events.jsonl/4/payload/sessionId"])
        self.assertEqual(completed["availability_notes"][0]["field"], "usage.tokens")
        issue = events[7]["payload"]
        self.assertGreaterEqual(issue["reason"].count("[REDACTED:secret]"), 3)
        self.assertIn("[REDACTED:custom]", issue["details"])
        self.assertEqual(issue["links"], ["https://github.com/example/repo/pull/7"])
        self.assertEqual(events[8]["payload"]["feedback"], "token [REDACTED:secret]")
        self.assertEqual(events[0]["actor"], "orchestrator:main")  # toolkit actors are kept
        streams = [json.loads(line) for line in
                   (self.out / "issues-raised.jsonl").read_text(encoding="ascii").splitlines()]
        self.assertEqual([e["seq"] for e in streams], [8, 9])
        self.assertEqual(streams[0]["payload"], issue)
        summary = json.loads((self.out / "run-summary.json").read_text(encoding="ascii"))
        self.assertEqual(summary["integrity"], "[OMITTED]")
        self.assertEqual(summary["issues"]["failures"], 1)

    def test_the_redaction_report(self):
        self.export()
        report = json.loads((self.out / exporter.REPORT).read_text(encoding="ascii"))
        self.assertEqual(report["verification"]["status"], "passed")
        self.assertEqual(report["verification"]["findings"], [])
        counts = report["counts_by_category"]
        for category in redaction.PUBLIC_CATEGORIES:
            with self.subTest(category):
                self.assertGreater(counts[category], 0)
        rules = {r["rule"] for r in report["rules"]}
        # Credentials were already replaced when they were recorded; the export
        # turns those markers into public ones and removes the rest itself.
        self.assertLessEqual({"secret/private-layer-marker", "path/local-absolute",
                              "email/address", "username/os-user", "username/identity",
                              "private_id/uuid", "private_id/identifier-field",
                              "literal/private_id", "custom/ticket"}, rules)
        reasons = {(o["category"], o["reason"]) for o in report["omitted_fields"]}
        self.assertIn(("omitted", exporter.PRIVATE_SUMMARY_KEYS["integrity"]), reasons)
        self.assertTrue(any(c == "private_id" for c, _ in reasons))

    def test_the_manifest_checksums_every_file(self):
        manifest = self.export()
        names = [f["name"] for f in manifest["files"]]
        self.assertEqual(names, sorted(exporter.BUNDLE_FILES))
        for entry in manifest["files"]:
            data = (self.out / entry["name"]).read_bytes()
            self.assertEqual(entry["sha256"], exporter._sha(data))
            self.assertEqual(entry["bytes"], len(data))
        with open(self.out / "events.jsonl", "ab") as handle:
            handle.write(b"\n")
        (self.out / "extra.txt").write_text("x", encoding="utf-8")
        problems = exporter.verify_export(self.out)
        self.assertTrue(any("events.jsonl does not match" in p for p in problems), problems)
        self.assertIn("extra.txt is not part of the bundle", problems)
        (self.out / exporter.MANIFEST).unlink()
        self.assertTrue(exporter.verify_export(self.out)[0].startswith("export-manifest.json"))

    def test_the_case_study_summary(self):
        self.export()
        text = (self.out / exporter.CASE_STUDY).read_text(encoding="utf-8")
        for heading in ("# Run case study: " + RUN, "## Timeline", "## Scope and clarifications",
                        "## Tasks and verification outcomes", "## Failures and repairs",
                        "## Metrics"):
            self.assertIn(heading, text)
        self.assertIn("Questions asked: 1. Answered: 1.", text)
        self.assertIn("Issues raised: 1. Failures: 1. Repair attempts: 1.", text)
        self.assertIn("usage.tokens (1 sessions)", text)
        self.assertIn("| T1 | 1 | 1 | 1 |", text)
        self.assertIn("nothing was dropped", text)

    def test_case_study_metrics_never_invent_zeros(self):
        def metrics(agents):
            summary = {"agent_runs": dict({"dispatched": 2, "completed": 2}, **agents)}
            return exporter.case_study([], summary)
        text = metrics({"tokens": None, "costUsd": None, "seconds": None, "toolCalls": None,
                        "reportedBy": {"tokens": 0, "costUsd": 0, "seconds": 0,
                                       "toolCalls": 0}})
        self.assertEqual(text.count("| not reported |"), 4)
        self.assertNotIn("| 0 |", text)
        self.assertNotIn("| 0.0 |", text)
        text = metrics({"tokens": 120, "costUsd": 0.25, "seconds": None, "toolCalls": 3,
                        "reportedBy": {"tokens": 1, "costUsd": 2, "seconds": 0,
                                       "toolCalls": 2}})
        self.assertIn("| Tokens (reported) | 120 (from 1 of 2 sessions) |", text)
        self.assertIn("| Cost in USD (reported) | 0.25 |", text)
        self.assertIn("| Session seconds (reported) | not reported |", text)
        self.assertIn("| Tool calls observed | 3 |", text)

    def test_the_exported_case_study_marks_unreported_metrics(self):
        self.export()
        text = (self.out / exporter.CASE_STUDY).read_text(encoding="utf-8")
        for label in ("Tokens (reported)", "Cost in USD (reported)",
                      "Session seconds (reported)"):
            self.assertIn("| %s | not reported |" % label, text)
        self.assertIn("| Tool calls observed | 1 |", text)

    def test_a_residual_value_fails_closed(self):
        identity = mock.patch.object(redaction.PublicRedactor, "text", lambda self, v: v)
        with identity, self.assertRaises(exporter.ExportRedactionError) as caught:
            self.export()
        self.assertIn("nothing was exported", str(caught.exception))
        self.assertEqual(sorted(p.name for p in self.out.iterdir()), [exporter.REPORT])
        report_text = (self.out / exporter.REPORT).read_text(encoding="ascii")
        report = json.loads(report_text)
        self.assertEqual(report["verification"]["status"], "failed")
        categories = {f["category"] for f in report["verification"]["findings"]}
        # The private layer already removed the credentials; the rest must be caught here.
        self.assertLessEqual({"path", "email", "username", "custom", "private_id"}, categories)
        for value in PRIVATE:
            self.assertNotIn(value, report_text)
        # Fingerprints are salted per export, so they differ from the plain hash.
        self.assertIn("salted", report["fingerprint"])
        plain = {f["fingerprint"] for f in caught.exception.findings}
        listed = {f["fingerprint"] for f in report["verification"]["findings"]}
        self.assertTrue(listed)
        self.assertFalse(plain & listed)
        self.assertEqual([p.name for p in self.tmp.iterdir() if p.name.startswith(".export-")],
                         [])

    def test_a_residual_in_the_case_study_fails_closed(self):
        real = exporter.case_study
        leak = lambda events, summary: real(events, summary) + "\ncontact " + EMAIL  # noqa: E731
        with mock.patch.object(exporter, "case_study", leak), \
                self.assertRaises(exporter.ExportRedactionError) as caught:
            self.export()
        self.assertEqual(caught.exception.findings[0]["file"], exporter.CASE_STUDY)
        self.assertFalse((self.out / exporter.MANIFEST).exists())

    def test_refusals(self):
        with self.assertRaises(exporter.ExportError):
            exporter.export_run(self.recording, self.recording / "inside")
        self.out.mkdir()
        (self.out / "keep.txt").write_text("x", encoding="utf-8")
        with self.assertRaises(exporter.ExportError):
            self.export()
        with self.assertRaises(exporter.ExportError):
            exporter.export_run(self.recording, self.tmp / "other", custom_patterns=["("])
        path = self.recording / "events.jsonl"
        lines = path.read_text(encoding="ascii").splitlines()
        path.write_text("\n".join(lines[1:]) + "\n", encoding="ascii")
        with self.assertRaises(exporter.ExportError) as caught:
            exporter.export_run(self.recording, self.tmp / "third")
        self.assertIn("does not verify", str(caught.exception))
        self.assertFalse((self.tmp / "third").exists())

    def test_remote_destinations_and_private_roots_are_refused(self):
        for target in ("https://example.invalid/upload", "s3://bucket/run",
                       "user@example.invalid:exports", "//server/share", "",
                       "backup-host:exports", " https://example.invalid/out", "s3:bucket",
                       "\tftp://example.invalid/drop\n", "   "):
            with self.subTest(target=target):
                with self.assertRaises(exporter.ExportError) as caught:
                    exporter.export_run(self.recording, target)
                self.assertIn("remote", str(caught.exception))
        for target in ("C:\\Users\\someone\\out", "C:/out", "c:out", "../out", "out",
                       "exports/run-1", str(self.tmp / "a@b:c")):
            with self.subTest(target=target):
                self.assertFalse(exporter.remote_target(target))
        store = self.tmp / "store"
        for target in (store / "exports", store.parent):
            with self.subTest(target=target), self.assertRaises(exporter.ExportError):
                exporter.export_run(self.recording, target, private_roots=[store])
        self.assertFalse((store / "exports").exists())


class PublicRedactorCase(unittest.TestCase):
    def test_every_credential_kind_is_replaced_in_raw_text(self):
        redactor = redaction.PublicRedactor()
        raw = "\n".join([GITHUB_TOKEN, AWS_KEY, OPENAI_KEY, SLACK, GOOGLE_OAUTH, BEARER, COOKIE,
                         "x-api-key: " + "abcdef0123456789xyz",
                         "https://hooks.slack.com/services/" + "T000/B000/abcdefghijklmnop",
                         "sk-" + "ant-" + "api03-abcdefghijk",
                         "AIza" + "SyA1234567890abcdefghijklmnopqrstuv"])
        text = redactor.text(raw)
        self.assertEqual(text.count("[REDACTED:secret]"), 11, text)
        self.assertEqual(redactor.residual_findings(text), [])
        kinds = {r["rule"] for r in redactor.report_rules()}
        self.assertLessEqual({"secret/github-token", "secret/aws-key-id",
                              "secret/openai-project-key", "secret/slack-token",
                              "secret/google-oauth-token", "secret/bearer-header",
                              "secret/cookie-header", "secret/api-key-header",
                              "secret/slack-webhook", "secret/anthropic-key",
                              "secret/google-api-key"}, kinds)

    def test_paths_identities_and_markers(self):
        redactor = redaction.PublicRedactor(usernames=["path", "ab"])
        self.assertEqual(redactor.text("/Users/x/a and /workspace/y and ~/z and file:///tmp/q"),
                         "[REDACTED:path] and [REDACTED:path] and [REDACTED:path] and "
                         "[REDACTED:path]")
        kept = "app/src/main/A.kt, https://example.invalid/home/x, /run-summary.json/x"
        self.assertEqual(redactor.text(kept), kept)
        # A user name that is also a marker word is not reported inside markers.
        self.assertEqual(redactor.residual_findings("[REDACTED:path]"), [])
        self.assertEqual(len(redactor.residual_findings("a path here")), 1)
        self.assertEqual(redactor.usernames, ["path"])  # too short names are ignored
        key = "api" + "Key"
        out = redactor.structure({"actor": "orchestrator:main", "by": "delegate:bob",
                                  key: "abcdef", "nested": [{"hostName": "h1"}]})
        self.assertEqual(out, {"actor": "orchestrator:main", "by": "<REDACTED_RESPONDENT_1>",
                               key: "[REDACTED:secret]",
                               "nested": [{"hostName": "[REDACTED:private_id]"}]})
        with self.assertRaises(ValueError):
            redaction.PublicRedactor(custom_patterns=["x*"])


ARCHITECT = "external:project-architect"
REVIEWER = "reviewer:mobile-team"
DELEGATE = "delegate:design-review"
OWNER = "owner:garden-owner"
EXTERNAL = (ARCHITECT, REVIEWER, DELEGATE)
RESPONDENTS = [{"id": OWNER, "role": "owner"},
               {"id": ARCHITECT, "role": "delegated_architect"},
               {"id": REVIEWER, "role": "delegated_architect", "categories": ["offline_and_sync"]}]


def write_respondent_recording(directory):
    """A Vibe Mode style run whose questions external respondents answered."""
    rec = recorder.RunRecorder(directory, "VIBE-00112233aabb", clock=clock())
    rec.record("run_started", actor="vibe:main", status="running", key="start",
               payload={"mode": "existing", "respondents": RESPONDENTS})
    rec.record("clarification_opened", actor="vibe:clarification", status="open",
               payload={"respondents": {OWNER: {"role": "owner"},
                                        ARCHITECT: {"role": "delegated_architect"},
                                        REVIEWER: {"role": "delegated_architect"}},
                        "defaultRespondent": OWNER})
    for number, who in enumerate((ARCHITECT, REVIEWER), 1):
        rec.record("clarification_asked", actor="vibe:clarification", status="open",
                   requirement_revision=1,
                   payload={"question_id": "CQ-%d" % number, "category": "offline_and_sync",
                            "question_text": "Ask %s which copy wins" % who,
                            "authorized_respondent": who})
        rec.record("clarification_answered", actor=who, status="answered",
                   requirement_revision=1,
                   payload={"question_id": "CQ-%d" % number,
                            "respondent_role": "delegated_architect", "answered_by": who,
                            "answer": "Server wins, as project-architect and mobile-team "
                                      "agreed with %s" % OWNER})
    rec.record("issue_raised", actor=DELEGATE, task_id="T1", status="failed",
               payload={"category": "review", "reason": "raised by %s" % DELEGATE,
                        "owner": DELEGATE})
    rec.record("run_finished", actor="vibe:main", status="completed", key="finish",
               payload={"stopReason": "", "note": "thanks %s" % ARCHITECT})
    rec.write_summary()
    return rec


class ExternalRespondentCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.recording = self.tmp / "run" / "recording"
        write_respondent_recording(self.recording)
        self.out = self.tmp / "export"
        exporter.export_run(self.recording, self.out, now="2026-01-02T00:00:00Z")

    def lines(self, name):
        return [json.loads(line) for line in
                (self.out / name).read_text(encoding="ascii").splitlines()]

    def test_no_external_identity_namespace_or_slug_remains(self):
        bundle = "".join(p.read_text(encoding="utf-8") for p in self.out.iterdir())
        for identity in EXTERNAL:
            kind, _, slug = identity.partition(":")
            with self.subTest(identity=identity):
                self.assertNotIn(identity, bundle)
                self.assertNotIn(slug, bundle)
                self.assertNotIn(kind + ":[REDACTED", bundle)
        self.assertNotIn(OWNER, bundle)
        self.assertNotIn("garden-owner", bundle)
        self.assertEqual(exporter.verify_export(self.out), [])
        self.assertEqual(exporter.verify_export(self.out, respondents=EXTERNAL + (OWNER,)), [])

    def test_the_same_identity_gets_the_same_token_in_every_file(self):
        events = self.lines(recorder.EVENTS)
        start = events[0]["payload"]["respondents"]
        self.assertEqual([r["id"] for r in start], ["owner:[REDACTED:username]",
                                                    "<REDACTED_RESPONDENT_1>",
                                                    "<REDACTED_RESPONDENT_2>"])
        self.assertEqual([r["role"] for r in start], ["owner", "delegated_architect",
                                                      "delegated_architect"])
        self.assertEqual(start[2]["categories"], ["offline_and_sync"])
        ledger = events[1]["payload"]
        self.assertEqual(sorted(ledger["respondents"]),
                         ["<REDACTED_RESPONDENT_1>", "<REDACTED_RESPONDENT_2>",
                          "owner:[REDACTED:username]"])
        self.assertEqual(ledger["defaultRespondent"], "owner:[REDACTED:username]")
        streams = self.lines("clarifications.jsonl")
        for stream in (events, streams):
            answered = [e for e in stream if e["event_type"] == "clarification_answered"]
            asked = [e for e in stream if e["event_type"] == "clarification_asked"]
            self.assertEqual([e["actor"] for e in answered],
                             ["<REDACTED_RESPONDENT_1>", "<REDACTED_RESPONDENT_2>"])
            self.assertEqual([e["payload"]["answered_by"] for e in answered],
                             ["<REDACTED_RESPONDENT_1>", "<REDACTED_RESPONDENT_2>"])
            self.assertEqual([e["payload"]["authorized_respondent"] for e in asked],
                             ["<REDACTED_RESPONDENT_1>", "<REDACTED_RESPONDENT_2>"])
            self.assertEqual(asked[0]["payload"]["question_text"],
                             "Ask <REDACTED_RESPONDENT_1> which copy wins")
            self.assertEqual(answered[0]["payload"]["answer"],
                             "Server wins, as <REDACTED_RESPONDENT_1> and "
                             "<REDACTED_RESPONDENT_2> agreed with owner:[REDACTED:username]")
        issue = [e for e in events if e["event_type"] == "issue_raised"][0]
        self.assertEqual((issue["actor"], issue["payload"]["owner"]),
                         ("<REDACTED_RESPONDENT_3>", "<REDACTED_RESPONDENT_3>"))
        self.assertEqual(events[-1]["payload"]["note"], "thanks <REDACTED_RESPONDENT_1>")
        # Built-in actors keep their kind as before.
        self.assertEqual(events[0]["actor"], "vibe:[REDACTED:username]")

    def test_the_report_counts_the_pseudonyms_and_names_no_identity(self):
        report = json.loads((self.out / exporter.REPORT).read_text(encoding="ascii"))
        self.assertEqual(report["respondent_pseudonyms"]["count"], 3)
        self.assertEqual(report["verification"]["status"], "passed")
        rules = {r["rule"]: r["count"] for r in report["rules"]}
        self.assertGreater(rules["username/external-respondent"], 0)
        manifest = json.loads((self.out / exporter.MANIFEST).read_text(encoding="ascii"))
        self.assertEqual(manifest["verification"], "passed")
        case = (self.out / exporter.CASE_STUDY).read_text(encoding="utf-8")
        self.assertIn("delegated_architect", case)
        self.assertIn("<REDACTED_RESPONDENT_1>", case)

    def test_tokens_follow_first_appearance_and_are_stable(self):
        again = self.tmp / "again"
        exporter.export_run(self.recording, again, now="2026-01-02T00:00:00Z")
        for name in exporter.DATA_FILES:
            with self.subTest(name=name):
                self.assertEqual((self.out / name).read_bytes(), (again / name).read_bytes())

    def leak(self, name, old, new):
        """Rewrite one bundle file and its manifest checksum, as a careless edit would."""
        path = self.out / name
        text = path.read_text(encoding="ascii")
        self.assertIn(old, text)
        path.write_text(text.replace(old, new, 1), encoding="ascii")
        manifest_path = self.out / exporter.MANIFEST
        manifest = json.loads(manifest_path.read_text(encoding="ascii"))
        for item in manifest["files"]:
            if item["name"] == name:
                item["sha256"] = exporter._sha(path.read_bytes())
                item["bytes"] = path.stat().st_size
        manifest_path.write_text(json.dumps(manifest), encoding="ascii")

    def test_verify_export_fails_on_a_raw_respondent_in_the_allowlist(self):
        self.leak(recorder.EVENTS, '"id":"<REDACTED_RESPONDENT_1>"', '"id":"%s"' % ARCHITECT)
        problems = exporter.verify_export(self.out)
        self.assertTrue(any("username/respondent-identity" in p for p in problems), problems)
        self.assertFalse(any(ARCHITECT in p for p in problems), problems)

    def test_verify_export_fails_on_a_kept_namespace(self):
        for field in ("answered_by", "actor"):
            with self.subTest(field=field):
                self.setUp()
                self.leak("clarifications.jsonl", '"%s":"<REDACTED_RESPONDENT_1>"' % field,
                          '"%s":"external:[REDACTED:username]"' % field)
                problems = exporter.verify_export(self.out)
                self.assertTrue(any("respondent" in p for p in problems), problems)

    def test_verify_export_fails_on_a_reviewer_namespace_in_a_respondent_field(self):
        self.leak("clarifications.jsonl", '"authorized_respondent":"<REDACTED_RESPONDENT_2>"',
                  '"authorized_respondent":"%s"' % REVIEWER)
        self.assertTrue(any("username/respondent-identity" in p
                            for p in exporter.verify_export(self.out)))

    def test_verify_export_fails_on_a_namespace_left_in_plain_text(self):
        self.leak(exporter.CASE_STUDY, "<REDACTED_RESPONDENT_1>",
                  "external:[REDACTED:username]")
        problems = exporter.verify_export(self.out)
        self.assertTrue(any("username/respondent-namespace" in p for p in problems), problems)

    def test_verify_export_given_the_identities_finds_them_in_plain_text(self):
        self.leak(recorder.SUMMARY, '"run_id"', '"note": "ask %s",\n  "run_id"' % ARCHITECT)
        self.assertEqual(exporter.verify_export(self.out), [])
        problems = exporter.verify_export(self.out, respondents=[ARCHITECT])
        self.assertTrue(any("username/raw-respondent" in p for p in problems), problems)
        self.setUp()
        self.leak(recorder.EVENTS, "which copy wins", "project-architect wins")
        problems = exporter.verify_export(self.out, respondents=[ARCHITECT])
        self.assertTrue(any("username/raw-respondent" in p for p in problems), problems)

    def test_slash_joined_identities_are_replaced_and_verified(self):
        recording = self.tmp / "slash" / "recording"
        rec = recorder.RunRecorder(recording, "VIBE-00112233aabc", clock=clock())
        rec.record("run_started", actor="vibe:main", status="running", key="start",
                   payload={"respondents": ["jira:bob", "slack:alice"]})
        rec.record("run_finished", actor="vibe:main", status="completed", key="finish",
                   payload={"note": "ask slack:alice/jira:bob, then a/%s" % ARCHITECT})
        rec.write_summary()
        out = self.tmp / "slash-export"
        exporter.export_run(recording, out, now="2026-01-02T00:00:00Z")
        bundle = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
        for raw in ("jira:bob", "slack:alice", "/jira", "bob", "alice"):
            self.assertNotIn(raw, bundle)
        self.assertIn("<REDACTED_RESPONDENT_2>/<REDACTED_RESPONDENT_1>", bundle)
        self.assertEqual(exporter.verify_export(out, respondents=["jira:bob", "slack:alice"]), [])

    def test_verify_export_finds_an_identity_after_a_slash(self):
        self.leak(recorder.SUMMARY, '"run_id"',
                  '"note": "ask <REDACTED_RESPONDENT_1>/jira:bob",\n  "run_id"')
        problems = exporter.verify_export(self.out, respondents=["jira:bob", "slack:alice"])
        self.assertTrue(any("username/raw-respondent" in p for p in problems), problems)
        self.setUp()
        self.leak(recorder.SUMMARY, '"run_id"',
                  '"note": "a/external:<REDACTED_RESPONDENT_1>",\n  "run_id"')
        problems = exporter.verify_export(self.out)
        self.assertTrue(any("username/respondent-namespace" in p for p in problems), problems)

    def test_the_export_fails_closed_when_an_identity_survives(self):
        out = self.tmp / "leaky"
        with mock.patch.object(redaction.PublicRedactor, "_identity", lambda self, v, **k: v), \
                mock.patch.object(redaction.PublicRedactor, "_respondents",
                                  lambda self, v, path: v), \
                mock.patch.object(redaction.PublicRedactor, "_replace_respondents",
                                  lambda self, v: v), \
                self.assertRaises(exporter.ExportRedactionError) as caught:
            exporter.export_run(self.recording, out)
        self.assertEqual({f["category"] for f in caught.exception.findings}, {"username"})
        self.assertFalse((out / exporter.MANIFEST).exists())
        failed = (out / exporter.REPORT).read_text(encoding="ascii")
        for identity in EXTERNAL:
            self.assertNotIn(identity, failed)


    def test_a_refused_answer_with_a_malformed_respondent_exports(self):
        malformed = ("Alice", "Slack:alice", "slack:alice smith")
        recording = self.tmp / "refused" / "recording"
        rec = recorder.RunRecorder(recording, "VIBE-00112233aabb", clock=clock())
        for value in malformed:
            rec.record("clarification_answer_refused", actor="vibe:clarification",
                       status="refused", payload={"reasons": ["not an authorized respondent"],
                                                  "respondent": value, "role": "owner",
                                                  "questionIds": ["Q1"]})
        rec.write_summary()
        out = self.tmp / "refused-export"
        exporter.export_run(recording, out, now="2026-01-02T00:00:00Z")
        events = [json.loads(line) for line in
                  (out / recorder.EVENTS).read_text(encoding="ascii").splitlines()]
        self.assertEqual([e["payload"]["respondent"] for e in events
                          if e["event_type"] == "clarification_answer_refused"],
                         ["[REDACTED:username]"] * len(malformed))
        bundle = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
        for value in malformed:
            self.assertNotIn(value, bundle)
        self.assertEqual(exporter.verify_export(out), [])
        # A real respondent identity in a respondent field is still reported.
        found = redaction.identity_findings({"respondent": "slack:alice"})
        self.assertEqual([f["rule"] for f in found], ["username/respondent-identity"])


class RespondentRedactorCase(unittest.TestCase):
    def test_identity_fields_and_kinds(self):
        redactor = redaction.PublicRedactor(usernames=["alicedev"])
        event = {"actor": "reviewer:mobile-team", "answered_by": "reviewer:mobile-team",
                 "by": "orchestrator:main", "author": "vibe:main", "owner": "owner:alicedev",
                 "assignee": "external:project-architect", "respondent": "worker:x",
                 "text": "contact:alicedev and worker:alicedev"}
        # A toolkit actor kind in an identity field is kept unless the identity
        # is known as a respondent, so the export learns respondents first.
        self.assertEqual(redaction.PublicRedactor().structure(event)["actor"],
                         "reviewer:mobile-team")
        redactor.learn_respondents(event)
        out = redactor.structure(event)
        self.assertEqual(out["answered_by"], out["actor"])
        self.assertTrue(redaction.RESPONDENT_TOKEN.fullmatch(out["answered_by"]))
        self.assertEqual(out["by"], "orchestrator:main")
        self.assertEqual(out["author"], "vibe:[REDACTED:username]")
        self.assertEqual(out["owner"], "owner:[REDACTED:username]")
        self.assertTrue(redaction.RESPONDENT_TOKEN.fullmatch(out["assignee"]))
        self.assertTrue(redaction.RESPONDENT_TOKEN.fullmatch(out["respondent"]))
        self.assertRegex(out["text"], r"^<REDACTED_RESPONDENT_\d> and worker:\[REDACTED:username\]$")
        self.assertEqual(redaction.identity_findings(out), [])

    def test_learning_first_keeps_numbering_stable(self):
        redactor = redaction.PublicRedactor(respondents=["reviewer:mobile-team"])
        redactor.learn_respondents({"respondents": [{"id": "external:project-architect"}],
                                    "actor": "delegate:design-review"})
        self.assertEqual(redactor.pseudonyms, {"reviewer:mobile-team": "<REDACTED_RESPONDENT_1>",
                                               "external:project-architect":
                                                   "<REDACTED_RESPONDENT_2>",
                                               "delegate:design-review":
                                                   "<REDACTED_RESPONDENT_3>"})
        self.assertEqual(redactor.text("reviewer:mobile-team, mobile-team, mobile-teams, "
                                       "project-architect. design-review"),
                         "<REDACTED_RESPONDENT_1>, <REDACTED_RESPONDENT_1>, mobile-teams, "
                         "<REDACTED_RESPONDENT_2>. <REDACTED_RESPONDENT_3>")

    def test_a_short_or_plain_id_is_only_replaced_with_its_namespace(self):
        redactor = redaction.PublicRedactor(respondents=["external:arch", "reviewer:design"])
        self.assertEqual(redactor.text("external:arch reviewed the arch; reviewer:design and "
                                       "the design"),
                         "<REDACTED_RESPONDENT_1> reviewed the arch; <REDACTED_RESPONDENT_2> "
                         "and the design")

    def test_residual_findings_name_no_value(self):
        redactor = redaction.PublicRedactor(respondents=["external:project-architect"])
        found = redactor.residual_findings("by external:project-architect")
        self.assertEqual([f["rule"] for f in found], ["username/raw-respondent"])
        self.assertNotIn("project-architect", json.dumps(found))
        self.assertEqual(redactor.residual_findings("by <REDACTED_RESPONDENT_1>"), [])
        found = redaction.PublicRedactor().residual_findings(
            "external:[REDACTED:username] owner:[REDACTED:username] "
            "vibe:[REDACTED:username] worker:[REDACTED:username]")
        self.assertEqual([f["rule"] for f in found], ["username/respondent-namespace"])

    def test_an_identity_with_a_trailing_newline_is_not_registered(self):
        for identity in ("slack:team-lead-7\n", "slack:team-lead-7\r\n"):
            with self.subTest(identity=identity):
                redactor = redaction.PublicRedactor(respondents=[identity])
                self.assertEqual(redactor.pseudonyms, {})
                redactor.learn_respondents({"respondents": [identity],
                                            "answered_by": identity, "actor": identity})
                self.assertEqual(redactor.pseudonyms, {})
                out = redactor.structure({"respondents": [identity], "answered_by": identity,
                                          "actor": identity})
                # A respondent field is replaced as a whole; an identity field
                # that is not a respondent field is still reported.
                self.assertEqual((out["respondents"], out["answered_by"]),
                                 (["[REDACTED:username]"], "[REDACTED:username]"))
                found = redaction.identity_findings(out)
                self.assertEqual(sorted(f["path"] for f in found), ["/actor"])
        redactor = redaction.PublicRedactor(respondents=["slack:team-lead-7"])
        self.assertEqual(redactor.text("ask slack:team-lead-7"),
                         "ask <REDACTED_RESPONDENT_1>")
        self.assertEqual([f["rule"] for f in redactor.residual_findings(
            "ask slack:team-lead-7")], ["username/raw-respondent"])

    def test_owner_allowlist_keys_that_redact_alike_pass(self):
        redactor = redaction.PublicRedactor()
        value = {"respondents": {"owner:alice": {"role": "owner"},
                                 "owner:bob": {"role": "owner"}}}
        redactor.learn_respondents(value)
        out = redactor.structure(value)
        self.assertEqual(sorted(out["respondents"]),
                         ["owner:[REDACTED:username]", "owner:[REDACTED:username]_"])
        self.assertEqual(redaction.identity_findings(out), [])
        self.assertNotIn("alice", json.dumps(out))
        self.assertNotIn("bob", json.dumps(out))
        # A real identity that ends in "_" is still reported.
        found = redaction.identity_findings({"respondents": {"owner:alice_": {},
                                                             "external:arch_": {}}})
        self.assertEqual(len(found), 2)

    def test_a_namespace_in_any_case_or_another_prefix_is_replaced(self):
        redactor = redaction.PublicRedactor(respondents=["slack:team-lead-7",
                                                         "external:arch"])
        cases = {
            "ask Slack:team-lead-7 now": "ask <REDACTED_RESPONDENT_1> now",
            "SLACK:TEAM-LEAD-7": "<REDACTED_RESPONDENT_1>",
            "via teams:team-lead-7.": "via <REDACTED_RESPONDENT_1>.",
            "via Teams:slack:team-lead-7": "via <REDACTED_RESPONDENT_1>",
            "and External:arch said": "and <REDACTED_RESPONDENT_2> said",
            # Not over-redacted: a URL, a time, other ids and an unrelated label.
            "see https://example.com/docs and 10:30, external:architect, Note: arch":
                "see https://example.com/docs and 10:30, external:architect, Note: arch",
            "https://team-lead-7.example.com/x": "https://team-lead-7.example.com/x",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                out = redactor.text(text)
                self.assertEqual(out, expected)
                self.assertEqual(redactor.residual_findings(out), [])

    def test_an_identity_after_a_slash_or_punctuation_is_replaced(self):
        redactor = redaction.PublicRedactor(respondents=["jira:bob", "slack:alice",
                                                         "external:project-architect"])
        cases = {
            "ask slack:alice/jira:bob": "ask <REDACTED_RESPONDENT_2>/<REDACTED_RESPONDENT_1>",
            "a/external:project-architect": "a/<REDACTED_RESPONDENT_3>",
            "(slack:alice), \"jira:bob\"; slack:alice,jira:bob":
                "(<REDACTED_RESPONDENT_2>), \"<REDACTED_RESPONDENT_1>\"; "
                "<REDACTED_RESPONDENT_2>,<REDACTED_RESPONDENT_1>",
            # An identity or a distinctive id in a URL path or a relative path.
            "https://host/jira:bob": "https://host/<REDACTED_RESPONDENT_1>",
            "https://host:8080/project-architect/x":
                "https://host:8080/<REDACTED_RESPONDENT_3>/x",
            "docs/project-architect/README.md": "docs/<REDACTED_RESPONDENT_3>/README.md",
            # Not over-redacted: URLs, paths and times that name no respondent.
            "https://host:8080/jira/bob and src/slack/alice.kt at 10:30/11:45":
                "https://host:8080/jira/bob and src/slack/alice.kt at 10:30/11:45",
            "https://project-architect.example.com/a/b.jira:bobby":
                "https://project-architect.example.com/a/b.jira:bobby",
        }
        for text, expected in cases.items():
            with self.subTest(text=text):
                self.assertTrue(redactor.residual_findings(text) or text == expected)
                out = redactor.text(text)
                self.assertEqual(out, expected)
                self.assertEqual(redactor.residual_findings(out), [])

    def test_residual_findings_flag_an_identity_after_a_slash(self):
        redactor = redaction.PublicRedactor(respondents=["jira:bob", "slack:alice"])
        for text in ("ask <REDACTED_RESPONDENT_2>/jira:bob", "https://host/slack:alice",
                     "a/external:<REDACTED_RESPONDENT_1>", "a/jira:[REDACTED:username]"):
            with self.subTest(text=text):
                self.assertTrue(redactor.residual_findings(text))
        self.assertEqual(redactor.residual_findings(
            "a/owner:[REDACTED:username] https://host:8080/a 10:30/11:45"), [])

    def test_residual_findings_flag_a_namespace_before_a_token(self):
        redactor = redaction.PublicRedactor(respondents=["slack:team-lead-7"])
        for text in ("Slack:<REDACTED_RESPONDENT_1>", "teams:<REDACTED_RESPONDENT_1>",
                     "Slack:[REDACTED:username]", "Slack:team-lead-7",
                     "teams:team-lead-7"):
            with self.subTest(text=text):
                self.assertTrue(redactor.residual_findings(text))
        self.assertEqual(redactor.residual_findings(
            "Owner:[REDACTED:username] <REDACTED_RESPONDENT_1> https://x.example/"), [])
        found = redaction.identity_findings({"note": "Slack:<REDACTED_RESPONDENT_1>"})
        self.assertEqual([f["rule"] for f in found], ["username/respondent-namespace"])

    def test_identity_findings(self):
        found = redaction.identity_findings({
            "respondents": [{"id": "reviewer:mobile-team"}, "delegate:design-review",
                            {"id": "<REDACTED_RESPONDENT_1>"},
                            {"id": "owner:[REDACTED:username]"}],
            "ledger": {"respondents": {"external:project-architect": {}}},
            "actor": "external:[REDACTED:username]", "by": "orchestrator:main",
            "text": "external:[REDACTED:username]", "authorized_respondent": "owner:alice"})
        self.assertEqual(sorted(f["path"] for f in found),
                         ["/actor", "/authorized_respondent",
                          "/ledger/respondents/external:project-architect",
                          "/respondents/0/id", "/respondents/1", "/text"])
        self.assertNotIn("mobile-team", json.dumps(found))


class CliCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.tmp = Path(self._tmp.name)
        self.store = self.tmp / "store"
        write_recording(self.store / "runs" / RUN / "recording")

    def run_cli(self, *argv):
        out, err = io.StringIO(), io.StringIO()
        with contextlib.redirect_stdout(out), contextlib.redirect_stderr(err), \
                mock.patch.dict(os.environ, {"USER": USER}):
            code = aat.main(list(argv))
        return code, out.getvalue(), err.getvalue()

    def test_export_run_writes_a_verified_local_bundle(self):
        out = self.tmp / "bundle"
        code, text, err = self.run_cli("export-run", "--store", str(self.store), "--out",
                                       str(out), "--redact-value", HOST, "--redact-pattern",
                                       "ACME-[0-9]+", RUN)
        self.assertEqual(code, 0, err)
        self.assertIn("redaction verification passed", text)
        bundle = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
        for value in PRIVATE:
            self.assertNotIn(value, bundle)
        self.assertEqual(exporter.verify_export(out), [])
        code, text, _ = self.run_cli("export-run", "--store", str(self.store), "--out",
                                     str(self.tmp / "json"), "--format", "json", RUN)
        self.assertEqual(code, 0)
        body = json.loads(text)
        self.assertTrue(body["ok"])
        self.assertEqual(body["tool"], "aat export-run")
        self.assertEqual(body["manifest"]["verification"], "passed")

    def test_refusals_exit_2_and_a_failed_scan_exits_1(self):
        out = str(self.tmp / "bundle")
        self.assertEqual(self.run_cli("export-run", "--store", str(self.store), "--out", out,
                                      "bad")[0], 2)
        code, _, err = self.run_cli("export-run", "--store", str(self.store), "--out", out,
                                    "ORC-ffffffffffff")
        self.assertEqual(code, 2)
        self.assertIn("no recording", err)
        self.assertEqual(self.run_cli("export-run", "--store", str(self.store), "--out", out,
                                      "--redact-pattern", "(", RUN)[0], 2)
        with mock.patch.object(redaction.PublicRedactor, "text", lambda self, v: v):
            code, _, err = self.run_cli("export-run", "--store", str(self.store), "--out",
                                        str(self.tmp / "leaky"), RUN)
        self.assertEqual(code, 1)
        self.assertIn("redaction-report.json", err)

    def test_refresh_summary_for_a_run_that_stopped_early(self):
        directory = self.store / "runs" / RUN / "recording"
        recorder.RunRecorder(directory, RUN).record("run_resumed")
        code, _, err = self.run_cli("export-run", "--store", str(self.store), "--out",
                                    str(self.tmp / "a"), RUN)
        self.assertEqual(code, 2)
        self.assertIn("checksum", err)
        code, _, err = self.run_cli("export-run", "--store", str(self.store), "--out",
                                    str(self.tmp / "b"), "--refresh-summary", RUN)
        self.assertEqual(code, 0, err)


class OrchestratedExportCase(Base):
    def test_a_stub_run_reports_no_invented_zeros(self):
        script = {"T1:implementer": edit("app/src/main/A.kt", "changed\n")}
        state, _, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"]))
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        directory = self.store.run_dir(state["runId"]) / recorder.DIRECTORY
        summary = json.loads((directory / recorder.SUMMARY).read_text(encoding="utf-8"))
        for name in ("tokens", "costUsd", "seconds", "toolCalls"):
            self.assertIsNone(summary["agent_runs"][name], name)
        out = self.tmp / "export"
        exporter.export_run(directory, out, private_values=[str(self.tmp)])
        exported = json.loads((out / recorder.SUMMARY).read_text(encoding="utf-8"))
        for name in ("tokens", "costUsd", "seconds", "toolCalls"):
            self.assertIsNone(exported["agent_runs"][name], name)
        text = (out / exporter.CASE_STUDY).read_text(encoding="utf-8")
        for label in ("Tool calls observed", "Tokens (reported)", "Cost in USD (reported)",
                      "Session seconds (reported)"):
            self.assertIn("| %s | not reported |" % label, text)
            self.assertNotRegex(text, r"\| %s \| 0" % re.escape(label))

    def test_a_real_run_exports_cleanly(self):
        script = {"T1:implementer": [edit("app/src/main/A.kt", "FAIL\n"),
                                     edit("app/src/main/A.kt", "fixed\n")]}
        state, _, _ = self.run_plan(script, task("T1", ["app/src/main/A.kt"]))
        self.assertEqual(state["state"], orch.COMPLETED, state["stopReason"])
        directory = self.store.run_dir(state["runId"]) / recorder.DIRECTORY
        out = self.tmp / "export"
        exporter.export_run(directory, out, private_values=[str(self.tmp)])
        self.assertEqual(exporter.verify_export(out), [])
        bundle = "".join(p.read_text(encoding="utf-8") for p in out.iterdir())
        self.assertNotIn(str(self.tmp), bundle)
        text = (out / exporter.CASE_STUDY).read_text(encoding="utf-8")
        self.assertIn("Repair attempts: 1.", text)
        self.assertIn("| independent | test | passed |", text)
        self.assertIsInstance(rt.StubRuntime.observes, tuple)


if __name__ == "__main__":
    unittest.main()
