# Release plan, rollout and production watch

`scripts/release.py` checks a release plan, moves a rollout one stage at a time
and compares a release with an earlier cohort. It builds, signs and uploads
nothing and contacts no store. It uses only the standard library.

## Release plan

`check_release_plan(plan, previous_version_code, required_checks)` returns the
problems that stop a plan:

- The version code is an integer above the previous one, and a version name and
  changelog are present.
- The artifact has a SHA-256 digest. Every required check passed and is bound to
  the plan's revision and to that artifact digest, so a check of another build
  does not count.
- Promotion starts with internal testing, stages are unique and in order
  (internal, closed, staged, full), and every stage uses the same artifact
  digest: the artifact is built once and promoted unchanged.
- Signing names a signing service. A plan that contains a password, key or
  keystore field, a private key header or a long secret-looking value is
  refused, and the message names the path, never the value. Digests and
  revisions are not mistaken for secrets.
- The migration impact is `none`, `additive` or `destructive`; a destructive one
  needs a recorded approval.
- The watch has an owner, an observation window in hours, a minimum session
  count and stop conditions.

## Production watch

`compare_cohorts` compares a release cohort with a comparable earlier cohort on
crash-free sessions, ANR rate and median startup. With fewer sessions than the
minimum in either cohort the result is `pending`, never `ok`. `respond` turns a
report into actions: continue, keep observing, or on a regression pause
expansion (or ask the owner to, without authority), disable a feature flag when
one exists, collect a sanitized reproduction and create a hotfix. It notes that
halting distribution does not remove installed versions and that the forward fix
must work with migrated data.

## Rollout

`Rollout` moves one stage at a time and only on an `ok` report. A regression
pauses it. Resuming needs a different artifact digest: a forward fix, not the
paused build. `rehearse(plan, reports)` drives a rollout with one report per
stage and returns the log, which is how a seeded regression drill is run.

## Release readiness

`evaluate_release_readiness(results)` takes the results of the automated
gates (`validator`, `boundaries`, `security-audit`, `reliability-drills`,
`evaluation`, `marketplace-distribution`, `docs-links`), each `pass`, `fail` or
`not-run`, and returns:

- `automatedReady`: every automated gate passed. A missing gate or an unknown
  status counts as not run.
- `manualGates`, always `pending-human`: physical-device verification,
  branch protection on the target release branches, signing of tags and
  artifacts, and owner approval.
- `releaseReady`: always false, because the manual gates are pending.
- `autoPublish` false, `publishBlocked` true and `stoppedBefore`, the
  publication steps that are never performed: tag push, release creation,
  package, store and marketplace upload. `refuse_publication` raises for
  every one of them.

`check_markdown_links(root)` supplies the `docs-links` gate. It reads
`README.md`, `CONTRIBUTING.md` and `docs/**/*.md` and reports each relative
link, with its file and line, whose target does not exist or is outside the
repository. Fenced code blocks, code spans, external links and in-page
anchors are skipped, and the fragment of a link is not checked. A source
file whose real path is outside the repository, through a symbolic link, is
reported and not read. A `docs` directory that is a symbolic link, or a
symbolic link to a directory inside `docs`, is reported and never listed. A
target that cannot be resolved, such as a link loop or a path with a NUL
byte, is reported as a broken link. It reads files only.

`aat release-readiness` runs the gates and prints this report
([cli.md](cli.md#release-readiness)). Its `marketplace-distribution` gate
comes from `check_distribution`, which checks the plugin and marketplace
manifests and rehearses an offline install from a local archive in a
temporary directory; see
[installation.md](installation.md#marketplace-distribution-verification).
A person completes the manual gates and
publishes.

## Status

The plan check, watch and rollout have fixture tests only
(`scripts/test_release.py`). The drill uses made-up cohort numbers. No
artifact was built or signed, no store or telemetry source was contacted, and
the default thresholds have not been compared with a real app's history.
There is no command line entry for them. The readiness report of this
repository is recorded in
[verification/release-readiness-report.md](verification/release-readiness-report.md).
