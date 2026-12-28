---
name: networking
description: Implement Android API clients with Retrofit and OkHttp or the Ktor client, kotlinx.serialization, timeouts, interceptors, token refresh with an OkHttp Authenticator, a typed error model mapped to Result, connectivity awareness and MockWebServer tests, and load images with Coil using memory and disk caches, sizing and placeholders. Use when adding or reviewing a REST service, handling HTTP errors, 401 refresh, retries or offline state, or when images load slowly, flicker or use too much memory.
argument-hint: "<service-or-endpoint>"
allowed-tools: Read Glob Grep
---

# Networking and image loading

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Build a network layer that returns typed results, never leaks transport
exceptions to the UI and is tested against a local server. Load images
efficiently with Coil. This skill does not design caching of domain data
(see `offline-first`) or TLS hardening policy (see `security-and-hardening`).

Covers: networking, image-loading, retrofit-networking.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .` and read `gradle/libs.versions.toml` for
   `retrofit`, `okhttp`, `ktor`, `kotlinx-serialization`, `coil` and
   `mockwebserver`. Keep the client the project already uses.
2. Retrofit service:
   - Declare `interface <Feature>Api { @GET("items/{id}") suspend fun item(@Path("id") id: String): ItemDto }`.
     Use `@Query`, `@Body`, `@Header` as needed; return `Response<T>` only
     when headers or empty bodies matter.
   - Build with `Retrofit.Builder().baseUrl(<base-url>)
     .addConverterFactory(json.asConverterFactory("application/json".toMediaType()))`,
     where `json = Json { ignoreUnknownKeys = true; explicitNulls = false }`.
   - Annotate DTOs with `@Serializable` and map them to domain models in the
     data layer; never pass DTOs to the UI.
   - Read the base URL from `BuildConfig` set per build type, not a literal
     in code.
3. Ktor client alternative: `HttpClient(OkHttp) { install(ContentNegotiation) { json(json) };
   install(HttpTimeout) { requestTimeoutMillis = ... }; expectSuccess = true }`.
4. OkHttp client:
   - Set `connectTimeout`, `readTimeout`, `writeTimeout` and `callTimeout`
     explicitly.
   - Add an auth header interceptor that reads the current token from a
     token store; never log the header.
   - Add `HttpLoggingInterceptor` only in debug builds, with
     `redactHeader("Authorization")`.
   - Share one `OkHttpClient` (provide it as a singleton through `hilt-di`).
5. Token refresh: implement `okhttp3.Authenticator`. In `authenticate()`
   return `null` when the response already retried (`responseCount(response) >= 2`)
   or refresh failed; synchronize refresh so concurrent 401s trigger one
   refresh; compare the failed request's token with the stored one before
   refreshing again; on refresh failure clear the session and emit a
   signed-out state.
6. Error model and Result mapping:
   - Define `sealed interface NetworkError { data object NoConnection;
     data object Timeout; data class Http(val code: Int, val body: String?);
     data object Unauthorized; data class Serialization(val cause: Throwable);
     data class Unknown(val cause: Throwable) }`.
   - Wrap calls in one `safeApiCall { }` that maps `IOException`,
     `SocketTimeoutException`, `HttpException`, `SerializationException` and
     rethrows `CancellationException`.
   - Return `Result<T>` or a project `Either`; the view model maps errors to
     UI messages.
   - Retry only idempotent requests, with bounded exponential backoff.
7. Connectivity: observe `ConnectivityManager.registerDefaultNetworkCallback`
   as a `callbackFlow` and check `NET_CAPABILITY_VALIDATED`. Use it for UI
   hints only; still handle failures of every request.
8. Images with Coil:
   - Configure one `ImageLoader` via `SingletonImageLoader.Factory` (Coil 3)
     or `ImageLoaderFactory` (Coil 2) with `memoryCache { maxSizePercent(context, 0.25) }`
     and `diskCache { directory(cacheDir.resolve("image_cache")); maxSizePercent(0.02) }`;
     check the current release notes for the API of the version used.
   - In Compose use `AsyncImage(model = ImageRequest.Builder(context).data(url)
     .crossfade(true).build(), placeholder = ..., error = ..., contentDescription = ...,
     contentScale = ContentScale.Crop)` with a fixed size modifier so Coil
     decodes at display size.
   - In Views use `imageView.load(url) { placeholder(...); error(...) }`.
   - Give list items stable keys; avoid loading full-size originals into
     thumbnails.
9. Tests:
   - Use `MockWebServer`: `server.enqueue(MockResponse().setResponseCode(200).setBody(json))`,
     point `baseUrl` at `server.url("/")`, assert with `server.takeRequest()`.
   - Cover 200, 401 then refresh, 404, 500, malformed JSON and a timeout
     (`setBodyDelay`), and run with `runTest`.
   - For Ktor use `MockEngine`.

## Checklist

- [ ] DTOs are `@Serializable` and mapped to domain types.
- [ ] Timeouts are explicit.
- [ ] Logging is debug-only and redacts authorization headers.
- [ ] 401 refresh happens once, is synchronized and stops on failure.
- [ ] All transport exceptions map to a typed error; cancellation is
      rethrown.
- [ ] Only idempotent requests are retried.
- [ ] One shared `OkHttpClient` and one `ImageLoader`.
- [ ] Images are sized, cached and have placeholder and error states.
- [ ] MockWebServer or MockEngine tests cover success and each error class.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew :<module>:testDebugUnitTest` proves the service, error mapping
  and refresh logic against MockWebServer.
- `./gradlew :app:assembleRelease` proves the serialization and Retrofit
  keep rules survive R8.
- `./gradlew lint` proves no cleartext or network-on-main warnings remain.
- `python3 -I -B <toolkit>/scripts/aat.py verify --root . --gradle-task :<module>:testDebugUnitTest --criterion <id> --revision <sha>`
  seals the evidence.

Tests against a local server do not prove the production backend contract;
say so.

## Stop conditions

- Never disable certificate validation, add a trust-all `TrustManager` or
  enable cleartext traffic to make a request work.
- Never commit API keys or tokens; use `<api-key>` placeholders and build
  configuration from the environment.
- Stop and ask when the backend contract is unknown or the error body format
  is undocumented.

## Report

1. Client stack and versions found.
2. Services, DTOs and mappers added or changed.
3. Error model, retry and refresh behavior.
4. Image loader configuration.
5. Tests and commands run with exit codes; what was not run.
