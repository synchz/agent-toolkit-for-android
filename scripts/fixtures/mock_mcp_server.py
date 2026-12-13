"""A mock tracker that speaks MCP over stdio, for tests only.

Usage: mock_mcp_server.py a|b. The two flavors use different tool and field
names for the same data, so one binding file per flavor is enough.
"""

import json
import sys
import time

FLAVORS = {
    "a": {"tool": "fetch_card", "arg": "card_key",
          "make": lambda key: {"key": key, "summary": "Title of " + key, "details": "Body"}},
    "b": {"tool": "get_issue", "arg": "issue_id",
          "make": lambda key: {"data": {"identifier": key, "name": "Title of " + key,
                                        "description": {"text": "Body"}}}},
}


def tools(flavor):
    spec = FLAVORS[flavor]
    first = [{"name": spec["tool"], "description": "read one item",
              "inputSchema": {"type": "object", "properties": {spec["arg"]: {"type": "string"}},
                              "required": [spec["arg"]]}}]
    second = [{"name": "slow", "description": "never answers in time",
               "inputSchema": {"type": "object", "properties": {}}}]
    return first, second


def main():
    flavor = sys.argv[1]
    spec = FLAVORS[flavor]
    for line in sys.stdin:
        message = json.loads(line)
        method, request_id = message.get("method"), message.get("id")
        if request_id is None:
            continue
        params = message.get("params", {})
        if method == "initialize":
            result = {"protocolVersion": params.get("protocolVersion"),
                      "capabilities": {"tools": {}}, "serverInfo": {"name": "mock", "version": "0"}}
        elif method == "tools/list":
            first, second = tools(flavor)
            result = ({"tools": second} if params.get("cursor") == "p2"
                      else {"tools": first, "nextCursor": "p2"})
        elif method == "tools/call":
            name, arguments = params["name"], params.get("arguments", {})
            if name == "slow":
                time.sleep(30)
            if name != spec["tool"]:
                print(json.dumps({"jsonrpc": "2.0", "id": request_id,
                                  "error": {"code": -32602, "message": "unknown tool"}}), flush=True)
                continue
            payload = spec["make"](arguments[spec["arg"]])
            result = {"content": [{"type": "text", "text": json.dumps(payload)}]}
            if flavor == "a":
                result["structuredContent"] = payload
        else:
            print(json.dumps({"jsonrpc": "2.0", "id": request_id,
                              "error": {"code": -32601, "message": "no such method"}}), flush=True)
            continue
        print(json.dumps({"jsonrpc": "2.0", "id": request_id, "result": result}), flush=True)


main()
