# Toolkit architecture

How the toolkit is organised and how its parts are meant to work together.
For what has actually been verified, see [status.md](status.md).

## Two repositories

| Repository | Contains |
|---|---|
| agent-toolkit-for-android (this one) | Reusable skills, agents, the validator, usage documentation |
| A consumer Android app (separate) | Android code, the app's own `CLAUDE.md`, Gradle build, tests, application evidence |

The toolkit never contains an Android application. A consumer app either
installs this repository as a local plugin or copies the assets into its own
`.claude/` folder; see [installation.md](installation.md). The reasons for the
separation are in
[decisions/001-toolkit-and-consumer-separation.md](decisions/001-toolkit-and-consumer-separation.md).

## Layout

```text
README.md                          product overview and status
CONTRIBUTING.md                    branching, review and release rules
LICENSE, NOTICE
ruff.toml                          lint configuration, pinned Ruff version
.github/workflows/ci.yml           CI: lint, tests, validator
.github/workflows/device-runner.yml  device runner on an emulator (docs/device-runner.md)
.github/device-runner/             its config and story
.claude-plugin/
  plugin.json                      plugin manifest, points at the .claude paths
  marketplace.json                 local marketplace, lists the root plugin (source ./)
.claude/
  CLAUDE.md                        maintainer instructions for this repository
  skills/
    android-select-architecture/
      SKILL.md                     the procedure
      references/
        clean-architecture.md      variants and dependency rules
  agents/
    android-architect.md           read-only specialist
templates/
  consumer-claude-guidance.md      section to merge into an app's CLAUDE.md
  ci/                              CI drop-in templates (ci-templates.md)
scripts/
  validate_toolkit.py              structural validator
  check_claude_code.py             compares the installed Claude Code version
  aat.py                           command line: validate, doctor, inspect,
                                   runs and the workflow commands (cli.md)
  stdio_guard.py                   standard output failure handling shared by
                                   aat.py and inspect_project.py
  gitenv.py                        isolated git environment for the worker,
                                   the verifier and the review bundle
  evidencecheck.py                 evidence seal and the acceptance rules shared
                                   by the verifier gate and the review bundle
  live_smoke.py                    opt-in live smoke runner, needs --live
  devicerunner.py                  story, worker, verifier and gate on one checkout
  runtime.py                       runtime contract, stub and Claude Code
                                   runtimes, modes, budgets (orchestration.md)
  checkpoint.py                    atomic checkpoints, run store, profile cache
  clarification.py                 business questions, answers and requirement
                                   revision binding (clarification.md)
  recorder.py                      append-only structured run recording and
                                   its integrity checks (recording-and-export.md)
  exporter.py                      public-safe, redacted export of a recording
                                   (recording-and-export.md)
  orchestrator.py                  wires the control plane to the runtimes
  vibe.py                          Vibe Mode: prompt or brief to clarified
                                   requirements, a traced multi-epic plan and
                                   an orchestrated run (vibe-mode.md)
  test_*.py                        deterministic tests, one module per script
                                   and test_installation_docs.py for the docs
schemas/
  *.v1.schema.json                 JSON output schemas
  examples/                        valid and invalid example documents
docs/
  status.md                        what is verified, at which level
  installation.md                  plugin install and manual copy
  compatibility.md                 supported and tested versions
  troubleshooting.md               common problems for users
  security.md                      security boundaries
  development.md                   setup, tests and first task for contributors
  ci.md, cli.md, schemas.md        CI, command line and JSON schemas
  ci-templates.md                  CI drop-in templates for Android projects
  orchestration.md                 live orchestration: modes, invariants
  vibe-mode.md                     Vibe Mode workflow, commands and records
  recording-and-export.md          run recording and public-safe export
  reference-docs/                  reference documents REF-001 to REF-003,
                                   procedures the main session follows
                                   (reference-docs/README.md)
  validator-rules.md               validator rule IDs
  repository-boundaries.md         public, private and distributed content
  references.md                    sources read
  features/                        one page per implemented feature
  decisions/                       decision records
  verification/                    dated records of what was run, with results;
                                   smoke-test-architecture.md is a procedure
                                   that has not been run
```

`.claude/skills/` and `.claude/agents/` hold the canonical assets. Everything
a skill needs sits inside its own directory, so copying that directory is
enough.

The repository root is the plugin root. `.claude-plugin/plugin.json` points at
the `.claude/skills/` directory and lists each agent file under
`.claude/agents/`, so there is one canonical copy and no second
`skills/` or `agents/` tree to keep in sync.

## Components and contracts

| Component | Responsibility | Output |
|---|---|---|
| Main Claude session | Reads the task, coordinates changes, runs checks, assembles evidence | A scoped change and a truthful report |
| Architecture skill | Repeatable procedure: inspect a project, select boundaries, record the decision, guide scaffolding, verify | Inspection summary, decision record, changes, check results, gaps |
| Architect agent | Specialist read-only analysis of requirements and dependencies | Recommended boundaries or review findings, trade-offs, checks to run |
| Validator | Structural checks on toolkit files | Nonzero exit when a required artifact is missing or invalid |
| Consumer build and tests | Verify generated Android code | Real Gradle and runtime results |

## How the skill and the agent relate

The skill is a procedure that the main session follows. The agent is a
separate context with read-only tools (`Read`, `Glob`, `Grep`) that returns a
report.

- The agent's definition preloads the skill through the documented `skills`
  field, so it reasons from the same reference on variants and dependency
  rules. It is instructed to apply only the analysis parts.
- The skill mentions the agent as an optional second opinion. It does not
  invoke it.
- Nothing is orchestrated automatically. An agent runs only when the main
  session delegates to it, either because the user names it ("use the
  android-architect agent to review the module boundaries") or because Claude
  matches the task to the agent's description.
- The main session owns the decision, all file changes and all checks. The
  agent's report is input, not evidence that anything builds.

Typical uses:

| Situation | What to do |
|---|---|
| New project, want a structure and a scaffold | Invoke the skill |
| Want boundaries assessed before committing to a structure | Ask for the agent, then invoke the skill with its recommendation |
| Scaffold exists, want it checked against its decision record | Ask for the agent to review |

The agent's boundary is its `tools` allowlist (`Read`, `Glob`, `Grep`), not a
sandbox. The validator requires it and refuses write, shell and network tools
unless a reason is written into `AGENT_TOOL_EXCEPTIONS`. See
[verification/agent-architect-readonly.md](verification/agent-architect-readonly.md)
for what was observed and the limits.

### Planned: contract-driven specialist orchestration (v0.3.0)

**Planned for `v0.3.0`, not implemented.** Everything above describes the
toolkit as it is. The decisions for the next milestone are in
[decisions/002-contract-driven-specialist-orchestration.md](decisions/002-contract-driven-specialist-orchestration.md):

- No new agent or skill. Every one of the 47 skills gets an explicit
  `preloaded`, `conditional` or `workflow` route in one planned wiring
  catalog, `catalog/agent-wiring.v1.json`; agent `skills:` frontmatter
  becomes a validated projection of it. The capability inventory keeps asset
  identities, aliases and status; agent Markdown keeps the instructions.
- Every agent gets a standard `## Handoffs` section. A recommended downstream
  specialist is a suggestion to the coordinator, never a call.
- The `orchestrate` skill is the one interactive entry point. Interactive
  specialists stay read-only and the main session delegates at most one
  layer; headless sessions keep `Agent` and `Task` denied.
- In headless runs the execution role keeps deciding authority, while the
  canonical specialist and the selected skills decide the guidance a session
  receives. Today the runtime sends only the role's built-in instructions.
- A required security review cannot be dropped by mode, budget or reviewer
  unavailability; the work blocks or halts instead.

## Default Android architecture the skill proposes

The skill's default for an app expected to grow is five modules: an
application module for entry, navigation composition and dependency wiring;
one module per feature for Compose UI and ViewModels; a pure Kotlin domain
module; a data module; and a design-system module. Feature code depends on
domain contracts, data implements them, and the application module wires
them. The skill also describes single-module and three-module variants and
requires a recorded reason for whichever it picks. The full rules travel with
the skill in
[clean-architecture.md](../.claude/skills/android-select-architecture/references/clean-architecture.md).

This is a description of what the skill should produce in a consumer project.
No such project has been generated yet.

## Validator

`scripts/validate_toolkit.py` needs Python 3.11+ and no third-party packages.

```
python scripts/validate_toolkit.py            # validate this repository
python scripts/validate_toolkit.py --root DIR # validate another copy
```

The test suite and the other local checks, including Ruff, are in
[development.md](development.md).

Exit code 0 means no structural errors, 1 means errors were listed, 2 means
the root directory was not found.

Every finding is printed with a source tag, so a failure says whether Claude
Code itself would object or only this repository does.

`[claude]`: documented Claude Code requirements and behaviour.

| Rule | What Claude Code does when it is broken |
|---|---|
| Frontmatter opens with `---` on line 1 and is closed | The file has no metadata |
| Frontmatter is parseable YAML | Loads a skill's body with empty metadata, so `/name` still works but the description cannot be matched |
| Skill name has no control, zero-width, private-use, unassigned or direction-changing character, no non-plain blank, no leading or trailing space, no `<` or `>` | Refuses the name |
| Skill `description` plus `when_to_use` is at most 1,536 characters | Truncates it in the skill listing |
| Subagent has `name` and `description` | Both are required |
| Subagent name is at most 256 characters, does not start with `-`, does not contain `:` | Not a valid name |
| `SKILL.md` is under 500 lines | A recommendation only; reported as a warning |

`[toolkit]`: conventions of this repository. Claude Code would accept a file
that breaks these.

| Convention | Why, and what Claude Code actually does |
|---|---|
| Required files exist | The repository's agreed layout |
| A skill declares `name` and `description` | Claude Code requires neither: `name` defaults to the directory name and `description` is only recommended |
| Skill name equals its directory; agent name equals its file stem | Claude Code uses the `name` field and does not compare it with the path. Matching keeps installation paths predictable |
| Names use lowercase letters, digits and single hyphens | Claude Code allows far more |
| Only documented frontmatter fields | Claude Code ignores unknown fields silently, which hides typos |
| Body is not empty; `tools`, when present, is not empty | Not addressed by the documentation |
| A skill preloaded by an agent exists here | The documentation does not say what happens when it is missing |
| Every supporting file in a skill directory is linked from `SKILL.md` | Claude loads supporting files only when the skill points to them |
| Relative links resolve, stay in the repository and, for skill files, stay in the skill directory | A skill is installed by copying its directory alone. A finding gives the file, line, rule and a fingerprint of the link target, never the target itself |
| No author-machine paths, no references to folders outside the repository, no example-app names in reusable assets | Portability and reuse |
| No Gradle or Android manifest files | The toolkit does not bundle an app |
| No symbolic links or submodules; the validator never follows them | A link can point outside the repository, so what it reads, and what a consumer copies, would not be what was reviewed. The link target is never printed |
| YAML outside the subset the validator can read (nested mappings, flow mappings, anchors) | May be valid for Claude Code; the validator cannot tell, so it stops |
| No private-only path in the publishable file set (personal settings, `CLAUDE.local.md`, env files, keystores, keys, `planning/`, unpublished `.claude/` content) | Keeps private material out of the public repository |
| No likely secret in a publishable UTF-8 file (private key blocks, common token formats, credential field names, optionally prefixed, assigned a quoted or unquoted literal; detection is heuristic) | A path check cannot see a key pasted into a document. Findings print a fingerprint, never the value. No diagnostic prints a link target or a frontmatter value; frontmatter findings name the file, line and field |
| Files a consumer copies hold no maintainer or private file, nothing but Markdown directly in `.claude/agents/`, and nothing ignored or outside the reviewed file set | Consumers copy whole skill directories and agent files, so what is there ships. The set is derived from the copy rules in [repository-boundaries.md](repository-boundaries.md): each skill directory, `.claude/agents/` and `templates/consumer-claude-guidance.md`, counting every entry including caches and ignored files |

The boundary rules run on the publishable file set. In a git checkout that is
tracked files plus untracked files that are not ignored, and the summary line
says `file set: git`. With `--root` on a plain directory or archive (no `.git` entry), it
is every file under the root except `.git` (cache directories such as
`__pycache__` are audited), and the line
says `file set: tree`. Ignored files are not audited in git mode, so a file
such as `.env` fails only once it is tracked or force-added. In git mode the
secret scan reads both the staged copy of each file and its working copy, so
a secret that is staged but no longer on disk is still found. An unmerged
index entry, or a staged copy that git cannot read, fails the run. Git reads
run offline and ignore replacement objects, so a blob missing from a partial
clone is reported instead of fetched, and a replacement ref cannot change
what is scanned. This needs a git that supports these options
(`--no-lazy-fetch` and `--no-replace-objects`, probed once at start); a git
that rejects them, an index that cannot be listed, or a root with a `.git`
entry that git refuses to inspect (for example an ownership check) is a
validation error; the validator never falls back to tree mode there and does
not bypass git's ownership check. A `.git` entry that is a symbolic link or
junction is rejected before git runs. The validator runs one git executable,
resolved from `PATH` once and used by its resolved absolute path; a git whose
listing directory or link target is inside the audit root or the current
directory is not run. A git that does not read the root's own `.git` and
index (an inherited `GIT_DIR` or `GIT_INDEX_FILE`) is a validation error. A root with a `.git`
entry and no git on `PATH` is a validation error too. Tree mode is used only
when git is missing or unusable and the root has no `.git` entry, or the root
is not the top of a work tree (a standalone directory or an archive).

A secret finding can be accepted with one exact entry in the in-code
allowlist, `BOUNDARY_ALLOWLIST` in `scripts/validate_toolkit.py`, with a
nonblank string reason. Only secret-* rules can be allowlisted, and an entry
suppresses one match. An entry with no valid reason, for another rule, or that
no longer matches a finding, fails. See [repository-boundaries.md](repository-boundaries.md) for the
procedure and [verification/repository-boundaries.md](verification/repository-boundaries.md)
for what was run.

The frontmatter field lists and the rules above were taken from the complete
skills and subagents pages. See [references.md](references.md).

It cannot check:

- whether Claude Code discovers, loads or correctly follows a skill or agent;
- whether the instructions are good or produce correct Android code;
- whether any Android project builds or runs;
- YAML in general. It parses only simple keys, quoted or plain values, block
  scalars and lists. Nested mappings, such as a `hooks` block, are reported as
  unsupported rather than validated;
- confidential prose, such as names of organisations or people;
- secret formats the scan does not know, git history, and files outside the
  repository.

Claude Code ships its own check, `claude plugin validate <dir>`. On version
2.1.316 it reported "Validation passed" for this repository's `.claude`
folders, but it also passed a deliberately broken copy (unclosed YAML list,
misspelt field, agent with no `name`), so its result is not used as evidence
here. See [verification/bootstrap.md](verification/bootstrap.md). Later
`claude plugin validate . --strict` results on Claude Code 2.1.332 are
recorded beside the toolkit validator's, not in place of it, in
[verification/plugin-manifest.md](verification/plugin-manifest.md).

## Not included yet

Installer, hooks, build or device scripts, a remote marketplace, and any
capability beyond architecture selection. They will be added when their
behaviour is defined and there is a consumer project to test them against.
Plugin packaging for a local install exists; see
[installation.md](installation.md).
