---
name: projected-hardware
description: Access cameras, microphones and sensors on Android XR headsets and projected devices such as connected glasses with Jetpack XR, request runtime permissions in the right context, handle device connection and disconnection, and respect bystander privacy. Use when an Android app uses the camera or microphone of XR glasses or a headset, declares XR features in the manifest, or must degrade when the projected device is missing. Always checked against current Jetpack XR release notes. Part of the optional pack-specialist-devices.
argument-hint: "<xr-module-or-feature>"
allowed-tools: Read Glob Grep
---

# Projected hardware on Android XR and connected glasses

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

This skill belongs to the optional `pack-specialist-devices` pack, which is
off by default and is enabled with
`python3 -I -B <toolkit>/scripts/aat.py packs enable pack-specialist-devices --root .`. It covers access to
hardware on XR headsets and connected glasses from an Android app. Phone
camera work belongs to the core `platform` skill (CameraX); permissions and
privacy hardening to `security-and-hardening`.

Covers: projected-hardware.

Jetpack XR is evolving quickly. Artifact names, API names, manifest features
and permission names below are the shape to look for, not a contract; read
the current Jetpack XR release notes and Android XR developer documentation
before writing code, and report anything the documentation does not show.

Pack isolation (W14): XR code stays in its own module or variant with its own
outputs and the Android XR emulator image; no extra credentials. Never read
signing keys or `local.properties` secrets.

## Procedure

1. Read the module's `build.gradle.kts` for `androidx.xr.*` dependencies
   and the manifest. Record `minSdk`, `targetSdk` and the Jetpack XR
   artifacts and versions in `gradle/libs.versions.toml`.
2. Identify the device model:
   - Headset: the app runs on the headset; hardware is local.
   - Projected device (glasses connected to a phone): the app runs on the
     phone and reaches the glasses' camera, microphone and display through a
     projected device context provided by Jetpack XR. Confirm the current API
     for obtaining that context and for checking that a projected device is
     connected.
3. Manifest: declare the XR features the documentation lists for the target
   (with `android:required="false"` if the app also runs on phones) and the
   permissions the feature needs, for example `android.permission.CAMERA` and
   `android.permission.RECORD_AUDIO`, plus any XR-specific permissions the
   documentation names (hand or eye tracking, scene understanding).
4. Runtime permissions: request with `ActivityResultContracts.RequestPermission`
   or `RequestMultiplePermissions` before opening hardware. Determine from
   the documentation whether the grant is requested on the phone, on the
   glasses or both, and test both prompts. Handle denial and "don't ask
   again" with a working fallback.
5. Camera: use CameraX bound to the correct context (the projected device
   context for glasses) with a lifecycle owner; choose resolution and frame
   rate the glasses support; release the camera on `onStop` or disconnect.
6. Microphone: use `AudioRecord` or the speech APIs with the audio source the
   documentation recommends for the device; stop capture when the app leaves
   the foreground, and declare a foreground service type (`camera`,
   `microphone`) if capture continues in the background, following the core
   `android-background-work` skill.
7. Connection lifecycle: observe connect and disconnect; close camera and
   audio sessions on disconnect; fall back to phone hardware or a clear
   message. Never assume the glasses are present.
8. Privacy: show an in-app indicator while capturing in addition to the
   system indicator; do not record bystanders without purpose; do not store
   or upload frames or audio without consent; process on device where
   possible.
9. Tests: unit-test permission and connection state logic with fakes;
   run UI and capture checks on the Android XR emulator and, for glasses, on
   the setup the documentation describes. Record what could not be tested.

## Checklist

- [ ] Jetpack XR versions and APIs confirmed in current release notes.
- [ ] Device model identified (headset or projected device).
- [ ] Manifest features with correct `required` values; permissions declared.
- [ ] Permissions requested in the right context with denial fallbacks.
- [ ] Camera and microphone released on stop and on disconnect.
- [ ] Capture indicator and consent for storage or upload.
- [ ] No API used that the documentation does not show.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :<xr-module>:assembleDebug` - builds against the XR artifacts.
- `./gradlew :<xr-module>:testDebugUnitTest` - permission and connection
  logic.
- `./gradlew :<xr-module>:connectedDebugAndroidTest` on the Android XR
  emulator; record the image.
- `./gradlew lint` - permission and manifest checks.
- `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W14 --root .` - pack isolation holds.

Emulator results do not prove glasses or headset hardware behavior. Keep
structurally valid, exercised in Claude and verified in Android apart.

## Stop conditions

- Stop and ask when the documentation does not cover the needed API.
- Never capture camera or audio without a granted permission and a visible
  indicator.
- Never upload captured media without explicit consent.

## Report

1. Module, artifacts, versions and documentation consulted.
2. Device model and permission flow.
3. Hardware access findings with `path:line`.
4. Commands run with exit codes, emulator image, and what was not run.
