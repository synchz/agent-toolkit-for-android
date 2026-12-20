# Module boundaries

Which scripts may import which, enforced by
[scripts/boundaries.py](../../scripts/boundaries.py) and its tests in
[scripts/test_boundaries.py](../../scripts/test_boundaries.py). This page is
about scripts under `scripts/`. The overall layout is in
[../architecture.md](../architecture.md).

## Dependency direction

Dependencies point inward:

```
wiring  ->  android  ->  workflow
toolkit (independent)
```

| Layer | Responsibility | May import |
|---|---|---|
| workflow | Take plain data, return decisions: run records and state, scheduling, task packets, intake and refinement, work sources, review bundles, evaluation, the isolated worker, the T09 performance comparison (`perfcompare`), the orchestration patterns (`orchestration_patterns`) | the standard library and other workflow modules |
| android | Translate Android facts into evidence and checks: project discovery, the Gradle verifier, device matrix, design checks, background and sync scenarios, release, maintenance, the W08, W09, W10 and W14 planners (`specialist_workflows`) | the standard library, workflow modules, toolkit modules and other android modules |
| wiring | Pick concrete implementations and expose commands: `aat.py`, `live_smoke.py` | any script in this repository (and the standard library) |
| toolkit | The structural validator, the Claude Code version check and output guard, the boundary check, the capability inventory check, the registry, the optional pack manifests and isolation rules (`packs`) | the standard library and other toolkit modules |

Nothing imports a third party package. Modules outside the wiring may not import
dynamically (`importlib`, `__import__`), because that would hide a dependency
from the check. The wiring loads its siblings by name on purpose.

Every script that is not a test must be classified in `boundaries.py`. A new
file that is not listed fails the test. Names that are classified but not yet in
the tree are skipped, so a module is checked from the moment it is added.

## What the test proves

- The scripts in the tree respect the layers (a test on the real directory).
- A workflow module that imports an Android module, the wiring, a toolkit script
  or a provider SDK fails (negative fixtures).
- An unclassified file, a dynamic import and an unparsable file fail.
- The command line still loads the Android project inspector by name, so the
  real Android path is not cut off by a refactor.

It does not prove that the verifier is invoked by the Gradle path of a real app.
That needs the Android consumer; see the readiness report in
[../verification/android-readiness.md](../verification/android-readiness.md).

## Android-owned resources

Variant names, SDK paths, Gradle task selection, raw build output and device
results belong to the android layer and to the consumer project. Workflow
modules see only a check id, a verdict, a revision, a duration and an artifact
reference.

## Possible future extraction units

Recorded for a later, separate project. Nothing is extracted now.

| Unit | Files | Tests |
|---|---|---|
| Run records and state | contracts, runstore, intake, scheduler, packets | their `test_*` modules |
| Work source bindings | worksource, mcpclient | `test_worksource` |
| Review bundle | review | `test_review` |
| Evaluation | evaluation | `test_evaluation` |

Moving a unit would keep the old import paths through thin wrappers and rerun
the same Android acceptance suite before the wrappers are removed.
