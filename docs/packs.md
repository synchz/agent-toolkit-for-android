# Optional capability packs

The toolkit is Android only. The core install covers phones and tablets;
Android form factors beyond them (Wear OS, Glance widgets, Android TV, Android
Auto, Android XR and foldables) live in one optional pack under `packs/`,
`pack-specialist-devices`. It is never part of the plugin: the plugin manifest
names `.claude/skills/` and `.claude/agents/` only, the pack sets
`default_enabled` to `false`, and the validator refuses a pack path in the
manifest or a pack asset copied into `.claude/` (AAT-STRUCT-125).

| Pack | Platforms | Agents | Skills | Workflows |
|---|---|---|---|---|
| `pack-specialist-devices` | android, wear, tv, auto, xr, widget | `device-form-factor-reviewer` | `wear-compose-m3`, `glance-canonical-layouts`, `leanback-to-compose-tv-migration`, `projected-hardware` | W09, W10, W14 |

The pack agent and skills are read-only (Read, Glob, Grep), like the core
ones. The capability inventory maps each pack capability to its file under
`packs/<pack-id>/`; `aat find` shows them with the invocation
`aat packs enable <pack-id> --root <project>, then /<skill>`.

## Layout

```
packs/<pack-id>/pack.json
packs/<pack-id>/agents/<name>.md
packs/<pack-id>/skills/<name>/SKILL.md
```

Nothing else may sit in a pack directory (AAT-STRUCT-124). Pack skills and
agents pass the same frontmatter, name, tool and link rules as the core ones;
a pack agent may preload a skill of its own pack or a core skill.

## Manifest

`pack.json` holds exactly these fields (AAT-STRUCT-120 to AAT-STRUCT-125):

| Field | Meaning |
|---|---|
| `schema_version` | `1` |
| `id`, `name`, `version`, `description` | The id equals the directory name; the version is semantic |
| `default_enabled` | Always `false` |
| `platforms` | Equal to the pack's platforms in `catalog/discovery-routing.v1.json` |
| `targets` | Android form factors, for example `wear-os` or `android-tv` |
| `agents`, `skills` | `{name, path, capabilities}`: the file, and the inventory IDs it implements |
| `tool_permissions` | `allowed` (a subset of Read, Glob, Grep) and `denied` (at least Bash, Edit, Write, NotebookEdit, WebFetch, WebSearch, Agent, Task) |
| `provenance` | `origin`, `license`, `notice_required`, `third_party_licenses` (name, license, source) and `attribution` |
| `isolation` | W14 rules, below |
| `workflows` | Supported workflow IDs; W14 is always one of them |

## Isolation (W14)

Each manifest declares:

- `env_prefixes`: the variables the pack's tools may see, besides `HOME`,
  `LANG`, `LC_ALL`, `PATH`, `SHELL`, `TERM`, `TMPDIR` and `USER`;
- `credential_env`: the pack's own credentials, inside its own prefixes
  (`pack-specialist-devices` declares none);
- `forbidden_env`: at least the core Android signing and Play upload
  variables (`ANDROID_KEYSTORE_PASSWORD`, `ANDROID_KEY_ALIAS`,
  `ANDROID_KEY_PASSWORD`, `ANDROID_SIGNING_STORE_FILE`,
  `PLAY_SERVICE_ACCOUNT_JSON`);
- `forbidden_paths`: at least `local.properties`, `*.jks`, `*.keystore` and
  `keystore.properties`;
- `build_dirs` and `cache_dirs`: below `build/aat-packs/<pack-id>/`.

The validator refuses a prefix that would pass on a credential of core
Android, and, should a second pack be added, a prefix shared by two packs or
one that would pass on another pack's credential, and a build or cache
directory outside the pack's own (AAT-STRUCT-123). At run time,
`aat workflow-plan W14 --root <project>` reads the packs enabled in the
project and reports, by variable name only, what each pack's tools would be
given and what is withheld, credentials set for a pack that is not enabled,
and pack build directories that go through a link. No variable value is read
into the report.

## Enable and disable

```
aat packs list --root <project>
aat packs info pack-specialist-devices --root <project>
aat packs enable pack-specialist-devices --root <project> [--dry-run] [--state-dir DIR]
aat packs status --root <project>
aat packs disable pack-specialist-devices --root <project> [--dry-run]
aat packs validate [PACK] --root <project>
```

`enable` copies the pack's agents to `<project>/.claude/agents/<name>.md` and
its skills to `<project>/.claude/skills/<name>/SKILL.md`, where Claude Code
loads them as project agents and skills, and records each file with its
SHA-256 in `<project>/.aat/packs.json` (or `DIR/packs.json` with
`--state-dir`). It refuses, and changes nothing, when a destination exists and
was not installed by that pack, or goes through a link. Enabling again is
idempotent. `disable` removes the recorded files that are unchanged and keeps
a file a person edited (`kept-modified`) or one reached through a link
(`kept-link`). `status` reports each installed file as `ok`, `modified`,
`missing` or `link`. The state file is not trusted: when it records a path that
is absolute, holds a `..` segment or is not under `.claude/agents/` or
`.claude/skills/`, every command that reads it refuses and nothing is hashed or
removed.

The commands are in [cli.md](cli.md#optional-packs); the rules are in
`scripts/packs.py` and its tests in `scripts/test_packs.py`. What was run is in
[verification/packs-and-specialists.md](verification/packs-and-specialists.md).
