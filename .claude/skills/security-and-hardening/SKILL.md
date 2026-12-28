---
name: security-and-hardening
description: Review and harden an Android app's exported components, intents and intent redirection, PendingIntent mutability, runtime permissions, network security config, secrets handling, Android Keystore and encrypted storage, WebView settings and JNI boundaries, and implement Credential Manager flows for passkeys, restore credentials, digital credentials as holder, issuer or verifier, phone number verification and verified email. Use for a security review, before release, when adding sign-in, deep links, a WebView, native code or a permission, or when storing tokens or keys.
argument-hint: "<area-or-path>"
allowed-tools: Read Glob Grep
---

# Security and hardening

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Find concrete risks with file and line, fix them in the smallest way and
add sign-in and credential flows through the platform APIs. This skill does
not perform penetration testing or legal compliance review, and it does not
judge Play policy (see `shipping-and-launch`).

Covers: security-and-hardening, android-intent-security, android-jni-security,
android-permissions-security, credential-holder, credential-issuer,
credential-verifier, mobile-security, phone-number-verification,
restore-credentials, verified-email.

## Procedure

1. Run `python3 -I -B <toolkit>/scripts/aat.py inspect --root .`. Read every `AndroidManifest.xml`, the merged
   manifest under `build/intermediates/merged_manifests` when present,
   `res/xml/network_security_config.xml`, `proguard-rules.pro` and any
   `src/main/cpp` or `jniLibs` directory.
2. Components and intents (android-intent-security):
   - Every component with an `<intent-filter>` sets `android:exported`
     explicitly; set `false` unless another app must reach it.
   - Protect exported components with a `signature` permission when only
     your apps call them.
   - Reject intent redirection: never call `startActivity` with an `Intent`
     taken from extras of an untrusted intent; validate the target
     component and package, and strip `FLAG_GRANT_*_URI_PERMISSION`.
   - Use explicit intents for internal calls; validate deep link hosts,
     paths and parameters; verify App Links with `autoVerify` and
     `assetlinks.json`.
   - Create `PendingIntent` with `FLAG_IMMUTABLE`; use `FLAG_MUTABLE` only
     with an explicit target for inline reply or bubbles.
   - Content providers: `exported="false"` or path permissions; grant URIs
     with `FileProvider`, never `file://`.
3. Permissions (android-permissions-security): list each `<uses-permission>`
   with the feature that needs it; remove unused ones; prefer the photo
   picker over `READ_MEDIA_IMAGES`, coarse over fine location,
   `ACTION_OPEN_DOCUMENT` over broad storage; request at the moment of use
   with `ActivityResultContracts.RequestPermission` and a rationale; handle
   denial without crashing.
4. Network: `android:usesCleartextTraffic="false"`, a network security
   config without `<certificates src="user"/>` in release, pinning only with
   a backup pin and a rotation plan. Never a trust-all `TrustManager` or
   `HostnameVerifier`.
5. Secrets and storage (mobile-security):
   - No keys, tokens or passwords in source, `strings.xml`, `BuildConfig`
     literals or Git history; inject build-time values from environment or
     CI secrets and keep server secrets on the server.
   - Generate keys in the Android Keystore with `KeyGenParameterSpec`,
     `setUserAuthenticationRequired` when needed, and StrongBox when
     available.
   - Encrypt tokens at rest with a Keystore-backed key (for example Tink
     with an Android Keystore master key, or DataStore with an encrypting
     serializer); `EncryptedSharedPreferences` is deprecated, so check the
     current release notes before adopting it.
   - Set `android:allowBackup` and `dataExtractionRules` to exclude tokens;
     no sensitive data in logs, clipboard or screenshots of secure screens
     (`FLAG_SECURE`).
   - Gate sensitive actions with `BiometricPrompt` and a `CryptoObject`.
   - Consider Play Integrity API for server-side request attestation.
6. WebView: keep `javaScriptEnabled` off unless needed;
   `allowFileAccess = false`, `allowContentAccess = false`; load only
   allowlisted origins in `shouldOverrideUrlLoading`; use
   `WebViewAssetLoader` instead of `file://`; expose
   `addJavascriptInterface` only to trusted origins or use
   `WebViewCompat.addWebMessageListener` with an origin allowlist.
7. JNI (android-jni-security): validate every length, index and null at the
   Java to native boundary; use `GetArrayLength` before copies; release
   `Get*ArrayElements` and local references; check exceptions after JNI
   calls; build with `-fstack-protector-strong`, `-D_FORTIFY_SOURCE=2` and
   no executable stack; never store secrets in native code as protection.
8. Credential Manager (`androidx.credentials`):
   - Passkeys and passwords: `CredentialManager.getCredential` with
     `GetPublicKeyCredentialOption` and `GetPasswordOption`;
     `CreatePublicKeyCredentialRequest` from server-issued JSON; verify on the
     server; declare the domain in `assetlinks.json`.
   - Restore credentials (restore-credentials):
     `CreateRestoreCredentialRequest` after sign-in so a new device
     restores the account; clear with `ClearCredentialStateRequest` on
     sign-out.
   - Digital credentials verifier (credential-verifier):
     `GetDigitalCredentialOption` with a request JSON built and validated on
     the server; verify signature, issuer trust and nonce server-side; ask
     only for the claims needed.
   - Holder (credential-holder): store credentials encrypted with Keystore
     keys, register them with the Credential Manager registry, present only
     the claims the user approves, and show the verifier's identity.
   - Issuer (credential-issuer): issue through the documented provisioning
     flow (for example OpenID for Verifiable Credential Issuance), bind to a
     holder key and support revocation. Check the current release notes;
     these APIs change often.
9. Phone number verification: use the platform or Firebase phone hint and
   SMS flows (`SmsRetriever` or the SMS User Consent API) instead of
   `READ_SMS`; verify codes server-side; rate limit.
10. Verified email: request a verified email through Credential Manager or
    the identity provider (for example Sign in with Google ID token with
    `email_verified`), validate the token on the server and never trust a
    client-side flag.

## Checklist

- [ ] Every component sets `android:exported`; exported ones are justified.
- [ ] No intent redirection; deep link input validated.
- [ ] Every `PendingIntent` is immutable or explicitly targeted.
- [ ] Each permission maps to a feature; unused ones removed.
- [ ] No cleartext, no trust-all TLS, no user CAs in release.
- [ ] No secrets in source, resources or history.
- [ ] Tokens encrypted with Keystore-backed keys and excluded from backup.
- [ ] WebView file access off and origins allowlisted.
- [ ] JNI inputs bounds-checked.
- [ ] Credential, phone and email verification done on the server.

## Verification

Run in the invoking session and record each exit code:

- `./gradlew lint` proves the security lint checks (exported components,
  mutable `PendingIntent`, cleartext, `SetJavaScriptEnabled`) pass; add
  `warningsAsErrors` or a baseline only with review.
- `./gradlew :app:processReleaseManifest` produces the merged manifest to
  re-check exported components from libraries.
- `./gradlew :<module>:testDebugUnitTest` proves validators for intents,
  deep links and tokens.
- `git log -p -S "<suspected-secret-prefix>"` locates a leaked secret in history.

Static review is structurally valid only; credential flows are verified in
Android only on a device signed into a real account.

## Stop conditions

- Stop and report immediately when a live secret is found; it must be
  rotated, not just deleted. Do not print it.
- Never weaken TLS, disable signature checks or broaden `exported` to make
  a flow work.
- Stop and ask before removing a permission a released feature may use.

## Report

1. Scope read, with files.
2. Findings by severity, each with `path:line`, risk and fix.
3. Changes made or proposed.
4. Commands run with exit codes; what was not run.
5. Manual checks still required, such as device credential flows.
