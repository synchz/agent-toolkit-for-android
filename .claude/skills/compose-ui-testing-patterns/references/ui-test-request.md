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
             "framework": "compose-ui-test | espresso | robolectric | uiautomator | maestro",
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
| T07 accessibility and motion | Interactive elements and meaningful images have a description, interactive touch targets are at least 48 dp, contrast is at least 4.5:1 (3:1 for text of 18 sp, 14 sp bold, and non-text components), and each animation was checked with reduced motion |
| T08 device | Passing API 34 emulator evidence at the revision; with `requirePhysicalDevice`, passing real-device evidence |
| T03, T04, T06 | At least one test of the layer passed and none failed |

The device report keeps the API 34 emulator (the `device-runner.yml`
workflow through `devicerunner.py`) apart from a physical device. A record
that claims a real device but names an emulator serial or model counts as
emulator evidence. Unless real-device evidence passed, the report carries a
physical-device verification gap.

`requiredLayers` must not be empty. When the screen has interactive controls,
T05 is always required, and a failed T05 fails the gate whatever
`requiredLayers` lists.
