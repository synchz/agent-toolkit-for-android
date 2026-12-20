# Repository boundaries

What belongs in this public repository, what stays private, and what a
consumer copies. This page is written for contributors and is meant to be
usable on its own.

## Three kinds of repository

| Repository | Visibility | Contains |
|---|---|---|
| agent-toolkit-for-android (this one) | Public | Product-facing skills, agents and templates, the validator and its tests, public documentation and verification records |
| A maintainer's private development workspace | Private, one per maintainer | Planning, roadmaps, internal prompts and agent workflows, personal hooks and settings, session transcripts, working notes |
| Consumer Android apps, including the demonstration app | Separate, each with its own owner | Android code, the app's own `CLAUDE.md`, Gradle build, tests and application evidence |

The toolkit never depends on the other two. It does not link to them, read
from them or need access to them. Why the toolkit and the consumer apps are
separate is recorded in
[decisions/001-toolkit-and-consumer-separation.md](decisions/001-toolkit-and-consumer-separation.md).

## Allowed public assets

- Skills under `.claude/skills/<name>/` and agents under
  `.claude/agents/<name>.md` that a consumer installs.
- Text under `templates/` that a consumer merges into their own files.
- Plugin commands under `commands/<name>.md`, listed as `commands` in the
  plugin manifest. They run read-only `aat` subcommands from
  `${CLAUDE_PLUGIN_ROOT}`, so they work only through a plugin install and are
  not part of a manual copy. They live at the repository root rather than in
  `.claude/commands/`, where Claude Code would also load them as project
  commands for maintainers of this repository and they could shadow built-in
  commands such as `/help` and `/doctor`.
- The capability catalog, discovery routing metadata and discovery benchmark
  under `catalog/`.
- Optional packs under `packs/<pack-id>/`: a `pack.json` manifest and the
  pack's own agents and skills. They are public but outside the plugin's
  `skills` and `agents` paths, so the core install never loads them; a
  consumer gets one only by running `aat packs enable`, which copies that
  pack's files into the consumer's `.claude/`. They follow the same rules as
  the core assets (no private file, no secret, portable text).
- The validator and its tests under `scripts/`.
- The opt-in live smoke runner `scripts/live_smoke.py` and its deterministic
  tests. The runner is public so that its classification and redaction are
  tested with a stub `claude`; a live run needs `--live`, is made by a
  maintainer and never runs in CI. Because the plugin root is this
  repository, the runner is also present in a consumer's plugin cache, as the
  other scripts are.
- The JSON output schemas and their examples under `schemas/`.
- Public documentation under `docs/`, including decisions and verification
  records.
- Repository files: `README.md`, `CONTRIBUTING.md`, `.claude/CLAUDE.md`
  (maintainer instructions for this repository),
  `.claude-plugin/plugin.json`, `.claude-plugin/marketplace.json`,
  `LICENSE`, `NOTICE`, `.gitignore`, `.gitattributes`, `ruff.toml`, and
  the CI workflow under `.github/workflows/`. `ruff.toml` configures a
  developer and CI lint tool; `scripts/*.py` never import Ruff.
- Product-facing hooks or settings, once a capability needs one. None exist
  today. Adding the first one is a deliberate change to this page and to the
  validator, not something to slip in with other work.

## Private-only categories

These never enter this repository, in any branch or commit:

- planning documents, roadmaps and task lists;
- internal prompts and agent workflows used to develop the toolkit;
- personal or development hooks;
- personal Claude Code settings (`.claude/settings.local.json`,
  `.claude/settings.json` used for local work) and `CLAUDE.local.md`;
- session transcripts and exported conversations, including the evidence a
  live smoke run writes to its `--evidence-dir` (redacted per-session event
  files and `report.json`); a public verification record may hold a summary
  and the sha256 of each file, not the files;
- unpublished notes, and anything that names an employer, a client or a
  person who has not agreed to be named;
- credentials of any kind: keys, tokens, passwords, keystores, signing
  configuration, `.env` files and `local.properties`.

Public files may say that a private workspace exists. They do not name it,
link to it or describe its contents.

## Distribution inclusion rules

What a consumer copies depends on the install path. For a plugin install,
Claude Code copies the plugin root into its cache; the audit of what lands
there is recorded in
[verification/plugin-distribution.md](verification/plugin-distribution.md).
Observed: from a fresh clone the cache held exactly the tracked files; from a
working copy it also held ignored `.pyc` files. Discovery only, no
invocation.

For manual copy, a consumer copies exactly:

| Asset | How it is copied |
|---|---|
| One skill directory, `.claude/skills/<name>/` | Whole, including its `references/` folder |
| One agent file, `.claude/agents/<name>.md` | As a single file |
| `templates/consumer-claude-guidance.md` | Merged into the app's own `CLAUDE.md`, never copied over it |

Nothing else is copied: not this repository's `.claude/CLAUDE.md`, `docs/`,
`scripts/`, `.gitignore` or any other file under `templates/`. Everything a
skill needs therefore has to live inside its own directory.

The validator derives the distributable set from exactly this table. Every
entry under a skill directory or `.claude/agents/` counts, including caches
such as `__pycache__` and files that git ignores, because a copy of the
directory takes them too. Any such file that is not in the publishable file
set fails the check. The step-by-step procedure is in
[installation.md](installation.md).

## Standalone public development

A contributor needs only a clone of this repository and Python 3.11 or newer.
Setup and the test commands are in [development.md](development.md).

Ruff is not required to run the suite or the validator. No private
repository, account, token, environment variable or network access is
needed, and no third-party package is installed to run them. Validating a git
checkout needs git 2.45 or newer, because the validator passes
`--no-lazy-fetch` to its git reads. An exported archive or plain directory
needs no git; the structural checks also work on an unpacked archive.

Runtime checks in a Claude Code session are described in
[verification/smoke-test-architecture.md](verification/smoke-test-architecture.md)
and need more than the structural checks:

- a signed-in Claude Code installation;
- a git checkout of the toolkit, because the procedure records a baseline with
  git, so an unpacked archive cannot run it;
- a fresh Claude Code session started from the toolkit root;
- an empty scratch directory outside the toolkit.

The opt-in live smoke runner, `scripts/live_smoke.py`, is a second runtime
check. It also needs a signed-in Claude Code and `--live`; see
[development.md](development.md).

## Sensitive files

If a credential is ever committed, even briefly or on a branch that was never
pushed, treat it as compromised: revoke and rotate it first. Removing it from
history is not a remedy, and this repository does not rewrite history.
