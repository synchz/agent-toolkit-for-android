---
name: ktor-patterns
description: Build HTTP clients and servers with Ktor, content negotiation with kotlinx.serialization, client Auth bearer refresh and server Authentication with JWT or OAuth, timeouts and error mapping, contract sync from OpenAPI or protobuf with code generation and compatibility checks, and tests with testApplication and MockEngine. Use when writing or reviewing a Ktor client in an Android or KMP app, a Ktor backend for mobile, generating clients from an OpenAPI spec, or testing endpoints without a network. Part of the optional pack-backend.
argument-hint: "<client-or-server-module>"
allowed-tools: Read Glob Grep
---

# Ktor client and server patterns

Arguments supplied with this invocation: `$ARGUMENTS`

This skill belongs to the optional `pack-backend` pack, which is off by
default and is enabled with `aat packs enable pack-backend --root .`. It
covers Ktor on both sides of a mobile API. Retrofit and OkHttp clients
belong to the core `networking` skill; shared KMP clients also follow the
`kmp-repositories` skill of `pack-kmp` when that pack is enabled.

Covers: ktor-patterns.

Pack isolation (W14): server credentials, JWT signing secrets, database URLs
and cloud keys are read by the server from its own environment
(`System.getenv` or `application.conf` substitution `${?<VAR>}`), never
from the Android app, its `BuildConfig` or `local.properties`. Never touch
Android signing material.

## Procedure

1. Read `gradle/libs.versions.toml` and the module's `build.gradle.kts`. Use
   one Ktor version for all `io.ktor` artifacts; check the current release
   notes before changing it.
2. Client:

   ```kotlin
   val client = HttpClient(engine) {
       expectSuccess = true
       install(ContentNegotiation) { json(Json { ignoreUnknownKeys = true }) }
       install(HttpTimeout) { requestTimeoutMillis = 15_000 }
       install(Auth) {
           bearer {
               loadTokens { tokenStore.load() }
               refreshTokens { tokenStore.refresh(oldTokens) }
           }
       }
       defaultRequest { url(baseUrl) }
   }
   ```

   `baseUrl` and tokens come from configuration and secure storage, never
   literals. Map `ClientRequestException` (4xx), `ServerResponseException`
   (5xx) and IO exceptions to a sealed error type. Do not log headers that
   carry tokens.
3. Server:

   ```kotlin
   fun Application.module() {
       install(ContentNegotiation) { json() }
       install(StatusPages) { exception<Throwable> { call, cause -> call.respond(HttpStatusCode.InternalServerError, ErrorBody("internal")) } }
       install(Authentication) { jwt("auth-jwt") { verifier(jwtVerifier); validate { cred -> validatePrincipal(cred) } } }
       routing { authenticate("auth-jwt") { get("/v1/<feature>") { call.respond(service.list()) } } }
   }
   ```

   Return one error envelope for all failures; never return stack traces.
   Check scopes or roles in each protected route. Configure the JWT verifier
   from environment values.
4. Contract sync (OpenAPI): keep the spec in the repository as the source of
   truth. Generate clients or models with the OpenAPI Generator Gradle plugin
   (`org.openapi.generator`, generator `kotlin` with a Ktor or
   multiplatform library option; check the current generator docs) into
   `build/generated/`, not into `src/`. Fail CI when the spec changes in a
   breaking way, with a diff tool such as `oasdiff breaking`.
5. Contract sync (protobuf): `.proto` files in one shared module; generate
   Kotlin with Wire or the protobuf Gradle plugin; check compatibility with
   `buf breaking --against <baseline>`; never reuse field numbers, mark
   removed ones `reserved`.
6. Server tests:

   ```kotlin
   @Test fun listRequiresAuth() = testApplication {
       application { module() }
       assertEquals(HttpStatusCode.Unauthorized, client.get("/v1/<feature>").status)
   }
   ```

   Use `createClient { install(ContentNegotiation) { json() } }` for typed
   bodies. Point configuration at test values with `environment { config = MapApplicationConfig(<key-value-pairs>) }`.
7. Client tests with `MockEngine`:

   ```kotlin
   val engine = MockEngine { request ->
       respond(sampleJson, HttpStatusCode.OK, headersOf(HttpHeaders.ContentType, "application/json"))
   }
   ```

   Use recorded samples from the contract so client tests fail on drift. Test
   401 refresh, 4xx and 5xx mapping and timeouts.

## Checklist

- [ ] One Ktor version across artifacts.
- [ ] Client has timeouts, content negotiation, error mapping and bearer refresh.
- [ ] No tokens, keys or base URL literals in source; no token logging.
- [ ] Server uses one error envelope and checks auth per route.
- [ ] Generated code goes to `build/generated/`; breaking changes fail CI.
- [ ] `testApplication` and `MockEngine` tests cover success and failures.

## Verification

The invoking session runs these; success needs the recorded exit code.

- `./gradlew :<server-module>:test` - `testApplication` tests.
- `./gradlew :<module>:testDebugUnitTest` - Android client tests with
  `MockEngine`.
- `./gradlew :<module>:openApiGenerate` (task name per plugin setup) -
  generation succeeds.
- `oasdiff breaking <old> <new>` or `buf breaking --against <baseline>` if
  installed; otherwise report NOT RUN.
- `aat workflow-plan W14 --root .` - credentials stay in the server environment.

Keep structurally valid, exercised in Claude and verified in Android apart.

## Stop conditions

- Stop and ask before any breaking contract change for released clients.
- Never disable certificate validation or accept all hosts.
- Never put server secrets in the Android project or commit them.
- Never upgrade Ktor and Kotlin in one step.

## Report

1. Modules and versions read.
2. Client and server configuration findings with `path:line`.
3. Contract sync setup and compatibility status.
4. Tests present and missing.
5. Commands run with exit codes, and what was not run.
