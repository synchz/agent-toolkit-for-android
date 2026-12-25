# Issue #50: emulator cold-start comparison through perf-record and perf-compare

Record of one real emulator measurement fed through `aat perf-record` and
`aat perf-compare`, relevant to issue #50 (R06.6). Evidence words: Observed
means a command was run and its result was seen. Not run means nothing was
done.

**The baseline and candidate APKs are byte-identical, and the verdict is
`warn` because the samples are too noisy.** This run therefore does not close
the real baseline versus post-change comparison that issue #50 asks for. It
shows only that real emulator samples pass through the two commands and that,
in this run, `perf-compare` reported the noisy difference, a median 31.14%
improvement, as `insufficient` rather than as an improvement, because the
baseline coefficient of variation is above 20%.

## Run

Observed.

| Item | Value |
|---|---|
| Consumer repository | `synchz/focus-garden-android`, draft pull request https://github.com/synchz/focus-garden-android/pull/25 |
| Run | https://github.com/synchz/focus-garden-android/actions/runs/51848570989, job `perf`, conclusion success |
| Head | `a82d566f60ee89aba1322dd7fbfec05bd16ada02` (`a82d566`); checked out as the merge revision `a46dc53d5fa33d9eec43f5dc970a6a9ddda3e835` (`a46dc53`) |
| Times | 25 December 2026, 21:11:22Z to 21:15:05Z (job log) |
| Toolkit revision | `fb6d55a78a25f253673507f6e917bb9908da1773` (`fb6d55a`) |
| Runner | image `ubuntu-26.04`, version 20261214.36.1; JDK Temurin 17.0.21+2; Python 3.13.18 |
| Emulator action | `reactivecircus/android-emulator-runner` pinned to `a421e43855164a8197daf9d8d40fe71c6996bb0d`; `api-level` 34, `target` `google_apis`, `arch` `x86_64`, `profile` `pixel_6`, 4 cores, `-no-snapshot`, SwiftShader graphics, KVM enabled |
| Device (`device.txt`) | `sdk_gphone64_x86_64`, API 34, ABI `x86_64`, fingerprint `google/sdk_gphone64_x86_64/emu64xa:14/UE1A.230829.050/12077443:userdebug/dev-keys` |
| Baseline APK | `./gradlew :app:assembleDebug` in a worktree at Focus Garden `875ce00851a07010b493d74f1ec49d82518d9988` (`875ce00`) |
| Candidate APK | `./gradlew :app:assembleDebug` at `a46dc53`, the merge revision the job checked out for head `a82d566` |
| APK SHA-256 (`apk-sha256.txt`) | both `a5ed6a135a0d46199d4c8c0b1a7f3d5b602605d6fa017049d4c2383913e7e283` |
| Evidence artifact | `perf-compare-evidence`, artifact ID 17872923983, expires on 8 January 2027 (GitHub value `2027-01-08T21:15:03Z`) |

The GitHub artifact expires on 8 January 2027. The sanitized JSON evidence
of this run is also kept outside GitHub in the project evidence folder, so it
remains available after the artifact expires.

The two APKs are identical because the commits between `875ce00` and
`a82d566` change only CI scripts, workflow files, verification documents and
an androidTest file, none of which is packaged in the debug APK.

## Method

Each APK was measured with 12 cold starts, read as `TotalTime` from
`adb shell am start -W`, after one discarded warm-up launch. The baseline APK
was measured first, then the candidate. The samples were written as
`baseline-input.json` and `candidate-input.json`, metric
`coldStartTotalTimeMs`, unit `ms`, `lower_is_better`, and then run through:

```
python3 aat-toolkit/scripts/aat.py perf-record --root . --input perf-evidence/baseline-input.json --label baseline --out perf-evidence/baseline.json
python3 aat-toolkit/scripts/aat.py perf-record --root . --input perf-evidence/candidate-input.json --label post-change --out perf-evidence/candidate.json
python3 aat-toolkit/scripts/aat.py perf-compare --root . --baseline perf-evidence/baseline.json --candidate perf-evidence/candidate.json --format json > perf-evidence/compare.json
```

`--device`, `--abi` and `--variant` were not passed to `perf-record`.

## Samples

| Launch | Baseline (ms) | Candidate (ms) |
|---|---|---|
| 1 | 3728 | 1741 |
| 2 | 3317 | 1668 |
| 3 | 3080 | 1906 |
| 4 | 2630 | 2387 |
| 5 | 2267 | 2289 |
| 6 | 1883 | 1924 |
| 7 | 1766 | 1675 |
| 8 | 2615 | 1746 |
| 9 | 2152 | 1541 |
| 10 | 2284 | 1472 |
| 11 | 2647 | 1338 |
| 12 | 2346 | 1377 |

## Result

From `compare.json`:

| Statistic | Baseline | Candidate |
|---|---|---|
| n | 12 | 12 |
| Median | 2480.5 ms | 1708.0 ms |
| Mean | 2559.5833 ms | 1755.3333 ms |
| Min | 1766.0 ms | 1338.0 ms |
| Max and p95 | 3728.0 ms | 2387.0 ms |
| Standard deviation | 578.8872 ms | 329.3029 ms |
| Coefficient of variation | 22.6165% | 18.7601% |

- Verdict: `warn`. Metric status: `insufficient`, with the reasons
  "coefficient of variation above 20.0% in baseline" and "31.14% better".
- Median delta: -772.5 ms, -31.1429%.
- Thresholds: `maxCvPct` 20.0, `minSamples` 3, `warnPct` 5.0, `failPct`
  10.0, `improvePct` 2.0, statistic `median`.
- `environmentMismatch` false. Note: "baseline and post-change were recorded
  at the same revision". Both records carry `gitSha`
  `a46dc53d5fa33d9eec43f5dc970a6a9ddda3e835`, the pull request merge
  revision in which the commands ran, and `device`, `abi` and `buildVariant`
  are null.

## Interpretation

The -31.14% median delta between the baseline at `875ce00` and the candidate
at `a46dc53` is not a real change: the APKs are byte-identical. It is
emulator noise. Launch order is a likely cause: the baseline was measured
first, shortly after boot, and its first launches are the slowest. This run
does not prove that cause, because the order was not varied.
`perf-compare` correctly did not report an improvement: the baseline
coefficient of variation is above the 20.0% limit, so the metric is
`insufficient` and the verdict is `warn`.

The `gitSha` in both records is the revision in which `perf-record` ran, not
the revision each APK was built from, and the null `device` and `abi` mean
that `perf-compare` could not check that both records came from the same
device and ABI. They did, as `device.txt` shows, but only the workflow
records that.

## What this does not show

Not run:

- A comparison of two different app builds. Both APKs are identical, so no
  change was measured.
- A comparison with acceptable noise: neither a longer warm-up, more
  launches, interleaved baseline and candidate launches nor a physical
  device was tried.
- `perf-record` with `--device`, `--abi` and `--variant`, and with each
  record's own build revision.
- Macrobenchmark input (`--macrobenchmark`).

Issue #50 (R06.6) therefore stays partially verified. This record adds a real
emulator measurement to the fixture tests listed in
[packs-and-specialists.md](packs-and-specialists.md), but the real baseline
versus post-change comparison remains outstanding.
