# Installation

There are two ways to install the toolkit into an Android app:

1. **Local plugin install** from a local clone of the toolkit. This is the
   first path, described in the next section.
2. **Manual copy** of one skill directory and one agent file into the app's
   repository. This is the second path, described from "What gets installed
   (manual copy)" onward.

Evidence for each path is in [status.md](status.md).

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

A remote marketplace from GitHub (`owner/repo`) was not run and is not
documented here. Only Claude Code 2.1.332 was tested.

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

## Do not install both ways

A project copy of the agent at `.claude/agents/android-architect.md` shadows
the plugin agent (Documented), and the skill could then be listed under
both names. Pick one path per app.

## Optional packs

The plugin and the manual copy install the core Android assets only. The
specialist devices pack under `packs/`, `pack-specialist-devices`, is never
installed by default. To add it to an app, run
`aat packs enable pack-specialist-devices --root <app>` from the toolkit; it
copies the pack's agent and skills into the app's `.claude/` and records
them, and `aat packs disable pack-specialist-devices --root <app>` removes the
unchanged copies. See
[packs.md](packs.md).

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
