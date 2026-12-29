# User guide

This guide takes you from a first install of Agent Toolkit for Android to
daily use in an Android app repository. Each section gives a short summary
and links to the page that holds the full details, so the facts live in one
place. The [documentation index](README.md) lists every page.

Contents:

1. [What the toolkit is](#what-the-toolkit-is)
2. [Install](#install)
3. [Quick start](#quick-start)
4. [Main workflows](#main-workflows)
5. [Commands](#commands)
6. [Skills and agents](#skills-and-agents)
7. [Configuration](#configuration)
8. [The demonstration app](#the-demonstration-app)
9. [Troubleshooting](#troubleshooting)
10. [Frequently asked questions](#frequently-asked-questions)

About the screenshots: the terminal images in this guide are renderings of
the real output of each command, captured on 28 December 2026 on a Linux
machine at toolkit version `0.2.0-rc.1`. The path of the toolkit clone is
shown as `/path/to/agent-toolkit-for-android`. Your output depends on your
machine: lines about Java, the Android SDK, Python and Claude Code change
with what is installed, and project lines change with your project.

## What the toolkit is

Agent Toolkit for Android is a set of Claude Code skills, agents and plugin
commands for Android development, together with `aat`, a command line written
in standard-library Python. It helps you start a new Kotlin app, add features
to an existing app, and fix, review or improve it, with deterministic checks
and records of what was actually verified.

- **Skills** are instructions that run in your Claude Code session, with
  your session's permissions.
- **Agents** are specialist subagents. The toolkit's agents read and report;
  they do not edit files.
- **Plugin commands** are slash commands such as
  `/agent-toolkit-for-android:start`. Each runs a read-only `aat` command.
- **`aat`** is the command line in `scripts/aat.py`. It needs Python 3.11 or
  newer and nothing else. No `aat` command is put on your `PATH`: in this
  guide, `aat` means
  `python3 /path/to/agent-toolkit-for-android/scripts/aat.py`.

The toolkit keeps evidence levels apart: structurally valid, exercised in
Claude, built in a consumer project, and verified in Android. What each asset
has reached is in [status.md](status.md). No capability has its own emulator
or physical-device run yet.

## Install

You need Claude Code, git, Python 3.11 or newer and an Android app repository
(new or existing). Only Claude Code 2.1.332 on Linux has been tested; see
[compatibility.md](compatibility.md).

Clone the toolkit:

```
git clone --branch beta https://github.com/synchz/agent-toolkit-for-android.git
```

The release candidate is on the `beta` branch; `main` still holds the
earlier version.

Then choose one of the three install paths in
[installation.md](installation.md):

| Path | Use it when | Details |
|---|---|---|
| Session-only trial | You want to try the toolkit with no setup | [Path 1](installation.md#path-1-session-only-trial) |
| Persistent local plugin install (recommended) | You use the toolkit for daily work | [Plugin install (local clone)](installation.md#plugin-install-local-clone) |
| Advanced manual copy | You must commit assets into the app repository; you get one skill and one agent under plain names | [Path 3](installation.md#path-3-advanced-manual-copy) |

Do not install both ways in the same app; see
[Conflict handling](installation.md#conflict-handling-shadowing-rules).

Check the prerequisites from the root of the clone:

```
python3 scripts/aat.py --version
python3 scripts/aat.py doctor --root .
```

![Terminal output of aat --version, printing aat 0.2.0-rc.1](images/terminal-aat-version.svg)

![Terminal output of aat doctor: Python, platform, root, git and claude are OK, and the Android SDK and Java are reported as MISSING but not required](images/terminal-aat-doctor.svg)

*`aat doctor` in the toolkit clone. On this machine Java and the Android SDK
were not installed, so they are reported as MISSING; they are needed to
build an app but not to run the toolkit. Your lines depend on your
machine.*

Exit code 3 means a required check failed, for example Python older than
3.11 or no `claude` on `PATH`. See
[troubleshooting.md](troubleshooting.md) and [cli.md](cli.md#doctor).

To confirm that your clone is structurally intact, run the validator:

```
python3 scripts/aat.py validate --root .
```

![Terminal output of aat validate: OK, structural checks passed, 0 warnings, and a note that this does not verify Claude discovery or Android builds](images/terminal-aat-validate.svg)

*`aat validate` in the toolkit clone. As the output says, a pass covers
structure only, not Claude discovery or Android builds. The file set line
depends on whether the clone is a git checkout.*

## Quick start

These steps use the session-only trial (`claude --plugin-dir`), which loads
the toolkit for one session and changes no settings file.

1. In your Android app repository, start Claude Code with the toolkit loaded
   for this session, using the absolute path of your clone:

   ```
   claude --plugin-dir /abs/path/to/agent-toolkit-for-android
   ```

2. Run the onboarding command:

   ```
   /agent-toolkit-for-android:start
   ```

   It reports the installed packs, missing tools and project facts, and
   suggests a safe first capability. It changes no file and runs no build.

3. Describe your Android task in plain language, or use one of the
   [starter prompts](starter-prompts.md).

`/agent-toolkit-for-android:start` runs `aat start` on the project. You can
run the same report from a terminal. Here it was run next to a small sample
Gradle project, `demo-app`, with an `:app` module and no Gradle wrapper:

```
python3 /path/to/agent-toolkit-for-android/scripts/aat.py start --root demo-app
```

![Terminal output of aat start on a sample project: toolkit version, the core-android pack installed, the specialist pack optional and off, tool checks, two Gradle modules found, and suggested next steps](images/terminal-aat-start-sample-project.svg)

*`aat start` on a small sample project. The `next` lines suggest the first
capability to use; the last line confirms that nothing was changed and no
build was run. The tool lines depend on your machine; here Java and the
Android SDK were missing.*

How to read it:

| Line | Meaning |
|---|---|
| `toolkit` | The toolkit name and version |
| `pack` | The core pack, which the plugin installs, and the optional pack, which is off until you enable it |
| `tool` | The same checks as `aat doctor` |
| `project` | What the static inspection found |
| `next` | The suggested first capability, as you would invoke it in Claude Code |
| `search` | How to find another capability |

A good first task on a new or early-stage app is the architecture skill:

```
/agent-toolkit-for-android:android-select-architecture . <your-first-feature-name>
```

Review the architecture decision it writes before you let it change
anything.

Next step: for daily work, the
[persistent local plugin install](installation.md#plugin-install-local-clone)
gives you the same slash commands, loaded in every session in that app. With
a [manual copy](installation.md#path-3-advanced-manual-copy) there are no
plugin commands; the copied skill and agent use plain names, such as
`/android-select-architecture` and the `android-architect` agent.

## Main workflows

The toolkit has three golden paths, plus verification that applies to all of
them. [starter-prompts.md](starter-prompts.md) has copy-paste prompts for
each.

### New app with Vibe Mode

Vibe Mode turns a product prompt or brief into normalized requirements,
business questions, a dependency-ordered multi-epic plan and an orchestrated
run.

- In Claude Code, `/agent-toolkit-for-android:vibe "<product prompt>"`
  previews the requirements, questions and plan without writing anything.
  `/agent-toolkit-for-android:vibe status <run-dir>` reports a run.
- From a terminal in the app repository, `aat vibe start` runs intake and
  planning. When business questions are open the run stops in
  `waiting_for_input`; you answer with `aat vibe answer` and continue with
  `aat vibe resume`. Execution (`--execute`) needs a git checkout with an
  existing commit. The stub runtime is the default; execution with real
  Claude Code sessions needs `--runtime claude --live --execute`. No live
  Vibe Mode execution (`--runtime claude --live`) is recorded in this
  repository; see [vibe-mode.md](vibe-mode.md#execution) and
  [status.md](status.md).

The commands, states and run directory are in [vibe-mode.md](vibe-mode.md),
and the README's [golden paths](../README.md#golden-paths) show a complete
command sequence.

### Add a feature to an existing app

1. Run `/agent-toolkit-for-android:start` in the app, or `aat detect` from a
   terminal, to classify the project and get a suggested path.
2. Start the work with `/agent-toolkit-for-android:orchestrate <feature>`
   (`/orchestrate <feature>` in a project-local or manual install). You do
   not need to name any agent. The session inspects the project, asks you the
   business questions the request leaves open, consults the `feature-planner`
   agent for acceptance criteria and ordered tasks, selects the specialists
   and tells you which and why. A plain question gets a direct answer
   instead, with no plan.
3. Planning and consultations are advisory and start no run. When you want
   the work implemented and verified durably, the session shows the
   `aat orchestrate` or `aat vibe start --execute` command and runs it only
   when you agree; your normal permission prompts apply. See
   [orchestration.md](orchestration.md#interactive-coordination).
4. `aat feature --root . --request "<feature>"` prints a feature plan from a
   terminal; it writes nothing.

![Terminal output of aat detect on a sample project: archetype brownfield_single_module, build health broken because the Gradle wrapper is missing, golden path build-recovery and the next commands](images/terminal-aat-detect-sample-project.svg)

*`aat detect` on the same sample project. The project has no Gradle wrapper,
so detection reports the build health as broken and suggests the
`build-recovery` path before feature work. The result depends on your
project.*

`aat inspect` prints the static project profile that `start`, `detect` and
the feature plan build on. It never runs Gradle:

![Terminal output of aat inspect on a sample project: support supported, two modules, and the Gradle, Android Gradle Plugin and Kotlin versions found in the build files](images/terminal-aat-inspect-sample-project.svg)

*`aat inspect` on the sample project: the versions come from its build
files. The output depends on your project.*

See [cli.md](cli.md#detect), [cli.md](cli.md#inspect) and
[cli.md](cli.md#intent-shortcuts).

### Fix, review or improve

Paste a crash, a failing Gradle log or a diff into the session. The
`android-code-fixer`, `android-build-resolver`, `android-reviewer`,
`android-security-reviewer` and `mobile-performance-reviewer` agents report
findings and proposed fixes; they read only and edit nothing.

From a terminal:

- `aat fix --root . --request "<failure>" --log <file>` routes a failing build
  to the W08 recovery plan, or a defect to the defect specialists. It writes
  nothing.
- `aat workflow-plan W08 --root . --log <file>` prints the build recovery
  plan, least invasive step first.
- `aat fast-path --root . --request "<request>"` says whether a small,
  well-scoped request can go straight to one skill or agent; see
  [cli.md](cli.md#fast-path-routing).

Not sure which capability fits? Search by problem:

Run this from the root of the toolkit clone:

```
python3 scripts/aat.py find gradle build fails --limit 3
```

![Terminal output of aat find for "gradle build fails": gradle-troubleshooting, android-build-resolver and gradle-build ranked with scores, reasons and how to invoke each](images/terminal-aat-find-gradle-build-fails.svg)

*`aat find` ranks capabilities and shows why each matched and how to invoke
it. The ranking comes from the catalog in the clone, so it is the same on
every machine at the same revision.*

### Verify

The toolkit separates what it can prove from what it cannot:

- `aat build --root . --execute` runs one allowed Gradle task through the
  verifier on a clean git checkout and prints the verdict. Without
  `--execute` it only plans.
- `aat verify` runs one allowed Gradle task and prints sealed evidence, and
  `aat gate` accepts or rejects that evidence for a revision; see
  [verifier.md](verifier.md).
- `aat ui-test` and `aat visual-diff`, and the plugin commands of the same
  names, judge UI interaction, accessibility and device gates, and compare
  screenshots with immutable reference images. They judge the evidence you
  supply in a JSON request file (test results, renders, device evidence);
  they do not themselves run UI tests, Gradle or any device tool, and write
  no file. See [cli.md](cli.md#ui-pipeline).
- The `mobile-verification` skill keeps emulator runs apart from physical
  devices.

[demo-walkthrough.md](demo-walkthrough.md) is a reproducible terminal
walkthrough from `doctor` to `release-readiness`, including `verify` and
`gate`, on a sample project.

## Commands

### Plugin commands

Type these in Claude Code. Each runs a read-only `aat` command and writes no
file. [plugin-commands.md](plugin-commands.md) describes each one.

| Command | What it does |
|---|---|
| `/agent-toolkit-for-android:start` | Onboarding: packs, tools, project facts and a first step |
| `/agent-toolkit-for-android:doctor` | Prerequisites, tool versions and operating system support |
| `/agent-toolkit-for-android:help` | The commands, discovery, aliases and evidence levels |
| `/agent-toolkit-for-android:find` | Ranked search by problem, name, alias or platform |
| `/agent-toolkit-for-android:agents` | List the agents |
| `/agent-toolkit-for-android:skills` | List the skills |
| `/agent-toolkit-for-android:inspect` | Static profile of an Android project |
| `/agent-toolkit-for-android:ui` | Screen contract from up to six kinds of UI input |
| `/agent-toolkit-for-android:ui-test` | UI interaction, accessibility and device gates |
| `/agent-toolkit-for-android:visual-diff` | Screenshots against immutable references |
| `/agent-toolkit-for-android:vibe` | Vibe Mode preview of a prompt or brief, or a run's status |

`/agent-toolkit-for-android:orchestrate` is the `orchestrate` skill, the
entry point for complex work, not a plugin command; see
[Add a feature to an existing app](#add-a-feature-to-an-existing-app).

### Terminal commands

`aat help` prints the same overview in a terminal:

![Terminal output of aat help: the plugin commands with their terminal equivalents, and the discovery, aliases, evidence and safety topics](images/terminal-aat-help.svg)

*`aat help` in the toolkit clone. The text comes from the toolkit, so it is
the same on every machine at the same revision.*

The terminal commands, grouped by purpose:

| Purpose | Commands |
|---|---|
| Set up and check | `--version`, `doctor`, `start`, `init`, `validate` |
| Read a project | `inspect`, `detect`, `check` |
| Find capabilities | `find`, `show`, `agents`, `skills`, `help`, `inventory` |
| Plan work | `feature`, `fix`, `build`, `fast-path`, `workflow-plan`, `pattern` |
| Run and verify | `build --execute`, `verify`, `gate`, `orchestrate`, `vibe` |
| UI checks | `ui`, `ui-test`, `visual-diff` |
| Packs and IDE | `packs`, `studio-config` |
| Performance | `perf-record`, `perf-compare` |
| Toolkit audits | `security-audit`, `reliability-drills`, `eval-scorecard`, `release-readiness`, `onboarding-benchmark` |

Every command, option and exit code is in [cli.md](cli.md). Exit code 0 is
success, 1 is a failed check, 2 is invalid usage or configuration, and 3 is
a missing prerequisite or an execution or environment error.

## Skills and agents

### Find one

- `/agent-toolkit-for-android:find <problem>` or `aat find <problem>` ranks
  capabilities by problem, synonym, name, alias or platform.
- `aat show <name>` prints the full instructions of one capability.
- `/agent-toolkit-for-android:skills` and `/agent-toolkit-for-android:agents`,
  or `aat skills` and `aat agents`, list them with short summaries.

![Terminal output of aat agents: 17 agents, each with its ID, name, pack, status and summary](images/terminal-aat-agents.svg)

*`aat agents` lists the 16 core agents and the one agent of the optional
pack. The list comes from the catalog in the clone; it is the same on every
machine at the same revision. A pack agent reaches a project only after
`aat packs enable`.*

<details>
<summary>The full skills list (<code>aat skills</code>)</summary>

![Terminal output of aat skills: 47 skills, each with its ID, name, pack, status and summary](images/terminal-aat-skills.svg)

*`aat skills` lists the 43 core skills and the 4 skills of the optional
pack. A pack skill reaches a project only after `aat packs enable`.*

</details>

### Invoke one

| Install path | Skill | Agent |
|---|---|---|
| Plugin (session trial or local install) | `/agent-toolkit-for-android:<skill>` | Ask for the `agent-toolkit-for-android:<agent>` agent |
| Manual copy | `/android-select-architecture` | Ask for the `android-architect` agent |
| Enabled pack | `/<skill>` | Ask for the `<agent>` agent |

You can also describe the task and let Claude Code choose a skill from its
description. Skills run with your session's permissions, so review what they
propose before you accept a change.

### Canonical names and aliases

The toolkit has 64 canonical assets: 17 agents and 47 skills, of which 1
agent and 4 skills are in the optional pack. The original requirement list
had more names; 151 of them are kept as compatibility aliases. An alias given
to `aat find` or `aat show` resolves to its canonical asset with a notice
naming it. The former plugin name `android-agent-toolkit` is accepted with a
notice. Aliases and the former plugin name are resolved by the toolkit
discovery commands (`aat find`, `aat show` and the matching plugin command
`/agent-toolkit-for-android:find`);
they are not necessarily usable directly as Claude Code slash commands. Use the canonical names in new prompts and scripts. The counts are
explained in the README's
[Explore the toolkit](../README.md#level-3-canonical-assets-and-compatibility-aliases)
section.

## Configuration

### Onboard a project with `aat init`

`aat init` adds a short managed section to your app's `CLAUDE.md` and creates
`.aat/config.json` when it is missing. Preview it first:

```
python3 /path/to/agent-toolkit-for-android/scripts/aat.py init --root <app> --dry-run
python3 /path/to/agent-toolkit-for-android/scripts/aat.py init --root <app>
```

Your existing text is kept: the section goes between two marker lines, and a
second run changes nothing. An existing `.aat/config.json` is never changed.
The file it creates records `claudeMd`, `createdBy`, `schemaVersion` and
`toolkitVersion`. See
[installation.md](installation.md#onboard-a-project-with-aat-init) and
[cli.md](cli.md#init).

For fuller guidance, merge
[templates/consumer-claude-guidance.md](../templates/consumer-claude-guidance.md)
into your app's `CLAUDE.md`. Do not copy this repository's
`.claude/CLAUDE.md`, which is for toolkit maintainers.

### Optional pack

`pack-specialist-devices` adds guidance for Wear OS, Glance widgets, Android
TV, Android Auto, Android XR and foldables. It is off by default and is not
part of the plugin. Enable it per project:

```
python3 /path/to/agent-toolkit-for-android/scripts/aat.py packs enable pack-specialist-devices --root <app> --dry-run
python3 /path/to/agent-toolkit-for-android/scripts/aat.py packs enable pack-specialist-devices --root <app>
```

`enable` copies the pack's agent and skills into the app's `.claude/` and
records them in `.aat/packs.json`; `disable` removes the unchanged copies.
The pack is experimental: it has not been verified on any device. See
[packs.md](packs.md).

![Terminal output of aat packs list: pack-specialist-devices 0.2.0-rc.1, disabled, default off, 1 agent and 4 skills](images/terminal-aat-packs-list.svg)

*`aat packs list` run with the toolkit clone itself as the root, where the
pack is not enabled. Run it with `--root <app>` to see the state in your
app.*

### Android Studio

`aat studio-config --root <app>` prints terminal commands and an External
Tools file for `inspect`, `doctor`, `verify`, `gate` and `security-audit`.
It writes nothing. The presets have not been imported into or run from an
Android Studio installation. See [android-studio.md](android-studio.md).

### Continuous integration

`templates/ci/` holds GitHub Actions, GitLab CI and Jenkins templates that run
the deterministic `aat` checks in your Android project. None of them starts a
model or needs a secret. Replace every value in angle brackets, including the
pinned toolkit commit, before the first run. See
[ci-templates.md](ci-templates.md) and the
[templates index](../templates/README.md).

## The demonstration app

[Focus Garden](https://github.com/synchz/focus-garden-android) is a separate
demonstration app used for onboarding. The images below are three of its
screens in the light theme, loaded from that repository; this repository
does not store them.

| Focus | Garden | History |
|---|---|---|
| <img src="https://raw.githubusercontent.com/synchz/focus-garden-android/d35f31b31586ac17e15811bebcd19ed5c2eeb068/docs/screenshots/focus-idle-light.png" width="260" alt="Focus Garden focus screen before a session starts: session length and tag choices, a 25:00 timer and a Start button, in the light theme"> | <img src="https://raw.githubusercontent.com/synchz/focus-garden-android/d35f31b31586ac17e15811bebcd19ed5c2eeb068/docs/screenshots/garden-light.png" width="260" alt="Focus Garden garden screen: milestones with progress and a grid of grown plants, in the light theme"> | <img src="https://raw.githubusercontent.com/synchz/focus-garden-android/d35f31b31586ac17e15811bebcd19ed5c2eeb068/docs/screenshots/history-light.png" width="260" alt="Focus Garden history screen: all-time totals, the daily streak and a bar chart of the last 7 days, in the light theme"> |

*Focus Garden screens from an API 34 emulator in its CI, with seeded sample
sessions. They are the demonstration app's published screenshots from its
`beta` branch (commit `d35f31b`), byte for byte identical to the captures in
its CI screenshot artifact, shown here at a width of 260 pixels. They show
the demonstration app; they are not evidence that any toolkit capability was
verified on a device. Emulator evidence for Focus Garden is project level
only, and the physical-device release test has not been run; see
[status.md](status.md).*

## Troubleshooting

| Problem | Where to look |
|---|---|
| A plugin command failed | [troubleshooting.md](troubleshooting.md#a-plugin-command-failed) |
| A skill or agent is not listed after install | [troubleshooting.md](troubleshooting.md#the-skill-or-agent-is-not-listed-after-a-plugin-install) |
| Both a plugin and a manual copy are installed | [troubleshooting.md](troubleshooting.md#both-a-plugin-and-a-manual-copy-are-installed) |
| `aat doctor` reports a problem | [troubleshooting.md](troubleshooting.md#aat-doctor-reports-a-problem) |
| Files are left after removal | [troubleshooting.md](troubleshooting.md#files-are-left-after-removal) |
| `aat detect` reports a broken build | Restore the Gradle wrapper, then follow the `build-recovery` path it prints; see [cli.md](cli.md#detect) |
| `aat init` refuses to write | Read the message: it names the file, link or leftover temporary file it refused; see [cli.md](cli.md#init) |

## Frequently asked questions

**Is there an `aat` command to install?**
No. Run `python3 /path/to/agent-toolkit-for-android/scripts/aat.py`, or
`py` in place of `python3` on Windows if that is how Python is installed.
Nothing is installed with pip.

**Does the toolkit run my Gradle build?**
The read-only commands never do: `start`, `doctor`, `inspect`, `detect`,
`find`, `help`, the UI commands and the planning shortcuts. `aat verify`,
`aat work` and `aat build --execute` run allowed Gradle tasks, and so can an
orchestrated run, including Vibe Mode with `--execute`. See
[cli.md](cli.md).

**Do the agents change my code?**
No. The toolkit's agents read and report. Skills run in your session with its
permissions, so Claude Code's permission prompts still apply.

**Does it open network connections?**
The `aat` command line opens no network connection itself. Claude Code
sessions, and live runs started with `--live`, use Claude Code as usual, and
Claude Code itself can access the network. Gradle builds and project scripts
that the toolkit runs, for example through `aat verify` or
`aat build --execute`, can also access the network. The toolkit does not
provide network isolation; use a host firewall, proxy or container if you
need it. See [security.md](security.md).

**Does it work with XML Views?**
Yes. An existing XML screen is changed in place with Views and ViewBinding,
and is not migrated to Compose unless you ask.

**Which platforms and versions are supported?**
Claude Code 2.1.332 on Linux, local plugin scope, is what has been tested.
Other versions, macOS and Windows have not been run in the current records.
See [compatibility.md](compatibility.md).

**Is it verified on Android devices?**
Apps built with the toolkit compiled and passed their JVM tests, and
emulator evidence exists at project level only. No capability has its own
emulator or physical-device run, and the physical-device release test has
not been run. See [status.md](status.md).

**How do I update or remove it?**
Follow "Updating and rolling back the plugin" and "Removal" in
[installation.md](installation.md).

**Where are the plans for future work?**
In [roadmap.md](roadmap.md).
