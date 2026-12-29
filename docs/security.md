# Security boundaries

What the toolkit does and does not protect against. Each point links to the
page or record that states it. This page adds no new guarantees.

- How to report a vulnerability, response times, supported versions and
  non-goals: [SECURITY.md](../SECURITY.md).
- Assets, trust boundaries and the controls for SEC-01 to SEC-16:
  [security/threat-model.md](security/threat-model.md).

An independent external security audit of the toolkit has not been
completed. Everything below is the maintainer's own design, tests and
automated scans.

## Toolkit policy versus host and OS sandbox

The toolkit enforces some checks itself, deterministically, in its scripts
and CI. Everything else, including what a Claude Code session may actually do
on your machine, is decided by Claude Code and your operating system. Markdown
instructions in agents, skills and commands, and
[catalog/permission-manifest.v1.json](../catalog/permission-manifest.v1.json),
are auditable declarations of intent. They are not an OS sandbox and cannot
stop a process from doing something the host allows.

| Control | Enforced by | What it guarantees | What it does not |
|---|---|---|---|
| Structural validator (`scripts/validate_toolkit.py`) | Toolkit, deterministic | Frontmatter, tool allowlists, local links, private paths and secret-like text in the publishable file set | Instruction quality, runtime behaviour |
| Permission manifest and SBOM drift checks (`aat security-audit`) | Toolkit, deterministic | Every component's digest and declared permissions match the committed files; the runtime is the standard library only | That a session respects the declared tools |
| Secret scanning and redaction (`scripts/redaction.py`, audit, gitleaks) | Toolkit and CI, heuristic | Known secret formats are refused or redacted before a record is written; in the run store (`scripts/runstore.py`), a known-format secret in a story title or acceptance criterion is replaced by `[redacted:<kind>]` before it reaches SQLite | Unknown formats, prose, git history outside the scanned range |
| Gradle task allowlist (`scripts/verifier.py`) | Toolkit, deterministic | `aat verify` runs one allowed Gradle task with a fixed argument array | What the project's own build scripts do once Gradle runs |
| Sealed evidence gates (`aat gate`, `scripts/evidencecheck.py`) | Toolkit, deterministic | Only sealed evidence for the expected revision is accepted | That the evidence came from a trustworthy machine |
| Schema validation (`schemas/`) | Toolkit, deterministic | JSON output and inputs have the documented shape | That the values are true |
| Budget and worktree boundaries (`scripts/orchestrator.py`, `scripts/runtime.py`) | Toolkit, deterministic | Budgets are dispatch limits: once a call, time, cost or token budget is spent, no further task is dispatched. Tasks already running in parallel were dispatched against the remaining budget, and token usage is charged after each response, so a run can end above a budget. Each task works in its own git worktree and only allowed paths are integrated | Filesystem isolation: a worktree is a directory, not a jail |
| Mandatory security review gate (`scripts/runtime.py`, `scripts/orchestrator.py`, `scripts/checkpoint.py`) | Toolkit, deterministic | A task that declares `requiredReviews: ["security-reviewer"]` is integrated only with an approving verdict from an independent read-only session given the canonical `android-security-reviewer` guidance, bound to the exact patch digest and revision; no mode, budget, unavailable reviewer or restart removes the requirement; a run that cannot afford it halts or blocks | That the reviewing model finds every defect; a review nobody declared is still optional |
| Specialist and skill guidance (`scripts/registry.py`, `scripts/orchestrator.py`) | Toolkit, deterministic | Guidance comes only from the toolkit's own catalog, is bound by SHA-256 and grants no tool: the execution role's tools, write rules and denied `Agent` and `Task` tools are unchanged; a declared capability that cannot be supplied blocks the run | How a model weighs the guidance; that is not measured |
| Tool permission prompts and enforcement | Claude Code (host) | Which tools a session may use, and when you are asked | Anything once you approve it or bypass prompts |
| Filesystem sandbox | Operating system or container | Which files a process can read or write | Not provided by the toolkit |
| Process isolation | Operating system or container | Separation between processes and users | Not provided by the toolkit |
| Network egress controls | Host firewall, proxy or container | Which hosts a process can reach | Not provided by the toolkit; the scripts simply import no network module |
| Credential isolation | Operating system, keychain, CI secret store | Which credentials a process can read | Not provided by the toolkit; keep credentials out of the project tree |

## Permission guidance for adopters

- Run Claude Code in its default permission mode, or a stricter one, and
  approve write and shell actions one by one. Grant allow rules for specific
  read-only commands only.
- Do not use the bypass-permissions mode
  (`--dangerously-skip-permissions`) in production repositories, on machines
  that hold signing keys or credentials, or in CI. If you must use it for an
  experiment, do so in a disposable container or virtual machine with no
  credentials and restricted network access.
- The toolkit's agents declare only `Read`, `Glob` and `Grep`, and its
  plugin commands run read-only `aat` subcommands. Skills run in your main
  session with that session's permissions, so review what they propose.
- Keep keystores, `local.properties`, `.env` files and tokens outside the
  repository or in ignored files; the toolkit refuses to read the common ones,
  but that refusal is a convention of its scripts, not an OS control.
- Prefer the local plugin install over a manual copy for daily work, so the
  installed revision is recorded; see [installation.md](installation.md).

## Permission manifest, SBOM and `aat security-audit`

[catalog/permission-manifest.v1.json](../catalog/permission-manifest.v1.json)
lists every core and pack agent, skill, plugin command and script with its
SHA-256 digest, declared tools, whether it writes, starts processes or reaches
the network, and the written justification for anything that is not
read-only. [catalog/sbom.cdx.json](../catalog/sbom.cdx.json) is a CycloneDX
1.5 SBOM of the same components, with the license and the statement that the
Python runtime dependencies are the standard library only. Both are generated
deterministically by `scripts/security_audit.py`.

`python scripts/aat.py security-audit --root .` fails when either file differs
from the repository, when a component leaves the read-only default without a
justification, when a repository file holds secret-like text, when a script
could reach the network or CI could read a secret, when a read-only component
is allowed a restricted action, or when this page, `SECURITY.md` or the threat
model is missing. `--write-manifests` regenerates the two files first. CI runs
the audit; see [ci.md](ci.md) and [cli.md](cli.md#security-audit).

Checkpoint state, records and event lines are redacted before they are
written, and checkpoints are sealed with a digest. A summary artifact is
redacted and written only when a scan finds no secret-like text left; a patch
artifact is the project's own diff and is stored as it is, so
`RunStore.audit_clean` is the check for it. Resume and approval load a run
with recovery: a damaged checkpoint is quarantined and the previous sealed one
is used. `aat reliability-drills` shows that damaged, tampered and interrupted
state is refused rather than accepted. See
[verification/release-readiness-report.md](verification/release-readiness-report.md).

## The architect agent is read-only by allowlist, not by isolation

The `android-architect` agent's `tools` field allows only `Read`, `Glob` and
`Grep`. The toolkit validator refuses write, shell and network tools for it
unless a reason is written into `AGENT_TOOL_EXCEPTIONS`. In the recorded runs
no application file changed. The allowlist is the boundary; it is not an
isolation layer, and it does not control what the main Claude session does.
See
[architecture.md](architecture.md) and
[verification/agent-architect-readonly.md](verification/agent-architect-readonly.md).

The skill runs in your main Claude Code session, with the permissions that
session has. Review the changes it proposes.

## What the validator enforces, and what it cannot

`scripts/validate_toolkit.py` checks the publishable file set for private-only
paths (personal settings, `CLAUDE.local.md`, env files, keystores, keys),
likely secrets (heuristic patterns), author-machine paths, symbolic links,
submodules and relative links that leave the repository, and it checks that
the files a consumer copies hold nothing else. Findings print a fingerprint,
never the secret value or link target.

A fingerprint is the first 12 hex characters of PBKDF2-HMAC-SHA256 over the
value, with 100,000 iterations and a fixed, public salt
(`scripts/redaction.py`). The fixed salt keeps fingerprints deterministic, so
the same value gives the same fingerprint in every run and allowlist entries
stay stable. The iterations make each guess slower than a plain SHA-256
digest. That is all it provides. Because the salt is public and the same for
everyone, anyone holding a fingerprint can test candidate values offline, and
a short, low-entropy or guessable secret, or one whose format narrows the
search, can still be recovered by a targeted offline search. A fingerprint is
not encryption and not a substitute for revoking a leaked secret. Treat
published fingerprints of real findings as sensitive.

It cannot detect confidential prose, secret formats it does not know, secrets
in git history or files outside the repository, and it says nothing about
whether Claude Code follows the instructions. See the list under "It cannot
check" in [architecture.md](architecture.md) and the rules in
[validator-rules.md](validator-rules.md).

## Continuous integration

Every workflow under `.github/workflows/` pins each action to a full commit
SHA, does not keep the checkout token, references no `secrets.` value and
restricts its top-level token to `contents: read` (only `scorecard.yml` may
use `read-all`, and only when each of its jobs declares its own
permissions). `aat security-audit` fails if a workflow breaks one of these
rules; it does not check whether a workflow starts a Claude Code session. See
[ci.md](ci.md).

- `ci.yml` and `device-runner.yml` have `contents: read` permission and use
  no secrets, including on pull requests from forks.
- `codeql.yml` runs CodeQL analysis of the Python scripts. Its job adds
  `security-events: write` to upload results to code scanning.
- `security-scans.yml` runs Bandit on `scripts/` (test files excluded,
  medium or higher severity and confidence fail), a gitleaks scan of the git
  history (merge commits included, with `--log-opts="-m ..."`) and of the
  final checked-out tree (`gitleaks dir`) with the allowlist in
  `.gitleaks.toml`, the validator and `aat security-audit`. The allowlist
  path pattern, `^scripts/test_[a-z0-9_]+\.py$`, is anchored to the
  repository root, so it matches the root-relative paths of `gitleaks git`
  and of `gitleaks dir .` run from the checkout root, and never a nested
  `scripts/` directory such as `examples/scripts/`. A directory scan given an
  absolute path reports absolute paths, which the allowlist does not match,
  so it reports the made-up fixture values too; the workflow scans `.` from
  the checkout root. The value patterns are checked against the detected
  secret (`regexTarget = "secret"`). Gitleaks is the pinned release binary, checked
  against its SHA-256 digest; no token or repository secret is used.
- `scorecard.yml` runs OpenSSF Scorecard with `read-all` at the top level and
  `security-events: write` and `id-token: write` for its job, publishes the
  results and uploads them to code scanning. Its `push` trigger runs on
  `main` only; it also runs on `branch_protection_rule`, weekly on a schedule
  and on demand. Pushes to `beta` and `develop` do not run Scorecard.
- `.github/dependabot.yml` proposes weekly updates of the pinned actions.
- `.github/CODEOWNERS` names the owner of `.github/`, `scripts/`,
  `catalog/` and the security pages.

## Release verification and provenance

The toolkit has no build step: a release is a git revision of this
repository. Before adopting a revision:

- **Revision.** Record the full commit SHA you install, not only a branch
  name. `git -C <toolkit-path> rev-parse HEAD` prints it.
- **Signed tags.** No revision has been tagged or released yet; see
  [status.md](status.md). When a release is tagged, check the tag with
  `git tag -v <tag>` and the commit with `git verify-commit <sha>`. Tags and
  commits are not signed by automation; signing is a manual release gate,
  and an unsigned tag carries no provenance claim.
- **Checksums.** A release archive that comes with a `sha256sum`-compatible
  checksums file can be verified with `sha256sum -c <checksums-file>` (or
  `shasum -a 256 -c` on macOS) before unpacking. `aat export-run` does not
  write such a file: it writes `export-manifest.json`, whose `files` list
  records each bundle file's `name` and `sha256`. Compare those digests with
  the files in the export directory, for example:

  ```
  python3 -c "import hashlib, json, pathlib, sys; d = pathlib.Path(sys.argv[1]); m = json.loads((d / 'export-manifest.json').read_text()); bad = [f['name'] for f in m['files'] if hashlib.sha256((d / f['name']).read_bytes()).hexdigest() != f['sha256']]; print(bad or 'ok'); sys.exit(1 if bad else 0)" <export-dir>
  ```

  `exporter.verify_export` runs the same comparison and more; see
  [recording-and-export.md](recording-and-export.md).
- **SBOM.** [catalog/sbom.cdx.json](../catalog/sbom.cdx.json) lists every
  component with its SHA-256 digest and license, and states that the runtime
  dependencies are the Python standard library only. Running
  `python scripts/aat.py security-audit --root .` in your clone recomputes the
  digests and fails if any file differs from the SBOM or the permission
  manifest.
- **Integrity is not provenance.** The SHA-256 digests in the SBOM and the
  permission manifest, and the `export-manifest.json` digests, are integrity
  checks: they show that the files you have match the digests listed next to
  them. They do not show who produced the files. Anyone who can change the
  files can regenerate the digests, so a matching digest is not authenticated
  provenance. Only a digest obtained from a source you already trust, or a
  verified signature, ties a revision to its author.
- **Build provenance.** No cryptographic signature of releases or manifests,
  no SLSA provenance and no GitHub artifact attestation is produced yet. The
  pinned workflows and Scorecard results are the available supply-chain
  signals.
- **Single maintainer.** The repository has one maintainer. CODEOWNERS
  requests a review, but branch protection cannot require an independent
  second reviewer, and an owner can bypass protection. Treat a revision as
  reviewed by its author only, and run your own checks.

## Live smoke runner

`scripts/live_smoke.py` starts no `claude` process without `--live` and
refuses to run when the `CI` environment variable is set. It has no
permission bypass option and passes no extra argument to `claude`. The
evidence a live run writes is redacted and stays private; a public record
may hold a summary and the sha256 of each file, not the files. See [ci.md](ci.md) and
[repository-boundaries.md](repository-boundaries.md).

## Installation

- The manual copy and removal blocks refuse a `.claude`, `.claude/skills` or
  `.claude/agents` that is a symbolic link, junction or other reparse point,
  because writing through one could change files outside your app. See
  [installation.md](installation.md), "Before you copy".
- A local plugin install records the marketplace and plugin in
  `.claude/settings.local.json` in your app. That file is personal and is not
  committed.
- After removal, Claude Code keeps an orphaned copy of the plugin in its
  plugin cache until it cleans it up. Delete it by hand if you need it gone.
  See [installation.md](installation.md).
- A plugin install from a working copy also copies untracked and ignored
  files into the cache. Install from a clean clone. See
  [verification/plugin-distribution.md](verification/plugin-distribution.md).

## Private material and credentials

Planning, personal settings, session transcripts and credentials never enter
this repository; see [repository-boundaries.md](repository-boundaries.md). If
a credential is ever committed, treat it as compromised: revoke and rotate it
first. Removing it from history is not a remedy, and this repository does not
rewrite history.

## Enterprise and adopter evaluation guide

A team deciding whether to adopt the toolkit can check the following on a
clone, without network access and without running Claude Code:

1. **Permissions.** Read
   [catalog/permission-manifest.v1.json](../catalog/permission-manifest.v1.json):
   each agent, skill, command and script with its declared tools and whether
   it writes, starts processes or reaches the network, plus the written
   justification for anything that is not read-only.
2. **Supply chain.** Read [catalog/sbom.cdx.json](../catalog/sbom.cdx.json)
   and confirm there is no third-party runtime dependency.
3. **Workflows.** Read `.github/workflows/`: every action is pinned to a
   commit, tokens are read-only except where the table above says otherwise,
   and no workflow starts a model session.
4. **Local verification.** With Python 3.11 or newer, from the clone's root:

   ```
   python scripts/validate_toolkit.py
   python scripts/aat.py security-audit --root . --format text
   ```

   The full test suite is listed in [development.md](development.md); each
   command must exit 0.
5. **Threat model.** Compare [security/threat-model.md](security/threat-model.md)
   with your own risks, and the boundary table above with your host controls.
6. **Status.** Read [status.md](status.md) for what has been exercised in
   Claude and what has been verified on Android. Physical-device release
   checks and on-device AI and specialist hardware checks remain open.

Not done: an independent external security audit, penetration testing and a
formal compliance assessment. Plan your own review accordingly.
