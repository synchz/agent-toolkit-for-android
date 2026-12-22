"""Find and remove secret material before anything is persisted.

`scan_for_secrets` reports where secret-like text is, by kind and fingerprint,
never by value. `redact_secrets` replaces it with `[redacted:<kind>]`.
`redact_structure` does the same through a JSON-like value and also empties
the value of any key whose name says it holds a credential.
`assert_artifact_clean` raises `SecretLeakError` when bytes, text or a
structure about to be written to a checkpoint, record or artifact still holds
secret-like text, so a caller can fail closed instead of writing it.

Detected kinds: private key blocks, GitHub, Anthropic, OpenAI project, AWS,
Google API and Google OAuth, Slack and Figma tokens, Slack webhooks, JSON Web
Tokens, bearer and basic authorization headers, cookie and API key headers,
credentials embedded in URLs, credential assignments (`password = ...`, and
Groovy Gradle's `storePassword '...'`),
inline base64 images (private design material) and the values of sensitive
environment variables supplied by the caller.

`PublicRedactor` is the second, stricter layer used before anything leaves
the machine (see docs/recording-and-export.md). Besides secrets it replaces
email addresses, local absolute paths, OS user names, private identifiers and
caller-supplied patterns with `[REDACTED:<category>]` markers, counts every
rule it applies and lists the fields it empties, and `residual_findings`
rescans text for anything that should have been replaced. Every external
respondent identity (`<namespace>:<id>` other than `owner:<id>` and the
toolkit's own actors) is replaced as a whole, namespace included, with a
deterministic `<REDACTED_RESPONDENT_<n>>` token, wherever it occurs;
`identity_findings` reports any respondent identity a parsed document still
holds.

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
# A fingerprint is a key derivation, not a plain digest, so that a short
# finding cannot be brute-forced back to a weak secret cheaply. The salt is a
# fixed domain separator so the same value always gives the same fingerprint.
FINGERPRINT_SALT = b"agent-toolkit-redaction-fingerprint-v1"
FINGERPRINT_ITERATIONS = 100_000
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
    ("openai-project-key", re.compile(r"\bsk-(?:proj|svcacct|admin)-[A-Za-z0-9_-]{20,}"), 0),
    ("aws-key-id", re.compile(r"\b(?:AKIA|ASIA)[0-9A-Z]{16}\b"), 0),
    ("google-api-key", re.compile(r"\bAIza[0-9A-Za-z_-]{35}"), 0),
    ("google-oauth-token", re.compile(r"\bya29\.[0-9A-Za-z_-]{20,}"), 0),
    ("slack-token", re.compile(r"\bxox[abposr]-[A-Za-z0-9-]{10,}"), 0),
    ("slack-webhook", re.compile(r"hooks\.slack\.com/services/[A-Za-z0-9/]{20,}"), 0),
    ("figma-token", re.compile(r"\bfig[dou]_[A-Za-z0-9_-]{20,}"), 0),
    ("jwt", re.compile(r"\beyJ[A-Za-z0-9_-]{8,}\.eyJ[A-Za-z0-9_-]{8,}\.[A-Za-z0-9_-]{8,}"), 0),
    ("bearer-header", re.compile(r"(?i)\bbearer\s+((?=[A-Za-z._~+/=-]*[0-9])[A-Za-z0-9._~+/=-]{16,})"),
     1),
    ("basic-auth-header", re.compile(r"(?i)\bauthorization\s*:\s*basic\s+([A-Za-z0-9+/=]{8,})"),
     1),
    ("cookie-header", re.compile(r"(?im)^\s*(?:set-)?cookie\s*:[ \t]*([^\r\n]{8,})"), 1),
    ("api-key-header", re.compile(
        r"(?i)\bx-(?:api|auth)-(?:key|token)\s*:\s*([A-Za-z0-9._~+/=-]{12,})"), 1),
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
    """The first `FINGERPRINT_LENGTH` hex digits of a PBKDF2-HMAC-SHA256 of `value`.

    Nothing is cached here: `value` is often a matched credential, and a
    process-wide cache would keep it in memory. Callers that fingerprint the
    same non-secret value repeatedly keep their own short-lived cache.
    """
    digest = hashlib.pbkdf2_hmac("sha256", value.encode("utf-8", "replace"), FINGERPRINT_SALT,
                                 FINGERPRINT_ITERATIONS)
    return digest.hex()[:FINGERPRINT_LENGTH]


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


def scan_for_secrets(text, env=None, limit=None):
    """Secret-like spans in `text`: `[{kind, line, fingerprint}]`, never the value.

    `env` maps environment variable names to values; the value of any variable
    whose name looks sensitive is also searched for literally. With `limit`,
    only the first `limit` spans are fingerprinted; the rest are still
    returned, with `fingerprint` set to None, so a caller can bound the number
    of slow derivations and still see that more spans exist.
    """
    if isinstance(text, bytes):
        text = text.decode("utf-8", "replace")
    if not isinstance(text, str):
        return []
    return [{"kind": kind, "line": text.count("\n", 0, start) + 1,
             "fingerprint": fingerprint(text[start:end])
             if limit is None or index < limit else None}
            for index, (start, end, kind) in enumerate(_spans(text, env))]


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


# Public export layer

PUBLIC_CATEGORIES = ("secret", "path", "email", "username", "private_id", "custom")
PUBLIC_MARKER = re.compile(r"\[REDACTED:(?:%s)\]" % "|".join(PUBLIC_CATEGORIES))
# A marker of the private layer: `[redacted:<kind>]` or a runtime `[redacted]`.
PRIVATE_MARKER = re.compile(r"\[redacted(?::[a-z-]+)?\]")
EMAIL = re.compile(r"(?<![A-Za-z0-9._%+-])[A-Za-z0-9._%+-]+@[A-Za-z0-9-]+(?:\.[A-Za-z0-9-]+)*"
                   r"\.[A-Za-z]{2,}")
# Absolute paths on a developer machine. A relative project path such as
# `app/src/main` is kept; a URL path such as `https://host/home/x` is kept.
LOCAL_PATH = re.compile(
    r"(?:(?<![\w.:/~-])/(?:home|Users|workspace|root|tmp|private|var|mnt|media|Volumes|opt"
    r"|srv|run|data)(?![\w.-])(?:/[^\s\"'<>|,;)\]}]*)?"
    r"|(?<![A-Za-z0-9])[A-Za-z]:\\{1,2}[^\s\"'<>|,;)\]}]*"
    r"|(?<![\w/])~/[^\s\"'<>|,;)\]}]+"
    r"|\bfile://[^\s\"'<>]+)")
UUID = re.compile(r"\b[0-9a-fA-F]{8}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{4}-[0-9a-fA-F]{12}\b")
# A key whose value identifies a person, a device, a machine or a session.
PRIVATE_ID_KEY = re.compile(r"(?i)^[A-Za-z0-9_.-]*(?:session(?:[_.-]?(?:id|key|token))?|cookie"
                            r"|user[_.-]?id|account[_.-]?id|device[_.-]?id"
                            r"|install(?:ation)?[_.-]?id|machine[_.-]?id|hostname|host[_.-]?name"
                            r"|serial(?:[_.-]?number)?|ip[_.-]?address|email)s?$")
# A key whose value is a person's or an actor's `<kind>:<id>` identity.
IDENTITY_KEY = re.compile(r"(?i)^(?:actor|answered_by|authorized_respondent|respondent"
                          r"|defaultRespondent|by|author|owner|assignee)$")
IDENTITY = re.compile(r"^([a-z][a-z0-9-]{0,31}):([A-Za-z0-9][A-Za-z0-9._-]{0,127})$")
# A key whose value names who may answer or who answered a question. Every
# identity in it other than `owner:<id>` is an external respondent, whatever
# its kind.
RESPONDENT_KEY = re.compile(r"(?i)^(?:answered_by|authorized_respondent|respondent"
                            r"|defaultRespondent)$")
# The key of a respondent allowlist: a list of `{"id", "role"}` entries, a list
# of identities or an object keyed by identity.
RESPONDENTS_KEY = "respondents"
# Identity kinds that name a part of the toolkit, not a person; kept as they are.
TOOLKIT_ACTORS = frozenset({"orchestrator", "specialist", "verifier", "runtime", "reviewer",
                            "worker", "recorder", "scheduler", "toolkit"})
OWNER_KIND = "owner"
# Kinds whose prefix stays in an export: the toolkit's actors, the owner and
# Vibe Mode's own actors (`vibe` is reserved and can never be a respondent).
# The id after any of them is still redacted unless the kind is a toolkit
# actor. Every other kind may name an outside service or team, so its whole
# identity is replaced.
KEPT_KINDS = TOOLKIT_ACTORS | {OWNER_KIND, "vibe"}
RESPONDENT_TOKEN = re.compile(r"<REDACTED_RESPONDENT_[1-9][0-9]*>")
RESPONDENT_TOKEN_FORMAT = "<REDACTED_RESPONDENT_%d>"
# Text that is already public and must not be changed or reported again.
PROTECTED = re.compile("%s|%s" % (PUBLIC_MARKER.pattern, RESPONDENT_TOKEN.pattern))
OWNER_REDACTED = OWNER_KIND + ":[REDACTED:username]"
# What a respondent field holds when its value is not a `<kind>:<id>`
# identity, such as a malformed value recorded by a refused answer.
USERNAME_REDACTED = "[REDACTED:username]"
# Where a `<kind>:<id>` identity may start: not inside a word, a dotted name
# or another `<kind>:` namespace. A "/" may come before it, as in
# "slack:alice/jira:bob" or a path or URL segment, and so may any other
# punctuation such as ",", ";", "(" or a quote.
_ID_START = r"(?<![A-Za-z0-9_.:-])"
# A `<kind>:[REDACTED:username]` identity left in text.
REDACTED_IDENTITY = re.compile(_ID_START + r"([A-Za-z][A-Za-z0-9-]{0,31}):"
                               r"\[REDACTED:username\]")
# A `<kind>:` namespace left directly before a respondent token in text.
TOKEN_NAMESPACE = re.compile(_ID_START + r"([A-Za-z][A-Za-z0-9-]{0,31}):"
                             r"<REDACTED_RESPONDENT_[1-9][0-9]*>")
# One or more `<kind>:` prefixes, any case, swallowed with a respondent id.
_KIND_PREFIX = r"(?:[A-Za-z][A-Za-z0-9-]{0,31}:)"
# An id whose name part is this long and holds a separator or a digit is
# distinctive enough to be replaced on its own, without its namespace.
MIN_DISTINCTIVE_SLUG = 6
MIN_USERNAME = 3
_ID_END = r"(?![A-Za-z0-9_-]|\.[A-Za-z0-9])"


def _distinctive(slug):
    return len(slug) >= MIN_DISTINCTIVE_SLUG and bool(re.search(r"[-._0-9]", slug))


def identity_findings(value, path=""):
    """Respondent identities that a parsed public document still holds.

    `[{category, rule, path, fingerprint}]`, never the value. A finding is an
    external `<kind>:<id>` respondent left in a respondent field or in a
    respondent allowlist (anything but a `<REDACTED_RESPONDENT_<n>>` token,
    `owner:[REDACTED:username]` or `[REDACTED:username]`), an identity field whose kind is not kept
    (KEPT_KINDS), or any string that is a `<kind>:[REDACTED:username]`
    identity whose kind is not kept: the namespace of an outside respondent.
    """
    found = []

    def add(rule, where, text):
        found.append({"category": "username", "rule": rule, "path": where or "/",
                      "fingerprint": fingerprint(text)})

    def respondent(item, where):
        if not isinstance(item, str) or not item:
            return
        # A trailing "_" only tells apart two allowlist keys that redacted to
        # the same text; it holds nothing private.
        base = item.rstrip("_")
        if RESPONDENT_TOKEN.fullmatch(base) or base in (OWNER_REDACTED, USERNAME_REDACTED):
            return
        add("username/respondent-identity", where, item)

    def leftover(text, where):
        for pattern in (REDACTED_IDENTITY, TOKEN_NAMESPACE):
            for match in pattern.finditer(text):
                if pattern is TOKEN_NAMESPACE or match.group(1).lower() not in KEPT_KINDS:
                    add("username/respondent-namespace", where, text)
                    return

    def walk(item, where, allowlist=False):
        if isinstance(item, dict):
            for key, child in item.items():
                name = str(key)
                at = "%s/%s" % (where, name.replace("~", "~0").replace("/", "~1"))
                leftover(name, at)
                if allowlist:
                    respondent(name, at)
                if name == RESPONDENTS_KEY:
                    if isinstance(child, dict):
                        walk(child, at, allowlist=True)
                    elif isinstance(child, list):
                        for index, entry in enumerate(child):
                            entry_at = "%s/%d" % (at, index)
                            if isinstance(entry, dict):
                                respondent(entry.get("id"), entry_at + "/id")
                                walk(entry, entry_at)
                            else:
                                respondent(entry, entry_at)
                                walk(entry, entry_at)
                    else:
                        walk(child, at)
                    continue
                if isinstance(child, str) and RESPONDENT_KEY.match(name):
                    respondent(child, at)
                elif isinstance(child, str) and IDENTITY_KEY.match(name):
                    # Whitespace around an identity does not hide it here.
                    match = IDENTITY.fullmatch(child.strip())
                    if match and match.group(1) not in KEPT_KINDS:
                        add("username/respondent-identity", at, child)
                walk(child, at)
        elif isinstance(item, (list, tuple)):
            for index, child in enumerate(item):
                walk(child, "%s/%d" % (where, index))
        elif isinstance(item, str):
            leftover(item, where)

    walk(value, path)
    return found


class PublicRedactor:
    """Replace everything that must not leave the machine with `[REDACTED:<category>]`.

    `usernames` are OS or account names, replaced as whole words.
    `private_values` are literal strings (a host name, a project path, a
    customer name) replaced wherever they occur, as `private_id`, or as
    `path` when they look like a path. `custom_patterns` are regular
    expressions, or `(name, regex)` pairs, replaced as `custom`. `env` maps
    environment variable names to values, as for `scan_for_secrets`.

    `respondents` are `<kind>:<id>` identities of the people and teams who
    may answer questions; `learn_respondents` adds those a recording names.
    Each external one (any kind but `owner`) is replaced as a whole by a
    `<REDACTED_RESPONDENT_<n>>` token, the same token for the same identity,
    numbered in the order the identities were first seen; so is its id alone
    when it is distinctive. An `owner:<id>` becomes `owner:[REDACTED:username]`.

    `counts` maps `(rule, category)` to the number of replacements and
    `omitted` lists every field emptied as a whole, with its reason.
    """

    def __init__(self, usernames=(), private_values=(), custom_patterns=(), env=None,
                 respondents=()):
        self.env = env
        self.pseudonyms = {}
        self.owners = set()
        self._respondent_patterns = []
        self.usernames = sorted({u for u in usernames if isinstance(u, str)
                                 and len(u) >= MIN_USERNAME}, key=lambda u: (-len(u), u))
        self.values = sorted({v for v in private_values if isinstance(v, str) and len(v) >= 4},
                             key=lambda v: (-len(v), v))
        self.custom = []
        for index, item in enumerate(custom_patterns or ()):
            name, pattern = item if isinstance(item, (tuple, list)) else ("custom-%d" % (index + 1),
                                                                          item)
            try:
                compiled = re.compile(pattern)
            except (re.error, TypeError):
                raise ValueError("custom redaction pattern %d is not a regular expression"
                                 % (index + 1)) from None
            if compiled.search(""):
                raise ValueError("custom redaction pattern %d matches empty text" % (index + 1))
            self.custom.append(("custom/%s" % name, compiled))
        self._user_patterns = [re.compile(r"(?i)(?<![A-Za-z0-9_])%s(?![A-Za-z0-9_])"
                                          % re.escape(u)) for u in self.usernames]
        self._identity_user_patterns = [
            re.compile(r"%s([A-Za-z][A-Za-z0-9-]{0,31}):(?i:%s)(?![A-Za-z0-9_-])"
                       % (_ID_START, re.escape(u))) for u in self.usernames]
        self.counts = {}
        self.omitted = []
        for identity in respondents or ():
            self.add_respondent(identity)

    # Respondents

    def add_respondent(self, identity, external=None):
        """Register a respondent identity; return its token, or None for an owner.

        `external` forces an identity to be treated as external (True) or by
        its kind (None).
        """
        match = IDENTITY.fullmatch(identity) if isinstance(identity, str) else None
        if not match:
            return None
        kind = match.group(1)
        if kind == OWNER_KIND and not external:
            if identity not in self.owners:
                self.owners.add(identity)
                self._rebuild_respondent_patterns()
            return None
        token = self.pseudonyms.get(identity)
        if token is None:
            token = RESPONDENT_TOKEN_FORMAT % (len(self.pseudonyms) + 1)
            self.pseudonyms[identity] = token
            self._rebuild_respondent_patterns()
        return token

    def _rebuild_respondent_patterns(self):
        patterns = []
        for identity in self.pseudonyms:
            kind, _, slug = identity.partition(":")
            # The namespace in any case, with any `<kind>:` written before it.
            patterns.append((identity, re.compile(
                _ID_START + _KIND_PREFIX + "*(?i:" + re.escape(kind) + "):"
                + re.escape(slug) + _ID_END), self.pseudonyms[identity]))
            if _distinctive(slug):
                patterns.append((slug, re.compile(
                    r"(?i)(?:" + _ID_START + _KIND_PREFIX + r"+|(?<![A-Za-z0-9_.-]))"
                    + re.escape(slug) + _ID_END),
                    self.pseudonyms[identity]))
        for identity in self.owners:
            patterns.append((identity, re.compile(_ID_START + re.escape(identity) + _ID_END),
                             OWNER_REDACTED))
        # Longest first, so an identity is replaced before an id it contains.
        patterns.sort(key=lambda item: (-len(item[0]), item[0]))
        self._respondent_patterns = [(p, token) for _, p, token in patterns]

    def learn_respondents(self, value, allowlist=False):
        """Register every respondent identity a JSON-like value names.

        Those are the identities of a respondent allowlist (`respondents`),
        of a respondent field (`answered_by`, `authorized_respondent`) and of
        an identity field (`actor`, `by`) whose kind is not kept.
        """
        if isinstance(value, dict):
            for name, item in value.items():
                name = str(name)
                if allowlist:
                    self.add_respondent(name)
                if name == RESPONDENTS_KEY and isinstance(item, (dict, list)):
                    if isinstance(item, dict):
                        self.learn_respondents(item, allowlist=True)
                    else:
                        for entry in item:
                            if isinstance(entry, dict):
                                self.add_respondent(entry.get("id"))
                            else:
                                self.add_respondent(entry)
                            self.learn_respondents(entry)
                    continue
                if isinstance(item, str) and RESPONDENT_KEY.match(name):
                    self.add_respondent(item)
                elif isinstance(item, str) and IDENTITY_KEY.match(name):
                    match = IDENTITY.fullmatch(item)
                    if match and match.group(1) not in KEPT_KINDS:
                        self.add_respondent(item)
                else:
                    self.learn_respondents(item)
        elif isinstance(value, (list, tuple)):
            for item in value:
                self.learn_respondents(item)

    def _replace_respondents(self, text):
        for pattern, token in self._respondent_patterns:
            rule = "username/identity" if token == OWNER_REDACTED \
                else "username/external-respondent"

            def replace(_match, token=token, rule=rule):
                self._count(rule, "username")
                return token
            text = self._outside_markers(text, lambda part, p=pattern, r=replace: p.sub(r, part))
        return text

    def _count(self, rule, category, n=1):
        if n:
            key = (rule, category)
            self.counts[key] = self.counts.get(key, 0) + n

    @staticmethod
    def _outside_markers(text, change):
        """Apply `change` to the parts of `text` that are not markers already."""
        out, last = [], 0
        for match in PROTECTED.finditer(text):
            out.append(change(text[last:match.start()]))
            out.append(match.group(0))
            last = match.end()
        out.append(change(text[last:]))
        return "".join(out)

    def _sub(self, pattern, rule, category, text):
        def replace(_match):
            self._count(rule, category)
            return "[REDACTED:%s]" % category
        return self._outside_markers(text, lambda part: pattern.sub(replace, part))

    def _literal(self, literal, category, text):
        def change(part):
            count = part.count(literal)
            if count:
                self._count("literal/%s" % category, category, count)
            return part.replace(literal, "[REDACTED:%s]" % category)
        return self._outside_markers(text, change)

    def text(self, value):
        """`value` with every private span replaced; non-strings are returned unchanged."""
        if not isinstance(value, str) or not value:
            return value
        value = self._replace_respondents(value)
        out, last = [], 0
        for start, end, kind in _spans(value, self.env):
            out.append(value[last:start])
            out.append("[REDACTED:secret]")
            self._count("secret/%s" % kind, "secret")
            last = end
        out.append(value[last:])
        value = "".join(out)
        value = self._sub(PRIVATE_MARKER, "secret/private-layer-marker", "secret", value)
        for literal in self.values:
            category = "path" if ("/" in literal or "\\" in literal) else "private_id"
            value = self._literal(literal, category, value)
        value = self._sub(LOCAL_PATH, "path/local-absolute", "path", value)
        value = self._sub(EMAIL, "email/address", "email", value)
        for pattern in self._identity_user_patterns:
            value = self._outside_markers(value, lambda part, p=pattern: p.sub(
                self._identity_with_user, part))
        for pattern in self._user_patterns:
            value = self._sub(pattern, "username/os-user", "username", value)
        value = self._sub(UUID, "private_id/uuid", "private_id", value)
        for rule, pattern in self.custom:
            value = self._sub(pattern, rule, "custom", value)
        return value

    def _identity_with_user(self, match):
        """A `<kind>:<user name>` in text: the user's identity."""
        kind = match.group(1).lower()
        if kind in KEPT_KINDS:
            self._count("username/os-user", "username")
            return "%s:[REDACTED:username]" % kind
        self._count("username/external-respondent", "username")
        return self.add_respondent("%s:%s" % (kind, match.group(0).partition(":")[2]),
                                   external=True) or match.group(0)

    def _identity(self, value, respondent=False):
        """An identity field's value: a token, `<kind>:[REDACTED:username]` or kept.

        `respondent` says the field names who may answer or who answered, so
        any kind but `owner` is an external respondent. A respondent value
        that is not a `<kind>:<id>` identity, such as one a refused answer
        recorded as typed, is replaced as a whole by `[REDACTED:username]`.
        """
        match = IDENTITY.fullmatch(value)
        if not match:
            if respondent and value and not (RESPONDENT_TOKEN.fullmatch(value)
                                             or value in (OWNER_REDACTED, USERNAME_REDACTED)):
                self._count("username/malformed-respondent", "username")
                return USERNAME_REDACTED
            return self.text(value)
        kind, ident = match.groups()
        if value in self.pseudonyms or (kind != OWNER_KIND and (
                respondent or kind not in KEPT_KINDS)):
            self._count("username/external-respondent", "username")
            return self.add_respondent(value, external=True)
        if kind in TOOLKIT_ACTORS:
            return "%s:%s" % (kind, self.text(ident))
        self._count("username/identity", "username")
        return "%s:[REDACTED:username]" % kind

    def _respondents(self, value, path):
        """A respondent allowlist with every identity replaced."""
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                new_key = self._identity(str(key), respondent=True)
                while new_key in out:
                    new_key += "_"
                where = "%s/%s" % (path, new_key.replace("~", "~0").replace("/", "~1"))
                out[new_key] = self.structure(item, where)
            return out
        if isinstance(value, list):
            out = []
            for index, entry in enumerate(value):
                where = "%s/%d" % (path, index)
                if isinstance(entry, dict):
                    copy = self.structure({k: v for k, v in entry.items() if k != "id"}, where)
                    if "id" in entry:
                        ident = entry["id"]
                        copy["id"] = self._identity(ident, respondent=True) \
                            if isinstance(ident, str) else self.structure(ident, where + "/id")
                    out.append(copy)
                elif isinstance(entry, str):
                    out.append(self._identity(entry, respondent=True))
                else:
                    out.append(self.structure(entry, where))
            return out
        return self.structure(value, path)

    def structure(self, value, path=""):
        """A copy of a JSON-like value with every private string replaced.

        The value of a key that names a credential is replaced as a secret and
        the value of a key that names a private identifier as `private_id`;
        both are listed in `omitted` with their JSON Pointer and reason. The
        identity part of an `<kind>:<id>` respondent or actor is replaced as a
        user name when its kind is kept (`owner`); every other respondent or
        identity of a kind that is not kept is replaced as a whole by its
        `<REDACTED_RESPONDENT_<n>>` token, and so is every identity of a
        respondent allowlist (`respondents`).
        """
        if isinstance(value, dict):
            out = {}
            for key, item in value.items():
                name = str(key)
                new_key = self.text(name)
                while new_key in out:
                    new_key += "_"
                where = "%s/%s" % (path, new_key.replace("~", "~0").replace("/", "~1"))
                if isinstance(item, str) and item and SENSITIVE_KEY.match(name) \
                        and not _PLACEHOLDER.match(item):
                    out[new_key] = "[REDACTED:secret]"
                    self._count("secret/credential-field", "secret")
                    self.omitted.append({"path": where, "category": "secret",
                                         "reason": "the field name says it holds a credential"})
                elif isinstance(item, (str, int)) and not isinstance(item, bool) \
                        and item != "" and PRIVATE_ID_KEY.match(name):
                    out[new_key] = "[REDACTED:private_id]"
                    self._count("private_id/identifier-field", "private_id")
                    self.omitted.append({"path": where, "category": "private_id",
                                         "reason": "the field name says it identifies a person, "
                                                   "device, machine or session"})
                elif name == RESPONDENTS_KEY and isinstance(item, (dict, list)):
                    out[new_key] = self._respondents(item, where)
                elif isinstance(item, str) and IDENTITY_KEY.match(name):
                    out[new_key] = self._identity(item, respondent=bool(
                        RESPONDENT_KEY.match(name)))
                else:
                    out[new_key] = self.structure(item, where)
            return out
        if isinstance(value, (list, tuple)):
            return [self.structure(item, "%s/%d" % (path, index))
                    for index, item in enumerate(value)]
        if isinstance(value, str):
            return self.text(value)
        return value

    def report_rules(self):
        """`[{rule, category, count}]`, sorted by rule."""
        return [{"rule": rule, "category": category, "count": count}
                for (rule, category), count in sorted(self.counts.items())]

    def category_counts(self):
        totals = {category: 0 for category in PUBLIC_CATEGORIES}
        for (_rule, category), count in self.counts.items():
            totals[category] = totals.get(category, 0) + count
        return totals

    def residual_findings(self, text):
        """What `text` still holds that the public layer must remove.

        `[{category, rule, line, fingerprint}]`, never the value. Markers are
        ignored, so a user name that is also a marker word is not a finding.
        """
        if isinstance(text, bytes):
            text = text.decode("utf-8", "replace")
        if not isinstance(text, str):
            return []
        found = [{"category": "secret", "rule": "secret/%s" % f["kind"], "line": f["line"],
                  "fingerprint": f["fingerprint"]} for f in scan_for_secrets(text, self.env)]
        for match in REDACTED_IDENTITY.finditer(text):
            if match.group(1).lower() not in KEPT_KINDS:
                found.append({"category": "username", "rule": "username/respondent-namespace",
                              "line": text.count("\n", 0, match.start()) + 1,
                              "fingerprint": fingerprint(match.group(0))})
        for match in TOKEN_NAMESPACE.finditer(text):
            found.append({"category": "username", "rule": "username/respondent-namespace",
                          "line": text.count("\n", 0, match.start()) + 1,
                          "fingerprint": fingerprint(match.group(0))})
        stripped = PROTECTED.sub(lambda m: " " * len(m.group(0)), text)
        # Longest first; a match is blanked so an id inside it is not reported twice.
        for pattern, token in self._respondent_patterns:
            for match in list(pattern.finditer(stripped)):
                found.append({"category": "username", "rule": "username/raw-respondent"
                              if token != OWNER_REDACTED else "username/identity",
                              "line": stripped.count("\n", 0, match.start()) + 1,
                              "fingerprint": fingerprint(match.group(0))})
                stripped = (stripped[:match.start()] + " " * len(match.group(0))
                            + stripped[match.end():])
        checks = [("path/local-absolute", "path", LOCAL_PATH), ("email/address", "email", EMAIL),
                  ("private_id/uuid", "private_id", UUID)]
        checks += [("username/os-user", "username", p) for p in self._user_patterns]
        checks += [(rule, "custom", p) for rule, p in self.custom]
        for rule, category, pattern in checks:
            for match in pattern.finditer(stripped):
                found.append({"category": category, "rule": rule,
                              "line": stripped.count("\n", 0, match.start()) + 1,
                              "fingerprint": fingerprint(match.group(0))})
        for literal in self.values:
            start = stripped.find(literal)
            while start != -1:
                found.append({"category": "private_id", "rule": "literal/private-value",
                              "line": stripped.count("\n", 0, start) + 1,
                              "fingerprint": fingerprint(literal)})
                start = stripped.find(literal, start + len(literal))
        return sorted(found, key=lambda f: (f["line"], f["category"], f["rule"]))
