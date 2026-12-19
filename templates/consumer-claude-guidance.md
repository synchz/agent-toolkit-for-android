# Consumer guidance: Agent Toolkit for Android

This is a template for an Android app repository that has installed assets
from Agent Toolkit for Android. Merge the section below into the app's existing
`CLAUDE.md`. Do not replace that file, and do not copy the toolkit's own
maintainer `.claude/CLAUDE.md` into the app. If the app has no `CLAUDE.md`,
create one with the app's own instructions and add this section to it.

Replace each `<placeholder>`. Delete lines that do not apply.

---

## Android toolkit assets

Installed from Agent Toolkit for Android, revision `<toolkit commit or version>`,
on `<date>`.

Installed how: `<plugin (local marketplace) or manual copy>`.

| Asset | Plugin name | Manual-copy path and plain name | Use |
|---|---|---|---|
| Architecture skill | `agent-toolkit-for-android:android-select-architecture` | `.claude/skills/android-select-architecture/`, `android-select-architecture` | Select, record and scaffold the module structure |
| Architect agent | `agent-toolkit-for-android:android-architect` | `.claude/agents/android-architect.md`, `android-architect` | Read-only boundary recommendations and reviews |

Install one way only. If the app also has
`.claude/agents/android-architect.md`, that project copy shadows the plugin
agent.

Manual copy: the copied files are owned by the toolkit. Do not edit them
here; change them upstream and copy them again, so the recorded revision
stays true.

Local plugin: treat the toolkit clone as a versioned dependency at the
recorded revision. Do not edit it casually; change the toolkit upstream and
move the clone to the new revision deliberately.

### Working rules

- Architecture decision record: `<path, e.g. docs/architecture/001-architecture-decision.md>`.
  Read it before adding a module or a cross-module dependency. Changing the
  structure means updating the record first.
- Use the architecture skill, by the name for the chosen install path, when
  establishing or revisiting the module structure. Use the architect agent,
  by the same rule, when a second opinion or a boundary review is wanted; it
  reports and does not edit.
- Report a build, test or device check as passed only with the command and
  its result. A check that could not run is "not run", with the reason.

### Project facts

- Base package: `<base package>`
- Build command: `<e.g. ./gradlew assembleDebug>`
- Unit test command: `<e.g. ./gradlew testDebugUnitTest>`
- Environment notes: `<JDK version, SDK location, device or emulator availability>`
