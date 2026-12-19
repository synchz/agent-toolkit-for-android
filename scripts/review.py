"""A local review bundle, review findings as tasks, and an optional remote request.

The bundle binds a patch, its evidence and its risks to one exact base and head
commit. It is plain files that a person can read, and it needs no provider.
Publishing a branch or opening a review request is a separate, optional step
that goes through a provider object the caller supplies and a policy that is
off by default. This module runs only local, read-only git commands, isolated
through `gitenv`, and imports only the standard library, `gitenv` and
`evidencecheck`. Evidence is judged by `evidencecheck.acceptance_problems`, the
same rules `verifier.gate` applies, so review never accepts a record the gate
would reject.
"""

from __future__ import annotations

import hashlib
import json
import os
import re
import evidencecheck
import gitenv

SHA = re.compile(r"^[0-9a-f]{40}$")
SEVERITIES = ("blocker", "major", "minor", "nit")
GIT_TIMEOUT = 120


class ReviewError(Exception):
    """A request refused. The message holds no remote text."""


def _git(repo, *args):
    done = gitenv.run(repo, *args, capture_output=True, timeout=GIT_TIMEOUT)
    if done.returncode != 0:
        raise ReviewError("git %s failed" % (args[0] if args else ""))
    return done.stdout


def _resolve(repo, rev):
    if not isinstance(rev, str) or not SHA.match(rev):
        raise ReviewError("revision must be a full commit id")
    return _git(repo, "rev-parse", "--verify", rev + "^{commit}").decode().strip()


def _patch(repo, base, head):
    return _git(repo, "diff", "--binary", "--no-ext-diff", "--no-textconv", base, head)


def build_bundle(repo, base, head, evidence, risks=(), task_ids=()):
    """Bind a patch and its evidence to `base` and `head`.

    Evidence for any other revision is kept apart as `staleEvidence` and does
    not count. `ready` is true only when the head descends from the base, the
    patch is not empty, and there is at least one evidence record, every one
    for the head and accepted by the shared rules (intact seal, passed, exit
    code 0, executed tests, unchanged tracked files). The reasons a current
    record is not accepted are listed in `evidenceProblems`.
    """
    base, head = _resolve(repo, base), _resolve(repo, head)
    ancestor = gitenv.run(repo, "merge-base", "--is-ancestor", base, head,
                          capture_output=True, timeout=GIT_TIMEOUT).returncode == 0
    patch = _patch(repo, base, head)
    files = [f for f in _git(repo, "diff", "--name-only", "-z", base, head).decode().split("\0") if f]
    current = [e for e in evidence if isinstance(e, dict) and e.get("revision") == head]
    stale = [e for e in evidence if e not in current]
    problems = _evidence_problems(current, head)
    passed = bool(current) and not problems
    return {"schemaVersion": 1, "base": base, "head": head, "descendsFromBase": ancestor,
            "patchSha256": hashlib.sha256(patch).hexdigest(), "patchBytes": len(patch),
            "files": files, "taskIds": list(task_ids), "risks": list(risks),
            "evidence": current, "staleEvidence": stale, "evidenceProblems": problems,
            "ready": bool(ancestor and patch and passed and not stale)}


def _evidence_problems(records, head):
    found = []
    for index, record in enumerate(records):
        label = record.get("criterionId") if isinstance(record.get("criterionId"), str) \
            else "record %d" % index
        found += ["%s: %s" % (label, p) for p in evidencecheck.acceptance_problems(record, head)]
    return found


def check_bundle(repo, bundle):
    """Is the bundle still true? Returns a list of problems; empty means current."""
    found = []
    try:
        head = _resolve(repo, bundle["head"])
        base = _resolve(repo, bundle["base"])
    except (ReviewError, KeyError):
        return ["the bundle commits are not in this repository"]
    if hashlib.sha256(_patch(repo, base, head)).hexdigest() != bundle.get("patchSha256"):
        found.append("the patch no longer matches the bundle")
    evidence = bundle.get("evidence", [])
    if not isinstance(evidence, list) or not all(isinstance(e, dict) for e in evidence):
        found.append("evidence is not a list of records")
    elif any(e.get("revision") != head for e in evidence):
        found.append("evidence is for another revision")
    elif bundle.get("ready"):
        if not evidence:
            found.append("a ready bundle has no evidence")
        found += _evidence_problems(evidence, head)
    return found


def write_bundle(repo, bundle, directory):
    """Write `patch.diff`, `bundle.json` and a generated `summary.md`."""
    os.makedirs(directory, exist_ok=True)
    patch = _patch(repo, bundle["base"], bundle["head"])
    if hashlib.sha256(patch).hexdigest() != bundle["patchSha256"]:
        raise ReviewError("the patch no longer matches the bundle")
    with open(os.path.join(directory, "patch.diff"), "wb") as handle:
        handle.write(patch)
    with open(os.path.join(directory, "bundle.json"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps(bundle, indent=2, sort_keys=True) + "\n")
    lines = ["# Review bundle", "", "Generated from bundle.json; do not edit.", "",
             "- base: %s" % bundle["base"], "- head: %s" % bundle["head"],
             "- ready: %s" % ("yes" if bundle["ready"] else "no"),
             "- files: %d" % len(bundle["files"]), ""]
    lines += ["## Evidence"] + ["- %s: %s (%s)" % (e.get("criterionId", "?"), e.get("verdict"),
                                                   e.get("command", "")) for e in bundle["evidence"]]
    if bundle["staleEvidence"]:
        lines += ["", "## Stale evidence ignored", "- %d record(s)" % len(bundle["staleEvidence"])]
    lines += ["", "## Residual risk"] + ["- %s" % r for r in bundle["risks"]]
    with open(os.path.join(directory, "summary.md"), "w", encoding="utf-8") as handle:
        handle.write("\n".join(lines) + "\n")


# Findings

def findings_to_tasks(findings, owners=None):
    """Turn review findings into tasks.

    A finding needs a file, a severity and a reproduction. One without a
    reproduction is returned as `needsReproduction`, not as a task. Two blocking
    findings at the same place that ask for different changes are `contradictory`
    and are escalated, not turned into tasks.
    """
    tasks, needs, bad = [], [], []
    by_place = {}
    for finding in findings:
        if not (isinstance(finding, dict) and finding.get("file") and finding.get("severity") in SEVERITIES):
            bad.append(finding)
            continue
        if not str(finding.get("reproduction", "")).strip():
            needs.append(finding)
            continue
        place = (finding["file"], finding.get("line"))
        by_place.setdefault(place, []).append(finding)
    contradictory = []
    for place, group in sorted(by_place.items(), key=lambda kv: (kv[0][0], str(kv[0][1]))):
        blocking = [f for f in group if f["severity"] in ("blocker", "major")]
        if len({f.get("request") for f in blocking}) > 1:
            contradictory.append(group)
            continue
        for index, finding in enumerate(group):
            tasks.append({"id": "FIX-%s-%s-%d" % (re.sub(r"\W+", "_", place[0]), place[1], index),
                          "file": finding["file"], "severity": finding["severity"],
                          "reproduction": finding["reproduction"],
                          "owner": (owners or {}).get(finding["file"], "lead")})
    return {"tasks": tasks, "needsReproduction": needs, "contradictory": contradictory,
            "invalid": bad}


# CI

def ci_satisfies(ci_status, bundle):
    """CI counts only when it ran on the bundle's head and succeeded."""
    return (isinstance(ci_status, dict) and ci_status.get("sha") == bundle.get("head")
            and ci_status.get("state") == "success")


# Optional remote review

class Remote:
    """Opens a review request through a provider, only when the policy allows.

    The provider has `find(key)` returning an existing request or None, and
    `create(key, bundle)`. The key is derived from the exact base and head, so
    after a timeout `request` looks up the request before creating another.
    """

    def __init__(self, provider, allow_publish=False):
        self.provider = provider
        self.allow_publish = allow_publish

    @staticmethod
    def key(bundle):
        return hashlib.sha256(("%s\0%s" % (bundle["base"], bundle["head"])).encode()).hexdigest()[:16]

    def request(self, bundle):
        if not self.allow_publish:
            raise ReviewError("publishing is not allowed")
        if not bundle.get("ready"):
            raise ReviewError("the bundle is not ready")
        key = self.key(bundle)
        existing = self.provider.find(key)
        if existing is not None:
            return {"request": existing, "created": False}
        try:
            created = self.provider.create(key, bundle)
        except TimeoutError:
            existing = self.provider.find(key)
            if existing is None:
                raise ReviewError("the request timed out and is not found") from None
            return {"request": existing, "created": False}
        except Exception:
            raise ReviewError("the provider failed") from None
        return {"request": created, "created": True}
