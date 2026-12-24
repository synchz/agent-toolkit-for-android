---
name: platform
description: Integrate Android OS services and device features, push notifications with Firebase Cloud Messaging and notification channels, CameraX preview and capture, Media3 playback with Cast, Android for Cars parked apps, AppFunctions, Engage SDK, Ink handwriting and custom brushes, and display glasses with Jetpack Compose Glimmer. Use when adding one of these integrations, its permissions and manifest entries, or reviewing it. Deeper Wear OS, TV, Auto, XR and widget guidance is in the optional pack-specialist-devices pack.
argument-hint: "<integration>"
allowed-tools: Read Glob Grep
---

# Platform integrations

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Add or review one OS service or device integration. Each section lists
permissions, key APIs and a check. For Wear OS, TV, Android Auto templates,
XR and app widgets enable the optional pack with
`python3 -I -B <toolkit>/scripts/aat.py packs enable pack-specialist-devices --root .`.

Covers: platform, android-for-cars-parked-apps, appfunctions, camerax,
display-glasses-with-jetpack-compose-glimmer, engage-sdk-integration,
ink-app-builder, ink-custom-brush-builder, media3-cast-integration,
push-notifications.

## Procedure

1. Read `AndroidManifest.xml`, `gradle/libs.versions.toml` and the module
   that will own the integration. Put the integration behind an interface in
   a data or platform module so features do not depend on the SDK directly.
2. Add dependencies through the version catalog; check the current release
   notes for versions and minimum API levels.
3. Follow the matching section, request runtime permissions in context with
   `rememberLauncherForActivityResult(RequestPermission())` and handle denial.
4. Write a unit test against the interface and run the check in the section.

## Push notifications

Permissions: `POST_NOTIFICATIONS` at runtime on Android 13 and later. APIs:
`FirebaseMessagingService.onMessageReceived` and `onNewToken` (send the token
to the backend, never log it), `NotificationChannel` created at startup,
`NotificationCompat.Builder`, a `PendingIntent` with `FLAG_IMMUTABLE` that
routes to a destination through a deep link (see `navigation`). Keep
`google-services.json` handling as the project already does. Check: send a
test message and tap the notification from a killed app.

## CameraX

Permissions: `CAMERA`, plus `RECORD_AUDIO` for video. APIs:
`ProcessCameraProvider`, `Preview`, `ImageCapture`, `ImageAnalysis`,
`VideoCapture` with `Recorder`, `bindToLifecycle`; in Compose
`CameraXViewfinder` or `PreviewView` in `AndroidView`. Save to `MediaStore`.
Check: preview, capture and rotation on an emulator and a physical device.

## Media3 and Cast

APIs: `ExoPlayer`, `MediaSessionService` with `MediaSession`, the
`media3-cast` `CastPlayer`, `SessionAvailabilityListener` to switch players,
an `OptionsProvider` declared in the manifest. Permissions:
`FOREGROUND_SERVICE` and `FOREGROUND_SERVICE_MEDIA_PLAYBACK`. Check: play,
switch to a Cast receiver and back, keep position.

## Android for Cars parked apps

Mark the app for parked use as the cars documentation describes (automotive
`uses-feature` entries and the distraction-optimized activity declaration
only where allowed), support landscape and large screens (see `adaptive`),
and stop video when driving restrictions apply via `CarUxRestrictions`.
Check: Android Automotive OS emulator.

## AppFunctions

Exposes app actions to system agents with annotated functions. The API is
new and changing: check the current release notes and API level availability
before use. Keep functions small, validate inputs, require confirmation for
destructive actions. Check: the documented test tooling for AppFunctions.

## Engage SDK

Publishes continuation, featured and recommendation clusters to Google
surfaces. Check the current release notes, eligibility and API availability.
Publish with the SDK client from a `Worker` (see `android-background-work`),
respect user sign-in state, never publish private content. Check: the SDK's
verification app or debug logs.

## Ink

`ink-app-builder`: use the Jetpack Ink modules (authoring, rendering,
strokes, geometry, brush) with `InProgressStrokesView` or the Compose
authoring APIs for low-latency input, store finished `Stroke` objects and
persist them with the storage module. `ink-custom-brush-builder`: build a
`Brush` from a `BrushFamily` with `BrushTip` and `BrushPaint`, set size,
color and epsilon. Check the current release notes for API status. Check:
stylus input on a device or emulator with pressure and tilt.

## Display glasses with Jetpack Compose Glimmer

Glimmer is the Compose UI toolkit for display glasses. It is early: check the
current release notes, emulator support and API level before use. Keep UI
glanceable, high contrast, focus driven, with short text. Check: the glasses
emulator the documentation names.

## Checklist

- [ ] Each runtime permission is requested in context and denial is handled.
- [ ] SDKs sit behind an interface owned by the app; services declare types.
- [ ] Fast-moving APIs list the release notes version checked.
- [ ] No tokens or keys are logged or committed.

## Verification

Record the exit code of each command:

- `./gradlew :app:assembleDebug` and `./gradlew lint` prove the manifest and
  permission setup.
- `./gradlew :<module>:testDebugUnitTest` proves logic behind the interface.
- `./gradlew :<module>:connectedDebugAndroidTest` proves device behavior.
- `python3 -I -B <toolkit>/scripts/aat.py packs status --root .` shows whether the specialist pack is enabled.

Camera, Cast, cars, stylus and glasses behavior need hardware or a named
emulator; report them as not run otherwise.

## Stop conditions

- Stop and ask before adding a dangerous permission or a new SDK.
- Never commit `<api-key>` values, service account files or push tokens.
- Never invent API names for AppFunctions, Engage or Glimmer.

## Report

1. Integration, files read and dependencies.
2. Permissions, manifest entries and APIs used.
3. Commands run with exit codes, device or emulator.
4. Not run and manual checks.
