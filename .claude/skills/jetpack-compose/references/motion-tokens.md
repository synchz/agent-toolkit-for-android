# Motion tokens

The motion durations and easings an animation uses come from the project's
design catalog: the motion tokens of its theme files (for example a
`<Project>Motion` object, Material 3 motion tokens or a design token file).
They are not defined by this skill. When the project has none, ask before
adding one; do not invent durations.

The same tokens make up the `motion` part of the design catalog in an
`python3 -I -B <toolkit>/scripts/aat.py ui` screen request (`ui-from-image` skill):

```json
"motion": {
  "<token>": {"durationMs": 300, "easing": "<easing name>"}
}
```

- `durationMs` is a non-negative integer in milliseconds.
- `easing` names the curve the theme defines, for example
  `FastOutSlowInEasing` or a `spring` specification. An easing is treated as
  a spring when its name contains `spring` in any letter case, for example
  `spring` or `SpringSpec`.

An animation sampled with a controlled clock (for example
`composeTestRule.mainClock`) is checked against its token:

- it starts at time 0 with progress 0, has at least one intermediate sample
  when `durationMs` is above 0, and ends at the token's `durationMs` with progress 1;
- for a non-spring easing, progress never goes backwards and every
  intermediate sample stays strictly between 0 and 1 (0 < progress < 1); a
  spring easing may overshoot or move back;
- with reduced motion it ends at once, with no intermediate sample.
