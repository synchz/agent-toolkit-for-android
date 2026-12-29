# Validator rules

Every finding of `scripts/validate_toolkit.py` carries one of the rule IDs
below. The IDs are stable: an ID is never renumbered or reused, and a retired ID
stays reserved. The default text format prints one line for each finding and
ends it with the rule ID, showing control characters and line breaks as escapes.
`--format json` prints one JSON document with the same findings sorted by path,
rule ID, severity and message; its schema is described in
[schemas.md](schemas.md). In the paths and messages of that document a
literal backslash is doubled (`\\`), then an undecodable file name byte becomes
the literal text `\xNN` (two lowercase hex digits) and any other lone surrogate
becomes the literal text `\uXXXX`. These are the decoded JSON strings, so a name
that holds the text `\xff` stays distinct from one that holds the byte.
`validate_diagnostics()` returns the tuple `(diagnostics, file_set_mode)`, which
callers unpack; `diagnostics` matches the `diagnostics` field of the
`--format json` document. Exit code 0 means no errors, 1 means one or more
errors and 2 means a usage error.
The validator docstring also lists the supported YAML subset.
The tags have the
meaning given in the validator docstring: `[claude]` is a documented Claude Code
requirement or behaviour, and `[toolkit]` is a convention of this repository.
Where the table lists both tags, the finding itself shows which one applies.

| Rule ID | Severity | Tag | Checks | How to fix |
|---|---|---|---|---|
| AAT-STRUCT-001 | error | toolkit | A check stopped with an unexpected exception, so the structure was not fully checked. | Report the check and exception class as a validator bug, then look for unusual input. |
| AAT-STRUCT-002 | error | toolkit | Git can inspect and list the checkout it was pointed at. | Fix git or audit a clean archive. |
| AAT-STRUCT-003 | error | toolkit | A file that must be checked can be read, as UTF-8 where text is expected. | Fix the permissions or save the file as UTF-8. |
| AAT-STRUCT-004 | error | toolkit | Every directory can be listed. | Fix the directory permissions. |
| AAT-STRUCT-005 | warning | toolkit | A publishable file was not scanned for secrets because it is not UTF-8. | Review the file by hand or save it as UTF-8. |
| AAT-STRUCT-006 | error | toolkit | An unused allowlist entry can be verified, because its file was fully scanned. | Make the file readable as UTF-8 and free of conflicts, or remove the entry. |
| AAT-STRUCT-010 | error | toolkit | Every required file exists and is not a link. | Create a regular file as the message describes. |
| AAT-STRUCT-011 | error | toolkit | There is no symbolic link, junction or submodule. | Replace it with a regular file or directory. |
| AAT-STRUCT-012 | error | toolkit | Every entry is a regular file or a directory. | Remove the pipe, socket, device or unreadable entry. |
| AAT-STRUCT-013 | error | toolkit | A Markdown link stays inside the repository. | Point the link at a file in the repository or remove it. |
| AAT-STRUCT-014 | error | toolkit | A Markdown link is not an absolute path. | Use a relative link. |
| AAT-STRUCT-015 | error | claude or toolkit | A plugin or marketplace path has no `..` segment and stays inside the repository. | Use a path below the repository root. |
| AAT-STRUCT-016 | error | toolkit | A plugin or marketplace path does not go through a link. | Use a path made of regular directories. |
| AAT-STRUCT-020 | error | claude | Frontmatter opens on line 1 and is closed. | Put `---` on line 1 and again after the last field. |
| AAT-STRUCT-021 | error | claude | Frontmatter lines can be parsed, an inline list is closed, a value or list item that opens with a quote closes it, a quoted list item has no text after its closing quote other than a comment or a mapping colon and value, and a plain value has no colon followed by a space. | Correct the line, close the quote or quote the value. |
| AAT-STRUCT-022 | error | claude | A frontmatter key appears once. | Remove the duplicate key. |
| AAT-STRUCT-023 | error | toolkit | Frontmatter uses only the YAML subset that the validator reads, without tags, nested mappings or, in an inline list, a nested list or mapping with several entries. | Use a plain or quoted value, a block value or a list. |
| AAT-STRUCT-024 | error | toolkit | Frontmatter uses only documented fields. | Correct or remove the field. |
| AAT-STRUCT-025 | error | toolkit | The body after the frontmatter is not empty. | Write the instructions. |
| AAT-STRUCT-028 | error | toolkit | Every skill directory has a SKILL.md. | Create SKILL.md or remove the directory. |
| AAT-STRUCT-029 | error | toolkit | SKILL.md appears only directly in a skill directory. | Move or rename the file. |
| AAT-STRUCT-030 | error | toolkit | A skill declares a name. | Add `name`. |
| AAT-STRUCT-031 | error | claude | A skill name has no character that Claude Code refuses. | Use lowercase letters, digits and single hyphens. |
| AAT-STRUCT-032 | error | toolkit | A skill name uses lowercase letters, digits and single hyphens. | Rename the skill. |
| AAT-STRUCT-033 | error | toolkit | A skill name is within the Agent Skills length limit. | Shorten the name. |
| AAT-STRUCT-034 | error | toolkit | A skill name equals its directory name. | Rename the skill or its directory. |
| AAT-STRUCT-035 | error | toolkit | A skill declares a description. | Add `description`. |
| AAT-STRUCT-036 | error | toolkit | A skill description is within the Agent Skills length limit. | Shorten the description. |
| AAT-STRUCT-037 | error | claude | The description plus `when_to_use` fits in the skill listing. | Shorten one of the two. |
| AAT-STRUCT-038 | warning | claude | SKILL.md stays within the recommended number of lines. | Move detail to a linked supporting file. |
| AAT-STRUCT-039 | error | toolkit | Every supporting file is linked from SKILL.md. | Link the file or remove it. |
| AAT-STRUCT-040 | error | claude | An agent declares a name. | Add `name`. |
| AAT-STRUCT-041 | error | claude | An agent name is within the Claude Code length limit, does not start with a hyphen and has no colon. | Rename the agent. |
| AAT-STRUCT-042 | error | toolkit | An agent name uses lowercase letters, digits and single hyphens. | Rename the agent. |
| AAT-STRUCT-043 | error | toolkit | An agent name equals its file name without the extension. | Rename the agent or its file. |
| AAT-STRUCT-044 | error | claude | An agent declares a description. | Add `description`. |
| AAT-STRUCT-045 | error | toolkit | An agent lists its tools and the list is not empty. | Add `tools` with the read-only tools it needs. |
| AAT-STRUCT-046 | error | toolkit | Every agent tool is read-only or has a written reason. | Remove the tool or add a reason to `AGENT_TOOL_EXCEPTIONS`. |
| AAT-STRUCT-047 | error | toolkit | An agent does not use a field that Claude Code ignores for plugin subagents. | Remove the field. |
| AAT-STRUCT-048 | error | toolkit | A skill that an agent preloads exists in this repository. | Correct the skill name or add the skill. |
| AAT-STRUCT-050 | error | claude | The plugin manifest and the marketplace file are valid JSON objects. | Correct the JSON. |
| AAT-STRUCT-051 | error | toolkit | A JSON object key appears once. | Remove the duplicate key. |
| AAT-STRUCT-052 | error | toolkit | JSON has no NaN or Infinity constant. | Use a standard JSON value. |
| AAT-STRUCT-053 | error | claude | The plugin manifest, the marketplace and each plugin entry have a nonblank name. | Add `name`. |
| AAT-STRUCT-054 | error | claude or toolkit | A required manifest field is present, and text fields are nonblank strings. | Add or correct the field that the message names. |
| AAT-STRUCT-055 | error | claude or toolkit | The plugin author or marketplace owner is an object with a nonblank name. | Use an object with `name`. |
| AAT-STRUCT-056 | error | toolkit | `homepage` and `repository` start with `https://`. | Use an https address or remove the field. |
| AAT-STRUCT-057 | error | toolkit | The plugin manifest has no key for a component this toolkit does not ship. | Remove the key. |
| AAT-STRUCT-058 | error | toolkit | The plugin manifest has no forbidden key. | Remove the key and read [compatibility.md](compatibility.md). |
| AAT-STRUCT-059 | error | toolkit | The plugin manifest and the marketplace use only known keys. | Correct or remove the key. |
| AAT-STRUCT-060 | error | toolkit | The `skills` and `commands` paths and the plugin entry `source` have their one accepted value. | Use the value in the message. |
| AAT-STRUCT-061 | error | claude or toolkit | `agents` and `plugins` are lists, and each plugin entry is an object. | Correct the JSON type. |
| AAT-STRUCT-062 | error | toolkit | Each `agents` entry is a Markdown file directly in the agents directory. | Correct the entry. |
| AAT-STRUCT-063 | error | toolkit | The marketplace lists exactly one plugin. | Keep one entry. |
| AAT-STRUCT-064 | error | claude or toolkit | A plugin or marketplace path is a string that starts with `./` and has no null character. | Correct the path. |
| AAT-STRUCT-070 | error | toolkit | The plugin and marketplace names use lowercase letters, digits and single hyphens. | Correct the name. |
| AAT-STRUCT-071 | error | toolkit | No two agents have the same name. | Rename one agent. |
| AAT-STRUCT-072 | error | toolkit | No `agents` entry appears twice. | Remove the duplicate entry. |
| AAT-STRUCT-073 | error | toolkit | There is no CLAUDE.md at the plugin root. | Keep maintainer instructions in `.claude/CLAUDE.md`. |
| AAT-STRUCT-074 | error | toolkit | No top-level skills or agents directory duplicates the canonical copy. | Remove the directory. |
| AAT-STRUCT-080 | error | toolkit | A relative Markdown link resolves. | Correct the link or add the file. |
| AAT-STRUCT-081 | error | toolkit | The target of a Markdown link can be checked. | Fix the permissions or the link. |
| AAT-STRUCT-082 | error | toolkit | A link in a skill stays inside that skill directory. | Move the target into the skill or remove the link. |
| AAT-STRUCT-083 | error | toolkit | The target of a plugin or marketplace path exists and has the expected type. A linked plugin.json does not count for the marketplace source. | Correct the path or add the target. |
| AAT-STRUCT-084 | error | toolkit | Every agent file is listed in the plugin manifest. | Add the file to `agents`. |
| AAT-STRUCT-085 | error | toolkit | The plugin entry name equals the plugin manifest name. | Make the names equal. |
| AAT-STRUCT-086 | error | toolkit | Markdown has no author machine path, sibling planning folder or superseded path. | Use a portable path or a placeholder. |
| AAT-STRUCT-087 | error | toolkit | A reusable asset does not name an example app or feature. | Use a placeholder. |
| AAT-STRUCT-090 | error | toolkit | No Android or Gradle project file is bundled. | Move the application to its own repository. |
| AAT-STRUCT-091 | error | toolkit | No private path is in the publishable file set. | Remove the file or ignore it in git. |
| AAT-STRUCT-092 | error | toolkit | The git index has no unmerged entry. | Resolve the conflict. |
| AAT-STRUCT-093 | error | toolkit | The staged copy of a file can be read. | Stage the file again or repair the repository. |
| AAT-STRUCT-094 | error | toolkit | No publishable file holds a likely secret. | Remove the value, and rotate it if it is real. |
| AAT-STRUCT-095 | error | toolkit | A distributable asset holds no maintainer or private file. | Move the file out of the asset. |
| AAT-STRUCT-096 | error | toolkit | The agents directory holds only top-level Markdown files. | Move or remove the entry. |
| AAT-STRUCT-097 | error | toolkit | Every file a consumer copies is in the publishable file set. | Add the file to git or remove it. |
| AAT-STRUCT-098 | error | toolkit | An allowlist entry is for a secret rule and has a reason. | Correct or remove the entry. |
| AAT-STRUCT-099 | error | toolkit | An allowlist entry for a fully scanned file suppresses a current finding. | Remove the entry. |
| AAT-STRUCT-100 | error | toolkit | The capability inventory, when present, is strict JSON: no duplicate key and no NaN or Infinity. | Correct the JSON. |
| AAT-STRUCT-101 | error | toolkit | The capability inventory matches its schema: every field present with the right type and value, an ID that matches its kind, and a relative asset path. | Correct the field that the message names. |
| AAT-STRUCT-102 | error | toolkit | Every capability ID appears once. | Remove the duplicate entry. |
| AAT-STRUCT-103 | error | toolkit | No capability name or alias equals another name or alias, ignoring case. | Rename or remove the alias. |
| AAT-STRUCT-104 | error | toolkit | Every pack is a known pack and is declared in `packs`. | Use a known pack and declare it. |
| AAT-STRUCT-105 | error | toolkit | Every capability has complete provenance: a known origin, a license and a notice flag, and not `planned` for an implemented entry. | Add or correct the provenance. |
| AAT-STRUCT-106 | error | toolkit | Every implemented, partially implemented or verified capability names an asset file that exists. | Set `asset_path` to the asset or correct the status. |
| AAT-STRUCT-107 | error | toolkit | Status, evidence and asset path agree: a missing entry has no evidence or asset, an implemented one is structurally valid, and `verified_on_target` is true exactly for `verified`. | Correct the status or the evidence. |
| AAT-STRUCT-108 | error | toolkit | The discovery routing metadata (`catalog/discovery-routing.v1.json`), when present, is strict JSON with the expected fields, refers only to inventory IDs and declared packs, gives every declared pack its platforms, consolidates an implemented entry only into an installed entry with the same asset (one asset implements both), consolidates every implemented entry whose name differs from its asset's name into the entry that owns the asset, has no consolidation chain or cycle, and keeps the legacy plugin name distinct from the plugin name. | Correct the field or ID that the message names. |
| AAT-STRUCT-110 | error | toolkit | `commands/` holds only top-level Markdown command files. | Move or remove the entry. |
| AAT-STRUCT-111 | error | toolkit | A plugin command declares a description. | Add `description`. |
| AAT-STRUCT-112 | error | toolkit | A plugin command file name uses lowercase letters, digits and single hyphens. | Rename the file. |
| AAT-STRUCT-113 | error | toolkit | Every tool permission is declared: a skill's `allowed-tools` holds only Read, Glob and Grep unless `SKILL_TOOL_EXCEPTIONS` gives a written reason; a command's `allowed-tools` holds only those tools or one read-only `aat` subcommand run from `${CLAUDE_PLUGIN_ROOT}`; and the plugin manifest has no plugin-wide permission key such as `permissions` or `allowedTools`. The entry is shown as a fingerprint. | Remove the permission or declare it with a written reason. |
| AAT-STRUCT-114 | error | toolkit | Every shell command a skill's `SKILL.md` names (an inline code span, or a line of a shell or unlabelled fenced block, that starts, after an optional `$ ` prompt, with a program such as `./gradlew`, `adb`, `git` or `python3` followed by an argument) is either covered by a Bash entry in `allowed-tools` (bare `Bash`, or a scoped `Bash(...)` entry whose pattern matches the command, with a written reason in `SKILL_TOOL_EXCEPTIONS`), or the skill carries the full caller note. The note's first sentence is "Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only <tools>." with exactly the declared tools, "...: it declares no `allowed-tools`." or, with scoped Bash entries, "...: its `allowed-tools` pre-approve Bash only as <entries>."; its second sentence is "The caller runs each shell command named below [that `allowed-tools` does not pre-approve] in the invoking session, through the normal permission prompt, and records its exit code." The bracketed words are required with scoped Bash entries. The phrase "Bash is not pre-approved" alone, or a Bash scope unrelated to the commands, does not pass. A scoped entry covers a compound command (parts joined by `&&`, `||`, `;`, `|`, `&` or a newline) only when every part is covered; a command with `$(...)`, backticks or process substitution, or an operator with an empty side, counts as not covered and needs the caller note. Messages name the command and the Bash entries by fingerprint only, never their text. | Add a Bash entry that covers the command, or write the full caller note. |
| AAT-STRUCT-115 | error | toolkit | Skill, agent and command text (under `.claude/skills/`, `.claude/agents/`, `commands/` and `packs/`) never writes a bare `aat <subcommand>` invocation in an inline code span (delimited by a backtick run of any length) or a fenced block, with or without a leading `$ ` prompt, because no `aat` command is installed. Skills and agents write `python3 -I -B <toolkit>/scripts/aat.py <subcommand>`; commands write `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" <subcommand>`. | Write the entry point in full. |
| AAT-STRUCT-120 | error | toolkit | Every optional pack (`packs/<pack-id>/`, when `packs/` exists) has a `pack.json` that is strict JSON with `schema_version` 1, an `id` equal to its directory and a known pack, a name, a semantic version, a description, platforms equal to the pack's platforms in the discovery routing, targets, agents, skills and workflows that include W14. | Correct the manifest field that the message names. |
| AAT-STRUCT-121 | error | toolkit | A pack's `tool_permissions` allow only Read, Glob and Grep, deny at least Bash, Edit, Write, NotebookEdit, WebFetch, WebSearch, Agent and Task, never list a tool as both, and every pack agent's `tools` and skill's `allowed-tools` stay within the allowed list. | Remove the tool or deny it. |
| AAT-STRUCT-122 | error | toolkit | A pack's `provenance` names an origin (`original` or `adapted`), a license, `notice_required`, `third_party_licenses` (objects with name, license and source; required for adapted content, and then `notice_required` is true) and an attribution. | Complete the provenance. |
| AAT-STRUCT-123 | error | toolkit | W14 isolation: a pack forbids the core Android credential variables and files, keeps its build and cache directories below `build/aat-packs/<pack-id>/`, declares its own credentials inside its own variable prefixes, and no pack shares a prefix with another or has a prefix that would pass on another pack's or core Android's credential. | Correct the isolation entry that the message names. |
| AAT-STRUCT-124 | error | toolkit | A pack holds only `pack.json`, `agents/<name>.md` and `skills/<name>/`; every asset is listed, exists, is named like its file and not like a core asset or another pack's; and every listed capability is an implemented inventory entry of the same pack whose `asset_path` is that asset, while every implemented entry of an optional pack lives under `packs/<pack>/` and is listed. | List, move or rename the asset, or correct the inventory entry. |
| AAT-STRUCT-125 | error | toolkit | No pack is part of the core install: `default_enabled` is false, the plugin manifest names no path under `packs/`, and no pack asset is also in `.claude/agents/` or `.claude/skills/`. | Set `default_enabled` to false and remove the pack path or the copied asset. |
| AAT-STRUCT-126 | error | toolkit | The agent wiring catalog (`catalog/agent-wiring.v1.json`) exists, is a regular file and strict JSON whose value is an object (JSON `null`, an array or a scalar is rejected), and matches the shape of `schemas/agent-wiring.v1.schema.json`: `schema_version` 1, the tool name, nonempty `skills` and `agents`, records with exactly their fields, routes that hold `agent` and `mode` or `workflow` and `mode`, a nonempty `acceptedInputs` list of supported contract types without repeats, a known `outputKind`, unique `recommendedDownstream` names, and exceptions that lift only AAT-STRUCT-132 or AAT-STRUCT-133, appear once per agent and rule, and name a decision record under `docs/decisions/` that exists, checked with or without the capability inventory. A catalog with a shape problem is not checked against rules 127 to 130. | Correct the field that the message names, or restore the catalog. |
| AAT-STRUCT-127 | error | toolkit | Every canonical skill (an installed inventory skill whose name is its directory, judged when a valid inventory exists) has exactly one record and so exactly one primary route; every canonical agent has exactly one record; and no skill names the same agent or workflow in two routes. | Add the missing record or remove the duplicate. |
| AAT-STRUCT-128 | error | toolkit | Every skill and agent name in the catalog is a canonical asset name from the capability inventory, not an alias or former name (the message names the owner); an agent route has mode `preloaded` or `conditional`; a workflow route has mode `workflow` and a supported entry point (`project-inspection`, `main-session-checkpoint` or `main-session-orchestration`); and no agent recommends itself. Names are judged only when a valid capability inventory exists; route modes and entry points are checked without it. | Use the canonical name, a supported mode or a supported entry point. |
| AAT-STRUCT-129 | error | toolkit | Each agent's `skills:` frontmatter, in `.claude/agents/` or a pack's `agents/`, holds exactly the skills of its `preloaded` routes in the catalog, each once, and every agent with a preloaded route has an agent file. | Change the frontmatter and the catalog together. |
| AAT-STRUCT-130 | error | toolkit | Wiring respects optional pack and platform boundaries: a core agent never consumes a pack skill, a pack skill is consumed only by agents of its own pack and has no workflow route, a core skill's primary route never needs an optional pack, a core agent never recommends a pack agent, and every wired skill and agent has the `android` platform in the discovery routing. A pack agent may consume a core skill through a secondary route. | Route the skill to a consumer inside the boundary. |
| AAT-STRUCT-131 | warning | toolkit | An agent's preloaded skill content, the UTF-8 byte length of the complete `SKILL.md` of every skill in its `skills:` frontmatter, is at most 24 KiB (24,576 bytes). A byte count is not a token count. The warning also stays when an approved exception lifts AAT-STRUCT-132. | Prefer a conditional route for a skill the agent needs only for some tasks. |
| AAT-STRUCT-132 | error | toolkit | An agent's preloaded skill content is at most 32 KiB (32,768 bytes), unless the catalog holds an approved exception for the agent and this rule; an exception with an AAT-STRUCT-126 or 128 problem, such as a missing decision record or an unknown agent, lifts nothing. | Move a preload to a conditional route, or record a reviewed decision and an exception. |
| AAT-STRUCT-133 | error | toolkit | An agent has at most four permanent preloads (distinct skills in its `skills:` frontmatter), unless the catalog holds an approved exception for the agent and this rule; an exception with an AAT-STRUCT-126 or 128 problem, such as a missing decision record or an unknown agent, lifts nothing. The recommended count is one to three. | Move a preload to a conditional route, or record a reviewed decision and an exception. |
| AAT-STRUCT-134 | error | toolkit | Every canonical agent file, in `.claude/agents/` or a pack's `agents/`, has exactly one `## Handoffs` section; headings and declaration lines are read only outside fenced code blocks and HTML comments, and an ATX heading may be indented up to three spaces. The section has the subsections `### Required inputs`, `### Expected outputs`, `### Recommended downstream specialists`, `### Escalation conditions` and `### Execution authority`, each once, in that order, none empty and no other level-three heading. Four subsections hold exactly one declaration line at column 0: `Contract types:`, `Output kind:`, `Downstream:` and `Authority:`, each followed by one space and backticked names separated by `, `. `Output kind:` and `Authority:` take exactly one name, `Downstream:` may instead say `none`, no name appears twice, and no declaration line appears outside its own subsection. Each name is one whole backticked token. | Restore the standard section and write the declaration line as the message describes. |
| AAT-STRUCT-135 | error | toolkit | The well-formed declarations of an agent's handoff section equal its record in `catalog/agent-wiring.v1.json`, in the same order: `Contract types:` equals `acceptedInputs`, `Output kind:` equals `outputKind` and `Downstream:` equals `recommendedDownstream` (`none` for an empty list). The catalog is the source; the section is its projection. Not checked when the catalog has a shape problem (AAT-STRUCT-126) or no record for the agent (AAT-STRUCT-127). | Change the catalog and the agent file together. |
| AAT-STRUCT-136 | error | toolkit | Every declared value is supported: a contract type is a record kind of `scripts/contracts.py` that a coordinator may hand to a specialist (`workitem`, `taskspec`, `evidence`, `policy`, `clarification`, `vibe-plan` or `requirements-traceability`), an output kind is a catalog `outputKind`, a downstream specialist is a canonical agent other than the agent itself (an agent file or a catalog record; not judged when the agents directory cannot be listed and the catalog is invalid), and the authority is `read-only`. A value that is not a name is shown as such, not quoted. An unsupported value is not also reported as AAT-STRUCT-135. | Use a supported contract type, output kind, authority or canonical agent name. |
