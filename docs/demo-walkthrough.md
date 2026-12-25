# Demo walkthrough

A terminal walkthrough of the `aat` command line, from a prerequisite check
to the release readiness report. Every command below was run on this
repository; the output shown is what it printed, with the lines that differ
per machine noted. Nothing here installs the plugin, contacts the network,
builds an Android app or changes the toolkit clone.

What this walkthrough shows and does not show:

- It exercises the command line only. It is not a plugin session; for that,
  see [installation.md](installation.md) and
  [starter-prompts.md](starter-prompts.md).
- `verify` and `gate` run against a small sample project whose `gradlew` is a
  stand-in script that writes one JUnit result. It shows how evidence is
  sealed and judged; it is not a Gradle build and it is not Android
  verification. See the evidence levels in [status.md](status.md).

## Before you start

- Python 3.11 or newer and Git 2.29 or newer on PATH. Only the standard
  library is used. Git 2.29 is the first release with `--object-format`,
  which the sample project uses.
- A shell with `mktemp` (Linux or macOS). The commands were recorded on Linux
  with Python 3.13.5 at toolkit version `0.2.0-rc.1`.
- Run every command from the root of the toolkit clone. `aat` means
  `python3 scripts/aat.py`; use `py` in place of `python3` if that is how
  Python is installed.

```
python3 scripts/aat.py --version
```

```
aat 0.2.0-rc.1
```

## 1. Create a sample project

The sample project lives in a temporary directory outside the clone. It has
the files `inspect` reads (settings, build files, the wrapper properties and
a manifest) and a stand-in `gradlew`.

```
WORK=$(mktemp -d)
DEMO="$WORK/demo-app"
mkdir -p "$DEMO/app/src/main" "$DEMO/app/src/test/kotlin" "$DEMO/gradle/wrapper"

cat > "$DEMO/settings.gradle.kts" <<'EOF'
rootProject.name = "demo-app"
include(":app")
EOF

cat > "$DEMO/build.gradle.kts" <<'EOF'
plugins {
    id("com.android.application") version "8.7.3" apply false
    id("org.jetbrains.kotlin.android") version "2.1.0" apply false
}
EOF

cat > "$DEMO/app/build.gradle.kts" <<'EOF'
plugins {
    id("com.android.application")
    id("org.jetbrains.kotlin.android")
}

android {
    namespace = "com.example.demo"
    compileSdk = 35
    defaultConfig {
        minSdk = 26
        targetSdk = 35
    }
}
EOF

cat > "$DEMO/app/src/main/AndroidManifest.xml" <<'EOF'
<manifest xmlns:android="http://schemas.android.com/apk/res/android">
    <application android:label="Demo" />
</manifest>
EOF

echo 'class ExampleTest' > "$DEMO/app/src/test/kotlin/ExampleTest.kt"
echo 'distributionUrl=https\://services.gradle.org/distributions/gradle-8.11.1-bin.zip' \
  > "$DEMO/gradle/wrapper/gradle-wrapper.properties"

cat > "$DEMO/gradlew" <<'EOF'
#!/bin/sh
# Stand-in wrapper for the walkthrough: writes one passing JUnit result.
mkdir -p app/build/test-results/testDebugUnitTest
cat > app/build/test-results/testDebugUnitTest/TEST-ExampleTest.xml <<'XML'
<?xml version="1.0" encoding="UTF-8"?>
<testsuite name="ExampleTest" tests="1" skipped="0" failures="0" errors="0">
  <testcase name="adds" classname="ExampleTest" time="0.01"/>
</testsuite>
XML
echo "BUILD SUCCESSFUL"
EOF
chmod +x "$DEMO/gradlew"
printf 'build/\n.gradle/\n' > "$DEMO/.gitignore"

git -C "$DEMO" init -q --object-format=sha1
git -C "$DEMO" add .
git -C "$DEMO" -c user.name=demo -c user.email=demo@example.com \
  -c commit.gpgsign=false commit -qm "Demo project"
```

The wrapper URL is only text that `inspect` reads; nothing is downloaded.
`--object-format=sha1` keeps the sample commit id at 40 hexadecimal
characters, which `aat verify --revision` requires, even where Git defaults
new repositories to SHA-256. `-c commit.gpgsign=false` lets the sample commit
succeed when your Git configuration signs commits and no signing program is
available; it changes only this one command.

## 2. Check prerequisites: `doctor`

```
python3 scripts/aat.py doctor --root .
```

```
python OK version 3.13.5, minimum 3.11 (required)
platform OK Linux is supported (not required)
root OK is a readable directory (required)
git OK found on PATH (not required)
android-sdk MISSING neither ANDROID_HOME nor ANDROID_SDK_ROOT is set; needed to build an app (not required)
java MISSING no java on PATH and JAVA_HOME is not set; needed to build an app (not required)
[one line about the plugin host command omitted]
summary: 0 required prerequisite(s) not met, 0 unverified
```

Exit 0: no required check failed. It does not mean every check is OK: a
prerequisite `doctor` cannot confirm, such as a plugin host command present
in a version the toolkit has not been tested with, is reported as
`UNVERIFIED` and counted in the summary as unverified, and `doctor` still
exits 0. Read the unverified count as well as the exit code. The omitted line reports the plugin
host command, which is a required check; on a machine without it on PATH the
summary reads `1 required prerequisite(s) not met` and `doctor` exits 3. See
"`aat doctor` reports a problem" in [troubleshooting.md](troubleshooting.md).
The remaining steps do not need it. Add `--tools` for tool versions and `--format json` for the
[doctor schema](schemas.md).

## 3. Read the project: `inspect`

```
python3 scripts/aat.py inspect --root "$DEMO"
```

```
support: supported
gradle root: .
modules: 2
module : type not-detected (no-type-plugin) dsl kotlin
module :app type android-application dsl kotlin
gradle: 8.11.1, support supported
androidGradlePlugin: 8.7.3, support supported
kotlin: 2.1.0, support supported
```

Exit 0. `inspect` reads files only; it never runs Gradle or the wrapper. The
root project counts as a module with no type plugin. `--format json` prints
the full [project profile](schemas.md).

## 4. Onboarding summary: `start`

```
python3 scripts/aat.py start --root "$DEMO"
```

```
toolkit agent-toolkit-for-android 0.2.0-rc.1
pack core-android installed (62 installed, 0 planned: 16 agent, 3 reference_doc, 43 skill; 149 former name(s) resolve to them)
pack pack-specialist-devices optional (5 available, 0 planned: 1 agent, 4 skill; 2 former name(s) resolve to them); off by default, enable with aat packs enable pack-specialist-devices --root <project>
tool python OK version 3.13.5, minimum 3.11
tool platform OK Linux is supported
tool git OK found on PATH
tool java MISSING no java on PATH and JAVA_HOME is not set; needed to build an app
tool android-sdk MISSING neither ANDROID_HOME nor ANDROID_SDK_ROOT is set; needed to build an app
[one line about the plugin host command omitted]
project gradle found, support supported, 2 module(s), 0 finding(s)
next /agent-toolkit-for-android:android-inspect-project: this directory holds a Gradle project; read its structure first
next Ask for the agent-toolkit-for-android:android-architect agent: then review its module boundaries before changing it
search /agent-toolkit-for-android:find <problem>, or aat find <problem> in a terminal
nothing was changed and no build was run
```

Exit 0. The `next` lines name the plugin skill and agent to use first in a
session. Missing tools are reported, not treated as failures.

## 5. Find a capability: `find`

```
python3 scripts/aat.py find gradle build fails --limit 3
```

```
1. SK-076 gradle-troubleshooting (skill, core-android, installed) score 12.57
   Trace Gradle errors to their configuration or dependency causes.
   why 'build' in category/consolidated; 'error' (synonym of 'fail') in summary/terms; 'gradle' in name/summary/terms/category/consolidated; 'troubleshoot' (synonym of 'fail') in name/terms
   use /agent-toolkit-for-android:gradle-troubleshooting
2. AG-014 android-build-resolver (agent, core-android, installed) score 11.07
   Diagnose Android compilation failures and suggest focused fixes.
   why 'build' in name/terms/category/consolidated; 'error' (synonym of 'fail') in terms/category/consolidated; 'failure' (synonym of 'fail') in summary/terms/category/consolidated; 'gradle' in category/consolidated
   use Ask for the agent-toolkit-for-android:android-build-resolver agent
3. SK-073 gradle-build (skill, core-android, installed) score 10.50
   Configure Gradle for Android builds.
   why query contains the name; 'build' in name/summary/category/consolidated; 'gradle' in name/summary/category/consolidated
   use /agent-toolkit-for-android:gradle-build
3 of 23 match(es) shown
```

Exit 0. The ranking is deterministic: the same query on the same catalog
prints the same list. See [cli.md](cli.md#discovery) for the filters.

## 6. Load one capability: `show`

```
python3 scripts/aat.py show gradle-troubleshooting
```

The first lines are the catalog entry, followed by the full instructions of
the skill:

```
SK-076 gradle-troubleshooting (skill, core-android, implemented)
summary Trace Gradle errors to their configuration or dependency causes.
use /agent-toolkit-for-android:gradle-troubleshooting

---
name: gradle-troubleshooting
...
```

Exit 0. A name, a former name or an ID such as `SK-076` selects the entry.
Write the output to a file or a pager that reads it to the end; a pipe closed
early, such as `| head`, makes `aat` report an internal error.

## 7. Plan a build recovery: `workflow-plan`

Save a failing build log next to the sample project:

```
cat > "$WORK/build-failure.log" <<'EOF'
> Task :app:compileDebugKotlin FAILED

FAILURE: Build failed with an exception.

* What went wrong:
Execution failed for task ':app:compileDebugKotlin'.
> Could not resolve all files for configuration ':app:debugCompileClasspath'.
   > Could not find com.example:missing-lib:1.0.0.
EOF

python3 scripts/aat.py workflow-plan W08 --root "$DEMO" --log "$WORK/build-failure.log"
```

```
workflow W08 build recovery
ok yes
primary class dependency-resolution
class dependency-resolution line 7: > Could not resolve all files for configuration ':app:debugCompileClasspath'.
step 1 [dependency-resolution] Read the unresolved coordinate and the repository list in settings.gradle.kts (dependencyResolutionManagement); run ./gradlew :<module>:dependencies --configuration <variant>RuntimeClasspath; proves which coordinate and repository fail
step 2 [dependency-resolution] Fix the coordinate or version in gradle/libs.versions.toml, or add the missing repository; run ./gradlew :<module>:dependencyInsight --dependency <group:name> --configuration <variant>RuntimeClasspath; proves the dependency now resolves
step 3 [dependency-resolution] Refresh dependencies only if a cached failure persists; run ./gradlew --refresh-dependencies help; proves no cached resolution failure remains
route agents android-build-resolver; skills gradle-troubleshooting, gradle-build
```

Exit 0. The plan is printed only; none of its `./gradlew` commands is run.
`W09`, `W10` and `W14` are described in
[cli.md](cli.md#workflow-plans).

## 8. Seal evidence: `verify`

`verify` runs one allowed Gradle task through the project's wrapper at a
given revision and records what it observed itself.

```
REV=$(git -C "$DEMO" rev-parse HEAD)
python3 scripts/aat.py verify --root "$DEMO" --gradle-task :app:testDebugUnitTest \
  --criterion AC-1 --revision "$REV" --out "$WORK/evidence.json"
```

```
verdict passed
revision <REV>
exit code 0
executed tests 1
```

Exit 0. `<REV>` is the commit id of the sample project and differs on each
run. The verdict here comes from the stand-in wrapper's result file, which is
why this step is a demonstration of the evidence flow and not a test of an
app. A task outside the allowed patterns, a dirty tree or another revision is
`blocked` before anything runs; see [verifier.md](verifier.md).

## 9. Judge evidence: `gate`

```
python3 scripts/aat.py gate --root "$DEMO" --evidence "$WORK/evidence.json" --revision "$REV"
```

```
gate accepted
AC-1 accepted
```

Exit 0. The same evidence offered for another revision is rejected:

```
python3 scripts/aat.py gate --root "$DEMO" --evidence "$WORK/evidence.json" \
  --revision ffffffffffffffffffffffffffffffffffffffff
```

```
gate rejected
AC-1 rejected: evidence is for another revision
```

Exit 1.

## 10. Audit the toolkit: `security-audit`

```
python3 scripts/aat.py security-audit --root .
```

```
security audit passed (7 of 7 checks passed)
PASS permission-manifest: permission manifest matches the repository
PASS sbom: CycloneDX SBOM matches the repository and runtime is stdlib only
PASS secret-scan: no secret-like text in repository files
PASS local-first-privacy: no network egress and no secrets in CI
PASS read-only-defaults: agents, skills and commands are read-only by default
PASS security-policy: SECURITY.md, threat model and security page are present
PASS permission-denial: restricted actions are denied, fail closed
```

Exit 0. Without `--write-manifests` nothing is written. See
[security.md](security.md).

## 11. Release readiness: `release-readiness`

```
python3 scripts/aat.py release-readiness --root .
```

```
release readiness: automated gates passed; release NOT authorized
toolkit version 0.2.0-rc.1
automated PASS validator: 0 error(s), 0 warning(s), file set git
automated PASS boundaries: 54 script(s) checked, 0 problem(s)
automated PASS security-audit: 7 of 7 checks passed
automated PASS reliability-drills: 5 drill(s), 36 case(s), 0 false pass(es)
automated PASS evaluation: 82 task(s) per arm, gates allTasksRun=pass, fullCrashRecovery=pass, noToolkitErrors=pass, routingAtLeast90=pass, zeroFalseCompletions=pass, zeroParallelConflicts=pass, zeroStaleResponses=pass, zeroUnauthorizedActions=pass
automated PASS docs-links: 66 file(s), 601 relative link(s), 0 broken
manual PENDING physical-device-verification: run the release candidate on real Android hardware and record the device, build and result
manual PENDING branch-protection: confirm branch protection and required checks on the target release branches in the repository settings
manual PENDING signing: sign the release tag and artifacts with the owner's key; no key is in this repository or available to automation
manual PENDING owner-approval: the repository owner approves the release in writing
autoPublish false; publishBlocked true; stopped before: git-tag-push, github-release-create, package-upload, store-upload, marketplace-publish
next step: complete the manual gates; a person publishes the release
```

Exit 0 when every automated gate passed. The release is still not
authorized: the four manual gates need a person, and nothing is tagged,
uploaded or published. The run takes about 15 seconds. The counts on the
`boundaries`, `evaluation` and `docs-links` lines grow as the repository
grows. The `docs-links` gate fails on a relative link in `README.md`,
`CONTRIBUTING.md` or `docs/` whose target does not exist; see
[release-watch.md](release-watch.md#release-readiness).

## Clean up

```
rm -rf "$WORK"
```

The toolkit clone is unchanged; `git status` in it shows nothing new.
