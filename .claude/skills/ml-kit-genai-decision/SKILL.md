---
name: ml-kit-genai-decision
description: Decide how to run generative or ML inference on an Android device, ML Kit GenAI APIs (summarization, proofreading, rewriting, image description, Prompt API, embeddings and agent-style tool flows) backed by the system model, the LiteRT runtime for your own TFLite models, or LiteRT-LM for your own language models, with device eligibility checks, model download, privacy and fallbacks. Use when adding on-device AI, choosing between ML Kit GenAI, LiteRT and LiteRT-LM, generating embeddings, or sending prompts to an on-device model.
argument-hint: "<use-case>"
allowed-tools: Read Glob Grep
---

# On-device ML and GenAI decision

Arguments supplied with this invocation: `$ARGUMENTS`

Bash is not pre-approved by this skill: its `allowed-tools` pre-approve only
Read, Glob and Grep. The caller runs each shell command named below in the
invoking session, through the normal permission prompt, and records its exit
code. `<toolkit>` is the plugin root or a toolkit checkout the user
confirms, never a path inside the target project.

Choose the runtime for one use case and integrate it safely. These APIs
change quickly: check the current ML Kit GenAI, LiteRT and LiteRT-LM release
notes and device availability before writing code. This skill does not
choose a cloud service.

Covers: ml-kit-genai-decision, litert-lm, litert-runtime,
ml-kit-genai-embedding, ml-kit-genai-prompt-api, mlkit-agent-api.

## Decision procedure

1. Write the use case as input, output, latency budget, privacy class of the
   data, offline need and target devices (from `minSdk` and the user base).
2. Task-specific GenAI need (summarize, proofread, rewrite, describe an
   image) on supported devices: use the matching ML Kit GenAI API. It runs on
   the system model, so no model ships in the APK.
3. Open-ended prompting with the system model: use the ML Kit GenAI Prompt
   API. Keep prompts as templates in code, insert user data as data, and set
   output limits.
4. Semantic search or similarity: use ML Kit GenAI embeddings where
   available; otherwise an embedding model on LiteRT. Store vectors locally
   (for example in Room) with the model version next to them.
5. Multi-step or tool-calling flows: use the ML Kit agent-style APIs where
   available, expose only narrow, validated tools, and require user
   confirmation for any action with side effects.
6. Your own non-language model (classification, detection, custom vision or
   audio): use the LiteRT runtime (`Interpreter` or `CompiledModel`) with a
   `.tflite` model, choosing CPU, GPU or NPU delegates after measuring.
7. Your own language model, or one the system model cannot serve: use
   LiteRT-LM with a model you are licensed to ship, and plan its size,
   download and memory.
8. If none fits the device fleet, keep a non-ML fallback or a server path,
   and decide it explicitly; never fail silently.

## Integration procedure

1. Eligibility: check feature status at runtime (the ML Kit GenAI clients
   expose a status check such as available, downloadable, downloading or
   unavailable) and branch on it. Check minimum API level and supported
   devices in the current documentation.
2. Model download: trigger it only when needed, on unmetered network when
   large, show progress, and handle failure and cancellation. Ship custom
   models through Play Feature Delivery or Play for On-device AI where it
   fits, not inside the base APK when large.
3. Run inference off the main thread with coroutines; release clients and
   interpreters in `onCleared` or `close()`.
4. Privacy: keep data on device, do not log prompts, outputs or embeddings,
   and state in the privacy disclosure what is processed.
5. Safety: treat model output as untrusted; validate and escape it before
   display or use, and never execute it.
6. Measure latency, memory and battery with `python3 -I -B <toolkit>/scripts/aat.py perf-record` on target
   devices.

## Checklist

- [ ] The use case is written with privacy class and latency budget.
- [ ] The runtime choice cites the step above that selected it.
- [ ] Availability is checked at runtime with a fallback path.
- [ ] Model download handles progress, failure and metered networks.
- [ ] Inference runs off the main thread and resources are closed.
- [ ] Prompts, outputs and embeddings are not logged.
- [ ] Output is validated before display or action.
- [ ] Model and API versions checked against current release notes.

## Verification

Record the exit code of each command:

- `./gradlew :<module>:testDebugUnitTest` proves the decision and fallback
  logic behind a fake inference interface.
- `./gradlew :<module>:connectedDebugAndroidTest` proves the real call on an
  eligible device; record its model and OS version.
- `python3 -I -B <toolkit>/scripts/aat.py perf-record --root . --input <samples.json> --label baseline --out baseline.json`
  records latency and memory samples with device metadata.

Emulators often lack the system model; an emulator run proves the fallback
only. Report eligible-device runs separately.

## Stop conditions

- Stop and ask when the data is sensitive and the privacy disclosure does
  not cover it.
- Never send on-device data to a server as a silent fallback.
- Never ship a model without a license that allows it.
- Never invent API names; confirm them in the current documentation.

## Report

1. Use case, constraints and device fleet.
2. Runtime decision with the reason and rejected options.
3. Eligibility, download, privacy and fallback design.
4. Commands run with exit codes and devices.
5. Not run and open questions.
