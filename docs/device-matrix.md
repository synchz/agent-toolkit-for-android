# Device matrix, privacy and performance checks

`scripts/devicematrix.py` is a gate that does not pass on missing proof. It
uses only the standard library, reads no file and needs no device. It judges
evidence that other checks have collected.

## Matrix

A row has an `id`, a requirement and optional `apiLevels`. The requirements are
`mandatory-hardware`, `mandatory` and `optional`. `evaluate(matrix, evidence,
revision)` judges every row:

- A row passes when each required API level (or the row as a whole, when none
  are listed) has passed evidence of an acceptable kind taken at the tested
  revision. A mandatory hardware row accepts only `real-device` evidence; an
  emulator cannot stand in for it.
- A row fails when acceptable evidence at the revision failed, even next to a
  pass.
- Otherwise a mandatory row is `blocked` and an optional row is `pending`.
  Skipped, blocked and unavailable evidence never counts. Evidence for another
  revision never counts, and the reason says it exists.
- The matrix passes only when every mandatory row passed. A failure outranks a
  block. With no evidence the result is `blocked`. A matrix with no mandatory
  row is also `blocked`, and `overallReason` says why.

## Privacy

`scan_manifest` reports dangerous permissions that are not justified,
cleartext traffic, a debuggable build, backup enabled, a component with an
intent filter and no `exported` value, and an exported component with no
permission (a launcher entry is allowed). `scan_text` finds emails, bearer
tokens, key or password assignments, long secrets and phone numbers in a log or
report, and returns the kind and line, never the matched text.
`check_redactor` runs an app's redaction function over sample secrets and lists
the kinds that remain.

## Performance and accessibility

`compare_perf` compares medians and returns `pending` below a sample minimum
(default 10), `failed` when the median is worse than the allowed percentage,
and `passed` otherwise; one outlier does not decide. `manual_checks_required`
lists the accessibility checks (screen reader, large text, right to left,
contrast) that no automatic evidence covers, so they are disclosed, not assumed.

## Status

Fixture tests only (`scripts/test_devicematrix.py`). No device, emulator or app
supplied evidence, so no hardware proof exists yet and no real matrix result is
recorded. `aat device-matrix` ([cli.md](cli.md)) judges a matrix file.
