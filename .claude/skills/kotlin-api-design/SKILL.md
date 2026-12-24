---
name: kotlin-api-design
description: Design Kotlin APIs and interfaces that are clear and safe to use, visibility and internal modifiers, explicit API mode, sealed interfaces and classes for closed results, nullability and default arguments, naming conventions, stable contracts between modules, binary compatibility with the binary compatibility validator, and simpler when and if control flow. Use when adding a public class or module interface, reviewing a repository or use case signature, publishing a library, replacing boolean flags or nested conditionals, or checking that a change does not break callers.
argument-hint: "<module-or-type>"
allowed-tools: Read Glob Grep
---

# Kotlin API design

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code.

Shape the types and functions other code calls: a module's public surface, a
repository interface or a library API. This skill does not decide module
boundaries (see `modularization`) and does not review whole changes (see
`code-review-and-quality`).

Covers: kotlin-api-design, api-and-interface-design, kotlin-control-flow.

## Procedure

1. List the callers and the contract they need: inputs, outputs, errors,
   threading and lifecycle. Write it as a short KDoc before the code.
2. Visibility: make everything `internal` or `private` by default and
   expose only what callers need. In library or shared modules enable
   explicit API mode with `kotlin { explicitApi() }` so every public
   declaration states its visibility and return type.
3. Interfaces at boundaries: expose an interface (for example
   `interface <Feature>Repository`) from the module and keep the
   implementation `internal`, bound through DI (see `hilt-di`). Keep the
   interface small and named for what callers do, not how it works.
4. Types over flags: replace boolean parameters and string codes with
   `enum class`, `@JvmInline value class` ids (for example
   `value class <Entity>Id(val value: String)`) and sealed types.
5. Results and errors: model closed outcomes with a `sealed interface`
   (`Success`, `Error.Network`, `Error.NotFound`) or `Result<T>`; reserve
   exceptions for programming errors and cancellation. Never swallow
   `CancellationException`.
6. Nullability: return non-null types where a value always exists; use
   `null` only for "absent" with a clear meaning, never for errors. Avoid
   platform types from Java by annotating Java code or wrapping it.
7. Parameters: use named and default arguments instead of overloads; put
   lambdas last; keep functions under four or five parameters or introduce
   a parameter class. Expose `Flow` for streams and `suspend` for one-shot
   calls; do not take a `CoroutineScope` parameter without reason.
8. Immutability: expose `List`, `Map` and `StateFlow`, never mutable types;
   make data classes `val`-only.
9. Naming: follow the Kotlin coding conventions; functions are verbs,
   properties are nouns, factory functions may share the type name, test
   names describe behavior.
10. Control flow: prefer an exhaustive `when` over `if`-`else` chains on a
    sealed type or enum, without an `else` branch so new cases fail to
    compile. Use early returns and guard clauses, `?.let` and `?:` only when
    they stay readable, and extract nested branches into named functions.
11. Binary compatibility for published libraries: add the binary
    compatibility validator plugin, commit the `.api` dump, and treat any
    change to it as an API change. Deprecate with
    `@Deprecated(message, ReplaceWith(...), level)` before removing, raising
    the level over releases. Avoid adding parameters to public functions
    without defaults or `@JvmOverloads` where Java callers exist.

## Checklist

- [ ] Public surface is minimal; implementations are `internal`.
- [ ] Explicit API mode is on in library or shared modules.
- [ ] No boolean flag parameters where a type would be clearer.
- [ ] Errors are typed; cancellation is rethrown.
- [ ] Nullability has a documented meaning.
- [ ] Exposed collections and state are read-only.
- [ ] `when` over sealed types is exhaustive without `else`.
- [ ] `.api` dump changes are intentional and reviewed.
- [ ] Removals follow a deprecation cycle.

## Verification

Record the exit code of each command. The task names are those of an Android
module; in a pure JVM Kotlin module (the `org.jetbrains.kotlin.jvm` plugin,
for example `:core:domain`) use `:<module>:compileKotlin` for
`compileDebugKotlin` and `:<module>:test` for `testDebugUnitTest`, which do
not exist there:

- `./gradlew :<module>:compileDebugKotlin` proves explicit API mode and
  exhaustive `when` compile.
- `./gradlew :<module>:apiCheck` proves the public API matches the committed
  dump; `apiDump` updates it only after review.
- `./gradlew :<module>:testDebugUnitTest` proves the contract tests.
- `./gradlew lint` and the project's detekt task report style and
  complexity issues.

## Stop conditions

- Stop and ask before removing or changing a public declaration other
  modules or apps use.
- Never run `apiDump` to silence `apiCheck` without stating the API change.
- Never widen visibility only to make a test compile; use `internal` with
  the test in the same module.

## Report

1. Callers and contract, files read.
2. Proposed or reviewed signatures with reasons.
3. Findings with `path:line`, rule and fix.
4. Compatibility impact and deprecation plan.
5. Commands run with exit codes.
