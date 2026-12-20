---
name: kotlin-tooling-cocoapods-spm-migration
description: Move a Kotlin Multiplatform project's Apple dependencies and framework distribution from the CocoaPods Gradle plugin to Swift Package Manager or direct Xcode integration, and migrate Kotlin/Native Objective-C export to Swift export, in stages with rollback and isolated build outputs. Use when a KMP project uses kotlin("native.cocoapods"), a Podfile or pod() dependencies, when distributing the shared framework as an XCFramework binary package, or when evaluating Swift export. Part of the optional pack-apple.
argument-hint: "<shared-module>"
allowed-tools: Read Glob Grep
---

# CocoaPods to SPM and Swift export migration for KMP

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-apple` pack, which is off by default
and is enabled with `aat packs enable pack-apple --root .`. It plans and
reviews the migration of a KMP module's Apple integration. It does not decide
what code is shared (see the `kmp-architect` agent of `pack-kmp`).

Covers: kotlin-tooling-cocoapods-spm-migration,
kotlin-native-swift-export-migration.

Pack isolation (W14): Kotlin build outputs stay under the shared module's
`build/`, Xcode DerivedData under the pack's own directory such as
`build/aat-packs/pack-apple/derived-data`. Never read signing identities, profiles or App
Store Connect keys; never touch Android keystores or `local.properties`.

## Procedure

1. Inventory. Read the shared module's `build.gradle.kts`, the `Podfile`,
   `Podfile.lock`, `*.podspec` and the Xcode project. Record:
   - the `cocoapods { }` block (`summary`, `homepage`, `ios.deploymentTarget`,
     `framework { baseName }`, `podfile`);
   - each `pod("<Name>")` dependency the Kotlin code imports through cinterop
     (`import cocoapods.<Name>.*`);
   - pods used only by the Swift app.
2. Check the current state of the tools before planning: CocoaPods trunk has
   announced a move to read-only, and Kotlin's SPM and Swift export support
   is evolving. Read the current Kotlin release notes and the CocoaPods
   announcement; do not plan against remembered versions.
3. Stage A - Swift-only pods: move pods that only Swift uses to SPM in Xcode
   (File > Add Package Dependencies) one at a time; build after each.
4. Stage B - framework integration without CocoaPods: replace the pod
   integration of the shared framework with one of:
   - Direct integration: declare `iosArm64()`, `iosSimulatorArm64()` with
     `binaries.framework { baseName = "<Shared>"; isStatic = true }`, add a
     Run Script phase `./gradlew :shared:embedAndSignAppleFrameworkForXcode`
     before Compile Sources, set `FRAMEWORK_SEARCH_PATHS` to the shared
     module's `build/xcode-frameworks/$(CONFIGURATION)/$(SDK_NAME)` and
     `OTHER_LDFLAGS` to `-framework <Shared>`, and
     `ENABLE_USER_SCRIPT_SANDBOXING = NO` for that target.
   - Binary package: configure `XCFramework("<Shared>")`, build with
     `./gradlew :shared:assemble<Shared>XCFramework`, zip it, compute
     `swift package compute-checksum <Shared>.xcframework.zip` and publish a
     `Package.swift` with `.binaryTarget(name:url:checksum:)`.
5. Stage C - Kotlin dependencies on pods: a Kotlin `pod()` dependency needs
   cinterop. Prefer a multiplatform Kotlin library instead; otherwise keep
   the pod or write a cinterop `.def` against the SPM-provided framework,
   or use the Kotlin SPM import if the current release notes document it.
   Remove the `cocoapods` plugin only when no `pod()` remains.
6. Stage D - Swift export (kotlin-native-swift-export-migration): Swift export
   produces Swift API directly instead of through Objective-C headers.
   Enable it only on a branch, in the form documented by the current Kotlin
   release (a `swiftExport { }` block in the `kotlin` extension at the time
   of writing; check). Compare the generated Swift API with the current one:
   names, nullability, generics, sealed classes, suspend functions and Flow.
   Keep SKIE or wrappers until every used construct is supported.
7. Each stage is one commit with a checkpoint (both apps build, tests pass)
   and a rollback (revert the commit, restore `Podfile.lock`). The invoking
   session can record the stages with
   `aat workflow-plan W09 --root . --input <migration.json>`.
8. Delete `Pods/`, the `Podfile` and the workspace only in the last stage,
   after the user confirms.

## Checklist

- [ ] Inventory separates Swift-only pods from Kotlin `pod()` dependencies.
- [ ] Tool status checked in current release notes.
- [ ] One integration method chosen; Gradle phase runs before Swift compile.
- [ ] XCFramework checksum recomputed on every release.
- [ ] Swift export compared against the existing Swift API before switching.
- [ ] Each stage has a checkpoint and a rollback.
- [ ] Build outputs stay in the module `build/` and the pack DerivedData.

## Verification

The invoking session runs these; success needs the recorded exit code.
Xcode steps need macOS; elsewhere report BLOCKED.

- `./gradlew :shared:linkDebugFrameworkIosSimulatorArm64` - framework links.
- `./gradlew :shared:assemble<Shared>XCFramework` - XCFramework builds.
- `xcodebuild -resolvePackageDependencies -scheme <scheme>` - SPM resolves.
- `xcodebuild -scheme <scheme> -destination 'platform=iOS Simulator,name=<device>' -derivedDataPath build/aat-packs/pack-apple/derived-data build`
- `./gradlew :app:assembleDebug` - the Android app is unaffected.
- `aat workflow-plan W14 --root .` - pack isolation holds.

Keep structurally valid, exercised in Claude and verified on target apart.

## Stop conditions

- Stop if a Kotlin `pod()` dependency has no replacement; report it.
- Stop and ask before deleting the `Podfile`, `Pods/` or the workspace.
- Never migrate several stages in one commit.
- Never put signing material in `Package.swift` or the Gradle build.

## Report

1. Inventory table: dependency, consumer (Kotlin or Swift), target method.
2. Stages with checkpoint and rollback.
3. Swift export comparison, if evaluated.
4. Commands run with exit codes, and what was not run.
