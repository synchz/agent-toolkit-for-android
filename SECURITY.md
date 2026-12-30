# Security policy

Agent Toolkit for Android is a set of Claude Code skills, agents, plugin
commands and standard-library Python scripts. It ships no Android
application, no server and no network service. This page says how to report
a vulnerability and what the toolkit does and does not promise. The threat
model is in [docs/security/threat-model.md](docs/security/threat-model.md)
and the current boundaries are in [docs/security.md](docs/security.md).

## Reporting a vulnerability

Report privately. Use GitHub private vulnerability reporting for this
repository: the Security tab, then "Report a vulnerability". If that option is
not shown, open a public issue that asks the maintainers for a private
contact, and do not describe the vulnerability in it.

Include:

- the affected file, skill, agent, command or script and the toolkit version
  (`python scripts/aat.py --version`);
- the steps to reproduce, with a minimal fixture where possible;
- what an attacker gains, for example a write outside the allowed paths, a
  secret written to a checkpoint or a permission that is wider than the
  permission manifest records.

Never include a real credential, signing key, private design file or session
transcript in a report. If one was exposed, revoke and rotate it first.

## Response times

These are targets, not guarantees; the project is maintained by a small team.

| Step | Target |
|---|---|
| Acknowledge the report | 5 business days |
| First assessment and severity | 10 business days |
| Fix or mitigation for a high or critical issue | 30 days after the assessment |
| Fix for a medium or low issue | the next planned release |

The reporter is told when each step is done and when the fix is public.

## Supported versions

The toolkit version `0.2.0` is the feature-frozen stable release; whether it
is published is shown by the `v0.2.0` tag and its GitHub Release, not by
this file. Security fixes are made on `beta` and reach `develop` and `main` through the normal flow in
[CONTRIBUTING.md](CONTRIBUTING.md). Only the latest commit of `main` and of
`beta` is supported; older commits and tags receive no fixes.

## Coordinated disclosure

Details stay private until a fix is merged to `main` or 90 days have passed
since the acknowledgement, whichever comes first. The date can move by
agreement with the reporter. The fix is credited to the reporter unless they
ask otherwise. History is never rewritten to hide a disclosed problem; a
leaked credential is treated as compromised and rotated.

## Read-only defaults

Every agent, skill and plugin command is read-only unless a written
justification says otherwise (N01). Agents declare only `Read`, `Glob` and
`Grep`; skills declare `allowed-tools: Read Glob Grep`; each plugin command
may run exactly one read-only `aat` subcommand. Scripts that write files,
start processes or could reach the network must have a justification in
`scripts/security_audit.py`. The committed permission manifest,
`catalog/permission-manifest.v1.json`, records every component, its digest
and its permissions, and `python scripts/aat.py security-audit --root .`
fails when the repository and the manifest differ.

## Local-first privacy

Everything runs on the developer's machine (N02). The scripts import no
network module and send no telemetry; the audit fails if one does without a
justification. Checkpoints, run records and artifacts are written only under
a store outside the project, records pass through secret redaction before
they are written, and `RunStore.audit_clean` scans a run directory for
secret-like text. Design files and screenshots are read locally and are never
uploaded by the toolkit. Live Claude Code runs happen only behind an explicit
`--live` flag and never in CI.

## Provenance and SBOM

The toolkit has no third-party runtime dependency: every script uses only the
Python standard library, version 3.11 or newer (N09). A CycloneDX 1.5 SBOM,
`catalog/sbom.cdx.json`, lists every component with its SHA-256 digest and
license (Apache-2.0, see [LICENSE](LICENSE) and [NOTICE](NOTICE)). It is
generated deterministically by `python scripts/aat.py security-audit --root .
--write-manifests` and checked in CI. CI actions are pinned to full commit
SHAs, and CodeQL, Bandit, gitleaks and OpenSSF Scorecard run in CI
(Scorecard's push trigger runs on `main` only). The SBOM digests are an
integrity check, not authenticated provenance: no release, manifest or
artifact carries a cryptographic signature or SLSA provenance yet. Release
tags and artifacts are not signed by automation; signing is a manual release
gate. How to verify a revision, its checksums and the SBOM is described in
[docs/security.md](docs/security.md). An independent external security audit
has not been completed.

## Non-goals

- The toolkit does not sandbox Claude Code. Tool allowlists are the boundary
  it controls; the main session keeps its own permissions.
- It does not detect every secret format. The scans are heuristics.
- It does not secure the Android app a consumer builds; the security skills
  and agents give advice that a person must review.
- It does not publish releases, push tags or upload packages. Release
  readiness stops before every publication step.
- It does not protect against a compromised developer machine, a malicious
  Claude Code installation or a malicious pack copied in by hand.
