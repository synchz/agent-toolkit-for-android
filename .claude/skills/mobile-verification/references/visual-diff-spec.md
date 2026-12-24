# Visual diff spec

`python3 -I -B <toolkit>/scripts/aat.py visual-diff --root <project> --input <spec.json>` compares PNG files (8
bit RGB or RGBA, not interlaced). Every path is relative to the project root,
without `..`, and may not lead outside it through a link.

```json
{
  "version": 1,
  "pairs": [{"id": "<screen-state>", "reference": "<reference png>", "actual": "<rendered png>"}],
  "tolerance": "strict | standard | relaxed",
  "calibration": {"approvedPairs": [{"reference": "<png>", "actual": "<png>"}]},
  "masks": [[0, 0, 100, 24]],
  "baseline": {
    "references": ["<reference png>"],
    "author": "<author of the change>",
    "updates": [{"reference": "<reference png>", "candidate": "<new png>"}],
    "approvals": [{"reviewer": "<someone else>", "decision": "approved", "digest": "<sha-256 of the candidate>"}]
  }
}
```

A pair takes only `id`, `reference` and `actual`; any other key, including
`masks`, is a spec problem. Masks apply to every pair and belong in the
top-level `masks` list.

`tolerance` may also be `{"channelTolerance": N, "maxRatio": R}` with N from
0 to 24 and R from 0 to 0.05.

## Tolerances

| Profile | Channel tolerance | Changed pixel share |
|---|---|---|
| `strict` | 0 | 0 |
| `standard` (default) | 2 | 0.1 percent |
| `relaxed` | 8 | 1 percent |
| calibrated | 99th percentile of the per-pixel channel difference of the approved pairs | 1.25 times the largest share above it |

Calibration needs at least two approved pairs of the same size; noisier pairs
than the caps are refused. A profile or explicit tolerance is reported as not
calibrated.

## Baseline hold

An update is `approved` only when `author` is named and an approval with
`decision` `approved` comes from a different, non-blank reviewer and names the
SHA-256 of the candidate file. Otherwise it is `held` and the command exits 1.
An approval of another digest means the candidate changed after review. A
pair whose reference has an approved update passes when its rendered image is
that candidate. The command never writes: the reviewer applies an approved
update.
