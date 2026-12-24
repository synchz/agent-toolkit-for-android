---
name: shipping-and-launch
description: Prepare an Android release and launch with a production readiness checklist, versionCode and versionName rules, signing from environment or CI secrets, R8 keep rule analysis and mapping files, Android App Bundle output, Google Play policy and target API checks, staged rollout, feature flags and kill switches, a changelog, and publishing a Kotlin library to Maven Central with signing and the binary compatibility validator. Use before a Play release, when R8 breaks a release build, when planning a rollout, or when releasing a library.
argument-hint: "<release-version-or-library>"
allowed-tools: Read Glob Grep
---

# Shipping and launch

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Take a build from merged to released with evidence for each gate. This
skill does not upload to Play or publish artifacts itself; it prepares the
build, the checks and the plan, and the user runs publication. CI pipeline
setup belongs to `ci-cd-and-automation`; security review to
`security-and-hardening`.

Covers: shipping-and-launch, changelog, feature-flags, play-policy-insights,
production, r8-analyzer, release-kotlin-library.

## Procedure

1. Production readiness (production): run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` and confirm
   the release build type has `isMinifyEnabled = true`,
   `isShrinkResources = true`, `isDebuggable = false`, no debug-only
   dependencies, crash reporting and mapping upload configured, and a
   rollback plan for the backend.
2. Versioning: increase `versionCode` monotonically for every upload;
   set `versionName` with semantic versioning `MAJOR.MINOR.PATCH`. Derive
   both in one place (Gradle property or CI) so they cannot drift.
3. Signing: configure `signingConfigs { create("release") { ... } }` to read
   `storeFile`, `storePassword`, `keyAlias` and `keyPassword` from
   environment variables or Gradle properties supplied by CI secrets, never
   from files in the repository. Use Play App Signing with an upload key and
   document key recovery. Keep keystores and `keystore.properties` in
   `.gitignore`.
4. R8 analysis (r8-analyzer):
   - Build `./gradlew :app:assembleRelease` or `:app:bundleRelease`; read
     `build/outputs/mapping/release/mapping.txt`, `seeds.txt`, `usage.txt`
     and `configuration.txt` (add `-printconfiguration` to
     `proguard-rules.pro` for the merged rules).
   - Diagnose `Missing class` errors from `missing_rules.txt`; add the
     narrowest `-keep` or `-dontwarn`.
   - Replace broad rules such as `-keep class com.example.<app>.** { *; }` and
     `-dontobfuscate` with targeted rules or `@Keep`; reflection, JNI,
     serialization and enum `valueOf` are the usual needs.
   - Archive the mapping file per `versionCode` and upload it to Play and
     the crash reporter.
5. Bundle: ship an Android App Bundle (`bundleRelease`); check size with
   `bundletool build-apks --bundle=app-release.aab --output=app.apks` and
   `bundletool get-size total --apks=app.apks`.
6. Play policy and target API (play-policy-insights):
   - `targetSdk` must meet the current Play requirement; check the current
     Play Console deadline and plan behavior changes with
     `python3 -I -B <toolkit>/scripts/aat.py workflow-plan W09`.
   - Check sensitive permissions (SMS, call log, all files access, exact
     alarm, background location, foreground service types, accessibility,
     `QUERY_ALL_PACKAGES`) against their declaration forms.
   - Keep the Data safety form consistent with collected data and SDKs;
     review account deletion, user generated content and payments policy
     where relevant.
7. Feature flags (feature-flags): put risky features behind a flag read
   through one `FeatureFlags` interface with safe local defaults; use remote
   config for staged exposure and a kill switch that disables the feature
   without a release; record an owner and removal date for each flag and
   test both states.
8. Staged rollout: start at a small percentage in Play Console, watch
   crash-free users, ANR rate and key metrics against thresholds, then
   increase or halt. Halting does not remove installs, so pair it with a
   kill switch.
9. Changelog (changelog): write user-facing notes per release from merged
   changes, grouped as Added, Changed, Fixed, Removed, Security; keep a
   `CHANGELOG.md` and the Play "What's new" text (500 characters) aligned.
10. Kotlin library release (release-kotlin-library):
    - Enable `kotlin { explicitApi() }` and the binary compatibility
      validator (`apiDump`, `apiCheck`); commit the `.api` files.
    - Configure `maven-publish` with POM name, description, license, SCM and
      developers, sources and Javadoc (Dokka) jars.
    - Sign with the `signing` plugin using in-memory keys from environment
      variables, never a key file in the repository.
    - Publish through the Central Portal with a plugin the project already
      uses; check the current Sonatype documentation for the endpoint.

## Checklist

- [ ] `versionCode` increased and `versionName` follows the scheme.
- [ ] Signing values come from the environment; no keystore or password in Git.
- [ ] Release build is minified, resource-shrunk and not debuggable.
- [ ] No broad keep rules; mapping file archived and uploaded.
- [ ] AAB built and size checked.
- [ ] `targetSdk` meets the current Play requirement.
- [ ] Sensitive permissions declared; Data safety consistent.
- [ ] Risky features behind flags with a kill switch.
- [ ] Changelog and Play release notes written.
- [ ] Library: `apiCheck` passes and artifacts are signed.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew :app:bundleRelease` proves a signed or unsigned release bundle
  builds with R8; state which.
- `./gradlew lint` proves release lint checks pass.
- `./gradlew :<module>:testReleaseUnitTest` proves tests under release config.
- `./gradlew apiCheck` proves a library's public API matches the committed dump.
- `./gradlew publishToMavenLocal` proves publication metadata without
  publishing.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :app:bundleRelease --criterion <id> --revision <sha>`
  seals the evidence.

A built bundle is not a tested release; a device run of the release build
and a staged rollout are separate evidence.

## Stop conditions

- Never upload, promote a rollout, publish to Maven Central or create a tag
  unless the user asks for that specific action.
- Never commit keystores, passwords or signing keys; stop and report if any
  are found in history.
- Stop and ask before raising `targetSdk` or a major dependency in the same
  release as feature work.
- Never disable R8 to fix a crash; fix the keep rule.

## Report

1. Release identity: version, code, revision.
2. Gate results: readiness, signing, R8, bundle, policy, flags.
3. Rollout plan with thresholds and kill switches.
4. Changelog text.
5. Commands run with exit codes; what was not run.
