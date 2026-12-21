"""Integrity and acceptance rules for verifier evidence, shared by every gate.

The verifier seals each evidence record it writes with `evidenceSha256`, the
SHA-256 of the record's canonical JSON (sorted keys, no spaces, ASCII, the
digest field itself left out). `verify_signature` is the adapter a consumer
calls before it trusts a record: a missing or wrong digest means the record was
changed after the verifier wrote it.

`acceptance_problems` is the one set of rules that decides whether a record
satisfies a required automatic gate. `verifier.gate` and the review bundle both
call it, so they cannot disagree.

The digest proves integrity, not origin: anyone who can write the record can
also recompute the digest. It catches a record edited by hand or by a tool that
does not know the rule, and a record damaged in transit.

When the work is bound to business requirements, `bind` adds the requirement
revision and digest to a record and seals it again, and `acceptance_problems`
given the expected binding refuses a record for an older revision or another
digest: evidence gathered before a requirement or an answer changed cannot
satisfy the gate.

A build or lint record carries `taskKind: "build"`; `acceptance_problems`
accepts it without an executed test only when its own command runs an
assemble or lint task.

Only the standard library and `contracts` are used. Nothing is read or written.
"""

from __future__ import annotations

import hashlib
import json

import contracts

DIGEST_FIELD = "evidenceSha256"
PASSED = "passed"
# `taskKind` of a record written for a build or lint task. A test record has no
# `taskKind`, so records written before the field existed keep their seal.
BUILD_KIND = "build"
is_build_task = contracts.is_build_task
command_task = contracts.command_task
# Whether a record is a build or lint record: its sealed `taskKind` is `build`
# and its own command runs an assemble or lint task. The field alone is never
# trusted.
build_record = contracts.is_build_record


def canonical(evidence):
    """The canonical JSON text of a record, without its digest field."""
    body = {k: v for k, v in evidence.items() if k != DIGEST_FIELD}
    return json.dumps(body, sort_keys=True, separators=(",", ":"), ensure_ascii=True,
                      allow_nan=False)


def digest(evidence):
    return hashlib.sha256(canonical(evidence).encode("ascii")).hexdigest()


def seal(evidence):
    """A copy of the record with its digest set."""
    sealed = {k: v for k, v in evidence.items() if k != DIGEST_FIELD}
    sealed[DIGEST_FIELD] = digest(sealed)
    return sealed


def verify_signature(evidence):
    """Problems with the record's digest. Empty means it is intact."""
    if not isinstance(evidence, dict):
        return ["evidence is missing"]
    recorded = evidence.get(DIGEST_FIELD)
    if not isinstance(recorded, str) or not recorded:
        return ["evidence has no digest"]
    try:
        actual = digest(evidence)
    except (TypeError, ValueError):
        return ["evidence is not canonical JSON"]
    if actual != recorded:
        return ["evidence digest does not match its content"]
    return []


def _count(value):
    return isinstance(value, int) and not isinstance(value, bool)


def _digest_text(value):
    """A recorded state digest: a non empty string of lowercase hex digits."""
    return isinstance(value, str) and bool(value) and all(
        c in "0123456789abcdef" for c in value)


def bind(evidence, requirement):
    """A sealed copy of the record bound to `requirement` (see `contracts.requirement_binding`)."""
    bound = {k: v for k, v in evidence.items() if k != DIGEST_FIELD}
    bound.update(requirement)
    return seal(bound)


def requirement_problems(evidence, requirement):
    """Why the record is not bound to the `requirement` binding. Empty means it is."""
    return contracts.requirement_binding_problems(evidence, requirement)


def acceptance_problems(evidence, expected_sha, requirement=None):
    """Why the record does not satisfy a required automatic gate at `expected_sha`.

    An empty list means it does. The record must be intact, passed, for the
    expected revision, with exit code 0, at least one executed test, and the
    same tracked-file state before and after the run, each recorded as a non
    empty lowercase hex digest. A build or lint record (`build_record`) needs
    no executed test; a `taskKind` on a record whose command is not an
    assemble or lint task is refused. With a `requirement` binding the record
    must also carry that requirement revision and digest.
    """
    if not isinstance(evidence, dict):
        return ["evidence is missing"]
    reasons = list(verify_signature(evidence))
    if evidence.get("verdict") != PASSED:
        reasons.append("verdict is %s" % evidence.get("verdict"))
    if evidence.get("revision") != expected_sha:
        reasons.append("evidence is for another revision")
    exit_code, tests = evidence.get("exitCode"), evidence.get("executedTests")
    if not _count(exit_code) or exit_code != 0:
        reasons.append("exit code is not 0")
    build = build_record(evidence)
    if "taskKind" in evidence and not build:
        reasons.append("task kind does not match the command")
    if not _count(tests) or tests < (0 if build else 1):
        reasons.append("no test was executed")
    state = evidence.get("trackedState")
    if not (isinstance(state, dict) and _digest_text(state.get("before"))
            and _digest_text(state.get("after"))):
        reasons.append("tracked-file state was not recorded")
    elif state["before"] != state["after"]:
        reasons.append("tracked files changed during the run")
    if requirement is not None:
        reasons += requirement_problems(evidence, requirement)
    return reasons
