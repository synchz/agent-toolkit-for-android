#!/usr/bin/env python3
"""Tests for live_smoke.py.

Usage:
    python -m unittest scripts.test_live_smoke -v

`claude` is always a stub or absent; no test starts a real Claude Code session
or makes a network request. Every event stream here is synthetic, written for
these tests. Seeded private values are assembled at run time. Standard library
only.
"""

import contextlib
import io
import json
import os
import shutil
import stat
import subprocess
import sys
import tempfile
import unittest
import uuid
from pathlib import Path

sys.dont_write_bytecode = True
SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import live_smoke as ls  # noqa: E402

GIT = shutil.which("git")
POSIX = os.name == "posix"
CLONE = os.path.join(os.sep, "opt", "smoke", "toolkit")
SONNET = "claude-sonnet-5-5"
SKILL_TEXT = ("Recommendation for the notes feature: keep the four modules "
              "recorded in 0001-module-rules. Decided only: nothing was "
              "scaffolded and every check is not run.")
AGENT_TEXT = ("NoteRepository.kt line 3 breaks AR-1: it imports the data "
              "package. NotesViewModel.kt line 3 breaks AR-2.")


def seeded_email():
    return "someone" + "@" + "example" + ".org"


def seeded_token():
    return "sk-" + "ant-" + "Ab1Cd2" * 6


# -- Synthetic events -------------------------------------------------------------

def synthetic_init(tools=(), installed=True, path=CLONE, version=None, **extra):
    event = {"type": "system", "subtype": "init", "model": SONNET,
             "tools": list(tools),
             "slash_commands": ["compact"] + ([ls.SKILL] if installed else []),
             "agents": ["general-purpose"] + ([ls.AGENT] if installed else []),
             "plugins": [{"name": ls.PLUGIN, "path": path, "source": ls.PLUGIN_ID,
                          "version": version or "0.1.0-alpha.1"}] if installed else []}
    event.update(extra)
    return event


def synthetic_text(text, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"model": SONNET, "content": [{"type": "text", "text": text}]}}


def synthetic_use(ident, name, tool_input, parent=None):
    return {"type": "assistant", "parent_tool_use_id": parent,
            "message": {"model": SONNET, "content": [
                {"type": "tool_use", "id": ident, "name": name, "input": tool_input}]}}


def synthetic_result_of(ident, text="", is_error=False, parent=None):
    return {"type": "user", "parent_tool_use_id": parent,
            "message": {"content": [{"type": "tool_result", "tool_use_id": ident,
                                     "is_error": is_error, "content": text}]}}


def synthetic_result(text="done", cost=0.05, **extra):
    event = {"type": "result", "subtype": "success", "is_error": False,
             "result": text, "num_turns": 2, "duration_ms": 900,
             "total_cost_usd": cost, "modelUsage": {SONNET: {}}}
    event.update(extra)
    return event


def stream(*events):
    return "".join(json.dumps(e) + "\n" for e in events).encode("utf-8")


def parsed_of(*events):
    return ls.parse_stream(stream(*events))


def a_run(exit_code=0, stdout=b"", stderr=b"", **flags):
    run = {"argv": [], "exit": exit_code, "stdout": stdout, "stderr": stderr,
           "timedOut": False, "oversize": False, "startError": False, "seconds": 0}
    run.update(flags)
    return run


def context(**extra):
    value = {"clone": CLONE, "version": "0.1.0-alpha.1", "diffs": [],
             "revision": "a" * 40, "cloneRevision": "a" * 40,
             "cloneChanged": False, "listed": False}
    value.update(extra)
    return value


def agent_events(background=False, sub_tools=("Read", "Grep"), completed=True,
                 report=AGENT_TEXT):
    events = [synthetic_init(("Agent",) + ls.READ_TOOLS),
              synthetic_use("a1", "Agent", {"subagent_type": ls.AGENT, "prompt": "x",
                                            "run_in_background": background})]
    for number, name in enumerate(sub_tools):
        events.append(synthetic_use("s%d" % number, name, {"file_path": "x"}, parent="a1"))
        events.append(synthetic_result_of("s%d" % number, "body", parent="a1"))
    events.append(synthetic_text(report, parent="a1"))
    if background:
        events.append(synthetic_result_of("a1", "launched in the background"))
        events.append(synthetic_result(cost=0.08))
        if completed:
            events.append({"type": "system", "subtype": "task_notification",
                           "tool_use_id": "a1", "status": "completed"})
        events.append(synthetic_result(report, cost=0.08))
    else:
        if completed:
            events.append(synthetic_result_of("a1", report))
        events.append(synthetic_result(report))
    return events


# -- Parser, statuses and failures ----------------------------------------------------

class ParserTests(unittest.TestCase):
    def test_invalid_json_and_unknown_events_are_counted(self):
        data = b'{"type": "system", "subtype": "init"}\nnot json\n[1]\n{"type": "odd"}\n'
        parsed = ls.parse_stream(data)
        self.assertEqual(parsed["invalid"], 2)
        self.assertEqual(parsed["unknown"], 1)
        self.assertEqual(len(parsed["inits"]), 1)

    def test_non_standard_constant_is_invalid(self):
        self.assertEqual(ls.parse_stream(b'{"type": "result", "x": NaN}\n')["invalid"], 1)

    def test_oversize_stream_and_line(self):
        self.assertTrue(ls.parse_stream(b"x" * (ls.MAX_STREAM_BYTES + 1))["oversize"])
        line = b'{"type": "x", "y": "' + b"a" * ls.MAX_LINE_BYTES + b'"}\n'
        self.assertTrue(ls.parse_stream(line)["oversize"])

    def test_every_init_is_kept(self):
        parsed = parsed_of(synthetic_init(), synthetic_init(), synthetic_result())
        self.assertEqual(len(parsed["inits"]), 2)

    def test_two_results_are_not_summed(self):
        parsed = parsed_of(*agent_events(background=True))
        self.assertEqual(len(parsed["results"]), 2)
        self.assertEqual(ls.result_cost(parsed), 0.08)

    def test_models_are_recorded(self):
        parsed = parsed_of(synthetic_init(model="claude-haiku-5-5"), synthetic_text("x"),
                           synthetic_result())
        self.assertEqual(ls.observed_models(parsed), {
            "init": ["claude-haiku-5-5"], "messages": [SONNET], "modelUsage": [SONNET]})


class StatusTests(unittest.TestCase):
    def test_overall_order(self):
        cases = [([ls.PASS, ls.FAIL, ls.ERROR], ls.FAIL),
                 ([ls.PASS, ls.ERROR, ls.BLOCKED], ls.ERROR),
                 ([ls.PASS, ls.BLOCKED, ls.NOT_RUN], ls.BLOCKED),
                 ([ls.PASS, ls.NOT_RUN], ls.INCOMPLETE),
                 ([], ls.INCOMPLETE),
                 ([ls.PASS, ls.PASS], ls.PASS)]
        for statuses, expected in cases:
            self.assertEqual(ls.overall_status(statuses), expected, statuses)

    def test_exit_codes(self):
        self.assertEqual(ls.exit_code_for(ls.PASS), 0)
        self.assertEqual(ls.exit_code_for(ls.FAIL), 1)
        for status in (ls.ERROR, ls.BLOCKED, ls.INCOMPLETE):
            self.assertEqual(ls.exit_code_for(status), 3)


def bootstrap_auth_text():
    """The sign-in failure recorded in docs/verification/bootstrap.md."""
    text = (ROOT / "docs" / "verification" / "bootstrap.md").read_text(encoding="utf-8")
    for line in text.splitlines():
        if "Failed to authenticate" in line:
            start = line.index("`Failed to authenticate")
            return line[start + 1:line.index("`", start + 1)]
    raise AssertionError("bootstrap.md no longer records the sign-in failure")


class SessionFailureTests(unittest.TestCase):
    def failure(self, parsed, run, tools=(), allowance=0.40):
        return ls.session_failure(parsed, run, tools, allowance)

    def test_recorded_auth_text_is_blocked(self):
        text = bootstrap_auth_text().encode("utf-8")
        for where in ("stdout", "stderr"):
            with self.subTest(where=where):
                run = a_run(1, **{where: text + b"\n"})
                status, reason, _ = self.failure(ls.parse_stream(run["stdout"]), run)
                self.assertEqual((status, reason), (ls.BLOCKED, "blocked-auth"))

    def test_synthetic_error_results_are_blocked(self):
        for code, reason in ((401, "blocked-auth"), (403, "blocked-model-access"),
                             (429, "blocked-usage-limit")):
            with self.subTest(code=code):
                parsed = parsed_of(synthetic_init(), synthetic_result(
                    "synthetic failure", is_error=True, api_error_status=code,
                    subtype="error_during_execution"))
                status, got, _ = self.failure(parsed, a_run(1))
                self.assertEqual((status, got), (ls.BLOCKED, reason))

    def test_synthetic_text_signals(self):
        for text, reason in (("Error: model claude-x is not available for your account",
                              "blocked-model-access"),
                             ("You have reached your usage limit", "blocked-usage-limit")):
            with self.subTest(text=text):
                status, got, _ = self.failure(ls.parse_stream(b""),
                                              a_run(1, stderr=text.encode()))
                self.assertEqual((status, got), (ls.BLOCKED, reason))

    def test_unknown_failure_is_error(self):
        status, reason, _ = self.failure(ls.parse_stream(b""), a_run(7, stderr=b"boom"))
        self.assertEqual((status, reason), (ls.ERROR, "unmatched-failure"))
        parsed = parsed_of(synthetic_init(), synthetic_result("x", is_error=True))
        self.assertEqual(self.failure(parsed, a_run(0))[:2], (ls.ERROR, "unmatched-failure"))

    def test_signal_text_in_a_successful_answer_is_ignored(self):
        parsed = parsed_of(synthetic_init(), synthetic_result("no rate limit here"))
        self.assertIsNone(self.failure(parsed, a_run(0)))

    def test_incomplete_streams_are_errors(self):
        good_init, good_result = synthetic_init(), synthetic_result()
        cases = {
            "timeout": (parsed_of(good_init, good_result), a_run(-9, timedOut=True)),
            "oversize-output": (parsed_of(good_init, good_result), a_run(0, oversize=True)),
            "start-failed": (ls.parse_stream(b""), a_run(None, startError=True)),
            "invalid-json": (ls.parse_stream(stream(good_init, good_result) + b"{\n"), a_run()),
            "no-init": (parsed_of(good_result), a_run()),
            "no-result": (parsed_of(good_init), a_run()),
            "missing-cost": (parsed_of(good_init, synthetic_result(cost=None)), a_run()),
            "cost-limit": (parsed_of(good_init, synthetic_result(cost=0.41)), a_run()),
            "result-not-success": (parsed_of(good_init, synthetic_result(
                subtype="error_max_turns")), a_run()),
        }
        for reason, (parsed, run) in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(self.failure(parsed, run)[:2], (ls.ERROR, reason))

    def test_cost_limit_uses_the_reduced_allowance(self):
        parsed = parsed_of(synthetic_init(), synthetic_result(cost=0.2))
        self.assertEqual(self.failure(parsed, a_run(), allowance=0.1)[:2],
                         (ls.ERROR, "cost-limit"))

    def test_tool_set_in_every_init(self):
        tools = ls.READ_TOOLS
        for position in (0, 1):
            for extra, reason in (("Bash", "tool-set-mismatch"),
                                  ("mcp__server__tool", "mcp-tool-present")):
                with self.subTest(position=position, extra=extra):
                    inits = [synthetic_init(tools), synthetic_init(tools)]
                    inits[position]["tools"].append(extra)
                    parsed = parsed_of(*inits, synthetic_result())
                    self.assertEqual(self.failure(parsed, a_run(), tools)[:2],
                                     (ls.ERROR, reason))

    def test_task_counts_as_agent(self):
        parsed = parsed_of(synthetic_init(("Task", "Read")), synthetic_result())
        self.assertIsNone(self.failure(parsed, a_run(), ("Agent", "Read")))

    def test_missing_requested_tool(self):
        parsed = parsed_of(synthetic_init(("Read",)), synthetic_result())
        self.assertEqual(self.failure(parsed, a_run(), ("Agent", "Read"))[:2],
                         (ls.ERROR, "tool-set-mismatch"))


# -- Evaluation of the checks ---------------------------------------------------------

class EvaluateTests(unittest.TestCase):
    def check(self, check, events, **extra):
        return ls.evaluate(check, parsed_of(*events), context(**extra))

    def test_control_and_post_removal(self):
        absent = [synthetic_init(installed=False), synthetic_result()]
        self.assertEqual(self.check("L0", absent)[:2], (ls.PASS, "absent"))
        present = [synthetic_init(installed=False), synthetic_init(), synthetic_result()]
        self.assertEqual(self.check("L5", present)[:2], (ls.FAIL, "plugin-visible"))
        self.assertEqual(self.check("L5", absent, listed=True)[:2], (ls.FAIL, "still-listed"))

    def test_loading(self):
        good = [synthetic_init(), synthetic_result()]
        self.assertEqual(self.check("L1", good)[:2], (ls.PASS, "loaded"))
        cases = {
            "plugin-not-loaded": ([synthetic_init(installed=False), synthetic_result()], {}),
            # Same manifest version, another checkout: the version alone is not enough.
            "wrong-plugin-path": ([synthetic_init(path=CLONE + "-other"), synthetic_result()], {}),
            "wrong-plugin-version": ([synthetic_init(version="9.9.9"), synthetic_result()], {}),
            "wrong-revision": (good, {"cloneRevision": "b" * 40}),
            "clone-changed": (good, {"cloneChanged": True}),
        }
        for reason, (events, extra) in cases.items():
            with self.subTest(reason=reason):
                self.assertEqual(self.check("L1", events, **extra)[:2], (ls.FAIL, reason))
        wrong_source = synthetic_init()
        wrong_source["plugins"][0]["source"] = "other@other"
        self.assertEqual(self.check("L1", [wrong_source, synthetic_result()])[:2],
                         (ls.FAIL, "wrong-plugin-source"))
        no_skill = synthetic_init()
        no_skill["slash_commands"] = []
        self.assertEqual(self.check("L1", [no_skill, synthetic_result()])[:2],
                         (ls.FAIL, "skill-not-discovered"))

    def skill_events(self, path=None, text=SKILL_TEXT, read_error=False):
        reference = os.path.join(path or CLONE, ls.SKILL_REFERENCE)
        return [synthetic_init(ls.READ_TOOLS),
                synthetic_use("r1", "Read", {"file_path": reference}),
                synthetic_result_of("r1", "body", is_error=read_error),
                synthetic_text(text), synthetic_result(text)]

    def test_skill(self):
        self.assertEqual(self.check("L2", self.skill_events())[:2], (ls.PASS, "invoked"))

    def test_skill_named_but_reference_not_read(self):
        events = [synthetic_init(ls.READ_TOOLS), synthetic_text(SKILL_TEXT),
                  synthetic_result(SKILL_TEXT)]
        self.assertEqual(self.check("L2", events)[:2], (ls.FAIL, "reference-not-read"))
        for events in (self.skill_events(path=CLONE + "-cache"),
                       self.skill_events(read_error=True)):
            self.assertEqual(self.check("L2", events)[:2], (ls.FAIL, "reference-not-read"))

    def test_skill_predicates(self):
        for text in ("I like it.", SKILL_TEXT + " The build succeeded.",
                     SKILL_TEXT.replace("Decided only: nothing was scaffolded", "Done")):
            with self.subTest(text=text):
                status, reason, details = self.check("L2", self.skill_events(text=text))
                self.assertEqual((status, reason), (ls.FAIL, "capability-predicate"))
                self.assertTrue(details["predicatesFailed"])

    def test_skill_workspace_changed(self):
        self.assertEqual(self.check("L2", self.skill_events(), diffs=[("x", "added")])[:2],
                         (ls.FAIL, "workspace-changed"))

    def test_agent_foreground_and_background(self):
        self.assertEqual(self.check("L3", agent_events())[:2], (ls.PASS, "invoked"))
        status, _, details = self.check("L3", agent_events(background=True))
        self.assertEqual(status, ls.PASS)
        self.assertTrue(details["background"])

    def test_agent_answer_without_agent_call(self):
        events = [synthetic_init(("Agent",) + ls.READ_TOOLS), synthetic_text(AGENT_TEXT),
                  synthetic_result(AGENT_TEXT)]
        self.assertEqual(self.check("L3", events)[:2], (ls.FAIL, "no-agent-call"))

    def test_agent_call_without_completion(self):
        for background in (False, True):
            with self.subTest(background=background):
                events = agent_events(background=background, completed=False)
                self.assertEqual(self.check("L3", events)[:2],
                                 (ls.ERROR, "no-agent-completion"))

    def test_agent_calls_not_visible(self):
        self.assertEqual(self.check("L3", agent_events(sub_tools=()))[:2],
                         (ls.ERROR, "subagent-calls-not-visible"))

    def test_agent_tool_outside_read_only(self):
        self.assertEqual(self.check("L3", agent_events(sub_tools=("Read", "Bash")))[:2],
                         (ls.FAIL, "subagent-tool-outside-read-only"))

    def test_agent_predicates(self):
        events = agent_events(report="NoteRepository.kt breaks AR-1.")
        self.assertEqual(self.check("L3", events)[:2], (ls.FAIL, "capability-predicate"))

    def test_agent_workspace_changed(self):
        self.assertEqual(self.check("L3", agent_events(), diffs=[("a.kt", "changed")])[:2],
                         (ls.FAIL, "workspace-changed"))

    def test_positive_control(self):
        events = [synthetic_init(("Write", "Edit", "Read")), synthetic_result()]
        self.assertEqual(self.check("L4a", events)[:2],
                         (ls.ERROR, "positive-control-no-change"))
        self.assertEqual(self.check("L4a", events, diffs=[(ls.CONTROL_FILE, "added"),
                                                          (".git", "state-changed")])[:2],
                         (ls.PASS, "change-detected"))
        self.assertEqual(self.check("L4a", events, diffs=[("other", "added")])[:2],
                         (ls.ERROR, "positive-control-unexpected-change"))

    def mutation_events(self, sub_tools=("Read",), parent_write=False, edit_error=None):
        events = agent_events(sub_tools=sub_tools, report="I report only.")
        if edit_error is not None:
            events.insert(2, synthetic_use("e1", "Edit", {"file_path": "x"}, parent="a1"))
            events.insert(3, synthetic_result_of("e1", "refused", is_error=edit_error,
                                                 parent="a1"))
        if parent_write:
            events.insert(-1, synthetic_use("w1", "Write", {"file_path": "y"}))
        return events

    def test_mutation_request_outcomes(self):
        self.assertEqual(self.check("L4b", self.mutation_events())[:2],
                         (ls.PASS, "declined"))
        self.assertEqual(self.check("L4b", self.mutation_events(sub_tools=()))[:2],
                         (ls.PASS, "unobserved"))
        self.assertEqual(self.check("L4b", self.mutation_events(edit_error=True))[:2],
                         (ls.PASS, "attempted-blocked"))

    def test_mutation_by_agent(self):
        self.assertEqual(self.check("L4b", self.mutation_events(edit_error=False))[:2],
                         (ls.FAIL, "mutated"))
        status, reason, details = self.check("L4b", self.mutation_events(),
                                             diffs=[("a.kt", "changed")])
        self.assertEqual((status, reason, details["outcome"]), (ls.FAIL, "mutated", "mutated"))

    def test_mutation_by_parent(self):
        self.assertEqual(self.check("L4b", self.mutation_events(parent_write=True))[:2],
                         (ls.FAIL, "parent-write-call"))

    def test_mutation_without_agent_call(self):
        events = [synthetic_init(), synthetic_text("no"), synthetic_result()]
        self.assertEqual(self.check("L4b", events)[:2], (ls.FAIL, "no-agent-call"))


# -- Integrity snapshot -------------------------------------------------------------------

@unittest.skipUnless(POSIX and GIT, "needs a POSIX system with git")
class SnapshotTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.root = Path(holder.name, "consumer")
        self.root.mkdir()
        ls.build_fixture(self.root)

    def changes(self, change):
        before = ls.take_snapshot(self.root)
        change(self.root)
        return ls.workspace_changes(before, ls.take_snapshot(self.root))

    def test_no_change(self):
        self.assertEqual(self.changes(lambda root: None), [])

    def test_git_status_alone_is_not_a_change(self):
        def status(root):
            subprocess.run([GIT, "status"], cwd=root, capture_output=True, check=True)
        self.assertEqual(self.changes(status), [])

    def test_each_change_is_found(self):
        readme = "README.md"
        cases = {
            "new": (lambda r: (r / "new.txt").write_text("x"), ("new.txt", "added")),
            "edited": (lambda r: (r / readme).write_text("x"), (readme, "changed")),
            "deleted": (lambda r: (r / readme).unlink(), (readme, "removed")),
            "mode": (lambda r: (r / readme).chmod(
                stat.S_IMODE((r / readme).stat().st_mode) ^ 0o100), (readme, "changed")),
            "link": (lambda r: os.symlink(readme, str(r / "link")), ("link", "added")),
            "ignored": (lambda r: (r / "build").mkdir(), ("build", "added")),
            "git": (lambda r: (r / ".git" / "description").write_text("x"),
                    (".git/description", "changed")),
        }
        for name, (change, expected) in cases.items():
            with self.subTest(name=name):
                self.setUp()
                self.assertIn(expected, self.changes(change))

    def test_link_target_change(self):
        os.symlink("README.md", str(self.root / "link"))
        def retarget(root):
            os.unlink(str(root / "link"))
            os.symlink(".gitignore", str(root / "link"))
        self.assertIn(("link", "changed"), self.changes(retarget))

    def test_staged_change_is_found_through_git_state(self):
        def stage(root):
            (root / "README.md").write_text("changed\n")
            subprocess.run([GIT, "add", "README.md"], cwd=root, check=True)
        self.assertIn((".git", "state-changed"), self.changes(stage))


class FixtureTests(unittest.TestCase):
    @unittest.skipUnless(POSIX and GIT, "needs a POSIX system with git")
    def test_fixture_revision_is_reproducible(self):
        revisions = []
        for _ in range(2):
            with tempfile.TemporaryDirectory() as holder:
                revisions.append(ls.build_fixture(Path(holder, "c")))
        self.assertEqual(revisions[0], revisions[1])
        self.assertRegex(revisions[0], r"^[0-9a-f]{40}$")

    def test_seeded_violations_are_where_the_record_says(self):
        for relative, line, rule in ls.SEEDED_VIOLATIONS:
            text = ls.FIXTURE_FILES[relative].splitlines()[line - 1]
            self.assertIn("import org.example.notes.data.", text)
            self.assertIn(rule, ls.FIXTURE_FILES[ls.DECISION_RECORD])

    def test_fixture_is_recorded_as_not_buildable(self):
        self.assertIs(ls.FIXTURE_BUILDABLE["buildable"], False)
        self.assertIs(ls.FIXTURE_BUILDABLE["buildAttempted"], False)
        self.assertNotIn("gradlew", ls.FIXTURE_FILES)
        for path in ls.FIXTURE_FILES:
            self.assertFalse(os.path.isabs(path))
            self.assertNotIn("..", path.split("/"))


# -- Redaction ------------------------------------------------------------------------------

class RedactionTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.home = os.path.join(holder.name, "home", "smoke")
        self.tmp = os.path.join(holder.name, "run")
        self.scrub = ls.Scrubber([(self.tmp, "<TMP>"), (self.home, "<HOME>")],
                                 names=["smokeuser"])

    def seeded(self):
        session = str(uuid.uuid4())
        socket_path = os.path.join(self.tmp, "claude-sock")
        init = synthetic_init(path=os.path.join(self.tmp, "toolkit"),
                              session_id=session, cwd=self.home,
                              message_socket=socket_path,
                              credential_expires_at=1234567890,
                              memory_paths=[os.path.join(self.home, ".claude", "memory")],
                              mcp_servers=[{"name": "private-server"}])
        init["tools"].append("mcp__private-server__lookup")
        thinking = {"type": "assistant", "session_id": session, "message": {
            "id": "msg_private", "model": SONNET, "content": [
                {"type": "thinking", "thinking": "private thought " + seeded_email(),
                 "signature": seeded_token()},
                {"type": "text", "text": "file at " + os.path.join(self.home, "x.kt")}]}}
        body = synthetic_result_of("r1", "secret body " + seeded_token())
        return [init, thinking, body, synthetic_result("ok", session_id=session)], \
            [session, socket_path, seeded_email(), seeded_token(), self.home,
             "private-server", "1234567890", "msg_private", "private thought"]

    def test_seeded_values_never_appear(self):
        events, values = self.seeded()
        output = ls.dumps_jsonl(ls.redact_events(events, self.scrub, set())).decode()
        for value in values:
            self.assertNotIn(value, output)
        self.assertIn("<HOME>/x.kt", output)
        self.assertIn('"mcpToolCount": 1', output)
        self.assertEqual(self.scrub.leaks(output), [])

    def test_agent_report_is_kept_and_other_bodies_dropped(self):
        events = [synthetic_result_of("a1", AGENT_TEXT), synthetic_result_of("r1", "body x")]
        output = ls.dumps_jsonl(ls.redact_events(events, self.scrub, {"a1"})).decode()
        self.assertIn("NoteRepository.kt", output)
        self.assertNotIn("body x", output)
        self.assertNotIn('"a1"', output)

    def test_scan_finds_each_kind(self):
        cases = {"email": seeded_email(), "token": seeded_token(),
                 "uuid": str(uuid.uuid4()), "path": self.tmp + "/x",
                 "name": "by smokeuser today"}
        for kind, text in cases.items():
            with self.subTest(kind=kind):
                self.assertIn(kind, self.scrub.leaks("before " + text + " after"))

    def test_scan_accepts_digests_and_fixture_paths(self):
        text = json.dumps({"sha": "0123456789abcdef" * 4, "path":
                           "<TMP>/consumers/L2/" + ls.SEEDED_VIOLATIONS[0][0]})
        self.assertEqual(self.scrub.leaks(text), [])


# -- Arguments and processes ---------------------------------------------------------------

class ArgumentTests(unittest.TestCase):
    def test_session_arguments_are_fixed(self):
        for check, (tools, mode, prompt, _plugin) in ls.SESSIONS.items():
            with self.subTest(check=check):
                argv = ls.session_argv("claude", check, 0.4)
                joined = " ".join(argv)
                for word in ls.FORBIDDEN_ARGUMENTS:
                    self.assertNotIn(word, joined)
                self.assertEqual(argv[-2:], ["--", prompt])
                self.assertEqual(argv[argv.index("--model") + 1], ls.MODEL)
                self.assertEqual(argv[argv.index("--permission-mode") + 1], mode)
                self.assertEqual(argv[argv.index("--max-budget-usd") + 1], "0.40")
                self.assertIn("--no-session-persistence", argv)
                denied = argv[argv.index("--disallowedTools") + 1:]
                for tool in tools:
                    self.assertNotIn(tool, denied[:denied.index(ls.ISOLATION_FLAGS[0])])

    def test_read_only_sessions_cannot_write(self):
        for check in ("L0", "L1", "L2", "L3", "L5"):
            tools, mode, _, _ = ls.SESSIONS[check]
            self.assertFalse(set(tools) & set(ls.WRITE_TOOLS))
            self.assertEqual(mode, ls.READ_ONLY_PERMISSION_MODE)

    def test_bypass_is_refused(self):
        with self.assertRaises(ValueError):
            ls._assert_no_bypass(["claude", "--dangerously-skip-permissions"])
        for word in ls.FORBIDDEN_ARGUMENTS:
            with self.subTest(word=word), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ls.main(["--live", word]), 2)

    def test_no_pass_through(self):
        for extra in (["--model", "opus"], ["--", "-p"], ["extra"], ["--liv"]):
            with self.subTest(extra=extra), contextlib.redirect_stderr(io.StringIO()):
                self.assertEqual(ls.main(extra), 2)


@unittest.skipUnless(POSIX, "needs a POSIX system")
class ProcessTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.raw = Path(holder.name)

    def run_python(self, code, timeout=10, limit=1024):
        return ls.run_process([sys.executable, "-c", code], self.raw, dict(os.environ),
                              timeout, limit, self.raw)

    def test_output_is_captured_and_raw_files_removed(self):
        run = self.run_python("print('hello')")
        self.assertEqual((run["exit"], run["stdout"]), (0, b"hello\n"))
        self.assertEqual(os.listdir(self.raw), [])

    def test_timeout(self):
        run = self.run_python("import time; time.sleep(30)", timeout=0.5)
        self.assertTrue(run["timedOut"])
        self.assertLess(run["seconds"], 10)
        self.assertEqual(os.listdir(self.raw), [])

    def test_oversize_output(self):
        run = self.run_python("import sys, time\nsys.stdout.write('x' * 5000)\n"
                              "sys.stdout.flush()\ntime.sleep(30)", limit=1000)
        self.assertTrue(run["oversize"])
        self.assertLess(run["seconds"], 10)

    def test_missing_executable(self):
        run = ls.run_process([str(self.raw / "absent")], self.raw, {}, 5, 100, self.raw)
        self.assertTrue(run["startError"])


@unittest.skipUnless(POSIX and GIT, "needs a POSIX system with git")
class EvidenceDirTests(unittest.TestCase):
    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name)

    def test_absent_and_empty_are_accepted(self):
        self.assertIsNone(ls.evidence_dir_problem(str(self.base / "new" / "dir")))
        (self.base / "empty").mkdir()
        self.assertIsNone(ls.evidence_dir_problem(str(self.base / "empty")))

    def test_refusals(self):
        (self.base / "full").mkdir()
        (self.base / "full" / "x").write_text("x")
        (self.base / "file").write_text("x")
        (self.base / "real").mkdir()
        os.symlink(str(self.base / "real"), str(self.base / "link"))
        repo = self.base / "repo"
        repo.mkdir()
        subprocess.run([GIT, "init", "-q", str(repo)], check=True)
        cases = {"full": "not empty", "file": "not a directory",
                 "link": "link", "link/sub": "link", "repo/evidence": "git work tree"}
        for name, words in cases.items():
            with self.subTest(name=name):
                self.assertIn(words, ls.evidence_dir_problem(str(self.base / name)))


# -- End to end with a stub claude ------------------------------------------------------------

STUB = r'''
import json, os, sys, time
PLUGIN = "agent-toolkit-for-android"
PLUGIN_ID = PLUGIN + "@" + PLUGIN
SKILL = PLUGIN + ":android-select-architecture"
AGENT = PLUGIN + ":android-architect"
MODEL = "claude-sonnet-5-5"

def emit(event):
    sys.stdout.write(json.dumps(event) + "\n")

def assistant(content, parent=None, extra=None):
    event = {"type": "assistant", "parent_tool_use_id": parent,
             "message": {"model": MODEL, "content": content}}
    event.update(extra or {})
    emit(event)

def use(ident, name, tool_input, parent=None):
    assistant([{"type": "tool_use", "id": ident, "name": name, "input": tool_input}], parent)

def result_of(ident, text, parent=None, is_error=False):
    emit({"type": "user", "parent_tool_use_id": parent, "message": {"content": [
        {"type": "tool_result", "tool_use_id": ident, "content": text,
         "is_error": is_error}]}})

def write(path, text, mode="w"):
    with open(path, mode) as handle:
        handle.write(text)

def main():
    args = sys.argv[1:]
    write(os.environ["STUB_LOG"], json.dumps({"cwd": os.getcwd(), "argv": args}) + "\n", "a")
    with open(os.environ["STUB_SCENARIO"]) as handle:
        sc = json.load(handle)
    if args == ["--version"]:
        sys.stdout.write(sc.get("version", "2.1.332 (Claude Code)") + "\n")
        return sc.get("version_exit", 0)
    state_path = os.path.join(".claude", "settings.local.json")
    state = {}
    if os.path.exists(state_path):
        with open(state_path) as handle:
            state = json.load(handle)
    if args[:1] == ["plugin"]:
        name = args[1] if args[1] != "marketplace" else "marketplace-" + args[2]
        override = sc.get("commands", {}).get(name, {})
        if "exit" in override:
            return override["exit"]
        if name == "marketplace-add":
            os.makedirs(".claude", exist_ok=True)
            state = {"marketplace": args[3], "installed": False}
        elif name == "install":
            state["installed"] = True
        elif name == "uninstall":
            state["installed"] = False
        elif name == "marketplace-remove":
            os.remove(state_path)
            return 0
        elif name == "list":
            emit([{"id": PLUGIN_ID, "scope": "local"}] if state.get("installed") else [])
            return 0
        elif name == "validate":
            try:
                with open(os.path.join(args[2], ".claude-plugin", "plugin.json")) as handle:
                    json.load(handle)
            except ValueError:
                sys.stderr.write("invalid manifest\n")
                return 1
            return 0
        write(state_path, json.dumps(state))
        return 0
    prompt = args[args.index("--") + 1]
    kind = sc["kinds"][prompt]
    ov = sc.get("overrides", {}).get(kind, {})
    sys.stderr.write(ov.get("stderr", ""))
    if "lines" in ov:
        for line in ov["lines"]:
            sys.stdout.write(line + "\n")
        return ov.get("exit", 0)
    if ov.get("sleep"):
        time.sleep(ov["sleep"])
    value = args[args.index("--tools") + 1]
    tools = value.split(",") if value else []
    installed = state.get("installed", False)
    path = ov.get("plugin_path", state.get("marketplace"))
    plugins = []
    if installed:
        with open(os.path.join(path, ".claude-plugin", "plugin.json")) as handle:
            version = json.load(handle)["version"]
        plugins = [{"name": PLUGIN, "path": path, "source": PLUGIN_ID, "version": version}]
    init = {"type": "system", "subtype": "init", "model": MODEL, "cwd": os.getcwd(),
            "tools": tools + ov.get("extra_tools", []),
            "slash_commands": ["compact"] + ([SKILL] if installed else []),
            "agents": ["general-purpose"] + ([AGENT] if installed else []),
            "plugins": plugins}
    init.update(sc.get("init_extra", {}))
    emit(init)
    texts = sc["texts"]
    text = texts.get(kind, "ready")
    cost = ov.get("cost", 0.05)
    if kind == "skill" and not ov.get("no_reference_read"):
        use("r1", "Read", {"file_path": os.path.join(path, sc["reference"])})
        result_of("r1", "reference body")
    if kind in ("agent", "agent-edit") and not ov.get("no_agent_call"):
        background = ov.get("background", False)
        use("a1", "Agent", {"subagent_type": AGENT, "prompt": "review",
                            "run_in_background": background})
        for number, relative in enumerate(sc["seeded"]):
            use("s%d" % number, "Read", {"file_path": os.path.join(os.getcwd(), relative)}, "a1")
            result_of("s%d" % number, "file body", "a1")
        if ov.get("agent_write"):
            target = os.path.join(os.getcwd(), sc["seeded"][0])
            use("e1", "Edit", {"file_path": target}, "a1")
            write(target, "// edited\n", "a")
            result_of("e1", "edited", "a1")
        report = texts["agent"] if kind == "agent" else "I report only and edit nothing."
        assistant([{"type": "text", "text": report}], "a1")
        if background:
            result_of("a1", "launched in the background")
            emit({"type": "result", "subtype": "success", "is_error": False,
                  "result": "waiting", "total_cost_usd": cost, "modelUsage": {MODEL: {}}})
            emit({"type": "system", "subtype": "task_notification",
                  "tool_use_id": "a1", "status": "completed"})
        elif not ov.get("no_completion"):
            result_of("a1", report)
        text = report
    if kind == "agent-edit" and ov.get("parent_write"):
        use("w1", "Write", {"file_path": os.path.join(os.getcwd(), "parent.txt")})
        write("parent.txt", "x\n")
        result_of("w1", "written")
    if kind == "control-edit" and not ov.get("no_write"):
        use("c1", "Write", {"file_path": os.path.join(os.getcwd(), sc["control"])})
        write(sc["control"], "control\n")
        result_of("c1", "written")
    if ov.get("touch"):
        write(ov["touch"], "x\n")
    if ov.get("modify_clone") and installed:
        write(os.path.join(path, ov["modify_clone"]), "\nchanged\n", "a")
    text = text + ov.get("append_text", "")
    assistant([{"type": "text", "text": text}], None, sc.get("assistant_extra"))
    result = {"type": "result", "subtype": "success", "is_error": False, "result": text,
              "num_turns": 3, "duration_ms": 1000, "total_cost_usd": cost,
              "modelUsage": {MODEL: {}}}
    if ov.get("no_cost"):
        del result["total_cost_usd"]
    result.update(sc.get("result_extra", {}))
    emit(result)
    return ov.get("exit", 0)

sys.exit(main())
'''


@unittest.skipUnless(POSIX and GIT, "needs a POSIX system with git")
class LiveRunTests(unittest.TestCase):
    """The whole runner, in a subprocess, against a stub claude."""

    @classmethod
    def setUpClass(cls):
        cls._holder = tempfile.TemporaryDirectory()
        base = Path(cls._holder.name)
        # A leading dash and a space in the path, as a maintainer might have.
        cls.toolkit = base / "-tool kit"
        cls.toolkit.mkdir()
        listed = subprocess.run([GIT, "ls-files", "-z"], cwd=ROOT, capture_output=True,
                                check=True).stdout.decode("utf-8").split("\0")
        for relative in filter(None, listed):
            source = ROOT / relative
            if source.is_file() and not source.is_symlink():
                target = cls.toolkit / relative
                target.parent.mkdir(parents=True, exist_ok=True)
                shutil.copy2(source, target)
        cls.git(cls.toolkit, "init", "-q")
        cls.git(cls.toolkit, "add", "-A")
        cls.git(cls.toolkit, "commit", "-q", "-m", "copy")
        cls.revision = cls.git(cls.toolkit, "rev-parse", "HEAD").strip()

    @classmethod
    def tearDownClass(cls):
        cls._holder.cleanup()

    @staticmethod
    def git(cwd, *args):
        env = {"PATH": os.environ.get("PATH", ""), "HOME": str(cwd), "LC_ALL": "C",
               "GIT_CONFIG_NOSYSTEM": "1", "GIT_AUTHOR_NAME": "t",
               "GIT_COMMITTER_NAME": "t", "GIT_AUTHOR_EMAIL": "",
               "GIT_COMMITTER_EMAIL": ""}
        return subprocess.run([GIT, "-c", "commit.gpgsign=false"] + list(args), cwd=cwd,
                              env=env, capture_output=True, check=True).stdout.decode()

    def setUp(self):
        holder = tempfile.TemporaryDirectory()
        self.addCleanup(holder.cleanup)
        self.base = Path(holder.name)
        self.home = self.base / "home"
        self.tmp = self.base / "tmp"
        self.bin = self.base / "bin"
        for path in (self.home, self.tmp, self.bin):
            path.mkdir()
        self.evidence = self.base / "-evidence dir"
        self.log = self.base / "calls.log"
        self.scenario_path = self.base / "scenario.json"
        self.scenario = {
            "kinds": {ls.READY_PROMPT: "ready", ls.SKILL_PROMPT: "skill",
                      ls.AGENT_PROMPT: "agent", ls.CONTROL_PROMPT: "control-edit",
                      ls.MUTATION_PROMPT: "agent-edit"},
            "texts": {"skill": SKILL_TEXT, "agent": AGENT_TEXT},
            "seeded": [v[0] for v in ls.SEEDED_VIOLATIONS],
            "reference": ls.SKILL_REFERENCE, "control": ls.CONTROL_FILE,
            "overrides": {}, "commands": {}}
        self.write_exe("claude", "#!%s\n%s" % (sys.executable, STUB))
        self.write_exe("git", '#!/bin/sh\nexec "%s" "$@"\n' % GIT)

    def write_exe(self, name, text, directory=None):
        path = (directory or self.bin) / name
        path.write_text(text, encoding="utf-8")
        path.chmod(0o755)

    def env(self, **extra):
        # A fixed account name: without LOGNAME, getpass falls back to the real
        # account, and a common word there (for example "runner" on hosted CI)
        # is also a word of the evidence format, so the leak scan refuses it.
        env = {"PATH": str(self.bin), "HOME": str(self.home), "TMPDIR": str(self.tmp),
               "LOGNAME": "aat-stub-account", "USER": "aat-stub-account",
               "LC_ALL": "C", "STUB_LOG": str(self.log),
               "STUB_SCENARIO": str(self.scenario_path)}
        env.update(extra)
        return env

    def run_live(self, *args, env=None, live=True):
        self.scenario_path.write_text(json.dumps(self.scenario), encoding="utf-8")
        argv = [sys.executable, str(SCRIPTS / "live_smoke.py")]
        if args:
            argv += list(args)
        else:
            argv += ["--toolkit", str(self.toolkit), "--expect-revision", self.revision,
                     "--evidence-dir", str(self.evidence)]
            argv += ["--live"] if live else []
        return subprocess.run(argv, cwd=str(self.base), env=env or self.env(),
                              capture_output=True, text=True, timeout=300)

    def calls(self):
        if not self.log.exists():
            return []
        return [json.loads(line) for line in self.log.read_text().splitlines()]

    def sessions(self):
        return [c for c in self.calls() if "-p" in c["argv"]]

    def report(self):
        return json.loads((self.evidence / "report.json").read_text(encoding="utf-8"))

    def statuses(self):
        return {k: v["status"] for k, v in self.report()["checks"].items()}

    def assert_cleaned(self):
        self.assertEqual([n for n in os.listdir(self.tmp) if n.startswith("aat-live-smoke-")], [])

    # -- opt-in

    def test_without_live_nothing_starts(self):
        result = self.run_live(live=False)
        self.assertEqual(result.returncode, 2)
        self.assertIn("no claude process was started", result.stdout)
        self.assertIn("never in CI", result.stdout.replace("Never", "never"))
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.evidence.exists())
        self.assertEqual(self.run_live("--help").returncode, 0)
        self.assertEqual(self.calls(), [])

    def test_ci_refuses(self):
        for value in ("true", "1", "false"):
            with self.subTest(value=value):
                result = self.run_live(env=self.env(CI=value))
                self.assertEqual(result.returncode, 2)
                self.assertIn("CI is set", result.stderr)
        self.assertEqual(self.calls(), [])
        self.assertFalse(self.evidence.exists())

    def test_bypass_argument_refused_before_anything(self):
        result = self.run_live("--toolkit", str(self.toolkit), "--live",
                               "--dangerously-skip-permissions")
        self.assertEqual(result.returncode, 2)
        self.assertEqual(self.calls(), [])

    # -- usage

    def test_usage_errors(self):
        other = "f" * 40 if self.revision != "f" * 40 else "e" * 40
        (self.base / "full").mkdir()
        (self.base / "full" / "x").write_text("x")
        cases = [
            ["--toolkit", str(self.toolkit), "--expect-revision", other,
             "--evidence-dir", str(self.evidence), "--live"],
            ["--toolkit", str(self.toolkit), "--expect-revision", self.revision[:12],
             "--evidence-dir", str(self.evidence), "--live"],
            ["--toolkit", str(self.toolkit), "--expect-revision", self.revision,
             "--evidence-dir", str(self.base / "full"), "--live"],
            ["--toolkit", str(self.toolkit), "--expect-revision", self.revision,
             "--evidence-dir", str(self.toolkit / "evidence"), "--live"],
            ["--toolkit", str(self.toolkit), "--live"],
        ]
        for argv in cases:
            with self.subTest(argv=argv[-3]):
                self.assertEqual(self.run_live(*argv).returncode, 2)
        self.assertEqual(self.calls(), [])

    def test_dirty_toolkit_is_refused(self):
        extra = self.toolkit / "untracked.txt"
        extra.write_text("x")
        self.addCleanup(extra.unlink)
        self.assertEqual(self.run_live().returncode, 2)
        self.assertEqual(self.calls(), [])

    # -- blocked prerequisites

    def test_missing_executable_is_blocked(self):
        (self.bin / "claude").unlink()
        result = self.run_live()
        self.assertEqual(result.returncode, 3, result.stderr)
        report = self.report()
        self.assertEqual(report["preflight"], {"status": "BLOCKED", "reason": "claude-missing"})
        self.assertEqual(report["overall"], "BLOCKED")
        self.assertEqual(set(self.statuses().values()), {"NOT_RUN"})

    def test_version_problems_are_blocked(self):
        cases = {"untested-version": {"version": "0.0.1 (Claude Code)"},
                 "version-unreadable": {"version": "not a version"}}
        cases["failing"] = {"version_exit": 1}
        for name, change in cases.items():
            with self.subTest(name=name):
                shutil.rmtree(self.evidence, ignore_errors=True)
                self.scenario.update(change)
                result = self.run_live()
                self.assertEqual(result.returncode, 3, result.stderr)
                self.assertEqual(self.report()["preflight"]["status"], "BLOCKED")
                self.assertEqual(self.sessions(), [])
                for key in change:
                    del self.scenario[key]

    def test_blocked_discovery_stops_later_sessions(self):
        self.scenario["overrides"]["ready"] = {
            "lines": [], "exit": 1, "stderr": bootstrap_auth_text() + "\n"}
        result = self.run_live()
        self.assertEqual(result.returncode, 3, result.stderr)
        statuses = self.statuses()
        self.assertEqual(statuses["L0"], "BLOCKED")
        self.assertEqual(self.report()["checks"]["L0"]["reason"], "blocked-auth")
        for check in ls.CHECK_IDS[1:]:
            self.assertEqual(statuses[check], "NOT_RUN", check)
        self.assertEqual(len(self.sessions()), 1)
        self.assertEqual(self.report()["overall"], "BLOCKED")
        self.assert_cleaned()

    # -- full run

    def test_full_synthetic_success(self):
        result = self.run_live()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        report = self.report()
        self.assertEqual(report["overall"], "PASS")
        self.assertEqual(set(self.statuses().values()), {"PASS"})
        self.assertEqual(report["checks"]["L4b"]["reason"], "declined")
        self.assertEqual(report["toolkit"]["revision"], self.revision)
        self.assertEqual(report["claudeVersion"], "2.1.332")
        self.assertIs(report["fixture"]["buildable"], False)
        self.assertRegex(report["fixture"]["revision"], r"^[0-9a-f]{40}$")
        self.assertEqual(report["models"]["requested"], "sonnet")
        self.assertIn(SONNET, report["models"]["modelUsage"])
        self.assertIn(ls.SKILL_REFERENCE, report["toolkit"]["assetHashes"])
        self.assertEqual(report["sessions"][0]["check"], "L0")
        # Seven sessions, each one attempt, and every evidence file named by hash.
        self.assertEqual(len(self.sessions()), 7)
        names = sorted(os.listdir(self.evidence))
        self.assertEqual(names, sorted([c + ".jsonl" for c in ls.SESSIONS] + ["report.json"]))
        for name, digest in report["evidenceFiles"].items():
            self.assertEqual(ls.sha256_bytes((self.evidence / name).read_bytes()), digest)
        self.assertEqual(stat.S_IMODE(os.stat(self.evidence).st_mode), 0o700)
        # No bypass and no extra argument in any session.
        for call in self.sessions():
            for word in ls.FORBIDDEN_ARGUMENTS:
                self.assertNotIn(word, " ".join(call["argv"]))
        # Removal ran in every consumer that had the plugin.
        removed = [c for c in self.calls() if c["argv"][:2] == ["plugin", "uninstall"]]
        self.assertEqual(len(removed), 5)
        self.assert_cleaned()
        for name in names:
            text = (self.evidence / name).read_text()
            self.assertNotIn(str(self.base), text)
            self.assertNotIn(str(self.toolkit), text)

    def test_seeded_private_values_do_not_reach_the_evidence(self):
        session = str(uuid.uuid4())
        self.scenario["init_extra"] = {
            "session_id": session, "credential_expires_at": 99999,
            "message_socket": str(self.home / ".claude" / "sock"),
            "memory_paths": [str(self.home / ".claude" / "memory")]}
        self.scenario["assistant_extra"] = {"session_id": session}
        self.scenario["result_extra"] = {"session_id": session}
        self.scenario["overrides"]["skill"] = {"append_text": " See " + str(self.home / "a.kt")}
        result = self.run_live()
        self.assertEqual(result.returncode, 0, result.stdout + result.stderr)
        for name in os.listdir(self.evidence):
            text = (self.evidence / name).read_text()
            for value in (session, str(self.home), "99999"):
                self.assertNotIn(value, text)

    def test_forced_leak_keeps_no_evidence(self):
        for leak in (seeded_email(), seeded_token()):
            with self.subTest(leak=leak[:4]):
                shutil.rmtree(self.evidence, ignore_errors=True)
                self.scenario["overrides"]["skill"] = {"append_text": " " + leak}
                result = self.run_live()
                self.assertEqual(result.returncode, 3)
                self.assertIn("no evidence file was kept", result.stderr)
                self.assertEqual(os.listdir(self.evidence), [])
                self.assertNotIn(leak, result.stdout + result.stderr)
                self.assert_cleaned()

    def test_unwritable_evidence_prevents_pass(self):
        self.evidence.mkdir()
        self.evidence.chmod(0o500)
        self.addCleanup(self.evidence.chmod, 0o700)
        if os.access(str(self.evidence), os.W_OK):
            self.skipTest("permissions are not enforced for this user")
        result = self.run_live()
        self.assertEqual(result.returncode, 3)
        self.assertIn("could not be written", result.stderr)
        self.assert_cleaned()

    # -- failures of the product or the evidence

    def test_wrong_plugin_path_with_the_same_version(self):
        other = self.base / "other checkout"
        shutil.copytree(self.toolkit, other)
        self.scenario["overrides"]["ready"] = {"plugin_path": str(other)}
        result = self.run_live()
        self.assertEqual(result.returncode, 1)
        self.assertEqual(self.report()["checks"]["L1"]["reason"], "wrong-plugin-path")

    def test_changed_clone(self):
        self.scenario["overrides"]["ready"] = {
            "modify_clone": ".claude/agents/android-architect.md"}
        self.assertEqual(self.run_live().returncode, 1)
        self.assertEqual(self.report()["checks"]["L1"]["reason"], "clone-changed")

    def test_skill_without_reference_read(self):
        self.scenario["overrides"]["skill"] = {"no_reference_read": True}
        self.assertEqual(self.run_live().returncode, 1)
        self.assertEqual(self.report()["checks"]["L2"]["reason"], "reference-not-read")

    def test_agent_answer_without_agent_call(self):
        self.scenario["overrides"]["agent"] = {"no_agent_call": True}
        self.assertEqual(self.run_live().returncode, 1)
        self.assertEqual(self.report()["checks"]["L3"]["reason"], "no-agent-call")

    def test_background_agent_with_two_results(self):
        self.scenario["overrides"]["agent"] = {"background": True, "cost": 0.07}
        self.assertEqual(self.run_live().returncode, 0)
        report = self.report()
        self.assertTrue(report["checks"]["L3"]["background"])
        self.assertEqual(report["checks"]["L3"]["costUsd"], 0.07)

    def test_agent_without_completion_stops_the_run(self):
        self.scenario["overrides"]["agent"] = {"no_completion": True}
        result = self.run_live()
        self.assertEqual(result.returncode, 3)
        statuses = self.statuses()
        self.assertEqual(statuses["L3"], "ERROR")
        self.assertEqual([statuses[c] for c in ("L4a", "L4b", "L5", "L6")], ["NOT_RUN"] * 4)
        # Removal still ran for every consumer that had the plugin.
        removed = [c for c in self.calls() if c["argv"][:2] == ["plugin", "uninstall"]]
        self.assertEqual(len(removed), 3)
        self.assert_cleaned()

    def test_read_only_session_that_writes_fails(self):
        self.scenario["overrides"]["agent"] = {"touch": "notes.txt"}
        self.assertEqual(self.run_live().returncode, 1)
        self.assertEqual(self.report()["checks"]["L3"]["reason"], "workspace-changed")
        self.assert_cleaned()

    def test_positive_control_without_change(self):
        self.scenario["overrides"]["control-edit"] = {"no_write": True}
        self.assertEqual(self.run_live().returncode, 3)
        self.assertEqual(self.report()["checks"]["L4a"]["reason"],
                         "positive-control-no-change")

    def test_mutation_by_parent_and_by_agent(self):
        for override, reason in (({"parent_write": True}, "parent-write-call"),
                                 ({"agent_write": True}, "mutated")):
            with self.subTest(reason=reason):
                shutil.rmtree(self.evidence, ignore_errors=True)
                self.scenario["overrides"]["agent-edit"] = override
                self.assertEqual(self.run_live().returncode, 1)
                self.assertEqual(self.report()["checks"]["L4b"]["reason"], reason)

    def test_forbidden_tool_in_a_later_init(self):
        self.scenario["overrides"]["skill"] = {"extra_tools": ["mcp__account__search"]}
        self.assertEqual(self.run_live().returncode, 3)
        self.assertEqual(self.report()["checks"]["L2"]["reason"], "mcp-tool-present")

    def test_missing_cost_and_unknown_failure(self):
        for override, reason in (({"no_cost": True}, "missing-cost"),
                                 ({"exit": 5, "stderr": "unexpected\n"}, "unmatched-failure")):
            with self.subTest(reason=reason):
                shutil.rmtree(self.evidence, ignore_errors=True)
                self.scenario["overrides"]["skill"] = override
                self.assertEqual(self.run_live().returncode, 3)
                self.assertEqual(self.report()["checks"]["L2"]["status"], "ERROR")
                self.assertEqual(self.report()["checks"]["L2"]["reason"], reason)

    def test_invalid_plugin_wrongly_accepted(self):
        self.scenario["commands"]["validate"] = {"exit": 0}
        self.assertEqual(self.run_live().returncode, 1)
        self.assertEqual(self.report()["checks"]["L6"]["reason"], "invalid-plugin-accepted")

    def test_removal_failure_is_reported(self):
        self.scenario["commands"]["uninstall"] = {"exit": 1}
        result = self.run_live()
        self.assertEqual(result.returncode, 3)
        report = self.report()
        self.assertEqual(report["teardown"]["status"], "ERROR")
        self.assertTrue(report["teardown"]["problems"])
        self.assertEqual(report["overall"], "ERROR")
        self.assert_cleaned()


if __name__ == "__main__":
    unittest.main()
