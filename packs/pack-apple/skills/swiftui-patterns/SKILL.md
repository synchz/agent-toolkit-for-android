---
name: swiftui-patterns
description: Structure SwiftUI views and state with @State, @Binding, @Observable and @Environment, apply Swift language conventions (optionals, value types, protocols, async/await, actors, Sendable), compose reactive streams with Combine publishers, persist data with Core Data contexts and fetch requests, and apply Liquid Glass styling checked against Apple's current documentation. Use when writing or reviewing SwiftUI screens, choosing between Combine and async sequences, setting up Core Data, or adopting Liquid Glass in an iOS app or the iOS side of a KMP project. Part of the optional pack-apple.
argument-hint: "<view-or-swift-file>"
allowed-tools: Read Glob Grep
---

# SwiftUI, Swift, Combine, Core Data and Liquid Glass

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-apple` pack, which is off by default
and is enabled with `aat packs enable pack-apple --root .`. It structures
SwiftUI code and its data layer. It does not fix Xcode build failures (see
the `xcode-build-resolver` agent) and does not write tests (see the
`ios-testing` skill).

Covers: swiftui-patterns, combine-framework, core-data, liquid-glass,
swift-patterns.

Pack isolation (W14): never read or request signing identities, provisioning
profiles or App Store Connect keys; keep DerivedData in the pack's own
directory such as `build/aat-packs/pack-apple/derived-data`. Never touch Android keystores or
`local.properties` secrets.

## Procedure

1. Read the deployment target in the Xcode project or `Package.swift`
   (`platforms: [.iOS(<version>)]`). Several APIs below require a minimum OS; check
   Apple's current documentation before using them.
2. Swift conventions (swift-patterns):
   - Prefer `struct` and `enum`; use `class` for identity or reference
     semantics, `final` by default.
   - Unwrap with `guard let` or `if let`; no `!` on external data.
   - Protocols with small requirements; extensions for conformance.
   - `async`/`await` and structured concurrency (`async let`, `TaskGroup`);
     `actor` for shared mutable state; `@MainActor` on UI-facing models;
     conform to `Sendable` where values cross isolation domains, following
     the project's Swift language mode.
   - Errors with `throws` and typed `enum` errors; no silent `try?` on
     operations whose failure matters.
3. Views (swiftui-patterns): small views, `body` without side effects,
   extracted subviews, `@ViewBuilder` instead of `AnyView`, `ForEach` over
   `Identifiable` data, `.task {}` for async loading (cancelled with the
   view), `NavigationStack` with value-based `navigationDestination(for:)`.
4. State ownership:

   | Need | Use |
   |---|---|
   | View-private value | `@State private var` |
   | Child edits parent's value | `@Binding` |
   | Observable model, iOS 17 and later | `@Observable final class`, owned with `@State`, bound with `@Bindable` |
   | Observable model, earlier OS | `ObservableObject` with `@Published`, owner `@StateObject`, child `@ObservedObject` |
   | App-wide dependency | `@Environment` with a custom key or `.environment(model)` |

5. Combine (combine-framework): use for existing publisher pipelines,
   `@Published` and UIKit bridges. Build chains with `map`, `filter`,
   `debounce(for:scheduler:)`, `removeDuplicates`, `combineLatest`,
   `flatMap(maxPublishers:)`; deliver UI updates with `receive(on: RunLoop.main)`
   or `DispatchQueue.main`; store subscriptions in `Set<AnyCancellable>`
   owned by the model. Bridge to async code with `.values`. For new code
   prefer async sequences unless the codebase is built on Combine.
6. Core Data (core-data): one `NSPersistentContainer` created at launch;
   UI reads from `viewContext` (`automaticallyMergesChangesFromParent = true`);
   writes on `newBackgroundContext()` inside `perform {}`; never pass
   `NSManagedObject` across contexts, pass `NSManagedObjectID`. Use
   `@FetchRequest` or `NSFetchedResultsController` for lists. Model changes
   need a new model version; lightweight migration only when the mapping is
   inferable. Set a merge policy explicitly. If the project uses SwiftData
   instead, keep it; do not mix both for one store.
7. Liquid Glass (liquid-glass): introduced with Apple's 2025 design
   language. Check the current Human Interface Guidelines and SwiftUI
   reference before writing code; API names such as `glassEffect` and
   `GlassEffectContainer` must be confirmed against the SDK in use. Rules
   that hold: rebuild with the current SDK first and let system bars,
   sheets and controls adopt the material; apply glass to the navigation and
   control layer, not to content; group nearby glass elements in one
   container; keep text legible over moving content; respect Reduce
   Transparency, Increase Contrast and Reduce Motion; gate custom use with
   `if #available`.
8. KMP interop: wrap shared Kotlin state holders in an `@Observable` adapter
   that collects their Flows in `.task` and cancels on disappear.

## Checklist

- [ ] `body` has no side effects; async work in `.task`.
- [ ] Each state value has one owner and the right wrapper.
- [ ] UI models are `@MainActor`; no force unwraps of external data.
- [ ] Combine subscriptions stored and delivered on the main thread.
- [ ] Core Data writes on a background context; IDs across contexts.
- [ ] Liquid Glass confirmed in current Apple documentation and gated by
      availability; accessibility settings respected.

## Verification

The invoking session runs these on macOS with Xcode; success needs the
recorded exit code. Elsewhere report BLOCKED.

- `xcodebuild -scheme <scheme> -destination 'platform=iOS Simulator,name=<device>' -derivedDataPath build/aat-packs/pack-apple/derived-data build`
- `xcodebuild test -scheme <scheme> -destination 'platform=iOS Simulator,name=<device>' -derivedDataPath build/aat-packs/pack-apple/derived-data`
- `aat workflow-plan W14 --root .` - pack isolation holds.

Keep structurally valid, exercised in Claude and verified on target apart;
a simulator run is not a device run.

## Stop conditions

- Stop and ask before changing a Core Data model without a new version, or
  before deleting a persistent store.
- Never weaken App Transport Security to make a request work.
- Never commit signing material or keys.

## Report

1. Files read and deployment target.
2. State ownership table for the views reviewed.
3. Findings by area (Swift, views, Combine, Core Data, Liquid Glass) with
   `path:line` and fixes.
4. Commands run with exit codes, and what was not run.
