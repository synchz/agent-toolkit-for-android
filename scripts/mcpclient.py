"""A small client for a Model Context Protocol server over standard input and output.

It speaks newline delimited JSON-RPC 2.0: `initialize`, the `initialized`
notification, `tools/list` (following `nextCursor`) and `tools/call`. It starts
the server command it is given, without a shell. That command must come from
the user's own configuration. A command found in a repository must never be
passed here without the user approving it. Only the standard library is used.
"""

from __future__ import annotations

import json
import queue
import subprocess
import threading

PROTOCOL_VERSION = "2025-06-18"
MAX_PAGES = 50


class McpError(Exception):
    """The server failed or answered badly. The message holds no server text."""


class Client:
    def __init__(self, argv, timeout=10.0):
        self.timeout = timeout
        self.next_id = 0
        self.lines = queue.Queue()
        self.proc = subprocess.Popen(
            list(argv), shell=False, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
            stderr=subprocess.DEVNULL, text=True, encoding="utf-8")
        threading.Thread(target=self._pump, daemon=True).start()

    def _pump(self):
        try:
            for line in self.proc.stdout:
                self.lines.put(line)
        finally:
            self.lines.put(None)

    def _send(self, message):
        try:
            self.proc.stdin.write(json.dumps(message) + "\n")
            self.proc.stdin.flush()
        except (OSError, ValueError):
            raise McpError("the server is not reachable") from None

    def _request(self, method, params=None):
        self.next_id += 1
        request_id = self.next_id
        self._send({"jsonrpc": "2.0", "id": request_id, "method": method,
                    "params": params or {}})
        while True:
            try:
                line = self.lines.get(timeout=self.timeout)
            except queue.Empty:
                raise TimeoutError("the server did not answer in time") from None
            if line is None:
                raise McpError("the server closed the connection")
            try:
                message = json.loads(line)
            except ValueError:
                raise McpError("the server sent invalid JSON") from None
            if not isinstance(message, dict) or message.get("id") != request_id:
                continue  # a notification or an answer to another request
            if "error" in message:
                raise McpError("the server returned an error")
            result = message.get("result")
            if not isinstance(result, dict):
                raise McpError("the server answer has no result")
            return result

    def initialize(self):
        result = self._request("initialize", {
            "protocolVersion": PROTOCOL_VERSION, "capabilities": {},
            "clientInfo": {"name": "aat", "version": "0"}})
        self._send({"jsonrpc": "2.0", "method": "notifications/initialized"})
        return result

    def list_tools(self):
        tools, cursor = [], None
        for _ in range(MAX_PAGES):
            result = self._request("tools/list", {"cursor": cursor} if cursor else {})
            tools += result.get("tools", [])
            cursor = result.get("nextCursor")
            if not cursor:
                return tools
        raise McpError("too many pages of tools")

    def call(self, name, arguments):
        """The structured result of a tool, or the JSON in its first text part."""
        result = self._request("tools/call", {"name": name, "arguments": arguments})
        if result.get("isError"):
            raise McpError("the tool reported an error")
        if isinstance(result.get("structuredContent"), dict):
            return result["structuredContent"]
        for part in result.get("content", []):
            if isinstance(part, dict) and part.get("type") == "text":
                try:
                    value = json.loads(part.get("text", ""))
                except ValueError:
                    break
                if isinstance(value, dict):
                    return value
                break
        raise McpError("the tool result is not structured data")

    def close(self):
        try:
            self.proc.stdin.close()
        except OSError:
            pass
        try:
            self.proc.wait(timeout=5)
        except subprocess.TimeoutExpired:
            self.proc.kill()
            self.proc.wait()
        try:
            self.proc.stdout.close()
        except OSError:
            pass
