# Installation

Choose the path that matches what you want to do. All three use a local
clone of this repository. An install from a remote marketplace has not been
run; see [Step 3](#step-3-remote-marketplace-install).

| Path | Use it when | What you get | Changes in your app |
|---|---|---|---|
| 1. Session-only trial | You want to try the toolkit now, with no setup | Every plugin skill, agent and command, for one Claude Code session | None |
| 2. Persistent local plugin install (recommended) | You use the toolkit for daily work | The same assets in every session in that app, at a recorded revision | `.claude/settings.local.json`, personal and not committed |
| 3. Advanced manual copy | You must commit the assets into the app repository | One skill and one agent only, under plain names | `.claude/skills/` and `.claude/agents/` |

Evidence for each path is in [status.md](status.md).

## Prerequisites

- Claude Code. Only version 2.1.332 has been tested; see
  [compatibility.md](compatibility.md). `python3 scripts/aat.py doctor --root .`
  in the toolkit clone reports what is missing.
- git, and a clean clone of this repository:
  `git clone https://github.com/synchz/agent-toolkit-for-android.git`,
  which checks out the default branch, `main`. The default branch is the
  stable installation target. If the clone of `main` has no
  `.claude-plugin/plugin.json` or `scripts/aat.py`, version 0.2.0 has not
  reached `main`; to preview it, clone `beta` and pin a reviewed commit
  instead:
  `git clone --branch beta https://github.com/synchz/agent-toolkit-for-android.git`,
  then `git checkout <commit>` inside the clone.
- Python 3.11 or newer for the `aat` command line and the plugin commands.
  Standard library only; nothing is installed with pip.
- An Android app repository, new or existing. The toolkit never runs its
  Gradle build unless you ask for an `aat verify` or `aat work` run. `aat
  work` runs the automatic checks of its TaskSpec, each of which invokes
  `./gradlew <task>` and needs a Gradle wrapper in the project root.
- Optional: Android Studio. `python3 scripts/aat.py studio-config --root PATH`
  prints terminal commands and an External Tools file for the deterministic
  `aat` commands, without changing the IDE or the project; see
  [android-studio.md](android-studio.md).

## Path 1: Session-only trial

The fastest way to try the toolkit. From your Android app repository, start
Claude Code with the clone's absolute path:

```
claude --plugin-dir /abs/path/to/agent-toolkit-for-android
```

Then run `/agent-toolkit-for-android:start` or
`/agent-toolkit-for-android:doctor` and describe your task. The plugin is
loaded for that session only, under the id
`agent-toolkit-for-android@inline`, and no settings file is written. Quit
the session to unload it; there is nothing to uninstall.

Observed on Claude Code 2.1.332: `--plugin-dir` loads the plugin for the
session; see [compatibility.md](compatibility.md). Each of the 11 plugin
commands ran in a Claude Code session in the validation campaign, on Claude
Code 2.1.332 with bypassed permission prompts; see
[verification/validation-campaign.md](verification/validation-campaign.md).
A run in the default permission mode is not recorded.

## Path 2: Persistent local plugin install (recommended)

Use this for daily work. The marketplace and the plugin are recorded in the
app's personal `.claude/settings.local.json`, so every new session in that
app loads the toolkit, and the installed revision is the revision of the
clone. The procedure, with removal, update and rollback, is in the next
section.

## Plugin install (local clone)

`TOOLKIT` is a clean local clone of this repository. `APP` is your Android
app repository. Add the marketplace from a clean clone: a working copy with
untracked or ignored files has those files copied into the plugin cache too.
Keep the clone in place while the plugin is installed, because the plugin
loads from it.

```bash
TOOLKIT="<path to agent-toolkit-for-android>"
APP="<path to your Android app repository>"

(
  unset CDPATH
  refuse() { echo "Refused, no plugin command was run: $1" >&2; exit 1; }
  [ -d "$APP" ] && [ -r "$APP" ] && [ -x "$APP" ] ||
    refuse "APP is not a readable directory."
  [ -d "$TOOLKIT" ] && [ -r "$TOOLKIT" ] && [ -x "$TOOLKIT" ] &&
    [ -f "$TOOLKIT/.claude-plugin/marketplace.json" ] &&
    [ -r "$TOOLKIT/.claude-plugin/marketplace.json" ] &&
    [ -f "$TOOLKIT/.claude-plugin/plugin.json" ] &&
    [ -r "$TOOLKIT/.claude-plugin/plugin.json" ] ||
    refuse "TOOLKIT is not a readable toolkit clone."
  case "$APP" in /*) ;; *) APP="./$APP" ;; esac
  case "$TOOLKIT" in /*) ;; *) TOOLKIT="./$TOOLKIT" ;; esac
  CLONE=$(cd -- "$TOOLKIT" && pwd) || refuse "cannot enter TOOLKIT."
  cd -- "$APP" || refuse "cannot enter APP."

  claude plugin marketplace add "$CLONE" --scope local &&
  claude plugin install agent-toolkit-for-android@agent-toolkit-for-android --scope local &&
  claude plugin list || {
    echo "A plugin command failed; the installation may be incomplete." >&2
    echo "See 'If a plugin command fails'." >&2
    exit 1
  }
)
```

Both paths are checked first, and each command runs only if the one before it
succeeded. A relative path gets a leading `./`, because `cd -- -` goes to the
previous directory. The block runs in a subshell, so a refusal does not close
your terminal, and it ends with a nonzero status on any refusal or failure.

How it works:

- `.claude-plugin/marketplace.json` at the toolkit root lists one plugin,
  with `source` set to `./`, the repository root itself.
- Local scope records the marketplace and the plugin in
  `$APP/.claude/settings.local.json`. That file is personal and is not
  committed.
- Claude Code loads the plugin in place from the clone and also writes a
  copy into its plugin cache. What is copied is audited in
  [verification/plugin-distribution.md](verification/plugin-distribution.md).
- Names from a plugin are namespaced:
  `agent-toolkit-for-android:android-select-architecture` and
  `agent-toolkit-for-android:android-architect`.

To confirm discovery, open Claude Code in `$APP` and ask which skills and
subagent types are available. Expect the two namespaced names above.

Observed: in a new empty workspace on Claude Code 2.1.332, both namespaced
names were discovered after this install. Neither was invoked. Those
discovery runs, and the package audit in the same record, used toolkit
revision `db11ee5`; discovery was not repeated at later revisions. See
[verification/plugin-distribution.md](verification/plugin-distribution.md).

Observed later, with no session or model call: install, repeated install,
removal, replacement and rollback on Claude Code 2.1.332, Linux, local scope,
at revisions `db11ee5` and `98b2569`. In the small test repositories the only
consumer file that changed was `.claude/settings.local.json`. See
[verification/installation-lifecycle.md](verification/installation-lifecycle.md).

Adding the marketplace or installing a second time exits 0 and leaves one
entry of each.

A remote marketplace from GitHub (`owner/repo`) was not run. The steps to
verify one before and after publication are in
[Marketplace distribution verification](#marketplace-distribution-verification).
Only Claude Code 2.1.332 was tested.

Removal for the plugin path:

```bash
APP="<path to your Android app repository>"

(
  unset CDPATH
  refuse() { echo "Refused, no plugin command was run: $1" >&2; exit 1; }
  [ -d "$APP" ] && [ -r "$APP" ] && [ -x "$APP" ] ||
    refuse "APP is not a readable directory."
  case "$APP" in /*) ;; *) APP="./$APP" ;; esac
  cd -- "$APP" || refuse "cannot enter APP."

  claude plugin uninstall agent-toolkit-for-android@agent-toolkit-for-android --scope local &&
  claude plugin marketplace remove agent-toolkit-for-android --scope local &&
  claude plugin list || {
    echo "A plugin command failed; the removal may be incomplete." >&2
    echo "See 'If a plugin command fails'." >&2
    exit 1
  }
)
```

Always keep `--scope local`. Documented: without `--scope`, `marketplace
remove` removes the marketplace from every settings scope. That command with
`--scope local` was run, including with another marketplace entry in the same settings file, and
that entry was kept.

Leftovers observed after removal:

- The cached copy of the plugin stays, marked as orphaned, under the Claude
  plugins cache, by default `~/.claude/plugins/cache/agent-toolkit-for-android/`.
  Documented: Claude Code removes it 14 days later, while at least one other
  plugin is installed. You can also delete that folder by hand.
- `$APP/.claude/settings.local.json` may stay, with empty `enabledPlugins`
  and `extraKnownMarketplaces` entries. It is personal and not committed.

### Updating and rolling back the plugin

Use a separate clean clone of the revision you want, `TOOLKIT_NEW`. Keep the
old clone, unchanged, until the replacement has succeeded and you have checked
it: it is what you recover from.

Revisions before the rename to Agent Toolkit for Android installed the plugin
as `android-agent-toolkit@android-agent-toolkit`. The block below uninstalls
the new name, so its first command fails on such an install. Remove the old
install first with
`claude plugin uninstall android-agent-toolkit@android-agent-toolkit --scope local`
and `claude plugin marketplace remove android-agent-toolkit --scope local`,
then use the install block at the top of this page. This sequence has not
been run.

Replace the plugin:

```bash
TOOLKIT_NEW="<path to a clean clone of the revision you want>"
APP="<path to your Android app repository>"

(
  unset CDPATH
  refuse() { echo "Refused, no plugin command was run: $1" >&2; exit 1; }
  [ -d "$APP" ] && [ -r "$APP" ] && [ -x "$APP" ] ||
    refuse "APP is not a readable directory."
  [ -d "$TOOLKIT_NEW" ] && [ -r "$TOOLKIT_NEW" ] && [ -x "$TOOLKIT_NEW" ] &&
    [ -f "$TOOLKIT_NEW/.claude-plugin/marketplace.json" ] &&
    [ -r "$TOOLKIT_NEW/.claude-plugin/marketplace.json" ] &&
    [ -f "$TOOLKIT_NEW/.claude-plugin/plugin.json" ] &&
    [ -r "$TOOLKIT_NEW/.claude-plugin/plugin.json" ] ||
    refuse "TOOLKIT_NEW is not a readable toolkit clone."
  case "$APP" in /*) ;; *) APP="./$APP" ;; esac
  case "$TOOLKIT_NEW" in /*) ;; *) TOOLKIT_NEW="./$TOOLKIT_NEW" ;; esac
  CLONE=$(cd -- "$TOOLKIT_NEW" && pwd) || refuse "cannot enter TOOLKIT_NEW."
  cd -- "$APP" || refuse "cannot enter APP."

  claude plugin uninstall agent-toolkit-for-android@agent-toolkit-for-android --scope local &&
  claude plugin marketplace remove agent-toolkit-for-android --scope local &&
  claude plugin marketplace add "$CLONE" --scope local &&
  claude plugin install agent-toolkit-for-android@agent-toolkit-for-android --scope local &&
  claude plugin list || {
    echo "A plugin command failed; the replacement may be incomplete." >&2
    echo "See 'If a plugin command fails'." >&2
    exit 1
  }
)
```

Check that "Read from" names the new clone. Start a new Claude Code session
afterwards. To roll back, run the same block with a clone of the older
revision. The `claude` commands were run in this order in both directions. The
checks around them, and stopping on a failure, were tested with a stub
`claude` only.

### If a plugin command fails

Read the command's own error, then, in the app directory, run
`claude plugin list` and `claude plugin marketplace list` to see what is left.
Do not rerun the replacement block when the plugin is no longer listed: its
first command is the uninstall.

- **The plugin is still listed.** After a failed uninstall, nothing was
  replaced. After a failed final listing, check which clone "Read from" names.
- **A replacement stopped after the uninstall.** Go back to the old clone:
  1. If `agent-toolkit-for-android` is still a listed marketplace, run
     `claude plugin marketplace remove agent-toolkit-for-android --scope local` in
     the app directory. If that fails, stop and resolve its error first.
  2. Run the install block at the top of this page with `TOOLKIT` set to the
     old clone. Check that "Read from" names it.
- **An installation stopped.** Resolve the error and run the install block
  again.
- **A removal stopped after the uninstall.** Run only the `marketplace remove`
  command above.

These recovery steps follow from the commands used; a real failed replacement
was not run.

Two things are not a full replacement:

- **Moving the clone** (`git pull`, `git checkout`). The plugin is read from
  the clone, so its files change with no command. The CLI says edits there
  take effect at the next session start or `/reload-plugins`; no session was
  run to confirm it. The cached copy and the recorded commit stay old. Leave a
  clone in use at its revision.
- **`claude plugin update`.** Run after `marketplace update`, it exited 0 and
  reported nothing to update. The manifest version was the same at both
  revisions. The cached copy and the recorded commit stayed old.

### Limits of the plugin path

Tested: Claude Code 2.1.332, Linux, local scope, revisions `db11ee5` and
`98b2569`, small unbuilt repositories. Not run:

- user and project scope, a remote marketplace, interactive `/plugin`;
- other Claude Code versions, macOS and Windows;
- an update between different manifest versions;
- deleting the clone while the plugin is installed;
- `/reload-plugins`, and discovery or invocation after a replacement;
- a real Android application.

## Marketplace distribution verification

Run these steps before a local or remote marketplace install is offered to
anyone. The first step needs no Claude Code session and makes no network
call.

### Step 1: Offline readiness check

From the toolkit clone:

```
python3 scripts/aat.py release-readiness --root . --format json
```

The `marketplace-distribution` gate, and the `distribution` object in the
JSON document, come from `release.check_distribution`. Before it reads or
walks any manifest, asset or pack directory it looks at every path component
from the toolkit root down, without following it, and refuses the path when
any component is a symbolic link or a Windows junction, for example a linked
`.claude`, `.claude-plugin` or `.claude/agents` directory. It then refuses a
path whose real path lies outside the toolkit. It checks:

- `plugin-manifest`: `.claude-plugin/plugin.json` is strict JSON with a
  nonblank `name` of lowercase letters, digits and single hyphens, a
  `version`, `description`, `license`, `author.name`, `skills`, `commands`
  and a nonempty `agents` list. A trailing newline in the name is refused.
- `marketplace-manifest`: `.claude-plugin/marketplace.json` is required, as
  the structural validator requires it. It is strict JSON with a `name`, an
  `owner.name` and exactly one `plugins` entry named like the plugin; no two
  entries share a name. That entry's `source` must be
  `./`, the repository root. A subdirectory source is refused, because the
  offline archive holds only the root `.claude-plugin/plugin.json`.
- `version-parity`: the `plugin.json` version is a strict Semantic
  Versioning 2.0.0 version (no leading zero in a numeric part or numeric
  prerelease identifier, no empty identifier, no trailing newline) and
  equals the version `aat --version` reports; a `version` in the
  marketplace entry must equal it too.
- `asset-paths`: every `skills`, `commands` and `agents` path is a string
  that starts with `./`, has no `..` segment or backslash, exists inside the
  plugin and neither is nor goes through a symbolic link, so an explicit
  `null` fails; every skill has a `SKILL.md`; every agent file next to the
  listed ones is listed.
- `pack-leakage`: no manifest value names `packs/`, no shipped file lies
  under `packs/`, no listed agent and no shipped skill directory shares a
  name with a pack agent or skill (commands and other Markdown files are not
  compared), and every pack keeps `default_enabled` false.
- `offline-install`: the files the manifests name are written to a
  reproducible zip in a temporary directory, only after the checks above
  pass and every payload file passes the path check again. The zip is
  extracted to a second temporary directory with absolute, `..` and link
  members refused, compared byte for byte with the source and checked again
  with the steps above. The archive
  sha256 and file count are reported, and both directories are removed.

The gate passes only when all six checks pass. The check does not run Claude
Code, does not contact a marketplace and does not prove that a session
discovers the installed assets.

### Step 2: Local marketplace install

Run the [Plugin install (local clone)](#plugin-install-local-clone) block from
a clean clone at the revision checked in step 1, then confirm discovery of the
two namespaced names as described there.

### Step 3: Remote marketplace install

Not run. A remote marketplace from GitHub is added by its `owner/repo` name
(Documented). An `owner/repo` marketplace add resolves to the repository's
default branch, `main`, so it carries the plugin only if `0.2.0` has
reached `main`. After step 1 passes on the published revision, in a scratch app
repository:

```
claude plugin marketplace add synchz/agent-toolkit-for-android --scope local
claude plugin install agent-toolkit-for-android@agent-toolkit-for-android --scope local
claude plugin list
```

Expect `agent-toolkit-for-android` in the list with the version step 1
reported, then confirm discovery as in step 2. Remove it with the removal
block of the plugin path. Record the Claude Code version, the revision and
each exit code in `docs/verification/` before the remote install is
described as working.

## Conflict handling (shadowing rules)

### Do not install both ways

A project copy of the agent at `.claude/agents/android-architect.md` shadows
the plugin agent (Documented), and the skill could then be listed under
both names. Pick one path per app.

### Shadowing rules

- Plugin names are namespaced (`agent-toolkit-for-android:<name>`); manual
  copies and your own assets use plain names. A plain-named project agent
  takes precedence over a plugin agent of the same name (Documented).
- A same-named skill or agent in `~/.claude/skills/` or `~/.claude/agents/`
  can make it unclear which one Claude Code uses. Rename or remove one.
- If a destination of the manual copy already exists, the copy blocks refuse
  and change nothing; see "Before you copy".
- Plugin commands never shadow built-in commands such as `/help`: they are
  always called with the `agent-toolkit-for-android:` prefix.

## Optional packs

The plugin and the manual copy install the core Android assets only. The
specialist devices pack under `packs/`, `pack-specialist-devices`, is never
installed by default. To add it to an app, run
`aat packs enable pack-specialist-devices --root <app>` from the toolkit; it
copies the pack's agent and skills into the app's `.claude/` and records
them, and `aat packs disable pack-specialist-devices --root <app>` removes the
unchanged copies. See
[packs.md](packs.md).

## Onboard a project with aat init

After either install path, `aat init` adds a short toolkit section to the
app's `CLAUDE.md` and creates `.aat/config.json`. Preview it first; with
`--dry-run` nothing is written and each planned change is printed as a
unified diff:

```text
python3 <path to agent-toolkit-for-android>/scripts/aat.py init --root <app> --dry-run
python3 <path to agent-toolkit-for-android>/scripts/aat.py init --root <app>
```

- It inspects the app read-only first, as `aat inspect` does, and never runs
  Gradle.
- An existing `CLAUDE.md` is kept: the section is appended after your text,
  between two marker lines, and a later run rewrites only the lines between
  those markers. Without a root `CLAUDE.md`, an existing `.claude/CLAUDE.md`
  is used; otherwise a root `CLAUDE.md` is created.
- `.aat/config.json` is created only when it is missing and never changed.
- Running it twice changes nothing the second time.
- It refuses, with nothing written, a `CLAUDE.md`, `.claude/`, `.aat/` or
  `.aat/config.json` that is a link or of the wrong type, a hard-linked
  `CLAUDE.md`, repeated or unbalanced markers, a `CLAUDE.md` that is not
  UTF-8 or would be larger than 1 MiB, a leftover temporary file of an
  interrupted run, and the toolkit clone itself. A `CLAUDE.md`, directory or
  root that changes between the plan and the checks before writing is
  refused too. A change in the last moment before a write is not always
  seen: on Linux, where the file system supports it, a replaced `CLAUDE.md`
  is detected and kept, but elsewhere it is overwritten and the run reports
  success. Run it when nothing else changes the project; see
  [cli.md](cli.md#init).
- `--format json` prints the same plan as one JSON document. It holds the
  whole new `CLAUDE.md`, your existing instructions included, so review it
  before sharing it in public logs.

The section is a short summary. The full guidance to merge is still
[templates/consumer-claude-guidance.md](../templates/consumer-claude-guidance.md);
see "After you copy". See [cli.md](cli.md#init) for the output.

## Path 3: Advanced manual copy

Copy one skill directory and one agent file into the app repository, so they
are committed with the app. Manual copy is **not** equivalent to a toolkit
install:

- only the architecture skill and the architect agent are copied, under
  plain names;
- there are no plugin commands (`/agent-toolkit-for-android:start`,
  `doctor`, `find`, `vibe`, `help` and the others);
- the `aat` command line and its scripts are not in the app; run them from
  the toolkit clone;
- no hooks are shipped by the toolkit in either path, and the optional pack
  is discovered only through `aat packs` from the clone.

Discovery after a manual copy has not been run. Prefer path 2 unless the
assets must be committed.

## What gets installed (manual copy)

This section and the ones after it describe the manual-copy path. The Bash
copy and removal blocks are run against temporary directories, on Linux, by
`scripts/test_installation_docs.py`. The PowerShell blocks were not run; only
their text is checked. No
steps have been carried out against a real consumer project, and discovery
after a manual copy was not run.

| Source in the toolkit | Destination in your app |
|---|---|
| `.claude/skills/android-select-architecture/` (the whole directory, including `references/`) | `.claude/skills/android-select-architecture/` |
| `.claude/agents/android-architect.md` | `.claude/agents/android-architect.md` |

Nothing else is copied. In particular, do not copy the toolkit's maintainer
file, `.claude/CLAUDE.md`, `docs/`, `scripts/` or `.gitignore` into your app. The reasons are in
[repository-boundaries.md](repository-boundaries.md).

The agent preloads the skill, so install both. If you install only the skill,
it works on its own. Installing only the agent is not supported.

## Before you copy

1. Have a local copy of the toolkit and note its revision:

   ```
   git -C <toolkit-path> rev-parse --short HEAD
   git -C <toolkit-path> status --short
   ```

   If the second command prints anything, the copy has uncommitted changes and
   the revision alone does not identify what you are installing. Commit or
   note that.

2. Check for name conflicts in your app. If either destination already
   exists, stop and decide deliberately: keep yours, or back it up and
   replace it. Do not merge the two by hand.

   `.claude`, `.claude/skills` and `.claude/agents` in your app must be real
   folders or absent. Installing or removing through a symbolic link, a
   directory junction or another reparse point is not supported: it could
   change files outside your app. The blocks below refuse it. Some cloud-sync
   folders are reparse points and are refused too.

   Also check your user-level folders, `~/.claude/skills/` and
   `~/.claude/agents/`, for the same names. A same-named asset there can make
   it unclear which one Claude Code uses.

## Copy: PowerShell (Windows)

Set both paths explicitly. Run from anywhere.

```powershell
$Toolkit = '<path to agent-toolkit-for-android>'
$App     = '<path to your Android app repository>'

& {
    $ErrorActionPreference = "Stop"

    function Get-Entry($Folder, $Name) {
        if (Test-Path -LiteralPath $Folder -PathType Container) {
            Get-ChildItem -LiteralPath $Folder -Force |
                Where-Object { $_.Name -eq $Name }
        }
    }
    function Test-Reparse($Item) {
        [bool]($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)
    }

    $Root = Get-Item -LiteralPath $App -Force
    if ($Root -isnot [IO.DirectoryInfo]) { throw "App is not a directory." }
    $Claude = Join-Path $Root.FullName ".claude"
    $Skills = Join-Path $Claude "skills"
    $Agents = Join-Path $Claude "agents"
    foreach ($Pair in @(@($Root.FullName, ".claude"), @($Claude, "skills"),
                        @($Claude, "agents"))) {
        $Entry = Get-Entry $Pair[0] $Pair[1]
        if ($Entry -and (Test-Reparse $Entry)) {
            throw "Refused: $($Entry.FullName) is a link, junction or reparse point."
        }
        if ($Entry -and -not $Entry.PSIsContainer) {
            throw "Refused: $($Entry.FullName) is not a directory."
        }
    }
    $SkillDst = Join-Path $Skills "android-select-architecture"
    $AgentDst = Join-Path $Agents "android-architect.md"

    $Source = Get-Item -LiteralPath $Toolkit -Force
    if ($Source -isnot [IO.DirectoryInfo]) { throw "Toolkit is not a directory." }
    $SkillSrc = Join-Path $Source.FullName ".claude\skills\android-select-architecture"
    $AgentSrc = Join-Path $Source.FullName ".claude\agents\android-architect.md"
    if (-not (Test-Path -LiteralPath (Join-Path $SkillSrc "SKILL.md") -PathType Leaf) -or
        -not (Test-Path -LiteralPath $AgentSrc -PathType Leaf)) {
        throw "Toolkit does not contain both assets. Nothing was changed."
    }
    if ((Get-Entry $Skills "android-select-architecture") -or
        (Get-Entry $Agents "android-architect.md")) {
        throw "Destination already exists. Resolve the conflict before installing."
    }

    $Started = @()
    try {
        [IO.Directory]::CreateDirectory($Skills) | Out-Null
        [IO.Directory]::CreateDirectory($Agents) | Out-Null
        $Started += $SkillDst
        Copy-Item -LiteralPath $SkillSrc -Destination $SkillDst -Recurse
        $Started += $AgentDst
        Copy-Item -LiteralPath $AgentSrc -Destination $AgentDst
        if (-not (Test-Path -LiteralPath (Join-Path $SkillDst "SKILL.md") -PathType Leaf) -or
            -not (Test-Path -LiteralPath $AgentDst -PathType Leaf)) {
            throw "The copied files are not at the destination."
        }
    } catch {
        Write-Warning "Copy failed: $_"
        Write-Warning "Removing what this attempt created: $Started"
        foreach ($Path in $Started) {
            if (Test-Path -LiteralPath $Path) {
                Remove-Item -LiteralPath $Path -Recurse -Force
            }
        }
        throw "Installation incomplete. Check both destinations before retrying."
    }
}
```

## Copy: Bash (macOS, Linux, Git Bash)

```bash
TOOLKIT="<path to agent-toolkit-for-android>"
APP="<path to your Android app repository>"

SKILL_SRC="$TOOLKIT/.claude/skills/android-select-architecture"
AGENT_SRC="$TOOLKIT/.claude/agents/android-architect.md"
SKILL_DST="$APP/.claude/skills/android-select-architecture"
AGENT_DST="$APP/.claude/agents/android-architect.md"

(
  fail() { echo "$1" >&2; exit 1; }
  refuse() { fail "Refused, nothing was changed: $1"; }
  undo() {
    rm -rf -- "$@" &&
      fail "Copy failed. What this attempt copied was removed."
    fail "Copy failed, installation incomplete. Inspect, then delete: $*"
  }
  [ -d "$APP" ] && [ -r "$APP" ] && [ -x "$APP" ] ||
    refuse "APP is not a readable directory."
  [ -d "$TOOLKIT" ] && [ -d "$SKILL_SRC" ] && [ -f "$SKILL_SRC/SKILL.md" ] ||
    refuse "the skill is missing from TOOLKIT."
  [ -f "$AGENT_SRC" ] || refuse "the agent is missing from TOOLKIT."
  for DIR in "$APP/.claude" "$APP/.claude/skills" "$APP/.claude/agents"; do
    [ ! -L "$DIR" ] || refuse "$DIR is a symbolic link."
    [ ! -e "$DIR" ] || [ -d "$DIR" ] || refuse "$DIR is not a directory."
  done
  if [ -e "$SKILL_DST" ] || [ -L "$SKILL_DST" ] ||
     [ -e "$AGENT_DST" ] || [ -L "$AGENT_DST" ]; then
    fail "Destination already exists. Resolve the conflict before installing."
  fi

  mkdir -p -- "$APP/.claude/skills" "$APP/.claude/agents" ||
    fail "Cannot create the destination folders. No asset was copied."
  cp -R -- "$SKILL_SRC" "$SKILL_DST" || undo "$SKILL_DST"
  cp -- "$AGENT_SRC" "$AGENT_DST" || undo "$SKILL_DST" "$AGENT_DST"
)
```

Both blocks check the app path, both source assets, the parent folders and the
destinations before they create anything, and stop at the first failure. The
Bash block returns a nonzero status for every refusal and failure; the
PowerShell block throws. If a copy fails, only the destinations that this
attempt started to copy are removed; both were absent when it began. Empty
`.claude/` folders that it created may stay. If it reports an incomplete
installation, or was interrupted, check both destinations, delete only what
that attempt created, and run the block again. In the Bash copy and removal
blocks, `--` keeps a relative path that starts with `-` from being read as
options.

Neither block is written to touch your `CLAUDE.md`, `.claude/settings.json` or
any other existing file, and neither protects against another process
changing the same folders while it runs.

## After you copy

1. **Record the version.** Merge the section from
   [templates/consumer-claude-guidance.md](../templates/consumer-claude-guidance.md)
   into your app's existing `CLAUDE.md` and fill in the toolkit revision and
   date. Merge it; do not replace your file. If your app has no `CLAUDE.md`,
   create one for your app and include the section.

2. **Make Claude Code pick up the files.** Claude Code watches existing
   `.claude/skills/` and `.claude/agents/` folders. If either folder did not
   exist when your session started, restart Claude Code in the app
   repository (for skills, `/reload-skills` is the documented alternative).

3. **Confirm discovery.** In Claude Code, opened in your app repository:

   - type `/android-select-architecture` and confirm it is offered in the
     slash-command menu (plain name for manual copy);
   - ask "Which subagents are available in this project?" and confirm
     `android-architect` is listed (plain name for manual copy).

   If either is missing, the files are not installed correctly for your
   Claude Code version. Do not proceed as though they were.

4. Commit the installed files in your app repository so that teammates get
   the same version.

## Updating

Back up any local change you made to the installed files, remove them as
described below, then install again from the
newer toolkit revision and update the recorded revision. Do not edit the
installed files in place; local edits make the recorded revision untrue.

## Removal

**Remove these two paths only if you have confirmed that the toolkit installed
them.** The names alone do not show that: if the copy block refused because a
destination already existed, that asset is yours. Nothing records ownership for
you. Check that your `CLAUDE.md` records a toolkit revision, and compare both
paths with a toolkit clone at that revision, for example with `diff -r`. A
difference means local edits or another origin.

**Back up locally modified assets first.** Removal deletes them, and an update
replaces them.

The blocks delete exactly the two installed paths and nothing else. They set
the app path again, because in a new shell the variable from the copy step is
empty. They refuse, without deleting anything, when the app path is invalid,
when a parent folder or an asset is a link, or when either asset is missing.
If only one asset is there, confirm where it came from and handle it by hand.

PowerShell:

```powershell
$App = '<path to your Android app repository>'

& {
    $ErrorActionPreference = "Stop"

    function Get-Entry($Folder, $Name) {
        if (Test-Path -LiteralPath $Folder -PathType Container) {
            Get-ChildItem -LiteralPath $Folder -Force |
                Where-Object { $_.Name -eq $Name }
        }
    }
    function Test-Reparse($Item) {
        [bool]($Item.Attributes -band [IO.FileAttributes]::ReparsePoint)
    }

    $Root = Get-Item -LiteralPath $App -Force
    if ($Root -isnot [IO.DirectoryInfo]) { throw "App is not a directory." }
    $Claude = Join-Path $Root.FullName ".claude"
    $Skills = Join-Path $Claude "skills"
    $Agents = Join-Path $Claude "agents"
    foreach ($Pair in @(@($Root.FullName, ".claude"), @($Claude, "skills"),
                        @($Claude, "agents"))) {
        $Entry = Get-Entry $Pair[0] $Pair[1]
        if ($Entry -and (Test-Reparse $Entry)) {
            throw "Refused: $($Entry.FullName) is a link, junction or reparse point."
        }
        if ($Entry -and -not $Entry.PSIsContainer) {
            throw "Refused: $($Entry.FullName) is not a directory."
        }
    }
    $SkillDst = Join-Path $Skills "android-select-architecture"
    $AgentDst = Join-Path $Agents "android-architect.md"

    $Skill = Get-Entry $Skills "android-select-architecture"
    $Agent = Get-Entry $Agents "android-architect.md"
    if (-not $Skill -or -not $Skill.PSIsContainer -or (Test-Reparse $Skill)) {
        throw "Refused: the installed skill is missing, or is not a real directory."
    }
    if (-not $Agent -or $Agent.PSIsContainer -or (Test-Reparse $Agent)) {
        throw "Refused: the installed agent is missing, or is not a real file."
    }
    if (Get-ChildItem -LiteralPath $SkillDst -Recurse -Force |
            Where-Object { Test-Reparse $_ }) {
        throw "Refused: the skill contains a link, junction or reparse point."
    }
    Remove-Item -LiteralPath $SkillDst -Recurse
    Remove-Item -LiteralPath $AgentDst
}
```

Bash:

```bash
APP="<path to your Android app repository>"

SKILL_DST="$APP/.claude/skills/android-select-architecture"
AGENT_DST="$APP/.claude/agents/android-architect.md"

(
  fail() { echo "$1" >&2; exit 1; }
  refuse() { fail "Refused, nothing was changed: $1"; }
  [ -d "$APP" ] && [ -r "$APP" ] && [ -x "$APP" ] ||
    refuse "APP is not a readable directory."
  for DIR in "$APP/.claude" "$APP/.claude/skills" "$APP/.claude/agents"; do
    [ ! -L "$DIR" ] || refuse "$DIR is a symbolic link."
    [ ! -e "$DIR" ] || [ -d "$DIR" ] || refuse "$DIR is not a directory."
  done
  [ -d "$SKILL_DST" ] && [ ! -L "$SKILL_DST" ] ||
    refuse "the installed skill is missing, or is not a real directory."
  [ -f "$AGENT_DST" ] && [ ! -L "$AGENT_DST" ] ||
    refuse "the installed agent is missing, or is not a real file."

  rm -r -- "$SKILL_DST" || fail "Removal incomplete. Check: $SKILL_DST"
  rm -- "$AGENT_DST" || fail "Removal incomplete. Check: $AGENT_DST"
)
```

Then remove the "Android toolkit assets" section from your app's `CLAUDE.md`.
Leave `.claude/skills/` and `.claude/agents/` themselves in place if they hold
anything else. Architecture decision records and code that the skill created
in your app belong to your app and are not removed.

## Upgrade

- **Path 1.** Move the clone to the revision you want (`git -C <toolkit-path>
  checkout <revision>`) and start a new session.
- **Path 2.** Use a separate clean clone of the new revision and follow
  "Updating and rolling back the plugin" above.
- **Path 3.** Follow "Updating" above: back up local changes, remove, copy
  again from the new revision and update the revision in your `CLAUDE.md`.

## Rollback

Rollback is an upgrade to the older revision. For path 2, keep the old clone
unchanged until the replacement has been checked, and run the replacement
block with it. For path 3, remove the assets and copy them again from a
clone at the older revision. Neither path changes your app's own code or
decision records.

Revisions before the rename to Agent Toolkit for Android name their
marketplace `android-agent-toolkit`, so the replacement block does not roll
back to them. To roll back to such a revision on path 2, remove the current
plugin and marketplace, add the old clone and install it under the old id:

```bash
claude plugin uninstall agent-toolkit-for-android@agent-toolkit-for-android --scope local
claude plugin marketplace remove agent-toolkit-for-android --scope local
claude plugin marketplace add "<path to the old clone>" --scope local
claude plugin install android-agent-toolkit@android-agent-toolkit --scope local
```

This pre-rename rollback has not been run.

## Uninstall

- **Path 1.** End the session. Nothing was written.
- **Path 2.** Run the block under "Removal for the plugin path" above, then
  see "Leftovers observed after removal".
- **Path 3.** Follow "Removal" above, then remove the "Android toolkit
  assets" section from your `CLAUDE.md`.

Code, tests and architecture decision records that the toolkit helped create
belong to your app and are never removed.

## Version compatibility

- Claude Code 2.1.332 is the only tested version, on Linux, local scope.
  `python3 scripts/check_claude_code.py`, run from the toolkit clone (or
  `python3 "/absolute/path/to/agent-toolkit-for-android/scripts/check_claude_code.py"`
  from anywhere else), reports whether your version is the recorded one; an untested version is not known to fail.
- Python 3.11 or newer; 3.11 and 3.13 run in CI.
- git 2.45 or newer for validating a checkout.
- Plugin ids from before the rename to Agent Toolkit for Android
  (`android-agent-toolkit@android-agent-toolkit`) must be removed first; see
  "Updating and rolling back the plugin".

The full table, and what was not run, is in
[compatibility.md](compatibility.md).

## Permission guidance

- Keep Claude Code in its default permission mode, or a stricter one, and
  approve write and shell actions one at a time. Do not use the
  bypass-permissions mode in production repositories or on machines that
  hold credentials.
- The toolkit's agents declare only `Read`, `Glob` and `Grep`, and each
  plugin command may run only its read-only `aat` subcommand. Skills run with
  your session's permissions.
- These declarations are auditable, not an OS sandbox. See
  [security.md](security.md) for the boundary between toolkit checks and
  host controls.
