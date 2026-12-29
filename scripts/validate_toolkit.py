#!/usr/bin/env python3
"""Structural validator for Agent Toolkit for Android.

Usage:
    python scripts/validate_toolkit.py [--root PATH] [--format {text,json}]

Exit codes:
    0  no structural errors found
    1  one or more structural errors, each printed as
       "ERROR [<source>] <path>: <message> [<rule id>]"
    2  usage error (for example, the root directory does not exist)

Requires Python 3.11+ and the standard library only.

Every finding carries a stable rule ID, AAT-STRUCT-NNN. RULES holds the
registry and docs/validator-rules.md explains each ID. --format json prints one
JSON document with the findings in a fixed order. An unexpected exception
inside one check is reported as AAT-STRUCT-001, without exception text, and the
remaining checks still run.

Every finding carries a source tag:
    [claude]   a documented Claude Code requirement or behaviour. Breaking it
               means Claude Code refuses the asset, drops its metadata or
               truncates it.
    [toolkit]  a convention of this repository. Claude Code would accept the
               file; this project chooses not to.

Claude Code rules checked (skills and subagents documentation, read in full
on 2026-11-12):
    - frontmatter opens with '---' on line 1 and is closed
    - frontmatter is parseable YAML (only partly checked, see below);
      malformed YAML makes Claude Code load a skill with empty metadata
    - a skill name holds no control, zero-width, private-use, unassigned or
      direction-changing character, no non-plain blank, no leading or
      trailing space and no '<' or '>'
    - a skill's description plus when_to_use is cut at 1,536 characters in
      the skill listing
    - a subagent has 'name' and 'description'; its name is at most 256
      characters, does not start with '-' and does not contain ':'
    - SKILL.md under 500 lines is recommended (warning only)
    - .claude-plugin/plugin.json is a JSON object with a 'name'; every path in
      it is a string starting with './' (plugins reference, read 2026-12-02)
    - .claude-plugin/marketplace.json is a JSON object with a nonblank 'name',
      an 'owner' object with a nonblank 'name' and a 'plugins' list; each
      entry is an object with a nonblank 'name' and a 'source'; a string
      source starts with './' and has no '..' segment (plugin marketplaces
      reference, read 2026-12-02)

Toolkit conventions checked (stricter than Claude Code):
    - required files exist; a link does not count as the file
    - plugin manifest (.claude-plugin/plugin.json): name follows the naming
      convention; version, description, author.name and license are present;
      only known keys (hooks, mcpServers, engines and network are refused);
      paths stay inside the root, have no '..', and exist; both
      'skills' and 'agents' are required: 'skills' is ./.claude/skills/ and
      'agents' lists every .claude/agents/*.md once; the manifest has no
      duplicate object keys and no NaN/Infinity constants; 'homepage' and
      'repository', when present, are strings that start with https:// (a
      prefix check only, not a URL parse)
    - marketplace (.claude-plugin/marketplace.json): only known keys; name
      follows the naming convention; exactly one plugin entry whose name is
      the plugin.json name, whose source is exactly './' (the repository-root
      plugin), which has a description and whose source holds
      .claude-plugin/plugin.json; no NUL in source; no duplicate object keys
      and no NaN/Infinity constants
    - one canonical copy: no top-level skills/ or agents/ directory and no
      SKILL.md outside .claude/skills/<name>/
    - no CLAUDE.md at the plugin root (it is not loaded); maintainer
      instructions live in .claude/CLAUDE.md
    - a skill declares 'name' and 'description' (Claude Code defaults the
      name to the directory and treats description as recommended)
    - a skill name equals its directory; an agent name equals its file stem;
      both use lowercase letters, digits and single hyphens
    - every agent lists 'tools', and each entry is Read, Glob or Grep unless
      AGENT_TOOL_EXCEPTIONS gives a written reason; 'permissionMode', 'hooks'
      and 'mcpServers' are refused in agents because Claude Code ignores them
      for plugin subagents (subagents docs, read 2026-12-02)
    - a skill name is at most 64 characters and its description at most 1024,
      the Agent Skills specification limits (agentskills.io/specification,
      read 2026-12-02); Claude Code does not document these two limits
    - only documented frontmatter fields appear (Claude Code ignores unknown
      fields silently)
    - the body is not empty; 'tools', when present, is not empty
    - a skill that an agent preloads exists in this repository (the
      documentation does not say what Claude Code does when it is missing)
    - every supporting file in a skill directory is linked from SKILL.md
    - links, portability and no-bundled-app rules listed below
    - no symbolic link or submodule anywhere under root or in the index;
      links are reported and never followed or read
    - boundary audit (see docs/repository-boundaries.md):
      private-path   no private-only file in the publishable set (personal
                     settings, CLAUDE.local.md, env files, keystores, keys,
                     planning directories, .claude/ other than skills,
                     agents and .claude/CLAUDE.md)
      secret-*       no likely secret in any UTF-8 file of the publishable
                     set (private key blocks, GitHub, Anthropic, AWS and
                     Google keys, credential names assigned a literal);
                     values are never printed, only a fingerprint; files
                     that are not UTF-8 get a warning
      distributable  the files a consumer copies (every entry in each skill
                     directory and in .claude/agents/, including caches and
                     ignored files, plus DISTRIBUTED_TEMPLATE) hold no
                     maintainer-only or private file name, agents are
                     top-level .md files only, and every such file is in
                     the publishable set
      allowlist      every BOUNDARY_ALLOWLIST entry is for a secret-* rule,
                     has a nonblank string reason and suppresses exactly
                     one current finding
    - capability inventory (catalog/capability-inventory.v1.json), only when
      the file exists: strict JSON, the shape of
      schemas/capability-inventory.v1.schema.json, unique IDs, no name or
      alias collision, known and declared packs, complete provenance, an
      asset file for every implemented entry, and status and evidence that
      agree (scripts/inventory.py holds the rules); and the discovery routing
      metadata (catalog/discovery-routing.v1.json), only when it exists:
      known IDs and packs, no consolidation chain (scripts/registry.py holds
      the rules)
    - optional packs (packs/<pack-id>/), only when packs/ exists: the
      pack holds pack.json, agents/ and skills/ only; its skills and agents
      pass the same frontmatter, name, tool and link rules as the core ones
      (an agent may preload a skill of its own pack or a core skill); the
      manifest is strict JSON with every field (AAT-STRUCT-120), read-only
      allowed tools and every writing, command, network and delegation tool
      denied (121), complete license provenance (122), W14 isolation: core
      Android credentials and files forbidden, build and cache directories
      below build/aat-packs/<pack-id>/, no shared or credential-leaking
      environment prefix across packs (123), every asset listed, present,
      named like its file, traced to inventory entries of the same pack and
      not sharing a name with core or another pack (124), and
      default_enabled false with no pack path in the plugin manifest (125);
      scripts/packs.py holds the rules
    - agent wiring catalog (catalog/agent-wiring.v1.json, required): strict
      JSON with the shape of schemas/agent-wiring.v1.schema.json (126);
      every canonical skill has one record and one primary route, every
      canonical agent one record, and no skill names a consumer twice (127);
      every name is a canonical inventory asset, every mode and workflow
      entry point is supported (128); each agent's skills: frontmatter
      equals its preloaded routes (129); no route or recommendation crosses
      an optional pack or the Android platform boundary (130); an agent's
      preloaded SKILL.md content is at most 24 KiB (131, warning) and 32
      KiB (132), and it has at most four preloads (133), unless an approved
      exception names a decision record; scripts/registry.py holds the
      catalog rules
    - agent handoff sections (every canonical agent file): one '## Handoffs'
      section with the subsections Required inputs, Expected outputs,
      Recommended downstream specialists, Escalation conditions and
      Execution authority, once each and in that order, none empty, and a
      well-formed 'Contract types:', 'Output kind:', 'Downstream:' and
      'Authority:' declaration line (134); the declared contract types,
      output kind and downstream specialists equal the agent's record in the
      wiring catalog (135); every declared value is a supported contract
      type, output kind, authority or canonical agent (136);
      scripts/registry.py parses the section
    - plugin commands (commands/*.md, listed as 'commands' in the manifest,
      which must then be './commands/'): top-level Markdown files with
      frontmatter, documented command fields, a description and a
      conventional file name
    - declared tool permissions: a skill's allowed-tools holds only Read,
      Glob and Grep unless SKILL_TOOL_EXCEPTIONS gives a written reason; a
      command's allowed-tools holds only those tools or one read-only aat
      subcommand run from the plugin root; the manifest has no plugin-wide
      permission key
    - shell commands in skills: every shell command a skill's body names is
      covered by a Bash entry in allowed-tools, or the skill carries the full
      caller note, matching its allowed-tools, that the caller runs the
      remaining commands (114); skill, agent and command text never writes a
      bare 'aat <subcommand>' invocation in a code span of any backtick
      length or a fenced line, with or without a '$ ' prompt, since no aat
      command is installed (115)

What this checks:
    - required toolkit files exist
    - skill and agent frontmatter is present, uses documented fields, and
      carries the required values
    - relative Markdown links resolve, stay inside the repository, and (for
      skill files) stay inside the skill's own directory
    - reusable Markdown does not point at author-machine paths, sibling
      planning folders or example-app names
    - no Android/Gradle project has been bundled into the toolkit

Boundary audit file set: when root is the top of a git work tree, the
publishable files are the tracked files plus untracked files that are not
ignored ("file set: git"). Otherwise every file under root counts, as in a
release archive ("file set: tree"). Git being missing, or root not being the
top of a work tree, selects tree mode. A root with a .git entry that git
cannot inspect, a .git entry that is a link, a git that rejects the safe read
options or an index that cannot be listed is a validation error, never a fall
back. The summary line names the mode used. In git mode
the secret scan reads the staged blob and the working copy of each path; an
unmerged index entry or an unreadable staged blob is an error.

What this cannot check:
    - whether Claude Code discovers or correctly invokes the skill or agent
    - whether the instructions are good, complete or produce correct output
    - whether any generated Android project builds or runs
    - full YAML validity: only a small subset of YAML is parsed (see
      parse_simple_yaml)

Supported YAML subset (frontmatter):
    - top-level 'key: value' lines that start in column one
    - a plain or quoted value on one line, a '>' or '|' block, an inline list
      on one line, or an indented list of '- item' lines
    - blank lines and '#' comment lines at the top level, and a comment after a
      plain value, an inline list or a quoted item of an indented list
    - every value is a string or a list of strings; escapes are not decoded
    - indentation inside a block is not compared, so a deeper '- item' line is
      an item of the same list
    - a list item that is itself a list or a mapping stays text, not parsed, but
      in an inline list its brackets and braces must be closed, and it must not
      hold a comma outside quotes (AAT-STRUCT-023)
    - an indented or inline mapping, a tag, an anchor or an alias as the value
      of a key is refused (AAT-STRUCT-023), a malformed line, quote or inline
      list too (AAT-STRUCT-021), and a duplicate key (AAT-STRUCT-022)
"""

from __future__ import annotations

import argparse
import contextlib
import errno
import functools
import hashlib
import io
import json
import os
import re
import shutil
import stat
import subprocess
import sys
import unicodedata
from collections import namedtuple
from pathlib import Path
from urllib.parse import unquote as url_unquote

# The validator runs as `python -I scripts/validate_toolkit.py`, which leaves
# the script's own directory off sys.path, so its siblings are made findable.
_SCRIPTS_DIR = str(Path(__file__).resolve().parent)
if _SCRIPTS_DIR not in sys.path:
    sys.path.insert(0, _SCRIPTS_DIR)
import inventory  # noqa: E402
import packs  # noqa: E402
import registry  # noqa: E402

REQUIRED_FILES = [
    "README.md",
    "LICENSE",
    "NOTICE",
    ".claude/CLAUDE.md",
    ".claude-plugin/plugin.json",
    ".claude-plugin/marketplace.json",
    ".gitignore",
    ".claude/skills/android-select-architecture/SKILL.md",
    ".claude/skills/android-select-architecture/references/clean-architecture.md",
    ".claude/agents/android-architect.md",
    "docs/architecture.md",
    "docs/installation.md",
    "docs/status.md",
    "docs/references.md",
    "docs/repository-boundaries.md",
    "docs/decisions/001-toolkit-and-consumer-separation.md",
    "docs/verification/bootstrap.md",
    "templates/consumer-claude-guidance.md",
    "scripts/validate_toolkit.py",
]

# What a missing required file must contain, printed with the error.
_SKILL_HINT = ("Markdown instructions that start with frontmatter holding "
               "'name', equal to the directory name, and 'description'")
REQUIRED_FILE_HINTS = {
    "README.md": "the project overview: what the toolkit is, its capabilities, "
                 "workflow and limitations",
    "LICENSE": "the full license text; it must agree with 'license' in "
               ".claude-plugin/plugin.json",
    ".claude-plugin/plugin.json":
        "a JSON object with at least 'name'; this toolkit also requires "
        "'version', 'description', 'author' with a 'name', 'license', 'skills' "
        "and 'agents'",
    ".claude-plugin/marketplace.json":
        "a JSON object with 'name', 'owner' with a 'name', and 'plugins' "
        "listing one plugin with 'name', 'source' './' and 'description'",
    ".claude/skills/android-select-architecture/SKILL.md": _SKILL_HINT,
    ".claude/agents/android-architect.md":
        "Markdown instructions that start with frontmatter holding 'name', "
        "equal to the file name without .md, 'description' and read-only "
        "'tools'",
}
REQUIRED_FILE_HINT_DEFAULT = "restore it from the repository history or write it again"

# Field names from the frontmatter reference tables of the Claude Code skills
# and subagents documentation, read in full on 2026-11-12. Claude Code ignores
# unknown fields silently; rejecting them is a toolkit convention so that
# typos do not go unnoticed. `claude plugin validate --strict <dir>` is the
# authoritative check for what the installed Claude Code version recognises.
SKILL_FIELDS = {
    "name", "description", "when_to_use", "argument-hint", "arguments",
    "disable-model-invocation", "user-invocable", "allowed-tools",
    "disallowed-tools", "model", "effort", "context", "agent", "background",
    "hooks", "paths", "shell", "metadata", "license", "compatibility",
}
AGENT_FIELDS = {
    "name", "description", "tools", "disallowedTools", "model",
    "permissionMode", "maxTurns", "autoCompactWindow", "skills", "mcpServers",
    "hooks", "memory", "background", "omitClaudeMd", "effort", "isolation",
    "color", "initialPrompt", "experimental",
}
# Agents in this toolkit analyse and report, so they get read-only tools only
# (toolkit convention).
AGENT_READ_ONLY_TOOLS = {"Read", "Glob", "Grep"}
# Maps an agent name to {tool: written reason} for any tool beyond the
# read-only set. Adding an entry is the documented way to justify an extra
# capability. The reason must be non-blank text; a blank or non-string
# reason does not grant the tool.
AGENT_TOOL_EXCEPTIONS = {}
# Subagents docs, https://code.claude.com/docs/en/sub-agents (read 2026-12-02):
# "For security reasons, plugin subagents don't support the `hooks`,
# `mcpServers`, or `permissionMode` frontmatter fields. These fields are
# ignored when loading agents from a plugin."
AGENT_PLUGIN_IGNORED_FIELDS = {"permissionMode", "hooks", "mcpServers"}

# Plugin command files (commands/<name>.md). Claude Code documents that a
# command file accepts the skill fields except 'name' and 'paths'; this
# toolkit allows the subset its commands use (toolkit convention).
COMMAND_FIELDS = {
    "description", "argument-hint", "allowed-tools", "model",
    "disable-model-invocation",
}
COMMANDS_DIR = "commands"
# Declared tool permissions (toolkit convention). A skill may pre-approve
# read-only tools only; a plugin command may also pre-approve one read-only
# `aat` subcommand run from the plugin root. Anything else is an undeclared
# tool permission (AAT-STRUCT-113). SKILL_TOOL_EXCEPTIONS maps a skill name to
# {tool: written reason}, like AGENT_TOOL_EXCEPTIONS.
READ_ONLY_TOOLS = ("Read", "Glob", "Grep")
COMMAND_AAT_SUBCOMMANDS = ("agents", "doctor", "find", "help", "inspect", "skills", "start",
                           "ui", "ui-test", "visual-diff", "vibe preview", "vibe status")
COMMAND_DECLARED_TOOLS = frozenset(READ_ONLY_TOOLS) | frozenset(
    'Bash(python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" %s *)' % name
    for name in COMMAND_AAT_SUBCOMMANDS)
SKILL_DECLARED_TOOLS = frozenset(READ_ONLY_TOOLS)
SKILL_TOOL_EXCEPTIONS = {}
# Shell commands named in a skill (toolkit convention, AAT-STRUCT-114). Each
# shell command a skill's body names is either covered by a Bash entry in
# allowed-tools (bare Bash, or a scoped Bash(...) entry whose pattern matches
# the command) or the skill carries the full caller note: its first sentence
# says Bash is not pre-approved and lists exactly the tools allowed-tools
# pre-approves (or says it declares none, or names the scoped Bash entries),
# and its second sentence says the caller runs the remaining commands through
# the normal permission prompt. A command is an inline code span, or a line
# of a shell or unlabelled fenced block, that starts, after an optional `$ `
# shell prompt, with one of SHELL_PROGRAMS followed by an argument.
SHELL_PROGRAMS = ("./gradlew", "gradlew", "gradlew.bat", "gradle", "adb", "python",
                  "python3", "git", "aat", "android", "bundletool", "keytool",
                  "apksigner", "jarsigner", "zipalign", "apkanalyzer", "emulator",
                  "sdkmanager", "avdmanager", "perfetto", "java", "ktlint", "detekt",
                  "command")
SHELL_COMMAND_RE = re.compile(r"^(?:%s)\s+[A-Za-z0-9:./<\-\"'$]"
                              % "|".join(re.escape(p) for p in SHELL_PROGRAMS))
SHELL_PROMPT_RE = re.compile(r"^\$\s+")
SHELL_FENCE_LANGUAGES = {"", "sh", "bash", "shell", "console", "zsh"}
SKILL_CALLER_RUNS_MARKER = "Bash is not pre-approved"
# The caller note, read with whitespace collapsed. Group "tools" is the list
# after "pre-approve only"; group "bash" lists the scoped Bash entries.
SKILL_CALLER_NOTE_RE = re.compile(
    r"Bash is not pre-approved by this skill: (?:"
    r"its `allowed-tools` pre-approve only (?P<tools>[^.]+?)"
    r"|it declares no `allowed-tools`"
    r"|its `allowed-tools` pre-approve Bash only as (?P<bash>.+?)"
    r")\. The caller runs each shell command named below"
    r"(?P<scoped> that `allowed-tools` does not pre-approve)?"
    r" in the invoking session, through the normal permission prompt, and"
    r" records its exit code\.")
# Bare aat invocations (toolkit convention, AAT-STRUCT-115). No `aat` command
# is installed; skill, agent and command text writes the entry point, as
# `python3 -I -B <toolkit>/scripts/aat.py ...` in skills and agents and
# `python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py" ...` in plugin commands.
# Matched against code read by _code_lines, after any `$ ` prompt.
BARE_AAT_RE = re.compile(r"^aat\s+[a-z]")
# Manifest keys that would grant or change tool permissions for the whole
# plugin. None is documented for plugin.json; each is refused as an
# undeclared tool permission rather than as an unknown key.
MANIFEST_PERMISSION_KEYS = {
    "permissions", "allowedTools", "allowed-tools", "tools", "disallowedTools",
}

MANIFEST_KEYS = {
    "name", "version", "description", "author", "homepage", "repository",
    "license", "keywords", "skills", "agents", "commands",
}
MANIFEST_UNSHIPPED = {"hooks", "mcpServers"}
MANIFEST_FORBIDDEN = {"engines", "network"}  # see docs/compatibility.md
MANIFEST_SKILLS_PATH = "./.claude/skills/"
MANIFEST_AGENTS_PREFIX = "./.claude/agents/"
MANIFEST_COMMANDS_PATH = "./commands/"

SKILL_LISTING_LIMIT = 1536   # description + when_to_use, per the skills docs
# Agent Skills specification, https://agentskills.io/specification (read 2026-12-02).
# Claude Code does not document these two limits, so they are toolkit rules.
SKILL_NAME_MAX = 64
SKILL_DESCRIPTION_MAX = 1024
SKILL_MAX_LINES = 500        # recommended SKILL.md size, per the skills docs
AGENT_NAME_LIMIT = 256       # per the subagents docs
NAME_RE = re.compile(r"^[a-z0-9]+(?:-[a-z0-9]+)*$")  # toolkit convention

ANDROID_PROJECT_FILES = {
    "settings.gradle", "settings.gradle.kts", "build.gradle",
    "build.gradle.kts", "gradlew", "gradlew.bat", "AndroidManifest.xml",
}

# (pattern, message) applied to every Markdown file in the repository.
PORTABILITY_PATTERNS = [
    (re.compile(r"\b[A-Za-z]:[\\/]+Users[\\/]"), "absolute Windows user path"),
    (re.compile(r"(?<![\w.])/(?:home|Users)/[\w.-]+/"), "absolute user home path"),
    (re.compile(r"\.\.[\\/](?:references|tasks)[\\/]"),
     "reference to a sibling planning folder outside the repository"),
    (re.compile(r"examples[\\/]task-manager"), "superseded bundled-app path"),
]
# Applied only to reusable assets under .claude/.
REUSABLE_PATTERNS = [
    (re.compile(r"task[ -]?manager", re.IGNORECASE),
     "example-app name in a reusable asset"),
    (re.compile(r":feature:tasks\b"), "example feature module in a reusable asset"),
]

LINK_RE = re.compile(r"\[[^\]]*\]\(\s*(<[^>]*>|[^)\s]+)(?:\s+\"[^\"]*\")?\s*\)")
FENCE_RE = re.compile(r"^(\s*)(```|~~~)")
INLINE_CODE_RE = re.compile(r"`[^`\n]*`")
BACKTICK_RUN_RE = re.compile(r"`+")
SCHEME_RE = re.compile(r"^[A-Za-z][A-Za-z0-9+.-]*:")
DRIVE_RE = re.compile(r"^[A-Za-z]:[\\/]")


CLAUDE = "claude"    # documented Claude Code requirement or behaviour
TOOLKIT = "toolkit"  # convention of this repository


# Rule ID -> title. The IDs are a public contract: never renumber or reuse
# one. A retired ID stays reserved. docs/validator-rules.md lists every ID.
RULES = {
    # 001 to 009: run level
    "AAT-STRUCT-001": "Internal validator error",
    "AAT-STRUCT-002": "Git checkout cannot be audited",
    "AAT-STRUCT-003": "File cannot be read",
    "AAT-STRUCT-004": "Directory cannot be listed",
    "AAT-STRUCT-005": "File not scanned for secrets",
    "AAT-STRUCT-006": "Allowlist entry cannot be verified",
    # 010 to 019: required files, links and escapes
    "AAT-STRUCT-010": "Required file is missing",
    "AAT-STRUCT-011": "Symbolic link or submodule",
    "AAT-STRUCT-012": "Not a regular file",
    "AAT-STRUCT-013": "Markdown link leaves the repository",
    "AAT-STRUCT-014": "Markdown link is absolute",
    "AAT-STRUCT-015": "Manifest path escapes the repository",
    "AAT-STRUCT-016": "Manifest path goes through a link",
    # 020 to 039: frontmatter and skills
    "AAT-STRUCT-020": "Frontmatter is not opened or not closed",
    "AAT-STRUCT-021": "Frontmatter is malformed",
    "AAT-STRUCT-022": "Duplicate frontmatter key",
    "AAT-STRUCT-023": "Unsupported YAML in frontmatter",
    "AAT-STRUCT-024": "Unknown frontmatter field",
    "AAT-STRUCT-025": "Body is empty",
    "AAT-STRUCT-028": "Skill directory has no SKILL.md",
    "AAT-STRUCT-029": "SKILL.md outside a skill directory",
    "AAT-STRUCT-030": "Skill name is missing",
    "AAT-STRUCT-031": "Claude Code refuses the skill name",
    "AAT-STRUCT-032": "Skill name format",
    "AAT-STRUCT-033": "Skill name is too long",
    "AAT-STRUCT-034": "Skill name differs from its directory",
    "AAT-STRUCT-035": "Skill description is missing",
    "AAT-STRUCT-036": "Skill description is too long",
    "AAT-STRUCT-037": "Skill listing text is truncated",
    "AAT-STRUCT-038": "SKILL.md is longer than recommended",
    "AAT-STRUCT-039": "Supporting file is not linked",
    # 040 to 049: agents
    "AAT-STRUCT-040": "Agent name is missing",
    "AAT-STRUCT-041": "Claude Code refuses the agent name",
    "AAT-STRUCT-042": "Agent name format",
    "AAT-STRUCT-043": "Agent name differs from its file name",
    "AAT-STRUCT-044": "Agent description is missing",
    "AAT-STRUCT-045": "Agent tools are missing or empty",
    "AAT-STRUCT-046": "Agent tool is not read-only",
    "AAT-STRUCT-047": "Agent field is ignored for plugin subagents",
    "AAT-STRUCT-048": "Preloaded skill does not exist",
    # 050 to 069: plugin manifest and marketplace
    "AAT-STRUCT-050": "Manifest is not a valid JSON object",
    "AAT-STRUCT-051": "Duplicate JSON object key",
    "AAT-STRUCT-052": "JSON constant is not allowed",
    "AAT-STRUCT-053": "Manifest or plugin entry name is missing",
    "AAT-STRUCT-054": "Manifest field is missing or blank",
    "AAT-STRUCT-055": "Author or owner is not an object with a name",
    "AAT-STRUCT-056": "Manifest URL does not start with https://",
    "AAT-STRUCT-057": "Manifest key is not shipped in this toolkit",
    "AAT-STRUCT-058": "Manifest key is not allowed",
    "AAT-STRUCT-059": "Unknown manifest key",
    "AAT-STRUCT-060": "Manifest path is not the canonical value",
    "AAT-STRUCT-061": "Manifest list has the wrong shape",
    "AAT-STRUCT-062": "Agent entry is not a top-level agent file",
    "AAT-STRUCT-063": "Marketplace does not list exactly one plugin",
    "AAT-STRUCT-064": "Manifest path is malformed",
    # 070 to 079: canonical names and duplicates
    "AAT-STRUCT-070": "Manifest name format",
    "AAT-STRUCT-071": "Duplicate agent name",
    "AAT-STRUCT-072": "Duplicate agents entry in the manifest",
    "AAT-STRUCT-073": "CLAUDE.md at the plugin root",
    "AAT-STRUCT-074": "Duplicate top-level component directory",
    # 080 to 089: references
    "AAT-STRUCT-080": "Broken Markdown link",
    "AAT-STRUCT-081": "Markdown link target cannot be checked",
    "AAT-STRUCT-082": "Markdown link leaves the skill directory",
    "AAT-STRUCT-083": "Manifest path target does not exist",
    "AAT-STRUCT-084": "Agent file is not listed in the manifest",
    "AAT-STRUCT-085": "Marketplace and plugin names differ",
    "AAT-STRUCT-086": "Non-portable reference",
    "AAT-STRUCT-087": "Example-app reference in a reusable asset",
    # 090 to 099: package exclusions and boundary
    "AAT-STRUCT-090": "Bundled Android project file",
    "AAT-STRUCT-091": "Private path",
    "AAT-STRUCT-092": "Unmerged index entry",
    "AAT-STRUCT-093": "Staged copy cannot be read",
    "AAT-STRUCT-094": "Likely secret",
    "AAT-STRUCT-095": "Private or maintainer file in an asset",
    "AAT-STRUCT-096": "Unexpected entry in the agents directory",
    "AAT-STRUCT-097": "Distributed file is not publishable",
    "AAT-STRUCT-098": "Invalid allowlist entry",
    "AAT-STRUCT-099": "Stale allowlist entry",
    # 100 to 109: capability inventory (catalog/capability-inventory.v1.json)
    "AAT-STRUCT-100": "Capability inventory is not valid JSON",
    "AAT-STRUCT-101": "Capability inventory does not match its schema",
    "AAT-STRUCT-102": "Duplicate capability ID",
    "AAT-STRUCT-103": "Capability name or alias collision",
    "AAT-STRUCT-104": "Invalid capability pack",
    "AAT-STRUCT-105": "Capability provenance is missing or incomplete",
    "AAT-STRUCT-106": "Implemented capability asset is missing",
    "AAT-STRUCT-107": "Capability status and evidence disagree",
    "AAT-STRUCT-108": "Discovery routing metadata is invalid",
    # 110 to 119: plugin commands and tool permissions
    "AAT-STRUCT-110": "Command entry is not a top-level Markdown file",
    "AAT-STRUCT-111": "Command description is missing",
    "AAT-STRUCT-112": "Command name format",
    "AAT-STRUCT-113": "Undeclared tool permission",
    "AAT-STRUCT-114": "Skill names shell commands without Bash or a caller note",
    "AAT-STRUCT-115": "Bare aat invocation",
    # 120 to 129: optional capability packs (packs/<pack-id>/)
    "AAT-STRUCT-120": "Pack manifest is invalid",
    "AAT-STRUCT-121": "Pack tool permissions are not least privilege",
    "AAT-STRUCT-122": "Pack license provenance is incomplete",
    "AAT-STRUCT-123": "Pack isolation rule is broken",
    "AAT-STRUCT-124": "Pack asset is missing, unlisted or misplaced",
    "AAT-STRUCT-125": "Pack would be part of the core install",
    # 126 to 133: agent wiring catalog (catalog/agent-wiring.v1.json)
    "AAT-STRUCT-126": "Wiring catalog is missing, malformed or violates its schema",
    "AAT-STRUCT-127": "Skill has no primary route or duplicate ownership records",
    "AAT-STRUCT-128": "Wiring route references an unknown name, mode or entry point",
    "AAT-STRUCT-129": "Catalog preloads differ from agent frontmatter",
    "AAT-STRUCT-130": "Wiring crosses an optional pack or platform boundary",
    "AAT-STRUCT-131": "Preloaded skill content exceeds 24 KiB",
    "AAT-STRUCT-132": "Preloaded skill content exceeds 32 KiB without an exception",
    "AAT-STRUCT-133": "Agent exceeds four preloads without an exception",
    # 134 to 136: agent handoff sections (## Handoffs in each agent file)
    "AAT-STRUCT-134": "Agent lacks the standardized handoff section or a subsection",
    "AAT-STRUCT-135": "Agent handoff declarations disagree with the wiring catalog",
    "AAT-STRUCT-136": "Handoff declaration names an unsupported contract type or specialist",
}


class FrontmatterError(Exception):
    """source is CLAUDE for malformed frontmatter, TOOLKIT for YAML that may
    be valid but is outside the subset this validator can read. kind is
    "delimiter", "malformed", "duplicate" or "unsupported" and selects the
    rule ID in load_frontmatter."""

    def __init__(self, message, source=CLAUDE, kind="malformed"):
        super().__init__(message)
        self.source = source
        self.kind = kind


def split_frontmatter(text):
    """Return (frontmatter_lines, body). The opening --- must be line 1."""
    lines = text.splitlines()
    if not lines or lines[0].rstrip() != "---":
        raise FrontmatterError("first line must be '---' to open the frontmatter",
                               kind="delimiter")
    for i in range(1, len(lines)):
        if lines[i].rstrip() == "---":
            return lines[1:i], "\n".join(lines[i + 1:])
    raise FrontmatterError("frontmatter is not closed with '---'", kind="delimiter")


def _unquote(value):
    value = value.strip()
    if len(value) >= 2 and value[0] == value[-1] and value[0] in "\"'":
        return value[1:-1]
    return value


# A complete quoted YAML scalar: \ escapes inside "...", '' inside '...'.
QUOTED_SCALAR_RE = re.compile(r'''"(?:[^"\\]|\\.)*"|'(?:[^']|'')*\'''')
# What may follow a quoted list item: nothing, a comment or a mapping colon.
AFTER_QUOTED_RE = re.compile(r"\s*(?::.*|\s#.*)?$")


def _opens_quoted(text, before, position, closed):
    """True when a quote at position in an inline list starts a scalar. before
    is the index of the last non-blank character in front of it and closed that
    of the last closing quote, after which a mapping colon needs no blank
    behind it. Each is -1 when there is none."""
    return before < 0 or text[before] in "[{," or (
        text[before] == ":" and (text[position - 1].isspace()
                                 or 0 <= closed == before - 1))


def _split_flow_items(inner):
    """(text, nested) for each item of an inline list. A comma inside a quoted
    scalar, such as the value of a mapping item, or inside brackets or braces
    does not split it. nested is True when a comma is inside its brackets or
    braces, so the item is a list or mapping with several entries."""
    items, start, depth, nested = [], 0, 0, False
    before = closed = position = -1  # before, closed: see _opens_quoted
    while position + 1 < len(inner):
        position += 1
        char = inner[position]
        if char.isspace():
            continue
        if char in "\"'" and _opens_quoted(inner, before, position, closed):
            quoted = QUOTED_SCALAR_RE.match(inner, position)
            if quoted:
                position = closed = quoted.end() - 1
        elif char in "[{":
            depth += 1
        elif char in "]}":
            depth -= 1
        elif char == "," and depth:
            nested = True
        elif char == ",":
            items.append((inner[start:position], nested))
            start, nested = position + 1, False
        before = position
    items.append((inner[start:], nested))
    return items


def _without_flow_comment(raw):
    """raw, an inline list, up to the bracket that closes it. Only a comment
    may follow. Brackets and braces count outside quotes and must match, so the
    bracket of a nested list never closes the outer one. Returns raw unchanged
    when the quote of an item of the outer list is not closed, which _list_item
    reports, and "" for any other list that is not closed."""
    before = position = 0  # before, closed: see _opens_quoted
    closed = -1
    expected = ["]"]  # closers of the open brackets and braces
    while position + 1 < len(raw):
        position += 1
        char = raw[position]
        if char.isspace():
            continue
        blank = raw[position - 1].isspace()
        opener = raw[before] in "[{,"
        if char == "#" and (blank or opener):
            return ""
        if char in "\"'" and _opens_quoted(raw, before, position, closed):
            quoted = QUOTED_SCALAR_RE.match(raw, position)
            if not quoted:
                item = len(expected) == 1 and (before == 0 or raw[before] == ",")
                return raw if item else ""
            position = closed = quoted.end() - 1
        elif char in "[{":
            expected.append("]" if char == "[" else "}")
        elif char in "]}":
            if char != expected.pop():
                return ""
            if not expected:
                rest = raw[position + 1:]
                return raw[:position + 1] if re.match(r"\s*$|\s+#", rest) else ""
        before = position
    return ""


def _list_item(text, label, number):
    """The value of a list item on file line number. An item that opens with a
    quote must close it, with no other text behind it. A comment behind it is
    dropped; a mapping is kept whole, so it never passes for its key."""
    text = text.strip()
    if text[:1] in ("'", '"'):
        quoted = QUOTED_SCALAR_RE.match(text)
        if not quoted or not AFTER_QUOTED_RE.match(text, quoted.end()):
            raise FrontmatterError(
                "%s: line %d: quoted list item is not closed or has text after "
                "its closing quote" % (label, number))
        if not text[quoted.end():].lstrip().startswith(":"):
            return quoted.group(0)[1:-1]
    return _unquote(text)


class _ManifestJsonError(Exception):
    """A plugin manifest JSON problem that is a toolkit convention."""


class _ManifestConstantError(_ManifestJsonError):
    """A NaN or Infinity constant in a plugin manifest."""


def _field_label(key):
    """A frontmatter key safe to print: the quoted key only when it is a
    documented skill or agent field, otherwise a fingerprint, because an
    arbitrary key can itself be a secret. Values are never printed."""
    if key in SKILL_FIELDS or key in AGENT_FIELDS:
        return "'%s'" % key
    return "field fingerprint %s" % fingerprint(key)


def _plain_scalar(raw, key):
    label = _field_label(key)
    if raw[0] in "\"'":
        if len(raw) < 2 or raw[-1] != raw[0]:
            raise FrontmatterError("%s: unterminated quoted value" % label)
        return raw[1:-1]
    if raw[0] in "{&*!%@`|>":
        raise FrontmatterError(
            "%s: value starts with a character this validator does not support"
            % label, TOOLKIT, kind="unsupported")
    raw = re.split(r"\s+#", raw, maxsplit=1)[0].rstrip()
    if ": " in raw or raw.endswith(":"):
        raise FrontmatterError(
            "%s: unquoted value contains ': ', which is invalid YAML; "
            "quote the value or rephrase it" % label)
    return raw


def parse_simple_yaml(lines):
    """Parse the YAML subset used by this toolkit's frontmatter.

    Supported: top-level 'key: value' scalars (plain or quoted), block scalars
    ('>' and '|'), inline lists ('[a, b]') and block lists ('- item').
    Anything else raises FrontmatterError. Messages give the file line
    number (lines[0] is file line 2) and never the line's text.
    """
    data = {}
    i = 0
    while i < len(lines):
        line = lines[i]
        if not line.strip() or line.lstrip().startswith("#"):
            i += 1
            continue
        if line[0] in " \t":
            raise FrontmatterError("line %d: unexpected indented line" % (i + 2))
        match = re.match(r"^([A-Za-z_][A-Za-z0-9_-]*):(?:\s+(.*))?$", line.rstrip())
        if not match:
            raise FrontmatterError("cannot parse line %d" % (i + 2))
        key, raw = match.group(1), (match.group(2) or "").strip()
        label = _field_label(key)
        if key in data:
            raise FrontmatterError("duplicate key %s" % label, kind="duplicate")
        i += 1
        if raw == "" or re.match(r"^[>|][+-]?$", raw):
            block = []
            while i < len(lines) and (not lines[i].strip() or lines[i][0] in " \t"):
                if lines[i].strip():
                    block.append((i + 2, lines[i].strip()))
                i += 1
            items = [item for _, item in block]
            if raw:
                data[key] = (" " if raw[0] == ">" else "\n").join(items)
            elif not items:
                data[key] = ""
            elif all(item == "-" or item.startswith("- ") for item in items):
                data[key] = [_list_item(item[1:], label, number)
                             for number, item in block]
            else:
                raise FrontmatterError(
                    "%s: nested mappings are not supported by this validator" % label,
                    TOOLKIT, kind="unsupported")
        elif raw.startswith("["):
            flow = _without_flow_comment(raw)
            if not flow.endswith("]"):
                raise FrontmatterError("%s: unterminated inline list" % label)
            inner = flow[1:-1].strip()
            # i is already past this line, so its file line number is i + 1.
            parts = _split_flow_items(inner) if inner else []
            data[key] = [_list_item(part, label, i + 1) for part, _ in parts]
            if any(nested for _, nested in parts):
                raise FrontmatterError(
                    "%s: line %d: a nested list or mapping with several entries "
                    "is not supported in an inline list by this validator"
                    % (label, i + 1), TOOLKIT, kind="unsupported")
        else:
            data[key] = _plain_scalar(raw, key)
    return data


def claude_skill_name_problem(name):
    """Return why Claude Code would refuse this skill name, or None."""
    if name != name.strip(" "):
        return "leading or trailing space"
    for char in name:
        category = unicodedata.category(char)
        if char in "<>":
            return "'<' or '>'"
        if category.startswith("C"):
            return ("control, zero-width, private-use, unassigned or "
                    "direction-changing character")
        if category in ("Zl", "Zp") or (category == "Zs" and char != " "):
            return "non-plain blank"
    return None


def _as_list(value):
    """Normalise a comma-separated string or a list to a list of names."""
    if isinstance(value, list):
        return [v.strip() for v in value if v.strip()]
    return [v.strip() for v in str(value).split(",") if v.strip()]


def tool_permission_entries(value):
    """The entries of an allowed-tools value: a YAML list, or a string split
    on commas and blanks outside parentheses."""
    if isinstance(value, list):
        return [item.strip() for item in value if item.strip()]
    entries, current, depth = [], "", 0
    for char in str(value):
        if char == "(":
            depth += 1
        elif char == ")" and depth:
            depth -= 1
        if depth == 0 and (char == "," or char.isspace()):
            if current.strip():
                entries.append(current.strip())
            current = ""
            continue
        current += char
    if current.strip():
        entries.append(current.strip())
    return entries


def strip_code(text):
    """Blank out fenced code blocks and inline code, keeping line numbers."""
    out, fence = [], None
    for line in text.splitlines():
        match = FENCE_RE.match(line)
        if fence is None and match:
            fence = match.group(2)
            out.append("")
        elif fence is not None:
            if line.strip().startswith(fence):
                fence = None
            out.append("")
        else:
            out.append(INLINE_CODE_RE.sub("", line))
    return out


def inline_code_spans(line):
    """The contents of the inline code spans of one line, CommonMark style: a
    span opens with a run of backticks and closes with the next run of the
    same length, so ``a `b` c`` is one span. An opening run with no closing
    run on the line reads to the end of the line, for a span that wraps."""
    spans, index = [], 0
    while True:
        match = BACKTICK_RUN_RE.search(line, index)
        if not match:
            return spans
        run = match.group(0)
        closing = re.compile(r"(?<!`)%s(?!`)" % run)
        found = closing.search(line, match.end())
        if found:
            spans.append(line[match.end():found.start()])
            index = found.end()
        else:
            spans.append(line[match.end():])
            return spans


def _strip_prompt(code):
    return SHELL_PROMPT_RE.sub("", code.strip(), count=1)


def _code_lines(text, languages=SHELL_FENCE_LANGUAGES):
    """(line number, code) for every inline code span and every line of a
    fenced block whose language is in languages (every fenced block when
    languages is None), with surrounding blanks and a leading `$ ` shell
    prompt removed. A span that wraps onto the next line is read up to the
    end of its first line."""
    fence, language = None, ""
    for number, line in enumerate(text.splitlines(), start=1):
        match = FENCE_RE.match(line)
        if fence is None and match:
            fence = match.group(2)
            language = line.strip()[len(fence):].strip().split(" ")[0].lower()
        elif fence is not None:
            if line.strip().startswith(fence):
                fence = None
            elif languages is None or language in languages:
                yield number, _strip_prompt(line)
        else:
            for span in inline_code_spans(line):
                yield number, _strip_prompt(span)


def shell_commands(text):
    """(line number, command) for the shell commands a Markdown body names."""
    return [(number, code) for number, code in _code_lines(text)
            if SHELL_COMMAND_RE.match(code)]


def shell_command_lines(text):
    """Line numbers of the shell commands a Markdown body names."""
    return [number for number, _ in shell_commands(text)]


def bare_aat_lines(text):
    """Line numbers of `aat <subcommand>` invocations: an inline code span or
    a line of any fenced block that starts with aat, after an optional `$ `
    prompt."""
    return sorted({number for number, code in _code_lines(text, languages=None)
                   if BARE_AAT_RE.match(code)})


# Command substitution, process substitution and backticks run commands the
# validator cannot attribute to a scope (AAT-STRUCT-114).
SHELL_SUBSTITUTION_RE = re.compile(r"\$\(|`|[<>]\(")
# Control operators that join simple commands: &&, ||, ;, |, & and newlines.
SHELL_OPERATOR_RE = re.compile(r"&&|\|\||[;|&\n]")


def shell_subcommands(command):
    """The simple commands a shell command line joins with &&, ||, ;, |, &
    or newlines, or None when they cannot be told apart safely: the line
    uses command or process substitution or backticks, or an operator leaves
    an empty part. This is not a shell parser; an operator inside quotes
    also splits, which can only make a command look less covered."""
    if SHELL_SUBSTITUTION_RE.search(command):
        return None
    parts = [part.strip() for part in SHELL_OPERATOR_RE.split(command)]
    if any(not part for part in parts):
        return None
    return parts


def bash_entries_cover(entries, command):
    """True when the allowed-tools Bash entries pre-approve every simple
    command of a shell command line. Bare Bash covers everything; a scoped
    entry covers a compound line only when each of its parts is covered,
    and a line whose parts cannot be told apart is not covered."""
    if "Bash" in entries:
        return True
    parts = shell_subcommands(command)
    if parts is None:
        return False
    return all(any(_bash_pattern_covers(entry, part) for entry in entries)
               for part in parts)


def bash_entry_covers(entry, command):
    """True when one allowed-tools entry pre-approves a shell command: bare
    Bash covers every command; Bash(prefix:*) covers the prefix and anything
    after it; Bash(pattern) matches with * as a wildcard. A compound command
    is covered only when the entry covers each of its simple commands."""
    return bash_entries_cover([entry], command)


def _bash_pattern_covers(entry, command):
    """bash_entry_covers for one simple command and a scoped entry."""
    if not (entry.startswith("Bash(") and entry.endswith(")")):
        return False
    pattern = entry[len("Bash("):-1].strip()
    if not pattern:
        return False
    if pattern.endswith(":*"):
        prefix = pattern[:-2].rstrip()
        return command == prefix or command.startswith(prefix + " ")
    regex = "".join(".*" if char == "*" else re.escape(char) for char in pattern)
    if pattern.endswith(" *"):
        # "git *" also covers a bare "git".
        regex = regex[:-len(re.escape(" ") + ".*")] + "(?: .*)?"
    return re.fullmatch(regex, command) is not None


def _tool_list(text):
    """Tool names of a prose list such as "Read, Glob and Grep"."""
    parts = re.split(r",\s*|\s+and\s+", text.strip())
    return [part.strip().strip("`") for part in parts if part.strip()]


def allows_bash(value):
    """True when an allowed-tools value pre-approves Bash in any form."""
    return any(entry == "Bash" or entry.startswith("Bash(")
               for entry in tool_permission_entries(value))


def _inside(path, parent):
    try:
        path.relative_to(parent)
        return True
    except ValueError:
        return False


# -- boundary audit: file sets ------------------------------------------------

# mode is "git" or "tree"; paths are sorted POSIX paths relative to the root.
# In git mode, index maps each stage-0 index path to (mode, oid) and unmerged
# lists paths that have a conflict stage. Both are empty in tree mode. links
# lists index entries that are symbolic links or submodules or, in tree mode, the
# links met while listing paths. failure is a redacted reason when the root is a
# git work tree whose index could not be read; paths are then empty and validation must fail, never fall back. problems
# holds the _lexical_walk problem triples met while listing paths in tree mode.
FileSet = namedtuple("FileSet", "mode paths index unmerged links failure problems",
                     defaults=(None, (), (), None, ()))

WALK_EXCLUDED = {".git", "__pycache__"}
# The boundary audit skips only .git; caches can hold private or secret files.
AUDIT_WALK_EXCLUDED = {".git"}
REGULAR_FILE_MODES = {"100644", "100755"}
LINK_MODES = {"120000", "160000"}  # symbolic link, submodule (gitlink)


FILE_ATTRIBUTE_REPARSE_POINT = 0x400


def is_link_or_junction(path):
    """True for a symbolic link or a Windows directory junction. os.path.islink
    is False for a junction, so also ask os.path.isjunction (Python 3.12+) or,
    on older Pythons, test the reparse-point attribute where lstat has it."""
    if os.path.islink(path):
        return True
    isjunction = getattr(os.path, "isjunction", None)
    if isjunction is not None:
        return bool(isjunction(path))
    try:
        attributes = os.lstat(path).st_file_attributes
    except (OSError, AttributeError, ValueError):
        return False
    return bool(attributes & FILE_ATTRIBUTE_REPARSE_POINT)


# True where a directory can be opened relative to its parent's descriptor
# without following a link (POSIX). False on Windows.
FD_WALK = (os.scandir in os.supports_fd
           and os.open in os.supports_dir_fd
           and os.stat in os.supports_dir_fd
           and os.stat in os.supports_follow_symlinks
           and hasattr(os, "O_NOFOLLOW") and hasattr(os, "O_DIRECTORY"))
DIRECTORY_OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_DIRECTORY", 0)
                        | getattr(os, "O_NOFOLLOW", 0)
                        | getattr(os, "O_CLOEXEC", 0))
# EMLINK is what FreeBSD gives for O_NOFOLLOW on a link.
NOT_A_DIRECTORY_ERRNOS = {errno.ELOOP, errno.ENOTDIR, errno.EMLINK}
# A metadata lookup of a listed name that is gone: the name itself, or (in the
# path-based walk) a directory above it.
VANISHED_ERRNOS = {errno.ENOENT, errno.ENOTDIR}


# Flags for a directory that is only passed through. O_PATH, where it exists,
# needs search permission only, as opening a file below it by path would.
TRAVERSE_FLAGS = DIRECTORY_OPEN_FLAGS | getattr(os, "O_PATH", 0)
# O_NONBLOCK: opening a pipe that took the place of a file must not hang.
FILE_OPEN_FLAGS = (os.O_RDONLY | getattr(os, "O_NOFOLLOW", 0)
                   | getattr(os, "O_NONBLOCK", 0) | getattr(os, "O_NOCTTY", 0)
                   | getattr(os, "O_CLOEXEC", 0))


class PathRefused(Exception):
    """A path that is not opened. kind is "outside" (not below the root),
    "link" (goes through a link) or "irregular" (not a regular file)."""

    def __init__(self, kind):
        super().__init__(kind)
        self.kind = kind


def _lexical_relative(root, path):
    """POSIX path of path relative to root, "." for the root itself, or None
    when it is outside. Judged as text; nothing is looked up."""
    try:
        relative = os.path.relpath(os.path.normpath(str(path)), str(root))
    except ValueError:
        return None
    relative = relative.replace(os.sep, "/")
    return None if relative.split("/")[0] == ".." else relative


def _start_parts(start):
    """Components of start, a POSIX path below the root. Raises PathRefused,
    before any access, unless every component is a plain name: O_NOFOLLOW does
    not stop "..", and joining an absolute path discards the root."""
    parts = start.split("/")
    for name in parts:
        # An absolute path has an empty first component.
        if name in ("", ".", "..") or "\0" in name:
            raise PathRefused("outside")
        # Windows: separator, drive or stream, and names that consist of dots
        # and spaces, which Windows can read as "..".
        if os.sep != "/" and (os.sep in name or ":" in name
                              or not name.strip(". ")):
            raise PathRefused("outside")
    return parts


class RootReplaced(Exception):
    """The root path no longer names the directory that was opened."""

    def __init__(self):
        super().__init__("root is no longer the opened directory")


def _require_pinned_root(root, root_fd):
    """Raise RootReplaced unless root still names the directory root_fd holds.
    Without a descriptor there is nothing to compare."""
    if root_fd is None:
        return
    try:
        same = os.path.samestat(os.lstat(str(root)), os.fstat(root_fd))
    except OSError:
        same = False
    if not same:
        raise RootReplaced()


@contextlib.contextmanager
def _pinned_root(root, root_fd=None):
    """Yield root_fd when the caller holds one, otherwise a descriptor of root
    that is closed afterwards. Yields None without descriptor support.

    This is the one open by pathname. O_NOFOLLOW refuses a root whose last
    component became a link. The directories above the root are trusted."""
    if root_fd is not None or not FD_WALK:
        yield root_fd
        return
    opened = os.open(str(root), TRAVERSE_FLAGS)
    try:
        yield opened
    finally:
        os.close(opened)


def _open_component(name, parent_fd, flags):
    """Descriptor of the entry name in parent_fd, never following a link."""
    try:
        return os.open(name, flags, dir_fd=parent_fd)
    except OSError as exc:
        if exc.errno not in NOT_A_DIRECTORY_ERRNOS:
            raise
        # The errno for a link differs between systems, so ask what is there.
        info = os.stat(name, dir_fd=parent_fd, follow_symlinks=False)
        if stat.S_ISLNK(info.st_mode):
            raise PathRefused("link") from None
        raise


def _open_below(root_fd, parts, flags):
    """Descriptor of the directory at parts below root_fd, each component
    opened from the one before it. flags apply to the last one. Returns
    root_fd itself, which the caller must not close, when parts is empty."""
    fd = root_fd
    for position, name in enumerate(parts, start=1):
        parent_fd = fd
        try:
            fd = _open_component(name, parent_fd,
                                 flags if position == len(parts) else TRAVERSE_FLAGS)
        finally:
            if parent_fd != root_fd:
                os.close(parent_fd)
    return fd


def safe_read(root, path, root_fd=None):
    """Bytes of the regular file at path, which must lie below root. Raises
    PathRefused, before any access when path is outside root, or OSError.

    Where FD_WALK is true every component is opened relative to the descriptor
    of the one before it, starting at the root, without following a link, and
    the open descriptor must be a regular file before anything is read. A
    component replaced by a link at any moment is therefore not read through.

    Elsewhere (Windows) the components are tested for links, the type is
    checked and the file is then opened by path. A replacement between the test
    and the open is not detected there."""
    relative = _lexical_relative(root, path)
    if relative is None:
        raise PathRefused("outside")
    if relative == ".":
        raise PathRefused("irregular")
    parts = relative.split("/")
    if not FD_WALK:
        full = os.path.join(str(root), *parts)
        if _any_link(root, full):
            raise PathRefused("link")
        if not stat.S_ISREG(os.lstat(full).st_mode):
            raise PathRefused("irregular")
        with open(full, "rb") as handle:
            if not stat.S_ISREG(os.fstat(handle.fileno()).st_mode):
                raise PathRefused("irregular")
            return handle.read()
    with _pinned_root(root, root_fd) as top:
        parent_fd = _open_below(top, parts[:-1], TRAVERSE_FLAGS)
        try:
            # Opening a device can have effects, so ask before opening. The
            # type is checked again on the descriptor.
            mode = os.stat(parts[-1], dir_fd=parent_fd, follow_symlinks=False).st_mode
            if stat.S_ISLNK(mode):
                raise PathRefused("link")
            if not stat.S_ISREG(mode):
                raise PathRefused("irregular")
            fd = _open_component(parts[-1], parent_fd, FILE_OPEN_FLAGS)
        finally:
            if parent_fd != top:
                os.close(parent_fd)
    try:
        if not stat.S_ISREG(os.fstat(fd).st_mode):
            raise PathRefused("irregular")
        with os.fdopen(fd, "rb", closefd=False) as handle:
            return handle.read()
    finally:
        os.close(fd)


def list_directories(root, start, root_fd=None, links=None):
    """Sorted names of the directories directly in start, a POSIX path below
    root. Links are left out. When links is a list, the name of every link in
    start, whatever it points at, is appended to it. Links are not followed.
    Raises OSError or PathRefused when start cannot be listed, and PathRefused
    before any access when start is not a plain path below root. See safe_read
    for what each platform guarantees."""
    parts = _start_parts(start)
    with _pinned_root(root, root_fd) as top:
        if top is None:
            target = os.path.join(str(root), *parts)
            if _any_link(root, target):
                raise PathRefused("link")
        else:
            target = _open_below(top, parts, DIRECTORY_OPEN_FLAGS)
        try:
            with os.scandir(target) as listing:
                names = [entry.name for entry in listing]
            found = []
            for name in names:
                try:
                    if top is not None:
                        info = os.stat(name, dir_fd=target, follow_symlinks=False)
                    else:
                        name_path = os.path.join(target, name)
                        if is_link_or_junction(name_path):
                            if links is not None:
                                links.append(name)
                            continue
                        info = os.lstat(name_path)
                except OSError as exc:
                    if exc.errno in VANISHED_ERRNOS:
                        continue
                    raise
                if stat.S_ISDIR(info.st_mode):
                    found.append(name)
                elif stat.S_ISLNK(info.st_mode) and links is not None:
                    links.append(name)
            return sorted(found)
        finally:
            if top is not None:
                os.close(target)


def _unlistable_message(exc):
    """Message for a directory whose listing raised exc; never holds a path."""
    reason = exc.__class__.__name__
    if exc.strerror:
        reason += ": " + exc.strerror
    return "directory cannot be listed (%s); the audit is incomplete" % reason


def _lexical_walk(root, exclude=(), prune=(), problems=None, top_exclude=(),
                  *, start="", root_fd=None):
    """Return (files, links): sorted POSIX paths relative to base, which is
    root, or the directory start (a POSIX path) below it. Every name
    is tested for being a symbolic link before anything else; links are
    listed, never resolved or descended, so dangling links and links to
    directories are both caught. Only regular files are returned (checked
    with lstat, so nothing is opened or followed). Names in exclude are
    skipped. Directories whose path relative to base is in prune (recorded
    submodules) are not descended. When problems is a list, a
    (relative path, message, kind) triple is appended for every directory that
    cannot be listed (kind "unlistable") and every entry that is neither a
    regular file nor a directory (kind "irregular"); messages never hold an
    absolute path. Names in top_exclude are skipped only directly under
    base. Where FD_WALK is true base is reached from a descriptor of root
    (root_fd when given) and each directory is opened component by component
    from a pinned descriptor of base, without following a link, so a directory
    that is swapped for a link after it was classified is reported like any
    other link. When base itself cannot be reached this way, its problem or
    link is recorded as "." and nothing is listed. The path-based walk does
    the same for a start that goes through a link. PathRefused is raised before
    any access when start is not a plain path below root. The number of open
    descriptors does not grow with depth. An entry that is gone when its
    metadata is read is skipped."""
    steps = _start_parts(start) if start else []
    files, links = [], []

    def problem(*found):
        # A directory is reopened for each directory below it, so the same
        # failure can be met more than once.
        if problems is not None and found not in problems:
            problems.append(found)

    def on_error(prefix, exc):
        problem(prefix.rstrip("/") or ".", _unlistable_message(exc), "unlistable")

    def irregular(relative):
        problem(relative, "not a regular file (pipe, socket, device "
                "or unreadable entry); it is not read", "irregular")

    def scan(target, prefix):
        """Record the entries of target, an open directory descriptor or a
        path, and return the sorted names of the directories to descend."""
        by_fd = isinstance(target, int)
        try:
            with os.scandir(target) as listing:
                entries = list(listing)
        except OSError as exc:
            on_error(prefix, exc)
            return []
        kept = []
        for entry in entries:
            name = entry.name
            # os.walk would stat a link's target here; these calls never do.
            # With a descriptor, entry.path is only a name, and the platform
            # has no junctions.
            try:
                link = entry.is_symlink() or (
                    not by_fd and is_link_or_junction(entry.path))
                directory = not link and entry.is_dir(follow_symlinks=False)
            except OSError as exc:
                if exc.errno in VANISHED_ERRNOS:
                    continue
                link = directory = False  # reported below as irregular
            if link:
                links.append(prefix + name)
            elif directory:
                if (name not in exclude and prefix + name not in prune
                        and not (prefix == "" and name in top_exclude)):
                    kept.append(name)
            elif name not in exclude:
                try:
                    info = (os.stat(name, dir_fd=target, follow_symlinks=False)
                            if by_fd else os.lstat(entry.path))
                    regular = stat.S_ISREG(info.st_mode)
                except OSError as exc:
                    if exc.errno in VANISHED_ERRNOS:
                        continue
                    regular = False
                if regular:
                    files.append(prefix + name)
                else:
                    irregular(prefix + name)
        return sorted(kept)

    def open_directory(names, parent_fd, prefix):
        """Descriptor of the directory at names below parent_fd, or None after
        reporting why not."""
        relative = prefix.rstrip("/") or "."
        try:
            return _open_below(parent_fd, names, DIRECTORY_OPEN_FLAGS)
        except PathRefused:  # swapped for a link after classification
            links.append(relative)
        except OSError as exc:
            if exc.errno in NOT_A_DIRECTORY_ERRNOS:
                irregular(relative)
            else:
                on_error(prefix, exc)
        return None

    if FD_WALK:
        def descend(base_fd, prefix):
            """Descriptor of the directory at prefix, or None after reporting
            why not. Each component is opened from the one before it, which is
            then closed, so at most two descriptors besides base_fd are open."""
            fd, walked = base_fd, ""
            for name in prefix.split("/")[:-1]:
                walked += name + "/"
                parent_fd = fd
                try:
                    fd = open_directory([name], parent_fd, walked)
                finally:
                    if parent_fd != base_fd:
                        os.close(parent_fd)
                if fd is None:
                    return None
            return fd

        def walk_below(top):
            base_fd = open_directory(steps or ["."], top, "")
            if base_fd is None:
                return
            try:
                pending = [""]
                while pending:
                    prefix = pending.pop()
                    fd = descend(base_fd, prefix)
                    if fd is None:
                        continue
                    try:
                        children = scan(fd, prefix)
                    finally:
                        if fd != base_fd:
                            os.close(fd)
                    pending += [prefix + name + "/" for name in reversed(children)]
            finally:
                os.close(base_fd)

        try:
            with _pinned_root(root, root_fd) as top:
                walk_below(top)
        except OSError as exc:  # the root itself cannot be opened
            on_error("", exc)
    else:
        # No descriptor support (Windows): walk by path. A directory swapped
        # between its classification and its listing is not detected here.
        base = os.path.join(str(root), *steps)
        pending = [(base, "")]
        if _any_link(root, base):
            links.append(".")
            pending = []
        while pending:
            current, prefix = pending.pop()
            pending += [(os.path.join(current, name), prefix + name + "/")
                        for name in reversed(scan(current, prefix))]
    return sorted(files), sorted(set(links))


def _first_link(root, path):
    """POSIX path, relative to root, of the first component between root and
    path (included) that is a symbolic link, or None. Raises ValueError,
    without looking anything up, when path is not in root."""
    relative = _lexical_relative(root, path)
    if relative is None:
        raise ValueError("path is outside the root")
    current = Path(root)
    for part in Path(relative).parts:
        current = current / part
        if is_link_or_junction(current):
            return _lexical_relative(root, current)
    return None


def _any_link(root, path):
    """True when path, or any directory between root and path, is a symbolic
    link. Raises ValueError like _first_link."""
    return _first_link(root, path) is not None


# Global git options for every read: never fetch a missing object from a
# promisor remote and never substitute a replacement object. Both need
# an unsupported git fails closed: in a confirmed work tree it is a validation
# error, never a fall back to tree mode. Support is probed once by running git
# with the options, not inferred from a version number.
GIT_READ_OPTIONS = ["--no-lazy-fetch", "--no-replace-objects"]


def _resolve_git(root):
    """(path, refused). path is the absolute git executable found on PATH, or
    None when there is none. refused is True when one was found but sits in
    the audited root or in the current directory, so it is not run. Callers
    resolve once and pass the path to every git call."""
    found = shutil.which("git")
    if found is None:
        return None, False
    listed = os.path.abspath(found)
    # Check both where PATH lists git and where the link finally lands, and
    # run the resolved file, so the file checked is the file launched.
    path = os.path.realpath(listed)
    here = os.path.normcase(os.path.realpath(os.getcwd()))
    top = os.path.normcase(os.path.realpath(str(root)))
    for candidate in (os.path.dirname(listed), os.path.dirname(path)):
        directory = os.path.normcase(os.path.realpath(candidate))
        if (directory == here or directory == top
                or directory.startswith(top + os.sep)):
            return None, True
    return path, False


@functools.lru_cache(maxsize=None)
def _git_supports_read_options(git):
    try:
        probe = subprocess.run([git] + GIT_READ_OPTIONS + ["version"],
                               capture_output=True)
    except OSError:
        return False
    return probe.returncode == 0


def _git_command(git, root, *args):
    return [git] + GIT_READ_OPTIONS + ["-C", str(root)] + list(args)


def _git_failure(reason):
    """A git-mode FileSet that makes validation fail. The reason is fixed text,
    never git's stderr or a path."""
    return FileSet("git", [], {}, (), (), reason)


def _git_rev_parse(git, root, *options):
    """Output of 'git rev-parse <options>' as a path string, or None."""
    done = subprocess.run([git, "-C", str(root), "rev-parse"] + list(options),
                          capture_output=True)
    out = done.stdout[:-1] if done.stdout.endswith(b"\n") else done.stdout
    return os.fsdecode(out) if done.returncode == 0 and out else None


def _git_location_is_default(git, root, root_fd=None):
    """True when git reads the checkout's own repository and index. The
    validator never reads os.environ, so instead of scrubbing inherited GIT_DIR,
    GIT_INDEX_FILE and similar variables it asks git where it is looking and
    refuses to run when that is not <root>/.git and its own index."""
    try:
        git_dir = _git_rev_parse(git, root, "--absolute-git-dir")
        index = _git_rev_parse(git, root, "--git-path", "index")
        if git_dir is None or index is None:
            return False
        expected = os.path.join(str(root), ".git")
        if os.path.isfile(expected):
            data = safe_read(root, expected, root_fd)
            line = data.split(b"\n", 1)[0].decode("utf-8", "replace").strip()
            if not line.startswith("gitdir:"):
                return False
            expected = os.path.join(str(root), line[len("gitdir:"):].strip())
        same = lambda a, b: (os.path.normcase(os.path.realpath(a))
                             == os.path.normcase(os.path.realpath(b)))
        index = os.path.join(str(root), index) if not os.path.isabs(index) else index
        return same(git_dir, expected) and same(index, os.path.join(git_dir, "index"))
    except (OSError, PathRefused):
        return False


def _git_files(root, root_fd=None):
    """FileSet of index entries plus untracked-but-not-ignored files; None when
    git is missing or root is not the top of a work tree (tree mode). Once root
    is confirmed as a work tree top, a git problem is a failure FileSet, never
    None."""
    git, refused = _resolve_git(root)
    # A .git entry (directory, or file for a linked work tree) marks a
    # checkout. Git must then be able to inspect it; tree mode is only for a
    # root with no .git entry at all.
    git_path = os.path.join(str(root), ".git")
    git_entry = os.path.lexists(git_path)
    if git is None and not refused:
        return (_git_failure("git is not available to inspect the checkout")
                if git_entry else None)
    if git_entry and is_link_or_junction(git_path):
        # Git would read metadata outside the root before check_links reports it.
        return _git_failure("the .git entry is a symbolic link or junction "
                            "and is not followed")
    uninspectable = (_git_failure("git could not inspect the checkout")
                     if git_entry else None)
    if refused:
        return (_git_failure("the git executable is inside the audited root or "
                             "the current directory and was not run")
                if git_entry else None)
    try:
        # Root discovery needs no object reads, so it runs without the read
        # options and works on any git.
        top = subprocess.run(
            [git, "-C", str(root), "rev-parse", "--show-toplevel"],
            capture_output=True)
        # Read bytes: text mode would turn a carriage return in a directory
        # name into a newline and fail on undecodable names. Remove only
        # git's final line terminator; a name may itself end in whitespace.
        raw_top = top.stdout[:-1] if top.stdout.endswith(b"\n") else top.stdout
        top_path = os.fsdecode(raw_top)
        if top.returncode != 0 or not top_path:
            return uninspectable
        if Path(top_path).resolve() != root:
            return uninspectable
    except OSError:
        return uninspectable
    if not _git_location_is_default(git, root, root_fd):
        return _git_failure("git is redirected away from the checkout's own "
                            ".git (for example by GIT_DIR or GIT_INDEX_FILE) "
                            "and was not trusted")
    if not _git_supports_read_options(git):
        return _git_failure("this git does not support the safe read options "
                            "(%s)" % " ".join(GIT_READ_OPTIONS))
    try:
        staged = subprocess.run(
            _git_command(git, root, "ls-files", "-z", "--stage"),
            capture_output=True)
        others = subprocess.run(
            _git_command(git, root, "ls-files", "-z", "--others",
                         "--exclude-standard"),
            capture_output=True)
    except OSError:
        return _git_failure("git could not be run to list the index")
    if staged.returncode != 0 or others.returncode != 0:
        return _git_failure("git failed to list the index")
    index, unmerged, links = {}, set(), set()
    # Records stay bytes until the pathname is decoded with the filesystem
    # decoder, so the string opens the file git named on any host encoding.
    for record in staged.stdout.split(b"\0"):
        if not record:
            continue
        meta, _, raw_name = record.partition(b"\t")
        fields = meta.decode("ascii", "replace").split(" ")
        if len(fields) != 3 or not raw_name:
            return _git_failure("git returned an index entry that cannot be parsed")
        name = os.fsdecode(raw_name)
        mode, oid, stage = fields
        if mode in LINK_MODES:
            links.add(name)
        if stage == "0":
            index[name] = (mode, oid)
        else:
            unmerged.add(name)
    untracked = {os.fsdecode(name) for name in others.stdout.split(b"\0") if name}
    paths = sorted(set(index) | unmerged | untracked)
    return FileSet("git", paths, index, tuple(sorted(unmerged)), tuple(sorted(links)))


def _read_blobs(root, oids, root_fd=None):
    """Map each oid to its object bytes, or to None when git cannot read it.
    Uses one 'git cat-file --batch' process. With root_fd, RootReplaced is
    raised when root is not that directory before or after git ran."""
    found = {oid: None for oid in oids}
    if not oids:
        return found
    _require_pinned_root(root, root_fd)
    git, _ = _resolve_git(root)
    if git is None:
        return found
    try:
        result = subprocess.run(
            _git_command(git, root, "cat-file", "--batch"),
            input=("\n".join(oids) + "\n").encode("ascii"), capture_output=True)
    except OSError:
        return found
    _require_pinned_root(root, root_fd)
    if result.returncode != 0:
        return found
    data, position = result.stdout, 0
    for oid in oids:
        end = data.find(b"\n", position)
        if end < 0:
            break
        header = data[position:end].split(b" ")
        position = end + 1
        if len(header) != 3:
            continue
        try:
            size = int(header[2])
        except ValueError:
            break
        found[oid] = data[position:position + size]
        position += size + 1
    return found


def publishable_files(root, root_fd=None):
    """Return the FileSet that could reach the public repository.

    In a git work tree whose top is root, that is every tracked file plus
    every untracked file that is not ignored, so a new private file is caught
    before it is staged and a force-added ignored file is caught because it
    is in the index. Anywhere else (no git, not a work tree, root inside
    another repository) every file under root counts, as it would in a release
    archive, including cache directories. A git work tree whose index cannot
    be read gives a FileSet with failure set, never tree mode. root_fd is a
    descriptor of root when the caller holds one. root is then not resolved
    again, and RootReplaced is raised when root is not that directory before
    or after git ran.
    """
    root = Path(root) if root_fd is not None else Path(root).resolve()
    _require_pinned_root(root, root_fd)
    git_set = _git_files(root, root_fd)
    _require_pinned_root(root, root_fd)
    if git_set is not None:
        return git_set
    problems = []
    paths, links = _lexical_walk(root, AUDIT_WALK_EXCLUDED, problems=problems,
                                 root_fd=root_fd)
    return FileSet("tree", paths, {}, (), tuple(links), problems=tuple(problems))


# The one template a consumer merges, per docs/repository-boundaries.md.
DISTRIBUTED_TEMPLATE = "templates/consumer-claude-guidance.md"


def distributable_files(root, prune=(), root_fd=None, problems=None, links=None):
    """Return sorted POSIX paths, relative to root, that a consumer copies,
    following the copy rules in docs/repository-boundaries.md exactly:
    DISTRIBUTED_TEMPLATE, every file in each .claude/skills/<name>/
    directory and everything under .claude/agents/. Nothing is excluded
    inside those directories, so caches, .git and ignored files count.
    Symbolic links are not followed. Directories
    named in prune (root-relative POSIX paths of recorded submodules) are not
    descended. root_fd is a descriptor of root when the caller holds one. root
    is then not resolved again, and RootReplaced is raised when root is not
    that directory. When problems is a list, the problem triples of the walks
    and of listing the skills directory are appended to it, with paths relative
    to root. When links is a list, the links the walks met, the skills
    directory when its listing is refused as a link, and, unless they lie in
    prune, the links directly in the skills directory and the first link on the
    path of the template, the skills directory or the agents directory are
    appended likewise."""
    root = Path(root) if root_fd is not None else Path(root).resolve()
    _require_pinned_root(root, root_fd)
    found = []

    def add_link(link):
        if (links is not None
                and not any(link == p or link.startswith(p + "/") for p in prune)):
            links.append(link)

    def through_link(path):
        link = _first_link(root, path)
        if link is not None:
            add_link(link)
        return link is not None

    template = root / DISTRIBUTED_TEMPLATE
    if not through_link(template) and template.is_file():
        found.append(DISTRIBUTED_TEMPLATE)
    starts = []
    skills = root / ".claude" / "skills"
    if not through_link(skills) and skills.is_dir():
        listed_links = []
        try:
            starts += [".claude/skills/%s/" % name for name
                       in list_directories(root, ".claude/skills", root_fd,
                                           listed_links)]
        except PathRefused:  # became a link after the test above
            if links is not None:
                links.append(".claude/skills")
        except OSError as exc:
            if problems is not None:
                problems.append((".claude/skills", _unlistable_message(exc),
                                 "unlistable"))
        # Also what was met before a listing failed.
        for name in listed_links:
            add_link(".claude/skills/" + name)
    agents = root / ".claude" / "agents"
    if not through_link(agents) and agents.is_dir():
        starts.append(".claude/agents/")
    for start in starts:
        if any(start.startswith(p + "/") or start == p + "/" for p in prune):
            continue
        inner = {p[len(start):] for p in prune if p.startswith(start)}
        met = []
        base = start.rstrip("/")
        names, met_links = _lexical_walk(root, (), inner, met,
                                         start=base, root_fd=root_fd)
        found += [start + name for name in names]
        if problems is not None:
            problems += [(base if relative == "." else start + relative,
                          message, kind) for relative, message, kind in met]
        if links is not None:
            links += [base if relative == "." else start + relative
                      for relative in met_links]
    _require_pinned_root(root, root_fd)
    return sorted(found)


def is_distributable_path(relative):
    """True when the repo-relative POSIX path lies in the layout a consumer
    copies (the same layout distributable_files walks on disk)."""
    parts = relative.split("/")
    if relative == DISTRIBUTED_TEMPLATE:
        return True
    if parts[:2] == [".claude", "agents"]:
        return len(parts) > 2
    return parts[:2] == [".claude", "skills"] and len(parts) > 3


MAINTAINER_FILE_NAMES = {
    "CLAUDE.md", "CLAUDE.local.md", "settings.json", "settings.local.json",
}


# -- boundary audit: private paths --------------------------------------------

PRIVATE_FILE_NAMES = {
    "CLAUDE.local.md": "personal Claude Code instructions",
    "settings.local.json": "personal Claude Code settings",
    ".env": "environment file",
    "local.properties": "local Android SDK and build configuration",
    "keystore.properties": "signing configuration",
    "google-services.json": "service credentials",
    "credentials.json": "credentials file",
    ".netrc": "credentials file",
    ".pypirc": "credentials file",
    "id_rsa": "private SSH key",
    "id_dsa": "private SSH key",
    "id_ecdsa": "private SSH key",
    "id_ed25519": "private SSH key",
}
PRIVATE_SUFFIXES = {
    ".jks": "keystore", ".keystore": "keystore", ".p12": "key store",
    ".pfx": "key store", ".pem": "key or certificate file",
    ".key": "key file", ".ppk": "private SSH key",
}
PRIVATE_DIRECTORY = "planning"
PUBLIC_CLAUDE_DIRS = {"skills", "agents"}
PUBLIC_CLAUDE_FILES = {".claude/CLAUDE.md"}  # maintainer instructions


def private_path_reason(relative):
    """Return why a POSIX path relative to the root is private-only, or None."""
    parts = relative.split("/")
    name = parts[-1]
    if name in PRIVATE_FILE_NAMES:
        return PRIVATE_FILE_NAMES[name]
    if name.startswith(".env."):
        return "environment file"
    suffix = Path(name).suffix.lower()
    if suffix in PRIVATE_SUFFIXES:
        return PRIVATE_SUFFIXES[suffix]
    if PRIVATE_DIRECTORY in parts[:-1]:
        return "planning directory"
    if relative in PUBLIC_CLAUDE_FILES:
        return None
    if parts[0] == ".claude" and (len(parts) < 3 or parts[1] not in PUBLIC_CLAUDE_DIRS):
        return ("only .claude/skills/, .claude/agents/ and .claude/CLAUDE.md "
                "are published; a product-facing hook or setting needs a "
                "deliberate rule change")
    return None


# -- boundary audit: likely secrets -------------------------------------------

_CREDENTIAL_NAME = (r"(?<![A-Za-z0-9_.-])(?:[A-Za-z0-9]+[_.-])*"
                    r"(?:password|passwd|secret|api[_-]?key"
                    r"|access[_-]?token|auth[_-]?token|client[_-]?secret"
                    r"|private[_-]?key|storePassword|keyPassword)"
                    r"(?![A-Za-z0-9_-])")
_QUOTE_OPT = "[" + chr(34) + chr(39) + "]?"
_QUOTE_CLASS = chr(34) + chr(39)
# A value is a placeholder only when a whole token has one of these forms; a
# value that merely starts with a placeholder word is still a literal.
_PLACEHOLDER_WORDS = r"[-_](?:[a-z]+|\d+)"
def _placeholder(end):
    """Negative lookahead for a whole placeholder token followed by end."""
    return (
    r"(?!(?:<[^<>\s]*>|\$\{[^{}\s]*\}|\{[^{}\s]*\}|\$[a-z_][a-z0-9_]*"
    r"|%[a-z_][\w.]*%|\*{4,}|x{4,}(?:-x{4,})*"
    r"|your(?:" + _PLACEHOLDER_WORDS + r")+"
    r"|change[-_]?me\d*"
    r"|(?:example|sample|dummy|placeholder|redacted)(?:" + _PLACEHOLDER_WORDS + r")*"
    r")(?=" + end + r"))")


_PLACEHOLDER = _placeholder(r"[" + chr(34) + chr(39) + r"\s#,;()]|$")
# Inside quotes the closing quote ends the token; ';' or ',' are value text.
_QUOTED = ("(?P<QN>[" + _QUOTE_CLASS + "])" + _placeholder(r"(?P=QN)")
           + r"(?:(?!(?P=QN))\S){8,}(?P=QN)")
_UNQUOTED = (_PLACEHOLDER + r"[^\s" + _QUOTE_CLASS + r"#,;()]{8,}(?=$|[\s,;#])")

# The private key header is assembled so that this file does not match it.
_DASHES = "-" * 5
# (rule id, description, pattern). Matched text is never printed; findings
# show a fingerprint instead.
SECRET_PATTERNS = [
    ("secret-private-key", "private key block",
     re.compile(_DASHES + r"BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY" + _DASHES)),
    ("secret-github-token", "GitHub token",
     re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{36,}|github_pat_[A-Za-z0-9_]{22,})")),
    ("secret-anthropic-key", "Anthropic API key",
     re.compile(r"sk-ant-[A-Za-z0-9_-]{20,}")),
    ("secret-aws-key-id", "AWS access key id",
     re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b")),
    ("secret-google-api-key", "Google API key",
     re.compile(r"AIza[0-9A-Za-z_-]{35}")),
    # A credential field name as the last segment of the key, with optional
    # prefix segments joined by '_', '.' or '-' (DB_PASSWORD, db.password,
    # aws-secret) and not followed by more identifier characters, then '=' or ':' and a quoted literal with matching quotes or an
    # unquoted literal, or a space and a quoted literal. Literals are 8+
    # characters with no whitespace. Placeholders pass: '<...>', '${...}',
    # '{...}', '%NAME%', '$NAME', empty values and whole placeholder tokens
    # (see _PLACEHOLDER); a value that only starts with one is reported.
    ("secret-assignment", "credential assigned a literal value",
     re.compile(_CREDENTIAL_NAME + _QUOTE_OPT + r"(?:\s*[=:]\s*(?:"
                + _QUOTED.replace("QN", "q1") + "|" + _UNQUOTED + r")|\s+"
                + _QUOTED.replace("QN", "q2") + ")",
                re.IGNORECASE)),
]
FINGERPRINT_LENGTH = 12

# (path, rule, fingerprint) -> reason. Fingerprint is the first 12 hex chars
# of sha256(matched text), printed in the finding. Path rules use fingerprint
# "". Only secret-* rules can be allowlisted. An entry suppresses exactly one
# finding: same file, same rule, same matched text; a second identical match is
# reported. An entry that suppresses nothing, covers another rule, or lacks a
# nonblank string reason is an error. Never allowlist a real secret: treat it as compromised and rotate it.
BOUNDARY_ALLOWLIST = {}


def valid_reason(reason):
    """An allowlist reason is a nonblank string; nothing else counts."""
    return isinstance(reason, str) and bool(reason.strip())


def fingerprint(text):
    data = text.encode("utf-8", errors="surrogatepass")
    return hashlib.sha256(data).hexdigest()[:FINGERPRINT_LENGTH]


class RootError(Exception):
    """The root cannot be inspected. The message names only the exception
    class, because str(exc) can hold an absolute path."""

    def __init__(self, exc):
        super().__init__("root cannot be accessed (%s)" % exc.__class__.__name__)


# RuntimeError: Path.resolve() on a link loop before Python 3.13.
ROOT_ACCESS_ERRORS = (OSError, ValueError, RuntimeError)


class Validator:
    def __init__(self, root, allowlist=None):
        try:
            self.root = Path(root).resolve()
        except ROOT_ACCESS_ERRORS as exc:
            raise RootError(exc) from None
        self.errors = []
        self.warnings = []
        self.diagnostics = []
        self.failed_checks = set()
        self.file_set = None
        self.allowlist = BOUNDARY_ALLOWLIST if allowlist is None else allowlist
        self.allowlist_used = set()
        self.incomplete_scans = set()  # publishable paths not fully scanned
        self.unwalked = set()  # links and entries the walk could not read
        self.links = []
        self.root_fd = None  # descriptor of the root while run() is active
        self.root_replaced = False  # the root path left that descriptor

    def rel(self, path):
        """Lexical POSIX path relative to the root; never resolves links. A
        path outside the root gives ".", so output never names one."""
        relative = _lexical_relative(self.root, path)
        return "." if relative is None else relative

    def contains(self, path):
        """True when path lexically lies in the root. Nothing is looked up."""
        return _lexical_relative(self.root, path) is not None

    def linked(self, path):
        """True when path is, or lies beneath, a link. Call this before any
        stat, read or open of a path under the root. A path outside the root
        is never looked up and counts as linked, so callers leave it alone."""
        if not self.contains(path):
            return True
        relative = self.rel(path)
        if any(relative == link or relative.startswith(link + "/")
               for link in self.links):
            return True
        # self.links can be incomplete (check_links failed, or a directory can
        # be entered but not listed), so every component is tested as well.
        return _any_link(self.root, path)

    def _record(self, severity, path, message, source, rule):
        """Add a diagnostic and return its "[source] path: message" string."""
        relative = self.rel(path)
        self.diagnostics.append({"ruleId": rule, "severity": severity,
                                 "source": source, "path": relative,
                                 "message": message})
        return "[%s] %s: %s" % (source, relative, message)

    def error(self, path, message, source=TOOLKIT, *, rule):
        self.errors.append(self._record("error", path, message, source, rule))

    def warn(self, path, message, source=TOOLKIT, *, rule):
        self.warnings.append(self._record("warning", path, message, source, rule))

    def read(self, path):
        if not self.contains(path):
            self.error(path, "not read because the path is outside the root",
                       rule="AAT-STRUCT-003")
            return None
        try:
            # Callers skip links; safe_read is the last guard.
            if self.linked(path):
                raise PathRefused("link")
            data = safe_read(self.root, path, self.root_fd)
            # Decoded like a text file: every line ending becomes a newline.
            return io.TextIOWrapper(io.BytesIO(data), encoding="utf-8").read()
        except PathRefused as refused:
            if refused.kind == "irregular":
                self.error(path, "not a regular file; it is not read",
                           rule="AAT-STRUCT-012")
            else:
                self.error(path, "not read because the path goes through a link",
                           rule="AAT-STRUCT-003")
            return None
        except (OSError, UnicodeDecodeError) as exc:
            # str(exc) can hold an absolute path or the undecodable bytes.
            reason = exc.__class__.__name__
            if isinstance(exc, OSError) and exc.strerror:
                reason += ": " + exc.strerror
            self.error(path, "cannot read as UTF-8 text (%s)" % reason,
                       rule="AAT-STRUCT-003")
            return None

    def walk(self):
        """Regular files under the root, without following links."""
        for relative in self.lexical_walk(self.root, WALK_EXCLUDED)[0]:
            yield self.root / relative

    def lexical_walk(self, base, exclude=()):
        """_lexical_walk that never descends into a reported link, so the
        contents of a submodule directory are not read."""
        if not self.contains(base):
            return [], []
        start = self.rel(base)
        prune = set()
        for link in self.links:
            if start == ".":
                prune.add(link)
            elif link.startswith(start + "/"):
                prune.add(link[len(start) + 1:])
        return _lexical_walk(self.root, exclude, prune, root_fd=self.root_fd,
                             start="" if start == "." else start)

    def report_walk_problems(self, problems):
        """One error for each distinct _lexical_walk problem triple."""
        for relative, message, kind in sorted(set(problems)):
            if kind == "unlistable":
                self.error(self.root / relative, message, rule="AAT-STRUCT-004")
            else:
                self.error(self.root / relative, message, rule="AAT-STRUCT-012")

    # -- individual checks -------------------------------------------------

    def check_links(self):
        """Symbolic links and submodules are reported and never followed, so
        nothing outside the repository is read or published through them."""
        found = set(self.file_set.links)
        # What the file-set walk saw as a link or could not list was never
        # scanned, even when this walk sees a regular entry or can list it.
        problems = list(self.file_set.problems)
        found.update(_lexical_walk(self.root, (), set(self.file_set.links),
                                   problems, top_exclude={".git"},
                                   root_fd=self.root_fd)[1])
        self.report_walk_problems(problems)
        self.links = sorted(found)
        self.unwalked = found | {relative for relative, _, _ in problems}
        self.report_links(self.links)

    def report_links(self, links):
        """One error for each distinct link path."""
        for relative in sorted(set(links)):
            self.error(self.root / relative,
                       "symbolic link or submodule (link: not followed; use a "
                       "regular file or directory)", rule="AAT-STRUCT-011")

    def check_required_files(self):
        for name in REQUIRED_FILES:
            path = self.root / name
            hint = REQUIRED_FILE_HINTS.get(name, REQUIRED_FILE_HINT_DEFAULT)
            if self.linked(path):  # is_file() would follow it
                self.error(path, "required file is missing; a link does not "
                           "count as the required file, so create a regular "
                           "file at this path (%s)" % hint, rule="AAT-STRUCT-010")
            elif not path.is_file():
                self.error(path, "required file is missing; create it at this "
                           "path (%s)" % hint, rule="AAT-STRUCT-010")

    def load_frontmatter(self, path, allowed_fields):
        text = self.read(path)
        if text is None:
            return None
        try:
            fm_lines, body = split_frontmatter(text)
            data = parse_simple_yaml(fm_lines)
        except FrontmatterError as exc:
            message = "frontmatter: %s" % exc
            if exc.kind == "delimiter":
                self.error(path, message, exc.source, rule="AAT-STRUCT-020")
            elif exc.kind == "duplicate":
                self.error(path, message, exc.source, rule="AAT-STRUCT-022")
            elif exc.kind == "unsupported":
                self.error(path, message, exc.source, rule="AAT-STRUCT-023")
            else:
                self.error(path, message, exc.source, rule="AAT-STRUCT-021")
            return None
        for key in sorted(set(data) - allowed_fields):
            self.error(path, "frontmatter: unknown field %s" % _field_label(key),
                       rule="AAT-STRUCT-024")
        if not body.strip():
            self.error(path, "body is empty; instructions are required",
                       rule="AAT-STRUCT-025")
        return data, text

    def check_skills(self):
        """Return the set of skill directory names under .claude/skills, or
        None when that directory is a link or cannot be listed."""
        return self._check_skills_in(self.root / ".claude" / "skills")

    def _check_skills_in(self, skills_dir):
        """check_skills for one skills directory (.claude/skills or a pack's)."""
        names = set()
        if self.linked(skills_dir):
            return None
        if not skills_dir.is_dir():
            return names
        try:
            found = list_directories(self.root, self.rel(skills_dir), self.root_fd)
            skill_dirs = [skills_dir / name for name in found
                          if not self.linked(skills_dir / name)]
        except (OSError, PathRefused):
            self.error(skills_dir, "directory cannot be listed; the audit is "
                       "incomplete", rule="AAT-STRUCT-004")
            return None
        for skill_dir in skill_dirs:
            skill_file = skill_dir / "SKILL.md"
            if self.linked(skill_file):
                continue
            if not skill_file.is_file():
                self.error(skill_dir, "skill directory has no SKILL.md; create "
                           "SKILL.md in it (%s) or remove the directory"
                           % _SKILL_HINT, rule="AAT-STRUCT-028")
                continue
            names.add(skill_dir.name)
            loaded = self.load_frontmatter(skill_file, SKILL_FIELDS)
            if loaded is None:
                continue
            data, text = loaded
            name = data.get("name")
            if not name or not isinstance(name, str):
                self.error(skill_file, "frontmatter: 'name' is required by this toolkit",
                           rule="AAT-STRUCT-030")
            else:
                problem = claude_skill_name_problem(name)
                if problem:
                    self.error(skill_file,
                               "frontmatter: Claude Code refuses a skill name "
                               "with a %s" % problem, CLAUDE, rule="AAT-STRUCT-031")
                if not NAME_RE.match(name):
                    self.error(skill_file,
                               "frontmatter: 'name' must be lowercase letters, "
                               "digits and single hyphens", rule="AAT-STRUCT-032")
                if len(name) > SKILL_NAME_MAX:
                    self.error(skill_file,
                               "frontmatter: 'name' is %d characters; the Agent "
                               "Skills specification allows at most %d"
                               % (len(name), SKILL_NAME_MAX), rule="AAT-STRUCT-033")
                if name != skill_dir.name:
                    self.error(skill_file,
                               "frontmatter: 'name' does not match directory '%s'"
                               % skill_dir.name, rule="AAT-STRUCT-034")
            description = data.get("description")
            if not description or not isinstance(description, str):
                self.error(skill_file, "frontmatter: 'description' is required by this toolkit",
                           rule="AAT-STRUCT-035")
            else:
                if len(description) > SKILL_DESCRIPTION_MAX:
                    self.error(skill_file,
                               "frontmatter: 'description' is %d characters; the "
                               "Agent Skills specification allows at most %d"
                               % (len(description), SKILL_DESCRIPTION_MAX),
                               rule="AAT-STRUCT-036")
                listing = len(description) + len(str(data.get("when_to_use", "")))
                if listing > SKILL_LISTING_LIMIT:
                    self.error(skill_file,
                               "frontmatter: description plus when_to_use is %d "
                               "characters; the skill listing truncates at %d"
                               % (listing, SKILL_LISTING_LIMIT), CLAUDE,
                               rule="AAT-STRUCT-037")
            if "allowed-tools" in data:
                declared = set(SKILL_DECLARED_TOOLS)
                if isinstance(name, str):
                    declared |= {tool for tool, reason
                                 in SKILL_TOOL_EXCEPTIONS.get(name, {}).items()
                                 if isinstance(reason, str) and reason.strip()}
                self._check_tool_permissions(skill_file, data["allowed-tools"], declared,
                                            "read-only (Read, Glob, Grep); an extra "
                                            "tool needs a written reason in "
                                            "SKILL_TOOL_EXCEPTIONS")
            self._check_skill_shell_commands(skill_file, data, text)
            line_count = len(text.splitlines())
            if line_count > SKILL_MAX_LINES:
                self.warn(skill_file, "%d lines; documentation recommends under %d"
                          % (line_count, SKILL_MAX_LINES), CLAUDE,
                          rule="AAT-STRUCT-038")
            self.check_skill_resources_linked(skill_dir, skill_file, text)
        return names

    def _check_skill_shell_commands(self, skill_file, data, text):
        """Every shell command a skill names is pre-approved by a Bash entry
        in allowed-tools, or the skill carries the full caller note
        (SKILL_CALLER_NOTE_RE) that matches its allowed-tools and says the
        caller runs the remaining commands, so its frontmatter matches its
        instructions."""
        entries = (tool_permission_entries(data["allowed-tools"])
                   if "allowed-tools" in data else None)
        bash = [entry for entry in entries or []
                if entry == "Bash" or entry.startswith("Bash(")]
        uncovered = [(number, command) for number, command in shell_commands(text)
                     if not bash_entries_cover(bash, command)]
        if not uncovered:
            return
        number, command = uncovered[0]
        problem = self._caller_note_problem(" ".join(text.split()), entries, bash)
        if problem:
            self.error(skill_file,
                       "line %d: names a shell command (fingerprint %s) that "
                       "allowed-tools "
                       "does not pre-approve, and %s; add a scoped Bash entry that "
                       "covers it, with a written reason in SKILL_TOOL_EXCEPTIONS, "
                       "or state '%s by this skill: ...' and that the caller runs "
                       "each shell command named below in the invoking session, "
                       "through the normal permission prompt, and records its "
                       "exit code" % (number, fingerprint(command), problem,
                                     SKILL_CALLER_RUNS_MARKER),
                       rule="AAT-STRUCT-114")

    @staticmethod
    def _caller_note_problem(flat, entries, bash):
        """None when flat (the skill text, whitespace collapsed) holds a caller
        note consistent with the allowed-tools entries, else why not."""
        if SKILL_CALLER_RUNS_MARKER not in flat:
            return "the skill has no caller note"
        notes = list(SKILL_CALLER_NOTE_RE.finditer(flat))
        if not notes:
            return ("the caller note is incomplete: it must say which tools "
                    "allowed-tools pre-approves and that the caller runs each "
                    "shell command through the normal permission prompt and "
                    "records its exit code")
        for note in notes:
            if note.group("bash") is not None:
                if bash and set(_tool_list(note.group("bash"))) == set(bash) \
                        and note.group("scoped"):
                    return None
            elif bash:
                continue
            elif note.group("tools") is not None:
                if entries is not None and set(_tool_list(note.group("tools"))) == set(entries):
                    return None
            elif entries is None:
                return None
        if bash:
            return ("the caller note does not name the scoped Bash entries "
                    "(fingerprints %s) and say the caller runs the commands they "
                    "do not cover" % ", ".join(fingerprint(entry) for entry in bash))
        return ("the caller note does not match allowed-tools (%s)"
                % ("fingerprints " + ", ".join(fingerprint(entry) for entry in entries)
                   if entries else "none" if entries is not None else "not declared"))

    def check_skill_resources_linked(self, skill_dir, skill_file, text):
        """Every supporting file must be reachable from SKILL.md by a link."""
        linked = set()
        for _, target in self.iter_links(text):
            target = url_unquote(target.split("#", 1)[0])
            if target and not SCHEME_RE.match(target):
                linked.add(os.path.normpath(str(skill_file.parent / target)))
        for relative in self.lexical_walk(skill_dir)[0]:
            path = skill_dir / relative
            if path != skill_file and os.path.normpath(str(path)) not in linked:
                self.error(path, "supporting file is not linked from SKILL.md",
                           rule="AAT-STRUCT-039")

    def check_agents(self, skill_names):
        """skill_names is None when check_skills failed or the skills are
        unknown; preloaded skills then cannot be judged and are not reported
        as missing."""
        self._check_agents_in(skill_names, self.root / ".claude" / "agents",
                              ".claude/skills/")

    def _check_agents_in(self, skill_names, agents_dir, skills_label):
        """check_agents for one agents directory (.claude/agents or a
        pack's), with the skills its agents may preload."""
        if self.linked(agents_dir) or not agents_dir.is_dir():
            return
        seen = {}
        for relative in self.lexical_walk(agents_dir)[0]:
            if not relative.endswith(".md"):
                continue
            agent_file = agents_dir / relative
            loaded = self.load_frontmatter(agent_file, AGENT_FIELDS)
            if loaded is None:
                continue
            data, _ = loaded
            name = data.get("name")
            if not name or not isinstance(name, str):
                self.error(agent_file, "frontmatter: 'name' is required", CLAUDE,
                           rule="AAT-STRUCT-040")
            else:
                if len(name) > AGENT_NAME_LIMIT or name.startswith("-") or ":" in name:
                    self.error(agent_file,
                               "frontmatter: name must be at most %d characters, "
                               "not start with '-' and not contain ':'" % AGENT_NAME_LIMIT,
                               CLAUDE, rule="AAT-STRUCT-041")
                if not NAME_RE.match(name):
                    self.error(agent_file,
                               "frontmatter: 'name' must be lowercase letters, "
                               "digits and single hyphens", rule="AAT-STRUCT-042")
                if name != agent_file.stem:
                    self.error(agent_file,
                               "frontmatter: 'name' does not match file name '%s'"
                               % agent_file.stem, rule="AAT-STRUCT-043")
                if name in seen:
                    self.error(agent_file, "frontmatter: 'name' is also used by %s"
                               % self.rel(seen[name]), rule="AAT-STRUCT-071")
                seen.setdefault(name, agent_file)
            description = data.get("description")
            if not description or not isinstance(description, str):
                self.error(agent_file, "frontmatter: 'description' is required", CLAUDE,
                           rule="AAT-STRUCT-044")
            if "tools" in data and not _as_list(data["tools"]):
                self.error(agent_file, "frontmatter: 'tools' is present but empty",
                           rule="AAT-STRUCT-045")
            if "tools" not in data:
                self.error(agent_file,
                           "frontmatter: 'tools' is required by this toolkit; "
                           "without it the agent inherits every tool available "
                           "to subagents", rule="AAT-STRUCT-045")
            else:
                allowed = set(AGENT_READ_ONLY_TOOLS)
                if isinstance(name, str):
                    allowed |= {tool for tool, reason
                                in AGENT_TOOL_EXCEPTIONS.get(name, {}).items()
                                if isinstance(reason, str) and reason.strip()}
                for tool in _as_list(data["tools"]):
                    if tool not in allowed:
                        self.error(agent_file,
                                   "frontmatter: tools entry (fingerprint %s) is "
                                   "not read-only (Read, Glob, Grep); an extra "
                                   "tool needs a written reason in "
                                   "AGENT_TOOL_EXCEPTIONS" % fingerprint(tool),
                                   rule="AAT-STRUCT-046")
            for key in sorted(AGENT_PLUGIN_IGNORED_FIELDS):
                if key in data:
                    self.error(agent_file,
                               "frontmatter: '%s' is ignored by Claude Code for "
                               "plugin subagents; this toolkit ships its agents "
                               "through the plugin" % key, rule="AAT-STRUCT-047")
            for skill in _as_list(data.get("skills", [])):
                if skill_names is not None and skill not in skill_names:
                    self.error(agent_file,
                               "frontmatter: preloaded skill (fingerprint %s) does "
                               "not exist under %s" % (fingerprint(skill), skills_label),
                               rule="AAT-STRUCT-048")

    def _check_tool_permissions(self, path, value, declared, expectation):
        """Report every allowed-tools entry outside the declared set. The
        entry itself is never printed, only a fingerprint."""
        for tool in tool_permission_entries(value):
            if tool not in declared:
                self.error(path, "frontmatter: allowed-tools entry (fingerprint %s) "
                           "is not a declared tool permission; it must be %s"
                           % (fingerprint(tool), expectation), rule="AAT-STRUCT-113")

    def check_commands(self):
        """Plugin command files: top-level Markdown with frontmatter, a
        description, a conventional name and declared tool permissions."""
        commands_dir = self.root / COMMANDS_DIR
        if self.linked(commands_dir) or not commands_dir.is_dir():
            return
        for relative in self.lexical_walk(commands_dir)[0]:
            command_file = commands_dir / relative
            if "/" in relative or not relative.endswith(".md"):
                self.error(command_file, "%s/ holds only top-level Markdown command "
                           "files" % COMMANDS_DIR, rule="AAT-STRUCT-110")
                continue
            stem = relative[:-len(".md")]
            if not NAME_RE.match(stem):
                self.error(command_file, "command file name must be lowercase "
                           "letters, digits and single hyphens", rule="AAT-STRUCT-112")
            loaded = self.load_frontmatter(command_file, COMMAND_FIELDS)
            if loaded is None:
                continue
            data, _ = loaded
            description = data.get("description")
            if not description or not isinstance(description, str):
                self.error(command_file, "frontmatter: 'description' is required by "
                           "this toolkit", rule="AAT-STRUCT-111")
            if "allowed-tools" in data:
                self._check_tool_permissions(
                    command_file, data["allowed-tools"], COMMAND_DECLARED_TOOLS,
                    "Read, Glob, Grep or a read-only aat subcommand (%s) run from "
                    "the plugin root" % ", ".join(COMMAND_AAT_SUBCOMMANDS))

    def _manifest_path(self, manifest, key, value):
        """Resolve a manifest path value; report and return None when it is
        not a './' string, has '..', leaves the root or crosses a link."""
        if not isinstance(value, str) or not value.startswith("./"):
            self.error(manifest, "'%s' path must be a string starting with './'"
                       % key, CLAUDE, rule="AAT-STRUCT-064")
            return None
        if ".." in value.replace("\\", "/").split("/"):
            self.error(manifest, "'%s' path must not contain '..'" % key,
                       rule="AAT-STRUCT-015")
            return None
        if "\x00" in value:
            self.error(manifest, "'%s' path contains a null character" % key,
                       rule="AAT-STRUCT-064")
            return None
        path = Path(os.path.normpath(str(self.root / value)))
        if not _inside(path, self.root) or path == self.root:
            self.error(manifest, "'%s' path leaves the repository" % key,
                       rule="AAT-STRUCT-015")
            return None
        if self.linked(path):
            self.error(manifest, "'%s' path goes through a link" % key,
                       rule="AAT-STRUCT-016")
            return None
        return path

    def _load_manifest_json(self, manifest):
        """Read a JSON manifest. Return the object, or None after reporting a
        duplicate key or constant (toolkit), invalid JSON or a non-object
        (claude). A missing or linked file returns None silently;
        check_required_files reports it."""
        if self.linked(manifest) or not manifest.is_file():
            return None
        text = self.read(manifest)
        if text is None:
            return None

        def reject_duplicates(pairs):
            seen = set()
            for key, _ in pairs:
                if key in seen:
                    raise _ManifestJsonError(
                        "duplicate JSON object key %s" % _field_label(key))
                seen.add(key)
            return dict(pairs)

        def reject_constant(constant):
            raise _ManifestConstantError(
                "JSON constant %s is not allowed" % constant)

        try:
            data = json.loads(text, object_pairs_hook=reject_duplicates,
                              parse_constant=reject_constant)
        except _ManifestConstantError as problem:
            self.error(manifest, str(problem), rule="AAT-STRUCT-052")
            return None
        except _ManifestJsonError as problem:
            self.error(manifest, str(problem), rule="AAT-STRUCT-051")
            return None
        except ValueError:
            self.error(manifest, "not valid JSON", CLAUDE, rule="AAT-STRUCT-050")
            return None
        if not isinstance(data, dict):
            self.error(manifest, "must be a JSON object", CLAUDE,
                       rule="AAT-STRUCT-050")
            return None
        return data

    def check_plugin_manifest(self):
        manifest = self.root / ".claude-plugin" / "plugin.json"
        data = self._load_manifest_json(manifest)
        if data is None:
            return
        name = data.get("name")
        if not isinstance(name, str) or not name.strip():
            self.error(manifest, "'name' is required", CLAUDE, rule="AAT-STRUCT-053")
        elif not NAME_RE.fullmatch(name):
            self.error(manifest, "'name' must be lowercase letters, digits and "
                       "single hyphens", rule="AAT-STRUCT-070")
        # Toolkit convention: a prefix check for 'https://' only. The value
        # is not parsed as a URL.
        for key in ("homepage", "repository"):
            if key in data and (not isinstance(data[key], str)
                                or not data[key].startswith("https://")):
                self.error(manifest, "'%s' must be a string starting with "
                           "'https://'" % key, rule="AAT-STRUCT-056")
        for key in ("version", "description", "license"):
            value = data.get(key)
            if not isinstance(value, str) or not value.strip():
                self.error(manifest, "'%s' is required by this toolkit" % key,
                           rule="AAT-STRUCT-054")
        author = data.get("author")
        if (not isinstance(author, dict) or not isinstance(author.get("name"), str)
                or not author["name"].strip()):
            self.error(manifest, "'author' must be an object with a nonblank "
                       "'name'", rule="AAT-STRUCT-055")
        for key in sorted(data):
            if key in MANIFEST_PERMISSION_KEYS:
                self.error(manifest, "'%s' would grant tool permissions to the "
                           "whole plugin; declare tools per skill, agent or "
                           "command instead" % key, rule="AAT-STRUCT-113")
            elif key in MANIFEST_UNSHIPPED:
                self.error(manifest, "'%s' is not shipped in this toolkit" % key,
                           rule="AAT-STRUCT-057")
            elif key in MANIFEST_FORBIDDEN:
                self.error(manifest, "'%s' is not allowed (see "
                           "docs/compatibility.md)" % key, rule="AAT-STRUCT-058")
            elif key not in MANIFEST_KEYS:
                self.error(manifest, "unknown key %s" % _field_label(key),
                           rule="AAT-STRUCT-059")

        if "skills" not in data:
            self.error(manifest, "'skills' is required by this toolkit and "
                       "must be '%s'" % MANIFEST_SKILLS_PATH, rule="AAT-STRUCT-054")
        else:
            path = self._manifest_path(manifest, "skills", data["skills"])
            if path is not None:
                if data["skills"] != MANIFEST_SKILLS_PATH:
                    self.error(manifest, "'skills' must be '%s'"
                               % MANIFEST_SKILLS_PATH, rule="AAT-STRUCT-060")
                if not path.is_dir():
                    self.error(manifest, "'skills' path is not a directory",
                               rule="AAT-STRUCT-083")
        listed = set()
        if "agents" not in data:
            self.error(manifest, "'agents' is required by this toolkit",
                       rule="AAT-STRUCT-054")
        else:
            entries = data["agents"]
            if not isinstance(entries, list):
                self.error(manifest, "'agents' must be a list of './' paths "
                           "(toolkit convention)", rule="AAT-STRUCT-061")
                entries = []
            for entry in entries:
                path = self._manifest_path(manifest, "agents", entry)
                if path is None:
                    continue
                if entry in listed:
                    self.error(manifest, "duplicate 'agents' entry",
                               rule="AAT-STRUCT-072")
                listed.add(entry)
                relative = entry[len(MANIFEST_AGENTS_PREFIX):]
                if (not entry.startswith(MANIFEST_AGENTS_PREFIX) or "/" in relative
                        or not relative.endswith(".md")):
                    self.error(manifest, "'agents' entries must be .md files "
                               "directly under %s" % MANIFEST_AGENTS_PREFIX,
                               rule="AAT-STRUCT-062")
                if not path.is_file():
                    self.error(manifest, "'agents' entry does not exist",
                               rule="AAT-STRUCT-083")
        commands_dir = self.root / COMMANDS_DIR
        has_commands = not self.linked(commands_dir) and commands_dir.is_dir()
        if "commands" in data:
            path = self._manifest_path(manifest, "commands", data["commands"])
            if path is not None:
                if data["commands"] != MANIFEST_COMMANDS_PATH:
                    self.error(manifest, "'commands' must be '%s'"
                               % MANIFEST_COMMANDS_PATH, rule="AAT-STRUCT-060")
                if not path.is_dir():
                    self.error(manifest, "'commands' path is not a directory",
                               rule="AAT-STRUCT-083")
        elif has_commands:
            self.error(manifest, "'commands' is required by this toolkit when "
                       "%s/ exists and must be '%s'"
                       % (COMMANDS_DIR, MANIFEST_COMMANDS_PATH), rule="AAT-STRUCT-054")
        agents_dir = self.root / ".claude" / "agents"
        if not self.linked(agents_dir) and agents_dir.is_dir():
            for relative in self.lexical_walk(agents_dir)[0]:
                if "/" not in relative and relative.endswith(".md"):
                    if MANIFEST_AGENTS_PREFIX + relative not in listed:
                        self.error(agents_dir / relative,
                                   "agent file is not listed in the plugin "
                                   "manifest 'agents'", rule="AAT-STRUCT-084")

    def check_marketplace(self):
        manifest = self.root / ".claude-plugin" / "marketplace.json"
        data = self._load_manifest_json(manifest)
        if data is None:
            return

        def nonblank(value):
            return isinstance(value, str) and bool(value.strip())

        def unknown_keys(obj, allowed):
            for key in sorted(obj):
                if key not in allowed:
                    self.error(manifest, "unknown key %s" % _field_label(key),
                               rule="AAT-STRUCT-059")

        unknown_keys(data, {"name", "description", "owner", "plugins"})
        name = data.get("name")
        if not nonblank(name):
            self.error(manifest, "'name' is required", CLAUDE, rule="AAT-STRUCT-053")
        elif not NAME_RE.fullmatch(name):
            self.error(manifest, "'name' must be lowercase letters, digits and "
                       "single hyphens", rule="AAT-STRUCT-070")
        if "description" in data and not nonblank(data["description"]):
            self.error(manifest, "'description' must be a nonblank string",
                       rule="AAT-STRUCT-054")
        owner = data.get("owner")
        if not isinstance(owner, dict) or not nonblank(owner.get("name")):
            self.error(manifest, "'owner' must be an object with a nonblank "
                       "'name'", CLAUDE, rule="AAT-STRUCT-055")
        if isinstance(owner, dict):
            unknown_keys(owner, {"name"})
        plugins = data.get("plugins")
        if not isinstance(plugins, list):
            self.error(manifest, "'plugins' must be a list", CLAUDE,
                       rule="AAT-STRUCT-061")
            return
        if len(plugins) != 1:
            self.error(manifest, "'plugins' must list exactly one plugin "
                       "(toolkit convention)", rule="AAT-STRUCT-063")

        plugin_name = None
        plugin_json = self.root / ".claude-plugin" / "plugin.json"
        try:
            if not self.linked(plugin_json) and plugin_json.is_file():
                loaded = json.loads(self.read(plugin_json) or "")
                if isinstance(loaded, dict):
                    plugin_name = loaded.get("name")
        except (ValueError, RecursionError):
            pass  # check_plugin_manifest reports it

        for entry in plugins:
            if not isinstance(entry, dict):
                self.error(manifest, "each 'plugins' entry must be an object",
                           CLAUDE, rule="AAT-STRUCT-061")
                continue
            unknown_keys(entry, {"name", "source", "description"})
            entry_name = entry.get("name")
            if not nonblank(entry_name):
                self.error(manifest, "plugin entry 'name' is required", CLAUDE,
                           rule="AAT-STRUCT-053")
            elif plugin_name is not None and entry_name != plugin_name:
                self.error(manifest, "plugin entry 'name' must equal the "
                           "plugin.json 'name'", rule="AAT-STRUCT-085")
            if "description" not in entry:
                self.error(manifest, "plugin entry 'description' is required "
                           "by this toolkit", rule="AAT-STRUCT-054")
            elif not nonblank(entry["description"]):
                self.error(manifest, "plugin entry 'description' must be a "
                           "nonblank string", rule="AAT-STRUCT-054")
            if "source" not in entry:
                self.error(manifest, "plugin entry 'source' is required",
                           CLAUDE, rule="AAT-STRUCT-054")
                continue
            source = entry["source"]
            if not isinstance(source, str):
                self.error(manifest, "plugin entry 'source' must be './', as a "
                           "string (the repository-root plugin)",
                           rule="AAT-STRUCT-064")
                continue
            usable = True
            if not source.startswith("./"):
                self.error(manifest, "plugin entry 'source' must start with "
                           "'./'", CLAUDE, rule="AAT-STRUCT-064")
                usable = False
            if ".." in source.replace("\\", "/").split("/"):
                self.error(manifest, "plugin entry 'source' must not contain "
                           "'..'", CLAUDE, rule="AAT-STRUCT-015")
                usable = False
            if "\x00" in source:
                self.error(manifest, "plugin entry 'source' contains a null "
                           "character", rule="AAT-STRUCT-064")
                usable = False
            if source != "./":
                self.error(manifest, "plugin entry 'source' must be './' (the "
                           "repository-root plugin)", rule="AAT-STRUCT-060")
            if not usable:
                continue
            path = Path(os.path.normpath(str(self.root / source)))
            source_json = path / ".claude-plugin" / "plugin.json"
            if not _inside(path, self.root):
                self.error(manifest, "plugin entry 'source' leaves the "
                           "repository", rule="AAT-STRUCT-015")
            elif self.linked(path):
                self.error(manifest, "plugin entry 'source' goes through a "
                           "link", rule="AAT-STRUCT-016")
            elif self.linked(source_json) or not source_json.is_file():
                # A link does not count, and is_file() would follow it.
                self.error(manifest, "plugin entry 'source' does not contain "
                           ".claude-plugin/plugin.json", rule="AAT-STRUCT-083")

    def check_duplicate_components(self):
        """One canonical copy of each component. Duplicate agent names are
        reported by check_agents; a skill name equals its directory name
        (check_skills), so no separate skill-name check is needed. A
        CLAUDE.md at the plugin root is also an error (toolkit rule)."""
        root_claude = self.root / "CLAUDE.md"
        if self.linked(root_claude) or root_claude.exists():
            self.error(root_claude, "CLAUDE.md at the plugin root is not "
                       "loaded and claude plugin validate warns; keep "
                       "maintainer instructions in .claude/CLAUDE.md",
                       rule="AAT-STRUCT-073")
        for name in ("skills", "agents"):
            path = self.root / name
            if self.linked(path) or path.is_dir():
                self.error(path, "top-level directory duplicates "
                           ".claude/%s/; keep one canonical copy" % name,
                           rule="AAT-STRUCT-074")
        for path in self.walk():
            if path.name == "SKILL.md":
                parts = self.rel(path).split("/")
                if not ((len(parts) == 4 and parts[:2] == [".claude", "skills"])
                        or (len(parts) == 5 and parts[0] == packs.PACKS_DIR
                            and parts[2] == "skills")):
                    self.error(path, "SKILL.md outside .claude/skills/<name>/ or "
                               "packs/<pack-id>/skills/<name>/", rule="AAT-STRUCT-029")

    def iter_links(self, text):
        for number, line in enumerate(strip_code(text), start=1):
            for match in LINK_RE.finditer(line):
                yield number, match.group(1).strip("<>").strip()

    def check_markdown(self):
        skills_dir = self.root / ".claude" / "skills"
        claude_dir = self.root / ".claude"
        packs_dir = self.root / packs.PACKS_DIR
        commands_dir = self.root / COMMANDS_DIR
        plugin_text_dirs = (skills_dir, claude_dir / "agents", commands_dir, packs_dir)
        for path in self.walk():
            if path.suffix.lower() != ".md":
                continue
            text = self.read(path)
            if text is None:
                continue

            reusable = (REUSABLE_PATTERNS if _inside(path, claude_dir) or _inside(path, packs_dir)
                        else [])
            for number, line in enumerate(text.splitlines(), start=1):
                for pattern, message in PORTABILITY_PATTERNS:
                    if pattern.search(line):
                        self.error(path, "line %d: %s" % (number, message),
                                   rule="AAT-STRUCT-086")
                for pattern, message in reusable:
                    if pattern.search(line):
                        self.error(path, "line %d: %s" % (number, message),
                                   rule="AAT-STRUCT-087")

            if any(_inside(path, base) for base in plugin_text_dirs):
                form = ('python3 "${CLAUDE_PLUGIN_ROOT}/scripts/aat.py"'
                        if _inside(path, commands_dir)
                        else "python3 -I -B <toolkit>/scripts/aat.py")
                for number in bare_aat_lines(text):
                    self.error(path, "line %d: bare 'aat' invocation; no aat command "
                               "is installed, write '%s <subcommand>'" % (number, form),
                               rule="AAT-STRUCT-115")

            boundary = None
            if _inside(path, skills_dir):
                relative = path.relative_to(skills_dir)
                if len(relative.parts) > 1:
                    boundary = skills_dir / relative.parts[0]
            elif _inside(path, packs_dir):
                relative = path.relative_to(packs_dir).parts
                if len(relative) > 3 and relative[1] == "skills":
                    boundary = packs_dir / relative[0] / "skills" / relative[2]

            for number, target in self.iter_links(text):
                # The target is never printed; it may name something private.
                where = "(link target fingerprint %s)" % fingerprint(target)
                if DRIVE_RE.match(target) or target.startswith(("/", "\\")):
                    self.error(path, "line %d: absolute link %s" % (number, where),
                               rule="AAT-STRUCT-014")
                    continue
                if target.startswith("#") or SCHEME_RE.match(target):
                    continue
                file_part = url_unquote(target.split("#", 1)[0])
                if not file_part:
                    continue
                # Judged by where the link lexically points; symbolic links
                # on the way are not followed.
                destination = Path(os.path.normpath(str(path.parent / file_part)))
                if not _inside(destination, self.root):
                    self.error(path, "line %d: link leaves the repository %s"
                               % (number, where), rule="AAT-STRUCT-013")
                elif boundary is not None and not _inside(destination, boundary):
                    self.error(path,
                               "line %d: link leaves the skill directory, so it "
                               "would break when the skill is copied %s"
                               % (number, where), rule="AAT-STRUCT-082")
                elif self.linked(destination):
                    # check_links reports the link itself.
                    continue
                else:
                    # Not exists(): on Python 3.14 it is False for a target
                    # that cannot be reached, which is not a missing one.
                    try:
                        os.lstat(destination)
                    except (FileNotFoundError, NotADirectoryError):
                        self.error(path, "line %d: broken link %s" % (number, where),
                                   rule="AAT-STRUCT-080")
                    except (OSError, ValueError) as exc:
                        reason = exc.__class__.__name__
                        if isinstance(exc, OSError) and exc.strerror:
                            reason += ": " + exc.strerror
                        self.error(path, "line %d: link target cannot be checked "
                                   "(%s) %s" % (number, reason, where),
                                   rule="AAT-STRUCT-081")

    def check_no_android_project(self):
        for path in self.walk():
            # walk() yields regular files only, so nothing is stat'ed here.
            if path.name in ANDROID_PROJECT_FILES:
                self.error(path,
                           "Android/Gradle project file found; the toolkit must "
                           "not bundle an application", rule="AAT-STRUCT-090")

    # -- boundary audit ----------------------------------------------------
    # Every rule here is a toolkit convention; no Claude Code documentation
    # states them. Each message carries a boundary rule name in parentheses.

    def allowlisted(self, relative, rule, matched):
        """True when an unused allowlist entry covers this finding; the entry
        is then used up. Only secret-* rules can be allowlisted."""
        key = (relative, rule, fingerprint(matched))
        if (rule.startswith("secret-") and key not in self.allowlist_used
                and valid_reason(self.allowlist.get(key))):
            self.allowlist_used.add(key)
            return True
        return False

    def check_private_paths(self):
        for relative in self.file_set.paths:
            reason = private_path_reason(relative)
            if reason:
                self.error(self.root / relative,
                           "private-only path (private-path: %s)" % reason,
                           rule="AAT-STRUCT-091")

    def check_index(self):
        for relative in self.file_set.unmerged:
            self.error(self.root / relative,
                       "unmerged index entry (index: resolve the conflict first)",
                       rule="AAT-STRUCT-092")

    def read_working_copy(self, relative):
        """Bytes of the working-tree file, or None when it is missing, not a
        regular file or unreadable. Never follows a symbolic link, including
        one on any parent directory (check_links has already reported it).
        Unless the file is missing, None marks the path's scan incomplete."""
        path = os.path.join(str(self.root), *relative.split("/"))
        try:
            if not self.contains(path):
                raise PathRefused("outside")
            # linked lstats every actual component from the root rather than
            # comparing spellings with recorded links: a case-insensitive
            # filesystem lets docs/swapdir name the junction recorded as
            # docs/SWAPDIR. safe_read is the last guard.
            if self.linked(path):
                raise PathRefused("link")
            return safe_read(self.root, path, self.root_fd)
        except PathRefused as refused:
            self.incomplete_scans.add(relative)
            # Silent only for what check_links reported: an entry swapped
            # since then must not go unscanned without a finding.
            if not self.reported_unreadable(relative):
                if refused.kind == "irregular":
                    self.error(path, "not a regular file; it is not read",
                               rule="AAT-STRUCT-012")
                else:
                    self.error(path, "working copy is not read because the path "
                               "goes through a link or leaves the root",
                               rule="AAT-STRUCT-003")
            return None
        except (FileNotFoundError, NotADirectoryError):
            return None  # absent working copy: a staged-only file is fine
        except OSError:
            # Redacted: the rule and path only, never the exception text.
            self.incomplete_scans.add(relative)
            self.error(self.root / relative,
                       "working copy cannot be read (read: the file was not "
                       "scanned)", rule="AAT-STRUCT-003")
            return None

    def reported_unreadable(self, relative):
        """True when check_links reported the path or a directory above it.
        Case is ignored, as a case-insensitive filesystem would."""
        folded = relative.casefold()
        bases = {base.casefold() for base in self.unwalked.union(self.links)}
        return any(base == "." or folded == base or folded.startswith(base + "/")
                   for base in bases)

    def check_secrets(self):
        """Scan the staged blob (git mode) and the working copy of every
        publishable path. A finding is reported once even when both copies
        hold it."""
        index = self.file_set.index or {}
        oids = sorted({oid for mode, oid in index.values() if mode in REGULAR_FILE_MODES})
        blobs = _read_blobs(self.root, oids, self.root_fd) if oids else {}
        # The conflict stages of an unmerged path are not scanned.
        self.incomplete_scans.update(self.file_set.unmerged)
        for relative in self.file_set.paths:
            sources = []
            staged = None
            entry = index.get(relative)
            if entry is not None and entry[0] in REGULAR_FILE_MODES:
                staged = blobs.get(entry[1])
                if staged is None:
                    self.incomplete_scans.add(relative)
                    self.error(self.root / relative,
                               "staged copy cannot be read (index: the object is "
                               "missing or git failed; it was not scanned)",
                               rule="AAT-STRUCT-093")
                else:
                    sources.append(staged)
            working = self.read_working_copy(relative)
            if working is not None and working != staged:
                sources.append(working)
            self.scan_for_secrets(relative, sources)

    def scan_for_secrets(self, relative, sources):
        reported, warned, incomplete = set(), False, not sources
        for data in sources:
            try:
                text = data.decode("utf-8")
            except UnicodeDecodeError:
                if not warned:
                    self.warn(self.root / relative,
                              "not scanned for secrets (not readable as UTF-8 text)",
                              rule="AAT-STRUCT-005")
                    warned = True
                incomplete = True
                continue
            seen = {}  # occurrences counted within this source only
            for number, line in enumerate(text.splitlines(), start=1):
                for rule, description, pattern in SECRET_PATTERNS:
                    for match in pattern.finditer(line):
                        print_ = fingerprint(match.group(0))
                        base = (rule, print_)
                        seen[base] = seen.get(base, 0) + 1
                        # The nth occurrence of a rule and fingerprint in the
                        # staged and working copy is one finding wherever it
                        # sits; repeats within one copy are separate findings.
                        if (base, seen[base]) in reported:
                            continue
                        reported.add((base, seen[base]))
                        if self.allowlisted(relative, rule, match.group(0)):
                            continue
                        self.error(self.root / relative,
                                   "line %d: likely %s (%s, fingerprint %s)"
                                   % (number, description, rule, print_),
                                   rule="AAT-STRUCT-094")
        if incomplete:
            self.incomplete_scans.add(relative)

    def scan_incomplete(self, relative):
        """True when a copy of the path may exist that was not scanned, so an
        unused allowlist entry for it cannot be verified."""
        if relative in self.file_set.paths:
            return relative in self.incomplete_scans
        return any(base == "." or relative == base
                   or relative.startswith(base + "/") for base in self.unwalked)

    def check_distributable(self):
        publishable = set(self.file_set.paths)
        # Filesystem-discovered assets (catches ignored files a directory copy
        # would include) plus index paths the same layout selects (catches a
        # staged file that is missing on disk).
        selected = {p for p in publishable if is_distributable_path(p)}
        problems, links = [], []
        copied = set(distributable_files(self.root, self.links, self.root_fd,
                                         problems, links))
        # What check_links could not walk, or check_skills could not list, is
        # already reported.
        reported = self.unwalked.union(
            d["path"] for d in self.diagnostics if d["ruleId"] == "AAT-STRUCT-004")
        self.report_walk_problems(found for found in problems
                                  if found[0] not in reported)
        self.report_links(link for link in links if link not in self.links)
        for relative in sorted(selected | copied):
            parts = relative.split("/")
            if parts[-1] in MAINTAINER_FILE_NAMES:
                self.error(
                    self.root / relative,
                    "maintainer-only or private file in a distributable asset "
                    "(distributable: consumers would copy it)",
                    rule="AAT-STRUCT-095")
            if parts[:2] == [".claude", "agents"] and (
                    len(parts) != 3 or not parts[-1].endswith(".md")):
                self.error(
                    self.root / relative,
                    ".claude/agents/ holds only Markdown agent files "
                    "(distributable: no subfolders or other file types)",
                    rule="AAT-STRUCT-096")
            if relative not in publishable:
                self.error(
                    self.root / relative,
                    "would be copied with the asset but is not in the "
                    "publishable file set (distributable: ignored or untracked "
                    "files are never reviewed)", rule="AAT-STRUCT-097")

    def check_allowlist(self):
        for key in sorted(self.allowlist):
            relative, rule, print_ = key
            label = rule + (" " + print_ if print_ else "")
            if not rule.startswith("secret-"):
                self.error(self.root / relative,
                           "allowlist only covers secret-* rules (%s)" % label,
                           rule="AAT-STRUCT-098")
            elif not valid_reason(self.allowlist[key]):
                self.error(self.root / relative,
                           "allowlist entry has no reason (%s)" % label,
                           rule="AAT-STRUCT-098")
            elif (key in self.allowlist_used
                  or "check_secrets" in self.failed_checks):
                continue
            elif self.scan_incomplete(relative):
                self.error(self.root / relative,
                           "allowlist entry could not be verified (file not "
                           "fully scanned): %s" % label, rule="AAT-STRUCT-006")
            else:
                self.error(self.root / relative,
                           "stale allowlist entry (%s); it suppresses nothing" % label,
                           rule="AAT-STRUCT-099")

    def check_packs(self, core_skills):
        """Optional packs under packs/: layout, assets and manifests. A pack
        agent may preload a skill of its own pack or a core skill. Nothing
        under .claude/ or .claude-plugin/ is read through a link."""
        packs_dir = self.root / packs.PACKS_DIR
        if self.linked(packs_dir) or not packs_dir.is_dir():
            return
        try:
            pack_ids = list_directories(self.root, packs.PACKS_DIR, self.root_fd)
        except (OSError, PathRefused):
            self.error(packs_dir, "directory cannot be listed; the audit is incomplete",
                       rule="AAT-STRUCT-004")
            return
        for relative in self.lexical_walk(packs_dir)[0]:
            parts = relative.split("/")
            allowed = (len(parts) == 2 and parts[1] == packs.MANIFEST_NAME
                       or len(parts) == 3 and parts[1] == "agents" and parts[2].endswith(".md")
                       or len(parts) >= 4 and parts[1] == "skills")
            if not allowed:
                self.error(packs_dir / relative, "a pack holds only pack.json, agents/<name>.md "
                           "and skills/<name>/", rule="AAT-STRUCT-124")
        for pack_id in sorted(pack_ids):
            base = packs_dir / pack_id
            if self.linked(base):
                continue
            names = set()
            if not self.linked(base / "skills") and (base / "skills").is_dir():
                names = self._check_skills_in(base / "skills")
            known = None if names is None or core_skills is None else names | core_skills
            self._check_agents_in(known, base / "agents",
                                  "%s/%s/skills/ or .claude/skills/" % (packs.PACKS_DIR, pack_id))
        manifests, load_problems = {}, []
        for pack_id in sorted(pack_ids):
            if self.linked(packs_dir / pack_id / packs.MANIFEST_NAME):
                continue
            manifest, found = packs.load_manifest(self.root, pack_id)
            load_problems += found
            if manifest is not None:
                manifests[pack_id] = manifest
        platforms = None
        routing_file = self.root / registry.ROUTING_PATH
        if not self.linked(routing_file) and routing_file.is_file():
            try:
                platforms = inventory.parse(self.read(routing_file) or "").get("pack_platforms")
            except (inventory.InventoryError, AttributeError):
                platforms = None
        found = list(load_problems)
        for pack_id, manifest in sorted(manifests.items()):
            found += packs.check_manifest(manifest, pack_id, self.root,
                                          (platforms or {}).get(pack_id) if platforms else None)
        found += packs.check_isolation(manifests)
        core_agents = set()
        agents_dir = self.root / ".claude" / "agents"
        if not self.linked(agents_dir) and agents_dir.is_dir():
            core_agents = {r[:-len(".md")] for r in self.lexical_walk(agents_dir)[0]
                           if "/" not in r and r.endswith(".md")}
        for problem in packs.name_collisions(manifests, core_agents, core_skills or set()):
            where = self.root / problem.where
            if "also a core asset name" in problem.message:
                self.error(where, "pack: %s; a pack asset is never part of the core "
                           "install" % problem.message, rule="AAT-STRUCT-125")
            else:
                self.error(where, "pack: %s" % problem.message, rule="AAT-STRUCT-124")
        for problem in found:
            where = self.root / problem.where
            message = "pack: %s" % problem.message
            if problem.code == "permissions":
                self.error(where, message, rule="AAT-STRUCT-121")
            elif problem.code == "provenance":
                self.error(where, message, rule="AAT-STRUCT-122")
            elif problem.code == "isolation":
                self.error(where, message, rule="AAT-STRUCT-123")
            elif problem.code in ("asset", "collision"):
                self.error(where, message, rule="AAT-STRUCT-124")
            elif problem.code == "default":
                self.error(where, message, rule="AAT-STRUCT-125")
            else:
                self.error(where, message, rule="AAT-STRUCT-120")
        manifest_file = self.root / ".claude-plugin" / "plugin.json"
        if not self.linked(manifest_file) and manifest_file.is_file():
            try:
                data = json.loads(self.read(manifest_file) or "{}")
            except ValueError:
                data = None  # reported by check_plugin_manifest
            values = []
            for key in ("skills", "agents", "commands"):
                value = data.get(key) if isinstance(data, dict) else None
                values += value if isinstance(value, list) else [value]
            if any(isinstance(v, str) and v.lstrip("./").startswith(packs.PACKS_DIR + "/")
                   for v in values):
                self.error(manifest_file, "pack: the plugin manifest names a path under "
                           "packs/; packs are never part of the core install",
                           rule="AAT-STRUCT-125")
        catalog = self.root / inventory.CATALOG_PATH
        if not self.linked(catalog) and catalog.is_file():
            try:
                document = inventory.parse(self.read(catalog) or "")
            except inventory.InventoryError:
                return  # reported by check_capability_inventory
            for problem in packs.catalog_problems(document, manifests):
                where = (packs_dir / problem.where if problem.where.startswith("pack-")
                         else catalog)
                self.error(where, "pack: %s" % problem.message, rule="AAT-STRUCT-124")

    def check_capability_inventory(self):
        """Check the capability inventory when it exists. A link is reported
        by check_links and never read."""
        catalog = self.root / inventory.CATALOG_PATH
        if self.linked(catalog) or not catalog.is_file():
            return
        text = self.read(catalog)
        if text is None:
            return
        try:
            document = inventory.parse(text)
        except inventory.InventoryError as problem:
            self.error(catalog, "capability inventory: %s" % problem,
                       rule="AAT-STRUCT-100")
            return

        def exists(relative):
            target = self.root / relative
            if self.linked(target):
                return True  # never followed; reported as a link (AAT-STRUCT-011)
            return target.is_file()

        for problem in inventory.check(document, exists):
            message = "capability inventory: %s: %s" % (problem.where, problem.message)
            if problem.code == "duplicate-id":
                self.error(catalog, message, rule="AAT-STRUCT-102")
            elif problem.code == "alias-collision":
                self.error(catalog, message, rule="AAT-STRUCT-103")
            elif problem.code == "invalid-pack":
                self.error(catalog, message, rule="AAT-STRUCT-104")
            elif problem.code == "provenance":
                self.error(catalog, message, rule="AAT-STRUCT-105")
            elif problem.code == "missing-asset":
                self.error(catalog, message, rule="AAT-STRUCT-106")
            elif problem.code == "evidence":
                self.error(catalog, message, rule="AAT-STRUCT-107")
            else:
                self.error(catalog, message, rule="AAT-STRUCT-101")
        self.check_discovery_routing(document)

    def check_discovery_routing(self, document):
        """Check the discovery routing metadata, when it exists, against the
        inventory: strict JSON, known IDs and packs, no consolidation cycle."""
        routing_file = self.root / registry.ROUTING_PATH
        if self.linked(routing_file) or not routing_file.is_file():
            return
        text = self.read(routing_file)
        if text is None:
            return
        try:
            routing = inventory.parse(text)
        except inventory.InventoryError as problem:
            self.error(routing_file, "discovery routing: %s" % problem,
                       rule="AAT-STRUCT-108")
            return
        for problem in registry.check_routing(routing, document):
            self.error(routing_file, "discovery routing: %s %s: %s"
                       % (problem.code, problem.where, problem.message),
                       rule="AAT-STRUCT-108")

    def _agent_files(self):
        """({agent name: agent file}, complete) of the canonical agents: the
        top-level files of .claude/agents/ and each pack's agents/, never
        through a link. complete is False when a directory is a link or
        could not be fully listed, so a missing agent file is not judged."""
        found = {}
        complete = True
        directories = [self.root / ".claude" / "agents"]
        packs_dir = self.root / packs.PACKS_DIR
        if not self.linked(packs_dir) and packs_dir.is_dir():
            try:
                pack_ids = list_directories(self.root, packs.PACKS_DIR, self.root_fd)
            except (OSError, PathRefused):
                pack_ids, complete = [], False  # reported by check_packs
            directories += [packs_dir / pack_id / "agents" for pack_id in sorted(pack_ids)]
        elif self.linked(packs_dir):
            complete = False
        for directory in directories:
            if self.linked(directory):
                complete = False
                continue
            if not directory.is_dir():
                continue
            prefix = self.rel(directory) + "/"
            if any(u == self.rel(directory) or u.startswith(prefix) for u in self.unwalked):
                complete = False
            files, _ = self.lexical_walk(directory)
            for relative in files:
                if "/" not in relative and relative.endswith(".md"):
                    found.setdefault(relative[:-len(".md")], directory / relative)
        return found, complete

    def _skill_bytes(self, agent_file, skill):
        """UTF-8 byte length of the SKILL.md an agent preloads: its own
        pack's skill first for a pack agent, then the core skill. None when
        the file is missing or cannot be read."""
        candidates = []
        if self.rel(agent_file).startswith(packs.PACKS_DIR + "/"):
            candidates.append(agent_file.parent.parent / "skills" / skill / "SKILL.md")
        candidates.append(self.root / ".claude" / "skills" / skill / "SKILL.md")
        for path in candidates:
            if self.linked(path) or not path.is_file():
                continue
            try:
                return len(safe_read(self.root, path, self.root_fd))
            except (OSError, PathRefused):
                return None
        return None

    def check_agent_wiring(self):
        """The agent wiring catalog against the inventory, the routing
        metadata, the agents' skills: frontmatter and the context limits of
        permanent preloads (docs/decisions/002). scripts/registry.py holds
        the catalog rules; the budgets are measured here from the agent files
        and always checked, even when the catalog is invalid."""
        catalog = self.root / registry.WIRING_PATH
        wiring = None
        parsed = False  # JSON null parses to None, so None is not "unread"
        if self.linked(catalog):
            self.error(catalog, "wiring catalog: a link is not read; create a regular "
                       "file", rule="AAT-STRUCT-126")
        elif not catalog.is_file():
            self.error(catalog, "wiring catalog: the file is missing; every canonical "
                       "skill needs a consumption route in it", rule="AAT-STRUCT-126")
        else:
            text = self.read(catalog)
            if text is not None:
                try:
                    wiring = inventory.parse(text)
                    parsed = True
                except inventory.InventoryError as problem:
                    self.error(catalog, "wiring catalog: %s" % problem,
                               rule="AAT-STRUCT-126")
        valid = False
        problems = []
        if parsed:
            shape = registry.wiring_shape_problems(wiring)
            for problem in shape:
                self.error(catalog, "wiring catalog: %s: %s" % (problem.where, problem.message),
                           rule="AAT-STRUCT-126")
            valid = not shape
        if valid:
            problems = self._check_wiring_references(catalog, wiring)
        agent_files, complete = self._agent_files()
        preloads = {}
        unread = set()
        for name, agent_file in sorted(agent_files.items()):
            loaded = self.load_frontmatter_quiet(agent_file)
            if loaded is None:
                unread.add(name)  # reported by check_agents or check_packs
            else:
                preloads[name] = (agent_file, _as_list(loaded.get("skills", [])))
        exceptions = registry.wiring_exceptions(wiring, problems) if valid else set()
        if valid:
            declared = registry.preload_map(wiring)
            known = {record["skill"] for record in wiring["skills"]}
            for name, (agent_file, skills) in sorted(preloads.items()):
                expected = declared.get(name, [])
                missing = sorted(set(expected) - set(skills))
                # A frontmatter value that is not a cataloged skill is shown
                # only as a fingerprint, as AAT-STRUCT-048 does.
                extra = sorted(skill if skill in known else "fingerprint %s" % fingerprint(skill)
                               for skill in set(skills) - set(expected))
                if missing or extra or len(set(skills)) != len(skills):
                    self.error(agent_file, "frontmatter: skills: differs from the preloaded "
                               "routes of %s (catalog only: %s; frontmatter only: %s%s); "
                               "change both together"
                               % (registry.WIRING_PATH, ", ".join(missing) or "none",
                                  ", ".join(extra) or "none",
                                  "; a skill is listed twice"
                                  if len(set(skills)) != len(skills) else ""),
                               rule="AAT-STRUCT-129")
            absent = set(declared) - set(preloads) - unread
            for name in sorted(absent if complete else ()):
                self.error(catalog, "wiring catalog: agent %r has preloaded routes but no "
                           "agent file with frontmatter" % name, rule="AAT-STRUCT-129")
        for name, (agent_file, skills) in sorted(preloads.items()):
            self._check_preload_budget(name, agent_file, skills, exceptions)
        self._check_handoffs(agent_files, complete, wiring if valid else None)

    def _check_handoffs(self, agent_files, complete, wiring):
        """AAT-STRUCT-134 to 136: the ## Handoffs section of every canonical
        agent file. The declarations are compared with the wiring catalog
        only when its shape is valid; an agent without a catalog record is
        reported by AAT-STRUCT-127. A downstream name is judged against the
        agent files and the catalog records together, and not at all when
        neither is complete (an agents directory that could not be listed
        and an invalid catalog)."""
        records = {r["agent"]: r for r in wiring["agents"]} if wiring is not None else {}
        agents = set(agent_files) | set(records) if complete or records else None
        for name, agent_file in sorted(agent_files.items()):
            if self.linked(agent_file):
                continue  # reported by check_links
            try:
                text = safe_read(self.root, agent_file, self.root_fd).decode("utf-8")
                _, body = split_frontmatter(text)
            except (OSError, PathRefused, UnicodeDecodeError, FrontmatterError):
                continue  # reported by check_agents or check_packs
            parsed = registry.parse_handoffs(body)
            for problem in parsed.problems:
                self.error(agent_file, "handoffs: %s" % problem, rule="AAT-STRUCT-134")
            for problem in registry.check_handoffs(name, parsed.declarations,
                                                   records.get(name), agents):
                message = "handoffs: %s: %s" % (problem.where, problem.message)
                if problem.code == "unsupported":
                    self.error(agent_file, message, rule="AAT-STRUCT-136")
                else:
                    self.error(agent_file, message, rule="AAT-STRUCT-135")

    def load_frontmatter_quiet(self, path):
        """Frontmatter data of a file without reporting anything: problems
        are reported once, by check_agents and check_packs."""
        if self.linked(path):
            return None
        try:
            data = safe_read(self.root, path, self.root_fd).decode("utf-8")
            return parse_simple_yaml(split_frontmatter(data)[0])
        except (OSError, PathRefused, UnicodeDecodeError, FrontmatterError):
            return None

    def _check_wiring_references(self, catalog, wiring):
        """AAT-STRUCT-126 to 128 and 130 from registry.check_wiring; returns
        the problems so that an invalid exception lifts no budget rule. The
        canonical skills and agents come from the capability inventory, so
        without a valid inventory (whose absence the validator allows) the
        names, missing routes and boundaries are not judged; route modes,
        workflow entry points, duplicates, decision records, preload drift
        and budgets still are."""
        document = None
        inventory_file = self.root / inventory.CATALOG_PATH
        if not self.linked(inventory_file) and inventory_file.is_file():
            try:
                document = inventory.parse(self.read(inventory_file) or "")
            except inventory.InventoryError:
                document = None  # reported by check_capability_inventory
            if not isinstance(document, dict):
                document = None
        routing = None
        routing_file = self.root / registry.ROUTING_PATH
        if not self.linked(routing_file) and routing_file.is_file():
            try:
                routing = inventory.parse(self.read(routing_file) or "")
            except inventory.InventoryError:
                routing = None  # reported by check_discovery_routing

        def exists(relative):
            target = self.root / relative
            return not self.linked(target) and target.is_file()

        rules = {"schema": "AAT-STRUCT-126", "route": "AAT-STRUCT-127",
                 "reference": "AAT-STRUCT-128", "boundary": "AAT-STRUCT-130"}
        problems = registry.check_wiring(wiring, document, routing, exists)
        for problem in problems:
            message = "wiring catalog: %s: %s" % (problem.where, problem.message)
            rule = rules.get(problem.code, "AAT-STRUCT-126")
            if rule == "AAT-STRUCT-127":
                self.error(catalog, message, rule="AAT-STRUCT-127")
            elif rule == "AAT-STRUCT-128":
                self.error(catalog, message, rule="AAT-STRUCT-128")
            elif rule == "AAT-STRUCT-130":
                self.error(catalog, message, rule="AAT-STRUCT-130")
            else:
                self.error(catalog, message, rule="AAT-STRUCT-126")
        return problems

    def _check_preload_budget(self, name, agent_file, skills, exceptions):
        """Count and byte limits of one agent's permanent preloads."""
        unique = list(dict.fromkeys(skills))
        if (len(unique) > registry.PRELOAD_COUNT_LIMIT
                and (name, "AAT-STRUCT-133") not in exceptions):
            self.error(agent_file, "frontmatter: %d permanent preloads; at most %d without "
                       "an approved exception in %s"
                       % (len(unique), registry.PRELOAD_COUNT_LIMIT, registry.WIRING_PATH),
                       rule="AAT-STRUCT-133")
        sizes = [self._skill_bytes(agent_file, skill) for skill in unique]
        total = sum(size for size in sizes if size is not None)
        kib = "%.1f KiB (%d bytes of SKILL.md, not tokens)" % (total / 1024.0, total)
        if (total > registry.PRELOAD_ERROR_BYTES
                and (name, "AAT-STRUCT-132") not in exceptions):
            self.error(agent_file, "frontmatter: preloaded skill content is %s; the "
                       "limit is %d KiB without an approved exception"
                       % (kib, registry.PRELOAD_ERROR_BYTES // 1024),
                       rule="AAT-STRUCT-132")
        elif total > registry.PRELOAD_WARNING_BYTES:
            self.warn(agent_file, "frontmatter: preloaded skill content is %s, above the "
                      "%d KiB warning threshold; prefer conditional routes"
                      % (kib, registry.PRELOAD_WARNING_BYTES // 1024), rule="AAT-STRUCT-131")

    def _guarded(self, name, check, *args):
        """Return check(*args). An unexpected exception becomes one error that
        never holds the exception text, and None is returned. Once the root
        path no longer names the opened root, no further check runs."""
        if self.root_replaced:
            return None
        try:
            _require_pinned_root(self.root, self.root_fd)
            return check(*args)
        except RootReplaced as exc:
            self.root_replaced = True
            self.failed_checks.add(name)
            self.error(self.root, "%s; the audit is incomplete" % exc,
                       rule="AAT-STRUCT-004")
            return None
        except Exception as exc:
            self.failed_checks.add(name)
            self.error(self.root, "internal validator error in %s (%s); the "
                       "structure was not fully checked"
                       % (name, exc.__class__.__name__), rule="AAT-STRUCT-001")
            return None

    def run(self):
        """Run every check with the root pinned as one directory descriptor
        (where the platform supports it), which is closed at the end."""
        try:
            with _pinned_root(self.root) as self.root_fd:
                return self._run_checks()
        except OSError as exc:  # the root itself cannot be opened
            self.file_set = FileSet("unknown", [], {}, (), ())
            self.error(self.root, "directory cannot be opened (%s); the audit "
                       "is incomplete" % exc.__class__.__name__,
                       rule="AAT-STRUCT-004")
            return self.errors
        finally:
            self.root_fd = None

    def _run_checks(self):
        self.file_set = self._guarded("publishable_files", publishable_files,
                                      self.root, self.root_fd)
        if self.file_set is None:
            # Without a file set nothing can be audited, as with a git failure.
            self.file_set = FileSet("unknown", [], {}, (), ())
            return self.errors
        if self.file_set.failure:
            self.error(self.root, "git checkout cannot be audited from the "
                       "index (%s); fix git or audit a clean archive instead"
                       % self.file_set.failure, rule="AAT-STRUCT-002")
            return self.errors
        self.links = sorted(self.file_set.links)
        self._guarded("check_links", self.check_links)
        self._guarded("check_required_files", self.check_required_files)
        skill_names = self._guarded("check_skills", self.check_skills)
        self._guarded("check_agents", self.check_agents, skill_names)
        self._guarded("check_commands", self.check_commands)
        self._guarded("check_plugin_manifest", self.check_plugin_manifest)
        self._guarded("check_marketplace", self.check_marketplace)
        self._guarded("check_duplicate_components", self.check_duplicate_components)
        self._guarded("check_markdown", self.check_markdown)
        self._guarded("check_no_android_project", self.check_no_android_project)
        self._guarded("check_index", self.check_index)
        self._guarded("check_private_paths", self.check_private_paths)
        self._guarded("check_secrets", self.check_secrets)
        self._guarded("check_distributable", self.check_distributable)
        self._guarded("check_allowlist", self.check_allowlist)
        self._guarded("check_capability_inventory", self.check_capability_inventory)
        self._guarded("check_packs", self.check_packs, skill_names)
        self._guarded("check_agent_wiring", self.check_agent_wiring)
        # Only the comparison with the opened root, after the last check.
        self._guarded("root", lambda: None)
        return self.errors


def validate(root, allowlist=None):
    """Return (errors, warnings) for the toolkit at root. allowlist replaces
    BOUNDARY_ALLOWLIST when given (used by the tests)."""
    validator = Validator(root, allowlist)
    validator.run()
    return validator.errors, validator.warnings


def public_diagnostics(diagnostics):
    """The diagnostics as validate_diagnostics returns them and --format json
    prints them: path and message escaped, then sorted, so the escaped paths
    are in order."""
    escaped = [dict(found, path=_escape_public(found["path"]),
                    message=_escape_public(found["message"]))
               for found in diagnostics]
    return sorted(escaped, key=lambda d: (d["path"], d["ruleId"],
                                          d["severity"], d["message"]))


def validate_diagnostics(root, allowlist=None):
    """Return (public diagnostics, file set mode) for the toolkit at root."""
    validator = Validator(root, allowlist)
    validator.run()
    return public_diagnostics(validator.diagnostics), validator.file_set.mode


# C0 controls, DEL, C1 controls and the Unicode line and paragraph separators:
# everything that could break a finding over several lines, and more.
CONTROL_RE = re.compile("[\\x00-\\x1f\\x7f-\\x9f\\u2028\\u2029]")
CONTROL_NAMES = {"\n": "\\n", "\r": "\\r", "\t": "\\t"}
SURROGATE_RE = re.compile("[\\ud800-\\udfff]")


def _escape_controls(text):
    """text with control characters and line breaks shown as escapes, so a
    finding is one line of text output."""
    def escape(match):
        char = match.group(0)
        code = ord(char)
        return CONTROL_NAMES.get(
            char, "\\x%02x" % code if code < 0x100 else "\\u%04x" % code)
    return CONTROL_RE.sub(escape, text)


def _escape_public(text):
    """text with each lone surrogate replaced by literal text, because strict
    JSON decoders reject it: \\xNN for an undecodable file name byte (U+DC80 to
    U+DCFF), \\uXXXX for any other. A literal backslash is doubled first, so an
    escape never equals a name that holds the same text."""
    def escape(match):
        code = ord(match.group(0))
        if 0xdc80 <= code <= 0xdcff:
            return "\\x%02x" % (code - 0xdc00)
        return "\\u%04x" % code
    return SURROGATE_RE.sub(escape, text.replace("\\", "\\\\"))


def _print_line(text):
    """Print text, escaping characters that stdout cannot encode (a file name
    may hold undecodable bytes) instead of raising."""
    encoding = getattr(sys.stdout, "encoding", None) or "utf-8"
    print(text.encode(encoding, "backslashreplace").decode(encoding))


def main(argv=None):
    parser = argparse.ArgumentParser(
        description="Structural checks for Agent Toolkit for Android. Passing does "
                    "not show that Claude discovers the assets or that any "
                    "Android project builds.")
    parser.add_argument("--root",
                        help="toolkit root directory (default: parent of scripts/)")
    parser.add_argument("--format", choices=("text", "json"), default="text",
                        help="output format (default: text)")
    args = parser.parse_args(argv)

    try:
        # Resolved here, not as the argparse default, so a failure is caught.
        root = Path(__file__).resolve().parent.parent if args.root is None \
            else Path(args.root)
        # Not is_dir(): on Python 3.14 it is False for an inaccessible root.
        is_directory = stat.S_ISDIR(os.stat(root).st_mode)
    except (FileNotFoundError, NotADirectoryError):
        is_directory = False
    except ROOT_ACCESS_ERRORS as exc:
        print("usage error: %s" % RootError(exc), file=sys.stderr)
        return 2
    if not is_directory:
        print("usage error: root is not a directory: %s" % root, file=sys.stderr)
        return 2
    try:
        validator = Validator(root)
    except RootError as exc:
        print("usage error: %s" % exc, file=sys.stderr)
        return 2
    validator.run()
    errors, warnings = validator.errors, validator.warnings
    mode = validator.file_set.mode
    if args.format == "json":
        print(json.dumps({
            "schemaVersion": 1,
            "tool": "validate_toolkit",
            "ok": not errors,
            "fileSet": mode,
            "summary": {"errors": len(errors), "warnings": len(warnings)},
            "diagnostics": public_diagnostics(validator.diagnostics),
        }, indent=2, sort_keys=True, ensure_ascii=True))
        return 1 if errors else 0
    for severity, label in (("warning", "WARN "), ("error", "ERROR")):
        for found in validator.diagnostics:
            if found["severity"] == severity:
                _print_line("%s [%s] %s: %s [%s]" % (
                    label, found["source"], _escape_controls(found["path"]),
                    _escape_controls(found["message"]), found["ruleId"]))
    if errors:
        print("FAILED: %d structural error(s), %d warning(s), file set: %s"
              % (len(errors), len(warnings), mode))
        return 1
    print("OK: structural checks passed, %d warning(s), file set: %s. This does "
          "not verify Claude discovery or Android builds." % (len(warnings), mode))
    return 0


if __name__ == "__main__":
    sys.exit(main())
