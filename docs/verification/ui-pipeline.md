# UI pipeline verification

Record for Increment 4 (issue #49): design-to-UI screen contracts, redesign of
existing screens, UI interaction testing, accessibility and motion checks,
visual diffs with a baseline hold, and device reporting.

Evidence words: Observed means a command was run and its result was seen.
Documented means the repository documentation or code says so, and nothing
was run to show it. Not run means nothing was done.

## Evidence levels reached

| Level | Reached | What it covers |
|---|---|---|
| Structurally valid | Yes, observed | The validator passes with the six skills, three agents and three plugin commands; fixture tests of `scripts/ui_pipeline.py` and of the `aat ui`, `ui-test` and `visual-diff` commands pass |
| Exercised in Claude | No, not run | No Claude Code session has invoked the skills, agents or plugin commands of this increment |
| API 34 emulator | No, not run | The `device-runner.yml` workflow (`devicerunner.py` on an API 34 emulator) was not run for this increment. Its earlier runs on the Focus Garden consumer app ([device-runner-emulator.md](device-runner-emulator.md)) are evidence for the device runner, not for this pipeline, and are not reused |
| Physical device | No, not run | No physical device was used. `aat ui-test` reports this as a physical-device verification gap whenever no passing real-device evidence exists for the revision |

`aat ui-test` itself keeps these levels apart: its device report has an
`emulatorApi34` and a `physicalDevice` verdict, a `level` (`structural`,
`emulator` or `physical-device`) and a `gap` text. A record that claims a real
device but names an emulator serial or model is counted as emulator evidence.

## What was built

- `scripts/ui_pipeline.py` (Android layer in `scripts/boundaries.py`,
  standard library only). It reuses `designcheck.check_catalog`, `resolve`,
  `missing_states`, `image_diff`, `check_golden_change`, `check_motion` and
  `read_png`, and `devicematrix.evaluate` for the device rows.
- `aat ui`, `aat ui-test` and `aat visual-diff` in `scripts/aat.py`, each
  with `--root`, `--input` and `--format text|json`; see
  [cli.md](../cli.md#ui-pipeline).
- Plugin commands `commands/ui.md`, `commands/ui-test.md` and
  `commands/visual-diff.md`. The validator's list of read-only `aat`
  subcommands a command may pre-approve gains `ui`, `ui-test` and
  `visual-diff`.
- Skills `ui-from-image` (SK-181), `android-ui-engineering` (SK-022),
  `jetpack-compose` (SK-088), `compose-ui-testing-patterns` (SK-043),
  `android-accessibility` (SK-006) and `mobile-verification` (SK-132), each
  with `allowed-tools: Read Glob Grep`.
- Agents `ui-impl` (AG-046), `ui-test-writer` (AG-047) and `test-engineer`
  (AG-045), each with `tools: Read, Glob, Grep`, listed in
  `.claude-plugin/plugin.json`.
- `catalog/capability-inventory.v1.json`: the nine entries above are
  `implemented` with `structural_valid` true only. `catalog/discovery-routing.v1.json`:
  search terms for the nine entries, and SK-132 and AG-045 in the `visual`
  category.

## Requirement coverage

Each row names the tests in `scripts/test_ui_pipeline.py` unless another
module is given.

| Requirement | Tests |
|---|---|
| U01 Figma, read-only, authorized | `FigmaCase.test_authorized_node_is_read_only_and_exact`, `test_bad_urls_credentials_and_write_operations_are_refused` |
| A02 Figma fallback when the node is private or unauthorized | `FigmaCase.test_private_node_without_export_blocks_and_asks_for_export`, `test_private_node_uses_the_explicit_export_fallback`, `test_export_fallback_file_must_exist`, `test_elements_claimed_for_an_inaccessible_node_are_not_used` |
| Private assets never sent to unauthorized endpoints | `ExfiltrationCase` (local-only default, https and allow-list only, upload requests in text ignored) |
| U02 screenshot | `ScreenshotCase` |
| U03 and A05 plain English with fidelity disclaimer; a screenshot or wireframe without an image is rejected, so it cannot remove the disclaimer | `PlainEnglishCase`, including `test_image_less_screenshot_or_wireframe_cannot_make_text_visual` |
| U04, A06 and W05 existing Compose or XML screen without forced migration | `ExistingScreenCase`; `XmlScreenCase` for testing |
| U05 and A04 wireframe values labeled inferred | `WireframeCase` |
| U06 and A03 deterministic precedence and color or token conflict gate, independent of which source holds the token | `MixedCase`, `TokenConflictOrderCase` |
| Untrusted text from Figma, screenshots and wireframes | `UntrustedTextCase` |
| T03 to T08 layers | `LayersCase`, `InteractionGateCase`, `AccessibilityCase`, `DeviceCase` |
| A09 broken controls fail the interaction gate despite a matching render, whatever `requiredLayers` lists | `InteractionGateCase.test_broken_controls_fail_even_when_the_render_matches`, `test_broken_state_transition_and_unexercised_control_fail`, `test_required_layers_cannot_skip_broken_controls`, `test_interactive_controls_always_require_t05`, `test_empty_required_layers_is_rejected`; `CommandCase.test_ui_test_required_layers_cannot_hide_broken_controls` |
| T07 content descriptions, 48 dp targets, WCAG contrast, reduced motion | `AccessibilityCase` |
| T07 passes only on evidence (a passed T07 test or computed contrast); otherwise `not_run`, and an animation without a reduced-motion check fails it (issue #103) | `T07EvidenceCase` |
| Test framework values including `junit`, and identifier errors that name the invalid characters | `FrameworkAndIdentifierCase` |
| T06 and A10 calibrated tolerances and immutable baseline with independent review; names compared without case or whitespace differences | `VisualDiffCase`, `BaselineHoldCase` (including `test_author_cannot_self_approve_with_case_or_whitespace`); `scripts/test_designcheck.py` `GoldenCase`, `PipelineReuseCase` |
| T08 and A14 API 34 emulator versus physical device and gap report | `DeviceCase` |
| CLI in text and JSON | `CommandCase`; `scripts/test_aat.py` `UiCommandsCase`, `DocsCase`; `scripts/test_discovery_commands.py` clean workspace smoke test of the plugin command lines |
| Command permissions and read-only agents | `scripts/test_registry.py` `ValidatorCase.test_ui_commands_may_pre_approve_only_their_read_only_subcommand`; `scripts/test_validate_toolkit.py` `UiPipelineAssetsCase` |

## Checks run

Run on 20 December 2026 (UTC) from the repository root, Linux, Python
3.11.18, Ruff 0.17.6, on the working tree of branch
`feat/inc4-ui-visual-pipeline` at `15ed9f3` with this increment's changes
uncommitted. Observed:

| Command | Exit | Result |
|---|---|---|
| `ruff check --no-cache .` | 0 | All checks passed |
| `python3 scripts/validate_toolkit.py` | 0 | 0 errors, 0 warnings, file set git |
| `python3 scripts/validate_toolkit.py --format json` | 0 | `ok` true, 0 errors, 0 warnings |
| `python3 scripts/aat.py boundaries --root .` | 0 | Boundaries respected, 42 scripts checked |
| `python3 scripts/aat.py discovery-benchmark` | 0 | 40 prompts, top-1 0.975, top-3 1.000 (gate 0.90), unchanged from before the increment |
| `python3 -m unittest scripts.test_ui_pipeline` | 0 | All tests pass |
| The suite command of [development.md](../development.md), 38 modules | See below | See below |

The rest of this section and the suite run below describe the tree before
this increment's files were staged; they are kept as a record of that run.
The files are now in the index, so the untracked-file cause below no longer
applies, but the 38-module suite has not been run again since staging.

`scripts.test_live_smoke` copies only the files `git ls-files` lists into
its scratch toolkit. While this increment's new files were untracked, that
copy lacks the agents named in `.claude-plugin/plugin.json`, its validator
preflight fails and the `LiveRunTests` cases report `not-reached`. The same
module passes when the new files are in the index: it was run with a
temporary index file holding them (`GIT_INDEX_FILE`, the repository index
unchanged), where every test except
`SnapshotTests.test_git_status_alone_is_not_a_change` passed; that test
fails only because the variable reaches a scratch repository's `git status`,
and it passes when run without the variable. The suite result for the final
tree at that time is in [the summary of the run below](#suite-run).

### Suite run

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest` with the 38 modules of the suite command | 1 | 1709 tests, 20 failures, 506 seconds. All 20 are `scripts.test_live_smoke.LiveRunTests` cases failing for the untracked-file reason above; every other module passes |
| `python3 -m pytest -q -p no:cacheprovider` with the same 38 files (pytest installed) | 1 | 1695 passed, 20 failed, 5532 subtests passed; the same 20 `LiveRunTests` cases |
| `python3 -m unittest scripts.test_live_smoke` with a temporary index holding the new files | 1 | 83 tests; only `SnapshotTests.test_git_status_alone_is_not_a_change` errs, because of the variable |
| `python3 -m unittest scripts.test_live_smoke.SnapshotTests` without the variable | 0 | Passes |

After these runs only this record changed (this table). The validator,
`scripts.test_installation_docs` and `scripts.test_aat` were run again on the
final tree; see the summary of the change for their exit codes.

**Not yet passing as a whole:** the suite exited 1 on the working tree
while the new files were untracked. It has not been run since they were
staged; run it again on the staged or committed tree.

### Review fixes

A review against issue #49 found four defects, fixed in
`scripts/ui_pipeline.py` with `scripts/designcheck.py` unchanged:

- A09: a failed T05 now fails the gate whatever `requiredLayers` lists, T05
  is added to the required layers when the screen has an interactive
  control, and an empty `requiredLayers` is rejected as bad input.
- A03: a property is treated as a color or token property when any explicit
  value is a color literal or a token, so the conflict no longer depends on
  which source ranks higher.
- A05: a `screenshot` or `wireframe` source must give an `image` path, as an
  inaccessible Figma node counts only with a local export.
- A10: author and reviewer names are compared after trimming, collapsing
  whitespace and case folding.

Each new test was run against the earlier `scripts/ui_pipeline.py` from the
index and failed there (15 failures, 1 error), then passed with the fixes.
Run on 20 December 2026 (UTC), Linux, Python 3.11.18, Ruff 0.17.6, on the
working tree with all changes staged and uncommitted. Observed:

| Command | Exit | Result |
|---|---|---|
| `python3 -m unittest scripts.test_ui_pipeline scripts.test_designcheck scripts.test_aat` | 0 | 157 tests (74, 27 and 56), OK |
| `ruff check --no-cache .` | 0 | All checks passed |
| `python3 scripts/validate_toolkit.py` | 0 | 0 warnings, file set git |
| `python3 scripts/aat.py boundaries --root .` | 0 | Boundaries respected, 42 scripts checked |
| `python3 scripts/aat.py discovery-benchmark` | 0 | 40 prompts, top-1 0.975, top-3 1.000 (gate 0.90) |

Not run after the fixes: the 38-module suite,
`python3 scripts/validate_toolkit.py --format json`, and the pytest run.

A small mutation fuzz of the three request shapes (about 54 000 malformed
inputs generated from the test fixtures, not part of the suite) raised only
`UiInputError`, which `aat` turns into exit 2.

## Not run

- No Claude Code session invoked the new skills, agents or plugin commands,
  and `claude plugin validate . --strict` was not run for this increment.
- No Figma file was read and no network connection was opened; Figma access
  is modelled by the request's `access` field.
- No screen was rendered and no Gradle build, JVM test, Compose UI test or
  Espresso test ran. The visual diff tests use PNG files generated in the
  tests; the tolerance profiles are not calibrated on approved renders of a
  real app.
- The `device-runner.yml` workflow was not run for this increment, so no API
  34 emulator evidence exists for the UI pipeline.
- No physical device was used. The physical-device verification gap remains
  open.
