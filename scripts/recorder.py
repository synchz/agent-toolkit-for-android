"""Append-only structured recording of one orchestration run.

A recording lives in a private directory of the run, `recording/` inside the
run directory of `checkpoint.RunStore`, and holds:

- `events.jsonl`: the master log. One `run-event` record (see
  `contracts.FIELDS["run-event"]` and `schemas/records/run-event.v1.schema.json`)
  per line, in order. `seq` is 1, 2, 3 and so on with no gap; every event
  carries `prev_event_sha256`, the SHA-256 of the canonical previous event,
  so an edited, removed or reordered line breaks the chain.
- `clarifications.jsonl`, `agent-runs.jsonl`, `verification-runs.jsonl` and
  `issues-raised.jsonl`: copies of the master events of one kind, byte for
  byte, in the same order (`contracts.RUN_EVENT_STREAMS` names which events
  go where). A stream line that is missing after a crash is written again
  from the master log when the recording is next opened.
- `run-summary.json`: counts, timeline bounds, requirement revisions,
  verification outcomes, failures and repair attempts, capability binding
  (suggested, selected and supplied specialists and skills, kept apart) and
  mandatory review verdicts, computed from the master log, with the SHA-256
  of every log file it summarizes.

Events are only ever appended. An event that names a `key` gets an id derived
from the run and the key, so the same transition recorded again after a
resume is recognized and not written twice; an event without a key always
gets a new id. Failed attempts are recorded like any other event and the
summary counts them; nothing is dropped.

Fields a runtime does not report (tokens, cost, latency, tool calls) are not
guessed. The event lists them in `availability_notes` with the reason.

Payloads pass through `redaction.redact_structure` before they are written,
so the private recording holds no secret-like text. If secret-like text
survives that pass, the payload is withheld and the event says so. Paths,
names and emails are kept here; `exporter` removes them before anything is
shared.

`verify_recording` checks schema conformance, the sequence, the chain, the
streams and the checksums in the summary, and returns problem strings; an
empty list means nothing was found. Only the standard library, `checkpoint`,
`contracts` and `redaction` are used.
"""

from __future__ import annotations

import hashlib
import json
import os
import threading
from datetime import datetime, timezone
from pathlib import Path

import checkpoint
import contracts
import redaction

SCHEMA_VERSION = 1
DIRECTORY = "recording"
EVENTS = "events.jsonl"
STREAM_FILES = {"clarifications": "clarifications.jsonl", "agent_runs": "agent-runs.jsonl",
                "verification_runs": "verification-runs.jsonl",
                "issues_raised": "issues-raised.jsonl"}
LOG_FILES = (EVENTS,) + tuple(STREAM_FILES.values())
SUMMARY = "run-summary.json"
QUARANTINE = "quarantine"
VERSION_KEY = contracts.VERSION_KEYS["run-event"]
DEFAULT_ACTOR = "orchestrator:main"
MAX_TEXT = 4000
FAILURE_STATUSES = ("failed", "error", "timeout", "blocked", "permission_denied", "refused",
                    "interrupted", "changes_requested")


class RecorderError(Exception):
    """A request the recorder refuses. The message names no private value."""


def utc_now():
    return datetime.now(timezone.utc).strftime("%Y-%m-%dT%H:%M:%S.%fZ")


def canonical(event):
    """The canonical JSON text of an event: sorted keys, no spaces, ASCII."""
    return json.dumps(event, sort_keys=True, separators=(",", ":"), ensure_ascii=True)


def event_sha256(event):
    return hashlib.sha256(canonical(event).encode("ascii")).hexdigest()


def event_id(run_id, key=None, seq=None):
    """The id of an event: from the run and its key, or from the run and its seq."""
    basis = "key\0%s" % key if key is not None else "seq\0%d" % seq
    return "EV-" + hashlib.sha256(("%s\0%s" % (run_id, basis)).encode("utf-8")).hexdigest()[:24]


def correlation(*parts):
    """A correlation id from parts such as a task id and an attempt."""
    text = ".".join(str(p) for p in parts if p not in (None, ""))
    if contracts.IDENT.match(text or ""):
        return text
    return "C-" + hashlib.sha256(text.encode("utf-8")).hexdigest()[:16]


def event_problems(event):
    """Problems of one event on its own: its shape and its stream."""
    found = contracts.shape_problems("run-event", event)
    if not found and not isinstance(event["payload"], dict):
        found.append("run-event.payload: expected object")
    return found


def file_sha256(path):
    digest = hashlib.sha256()
    with open(path, "rb") as handle:
        for block in iter(lambda: handle.read(1 << 20), b""):
            digest.update(block)
    return digest.hexdigest()


def _bounded(value, depth=0):
    """A copy of a JSON-like value with long text cut and odd types made text."""
    if depth > 12:
        return "[truncated: nested too deep]"
    if isinstance(value, dict):
        return {str(k): _bounded(v, depth + 1) for k, v in value.items()}
    if isinstance(value, (list, tuple)):
        return [_bounded(v, depth + 1) for v in list(value)[:500]]
    if isinstance(value, str):
        return value if len(value) <= MAX_TEXT else value[:MAX_TEXT] + " [truncated]"
    if value is None or isinstance(value, (bool, int)):
        return value
    if isinstance(value, float):
        return value if value == value and value not in (float("inf"), float("-inf")) else None
    return str(value)[:MAX_TEXT]


def _read_lines(path):
    """`(lines, torn)`: complete lines of a file and the bytes of a torn last line."""
    try:
        data = Path(path).read_bytes()
    except FileNotFoundError:
        return [], b""
    except OSError:
        raise RecorderError("a recording file cannot be read") from None
    if not data:
        return [], b""
    parts = data.split(b"\n")
    return parts[:-1], parts[-1]


def _append(path, lines):
    if not lines:
        return
    with open(path, "ab") as handle:
        for line in lines:
            handle.write(line.encode("ascii") + b"\n")
        handle.flush()
        os.fsync(handle.fileno())


def _parse(raw):
    try:
        value = json.loads(raw.decode("ascii"), parse_constant=_reject_constant)
    except (UnicodeDecodeError, ValueError, RecursionError):
        return None
    return value if isinstance(value, dict) else None


def _reject_constant(name):
    raise ValueError("non-standard JSON constant")


class RunRecorder:
    """The recording of one run in `directory`. Safe to use from several threads."""

    def __init__(self, directory, run_id, clock=utc_now):
        if not (isinstance(run_id, str) and contracts.IDENT.match(run_id)):
            raise RecorderError("not a run id")
        self.directory = Path(directory)
        self.run_id = run_id
        self.clock = clock
        self.lock = threading.Lock()
        self.repairs = []
        self.directory.mkdir(parents=True, exist_ok=True)
        self._open()
        for repair in self.repairs:
            self.record("recording_gap", actor="recorder:main", status="repaired",
                        payload={"file": repair["file"], "quarantined": repair["quarantined"]},
                        unavailable=[("event", "a line cut short when a process stopped was "
                                               "moved to quarantine; what it recorded is not "
                                               "part of the log")])

    # Loading

    def _open(self):
        path = self.directory / EVENTS
        lines, torn = _read_lines(path)
        if torn:
            self._quarantine_tail(path, lines, torn)
        self.events = []
        for raw in lines:
            event = _parse(raw)
            if event is None or event.get("run_id") != self.run_id or event_problems(event):
                raise RecorderError("the recording holds a line that is not an event of this "
                                    "run; verify it before recording more")
            self.events.append(event)
        for index, event in enumerate(self.events):
            if event["seq"] != index + 1:
                raise RecorderError("the recording sequence is broken; verify it")
        self.ids = {e["event_id"] for e in self.events}
        self.head = event_sha256(self.events[-1]) if self.events else None
        self._heal_streams()
        self._size = self._log_size()

    def _log_size(self):
        try:
            return (self.directory / EVENTS).stat().st_size
        except FileNotFoundError:
            return 0

    def _refresh(self):
        """Load the log again when another recorder of the same run appended to it."""
        if self._log_size() != self._size:
            self._open()

    def _quarantine_tail(self, path, lines, torn):
        """Move the bytes of a line cut by a crash aside and keep the whole lines."""
        target = self.directory / QUARANTINE
        target.mkdir(parents=True, exist_ok=True)
        digest = hashlib.sha256(torn).hexdigest()[:16]
        checkpoint.atomic_write_bytes(target / ("%s.torn.%s" % (path.name, digest)), torn)
        body = b"".join(line + b"\n" for line in lines)
        checkpoint.atomic_write_bytes(path, body)
        self.repairs.append({"file": path.name, "quarantined": "%s/%s.torn.%s"
                             % (QUARANTINE, path.name, digest)})

    def _heal_streams(self):
        for stream, name in STREAM_FILES.items():
            path = self.directory / name
            lines, torn = _read_lines(path)
            if torn:
                checkpoint.atomic_write_bytes(path, b"".join(line + b"\n" for line in lines))
            have = set()
            for raw in lines:
                event = _parse(raw)
                if event is not None and isinstance(event.get("seq"), int):
                    have.add(event["seq"])
            missing = [canonical(e) for e in self.events
                       if contracts.RUN_EVENT_STREAMS.get(e["event_type"]) == stream
                       and e["seq"] not in have and (not have or e["seq"] > max(have))]
            _append(path, missing)

    # Recording

    @property
    def seq(self):
        return len(self.events)

    def has(self, key):
        return event_id(self.run_id, key=key) in self.ids

    def record(self, event_type, *, actor=DEFAULT_ACTOR, correlation_id=None, task_id=None,
               status=None, requirement_revision=None, payload=None, artifact_refs=(),
               unavailable=(), key=None):
        """Append one event and return it, or None when `key` was recorded before.

        `unavailable` lists `(field, reason)` pairs for values the source did
        not report. RecorderError is raised for an event that does not have
        the run-event shape; nothing is written then.
        """
        if event_type not in contracts.RUN_EVENT_STREAMS:
            raise RecorderError("unknown event type")
        body = redaction.redact_structure(_bounded(payload or {}))
        notes = [{"field": str(f), "reason": str(r)} for f, r in unavailable]
        if redaction.structure_findings(body):
            body = {"withheld": True}
            notes.append({"field": "payload", "reason": "withheld: secret-like text remained "
                                                        "after redaction"})
        refs = [{"name": str(r["name"]), "sha256": r["sha256"]} for r in artifact_refs
                if isinstance(r, dict) and r.get("name") and r.get("sha256")]
        with self.lock:
            self._refresh()
            seq = self.seq + 1
            ident = event_id(self.run_id, key=key, seq=seq)
            if ident in self.ids:
                return None
            event = {VERSION_KEY: SCHEMA_VERSION, "event_id": ident, "seq": seq,
                     "timestamp": self.clock(), "run_id": self.run_id,
                     "event_type": event_type, "actor": actor,
                     "correlation_id": correlation_id or self.run_id,
                     "requirement_revision": requirement_revision, "task_id": task_id,
                     "status": status, "payload": body, "artifact_refs": refs,
                     "availability_notes": notes, "prev_event_sha256": self.head}
            problems = event_problems(event)
            if problems:
                raise RecorderError("the event does not have the run-event shape: %s"
                                    % problems[0])
            line = canonical(event)
            _append(self.directory / EVENTS, [line])
            stream = contracts.RUN_EVENT_STREAMS[event_type]
            if stream:
                _append(self.directory / STREAM_FILES[stream], [line])
            self.events.append(event)
            self.ids.add(ident)
            self.head = event_sha256(event)
            self._size = self._log_size()
            return event

    # Checkpoint integration

    def watermark(self):
        """What a checkpoint saves: the last event seq and the chain head."""
        return {"eventSeq": self.seq, "chainSha256": self.head}

    def reconcile(self, watermark):
        """Problems between a checkpoint's watermark and this log. Empty when they agree.

        The log may be ahead of the checkpoint (events written after the last
        save); it may never be behind it, and the event at the watermark must
        be the one the checkpoint saw.
        """
        if not isinstance(watermark, dict):
            return []
        with self.lock:
            self._refresh()
        seq, head = watermark.get("eventSeq"), watermark.get("chainSha256")
        if not isinstance(seq, int) or isinstance(seq, bool) or seq < 0:
            return ["the checkpoint recording watermark is malformed"]
        if seq > self.seq:
            return ["the recording has %d events but the checkpoint saw %d; events were lost"
                    % (self.seq, seq)]
        if seq and event_sha256(self.events[seq - 1]) != head:
            return ["the recording event %d is not the one the checkpoint saw" % seq]
        return []

    # Summary

    def write_summary(self):
        """Write `run-summary.json` for the log as it is now and return it."""
        with self.lock:
            self._refresh()
            summary = build_summary(self.run_id, self.events, self.directory, self.clock())
            checkpoint.atomic_write_json(self.directory / SUMMARY, summary)
            return summary


def _count(mapping, key):
    mapping[key] = mapping.get(key, 0) + 1


def _count_binding(totals, binding):
    """Add one dispatch's capability binding to the summary totals."""
    if not isinstance(binding, dict):
        return
    totals["dispatches"] += 1
    for row in binding.get("suggested") or []:
        if isinstance(row, dict):
            _count(totals["suggested"], "%s:%s" % (row.get("kind"), row.get("name")))
    selected = binding.get("selected") if isinstance(binding.get("selected"), dict) else {}
    if isinstance(selected.get("specialist"), str):
        _count(totals["selectedSpecialists"], selected["specialist"])
    for name in selected.get("skills") or []:
        _count(totals["selectedSkills"], str(name))
    supplied = binding.get("supplied") if isinstance(binding.get("supplied"), dict) else {}
    _count(totals["suppliedVia"], str(supplied.get("via") or "none"))
    specialist = supplied.get("specialist")
    if isinstance(specialist, dict):
        _count(totals["suppliedSpecialists"], str(specialist.get("name")))
    for skill in supplied.get("skills") or []:
        if isinstance(skill, dict):
            _count(totals["suppliedSkills"], str(skill.get("name")))
    totals["notSupplied"] += len(binding.get("notSupplied") or [])
    if binding.get("nativeSubagentInvoked") is True:
        totals["nativeSubagentInvoked"] += 1


def build_summary(run_id, events, directory, generated_at):
    """The aggregate of a run's events, with the checksums of its log files."""
    by_type, streams, revisions, tasks = {}, {}, set(), {}
    # A total stays None (JSON null) until at least one session reports it, so a
    # metric nobody reported is never shown as a zero; `reportedBy` counts the
    # completed sessions that did report each one.
    agents = {"dispatched": 0, "completed": 0, "byStatus": {}, "toolCalls": 0,
              "tokens": 0, "costUsd": 0.0, "seconds": 0.0, "unavailable": {},
              "reportedBy": {"tokens": 0, "costUsd": 0, "seconds": 0, "toolCalls": 0}}
    verification = {"runs": 0, "byVerdict": {}, "byKind": {}, "failed": 0}
    issues = {"raised": 0, "failures": 0, "repairAttempts": 0, "byCategory": {}, "links": []}
    clarifications = {"asked": 0, "answered": 0, "invalidated": 0, "refused": 0,
                      "byRespondentRole": {}}
    # What each dispatch's capability binding says, as separate claims: what
    # was suggested, what was selected, what was supplied and how, and how many
    # dispatches report a native subagent invocation (a headless session never
    # does). Mandatory reviews count their recorded verdicts.
    capabilities = {"dispatches": 0, "suggested": {}, "selectedSpecialists": {},
                    "selectedSkills": {}, "suppliedSpecialists": {}, "suppliedSkills": {},
                    "suppliedVia": {}, "notSupplied": 0, "nativeSubagentInvoked": 0}
    mandatory = {"reviews": 0, "byVerdict": {}}
    final = None
    for event in events:
        kind = event["event_type"]
        _count(by_type, kind)
        stream = contracts.RUN_EVENT_STREAMS.get(kind)
        if stream:
            _count(streams, stream)
        if event.get("requirement_revision"):
            revisions.add(event["requirement_revision"])
        payload = event.get("payload") or {}
        task = event.get("task_id")
        if task:
            entry = tasks.setdefault(task, {"attempts": 0, "failures": 0, "repairAttempts": 0,
                                            "lastStatus": None})
        if kind == "agent_dispatched":
            agents["dispatched"] += 1
            attempt = payload.get("attempt")
            if task and isinstance(attempt, int) and not isinstance(attempt, bool):
                entry["attempts"] = max(entry["attempts"], attempt)
            _count_binding(capabilities, payload.get("capabilityBinding"))
        elif kind == "agent_completed":
            agents["completed"] += 1
            _count(agents["byStatus"], event.get("status") or "unknown")
            usage = payload.get("usage") if isinstance(payload.get("usage"), dict) else {}
            for name, total in (("tokens", int), ("costUsd", float), ("seconds", float)):
                value = usage.get(name)
                if isinstance(value, (int, float)) and not isinstance(value, bool):
                    agents[name] += total(value)
                    agents["reportedBy"][name] += 1
            notes = {n.get("field") for n in event.get("availability_notes") or []
                     if isinstance(n, dict)}
            if "tool_calls" not in notes:
                agents["reportedBy"]["toolCalls"] += 1
        elif kind == "tool_call":
            agents["toolCalls"] += 1
        elif kind == "verification_run":
            verification["runs"] += 1
            _count(verification["byVerdict"], event.get("status") or "unknown")
            _count(verification["byKind"], str(payload.get("kind") or "unknown"))
            if event.get("status") in FAILURE_STATUSES:
                verification["failed"] += 1
            if payload.get("mandatoryReview") is True:
                mandatory["reviews"] += 1
                _count(mandatory["byVerdict"], event.get("status") or "unknown")
        elif kind == "issue_raised":
            issues["raised"] += 1
            _count(issues["byCategory"], str(payload.get("category") or "unknown"))
            if event.get("status") in FAILURE_STATUSES:
                issues["failures"] += 1
                if task:
                    entry["failures"] += 1
            for link in payload.get("links") or []:
                if isinstance(link, str) and link not in issues["links"]:
                    issues["links"].append(link)
        elif kind == "repair_attempt":
            issues["repairAttempts"] += 1
            if task:
                entry["repairAttempts"] += 1
        elif kind == "clarification_asked":
            clarifications["asked"] += 1
        elif kind == "clarification_answered":
            clarifications["answered"] += 1
            _count(clarifications["byRespondentRole"],
                   str(payload.get("respondent_role") or "unknown"))
        elif kind == "clarification_question_invalidated":
            clarifications["invalidated"] += 1
        elif kind == "clarification_answer_refused":
            clarifications["refused"] += 1
        elif kind == "run_finished":
            final = event.get("status")
        if task and event.get("status") and kind in ("run_transition", "issue_raised",
                                                     "repair_attempt", "agent_completed"):
            entry["lastStatus"] = event["status"]
        for note in event.get("availability_notes") or []:
            if kind in ("agent_completed", "tool_call"):
                _count(agents["unavailable"], note["field"])
    agents["costUsd"] = round(agents["costUsd"], 6)
    agents["seconds"] = round(agents["seconds"], 3)
    for name in ("tokens", "costUsd", "seconds"):
        if not agents["reportedBy"][name]:
            agents[name] = None
    # A tool_call event is itself an observation, even without a completed session.
    if not agents["reportedBy"]["toolCalls"] and not agents["toolCalls"]:
        agents["toolCalls"] = None
    files = {}
    for name in LOG_FILES:
        path = Path(directory) / name
        if path.is_file():
            data = path.read_bytes()
            files[name] = {"sha256": hashlib.sha256(data).hexdigest(), "bytes": len(data),
                           "lines": data.count(b"\n")}
        else:
            files[name] = {"sha256": hashlib.sha256(b"").hexdigest(), "bytes": 0, "lines": 0}
    return {
        VERSION_KEY: SCHEMA_VERSION, "kind": "run-summary", "run_id": run_id,
        "generated_at": generated_at, "event_count": len(events),
        "timeline": {"first_seq": events[0]["seq"] if events else None,
                     "last_seq": events[-1]["seq"] if events else None,
                     "started_at": events[0]["timestamp"] if events else None,
                     "ended_at": events[-1]["timestamp"] if events else None},
        "final_status": final, "counts_by_type": dict(sorted(by_type.items())),
        "streams": {name: streams.get(name, 0) for name in STREAM_FILES},
        "requirement_revisions": sorted(revisions), "clarifications": clarifications,
        "agent_runs": agents, "verification": verification, "issues": issues,
        "capabilities": capabilities, "mandatory_reviews": mandatory,
        "tasks": dict(sorted(tasks.items())),
        "integrity": {"chain_head_sha256": event_sha256(events[-1]) if events else None,
                      "files": files},
    }


# Loading and verifying a recording

def load_recording(directory):
    """`{"events", "streams", "summary"}` of a recording, read as it is.

    Lines that do not parse are kept as None so that `verify_recording` can
    report them; nothing is repaired here.
    """
    directory = Path(directory)
    if not (directory / EVENTS).is_file():
        raise RecorderError("no recording in that directory")
    out = {"events": [], "streams": {}, "summary": None, "torn": []}
    for name in LOG_FILES:
        lines, torn = _read_lines(directory / name)
        if torn:
            out["torn"].append(name)
        parsed = [_parse(raw) for raw in lines]
        if name == EVENTS:
            out["events"] = parsed
        else:
            out["streams"][name] = parsed
    try:
        out["summary"] = checkpoint.read_json(directory / SUMMARY)
    except checkpoint.CheckpointError:
        out["summary"] = "unreadable"
    return out


def verify_recording(directory, require_summary=True):
    """Problems of a recording: schema, sequence, chain, streams and checksums."""
    directory = Path(directory)
    try:
        data = load_recording(directory)
    except RecorderError as exc:
        return [str(exc)]
    found = ["%s ends with a line cut short" % name for name in data["torn"]]
    events = data["events"]
    run_ids, ids, previous = set(), set(), None
    for index, event in enumerate(events):
        at = "%s line %d" % (EVENTS, index + 1)
        if event is None:
            found.append("%s is not a JSON object" % at)
            previous = None
            continue
        found += ["%s: %s" % (at, p) for p in event_problems(event)]
        if event.get("seq") != index + 1:
            found.append("%s: seq %r breaks the sequence; expected %d"
                         % (at, event.get("seq"), index + 1))
        if event.get("event_id") in ids:
            found.append("%s: duplicate event id" % at)
        ids.add(event.get("event_id"))
        run_ids.add(event.get("run_id"))
        expected = event_sha256(previous) if previous is not None else None
        if index and previous is None:
            expected = "unknown"
        if expected != "unknown" and event.get("prev_event_sha256") != expected:
            found.append("%s: the chain is broken; an earlier event was changed, removed "
                         "or reordered" % at)
        previous = event
    if len(run_ids) > 1:
        found.append("%s holds events of more than one run" % EVENTS)
    by_seq = {e["seq"]: e for e in events if isinstance(e, dict) and isinstance(e.get("seq"),
                                                                                int)}
    for stream, name in STREAM_FILES.items():
        lines = data["streams"].get(name) or []
        want = [e for e in events if isinstance(e, dict)
                and contracts.RUN_EVENT_STREAMS.get(e.get("event_type")) == stream]
        got_seqs = []
        for index, item in enumerate(lines):
            at = "%s line %d" % (name, index + 1)
            if item is None:
                found.append("%s is not a JSON object" % at)
                continue
            got_seqs.append(item.get("seq"))
            master = by_seq.get(item.get("seq"))
            if master is None or canonical(master) != canonical(item):
                found.append("%s does not match the master event with the same seq" % at)
            elif contracts.RUN_EVENT_STREAMS.get(item.get("event_type")) != stream:
                found.append("%s holds an event that belongs to another stream" % at)
        if got_seqs != [e["seq"] for e in want]:
            found.append("%s does not hold exactly the %s events of the master log, in order"
                         % (name, stream))
    summary = data["summary"]
    if summary is None:
        if require_summary:
            found.append("%s is missing" % SUMMARY)
        return found
    if not isinstance(summary, dict) or summary.get(VERSION_KEY) != SCHEMA_VERSION:
        return found + ["%s is not a version %d run summary" % (SUMMARY, SCHEMA_VERSION)]
    files = (summary.get("integrity") or {}).get("files") or {}
    for name in LOG_FILES:
        path = directory / name
        actual = file_sha256(path) if path.is_file() else hashlib.sha256(b"").hexdigest()
        if (files.get(name) or {}).get("sha256") != actual:
            found.append("%s checksum does not match %s; the log changed after the summary "
                         "was written" % (name, SUMMARY))
    if summary.get("event_count") != len(events):
        found.append("%s counts %r events; the log has %d"
                     % (SUMMARY, summary.get("event_count"), len(events)))
    if summary.get("run_id") not in run_ids and events:
        found.append("%s names another run" % SUMMARY)
    return found


def refresh_summary(directory):
    """Write the summary again after checking everything but the summary itself.

    Use it for a run whose process stopped after its last event and before
    its summary. RecorderError is raised when the log itself has problems.
    """
    problems = verify_recording(directory, require_summary=False)
    problems = [p for p in problems if not p.startswith(SUMMARY)
                and "the log changed after the summary" not in p]
    if problems:
        raise RecorderError("the recording has problems: %s" % "; ".join(problems[:3]))
    data = load_recording(directory)
    if not data["events"]:
        raise RecorderError("the recording holds no event")
    return RunRecorder(directory, data["events"][0]["run_id"]).write_summary()
