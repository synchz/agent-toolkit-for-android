# Optional work sources

Local Markdown stories need no connection. A tracker or other service is
optional and the user connects it. `scripts/worksource.py` maps a connected
server onto canonical operations; `scripts/mcpclient.py` is a small client for
a Model Context Protocol server over standard input and output. Both use only
the standard library.

## Who owns what

- The user starts and authorizes the server in their own host or in their own
  configuration. The toolkit never starts a server command found in a
  repository, and `mcpclient.Client` runs only the command it is given, without
  a shell.
- The process that calls the tool owns the credentials. The gateway owns the
  policy check, so it applies to every route a worker can take.
- Core features work with no server connected. An operation with no binding
  gives a local proposal, not a failure to proceed.

## Binding file

Toolkit configuration, not an MCP schema. JSON, with logical connection names
only:

```json
{"version": 1, "project": "<project>",
 "bindings": {"work.read": {
   "connection": "<connection>", "tool": "<tool>",
   "inputs": {"<server argument>": "id"},
   "outputs": {"id": "/key", "title": "/summary", "body": "/details"},
   "mode": "read"}}}
```

Inputs map a server argument to a canonical field. Outputs map a canonical
field to a JSON Pointer in the result, or to an object with `pointer`, `type`
(`string`, `integer`, `number`, `boolean`), `required` and an `enum` map. There
are no expressions. A tool that needs several steps needs a tested adapter or a
local import instead.

Canonical operations: `work.read`, `work.list`, `work.comment`,
`work.estimate`, `work.transition`, `docs.read`, `design.read`,
`review.create`, `ci.read`, `release.publish`. The write operations are
`work.comment`, `work.estimate`, `work.transition`, `review.create` and
`release.publish`.

## Validation

`validate_bindings(config, advertised)` compares a binding file with the tools a
server advertises and reports: an unavailable connection, a tool that is not
advertised or advertised twice, an argument not in the schema, a required
argument not mapped, and a changed schema when the binding records
`schemaDigest`. `suggest_binding` writes an editable starting point and lists
every unresolved argument. Nothing is guessed.

## Writes

Writes are denied unless the policy names the project, the operation and the
destination connection. A write goes through an outbox:

- The idempotency key covers project, operation, destination, payload and
  expected revision. A repeat returns the first receipt and sends nothing.
- If the remote revision differs from the expected one, the write is blocked.
- A timeout or any other transport error leaves the entry `uncertain`. A retry needs a reconcile step that
  looks at the remote state; if the change is already there, nothing is sent.
- Errors from the transport are reported without remote text.

## Events and paging

`EventLog` accepts an event once per tenant, project, issue, revision and
event id, ignores older revisions, ignores the toolkit's own events when the
scope is unchanged, and flags the same id with different content as a
conflict. `read_all` follows a cursor, refuses a repeated cursor and stops at a
page limit.

## Adding a provider

Write a binding file for the provider's tools. No core code changes. Run the
validation against its advertised tools and fix what it reports.

## Status

Fixture tests only (`scripts/test_worksource.py`). Two mock servers with
different tool and field names, run as child processes speaking the stdio
protocol, give the same normalized item from two binding files. No real tracker
was connected. `aat bindings` ([cli.md](cli.md)) checks a binding file, alone
or against advertised tools.
