# UI test request

`python3 -I -B <toolkit>/scripts/aat.py ui-test --root <project> --input <request.json>` judges one screen.

```json
{
  "version": 1,
  "screen": "<screen>",
  "toolkit": "compose | xml",
  "migrateToCompose": false,
  "requiredLayers": ["T05", "T07"],
  "requirePhysicalDevice": false,
  "tests": [{"layer": "T03 | T04 | T05 | T06 | T07 | T08", "name": "<test>",
             "framework": "compose-ui-test | espresso | robolectric | uiautomator | maestro | junit",
             "result": "passed | failed | skipped | not_run"}],
  "controls": [{"id": "<id>", "role": "button | icon_button | link | switch | checkbox | radio | text_field | menu_item | tab | chip | slider | image | icon | text",
                "onClick": "<handler>", "primary": true, "enabled": true, "clickable": true,
                "enabledWhen": "<condition>", "navigatesTo": "<destination>",
                "contentDescription": "<text>", "label": "<text>", "decorative": false,
                "widthDp": 48, "heightDp": 48, "foreground": "#rrggbb", "background": "#rrggbb",
                "textSizeSp": 14, "bold": false}],
  "interactions": [{"control": "<id>", "action": "click", "expectState": "<state>",
                    "observedState": "<state>"}],
  "navigation": {"destinations": ["<destination>"]},
  "staticRender": {"match": true},
  "motion": {"animations": [{"name": "<name>", "definition": {"durationMs": 300, "easing": "<easing>"},
                             "samples": [[0, 0], [150, 0.5], [300, 1]],
                             "reducedMotionSamples": [[0, 0], [0, 1]]}]},
  "device": {"revision": "<full commit id>",
             "evidence": [{"kind": "emulator | real-device", "api": 34, "verdict": "passed | failed",
                           "revision": "<full commit id>", "source": "<workflow or run>",
                           "serial": "<serial>", "model": "<model>"}]}
}
```

## Gates

| Layer | Passes when |
|---|---|
| T05 UI interaction | At least one control is declared, at least one T05 test passed and none failed, the tests use a framework of the screen's toolkit, every interactive control has a bound handler, no primary action is disabled without an enabling condition, every navigation target is declared, and every interactive control was exercised and reached its expected state. A static render match never overrides a failure |
| T07 accessibility and motion | There is evidence: at least one T07 test passed, or at least one control declares both `foreground` and `background` so contrast was computed. Then interactive elements and meaningful images have a description, interactive touch targets are at least 48 dp, contrast is at least 4.5:1 (3:1 for text of 18 sp, 14 sp bold, and non-text components), each declared animation was checked with reduced motion, and no T07 test failed. Declared controls alone, with every T07 test `not_run` and no contrast inputs, leave T07 `not_run`; an animation without `reducedMotionSamples` fails it |
| T08 device | Passing API 34 emulator evidence at the revision; with `requirePhysicalDevice`, passing real-device evidence |
| T03, T04, T06 | At least one test of the layer passed and none failed |

`framework` is optional; when given it must be one of the values above.
`junit` is for plain JVM JUnit tests, such as T03 unit tests. It cannot drive
a screen, so a T05 test must use a framework of the screen's toolkit:
`compose-ui-test`, `robolectric`, `uiautomator` or `maestro` for Compose, and
`espresso`, `robolectric`, `uiautomator` or `maestro` for XML.

`screen`, control `id` and interaction `control` values are identifiers:
letters, digits, `.`, `_`, `:` and `-`, starting with a letter or digit, at
most 128 characters. The `<id>`-style placeholders in this page are not
identifiers; write a real value such as `garden_plant_1`. An invalid value is
rejected with the characters that are not allowed.

The result carries `accessibilityEvidence` (the passed T07 test names and the
control ids whose contrast was computed) and, when T07 is `not_run`, an
`accessibilityNote` that says why.

The device report keeps the API 34 emulator (the `device-runner.yml`
workflow through `devicerunner.py`) apart from a physical device. A record
that claims a real device but names an emulator serial or model counts as
emulator evidence. Unless real-device evidence passed, the report carries a
physical-device verification gap.

`requiredLayers` must not be empty. When the screen has interactive controls,
T05 is always required, and a failed T05 fails the gate whatever
`requiredLayers` lists.
