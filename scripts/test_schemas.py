#!/usr/bin/env python3
"""Contract tests for the JSON documents described in docs/schemas.md.

Usage:
    python scripts/test_schemas.py

The schemas are evaluated by a small evaluator in this file, which supports
only the keywords the schemas use and fails on any other. It is not a general
JSON Schema implementation. `claude` is always a stub or absent. No network.
Standard library only.
"""

import contextlib
import copy
import io
import json
import re
import shutil
import subprocess
import sys
import unittest
from pathlib import Path
from unittest import mock

SCRIPTS = Path(__file__).resolve().parent
ROOT = SCRIPTS.parent
sys.path.insert(0, str(SCRIPTS))

import aat  # noqa: E402
import validate_toolkit  # noqa: E402
from test_aat import CliBase, UNTESTED  # noqa: E402
from test_validate_toolkit import (  # noqa: E402
    BUDGET_WARNING_PATHS, HAS_GIT, scrubbed_git_environ, without_budget_warnings)

SCHEMAS = ROOT / "schemas"
REPORT = "validation-report.v1.schema.json"
DOCTOR = "doctor-report.v1.schema.json"
PROFILE = "project-profile.v1.schema.json"
INVENTORY = "capability-inventory.v1.schema.json"  # an input; see test_inventory.py
WIRING = "agent-wiring.v1.schema.json"  # an input; see WiringSchemaCase
CLARIFICATION = "clarification.v1.schema.json"  # a record; see test_contracts.py
SCHEMA_FILES = {"report": REPORT, "doctor": DOCTOR, "profile": PROFILE}  # by name prefix
VALID = SCHEMAS / "examples" / "valid"
INVALID = SCHEMAS / "examples" / "invalid"
SCHEMAS_DOC = ROOT / "docs" / "schemas.md"
DIALECT = "https://json-schema.org/draft/2020-12/schema"
CHECK_IDS = ["python", "platform", "root", "git", "android-sdk", "java", "claude"]

# Valid examples: every file, so that one cannot vanish unnoticed.
VALID_FILES = {
    "doctor-valid.json",
    "doctor-valid-claude-missing.json",
    "doctor-valid-claude-unknown.json",
    "doctor-valid-claude-unverified.json",
    "profile-valid.json",
    "profile-valid-missing-settings.json",
    "profile-valid-not-gradle.json",
    "report-valid.json",
    "report-valid-file-set-unknown.json",
    "report-valid-tree-mode.json",
    "report-valid-warning-only.json",
    "report-valid-with-errors.json",
}

# Invalid examples: the exact set of (location, keyword) pairs of each.
EXPECTED_FAILURES = {
    "doctor-invalid-empty-checks.json": {("checks", "minItems")},
    "doctor-invalid-field-type.json": {("checks/0/required", "type")},
    "doctor-invalid-missing-check-field.json": {("checks/0", "required")},
    "doctor-invalid-missing-field.json": {("(root)", "required")},
    "doctor-invalid-missing-schema-version.json": {("(root)", "required")},
    "doctor-invalid-status-case.json": {("checks/0/status", "enum")},
    "doctor-invalid-status-enum.json": {("checks/1/status", "enum")},
    "doctor-invalid-unknown-check-field.json": {("checks/0", "additionalProperties")},
    "doctor-invalid-unknown-field.json": {("(root)", "additionalProperties")},
    "doctor-invalid-unsupported-version.json": {("schemaVersion", "const")},
    "doctor-invalid-wrong-tool.json": {("tool", "const")},
    "profile-invalid-absolute-path.json": {("findings/0/path", "pattern")},
    "profile-invalid-executed-build-scripts.json": {
        ("discovery/buildScriptsExecuted", "const")},
    "profile-invalid-missing-evidence-field.json": {
        ("workspace/gradleRoot/evidence/0", "required")},
    "profile-invalid-missing-field.json": {("(root)", "required")},
    "profile-invalid-negative-line.json": {("findings/0/line", "minimum")},
    "profile-invalid-null-value.json": {("workspace/gradleRoot/value", "type")},
    "profile-invalid-reason-pattern.json": {("settings/projectName/reason", "pattern")},
    "profile-invalid-severity-enum.json": {("findings/0/severity", "enum")},
    "profile-invalid-status-enum.json": {("workspace/gradleRoot/status", "enum")},
    "profile-invalid-support-enum.json": {("environment/gradle/support", "enum")},
    "profile-invalid-unknown-field.json": {("(root)", "additionalProperties")},
    "profile-invalid-unsupported-version.json": {("schemaVersion", "const")},
    "profile-invalid-wrong-tool.json": {("tool", "const")},
    "report-invalid-absolute-path.json": {("diagnostics/0/path", "pattern")},
    "report-invalid-count-boolean.json": {("summary/errors", "type")},
    "report-invalid-count-negative.json": {("summary/errors", "minimum")},
    "report-invalid-diagnostics-type.json": {("diagnostics", "type")},
    "report-invalid-field-type.json": {("ok", "type")},
    "report-invalid-file-set-enum.json": {("fileSet", "enum")},
    "report-invalid-missing-diagnostic-field.json": {("diagnostics/0", "required")},
    "report-invalid-missing-field.json": {("(root)", "required")},
    "report-invalid-missing-schema-version.json": {("(root)", "required")},
    "report-invalid-missing-summary-field.json": {("summary", "required")},
    "report-invalid-root-type.json": {("(root)", "type")},
    "report-invalid-rule-id-newline.json": {("diagnostics/0/ruleId", "pattern"),
                                            ("diagnostics/0/ruleId", "maxLength")},
    "report-invalid-rule-id.json": {("diagnostics/0/ruleId", "pattern")},
    "report-invalid-schema-version-boolean.json": {("schemaVersion", "type"),
                                                   ("schemaVersion", "const")},
    "report-invalid-schema-version-string.json": {("schemaVersion", "type"),
                                                  ("schemaVersion", "const")},
    "report-invalid-severity-enum.json": {("diagnostics/0/severity", "enum")},
    "report-invalid-source-enum.json": {("diagnostics/0/source", "enum")},
    "report-invalid-unknown-diagnostic-field.json": {
        ("diagnostics/0", "additionalProperties")},
    "report-invalid-unknown-field.json": {("(root)", "additionalProperties")},
    "report-invalid-unknown-summary-field.json": {("summary", "additionalProperties")},
    "report-invalid-unsupported-version.json": {("schemaVersion", "const")},
    "report-invalid-wrong-tool.json": {("tool", "const")},
}


# Strict JSON

def _unique_keys(pairs):
    found = dict(pairs)
    if len(found) != len(pairs):
        raise ValueError("duplicate key")
    return found


def _no_constant(name):
    raise ValueError("non-standard JSON constant %s" % name)


def strict_json(data):
    """Parse UTF-8 bytes or text; no duplicate key, NaN or Infinity."""
    if isinstance(data, bytes):
        data = data.decode("utf-8")
    return json.loads(data, object_pairs_hook=_unique_keys,
                      parse_constant=_no_constant)


def load(path):
    return strict_json(path.read_bytes())


# Schema evaluator

class SchemaError(Exception):
    """The schema uses something the evaluator does not support."""


def _is_number(value):
    return isinstance(value, (int, float)) and not isinstance(value, bool)


def _is_integer(value):
    """JSON integer: 1 and 1.0, never true."""
    return _is_number(value) and (isinstance(value, int) or value.is_integer())


TYPES = {
    "object": lambda v: isinstance(v, dict),
    "array": lambda v: isinstance(v, list),
    "string": lambda v: isinstance(v, str),
    "integer": _is_integer,
    "boolean": lambda v: isinstance(v, bool),
}


def json_equal(a, b):
    """JSON equality: 1 equals 1.0, and true does not equal 1."""
    if _is_number(a) and _is_number(b):
        return a == b
    if type(a) is not type(b):
        return False
    if isinstance(a, list):
        return len(a) == len(b) and all(map(json_equal, a, b))
    if isinstance(a, dict):
        return a.keys() == b.keys() and all(json_equal(a[k], b[k]) for k in a)
    return a == b


# The regular expression subset on which Python and ECMA-262 agree once "$" is
# translated. A "." is accepted only inside a character class, where it is a
# literal in both. Anything else (escapes, groups, a bare ".") is refused, not
# guessed.
PATTERN_TOKEN = re.compile(
    r"(?:\[\^?[A-Za-z0-9/_.-]+\]|[A-Za-z0-9/_-])(?:(?:\{[0-9]+\}|[*+?])(?![*+?{]))?"
    r"|[\^$]")


def compile_pattern(pattern):
    """The pattern with "$" as end of string (Python also accepts a newline)."""
    out, position = [], 0
    while position < len(pattern):
        match = PATTERN_TOKEN.match(pattern, position)
        if match is None:
            raise SchemaError("unsupported pattern syntax at %d" % position)
        out.append(r"\Z" if match.group() == "$" else match.group())
        position = match.end()
    try:
        return re.compile("".join(out))
    except re.error as exc:
        raise SchemaError("bad pattern: %s" % exc) from None


def _text(value):
    return isinstance(value, str)


def _size(value):
    return isinstance(value, int) and not isinstance(value, bool) and value >= 0


def _names(value):
    return (isinstance(value, list) and all(map(_text, value))
            and len(set(value)) == len(value))


def _choices(value):
    return (isinstance(value, list) and value != []
            and not any(json_equal(a, b) for i, a in enumerate(value)
                        for b in value[:i]))


def _schemas(value):
    return isinstance(value, dict)


def _alternatives(value):
    return isinstance(value, list) and value != [] and all(map(_schemas, value))


# Every supported keyword with the check of its value.
KEYWORDS = {
    "$schema": lambda v: v == DIALECT,
    "title": _text,
    "type": lambda v: _text(v) and v in TYPES,
    "required": _names,
    "properties": _schemas,
    "additionalProperties": lambda v: v is False,
    "items": _schemas,
    "enum": _choices,
    "const": lambda v: True,
    "minimum": _is_number,
    "minLength": _size,
    "maxLength": _size,
    "minItems": _size,
    "uniqueItems": lambda v: v is True,
    "pattern": _text,
    "$defs": _schemas,
    "$ref": _text,
    "oneOf": _alternatives,
}


def resolve(root, reference):
    match = re.fullmatch(r"#/\$defs/([A-Za-z0-9_-]+)", reference)
    target = root.get("$defs", {}).get(match.group(1)) if match else None
    if target is None:
        raise SchemaError("unresolved $ref")
    return target


def check_schema(schema, root=None):
    """Raise SchemaError unless schema uses only KEYWORDS, correctly."""
    if not isinstance(schema, dict):
        raise SchemaError("a schema must be an object")
    if root is None:
        root = schema
        if schema.get("$schema") != DIALECT:
            raise SchemaError("$schema is not Draft 2020-12")
    elif "$schema" in schema or "$defs" in schema:
        raise SchemaError("$schema and $defs belong at the root")
    for keyword, value in schema.items():
        if keyword not in KEYWORDS:
            raise SchemaError("unsupported keyword %s" % keyword)
        if not KEYWORDS[keyword](value):
            raise SchemaError("bad value of %s" % keyword)
    if not set(schema.get("required", ())) <= set(schema.get("properties", ())):
        raise SchemaError("required names a field that is not in properties")
    if "pattern" in schema:
        compile_pattern(schema["pattern"])
    seen, target = [], schema
    while "$ref" in target:
        if any(target is other for other in seen):
            raise SchemaError("circular $ref")
        seen.append(target)
        target = resolve(root, target["$ref"])
        if not isinstance(target, dict):
            raise SchemaError("a schema must be an object")
    for keyword in ("properties", "$defs"):
        for child in schema.get(keyword, {}).values():
            check_schema(child, root)
    if "items" in schema:
        check_schema(schema["items"], root)
    for child in schema.get("oneOf", ()):
        check_schema(child, root)


def evaluate(schema, instance):
    """The set of (location, keyword) pairs at which instance fails."""
    check_schema(schema)
    return set(_failures(schema, schema, instance, ()))


def _failures(root, schema, value, at):
    def failed(keyword):
        return "/".join(map(str, at)) or "(root)", keyword

    if "$ref" in schema:
        yield from _failures(root, resolve(root, schema["$ref"]), value, at)
    if "oneOf" in schema and sum(
            not any(True for _ in _failures(root, child, value, at))
            for child in schema["oneOf"]) != 1:
        yield failed("oneOf")
    if "type" in schema and not TYPES[schema["type"]](value):
        yield failed("type")
    if "const" in schema and not json_equal(schema["const"], value):
        yield failed("const")
    if "enum" in schema and not any(json_equal(c, value) for c in schema["enum"]):
        yield failed("enum")
    if _is_number(value):
        if "minimum" in schema and value < schema["minimum"]:
            yield failed("minimum")
    elif isinstance(value, str):
        if len(value) < schema.get("minLength", 0):
            yield failed("minLength")
        if "maxLength" in schema and len(value) > schema["maxLength"]:
            yield failed("maxLength")
        if "pattern" in schema and not compile_pattern(schema["pattern"]).search(value):
            yield failed("pattern")
    elif isinstance(value, list):
        if len(value) < schema.get("minItems", 0):
            yield failed("minItems")
        if schema.get("uniqueItems") and len({json.dumps(i, sort_keys=True) for i in value}) \
                != len(value):
            yield failed("uniqueItems")
        if "items" in schema:
            for index, item in enumerate(value):
                yield from _failures(root, schema["items"], item, at + (index,))
    elif isinstance(value, dict):
        properties = schema.get("properties", {})
        if not set(schema.get("required", ())) <= set(value):
            yield failed("required")
        if "additionalProperties" in schema and not set(value) <= set(properties):
            yield failed("additionalProperties")
        for name, child in properties.items():
            if name in value:
                yield from _failures(root, child, value[name], at + (name,))


# What the schemas do not express

def report_problems(document):
    """Names of the consistency rules a shape valid report breaks."""
    found = document["diagnostics"]
    counts = [sum(d["severity"] == s for d in found) for s in ("error", "warning")]
    summary = document["summary"]
    rules = {
        "unknown-ok": not (document["fileSet"] == "unknown" and document["ok"]),
        "ok": document["ok"] == (summary["errors"] == 0),
        "counts": counts == [summary["errors"], summary["warnings"]],
        "order": found == sorted(found, key=lambda d: (
            d["path"], d["ruleId"], d["severity"], d["message"])),
    }
    return {name for name, holds in rules.items() if not holds}


def doctor_problems(document):
    checks = document["checks"]
    ids = [c["id"] for c in checks]
    failed = any(c["required"] and c["status"] in ("MISSING", "UNSUPPORTED", "UNKNOWN")
                 for c in checks)
    rules = {
        "ok": document["ok"] == (not failed),
        "unique-ids": len(set(ids)) == len(ids),
        "ids": ids == CHECK_IDS,
    }
    return {name for name, holds in rules.items() if not holds}


# Observations whose value is a path: (section, field) for the workspace and
# the version catalog, and the field of a module.
PATH_VALUED = {("workspace", "gradleRoot"), ("workspace", "settingsFile"),
               ("workspace", "rootBuildFile"), ("workspace", "wrapper"),
               ("workspace", "buildSrc"), ("versionCatalog", "file")}


def _profile_paths(document):
    """Every relative path or directory of a profile, including the value of
    each observation that holds a path.

    A module's `path` is a Gradle path, and its empty `directory` means unknown.
    """
    for at, obj in objects_in(document):
        module = len(at) == 2 and at[0] == "modules"
        for key in ("path", "directory"):
            value = obj.get(key)
            if isinstance(value, str) and not (module and (key == "path" or value == "")):
                yield value
        path_valued = (tuple(at) in PATH_VALUED or (len(at) == 3 and at[0] == "modules"
                                                    and at[2] == "buildFile"))
        if path_valued and isinstance(obj.get("value"), str) and obj["value"]:
            yield obj["value"]


def _status_holds(obj):
    """Status, reason, value, count, support, items and evidence agree."""
    detected = obj["status"] == "detected"
    return (detected != bool(obj["reason"])
            and not ("value" in obj and not detected and obj["value"] != "")
            and not ("fileCount" in obj and detected != (obj["fileCount"] > 0))
            and not ("support" in obj and not detected and obj["support"] != "unknown")
            and not ("items" in obj and detected != bool(obj["items"]))
            and not ("evidence" in obj and detected and not obj["evidence"]))


def profile_problems(document):
    """Names of the consistency rules a shape valid project profile breaks."""
    rules = dict.fromkeys(("status", "evidence-order", "relative-paths",
                           "findings-order", "modules-order", "support"), True)
    for _, obj in objects_in(document):
        if {"status", "reason"} <= set(obj) and ({"evidence", "items"} & set(obj)):
            rules["status"] = rules["status"] and _status_holds(obj)
        for key in ("evidence", "declaredIn"):
            if isinstance(obj.get(key), list):
                keys = [(e["path"], e["line"], e["rule"]) for e in obj[key]]
                if keys != sorted(set(keys)) or len(keys) > 5:
                    rules["evidence-order"] = False
    for path in _profile_paths(document):
        parts = path.split("/")
        if ("\\" in path or ".." in parts or "" in parts
                or (path != "." and "." in parts) or path.startswith("/")
                or re.match(r"[A-Za-z]:", path)):
            rules["relative-paths"] = False
    found = document["findings"]
    rules["findings-order"] = found == sorted(found, key=lambda f: (
        f["path"], f["line"], f["code"], f["message"]))
    names = [m["path"] for m in document["modules"]]
    rules["modules-order"] = names == sorted(set(names))
    support = document["support"]
    reasons = support["reasons"]
    rules["support"] = (
        reasons == sorted(set(reasons))
        and (support["status"] == "supported") == (not reasons)
        and not (support["status"] == "supported"
                 and any(f["severity"] == "unsupported" for f in found)))
    return {name for name, holds in rules.items() if not holds}


PROBLEMS = {"report": report_problems, "doctor": doctor_problems,
            "profile": profile_problems}


def kind_of(name):
    return name.split("-")[0]


def schema_for(kind):
    return load(SCHEMAS / SCHEMA_FILES[kind])


def profile_fragment_failures(definition, value, keys=None):
    """Failures of value against one definition of the profile schema.

    With keys, value is checked against a closed object holding only those
    properties of the definition, so that a part of an object can be checked
    before the rest of it exists. Locations are relative to value.
    """
    defs = schema_for("profile")["$defs"]
    if keys is None:
        return evaluate({"$schema": DIALECT, "$defs": defs,
                         "$ref": "#/$defs/" + definition}, value)
    properties = defs[definition]["properties"]
    unknown = set(keys) - set(properties)
    if unknown:
        raise ValueError("not a property of %s: %s" % (definition, sorted(unknown)))
    return evaluate({"$schema": DIALECT, "$defs": defs, "type": "object",
                     "required": list(keys), "additionalProperties": False,
                     "properties": {key: properties[key] for key in keys}}, value)


def objects_in(value, at=()):
    """(path, object) of every JSON object in value."""
    if isinstance(value, dict):
        yield at, value
    children = (value.items() if isinstance(value, dict)
                else enumerate(value) if isinstance(value, list) else ())
    for key, child in children:
        yield from objects_in(child, at + (key,))


def location(at):
    return "/".join(map(str, at)) or "(root)"


def follow(value, at):
    for key in at:
        value = value[key]
    return value


def minimal(**keywords):
    return dict({"$schema": DIALECT}, **keywords)


class EvaluatorCase(unittest.TestCase):
    """Hand written expectations, independent of the shipped schemas."""

    def verdicts(self, schema, *cases):
        for value, expected in cases:
            with self.subTest(schema=schema, value=value):
                self.assertEqual({k for _, k in evaluate(minimal(**schema), value)},
                                 set(expected))

    def test_integer_is_not_boolean_and_accepts_integral_float(self):
        self.verdicts({"type": "integer"}, (1, ""), (1.0, ""), (1.5, ["type"]),
                      (True, ["type"]), ("1", ["type"]), (None, ["type"]))
        self.verdicts({"type": "boolean"}, (True, ""), (1, ["type"]), (0, ["type"]))

    def test_other_types(self):
        self.verdicts({"type": "object"}, ({}, ""), ([], ["type"]))
        self.verdicts({"type": "array"}, ([], ""), ({}, ["type"]))
        self.verdicts({"type": "string"}, ("", ""), (None, ["type"]))

    def test_const_and_enum_use_json_equality(self):
        self.verdicts({"const": 1}, (1, ""), (1.0, ""), (True, ["const"]),
                      ("1", ["const"]), (2, ["const"]))
        self.verdicts({"const": True}, (True, ""), (1, ["const"]))
        self.verdicts({"const": None}, (None, ""), (0, ["const"]), (False, ["const"]))
        self.verdicts({"const": [1, {"a": 0}]}, ([1.0, {"a": 0}], ""),
                      ([True, {"a": 0}], ["const"]), ([1, {"a": False}], ["const"]),
                      ([1], ["const"]), ([1, {"b": 0}], ["const"]))
        self.verdicts({"enum": [0, "a"]}, (0, ""), ("a", ""), (False, ["enum"]),
                      ("A", ["enum"]))

    def test_pattern_is_a_search_and_dollar_is_end_of_string(self):
        self.verdicts({"pattern": "b"}, ("abc", ""), ("ac", ["pattern"]))
        self.verdicts({"pattern": "^b$"}, ("b", ""), ("b\n", ["pattern"]),
                      ("a\nb", ["pattern"]), ("ab", ["pattern"]))
        self.verdicts({"pattern": "^[^/]"}, ("a", ""), ("\\x", ""), ("\n", ""),
                      ("/a", ["pattern"]), ("", ["pattern"]))
        self.verdicts({"pattern": "^[0-9]{3}$"}, ("123", ""), ("12", ["pattern"]),
                      ("1234", ["pattern"]), ("١٢٣", ["pattern"]))

    def test_keywords_apply_only_to_their_own_type(self):
        self.verdicts({"minLength": 2, "maxLength": 3, "pattern": "a", "minimum": 5,
                       "minItems": 1, "required": ["a"], "properties": {"a": {}},
                       "additionalProperties": False, "items": {"type": "string"}},
                      (True, ""), (None, ""), (7, ""), (4, ["minimum"]),
                      ("aa", ""), ("b", ["minLength", "pattern"]),
                      ("aaaa", ["maxLength"]), ([], ["minItems"]), (["x"], ""),
                      ([1], ["type"]), ({"a": 1}, ""), ({}, ["required"]),
                      ({"b": 1}, ["required", "additionalProperties"]))

    def test_limits_are_inclusive_and_count_code_points(self):
        self.verdicts({"minimum": 0}, (0, ""), (-1, ["minimum"]))
        self.verdicts({"minLength": 1, "maxLength": 1}, ("\U0001f600", ""),
                      ("", ["minLength"]), ("ab", ["maxLength"]))

    def test_locations_and_references(self):
        schema = minimal(**{
            "properties": {"list": {"items": {"$ref": "#/$defs/n"}}},
            "$defs": {"n": {"type": "integer", "minimum": 0}}})
        self.assertEqual(evaluate(schema, {"list": [1, "x", -1]}),
                         {("list/1", "type"), ("list/2", "minimum")})
        # A keyword next to $ref applies as well.
        schema = minimal(**{"$ref": "#/$defs/n", "minimum": 3,
                            "$defs": {"n": {"type": "integer"}}})
        self.assertEqual(evaluate(schema, 2), {("(root)", "minimum")})
        self.assertEqual(evaluate(schema, "x"), {("(root)", "type")})

    def test_one_of_needs_exactly_one_passing_alternative(self):
        schema = minimal(oneOf=[{"type": "string"}, {"type": "string", "minLength": 2},
                                {"type": "integer"}])
        self.assertEqual(evaluate(schema, 1), set())
        self.assertEqual(evaluate(schema, "a"), set())
        self.assertEqual(evaluate(schema, "ab"), {("(root)", "oneOf")})
        self.assertEqual(evaluate(schema, True), {("(root)", "oneOf")})
        # A failure inside an alternative is reported only as oneOf.
        nested = minimal(properties={"r": {"oneOf": [{"type": "object", "required": ["a"],
                                                       "properties": {"a": {}}}]}})
        self.assertEqual(evaluate(nested, {"r": {}}), {("r", "oneOf")})

    def test_dot_is_accepted_only_inside_a_character_class(self):
        self.assertEqual(evaluate(minimal(type="string", pattern="^a[.]md$"), "a.md"), set())
        self.assertEqual(evaluate(minimal(type="string", pattern="^a[.]md$"), "axmd"),
                         {("(root)", "pattern")})
        with self.assertRaises(SchemaError):
            evaluate(minimal(pattern="a.md"), "a.md")

    def test_unsupported_schemas_fail_closed(self):
        self.assertEqual(evaluate(minimal(), {}), set())
        bad = [
            True, [], {}, {"$schema": "https://json-schema.org/draft-07/schema#"},
            minimal(maximum=1), minimal(format="uri"), minimal(Type="string"),
            minimal(**{"$id": "x"}), minimal(title=1), minimal(type="number"),
            minimal(type=["string"]), minimal(required="a"),
            minimal(required=["a"]), minimal(properties=[]),
            minimal(required=["a", "a"], properties={"a": {}}),
            minimal(required=[1], properties={"1": {}}),
            minimal(additionalProperties=True), minimal(additionalProperties={}),
            minimal(additionalProperties=0), minimal(items=[]), minimal(items=True),
            minimal(enum=[]), minimal(enum="a"), minimal(enum=[1, 1.0]),
            minimal(minimum="0"), minimal(minimum=True), minimal(minLength=-1),
            minimal(maxLength=1.5), minimal(minItems=True), minimal(pattern=1),
            minimal(properties={"a": True}), minimal(properties={"a": {"x": 1}}),
            minimal(properties={"a": {"$defs": {}}}), minimal(items={"not": {}}),
            minimal(**{"$defs": {"unused": {"anyOf": []}}}),
            minimal(**{"$defs": {"a": True}, "$ref": "#/$defs/a"}),
            minimal(**{"$ref": "#/$defs/none"}), minimal(**{"$ref": "#"}),
            minimal(**{"$ref": "other.json"}), minimal(**{"$ref": 1}),
            minimal(**{"$defs": {"a": {"$ref": "#/$defs/a"}}}),
            minimal(**{"$defs": {"a": {"$ref": "#/$defs/b"},
                                 "b": {"$ref": "#/$defs/a"}}}),
            minimal(oneOf=[]), minimal(oneOf={}), minimal(oneOf=[True]),
            minimal(oneOf=[{"not": {}}]),
        ]
        bad += [minimal(pattern=p) for p in (
            "\\d", "(a)", "a|b", ".", "[", "[]a]", "[^]", "a++", "a{2}+", "a??",
            "a{1,2}", "*a", "[z-a]")]
        for schema in bad:
            with self.subTest(schema=schema), self.assertRaises(SchemaError):
                evaluate(schema, {})

    def test_strict_json(self):
        self.assertEqual(strict_json(b'{"a": [1, true]}'), {"a": [1, True]})
        for text in (b'{"a": 1, "a": 1}', b'[NaN]', b'[Infinity]', b'[-Infinity]',
                     b'', b'{} {}', b'\xef\xbb\xbf{}', b'"\xff"'):
            with self.subTest(text=text), self.assertRaises(ValueError):
                strict_json(text)


class SchemaFilesCase(unittest.TestCase):
    def test_record_schemas_include_the_clarification_record(self):
        records = sorted(p.name for p in (SCHEMAS / "records").iterdir())
        self.assertIn(CLARIFICATION, records)
        schema = load(SCHEMAS / "records" / CLARIFICATION)
        self.assertEqual(schema["$schema"], DIALECT)
        self.assertEqual(schema["properties"]["schemaVersion"]["const"], 1)
        self.assertFalse(schema["additionalProperties"])
        self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]))
        then = schema["allOf"][0]["then"]["properties"]
        self.assertLessEqual({"answered_by", "respondent_role"}, set(then))
        self.assertEqual(len(schema["properties"]["category"]["enum"]), 13)

    def test_vibe_record_schemas_are_closed_and_match_the_records(self):
        import contracts
        import tempfile
        import test_vibe
        import vibe

        def closed(node, at):
            if node.get("type") in ("object", ["object", "null"]) and "properties" in node:
                self.assertFalse(node["additionalProperties"], at)
                self.assertEqual(sorted(node["required"]), sorted(node["properties"]), at)
                for name, child in node["properties"].items():
                    closed(child, at + "/" + name)
            if "items" in node:
                closed(node["items"], at + "/items")

        with tempfile.TemporaryDirectory() as tmp:
            brief = Path(tmp) / "brief.json"
            brief.write_text(json.dumps(test_vibe.CLEAN_BRIEF), encoding="utf-8")
            state = vibe.preview(root=tmp, mode="new", brief=brief,
                                 selector=vibe.CapabilitySelector(reg=test_vibe.FakeRegistry()))
        for kind, record in (("vibe-plan", state["plan"]),
                             ("requirements-traceability", state["traceability"])):
            with self.subTest(kind=kind):
                schema = load(SCHEMAS / "records" / (kind + ".v1.schema.json"))
                self.assertEqual(schema["$schema"], DIALECT)
                self.assertEqual(schema["properties"]["schemaVersion"]["const"], 1)
                self.assertEqual(schema, contracts.json_schema(kind))
                closed(schema, kind)
                self.assertEqual(set(record), set(schema["properties"]))
                self.assertEqual(contracts.shape_problems(kind, record), [])

    def test_schema_directory_holds_exactly_the_known_schemas(self):
        self.assertEqual(sorted(p.name for p in SCHEMAS.iterdir()),
                         sorted([REPORT, DOCTOR, PROFILE, INVENTORY, WIRING, "examples",
                                 "records"]))
        self.assertEqual(sorted(p.name for p in (SCHEMAS / "examples").iterdir()),
                         ["invalid", "valid"])

    def test_schemas_are_valid(self):
        for name in (REPORT, DOCTOR, PROFILE):
            with self.subTest(schema=name):
                check_schema(load(SCHEMAS / name))

    def test_every_object_is_closed_and_every_field_required(self):
        for name in (REPORT, DOCTOR, PROFILE):
            closed = 0
            for at, schema in objects_in(load(SCHEMAS / name)):
                if schema.get("type") == "object":
                    closed += 1
                    with self.subTest(schema=name, at=location(at)):
                        self.assertIs(schema["additionalProperties"], False)
                        self.assertEqual(sorted(schema["required"]),
                                         sorted(schema["properties"]))
            self.assertEqual(closed, {REPORT: 3, DOCTOR: 2, PROFILE: 23}[name])

    def test_enums_match_the_code(self):
        report = schema_for("report")
        diagnostic = report["$defs"]["diagnostic"]["properties"]
        check = schema_for("doctor")["$defs"]["check"]["properties"]
        self.assertEqual(check["status"]["enum"], list(aat.STATUSES))
        self.assertEqual(sorted(diagnostic["source"]["enum"]),
                         sorted([validate_toolkit.CLAUDE, validate_toolkit.TOOLKIT]))
        self.assertTrue(validate_toolkit.RULES)
        for rule in validate_toolkit.RULES:
            with self.subTest(rule=rule):
                self.assertEqual(evaluate(minimal(**diagnostic["ruleId"]), rule), set())
        for name in CHECK_IDS:
            self.assertEqual(evaluate(minimal(**check["id"]), name), set())


class ExamplesCase(unittest.TestCase):
    def test_listings_are_exact(self):
        self.assertEqual({p.name for p in VALID.iterdir()}, VALID_FILES)
        self.assertEqual({p.name for p in INVALID.iterdir()}, set(EXPECTED_FAILURES))

    def test_valid_examples(self):
        for name in sorted(VALID_FILES):
            with self.subTest(example=name):
                document = load(VALID / name)
                self.assertEqual(evaluate(schema_for(kind_of(name)), document), set())
                self.assertEqual(PROBLEMS[kind_of(name)](document), set())

    def test_invalid_examples_fail_exactly_as_stated(self):
        for name, expected in sorted(EXPECTED_FAILURES.items()):
            with self.subTest(example=name):
                self.assertTrue(expected)
                self.assertEqual(
                    evaluate(schema_for(kind_of(name)), load(INVALID / name)), expected)

    def full(self):
        """(kind, schema, document with every kind of object, object levels)."""
        yield ("report", schema_for("report"), load(VALID / "report-valid-with-errors.json"),
               {"(root)", "summary", "diagnostics/0"})
        yield ("doctor", schema_for("doctor"), load(VALID / "doctor-valid.json"),
               {"(root)", "checks/0"})
        yield ("profile", schema_for("profile"), load(VALID / "profile-valid.json"),
               {"(root)", "discovery", "support", "workspace", "workspace/gradleRoot",
                "workspace/gradleRoot/evidence/0", "modules/1",
                "modules/1/buildScript/plugins/0", "modules/1/testSourceSets/items/0",
                "versionCatalog/libraries/0"})

    def test_every_field_at_every_level_is_required(self):
        for kind, schema, document, levels in self.full():
            found = {location(at): at for at, _ in objects_in(document)}
            self.assertLessEqual(levels, set(found))
            for where, at in found.items():
                for field in follow(document, at):
                    changed = copy.deepcopy(document)
                    del follow(changed, at)[field]
                    with self.subTest(kind=kind, at=where, field=field):
                        self.assertEqual(evaluate(schema, changed), {(where, "required")})

    def test_unknown_field_fails_at_every_level(self):
        for kind, schema, document, _ in self.full():
            for at, _ in list(objects_in(document)):
                changed = copy.deepcopy(document)
                follow(changed, at)["hostname"] = "example"
                with self.subTest(kind=kind, at=location(at)):
                    self.assertEqual(evaluate(schema, changed),
                                     {(location(at), "additionalProperties")})

    def test_unsupported_versions(self):
        for kind, schema, document, _ in self.full():
            for version, expected in ((1, set()), (2, {"const"}), (0, {"const"}),
                                      ("1", {"type", "const"}),
                                      (True, {"type", "const"}),
                                      (None, {"type", "const"})):
                changed = dict(document, schemaVersion=version)
                with self.subTest(kind=kind, version=version):
                    self.assertEqual(evaluate(schema, changed),
                                     {("schemaVersion", k) for k in expected})

    def test_document_of_the_other_tool_is_rejected(self):
        full = list(self.full())
        self.assertEqual([kind for kind, _, _, _ in full], ["report", "doctor", "profile"])
        for kind, schema, _, _ in full:
            for other, _, document, _ in full:
                if other != kind:
                    with self.subTest(schema=kind, document=other):
                        self.assertIn(("tool", "const"), evaluate(schema, document))

    def test_inconsistent_documents_are_shape_valid(self):
        def ok_with_errors(d):
            d["ok"] = True

        def wrong_count(d):
            d["summary"]["errors"] += 2

        def unsorted(d):
            d["diagnostics"].reverse()

        def ok_on_unknown(d):
            d.update(ok=True, diagnostics=[], summary={"errors": 0, "warnings": 0})

        def duplicate_id(d):
            d["checks"].append(dict(d["checks"][0]))

        def fewer_checks(d):
            d["checks"].pop(0)

        def not_ok(d):
            d["ok"] = False

        errors = "report-valid-with-errors.json"
        for name, change, broken in (
                (errors, ok_with_errors, {"ok"}),          # report-inconsistent-ok
                (errors, wrong_count, {"counts"}),         # report-inconsistent-count
                ("doctor-valid-claude-missing.json",       # doctor-inconsistent-ok
                 ok_with_errors, {"ok"}),
                (errors, unsorted, {"order"}),
                ("report-valid-file-set-unknown.json", ok_on_unknown, {"unknown-ok"}),
                ("report-valid-warning-only.json", not_ok, {"ok"}),
                ("doctor-valid-claude-unknown.json", ok_with_errors, {"ok"}),
                ("doctor-valid-claude-unverified.json", not_ok, {"ok"}),
                ("doctor-valid.json", duplicate_id, {"unique-ids", "ids"}),
                ("doctor-valid.json", fewer_checks, {"ids"})):
            with self.subTest(example=name, change=change.__name__):
                document = load(VALID / name)
                change(document)
                self.assertEqual(evaluate(schema_for(kind_of(name)), document), set())
                self.assertEqual(PROBLEMS[kind_of(name)](document), broken)

    def test_inconsistent_profiles_are_shape_valid(self):
        def set_at(at, value):
            def change(d):
                follow(d, at[:-1])[at[-1]] = value
            change.__name__ = "%s=%r" % (location(at), value)
            return change

        def reverse_at(*at):
            def change(d):
                follow(d, at).reverse()
            change.__name__ = "reverse " + location(at)
            return change

        def evidence_duplicate(d):
            evidence = d["workspace"]["gradleRoot"]["evidence"]
            evidence.append(dict(evidence[0]))

        def evidence_over_limit(d):
            d["workspace"]["gradleRoot"]["evidence"] = [
                {"path": "f%d" % i, "line": 0, "rule": "settings-file"} for i in range(6)]

        def unsorted_findings(d):
            d["findings"].insert(0, {"code": "symbolic-link-skipped", "severity": "info",
                                     "path": "z", "line": 0, "message": "A link."})

        def duplicate_module(d):
            d["modules"].append(copy.deepcopy(d["modules"][-1]))

        valid, missing, not_gradle = ("profile-valid.json",
                                      "profile-valid-missing-settings.json",
                                      "profile-valid-not-gradle.json")
        directory = ("modules", 1, "testSourceSets", "items", 0, "directory")
        cases = [
            # status, section 4.1 for each kind of observation
            (valid, set_at(("workspace", "buildSrc", "reason"), ""), {"status"}),
            (valid, set_at(("workspace", "dsl", "reason"), "ambiguous"), {"status"}),
            (valid, set_at(("workspace", "buildSrc", "value"), "buildSrc"), {"status"}),
            (valid, set_at(("workspace", "dsl", "evidence"), []), {"status"}),
            (valid, set_at(("modules", 1, "sources", "kotlin", "fileCount"), 0),
             {"status"}),
            (valid, set_at(("modules", 1, "sources", "java", "fileCount"), 2), {"status"}),
            (missing, set_at(("environment", "gradle", "support"), "supported"),
             {"status"}),
            (valid, set_at(("modules", 1, "testSourceSets", "items"), []), {"status"}),
            (valid, set_at(("modules", 0, "indicators", "networking", "status"),
                           "unknown"), set()),
            (valid, set_at(("modules", 0, "indicators", "networking", "reason"), ""),
             {"status"}),
            # evidence-order
            (valid, reverse_at("workspace", "dsl", "evidence"), {"evidence-order"}),
            (valid, evidence_duplicate, {"evidence-order"}),
            (valid, evidence_over_limit, {"evidence-order"}),
            # relative-paths
            (valid, set_at(directory, "app/../src/test"), {"relative-paths"}),
            (valid, set_at(directory, "app//src/test"), {"relative-paths"}),
            (valid, set_at(directory, "app/src/test/"), {"relative-paths"}),
            (valid, set_at(directory, "./app/src/test"), {"relative-paths"}),
            (valid, set_at(directory, "app\\src\\test"), {"relative-paths"}),
            (valid, set_at(("modules", 1, "directory"), "app/."), {"relative-paths"}),
            (valid, set_at(("modules", 1, "directory"), ""), set()),
            (valid, set_at(directory, "../outside"), {"relative-paths"}),
            (valid, set_at(directory, "C:/private/file"), {"relative-paths"}),
            (valid, set_at(directory, "c:relative"), {"relative-paths"}),
            (valid, set_at(("workspace", "settingsFile", "value"), "../settings.gradle.kts"),
             {"relative-paths"}),
            (valid, set_at(("workspace", "gradleRoot", "value"), "D:/project"),
             {"relative-paths"}),
            (valid, set_at(("workspace", "gradleRoot", "value"), "app/.."),
             {"relative-paths"}),
            (valid, set_at(("workspace", "gradleRoot", "value"), "."), set()),
            (valid, set_at(("modules", 1, "buildFile", "value"), "..\\x\\build.gradle"),
             {"relative-paths"}),
            # findings-order and modules-order
            (missing, unsorted_findings, {"findings-order"}),
            (valid, reverse_at("modules"), {"modules-order"}),
            (valid, duplicate_module, {"modules-order"}),
            # support, section 5.2
            (valid, set_at(("support", "status"), "partial"), {"support"}),
            (missing, set_at(("support", "status"), "supported"), {"support"}),
            (missing, reverse_at("support", "reasons"), {"support"}),
            (not_gradle, set_at(("support", "reasons"), []), {"support"}),
            (not_gradle, set_at(("support", "status"), "partial"), set()),
        ]
        not_gradle_supported = load(VALID / not_gradle)
        not_gradle_supported["support"] = {"status": "supported", "reasons": []}
        for name, change, broken in cases:
            with self.subTest(example=name, change=change.__name__):
                document = load(VALID / name)
                change(document)
                self.assertEqual(evaluate(schema_for("profile"), document), set())
                self.assertEqual(profile_problems(document), broken)
        # supported is never right next to a finding of severity unsupported.
        self.assertEqual(evaluate(schema_for("profile"), not_gradle_supported), set())
        self.assertEqual(profile_problems(not_gradle_supported), {"support"})

    def test_profile_fragments(self):
        document = load(VALID / "profile-valid.json")
        module = document["modules"][1]
        identity = ("path", "directory", "declaredIn", "buildFile")
        for definition, value in (
                ("workspace", document["workspace"]), ("settings", document["settings"]),
                ("versionCatalog", document["versionCatalog"]),
                ("environment", document["environment"]),
                ("support", document["support"]), ("buildScript", module["buildScript"]),
                ("sources", module["sources"]), ("indicators", module["indicators"]),
                ("testSourceSets", module["testSourceSets"]), ("module", module)):
            with self.subTest(definition=definition):
                self.assertEqual(profile_fragment_failures(definition, value), set())
        part = {key: module[key] for key in identity}
        self.assertEqual(profile_fragment_failures("module", part, identity), set())
        # Without keys the whole definition is required.
        self.assertEqual(profile_fragment_failures("module", part), {("(root)", "required")})
        # With keys the object is closed to those keys, and they are required.
        self.assertEqual(profile_fragment_failures("module", module, identity),
                         {("(root)", "additionalProperties")})
        self.assertEqual(profile_fragment_failures("module", dict(part, path=""), identity),
                         {("path", "minLength")})
        del part["buildFile"]
        self.assertEqual(profile_fragment_failures("module", part, identity),
                         {("(root)", "required")})
        sets = copy.deepcopy(module["testSourceSets"])
        sets["items"][0]["kind"] = "integration"
        self.assertEqual(profile_fragment_failures("testSourceSets", sets),
                         {("items/0/kind", "enum")})
        with self.assertRaises(ValueError):
            profile_fragment_failures("module", part, ("path", "hostname"))
        with self.assertRaises(SchemaError):
            profile_fragment_failures("none", {})


class ConformanceCase(CliBase):
    """Documents produced by the real tools during the test."""

    def conform(self, kind, code, out):
        """The document, checked for shape, consistency and exit code."""
        document = strict_json(out)
        self.assertEqual(evaluate(schema_for(kind), document), set(), out)
        self.assertIs(type(document["schemaVersion"]), int)
        self.assertEqual(PROBLEMS[kind](document), set(), out)
        failure = {"report": 1, "doctor": 3}[kind]
        self.assertEqual(code, 0 if document["ok"] else failure, out)
        return document

    def report(self, code, file_set):
        """The report on the fixture, the same from both commands."""
        through = self.aat("validate", "--root", self.fixture, "--format", "json")
        direct = self.direct(self.fixture, "json")
        self.assertEqual((through.returncode, through.stdout, through.stderr),
                         (direct.returncode, direct.stdout, direct.stderr))
        self.assertEqual((direct.returncode, direct.stderr), (code, b""), direct.stdout)
        self.conform("report", through.returncode, through.stdout)
        document = self.conform("report", direct.returncode, direct.stdout)
        self.assertEqual(document["fileSet"], file_set)
        return document

    def validator_main(self):
        out, err = io.StringIO(), io.StringIO()
        with scrubbed_git_environ(), contextlib.redirect_stdout(out), \
                contextlib.redirect_stderr(err):
            code = validate_toolkit.main(
                ["--root", str(self.fixture), "--format", "json"])
        return code, out.getvalue(), err.getvalue()

    def add_warning(self):
        (self.fixture / "docs" / "data.bin").write_bytes(b"\xff\xfe\x00")

    def add_errors(self):
        (self.fixture / "NOTICE").unlink()                       # toolkit
        self.write(".claude-plugin/marketplace.json", "[]\n")    # claude

    def pass_warn_fail(self, file_set):
        values = {"severity": set(), "source": set()}
        # A copy of the repository carries only its known budget warnings.
        known = len(BUDGET_WARNING_PATHS)
        document = self.report(0, file_set)
        self.assertEqual(without_budget_warnings(document["diagnostics"]), [])
        self.assertEqual(document["summary"], {"errors": 0, "warnings": known})
        self.add_warning()
        document = self.report(0, file_set)
        self.assertEqual(document["summary"], {"errors": 0, "warnings": known + 1})
        self.add_errors()
        document = self.report(1, file_set)
        for found in document["diagnostics"]:
            for field, seen in values.items():
                seen.add(found[field])
        # With the file set tests, every enum value is really produced.
        diagnostic = schema_for("report")["$defs"]["diagnostic"]["properties"]
        for field, seen in values.items():
            self.assertEqual(seen, set(diagnostic[field]["enum"]))

    def test_plain_tree(self):
        self.pass_warn_fail("tree")

    @unittest.skipUnless(HAS_GIT, "needs git with the read options")
    def test_git_checkout(self):
        self.git_init()
        self.pass_warn_fail("git")

    @unittest.skipUnless(HAS_GIT, "needs git with the read options")
    def test_git_checkout_that_cannot_be_audited(self):
        self.git_init()
        code, out, err = self.in_process("validate", "--root", self.fixture,
                                         "--format", "json", path=self.empty_path())
        self.assertEqual((code, err), (1, ""))
        self.conform("report", code, out)

    def test_undecodable_file_name(self):
        self.write_undecodable("docs", b"\xff.pem")
        document = self.report(1, "tree")
        self.assertIn("docs/\\xff.pem", [d["path"] for d in document["diagnostics"]])

    def test_unknown_file_set(self):
        for name in ("_pinned_root", "publishable_files"):
            for tool in ("aat", "validate_toolkit"):
                with self.subTest(failing=name, tool=tool), \
                        mock.patch.object(validate_toolkit, name,
                                          side_effect=PermissionError(13, "secret")):
                    if tool == "aat":
                        code, out, err = self.in_process(
                            "validate", "--root", self.fixture, "--format", "json")
                    else:
                        code, out, err = self.validator_main()
                    self.assertEqual((code, err), (1, ""))
                    document = self.conform("report", code, out)
                    self.assertEqual(document["fileSet"], "unknown")

    def test_every_file_set_value_is_covered(self):
        self.assertEqual(set(schema_for("report")["properties"]["fileSet"]["enum"]),
                         {"tree", "git", "unknown"})  # the three tests above

    def test_doctor_subprocess(self):
        for path, code, status in (
                (self.stub, 0, "OK"),
                (lambda: self.stub(version=UNTESTED), 0, "UNVERIFIED"),
                (lambda: self.stub("echo unreadable"), 3, "UNKNOWN"),
                (lambda: self.stub("exit 1"), 3, "UNKNOWN"),
                (self.empty_path, 3, "MISSING")):
            # Called in the loop, because stub() rewrites one file.
            with self.subTest(status=status):
                done = self.aat("doctor", "--root", self.fixture, "--format", "json",
                                env=self.env(path()))
                self.assertEqual((done.returncode, done.stderr), (code, b""))
                document = self.conform("doctor", done.returncode, done.stdout)
                self.assertEqual(document["checks"][-1]["status"], status)

    def test_doctor_patched_platform_and_python(self):
        path = self.stub()
        argv = ("doctor", "--root", self.fixture, "--format", "json")
        with mock.patch.object(aat.platform, "system", return_value="Windows"):
            code, out, _ = self.in_process(*argv, path=path)
        document = self.conform("doctor", code, out)
        self.assertEqual((code, document["checks"][1]["status"]), (0, "UNVERIFIED"))
        with mock.patch.object(sys, "version_info", (3, 10, 9, "final", 0)):
            parts = aat._python_check()
        with mock.patch.object(aat, "_python_check", return_value=parts):
            code, out, _ = self.in_process(*argv, path=path)
        document = self.conform("doctor", code, out)
        self.assertEqual((code, document["checks"][0]["status"]), (3, "UNSUPPORTED"))

    def test_inspect_output_conforms_on_every_fixture(self):
        # Imported here: test_discovery_workspace imports this module.
        from test_discovery_workspace import FIXTURE_NAMES, materialize
        for name in FIXTURE_NAMES:
            root = materialize(name)
            self.addCleanup(shutil.rmtree, str(root), True)
            with self.subTest(fixture=name):
                through = self.aat("inspect", "--root", root, "--format", "json")
                direct = subprocess.run(
                    [sys.executable, str(SCRIPTS / "inspect_project.py"), "--root",
                     str(root), "--format", "json"],
                    capture_output=True, env=self.env())
                self.assertEqual((through.returncode, through.stderr), (0, b""))
                self.assertEqual((direct.returncode, direct.stdout, direct.stderr),
                                 (0, through.stdout, b""))
                document = strict_json(through.stdout)
                self.assertEqual(evaluate(schema_for("profile"), document), set())
                self.assertEqual(profile_problems(document), set())
                self.assertEqual(document["tool"], "aat inspect")
                self.assertIs(document["discovery"]["buildScriptsExecuted"], False)

    def test_no_document_is_not_a_pass(self):
        missing = self.tmp / "none"
        for done in (self.aat("validate", "--root", missing, "--format", "json"),
                     self.aat("doctor", "--root", missing, "--format", "json"),
                     self.direct(missing, "json")):
            self.assertEqual((done.returncode, done.stdout), (2, b""))
            with self.assertRaises(ValueError):
                self.conform("report", done.returncode, done.stdout)


class WiringSchemaCase(unittest.TestCase):
    """schemas/agent-wiring.v1.schema.json, the wiring catalog and the shape
    rules of scripts/registry.py say the same thing (AAT-STRUCT-126)."""

    def setUp(self):
        import registry
        self.registry = registry
        self.schema = load(SCHEMAS / WIRING)
        self.catalog = load(ROOT / registry.WIRING_PATH)

    def test_schema_is_valid_and_closed(self):
        check_schema(self.schema)
        closed = 0
        for at, schema in objects_in(self.schema):
            if schema.get("type") == "object":
                closed += 1
                with self.subTest(at=location(at)):
                    self.assertIs(schema["additionalProperties"], False)
                    self.assertEqual(sorted(schema["required"]), sorted(schema["properties"]))
        self.assertEqual(closed, 6)

    def test_constants_match_the_registry(self):
        defs, reg = self.schema["$defs"], self.registry
        self.assertEqual(tuple(self.schema["required"]), reg.WIRING_KEYS)
        self.assertEqual(self.schema["properties"]["schema_version"]["const"],
                         reg.SCHEMA_VERSION)
        self.assertEqual(self.schema["properties"]["tool"]["const"], reg.TOOL)
        self.assertEqual(tuple(defs["skill"]["required"]), reg.WIRING_SKILL_KEYS)
        self.assertEqual(tuple(defs["agent"]["required"]), reg.WIRING_AGENT_KEYS)
        self.assertEqual(tuple(defs["exception"]["required"]), reg.WIRING_EXCEPTION_KEYS)
        self.assertEqual(tuple(defs["agentRoute"]["required"]), reg.AGENT_ROUTE_KEYS)
        self.assertEqual(tuple(defs["workflowRoute"]["required"]), reg.WORKFLOW_ROUTE_KEYS)
        self.assertEqual(tuple(defs["agentRoute"]["properties"]["mode"]["enum"]),
                         reg.AGENT_MODES)
        self.assertEqual(defs["workflowRoute"]["properties"]["mode"]["const"], "workflow")
        self.assertEqual(tuple(defs["workflowRoute"]["properties"]["workflow"]["enum"]),
                         reg.WORKFLOW_ENTRY_POINTS)
        self.assertEqual(tuple(defs["agent"]["properties"]["outputKind"]["enum"]),
                         reg.OUTPUT_KINDS)
        self.assertEqual(tuple(defs["agent"]["properties"]["acceptedInputs"]["items"]["enum"]),
                         reg.HANDOFF_CONTRACT_TYPES)
        self.assertEqual(tuple(defs["exception"]["properties"]["rule"]["enum"]),
                         reg.EXCEPTION_RULES)
        self.assertEqual(set(reg.AGENT_MODES) | {"workflow"}, set(reg.CONSUMPTION_MODES))

    def test_catalog_conforms(self):
        self.assertEqual(evaluate(self.schema, self.catalog), set())
        self.assertEqual(self.registry.wiring_shape_problems(self.catalog), [])

    def mutations(self):
        """(name, change, expected schema failures) of shape-invalid catalogs."""
        def route(**value):
            return lambda d: d["skills"][0].update(primary=value)
        yield ("version", lambda d: d.update(schema_version=2), {("schema_version", "const")})
        yield ("tool", lambda d: d.update(tool="android-agent-toolkit"), {("tool", "const")})
        yield ("unknown field", lambda d: d.update(extra=[]),
               {("(root)", "additionalProperties")})
        yield ("missing field", lambda d: d.pop("exceptions"), {("(root)", "required")})
        yield ("no skills", lambda d: d.update(skills=[]), {("skills", "minItems")})
        yield ("missing secondary", lambda d: d["skills"][0].pop("secondary"),
               {("skills/0", "required")})
        yield ("agent and workflow", route(agent="ui-impl", workflow="project-inspection",
                                           mode="workflow"), {("skills/0/primary", "oneOf")})
        yield ("unknown mode", route(agent="ui-impl", mode="always"),
               {("skills/0/primary", "oneOf")})
        yield ("workflow mode on an agent", route(agent="ui-impl", mode="workflow"),
               {("skills/0/primary", "oneOf")})
        yield ("agent mode on a workflow", route(workflow="project-inspection",
                                                 mode="conditional"),
               {("skills/0/primary", "oneOf")})
        yield ("unknown workflow", route(workflow="nightly-build", mode="workflow"),
               {("skills/0/primary", "oneOf")})
        yield ("output kind", lambda d: d["agents"][0].update(outputKind="essay"),
               {("agents/0/outputKind", "enum")})
        yield ("no accepted inputs", lambda d: d["agents"][0].update(acceptedInputs=[]),
               {("agents/0/acceptedInputs", "minItems")})
        yield ("unknown contract type", lambda d: d["agents"][0].update(
            acceptedInputs=["run-event"]), {("agents/0/acceptedInputs/0", "enum")})
        yield ("repeated accepted input", lambda d: d["agents"][0].update(
            acceptedInputs=["taskspec", "taskspec"]), {("agents/0/acceptedInputs", "uniqueItems")})
        yield ("repeated downstream", lambda d: d["agents"][0].update(
            recommendedDownstream=["ui-impl", "ui-impl"]),
            {("agents/0/recommendedDownstream", "uniqueItems")})
        yield ("missing accepted inputs", lambda d: d["agents"][0].pop("acceptedInputs"),
               {("agents/0", "required")})
        yield ("downstream name", lambda d: d["agents"][0].update(
            recommendedDownstream=["Feature-Planner"]),
            {("agents/0/recommendedDownstream/0", "pattern")})
        exception = {"agent": "ui-impl", "rule": "AAT-STRUCT-133",
                     "decision": "docs/decisions/002-x.md", "reason": "measured"}
        yield ("exception rule", lambda d: d.update(exceptions=[dict(exception,
                                                                     rule="AAT-STRUCT-129")]),
               {("exceptions/0/rule", "enum")})
        yield ("exception decision", lambda d: d.update(exceptions=[dict(
            exception, decision="notes/why.txt")]), {("exceptions/0/decision", "pattern")})
        yield ("exception reason", lambda d: d.update(exceptions=[dict(exception, reason="")]),
               {("exceptions/0/reason", "minLength")})

    # The schema enumerates modes and workflow entry points for readers of
    # the file; the validator reports those two as AAT-STRUCT-128 (reference)
    # instead of AAT-STRUCT-126, so the message can name what is unknown.
    REFERENCE_CASES = {"unknown mode", "workflow mode on an agent", "agent mode on a workflow",
                       "unknown workflow"}

    def test_invalid_catalogs_fail_in_the_schema_and_the_registry(self):
        import inventory
        document_ = inventory.load(ROOT / inventory.CATALOG_PATH)
        seen = set()
        for name, change, expected in self.mutations():
            seen.add(name)
            document = copy.deepcopy(self.catalog)
            change(document)
            with self.subTest(case=name):
                self.assertEqual(evaluate(self.schema, document), expected)
                shape = self.registry.wiring_shape_problems(document)
                if name in self.REFERENCE_CASES:
                    self.assertEqual(shape, [])
                    codes = {p.code for p in self.registry.check_wiring(document, document_)}
                    self.assertIn("reference", codes)
                else:
                    self.assertNotEqual(shape, [])
        self.assertLessEqual(self.REFERENCE_CASES, seen)

    def test_a_valid_exception_passes_both(self):
        document = copy.deepcopy(self.catalog)
        document["exceptions"] = [{"agent": "ui-impl", "rule": "AAT-STRUCT-133",
                                   "decision": "docs/decisions/002-x.md", "reason": "r"}]
        self.assertEqual(evaluate(self.schema, document), set())
        self.assertEqual(self.registry.wiring_shape_problems(document), [])

    def test_documented_in_the_schema_page(self):
        text = SCHEMAS_DOC.read_text(encoding="utf-8")
        heading = "\n## Agent wiring catalog\n"
        self.assertEqual(text.count(heading), 1)
        section = text.split(heading)[1].split("\n## ")[0]
        wanted = {"schemas/" + WIRING, self.registry.WIRING_PATH}
        for _, schema in objects_in(self.schema):
            if schema.get("type") == "object":
                wanted.update(schema["required"])
            if isinstance(schema.get("enum"), list):
                wanted.update(schema["enum"])
        for token in sorted(wanted):
            with self.subTest(token=token):
                self.assertIn("`%s`" % token, section)


class DocumentationCase(unittest.TestCase):
    SECTIONS = {
        "report": ("## Validation report", (
            "python scripts/validate_toolkit.py --root PATH --format json",
            "python scripts/aat.py validate --root PATH --format json")),
        "doctor": ("## Doctor report", (
            "python scripts/aat.py doctor --root PATH --format json",)),
        "profile": ("## Project profile", (
            "python scripts/inspect_project.py --root PATH --format json",
            "python scripts/aat.py inspect --root PATH --format json")),
    }

    def section(self, kind):
        text = SCHEMAS_DOC.read_text(encoding="utf-8")
        heading = self.SECTIONS[kind][0]
        self.assertEqual(text.count("\n" + heading + "\n"), 1)
        return text.split("\n" + heading + "\n")[1].split("\n## ")[0]

    def test_files_commands_fields_and_values_are_documented(self):
        for kind, (_, commands) in self.SECTIONS.items():
            section = self.section(kind)
            wanted = {"schemas/" + SCHEMA_FILES[kind]} | set(commands)
            for _, schema in objects_in(schema_for(kind)):
                if schema.get("type") == "object":
                    wanted.update(schema["required"])
                if isinstance(schema.get("enum"), list):
                    wanted.update(schema["enum"])
                if "const" in schema:
                    const = schema["const"]  # as written in JSON: false, not False
                    wanted.add(const if isinstance(const, str) else json.dumps(const))
            for token in sorted(wanted):
                with self.subTest(kind=kind, token=token):
                    self.assertIn("`%s`" % token, section)

    def test_every_topic_has_a_section(self):
        lines = SCHEMAS_DOC.read_text(encoding="utf-8").splitlines()
        for heading in ("## Versioning", "## Required fields", "## Unknown fields",
                        "## Compatibility policy"):
            self.assertIn(heading, lines)

    def test_pages_link_to_the_schema_page(self):
        for name in ("cli.md", "validator-rules.md"):
            self.assertIn("(schemas.md)",
                          (ROOT / "docs" / name).read_text(encoding="utf-8"))


if __name__ == "__main__":
    unittest.main()
