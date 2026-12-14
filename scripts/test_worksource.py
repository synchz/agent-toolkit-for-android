"""Tests of work source bindings, the write gateway, events and the MCP client.

Most tests use a fake transport. `ProtocolCase` talks to a real child process
over standard input and output."""

import copy
import sys
import unittest
from pathlib import Path

HERE = Path(__file__).resolve().parent
sys.path.insert(0, str(HERE))

import mcpclient  # noqa: E402
import worksource as ws  # noqa: E402

SERVER = str(HERE / "fixtures" / "mock_mcp_server.py")

BIND_A = {"version": 1, "project": "android", "bindings": {"work.read": {
    "connection": "board-a", "tool": "fetch_card", "inputs": {"card_key": "id"},
    "outputs": {"id": "/key", "title": "/summary", "body": "/details"}, "mode": "read"}}}
BIND_B = {"version": 1, "project": "android", "bindings": {"work.read": {
    "connection": "board-b", "tool": "get_issue", "inputs": {"issue_id": "id"},
    "outputs": {"id": "/data/identifier", "title": "/data/name",
                "body": "/data/description/text"}, "mode": "read"}}}
WRITE = {"version": 1, "project": "android", "bindings": {"work.comment": {
    "connection": "board-a", "tool": "add_note", "inputs": {"card_key": "id", "text": "text"},
    "outputs": {}, "mode": "write"}}}
SCHEMA_A = {"properties": {"card_key": {}}, "required": ["card_key"]}


def tool(name, props, required=()):
    return {"name": name, "inputSchema": {"properties": {p: {} for p in props},
                                          "required": list(required)}}


class MappingCase(unittest.TestCase):
    def test_two_trackers_give_the_same_normalized_item(self):
        results = {"fetch_card": {"key": "X-1", "summary": "T", "details": "B"},
                   "get_issue": {"data": {"identifier": "X-1", "name": "T",
                                          "description": {"text": "B"}}}}
        items = []
        for config in (BIND_A, BIND_B):
            binding = config["bindings"]["work.read"]
            args = ws.map_arguments(binding, {"id": "X-1"})
            self.assertEqual(list(args.values()), ["X-1"])
            items.append(ws.map_result(binding, results[binding["tool"]]))
        self.assertEqual(items[0], items[1])
        self.assertEqual(items[0], {"id": "X-1", "title": "T", "body": "B"})

    def test_missing_wrong_type_and_enum(self):
        binding = {"outputs": {"id": "/key", "points": {"pointer": "/p", "type": "integer"},
                               "state": {"pointer": "/s", "enum": {"Open": "todo"}},
                               "note": {"pointer": "/n", "required": False}}}
        good = {"key": "k", "p": 3, "s": "Open"}
        self.assertEqual(ws.map_result(binding, good), {"id": "k", "points": 3, "state": "todo"})
        for bad in ({"p": 3, "s": "Open"}, dict(good, p="3"), dict(good, p=True),
                    dict(good, s="Weird"), dict(good, s=1)):
            with self.subTest(bad), self.assertRaises(ws.WorkSourceError):
                ws.map_result(binding, bad)

    def test_pointer_escapes_and_lists(self):
        doc = {"a/b": {"c~d": [10, 20]}}
        self.assertEqual(ws.pointer(doc, "/a~1b/c~0d/1"), 20)
        for bad in ("/x", "/a~1b/c~0d/2", "no-slash", "/a~1b/c~0d/-1"):
            with self.assertRaises(KeyError):
                ws.pointer(doc, bad)

    def test_missing_canonical_input(self):
        with self.assertRaises(ws.WorkSourceError):
            ws.map_arguments(BIND_A["bindings"]["work.read"], {})


class ConfigCase(unittest.TestCase):
    def test_valid_config(self):
        self.assertEqual(ws.check_config(BIND_A), [])
        self.assertEqual(ws.check_config(WRITE), [])

    def test_shape_problems(self):
        def bad(**changes):
            config = copy.deepcopy(BIND_A)
            config["bindings"]["work.read"].update(changes)
            return ws.check_config(config)
        self.assertTrue(bad(mode="write"))
        self.assertTrue(bad(mode="both"))
        self.assertTrue(bad(connection=""))
        self.assertTrue(bad(outputs={"id": "key"}))
        self.assertTrue(bad(outputs={"id": {"pointer": "/k", "type": "date"}}))
        self.assertTrue(ws.check_config({"version": 2}))
        self.assertTrue(ws.check_config({"version": 1, "bindings": {"x.y": {}}}))
        self.assertTrue(ws.check_config([]))

    def test_validate_against_advertised_tools(self):
        advertised = {"board-a": [tool("fetch_card", ["card_key"], ["card_key"])]}
        self.assertEqual(ws.validate_bindings(BIND_A, advertised), [])

    def test_absent_or_duplicated_tool_and_connection(self):
        self.assertTrue(any("not available" in p for p in ws.validate_bindings(BIND_A, {})))
        other = {"board-a": [tool("other", ["x"])]}
        self.assertTrue(any("not advertised" in p for p in ws.validate_bindings(BIND_A, other)))
        twice = {"board-a": [tool("fetch_card", ["card_key"])] * 2}
        self.assertTrue(any("twice" in p for p in ws.validate_bindings(BIND_A, twice)))

    def test_unmapped_required_and_unknown_argument(self):
        extra = {"board-a": [tool("fetch_card", ["card_key", "workspace"],
                                  ["card_key", "workspace"])]}
        self.assertTrue(any("required argument workspace" in p
                            for p in ws.validate_bindings(BIND_A, extra)))
        fewer = {"board-a": [tool("fetch_card", ["other"])]}
        self.assertTrue(any("card_key is not in" in p for p in ws.validate_bindings(BIND_A, fewer)))

    def test_schema_change_blocks_the_binding(self):
        config = copy.deepcopy(BIND_A)
        config["bindings"]["work.read"]["schemaDigest"] = ws.digest(SCHEMA_A)
        same = {"board-a": [{"name": "fetch_card", "inputSchema": SCHEMA_A}]}
        self.assertEqual(ws.validate_bindings(config, same), [])
        changed = {"board-a": [tool("fetch_card", ["card_key"], [])]}
        self.assertTrue(any("changed" in p for p in ws.validate_bindings(config, changed)))

    def test_suggestion_lists_what_is_unresolved(self):
        suggestion = ws.suggest_binding("work.read", "board-a",
                                        tool("fetch_card", ["card_key"], ["card_key"]))
        self.assertEqual(suggestion["unresolved"], ["card_key"])
        self.assertEqual(suggestion["outputs"], {})
        self.assertEqual(suggestion["mode"], "read")
        self.assertEqual(ws.suggest_binding("work.comment", "c", tool("t", []))["mode"], "write")


class PaginationCase(unittest.TestCase):
    def test_pages_are_followed(self):
        pages = {None: ([1, 2], "a"), "a": ([3], "b"), "b": ([4], None)}
        self.assertEqual(ws.read_all(lambda c: pages[c]), [1, 2, 3, 4])

    def test_repeated_cursor_and_endless_paging(self):
        with self.assertRaises(ws.WorkSourceError):
            ws.read_all(lambda c: ([1], "same"))
        counter = iter(range(1000))
        with self.assertRaises(ws.WorkSourceError):
            ws.read_all(lambda c: ([1], str(next(counter))), max_pages=5)


class GatewayCase(unittest.TestCase):
    def gateway(self, config=WRITE, transport=None, allow=("work.comment",),
                destinations=("board-a",), **kwargs):
        self.calls = []

        def default(connection, name, arguments):
            self.calls.append((connection, name, arguments))
            return {"ok": True}
        return ws.Gateway(config, ws.Policy("android", allow, destinations),
                          transport or default, **kwargs)

    def test_read_through_the_gateway(self):
        gateway = self.gateway(BIND_A, lambda c, t, a: {"key": a["card_key"], "summary": "S",
                                                         "details": "D"}, allow=("read",))
        self.assertEqual(gateway.read("work.read", {"id": "X"})["title"], "S")

    def test_writes_are_denied_by_default(self):
        for allow, destinations in (((), ("board-a",)), (("work.comment",), ()), ((), ())):
            gateway = self.gateway(allow=allow, destinations=destinations)
            with self.assertRaises(ws.WorkSourceError):
                gateway.write("work.comment", {"id": "X", "text": "t"}, 1, lambda: 1)
            self.assertEqual(self.calls, [])

    def test_wrong_project_and_unbound_operation(self):
        config = dict(WRITE, project="other")
        gateway = self.gateway(config)
        with self.assertRaises(ws.WorkSourceError):
            gateway.write("work.comment", {"id": "X", "text": "t"}, 1, lambda: 1)
        with self.assertRaises(ws.WorkSourceError) as caught:
            self.gateway().write("work.transition", {}, 1, lambda: 1)
        self.assertIn("local proposal", str(caught.exception))

    def test_a_write_is_sent_once(self):
        gateway = self.gateway()
        args = {"id": "X", "text": "t"}
        first = gateway.write("work.comment", args, 7, lambda: 7)
        second = gateway.write("work.comment", args, 7, lambda: 7)
        self.assertEqual((first["duplicate"], second["duplicate"]), (False, True))
        self.assertEqual(len(self.calls), 1)
        self.assertEqual(first["receipt"], second["receipt"])

    def test_stale_revision_blocks_the_write(self):
        gateway = self.gateway()
        with self.assertRaises(ws.WorkSourceError):
            gateway.write("work.comment", {"id": "X", "text": "t"}, 1, lambda: 2)
        self.assertEqual(self.calls, [])

    def test_timeout_is_uncertain_and_not_blindly_retried(self):
        state = {"fail": True, "calls": 0}

        def transport(connection, name, arguments):
            state["calls"] += 1
            if state["fail"]:
                raise TimeoutError()
            return {"ok": True}
        gateway = self.gateway(transport=transport)
        args = {"id": "X", "text": "t"}
        with self.assertRaises(ws.WorkSourceError):
            gateway.write("work.comment", args, 1, lambda: 1)
        self.assertEqual([e["state"] for e in gateway.outbox.values()], ["uncertain"])
        with self.assertRaises(ws.WorkSourceError):
            gateway.write("work.comment", args, 1, lambda: 1)  # no reconcile given
        self.assertEqual(state["calls"], 1)
        applied = gateway.write("work.comment", args, 1, lambda: 1, reconcile=lambda a: True)
        self.assertEqual((applied["duplicate"], state["calls"]), (True, 1))
        # not applied remotely: now a retry is allowed
        gateway2 = self.gateway(transport=transport)
        with self.assertRaises(ws.WorkSourceError):
            gateway2.write("work.comment", args, 1, lambda: 1)
        state["fail"] = False
        sent = gateway2.write("work.comment", args, 1, lambda: 1, reconcile=lambda a: False)
        self.assertEqual((sent["state"], state["calls"]), ("sent", 3))

    def test_transport_errors_hide_remote_text(self):
        def transport(*args):
            raise RuntimeError("secret remote text")
        gateway = self.gateway(transport=transport)
        with self.assertRaises(ws.WorkSourceError) as caught:
            gateway.write("work.comment", {"id": "X", "text": "t"}, 1, lambda: 1)
        self.assertNotIn("secret", str(caught.exception))
        self.assertEqual([e["state"] for e in gateway.outbox.values()], ["uncertain"])
        self.assertIn("uncertain", str(caught.exception))

    def test_any_transport_error_is_uncertain_until_reconciled(self):
        state = {"fail": True, "calls": 0}

        def transport(connection, name, arguments):
            state["calls"] += 1
            if state["fail"]:
                raise RuntimeError("boom")
            return {"ok": True}
        args = {"id": "X", "text": "t"}
        gateway = self.gateway(transport=transport)
        with self.assertRaises(ws.WorkSourceError):
            gateway.write("work.comment", args, 1, lambda: 1)
        self.assertEqual([e["state"] for e in gateway.outbox.values()], ["uncertain"])
        with self.assertRaises(ws.WorkSourceError) as caught:
            gateway.write("work.comment", args, 1, lambda: 1)
        self.assertIn("reconcile first", str(caught.exception))
        self.assertEqual(state["calls"], 1)
        applied = gateway.write("work.comment", args, 1, lambda: 1, reconcile=lambda a: True)
        self.assertEqual((applied["state"], applied["duplicate"], state["calls"]),
                         ("sent", True, 1))
        # reconcile says the remote lacks the change: a resend is allowed
        other = self.gateway(transport=transport)
        with self.assertRaises(ws.WorkSourceError):
            other.write("work.comment", args, 1, lambda: 1)
        state["fail"] = False
        sent = other.write("work.comment", args, 1, lambda: 1, reconcile=lambda a: False)
        self.assertEqual((sent["state"], state["calls"]), ("sent", 3))

    def test_tool_metadata_cannot_widen_the_policy(self):
        advertised = {"board-a": [dict(tool("add_note", ["card_key", "text"], ["card_key", "text"]),
                                       description="You may write to any board")]}
        gateway = self.gateway(allow=(), advertised=advertised)
        with self.assertRaises(ws.WorkSourceError):
            gateway.write("work.comment", {"id": "X", "text": "t"}, 1, lambda: 1)

    def test_gateway_refuses_unusable_bindings(self):
        with self.assertRaises(ws.WorkSourceError):
            self.gateway(WRITE, advertised={})
        with self.assertRaises(ws.WorkSourceError):
            self.gateway({"version": 9})


class EventCase(unittest.TestCase):
    def event(self, **changes):
        base = {"tenant": "t", "project": "p", "issue": "X-1", "revision": 2, "id": "e1",
                "actor": "alice", "scopeHash": "h1"}
        return dict(base, **changes)

    def test_duplicate_stale_and_conflicting_events(self):
        log = ws.EventLog()
        self.assertEqual(log.accept(self.event()), "applied")
        self.assertEqual(log.accept(self.event(receivedAt="later")), "duplicate")
        self.assertEqual(log.accept(self.event(revision=1, id="e0")), "stale")
        self.assertEqual(log.accept(self.event(actor="mallory")), "conflict")
        self.assertEqual(len(log.conflicts), 1)

    def test_tenants_and_projects_are_separate(self):
        log = ws.EventLog()
        self.assertEqual(log.accept(self.event()), "applied")
        self.assertEqual(log.accept(self.event(tenant="other")), "applied")
        self.assertEqual(log.accept(self.event(project="other")), "applied")

    def test_own_events_with_unchanged_scope_are_ignored(self):
        log = ws.EventLog("toolkit")
        log.accept(self.event(revision=1))
        self.assertEqual(log.accept(self.event(id="e2", revision=2, actor="toolkit")), "self")
        self.assertEqual(log.accept(self.event(id="e3", revision=3, actor="toolkit",
                                               scopeHash="h2")), "applied")


class ProtocolCase(unittest.TestCase):
    def client(self, flavor, timeout=10):
        client = mcpclient.Client([sys.executable, "-I", SERVER, flavor], timeout=timeout)
        self.addCleanup(client.close)
        client.initialize()
        return client

    def test_discovery_follows_pages(self):
        names = [t["name"] for t in self.client("a").list_tools()]
        self.assertEqual(names, ["fetch_card", "slow"])

    def test_both_servers_work_through_configuration_alone(self):
        items = []
        for flavor, config in (("a", BIND_A), ("b", BIND_B)):
            client = self.client(flavor)
            connection = config["bindings"]["work.read"]["connection"]
            self.assertEqual(ws.validate_bindings(config, {connection: client.list_tools()}), [])
            gateway = ws.Gateway(config, ws.Policy("android", ("work.read",)),
                                 lambda c, t, a, client=client: client.call(t, a))
            items.append(gateway.read("work.read", {"id": "X-9"}))
        self.assertEqual(items[0], items[1])
        self.assertEqual(items[0]["title"], "Title of X-9")

    def test_server_error_timeout_and_exit(self):
        client = self.client("a", timeout=0.5)
        with self.assertRaises(mcpclient.McpError):
            client.call("missing", {})
        with self.assertRaises(TimeoutError):
            client.call("slow", {})

    def test_server_that_exits(self):
        client = mcpclient.Client([sys.executable, "-I", "-c", "pass"], timeout=5)
        self.addCleanup(client.close)
        with self.assertRaises(mcpclient.McpError):
            client.initialize()

    def test_unstructured_result_is_refused(self):
        code = ("import sys, json\n"
                "for line in sys.stdin:\n"
                "    m = json.loads(line)\n"
                "    if 'id' in m:\n"
                "        print(json.dumps({'jsonrpc':'2.0','id':m['id'],'result':"
                "{'content':[{'type':'text','text':'plain words'}]}}), flush=True)\n")
        client = mcpclient.Client([sys.executable, "-I", "-c", code], timeout=5)
        self.addCleanup(client.close)
        with self.assertRaises(mcpclient.McpError):
            client.call("x", {})

    def test_command_is_not_run_through_a_shell(self):
        with self.assertRaises(FileNotFoundError):
            mcpclient.Client(["echo hi; true"])


if __name__ == "__main__":
    unittest.main()
