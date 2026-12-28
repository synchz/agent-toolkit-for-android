# Screen request and contract

`python3 -I -B <toolkit>/scripts/aat.py ui --root <project> --input <request.json>` reads a screen request and
prints a screen contract. Paths in the request are relative to the project
root and may not contain `..`.

## Request

```json
{
  "version": 1,
  "screen": "<screen>",
  "mode": "figma | screenshot | plain_english | existing_screen | wireframe | mixed",
  "catalog": {"colors": {}, "spacing": {}, "shapes": {}, "typography": {},
              "motion": {}, "components": {"<Component>": {"variants": []}}},
  "statesCovered": ["loading", "empty", "success", "error", "offline"],
  "targetToolkit": "compose | xml",
  "migrateToCompose": false,
  "resolutions": [{"element": "<id>", "property": "<prop>", "source": "<source id>"}],
  "acceptedText": ["<source>/<element>/<field>"],
  "policy": {"localOnly": true, "allowedEndpoints": []},
  "sources": [
    {"id": "fig", "kind": "figma", "url": "https://www.figma.com/design/<key>/<name>?node-id=<node>",
     "access": "authorized | unauthorized | private | not_found | unknown",
     "operations": ["read"],
     "export": {"path": "<relative export file>", "elements": []},
     "elements": []},
    {"id": "shot", "kind": "screenshot", "image": "<relative image>", "elements": []},
    {"id": "brief", "kind": "plain_english", "text": "<description>", "elements": []},
    {"id": "old", "kind": "existing_screen", "toolkit": "compose | xml", "path": "<relative file>",
     "elements": []},
    {"id": "wf", "kind": "wireframe", "image": "<relative image>", "elements": []}
  ]
}
```

An element is `{"id", "component", "variant", "role", "text", "label",
"contentDescription", "hint", "title", "name", "props": {}, "inferred",
"inferredProps": [], "exception"}`. Property values are literals (`#rrggbb`,
numbers) or catalog tokens (`token:<name>`). A source may list `transfers`
(`[{"endpoint", "purpose"}]`) it would need; each is judged by the policy.
A `screenshot` or `wireframe` source must give the relative `image` path of a
file in the project, just as an inaccessible Figma node counts only with its
local `export`.

## Precedence

Highest first: `figma`, `screenshot`, `existing_screen`, `wireframe`,
`plain_english`. An explicit value always wins over an inferred one; within
the same rank the earlier source in the request wins. The order of sources in
the request does not change the result otherwise.

- A non-color property that sources disagree on is decided by precedence and
  listed under `precedenceDecisions` with the overridden values.
- A color or token property that explicit sources disagree on is a
  `conflict`. It blocks the contract until `resolutions` names the source to
  follow. A token and a literal equal to its catalog value do not conflict.
  A property is a color or token property when its name is color-like or any
  explicit source gives a color literal or a token, whichever source ranks
  higher.

## Contract

| Field | Meaning |
|---|---|
| `status` | `ready`, `needs_decision` (a person must choose) or `blocked` (unsafe or impossible) |
| `modeId` | U01 to U06 |
| `fidelity` | `design-exact`, `design-export`, `visual-approximate`, `existing-screen`, `structural-inferred` or `text-only` |
| `disclaimers` | Fidelity statements to repeat to the user |
| `targetToolkit`, `composeMigration` | The toolkit the screen is built in, and whether a migration is implied (never for an existing XML screen unless requested) |
| `elements` | Merged elements; every property carries its source, kind, whether it is inferred and how it was decided |
| `conflicts`, `precedenceDecisions`, `inferred` | Provenance of disagreements and inferred values |
| `untrustedText` | Every string read from a source, cleaned, with flags; `quarantined` text needs confirmation through `acceptedText` |
| `security` | Local-only flag, allowed and refused transfers, and the only network use: read-only Figma inspection of an authorized node |
| `catalog` | `designcheck` catalog problems and the trace of each element to tokens and components |
| `missingStates` | Required screen states the sources do not show |
| `problems`, `decisions` | What blocks the contract, and what a person must decide |
