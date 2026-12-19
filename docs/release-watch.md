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

## Status

Fixture tests only (`scripts/test_release.py`). The drill uses made-up cohort
numbers. No artifact was built or signed, no store or telemetry source was
contacted, and the default thresholds have not been compared with a real app's
history. There is no command line entry.
