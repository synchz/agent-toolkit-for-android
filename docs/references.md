# Sources and attribution

## Claude Code documentation

Skills and Subagents consulted on 12 November 2026 against Claude Code
2.1.316, and re-read on 1 December 2026 against Claude Code 2.1.332. The
plugin, CLI, headless and settings pages were read on 1 December 2026
against 2.1.332 for the compatibility assessment. None of these pages
publishes a revision marker, so a read is identified by date and installed
CLI version.

| Page | Used for |
|---|---|
| [Skills](https://code.claude.com/docs/en/skills) | Project skill location `.claude/skills/<name>/SKILL.md`; frontmatter fields; supporting files referenced by relative links; the listing limit for descriptions; when a reload is needed |
| [Subagents](https://code.claude.com/docs/en/sub-agents) | Project agent location `.claude/agents/`; required `name` and `description`; `tools` and `skills` fields; how agents are invoked; when a restart is needed |
| [Plugins](https://code.claude.com/docs/en/plugins) | What a plugin is and how to try one with `--plugin-dir` |
| [Plugins reference](https://code.claude.com/docs/en/plugins-reference) | Manifest location and keys; `skills` and `agents` path rules; namespacing; which agent fields plugins ignore; caching |
| [Plugin marketplaces](https://code.claude.com/docs/en/plugin-marketplaces) | Catalogue file format and local-path marketplaces |
| [CLI reference](https://code.claude.com/docs/en/cli-reference) | `--plugin-dir`, `--bare`, `claude plugin` subcommands and `claude plugin validate` exit codes |
| [Headless mode](https://code.claude.com/docs/en/headless) | Non-interactive `-p` runs |
| [Settings](https://code.claude.com/docs/en/settings) | Plugin and marketplace settings. The exact JSON shapes were not read |
| [Project instructions](https://code.claude.com/docs/en/memory) | Role of `CLAUDE.md`. Not re-read for this work |
| [Quickstart](https://code.claude.com/docs/en/quickstart) | Installation pointer for users. Not re-read for this work |

Coverage of the first read: both pages were read to the end, in two passes each. The first pass
(about the first 100,000 characters) contained the frontmatter reference
tables and was read through an automated fetch that summarises content, so
field names and limits there were not seen verbatim. The second pass (the
remainder: sharing, examples and troubleshooting) was read as page text and
added no frontmatter fields. Re-check the pages before adding a field.

On 1 December 2026 the frontmatter reference tables on both pages were read
again. The skill table lists 20 fields and the subagent table lists 19. Both
lists match `SKILL_FIELDS` and `AGENT_FIELDS` in `scripts/validate_toolkit.py`
exactly, so no field was added or removed. The required fields are unchanged:
none for skills, `name` and `description` for subagents.

What the documentation requires, as used by the validator:

| Asset | Required by Claude Code | Not required by Claude Code |
|---|---|---|
| Skill | Frontmatter opens with `---` on the first line. Name must not contain control, zero-width, private-use, unassigned or direction-changing characters, non-plain blanks, leading or trailing spaces, `<` or `>` | Every field is optional. `name` defaults to the directory name; `description` is recommended. Unknown fields are ignored without an error. No maximum name length is stated |
| Subagent | `name` and `description`. Name is at most 256 characters, cannot start with `-` or contain `:` | The file name does not have to match `name`. Unknown fields are ignored |

Other documented behaviour relied on:

- A skill's `description` plus `when_to_use` is truncated at 1,536 characters
  in the listing Claude sees.
- If a skill's frontmatter YAML is malformed, Claude Code loads the body with
  empty metadata; `claude --debug` shows the parse error.
- Supporting files are referenced from `SKILL.md` by relative links.
- To confirm a skill is available, ask "What skills are available?".
- Existing `.claude/skills/` and `.claude/agents/` folders are watched. A
  folder that did not exist at session start needs `/reload-skills` (skills)
  or a restart (agents).
- A subagent's `skills` field injects the named skills' content at startup.
  The documentation does not say what happens when a named skill is absent.
- `claude plugin validate <dir>` is documented as finding `SKILL.md` files
  whose frontmatter does not parse. On version 2.1.316 it did not flag a
  deliberately broken copy, so this toolkit does not rely on it. The same
  result was observed on 2.1.332, see
  [compatibility.md](compatibility.md).

For ORCH-05 the Skills and Subagents pages were read again on 29 December
2026 against Claude Code 2.1.332, for three statements the interactive
coordination relies on:

- A plugin skill is invoked as `/<plugin-name>:<skill-name>`; this is why the
  installed entry point is `/agent-toolkit-for-android:orchestrate`.
- A skill's `allowed-tools` pre-approves the listed tools while the skill is
  active; it does not restrict others, which still follow the user's
  permission settings.
- Subagents can start further subagents, up to a default depth set by
  `CLAUDE_CODE_MAX_SUBAGENT_SPAWN_DEPTH`, and a subagent's `tools` restrict
  what it can use. The one-layer limit of DEC-09 is therefore a toolkit
  convention, enforced by the read-only `tools` of every toolkit agent, not a
  Claude Code default.

The pages were read through an automated fetch that summarises content, so
these statements were not seen verbatim; re-check them before relying on the
exact wording.

Fields this toolkit uses:

- Skill: `name`, `description`, `argument-hint`, and the `$ARGUMENTS`
  substitution in the body.
- Agent: `name`, `description`, `tools`, `skills`.

## Android CLI and Compose performance

Read on 21 December 2026 for the `android-cli` and
`jetpack-compose-performance` skills. Every command, flag and category in
those skills was checked against these pages; anything the pages do not
state was left out, and the skills tell the reader to run
`android <command> -h` before using a subcommand whose arguments are not
listed. No text was copied; the skills paraphrase and condense.

| Page | Used for |
|---|---|
| [Overview of Android CLI](https://developer.android.com/tools/agents/android-cli) | Install check, `android update`, `android init`, `.androidrc` defaults, global options (`--sdk`, `-v`, `-V`, `--no-metrics`) |
| [android preview list](https://developer.android.com/tools/agents/android-cli/commands/preview_list) | Build reference syntax, `--all`, `--build-*` options, `--format` |
| [android preview render](https://developer.android.com/tools/agents/android-cli/commands/preview_render) | `--fqn`, `--component-tree`, `--no-image`, `--output`, `--daemon`, `--format`, `android preview release` |
| [android profiler systemtrace](https://developer.android.com/tools/agents/android-cli/commands/profiler_systemtrace) | `prepare`, `start` and `stop`, `--package`, `--launch`, `--output`, `--keep-session`; what a trace captures |
| [android profiler heapdump](https://developer.android.com/tools/agents/android-cli/commands/profiler_heapdump) | `capture`, `--process`, `--gc`, `--type`, `--output`; API level and debuggable-build requirements |
| [android profiler session](https://developer.android.com/tools/agents/android-cli/commands/profiler_session) | `list`, `status` and `terminate` |
| [android analyze](https://developer.android.com/tools/agents/android-cli/commands/analyze) | Supported artifacts, the `basic`, `permissions` and `optimization` categories, `--format` |
| [android skills add](https://developer.android.com/tools/agents/android-cli/commands/skills_add) | `--all`, `--project`; installed skills are overwritten on update |
| [What's new in Android CLI and skills](https://developer.android.com/blog/posts/android-cli-skills-compose-previews-crashlytics-profiling), 15 December 2026 | `android signals` (`context`, `crashes list`, `facets`, `samples`, `describe --include=stack`, `heaps list`, `describe`, `download`), `android auth login`, `android device remote` and `hub`, `android input` selectors, `android skills list`, `find` and `update --all` |
| [jetpack-compose-performance](https://github.com/android/skills/blob/main/jetpack-compose/jetpack-compose-performance/SKILL.md) in android/skills | Foundational prerequisites, the audit workflow and the seven categories with their scope guards |

Not verified, so not documented: the per-subcommand arguments of
`android signals` (issue identifiers, dimensions, filters, limits and output
paths) and of `android input`. The skills defer them to the command's own
`-h` output.

## Projects that informed the design

These were reviewed on 12 November 2026. They were not cloned or re-audited while building this
repository, and no files, text or code were copied from them. The
descriptions below are observations, not claims that this toolkit matches
their capabilities or is endorsed by their authors.

| Project | Pattern observed | How it shaped this toolkit | Boundary |
|---|---|---|---|
| [android/skills](https://github.com/android/skills) | Modular `SKILL.md` instructions with supporting resources, organised by Android topic | Focused skills with clear triggers, outputs and verification steps | Starting with an architecture workflow is this toolkit's own choice. No endorsement is implied |
| [android/architecture-samples](https://github.com/android/architecture-samples) | Compose, ViewModels, coroutines and Flow, repositories over data sources, Hilt, several kinds of tests | The architecture skill is grounded in these familiar, testable patterns | Upstream describes itself as a sample, not a template. The separate domain module and five-module default are this toolkit's extension |
| [Donchitos/Claude-Code-Game-Studios](https://github.com/Donchitos/Claude-Code-Game-Studios) | Role-based agents, workflow skills, documentation, and explicit limits on what has been verified | Small specialist roles, explicit handoffs, evidence levels kept distinct | Its hierarchy and large agent roster were deliberately not adopted |
| [skydoves/android-testing-skills](https://github.com/skydoves/android-testing-skills) | Identified in earlier research as a collection of Android testing skills | None yet | To be inspected when testing capabilities are built |

## Licensing

This repository is licensed under the Apache License, Version 2.0. The
`LICENSE` file is the unmodified text from apache.org and the copyright line
is in `NOTICE`.

Nothing from the projects above is included, so no upstream notices apply
today. Before reusing any upstream content in future, check that project's
current license for compatibility, keep its notices and record it in
`NOTICE`.
