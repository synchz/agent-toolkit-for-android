"""Find and remove secret material before anything is persisted.

`scan_for_secrets` reports where secret-like text is, by kind and fingerprint,
never by value. `redact_secrets` replaces it with `[redacted:<kind>]`.
`redact_structure` does the same through a JSON-like value and also empties
the value of any key whose name says it holds a credential.
`assert_artifact_clean` raises `SecretLeakError` when bytes, text or a
structure about to be written to a checkpoint, record or artifact still holds
secret-like text, so a caller can fail closed instead of writing it.

Detected kinds: private key blocks, GitHub, Anthropic, AWS, Google, Slack and
Figma tokens, JSON Web Tokens, bearer and basic authorization headers,
credentials embedded in URLs, credential assignments (`password = ...`, and
Groovy Gradle's `storePassword '...'`),
inline base64 images (private design material) and the values of sensitive
environment variables supplied by the caller.

The patterns are heuristics. They miss secret formats they do not know and can
flag text that only looks like a secret; a finding is a reason to look, and a
clean scan is not a guarantee. Only the standard library is used and nothing is
read or written here.
"""

from __future__ import annotations

import hashlib
import json
import re

FINGERPRINT_LENGTH = 12
MIN_ENV_VALUE = 8

# The private key header is assembled so that this file does not match it.
_DASHES = "-" * 5
_KEY_HEADER = _DASHES + "BEGIN (?:[A-Z0-9]+ )*PRIVATE KEY" + _DASHES
_KEY_FOOTER = _DASHES + "END (?:[A-Z0-9]+ )*PRIVATE KEY" + _DASHES

_PLACEHOLDER = re.compile(
    r"^(?:<[^<>]*>|\$\{[^{}]*\}|\{[^{}]*\}|\$[A-Za-z_][A-Za-z0-9_]*|%[A-Za-z_][\w.]*%"
    r"|\*{3,}|x{4,}|\[redacted(?::[a-z-]+)?\]|(?:your|example|sample|dummy|placeholder|redacted"
    r"|changeme|change-me)[\w.-]*)$", re.IGNORECASE)

# (kind, pattern, group holding the secret value or 0 for the whole match)
PATTERNS = (
    ("private-key", re.compile(_KEY_HEADER + r"(?:[\s\S]*?" + _KEY_FOOTER + r"|[\s\S]*)"), 0),
    ("github-token", re.compile(r"\b(?:gh[pousr]_[A-Za-z0-9]{20,}|github_pat_[A-Za-z0-9_]{20,})"),
     0),
    ("anthropic-key", re.compile(r"\bsk-ant-[A-Za-z0-9_-]{8,}"), 0),
    ("openai-style-key", re.compile(r"\bsk-(?:proj-)?[A-Za-z0-9]{32,}"), 0),
    ("aws-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), 0),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"), 0),
    ("figma-token", re.compile(r"\bfig[dou]_[A-Za-z0-9_-]{20,}"), 0),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), 0),
    ("bearer-header", re.compile(r"(?i)\bbearer\s+((?=[A-Za-z._~+/=-]*[0-9])[A-Za-z0-9._~+/=-]{16,})"),
     1),
    ("basic-auth-header", re.compile(r"(?i)\bauthorization\s*:\s*basic\s+([A-Za-z0-9+/=]{8,})"),
     1),
    ("url-credentials", re.compile(r"(?i)\b[a-z][a-z0-9+.-]*://[^\s/:@]+:([^\s/@]{3,})@"), 1),
    ("credential-assignment", re.compile(
        r"(?i)(?<![A-Za-z0-9])(?:[A-Za-z0-9]+[_.-])*(?:password|passwd|passphrase|secret"
        r"|api[_-]?key|access[_-]?token|auth[_-]?token|refresh[_-]?token|client[_-]?secret"
        r"|private[_-]?key|store[_-]?password|key[_-]?password)[\"']?"
        r"(?:\s*[=:]\s*[\"']?|\s+[\"'])"
        r"((?=[^\s\"',;]*[0-9])[^\s\"',;]{8,}|[^\s\"',;]{16,})"), 1),
    ("inline-image", re.compile(r"data:image/[a-z+.-]+;base64,[A-Za-z0-9+/=]{64,}"), 0),
)
KINDS = tuple(kind for kind, _, _ in PATTERNS) + ("environment-value",)

SENSITIVE_ENV = re.compile(r"(?i)(TOKEN|SECRET|PASSWORD|PASSWD|PASSPHRASE|API_?KEY|PRIVATE_?KEY"
                           r"|CREDENTIAL|AUTH|SESSION|COOKIE)")
# A key name that ends in a credential word: `password`, `storePassword`,
# `api_key`, `token`, `githubToken`. One character class and no nested
# quantifier, so a match costs linear time in the key length. `token` takes no
# plural, so counters such as `maxTokens` or `promptTokens` are not credentials.
SENSITIVE_KEY = re.compile(r"(?i)^[A-Za-z0-9_.-]*(?:(?:password|passwd|passphrase|secret"
                           r"|api[_.-]?key|private[_.-]?key|credential|cookie"
                           r"|authorization)s?|token)$")


class SecretLeakError(Exception):
    """Secret-like text was about to be persisted. The message holds no value."""

    def __init__(self, label, findings):
        self.label = label
        self.findings = findings
        kinds = sorted({f["kind"] for f in findings})
        super().__init__("%s holds %d secret-like value(s): %s"
                         % (label, len(findings), ", ".join(kinds)))


def fingerprint(value):
    return hashlib.sha256(value.encode("utf-8", "replace")).hexdigest()[:FINGERPRINT_LENGTH]


def _env_values(env):
    values = []
    for name, value in sorted((env or {}).items()):
        if SENSITIVE_ENV.search(str(name)) and isinstance(value, str) \
                and len(value) >= MIN_ENV_VALUE and not _PLACEHOLDER.match(value):
            values.append((str(name), value))
    return values


def _spans(text, env=None):
    found = []
    for kind, pattern, group in PATTERNS:
        for match in pattern.finditer(text):
            value = match.group(group)
            if value is None or _PLACEHOLDER.match(value.strip("\"'")):
                continue
            start, end = match.span(group)
            found.append((start, end, kind))
    for _name, value in _env_values(env):
        start = text.find(value)
        while start != -1:
            found.append((start, start + len(value), "environment-value"))
            start = text.find(value, start + len(value))
    found.sort(key=lambda span: (span[0], -span[1]))
    merged = []
    for start, end, kind in found:
        if merged and start < merged[-1][1]:
            if end > merged[-1][1]:
                merged[-1] = (merged[-1][0], end, merged[-1][2])
            continue
        merged.append((start, end, kind))
    return merged


def scan_for_secrets(text, env=None):
    """Secret-like spans in `text`: `[{kind, line, fingerprint}]`, never the value.

    `env` maps environment variable names to values; the value of any variable
    whose name looks sensitive is also searched for literally.
    """
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if not isinstance(text, str):
        return []
    return [{"kind": kind, "line": text.count("\n", 0, start) + 1,
             "fingerprint": fingerprint(text[start:end])}
            for start, end, kind in _spans(text, env)]


def redact_secrets(text, env=None):
    """`text` with every secret-like span replaced by `[redacted:<kind>]`."""
    if not isinstance(text, str):
        return text
    out, last = [], 0
    for start, end, kind in _spans(text, env):
        out.append(text[last:start])
        out.append("[redacted:%s]" % kind)
        last = end
    out.append(text[last:])
    return "".join(out)


def redact_structure(value, env=None):
    """A copy of a JSON-like value with secret text redacted.

    A string under a key whose name says it holds a credential (`password`,
    `apiKey`, `authorization`) is replaced as a whole. Keys are kept.
    """
    if isinstance(value, dict):
        out = {}
        for key, item in value.items():
            if isinstance(item, str) and item and SENSITIVE_KEY.match(str(key)) \
                    and not _PLACEHOLDER.match(item):
                out[key] = "[redacted:credential-field]"
            else:
                out[key] = redact_structure(item, env)
        return out
    if isinstance(value, list):
        return [redact_structure(item, env) for item in value]
    if isinstance(value, tuple):
        return [redact_structure(item, env) for item in value]
    if isinstance(value, str):
        return redact_secrets(value, env)
    return value


def structure_findings(value, env=None, path=""):
    """Findings in a JSON-like value, each with the JSON Pointer of its string."""
    found = []
    if isinstance(value, dict):
        for key, item in value.items():
            where = "%s/%s" % (path, str(key).replace("~", "~0").replace("/", "~1"))
            if isinstance(item, str) and item and SENSITIVE_KEY.match(str(key)) \
                    and not _PLACEHOLDER.match(item):
                found.append({"kind": "credential-field", "line": 1, "path": where,
                              "fingerprint": fingerprint(item)})
            else:
                found += structure_findings(item, env, where)
    elif isinstance(value, (list, tuple)):
        for index, item in enumerate(value):
            found += structure_findings(item, env, "%s/%d" % (path, index))
    elif isinstance(value, str):
        found += [dict(f, path=path or "/") for f in scan_for_secrets(value, env)]
    return found


def assert_artifact_clean(data, label="artifact", env=None):
    """Raise SecretLeakError if `data` (bytes, text or a structure) holds a secret.

    Returns the empty list of findings when it is clean, so a caller can record
    that the check ran.
    """
    if isinstance(data, (dict, list, tuple)):
        found = structure_findings(data, env)
    else:
        found = scan_for_secrets(data, env)
    if found:
        raise SecretLeakError(label, found)
    return []


def scan_json_text(text, env=None):
    """Findings in a JSON document's text, also by key name when it parses."""
    found = scan_for_secrets(text, env)
    try:
        data = json.loads(text)
    except (TypeError, ValueError, RecursionError):
        return found
    seen = {f["fingerprint"] for f in found}
    for item in structure_findings(data, env):
        if item["fingerprint"] not in seen:
            found.append(item)
            seen.add(item["fingerprint"])
    return found
