"""Tests of the runtime adapter contract, the stub and Claude Code runtimes,
operating modes, budgets, specialist allocation and redaction.

No model is called: the Claude Code runtime gets a fake process runner that
returns recorded output shapes.
"""

import json
import os
import sys
import tempfile
import types
import unittest
from pathlib import Path
from unittest import mock

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import runtime as rt  # noqa: E402

SHA = "a" * 40
# Fake secrets, assembled so that no key-shaped literal sits in the source.
FAKE_ANTHROPIC = "sk-" + "ant-" + "api03-" + "abcdefghijklmnop"
FAKE_AWS = "AK" + "IA" + "ABCDEFGHIJKLMNOP"
FAKE_GITHUB = "gh" + "p_" + "x" * 30


def request(role="implementer", **changes):
    base = dict(run_id="ORC-000000000001", task_id="T1", role=role, attempt=1,
                lease_token=3, base_revision=SHA, packet={"task": {"id": "T1"}},
                cwd=changes.pop("cwd", "."), allowed_paths=["app/src/main/"],
                timeout_seconds=60, budget_usd=0.5)
    base.update(changes)
    return rt.make_request(**base)


def result_json(**changes):
    data = {"type": "result", "subtype": "success", "is_error": False, "num_turns": 3,
            "result": 'Done.\n{"status": "completed", "summary": "Added greet.", '
                      '"filesChanged": ["app/src/main/A.kt"], "testsClaimed": 0}',
            "total_cost_usd": 0.0123,
            "usage": {"input_tokens": 100, "output_tokens": 50,
                      "cache_read_input_tokens": 10, "cache_creation_input_tokens": 5},
            "permission_denials": []}
    data.update(changes)
    return json.dumps(data).encode()


class ModeCase(unittest.TestCase):
    def test_the_four_modes_differ_in_roster_concurrency_retries_and_ceilings(self):
        self.assertEqual(set(rt.MODES), {"quick", "standard", "thorough", "enterprise"})
        order = ["quick", "standard", "thorough", "enterprise"]
        for key in ("concurrency",):
            values = [rt.MODES[m][key] for m in order]
            self.assertEqual(values, sorted(values))
            self.assertEqual(len(set(values)), 4)
        for key in rt.BUDGET_KEYS:
            values = [rt.MODES[m]["budget"][key] for m in order]
            self.assertEqual(values, sorted(values))
            self.assertEqual(len(set(values)), 4, key)
        self.assertEqual(rt.MODES["quick"]["roster"], ("implementer",))
        self.assertIn("security-reviewer", rt.MODES["enterprise"]["roster"])
        self.assertLess(rt.MODES["quick"]["maxAttempts"], rt.MODES["thorough"]["maxAttempts"])

    def test_overrides_apply_and_bad_values_are_refused(self):
        settings = rt.mode_settings("standard", {"maxCalls": 3, "concurrency": 1,
                                                 "maxCostUsd": None})
        self.assertEqual(settings["budget"]["maxCalls"], 3)
        self.assertEqual(settings["concurrency"], 1)
        self.assertEqual(settings["budget"]["maxCostUsd"], rt.MODES["standard"]["budget"]
                         ["maxCostUsd"])
        self.assertEqual(rt.MODES["standard"]["budget"]["maxCalls"], 20)  # not mutated
        for bad in ({"maxCalls": 0}, {"maxCalls": True}, {"concurrency": 0},
                    {"maxAttempts": 0}, {"unknown": 1}):
            with self.subTest(bad):
                with self.assertRaises(ValueError):
                    rt.mode_settings("standard", bad)
        with self.assertRaises(ValueError):
            rt.mode_settings("turbo")


class AllocationCase(unittest.TestCase):
    TASKS = [{"id": "T1", "allowedPaths": ["app/src/main/java/"]},
             {"id": "T2", "allowedPaths": ["app/src/main/AndroidManifest.xml"]}]

    def test_roster_follows_the_mode(self):
        quick = rt.allocate(rt.mode_settings("quick"), "feature", self.TASKS)
        self.assertEqual(quick["runRoles"], [])
        self.assertEqual(quick["taskRoles"], {"T1": ["implementer"], "T2": ["implementer"]})
        enterprise = rt.allocate(rt.mode_settings("enterprise"), "feature", self.TASKS)
        self.assertEqual(enterprise["runRoles"], ["architect"])
        self.assertEqual(enterprise["taskRoles"]["T1"], ["implementer", "reviewer"])
        self.assertEqual(enterprise["taskRoles"]["T2"],
                         ["implementer", "reviewer", "security-reviewer"])
        self.assertEqual(enterprise["estimatedCalls"], 6)

    def test_reading_workflows_get_one_read_only_role(self):
        for workflow, role in (("explain", "explainer"), ("pr-review", "reviewer")):
            plan = rt.allocate(rt.mode_settings("enterprise"), workflow, self.TASKS)
            self.assertEqual(plan["runRoles"], [])
            self.assertEqual(set(map(tuple, plan["taskRoles"].values())), {(role,)})
            self.assertFalse(rt.ROLES[role]["writes"])

    def test_optional_roles_are_dropped_to_fit_the_call_ceiling_and_disclosed(self):
        settings = rt.mode_settings("enterprise", {"maxCalls": 4})
        plan = rt.allocate(settings, "feature", self.TASKS)
        self.assertLessEqual(plan["estimatedCalls"], 4)
        self.assertEqual([d["role"] for d in plan["dropped"]], ["security-reviewer", "architect"])
        self.assertEqual(plan["taskRoles"]["T1"], ["implementer", "reviewer"])
        tight = rt.allocate(rt.mode_settings("enterprise", {"maxCalls": 1}), "feature",
                            self.TASKS)
        self.assertEqual(tight["taskRoles"], {"T1": ["implementer"], "T2": ["implementer"]})


class MandatoryReviewAllocationCase(unittest.TestCase):
    """DEC-13: a declared security review survives every mode and every budget."""

    TASKS = [{"id": "T1", "allowedPaths": ["app/src/main/java/"],
              "requiredReviews": ["security-reviewer"]},
             {"id": "T2", "allowedPaths": ["app/src/main/AndroidManifest.xml"]}]

    def test_no_mode_removes_the_mandatory_review(self):
        for mode in rt.MODES:
            with self.subTest(mode):
                plan = rt.allocate(rt.mode_settings(mode), "feature", self.TASKS)
                self.assertIn("security-reviewer", plan["taskRoles"]["T1"])
                self.assertEqual(plan["mandatory"], {"T1": ["security-reviewer"]})
                self.assertEqual(plan["mandatoryCalls"], 3)
                self.assertIsNone(plan["insufficient"])

    def test_a_tight_ceiling_drops_optional_roles_only_and_reports_the_shortfall(self):
        plan = rt.allocate(rt.mode_settings("enterprise", {"maxCalls": 1}), "feature",
                           self.TASKS)
        self.assertEqual(plan["taskRoles"], {"T1": ["implementer", "security-reviewer"],
                                             "T2": ["implementer"]})
        self.assertEqual(plan["dropped"][0], {"role": "security-reviewer",
                                              "reason": "estimated calls exceed maxCalls",
                                              "retainedFor": ["T1"]})
        self.assertEqual(plan["insufficient"], "the mandatory reviews need 3 calls with "
                                               "their tasks and maxCalls is 1")

    def test_without_a_declaration_the_allocation_is_unchanged(self):
        plain = [{k: v for k, v in t.items() if k != "requiredReviews"} for t in self.TASKS]
        plan = rt.allocate(rt.mode_settings("quick"), "feature", plain)
        self.assertEqual(set(plan), {"runRoles", "taskRoles", "estimatedCalls", "dropped"})

    def test_reading_workflows_have_no_mandatory_review(self):
        plan = rt.allocate(rt.mode_settings("quick"), "explain", self.TASKS)
        self.assertNotIn("mandatory", plan)
        self.assertEqual(plan["taskRoles"]["T1"], ["explainer"])

    def test_the_gate_needs_a_current_independent_canonical_approval(self):
        digest, head = "d" * 64, "e" * 40
        good = {"verdict": "approve", "patchSha256": digest, "revision": head,
                "independent": True, "specialist": "android-security-reviewer",
                "specialistSha256": "f" * 64}
        required = ["security-reviewer"]
        self.assertEqual(rt.review_gate_problems(required, {"security-reviewer": good},
                                                 digest, head), [])
        cases = {
            "has no verdict": {},
            "did not approve (changes_requested)": dict(good, verdict="changes_requested"),
            "did not approve (failed)": dict(good, verdict="failed"),
            "did not approve (unavailable)": dict(good, verdict="unavailable"),
            "names another patch digest": dict(good, patchSha256="0" * 64),
            "names another revision": dict(good, revision="1" * 40),
            "not an independent read-only session": dict(good, independent=False),
            "canonical android-security-reviewer guidance": dict(good, specialist="x"),
        }
        for text, verdict in cases.items():
            with self.subTest(text):
                verdicts = {"security-reviewer": verdict} if verdict else {}
                found = rt.review_gate_problems(required, verdicts, digest, head)
                self.assertTrue(any(text in p for p in found), found)
        self.assertEqual(rt.review_gate_problems([], {}, digest, head), [])


class GuidanceCase(unittest.TestCase):
    """DEC-10 and DEC-11: guidance adds context, never authority."""

    GUIDANCE = [{"kind": "agent", "name": "data-impl", "sha256": "a" * 64, "text": "Agent."},
                {"kind": "skill", "name": "room", "sha256": "b" * 64, "text": "Skill."}]
    BINDING = {"executionRole": "implementer", "expectedOutput": "implementation-result",
               "nativeSubagentInvoked": False}

    def test_roles_name_supported_output_kinds(self):
        sys.path.insert(0, str(HERE))
        import registry
        for name, role in rt.ROLES.items():
            with self.subTest(name):
                self.assertTrue(set(role["outputKinds"]) <= set(registry.OUTPUT_KINDS))
        self.assertEqual(set(rt.REQUIRED_REVIEWS), {"security-reviewer"})
        self.assertEqual(rt.REQUIRED_REVIEWS["security-reviewer"],
                         rt.ROLES["security-reviewer"]["capability"])

    def test_guidance_does_not_change_tools_rules_or_denied_tools(self):
        for role in rt.ROLES:
            with self.subTest(role):
                plain = request(role)
                bound = request(role, binding=dict(self.BINDING, executionRole=role),
                                guidance=self.GUIDANCE)
                for key in ("tools", "permissionRules", "writes", "allowedPaths"):
                    self.assertEqual(plain[key], bound[key])
                first, second = rt.claude_argv("claude", plain), rt.claude_argv("claude", bound)
                self.assertEqual(first[:first.index("--")], second[:second.index("--")])
                self.assertIn("Agent", second)
                self.assertIn("Task", second)
                self.assertNotIn("Agent", bound["tools"])

    def test_the_prompt_frames_guidance_as_context(self):
        bound = request(binding=self.BINDING, guidance=self.GUIDANCE)
        prompt = rt.build_prompt(bound)
        self.assertIn(rt.GUIDANCE_PREAMBLE, prompt)
        self.assertIn("Expected output kind: implementation-result.", prompt)
        self.assertIn("Specialist guidance: data-impl (sha256 %s)" % ("a" * 64), prompt)
        self.assertIn("Skill context: room (sha256 %s)" % ("b" * 64), prompt)
        self.assertLess(prompt.index("End of the toolkit guidance."),
                        prompt.index("Task packet (JSON):"))
        self.assertNotIn(rt.GUIDANCE_PREAMBLE, rt.build_prompt(request()))
        self.assertEqual(set(bound["guidance"][0]), {"kind", "name", "sha256", "text"})


class BudgetCase(unittest.TestCase):
    def test_each_ceiling_refuses_a_dispatch(self):
        limits = {"maxCalls": 2, "maxSeconds": 10, "maxCostUsd": 1.0, "maxTokens": 100}
        budget = rt.Budget(limits)
        self.assertIsNone(budget.dispatch_refusal(2))
        self.assertEqual(budget.dispatch_refusal(3), "calls")
        budget.charge({"calls": 1, "costUsd": 0.4, "tokens": 20})
        self.assertEqual(budget.dispatch_refusal(2), "calls")
        self.assertIsNone(budget.dispatch_refusal(1))
        budget.add_seconds(10)
        self.assertEqual(budget.dispatch_refusal(1), "seconds")
        budget = rt.Budget(limits, {"costUsd": 1.0})
        self.assertEqual(budget.dispatch_refusal(1), "cost")
        budget = rt.Budget(limits, {"tokens": 100})
        self.assertEqual(budget.dispatch_refusal(1), "tokens")
        self.assertEqual(rt.Budget(limits, {"costUsd": 0.25}).remaining_usd(), 0.75)

    def test_round_trip(self):
        budget = rt.Budget({"maxCalls": 2, "maxSeconds": 10, "maxCostUsd": 1.0,
                            "maxTokens": 100})
        budget.charge({"calls": 1, "costUsd": 0.1, "tokens": 5})
        again = rt.Budget.from_dict(json.loads(json.dumps(budget.to_dict())))
        self.assertEqual(again.to_dict(), budget.to_dict())


class PermissionCase(unittest.TestCase):
    def test_specialists_default_to_read_only_tools(self):
        for role, spec in rt.ROLES.items():
            tools = rt.tools_for(role)
            if spec["writes"]:
                self.assertEqual(tools, ["Read", "Grep", "Glob", "Edit", "Write"])
            else:
                self.assertEqual(tools, ["Read", "Grep", "Glob"], role)
        self.assertEqual([r for r, s in rt.ROLES.items() if s["writes"]], ["implementer"])

    def test_write_rules_cover_only_the_allowed_paths(self):
        self.assertEqual(rt.write_rules(["app/src/main/"]),
                         ["Edit(app/src/main/**)", "Write(app/src/main/**)"])
        self.assertEqual(rt.write_rules(["a/B.kt"]),
                         ["Edit(a/B.kt)", "Edit(a/B.kt/**)", "Write(a/B.kt)", "Write(a/B.kt/**)"])
        self.assertEqual(rt.write_rules(["src/*.kt"]), ["Edit(src/*.kt)", "Write(src/*.kt)"])
        self.assertEqual(request("reviewer")["permissionRules"], [])
        self.assertTrue(rt.path_allowed("./app/src/main/A.kt", ["app/src/main/"]))
        self.assertFalse(rt.path_allowed("app/src/mainx/A.kt", ["app/src/main/"]))
        self.assertFalse(rt.path_allowed("build.gradle.kts", ["app/src/main/"]))

    def test_claude_arguments_for_a_writer(self):
        argv = rt.claude_argv("claude", request())
        self.assertEqual(argv[:2], ["claude", "-p"])
        self.assertEqual(argv[argv.index("--permission-mode") + 1], "dontAsk")
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob,Edit,Write")
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertEqual(allowed, ["Read", "Grep", "Glob", "Edit(app/src/main/**)",
                                   "Write(app/src/main/**)"])
        self.assertNotIn("Edit", allowed)  # never an unscoped write
        denied = argv[argv.index("--disallowedTools") + 1:argv.index("--strict-mcp-config")]
        self.assertIn("Bash", denied)
        self.assertIn("WebFetch", denied)
        for flag in ("--strict-mcp-config", "--restricted", "--no-session-persistence"):
            self.assertIn(flag, argv)
        self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.50")
        self.assertEqual(argv[argv.index("--output-format") + 1], "json")
        self.assertEqual(argv[-2], "--")
        self.assertIn("app/src/main/", argv[-1])
        self.assertIn('"testsClaimed"', argv[-1])

    def test_claude_arguments_for_a_reader(self):
        argv = rt.claude_argv("claude", request("reviewer"))
        self.assertEqual(argv[argv.index("--tools") + 1], "Read,Grep,Glob")
        allowed = argv[argv.index("--allowedTools") + 1:argv.index("--disallowedTools")]
        self.assertEqual(allowed, ["Read", "Grep", "Glob"])
        denied = argv[argv.index("--disallowedTools") + 1:argv.index("--strict-mcp-config")]
        self.assertIn("Edit", denied)
        self.assertIn("Write", denied)
        self.assertIn("read-only tools", argv[-1])

    def test_no_bypass_argument_can_be_built(self):
        for word in rt.FORBIDDEN_ARGUMENTS:
            with self.assertRaises(ValueError):
                rt._assert_no_bypass(["claude", "-p", word])
        bad = request()
        bad["model"] = "bypassPermissions"
        with self.assertRaises(ValueError):
            rt.claude_argv("claude", bad)

    def test_prompt_text_after_the_separator_is_not_a_flag(self):
        for word in rt.FORBIDDEN_ARGUMENTS:
            rt._assert_no_bypass(["claude", "-p", "--", "the diff mentions %s" % word])
        packet = request()
        packet["packet"] = {"note": " ".join(rt.FORBIDDEN_ARGUMENTS)}
        argv = rt.claude_argv("claude", packet)
        self.assertIn(rt.FORBIDDEN_ARGUMENTS[0], argv[-1])

    def test_timeout_falls_back_to_kill_without_killpg(self):
        class Proc:
            pid, returncode, killed = 1, -9, False

            def communicate(self, timeout=None):
                if timeout is not None:
                    raise rt.subprocess.TimeoutExpired("claude", timeout)
                return b"", b""

            def kill(self):
                self.killed = True
        proc = Proc()
        with mock.patch.object(rt.subprocess, "Popen", return_value=proc), \
                mock.patch.object(rt, "os", types.SimpleNamespace()):
            result = rt.run_process(["claude"], ".", {}, 1)
        self.assertTrue(proc.killed)
        self.assertTrue(result[3])


class FakeRunner:
    def __init__(self, stdout=b"", stderr=b"", code=0, timed_out=False, raises=None):
        self.out, self.err, self.code, self.timed_out = stdout, stderr, code, timed_out
        self.raises = raises
        self.calls = []

    def __call__(self, argv, cwd, env, timeout):
        self.calls.append((argv, cwd, env, timeout))
        if self.raises:
            raise self.raises
        return self.code, self.out, self.err, self.timed_out


class ClaudeRuntimeCase(unittest.TestCase):
    def runtime(self, runner, **kwargs):
        return rt.ClaudeCodeRuntime("claude", runner=runner, env={
            "PATH": "/bin", "HOME": "/home/someone", "GIT_DIR": "/elsewhere",
            "CLAUDECODE": "1", "CLAUDE_CODE_SESSION_ID": "x", "ANTHROPIC_API_KEY": "kept"},
            redactor=rt.Redactor([("/home/someone", "~")]), **kwargs)

    def test_a_completed_session(self):
        runner = FakeRunner(result_json())
        response = self.runtime(runner).invoke(request(cwd="/tmp/wt"))
        self.assertEqual(rt.response_problems(response), [])
        self.assertEqual(response["status"], rt.COMPLETED)
        self.assertEqual(response["summary"], "Added greet.")
        self.assertEqual(response["claims"]["testsClaimed"], 0)
        self.assertEqual(response["usage"]["tokens"], 165)
        self.assertEqual(response["usage"]["costUsd"], 0.0123)
        self.assertEqual(response["usage"]["calls"], 1)
        self.assertEqual((response["leaseToken"], response["attempt"]), (3, 1))
        self.assertEqual(len(response["outputSha256"]), 64)
        argv, cwd, env, timeout = runner.calls[0]
        self.assertEqual((cwd, timeout), ("/tmp/wt", 60))
        self.assertNotIn("GIT_DIR", env)
        self.assertNotIn("CLAUDECODE", env)
        self.assertNotIn("CLAUDE_CODE_SESSION_ID", env)
        self.assertEqual(env["ANTHROPIC_API_KEY"], "kept")

    def test_permission_denials_are_reported_not_hidden(self):
        denial = {"tool_name": "Write", "tool_use_id": "x",
                  "tool_input": {"file_path": "/home/someone/p/build.gradle.kts"}}
        response = self.runtime(FakeRunner(result_json(permission_denials=[denial]))).invoke(
            request())
        self.assertEqual(response["status"], rt.PERMISSION_DENIED)
        self.assertEqual(response["permissionDenials"],
                         [{"tool": "Write", "target": "~/p/build.gradle.kts"}])

    def test_failures_map_to_statuses(self):
        cases = [
            (FakeRunner(b"", timed_out=True, code=-9), rt.TIMEOUT),
            (FakeRunner(b"not json", b"boom", code=1), rt.ERROR),
            (FakeRunner(b"", b"Invalid API key", code=1), rt.BLOCKED),
            (FakeRunner(result_json(is_error=True, result="Failed to authenticate"), code=1),
             rt.BLOCKED),
            (FakeRunner(result_json(is_error=True, subtype="error_max_budget_usd",
                                    result=""), code=1), rt.FAILED),
            (FakeRunner(result_json(result='x\n{"status": "failed", "summary": "no"}')),
             rt.FAILED),
            (FakeRunner(raises=FileNotFoundError()), rt.BLOCKED),
        ]
        for runner, status in cases:
            with self.subTest(status=status):
                response = self.runtime(runner).invoke(request())
                self.assertEqual(response["status"], status)
                self.assertEqual(rt.response_problems(response), [])

    def test_reviewer_verdict_and_redaction(self):
        text = ('Looked at /home/someone/p/A.kt with key ' + FAKE_ANTHROPIC + '.\n'
                '{"status": "completed", "verdict": "changes_requested", '
                '"summary": "Fix /home/someone/p/A.kt; mail dev@example.com"}')
        response = self.runtime(FakeRunner(result_json(result=text))).invoke(request("reviewer"))
        self.assertEqual(response["verdict"], rt.CHANGES_REQUESTED)
        self.assertEqual(response["summary"], "Fix ~/p/A.kt; mail [email]")
        free = self.runtime(FakeRunner(result_json(result=text.splitlines()[0]))).invoke(
            request("reviewer"))
        self.assertNotIn("sk-ant", free["summary"])
        self.assertNotIn("verdict", free)

    def test_the_real_process_runner_times_out_and_kills(self):
        with tempfile.TemporaryDirectory() as tmp:
            code, out, _err, timed_out = rt.run_process(
                [sys.executable, "-c", "import time; print('x', flush=True); time.sleep(30)"],
                tmp, dict(os.environ), 1)
            self.assertTrue(timed_out)
            code, out, _err, timed_out = rt.run_process(
                [sys.executable, "-c", "print('ok')"], tmp, dict(os.environ), 30)
            self.assertEqual((code, out.strip(), timed_out), (0, b"ok", False))


class ContractCase(unittest.TestCase):
    def test_stale_responses_are_named(self):
        req = request()
        response = rt.StubRuntime().invoke(dict(req, cwd=tempfile.gettempdir()))
        expected = {k: req[k] for k in ("runId", "taskId", "role", "attempt", "leaseToken",
                                        "baseRevision")}
        self.assertEqual(rt.stale_reasons(response, expected), [])
        for key, value, reason in (("leaseToken", 4, "stale lease token"),
                                   ("attempt", 2, "stale attempt"),
                                   ("baseRevision", "b" * 40, "stale base revision"),
                                   ("taskId", "T2", "stale task")):
            with self.subTest(key):
                self.assertEqual(rt.stale_reasons(response, dict(expected, **{key: value})),
                                 [reason])
        self.assertEqual(rt.stale_reasons(None, expected), ["response is not an object"])
        self.assertIn("leaseToken is missing",
                      rt.stale_reasons(dict(response, leaseToken="3"), expected))

    def test_an_approval_is_bound_to_one_digest(self):
        approval = {"verdict": "approved", "patchSha256": "1" * 64}
        self.assertTrue(rt.approval_valid(approval, "1" * 64))
        self.assertFalse(rt.approval_valid(approval, "2" * 64))
        self.assertFalse(rt.approval_valid(dict(approval, verdict="rejected"), "1" * 64))
        self.assertFalse(rt.approval_valid(None, "1" * 64))


class StubCase(unittest.TestCase):
    def setUp(self):
        self._tmp = tempfile.TemporaryDirectory()
        self.addCleanup(self._tmp.cleanup)
        self.cwd = Path(self._tmp.name)

    def test_writes_inside_the_grant_and_denies_outside(self):
        stub = rt.StubRuntime({"T1": [{"edits": [
            {"path": "app/src/main/A.kt", "content": "x\n"},
            {"path": "build.gradle.kts", "content": "y\n"}]}]})
        response = stub.invoke(request(cwd=self.cwd))
        self.assertEqual(response["status"], rt.PERMISSION_DENIED)
        self.assertEqual(response["permissionDenials"],
                         [{"tool": "Write", "target": "build.gradle.kts"}])
        self.assertTrue((self.cwd / "app/src/main/A.kt").is_file())
        self.assertFalse((self.cwd / "build.gradle.kts").exists())

    def test_a_reader_cannot_write_and_steps_follow_attempts(self):
        stub = rt.StubRuntime({"T1:reviewer": [{"verdict": "changes_requested"}, {}],
                               "T1": {"edits": [{"path": "app/src/main/A.kt",
                                                 "content": "x"}]}})
        first = stub.invoke(request("reviewer", cwd=self.cwd))
        second = stub.invoke(request("reviewer", cwd=self.cwd, attempt=2))
        third = stub.invoke(request("reviewer", cwd=self.cwd, attempt=5))
        self.assertEqual([first["verdict"], second["verdict"], third["verdict"]],
                         ["changes_requested", "approve", "approve"])
        self.assertEqual(stub.calls, [("T1", "reviewer", 1), ("T1", "reviewer", 2),
                                      ("T1", "reviewer", 5)])
        explainer = rt.StubRuntime({"T1": {"edits": [{"path": "app/src/main/A.kt",
                                                      "content": "x"}]}})
        denied = explainer.invoke(request("explainer", cwd=self.cwd))
        self.assertEqual(denied["status"], rt.PERMISSION_DENIED)

    def test_overrides_and_raises(self):
        stub = rt.StubRuntime({"T1": [{"override": {"leaseToken": 99}},
                                      {"raise": "TimeoutError"}, {"raise": "OSError"}]})
        self.assertEqual(stub.invoke(request(cwd=self.cwd))["leaseToken"], 99)
        with self.assertRaises(TimeoutError):
            stub.invoke(request(cwd=self.cwd, attempt=2))
        with self.assertRaises(OSError):
            stub.invoke(request(cwd=self.cwd, attempt=3))


class RedactorCase(unittest.TestCase):
    def test_paths_secrets_and_length(self):
        redactor = rt.Redactor([("/srv/projects/app", "<project>")])
        text = ("see /srv/projects/app/A.kt token=abcdef123456 " + FAKE_GITHUB
                + " " + FAKE_AWS + " Bearer abcdefghijklmnopqrstu")
        out = redactor.text(text)
        self.assertIn("<project>/A.kt", out)
        for secret in ("abcdef123456", "ghp_", "AKIA", "abcdefghijklmnopqrstu"):
            self.assertNotIn(secret, out)
        self.assertTrue(redactor.text("y" * 5000).endswith("[truncated]"))
        self.assertEqual(redactor.text(None), "")



class CampaignGuidanceCase(unittest.TestCase):
    """ORCH-06: the actual specialist and skill text reaches the headless
    session through the argument array of a Claude Code session, for every
    canonical agent, while the authority of the execution role stays the same."""

    def setUp(self):
        sys.path.insert(0, str(HERE))
        import registry
        self.registry = registry
        self.binder = registry.CapabilityBinder.from_root(HERE.parent,
                                                          ("pack-specialist-devices",))

    def role_for(self, output_kind):
        for name in ("implementer", "reviewer", "security-reviewer", "architect", "explainer"):
            if output_kind in rt.ROLES[name]["outputKinds"]:
                return name
        self.fail("no execution role returns %s" % output_kind)

    def test_every_agent_and_a_routed_skill_reach_the_session_verbatim(self):
        wiring = self.binder.wiring
        for agent in wiring.agents:
            with self.subTest(agent=agent):
                skills = wiring.skills_of(agent)[:1]
                role = self.role_for(wiring.output_kind(agent))
                bound = self.binder.bind(agent, skills, rt.ROLES[role]["outputKinds"])
                self.assertEqual(bound["blockers"], [])
                items = [bound["specialist"]] + bound["skills"]
                binding = {"executionRole": role, "nativeSubagentInvoked": False,
                           "expectedOutput": bound["outputKind"]}
                plain = request(role)
                guided = request(role, binding=binding, guidance=items)
                seen = []

                def runner(argv, cwd, env, timeout):
                    seen.append(argv)
                    return 0, result_json(), b"", False

                session = rt.ClaudeCodeRuntime(runner=runner, env={})
                response = session.invoke(guided)
                argv = seen[0]
                prompt = argv[argv.index("--") + 1]
                for item in items:
                    self.assertIn(item["text"], prompt)
                    self.assertIn(item["sha256"], prompt)
                # The flags before the prompt are those of the role without guidance.
                bare = rt.claude_argv("claude", plain)
                self.assertEqual(argv[:argv.index("--")], bare[:bare.index("--")])
                denied = argv[argv.index("--disallowedTools") + 1:
                              argv.index("--strict-mcp-config")]
                self.assertTrue({"Agent", "Task", "Bash"} <= set(denied))
                # Real usage fields are read from the session result.
                self.assertEqual(response["usage"]["tokens"], 165)
                self.assertEqual(response["usage"]["costUsd"], 0.0123)
                self.assertEqual(response["status"], "completed")


if __name__ == "__main__":
    unittest.main()
