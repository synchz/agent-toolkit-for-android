# Catalog

Machine-readable data about the toolkit's capabilities. The `aat` command
line reads these files; you do not need to edit them to use the toolkit.

| File | What it is | Used by |
|---|---|---|
| `capability-inventory.v1.json` | The capability inventory: the 218 agent, skill and reference document entries, each with its kind, name, aliases, summary, pack, status, evidence levels and the asset file it maps to | `aat inventory`, `aat find`, `aat show`, `aat agents`, `aat skills` |
| `discovery-routing.v1.json` | Routing metadata for search: synonyms, categories, platforms per pack and capability, and the consolidations that map former names to canonical assets | `aat find` and the other discovery commands |
| `discovery-benchmark.v1.json` | Labeled discovery prompts, each with the capability IDs that are acceptable answers, and the top-k threshold | `aat discovery-benchmark` |
| `permission-manifest.v1.json` | Every agent, skill, plugin command and script, with its digest and declared permissions | `aat security-audit` |
| `sbom.cdx.json` | A CycloneDX software bill of materials of the toolkit | `aat security-audit` |

The permission manifest and the SBOM are generated. A maintainer regenerates
them with `python3 scripts/aat.py security-audit --root . --write-manifests`
after changing an agent, skill, plugin command or script; the audit fails on
any drift. They are auditable declarations, not an operating system sandbox.

More detail:

- Discovery and the inventory: [docs/cli.md](../docs/cli.md#discovery) and
  [docs/cli.md](../docs/cli.md#inventory).
- The permission manifest and SBOM: [docs/security.md](../docs/security.md)
  and [docs/cli.md](../docs/cli.md#security-audit).
- The evidence each capability has reached: [docs/status.md](../docs/status.md).
