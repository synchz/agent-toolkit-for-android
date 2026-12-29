# JSON output schemas

The toolkit defines three JSON documents. Each has a versioned schema in JSON
Schema Draft 2020-12, so a CI job or another consumer can rely on its shape.
Each is printed by a command: the validation report by `validate`, the doctor
report by `doctor` and the project profile by `inspect`.
No command loads the schemas: they describe the output, and
`scripts/test_schemas.py` checks that the real output conforms. Exit codes,
text output and stderr have no schema; see [cli.md](cli.md).

Example documents are in `schemas/examples/valid/` and
`schemas/examples/invalid/`. They are data about version 1, not golden output.
References in a schema are local, and no schema is fetched from a network.

## Validation report

Schema: `schemas/validation-report.v1.schema.json`. Produced, with the same
bytes, by `python scripts/validate_toolkit.py --root PATH --format json` and
`python scripts/aat.py validate --root PATH --format json`. `tool` is the same
for both commands.

| Field | Type | Value |
|---|---|---|
| `schemaVersion` | integer | `1` |
| `tool` | string | `validate_toolkit` |
| `ok` | boolean | true exactly when `errors` is 0 |
| `fileSet` | string | `git` (a checkout), `tree` (a plain directory) or `unknown` (the file set could not be determined; `ok` is then false) |
| `summary` | object | `errors` and `warnings`, each an integer of 0 or more, equal to the number of diagnostics with that severity |
| `diagnostics` | array | The findings, sorted by `path`, `ruleId`, `severity` and `message` |

Each diagnostic has:

| Field | Type | Value |
|---|---|---|
| `ruleId` | string | `AAT-STRUCT-` and three digits; see [validator-rules.md](validator-rules.md) |
| `severity` | string | `error` or `warning` |
| `source` | string | `claude` (a documented Claude Code requirement or behaviour) or `toolkit` (a convention of this repository) |
| `path` | string | Relative to the root, never with a leading slash; `.` is the root or a path outside it |
| `message` | string | Not empty; the wording is not part of the contract |

## Doctor report

Schema: `schemas/doctor-report.v1.schema.json`. Produced by
`python scripts/aat.py doctor --root PATH --format json`.

| Field | Type | Value |
|---|---|---|
| `schemaVersion` | integer | `1` |
| `tool` | string | `aat doctor` |
| `ok` | boolean | false exactly when a required check is MISSING, UNSUPPORTED or UNKNOWN |
| `checks` | array | At least one check, in the order listed in [cli.md](cli.md). `doctor --tools` adds five checks after `claude`, none of them required |

Each check has:

| Field | Type | Value |
|---|---|---|
| `id` | string | Lowercase letters, digits and hyphens, starting with a letter; unique in the document |
| `required` | boolean | Whether a failing status makes `ok` false |
| `status` | string | `OK`, `MISSING`, `UNSUPPORTED`, `UNVERIFIED` or `UNKNOWN` |
| `detail` | string | Not empty; the wording is not part of the contract |

## Project profile

Schema: `schemas/project-profile.v1.schema.json`. The profile records what
static discovery of an Android project found: files read, never a build
script or Gradle run. Produced, with the same bytes, by
`python scripts/inspect_project.py --root PATH --format json` and
`python scripts/aat.py inspect --root PATH --format json`. The output has
sorted keys and ASCII only, holds no absolute path, time stamp or host
information, and is identical for two runs on the same tree.

| Field | Type | Value |
|---|---|---|
| `schemaVersion` | integer | `1` |
| `tool` | string | `aat inspect` |
| `discovery` | object | How the profile was made, see below |
| `support` | object | How much of the project the static rules cover, see below |
| `workspace` | object | Observations `gradleRoot`, `settingsFile`, `rootBuildFile`, `dsl`, `wrapper` and `buildSrc` |
| `settings` | object | Observations `projectName` and `moduleInventory` |
| `versionCatalog` | object | `file` (an observation), `libraries` and `plugins` of the default version catalog |
| `environment` | object | `gradle`, `androidGradlePlugin` and `kotlin`, each an environment entry |
| `modules` | array | One module per Gradle project, sorted by `path` |
| `findings` | array | Sorted by `path`, `line`, `code` and `message` |

`discovery` has `mode`, always `static`; `buildScriptsExecuted`, always
`false`, so a document that claims a build script ran is invalid; `filesRead`,
the number of files opened for reading; and `limitReached`, a boolean that is
true when a walk or list limit cut the result.

`support` has `status`, one of `supported`, `partial` or `unsupported`, and
`reasons`, a sorted list of codes without duplicates. `supported` comes with
no reasons and never with a finding of severity `unsupported`. The status
says nothing about whether the project builds.

### Observations

Every observation has `status`, `value`, `reason` and `evidence`:

| `status` | Means | `value` | `reason` | `evidence` |
|---|---|---|---|---|
| `detected` | A rule matched in a file that was read | The value; empty when the observation is a presence | Empty | At least one entry |
| `not-detected` | Every place the rule looks was read and holds nothing | Empty | A code saying what was absent | May be empty |
| `unknown` | The fact cannot be established statically, or a needed file is missing or unreadable | Empty | A code saying why | May be empty |

A missing file is an explicit `unknown` or `not-detected` with a reason, never
an absent field or null. A count observation has `fileCount` in place of
`value`, greater than 0 exactly when `detected`. An environment entry adds
`support`: `supported`, `unsupported`, `unverified` or `unknown`, and is
`unknown` unless the entry is `detected`. An indicator set and the test
source sets have `status`, `reason` and `items`, with `items` not empty
exactly when `detected`.

The profile is checked in two layers. The schema is shape only, written in
the small subset of JSON Schema that the repository's own checker supports
(types, required fields, enums and character-class patterns); its `relativePath`
pattern refuses only a leading slash. JSON Schema 2020-12 could express more
with `if`, `then` and `else`, but conditional rules would need a checker that
supports them. The consistency rules are therefore checked separately, in
`scripts/test_schemas.py`: status, reason, value, count and evidence agree;
every path, directory and path-valued observation is relative, with `/` as
separator, with no `..`, `.`, empty or backslash part and no drive letter;
lists are sorted; and the support summary matches the findings.

Each `evidence` entry has `path`, relative to the inspected root with `/` as
separator and never a leading slash; `line`, 1-based, or 0 when the evidence
is the existence of the path; and `rule`, the id of the rule that matched.
Evidence lists are sorted by `path`, `line` and `rule`, without duplicates,
and hold at most 5 entries.

### Version catalog and environment

A library has `alias`, `module` (`group:name`), `version` (empty when none)
and `evidence`. A catalog plugin has `alias`, `id`, `version` and `evidence`.

### Modules

| Field | Type | Value |
|---|---|---|
| `path` | string | Gradle path; `:` is the root project |
| `directory` | string | Relative directory; `.` is the root, empty when unknown |
| `declaredIn` | array | Evidence of the settings lines that include the module; empty for the root |
| `buildFile` | object | Observation of the module build file |
| `buildScript` | object | `dsl`, `type`, `plugins`, `namespace`, `compileSdk`, `minSdk` and `targetSdk` |
| `sources` | object | `kotlin`, `java` and `xmlLayouts` (count observations) and `compose` (observation) |
| `indicators` | object | `dependencyInjection`, `persistence` and `networking`, each an indicator set |
| `testSourceSets` | object | `status`, `reason` and `items` |

Each entry of `plugins` has `id`, `version` (empty when none), `applied`
(false for a plugin declared with `apply false`) and `evidence`. The SDK
levels are strings of digits, because the same field carries an empty string
when it is not detected. Each indicator in `items` has `id` and `evidence`.
Each test source set has `name`, `kind` (`unit`, `instrumented` or
`fixtures`), `directory`, `kotlinFiles`, `javaFiles` and `evidence`.

### Findings

Each finding has:

| Field | Type | Value |
|---|---|---|
| `code` | string | Lowercase letters, digits and hyphens, starting with a letter |
| `severity` | string | `unsupported` (a structure the static rules do not cover), `warning` or `info` |
| `path` | string | Relative to the inspected root, never with a leading slash; `.` is the root |
| `line` | integer | 1-based, or 0 for the whole file or directory |
| `message` | string | Not empty; the wording is not part of the contract |

Reason codes, rule ids, finding codes and indicator ids may grow without a
version change, as long as they match their pattern. A consumer must accept a
code it does not know.

## Capability inventory

Schema: `schemas/capability-inventory.v1.schema.json`. Unlike the documents
above it describes an input, not command output: the catalog
`catalog/capability-inventory.v1.json`, which lists every planned agent
(`AG-NNN`), skill (`SK-NNN`) and reference document (`REF-NNN`), implemented
or not. `scripts/inventory.py` checks the same constraints and those a schema
cannot express (unique IDs, name and alias collisions, declared packs, asset
files on disk, agreement of status, evidence and provenance). The validator
applies them as AAT-STRUCT-100 to AAT-STRUCT-107 whenever the catalog exists,
and `python scripts/aat.py inventory --json` prints a summary; see
[cli.md](cli.md).

| Field | Type | Value |
|---|---|---|
| `schema_version` | integer | `1` |
| `tool` | string | `android-agent-toolkit` |
| `generated_from` | string | The requirements source the list was taken from |
| `packs` | array | Declared packs, each one of `core-android` or `pack-specialist-devices` |
| `capabilities` | array | One entry per capability, in ID order |

Each capability has `id`, `kind` (`agent`, `skill` or `reference_doc`),
`canonical_name`, `aliases` (a list, empty unless an unambiguous alias
applies), `summary`, `pack`, `status` (`implemented`, `partially_implemented`,
`missing`, `blocked` or `verified`), `evidence`, `asset_path` (relative to the
toolkit root, or null) and `provenance`. `evidence` keeps the three evidence
levels apart: `structural_valid`, `exercised_in_claude` and
`verified_on_target`. `provenance` has `origin` (`original`, `adapted` or
`planned`), `license` and `notice_required`.

## Agent wiring catalog

Schema: `schemas/agent-wiring.v1.schema.json`. Like the capability inventory
it describes an input: the catalog `catalog/agent-wiring.v1.json`, which
gives every canonical skill its consumption routes and every canonical agent
its accepted input contract types, output kind and recommended downstream
specialists. The decision behind it is
[decisions/002-contract-driven-specialist-orchestration.md](decisions/002-contract-driven-specialist-orchestration.md).
`scripts/registry.py` (`load_wiring`, `check_wiring` and the `Wiring` reader)
checks the same shape and what a schema cannot express: one record and one
primary route per canonical skill, one record per canonical agent, one route
per consumer, names that resolve to canonical inventory assets rather than
aliases, pack and Android platform boundaries, and decision records that
exist. The validator applies them as AAT-STRUCT-126 to AAT-STRUCT-130 and
measures the preload budgets as AAT-STRUCT-131 to AAT-STRUCT-133. It also
compares the `## Handoffs` section of every agent file with the agent's
record as AAT-STRUCT-134 to AAT-STRUCT-136; see
[validator-rules.md](validator-rules.md). The schema lists the consumption
modes and workflow entry points; the validator reports an unknown one as
AAT-STRUCT-128, not AAT-STRUCT-126, so the message names what is unknown.

| Field | Type | Value |
|---|---|---|
| `schema_version` | integer | `1` |
| `tool` | string | `agent-toolkit-for-android` |
| `skills` | array | One record per canonical skill, in name order |
| `agents` | array | One record per canonical agent, in name order |
| `exceptions` | array | Approved exceptions to the preload limits; empty today |

A skill record has `skill` (the skill's directory name), `primary` (exactly
one route) and `secondary` (further eligible consumers, possibly empty). A
route is either an agent route, `agent` and `mode`, where `mode` is
`preloaded` (listed in the agent's `skills:` frontmatter) or `conditional`
(selected for a dispatch when the task needs it, with no additional tool or
permission), or a workflow route, `workflow` and `mode`, where `mode` is
`workflow` and `workflow` is one of the supported entry points:
`project-inspection` (the project inspection workflow), `main-session-checkpoint`
(the main-session checkpoint workflow) or `main-session-orchestration` (the
main-session orchestration workflow). The preloaded routes of an agent are
its permanent preloads; no other list of them exists.

An agent record has `agent` (the agent's file stem), `acceptedInputs`,
`outputKind` and `recommendedDownstream`, a list of agent names.
`acceptedInputs` is a nonempty list, without repeats, of the record kinds of
[contracts.md](contracts.md) that a coordinator may hand to the agent:
`workitem`, `taskspec`, `evidence`, `policy`, `clarification`, `vibe-plan`
or `requirements-traceability`. They are existing contract types, not new
schemas; a run and a run event are never handoff inputs. An empty list means the
result goes back to the coordinator only. A recommendation is never a call:
the coordinator decides whether to dispatch. `outputKind` is one of
`architecture-decision`, `build-diagnosis`, `fix-proposal`,
`implementation-result`, `migration-plan`, `release-readiness`,
`review-findings`, `security-verdict`, `task-plan`, `test-proposal` or
`test-strategy`; these are role semantics, not separate schemas.

Each agent file projects its record in a `## Handoffs` section with the
subsections Required inputs, Expected outputs, Recommended downstream
specialists, Escalation conditions and Execution authority. The lines
`Contract types:`, `Output kind:` and `Downstream:` repeat `acceptedInputs`,
`outputKind` and `recommendedDownstream` in the same order, and
`Authority:` is `read-only` for every agent. The catalog stays the only
machine-readable graph; the section is checked against it, never read as
routing by itself.

An exception record has `agent`, `rule` (`AAT-STRUCT-132` or
`AAT-STRUCT-133`, the only limits an exception can lift), `decision` (a
record under `docs/decisions/` that must exist) and `reason`. The
validator and `Wiring.from_root` both reject an exception whose decision
record is missing, so the record ships beside the catalog in every copy
that reads it.

Descriptions, aliases, packs and permissions are not repeated in the catalog.
A consumer such as a visualizer loads this file and resolves each name
through the capability inventory; there is no second routing configuration.

## Versioning

`schemaVersion` is one integer for each document type. It is independent of
the product version, and each document versions separately. The version is
also in the schema file name, so a new version adds a file and leaves the old
one unchanged.

Read `tool` and `schemaVersion` first. If the pair is not one you know, stop:
the document is unsupported.

## Required fields

Every field listed above is required at its level, and none may be null. A
run that produces no document (a usage error, a bad root or an internal error,
exit 2 or 3 with empty stdout) has nothing to validate. Check the exit code
before parsing: exit 1 from `validate` and exit 3 from `doctor` can come with
a document. Do not treat a missing document as a pass.

A schema cannot express the relations between fields described above, such as
`ok` and the counts. The contract tests check them separately.

## Unknown fields

The schemas are closed at every level: a field that the schema does not name
fails validation. This keeps accidental data, such as an absolute path or a
host name, out of output that may be pasted into an issue.

## Compatibility policy

| Change | Action |
|---|---|
| Add, remove or rename a field, change a type or meaning, change an enum | New `schemaVersion` and a new schema file |
| New rule ID that matches the pattern, new doctor check ID, message or detail wording | No version change |
| New reason code, rule id, finding code or indicator id that matches its pattern | No version change |
| Make a released version accept a different set of documents | Not allowed, except to correct a schema that rejects real output of that version; recorded on this page |
| `title`, formatting | No version change |

Because the schemas are closed, even a new optional field needs a new version.
The schema of a version stays in the repository while a supported release
emits it. There is no migration tool: run the command again.

No corrections have been made to version 1.
