# Design catalog, visual input and screenshot review

`scripts/designcheck.py` checks UI work against a design catalog. It works on
plain data and PNG files, renders nothing and needs no device. It uses only the
standard library.

## Catalog

`check_catalog` checks a catalog of colors (`#rrggbb`), spacing, shapes,
typography, motion (duration and easing) and components with variants. It
reports malformed entries and duplicates: two color, spacing or shape tokens
with the same value.

## Visual input

`resolve(elements, catalog)` traces each element read from a design or an image
to the catalog. The result per element is `exact` (the component and variant
exist), `variant` (the component exists, the variant does not), `new` (no such
component) or `exception` (a documented reason). Literal colors and spacing
that equal a token are reported so the token is used; literals that match no
token are open and need a decision, as do `variant` and `new` elements. Inferred
elements are marked. `missing_states` lists which of loading, empty, success,
error and offline a design does not show.

## Screenshot review

- `compare_layouts(reference, actual)` compares layout dumps taken from a
  render: geometry, text size, color token and the gap between consecutive
  siblings, so a spacing regression is reported even when each element is
  inside its tolerance.
- `image_diff(reference, actual, masks, channel_tolerance, max_ratio)` compares
  two PNG files (8 bit RGB or RGBA, not interlaced), skips masked rectangles,
  and returns the share of changed pixels and their bounding box. Different
  sizes are never the same.
- `check_golden_change` refuses a changed reference image unless someone other
  than its author approved it.
- A matching image does not prove behavior. Interaction tests run separately.

## Motion

`check_motion(samples, definition, reduced_motion)` checks values sampled with a
controlled clock against a catalog entry: start at time 0 with progress 0, an
intermediate sample, the end at the catalog duration with progress 1, no
backwards progress and no overshoot (except springs). With reduced motion the
animation must end at once.

## Status

Fixture tests only (`scripts/test_designcheck.py`). No screen was rendered, no
design file was read and no emulator ran, so no tolerance has been calibrated
on approved screens. There is no command line entry of its own:
`scripts/ui_pipeline.py` reuses `check_catalog`, `resolve`, `missing_states`,
`image_diff`, `check_golden_change` and `check_motion` behind `aat ui`,
`aat ui-test` and `aat visual-diff`, which add calibrated tolerances and an
independent review of the exact candidate digest; see
[cli.md](cli.md#ui-pipeline).
