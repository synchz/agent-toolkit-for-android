"""Public-safe export of a private run recording.

The private recording (see `recorder`) keeps paths, names and email addresses
so that the person who ran the work can audit it. Nothing of that may leave
the machine. `export_run` reads a recording, checks it with
`recorder.verify_recording` and writes a separate bundle directory that holds:

- redacted copies of `events.jsonl`, `clarifications.jsonl`,
  `agent-runs.jsonl`, `verification-runs.jsonl`, `issues-raised.jsonl` and
  `run-summary.json`, in the same order and with the same `seq`; every value
  that was replaced holds a `[REDACTED:<category>]` marker, every external
  respondent identity (`<namespace>:<id>`) is replaced as a whole by the same
  `<REDACTED_RESPONDENT_<n>>` token in every file, and every field that was
  emptied as a whole is listed with its reason;
- `case-study-summary.md`, a Markdown account of the run (timeline, scope and
  clarifications, tasks and verification outcomes, failures and repairs,
  metrics) built only from the redacted data;
- `redaction-report.json`: every rule applied with its count, the totals per
  category, the omitted fields with their reasons, how many external
  respondents were pseudonymized and the verification result;
- `export-manifest.json`: the schema version, the source run id, the export
  time and the SHA-256 and size of every other file of the bundle.

Two layers do the redaction: `redaction.redact_structure` already ran when the
events were recorded, and `redaction.PublicRedactor` runs here. Before the
bundle is put in place, every file is scanned again with
`PublicRedactor.residual_findings`. If anything is found the export fails
closed: `ExportRedactionError` is raised, no data file and no manifest are
written, and only a failing `redaction-report.json`, which names kinds and
fingerprints and never a value, is left for diagnosis.

The export is local. Nothing here opens a network connection or starts a
process. A destination that names a remote location (a URI such as
`https://...` or `s3://...`, an `scp`-style `host:path` or a network share)
is refused before anything is written, and so is one inside the recording or
inside any other private root the caller names. Only the standard library,
`checkpoint`, `recorder` and `redaction` are used.
"""

from __future__ import annotations

import hashlib
import hmac
import json
import os
import re
import secrets
import shutil
import tempfile
from datetime import datetime, timezone
from pathlib import Path

import checkpoint
import recorder
import redaction

SCHEMA_VERSION = 1
MANIFEST = "export-manifest.json"
REPORT = "redaction-report.json"
CASE_STUDY = "case-study-summary.md"
DATA_FILES = recorder.LOG_FILES + (recorder.SUMMARY,)
BUNDLE_FILES = DATA_FILES + (CASE_STUDY, REPORT)
# Summary sections that describe the private files rather than the run.
PRIVATE_SUMMARY_KEYS = {"integrity": "digests of the private log files are omitted; the export "
                                     "manifest holds the digests of the exported files"}
MAX_LISTED = 50
# A destination that names a remote location rather than a local directory,
# checked after stripping surrounding whitespace: a URI or plain `host:path`
# whose label before the colon has two or more hostname or scheme characters
# (`https://host/x`, `s3:bucket`, `backup-host:exports`), an `scp`-style
# `user@host:path`, or a network share (`//server`, `\\server`). A single
# letter label is a Windows drive (`C:\out`, `C:/out`) and stays local.
REMOTE_TARGET = re.compile(r"^(?:[A-Za-z0-9][A-Za-z0-9+._-]+:.|[^/\\:@\s]+@[^/\\:\s]+:|[/\\]{2})")


class ExportError(Exception):
    """An export the exporter refuses. The message names no private value."""


class ExportRedactionError(ExportError):
    """Private text survived redaction; the bundle was not written."""

    def __init__(self, findings):
        self.findings = findings
        categories = sorted({f["category"] for f in findings})
        super().__init__("the export still holds %d private value(s) after redaction (%s); "
                         "nothing was exported" % (len(findings), ", ".join(categories)))


def _utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def _dumps_line(value):
    return json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def _dumps(value):
    return json.dumps(value, indent=2, sort_keys=True, ensure_ascii=True) + "\n"


def _sha(data):
    return hashlib.sha256(data).hexdigest()


def _salted(salt, fingerprint):
    digest = hmac.new(salt, str(fingerprint).encode("utf-8"), hashlib.sha256).hexdigest()
    return digest[:redaction.FINGERPRINT_LENGTH]


def _redact_event(event, redactor, index, name):
    """A redacted copy of one event, with the markers it received listed."""
    before = sum(redactor.counts.values())
    omitted_before = len(redactor.omitted)
    out = redactor.structure(event, "/%s/%d" % (name, index))
    out["redactions"] = {"replaced": sum(redactor.counts.values()) - before,
                         "omittedFields": [o["path"] for o in redactor.omitted[omitted_before:]]}
    return out


def _redact_summary(summary, redactor, omitted):
    out = {}
    for key, value in summary.items():
        if key in PRIVATE_SUMMARY_KEYS:
            out[key] = "[OMITTED]"
            omitted.append({"path": "/%s/%s" % (recorder.SUMMARY, key), "category": "omitted",
                            "reason": PRIVATE_SUMMARY_KEYS[key]})
        else:
            out[key] = redactor.structure(value, "/%s/%s" % (recorder.SUMMARY, key))
    return out


# Case study

def _cell(value):
    text = "" if value is None else str(value)
    return text.replace("|", "\\|").replace("\n", " ").strip()[:300]


def _table(header, rows):
    lines = ["| %s |" % " | ".join(header), "|%s|" % "|".join("---" for _ in header)]
    lines += ["| %s |" % " | ".join(_cell(c) for c in row) for row in rows]
    return lines


def _reported(agents, name):
    """A metric total as text: `not reported`, the value, or a partial value."""
    value = agents.get(name)
    if value is None:
        return "not reported"
    reported = (agents.get("reportedBy") or {}).get(name)
    completed = agents.get("completed")
    if isinstance(reported, int) and isinstance(completed, int) and 0 < reported < completed:
        return "%s (from %d of %d sessions)" % (value, reported, completed)
    return value


def case_study(events, summary):
    """Markdown account of a run, from redacted events and a redacted summary."""
    def of(kind):
        return [e for e in events if e.get("event_type") == kind]

    timeline = summary.get("timeline") or {}
    started = of("run_started")
    start = (started[0].get("payload") or {}) if started else {}
    lines = ["# Run case study: %s" % _cell(summary.get("run_id")), "",
             "Generated from a public-safe export of a structured run recording. Values that "
             "identify a person, a machine or a secret are shown as `[REDACTED:<category>]`.",
             "", "## Timeline", ""]
    lines += _table(("Item", "Value"), [
        ("First event", timeline.get("started_at")), ("Last event", timeline.get("ended_at")),
        ("Events", summary.get("event_count")), ("Final status", summary.get("final_status")),
        ("Workflow", start.get("workflow")), ("Mode", start.get("mode")),
        ("Pattern", start.get("pattern")), ("Runtime", start.get("runtime"))])
    lines += [""]
    rows = [(e.get("seq"), e.get("timestamp"), e.get("event_type"), e.get("task_id") or "",
             e.get("status") or "") for e in events
            if e.get("event_type") in ("run_started", "run_resumed", "run_finished",
                                       "checkpoint_recovered", "recording_gap",
                                       "requirements_revised")]
    if rows:
        lines += _table(("Seq", "Time", "Event", "Task", "Status"), rows[:MAX_LISTED]) + [""]

    lines += ["## Scope and clarifications", ""]
    clar = summary.get("clarifications") or {}
    revisions = summary.get("requirement_revisions") or []
    lines.append("Questions asked: %s. Answered: %s. Invalidated: %s. Refused answers: %s. "
                 "Requirement revisions: %s." % (
                     clar.get("asked", 0), clar.get("answered", 0), clar.get("invalidated", 0),
                     clar.get("refused", 0), ", ".join(str(r) for r in revisions) or "none"))
    rows = []
    for event in events:
        if event.get("event_type") not in ("clarification_asked", "clarification_answered"):
            continue
        payload = event.get("payload") or {}
        rows.append((event.get("seq"), event.get("event_type").replace("clarification_", ""),
                     payload.get("category"), payload.get("question_text"),
                     payload.get("respondent_role") or "", event.get("requirement_revision")))
    if rows:
        lines += [""] + _table(("Seq", "Event", "Category", "Question", "Respondent role",
                                "Revision"), rows[:MAX_LISTED])
    lines += ["", "## Tasks and verification outcomes", ""]
    tasks = summary.get("tasks") or {}
    if tasks:
        lines += _table(("Task", "Attempts", "Failures", "Repair attempts", "Last status"),
                        [(k, v.get("attempts"), v.get("failures"), v.get("repairAttempts"),
                          v.get("lastStatus")) for k, v in sorted(tasks.items())])
    else:
        lines.append("No task was recorded.")
    verification = summary.get("verification") or {}
    lines += ["", "Verification runs: %s (failed or rejected: %s)."
              % (verification.get("runs", 0), verification.get("failed", 0)), ""]
    rows = [(e.get("seq"), e.get("task_id") or "final", (e.get("payload") or {}).get("scope"),
             (e.get("payload") or {}).get("kind"), e.get("status"),
             (e.get("payload") or {}).get("exitCode"),
             (e.get("payload") or {}).get("executedTests")) for e in of("verification_run")]
    if rows:
        lines += _table(("Seq", "Task", "Scope", "Kind", "Verdict", "Exit code", "Tests"),
                        rows[:MAX_LISTED]) + [""]
    lines += ["## Failures and repairs", ""]
    issues = summary.get("issues") or {}
    lines.append("Issues raised: %s. Failures: %s. Repair attempts: %s."
                 % (issues.get("raised", 0), issues.get("failures", 0),
                    issues.get("repairAttempts", 0)))
    rows = [(e.get("seq"), e.get("event_type").replace("_", " "), e.get("task_id") or "",
             (e.get("payload") or {}).get("category", ""), e.get("status"),
             (e.get("payload") or {}).get("reason") or (e.get("payload") or {}).get("feedback"))
            for e in events if e.get("event_type") in ("issue_raised", "repair_attempt")]
    if rows:
        lines += [""] + _table(("Seq", "Event", "Task", "Category", "Status", "Detail"),
                               rows[:MAX_LISTED])
    lines += ["", "## Metrics", ""]
    agents = summary.get("agent_runs") or {}
    unavailable = agents.get("unavailable") or {}
    lines += _table(("Metric", "Value"), [
        ("Specialist sessions dispatched", agents.get("dispatched")),
        ("Specialist sessions completed", agents.get("completed")),
        ("Tool calls observed", _reported(agents, "toolCalls")),
        ("Tokens (reported)", _reported(agents, "tokens")),
        ("Cost in USD (reported)", _reported(agents, "costUsd")),
        ("Session seconds (reported)", _reported(agents, "seconds"))])
    if unavailable:
        lines += ["", "Not reported by the runtime, so not counted above: %s."
                  % ", ".join("%s (%s sessions)" % (k, v) for k, v in sorted(unavailable.items()))]
    lines += ["", "Every failed attempt recorded in the run is included above; nothing was "
                  "dropped from the log.", ""]
    return "\n".join(lines)


# Export

def _scan_bundle(directory, redactor, names):
    findings = []
    for name in names:
        data = (Path(directory) / name).read_bytes()
        text = data.decode("utf-8", "replace")
        found = list(redactor.residual_findings(text))
        if name.endswith((".json", ".jsonl")):
            # Escaped text in JSON (`\\u0040`, `\\\\`) is scanned again decoded.
            # A respondent identity still present in a respondent or identity
            # field, or the namespace of one, is reported by its JSON line.
            lines = text.splitlines() if name.endswith(".jsonl") else [text]
            for number, line in enumerate(lines, 1):
                try:
                    value = json.loads(line)
                except ValueError:
                    findings.append({"file": name, "category": "format", "rule": "not-json",
                                     "line": 0, "fingerprint": ""})
                    continue
                for string in _strings(value):
                    found += redactor.residual_findings(string)
                found += [{"category": f["category"], "rule": f["rule"],
                           "line": number if name.endswith(".jsonl") else 1,
                           "fingerprint": f["fingerprint"]}
                          for f in redaction.identity_findings(value)]
        seen = set()
        for item in found:
            key = (item["category"], item["rule"], item["fingerprint"])
            if key not in seen:
                seen.add(key)
                findings.append(dict(item, file=name))
    return findings


def _strings(value):
    if isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings(item)
    elif isinstance(value, str):
        yield value


def remote_target(out_dir):
    """Whether `out_dir` names a remote location instead of a local directory."""
    try:
        text = os.fspath(out_dir)
    except TypeError:
        return True
    if not isinstance(text, str):
        return True
    text = text.strip()
    return not text or bool(REMOTE_TARGET.match(text))


def _overlaps(a, b):
    return a == b or a.is_relative_to(b) or b.is_relative_to(a)


def _check_target(source, out_dir, private_roots=()):
    if remote_target(out_dir):
        raise ExportError("the export destination must be a local directory; remote and URI "
                          "destinations are refused and nothing is uploaded")
    source, out_dir = Path(source).resolve(), Path(out_dir).resolve()
    if _overlaps(out_dir, source):
        raise ExportError("the export directory must lie outside the recording")
    for root in private_roots:
        if _overlaps(out_dir, Path(root).resolve()):
            raise ExportError("the export directory must lie outside the private run records")
    if out_dir.exists() and (not out_dir.is_dir() or any(out_dir.iterdir())):
        raise ExportError("the export directory exists and is not empty")


def export_run(recording_dir, out_dir, *, usernames=(), private_values=(), custom_patterns=(),
               env=None, now=None, redactor=None, private_roots=()):
    """Write a public-safe bundle of a recording to `out_dir` and return its manifest.

    `usernames`, `private_values`, `custom_patterns` and `env` configure the
    `redaction.PublicRedactor`; `redactor` replaces it (for tests).
    `private_roots` names directories of private run records, such as the run
    store or a run directory, that `out_dir` may neither lie in nor contain.
    Raises ExportError when the recording fails verification or the target is
    remote or not usable, and ExportRedactionError when the scan of the
    finished bundle finds private text.
    """
    recording_dir = Path(recording_dir)
    _check_target(recording_dir, out_dir, private_roots)
    problems = recorder.verify_recording(recording_dir)
    if problems:
        raise ExportError("the recording does not verify: %s" % "; ".join(problems[:3]))
    data = recorder.load_recording(recording_dir)
    try:
        redactor = redactor or redaction.PublicRedactor(usernames, private_values,
                                                        custom_patterns, env)
    except ValueError as exc:
        raise ExportError(str(exc)) from None
    # Every respondent the recording names is known before anything is
    # redacted, so the same identity gets the same token in every file and
    # in plain text as well as in identity fields.
    redactor.learn_respondents(data["events"])
    for name in sorted(data["streams"]):
        redactor.learn_respondents(data["streams"][name])
    redactor.learn_respondents(data["summary"])
    run_id = data["events"][0]["run_id"] if data["events"] else data["summary"].get("run_id")
    exported_at = now or _utc_now()
    omitted = []
    files = {}
    events = [_redact_event(e, redactor, i, recorder.EVENTS)
              for i, e in enumerate(data["events"])]
    files[recorder.EVENTS] = "".join(_dumps_line(e) + "\n" for e in events).encode("ascii")
    for name, items in data["streams"].items():
        redacted = [_redact_event(e, redactor, i, name) for i, e in enumerate(items)]
        files[name] = "".join(_dumps_line(e) + "\n" for e in redacted).encode("ascii")
    summary = _redact_summary(data["summary"], redactor, omitted)
    files[recorder.SUMMARY] = _dumps(summary).encode("ascii")
    files[CASE_STUDY] = case_study(events, summary).encode("utf-8")
    omitted = list(redactor.omitted) + omitted

    out_dir = Path(out_dir)
    out_dir.parent.mkdir(parents=True, exist_ok=True)
    staging = Path(tempfile.mkdtemp(prefix=".export-", dir=str(out_dir.parent)))
    try:
        for name, body in files.items():
            checkpoint.atomic_write_bytes(staging / name, body)
        findings = _scan_bundle(staging, redactor, sorted(files))
        report = {"schema_version": SCHEMA_VERSION, "kind": "redaction-report",
                  "source_run_id": redactor.text(run_id), "exported_at": exported_at,
                  "layers": ["recording: redaction.redact_structure (secrets)",
                             "export: redaction.PublicRedactor (secrets, paths, emails, user "
                             "names, private identifiers, custom patterns)"],
                  "rules": redactor.report_rules(),
                  "counts_by_category": redactor.category_counts(),
                  "omitted_fields": omitted,
                  "respondent_pseudonyms": {"count": len(redactor.pseudonyms),
                                            "format": "<REDACTED_RESPONDENT_<n>>"},
                  "verification": {"status": "passed", "scanned_files": sorted(BUNDLE_FILES),
                                   "findings": []}}
        report_bytes = _dumps(report).encode("ascii")
        findings += _scan_bundle_bytes(redactor, REPORT, report_bytes)
        if findings:
            # Only kinds, rules, lines and fingerprints; never a value. The
            # fingerprints are salted with a random salt that is never written,
            # so a short value such as a user name cannot be found again by
            # hashing guesses.
            salt = secrets.token_bytes(32)
            failed = {"schema_version": SCHEMA_VERSION, "kind": "redaction-report",
                      "exported_at": exported_at, "rules": redactor.report_rules(),
                      "counts_by_category": redactor.category_counts(),
                      "fingerprint": "per-export salted SHA-256 prefix; the salt is not kept",
                      "verification": {"status": "failed",
                                       "scanned_files": sorted(BUNDLE_FILES),
                                       "findings": [dict({k: f[k] for k in (
                                           "file", "category", "rule", "line")},
                                           fingerprint=_salted(salt, f["fingerprint"]))
                                           for f in findings]}}
            out_dir.mkdir(parents=True, exist_ok=True)
            checkpoint.atomic_write_json(out_dir / REPORT, failed)
            raise ExportRedactionError(findings)
        checkpoint.atomic_write_bytes(staging / REPORT, report_bytes)
        manifest = {"schema_version": SCHEMA_VERSION, "kind": "run-export",
                    "source_run_id": redactor.text(run_id), "exported_at": exported_at,
                    "network": "none", "verification": "passed",
                    "files": [{"name": name, "sha256": _sha((staging / name).read_bytes()),
                               "bytes": (staging / name).stat().st_size}
                              for name in sorted(BUNDLE_FILES)]}
        checkpoint.atomic_write_json(staging / MANIFEST, manifest)
        out_dir.mkdir(parents=True, exist_ok=True)
        for name in sorted(BUNDLE_FILES) + [MANIFEST]:
            (staging / name).replace(out_dir / name)
        return manifest
    finally:
        shutil.rmtree(staging, ignore_errors=True)


def _scan_bundle_bytes(redactor, name, data):
    text = data.decode("ascii")
    found = list(redactor.residual_findings(text))
    found += [{"category": f["category"], "rule": f["rule"], "line": 1,
               "fingerprint": f["fingerprint"]}
              for f in redaction.identity_findings(json.loads(text))]
    return [dict(f, file=name) for f in found]


def verify_export(out_dir, redactor=None, respondents=()):
    """Problems of an export bundle: missing files, checksums and residual private text.

    Residual text includes any respondent identity left in a respondent or
    identity field, any `<kind>:[REDACTED:username]` whose kind may name an
    outside respondent, and, when `respondents` (raw `<kind>:<id>`
    identities, for example from the private run) or a `redactor` that knows
    them is given, every plain-text occurrence of one of them.
    """
    out_dir = Path(out_dir)
    try:
        manifest = checkpoint.read_json(out_dir / MANIFEST)
    except checkpoint.CheckpointError:
        manifest = None
    if not isinstance(manifest, dict) or manifest.get("schema_version") != SCHEMA_VERSION:
        return ["%s is missing or not a version %d manifest" % (MANIFEST, SCHEMA_VERSION)]
    found = []
    if manifest.get("verification") != "passed":
        found.append("the manifest does not record a passing verification")
    listed = {f.get("name"): f for f in manifest.get("files") or [] if isinstance(f, dict)}
    if set(listed) != set(BUNDLE_FILES):
        found.append("the manifest does not list exactly the bundle files")
    for name in sorted(listed):
        path = out_dir / name
        if name not in BUNDLE_FILES or not path.is_file():
            found.append("%s is missing" % name)
            continue
        if _sha(path.read_bytes()) != listed[name].get("sha256"):
            found.append("%s does not match its checksum in the manifest" % name)
    extra = sorted(p.name for p in out_dir.iterdir()
                   if p.name not in set(BUNDLE_FILES) | {MANIFEST})
    found += ["%s is not part of the bundle" % name for name in extra]
    present = [n for n in BUNDLE_FILES if (out_dir / n).is_file()]
    if redactor is None:
        redactor = redaction.PublicRedactor(respondents=respondents)
    else:
        for identity in respondents:
            redactor.add_respondent(identity)
    for item in _scan_bundle(out_dir, redactor, present):
        found.append("%s line %d holds %s text (%s, fingerprint %s)"
                     % (item["file"], item["line"], item["category"], item["rule"],
                        item["fingerprint"]))
    return found
