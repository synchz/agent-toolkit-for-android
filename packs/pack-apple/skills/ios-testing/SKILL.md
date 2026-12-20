---
name: ios-testing
description: Choose and write tests for iOS code with XCTest, Swift Testing (@Test, #expect, @Suite), XCUITest UI tests and xcodebuild test with an explicit simulator destination, result bundles and test plans. Use when adding unit or UI tests to an iOS app or the iOS side of a Kotlin Multiplatform project, deciding between XCTest and Swift Testing, running a subset with -only-testing, or reading xcresult output. Part of the optional pack-apple.
argument-hint: "<target-or-feature>"
allowed-tools: Read Glob Grep
---

# iOS testing

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-apple` pack, which is off by default
and is enabled with `aat packs enable pack-apple --root .`. It chooses, writes
and runs iOS tests. Shared Kotlin tests run with Gradle and are covered by
the `kmp-repositories` skill of `pack-kmp`; Android tests by the core
`testing` skill.

Covers: ios-testing.

Pack isolation (W14): test runs use the pack's own DerivedData directory such
as `build/aat-packs/pack-apple/derived-data` and result bundles under the same directory. Never
read signing identities, profiles or App Store Connect keys; simulator tests
do not need signing. Never touch Android keystores or `local.properties`.

## Choose the framework

| Need | Use |
|---|---|
| New unit tests, Xcode 16 or later | Swift Testing (`import Testing`) |
| Existing XCTest suites, performance tests, Objective-C | XCTest (`XCTestCase`) |
| UI flows through the app | XCUITest (`XCUIApplication`) |

Both unit frameworks can live in one test target. Do not rewrite working
XCTest suites only to switch frameworks.

## Procedure

1. Read the Xcode project or `Package.swift` for test targets, schemes and
   any `.xctestplan`. List simulators with `xcrun simctl list devices available`.
2. Swift Testing: `@Suite struct <Feature>Tests { }`, `@Test func <behavior>() async throws`,
   `#expect(value == expected)`, `try #require(optional)` to stop on a
   missing precondition, `@Test(arguments: [<values>])` for parameterized cases,
   traits such as `.tags(<tag>)` and `.disabled("<reason>")`. Tests run in
   parallel by default; keep them independent.
3. XCTest: `final class <Feature>Tests: XCTestCase`, `setUp`/`tearDown`,
   `XCTAssertEqual`, `XCTAssertThrowsError`, `async` test methods for async
   code, `XCTestExpectation` with `fulfillment(of:timeout:)` for callbacks.
4. Test doubles: inject dependencies through protocols; fake network with a
   custom `URLProtocol` subclass registered on a `URLSessionConfiguration`;
   use an in-memory Core Data store (`NSInMemoryStoreType`) or an in-memory SwiftData configuration.
5. KMP: test the Swift adapter around shared Kotlin code with a fake shared
   repository where possible; verify Flow cancellation by ending the task and
   asserting the wrapper closed.
6. UI tests: `let app = XCUIApplication(); app.launchArguments += ["-ui-testing"]; app.launch()`;
   find elements by `accessibilityIdentifier`, not by visible text;
   wait with `waitForExistence(timeout:)`; no fixed sleeps.
7. Run with an explicit destination and isolated output:

   ```
   xcodebuild test \
     -scheme <scheme> \
     -destination 'platform=iOS Simulator,name=<device>' \
     -derivedDataPath build/aat-packs/pack-apple/derived-data \
     -resultBundlePath build/aat-packs/pack-apple/derived-data/<run-id>.xcresult
   ```

   Narrow with `-only-testing:<TestTarget>/<TestClass>/<testMethod>` or
   `-testPlan <plan>`. Read results with
   `xcrun xcresulttool get test-results summary --path build/aat-packs/pack-apple/derived-data/<run-id>.xcresult`
   (subcommands vary by Xcode version; check `xcrun xcresulttool help`).
8. Flaky test: reproduce with `-test-iterations <n> -run-tests-until-failure`,
   then fix the cause; do not add retries to hide it.

## Checklist

- [ ] Framework chosen per the table; no gratuitous rewrites.
- [ ] Tests independent and parallel-safe.
- [ ] Network and storage faked; no real servers or user data.
- [ ] UI tests use accessibility identifiers and waits, no sleeps.
- [ ] Destination explicit; DerivedData and result bundle in `build/aat-packs/pack-apple/`.
- [ ] Shared Kotlin Flow cancellation covered when KMP is used.

## Verification

The invoking session runs these on macOS with Xcode; success needs the
recorded exit code and the result bundle. Elsewhere report BLOCKED.

- The `xcodebuild test` command above - unit and UI tests pass on the named
  simulator.
- `xcrun xcresulttool get test-results summary --path <bundle>` - counts of
  passed, failed and skipped tests.
- `./gradlew :shared:allTests` when shared Kotlin code changed.
- `aat workflow-plan W14 --root .` - pack isolation holds.

A simulator pass is not a device pass. Keep structurally valid, exercised in
Claude and verified on target apart.

## Stop conditions

- Stop and ask before deleting or rewriting existing tests.
- Never point tests at production services or real accounts.
- Never disable a failing test without the user's agreement and a reason.

## Report

1. Targets, schemes and frameworks found.
2. Tests added or proposed, by behavior.
3. Command, destination, exit code and result summary.
4. What was not run, including device runs.
