# Continuous integration

`.github/workflows/ci.yml` runs the same commands as this page. Run them
locally before opening a pull request. Change this page and the workflow
together.

## Commands

Run from the repository root, with Python 3.11 and with Python 3.13:

```
ruff check --no-cache .
python -c "from scripts.test_validate_toolkit import HAS_GIT; raise SystemExit(not HAS_GIT)"
python -m unittest scripts.test_validate_toolkit scripts.test_check_claude_code scripts.test_aat scripts.test_schemas scripts.test_installation_docs scripts.test_live_smoke scripts.test_discovery_workspace scripts.test_discovery_modules scripts.test_discovery_environment scripts.test_discovery_build scripts.test_discovery_sources scripts.test_discovery_test_sources scripts.test_discovery_indicators scripts.test_inspect_project scripts.test_contracts scripts.test_runstore scripts.test_verifier scripts.test_refine scripts.test_worker scripts.test_scheduler scripts.test_worksource scripts.test_review scripts.test_designcheck scripts.test_background scripts.test_devicematrix scripts.test_maintenance scripts.test_release scripts.test_evaluation scripts.test_boundaries scripts.test_devicerunner scripts.test_aat_workflow scripts.test_inventory scripts.test_registry scripts.test_discovery_commands scripts.test_runtime scripts.test_checkpoint scripts.test_orchestrator scripts.test_ui_pipeline scripts.test_packs scripts.test_perfcompare scripts.test_orchestration_patterns scripts.test_specialist_workflows scripts.test_security_audit scripts.test_reliability scripts.test_clarification scripts.test_recorder scripts.test_exporter scripts.test_vibe scripts.test_vibe_acceptance scripts.test_reference_docs
python scripts/validate_toolkit.py
python scripts/validate_toolkit.py --format json
python scripts/aat.py security-audit --root . --format text
```

Use `py` in place of `python` on Windows if that is how Python is installed.
Each command must exit 0.

- The **suite** is the third command. It uses the standard library only and
  needs no credentials. Invalid input lives in its fixtures and in
  `schemas/examples/invalid/`, so it cannot fail the stand-alone validator.
- The **git check** is the second command. Without a git that accepts the
  validator's read options (2.45 or newer), the git-backed tests skip instead
  of running, so CI fails first.
- The **security audit** is the last command. It checks that
  `catalog/permission-manifest.v1.json` and `catalog/sbom.cdx.json` match the
  repository, that no file holds secret-like text, that no script reaches the
  network, that agents, skills and commands stay read-only and that the
  security policy pages exist. It writes nothing. After changing an agent,
  skill, command or script, run it with `--write-manifests` and commit the two
  catalog files. See [cli.md](cli.md#security-audit).
- **Ruff** is version 0.17.6. Install it outside this repository, for example
  in a virtual environment: `pip install ruff==0.17.6`. `ruff.toml` refuses any
  other version. It is not a dependency of the toolkit and `scripts/*.py` never
  import it. Only `ruff check` runs; `ruff format` is not used. `--no-cache`
  keeps Ruff from writing to the checkout.

## Workflow

- Runs on `ubuntu-latest`, once for Python 3.11 and once for 3.13, with a
  20-minute limit per job.
- Runs on pull requests to `beta`, `develop` and `main`, and on pushes to
  `beta`, `develop` and `main`.
- Has `contents: read` permission and uses no repository secrets, including on
  pull requests from forks. Checkout does not keep its token.
- Pins each action to a full commit SHA:

| Action | Tag | Commit |
|---|---|---|
| `actions/checkout` | v7.0.1 | `3d3c42e5aac5ba805825da76410c181273ba90b1` |
| `actions/setup-python` | v7.1.0 | `6d4fd22b20465ccc0f7354476588e8df7c9ca0e0` |
| `astral-sh/ruff-action` | v4.1.0 | `278981a28ce3188b1e39527901f38254bf3aac89` |

A failed step fails the check on the pull request. Making the check required
on `beta` is a GitHub repository setting; the workflow file cannot enforce it.

## Device runner workflow

`.github/workflows/device-runner.yml` is a separate workflow that runs
`scripts/devicerunner.py` with a connected test on an Android emulator. It
runs on demand and on pull requests to `beta` that change the runner, its
tests or the workflow. See [device-runner.md](device-runner.md). Its unit tests,
`scripts.test_devicerunner`, are part of the suite above.

## Not part of this CI

- `claude plugin validate` and the plugin lifecycle run recorded in
  [verification/installation-lifecycle.md](verification/installation-lifecycle.md)
  are maintainer commands. They need the Claude Code CLI.
- Live Claude Code sessions, `aat doctor` against a real `claude`, Gradle and
  Android emulator runs.
- Live runs of `scripts/live_smoke.py`. Its deterministic tests,
  `scripts.test_live_smoke`, use a stub `claude`; they are part of the local
  suite command and not yet of the CI test step. The runner itself
  starts no `claude` process without `--live`, and refuses to run when the
  `CI` environment variable is set. Live runs are maintainer runs and need no
  credential or secret in CI.

A passing run shows that the assets are structurally valid. It is not evidence
that they were exercised in Claude or verified in Android.
