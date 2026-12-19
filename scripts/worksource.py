"""Optional work sources: bindings, normalization, write policy and an outbox.

A work source is whatever tracker the user connects. Nothing here assumes a
particular server: a binding says which advertised tool serves a canonical
operation, how canonical fields map to server arguments, and where in the
result each canonical field lives (a JSON Pointer). There are no executable
expressions. A transport function does the actual call, so this module needs no
network or SDK and imports only the standard library.

Safety rules enforced here, at the execution boundary:

- Writes are denied unless the policy allows that operation and destination.
- A binding is checked against the tools the server advertises; a missing tool,
  an unmapped required argument or a changed schema blocks use.
- A write is recorded in an outbox with an idempotency key before it is sent.
  A repeated request returns the earlier receipt. After a timeout the write is
  `uncertain` and is retried only after a reconcile step has looked at the
  remote state.
- Data returned by a tool is data. It never changes the policy.
"""

from __future__ import annotations

import hashlib
import json

CANONICAL_OPS = ("work.read", "work.list", "work.comment", "work.estimate",
                 "work.transition", "docs.read", "design.read", "review.create",
                 "ci.read", "release.publish")
WRITE_OPS = ("work.comment", "work.estimate", "work.transition", "review.create",
             "release.publish")
TYPES = {"string": str, "integer": int, "number": (int, float), "boolean": bool}
MAX_PAGES = 100


class WorkSourceError(Exception):
    """A request refused or a result that cannot be used. No remote text inside."""


def digest(value):
    text = json.dumps(value, sort_keys=True, separators=(",", ":"), ensure_ascii=True)
    return hashlib.sha256(text.encode("ascii")).hexdigest()


def pointer(document, path):
    """The value at a JSON Pointer, or raise KeyError."""
    if path == "":
        return document
    if not path.startswith("/"):
        raise KeyError(path)
    current = document
    for raw in path[1:].split("/"):
        part = raw.replace("~1", "/").replace("~0", "~")
        if isinstance(current, dict) and part in current:
            current = current[part]
        elif isinstance(current, list) and part.isdigit() and int(part) < len(current):
            current = current[int(part)]
        else:
            raise KeyError(path)
    return current


# Bindings

def check_config(config):
    """Shape problems of a binding file, without looking at any server."""
    found = []
    if not isinstance(config, dict) or config.get("version") != 1:
        return ["version must be 1"]
    bindings = config.get("bindings")
    if not isinstance(bindings, dict) or not bindings:
        return ["bindings must be a non empty object"]
    for op, binding in sorted(bindings.items()):
        if op not in CANONICAL_OPS:
            found.append("%s: unknown operation" % op)
            continue
        if not isinstance(binding, dict):
            found.append("%s: binding must be an object" % op)
            continue
        for key in ("connection", "tool"):
            if not isinstance(binding.get(key), str) or not binding.get(key):
                found.append("%s: %s is required" % (op, key))
        mode = binding.get("mode")
        if mode not in ("read", "write"):
            found.append("%s: mode must be read or write" % op)
        elif (mode == "write") != (op in WRITE_OPS):
            found.append("%s: mode does not match the operation" % op)
        for key in ("inputs", "outputs"):
            if not isinstance(binding.get(key, {}), dict):
                found.append("%s: %s must be an object" % (op, key))
        for canonical, spec in (binding.get("outputs") or {}).items():
            path = spec if isinstance(spec, str) else (spec or {}).get("pointer")
            if not isinstance(path, str) or not (path == "" or path.startswith("/")):
                found.append("%s: output %s needs a JSON Pointer" % (op, canonical))
            if isinstance(spec, dict) and spec.get("type", "string") not in TYPES:
                found.append("%s: output %s has an unknown type" % (op, canonical))
    return found


def validate_bindings(config, advertised):
    """Check a binding file against the tools servers advertise.

    `advertised` maps a connection to a list of tool descriptions, each with a
    `name` and an `inputSchema` (`properties` and `required`). Returns a list of
    problems; an empty list means the bindings may be used. A binding that
    records `schemaDigest` is blocked when the tool's schema has changed.
    """
    found = check_config(config)
    if found:
        return found
    for op, binding in sorted(config["bindings"].items()):
        tools = advertised.get(binding["connection"])
        if tools is None:
            found.append("%s: connection %s is not available" % (op, binding["connection"]))
            continue
        matches = [t for t in tools if t.get("name") == binding["tool"]]
        if not matches:
            found.append("%s: tool %s is not advertised" % (op, binding["tool"]))
            continue
        if len(matches) > 1:
            found.append("%s: tool name %s is advertised twice" % (op, binding["tool"]))
            continue
        schema = matches[0].get("inputSchema") or {}
        properties = schema.get("properties", {})
        mapped = set(binding.get("inputs", {}))
        for argument in sorted(mapped - set(properties)):
            found.append("%s: argument %s is not in the tool schema" % (op, argument))
        for argument in sorted(set(schema.get("required", [])) - mapped):
            found.append("%s: required argument %s is not mapped" % (op, argument))
        recorded = binding.get("schemaDigest")
        if recorded and recorded != digest(schema):
            found.append("%s: the tool schema changed; revalidate the binding" % op)
    return found


def suggest_binding(op, connection, tool):
    """An editable starting point: every argument and no output mapped.

    The result lists what is unresolved, so nothing is guessed.
    """
    schema = tool.get("inputSchema") or {}
    return {"connection": connection, "tool": tool.get("name"),
            "inputs": {name: "" for name in sorted(schema.get("properties", {}))},
            "outputs": {}, "mode": "write" if op in WRITE_OPS else "read",
            "schemaDigest": digest(schema),
            "unresolved": sorted(schema.get("properties", {}))}


# Mapping

def map_arguments(binding, canonical):
    """Server arguments from canonical fields. A missing field is an error."""
    arguments = {}
    for argument, field in binding.get("inputs", {}).items():
        if field not in canonical:
            raise WorkSourceError("canonical field %s is missing" % field)
        arguments[argument] = canonical[field]
    return arguments


def map_result(binding, result):
    """Canonical fields from a tool result, checked for type and enum."""
    out = {}
    for canonical, spec in binding.get("outputs", {}).items():
        spec = {"pointer": spec} if isinstance(spec, str) else spec
        try:
            value = pointer(result, spec["pointer"])
        except KeyError:
            if spec.get("required", True):
                raise WorkSourceError("result has no value for %s" % canonical) from None
            continue
        kind = spec.get("type", "string")
        if isinstance(value, bool) and kind != "boolean" or not isinstance(value, TYPES[kind]):
            raise WorkSourceError("result value for %s has the wrong type" % canonical)
        if "enum" in spec:
            if not isinstance(value, str) or value not in spec["enum"]:
                raise WorkSourceError("result value for %s is not in the enum map" % canonical)
            value = spec["enum"][value]
        out[canonical] = value
    return out


def read_all(fetch_page, max_pages=MAX_PAGES):
    """Collect items from `fetch_page(cursor)` -> (items, next_cursor).

    Stops at the last page, refuses a repeated cursor and a page limit.
    """
    items, cursor, seen = [], None, set()
    for _ in range(max_pages):
        page, cursor = fetch_page(cursor)
        items += list(page)
        if cursor is None:
            return items
        if cursor in seen:
            raise WorkSourceError("pagination does not advance")
        seen.add(cursor)
    raise WorkSourceError("too many pages")


# Gateway

class Policy:
    """Which operations and destinations may be called. Writes are off by default."""

    def __init__(self, project, allow_ops=(), allow_destinations=()):
        self.project = project
        self.ops = set(allow_ops)
        self.destinations = set(allow_destinations)

    def check(self, op, binding, project):
        if project != self.project:
            raise WorkSourceError("project is not allowed")
        if binding["mode"] == "write":
            if op not in self.ops or binding["connection"] not in self.destinations:
                raise WorkSourceError("write is not allowed")
        elif op not in self.ops and "read" not in self.ops:
            raise WorkSourceError("operation is not allowed")


class Gateway:
    """Calls bound operations through a transport, under a policy."""

    def __init__(self, config, policy, transport, advertised=None):
        problems = validate_bindings(config, advertised) if advertised is not None \
            else check_config(config)
        if problems:
            raise WorkSourceError("bindings are not usable: %d problem(s)" % len(problems))
        self.config, self.policy, self.transport = config, policy, transport
        self.outbox = {}

    def _binding(self, op):
        binding = self.config["bindings"].get(op)
        if binding is None:
            raise WorkSourceError("%s is not bound; keep the result as a local proposal" % op)
        return binding

    def read(self, op, canonical):
        binding = self._binding(op)
        if binding["mode"] != "read":
            raise WorkSourceError("operation is not a read")
        self.policy.check(op, binding, self.config.get("project"))
        result = self.transport(binding["connection"], binding["tool"],
                                map_arguments(binding, canonical))
        return map_result(binding, result)

    def write(self, op, canonical, expected_revision, current_revision, reconcile=None):
        """Send a write once.

        `current_revision()` returns the remote revision; a different value
        blocks the write. `reconcile(canonical)` returns True when the remote
        already has the change; it is needed to retry an uncertain write.
        """
        binding = self._binding(op)
        if binding["mode"] != "write":
            raise WorkSourceError("operation is not a write")
        self.policy.check(op, binding, self.config.get("project"))
        key = digest([self.config.get("project"), op, binding["connection"],
                      canonical, expected_revision])
        entry = self.outbox.get(key)
        if entry and entry["state"] == "sent":
            return dict(entry, duplicate=True)
        if entry and entry["state"] == "uncertain":
            if reconcile is None:
                raise WorkSourceError("an earlier write is uncertain; reconcile first")
            if reconcile(canonical):
                entry["state"] = "sent"
                entry["receipt"] = "reconciled"
                return dict(entry, duplicate=True)
        if current_revision() != expected_revision:
            raise WorkSourceError("the remote revision changed; write blocked")
        entry = self.outbox[key] = {"key": key, "op": op, "state": "pending", "receipt": ""}
        try:
            result = self.transport(binding["connection"], binding["tool"],
                                    map_arguments(binding, canonical))
        except TimeoutError:
            entry["state"] = "uncertain"
            raise WorkSourceError("the write timed out and is uncertain") from None
        except Exception:
            entry["state"] = "uncertain"
            raise WorkSourceError(
                "the write may or may not have been sent and is uncertain") from None
        entry["state"] = "sent"
        entry["receipt"] = digest(result)[:16]
        return dict(entry, duplicate=False)


# Events

class EventLog:
    """Accepts each event once and ignores stale, repeated or self made ones."""

    def __init__(self, self_actor="toolkit"):
        self.self_actor = self_actor
        self.seen = {}
        self.latest = {}
        self.conflicts = []

    def accept(self, event):
        """Returns `applied`, `duplicate`, `stale`, `self` or `conflict`."""
        issue = (event["tenant"], event["project"], event["issue"])
        key = issue + (event["revision"], event["id"])
        body = digest({k: v for k, v in event.items() if k != "receivedAt"})
        if key in self.seen:
            if self.seen[key] != body:
                self.conflicts.append(key)
                return "conflict"
            return "duplicate"
        latest = self.latest.get(issue)
        if latest and event["revision"] < latest["revision"]:
            self.seen[key] = body
            return "stale"
        self.seen[key] = body
        if event.get("actor") == self.self_actor and latest \
                and latest.get("scopeHash") == event.get("scopeHash"):
            self.latest[issue] = {"revision": event["revision"], "scopeHash": event.get("scopeHash")}
            return "self"
        self.latest[issue] = {"revision": event["revision"], "scopeHash": event.get("scopeHash")}
        return "applied"
