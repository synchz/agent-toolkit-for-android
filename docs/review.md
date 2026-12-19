# Review bundle and optional remote review

`scripts/review.py` prepares a change for review. It runs only local,
read-only git commands and uses only the standard library. Nothing in it
pushes a branch or contacts a provider unless the caller supplies a provider
object and turns publishing on.

## Local bundle

`build_bundle(repo, base, head, evidence, risks, task_ids)` binds a patch to
two full commit ids. The bundle is `ready` only when the head descends from the
base, the patch is not empty, and there is at least one evidence record, every
record is for the head and every record is accepted by
`evidencecheck.acceptance_problems`, the rules `verifier.gate` uses: an intact
`evidenceSha256` seal, verdict `passed`, exit code 0, at least one executed
test and an unchanged tracked-file state. Why a record is not accepted is listed
in `evidenceProblems`. Evidence for another revision is
listed as `staleEvidence` and never counts. `check_bundle` later tells whether
the patch or the evidence no longer matches. It reports evidence that is not a
list of records, and a bundle marked `ready` whose evidence is empty. `write_bundle` writes `patch.diff`
(it reverses with `git apply -R`), `bundle.json` and a generated `summary.md`;
the summary is not a second place to edit.

## Findings

`findings_to_tasks` turns review findings into tasks. A finding needs a file, a
severity (blocker, major, minor, nit) and a reproduction; without one it is
returned as needing reproduction, not as a task. Two blocking findings at one
place that ask for different changes are returned as contradictory, to be
escalated. Each task gets the owner of its file, or the lead.

## CI

`ci_satisfies` counts a CI result only when it ran on the bundle's head and
succeeded, so a result for an older head never satisfies a changed one.

## Optional remote request

`Remote(provider, allow_publish=False)` opens a review request only when
publishing is allowed and the bundle is ready. The request key comes from the
exact base and head. A repeat finds the existing request. After a timeout the
provider is asked for the request before another is created. Provider errors
are reported without remote text. The provider needs `find(key)` and
`create(key, bundle)`.

## Status

Fixture tests only (`scripts/test_review.py`), with a real temporary git
repository and a fake provider. No hosting provider was contacted. `aat review`
([cli.md](cli.md)) builds and writes a bundle; it has fixture tests in
`scripts/test_aat_workflow.py`.
