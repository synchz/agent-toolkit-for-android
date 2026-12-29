# Claude Code compatibility

This page records what the toolkit was tested with, what Claude Code
supports for its assets, how each claim was checked, and what that means for
packaging. Install paths are in [installation.md](installation.md).

## Supported and tested

Only what a record shows is listed as tested. Anything else is untested, not
known to fail.

| Item | Tested | Evidence | Not run |
|---|---|---|---|
| Claude Code | 2.1.332 | [plugin-loading-smoke](verification/plugin-loading-smoke.md), [plugin-distribution](verification/plugin-distribution.md), [skill-architecture-selection](verification/skill-architecture-selection.md), [agent-architect-readonly](verification/agent-architect-readonly.md), [installation-lifecycle](verification/installation-lifecycle.md); `TESTED_VERSIONS` in `scripts/check_claude_code.py` | Other versions |
| Python, for the scripts and tests | 3.11 or newer required; 3.11.18 and 3.13.5 in the records | [agent-architect-readonly](verification/agent-architect-readonly.md), [verification/repository-boundaries.md](verification/repository-boundaries.md); the CI matrix runs 3.11 and 3.13 ([ci.md](ci.md)) | 3.12 |
| git, for validating a checkout | 2.45 or newer required; 2.47.3 in the records | [repository-boundaries.md](repository-boundaries.md), [verification/repository-boundaries.md](verification/repository-boundaries.md) | Older versions are refused, not tested |
| Operating system | Linux | Records from 1 December 2026 on | macOS. Windows was last run in [verification/bootstrap.md](verification/bootstrap.md) (12 November 2026, Python 3.10 and 3.13), before the Python 3.11 minimum and the current tests |
| Shell for the install blocks | Bash, against temporary directories with a stub `claude` | [installation-lifecycle](verification/installation-lifecycle.md) | PowerShell (text checked only) |
| Plugin install scope | local | [plugin-distribution](verification/plugin-distribution.md), [installation-lifecycle](verification/installation-lifecycle.md) | user, project |
| Plugin install source | a local clone | [plugin-distribution](verification/plugin-distribution.md) | a remote marketplace |
| Manual copy | Bash blocks with temporary directories | [installation-lifecycle](verification/installation-lifecycle.md) | Discovery after a manual copy |
| Android consumer projects | Projects built with toolkit agents and skills: Gradle build, lint and JVM or Robolectric tests through `aat verify`; Focus Garden emulator gate on API 26, 34 and 36 at project level | [validation-campaign](verification/validation-campaign.md), [device-runner-emulator](verification/device-runner-emulator.md) | An emulator or device run tied to one capability; the physical-device release test in [real-device-release-test](verification/real-device-release-test.md) |

## Release candidate scope

Release candidate `0.2.0-rc.1` is Android only. Per issue #50:

| Area | Status | Evidence | Not run |
|---|---|---|---|
| Phone and tablet Android: architecture, UI, data, testing, build, security, performance, release | Supported | [validation-campaign](verification/validation-campaign.md) | Per-capability emulator and device runs |
| On-device AI: ML Kit GenAI on AICore and Gemini Nano, LiteRT, LiteRT-LM | Experimental | Built and unit tested in a companion lab | Any model download or inference on a device |
| Wear OS, Glance widgets, Android TV, Android Auto, Android XR, foldables | Experimental | Built and unit tested in a companion lab; the pack agent was invoked in one session ([packs-and-specialists](verification/packs-and-specialists.md)) | Any specialist device or emulator |
| Optional pack `pack-specialist-devices` | Disabled by default; not part of the plugin; copied only by `aat packs enable` ([packs.md](packs.md)) | Fixture tests | As above |
| Kotlin Multiplatform, Apple platforms, backend services | Out of scope for this release candidate | Their packs were removed | Not applicable |

The rest of this page is the assessment made for F01.03, when manual copy was
the only offered install path, with later results added where noted.

## Sources and version

- Read on 1 December 2026 against Claude Code **2.1.332**.
- The pages are listed in [references.md](references.md). None of them
  publishes a revision marker, so a read is identified by date and CLI
  version.
- Behaviour was tested by running the 2.1.332 CLI. The commands, exit codes
  and limits are in
  [verification/plugin-loading-smoke.md](verification/plugin-loading-smoke.md).
- `python scripts/check_claude_code.py` reports whether the installed version
  is the one recorded here.

Evidence levels used below:

- **Documented**: stated in the official pages, not run here.
- **Observed**: run on 2.1.332 and the result recorded in the smoke record.
- **Not run**: neither of the above for this toolkit.

"Observed" for discovery means a model's answer named the asset. It does not
mean the asset was invoked. See the limits at the end of the smoke record.

## Feature map

| Toolkit element | Claude Code capability | Evidence |
|---|---|---|
| Skill at `.claude/skills/<name>/SKILL.md` | Project skill location | Documented |
| Supporting `references/` files linked from `SKILL.md` | Supporting files by relative link | Documented |
| `argument-hint` and `$ARGUMENTS` in a skill | Skill frontmatter field and argument substitution | Documented |
| Agent at `.claude/agents/<name>.md` | Project subagent location | Documented |
| Agent `tools` | Subagent tool allowlist | Documented |
| Agent `skills` preload | Injects named skills at startup | Documented. Inside an installed plugin: Observed for subagent invocation on 2.1.332 (case P3, ORCH-02); not loaded when the agent is selected with `--agent` |
| Plugin manifest `.claude-plugin/plugin.json` | Optional; only `name` is required | Observed (loads, validates) |
| Manifest `skills` set to `./.claude/skills/` | Adds a directory to the default `skills/` scan | Observed (loaded, named in answer) |
| Manifest `agents` set to a list of `.md` files under `./.claude/agents/` | Replaces the default `agents/` scan | Observed (loaded, named in answer) |
| Default plugin layout (`skills/`, `agents/` at the plugin root) | Standard layout | Observed (loaded, named in answer) |
| `--plugin-dir` | Session-only plugin, id `<name>@inline` | Observed with `plugin list` and `-p` |
| Local-path marketplace | `marketplace add`, `install`, `uninstall`, `marketplace remove` | Observed, scope `local` only |
| Replace or roll back a local-path plugin | Uninstall, `marketplace remove`, add another clone, install | Observed, scope `local` only (F01.11, see [verification/installation-lifecycle.md](verification/installation-lifecycle.md)) |
| `claude plugin update` on a local-path plugin | Reports nothing to update and leaves the cached copy old | Observed with equal manifest versions (F01.11). Different versions: not run |
| `claude -p` with `--plugin-dir` | Non-interactive run with a session plugin | Observed |
| `claude plugin validate` | Manifest and component check | Observed. See the limits below |
| Plugin namespacing | `<plugin>:<name>` for skills and agents | Observed in `Provides` and in answers |
| Skill or agent invocation through a plugin | `/<plugin>:<skill>`, agent by namespaced name | Skill: Observed (F01.06, see [verification/skill-architecture-selection.md](verification/skill-architecture-selection.md)). Agent: Observed (F01.07, see [verification/agent-architect-readonly.md](verification/agent-architect-readonly.md)) |
| User and project scope installs | `--scope user` and `--scope project` | Documented. Not run |

## Loading mechanisms

| Mechanism | Status for this toolkit |
|---|---|
| Project `.claude/` in the consumer repository (manual copy) | The second install path. Discovery in a consumer project not yet run |
| `--plugin-dir <path>` | Observed to load a scratch copy. Session only |
| Marketplace install from a local folder, scope `local` | Observed: add, install, list, discovery, uninstall, remove all exited 0 |
| Marketplace from a remote source | Not run |

Marketplace installs are documented as copied to a cache under the user's
Claude folder, and files outside the plugin directory are not copied.
Plugins loaded with `--plugin-dir` and plugins from a local-path marketplace
were listed as read from their original folders.

## Unsupported, unavailable or unreliable

- **Agent directories in `agents`.** The documented rule is that `agents`
  accepts `.md` file paths and not directories, and that it replaces the
  default `agents/` scan. A manifest must therefore name each agent file.
  Documented; the observed manifest used a file list.
- **Component paths.** Paths must start with `./`. Paths containing `..`,
  symlinks that leave the plugin and paths outside the plugin root are
  documented as rejected. Not run.
- **Agent fields ignored in plugins.** Plugin agents ignore `hooks`,
  `mcpServers`, `permissionMode` and `initialPrompt`. The toolkit's agent
  uses none of them. Documented.
- **Agent priority.** Plugin agents rank below project `.claude/agents/`, so a
  consumer's own copy of `android-architect` shadows the plugin one.
  Documented.
- **`skills:` preload inside a plugin.** The pages do not say whether an
  un-namespaced name such as `android-select-architecture` resolves to the
  skill in the same plugin. Case P3 was run in ORCH-02 on Claude Code
  2.1.332: with the toolkit as an installed plugin, the unqualified names
  resolved to the plugin's own skills when the agent ran as a subagent.
  When the same agent was selected as the session agent with `--agent`, the
  skill bodies were not in context. See
  [ORCH-02 skill wiring](#orch-02-skill-wiring) below.
- **`claude plugin validate` does not catch broken skill frontmatter.** A copy
  with an unclosed flow-sequence line in `SKILL.md` frontmatter passed with
  exit 0, and the problem was not reported. This matches the 2.1.316 result
  noted in [references.md](references.md). The toolkit's own validator stays
  the structural check.
- **`--strict` fails on a missing `author`.** The only warning on the
  manifest was the missing author, and `--strict` turned it into exit 1.
  The manifest now has `author`, and `claude plugin validate . --strict` from
  the repository root exited 0; see
  [verification/plugin-manifest.md](verification/plugin-manifest.md).
- **Plugin directory checks.** `validate` also prints that the plugin directory
  would refuse a plugin without a README and a license, and warns about a
  missing icon. These do not change the exit code without
  `--profile directory`, which was not run.
- **Uninstall leaves files.** After `uninstall` and `marketplace remove`, an
  empty versioned directory stayed in the plugin cache and the work
  directory's `.claude/settings.local.json` kept empty `enabledPlugins` and
  `extraKnownMarketplaces`. Observed. With the whole repository as the plugin
  (F01.05, F01.11), the full cached copy stayed, marked `.orphaned_at`.
  Observed. `marketplace remove --scope local` kept another marketplace entry
  in the same settings file. Observed (F01.11).
- **A local-path plugin follows its clone.** Moving the clone to another
  revision changes the folder `plugin list` names, while the cached copy and
  the recorded commit stay old. Observed (F01.11) without a session.
- **Hooks under `--bare`.** Plugin hooks are documented as not running under
  `--bare`. The toolkit ships no hooks, so this does not affect it.
- **`/plugin` in `-p` mode.** Interactive plugin commands are not available in
  a non-interactive run. Documented. The `claude plugin ...` subcommands were
  used instead.

## Version constraints

- Everything the toolkit uses was available before 2.1.316.
- Tested: 2.1.332 only. Other versions are untested, not known to fail.
- The manifest `engines` key (documented from 2.1.323) and the `network` key
  (from 2.1.328) are not needed and should not be added.
- `claude plugin eval` exists in 2.1.332. It was not run and is not adopted.

## Packaging recommendation for F01.04 and F01.05

The repository-root plugin layout is accepted for now (maintainer review
decision, 2026-12-01). The rest of this section is a recommendation: keep one
canonical copy of each asset, keep manual copy as a second install path, and
ship nothing the toolkit does not yet need.

1. Keep `.claude/skills/` and `.claude/agents/` as the canonical location.
   Never keep two copies of an asset.
2. Add a root `.claude-plugin/plugin.json` that points at the existing paths:
   `"skills": "./.claude/skills/"` and
   `"agents": ["./.claude/agents/android-architect.md"]`. This layout loaded
   with `--plugin-dir` and from a local marketplace on 2.1.332 (Observed). The
   agents list must name files, so each new agent needs an entry.
3. Include `name`, `version`, `description`, `author` and `license`. Adding
   `author` should address the "No author information provided" warning seen
   in the scratch copy (that warning text is observed output). F01.04 must
   run `claude plugin validate . --strict` from the actual repository root,
   not only a scratch copy, require exit 0, and record the actual result
   before closing F01.04.
4. Ship no hooks, MCP servers or commands in E01.
5. Keep manual copy as the second install path.
6. If a later check shows the nested paths fail on another version, the
   fallback is one move to root `skills/` and `agents/`, which also loaded
   (Observed), never a second copy.

Consequences to settle in F01.04 and F01.05:

- **Names.** Plugin skills are namespaced, for example
  `/agent-toolkit-for-android:android-select-architecture`. The manual install
  keeps the plain name. The guidance in
  [templates/consumer-claude-guidance.md](../templates/consumer-claude-guidance.md)
  covers both; see also [installation.md](installation.md).
- **Shadowing.** A consumer's project-level copy shadows the plugin agent.
  See the template and [installation.md](installation.md).
- **Repository root as plugin root.** The repository-root layout is accepted
  for now (maintainer review decision, 2026-12-01). A plugin install copies
  the plugin root into the cache, so the public `docs/` and `scripts/` are
  cached with it. A dedicated plugin source directory stays an option later.
  The test copies held only the two assets, not the repository root.
- **`CLAUDE.md` at the plugin root.** The plugins reference
  (https://code.claude.com/docs/en/plugins-reference, read 2026-12-01) says
  "A `CLAUDE.md` at the plugin root isn't loaded as context, and `claude
  plugin validate` warns when it finds one." The repository root had a
  `CLAUDE.md` and the scratch fixture did not, so the strict run in F01.04
  might have reported this warning. F01.04 had to resolve it and record the result.
  In F01.04 the strict run from the repository root reported this warning
  (Observed). It was resolved by moving the maintainer instructions,
  unchanged, to `.claude/CLAUDE.md`, which Claude Code also reads as project
  instructions (https://code.claude.com/docs/en/memory). The result is in
  [verification/plugin-manifest.md](verification/plugin-manifest.md).
- **Preload.** Run case P3 before telling users the agent's preload works as a
  plugin. Case P3 was later run in ORCH-02; see
  [ORCH-02 skill wiring](#orch-02-skill-wiring).
- **Validation.** Do not rely on `claude plugin validate` for frontmatter.

### F01.05 local distribution

- `marketplace.json` sits at the repository root under `.claude-plugin/`,
  with `source` set to `./`. Documented: a relative source resolves from the
  marketplace root, the directory containing `.claude-plugin/`, and `"./"`
  is a plugin at the marketplace root (plugin-marketplaces and
  plugins/marketplace-reference pages, read 2026-12-02).
- Local install from this marketplace: Observed on Claude Code 2.1.332 in a
  clean workspace, from a working copy and from a fresh clone. Install,
  list, uninstall and marketplace removal all exited 0, and discovery named
  both namespaced names. Discovery only, no invocation. See
  [verification/plugin-distribution.md](verification/plugin-distribution.md).
- Remote marketplace: not run.
- Case P3 (agent preload as a plugin): not run in F01.05. It was run later
  in ORCH-02; see [ORCH-02 skill wiring](#orch-02-skill-wiring).

### ORCH-02 skill wiring

- Five agents gained one `skills:` preload each (`android-architect`,
  `android-developer`, `android-release-engineer`, `feature-planner` and
  `wiring-impl`), from the wiring catalog `catalog/agent-wiring.v1.json`.
  The preload names stay unqualified (for example `modularization`, not
  `agent-toolkit-for-android:modularization`), like the existing ones.
- Case P3 (agent preload as an installed plugin): run, Observed for
  subagent invocation.
  - Setup: Claude Code 2.1.332 on Linux. The toolkit at commit `2251883`
    was installed from the local marketplace, scope `local`, into a scratch
    consumer directory. Plugin id
    `agent-toolkit-for-android@agent-toolkit-for-android`, version
    `0.2.0-rc.1`, `gitCommitSha` `2251883ea104f88f9bec095f023d5db1212f3b84`.
  - Method: a headless session in the consumer directory was asked to
    delegate to each plugin agent as a subagent. The subagent was told not
    to use tools and to list the skills whose full instructions were already
    in its context, quoting one sentence from each.
  - Results for the five agents that gained a preload in ORCH-02:

    | Agent | Skills reported in context | Sentence quoted, and the skill it is from |
    |---|---|---|
    | `android-architect` | `android-select-architecture`, `modularization` | "A second module with one consumer and no build gain is not worth it." (`modularization`) |
    | `android-developer` | `fundamentals`, `viewmodel-stateflow`, `coroutines-patterns` | "Keep asynchronous Kotlin work scoped, cancellable, main-safe and testable." (`coroutines-patterns`) |
    | `android-release-engineer` | `shipping-and-launch`, `ci-cd-and-automation` | "A workflow file that parses is structurally valid only." (`ci-cd-and-automation`) |
    | `feature-planner` | `planning-and-task-breakdown`, `feature-vertical-slice` | "A green unit suite does not show the feature works in the app" (`feature-vertical-slice`) |
    | `wiring-impl` | `hilt-di`, `navigation` | "Pass ids, not whole objects" (`navigation`) |

    Each reported set matches the agent's `skills:` declaration, and each
    quoted sentence appears in the named `SKILL.md`. For
    `android-architect`, the subagent transcript also contains the body of
    the `modularization` skill, with its base directory in the local
    marketplace source checkout, and attributes the agent to the plugin
    `agent-toolkit-for-android`.
  - Namespace behaviour: unqualified preload names resolve to the skills of
    the same installed plugin when the agent runs as a subagent. No
    declaration change is required.
  - Limit: when the same plugin agent was selected as the session agent with
    `--agent`, the skill bodies were not in the system prompt and the
    session answered NONE. Do not claim that `--agent` session selection
    preloads skills. The preload path observed to work is subagent
    invocation.
  - Not run: other Claude Code versions, the `user` and `project` install
    scopes, a remote marketplace, the 12 agents whose preloads did not
    change in ORCH-02, and any measurement of the context size the preloads
    use.
- The validator measures preload size as the UTF-8 byte length of the
  complete `SKILL.md` files (AAT-STRUCT-131 to AAT-STRUCT-133). A byte count
  is not a token count; real context consumption is measured in ORCH-06.

### ORCH-05 interactive coordination

- The entry point is the `orchestrate` skill:
  `/agent-toolkit-for-android:orchestrate` as an installed plugin and
  `/orchestrate` in a project-local or manual install. Plugin skill
  namespacing is Documented; the namespaced invocation is Observed on
  2.1.332 in three headless sessions with the plugin installed from the
  local marketplace, scope `local`
  ([feature record](features/orch-05-interactive-coordination.md#live-installed-plugin-cases)).
- Subagent nesting: Documented as allowed up to a default depth. The
  toolkit's one-layer limit comes from every agent's `tools` being `Read`,
  `Glob` and `Grep`. Observed once: the `feature-planner` subagent started
  from the skill used only `Glob` and `Read`.
- `allowed-tools` pre-approves and does not restrict: Documented. Observed:
  with only `Read Glob Grep` pre-approved, `aat` commands that were not
  allowed by the session's settings were denied in a non-interactive
  session.
- Not run: an interactive terminal session with a person answering the
  prompts, a project-local `/orchestrate`, the `user` and `project` scopes,
  other Claude Code versions, and a hand-off to a durable run.

### ORCH-06 specialist integration

Observed on Claude Code 2.1.332 on Linux on 29 December 2026; see
[verification/specialist-orchestration.md](verification/specialist-orchestration.md).

- Subagent preloads with the plugin installed from the local marketplace,
  scope `local`: Observed for all 16 core agents. Each one, run as
  `agent-toolkit-for-android:<name>`, reported exactly the skills of its
  `skills:` declaration, and quoted a sentence of each that is verbatim in
  the `SKILL.md`. This extends case P3 of ORCH-02 from 5 agents to 16.
- Project-local pack agent: Observed. `device-form-factor-reviewer` was not
  listed while `pack-specialist-devices` was disabled. It was listed and had
  its four preloads while the pack was enabled, and was gone again after
  `aat packs disable`.
- Parallel read-only consultations from the `orchestrate` skill: Observed
  once. Three subagents ran together and used only `Read`, `Glob` and
  `Grep`.
- Headless sessions started by `aat orchestrate --runtime claude --live`:
  - Observed: the supplied skill text reaches the session.
  - Observed: the specialist's own `skills:` preloads do not reach the
    session unless the task selects them. This is the documented ORCH-04
    behaviour, not a Claude Code behaviour.
  - The usage fields `total_cost_usd` and the token counts of the session
    result were read for every call.
- Not run: other Claude Code versions, the `user` and `project` scopes, a
  remote marketplace, and an interactive terminal session.
