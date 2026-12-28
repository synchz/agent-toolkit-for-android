# Consumer guidance: Agent Toolkit for Android

This is a template for an Android app repository that uses Agent Toolkit for
Android. Merge the section below into the app's existing `CLAUDE.md`. Do not
replace that file, and do not copy the toolkit's own maintainer
`.claude/CLAUDE.md` into the app. If the app has no `CLAUDE.md`, create one
with the app's own instructions and add this section to it.

Replace each `<placeholder>`. Delete lines that do not apply.

---

## Android toolkit assets

Installed from Agent Toolkit for Android, revision `<toolkit commit or version>`,
on `<date>`.

Installed how: `<plugin (local marketplace), session-only --plugin-dir, or manual copy>`.

### Install method and names

- Local plugin or `--plugin-dir`: every core toolkit skill, agent and
  command is available under the `agent-toolkit-for-android:` namespace, for
  example `agent-toolkit-for-android:android-architect`. The optional
  specialist-devices pack (`pack-specialist-devices`) is not part of the
  plugin: it must be enabled separately with
  `python3 -I -B <toolkit>/scripts/aat.py packs enable pack-specialist-devices --root .`,
  where `<toolkit>` is the toolkit clone. That command copies the pack's
  skills and agents into this project. Treat the toolkit clone as a
  versioned dependency at the recorded revision. Do not edit it casually;
  change the toolkit upstream and move the clone to the new revision
  deliberately.
- Manual copy: only `.claude/skills/android-select-architecture/` and
  `.claude/agents/android-architect.md` are installed, under plain names.
  There are no plugin commands. The copied files are owned by the toolkit. Do
  not edit them here; change them upstream and copy them again, so the
  recorded revision stays true.

Install one way only. If the app also has
`.claude/agents/android-architect.md`, that project copy shadows the plugin
agent. A same-named asset in `~/.claude/` can shadow a toolkit asset too.

### Entry commands (plugin install)

| Command | Use |
|---|---|
| `/agent-toolkit-for-android:start` | Read-only first step: packs, missing tools, project facts and a suggested capability |
| `/agent-toolkit-for-android:doctor` | Prerequisites and tool versions, without changing anything |
| `/agent-toolkit-for-android:find <problem>` | Find the right skill or agent for a task |
| `/agent-toolkit-for-android:vibe <prompt or brief>` | Preview a Vibe Mode plan, or `vibe status <run-dir>` for a run |
| `/agent-toolkit-for-android:help` | Commands, discovery, aliases and evidence levels |

### Which capability to use

- Architecture and modules: the `android-select-architecture` skill to
  establish or revisit the module structure; the `android-architect` agent
  for a read-only boundary review.
- Feature implementation: `feature-planner` for the spec and tasks, then
  `feature-vertical-slice`, with `data-impl`, `ui-impl` and `wiring-impl` for
  each layer. Follow the existing architecture and state management.
- UI: `ui-from-image` for a screen contract, then `android-ui-engineering`
  in the toolkit the screen already uses. Do not migrate XML screens to
  Compose unless asked.
- UI verification: `compose-ui-testing-patterns`, `android-accessibility`
  and `mobile-verification`; `test-engineer` states the verification level
  reached. Never approve your own reference image change.
- Testing: the `testing` skill and the `unit-test-writer` and
  `ui-test-writer` agents.
- Review: `android-reviewer`, `android-security-reviewer` and
  `mobile-performance-reviewer` before merging.
- Gradle recovery: `android-build-resolver` or the `gradle-troubleshooting`
  skill, starting from the first error, least invasive fix first.

All toolkit agents read and report only. Skills run with this session's
permissions; review what they propose before accepting a change.

### Working rules

- Architecture decision record: `<path, e.g. docs/architecture/001-architecture-decision.md>`.
  Read it before adding a module or a cross-module dependency. Changing the
  structure means updating the record first.
- Report a build, test or device check as passed only with the command and
  its result. A check that could not run is "not run", with the reason.
- Keep the levels apart: an emulator run is not a physical-device result,
  and a passing validator is not a build.
- Do not read or print keystores, `local.properties`, `.env` files or
  tokens, and do not commit them. Keep Claude Code in a permission mode that
  asks before write and shell actions; do not bypass permission prompts in
  this repository.

### Project facts

- Base package: `<base package>`
- Build command: `<e.g. ./gradlew assembleDebug>`
- Unit test command: `<e.g. ./gradlew testDebugUnitTest>`
- Environment notes: `<JDK version, SDK location, device or emulator availability>`
