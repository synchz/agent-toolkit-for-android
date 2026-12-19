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

Only the standard library is used. Nothing is read or written.
"""

from __future__ import annotations

import hashlib
import json

DIGEST_FIELD = "evidenceSha256"
PASSED = "passed"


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


def acceptance_problems(evidence, expected_sha):
    """Why the record does not satisfy a required automatic gate at `expected_sha`.

    An empty list means it does. The record must be intact, passed, for the
    expected revision, with exit code 0, at least one executed test, and the
    same tracked-file state before and after the run, each recorded as a non
    empty lowercase hex digest.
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
    if not _count(tests) or tests < 1:
        reasons.append("no test was executed")
    state = evidence.get("trackedState")
    if not (isinstance(state, dict) and _digest_text(state.get("before"))
            and _digest_text(state.get("after"))):
        reasons.append("tracked-file state was not recorded")
    elif state["before"] != state["after"]:
        reasons.append("tracked files changed during the run")
    return reasons
