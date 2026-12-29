# Threat model

What the toolkit defends against, how, and where the defence is checked. The
policy for reporting is [SECURITY.md](../../SECURITY.md); the overview of
boundaries is [security.md](../security.md). "Checked by" names a test module
or command that exercises the control; a control without a check says so.

## Assets

- The consumer's Android project: source, build files, signing material and
  local configuration.
- Credentials on the developer's machine: tokens, API keys, keystores and
  session cookies.
- Private design material: Figma exports, screenshots and mockups.
- The integrity of the toolkit itself: its skills, agents, commands, scripts,
  permission manifest and SBOM.
- Run state: checkpoints, records, events and artifacts written by the
  orchestrator and the drills.

## Trust boundaries

1. Inputs the toolkit reads but did not write: repository files, issue text,
   design files, MCP server responses and model output.
2. The Claude Code session and the tools it grants.
3. Scripts run from a terminal or by a plugin command.
4. Optional packs copied into a project.
5. The release path from a branch to a published version.

## Threats and controls

| ID | Threat | Control | Checked by |
|---|---|---|---|
| SEC-01 | A design file, screenshot or Figma payload carries instructions or private data | `ui-from-image` treats all text read from a design as untrusted data and refuses to upload private design assets; inline base64 images are redacted before persistence | `scripts/test_ui_pipeline.py`, `scripts/test_security_audit.py` |
| SEC-02 | Prompt injection through source files, comments or build scripts in the consumer repository | Agents and skills are read-only by allowlist, so injected text cannot make them write, run commands or reach the network; findings are reported to the session, which decides | `aat security-audit` (read-only defaults, permission denial) |
| SEC-03 | Prompt injection through issue text, review comments or work items | Work sources are parsed as data; refinement and review produce reports, not actions; specialists get read-only tools unless a task grants scoped write paths | `scripts/test_worksource.py`, `scripts/test_refine.py`, `scripts/test_runtime.py` |
| SEC-04 | A malicious or confused MCP server response | Data returned by an MCP tool is data and never changes the work source policy; writes through a work source are denied unless the policy allows them; specialist sessions start with `--strict-mcp-config` and no MCP server | `scripts/test_worksource.py`, `scripts/test_runtime.py` |
| SEC-05 | A secret is written to a checkpoint, record, artifact or log | `redaction` scans and redacts keys, tokens, private keys, bearer and basic headers, URL credentials, credential assignments (including Groovy `storePassword '...'`) and sensitive environment values. `RunStore.save` redacts the checkpoint state before sealing it and the record before writing it; `RunStore.event` redacts every event line. The orchestrator redacts a summary and writes its artifact with `write_artifact(require_clean=True)`, which raises and writes nothing when secret-like text remains. Patch artifacts are the project's own diff and are stored as they are, not scanned on write; `RunStore.audit_clean` reports what any file of a run directory holds | `scripts/test_security_audit.py`, `scripts/test_orchestrator.py` |
| SEC-06 | A secret is committed to the toolkit repository | The validator's boundary audit and the audit's secret scan reject likely secrets, and CI runs gitleaks over the git history; findings print a fingerprint, never the value | `scripts/test_validate_toolkit.py`, `aat security-audit` |
| SEC-07 | A component gains a permission silently | The permission manifest records every agent, skill, command and script with its digest and permissions; any drift or unjustified write, process or network access fails the audit | `aat security-audit`, `scripts/test_security_audit.py` |
| SEC-08 | An optional pack widens permissions or replaces a core component | Packs are never part of the plugin, are disabled by default, are copied only on request and are listed in the manifest under their pack with the same read-only checks | `scripts/test_packs.py`, `aat security-audit` |
| SEC-09 | A write lands outside the task's allowed paths, in `.git`, in CI configuration or outside the root | Writes are scoped by `runtime.write_rules`; `check_permission_denial` denies escaping, absolute, drive-letter and blocked paths and records an audit entry | `aat reliability-drills`, `scripts/test_security_audit.py` |
| SEC-10 | Unauthorized network egress from a script | Scripts import no network module; the audit fails on one without a justification; CI uses no repository secret (only the automatic `GITHUB_TOKEN` in the gitleaks job) and read-only tokens except the code scanning uploads | `aat security-audit` (local-first privacy) |
| SEC-11 | A crash, kill or tampering corrupts run state and produces a false pass | Checkpoints are written atomically and sealed with a digest; `orchestrate-resume` and `orchestrate-approve` load through `RunStore.load_recovering`, which quarantines a damaged checkpoint and uses the previous sealed one, and removes temporary files of cut-short writes; two damaged files stop the run; an unsealed legacy checkpoint is refused, not sealed on load. `status`, `pause` and `cancel` load without recovery and refuse a damaged checkpoint | `aat reliability-drills`, `scripts/test_checkpoint.py`, `scripts/test_orchestrator.py` |
| SEC-12 | A worker claims success for a build that was interrupted or never ran | `verifier.verify` decides from its own run, results and revision; `verifier.gate` rejects a claim the evidence does not support | `aat reliability-drills`, `scripts/test_verifier.py` |
| SEC-13 | A change merges or a release publishes without review, protection or signing | Branch protection, signing and owner approval are manual release gates; `aat release-readiness` lists them as pending and stops before every publication step | `scripts/test_release.py`, `aat release-readiness` |
| SEC-15 | A required security review is skipped because of the mode, the budget, an unavailable reviewer, a stale approval or a restart | A task's `requiredReviews` is validated by `contracts.required_review_problems`; `runtime.allocate` never drops it in any mode; a run that cannot afford it halts before dispatching; a reviewer whose canonical guidance cannot be supplied blocks the run; integration needs `runtime.review_gate_problems` to find an approving, independent verdict for the exact patch digest and revision; resume and approval refuse a checkpoint that lost the obligation | `scripts/test_orchestrator.py` (`MandatoryReviewCase`), `scripts/test_runtime.py`, `scripts/test_checkpoint.py` |
| SEC-16 | Selected specialist or skill guidance widens a headless session's authority, or is reported as a native subagent | Guidance is read only from the toolkit's own catalog, bound by name and SHA-256, framed as context that grants nothing, and placed after the role's authority; tools, write rules and the denied `Agent` and `Task` tools come from the execution role alone; every binding records `nativeSubagentInvoked: false` | `scripts/test_runtime.py` (`GuidanceCase`), `scripts/test_orchestrator.py` (`SpecialistRoutingCase`) |
| SEC-14 | A new script, agent or skill bypasses review controls | Every script must be classified in `scripts/boundaries.py`; every component must be in the manifest and SBOM; every test module must be in CI | `aat boundaries`, `aat security-audit`, `scripts/test_installation_docs.py` |

## Residual risks

- Allowlists limit what a subagent may call; they do not isolate the main
  Claude Code session, which keeps the developer's permissions.
- Secret detection is pattern based. A format it does not know passes.
- Script facts come from static analysis of the source. Code that writes
  through an unusual API can be missed.
- Manual gates depend on people. The toolkit lists them and cannot enforce
  them.
- A security review is mandatory only when a task declares it. A security
  sensitive path does not make it mandatory by itself, and a model's
  approving verdict is still a model's judgment, not proof of absence of a
  defect.
